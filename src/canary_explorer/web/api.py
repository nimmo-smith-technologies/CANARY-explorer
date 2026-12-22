# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""The calls of the Preview page's API that need no HTTP server: a request (path, query) in, a response (status, body, content type, headers) out.

Both editions answer the viewer with this: the local server (server.py) and the web edition, whose worker runs it inside the browser (see
docs of the web edition). Only what concerns the service is here (the runs, the frame, the settings, the plane); the server adds what is
its own (the folder dialog, the Process files, stopping).
"""
import json

from .reconstruct import PreviewUnavailable
from .service import Superseded

# (response header, key of Service.render's details["sensors"]): sent only for a frame that has the value
SENSOR_HEADERS = (("X-Pressure-Dbar", "pressure_dbar"), ("X-Temperature-C", "temperature_c"))
JSON = "application/json; charset=utf-8"


def background_headers(info):
    """X-Background (what the background was made of) and X-Background-Warn (what may make it unsuitable) for a corrected frame."""
    if not info:
        return []
    out = [("X-Background", info["text"])]
    if info["warn"]:
        out.append(("X-Background-Warn", "; ".join(info["warn"])))
    return out


def _json(code, obj):
    return code, json.dumps(obj).encode("utf-8"), JSON, []


def get(service, path, q, local=None):
    """(status, body bytes, content type, [(header, value)]) for GET `path` with the query `q` (a dict of strings). `local` maps further paths
    to functions of the query returning something JSON-able (what a particular host adds); an unknown path is 404."""
    try:
        if path == "/api/runs":
            return _json(200, service.runs())
        if path == "/api/preview/info":
            return _json(200, service.info())
        if path == "/api/preview/frame":
            return _json(200, service.frame_info(q.get("run", ""), q.get("index")))
        if path == "/api/preview/frame.tiff":
            name, data = service.frame_file(q.get("run", ""), q.get("index", ""))
            return 200, data, "image/tiff", [("X-Frame-Name", name)]
        if path == "/api/preview/plane.png":
            body, d = service.render(q)
            return 200, body, "image/png", [
                ("X-Lo", "%.6g" % d["lo"]), ("X-Hi", "%.6g" % d["hi"]), ("X-Cache", d["cache"]),
                ("X-Source", d["source"]), ("X-View", d["view"]), ("X-Frame", "0"),
                ("Server-Timing", "recon;dur=%.1f, scale;dur=%.1f" % (d["recon"] * 1e3, d["scale"] * 1e3))] \
                + [(h, "%.6g" % d["sensors"][k]) for h, k in SENSOR_HEADERS if k in d["sensors"]] \
                + background_headers(d["background"])
        if local and path in local:
            return _json(200, local[path](q))
        return _json(404, {"ok": False, "error": "not found"})
    except Superseded:
        return _json(409, {"ok": False, "superseded": True})
    except PreviewUnavailable as exc:
        return _json(503, {"ok": False, "error": str(exc)})
    except FileNotFoundError as exc:
        return _json(404, {"ok": False, "error": str(exc) or "not found"})
    except (ValueError, OSError) as exc:
        return _json(400, {"ok": False, "error": str(exc)})
    except Exception as exc:
        return _json(500, {"ok": False, "error": "the preview failed: {}".format(exc)})
