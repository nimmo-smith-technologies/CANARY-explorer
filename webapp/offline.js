// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The saved (offline) copy: registers the service worker where the address is secure (https or localhost), shows whether the copy is ready, and
// has the Refresh download and Update now buttons. On a plain http address there is no saved copy, and the page says so.

(function () {
  const text = $("offline-status"), refreshBtn = $("refresh-download"), updateBtn = $("update-now"), bar = $("offline-progress");

  if (!window.isSecureContext || !("serviceWorker" in navigator)) {
    text.textContent = "Online only: the page works while this address can be reached. A copy that works offline can be saved only from a secure (https) address.";
    refreshBtn.hidden = true;
    $("offline-card").classList.add("warn");
    return;
  }

  let reg = null, busy = false;
  const when = (iso) => { try { return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); } catch (e) { return iso; } };
  const send = (m) => { const w = navigator.serviceWorker.controller; if (w) w.postMessage(m); else text.textContent = "The saved copy is not active yet: reload the page once."; };

  function show(m) {
    if (m.version && m.running && m.version !== m.running) { updateBtn.hidden = false; updateBtn.dataset.pending = "1"; }
    if (m.missing === 0) text.textContent = "Ready offline: all " + m.total + " files are saved" + (m.saved ? " (saved on " + when(m.saved) + ")" : "") + ".";
    else text.textContent = "The saved copy is incomplete (" + m.missing + " of " + m.total + " files missing). Connect to the network and press Refresh download.";
  }

  navigator.serviceWorker.addEventListener("message", (e) => {
    const m = e.data || {};
    if (m.type === "progress") { bar.hidden = false; bar.max = m.total; bar.value = m.done; text.textContent = "Saving a copy for offline use: " + m.done + " of " + m.total + " files…"; }
    else if (m.type === "verified") { busy = false; bar.hidden = true; refreshBtn.disabled = false; show(m); }
    else if (m.type === "refreshed" || m.type === "active") { send({ type: "verify" }); }
    else if (m.type === "update-ready") { updateBtn.hidden = false; }
    else if (m.type === "error") { busy = false; bar.hidden = true; refreshBtn.disabled = false; text.textContent = m.text + " " + (navigator.onLine ? "" : "The network is not available."); }
  });
  navigator.serviceWorker.addEventListener("controllerchange", () => { if (updateBtn.dataset.used) location.reload(); else send({ type: "verify" }); });

  refreshBtn.onclick = () => {
    if (!navigator.onLine) { text.textContent = "Connect to the network to refresh the saved copy."; return; }
    busy = true; refreshBtn.disabled = true;
    text.textContent = "Starting the download…";
    send({ type: "refresh" });
  };
  updateBtn.onclick = () => {
    updateBtn.dataset.used = "1";
    const w = reg && reg.waiting;
    if (w) w.postMessage({ type: "use-pending" });
    else if (updateBtn.dataset.pending) { send({ type: "use-pending" }); setTimeout(() => location.reload(), 1500); }
    else location.reload();
  };

  navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).then((r) => {
    reg = r;
    text.textContent = navigator.serviceWorker.controller ? "Checking the saved copy…" : "Saving a copy for offline use…";
    if (r.waiting && navigator.serviceWorker.controller) updateBtn.hidden = false;
    if (navigator.serviceWorker.controller) send({ type: "verify" });
  }).catch((e) => { text.textContent = "A copy for offline use could not be saved: " + (e && e.message || e); });
})();
