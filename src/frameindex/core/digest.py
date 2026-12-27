"""Streaming digests of original bytes."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from frameindex.core.errors import SourceChangedError


def signature(stat: os.stat_result) -> tuple[int, int, int, int, int]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def stream_digest(path: Path, algorithm: str = 'sha256') -> str:
    if algorithm not in hashlib.algorithms_available or algorithm.startswith('shake'):
        raise ValueError(f'Unsupported digest algorithm: {algorithm}')
    with path.open('rb') as f:
        before = signature(os.fstat(f.fileno()))
        value = hashlib.file_digest(f, algorithm).hexdigest()
        if signature(os.fstat(f.fileno())) != before:
            raise SourceChangedError(f'File changed while reading: {path}')
    return value


def sha256(path: Path) -> str:
    return stream_digest(path)
