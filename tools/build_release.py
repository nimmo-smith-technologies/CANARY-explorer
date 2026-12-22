#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Build the offline release of CANARY-explorer for one operating system (see docs/DESIGN-release-file.md).

    python tools/build_release.py [--target linux-x86_64|windows-x86_64|macos-arm64] [--out DIR] [--cache DIR] [--no-check]
    python tools/build_release.py --check-only DIR

The release is a zip holding a standalone Python, numpy and scipy (the files pinned in tools/release-inputs.json, each checked against its
sha256), the canary_explorer package, a launcher, the licence files and version.json; next to it, SHA256SUMS. Python and the wheels are
unpacked from the downloaded files directly (nothing is run from them to build), so a release for any target can be assembled on any
system; the check at the end runs the release only when the target is the system the build runs on.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INPUTS = Path(__file__).resolve().parent / "release-inputs.json"
NAME = "CANARY-explorer"

LAUNCHERS = {
    "linux": ("CANARY-explorer.sh", "#!/bin/sh\ncd \"$(dirname \"$0\")\" || exit 1\nPYTHONPATH=app exec runtime/bin/python3 -s -B -m canary_explorer.cli \"$@\"\n"),
    "macos": ("CANARY-explorer.command", "#!/bin/sh\ncd \"$(dirname \"$0\")\" || exit 1\nPYTHONPATH=app exec runtime/bin/python3 -s -B -m canary_explorer.cli \"$@\"\n"),
    "windows": ("CANARY-explorer.bat", "@echo off\r\ncd /d \"%~dp0\"\r\nset PYTHONPATH=app\r\nruntime\\python.exe -s -B -m canary_explorer.cli %*\r\n"),
}
README = """CANARY-explorer {version} for {target}

Starting
  {start}
  A browser tab opens. Choose the folder of runs (or one run) when asked. Quit, at the top right of the page, stops the program.
  Nothing is installed and the program does not change the data. It needs no network.

Checking the file
  Compare the SHA-256 of the zip with the line for it in SHA256SUMS ({check}).

This program is not signed
  {warning}

Updating
  Unpack a newer release beside this one (or over it) and start that one instead.

Source and licence
  AGPL-3.0-or-later; see LICENSE and LICENSING.md. The source of this build is described in SOURCE.txt.
  CANARY(R) is a registered trademark of Nimmo Smith Technologies Limited.
"""
START = {
    "linux": "Run CANARY-explorer.sh (in a file manager: open it with 'Run'; or in a terminal: ./CANARY-explorer.sh).",
    "macos": "Open CANARY-explorer.command.",
    "windows": "Open CANARY-explorer.bat.",
}
CHECK = {"linux": "sha256sum -c SHA256SUMS", "macos": "shasum -a 256 -c SHA256SUMS", "windows": "certutil -hashfile <zip> SHA256"}
WARNING = {
    "linux": "Mark CANARY-explorer.sh as executable if the file manager has not kept that (chmod +x CANARY-explorer.sh).",
    "macos": "macOS may say the file cannot be opened because the developer cannot be verified. Control-click the file, choose Open, and confirm.",
    "windows": "Windows may show 'Windows protected your PC'. Choose More info, then Run anyway.",
}


def load_inputs():
    return json.loads(INPUTS.read_text(encoding="utf-8"))


def host_target():
    system = {"Linux": "linux", "Windows": "windows", "Darwin": "macos"}.get(platform.system())
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x86_64" if machine in ("x86_64", "amd64") else machine
    return "{}-{}".format(system, arch)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(entry, cache):
    """The downloaded file of an input ({"url", "sha256"}), in `cache`, checked against its sha256; a file that does not match is removed."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / entry["sha256"]
    if path.exists() and sha256_of(path) == entry["sha256"]:
        return path
    part = path.with_suffix(".part")
    print("downloading {}".format(entry["url"]))
    with urllib.request.urlopen(entry["url"]) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f)
    got = sha256_of(part)
    if got != entry["sha256"]:
        part.unlink()
        raise SystemExit("build_release: {} has sha256 {}, expected {}".format(entry["url"], got, entry["sha256"]))
    part.replace(path)
    return path


def extract_python(archive, dest):
    """Unpack the standalone Python (a tar.gz with one top folder, python/) as dest/python. The data filter refuses members and links that
    leave the folder, absolute paths and special files."""
    dest = Path(dest)
    with tarfile.open(archive) as tar:
        for name in tar.getnames():
            if Path(name).parts[:1] != ("python",):
                raise SystemExit("build_release: unexpected member {!r} in the Python archive".format(name))
        dest.mkdir(parents=True, exist_ok=True)
        tar.extractall(dest, filter="data")
    return dest / "python"


def site_packages(runtime):
    found = [p for p in (runtime / "Lib" / "site-packages", *sorted((runtime / "lib").glob("python3.*/site-packages"))) if p.is_dir()]
    if not found:
        raise SystemExit("build_release: no site-packages folder in the Python build")
    return found[0]


def extract_wheel(wheel, site):
    """Unpack a wheel (a zip) into site-packages. Names that leave site-packages are refused."""
    site = Path(site).resolve()
    with zipfile.ZipFile(wheel) as z:
        for info in z.infolist():
            target = (site / info.filename).resolve()
            if site not in target.parents and target != site:
                raise SystemExit("build_release: {!r} in a wheel leaves site-packages".format(info.filename))
        z.extractall(site)
        for info in z.infolist():                      # keep the executable bit of the libraries
            mode = info.external_attr >> 16
            if mode and not info.is_dir():
                os.chmod(site / info.filename, mode & 0o7777 | stat.S_IRUSR | stat.S_IWUSR)


# Parts of the standalone Python that the program never uses (next to site-packages, or in the top folder)
UNUSED_STDLIB = ("idlelib", "ensurepip", "turtledemo", "tkinter", "test")
UNUSED_TOP = ("share", "include")


def prune(runtime):
    """Remove what is not needed to run: bytecode caches, pip, unused parts of the standard library and the test folders of numpy and scipy."""
    for p in list(runtime.rglob("__pycache__")):
        shutil.rmtree(p, ignore_errors=True)
    site = site_packages(runtime)
    victims = [site.parent / n for n in UNUSED_STDLIB] + [runtime / n for n in UNUSED_TOP] + list(site.glob("pip")) + list(site.glob("pip-*"))
    for p in victims:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    for pkg in ("numpy", "scipy"):
        for p in list((site / pkg).rglob("tests")):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True).stdout.strip()


def package_version():
    ns = {}
    exec((ROOT / "src" / "canary_explorer" / "__init__.py").read_text(encoding="utf-8"), ns)
    return ns["__version__"]


def add_process(top, source, inputs, cache):
    """The pyopia-web build in top/process, locked to holograms (tools/prepare_process.py). `source` is a release zip or a build folder, or None for
    the pyopia-web release pinned in the inputs (downloaded and checked against its sha256), or False for none, which leaves the Process tab out."""
    if source is False:
        return None
    if source is None:
        if not inputs.get("process"):
            return None
        source = fetch(inputs["process"], cache)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import prepare_process
    return prepare_process.prepare(source, top / "process")


def process_source(web):
    """The lines of SOURCE.txt about the pyopia-web build in process/ (none without one): where its source is, and where its licences are."""
    if not web:
        return ""
    version = str(web.get("pyopia_web", ""))
    where = "tag v{}".format(version) if re.fullmatch(r"\d+\.\d+\.\d+", version) else "the commit named {!r} in its version.json".format(version)
    return ("The Process tab (process/) is pyopia-web {}, built from {} of https://github.com/nimmo-smith-technologies/pyopia-web (AGPL-3.0-or-later); "
            "its licence and the licences of what it carries are process/LICENSE and process/THIRD_PARTY_LICENSES.md, its versions process/version.json.\n"
            ).format(version, where)


def assemble(target, out, cache, inputs=None, process=None):
    """The release folder for `target` in `out`; returns its path. `process` is a pyopia-web build to include, by default the pinned one (see add_process)."""
    inputs = inputs or load_inputs()
    spec = inputs["targets"][target]
    system = target.split("-")[0]
    top = Path(out) / NAME
    if top.exists():
        shutil.rmtree(top)
    top.mkdir(parents=True)
    runtime = extract_python(fetch(spec["python"], cache), top)
    runtime.rename(top / "runtime")
    runtime = top / "runtime"
    site = site_packages(runtime)
    for wheel in spec["wheels"]:
        extract_wheel(fetch(wheel, cache), site)
    prune(runtime)
    shutil.copytree(ROOT / "src" / "canary_explorer", top / "app" / "canary_explorer", ignore=shutil.ignore_patterns("__pycache__"))
    web = add_process(top, process, inputs, cache)
    launcher, text = LAUNCHERS[system]
    with open(top / launcher, "w", newline="") as f:
        f.write(text)
    (top / launcher).chmod(0o755)
    version = package_version()
    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    (top / "README.txt").write_text(README.format(version=version, target=target, start=START[system], check=CHECK[system], warning=WARNING[system]),
                                    encoding="utf-8")
    for name in ("LICENSE", "LICENSING.md"):
        shutil.copy2(ROOT / name, top / name)
    (top / "SOURCE.txt").write_text(
        "CANARY-explorer {} was built from commit {}{} of https://github.com/nimmo-smith-technologies/CANARY-explorer.\n"
        "The source is the app/ folder and the repository at that commit; Python, numpy and scipy carry their own licences inside runtime/.\n"
        .format(version, commit, " (with uncommitted changes)" if dirty else "") + process_source(web), encoding="utf-8")
    (top / "version.json").write_text(json.dumps({
        "name": NAME, "version": version, "target": target, "source_commit": commit, "source_dirty": dirty,
        "python": inputs["python"], "wheels": {w["name"]: w["sha256"] for w in spec["wheels"]},
        "pyopia_web": web or None}, indent=2) + "\n", encoding="utf-8")
    return top


def write_zip(top, zip_path):
    """Zip the release folder, keeping modes and links (a link is stored as a link), in a fixed order (by stored name, the same on every system:
    sorting the paths themselves is case-insensitive on Windows)."""
    top = Path(top)
    entries = []
    for path in top.rglob("*"):
        arc = "{}/{}".format(top.name, path.relative_to(top).as_posix())
        entries.append((arc + "/" if path.is_dir() and not path.is_symlink() else arc, path))
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, path in sorted(entries, key=lambda e: e[0]):
            st = path.lstat()
            info = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
            info.external_attr = (st.st_mode & 0xFFFF) << 16
            if path.is_symlink():
                info.compress_type = zipfile.ZIP_STORED
                z.writestr(info, os.readlink(path))
            elif path.is_dir():
                info.external_attr |= 0x10
                z.writestr(info, b"")
            else:
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, path.read_bytes())


def write_sums(zip_path):
    zip_path = Path(zip_path)
    line = "{}  {}\n".format(sha256_of(zip_path), zip_path.name)
    (zip_path.parent / "SHA256SUMS").write_text(line, encoding="utf-8")
    return line


def check(top, system):
    """Run the release as a user would: its own Python, no PYTHONPATH from outside, a synthetic run, a plane, then Quit."""
    top = Path(top).resolve()
    sys.path.insert(0, str(ROOT / "tests"))
    import helpers
    py = top / "runtime" / ("python.exe" if system == "windows" else "bin/python3")
    with tempfile.TemporaryDirectory() as data:
        helpers.make_run(data, "20260101T000000", 1, width=1280, height=720)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env["PYTHONPATH"] = "app"
        env["PYTHONUNBUFFERED"] = "1"                  # the start line is read from a pipe
        proc = subprocess.Popen([str(py), "-s", "-B", "-m", "canary_explorer.cli", data, "--no-browser", "--port", "0"], cwd=top, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            line = proc.stdout.readline()
            url = line.split(" at ")[1].split(" ")[0]
            with urllib.request.urlopen(url + "api/runs") as r:
                assert json.loads(r.read())["runs"][0]["frames"] == 1, "the run is not listed"
            with urllib.request.urlopen(url + "api/preview/plane.png?src=run&run=20260101T000000&z=5") as r:
                assert r.read(8) == b"\x89PNG\r\n\x1a\n", "no PNG for a plane"
            with urllib.request.urlopen(url + "api/process") as r:
                assert json.loads(r.read())["available"] == (top / "process").is_dir(), "the process folder is not served"
            if (top / "process").is_dir():
                with urllib.request.urlopen(url + "process/") as r:
                    assert b"pyopia" in r.read(20000).lower(), "the Process page is not served"
            req = urllib.request.Request(url + "api/quit", data=b"{}", headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req).read()
            proc.wait(timeout=20)
        finally:
            if proc.poll() is None:
                proc.kill()
    print("check: the release lists a run, reconstructs a plane{} and quits".format(", serves the Process page" if (top / "process").is_dir() else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--target", default=host_target(), help="default: this system ({})".format(host_target()))
    ap.add_argument("--out", default=str(ROOT / "dist"), help="where the release is built (default: dist/)")
    ap.add_argument("--cache", default=str(ROOT / "dist" / "downloads"), help="where downloaded inputs are kept")
    ap.add_argument("--process", help="a pyopia-web release zip or build folder to include for the Process tab (default: the release pinned in the inputs)")
    ap.add_argument("--no-process", action="store_true", help="leave the Process tab out")
    ap.add_argument("--no-check", action="store_true", help="do not run the finished release")
    ap.add_argument("--check-only", metavar="DIR", help="only run the unpacked release in DIR (the folder that holds runtime/ and app/) for this system, as the check at the end of a build does")
    args = ap.parse_args(argv)
    if args.check_only:
        check(args.check_only, host_target().split("-")[0])
        return 0
    inputs = load_inputs()
    if args.target not in inputs["targets"]:
        raise SystemExit("build_release: no inputs for {}; choose one of {}".format(args.target, ", ".join(inputs["targets"])))
    out = Path(args.out)
    top = assemble(args.target, out, args.cache, inputs, False if args.no_process else args.process)
    system = args.target.split("-")[0]
    if not args.no_check and args.target == host_target():
        check(top, system)
    elif not args.no_check:
        print("check: skipped, {} is not this system ({})".format(args.target, host_target()))
    zip_path = out / "{}-{}-{}.zip".format(NAME, package_version(), args.target)
    write_zip(top, zip_path)
    print("built {} ({:.1f} MB)\n{}".format(zip_path, zip_path.stat().st_size / 1e6, write_sums(zip_path).strip()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
