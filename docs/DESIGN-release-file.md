<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
# Design note: the offline release file for laptops

Status: decisions below settled by the owner on 2026-12-02; built (tools/build_release.py, built and run by CI for the three systems).

## Purpose

A laptop with no network connection can install and run CANARY-explorer from one file that is carried on a USB stick or
downloaded once. The installed copy does not expire. It is the guaranteed route for field recovery; the web app and the
LAN mode are backups (see the notes on field use).

## Requirements

1. One file per operating system (Linux, Windows, macOS), checked against a published SHA256SUMS file.
2. No network, no administrator rights and no Python on the laptop.
3. Contains Python, numpy and scipy (only `scipy.fft` is used) at pinned versions, the Explore tab and the pyopia-web build for the Process tab
   (see the last section).
4. Starts from a double-click: choose the folder of runs, open the browser, quit control.
5. A newer release replaces an older one by unpacking over it or beside it; settings and data are never inside the
   program folder.
6. Source and licence notices included (AGPL s.13 source offer, trademark line).

## Options for the bundle

| | Method | For | Against |
|---|---|---|---|
| A | PyInstaller, one folder per OS, zipped | One tested artefact per OS; no loose Python; hides the interpreter from novices | Larger; some antivirus tools flag PyInstaller output; hard to inspect |
| B | Portable zip: a pinned standalone Python per OS (python-build-standalone; Windows embeddable) with numpy, scipy and the package installed into it | Plain files that can be inspected; behaves like normal Python; no antivirus issue from packing | Needs a small launcher per OS; the folder is bigger than A unless pruned |
| C | Wheelhouse plus `pip install --no-index` | Smallest | Needs Python on the laptop; not suitable for a novice |

Recommendation: B first. The files are inspectable, the launcher is a few lines, and the same build also yields the
folder that the CI tests run against. A can be added later if B's launchers prove awkward on Windows or macOS.
Expected size: about 80 to 120 MB per OS before compression, 40 to 60 MB zipped, with unused scipy parts and test
folders pruned. (Measured sizes of numpy and scipy in a development environment: 34 MB and 92 MB.)

## Layout of the release (per OS)

```
CANARY-explorer-<version>-<os>-<arch>.zip
  CANARY-explorer/
    README.txt            how to start, how to check the hash, the unsigned-program warnings
    LICENSE, LICENSING.md, SOURCE.txt   source offer and the commit the release was built from
    version.json          version, source commit, pinned dependency versions
    runtime/              the bundled Python with numpy and scipy
    app/                  the canary_explorer package
    process/              the pinned pyopia-web build (absent with `--no-process`)
    CANARY-explorer.(command|bat|sh)   the launcher
SHA256SUMS                hashes of every release file, published beside the files
```

## Launcher and folder choice

A browser page cannot hand a folder path to a program, so the choice happens before or inside the server:

1. **In-app folder browser** (recommended): the launcher starts the server with no folder; the page opens a folder
   browser that lists directories on the laptop (loopback only, read-only, directories and run folders only). No
   native dialog toolkit is needed on any OS.
2. Drag a folder onto the launcher: simple, but fiddly on macOS and Linux.
3. A native dialog through tkinter: not present in every bundled Python and looks different per OS.

The server gains: no-folder start, folder browser endpoint with the same Host and read-only checks, and a Quit button
that stops the server (the launcher otherwise leaves a console window running).

## Trust and warnings

Releases are unsigned at first. Windows SmartScreen and macOS Gatekeeper warn about unsigned programs; README.txt
explains the steps to open them once. Code signing (a Windows certificate, an Apple developer account) is a later
decision for the owner, with its running cost. The SHA256SUMS file lets a user confirm the file is the one published;
a detached signature on SHA256SUMS (for example minisign) can follow.

## Build and test

- A script `tools/build_release.py` builds one OS's folder from pinned inputs (Python build, wheels with hashes) so a
  build is repeatable.
- CI builds the three OS releases from a tag and runs the tests inside the unpacked folder (start the server, fetch
  `/api/runs` and a plane for a bundled test run, in a network-less step). The repository is private until the public
  release; Actions minutes and artefact storage are available to the private repository, and releases to download
  need the repository to be public or a token.
- Tests also cover `version.json`, the hash file and the unpack-and-run check.

## Decisions (owner, 2026-12-02)

1. Option B, the portable zip.
2. The in-app folder browser for choosing the data folder.
3. Unsigned at first, with the warnings documented; signing decided later.
4. First release: Linux x86_64, Windows x86_64 and macOS arm64.
5. The Process tab waits for the pyopia-web release (to be made public by the owner); the laptop release does not wait for it.

Order of work: the server side (start without a folder, folder browser, Quit), then the build script for one OS, then CI for
three, then the README of the release.

## The Process tab in the release

Status: the releases and the web edition include the Process tab. `build_release.py` includes the pinned build, or the one given to
`--process`, and `--no-process` leaves it out (the tab is not shown without one). What follows describes the tab as built. The release carries the pyopia-web build in `process/`, put there by `tools/prepare_process.py`: the build unmodified (its source link and
licence files stay), except that `profiles/` is replaced by an index that locks the page to holograms (`"kinds": ["holo"]`) and a CANARY
instrument profile (hologram settings, and the file-name pattern of the instrument's frames). The server serves the folder at `/process/`
(read-only, no links, nothing outside the folder) and the tab shows it in a frame, loaded the first time the tab is opened.

The pinned release is pyopia-web v0.2.0 (pyopia-nst 2.20.0.7): its zip and sha256 are in `tools/release-inputs.json` under `process`, checked like
the other inputs; the web edition (`tools/build_web.py`) puts the same build in its `process/` folder and runs its Python on the Pyodide runtime inside it. `--process` takes another zip or build folder to include in a release. SOURCE.txt in the release
names the pyopia-web tag and says where its licences are (`process/LICENSE`, `process/THIRD_PARTY_LICENSES.md`). A release built without a
pyopia-web build still works; the Process tab then says it is not part of the copy.

## Not in this note

LAN mode with an access token, the web edition, and the pyopia-web hand-off each get their own note.
