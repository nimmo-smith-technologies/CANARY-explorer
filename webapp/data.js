// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// Getting data into the web edition: zips of runs, TIFF frames, or a folder, from the pickers or by dropping them on the page; the list of
// runs kept in the browser, with their sizes and a way to remove them. Nothing is uploaded: the files go to the worker (worker.js).

(function () {
  const FRAME = /^frame_\d{8}T\d{6}_\d{3}ms_\d{6}\.tiff$/;
  const engine = window.explorerEngine;
  const status = $("data-status");
  const frameWord = (n) => n.toLocaleString() + (n === 1 ? " frame" : " frames");
  const mb = (b) => (b / 1048576).toFixed(b < 10485760 ? 1 : 0) + " MB";
  let busy = false, said = false;

  // the list of runs again, and the viewer on the first run when it had none, or on another when its run is gone
  async function reloadRuns() {
    if (typeof loadRuns !== "function") return;
    const before = $("src").value;
    await loadRuns();
    if ($("src").value !== before && typeof chooseSource === "function") await chooseSource();
  }

  function setBusy(on) {
    busy = on;
    for (const id of ["add-files", "add-folder"]) $(id).disabled = on || !engine.state.ready;
  }

  engine.onChange((s) => {
    $("engine-status").textContent = s.text;
    $("engine-status").classList.toggle("error", !!s.error);
    setBusy(busy);
    if (s.ready) refresh();
  });

  async function refresh() {
    const { runs, limit } = await engine.list();
    const frames = runs.reduce((n, r) => n + r.frames, 0);
    const copied = runs.filter((r) => !r.zip).reduce((n, r) => n + r.frames, 0);          // only these are held in the browser; frames in a zip are read from it
    const list = $("saved-list");
    list.textContent = "";
    for (const r of runs) {
      const li = document.createElement("li");
      li.append(r.name + " (" + frameWord(r.frames) + ", " + mb(r.bytes) + (r.zip ? ", read from its zip, not copied" : ", copied into this browser") + ") ");
      const b = document.createElement("button");
      b.type = "button";
      b.className = "linkbtn";
      b.textContent = "Remove";
      b.onclick = async () => { b.disabled = true; await engine.remove(r.name); await refresh(); await reloadRuns(); };
      li.append(b);
      list.append(li);
    }
    if (!said) status.textContent = runs.length ? "Runs are listed under “Image source”. More can be added." : "No runs yet: add a zip of a run, or its frames.";
    $("remove-all").hidden = runs.length < 2;
    $("remove-all").textContent = "Remove all " + runs.length + " runs";
    $("saved-empty").hidden = runs.length > 0;
    $("saved-summary").textContent = runs.length ? "Runs open: " + runs.length + " (" + frameWord(frames) + (copied ? "; " + copied.toLocaleString() + " of at most " + limit.toLocaleString() + " copied" : "") + ")" : "Runs open: none";
    let line = "";
    try {
      const e = await navigator.storage.estimate();
      line = "Browser storage in use: " + mb(e.usage || 0) + (e.quota ? " of about " + mb(e.quota) : "") + ".";
    } catch (err) { /* not offered */ }
    $("storage-line").textContent = line;
    return { runs, frames: copied, limit };
  }

  // the frames of a selection are sent in the order of their names, no more than the room left; zips stay files and are read in place by the worker
  async function add(files) {
    if (busy || !engine.state.ready) return;
    setBusy(true);
    said = true;
    try {
      const have = await refresh();
      let room = have.limit - have.frames, skipped = 0, truncated = false, runs = 0, frames = 0, left = 0, inPlace = false;
      const loose = [];
      for (const f of files) {
        if (/\.zip$/i.test(f.name)) {
          status.textContent = "Reading " + f.name + "…";
          const r = await engine.addZip(f);
          left += r.left || 0;
          inPlace = inPlace || !!r.inPlace;
          for (const n of Object.values(r.runs)) { frames += n; room -= n; }
          runs += Object.keys(r.runs).length; skipped += r.skipped; truncated = truncated || r.truncated;
        } else if (FRAME.test(f.name)) {
          loose.push(f);
        } else if (f.name !== "events.log") skipped++;
      }
      loose.sort((a, b) => ((a.webkitRelativePath || "") + "/" + a.name) < ((b.webkitRelativePath || "") + "/" + b.name) ? -1 : 1);
      if (loose.length > Math.max(room, 0)) { truncated = true; loose.length = Math.max(room, 0); }
      if (loose.length) {
        status.textContent = "Reading " + loose.length + " frames…";
        const batch = [];
        for (const f of loose) batch.push({ name: f.name, rel: f.webkitRelativePath || f._rel || "", data: await f.arrayBuffer() });
        const r = await engine.addFiles(batch);
        for (const n of Object.values(r.runs)) frames += n;
        runs += Object.keys(r.runs).length; skipped += r.skipped; truncated = truncated || r.truncated;
      }
      let text = frames ? "Added " + frameWord(frames) + " in " + runs + (runs === 1 ? " run" : " runs") + (inPlace ? ", read from the zip as needed (nothing is copied; add the zip again after reloading the page)." : ".") : "No frames of the instrument were found (frame_<date>T<time>_<ms>ms_<number>.tiff).";
      if (skipped) text += " " + skipped + " other " + (skipped === 1 ? "file was" : "files were") + " left out.";
      if (truncated) text += " The limit of " + have.limit + " frames was reached" + (left ? ": " + left + " frames were left out" : "") + ". Remove a run to add more.";
      await reloadRuns();                                  // the list is up to date before the page says that the runs were added
      status.textContent = text;
      if (frames && navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
    } catch (err) {
      status.textContent = "Could not add the files: " + (err && err.message || err);
    } finally {
      setBusy(false);
      refresh();
    }
  }

  $("remove-all").onclick = async () => {
    const { runs } = await engine.list();
    if (!confirm("Remove all " + runs.length + " runs from this browser? The original files are not affected.")) return;
    $("remove-all").disabled = true;
    for (const r of runs) await engine.remove(r.name);
    $("remove-all").disabled = false;
    await refresh();
    await reloadRuns();
  };

  $("add-files").onclick = () => $("pick-files").click();
  $("add-folder").onclick = () => $("pick-folder").click();
  for (const id of ["pick-files", "pick-folder"]) $(id).onchange = (e) => { const list = Array.from(e.target.files); e.target.value = ""; add(list); };
  if (!("webkitdirectory" in $("pick-folder"))) $("add-folder").hidden = true;

  // dropping files or folders on the page
  async function entryFiles(entry, path, out) {
    if (entry.isFile) {
      await new Promise((res) => entry.file((f) => { f._rel = path + f.name; out.push(f); res(); }, res));
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      for (;;) {
        const batch = await new Promise((res) => reader.readEntries(res, () => res([])));
        if (!batch.length) break;
        for (const e of batch) await entryFiles(e, path + entry.name + "/", out);
      }
    }
  }
  document.addEventListener("dragover", (e) => { if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) e.preventDefault(); });
  document.addEventListener("drop", async (e) => {
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    const out = [];
    const items = Array.from(e.dataTransfer.items || []).map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    if (items.length) for (const it of items) await entryFiles(it, "", out);
    else out.push(...e.dataTransfer.files);
    add(out);
  });

  engine.onProgress((t) => { if (busy) status.textContent = t; });

  window.explorerData = { refresh };
})();
