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
// there. The whole run goes unless a first and a last frame are marked on the Explore tab; at most PROCESS_MAX_FILES go, from the first.
const PROCESS_MAX_FILES = 200;
let processHanding = false;
let processMarks = { run: "", start: null, end: null };       // the marked frames of one run (0-based, both included)

function processRun() {
  const v = $("src") ? $("src").value : "";
  if (!v.startsWith("run:")) return null;
  const name = v.slice(4), frames = Number($("frame").max) + 1 || 0;
  if (processMarks.run !== name) processMarks = { run: name, start: null, end: null };
  const start = processMarks.start === null ? 0 : Math.min(processMarks.start, frames - 1);
  const end = processMarks.end === null ? frames - 1 : Math.min(processMarks.end, frames - 1);
  return { name, frames, start, end: Math.max(start, end), marked: processMarks.start !== null || processMarks.end !== null };
}

// "from here" and "to here" beside the frame slider of the Explore tab mark the first and last frames to process; the number of frames is shown and "all" clears the marks
function processMarkUi() {
  const group = document.createElement("div");
  group.className = "row";
  group.id = "marks";
  group.innerHTML = '<span class="muted">Process</span>'
    + '<button type="button" id="mark-start" class="secondary" title="Process from the frame shown">from here</button>'
    + '<button type="button" id="mark-end" class="secondary" title="Process up to the frame shown">to here</button>'
    + '<span id="mark-range" class="muted" role="status"></span>'
    + '<button type="button" id="mark-clear" class="secondary" title="Process the whole run" hidden>all</button>';
  const anchor = $("framebox");
  if (!anchor) return;
  anchor.parentElement.insertAdjacentElement("afterend", group);          // a line of its own below the image source
  if ($("viewbox") && $("bgbox")) $("bgbox").parentElement.insertBefore($("viewbox"), $("bgbox"));     // raw and preview at the start of the background line
  const here = () => Number($("frame").value) || 0;
  $("mark-start").onclick = () => {
    processRun();
    processMarks.start = here();
    if (processMarks.end !== null && processMarks.end < processMarks.start) processMarks.end = null;
    processMarksShow();
  };
  $("mark-end").onclick = () => {
    processRun();
    processMarks.end = here();
    if (processMarks.start !== null && processMarks.start > processMarks.end) processMarks.start = null;
    processMarksShow();
  };
  $("mark-clear").onclick = () => { processMarks = { run: processMarks.run, start: null, end: null }; processMarksShow(); };
  processMarksShow();
}

function processMarksShow() {
  const run = processRun(), group = $("marks");
  if (!group) return;
  const hide = !run || run.frames < 2;
  group.style.display = hide ? "none" : "";
  if (hide) return;
  $("mark-range").textContent = run.marked ? "frames " + (run.start + 1).toLocaleString() + " to " + (run.end + 1).toLocaleString()
    + " (" + (run.end - run.start + 1).toLocaleString() + ")" : "all " + run.frames.toLocaleString() + " frames";
  $("mark-clear").hidden = !run.marked;
  processRunBar();
}

function processRunBar() {
  const run = processRun(), bar = $("process-run");
  bar.hidden = !run || !run.frames || $("process-frame").hidden;
  if (bar.hidden) return;
  const total = run.end - run.start + 1, n = Math.min(total, PROCESS_MAX_FILES);
  $("process-run-text").textContent = "Run " + run.name + ", " + (run.marked ? "frames " + (run.start + 1).toLocaleString() + " to " + (run.end + 1).toLocaleString()
    + " of " + run.frames.toLocaleString() : run.frames.toLocaleString() + " frames");
  $("process-run-use").textContent = total > n ? "Process the first " + n + " frames" : run.marked ? "Process " + n + " frames" : "Process this run";
}

async function processHandOver() {
  const run = processRun();
  if (!run || processHanding) return;
  processHanding = true;
  const status = $("process-run-status"), n = Math.min(run.end - run.start + 1, PROCESS_MAX_FILES), files = new Array(n);
  $("process-run-use").disabled = true;
  try {
    let next = 0, done = 0;
    const worker = async () => {
      while (next < n) {
        const i = next++;
        const r = await fetch("/api/preview/frame.tiff?run=" + encodeURIComponent(run.name) + "&index=" + (run.start + i), { cache: "no-store" });
        if (!r.ok) throw new Error("frame " + (run.start + i + 1) + " could not be read");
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
if ($("src")) $("src").addEventListener("change", processMarksShow);
processMarkUi();
// the number of frames of a run is known once it has loaded
setInterval(processMarksShow, 1000);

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
