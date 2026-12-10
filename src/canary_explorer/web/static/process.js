// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// The Process tab: the pyopia-web build served at /process/ (GET /api/process says whether it is there), shown in a frame. It is loaded
// the first time the tab is opened, so that the Explore tab does not wait for it or hold its memory.

let processLoaded = false;

async function loadProcess() {
  if (processLoaded) return;
  processLoaded = true;
  let info = { available: false };
  try {
    info = await (await fetch("/api/process")).json();
  } catch (exc) { /* shown as not available */ }
  if (info.available) {
    $("process-frame").src = "/process/";
    $("process-frame").hidden = false;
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
