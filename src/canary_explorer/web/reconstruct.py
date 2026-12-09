# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""
The reconstruction behind the Preview page (issue #40): one hologram, one plane at a time, for checking the optical path and looking
through recorded data. It is a preview, not a measurement: standardised processing stays in PyOPIA.

A plane is the angular-spectrum propagation of the hologram to depth z, shown as the squared real part of the field (what PyOPIA's default
holographic reconstruction gives). For a real hologram Re(ifft2(F exp(-j phi))) = ifft2(F cos phi), so a plane costs one real kernel, one
half-spectrum product and one inverse real FFT, in float32; rows j and H-j of the half spectrum share a kernel row, so only rows 0..H/2 are
computed. The kernel is computed from the plane's own z, so any z is as cheap as any other and the step is up to the user. The values are
relative (the hologram is divided by its own mean brightness first), not a calibrated intensity.

This module has no instrument imports: it is copied unchanged to the CANARY-explorer repository (SYNC.md there), so it takes the image size as
arguments and returns the picture as filtered PNG rows plus a description for the caller to encode (png.py). The service that picks the source
frame, keeps recent frames, and answers requests is in preview.py (instrument) or the explorer's own server.

numpy and scipy are imported only when first used, from the system or from EXTRA_LIB when a program sets it (the instrument does, for the
board's ~/canary-pylib); without them everything else is unaffected and PreviewUnavailable says why the preview is not available.
"""
import collections
import math
import struct
import sys
import time

# A folder holding numpy and scipy on a machine that does not have them installed; None for none. Set by the program that uses this module.
EXTRA_LIB = None

# Reconstruction settings shown in the page. The pixel size is the OV9281's; the wavelength is the laser's as drawn in
# docs/diagrams/power-usb-architecture.drawio; the refractive index is that of water. The offset (air-equivalent
# distance from the sensor to the front of the sample volume) is 0 until it has been measured (the Offset page, offset.py)
# or set in the page.
DEFAULTS = {"pixel_um": 3.0, "wavelength_nm": 660.0, "n": 1.33, "offset_mm": 0.0,
            "zmin": 0.0, "zmax": 50.0, "zstep": 0.5, "zero_width": 0, "zero_keep": 0.0}
LIMITS = {"pixel_um": (0.5, 50.0), "wavelength_nm": (200.0, 1500.0), "n": (1.0, 2.0), "offset_mm": (0.0, 1000.0), "zero_width": (0, 200), "zero_keep": (0.0, 1.0),
          "z": (-1000.0, 2000.0), "clip": (0.0, 20.0), "gamma": (0.1, 5.0)}
PLANE_CACHE = 6    # planes kept
PLAN_CACHE = 4     # transformed holograms kept (full size and half size)
SATURATED_LEVEL = 224   # a raw level at or above this is saturated (the camera clips at about 225)
BG_FRAMES = 10     # frames used for a background made from the run (default)
BG_MAX_FRAMES = 30     # the most that can be asked for (they are held in memory together)
BG_BAND = 96       # rows of the frames' stack taken at a time when the middle value is found
LUT_BITS = 4095    # levels between the contrast limits before the 8-bit curve (avoids banding in the dim end)


class PreviewUnavailable(Exception):
    """numpy or scipy cannot be imported."""


_NP = None


def _numpy():
    """(numpy, scipy.fft), imported on first use."""
    global _NP
    if _NP is None:
        if EXTRA_LIB is not None and EXTRA_LIB.is_dir() and str(EXTRA_LIB) not in sys.path:
            sys.path.append(str(EXTRA_LIB))
        try:
            import numpy
            import scipy.fft
        except ImportError as exc:
            raise PreviewUnavailable("the preview needs numpy and scipy ({})".format(exc)) from exc
        _NP = (numpy, scipy.fft)
    return _NP


def available():
    try:
        _numpy()
        return True
    except PreviewUnavailable:
        return False


def read_tiff_gray8(path, width, height):
    """The pixels of a CANARY frame (uncompressed 8-bit grayscale TIFF, width x height) as a 2-D uint8 array.
    ValueError if the file is anything else."""
    np, _ = _numpy()
    with open(path, "rb") as f:
        head = f.read(8)
        if len(head) != 8 or head[:2] != b"II" or struct.unpack("<H", head[2:4])[0] != 42:
            raise ValueError("not a CANARY frame (TIFF header)")
        ifd = struct.unpack("<I", head[4:8])[0]
        f.seek(ifd)
        count = struct.unpack("<H", f.read(2))[0]
        tags = {}
        for _ in range(count):
            tag, typ, n, val = struct.unpack("<HHII", f.read(12))
            tags[tag] = val
        if (tags.get(256), tags.get(257), tags.get(258) & 0xFFFF, tags.get(259) & 0xFFFF, tags.get(277) & 0xFFFF) != \
                (width, height, 8, 1, 1):
            raise ValueError("not a CANARY frame ({}x{}, 8-bit, uncompressed, one sample expected)".format(width, height))
        f.seek(tags[273])
        data = f.read(width * height)
    if len(data) != width * height:
        raise ValueError("the frame is truncated")
    return np.frombuffer(data, np.uint8).reshape(height, width)


def notch(np, count, n, width, keep):
    """The gain, float32, for the first `count` frequency bins of an axis of `n` bins: `keep` (0 to 1) at zero frequency, rising on a raised cosine to 1
    at `width` bins from it (the negative frequencies mirror the positive, so bin i is |i| = min(i, n - i) bins from zero)."""
    i = np.arange(count)
    k = np.minimum(i, n - i).astype(np.float64)
    rise = 0.5 * (1.0 - np.cos(np.pi * np.minimum(k / width, 1.0)))
    return (keep + (1.0 - keep) * rise).astype(np.float32)


class Plan:
    """The transformed hologram and the phase arrays for one set of settings; plane(z) is then one cosine,
    one product and one inverse FFT."""

    def __init__(self, frame, pixel_um, wavelength_nm, n, offset_mm, fft_workers=4, zero_width=0, zero_keep=0.0):
        np, fft = _numpy()
        h, w = frame.shape
        if h % 2 or w % 2:
            raise ValueError("the frame must have even sides")
        im = frame.astype(np.float64)
        mean = im.mean()
        if not mean > 0:
            raise ValueError("the frame is black")
        im /= mean
        self.shape = (h, w)
        self.workers = fft_workers
        x = (np.arange(w) - w / 2) / (w / 2)
        y = ((np.arange(h) - h / 2) / (h / 2)).reshape(h, 1)
        f2 = fft.ifftshift(((np.pi / (pixel_um / 1e6)) ** 2) * (x[None, :] ** 2 + y ** 2))[: h // 2 + 1, : w // 2 + 1]
        two_k = 2 * (2 * np.pi / (wavelength_nm * 1e-9))
        self.p0 = f2 * (offset_mm * 1e-3) / two_k          # phase at z = 0
        self.dp = f2 * (1e-3 / n) / two_k                   # phase per mm of depth
        spectrum = fft.rfft2(im, workers=fft_workers).astype(np.complex64)
        if zero_width > 0:
            # a notch round the zero-order frequencies instead of a single row and column (see notch()): a large object that is long in one direction
            # has a broad, sharp-edged profile, which rings along the other direction's zero-frequency line as a smear beyond the object
            spectrum *= notch(np, h, h, zero_width, zero_keep)[:, None]
            spectrum *= notch(np, w // 2 + 1, w, zero_width, zero_keep)[None, :]
            spectrum[0, 0] = 0                               # the mean is always removed
        else:
            spectrum[:, 0] = 0                               # PyOPIA's forward filter 2: zero first row and column
            spectrum[0, :] = 0
        self.spectrum = spectrum

    def plane(self, z_mm):
        """The squared real part of the field at depth z (mm), float32, shape (H, W)."""
        np, fft = _numpy()
        h, w = self.shape
        half = h // 2
        # the angle is reduced in float64 and the cosine taken in float32
        c = np.cos(np.remainder(self.p0 + z_mm * self.dp, 2 * np.pi).astype(np.float32))
        out = np.empty_like(self.spectrum)
        np.multiply(self.spectrum[: half + 1], c, out=out[: half + 1])
        np.multiply(self.spectrum[half + 1:], c[half - 1:0:-1], out=out[half + 1:])
        field = fft.irfft2(out, s=(h, w), workers=self.workers)
        return np.square(field, out=field)


_LUTS = {}


def curve(gamma, invert):
    """12-bit to 8-bit table: 255 * t**gamma with t = i / LUT_BITS, optionally inverted (dark on light)."""
    np, _ = _numpy()
    key = (round(gamma, 3), invert)
    if key not in _LUTS:
        v = np.round(255.0 * (np.arange(LUT_BITS + 1) / LUT_BITS) ** gamma)
        _LUTS[key] = (255 - v if invert else v).astype(np.uint8)
    return _LUTS[key]


def _num(q, key, default, lo, hi):
    try:
        v = float(q.get(key, default))
    except (TypeError, ValueError):
        raise ValueError("{} must be a number".format(key)) from None
    if not (math.isfinite(v) and lo <= v <= hi):
        raise ValueError("{} must be between {:g} and {:g}".format(key, lo, hi))
    return v


def _int(q, key, default, lo, hi):
    try:
        v = int(q.get(key, default))
    except (TypeError, ValueError):
        raise ValueError("{} must be a whole number".format(key)) from None
    if not lo <= v <= hi:
        raise ValueError("{} must be between {} and {}".format(key, lo, hi))
    return v


def parse(q, width, height):
    """A request's settings, checked (width and height are the frame's size, the default region). ValueError (with a message for the page)
    for anything out of range."""
    p = {k: _num(q, k, DEFAULTS[k], *LIMITS[k]) for k in ("pixel_um", "wavelength_nm", "n", "offset_mm", "zero_keep")}
    p["zero_width"] = _int(q, "zero_width", DEFAULTS["zero_width"], *LIMITS["zero_width"])     # the notch round the zero-order frequencies: width in bins (0: the first row and column only), and the fraction kept at zero frequency
    p["z"] = _num(q, "z", 0.0, *LIMITS["z"])
    p["proc"] = 2 if q.get("proc") == "2" else 1
    p["x"], p["y"] = _int(q, "x", 0, 0, 100000), _int(q, "y", 0, 0, 100000)
    p["w"], p["h"] = _int(q, "w", width, 1, 100000), _int(q, "h", height, 1, 100000)
    p["ds"] = _int(q, "ds", 1, 1, 64)
    p["clip"] = _num(q, "clip", 0.5, *LIMITS["clip"])
    p["gamma"] = _num(q, "gamma", 1.0, *LIMITS["gamma"])
    p["invert"] = q.get("inv", "0") == "1"
    p["view"] = q.get("view", "preview")
    if p["view"] not in ("raw", "corrected", "preview"):
        raise ValueError("view must be raw, corrected or preview")
    p["bg"] = q.get("bg", "1") == "1"      # reconstruct from the background-corrected frame when there is a background
    p["bgop"] = q.get("bgop", "sub")       # sub: frame - background, div: frame / background
    if p["bgop"] not in ("sub", "div"):
        raise ValueError("bgop must be sub or div")
    p["bgmode"] = q.get("bgmode", "none")                   # the background of a stored frame, made from frames of its own run: none, fixed (spread over the run) or local (the nearest frames)
    if p["bgmode"] not in ("none", "fixed", "local"):
        raise ValueError("bgmode must be none, fixed or local")
    p["bgn"] = _int(q, "bgn", BG_FRAMES, 2, BG_MAX_FRAMES)  # from this many frames
    p["bgstat"] = q.get("bgstat", "median")                 # the middle value of each pixel, or the mean
    if p["bgstat"] not in ("median", "mean"):
        raise ValueError("bgstat must be median or mean")
    p["static"] = q.get("mode") == "static"
    if p["static"]:
        p["lo"], p["hi"] = _num(q, "lo", 0, -1e30, 1e30), _num(q, "hi", 0, -1e30, 1e30)
    return p


def corrected(np, frame, background, op, keep_mean=False):
    """The frame with the background removed (float32): divided by it, or subtracted from it. For a reconstruction the
    subtracted image keeps the background's mean level, so the image still has a positive mean to normalise by."""
    if op == "div":
        return frame / np.maximum(background, np.float32(1.0))
    out = frame - background
    return out + np.float32(background.mean()) if keep_mean else out


def nearest_indices(count, i, n):
    """The n frames nearest frame i of count (i itself left out), as many before it as after it where there are, in time order."""
    order = sorted((j for j in range(count) if j != i), key=lambda j: (abs(j - i), j))
    return sorted(order[:n])


def spread_indices(count, n):
    """n indices spread evenly over range(count), first and last included (all of them when count <= n)."""
    if count <= n:
        return list(range(count))
    return sorted({int(round(i * (count - 1) / (n - 1))) for i in range(n)})


def background_from_frames(np, frames, stat="median"):
    """(background as float32, details) from two or more frames of the same size (2-D uint8 arrays): each pixel's middle value over the frames
    ("median", so that a particle in a few frames leaves no trace) or its mean. `details` has the number of frames, the statistic, the mean level
    of the background, the percentage of its pixels that are saturated, and the lowest and highest mean level of the frames."""
    n = len(frames)
    if n < 2:
        raise ValueError("a background needs at least two frames")
    stack = np.stack(frames)
    out = np.empty(stack.shape[1:], np.float32)
    for a in range(0, stack.shape[1], BG_BAND):         # in bands of rows, so that the middle values need no second copy of the whole stack
        band = stack[:, a:a + BG_BAND]
        out[a:a + BG_BAND] = np.median(band, axis=0) if stat == "median" else band.mean(axis=0, dtype=np.float32)
    levels = stack.mean(axis=(1, 2))
    return out, {"frames": n, "stat": stat, "level": float(out.mean()), "saturated_pct": float((out >= SATURATED_LEVEL).mean() * 100.0),
                 "level_min": float(levels.min()), "level_max": float(levels.max())}


class PlaneRenderer:
    """Turns a frame (and optionally a background) and a request's parsed settings into a picture, keeping the transformed holograms and the
    recent planes so that a change of contrast or region, or a revisit of a depth, costs no reconstruction. One caller at a time."""

    def __init__(self, fft_workers=4):
        self.fft_workers = fft_workers
        self.plans = collections.OrderedDict()
        self.planes = collections.OrderedDict()

    def clear(self):
        """Drop the transformed holograms and planes."""
        self.plans.clear()
        self.planes.clear()

    def _plan(self, sid, frame, p):
        np, _ = _numpy()
        key = (sid, p["pixel_um"], p["wavelength_nm"], p["n"], p["offset_mm"], p["proc"], p["zero_width"], p["zero_keep"])
        plan = self.plans.get(key)
        if plan is None:
            if p["proc"] == 2:                  # the hologram binned 2 x 2 before processing: about 4 x less work
                h, w = frame.shape
                frame = frame.astype(np.float64).reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
            plan = Plan(frame, p["pixel_um"] * p["proc"], p["wavelength_nm"], p["n"], p["offset_mm"], self.fft_workers,
                        p["zero_width"], p["zero_keep"])
            self.plans[key] = plan
            while len(self.plans) > PLAN_CACHE:
                self.plans.popitem(last=False)
        else:
            self.plans.move_to_end(key)
        return key, plan

    def render(self, sid, name, frame, bg, p):
        """(rows, width, height, description, details) for one request. `sid` identifies the frame (and its background) for the caches, `name`
        is the source's display name, `bg` is (mean image, frames[, identifier of the background]) or None, `p` is parse()'s result. `rows` is the picture as 8-bit pixels, each row
        preceded by a PNG filter byte (0), for png.encode_raw; `details` has the times of the reconstruction, the scaling and the rows, whether the plane
        came from the cache, the contrast limits used, the source's name and the view."""
        np, _ = _numpy()
        t0 = time.perf_counter()
        view, hit = p["view"], False
        if view == "preview":
            image, tag = frame, ""
            if bg is not None and p["bg"]:
                image, tag = corrected(np, frame, bg[0], p["bgop"], keep_mean=True), "|bg{}{}".format(p["bgop"], bg[2] if len(bg) > 2 else bg[1])
            key, plan = self._plan(sid + tag, image, p)
            pkey = (key, round(p["z"], 5))
            hit = pkey in self.planes
            plane = self.planes[pkey] if hit else plan.plane(p["z"])
            self.planes[pkey] = plane
            self.planes.move_to_end(pkey)
            while len(self.planes) > PLANE_CACHE:
                self.planes.popitem(last=False)
            proc, shape = p["proc"], plan.shape
        else:
            proc, shape = 1, frame.shape
            if view == "corrected":
                if bg is None:
                    raise ValueError("no background has been recorded yet")
                plane = corrected(np, frame, bg[0], p["bgop"])
            elif bg is not None and p["bg"]:                # the raw view with a background: the same grey range (the background's mean level is kept), no contrast stretch
                plane = corrected(np, frame, bg[0], p["bgop"], keep_mean=p["bgop"] == "sub")
                if p["bgop"] == "div":
                    plane = plane * np.float32(bg[0].mean())
            else:
                plane = frame
        t1 = time.perf_counter()
        ds = max(1, p["ds"] // proc)
        hp, wp = shape
        x, y = min(p["x"] // proc, wp - 1), min(p["y"] // proc, hp - 1)    # the region is in full-size pixels
        w = max(ds, min(p["w"] // proc, wp - x))
        h = max(ds, min(p["h"] // proc, hp - y))
        w -= w % ds
        h -= h % ds
        crop = plane[y:y + h, x:x + w]
        sat = frame[y:y + h, x:x + w] if view == "raw" else crop             # the camera's own values, for the raw view's saturation mark (the background does not move it)
        top = sat                                                            # the largest value in each output pixel
        if ds > 1:                                                           # block mean as a sum of strided views
            acc = np.zeros((h // ds, w // ds), np.float32)
            top = np.zeros((h // ds, w // ds), np.float32) if view == "raw" else None
            for dy in range(ds):
                for dx in range(ds):
                    acc += crop[dy::ds, dx::ds]
                    if top is not None:
                        np.maximum(top, sat[dy::ds, dx::ds], out=top)
            acc *= np.float32(1.0 / (ds * ds))
            crop = acc
        if view == "raw":                                   # the camera's own 8-bit values, no contrast or curve
            lo, hi, gamma, invert = 0.0, 255.0, 1.0, False
            pixels = np.clip(np.rint(crop), 0, 255).astype(np.uint8)
            pixels[top >= SATURATED_LEVEL] = 255        # a saturated pixel (or a block with one) is marked 255, a value the camera never gives: the page draws it red
        else:
            gamma, invert = p["gamma"], p["invert"]
            if p["static"]:
                lo, hi = p["lo"], p["hi"]
            else:
                lo, hi = (float(v) for v in np.percentile(crop[::2, ::2], (p["clip"], 100.0 - p["clip"])))
            if not hi > lo:
                hi = lo + 1e-9
            g = np.subtract(crop, np.float32(lo), dtype=np.float32)
            g *= np.float32(LUT_BITS / (hi - lo))
            np.clip(g, 0, LUT_BITS, out=g)
            pixels = curve(gamma, invert)[g.astype(np.uint16)]
        t2 = time.perf_counter()
        rows = np.zeros((pixels.shape[0], pixels.shape[1] + 1), np.uint8)    # each PNG row starts with a filter byte
        rows[:, 1:] = pixels
        desc = ("CANARY preview, not for quantitative use; source={}; view={}; z_mm={:.3f}; wavelength_nm={:g}; pixel_um={:g}; n={:g}; "
                "offset_mm={:g}; region={},{},{},{} proc={}; contrast={} lo={:.6g} hi={:.6g} gamma={:g} inverted={:d}").format(
            name, view, p["z"], p["wavelength_nm"], p["pixel_um"], p["n"], p["offset_mm"], x * proc, y * proc, w * proc, h * proc,
            proc, "static" if p["static"] else "auto", lo, hi, gamma, invert)
        t3 = time.perf_counter()
        return rows.tobytes(), pixels.shape[1], pixels.shape[0], desc, {
            "recon": t1 - t0, "scale": t2 - t1, "rows": t3 - t2, "cache": "hit" if hit else "miss", "lo": lo, "hi": hi, "source": name, "view": view}
