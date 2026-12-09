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

Early development (version 0.0.0); no release has been published yet. Offline release files for Linux (x86_64), Windows (x86_64) and
macOS (arm64) are built and tested by CI: the tests, and a run of each unpacked release that lists a run, reconstructs a plane and serves
the Process page. Not yet tried by hand: the Windows and macOS launchers and a double-click start. The files are not signed.

## Use

Each release is one zip per operating system, with a `SHA256SUMS` file. Nothing is installed; no administrator rights, Python or network
connection are needed, and the program does not change the data.

1. Check the zip against `SHA256SUMS` (`sha256sum -c SHA256SUMS` on Linux, `shasum -a 256 -c SHA256SUMS` on macOS,
   `certutil -hashfile <zip> SHA256` on Windows).
2. Unpack it and start `CANARY-explorer.sh` (Linux), `CANARY-explorer.command` (macOS) or `CANARY-explorer.bat` (Windows). Windows and
   macOS warn about an unsigned program; `README.txt` in the zip gives the steps.
3. A browser tab opens. Choose the folder of runs, or one run (a folder of the instrument's TIFF frames with its `events.log`).
4. **Quit**, at the top right of the page, stops the program.

The program serves the page on 127.0.0.1 only. The documentation links in the Process tab's settings open PyOPIA's online documentation
and need a connection; everything else works offline.

## The Process tab

The tab shows the pyopia-web build in `process/` (beside the program), locked to holograms, with a CANARY profile. Each release includes the
pyopia-web release pinned in `tools/release-inputs.json`. In a source checkout the folder is absent, and the tab says that Process is not
part of the copy, until `python tools/prepare_process.py <pyopia-web zip or build folder>` puts a build there.

## From source

Python 3.10 or later with numpy and scipy:

```
cd src
python -m canary_explorer.cli [FOLDER]     # options: --port N, --no-browser, --process-dir DIR
```

Without a folder, the page asks for one.

## Development

- Tests: `python -m unittest discover tests`; the comparison with PyOPIA's `Kernel` needs `pip install .[test]` and is skipped without it.
- The viewer files come from the CANARY repository by a one-way sync (`tools/sync.py`); see [SYNC.md](SYNC.md) before editing them.
- The offline release for one operating system: `python tools/build_release.py` (Python 3.12 or later), from the inputs pinned with their
  sha256 in `tools/release-inputs.json`; `--process <zip or folder>` takes another pyopia-web build, `--check-only DIR` only runs an unpacked
  release. See [docs/DESIGN-release-file.md](docs/DESIGN-release-file.md).
- `.github/workflows/ci.yml` runs the tests on Linux, Windows and macOS and builds the release for each; for a tag `v<version>` (the
  version of `src/canary_explorer/__init__.py`) it also makes a draft GitHub release with the three zips and one `SHA256SUMS`, which the
  owner publishes.
- [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

AGPL-3.0-or-later, see [LICENSING.md](LICENSING.md). CANARY® is a registered trademark of Nimmo Smith Technologies Limited.
