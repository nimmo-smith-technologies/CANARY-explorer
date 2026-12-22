// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The Process tab: the pyopia-web build served at /process/ (GET /api/process says whether it is there), shown in a frame. It is loaded
// the first time the tab is opened, so that the Explore tab does not wait for it or hold its memory.

let processLoaded = false;

// The Process tab takes the page's colours and the reconstruction settings of the Explore tab, and shows pyopia-web without its own title bar
// (pyopia-web's embed.js, switched on by ?embed=1, which this page talks to with messages; the page is at this address, so nothing else may).
const PROCESS_COLORS = ["bg", "card", "text", "muted", "line", "heading", "accent", "accent-hover", "accent-text", "bad"];
const PROCESS_SETTINGS = [["pix", "optics.pixel_um"], ["wl", "optics.wavelength_nm"], ["nidx", "optics.n"], ["offset", "optics.offset_mm"],
  ["zmin", "depth.min_z"], ["zmax", "depth.max_z"], ["zstep", "depth.step_z"]];
// The Explore tab's background corresponds to PyOPIA's: none to none, fixed (spread over the run) to a background from all the files, local (the nearest
// frames either side) to the centred moving average, with the same number of frames.
const PROCESS_BACKGROUND = { none: "none", fixed: "all", local: "centred" };
let processBgChosen = false;                      // Process keeps pyopia-web's own background until one is chosen on the Explore tab
let processSent = "", processReady = false;       // processReady: the page in the frame has said it can take messages

function processSend(message) {
  const frame = $("process-frame");
  if (processReady && frame.contentWindow) frame.contentWindow.postMessage(message, location.origin);
}

function processTheme() {
  const css = getComputedStyle(document.documentElement), colors = {};
  for (const k of PROCESS_COLORS) {
    const v = css.getPropertyValue("--" + k).trim();
    if (/^#[0-9a-fA-F]{6}$/.test(v)) colors[k] = v;
  }
  processSend({ type: "pyopia-web:theme", scheme: matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light", colors });
}

// the settings of the Explore tab's reconstruction that PyOPIA takes too, sent when they have changed since the last time
function processSettings() {
  const settings = {};
  for (const [id, key] of PROCESS_SETTINGS) {
    const el = $(id), v = el ? parseFloat(el.value) : NaN;
    if (isFinite(v)) settings[key] = v;
  }
  const bg = $("bgsel") ? PROCESS_BACKGROUND[$("bgsel").value] : null, n = $("bgn") ? parseFloat($("bgn").value) : NaN;
  if (bg && (processBgChosen || $("bgsel").value !== "none")) {
    settings["background.mode"] = bg;
    if (bg === "centred" && isFinite(n)) settings["background.window"] = n;
  }
  const text = JSON.stringify(settings);
  if (!processReady || !Object.keys(settings).length || text === processSent) return;
  processSent = text;
  processSend({ type: "pyopia-web:settings", settings });
}

// The run shown on the Explore tab can be handed over: its frames are fetched as the instrument wrote them (names and all: PyOPIA reads the recording time from the image) and given to pyopia-web as if chosen
// there (the first PROCESS_MAX_FILES of them; the range to process is set in pyopia-web).
const PROCESS_MAX_FILES = 200;
let processHanding = false;

function processRun() {
  const v = $("src") ? $("src").value : "";
  if (!v.startsWith("run:")) return null;
  return { name: v.slice(4), frames: Number($("frame").max) + 1 || 0 };
}

function processRunBar() {
  const run = processRun(), bar = $("process-run");
  bar.hidden = !run || !run.frames || $("process-frame").hidden;
  if (bar.hidden) return;
  const n = Math.min(run.frames, PROCESS_MAX_FILES);
  $("process-run-text").textContent = "Run " + run.name + ", " + run.frames.toLocaleString() + " frames";
  $("process-run-use").textContent = run.frames > n ? "Process the first " + n + " frames" : "Process this run";
}

async function processHandOver() {
  const run = processRun();
  if (!run || processHanding) return;
  processHanding = true;
  const status = $("process-run-status"), n = Math.min(run.frames, PROCESS_MAX_FILES), files = new Array(n);
  $("process-run-use").disabled = true;
  try {
    let next = 0, done = 0;
    const worker = async () => {
      while (next < n) {
        const i = next++;
        const r = await fetch("/api/preview/frame.tiff?run=" + encodeURIComponent(run.name) + "&index=" + i, { cache: "no-store" });
        if (!r.ok) throw new Error("frame " + (i + 1) + " could not be read");
        files[i] = new File([await r.blob()], r.headers.get("X-Frame-Name") || "frame_" + i + ".tiff", { type: "image/tiff" });
        status.textContent = "Reading frames: " + (++done) + " of " + n;
      }
    };
    await Promise.all([worker(), worker(), worker(), worker()]);
    processSettings();
    processSend({ type: "pyopia-web:files", files });
    status.textContent = n + " frames handed over: PyOPIA loads, then reads them.";
  } catch (exc) {
    status.textContent = exc.message;
  } finally {
    processHanding = false;
    $("process-run-use").disabled = false;
  }
}
$("process-run-use").onclick = processHandOver;
if ($("src")) $("src").addEventListener("change", processRunBar);

window.addEventListener("message", (e) => {
  if (e.origin !== location.origin || e.source !== $("process-frame").contentWindow || !e.data) return;
  if (e.data.type === "pyopia-web:ready") { processReady = true; processSent = ""; processTheme(); processSettings(); }
  else if (e.data.type === "pyopia-web:height" && e.data.height > 0) $("process-frame").style.height = e.data.height + "px";
});
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", processTheme);
window.addEventListener("hashchange", () => { if (location.hash === "#process") { processSettings(); processRunBar(); } });
// a change on the Explore tab reaches the Process tab at once (what is typed there afterwards stays until the next change here)
if ($("bgsel")) $("bgsel").addEventListener("change", () => { processBgChosen = true; });
for (const id of [...PROCESS_SETTINGS.map(([id]) => id), "bgsel", "bgn"]) if ($(id)) $(id).addEventListener("change", processSettings);
// the Explore tab fills its settings in from the data once it has loaded, without a change event: look again while this tab is shown
setInterval(() => { if (location.hash === "#process") processSettings(); }, 1000);

async function loadProcess() {
  if (processLoaded) return;
  processLoaded = true;
  let info = { available: false };
  try {
    info = await (await fetch("/api/process")).json();
  } catch (exc) { /* shown as not available */ }
  if (info.available) {
    $("process-frame").src = "/process/?embed=1";
    $("process-frame").hidden = false;
    processRunBar();
  } else {
    $("process-missing").hidden = false;
  }
}

// without a pyopia-web build the tab is not offered at all (and the row of tabs with it, as Explore is then the only one)
(async () => {
  try {
    const info = await (await fetch("/api/process")).json();
    if (info.available) return;
  } catch (exc) { /* treated as not available */ }
  document.querySelector("nav.tabs").style.display = "none";
})();
