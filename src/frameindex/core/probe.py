"""Header-level inspection without decoding pixels."""
from __future__ import annotations

import enum
import struct
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from frameindex.core.formats import MediaKind, kind_of, missing_codec

# LibRaw flip codes, in the order dcraw maps them to EXIF orientation.
FLIP_TO_EXIF = {0: 1, 1: 2, 2: 4, 3: 3, 4: 5, 5: 8, 6: 6, 7: 7}


class ProbeStatus(enum.StrEnum):
    OK = 'ok'
    UNSUPPORTED = 'unsupported'
    MISSING_CODEC = 'missing-codec'
    INVALID = 'invalid'


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Header facts. ``width`` and ``height`` are display dimensions, after ``orientation`` is applied."""
    path: Path
    kind: MediaKind
    status: ProbeStatus
    format: str | None = None
    width: int | None = None
    height: int | None = None
    orientation: int = 1
    frames: int = 1
    captured_at: str | None = None
    error: str | None = None


def _oriented(width: int, height: int, orientation: int) -> tuple[int, int]:
    return (height, width) if orientation >= 5 else (width, height)


def probe_file(path: Path) -> ProbeResult:
    kind = kind_of(path)
    with path.open('rb') as f:  # filesystem errors propagate; everything after is a statement about content
        head = f.read(26)
    if not kind.decodable:
        return ProbeResult(path, kind, ProbeStatus.UNSUPPORTED, error='not a supported image extension')
    if hint := missing_codec(path):
        return ProbeResult(path, kind, ProbeStatus.MISSING_CODEC, error=hint)
    try:
        if kind is MediaKind.PHOTOSHOP:
            magic, version, _, height, width, _, _ = struct.unpack('>4sH6xHIIHH', head)
            if magic != b'8BPS' or version not in (1, 2):
                raise ValueError('not a Photoshop document')
            return ProbeResult(path, kind, ProbeStatus.OK, 'PSD' if version == 1 else 'PSB', width, height)
        if kind is MediaKind.RAW:
            import rawpy
            with rawpy.imread(str(path)) as raw:
                size = raw.sizes
                orientation = FLIP_TO_EXIF.get(size.flip, 1)
                return ProbeResult(path, kind, ProbeStatus.OK, 'RAW',
                                   *_oriented(size.iwidth, size.iheight, orientation), orientation)
        with Image.open(path) as img:
            exif = img.getexif()
            orientation = exif.get(274, 1)
            orientation = orientation if orientation in range(1, 9) else 1
            taken = exif.get_ifd(0x8769).get(36867)
            return ProbeResult(path, kind, ProbeStatus.OK, img.format, *_oriented(*img.size, orientation),
                               orientation, getattr(img, 'n_frames', 1),
                               taken.strip('\0 ') or None if isinstance(taken, str) else None)
    except Exception as exc:
        return ProbeResult(path, kind, ProbeStatus.INVALID, error=f'{type(exc).__name__}: {exc}')
