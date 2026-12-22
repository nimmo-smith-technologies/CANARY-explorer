// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The web edition's counterpart of the local server: the viewer (preview.js) asks for /api/... with fetch, and this answers those calls from the
// worker (worker.js) instead of the network. Loaded before preview.js. It also gives data.js the calls for adding and removing runs.

(function () {
  const worker = new Worker("worker.js", { type: "module" });
  const pending = new Map();
  let next = 1;
  const listeners = [], progressListeners = [];
  const state = { ready: false, error: null, text: "Starting the engine…" };

  function emit() { for (const f of listeners) f(state); }
  worker.onmessage = (e) => {
    const m = e.data;
    if (m.type === "status") { state.text = m.text; emit(); return; }
    if (m.type === "progress") { for (const f of progressListeners) f(m.text); return; }
    if (m.type === "ready") { state.ready = true; state.text = "Engine ready."; emit(); return; }
    if (m.type === "error") { state.error = m.text; state.text = "The engine did not start: " + m.text; emit(); for (const p of pending.values()) p.reject(new Error(m.text)); pending.clear(); return; }
    const p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.error) p.reject(new Error(m.error)); else p.resolve(m);
  };
  worker.onerror = (e) => { state.error = e.message || "the worker failed"; state.text = "The engine did not start: " + state.error; emit(); };

  function ask(msg, transfer) {
    return new Promise((resolve, reject) => {
      const id = next++;
      pending.set(id, { resolve, reject });
      worker.postMessage(Object.assign({ id }, msg), transfer || []);
    });
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    const url = new URL(typeof input === "string" ? input : input.url, location.href);
    const at = url.pathname.indexOf("/api/");
    if (at < 0 || url.origin !== location.origin) return realFetch(input, init);
    if (url.pathname.endsWith("/api/process")) {          // the Process tab: pyopia-web is in process/ beside the page (the desktop server answers this itself)
      try {
        const r = await realFetch(new URL("process/version.json", location.href));
        return new Response(JSON.stringify({ available: r.ok, version: r.ok ? await r.json() : null }), { status: 200, headers: { "Content-Type": "application/json" } });
      } catch (exc) {
        return new Response(JSON.stringify({ available: false, version: null }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
    }
    const query = {};
    for (const [k, v] of url.searchParams) query[k] = v;
    const method = ((init && init.method) || (typeof input !== "string" && input.method) || "GET").toUpperCase();
    if (method !== "GET") return new Response(JSON.stringify({ ok: false, error: "read only" }), { status: 405, headers: { "Content-Type": "application/json" } });
    // with no run to show the viewer still asks for a plane once; nothing is shown then, and nothing is said
    if (url.pathname.endsWith("/plane.png") && query.src !== "run") return new Response(JSON.stringify({ superseded: true }), { status: 409, headers: { "Content-Type": "application/json" } });
    const r = await ask({ op: "get", path: url.pathname.slice(at), query });
    const headers = new Headers(r.headers);
    headers.set("Content-Type", r.ctype);
    return new Response(r.body, { status: r.code, headers });
  };

  window.explorerEngine = {
    state,
    onProgress(f) { progressListeners.push(f); },
    onChange(f) { listeners.push(f); f(state); },
    // files: [{name, rel, data (ArrayBuffer)}]
    addFiles(files) { return ask({ op: "files", files }, files.map((f) => f.data)).then((m) => m.result); },
    addZip(file) { return ask({ op: "zip", file }).then((m) => m.result); },
    remove(run) { return ask({ op: "remove", run }).then((m) => m.result); },
    list() { return ask({ op: "list" }).then((m) => ({ runs: m.result, limit: m.limit })); },
  };
})();
