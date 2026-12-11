// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// What the shared viewer (preview.js) takes from the instrument's common.js, defined here for this application: element lookup, the
// branding (none here) and the line of auxiliary data a run carries. Loaded before preview.js.

const $ = (id) => document.getElementById(id);

// The page's title; there is no branding service. `suffix` is accepted for the viewer's call and not used.
async function brand(suffix) {
  document.title = "CANARY-explorer";
}

// the auxiliary data a run's frames carry (refractive index, station ID and note) as one line, or "" when it has none
function auxText(aux) {
  const parts = [];
  if (aux && aux.refractive_index != null) parts.push(`Refractive index: ${aux.refractive_index}`);
  if (aux && aux.station_id) parts.push(`Station ID: ${aux.station_id}`);
  if (aux && aux.note) parts.push(`Note: ${aux.note}`);
  return parts.join(" · ");
}

// The Explore and Process tabs: one panel shows at a time, chosen by the address fragment.
function showTab() {
  const tab = location.hash === "#process" && $("process") ? "process" : "explore";
  for (const id of ["explore", "process"]) {
    if (!$(id)) continue;                       // the web edition has no Process panel for now
    $(id).hidden = id !== tab;
    const a = $("tab-" + id);
    if (!a) continue;
    if (id === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  if (tab === "process" && typeof loadProcess === "function") loadProcess();
}
window.addEventListener("hashchange", showTab);
document.addEventListener("DOMContentLoaded", showTab);

// The preview's width over height, as the CSS variable --ar on the preview's frame (see shell.css). preview.js sets the canvas's size
// in pixels, which shows here as attributes; the page's layout is redone when the ratio changes.
(function () {
  function watch() {
    const cv = $("cv");
    if (!cv || !cv.parentElement) return;
    const set = () => {
      if (!cv.width || !cv.height) return;
      const ar = cv.width / cv.height, old = parseFloat(cv.parentElement.style.getPropertyValue("--ar"));
      if (Math.abs(ar - old) < 0.02) return;                // the pixel size is rounded, so the ratio wobbles a little: not a change
      cv.parentElement.style.setProperty("--ar", ar.toFixed(3));
      window.dispatchEvent(new Event("resize"));            // preview.js draws again at the new width
    };
    new MutationObserver(set).observe(cv, { attributes: true, attributeFilter: ["width", "height"] });
    set();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", watch); else watch();
})();
