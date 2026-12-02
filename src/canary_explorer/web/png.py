"""
SPDX-License-Identifier: AGPL-3.0-or-later
SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited

A minimal 8-bit grayscale PNG encoder (issue #27; `encode_raw` takes rows that already carry their filter byte, for the preview, issue #40). The board has only the Python
standard library, so there is no Pillow. A `Description` text chunk can carry the
frame's metadata, so a saved image still says which instrument made it.
"""
import struct
import zlib

SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_raw(width, height, raw, description=None, level=3, pixel_um=None):
    """PNG bytes from `raw`: `height` rows, each a filter byte (0) followed by `width` pixel bytes."""
    out = [SIGNATURE, _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))]
    if pixel_um:                       # pHYs: pixels per metre, so a viewer can show real sizes
        ppm = int(round(1e6 / pixel_um))
        out.append(_chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1)))
    if description:
        out.append(_chunk(b"tEXt", b"Description\x00" + description.encode("latin-1", "replace")))
    out.append(_chunk(b"IDAT", zlib.compress(raw, level)))
    out.append(_chunk(b"IEND", b""))
    return b"".join(out)


def encode_gray8(width, height, pixels, description=None, level=3, pixel_um=None):
    """PNG bytes for `pixels` (width*height bytes, one per pixel, row by row)."""
    if len(pixels) != width * height:
        raise ValueError("expected {} pixel bytes, got {}".format(width * height, len(pixels)))
    raw = b"".join(b"\x00" + pixels[y * width:(y + 1) * width] for y in range(height))
    return encode_raw(width, height, raw, description, level, pixel_um)
