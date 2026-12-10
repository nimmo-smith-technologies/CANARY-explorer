<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
# Files synced from the CANARY repository

The viewer's front end and reconstruction preview are developed in the CANARY repository (`src/canary/web/`), where they are the
instrument's Preview page. This repository carries a copy, kept in step by a one-way sync.

## Rules

1. The CANARY repository is the canonical home. Changes to the synced files are made there and synced here, never the reverse.
2. Each sync records the CANARY commit it came from, in the table below.
3. The parts that differ on purpose are listed below. A sync keeps them; anything else that differs is a mistake.
4. A synced file is not edited here, except for the listed differences. A fix found here is made in CANARY first.

## Status

Synced from CANARY commit `20125ef` (main) and again from `6c4851c`, `0b85a92` and `b1aa19d` (the table has the last commit that changed each file), by `python tools/sync.py <CANARY checkout>`. The script refuses a source with
uncommitted changes in the synced files, copies them, applies the differences below and prints the commit for the table.

| Synced file (CANARY path under `src/canary/web/`) | Here (under `src/canary_explorer/web/`) | Source commit |
|---|---|---|
| `reconstruct.py` | `reconstruct.py` | `9c72334` |
| `png.py` | `png.py` | `268c55f` |
| `static/preview.js` | `static/preview.js` | `9e01dce` |
| `static/preview.css` | `static/preview.css` | `809fb71` |
| `static/style.css` | `static/style.css` | `3ee792c` |
| `static/preview.html`, between the `viewer:begin` and `viewer:end` comments | `static/viewer.html` | `3ee792c` |

Not synced, and written here: `service.py`, `api.py` and `server.py` (the runs, frames and planes behind the API of the Preview page), `static/shell.css`, `static/shim.js`
(the `$`, `brand` and `auxText` that `preview.js` takes from the instrument's `common.js`), `static/shell.html` (the page with the
Explore and Process tabs), `static/notice.html` and `static/sampledata.html` (text shared by the desktop page and the web edition's page, inserted by `web/fragments.py`), `static/folder.js` (choosing the folder, and Quit), `static/process.js` (the Process tab), `cli.py` and `tools/sync.py`.

The web edition (`tools/build_web.py`, `webapp/`) uses the synced viewer files and `reconstruct.py` and `png.py` unchanged, together with `service.py` and
`web/api.py`, inside Pyodide. A sync or an edit therefore keeps those Python files to the standard library, numpy and scipy, and keeps the
requests of `preview.js` to the routes of `web/api.py`. `webapp/` and `web/api.py` are written here and are not synced.

## Differences kept on purpose

1. The SPDX licence line of each copy is `AGPL-3.0-or-later` (the source says `GPL-3.0-or-later`); see LICENSING.md.
2. `static/viewer.html` holds only the markup between the `viewer:begin` and `viewer:end` comments of `static/preview.html`, without the
   elements marked `data-instrument-only` (the live camera, background recording, image recording and auto save), and with the two SPDX
   comment lines added at the top. The server inserts it into `static/shell.html`.
3. No wording is replaced for now (`REPLACEMENTS` in `tools/sync.py`, which fails if the source text of a replacement changes). The viewer's note says
   that standardised processing is done with PyOPIA "after download", as in the source; a replacement naming the Process tab returns with that tab.
4. Not taken at all: `static/common.js`, `static/preview-live.js`, `preview.py`, and the instrument's other files.

## Reconstruction conventions

The Explore tab reconstructs a plane as PyOPIA does: the hologram divided by its mean, the half spectrum with PyOPIA's forward
filter 2 (zero first row and column), the kernel phase at depth `z / n + offset`, and the squared real part of the field. A test
compares the plane with PyOPIA's own `Kernel` and `forward_transform`.

The zero-order notch (`zero_width` in bins, 0 to 200, and `zero_keep`, 0 to 1) replaces the first row and column with a raised-cosine gain round the
zero frequencies when `zero_width` is above 0; at 0 (the default) the plane is as described above. `offset_mm` in a frame's metadata is the
air-equivalent distance from the sensor to the outside face of the camera window, and `path_length_mm` the path length chosen when the run started;
the viewer takes both from the run, and a frame without them leaves the defaults.
