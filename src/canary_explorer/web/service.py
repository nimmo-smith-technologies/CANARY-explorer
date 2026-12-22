# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""What the viewer asks of the data: the runs in a folder, the frames of a run and the picture of one plane.

The calls and the shapes of their answers are those of the instrument's Preview page, because the page (static/preview.js) is the same.
A run is addressed by its name only. The reconstruction is reconstruct.py (synced); this module finds the frame, keeps recent frames
and names in memory, and answers one request at a time; a request older than one already seen from the same page is dropped.
"""
import atexit
import collections
import os
import re
import shutil
import tempfile
import threading
import zipfile
from pathlib import Path
from zlib import error as zlib_error

from . import png, reconstruct
from .reconstruct import DEFAULTS, PreviewUnavailable, _int, _numpy, parse, read_tiff_gray8

WIDTH, HEIGHT = 1280, 720          # the frame of the instrument
FRAME_RE = re.compile(r"^frame_(\d{8}T\d{6})_(\d{3})ms_(\d{6})\.tiff$")
RUN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
AUX_KEYS = ("station_id", "note")
AUX_NUMBERS = ("refractive_index", "path_length_mm", "offset_mm")     # numbers a run's frames may carry (left out of a frame that has none)
FRAME_CACHE = 3
NAME_CACHE = 2
BG_CACHE = 3           # backgrounds kept (one is 3.7 MB)
BG_FRAME_CACHE = 24    # frames kept for backgrounds (one is 0.9 MB)
# settings that should agree between a background and the frame it corrects
BG_COMPARED = ("exposure_us", "gain", "laser_duty_pct", "laser_pulse_us", "laser_offset_us", "pixel_um")


ZIP_MEMBER_LIMIT = 16 * 1024 * 1024    # the largest frame taken from a zip (a frame is 0.9 MB)
ZIP_CACHE = 64                         # frames unpacked at a time (the rest are removed, oldest first)
ZIP_LIMIT = 200                        # zip files looked at in a folder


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


def frame_fields(path):
    """All the key=value pairs of a frame's metadata as a dict of text ({} when it has none)."""
    out = {}
    for part in frame_description(path).split(";"):
        key, sep, value = part.partition("=")
        if sep and key:
            out[key] = value
    return out


def empty_aux():
    return dict(dict.fromkeys(AUX_KEYS, ""), **dict.fromkeys(AUX_NUMBERS))


def frame_aux(path):
    """{"station_id": text, "note": text, "refractive_index": number, "path_length_mm": number, "offset_mm": number} from a frame's metadata (an
    empty string, or None for a number, for one the frame does not carry or whose value is not a number). offset_mm is the air-equivalent distance
    from the sensor to the outside face of the camera window; path_length_mm is the path length chosen when the run started."""
    out = empty_aux()
    for part in frame_description(path).split(";"):
        key, _, value = part.partition("=")
        if key in AUX_KEYS:
            out[key] = value
        elif key in AUX_NUMBERS:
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


def _run_name(folder, fallback):
    """The run's name from the folder it was in inside a zip, else the fallback (the zip's own name)."""
    for c in (folder, re.sub(r"[^A-Za-z0-9._-]", "_", folder or "").lstrip("._-")[:64]):
        if c and RUN_RE.match(c):
            return c
    return fallback


class ZipRuns:
    """The runs inside zip files of the instrument's output (a folder of frame_*.tiff files per run, stored or deflated), read where they are.
    The zip's index is read once; a frame is unpacked into a temporary folder when it is asked for, and the oldest unpacked frames are removed.
    A run's name is the folder it is in inside the zip (else the zip's name); runs of the same name in different zips are one run, and a name
    already taken (`taken`) or used by another folder of the same zip gets a number added. `runs` is {run name: {frame name: (zip, member)}}."""

    def __init__(self, paths, taken=()):
        self.runs = {}
        self.bad = []                  # (zip path, why) for a zip that could not be read
        self.skipped = 0               # entries that are not frames of the instrument (events.log not counted)
        self._origin = {}              # run name: (zip path, folder inside the zip) it first came from
        self._handles = {}
        self._tmp = None
        self._files = collections.OrderedDict()
        self._lock = threading.Lock()
        self._taken = set(taken)
        for path in paths:
            self._index(Path(path))

    def _index(self, path):
        try:
            zf = zipfile.ZipFile(path)
        except (OSError, zipfile.BadZipFile) as exc:
            self.bad.append((path, "not a zip file or damaged ({})".format(exc)))
            return
        self._handles[path] = zf
        fallback = path.stem if RUN_RE.match(path.stem) else "zip-{:x}".format(abs(hash(path.name)) & 0xFFFFFF)
        groups = collections.OrderedDict()
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = [p for p in info.filename.replace("\\", "/").split("/") if p]
            leaf = parts[-1] if parts else ""
            if not FRAME_RE.match(leaf) or info.file_size > ZIP_MEMBER_LIMIT or info.compress_type not in (0, 8) or info.flag_bits & 1:
                if leaf != "events.log":
                    self.skipped += 1
                continue
            groups.setdefault("/".join(parts[:-1]), []).append((leaf, info.filename, parts[-2] if len(parts) > 1 else ""))
        used_here = set()
        for key, items in groups.items():
            name = _run_name(items[0][2], fallback)
            if name in self.runs and self._origin[name][0] != path and name not in used_here:
                pass                                           # more frames of a run in another zip: they join it
            else:
                base, k = name, 2
                while name in self.runs or name in self._taken:
                    name, k = "{}-{}".format(base[:60], k), k + 1
                self._origin[name] = (path, key)
            used_here.add(name)
            frames = self.runs.setdefault(name, {})
            for leaf, member, _ in items:
                frames.setdefault(leaf, (path, member))
        for name in self.runs:
            self.runs[name] = dict(sorted(self.runs[name].items()))

    def names(self, run):
        return list(self.runs[run])

    def path(self, run, name):
        """The path of a frame, unpacked now if it is not already (OSError when the zip is damaged or has changed)."""
        zpath, member = self.runs[run][name]
        with self._lock:
            target = self._files.get((run, name))
            if target is not None:
                self._files.move_to_end((run, name))
                return target
            try:
                with self._handles[zpath].open(member) as src:
                    data = src.read(ZIP_MEMBER_LIMIT + 1)
            except (OSError, zipfile.BadZipFile, zlib_error, NotImplementedError, ValueError) as exc:
                raise OSError("a frame in {} is damaged or the zip has changed: {}".format(zpath.name, exc))
            if len(data) > ZIP_MEMBER_LIMIT:
                raise OSError("a frame in {} is larger than expected".format(zpath.name))
            if self._tmp is None:
                self._tmp = Path(tempfile.mkdtemp(prefix="canary-explorer-"))
                atexit.register(self.close)
            target = self._tmp / run / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            self._files[(run, name)] = target
            while len(self._files) > ZIP_CACHE:
                _, old = self._files.popitem(last=False)
                try:
                    old.unlink()
                except OSError:
                    pass
            return target

    def close(self):
        with self._lock:
            for zf in self._handles.values():
                zf.close()
            self._handles.clear()
            self._files.clear()
            if self._tmp is not None:
                shutil.rmtree(self._tmp, ignore_errors=True)
                self._tmp = None


def roots():
    """Where browsing can start besides the home folder: the drives on Windows, the top folder elsewhere."""
    if os.name == "nt":
        return [d + ":\\" for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(d + ":\\")]
    return ["/"]


def list_folders(path=None, limit=300):
    """The folders inside `path` (the home folder when None), for choosing the data folder: {"path", "parent", "home", "roots", "is_run",
    "entries": [{"name", "path", "is_run"}]}. Only folders are listed, without hidden names and links; `is_run` marks one that holds frames
    (looked at for the first `limit` only); "zips" lists the zip files in it, which can be chosen as they are. ValueError or OSError for a path that is not a readable folder."""
    home = Path.home()
    here = Path(path if path else home)
    if not here.is_absolute():
        raise ValueError("the path must be absolute")
    here = here.resolve()
    if here.is_file() and here.suffix.lower() == ".zip":      # the zip file chosen last: its folder is listed
        here = here.parent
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
    files = sorted(e for e in os.listdir(here) if e.lower().endswith(".zip") and not e.startswith(".") and (here / e).is_file()
                   and not (here / e).is_symlink())
    return {"path": str(here), "parent": str(here.parent) if here.parent != here else None, "home": str(home), "roots": roots(),
            "is_run": _is_run(here), "entries": out, "zips": [{"name": f, "path": str(here / f)} for f in files[:limit]]}


class Service:
    def __init__(self, root=None, only=None, width=WIDTH, height=HEIGHT, fft_workers=4):
        self.root, self.only = (Path(root) if root is not None else None), only
        self.zips = None                           # ZipRuns: the runs inside zip files in the folder (or the one zip chosen)
        self.zip_file = None                       # the zip file chosen, when one was (the folder's own runs are then left out)
        self.width, self.height = width, height
        self._lock = threading.Lock()              # one reconstruction at a time
        self._seq_lock = threading.Lock()
        self._newest = collections.OrderedDict()   # newest request number seen per page
        self._frames = collections.OrderedDict()
        self._names = collections.OrderedDict()
        self._bgs = collections.OrderedDict()          # backgrounds
        self._bgframes = collections.OrderedDict()     # frames kept for backgrounds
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
        """{"folder": the folder being explored (the run's own folder when one run is served, the zip file when one was chosen) or None,
        "only": that run's name or None, "zips": how many zip files of runs are being read}."""
        if self.root is None:
            return {"folder": None, "only": None, "zips": 0}
        shown = str(self.zip_file) if self.zip_file else str(self.root / self.only) if self.only else str(self.root)
        return {"folder": shown, "only": self.only, "zips": len({z for r in (self.zips.runs.values() if self.zips else ()) for z, _ in r.values()})}

    def set_folder(self, path):
        """Explore another folder of runs (or one run, or one zip file of runs; a folder's zip files are read too). ValueError or OSError for a
        path that cannot be used."""
        if not isinstance(path, str) or not os.path.isabs(path):
            raise ValueError("the path must be absolute")
        here = Path(path)
        zips, zip_file = None, None
        if here.is_file():
            if here.suffix.lower() != ".zip":
                raise ValueError("{} is not a folder or a zip file".format(here))
            zips = ZipRuns([here])
            if not zips.runs:
                zips.close()
                raise ValueError(zips.bad[0][1] if zips.bad else "{} holds no frames of the instrument (frame_<time>_<ms>ms_<number>.tiff)".format(here.name))
            root, only, zip_file = here.parent, None, here
        elif here.is_dir():
            root, only = run_folder(path)
            if only is None:
                found = sorted(e.path for e in os.scandir(root) if e.name.lower().endswith(".zip") and not e.name.startswith(".")
                               and e.is_file() and not e.is_symlink())[:ZIP_LIMIT]
                if found:
                    taken = {e.name for e in os.scandir(root) if e.is_dir()}
                    zips = ZipRuns(found, taken)
                    if not zips.runs:
                        zips.close()
                        zips = None
        else:
            raise ValueError("{} is not a folder or a zip file".format(here))
        with self._seq_lock, self._lock:
            old, self.zips = self.zips, zips
            self.root, self.only, self.zip_file = root, only, zip_file
            for cache in (self._frames, self._names, self._bgs, self._bgframes, self._newest):
                cache.clear()
        if old is not None:
            old.close()
        return self.folder()

    def runs(self):
        """{"runs": [...]}, newest first (by name): name, frames and aux, which is all the page reads."""
        out = []
        if self.root is not None and not self.zip_file:
            for e in os.scandir(self.root):
                if not valid_run(e.name) or e.is_symlink() or not e.is_dir() or (self.only and e.name != self.only):
                    continue
                names = self._frame_names(e.name)
                out.append({"name": e.name, "frames": len(names),
                            "aux": frame_aux(self.root / e.name / names[0]) if names else empty_aux()})
        if self.zips:
            for name in self.zips.runs:
                names = self.zips.names(name)
                try:
                    aux = frame_aux(self.zips.path(name, names[0]))
                except OSError:
                    aux = empty_aux()
                out.append({"name": name, "frames": len(names), "aux": aux})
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

    def frame_file(self, run, index):
        """(name, bytes) of frame `index` (0-based) of a run as the instrument wrote it, for handing the frames to another tool."""
        names = self._frame_names(run)
        i = int(index)
        if not 0 <= i < len(names):
            raise ValueError("frame {} is not in {} ({} frames)".format(i, run, len(names)))
        with open(self._frame_path(run, names[i]), "rb") as f:
            return names[i], f.read()

    # -- sources ------------------------------------------------------------------------------------------------
    def _frame_names(self, run):
        if self.root is None or not valid_run(run) or (self.only and run != self.only):
            raise FileNotFoundError(run)
        if self.zips and run in self.zips.runs:
            return self.zips.names(run)
        if self.zip_file:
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

    def _frame_path(self, run, name):
        """Where a frame of a run can be read (unpacked from its zip first, when it is in one)."""
        if self.zips and run in self.zips.runs:
            return self.zips.path(run, name)
        return self.root / run / name

    def _source(self, q):
        """(source id, display name, frame, background) for the request."""
        if q.get("src") != "run":
            raise ValueError("no run is chosen: choose one under Image source, or add a run")
        run = q.get("run", "")
        names = self._frame_names(run)
        if not names:
            raise FileNotFoundError("{} has no frames".format(run))
        name = names[_int(q, "index", 0, 0, len(names) - 1)]
        sid = "run:{}/{}".format(run, name)
        if sid not in self._frames:
            self._frames[sid] = read_tiff_gray8(self._frame_path(run, name), self.width, self.height)
        self._frames.move_to_end(sid)
        while len(self._frames) > FRAME_CACHE:
            self._frames.popitem(last=False)
        return sid, name[:-len(".tiff")], self._frames[sid], None

    # -- backgrounds --------------------------------------------------------------------------------------------
    def _frame_pixels(self, run, name):
        """A frame of the run for a background (a few kept, so that the local background of the next frame reuses most of these)."""
        key = (run, name)
        frame = self._bgframes.get(key)
        if frame is None:
            frame = read_tiff_gray8(self._frame_path(run, name), self.width, self.height)
            self._bgframes[key] = frame
            while len(self._bgframes) > BG_FRAME_CACHE:
                self._bgframes.popitem(last=False)
        else:
            self._bgframes.move_to_end(key)
        return frame

    def _background(self, q, p):
        """((mean image, frames, identifier) or None, details) for the background of the stored frame asked for, made from frames of its own run:
        "fixed" is p["bgn"] frames spread evenly over the run, "local" the p["bgn"] frames nearest the frame (as many before as after it, itself
        left out). The details have a line of text for the page and any warnings: settings that differ between the frames used or from the frame
        shown, a saturated background. FileNotFoundError for a run that is not there."""
        np, _ = _numpy()
        run = q.get("run", "")
        names = self._frame_names(run)
        if not names:
            raise FileNotFoundError("{} has no frames".format(run))
        index = _int(q, "index", 0, 0, len(names) - 1)
        local = p["bgmode"] == "local"
        picked = reconstruct.nearest_indices(len(names), index, p["bgn"]) if local else reconstruct.spread_indices(len(names), p["bgn"])
        key = (run, p["bgmode"], index if local else None, p["bgn"], p["bgstat"], len(names), names[-1])
        hit = self._bgs.get(key)
        if hit is None:
            frames, seen = [], {k: set() for k in BG_COMPARED}
            for i in picked:
                try:
                    frames.append(self._frame_pixels(run, names[i]))
                except (OSError, ValueError):
                    continue                                   # a frame that cannot be read is left out
                fields = frame_fields(self._frame_path(run, names[i]))
                for k in BG_COMPARED:
                    if k in fields:
                        seen[k].add(fields[k])
            if len(frames) < 2:
                hit = (None, {"frames": len(frames), "meta": {}})
            else:
                image, det = reconstruct.background_from_frames(np, frames, p["bgstat"])
                det.update(meta={k: sorted(v) for k, v in seen.items() if v})
                hit = ((image, det["frames"], "{}:{}:{}:{}:{}".format(*key[:5])), det)
            self._bgs[key] = hit
            while len(self._bgs) > BG_CACHE:
                self._bgs.popitem(last=False)
        else:
            self._bgs.move_to_end(key)
        bg, det = hit
        det, warn = dict(det), []
        if bg is None:
            det["text"] = "no background: {} has fewer than two {}readable frames".format(run, "other " if local else "")
        else:
            det["text"] = "{}, {} {}, {}, mean level {:.1f}".format(
                "local" if local else "fixed", det["frames"], "nearest frames" if local else "frames spread over the run", det["stat"], det["level"])
            target = frame_fields(self._frame_path(run, names[index]))
            for k, values in det["meta"].items():
                if len(values) > 1:
                    warn.append("{} differs between the background's frames ({})".format(k, ", ".join(values)))
                elif k in target and target[k] != values[0]:
                    warn.append("{} is {} in the background and {} in this frame".format(k, values[0], target[k]))
            if det["saturated_pct"] > 1.0:
                warn.append("{:.1f} % of the background is saturated".format(det["saturated_pct"]))
        det["warn"] = warn
        return bg, det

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
            bginfo = None
            if p["bgmode"] != "none" and p["bg"]:
                bg, bginfo = self._background(q, p)
            rows, width, height, desc, d = self._renderer.render(sid, name, frame, bg, p)
            d["sensors"] = frame_sensors(self._frame_path(*sid[len("run:"):].split("/", 1)))
            d["background"] = bginfo
            return png.encode_raw(width, height, rows, desc, 1), d
