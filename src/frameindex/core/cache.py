"""Private, disposable cache of rendered thumbnails.

Entries are keyed by original content plus everything that affects the pixels. They speed up rendering and are never
evidence about an original. Every problem degrades to a miss and one diagnostic.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

OWNER = '.frameindex-cache'
VERSION = 'v1'
MAGIC = b'FRAMEINDEX-THUMBNAIL-1\n'
ENTRY = re.compile(r'[0-9a-f]{64}\.thumb')
TEMPORARY = re.compile(r'\.[0-9a-f]{64}\.[0-9a-f]{16}\.tmp')
STALE_SECONDS = 3600
NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)


class CacheUnavailable(OSError):
    """The cache directory cannot be used safely."""


@dataclass(frozen=True)
class CachedThumbnail:
    image: Image.Image
    facts: dict


def make_key(dependencies: dict) -> str:
    return hashlib.sha256(json.dumps(dependencies, sort_keys=True).encode()).hexdigest()


def _plain_directory(path: Path) -> bool:
    try:
        return stat.S_ISDIR(path.lstat().st_mode)
    except FileNotFoundError:
        return False


class ThumbnailCache:
    def __init__(self, root: Path, max_bytes: int, *, create: bool = True):
        self.root, self.base, self.max_bytes = root, root / VERSION, max_bytes
        self.diagnostics: list[str] = []
        self._written = 0
        try:
            if create and not root.exists():
                root.mkdir(parents=True, mode=0o700, exist_ok=True)  # another run may create it first
            if not _plain_directory(root):
                raise CacheUnavailable(f'not a plain directory: {root}')
            owner = root / OWNER
            if not owner.exists() and create and not any(root.iterdir()):
                owner.write_text('Disposable FrameIndex thumbnails. Safe to delete.\n', encoding='utf-8')
            if owner.is_symlink() or not owner.is_file():
                raise CacheUnavailable(f'not a FrameIndex cache: {root}')
            if create:
                self.base.mkdir(mode=0o700, exist_ok=True)
            if self.base.is_symlink():
                raise CacheUnavailable(f'cache contains a symbolic link: {self.base}')
        except CacheUnavailable:
            raise
        except OSError as exc:
            raise CacheUnavailable(f'cannot use {root}: {exc.strerror or exc}') from exc

    def _path(self, key: str) -> Path:
        shard = self.base / key[:2]
        if shard.is_symlink() or self.base.is_symlink():
            raise CacheUnavailable(f'cache contains a symbolic link: {shard}')
        return shard / f'{key}.thumb'

    def _report(self, message: str) -> None:
        if message not in self.diagnostics:
            self.diagnostics.append(message)

    def get(self, key: str) -> CachedThumbnail | None:
        try:
            path = self._path(key)
            descriptor = os.open(path, os.O_RDONLY | NOFOLLOW)
            with os.fdopen(descriptor, 'rb') as f:
                data = f.read()
        except FileNotFoundError:
            return None
        except OSError as exc:
            self._report(f'cache read failed: {exc.strerror or exc}')
            return None
        try:
            if not data.startswith(MAGIC):
                raise ValueError('unknown format')
            digest, _, body = data[len(MAGIC):].partition(b'\n')
            if hashlib.sha256(body).hexdigest().encode() != digest:
                raise ValueError('checksum mismatch')
            header, _, pixels = body.partition(b'\n')
            meta = json.loads(header)
            if meta['key'] != key:
                raise ValueError('entry belongs to another key')
            with Image.open(io.BytesIO(pixels), formats=['PNG']) as source:
                image = source.convert('RGB')
        except Exception as exc:
            self._report(f'ignored damaged cache entry {key[:12]}: {exc}')
            return None
        try:
            os.utime(path)  # recency for eviction
        except OSError:
            pass
        return CachedThumbnail(image, meta['facts'])

    def put(self, key: str, image: Image.Image, facts: dict) -> None:
        buffer = io.BytesIO()
        image.save(buffer, 'PNG', compress_level=1)
        body = json.dumps({'key': key, 'facts': facts}).encode() + b'\n' + buffer.getvalue()
        data = MAGIC + hashlib.sha256(body).hexdigest().encode() + b'\n' + body
        try:
            path = self._path(key)
            path.parent.mkdir(mode=0o700, exist_ok=True)
            temporary = path.parent / f'.{key}.{secrets.token_hex(8)}.tmp'
            try:
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600)
                with os.fdopen(descriptor, 'wb') as f:
                    f.write(data)
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        except OSError as exc:
            self._report(f'cache write failed: {exc.strerror or exc}')
            return
        self._written += len(data)
        if self._written > self.max_bytes // 10:  # keep the bound without listing the cache for every write
            self.prune()

    def finish(self) -> None:
        """Enforce the size limit after a run that added anything."""
        if self._written:
            self.prune()

    def _owned(self) -> Iterator[tuple[Path, os.stat_result]]:
        """Regular files with our names, in our folders. Never follows links."""
        if not _plain_directory(self.base):
            return
        for shard in sorted(self.base.iterdir()):
            if not re.fullmatch('[0-9a-f]{2}', shard.name) or not _plain_directory(shard):
                continue
            for path in sorted(shard.iterdir()):
                try:
                    info = path.lstat()
                except FileNotFoundError:
                    continue
                if stat.S_ISREG(info.st_mode) and (ENTRY.fullmatch(path.name) or TEMPORARY.fullmatch(path.name)):
                    yield path, info

    def status(self) -> dict[str, int]:
        sizes = [info.st_size for path, info in self._owned() if ENTRY.fullmatch(path.name)]
        return {'entries': len(sizes), 'bytes': sum(sizes)}

    def prune(self, max_bytes: int | None = None) -> dict[str, int]:
        """Delete least recently used entries beyond the limit, plus abandoned temporary files."""
        limit, self._written = self.max_bytes if max_bytes is None else max_bytes, 0
        entries, removed, freed = [], 0, 0
        try:
            for path, info in self._owned():
                if ENTRY.fullmatch(path.name):
                    entries.append((info.st_mtime_ns, info.st_size, path))
                elif time.time() - info.st_mtime > STALE_SECONDS:
                    path.unlink(missing_ok=True)
            remaining = sum(size for _, size, _ in entries)
            for _, size, path in sorted(entries):
                if remaining <= limit:
                    break
                path.unlink(missing_ok=True)
                remaining, removed, freed = remaining - size, removed + 1, freed + size
        except OSError as exc:
            self._report(f'cache pruning failed: {exc.strerror or exc}')
        return {'removed': removed, 'freed_bytes': freed}
