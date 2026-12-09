# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The local web server of the viewer: the page, its files and the calls of the Preview page's API, on 127.0.0.1 only.

    GET /                         the page (static/shell.html with the viewer markup, static/viewer.html, inserted)
    GET /preview.js, /preview.css, /style.css, /shell.css, /shim.js, /folder.js
    GET /api/runs                 JSON: {"runs": [{"name", "frames", "aux"}]}
    GET /api/preview/info         JSON: availability, default settings, frame size
    GET /api/preview/frame        JSON: ?run=NAME[&index=N] the number of frames in a run and the name of frame N
    GET /api/preview/plane.png    the image of one plane (query: see reconstruct.parse); the frame's external pressure and temperature are in
                                  the X-Pressure-Dbar and X-Temperature-C headers when it has them;
                                  with bgmode=fixed|local (and bgn, bgstat) the frame is corrected by a background made from frames of its own
                                  run, described in X-Background (and X-Background-Warn)
    GET /api/folder               JSON: the folder being explored ({"folder": path or null, "only": run name or null})
    GET /api/folders              JSON: ?path=ABSOLUTE_PATH (default: the home folder) the folders inside it, for choosing the data folder
    POST /api/folder              JSON {"path": ABSOLUTE_PATH}: explore that folder of runs (or run)
    POST /api/quit                stop the server
    GET /api/process              JSON: {"available": whether the pyopia-web build is there, "version": its version.json or null}
    GET /process/...              the files of the pyopia-web build in the process folder (the Process tab shows /process/ in a frame)
    GET /api/branding             404: the page works without it
Requests with a Host other than the loopback address are refused (a page on another site cannot read the data through the browser).
The two POST calls take only a JSON body from the page itself (an Origin that is not this server's own address is refused), so a page
on another site cannot change the folder or stop the server; every other method is refused.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .reconstruct import PreviewUnavailable
from .service import Service, Superseded, list_folders

STATIC = Path(__file__).resolve().parent / "static"
# the pyopia-web build for the Process tab: a folder beside the program (the repository's top folder, or the release's), put there by
# tools/prepare_process.py; the folder may be absent
PROCESS = Path(__file__).resolve().parents[3] / "process"
TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".wasm": "application/wasm",
    ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
    ".zip": "application/zip", ".whl": "application/zip", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
}
FILES = {
    "/process.js": ("process.js", "text/javascript; charset=utf-8"),
    "/preview.js": ("preview.js", "text/javascript; charset=utf-8"),
    "/preview.css": ("preview.css", "text/css; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/shell.css": ("shell.css", "text/css; charset=utf-8"),
    "/shim.js": ("shim.js", "text/javascript; charset=utf-8"),
    "/folder.js": ("folder.js", "text/javascript; charset=utf-8"),
}
LOOPBACK = ("127.0.0.1", "localhost", "::1")
MAX_BODY = 4096
# (response header, key of Service.render's details["sensors"]): sent only for a frame that has the value
SENSOR_HEADERS = (("X-Pressure-Dbar", "pressure_dbar"), ("X-Temperature-C", "temperature_c"))


def background_headers(info):
    """X-Background (what the background was made of) and X-Background-Warn (what may make it unsuitable) for a corrected frame."""
    if not info:
        return []
    out = [("X-Background", info["text"])]
    if info["warn"]:
        out.append(("X-Background-Warn", "; ".join(info["warn"])))
    return out


def page():
    shell = (STATIC / "shell.html").read_text(encoding="utf-8")
    viewer = (STATIC / "viewer.html").read_text(encoding="utf-8")
    marker = "<!-- viewer: the markup synced from CANARY (static/viewer.html), inserted by the server -->\n"
    if marker not in shell:
        raise RuntimeError("shell.html has no viewer marker")
    return shell.replace(marker, viewer).encode("utf-8")


def process_file(root, rel):
    """The file of the pyopia-web build at `rel` (a path below the build's folder, already without its /process/ prefix; empty for the page),
    or None: only a regular file inside the folder, reached without a link on the way."""
    if root is None or not Path(root).is_dir():
        return None
    root = Path(root).resolve()
    parts = [x for x in unquote(rel).split("/") if x] or ["index.html"]
    if any(x in (".", "..") or "\\" in x or "\0" in x or ":" in x for x in parts):
        return None
    walk = root
    for x in parts:
        walk = walk / x
        if walk.is_symlink():
            return None
    return walk if walk.is_file() else None


def process_info(root):
    """{"available": bool, "version": the build's version.json or None}."""
    index = process_file(root, "index.html")
    version = None
    meta = process_file(root, "version.json")
    if meta is not None:
        try:
            version = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return {"available": index is not None, "version": version}


def make_handler(service, process_dir=PROCESS):
    html = page()

    class Handler(BaseHTTPRequestHandler):
        server_version = "canary-explorer"

        def log_message(self, fmt, *args):
            pass

        def _send(self, code, body, ctype, headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code, obj):
            self._send(code, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            host = urlsplit("//" + (self.headers.get("Host") or "")).hostname
            if host not in LOOPBACK:
                return self._json(403, {"ok": False, "error": "not a loopback address"})
            url = urlsplit(self.path)
            path = url.path
            if path == "/":
                return self._send(200, html, "text/html; charset=utf-8")
            if path == "/process":
                self.send_response(301)
                self.send_header("Location", "/process/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            if path.startswith("/process/"):
                target = process_file(process_dir, path[len("/process/"):])
                if target is None:
                    return self._json(404, {"ok": False, "error": "not found"})
                return self._send(200, target.read_bytes(), TYPES.get(target.suffix.lower(), "application/octet-stream"))
            if path in FILES:
                name, ctype = FILES[path]
                return self._send(200, (STATIC / name).read_bytes(), ctype)
            if path.startswith("/api/"):
                return self._api(path, {k: v[0] for k, v in parse_qs(url.query).items()})
            return self._json(404, {"ok": False, "error": "not found"})

        def _api(self, path, q):
            try:
                if path == "/api/runs":
                    return self._json(200, service.runs())
                if path == "/api/preview/info":
                    return self._json(200, service.info())
                if path == "/api/process":
                    return self._json(200, process_info(process_dir))
                if path == "/api/folder":
                    return self._json(200, service.folder())
                if path == "/api/folders":
                    return self._json(200, list_folders(q.get("path") or None))
                if path == "/api/preview/frame":
                    return self._json(200, service.frame_info(q.get("run", ""), q.get("index")))
                if path == "/api/preview/plane.png":
                    body, d = service.render(q)
                    return self._send(200, body, "image/png", headers=[
                        ("X-Lo", "%.6g" % d["lo"]), ("X-Hi", "%.6g" % d["hi"]), ("X-Cache", d["cache"]),
                        ("X-Source", d["source"]), ("X-View", d["view"]), ("X-Frame", "0"),
                        ("Server-Timing", "recon;dur=%.1f, scale;dur=%.1f" % (d["recon"] * 1e3, d["scale"] * 1e3))]
                        + [(h, "%.6g" % d["sensors"][k]) for h, k in SENSOR_HEADERS if k in d["sensors"]]
                        + background_headers(d["background"]))
                return self._json(404, {"ok": False, "error": "not found"})
            except Superseded:
                return self._json(409, {"ok": False, "superseded": True})
            except PreviewUnavailable as exc:
                return self._json(503, {"ok": False, "error": str(exc)})
            except FileNotFoundError as exc:
                return self._json(404, {"ok": False, "error": str(exc) or "not found"})
            except (ValueError, OSError) as exc:
                return self._json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:
                return self._json(500, {"ok": False, "error": "the preview failed: {}".format(exc)})

        def _refuse(self):
            self._json(405, {"ok": False, "error": "read only"})

        def do_POST(self):
            """The calls that change what is served: the folder, and stopping. Only from this server's own page, with a JSON body."""
            host_header = self.headers.get("Host") or ""
            if urlsplit("//" + host_header).hostname not in LOOPBACK:
                return self._json(403, {"ok": False, "error": "not a loopback address"})
            path = urlsplit(self.path).path
            if path not in ("/api/folder", "/api/quit"):
                return self._refuse()
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + host_header:
                return self._json(403, {"ok": False, "error": "not from this page"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                return self._json(415, {"ok": False, "error": "JSON only"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if not 0 <= n <= MAX_BODY:
                    return self._json(413, {"ok": False, "error": "request too large"})
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("the body must be a JSON object")
                if path == "/api/quit":
                    self._json(200, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return None
                return self._json(200, service.set_folder(body.get("path")))
            except (ValueError, OSError) as exc:
                return self._json(400, {"ok": False, "error": str(exc)})

        do_PUT = do_DELETE = do_PATCH = _refuse

    return Handler


def make_server(service, port=0, process_dir=PROCESS):
    """A server for `service` on 127.0.0.1 (port 0: any free one); `process_dir` holds the pyopia-web build for the Process tab."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(service, process_dir))
    server.daemon_threads = True
    return server
