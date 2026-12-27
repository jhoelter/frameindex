"""Filesystem enumeration, free of any grouping, filtering or preference policy."""
from __future__ import annotations

import enum
import os
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from frameindex.core.formats import MediaKind, kind_of
from frameindex.core.ordering import total


class EntryStatus(enum.StrEnum):
    OK = 'ok'
    UNREADABLE = 'unreadable'
    SYMLINK = 'symlink'
    SPECIAL = 'special'


@dataclass(frozen=True, slots=True)
class MediaEntry:
    """One occurrence on disk. ``relative_path`` uses forward slashes and is relative to the scanned root."""
    path: Path
    relative_path: str
    kind: MediaKind
    status: EntryStatus
    size: int | None = None
    mtime_ns: int | None = None
    reason: str | None = None


def scan(root: Path, recursive: bool, prune: Callable[[Path, str], str | None] | None = None) -> Iterator[MediaEntry]:
    """Walk ``root``. A reason returned by ``prune`` reports that directory as one SPECIAL entry and skips it."""
    # An explicit stack keeps memory proportional to pending directories, not to the tree.
    pending = [(root, '')]
    while pending:
        directory, prefix = pending.pop()
        try:
            with os.scandir(directory) as it:
                entries = sorted(it, key=lambda e: total(e.name))
        except OSError as exc:
            if not prefix:
                raise
            yield MediaEntry(directory, prefix[:-1], MediaKind.UNKNOWN, EntryStatus.UNREADABLE,
                             reason=f'directory: {exc.strerror or exc}')
            continue
        children = []
        for entry in entries:
            path, relative = directory / entry.name, prefix + entry.name
            kind = kind_of(path)
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError as exc:
                yield MediaEntry(path, relative, kind, EntryStatus.UNREADABLE, reason=exc.strerror or str(exc))
                continue
            if stat.S_ISLNK(info.st_mode):
                yield MediaEntry(path, relative, kind, EntryStatus.SYMLINK, reason='symbolic link, not followed')
            elif stat.S_ISDIR(info.st_mode):
                if prune and (why := prune(path, relative)):
                    yield MediaEntry(path, relative, MediaKind.UNKNOWN, EntryStatus.SPECIAL, reason=why)
                elif recursive:
                    children.append((path, relative + '/'))
            elif not stat.S_ISREG(info.st_mode):
                yield MediaEntry(path, relative, kind, EntryStatus.SPECIAL, reason='not a regular file')
            else:
                readable = os.access(path, os.R_OK)
                yield MediaEntry(path, relative, kind, EntryStatus.OK if readable else EntryStatus.UNREADABLE,
                                 info.st_size, info.st_mtime_ns, None if readable else 'permission denied')
        pending.extend(reversed(children))
