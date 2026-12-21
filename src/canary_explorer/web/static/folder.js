// SPDX-License-Identifier: AGPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"use strict";
// Choosing the folder of runs, and quitting. The page cannot hand a folder to the program, so the program lists folders and the page
// picks one: GET /api/folder, GET /api/folders?path=, POST /api/folder {path}, POST /api/quit (see server.py).

(function () {
  const dlg = $("folder-dialog");
  let current = null;   // the path being listed

  async function call(path, body) {
    const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const resp = await fetch(path, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.error || "the request failed (" + resp.status + ")");
    return data;
  }

  function showError(text) {
    $("folder-error").textContent = text || "";
    $("folder-error").hidden = !text;
  }

  function button(label, onclick, cls) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    if (cls) b.className = cls;
    b.onclick = onclick;
    return b;
  }

  async function list(path) {
    showError("");
    try {
      const d = await call("/api/folders" + (path ? "?path=" + encodeURIComponent(path) : ""));
      current = d.path;
      $("folder-here").textContent = d.path;
      $("folder-use").disabled = false;
      const nav = $("folder-nav");
      nav.replaceChildren();
      nav.append(button("Home", () => list(d.home), "secondary"));
      for (const r of d.roots) nav.append(button(r, () => list(r), "secondary"));
      if (d.parent) nav.append(button("Up", () => list(d.parent), "secondary"));
      const ul = $("folder-list");
      ul.replaceChildren();
      for (const e of d.entries) {
        const li = document.createElement("li");
        li.append(button(e.name, () => list(e.path), "linkbtn"));
        if (e.is_run) {
          const tag = document.createElement("span");
          tag.className = "runtag";
          tag.textContent = "run";
          li.append(tag);
        }
        ul.append(li);
      }
      for (const z of d.zips || []) {
        const li = document.createElement("li");
        li.append(button(z.name, () => choose(z.path), "linkbtn"));
        const tag = document.createElement("span");
        tag.className = "runtag";
        tag.textContent = "zip";
        li.append(tag);
        ul.append(li);
      }
      $("folder-empty").hidden = d.entries.length + (d.zips || []).length > 0;
    } catch (exc) {
      showError(exc.message);
    }
  }

  async function open(start) {
    $("folder-use").disabled = true;
    if (!dlg.open) dlg.showModal();
    await list(start);
  }

  async function choose(path) {
    showError("");
    try {
      await call("/api/folder", { path });
      location.reload();
    } catch (exc) {
      showError(exc.message);
    }
  }

  const use = () => choose(current);

  async function quit() {
    try {
      await call("/api/quit", {});
    } catch (exc) { /* the server may close the connection as it stops */ }
    document.body.replaceChildren();
    const p = document.createElement("p");
    p.className = "notice";
    p.textContent = "CANARY-explorer has stopped. This tab can be closed.";
    document.body.append(p);
  }

  $("folder-choose").onclick = () => open(current);
  $("folder-use").onclick = use;
  $("folder-cancel").onclick = () => dlg.close();
  $("quit").onclick = quit;

  (async () => {
    try {
      const d = await call("/api/folder");
      $("folder-path").textContent = d.folder || "none chosen";
      current = d.folder;
      if (!d.folder) open(null);
    } catch (exc) {
      $("folder-path").textContent = "unknown";
    }
  })();
})();
