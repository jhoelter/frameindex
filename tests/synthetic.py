"""Synthetic image builders. No photographs are stored in this repository."""
from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image


def photo(path: Path, color="red", size=(180, 120), **save) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, **save)
    return path


def quadrants(size=(120, 80)) -> Image.Image:
    """Four solid quadrants: red, lime / blue, white. Reveals any rotation or mirroring."""
    w, h = size
    img = Image.new("RGB", size, "red")
    img.paste("lime", (w // 2, 0, w, h // 2))
    img.paste("blue", (0, h // 2, w // 2, h))
    img.paste("white", (w // 2, h // 2, w, h))
    return img


def corners(img: Image.Image) -> list[str]:
    """Name the colour near each corner: top-left, top-right, bottom-left, bottom-right."""
    names = {(1, 0, 0): "red", (0, 1, 0): "lime", (0, 0, 1): "blue", (1, 1, 1): "white"}
    w, h = img.size
    points = [(w // 5, h // 5), (w * 4 // 5, h // 5), (w // 5, h * 4 // 5), (w * 4 // 5, h * 4 // 5)]
    return [names.get(tuple(int(c > 127) for c in img.getpixel(p)), "?") for p in points]


def jpeg_bytes(img: Image.Image, **save) -> bytes:
    bio = io.BytesIO()
    img.save(bio, "JPEG", quality=95, subsampling=0, **save)
    return bio.getvalue()


def psd_bytes(width=8, height=6, rgb=(255, 0, 0)) -> bytes:
    """Minimal flattened RGB PSD without layers."""
    head = struct.pack(">4sH6xHIIHH", b"8BPS", 1, 3, height, width, 8, 3)
    return head + struct.pack(">IIIH", 0, 0, 0, 0) + b"".join(bytes([c]) * (width * height) for c in rgb)


def dng_bytes(width=640, height=480, *, preview: tuple[bytes, int, int] | None = None,
              orientation=1, color=(9000, 16000, 6000)) -> bytes:
    """Uncompressed 16-bit RGGB DNG, optionally carrying a JPEG preview (data, width, height)."""
    r, g, b = color
    rows = struct.pack("<2H", r, g) * (width // 2) + struct.pack("<2H", g, b) * (width // 2)
    raw = rows * (height // 2)
    formats = {1: "B", 3: "H", 4: "I", 5: "II", 10: "ii"}

    def ifd(entries, base):
        entries = sorted(entries)
        data_at = base + 2 + 12 * len(entries) + 4
        out, extra = struct.pack("<H", len(entries)), b""
        for tag, kind, values in entries:
            if kind == 2:
                blob = values
            elif kind in (5, 10):
                blob = b"".join(struct.pack("<" + formats[kind], *v) for v in values)
            else:
                blob = struct.pack(f"<{len(values)}{formats[kind]}", *values)
            if len(blob) <= 4:
                field = blob.ljust(4, b"\0")
            else:
                field = struct.pack("<I", data_at + len(extra))
                extra += blob + b"\0" * (len(blob) % 2)
            out += struct.pack("<HHI", tag, kind, len(values)) + field
        return out + struct.pack("<I", 0) + extra

    def raw_tags(offset, sub):
        one, zero = (10000, 10000), (0, 1)
        tags = [(254, 4, [0]), (256, 4, [width]), (257, 4, [height]), (258, 3, [16]), (259, 3, [1]),
                (262, 3, [32803]), (271, 2, b"FrameIndex\0"), (272, 2, b"Synthetic\0"), (273, 4, [offset]),
                (274, 3, [orientation]), (277, 3, [1]), (278, 4, [height]), (279, 4, [len(raw)]),
                (33421, 3, [2, 2]), (33422, 1, [0, 1, 1, 2]), (50706, 1, [1, 4, 0, 0]),
                (50708, 2, b"FrameIndex Synthetic\0"), (50714, 3, [0]), (50717, 4, [65535]),
                (50721, 10, [one, zero, zero, zero, one, zero, zero, zero, one]),
                (50728, 5, [(1, 1)] * 3), (50778, 3, [21])]
        return tags + ([(330, 4, [sub])] if sub else [])

    sub_at = 8 + len(ifd(raw_tags(1, 1 if preview else 0), 8))
    extra = b""
    if preview:
        data, pw, ph = preview

        def tags(offset):
            return [(254, 4, [1]), (256, 4, [pw]), (257, 4, [ph]), (258, 3, [8, 8, 8]), (259, 3, [7]),
                    (262, 3, [6]), (273, 4, [offset]), (277, 3, [3]), (278, 4, [ph]), (279, 4, [len(data)])]
        extra = ifd(tags(sub_at + len(ifd(tags(1), sub_at))), sub_at) + data
        extra += b"\0" * (len(extra) % 2)
    head = ifd(raw_tags(sub_at + len(extra), sub_at if preview else 0), 8)
    return struct.pack("<2sHI", b"II", 42, 8) + head + extra + raw
