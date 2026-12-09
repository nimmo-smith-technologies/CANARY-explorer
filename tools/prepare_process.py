#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Put a pyopia-web build in the process folder for the Process tab, locked to holograms.

    python tools/prepare_process.py PYOPIA_WEB_BUILD [DEST]

PYOPIA_WEB_BUILD is a pyopia-web release zip or an unpacked build folder (the one with index.html). DEST defaults to process/ in the
repository. The build is copied unmodified, except that its profiles/ folder is replaced by tools/process-profiles/: an index.json that
locks the page to holograms ("kinds": ["holo"]) and an instrument profile for CANARY. DEST is replaced only when it was made by this
script (it holds the marker file); anything else at DEST is refused.
"""
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES = Path(__file__).resolve().parent / "process-profiles"
MARKER = ".canary-explorer-process"


def unpack(src, work):
    """The folder holding the build's index.html: `src` itself when it is a folder, else the zip unpacked into `work` (names that leave it refused)."""
    src = Path(src)
    if src.is_dir():
        return src
    work = Path(work).resolve()
    with zipfile.ZipFile(src) as z:
        for info in z.infolist():
            if work not in (work / info.filename).resolve().parents and (work / info.filename).resolve() != work:
                raise SystemExit("prepare_process: {!r} in the zip leaves the folder".format(info.filename))
        z.extractall(work)
    found = [work] + [p for p in work.iterdir() if p.is_dir()]
    for folder in found:
        if (folder / "index.html").is_file():
            return folder
    raise SystemExit("prepare_process: no index.html in {}".format(src))


def prepare(src, dest):
    """Copy the build into `dest` with the hologram-only profiles; returns the build's version.json (or {})."""
    dest = Path(dest)
    if dest.exists() and not (dest / MARKER).is_file():
        raise SystemExit("prepare_process: {} exists and was not made by this script; remove it first".format(dest))
    with tempfile.TemporaryDirectory() as work:
        build = unpack(src, work)
        if not (build / "index.html").is_file():
            raise SystemExit("prepare_process: no index.html in {}".format(build))
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(build, dest, symlinks=False, ignore=shutil.ignore_patterns("node_modules", ".git"))
    profiles = dest / "profiles"
    if profiles.exists():
        shutil.rmtree(profiles)
    shutil.copytree(PROFILES, profiles)
    index = json.loads((profiles / "index.json").read_text(encoding="utf-8"))
    for name in index["instruments"]:
        if not (profiles / name).is_file():
            raise SystemExit("prepare_process: profiles/index.json names {} which is not there".format(name))
    (dest / MARKER).write_text("made by tools/prepare_process.py; replaced each time it runs\n", encoding="utf-8")
    try:
        return json.loads((dest / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not 1 <= len(args) <= 2:
        print(__doc__)
        return 2
    version = prepare(args[0], args[1] if len(args) > 1 else ROOT / "process")
    print("process folder ready: pyopia-web {}, PyOPIA {}".format(version.get("pyopia_web", "?"), version.get("pyopia", "?")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
