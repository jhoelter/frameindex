"""Private staging for output that must appear only when it is finished."""
from __future__ import annotations

import errno
import hashlib
import os
from pathlib import Path

try:
    import fcntl
except ImportError:  # not a supported platform, but nothing else depends on it
    fcntl = None  # type: ignore[assignment]

STAGING = '.staging'
INCOMPLETE = 'INCOMPLETE'


class HashingWriter:
    """Write-only file wrapper that records the digest of exactly the bytes written."""

    def __init__(self, file):
        self._file, self._hash = file, hashlib.sha256()

    def write(self, data) -> int:
        self._hash.update(data)
        return self._file.write(data)

    def flush(self) -> None:
        self._file.flush()

    def hexdigest(self) -> str:
        return self._hash.hexdigest()


def is_unpublished(out: Path, marker: str) -> bool:
    """True for a folder claimed by an earlier run that stopped before publishing anything."""
    if out.is_symlink() or not out.is_dir():
        return False
    names = {p.name for p in out.iterdir()}
    return ({marker, INCOMPLETE} <= names <= {marker, INCOMPLETE, STAGING}
            and all((out / n).is_file() and not (out / n).is_symlink() for n in (marker, INCOMPLETE)))


class Staging:
    """Claim ``out`` with its markers, collect files in ``out/.staging``, then publish them together.

    INCOMPLETE exists from the first write until ``publish(complete=True)`` ends, so an interrupted run can never
    be mistaken for a finished archive.
    """

    def __init__(self, out: Path, marker: str, marker_text: str, incomplete_text: str):
        self.out, self.path = out, out / STAGING
        self._marker, self._texts, self._lock = marker, (marker_text, incomplete_text), -1

    def __enter__(self) -> Staging:
        self.out.mkdir(parents=True, exist_ok=True)
        if any(self.out.iterdir()) and not is_unpublished(self.out, self._marker):
            raise ValueError(f'Output already exists and is not empty: {self.out}; choose --output')
        (self.out / self._marker).write_text(self._texts[0], encoding='utf-8')
        self._acquire()
        try:
            os.write(self._lock, self._texts[1].encode())
            self._clear()
            self.path.mkdir(mode=0o700)
        except BaseException:
            os.close(self._lock)
            raise
        return self

    def _acquire(self) -> None:
        incomplete = self.out / INCOMPLETE
        self._lock = os.open(incomplete, os.O_WRONLY | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o644)
        try:
            if fcntl is not None:
                try:
                    fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError(f'Another run is writing to {self.out}') from None
                except OSError as exc:  # some network filesystems have no locks
                    if exc.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOLCK, errno.EINVAL):
                        raise
            # The previous holder may have finished between our check and our lock.
            if not incomplete.exists() or not os.path.samestat(os.fstat(self._lock), incomplete.stat()):
                raise ValueError(f'Another run just finished in {self.out}')
            if not is_unpublished(self.out, self._marker):
                raise ValueError(f'Output already exists and is not empty: {self.out}; choose --output')
            os.ftruncate(self._lock, 0)
        except BaseException:
            os.close(self._lock)
            raise

    def _clear(self) -> None:
        """Remove our own leftovers: plain files directly inside the staging directory."""
        if self.path.is_symlink():
            raise ValueError(f'Refusing unexpected staging link: {self.path}')
        if self.path.is_dir():
            for leftover in self.path.iterdir():
                leftover.unlink()
            self.path.rmdir()

    def write_text(self, name: str, text: str) -> None:
        (self.path / name).write_text(text, encoding='utf-8')

    def publish(self, names: list[str], complete: bool) -> None:
        """Move ``names`` into place in order. Pass the checksum list last."""
        for name in names:
            if (self.out / name).exists():
                raise ValueError(f'Refusing to overwrite {self.out / name}')
            os.replace(self.path / name, self.out / name)
        self.path.rmdir()  # also proves that nothing was left unpublished
        if complete:
            (self.out / INCOMPLETE).unlink()

    def __exit__(self, *exc: object) -> None:
        try:
            self._clear()
        except (OSError, ValueError):
            pass  # INCOMPLETE is still there; the next run clears the leftovers
        finally:
            os.close(self._lock)
