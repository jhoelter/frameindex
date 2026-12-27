"""Versions of everything that can change rendered pixels."""
from __future__ import annotations

import hashlib
import sys
from functools import cache
from importlib import metadata

from PIL import features

from frameindex.core.decode import ICC
from frameindex.core.formats import MediaKind

# Increase whenever decoding, scaling or drawing changes the pixels FrameIndex produces.
RENDERER = 1


def _version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


@cache
def environment(kind: MediaKind | None = None) -> dict:
    """Rendering dependencies for one kind of file, or for all kinds."""
    facts: dict = {'renderer': RENDERER, 'pillow': _version('pillow'), 'platform': sys.platform,
                   'output_profile': hashlib.sha256(ICC).hexdigest()[:16],
                   **{name: features.version(name) for name in ('jpg', 'zlib', 'libtiff', 'webp', 'littlecms2')}}
    if kind in (None, MediaKind.RAW):
        facts['rawpy'] = _version('rawpy')
        if facts['rawpy']:
            import rawpy
            facts['libraw'] = list(getattr(rawpy, 'libraw_version', ()))
    if kind in (None, MediaKind.PHOTOSHOP):
        facts.update({name: _version(name) for name in ('psd-tools', 'numpy', 'scipy', 'aggdraw')})
    return facts
