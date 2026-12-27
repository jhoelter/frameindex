"""File type classification by extension."""
from __future__ import annotations

import enum
import importlib.util
import sys
from pathlib import Path

JPEG = {'.jpg', '.jpeg', '.jpe'}
RAW = {'.cr2', '.cr3', '.crw', '.nef', '.nrw', '.arw', '.sr2', '.srf',
       '.dng', '.raf', '.orf', '.rw2', '.pef', '.raw', '.rwl', '.3fr',
       '.fff', '.iiq', '.erf', '.srw', '.mrw', '.x3f'}
PSD = {'.psd', '.psb'}
OTHER = {'.tif', '.tiff', '.png', '.bmp', '.webp'}
SUPPORTED = JPEG | PSD | RAW | OTHER
SIDECAR = {'.xmp', '.thm', '.pp3', '.dop', '.cos', '.aae', '.on1'}


class MediaKind(enum.StrEnum):
    """What a file is, judged by its extension only."""
    JPEG = 'jpeg'
    PHOTOSHOP = 'photoshop'
    RAW = 'raw'
    RASTER = 'raster'
    SIDECAR = 'sidecar'
    UNKNOWN = 'unknown'

    @property
    def decodable(self) -> bool:
        return self not in (MediaKind.SIDECAR, MediaKind.UNKNOWN)


def kind_of(path: Path) -> MediaKind:
    ext = path.suffix.lower()
    for extensions, kind in ((JPEG, MediaKind.JPEG), (PSD, MediaKind.PHOTOSHOP), (RAW, MediaKind.RAW),
                             (OTHER, MediaKind.RASTER), (SIDECAR, MediaKind.SIDECAR)):
        if ext in extensions:
            return kind
    return MediaKind.UNKNOWN


def missing_codec(path: Path) -> str | None:
    """Explain how to install the decoder this file needs, or None when it is available."""
    module, extra = {MediaKind.RAW: ('rawpy', 'raw'), MediaKind.PHOTOSHOP: ('psd_tools', 'psd')}.get(
        kind_of(path), (None, None))
    if module is None or module in sys.modules or importlib.util.find_spec(module):
        return None
    return f"{path.suffix.lower()} support is not installed; install frameindex[{extra}]"
