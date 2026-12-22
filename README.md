<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
<p align="center"><img src="webapp/icons/icon-512.png" width="140" alt="CANARY-explorer logo"></p>

# CANARY-explorer

Explore the holographic data recorded by the CANARY® instrument, on Linux, Windows and macOS.

**Try it in a browser:** <https://nimmosmith.co.uk/CANARY-explorer/> (nothing to install; also works on a phone and offline once saved).

**Download for Linux, Windows or macOS:** [latest release](https://github.com/nimmo-smith-technologies/CANARY-explorer/releases/latest).

- **Explore:** pick a run, step through its frames, reconstruct any depth plane interactively, zoom and pan, adjust contrast and
  gamma, read off positions and sizes, and save the view. The same viewer as the instrument's Preview page, for data on a computer.
- **Process** (in the offline releases and the web edition): PyOPIA processing in the browser, through pyopia-web, for particle statistics and
  size distributions. The run shown on Explore, or a range of its frames, is handed over with the reconstruction and background settings;
  processing for results stays in PyOPIA.

![The Explore tab showing a brine shrimp (Artemia salina) from the Aqua Dragons sample data, reconstructed at a depth of 33 mm with a local background, a 200 µm grid and the reconstruction settings](docs/images/explorer-screenshot.png)

The same program also runs as a web edition: static files, no server, with the viewer's reconstruction running in the browser (Pyodide), so
that it works on a phone or tablet and offline once a copy is saved, at <https://nimmosmith.co.uk/CANARY-explorer/> (see [The web edition](#the-web-edition)).

The Explore tab is a preview. Its values are relative, not calibrated, and it is not for measurement: results for analysis come
from PyOPIA.

## Status

Version 0.1.0, an early release. The offline release files for Linux (x86_64), Windows (x86_64) and
macOS (arm64) are built and tested by CI (the tests, and a run of each unpacked release that lists a run, reconstructs a plane and quits).
Tried by hand: the Windows release runs, and the web edition runs on an Intel Mac, on an iPad and on an Android phone. Not yet tried by hand: the macOS (arm64) release.
The files are not signed.

## Use

Each release is one zip per operating system, with a `SHA256SUMS` file. Nothing is installed; no administrator rights, Python or network
connection are needed, and the program does not change the data.

1. Check the zip against `SHA256SUMS` (`sha256sum -c SHA256SUMS` on Linux, `shasum -a 256 -c SHA256SUMS` on macOS,
   `certutil -hashfile <zip> SHA256` on Windows).
2. Unpack it and start `CANARY-explorer.sh` (Linux), `CANARY-explorer.command` (macOS) or `CANARY-explorer.bat` (Windows). Windows and
   macOS warn about an unsigned program; `README.txt` in the zip gives the steps.
3. A browser tab opens. Choose the folder of runs, one run (a folder of the instrument's TIFF frames with its `events.log`), or a zip file of the instrument's output. A folder that holds zip files reads them too. A zip is read where it is: its frames are unpacked one at a time into a temporary folder as they are looked at, and the temporary files are removed when the program stops.
4. **Quit**, at the top right of the page, stops the program.

The program serves the page on 127.0.0.1 only and works offline.

## Sample data

Recordings to try the program on (two whisker frames in air, two tank runs and three field runs, rated good, bad and ugly, with notes on what to change in
the viewer for each) are in the [CANARY sample data release](https://github.com/nimmo-smith-technologies/CANARY-explorer/releases/tag/sample-data), under CC-BY-SA-4.0. The frames are as recorded, and are not edited.

## The Process tab

The offline releases include it: the tab shows the pyopia-web build in `process/` (beside the program), locked to holograms, with a CANARY
profile, and appears when the folder exists. The web edition has the same tab, with the same pyopia-web build in its `process/` folder. `python tools/prepare_process.py <pyopia-web zip or build folder>`
puts a build there for trials, and `python tools/build_release.py --process <zip or folder>` includes another build in a release (`--no-process` leaves
the tab out). The pyopia-web release pinned in `tools/release-inputs.json` is the one a release carries, and the web edition runs its Python on the Pyodide runtime inside it.

## The web edition

The page is static files: the viewer, the unchanged Python of its reconstruction (run in the browser by Pyodide with numpy and scipy), and the
Pyodide runtime with numpy and scipy, taken unchanged from the pinned pyopia-web release. Nothing is uploaded; runs are added as zip files of a run, or its TIFF frames, from the device (a folder
too, where the browser offers a folder picker) and are kept in the browser between visits, with a list to remove them.

- Build and try it: `python tools/build_web.py --serve` makes `dist/web/` and serves it at <http://localhost:8800/>. `--lan` serves it on every
  interface instead, so that a phone on the same network can open it.
- A copy that works offline, and installing the page to the home screen, need a secure address: https, or localhost. On plain http the page works
  while the address can be reached and says so. The saved copy is about 31 MB; the Refresh download button saves a complete new copy beside the
  old one and switches only when every file is saved.
- A zip of the instrument's output (a folder of `frame_*.tiff` files per run, deflated or stored, under 4 GB) is not copied: it stays a file on the
  device, its index is read, and a frame is unpacked from it each time it is looked at. A zip can be as large as the device holds, and frames of one
  run split over several zips join into one run. Zips are not remembered between visits; adding one again reads only its index. Other files in a zip
  are ignored.
- Frames added loose, or as a folder, are copied into the browser and kept between visits. At most 300 are kept in the browser (a limit set for phones, not yet measured on the oldest ones).
- The page and its files are built by `tools/build_web.py` from the same viewer files and Python as the desktop program; `src/canary_explorer/web/api.py`
  holds the routing that both share.

## From source

Python 3.10 or later with numpy and scipy:

```
cd src
python -m canary_explorer.cli [FOLDER or ZIP]     # options: --port N, --no-browser, --process-dir DIR
```

Without a folder or zip, the page asks for one.

## Development

- Tests: `python -m unittest discover tests`; the comparison with PyOPIA's `Kernel` needs `pip install .[test]` and is skipped without it.
- The web edition's browser check (`tests/browser/web_edition.cjs`, Node with Playwright) needs a running `python tools/build_web.py --serve`
  and a zip of runs; its header gives the command.
- The viewer files come from the CANARY repository by a one-way sync (`tools/sync.py`); see [SYNC.md](SYNC.md) before editing them.
- The offline release for one operating system: `python tools/build_release.py` (Python 3.12 or later), from the inputs pinned with their
  sha256 in `tools/release-inputs.json`; the pinned pyopia-web build is included for the Process tab (`--process <zip or folder>` takes another, `--no-process` none), `--check-only DIR` only runs an unpacked
  release. See [docs/DESIGN-release-file.md](docs/DESIGN-release-file.md).
- `.github/workflows/ci.yml` runs the tests on Linux, Windows and macOS and builds the release for each; for a tag `v<version>` (the
  version of `src/canary_explorer/__init__.py`) it also makes a draft GitHub release with the three zips and one `SHA256SUMS`, which the
  owner publishes.
- [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

AGPL-3.0-or-later, see [LICENSING.md](LICENSING.md). CANARY® is a registered trademark of Nimmo Smith Technologies Limited.
