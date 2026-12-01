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

Not synced yet.

| Synced file (CANARY path under `src/canary/web/`) | Here | Source commit |
|---|---|---|
| `static/preview.html`, `static/preview.js`, `static/common.js`, `static/style.css` | to be decided at the first sync | |
| `preview.py`, `png.py` | to be decided at the first sync | |

## Differences kept on purpose

At the first sync, the instrument-only parts are removed: the live camera, background recording, image recording, auto save, the
capture button and the laser confirmation. The list will be completed then.

## Reconstruction conventions

The Explore tab reconstructs a plane as PyOPIA does: the hologram divided by its mean, the half spectrum with PyOPIA's forward
filter 2 (zero first row and column), the kernel phase at depth `z / n + offset`, and the squared real part of the field. A test
compares the plane with PyOPIA's own `Kernel` and `forward_transform`.
