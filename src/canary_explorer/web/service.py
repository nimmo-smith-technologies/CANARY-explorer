# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""What the viewer asks of the data: the runs in a folder, the frames of a run and the picture of one plane.

The calls and the shapes of their answers are those of the instrument's Preview page, because the page (static/preview.js) is the same.
A run is addressed by its name only. The reconstruction is reconstruct.py (synced); this module finds the frame, keeps recent frames
and names in memory, and answers one request at a time; a request older than one already seen from the same page is dropped.
"""
import collections
import os
import re
import threading
from pathlib import Path

from . import png, reconstruct
from .reconstruct import DEFAULTS, PreviewUnavailable, _int, _numpy, parse, read_tiff_gray8

WIDTH, HEIGHT = 1280, 720          # the frame of the instrument
FRAME_RE = re.compile(r"^frame_(\d{8}T\d{6})_(\d{3})ms_(\d{6})\.tiff$")
RUN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
AUX_KEYS = ("station_id", "note")
FRAME_CACHE = 3
NAME_CACHE = 2


class Superseded(Exception):
    """A newer request from the same page arrived before this one started."""


def valid_run(name):
    return bool(RUN_RE.match(name)) and name not in (".", "..")


def frame_description(path):
    """The metadata text (the TIFF's ImageDescription) of a frame file, or "" if it cannot be read."""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(8)
            if len(head) < 8 or head[:4] != b"II*\x00":
                return ""
            f.seek(int.from_bytes(head[4:8], "little"))
            n = int.from_bytes(f.read(2), "little")
            for _ in range(min(n, 64)):
                tag, typ, count, value = struct.unpack("<HHII", f.read(12))
                if tag == 270 and typ == 2 and 0 < count <= 4096:
                    f.seek(value)
                    return f.read(count).rstrip(b"\x00").decode("ascii", "replace")
    except (OSError, struct.error):
        pass
    return ""


def frame_aux(path):
    """{"station_id": text, "note": text, "refractive_index": number or None} from a frame's metadata."""
    out = dict(dict.fromkeys(AUX_KEYS, ""), refractive_index=None)
    for part in frame_description(path).split(";"):
        key, _, value = part.partition("=")
        if key in AUX_KEYS:
            out[key] = value
        elif key == "refractive_index":
            try:
                out[key] = float(value)
            except ValueError:
                pass
    return out


def frame_sensors(path):
    """{"pressure_dbar": number, "temperature_c": number} from a frame's metadata: the external sensors' readings at the frame (a key is
    left out when the frame has no value for it: not recorded, or NA because the sensor did not answer)."""
    out = {}
    for part in frame_description(path).split(";"):
        key, _, value = part.partition("=")
        if key in ("pressure_dbar", "temperature_c"):
            try:
                out[key] = float(value)
            except ValueError:
                pass
    return out


def run_folder(path):
    """(root, only): the folder of runs to serve and, when `path` is itself a run, its name (else None)."""
    path = Path(path).resolve()
    with os.scandir(path) as entries:
        has_frames = any(FRAME_RE.match(e.name) for e in entries)
    if has_frames:
        if not valid_run(path.name):
            raise ValueError("the run's folder name {!r} is not usable (letters, digits, . _ -; at most 64)".format(path.name))
        return path.parent, path.name
    return path, None


def _is_run(path):
    """Whether a folder holds frames of the instrument (it is looked at without following links)."""
    try:
        with os.scandir(path) as entries:
            return any(FRAME_RE.match(e.name) for e in entries)
    except OSError:
        return False


def roots():
    """Where browsing can start besides the home folder: the drives on Windows, the top folder elsewhere."""
    if os.name == "nt":
        return [d + ":\\" for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(d + ":\\")]
    return ["/"]


def list_folders(path=None, limit=300):
    """The folders inside `path` (the home folder when None), for choosing the data folder: {"path", "parent", "home", "roots", "is_run",
    "entries": [{"name", "path", "is_run"}]}. Only folders are listed, without hidden names and links; `is_run` marks one that holds frames
    (looked at for the first `limit` only). ValueError or OSError for a path that is not a readable folder."""
    home = Path.home()
    here = Path(path if path else home)
    if not here.is_absolute():
        raise ValueError("the path must be absolute")
    here = here.resolve()
    if not here.is_dir():
        raise ValueError("{} is not a folder".format(here))
    entries = []
    with os.scandir(here) as it:
        for e in it:
            try:
                if e.name.startswith(".") or e.is_symlink() or not e.is_dir():
                    continue
            except OSError:
                continue
            entries.append(e)
    entries.sort(key=lambda e: e.name.lower())
    out = [{"name": e.name, "path": str(here / e.name), "is_run": i < limit and _is_run(e.path)} for i, e in enumerate(entries)]
    return {"path": str(here), "parent": str(here.parent) if here.parent != here else None, "home": str(home), "roots": roots(),
            "is_run": _is_run(here), "entries": out}


class Service:
    def __init__(self, root=None, only=None, width=WIDTH, height=HEIGHT, fft_workers=4):
        self.root, self.only = (Path(root) if root is not None else None), only
        self.width, self.height = width, height
        self._lock = threading.Lock()              # one reconstruction at a time
        self._seq_lock = threading.Lock()
        self._newest = collections.OrderedDict()   # newest request number seen per page
        self._frames = collections.OrderedDict()
        self._names = collections.OrderedDict()
        self._renderer = reconstruct.PlaneRenderer(fft_workers)

    # -- what the page asks first -------------------------------------------------------------------------------
    def info(self):
        ok, reason = True, None
        try:
            _numpy()
        except PreviewUnavailable as exc:
            ok, reason = False, str(exc)
        return {"available": ok, "reason": reason, "defaults": dict(DEFAULTS),
                "frame": {"width": self.width, "height": self.height}, "busy": None, "capture": None, "aux": None, "live": None}

    def folder(self):
        """{"folder": the folder being explored (the run's own folder when one run is served) or None, "only": that run's name or None}."""
        if self.root is None:
            return {"folder": None, "only": None}
        return {"folder": str(self.root / self.only) if self.only else str(self.root), "only": self.only}

    def set_folder(self, path):
        """Explore another folder of runs (or one run). ValueError or OSError for a path that cannot be used."""
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ValueError("the path must be absolute")
        if not os.path.isdir(path):
            raise ValueError("{} is not a folder".format(path))
        root, only = run_folder(path)
        with self._seq_lock, self._lock:
            self.root, self.only = root, only
            self._frames.clear()
            self._names.clear()
            self._newest.clear()
        return self.folder()

    def runs(self):
        """{"runs": [...]}, newest first (by name): name, frames and aux, which is all the page reads."""
        if self.root is None:
            return {"runs": []}
        out = []
        for e in os.scandir(self.root):
            if not valid_run(e.name) or e.is_symlink() or not e.is_dir() or (self.only and e.name != self.only):
                continue
            names = self._frame_names(e.name)
            out.append({"name": e.name, "frames": len(names),
                        "aux": frame_aux(self.root / e.name / names[0]) if names else dict(dict.fromkeys(AUX_KEYS, ""), refractive_index=None)})
        out.sort(key=lambda r: r["name"], reverse=True)
        return {"runs": out}

    def frame_info(self, run, index=None):
        """Number of frames in a run, and the name of frame `index` (0-based) if given."""
        names = self._frame_names(run)
        out = {"run": run, "count": len(names)}
        if index is not None:
            i = int(index)
            if not 0 <= i < len(names):
                raise ValueError("frame {} is not in {} ({} frames)".format(i, run, len(names)))
            out.update(index=i, name=names[i])
        return out

    # -- sources ------------------------------------------------------------------------------------------------
    def _frame_names(self, run):
        if self.root is None or not valid_run(run) or (self.only and run != self.only):
            raise FileNotFoundError(run)
        base = self.root / run
        if base.is_symlink() or not base.is_dir():
            raise FileNotFoundError(run)
        mtime = base.stat().st_mtime_ns
        hit = self._names.get(run)
        if hit and hit[0] == mtime:
            self._names.move_to_end(run)
            return hit[1]
        names = sorted(e.name for e in os.scandir(base) if FRAME_RE.match(e.name) and not e.is_symlink())
        self._names[run] = (mtime, names)
        while len(self._names) > NAME_CACHE:
            self._names.popitem(last=False)
        return names

    def _source(self, q):
        """(source id, display name, frame, background) for the request."""
        if q.get("src") != "run":
            raise ValueError("src must be run")
        run = q.get("run", "")
        names = self._frame_names(run)
        if not names:
            raise FileNotFoundError("{} has no frames".format(run))
        name = names[_int(q, "index", 0, 0, len(names) - 1)]
        sid = "run:{}/{}".format(run, name)
        if sid not in self._frames:
            self._frames[sid] = read_tiff_gray8(self.root / run / name, self.width, self.height)
        self._frames.move_to_end(sid)
        while len(self._frames) > FRAME_CACHE:
            self._frames.popitem(last=False)
        return sid, name[:-len(".tiff")], self._frames[sid], None

    # -- the request --------------------------------------------------------------------------------------------
    def render(self, q):
        """(PNG bytes, details) for a plane request (query parameters as a dict of strings). PreviewUnavailable, Superseded,
        FileNotFoundError or ValueError."""
        _numpy()
        cid = q.get("cid", "")
        p = parse(q, self.width, self.height)
        seq = _int(q, "seq", 0, 0, 2 ** 62)
        with self._seq_lock:
            self._newest[cid] = max(self._newest.get(cid, 0), seq)
            self._newest.move_to_end(cid)
            while len(self._newest) > 64:
                self._newest.popitem(last=False)
        with self._lock:
            if seq < self._newest.get(cid, 0):
                raise Superseded()
            sid, name, frame, bg = self._source(q)
            rows, width, height, desc, d = self._renderer.render(sid, name, frame, bg, p)
            d["sensors"] = frame_sensors(self.root / sid[len("run:"):])
            return png.encode_raw(width, height, rows, desc, 1), d
