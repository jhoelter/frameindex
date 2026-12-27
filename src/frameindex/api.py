"""The supported FrameIndex library interface.

Everything else in the package is private. The contract follows SemVer through ``CONTRACT_VERSION``.
Decoded pixels are for viewing. They never identify or validate an original; use ``digest_file`` for that.
"""
from __future__ import annotations

import io
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from frameindex.core import decode as _decode
from frameindex.core.digest import stream_digest as _stream_digest
from frameindex.core.errors import (
    DecodeError,
    FrameIndexError,
    MissingCodecError,
    SourceChangedError,
    UnsupportedFormatError,
)
from frameindex.core.formats import MediaKind, kind_of, missing_codec
from frameindex.core.probe import ProbeResult, ProbeStatus
from frameindex.core.probe import probe_file as _probe_file
from frameindex.core.scan import EntryStatus, MediaEntry
from frameindex.core.scan import scan as _scan

CONTRACT_VERSION = '1.0.0'

__all__ = ['CONTRACT_VERSION', 'DecodeError', 'EntryStatus', 'FrameIndexError', 'MediaEntry', 'MediaKind',
           'MissingCodecError', 'Preview', 'ProbeResult', 'ProbeStatus', 'SourceChangedError', 'Thumbnail',
           'UnsupportedFormatError', 'decode_preview', 'digest_file', 'iter_media', 'probe', 'thumbnail']


@dataclass(frozen=True, slots=True)
class Preview:
    """Decoded sRGB pixels owned by the caller. Close it, or use it as a context manager."""
    image: Image.Image
    decoded_size: tuple[int, int]
    decoder: str
    warnings: tuple[str, ...]

    def close(self) -> None:
        self.image.close()

    def __enter__(self) -> Preview:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


@dataclass(frozen=True, slots=True)
class Thumbnail:
    """An encoded sRGB JPEG. Holds no open resources."""
    data: bytes
    width: int
    height: int
    decoder: str
    warnings: tuple[str, ...]
    media_type: str = 'image/jpeg'


def iter_media(root: str | os.PathLike[str], *, recursive: bool = True) -> Iterator[MediaEntry]:
    """Yield every file occurrence below ``root``, including sidecars, unknown types and hidden files.

    Nothing is grouped, deduplicated or filtered. Symbolic links are reported, never followed. Each directory's
    own entries come first in natural name order, then its subdirectories. Unreadable entries are yielded with
    ``EntryStatus.UNREADABLE``. An unusable root raises ``OSError`` immediately.
    """
    base = Path(os.path.abspath(root))
    with os.scandir(base):
        pass
    return _scan(base, recursive)


def probe(path: str | os.PathLike[str]) -> ProbeResult:
    """Read header facts without decoding pixels.

    Content problems are reported through ``status`` and ``error``. Only filesystem failures raise ``OSError``.
    """
    return _probe_file(Path(path))


def decode_preview(path: str | os.PathLike[str], *, max_edge: int) -> Preview:
    """Decode exactly this file to sRGB, no larger than ``max_edge`` on its long side and never enlarged.

    A failure is always raised: sibling files are never consulted.
    Raises ``UnsupportedFormatError``, ``MissingCodecError``, ``DecodeError`` or ``OSError``.
    """
    if max_edge < 1:
        raise ValueError('max_edge must be positive')
    source = Path(path)
    kind = kind_of(source)
    with source.open('rb'):  # keep filesystem errors distinct from decode errors
        pass
    if not kind.decodable:
        raise UnsupportedFormatError(f'Unsupported image extension: {source.suffix or source.name}')
    if hint := missing_codec(source):
        raise MissingCodecError(hint)
    try:
        if kind is MediaKind.PHOTOSHOP:
            image, warnings = _decode.load_psd(source)
            decoder = 'psd-layers' if any('layer rendering' in w for w in warnings) else 'psd-composite'
        elif kind is MediaKind.RAW:
            image, warnings, decoder = _decode.develop_raw(source, max_edge=max_edge), [], 'raw-developed'
        else:
            (image, warnings), decoder = _decode.load_raster(source), 'pillow'
    except Exception as exc:
        raise DecodeError(f'{source.name}: {type(exc).__name__}: {exc}') from exc
    size = image.size
    image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return Preview(image, size, decoder, tuple(warnings))


def thumbnail(path: str | os.PathLike[str], *, max_edge: int) -> Thumbnail:
    """Like ``decode_preview``, returned as encoded JPEG bytes with an sRGB profile."""
    with decode_preview(path, max_edge=max_edge) as preview:
        buffer = io.BytesIO()
        preview.image.save(buffer, 'JPEG', quality=90, subsampling=0, icc_profile=_decode.ICC)
        return Thumbnail(buffer.getvalue(), *preview.image.size, preview.decoder, preview.warnings)


def digest_file(path: str | os.PathLike[str], *, algorithm: str = 'sha256') -> str:
    """Return the lowercase hex digest of the original bytes, streamed.

    Raises ``ValueError`` for an unavailable algorithm and ``SourceChangedError`` if the file changes meanwhile.
    """
    return _stream_digest(Path(path), algorithm)
