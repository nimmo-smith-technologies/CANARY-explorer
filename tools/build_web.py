#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Assemble the web edition (the viewer running in the browser through Pyodide) into a folder that is only static files.

    python tools/build_web.py [--out DIR] [--cache DIR] [--runtime ZIP_OR_FOLDER] [--serve [PORT]] [--lan]

The folder (default dist/web/) holds the page (the synced viewer files and webapp/), the Python of the viewer's service (src/canary_explorer/web/,
unchanged) and the Pyodide runtime with numpy and scipy, taken unchanged from the pyopia-web release pinned in tools/release-inputs.json (only those files; the
Process page of pyopia-web is not part of the web edition for now). sw.js lists every file with a version taken from their contents. --serve serves the folder
on 127.0.0.1 for trials (localhost counts as a secure context, so the saved copy works); --lan serves it on every interface instead, over plain http
(no saved copy there: the page says so), so that a phone on the same network can open it. See docs/DESIGN-release-file.md for the pinned inputs.
"""
import argparse
import hashlib
import json
import shutil
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_release  # noqa: E402
import prepare_process  # noqa: E402
sys.path.insert(0, str(ROOT / "src"))
from canary_explorer.web import fragments  # noqa: E402
import tempfile  # noqa: E402

WEB = ROOT / "src" / "canary_explorer" / "web"
APP = ROOT / "webapp"
MARKER = ".canary-explorer-web"
VIEWER_MARKER = "<!-- viewer: the markup synced from CANARY (static/viewer.html), inserted by the build -->\n"
STATIC = ["style.css", "preview.css", "shell.css", "preview.js", "shim.js"]                       # from src/canary_explorer/web/static/
APP_FILES = ["worker.js", "webshim.js", "data.js", "offline.js", "webapp.css", "manifest.webmanifest"]
ICONS = ["icon-192.png", "icon-384.png", "icon-512.png", "icon-1024.png", "apple-touch-icon.png"]
PYTHON = ["__init__.py", "web/__init__.py", "web/api.py", "web/png.py", "web/reconstruct.py", "web/service.py"]    # under src/canary_explorer/
TYPES = {".wasm": "application/wasm", ".mjs": "text/javascript", ".js": "text/javascript", ".webmanifest": "application/manifest+json"}


def package_version():
    ns = {}
    exec((ROOT / "src" / "canary_explorer" / "__init__.py").read_text(encoding="utf-8"), ns)
    return ns["__version__"]


def prepare_out(out):
    out = Path(out)
    if out.exists():
        if not (out / MARKER).is_file() and any(out.iterdir()):
            raise SystemExit("build_web: {} exists and was not made by this script".format(out))
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / MARKER).write_text("made by tools/build_web.py\n", encoding="utf-8")
    return out


RUNTIME = ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]
PACKAGES = ["numpy", "scipy"]


def copy_runtime(source, out):
    """The Pyodide runtime, numpy and scipy (with what they depend on) from the pyopia-web release zip or build folder `source` into out/pyodide/,
    unchanged, with the licence notices of that build."""
    with tempfile.TemporaryDirectory() as work:
        build = Path(prepare_process.unpack(source, work))
        src = build / "pyodide"
        lock = json.loads((src / "pyodide-lock.json").read_text(encoding="utf-8"))["packages"]
        wanted, todo = set(), list(PACKAGES)
        while todo:
            name = todo.pop()
            if name not in wanted:
                if name not in lock:
                    raise SystemExit("build_web: {} is not in the runtime's package list".format(name))
                wanted.add(name)
                todo.extend(lock[name].get("depends", []))
        dest = out / "pyodide"
        dest.mkdir(parents=True)
        for name in RUNTIME + sorted(lock[n]["file_name"] for n in wanted):
            shutil.copy2(src / name, dest / name)
        shutil.copy2(build / "THIRD_PARTY_LICENSES.md", dest / "THIRD_PARTY_LICENSES.md")


def assemble(out, source):
    """The site in `out`, with the runtime from the pyopia-web release or build folder `source`; returns (the site's version, its file list)."""
    out = prepare_out(out)
    copy_runtime(source, out)
    for name in STATIC:
        shutil.copy2(WEB / "static" / name, out / name)
    for name in APP_FILES:
        shutil.copy2(APP / name, out / name)
    for name in ICONS:
        shutil.copy2(APP / "icons" / name, out / name)
    for name in PYTHON:
        (out / "py" / "canary_explorer" / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / "src" / "canary_explorer" / name, out / "py" / "canary_explorer" / name)
    page = (APP / "index.template.html").read_text(encoding="utf-8")
    if VIEWER_MARKER not in page:
        raise SystemExit("build_web: index.template.html has no viewer marker")
    page = page.replace(VIEWER_MARKER, (WEB / "static" / "viewer.html").read_text(encoding="utf-8"))
    sw = (APP / "sw.template.js").read_text(encoding="utf-8")
    (out / "index.html").write_text(page, encoding="utf-8")            # still without its shared text and build text; the version is taken from this state
    files = site_files(out)
    version = site_version(out, files)
    page = fragments.fill(page, "{} ({})".format(package_version(), version[:8]))
    (out / "index.html").write_text(page, encoding="utf-8")
    listed = [urllib.parse.quote(f) for f in files]
    (out / "sw.js").write_text(sw.replace("__VERSION__", version[:12]).replace("__FILES__", json.dumps(listed, indent=1)), encoding="utf-8")
    return version[:12], files


def site_files(out):
    """The files of the site to save for offline use, as paths below `out` (not sw.js, not dot files), in a fixed order."""
    out = Path(out)
    return sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file() and p.name != "sw.js" and not p.name.startswith("."))


def site_version(out, files):
    h = hashlib.sha256()
    for f in files:
        h.update(f.encode("utf-8") + b"\0" + hashlib.sha256((Path(out) / f).read_bytes()).digest())
    return h.hexdigest()


def serve(out, port, lan):
    import functools
    import http.server
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
    handler.func.extensions_map = dict(http.server.SimpleHTTPRequestHandler.extensions_map, **TYPES)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        extensions_map = handler.func.extensions_map
        def log_message(self, fmt, *args):
            pass
    with http.server.ThreadingHTTPServer(("0.0.0.0" if lan else "127.0.0.1", port), functools.partial(Quiet, directory=str(out))) as httpd:
        if lan:
            import socket
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("10.255.255.255", 1))
                    ip = s.getsockname()[0]
            except OSError:
                ip = "<this computer's address>"
            print("serving {} on every interface, plain http: http://{}:{}/  (stop with Ctrl-C)".format(out, ip, port), flush=True)
        else:
            print("serving {} at http://localhost:{}/  (stop with Ctrl-C)".format(out, port), flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "dist" / "web"), help="the folder to make (default: dist/web/)")
    ap.add_argument("--cache", default=str(ROOT / "dist" / "downloads"), help="where downloaded inputs are kept")
    ap.add_argument("--runtime", help="a pyopia-web release zip or build folder to take the Pyodide runtime from (default: the pinned release)")
    ap.add_argument("--serve", nargs="?", const=8800, type=int, metavar="PORT", help="serve the folder afterwards (default port 8800)")
    ap.add_argument("--lan", action="store_true", help="with --serve: on every interface, so that a phone on the network can open it (plain http)")
    args = ap.parse_args(argv)
    inputs = build_release.load_inputs()
    source = args.runtime
    if source is None:
        if not inputs.get("process"):
            raise SystemExit("build_web: no pyopia-web release is pinned in tools/release-inputs.json; give --runtime")
        source = build_release.fetch(inputs["process"], args.cache)
    version, files = assemble(args.out, source)
    size = sum((Path(args.out) / f).stat().st_size for f in files)
    print("built {} (version {}, {} files, {:.1f} MB to save)".format(args.out, version, len(files), size / 1e6))
    if args.serve is not None:
        serve(args.out, args.serve, args.lan)
    return 0


if __name__ == "__main__":
    sys.exit(main())
