<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
# CANARY-explorer

Explore the holographic data recorded by the CANARY® instrument, on Linux, Windows and macOS.

- **Explore:** pick a run, step through its frames, reconstruct any depth plane interactively, zoom and pan, adjust contrast and
  gamma, read off positions and sizes, and save the view. The same viewer as the instrument's Preview page, for data on a computer.
- **Process:** PyOPIA processing in the browser, through pyopia-web, for particle statistics and size distributions.

The Explore tab is a preview. Its values are relative, not calibrated, and it is not for measurement: results for analysis come
from PyOPIA.

## Status

Early development: the repository holds the project files only. There is nothing to install yet.

The plan is a local application started with `canary-explorer <folder>`, which opens the viewer in the browser.

## Licence

AGPL-3.0-or-later, see [LICENSING.md](LICENSING.md). CANARY® is a registered trademark of Nimmo Smith Technologies Limited.
