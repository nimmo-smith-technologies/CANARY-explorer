// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The saved copy of the web edition. Every file of the site is saved in a cache of its own, and one entry in "explorer-meta" names the cache that
// answers requests (the active one). A new version, and the Refresh download button, build a complete cache first and switch to it only when every
// file is saved, so a failed or interrupted download leaves the working copy as it was.
const VERSION = "__VERSION__";
const FILES = __FILES__;
const PREFIX = "explorer-";
const META = "explorer-meta";

async function meta(key) { const c = await caches.open(META); const r = await c.match(key); return r ? r.text() : null; }
async function setMeta(key, value) { const c = await caches.open(META); await c.put(key, new Response(value)); }
async function tell(m) { for (const c of await self.clients.matchAll({ includeUncontrolled: true })) c.postMessage(m); }

// every file of the site into a new cache, four at a time; the cache is deleted again if any file fails
async function fill() {
  const name = PREFIX + VERSION + "-" + Date.now();
  const cache = await caches.open(name);
  let done = 0, next = 0, failure = null;
  const total = FILES.length;
  async function worker() {
    while (!failure && next < total) {
      const f = FILES[next++];
      try { await cache.add(new Request(f, { cache: "reload" })); await tell({ type: "progress", done: ++done, total }); }
      catch (e) { failure = e; }
    }
  }
  await Promise.all([worker(), worker(), worker(), worker()]);
  if (failure) { await caches.delete(name); throw failure; }
  return name;
}

async function activate(name) {
  await setMeta("active", name);
  await setMeta("version", VERSION);
  await setMeta("saved", new Date().toISOString());
  for (const k of await caches.keys()) if (k.startsWith(PREFIX) && k !== META && k !== name) await caches.delete(k);
  const c = await caches.open(META);
  await c.delete("pending");
}

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    try {
      const name = await fill();
      await setMeta("pending", name);
      if (!(await meta("active"))) { await activate(name); self.skipWaiting(); }      // the first copy is used at once
      else await tell({ type: "update-ready" });                                       // a newer one waits until the page asks for it
    } catch (e) {
      await tell({ type: "error", text: String((e && e.message) || e) });
      throw e;
    }
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    // a newer copy that was saved while an older one was in use becomes the active one as soon as no page uses the older (the worker only activates then)
    const pending = await meta("pending");
    if (pending && await caches.has(pending)) await activate(pending);
    await self.clients.claim(); await tell({ type: "active", version: VERSION });
  })());
});

self.addEventListener("message", (event) => {
  const m = event.data || {};
  event.waitUntil((async () => {
    if (m.type === "use-pending") {
      const name = await meta("pending");
      if (name) await activate(name);
      self.skipWaiting();
    } else if (m.type === "refresh") {
      try { await activate(await fill()); await tell({ type: "refreshed" }); }
      catch (e) { await tell({ type: "error", text: "The saved copy was not changed: " + String((e && e.message) || e) }); }
    } else if (m.type === "verify") {
      const name = await meta("active");
      let missing = FILES.length;
      if (name) {
        const cache = await caches.open(name);
        missing = 0;
        for (const f of FILES) if (!(await cache.match(f, { ignoreSearch: true }))) missing++;
      }
      await tell({ type: "verified", missing, total: FILES.length, saved: await meta("saved"), version: await meta("version"), running: VERSION });
    }
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET" || new URL(req.url).origin !== self.location.origin) return;
  event.respondWith((async () => {
    const name = await meta("active");
    if (name) {
      const cache = await caches.open(name);
      let hit = await cache.match(req, { ignoreSearch: true });
      if (!hit) {                                                                       // a folder address: the page inside it
        const u = new URL(req.url);
        if (u.pathname.endsWith("/")) hit = await cache.match(u.origin + u.pathname + "index.html");
      }
      if (hit) return hit;
      if (req.mode === "navigate") { const home = await cache.match("index.html"); if (home) return home; }
    }
    return fetch(req);
  })());
});
