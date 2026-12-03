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

Synced from CANARY commit `20125ef` (main) and again from `6c4851c` (the viewer files last changed in `13b026c`), by `python tools/sync.py <CANARY checkout>`. The script refuses a source with
uncommitted changes in the synced files, copies them, applies the differences below and prints the commit for the table.

| Synced file (CANARY path under `src/canary/web/`) | Here (under `src/canary_explorer/web/`) | Source commit |
|---|---|---|
| `reconstruct.py` | `reconstruct.py` | `20125ef` |
| `png.py` | `png.py` | `20125ef` |
| `static/preview.js` | `static/preview.js` | `6c4851c` |
| `static/preview.css` | `static/preview.css` | `20125ef` |
| `static/style.css` | `static/style.css` | `20125ef` |
| `static/preview.html`, between the `viewer:begin` and `viewer:end` comments | `static/viewer.html` | `20125ef` |

Not synced, and written here: `service.py` and `server.py` (the runs, frames and planes behind the API of the Preview page), `static/shell.css`, `static/shim.js`
(the `$`, `brand` and `auxText` that `preview.js` takes from the instrument's `common.js`), `static/shell.html` (the page with the
Explore and Process tabs), `static/folder.js` (choosing the folder, and Quit), `cli.py` and `tools/sync.py`.

## Differences kept on purpose

1. The SPDX licence line of each copy is `AGPL-3.0-or-later` (the source says `GPL-3.0-or-later`); see LICENSING.md.
2. `static/viewer.html` holds only the markup between the `viewer:begin` and `viewer:end` comments of `static/preview.html`, without the
   elements marked `data-instrument-only` (the live camera, background recording, image recording and auto save), and with the two SPDX
   comment lines added at the top. The server inserts it into `static/shell.html`.
3. The viewer's note says that standardised processing is done with PyOPIA "on the Process tab" where the source says "after download"
   (`REPLACEMENTS` in `tools/sync.py`, which fails if the source text changes).
4. Not taken at all: `static/common.js`, `static/preview-live.js`, `preview.py`, and the instrument's other files.

## Reconstruction conventions

The Explore tab reconstructs a plane as PyOPIA does: the hologram divided by its mean, the half spectrum with PyOPIA's forward
filter 2 (zero first row and column), the kernel phase at depth `z / n + offset`, and the squared real part of the field. A test
compares the plane with PyOPIA's own `Kernel` and `forward_transform`.
