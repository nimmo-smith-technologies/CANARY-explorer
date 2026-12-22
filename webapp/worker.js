// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The web edition's engine: Pyodide with numpy and scipy, running the same Python as the local server (service.py, reconstruct.py, png.py and the
// shared api.py) over a virtual file system, answering the viewer's /api calls (see webshim.js). Runs are also kept in IndexedDB between starts.
// Messages in: {id, op: "get" | "files" | "zip" | "remove" | "list" | "clear", ...}; out: {id, ...} replies, and {type: "status" | "ready" | "error"}.
import { loadPyodide } from "./process/pyodide/pyodide.mjs";

const MAX_FRAMES = 300;                // tentative: frames held at once (0.9 MB each); to be set after measuring on phones
const PY_FILES = ["canary_explorer/__init__.py", "canary_explorer/web/__init__.py", "canary_explorer/web/api.py", "canary_explorer/web/png.py",
  "canary_explorer/web/reconstruct.py", "canary_explorer/web/service.py"];
const FRAME_RE = /^frame_(\d{8}T\d{6})_(\d{3})ms_(\d{6})\.tiff$/;
const RUN_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const DB = "canary-explorer", STORE = "frames";

let py = null, handle = null;
const zips = new Map();                // zip files added, by number: kept as files on the device and read in slices, never copied
let zipSeq = 0;
self.zipread = (id, a, b) => new FileReaderSync().readAsArrayBuffer(zips.get(id).slice(a, b));
const newest = {};                     // newest request number seen per page, to answer an older plane request without rendering it

const say = (text) => postMessage({ type: "status", text });

// ---- the Python side -----------------------------------------------------------------------------------------------------------------------
const GLUE = `
import builtins, io, json, os, re, shutil, struct, sys, zlib
import js
sys.path.insert(0, "/app")
from canary_explorer.web import api, reconstruct
from canary_explorer.web import service as service_module
from canary_explorer.web.service import Service, FRAME_RE, RUN_RE

# Frames that stay in a zip file on the device: /data/<run>/<name> is an empty placeholder (so that the run lists its frames) and LAZY says where the
# frame is in the zip. The viewer's code opens frames with open(), which is replaced in its two modules by one that unpacks a frame from the zip
# when asked (zipread is the page's synchronous read of a slice of the file).
LAZY = {}

def _lazy_bytes(ent):
    zid, at, csize, method, usize, crc = ent
    head = bytes(js.zipread(zid, at, at + 30).to_py())
    if len(head) != 30 or head[:4] != b"PK\\x03\\x04":
        raise OSError("the zip changed or is damaged")
    start = at + 30 + struct.unpack("<HH", head[26:30])[0] + struct.unpack("<HH", head[26:30])[1]
    raw = bytes(js.zipread(zid, start, start + csize).to_py())
    if method == 8:
        d = zlib.decompressobj(-15)
        try:
            raw = d.decompress(raw, usize + 1)              # never more than the recorded size: a damaged or hostile zip cannot expand without limit
        except zlib.error:
            raise OSError("a frame is damaged: it cannot be unpacked")
        if d.unconsumed_tail or not d.eof:
            raise OSError("a frame is damaged: it does not end where the zip says")
    if len(raw) != usize or (zlib.crc32(raw) & 0xFFFFFFFF) != crc:
        raise OSError("a frame is damaged: its size or checksum does not match the zip")
    return raw

def lazy_open(path, mode="r", *args, **kwargs):
    ent = LAZY.get(str(path))
    if ent is None:
        return builtins.open(path, mode, *args, **kwargs)
    return io.BytesIO(_lazy_bytes(ent))

service_module.open = lazy_open
reconstruct.open = lazy_open

def lazy_run(name):
    return any(k.startswith("/data/" + name + "/") for k in LAZY)

def add_lazy(run, name, zid, at, csize, method, usize, crc):
    p = "/data/%s/%s" % (run, name)
    if p in LAZY:
        return False
    os.makedirs("/data/" + run, exist_ok=True)
    builtins.open(p, "wb").close()
    LAZY[p] = (zid, at, csize, method, usize, crc)
    return True

os.makedirs("/data", exist_ok=True)
service = Service("/data", fft_workers=1)

def handle(path, query_json):
    return api.get(service, path, json.loads(query_json))

def refresh():
    service.set_folder("/data")

def count_frames():
    n = 0
    for run in os.listdir("/data"):
        n += sum(1 for f in os.listdir("/data/" + run) if FRAME_RE.match(f) and ("/data/%s/%s" % (run, f)) not in LAZY)
    return n

def run_name(folder, fallback):
    for c in (folder, re.sub(r"[^A-Za-z0-9._-]", "_", folder or "").lstrip("._-")[:64]):
        if c and RUN_RE.match(c):
            return c
    return fallback

def unique(name):
    base, k = name, 2
    while os.path.exists("/data/" + name):
        name, k = "%s-%d" % (base[:60], k), k + 1
    return name

def remove_run(name):
    if RUN_RE.match(name) and os.path.isdir("/data/" + name):
        shutil.rmtree("/data/" + name)
        for k in [k for k in LAZY if k.startswith("/data/" + name + "/")]:
            del LAZY[k]
    refresh()

def list_runs():
    out = []
    for run in sorted(os.listdir("/data")):
        names = [f for f in os.listdir("/data/" + run) if FRAME_RE.match(f)]
        if names:
            sizes = [LAZY["/data/%s/%s" % (run, f)][4] if "/data/%s/%s" % (run, f) in LAZY else os.path.getsize("/data/%s/%s" % (run, f)) for f in names]
            out.append({"name": run, "frames": len(names), "bytes": sum(sizes), "zip": lazy_run(run)})
    return json.dumps(out)
`;

async function boot() {
  say("Loading the engine (Python, numpy, scipy)…");
  py = await loadPyodide({ indexURL: new URL("./process/pyodide/", self.location.href).href });
  await py.loadPackage(["numpy", "scipy"]);
  say("Loading the viewer's code…");
  for (const f of PY_FILES) {
    const r = await fetch("./py/" + f);
    if (!r.ok) throw new Error("missing " + f);
    const dir = "/app/" + f.split("/").slice(0, -1).join("/");
    py.FS.mkdirTree(dir);
    py.FS.writeFile("/app/" + f, new Uint8Array(await r.arrayBuffer()));
  }
  py.runPython(GLUE);
  handle = py.globals.get("handle");
  await restore();
  postMessage({ type: "ready" });
}

// ---- kept runs (IndexedDB) -----------------------------------------------------------------------------------------------------------------
function idb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
const done = (tx) => new Promise((res, rej) => { tx.oncomplete = () => res(); tx.onerror = () => rej(tx.error); tx.onabort = () => rej(tx.error); });

async function keep(run, names) {
  try {
    const db = await idb();
    const tx = db.transaction(STORE, "readwrite");
    for (const n of names) tx.objectStore(STORE).put(py.FS.readFile("/data/" + run + "/" + n), run + "/" + n);
    await done(tx);
    db.close();
    return true;
  } catch (e) {
    return false;                                   // no space or no storage: the runs stay for this session only
  }
}
async function forget(run) {
  try {
    const db = await idb();
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).delete(IDBKeyRange.bound(run + "/", run + "/￿"));
    await done(tx);
    db.close();
  } catch (e) { /* nothing kept */ }
}
async function restore() {
  let n = 0;
  try {
    const db = await idb();
    await new Promise((resolve, reject) => {
      const req = db.transaction(STORE).objectStore(STORE).openCursor();
      req.onsuccess = () => {
        const c = req.result;
        if (!c) return resolve();
        const [run, name] = String(c.key).split("/");
        if (RUN_RE.test(run) && FRAME_RE.test(name) && n < MAX_FRAMES) {
          py.FS.mkdirTree("/data/" + run);
          py.FS.writeFile("/data/" + run + "/" + name, c.value);
          n++;
        }
        c.continue();
      };
      req.onerror = () => reject(req.error);
    });
    db.close();
  } catch (e) { /* no kept runs */ }
  if (n) { say("Restored " + n + " saved frames."); py.globals.get("refresh")(); }
}

// ---- adding data ---------------------------------------------------------------------------------------------------------------------------
function frameCount() { const f = py.globals.get("count_frames"); const n = f(); f.destroy(); return n; }
function callPy(name, ...args) { const f = py.globals.get(name); try { return f(...args); } finally { f.destroy(); } }

// loose files ({name, rel, data}): the frames among them, one run per folder named like a run, else one run for the lot
async function addFiles(files) {
  let room = MAX_FRAMES - frameCount(), skipped = 0, truncated = false;
  const groups = new Map();
  for (const f of files) {
    if (!FRAME_RE.test(f.name)) { if (f.name !== "events.log") skipped++; continue; }
    const parts = (f.rel || "").split("/").filter(Boolean);
    const folder = parts.length > 1 ? parts[parts.length - 2] : "";
    if (!groups.has(folder)) groups.set(folder, []);
    groups.get(folder).push(f);
  }
  const added = {};
  for (const [folder, list] of groups) {
    list.sort((a, b) => a.name < b.name ? -1 : 1);
    const stamp = FRAME_RE.exec(list[0].name)[1];
    let run = RUN_RE.test(folder) ? folder : "files-" + stamp;
    run = callPy("unique", run);
    py.FS.mkdirTree("/data/" + run);
    const names = [];
    for (const f of list) {
      if (room <= 0) { truncated = true; break; }
      py.FS.writeFile("/data/" + run + "/" + f.name, new Uint8Array(f.data));
      names.push(f.name);
      room--;
    }
    if (names.length) { added[run] = names.length; await keep(run, names); } else py.FS.rmdir("/data/" + run);
  }
  callPy("refresh");
  return { runs: added, skipped, truncated };
}

// ---- a zip of the instrument's output, read in place -----------------------------------------------------------------------------------------
// The zip stays a file on the device: its index (at the end) is read, then only the frames kept are read, one at a time, and unpacked in Python.
const u16 = (v, o) => v.getUint16(o, true), u32 = (v, o) => v.getUint32(o, true);
const bytesOf = async (blob, a, b) => new Uint8Array(await blob.slice(a, b).arrayBuffer());

async function zipIndex(file) {
  const size = file.size;
  if (size < 22) throw new Error("this is not a zip file");
  const tail = await bytesOf(file, Math.max(0, size - 65557), size);
  const tv = new DataView(tail.buffer);
  let e = tail.length - 22;
  while (e >= 0 && u32(tv, e) !== 0x06054b50) e--;
  if (e < 0) throw new Error("this is not a zip file, or it is damaged (no index at its end)");
  const count = u16(tv, e + 10), cdSize = u32(tv, e + 12), cdAt = u32(tv, e + 16);
  if (count === 0xFFFF || cdSize === 0xFFFFFFFF || cdAt === 0xFFFFFFFF) throw new Error("zip files over 4 GB (zip64) are not supported: zip each run separately");
  if (cdAt + cdSize > size) throw new Error("the zip is damaged (its index is out of range)");
  const cd = await bytesOf(file, cdAt, cdAt + cdSize), v = new DataView(cd.buffer), dec = new TextDecoder();
  const out = [];
  for (let p = 0, n = 0; n < count && p + 46 <= cd.length; n++) {
    if (u32(v, p) !== 0x02014b50) throw new Error("the zip is damaged (bad index entry)");
    const nameLen = u16(v, p + 28), extraLen = u16(v, p + 30), commentLen = u16(v, p + 32);
    out.push({ flags: u16(v, p + 8), method: u16(v, p + 10), crc: u32(v, p + 16), csize: u32(v, p + 20), usize: u32(v, p + 24), at: u32(v, p + 42),
               name: dec.decode(cd.subarray(p + 46, p + 46 + nameLen)).replace(/\\/g, "/") });
    p += 46 + nameLen + extraLen + commentLen;
  }
  return out;
}

async function addZip(file) {
  let skipped = 0, fresh = 0;
  const base = file.name.replace(/\.zip$/i, "");
  const fallback = RUN_RE.test(base) ? base : "zip-" + Date.now().toString(36);
  const wanted = [];
  for (const m of await zipIndex(file)) {
    if (m.name.endsWith("/")) continue;
    const parts = m.name.split("/").filter(Boolean), leaf = parts[parts.length - 1] || "";
    if (!FRAME_RE.test(leaf) || m.usize > 16 * 1024 * 1024 || (m.method !== 0 && m.method !== 8) || (m.flags & 1)) { if (leaf !== "events.log") skipped++; continue; }
    wanted.push({ m, leaf, key: parts.slice(0, -1).join("/"), folder: parts.length > 1 ? parts[parts.length - 2] : "" });
  }
  if (!wanted.length) return { runs: {}, skipped, truncated: false, left: 0, inPlace: true };
  const zid = ++zipSeq;
  zips.set(zid, file);
  const runs = new Map(), added = {};
  for (const w of wanted) {
    if (!runs.has(w.key)) {
      const name = callPy("run_name", w.folder, fallback);
      runs.set(w.key, callPy("lazy_run", name) ? name : callPy("unique", name));   // more frames of a run already open (a run split over several zips) join it
    }
    const run = runs.get(w.key), m = w.m;
    if (callPy("add_lazy", run, w.leaf, zid, m.at, m.csize, m.method, m.usize, m.crc)) { added[run] = (added[run] || 0) + 1; fresh++; }
  }
  if (!fresh) zips.delete(zid);
  callPy("refresh");
  return { runs: added, skipped, truncated: false, left: 0, inPlace: true };
}

// ---- the queue -----------------------------------------------------------------------------------------------------------------------------
const queue = [];
let running = false;

function enqueue(job) {
  const m = job.msg;
  if (m.op === "get" && m.path === "/api/preview/plane.png") {          // note the newest request of a page when it arrives, not when it is reached
    const q = m.query || {};
    if (q.cid && q.seq) newest[q.cid] = Math.max(newest[q.cid] || 0, Number(q.seq) || 0);
  }
  queue.push(job);
  if (!running) { running = true; setTimeout(pump, 0); }
}

async function pump() {
  while (queue.length) {
    const { msg } = queue.shift();
    try { await run(msg); } catch (e) { postMessage({ id: msg.id, error: String(e && e.message || e) }); }
  }
  running = false;
}

async function run(m) {
  if (!handle) throw new Error("the engine did not start");
  if (m.op === "get") {
    const q = m.query || {};
    if (m.path === "/api/preview/plane.png" && q.cid && q.seq && Number(q.seq) < (newest[q.cid] || 0)) {
      const body = new TextEncoder().encode(JSON.stringify({ ok: false, superseded: true }));
      return postMessage({ id: m.id, code: 409, body: body.buffer, ctype: "application/json; charset=utf-8", headers: [] }, [body.buffer]);
    }
    const r = handle(m.path, JSON.stringify(q));
    const [code, body, ctype, headers] = r.toJs({ create_proxies: false });
    r.destroy();
    const out = new Uint8Array(body).slice();
    return postMessage({ id: m.id, code, body: out.buffer, ctype, headers }, [out.buffer]);
  }
  if (m.op === "files") return postMessage({ id: m.id, result: await addFiles(m.files) });
  if (m.op === "zip") return postMessage({ id: m.id, result: await addZip(m.file) });
  if (m.op === "remove") {
    callPy("remove_run", m.run);
    await forget(m.run);
    return postMessage({ id: m.id, result: true });
  }
  if (m.op === "list") return postMessage({ id: m.id, result: JSON.parse(callPy("list_runs")), limit: MAX_FRAMES });
  throw new Error("unknown request " + m.op);
}

let ready = null;
onmessage = (e) => {
  if (!ready) ready = boot().catch((err) => postMessage({ type: "error", text: String(err && err.message || err) }));
  ready.then(() => enqueue({ msg: e.data }));
};
// start loading at once, before the first request
ready = boot().catch((err) => postMessage({ type: "error", text: String(err && err.message || err) }));
