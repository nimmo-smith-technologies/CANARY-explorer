# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited
"""Synthetic test data: small frames in the instrument's file format (little-endian, uncompressed 8-bit grayscale TIFF)."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))


def tiff_bytes(pixels, width, height, description=""):
    """A TIFF of `pixels` (width*height bytes) with an ImageDescription."""
    desc = description.encode("ascii") + b"\x00"
    entries = [(256, 4, 1, width), (257, 4, 1, height), (258, 3, 1, 8), (259, 3, 1, 1), (262, 3, 1, 1), (270, 2, len(desc), None),
               (273, 4, 1, None), (277, 3, 1, 1), (278, 4, 1, height), (279, 4, 1, width * height)]
    ifd_size = 2 + 12 * len(entries) + 4
    desc_off = 8 + ifd_size
    data_off = desc_off + len(desc)
    out = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(entries))
    for tag, typ, n, val in entries:
        if tag == 270:
            val = desc_off
        elif tag == 273:
            val = data_off
        out += struct.pack("<HHII", tag, typ, n, val)
    return out + struct.pack("<I", 0) + desc + bytes(pixels)


def make_run(root, name, frames, width=64, height=48, description="refractive_index=1.34;station_id=S;note=n", seed=1):
    """A run folder with `frames` frames of noise; returns the path."""
    import random
    rng = random.Random(seed)
    path = os.path.join(root, name)
    os.makedirs(path)
    for i in range(frames):
        pixels = bytes(rng.randrange(60, 200) for _ in range(width * height))
        fname = "frame_20260101T0000{:02d}_000ms_{:06d}.tiff".format(i, i)
        with open(os.path.join(path, fname), "wb") as f:
            f.write(tiff_bytes(pixels, width, height, description))
    return path


def make_run_frames(root, name, frames, descriptions, width=64, height=48):
    """A run folder with the given frames (each `width*height` bytes) and a metadata text for each; returns the path."""
    path = os.path.join(root, name)
    os.makedirs(path)
    for i, (pixels, desc) in enumerate(zip(frames, descriptions)):
        fname = "frame_20260101T0000{:02d}_000ms_{:06d}.tiff".format(i, i)
        with open(os.path.join(path, fname), "wb") as f:
            f.write(tiff_bytes(pixels, width, height, desc))
    return path
