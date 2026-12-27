"""Embedded camera JPEGs as an opt-in alternative to RAW development. For viewing only."""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from frameindex.core.decode import to_srgb
from frameindex.core.probe import FLIP_TO_EXIF


class PreviewUnavailable(Exception):
    """The embedded preview cannot stand in for a developed RAW. The message says why."""


def _orientation(tag: int | None, wanted: int, size: tuple[int, int]) -> int:
    """Choose the single rotation to apply, or refuse when camera and container disagree."""
    if tag not in range(1, 9):
        return wanted
    if tag == wanted:
        return wanted
    # Some cameras store the preview already upright. Only a quarter turn is provable from its shape.
    if tag == 1 and wanted in (6, 8) and size[1] > size[0]:
        return 1
    raise PreviewUnavailable(f'orientation conflict: preview {tag}, RAW {wanted}')


def embedded_preview(path: Path, box: tuple[int, int]) -> tuple[Image.Image, list[str]]:
    """Return the oriented sRGB preview if it is complete and large enough for a tile of size ``box``."""
    import rawpy
    try:
        with rawpy.imread(str(path)) as raw:
            thumb = raw.extract_thumb()
            wanted = FLIP_TO_EXIF.get(raw.sizes.flip, 1)
            full = (raw.sizes.iwidth, raw.sizes.iheight)
    except Exception as exc:
        raise PreviewUnavailable(f'no usable embedded preview: {type(exc).__name__}: {exc}') from exc
    if thumb.format != rawpy.ThumbFormat.JPEG or not isinstance(thumb.data, bytes):
        raise PreviewUnavailable(f'unsupported embedded preview format: {thumb.format}')
    try:
        with Image.open(io.BytesIO(thumb.data), formats=['JPEG']) as source:
            source.load()  # raises on truncated data
            exif = source.getexif()
            exif[274] = _orientation(exif.get(274), wanted, source.size)
            img, warnings = to_srgb(source)
    except PreviewUnavailable:
        raise
    except Exception as exc:
        raise PreviewUnavailable(f'invalid embedded JPEG: {type(exc).__name__}: {exc}') from exc
    if wanted >= 5:
        full = full[::-1]
    if abs(img.width * full[1] / (img.height * full[0]) - 1) > 0.03:
        raise PreviewUnavailable(f'preview crop differs: {img.width}x{img.height} for RAW {full[0]}x{full[1]}')
    scale = min(1.0, box[0] / full[0], box[1] / full[1])
    needed = (int(full[0] * scale), int(full[1] * scale))
    if img.width < needed[0] or img.height < needed[1]:
        raise PreviewUnavailable(f'preview too small: {img.width}x{img.height}, need {needed[0]}x{needed[1]}')
    return img, warnings
