// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// Browser check of the web edition (headless Chromium through Playwright), against a built site that is being served:
//
//   python tools/build_web.py --serve 8800 &
//   NODE_PATH=<folder with playwright>/node_modules node tests/browser/web_edition.cjs http://localhost:8800/ path/to/runs.zip [path/to/run-folder]
//
// runs.zip: a zip of the instrument's frames (a run folder or several; at least 2 frames in all). It saves the copy, adds the zip, renders planes, goes
// offline and reloads (the page and the engine must come back), and presses Refresh download.
const { chromium } = require("playwright");

const [url, zip, folder] = process.argv.slice(2);   // folder (optional): a run's folder of frames, to check that copied frames are kept
let failed = 0;
const ok = (cond, what) => { console.log((cond ? "ok   " : "FAIL ") + what); if (!cond) failed++; };
const text = (page, sel) => page.locator(sel).innerText();

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 420, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(url);
  await page.waitForFunction(() => /Engine ready/.test(document.getElementById("engine-status").textContent), null, { timeout: 120000 });
  ok(true, "the engine starts");
  await page.waitForFunction(() => /Ready offline/.test(document.getElementById("offline-status").textContent), null, { timeout: 180000 });
  ok(true, "the copy is saved: " + await text(page, "#offline-status"));

  await page.setInputFiles("#pick-files", zip);
  await page.waitForFunction(() => /Added [\d,]+ frames?/.test(document.getElementById("data-status").textContent), null, { timeout: 60000 });
  const added = await text(page, "#data-status");
  ok(/Added [\d,]+ frames?/.test(added), "a zip of runs is added: " + added);
  const planes = async () => page.evaluate(async () => {
    const run = document.getElementById("src").value.slice(4);
    const r = await fetch("/api/preview/plane.png?src=run&run=" + encodeURIComponent(run) + "&index=0&z=5");
    const b = new Uint8Array(await r.arrayBuffer());
    return [r.status, r.headers.get("Content-Type"), b[1] === 80 && b[2] === 78 && b[3] === 71];
  });
  const p1 = await planes();
  ok(p1[0] === 200 && p1[2], "a plane is reconstructed: " + JSON.stringify(p1));

  if (folder) {
    await page.setInputFiles("#pick-folder", folder);
    await page.waitForFunction(() => /Added [\d,]+ frames?/.test(document.getElementById("data-status").textContent) && !/read from the zip/.test(document.getElementById("data-status").textContent), null, { timeout: 60000 });
    ok(true, "a folder is copied in: " + await text(page, "#data-status"));
  }

  await context.setOffline(true);
  await page.reload();
  await page.waitForFunction(() => /Engine ready/.test(document.getElementById("engine-status").textContent), null, { timeout: 120000 });
  ok(true, "offline: the page and the engine start from the saved copy");
  await page.waitForTimeout(2000);
  const open = await text(page, "#saved-summary");
  ok(folder ? /Runs open: [1-9]/.test(open) : /none/.test(open), "offline: a zip is not remembered, copied frames are: " + open);
  await page.setInputFiles("#pick-files", zip);
  await page.waitForFunction(() => /Added [\d,]+ frames?/.test(document.getElementById("data-status").textContent), null, { timeout: 60000 });
  const p2 = await planes();
  ok(p2[0] === 200 && p2[2], "offline: the zip is added again and a plane is reconstructed");

  // the Process tab: the same page as the desktop edition's, with the run's frames handed to pyopia-web
  ok(await page.locator("#tab-process").count() === 1, "there is a Process tab");
  await page.click("#tab-process");
  await page.waitForFunction(() => !document.getElementById("process-frame").hidden, null, { timeout: 20000 });
  await page.waitForFunction(() => !document.getElementById("process-run").hidden, null, { timeout: 20000 });
  await page.click("#process-run-use");
  const frame = page.frameLocator("#process-frame");
  await page.waitForFunction(() => /frames handed over/.test(document.getElementById("process-run-status").textContent), null, { timeout: 60000 });
  await frame.locator("#localinfo").filter({ hasText: /frames? \(/ }).waitFor({ timeout: 180000 });
  const info = await frame.locator("#localinfo").innerText();
  ok(/frames? \([\d.]+ MB\) from \d+ files/.test(info), "Process: the run's frames reach pyopia-web: " + info.slice(0, 90));
  await page.click("#tab-explore");

  await page.click("#refresh-download");
  await page.waitForFunction(() => /Connect to the network/.test(document.getElementById("offline-status").textContent), null, { timeout: 10000 });
  ok(true, "offline: Refresh download refuses politely");

  await context.setOffline(false);
  await page.click("#refresh-download");
  await page.waitForFunction(() => /Ready offline/.test(document.getElementById("offline-status").textContent) && /saved on/.test(document.getElementById("offline-status").textContent), null, { timeout: 240000 });
  ok(true, "Refresh download saves a new copy: " + await text(page, "#offline-status"));
  const keys = await page.evaluate(async () => (await caches.keys()).sort());
  ok(keys.filter((k) => k !== "explorer-meta").length === 1, "one saved copy is kept: " + keys.join(", "));

  ok(errors.length === 0, "no page errors" + (errors.length ? ": " + errors.join(" | ") : ""));
  await browser.close();
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
