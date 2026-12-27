"""Decode the preferred file of a group, falling back to its alternatives."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PIL import Image

from frameindex.core.cache import ThumbnailCache, make_key
from frameindex.core.decode import develop_raw, load_psd, load_raster
from frameindex.core.digest import sha256, signature
from frameindex.core.environment import environment
from frameindex.core.formats import PSD, RAW, kind_of
from frameindex.core.preview import PreviewUnavailable, embedded_preview

EMBEDDED = 'raw-embedded-jpeg'


def load_photo(path, layout, full_raw=False):
    if path.suffix.lower() in PSD:
        return load_psd(path)
    if path.suffix.lower() in RAW:
        return develop_raw(path, half_size=not full_raw and layout.thumb_w <= 1500), []
    return load_raster(path)


class Session:
    """Optional decoding behaviour for one run, with a record of what produced each image.

    The default command uses no session and takes the original code path.
    """

    def __init__(self, raw_preview: bool = False, cache: ThumbnailCache | None = None):
        self.raw_preview, self.cache = raw_preview, cache
        self._digests: dict[Path, tuple[tuple, str]] = {}
        self.stats: Counter[str] = Counter()
        self.origin: dict = {}  # how the most recent image was produced

    def digest(self, path: Path) -> str:
        """Digest of the original bytes, read once per run unless the file visibly changes."""
        seen = signature(path.stat())
        if path not in self._digests or self._digests[path][0] != seen:
            self._digests[path] = seen, sha256(path)
            self.stats['files_hashed'] += 1
        return self._digests[path][1]

    def unchanged(self, path: Path) -> bool:
        return path in self._digests and self._digests[path][0] == signature(path.stat())

    def decode(self, path, layout, full_raw=False):
        """Return (thumbnail, decoded size, warnings) and set ``origin``."""
        if self.cache is None:
            return self._decode(path, layout, full_raw)
        kind = kind_of(path)
        key = make_key({'content': self.digest(path), 'kind': str(kind), 'tile': [layout.thumb_w, layout.thumb_h],
                        'half_raw': not full_raw and layout.thumb_w <= 1500, 'raw_preview': self.raw_preview,
                        'environment': environment(kind)})
        if hit := self.cache.get(key):
            self.stats['cache_hits'] += 1
            self.origin = hit.facts['origin']
            return hit.image, tuple(hit.facts['size']), list(hit.facts['warnings'])
        self.stats['cache_misses'] += 1
        img, size, notes = self._decode(path, layout, full_raw)
        if self.unchanged(path):  # never store pixels under the digest of different bytes
            self.cache.put(key, img, {'size': size, 'warnings': notes, 'origin': self.origin})
        return img, size, notes

    def _decode(self, path, layout, full_raw):
        origin: dict = {}
        if self.raw_preview and path.suffix.lower() in RAW:
            try:
                img, notes = embedded_preview(path, (layout.thumb_w, layout.thumb_h))
                self.stats['embedded_previews'] += 1
                size = img.size
                self.origin = {'decoder': EMBEDDED, 'preview_width': size[0], 'preview_height': size[1]}
                return shrink(img, layout), size, notes
            except PreviewUnavailable as exc:
                origin['fallback_reason'] = str(exc)
        self.stats['full_decodes'] += 1
        img, notes = load_photo(path, layout, full_raw)
        size = img.size
        self.origin = {'decoder': decoder_name(path, notes), **origin}
        return shrink(img, layout), size, notes


def decoder_name(path, notes):
    ext = path.suffix.lower()
    if ext in PSD:
        return 'psd-layers' if any('layer rendering' in n for n in notes) else 'psd-composite'
    return 'raw-developed' if ext in RAW else 'pillow'


def shrink(img, layout):
    img.thumbnail((layout.thumb_w, layout.thumb_h), Image.Resampling.LANCZOS)
    return img


def select_photo(candidates, layout, full_raw=False, session=None):
    warnings: list[str] = []
    for path in candidates:
        try:
            if session is not None:
                img, size, notes = session.decode(path, layout, full_raw)
            else:
                img, notes = load_photo(path, layout, full_raw)
                size = img.size
                shrink(img, layout)
            return img, path, size, warnings + notes
        except Exception as exc:
            warnings.append(f'{path.name}: {type(exc).__name__}: {exc}')
    if session is not None:
        session.origin = {'decoder': None}
    return None, candidates[0], None, warnings
