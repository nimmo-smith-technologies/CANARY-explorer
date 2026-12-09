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

Early development. The Explore tab works from a folder of runs; the Process tab shows a pyopia-web build when one is in the process folder (see below), and says so when it is not
is available. Not packaged for installation yet.

```
python -m canary_explorer.cli <folder>     # from src/, with numpy and scipy installed
```

`canary-explorer <folder>` (a folder of runs, or one run) serves the viewer on 127.0.0.1 and opens it in the browser. Without a folder, the page
asks for one (Choose folder); Quit stops the program. The Process tab shows the pyopia-web build in `process/` (beside the program), locked to holograms with a CANARY
profile; `python tools/prepare_process.py <pyopia-web zip or build folder>` puts a build there, and `tools/build_release.py --process <same>` includes it in a
release (without `--process`, a release includes the pyopia-web release pinned in `tools/release-inputs.json`). The offline release for
one operating system is built with `python tools/build_release.py` (Python 3.12 or later; see docs/DESIGN-release-file.md). The tests are
`python -m unittest discover tests`; the comparison with PyOPIA needs `pip install .[test]`.

`.github/workflows/ci.yml` runs the tests on Linux, Windows and macOS and builds the offline release for each; for a tag `v<version>` (the
version of `src/canary_explorer/__init__.py`) it also makes a draft GitHub release with the three zips and one `SHA256SUMS`, which the owner
publishes.

## Licence

AGPL-3.0-or-later, see [LICENSING.md](LICENSING.md). CANARY® is a registered trademark of Nimmo Smith Technologies Limited.
