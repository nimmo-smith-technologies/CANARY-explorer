// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
const runAux = {};          // run name -> its refractive index, station ID and note as text (from the run list)
const runN = {};            // run name -> the refractive index its frames carry (a number), if they carry one
const runOffset = {};       // run name -> the offset (mm) its frames carry, if they carry one
const runPath = {};         // run name -> the path length (mm) its frames carry, if they carry one

// The viewer of the reconstruction preview page (issue #40): one hologram, one plane at a time, on request, from a run of recorded frames.
// This file is the viewer core and is shared with the CANARY-explorer repository (see SYNC.md there): the instrument-only parts (the live camera,
// recording, auto save, the laser confirmation) are in preview-live.js, which fills in the extension points of `ext` below. Without it the
// viewer shows recorded runs only. A change to this file is made in the CANARY repository.
// One request is in flight at a time; the newest settings are sent when it comes back. While the view is
// moving (and always for the live camera) the image is asked for at low resolution (the hologram binned 2 x 2 before processing) and the
// sharp image follows once it has been still for SETTLE_MS. common.js (loaded first) has $ and brand().

// Extension points, all optional; the instrument's preview-live.js sets them before the viewer starts (on DOMContentLoaded).
//   skipRender()               true: nothing is requested now (the live camera is not running)
//   ignoreError(q, body)       true: a 409 answer to this request is not reported
//   lowRes()                   true: always ask for the half-size reconstruction (the live camera)
//   blocked(message)           the camera is in use by something else: show it (called with the message)
//   paint()                    draw more on the canvas, after the image and its labels
//   saveTag(q)                 extra parts for the name of a saved view (an array of strings)
//   updateControls()           show and hide application-specific controls for the current source
//   sourceIndex()              the refractive index that the current source carries, or undefined to leave it to the viewer
//   sourceOffset()             the offset (mm) that the current source carries, or undefined to leave it to the viewer
//   sourcePath()               the path length (mm) that the current source carries, or undefined to leave it to the viewer
//   addSources(select)         add application-specific entries to the source list (before the runs)
//   preferSource(options, keep)  the entry to select after the list is rebuilt (the values of the options and the one chosen before)
//   leaveSource(next)          called (and awaited) before another source is chosen
//   chooseSource(value)        called (and awaited) with the chosen entry's value: return true if it handled it
//   afterSource()              called when a source has been chosen
//   checkInfo(info)            called with the page's information from the server: return false to stop the viewer
//   initBlocked(info)          called after the viewer has been set up, when the server says the camera is in use
//   started()                  called when the viewer is running
const ext = {};
const cv = $("cv");
const ctx = cv.getContext("2d");
const SETTLE_MS = 150;
const CFG_KEY = "canary.preview.cfg";
const CFG_FIELDS = { pixel_um: "pix", wavelength_nm: "wl", n: "nidx", offset_mm: "offset", zmin: "zmin", zmax: "zmax", zstep: "zstep", zero_width: "zwid", zero_keep: "zkeep" };
const CFG_LIMITS = { pixel_um: [0.5, 50], wavelength_nm: [200, 1500], n: [1, 2], offset_mm: [0, 1000], zmin: [-1000, 2000],
                     zmax: [-1000, 2000], zstep: [0.1, 1000], zero_width: [0, 200], zero_keep: [0, 1] };
// this connection's id: the server drops a request once a newer one from the same connection has arrived, and the live
// camera belongs to one connection. It is kept for the tab, so a reload is the same connection.
let cid = null;
try { cid = sessionStorage.getItem("canary.preview.cid"); } catch (e) { /* none */ }
if (!cid) {
  cid = Math.random().toString(36).slice(2, 10) + Math.random().toString(36).slice(2, 6);
  try { sessionStorage.setItem("canary.preview.cid", cid); } catch (e) { /* not kept */ }
}

let info = null, W = 1280, H = 720, cfg = {};
let src = { kind: "none" };  // or { kind: "run", run, count, index }; an application with other kinds of source (the instrument's live camera) sets them through ext
let viewMode = "raw";  // raw (the camera's own image, quick to open) or preview (the reconstruction)
const view = { x: 0, y: 0, zoom: 1 };  // top-left of the visible region and the zoom, in full-size pixels
let cur = null;  // the image on screen: bitmap, region, depth, name and the request that made it
let last = { lo: 0, hi: 1 };  // the signal limits the server used for the last image
let locked = false, lim = null;
// The request number must keep rising across page loads: the server remembers the newest number seen for this connection id (kept in
// sessionStorage, so the live camera stays this tab's across pages) and drops any lower one as superseded. Starting from the clock
// instead of 0 means a page reloaded after another page (status, data) is not mistaken for an older request and shown black.
let draft = false, settleTimer = null, seq = Date.now(), busy = false, pending = false, ready = false;

const dpr = () => window.devicePixelRatio || 1;
const wait = (on) => document.documentElement.classList.toggle("wait", on);

function note(text) {
  const el = $("pvnote");
  el.textContent = text || "";
  el.hidden = !text;
}

// ---- settings kept on this device -------------------------------------------------------------------------------
function loadCfg(defaults) {
  cfg = Object.assign({}, defaults);
  try {
    const saved = JSON.parse(localStorage.getItem(CFG_KEY) || "{}");
    for (const k of Object.keys(CFG_FIELDS)) {
      const [lo, hi] = CFG_LIMITS[k];
      if (typeof saved[k] === "number" && saved[k] >= lo && saved[k] <= hi) cfg[k] = saved[k];
    }
  } catch (e) { /* defaults */ }
}
function saveCfg() { try { localStorage.setItem(CFG_KEY, JSON.stringify(cfg)); } catch (e) { /* not kept */ } }
function showCfg() { for (const [k, id] of Object.entries(CFG_FIELDS)) $(id).value = cfg[k]; }

function zrange() {
  const z = $("z");
  z.min = cfg.zmin;
  z.max = cfg.zmax;
  z.step = cfg.zstep;
}
function setZ(z) {
  $("z").value = z;
  $("zv").textContent = (+z).toFixed(2);
}

// ---- the request ------------------------------------------------------------------------------------------------
function region() {
  const w = Math.min(W, Math.round(W / view.zoom)), h = Math.min(H, Math.round(w * H / W));
  view.x = Math.max(0, Math.min(W - w, view.x));
  view.y = Math.max(0, Math.min(H - h, view.y));
  return { x: Math.round(view.x), y: Math.round(view.y), w, h };
}

function params() {
  const r = region();
  let ds = Math.max(1, Math.floor(r.w / cv.width));
  const low = viewMode === "preview" && (draft || (ext.lowRes && ext.lowRes()));   // the half-size reconstruction keeps up with a live source
  if (low) ds = Math.max(2, ds * 2);
  const q = new URLSearchParams({
    src: src.kind, view: viewMode, bg: 1, bgop: "sub", z: $("z").value, x: r.x, y: r.y, w: r.w - r.w % ds, h: r.h - r.h % ds, ds, proc: low ? 2 : 1,
    mode: locked && lim ? "static" : "auto", clip: $("clip").value, gamma: $("gamma").value, inv: $("inv").checked ? 1 : 0,
    pixel_um: cfg.pixel_um, wavelength_nm: cfg.wavelength_nm, n: cfg.n, offset_mm: cfg.offset_mm,
    zero_width: cfg.zero_width, zero_keep: cfg.zero_keep,
  });
  if (src.kind === "run") { q.set("run", src.run); q.set("index", src.index); }
  const bgv = $("bgsel").value;      // a background made from frames of the run (the live camera has its own)
  if (src.kind === "run" && bgv !== "none") {
    q.set("bgmode", bgv);
    q.set("bgn", $("bgn").value);
  }
  if (locked && lim) { q.set("lo", lim.lo); q.set("hi", lim.hi); }
  return { q, r, ds, low };
}

async function errorText(resp) {
  try { return (await resp.json()).error || `HTTP ${resp.status}`; } catch (e) { return `HTTP ${resp.status}`; }
}

async function render() {
  if (!ready || !cv.clientWidth) return;
  if (ext.skipRender && ext.skipRender()) return;
  sizeCanvas();
  const { q, r, ds, low } = params();
  q.set("seq", ++seq);
  q.set("cid", cid);
  const resp = await fetch("/api/preview/plane.png?" + q);
  if (resp.status === 409) {
    const body = await resp.json().catch(() => ({}));
    if (body.superseded) return;
    if (ext.ignoreError && ext.ignoreError(q, body)) return;
    const err = new Error(body.error || "the preview is not available now");
    err.blocked = !body.error || /camera is in use/.test(body.error);
    throw err;
  }
  if (!resp.ok) throw new Error(await errorText(resp));
  const bmp = await createImageBitmap(await resp.blob());
  if (q.get("src") !== src.kind) return;   // the source was changed while this was on its way: its image is not wanted now
  last = { lo: +resp.headers.get("X-Lo"), hi: +resp.headers.get("X-Hi") };
  const hnum = (h) => (resp.headers.get(h) === null ? null : +resp.headers.get(h));   // optional headers: the server may not send them
  cur = { bmp, r, ds, low, z: +q.get("z"), q, name: resp.headers.get("X-Source") || "preview",
          view: resp.headers.get("X-View") || "preview", frame: +resp.headers.get("X-Frame") || 0,
          sens: { p: hnum("X-Pressure-Dbar"), t: hnum("X-Temperature-C") },
          bg: resp.headers.get("X-Background"), bgwarn: resp.headers.get("X-Background-Warn") };
  showAux();
  paint();
  note("");
}

function schedule() {
  wait(true);
  if (busy) { pending = true; return; }
  busy = true;
  render().catch((e) => { if (e.blocked && ext.blocked) ext.blocked(e.message); else note(e.message); }).finally(() => {
    busy = false;
    if (pending) { pending = false; schedule(); } else if (!draft) wait(false);
  });
}

// a change that is likely to keep going (slider, pan, zoom, frame): low resolution until it stops
function touch() {
  if (viewMode === "preview") {
    draft = true;
    wait(true);
    clearTimeout(settleTimer);
    settleTimer = setTimeout(() => { draft = false; schedule(); }, SETTLE_MS);
  }
  schedule();
}

// ---- drawing ------------------------------------------------------------------------------------------------------
function sizeCanvas() {
  const w = Math.round(cv.clientWidth * dpr()), h = Math.round(w * H / W);
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
}
function blank() {   // nothing to show: the live camera is not running
  cur = null;
  showProbe();
  sizeCanvas();
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, cv.width, cv.height);
}

function niceLength(umPerPx, maxPx) {
  let best = 1;
  for (const l of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]) if (l / umPerPx <= maxPx) best = l;
  return best;
}
const lengthText = (um) => (um >= 1000 ? `${um / 1000} mm` : `${um} µm`);

function text(t, x, y) { ctx.strokeText(t, x, y); ctx.fillText(t, x, y); }
function outlined(dark) {
  const s = dpr();
  ctx.fillStyle = dark ? "#000" : "#fff";
  ctx.strokeStyle = dark ? "#fff" : "#000";
  ctx.lineWidth = 3 * s;
  ctx.font = `${13 * s}px system-ui`;
}

function drawGrid(r, dark) {  // fixed to the window: the hologram moves beneath it
  const um = cfg.pixel_um * r.w / cv.width, spacing = niceLength(um, cv.width * 0.15), step = spacing / um, s = dpr();
  ctx.save();
  ctx.lineWidth = s;
  ctx.setLineDash([6 * s, 6 * s]);
  ctx.strokeStyle = dark ? "rgba(0,70,200,0.7)" : "rgba(255,210,0,0.75)";
  ctx.beginPath();
  for (let u = 0; u < cv.width; u += step) { ctx.moveTo(Math.round(u) + 0.5, 0); ctx.lineTo(Math.round(u) + 0.5, cv.height); }
  for (let v = 0; v < cv.height; v += step) { ctx.moveTo(0, Math.round(v) + 0.5); ctx.lineTo(cv.width, Math.round(v) + 0.5); }
  ctx.stroke();
  ctx.restore();
  return spacing;
}

// The raw view: the server marks saturated pixels (or blocks with one) 255, a value the camera never gives; they are drawn red here, and the
// grey levels of the rest are kept for the readout under the pointer. Returns the percentage of saturated pixels shown.
function markSaturated() {
  const img = ctx.getImageData(0, 0, cv.width, cv.height), d = img.data;
  const gray = new Uint8Array(cv.width * cv.height);
  let sat = 0;
  for (let i = 0, j = 0; i < d.length; i += 4, j++) {
    const v = d[i];
    gray[j] = v;
    if (v >= 250) { d[i + 1] = 0; d[i + 2] = 0; sat++; }
  }
  ctx.putImageData(img, 0, 0);
  cur.gray = gray;
  return 100 * sat / gray.length;
}

// the intensity under the pointer in the raw view (x, y in sensor pixels as seen from the camera end, and the camera's level 0 to 225)
let probePos = null;
function showProbe() {
  const el = $("probe");
  if (!probePos || !cur || cur.view !== "raw" || !cur.gray) { el.textContent = ""; return; }
  const cx = Math.floor(probePos.x * cv.width / cv.clientWidth), cy = Math.floor(probePos.y * cv.height / cv.clientHeight);
  if (cx < 0 || cy < 0 || cx >= cv.width || cy >= cv.height) { el.textContent = ""; return; }
  const v = cur.gray[cy * cv.width + cx], r = cur.r;
  const px = Math.floor(r.x + (cx + 0.5) * r.w / cv.width), py = Math.floor(r.y + (cy + 0.5) * r.h / cv.height);
  el.textContent = `x ${px}  y ${py}  level ${v >= 250 ? "saturated" : v}${cur.ds > 1 ? ` (mean of ${cur.ds} x ${cur.ds} pixels)` : ""}`;
}
cv.addEventListener("pointermove", (e) => {
  probePos = { x: e.offsetX, y: e.offsetY };
  showProbe();
  if (measuring && cur && meas.a && !meas.b && !pointers.size) { meas.hover = toSensor(e.offsetX, e.offsetY); requestMeasurePaint(); }   // the line follows the pointer until the second click
});
cv.addEventListener("pointerleave", () => { probePos = null; showProbe(); });

// ---- measure tool: two clicks give a line and its length. The points are kept in sensor pixels (the image's own pixel grid), so the line stays on the
// same features when the view is panned or zoomed, and is drawn in paint(), so a saved view carries it.
let measuring = false;
let meas = { a: null, b: null, hover: null };
const MEASURE_COLOUR = "#ff2bd6";        // magenta: distinct from the grey image and its white, black and saturated-red marks
const toSensor = (ox, oy) => {
  const r = cur.r;
  return { x: r.x + (ox * cv.width / cv.clientWidth) * r.w / cv.width, y: r.y + (oy * cv.height / cv.clientHeight) * r.h / cv.height };
};
const toCanvas = (p) => ({ x: (p.x - cur.r.x) * cv.width / cur.r.w, y: (p.y - cur.r.y) * cv.height / cur.r.h });
const measureUm = (a, b) => Math.hypot(b.x - a.x, b.y - a.y) * cfg.pixel_um;
function measureText(um) { return um >= 1000 ? `${(um / 1000).toFixed(3)} mm` : `${um.toFixed(um < 100 ? 1 : 0)} µm`; }
function drawMeasure() {
  const a = meas.a, b = meas.b || meas.hover;
  if (!measuring || !a) return;
  const s = dpr(), A = toCanvas(a);
  ctx.save();
  ctx.lineCap = "round";
  const mark = (P) => { ctx.beginPath(); ctx.arc(P.x, P.y, 4 * s, 0, 2 * Math.PI); ctx.stroke(); };
  const end = b ? toCanvas(b) : null;
  for (const pass of [0, 1]) {            // a dark outline first, then the colour, so the line shows on light and dark backgrounds alike
    ctx.strokeStyle = pass ? MEASURE_COLOUR : "#000";
    ctx.lineWidth = (pass ? 2 : 5) * s;
    if (end) { ctx.beginPath(); ctx.moveTo(A.x, A.y); ctx.lineTo(end.x, end.y); ctx.stroke(); }
    mark(A);
    if (end) mark(end);
  }
  if (end) {
    const um = measureUm(a, b), mx = (A.x + end.x) / 2, my = (A.y + end.y) / 2;
    let nx = -(end.y - A.y), ny = end.x - A.x;           // beside the line: the side that is higher on the screen
    const n = Math.hypot(nx, ny) || 1;
    nx /= n; ny /= n;
    if (ny > 0) { nx = -nx; ny = -ny; }
    ctx.font = `bold ${15 * s}px system-ui`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineWidth = 4 * s;
    ctx.strokeStyle = "#000";
    ctx.fillStyle = MEASURE_COLOUR;
    const tx = Math.max(40 * s, Math.min(cv.width - 40 * s, mx + nx * 22 * s)), ty = Math.max(12 * s, Math.min(cv.height - 12 * s, my + ny * 22 * s));
    ctx.strokeText(measureText(um), tx, ty);
    ctx.fillText(measureText(um), tx, ty);
  }
  ctx.restore();
}
let measurePaintQueued = false;
const requestMeasurePaint = () => {            // a mouse move can arrive faster than the image can be redrawn
  if (measurePaintQueued) return;
  measurePaintQueued = true;
  requestAnimationFrame(() => { measurePaintQueued = false; paint(); });
};
function setMeasuring(on) {
  measuring = on;
  meas = { a: null, b: null, hover: null };
  $("measure").classList.toggle("on", on);
  cv.classList.toggle("measuring", on);
  paint();
}
$("measure").onclick = () => setMeasuring(!measuring);
function measureClick(ox, oy) {                 // a click (not a drag) on the image while measuring
  if (!measuring || !cur) return;
  const p = toSensor(ox, oy);
  if (!meas.a || meas.b) meas = { a: p, b: null, hover: null };       // the first point, or a new line after a finished one
  else { meas.b = p; meas.hover = null; }
  paint();
}

function paint() {
  if (!cur) return;
  const s = dpr(), m = 14 * s, dark = $("inv").checked, r = cur.r;
  ctx.imageSmoothingEnabled = cur.ds > 1;
  ctx.drawImage(cur.bmp, 0, 0, cv.width, cv.height);
  const satPct = cur.view === "raw" ? markSaturated() : null;
  ctx.save();
  outlined(dark);
  const um = cfg.pixel_um * r.w / cv.width, bar = niceLength(um, cv.width * 0.25), px = bar / um;
  ctx.fillRect(m, cv.height - m - 5 * s, px, 5 * s);
  text(lengthText(bar), m, cv.height - m - 9 * s);
  if ($("grid").checked) { const sp = drawGrid(r, dark); outlined(dark); text("grid " + lengthText(sp), m, m + 10 * s); }
  ctx.textAlign = "right";
  const lines = [cur.name];
  if (cur.view === "preview") lines.push(`z ${cur.z.toFixed(2)} mm`, cur.low ? "low res" : "full res");
  else lines.push("raw image", `${satPct.toFixed(1)} % saturated`);
  if (cur.frame) lines.push(`frame ${cur.frame}`);
  lines.forEach((t, i) => text(t, cv.width - m, m + (10 + 18 * i) * s));
  ctx.restore();
  if (ext.paint) ext.paint();
  drawMeasure();
  showProbe();
}

// ---- save: exactly the view on screen ------------------------------------------------------------------------
function saveName() {
  const c = cur.r, q = cur.q, u = cfg.pixel_um;
  const stem = cur.name.replace(/[^A-Za-z0-9._-]/g, "_");
  const display = [q.get("mode") === "static" ? "L" + (+q.get("hi")).toPrecision(2) : "A" + (+q.get("clip")).toFixed(1),
                   "g" + (+q.get("gamma")).toFixed(2), q.get("inv") === "1" ? "dark" : "light"];
  // raw: just the camera's pixels; preview: the display settings, depth and resolution too
  const code = cur.view === "raw" ? ["raw"] : (ext.saveTag ? ext.saveTag(q) : []).concat(display);
  if ($("grid").checked) code.push("grid");
  const depth = cur.view === "preview" ? `_z${cur.z.toFixed(2)}mm` : "";
  return `preview_${stem}_x${Math.round((c.x + c.w / 2) * u)}um_y${Math.round((c.y + c.h / 2) * u)}um${depth}_` +
         `w${Math.round(c.w * u)}um_${cur.view === "preview" ? (cur.low ? "low" : "full") + "_" : ""}${code.join("_")}.png`;
}
$("savev").onclick = () => {
  if (!cur) return;
  const name = saveName();
  cv.toBlob((b) => { const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = name; a.click(); });
};

// ---- controls ---------------------------------------------------------------------------------------------------------
// The line under the image: the run's auxiliary data, then the external temperature and pressure recorded with the frame shown (when it has them).
function showAux() {
  const parts = [src.kind === "run" ? runAux[src.run] || "" : ""];
  const shown = cur && cur.q && cur.q.get("src") === src.kind && (src.kind !== "run" || cur.q.get("run") === src.run);   // not the previous source's
  if (shown && cur.sens) {
    if (cur.sens.t != null) parts.push(`External temperature: ${cur.sens.t.toFixed(2)} °C`);
    if (cur.sens.p != null) parts.push(`External pressure: ${cur.sens.p.toFixed(3)} dbar`);
  }
  if (shown && cur.bg) parts.push(`Background: ${cur.bg}`);
  if (shown && cur.bgwarn) parts.push(`Background warning: ${cur.bgwarn}`);
  const el = $("auxline");
  el.textContent = parts.filter(Boolean).join(" · ");
  el.hidden = !el.textContent;
}
function setOff(el, off) {
  el.classList.toggle("off", off);
  el.querySelectorAll("input,button,select").forEach((e) => { e.disabled = off; });
}
// which controls apply: raw shows the camera's pixels only; preview has everything
function updateControls() {
  const pre = viewMode === "preview", raw = viewMode === "raw";
  for (const [id, m] of [["vraw", "raw"], ["vpre", "preview"]]) $(id).classList.toggle("on", viewMode === m);
  $("bauto").classList.toggle("on", !locked);
  $("block").classList.toggle("on", locked);
  setOff($("zrow"), !pre);
  setOff($("gcontrast"), raw);
  setOff($("gclip"), raw || locked);   // clip belongs to auto contrast; gamma applies to both
  setOff($("ggamma"), raw);
  $("inv").disabled = raw;
  $("linv").classList.toggle("off", raw);
  $("dr").classList.toggle("off", !pre);
  $("dr").querySelectorAll("input,button").forEach((e) => { e.disabled = !pre; });
  const frames = src.kind === "run" && src.count > 1;   // the frame slider is for runs with more than one frame
  setOff($("framebox"), !frames);
  setOff($("bgbox"), src.kind !== "run");     // a background made from the run corrects stored frames, raw or reconstructed
  showAux();
  if (src.kind === "run") {
    $("frame").max = Math.max(0, src.count - 1);
    $("frame").value = src.index;
    $("framev").textContent = `${src.index + 1} / ${src.count.toLocaleString()}`;
  } else {
    $("framev").textContent = "";
  }
  if (ext.updateControls) ext.updateControls();
}
const modeButtons = updateControls;
function setView(mode) {
  viewMode = mode;
  draft = false;
  updateControls();
  schedule();
}
$("vraw").onclick = () => setView("raw");
$("vpre").onclick = () => setView("preview");
$("bauto").onclick = () => { locked = false; modeButtons(); schedule(); };
$("block").onclick = () => {          // freeze the range of the image now showing (a second press while locked changes nothing: press auto first)
  if (locked || !cur) return;
  lim = { lo: last.lo, hi: last.hi };
  locked = true;
  modeButtons();
  schedule();
};
$("z").oninput = () => { setZ($("z").value); touch(); };
$("inv").onchange = schedule;
$("grid").onchange = paint;
$("clip").oninput = () => { $("clipv").textContent = (+$("clip").value).toFixed(1) + "%"; schedule(); };
$("gamma").oninput = () => { $("gamv").textContent = (+$("gamma").value).toFixed(2); schedule(); };

// reconstruction settings
for (const [key, id] of Object.entries(CFG_FIELDS)) {
  $(id).onchange = () => {
    const v = parseFloat($(id).value), [lo, hi] = CFG_LIMITS[key];
    cfg[key] = isNaN(v) ? cfg[key] : Math.min(hi, Math.max(lo, key === "zstep" ? Math.round(v * 100) / 100 : key === "zero_width" ? Math.round(v) : v));
    $(id).value = cfg[key];
    saveCfg();
    zrange();
    schedule();
  };
}
$("cfgreset").onclick = () => { loadCfgDefaults(); };
// the refractive index recorded with the image source (a run's frames, or the Config page's setting for the live camera) replaces the one in the
// reconstruction settings whenever the source is chosen, and with the defaults button; typing a value there overrides it until then
function sourceIndex() {
  if (src.kind === "run") return runN[src.run];
  const n = ext.sourceIndex && ext.sourceIndex();
  return n === undefined ? null : n;
}
// the path length (the spine's gap) recorded with the source is the deepest plane: the depth slider goes down to it
function sourcePath() {
  if (src.kind === "run") return runPath[src.run];
  const pl = ext.sourcePath && ext.sourcePath();
  return pl === undefined ? null : pl;
}
function sourceOffset() {
  if (src.kind === "run") return runOffset[src.run];
  const o = ext.sourceOffset && ext.sourceOffset();
  return o === undefined ? null : o;
}
function takeIndex() {
  const n = sourceIndex();
  if (typeof n === "number" && n >= 1 && n <= 2) { cfg.n = n; showCfg(); }
  else if (src.kind === "run") { cfg.n = info.defaults.n; showCfg(); }       // frames from before the index was recorded: the default, not the last run's
  const pl = sourcePath();
  if (typeof pl === "number" && pl >= CFG_LIMITS.zmax[0] && pl <= CFG_LIMITS.zmax[1]) cfg.zmax = pl;
  else if (src.kind === "run") cfg.zmax = info.defaults.zmax;                // frames from before the path length was recorded: the default
  const off = sourceOffset();
  if (typeof off === "number" && off >= CFG_LIMITS.offset_mm[0] && off <= CFG_LIMITS.offset_mm[1]) cfg.offset_mm = off;
  else if (src.kind === "run" || off === null) cfg.offset_mm = info.defaults.offset_mm;     // not measured when the frames were taken: the default
  showCfg();
  zrange();
  if (+$("z").value > cfg.zmax) setZ(cfg.zmax);
}
function loadCfgDefaults() {
  cfg = Object.assign({}, info.defaults);
  takeIndex();
  saveCfg();
  showCfg();
  zrange();
  schedule();
}

// the arrow buttons: one step per press, repeating while held (and always stopping when the finger or mouse is released
// anywhere, or the touch is cancelled)
function nudge(id, dir) {
  const el = $(id);
  if (el.disabled) return;
  const step = id === "z" ? cfg.zstep : +el.step || 1;
  const v = Math.min(+el.max, Math.max(+el.min, +el.value + dir * step));
  el.value = v.toFixed(Math.max((String(step).split(".")[1] || "").length, step >= 1 ? 0 : 2));
  el.dispatchEvent(new Event("input"));
}
const holds = new Set();
const releaseAll = () => { holds.forEach((f) => f()); holds.clear(); };
for (const ev of ["pointerup", "pointercancel", "touchend", "touchcancel", "contextmenu"]) document.addEventListener(ev, releaseAll, true);
window.addEventListener("blur", releaseAll);
document.addEventListener("visibilitychange", releaseAll);
document.querySelectorAll(".nb").forEach((b) => {
  let delay = null, timer = null, n = 0;
  const stop = () => { clearTimeout(delay); clearInterval(timer); delay = timer = null; };
  const go = () => { if (b.disabled || ++n > 400) { stop(); return; } nudge(b.dataset.t, +b.dataset.d); };
  b.onpointerdown = (e) => {
    e.preventDefault();
    stop();
    n = 0;
    go();
    delay = setTimeout(() => { timer = setInterval(go, 110); }, 350);
    holds.add(stop);
  };
  b.oncontextmenu = (e) => e.preventDefault();
  for (const ev of ["pointerup", "pointerleave", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, stop);
});

// zoom and pan: wheel, buttons, one-finger drag and two-finger pinch
function zoomAt(factor, mx, my) {
  const r = region(), fx = mx / cv.clientWidth, fy = my / cv.clientHeight;
  const px = view.x + fx * r.w, py = view.y + fy * r.h;
  view.zoom = Math.max(1, Math.min(32, view.zoom * factor));
  const n = region();
  view.x = px - fx * n.w;
  view.y = py - fy * n.h;
  touch();
}
function panBy(dx, dy) {
  const k = region().w / cv.clientWidth;
  view.x -= dx * k;
  view.y -= dy * k;
  touch();
}
cv.onwheel = (e) => { e.preventDefault(); zoomAt(e.deltaY < 0 ? 1.25 : 0.8, e.offsetX, e.offsetY); };
$("zin").onclick = () => zoomAt(1.5, cv.clientWidth / 2, cv.clientHeight / 2);
$("zout").onclick = () => zoomAt(1 / 1.5, cv.clientWidth / 2, cv.clientHeight / 2);
$("zfit").onclick = () => { view.zoom = 1; view.x = view.y = 0; touch(); };
const pointers = new Map();
let pinch = null;
const two = () => {
  const [a, b] = [...pointers.values()];
  return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2 };
};
let downAt = null;             // where a single pointer went down, to tell a click from a drag
cv.onpointerdown = (e) => {
  try { cv.setPointerCapture(e.pointerId); } catch (err) { /* not an active pointer */ }
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  pinch = pointers.size === 2 ? two() : null;
  downAt = pointers.size === 1 ? { x: e.clientX, y: e.clientY, moved: false } : null;
};
cv.onpointermove = (e) => {
  const p = pointers.get(e.pointerId);
  if (!p) return;
  const n = { x: e.clientX, y: e.clientY };
  if (pointers.size === 1) {
    if (downAt && Math.hypot(n.x - downAt.x, n.y - downAt.y) > 6) downAt.moved = true;
    pointers.set(e.pointerId, n);
    if (!measuring || (downAt && downAt.moved)) panBy(n.x - p.x, n.y - p.y);       // while measuring, only a drag pans; a click places a point
  } else if (pointers.size === 2 && pinch) {
    pointers.set(e.pointerId, n);
    const t = two(), rc = cv.getBoundingClientRect();
    zoomAt(t.d / pinch.d, pinch.mx - rc.left, pinch.my - rc.top);
    panBy(t.mx - pinch.mx, t.my - pinch.my);
    pinch = t;
  }
};
const lift = (e) => { pointers.delete(e.pointerId); pinch = null; };
cv.onpointerup = (e) => {
  const click = e.type === "pointerup" && downAt && !downAt.moved && pointers.size === 1 && pointers.has(e.pointerId);
  lift(e);
  if (click) measureClick(e.offsetX, e.offsetY);
  downAt = null;
};
cv.onpointercancel = lift;
window.addEventListener("resize", schedule);

// ---- the image source -------------------------------------------------------------------------------------------
$("frame").oninput = () => {
  src.index = +$("frame").value;
  updateControls();
  touch();
};
async function chooseSource() {
  const v = $("src").value;
  if (ext.leaveSource) await ext.leaveSource(v);
  if (!(ext.chooseSource && await ext.chooseSource(v))) {
    if (!v.startsWith("run:")) {                          // nothing to show: no run in the list
      src = { kind: "none" };
      blank();
    } else {
      const run = v.slice(4);
      const r = await fetch("/api/preview/frame?run=" + encodeURIComponent(run));
      if (!r.ok) { note(await errorText(r)); return; }
      src = { kind: "run", run, count: (await r.json()).count, index: 0 };
    }
  }
  takeIndex();
  if (measuring) setMeasuring(true);      // a new source: the line goes, the tool stays on
  updateControls();
  if (ext.afterSource) ext.afterSource();
  schedule();
}
$("src").onchange = chooseSource;
$("bgsel").onchange = schedule;
$("bgn").onchange = () => {
  const v = Math.round(+$("bgn").value);
  $("bgn").value = Math.min(30, Math.max(2, isNaN(v) ? 10 : v));
  schedule();
};

async function loadRuns() {
  const sel = $("src");
  const keep = sel.value;
  sel.replaceChildren();
  if (ext.addSources) ext.addSources(sel);
  try {
    const r = await fetch("/api/runs", { cache: "no-store" });
    if (r.ok) {
      for (const run of (await r.json()).runs) {
        if (!run.frames) continue;
        runAux[run.name] = auxText(run.aux);
        runN[run.name] = run.aux ? run.aux.refractive_index : null;
        runPath[run.name] = run.aux ? run.aux.path_length_mm : null;
        runOffset[run.name] = run.aux ? run.aux.offset_mm : null;
        const o = document.createElement("option");
        o.value = "run:" + run.name;
        o.textContent = `${run.name} (${run.frames.toLocaleString()} frames)`;
        sel.append(o);
      }
    }
  } catch (e) { /* the list is only a convenience */ }
  const options = [...sel.options].map((o) => o.value);
  sel.value = ext.preferSource ? ext.preferSource(options, keep) : options.includes(keep) ? keep : (options[0] || "");
}

// ---- remembered open and closed sections --------------------------------------------------------------------------
for (const id of ["dd", "dr"]) {
  const d = $(id);
  try { if (localStorage.getItem("canary.preview." + id) === "1") d.open = true; } catch (e) { /* default */ }
  d.addEventListener("toggle", () => { try { localStorage.setItem("canary.preview." + id, d.open ? "1" : "0"); } catch (e) { /* not kept */ } });
}

async function init() {
  brand("preview");
  try {
    const r = await fetch("/api/preview/info?cid=" + cid, { cache: "no-store" });
    info = await r.json();
  } catch (e) {
    note("The server did not answer. Reload the page to try again.");
    return;
  }
  if (!info.available) {
    note(info.reason + ". The rest of the web interface is not affected.");
    for (const b of document.querySelectorAll("button,input,select")) b.disabled = true;
    return;
  }
  if (ext.checkInfo && ext.checkInfo(info) === false) return;
  W = info.frame.width;
  H = info.frame.height;
  loadCfg(info.defaults);
  showCfg();
  zrange();
  setZ((cfg.zmin + cfg.zmax) / 2);
  await loadRuns();
  modeButtons();
  ready = true;
  if (info.busy && ext.initBlocked) ext.initBlocked(info);
  await chooseSource();
  if (ext.started) ext.started();
}
// after all the page's scripts have run, so that an extension file has filled in `ext`
document.addEventListener("DOMContentLoaded", init);
