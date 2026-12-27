"""Check finished archives before trusting them."""
from __future__ import annotations

import json
import re
from pathlib import Path

from frameindex.core.digest import sha256
from frameindex.grouping import MARKER

SHEET = re.compile(r'ContactSheet-\d{3,}\.jpg')
AUDIT = {'manifest.csv', 'ignored.csv', 'matching-warnings.txt', 'summary.json', 'summary.txt', 'frameindex.json'}


class ArchiveError(ValueError):
    """An archive is unfinished, damaged or not ours."""


def read_sums(archive: Path) -> dict[str, str]:
    """Read SHA256SUMS of a completed archive. Only plain names FrameIndex itself writes are accepted."""
    if archive.is_symlink() or not (archive / MARKER).is_file():
        raise ArchiveError('not a FrameIndex archive')
    if (archive / 'INCOMPLETE').exists():
        raise ArchiveError('archive is incomplete')
    sums: dict[str, str] = {}
    try:
        lines = (archive / 'SHA256SUMS').read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise ArchiveError(f'unreadable SHA256SUMS: {exc}') from exc
    for line in lines:
        digest, _, name = line.partition('  ')
        if not re.fullmatch('[0-9a-f]{64}', digest) or not (name in AUDIT or SHEET.fullmatch(name)) or name in sums:
            raise ArchiveError(f'unexpected SHA256SUMS entry: {line!r}')
        sums[name] = digest
    if not {'manifest.csv', 'summary.json'} <= sums.keys():
        raise ArchiveError('SHA256SUMS does not cover the manifest')
    return sums


def check_file(archive: Path, name: str, digest: str) -> None:
    path = archive / name
    if path.is_symlink() or not path.is_file():
        raise ArchiveError(f'missing file: {name}')
    if sha256(path) != digest:
        raise ArchiveError(f'checksum mismatch: {name}')


def read_provenance(archive: Path, sums: dict[str, str]) -> dict:
    if 'frameindex.json' not in sums:
        raise ArchiveError('archive has no FrameIndex provenance')
    check_file(archive, 'frameindex.json', sums['frameindex.json'])
    try:
        record = json.loads((archive / 'frameindex.json').read_text(encoding='utf-8'))
    except ValueError as exc:
        raise ArchiveError(f'unreadable provenance: {exc}') from exc
    if not isinstance(record, dict) or record.get('schema') != 1:
        raise ArchiveError('unsupported provenance schema')
    return record


def verify_archive(archive: Path) -> dict:
    """Verify every recorded checksum and return the provenance record."""
    sums = read_sums(archive)
    for name, digest in sums.items():
        check_file(archive, name, digest)
    return read_provenance(archive, sums)
