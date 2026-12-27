"""Reuse pages of an earlier archive when nothing that affects them has changed.

Earlier archives are only ever read. Reused pages are copied, after their checksum is verified.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from frameindex.core.environment import environment
from frameindex.core.staging import is_unpublished
from frameindex.grouping import MARKER
from frameindex.render import font_identity
from frameindex.verify import SHEET, ArchiveError, read_provenance, read_sums, verify_archive

DESCRIBE = {'layout': 'layout changed', 'settings': 'rendering options changed',
            'environment': 'software or font changed', 'header': 'title or pagination changed',
            'names': 'photographs added, removed, renamed or moved', 'content': 'file contents changed'}


def digest_of(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def versions(first: Path) -> list[tuple[int, Path]]:
    """Existing archives of one series, newest first: NAME, NAME-2, NAME-3, ..."""
    found = []
    if first.parent.is_dir():
        for path in first.parent.iterdir():
            match = re.fullmatch(re.escape(first.name) + r'(?:-(\d+))?', path.name)
            if match and not (match[1] and int(match[1]) < 2):
                found.append((int(match[1] or 1), path))
    return sorted(found, reverse=True)


def destination(first: Path) -> Path:
    """The next unused name of a series. A run that stopped before publishing leaves its name available."""
    existing = versions(first)
    if not existing:
        return first
    number, newest = existing[0]
    if is_unpublished(newest, MARKER) or (newest.is_dir() and not newest.is_symlink() and not any(newest.iterdir())):
        return newest
    return first.with_name(f'{first.name}-{number + 1}')


def _valid_rows(page: dict) -> bool:
    rows, components = page.get('rows'), page.get('components')
    return (isinstance(components, dict) and isinstance(components.get('names'), list) and isinstance(rows, list)
            and len(rows) == len(components['names']) and all(isinstance(r, list) and len(r) == 11 for r in rows))


@dataclass
class Prior:
    archive: Path
    record: dict
    pages: list[dict]

    @classmethod
    def load(cls, archive: Path) -> Prior:
        """Accept only a completed archive whose provenance is intact and internally consistent."""
        sums = read_sums(archive)
        record = read_provenance(archive, sums)
        pages = record.get('pages')
        if not isinstance(pages, list) or not pages:
            raise ArchiveError('archive was not made with --incremental')
        for page in pages:
            if not isinstance(page, dict) or 'fingerprint' not in page:
                raise ArchiveError('archive was not made with --incremental')
            name = page.get('file')
            if not isinstance(name, str) or not SHEET.fullmatch(name) or sums.get(name) != page.get('sha256'):
                raise ArchiveError('provenance names an unexpected page')
            # A page without fingerprint had an unreadable input. It stays valid but is never reused.
            if page['fingerprint'] not in (None, digest_of(page.get('components'))) or not _valid_rows(page):
                raise ArchiveError('provenance is inconsistent')
        return cls(archive, record, pages)

    def read(self, page: dict) -> bytes:
        """Return exactly the bytes that were verified."""
        try:
            descriptor = os.open(self.archive / page['file'], os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
            with os.fdopen(descriptor, 'rb') as f:
                data = f.read()
        except OSError as exc:
            raise ArchiveError(f'earlier page unavailable: {exc.strerror or exc}') from exc
        if hashlib.sha256(data).hexdigest() != page['sha256']:
            raise ArchiveError('earlier page is damaged')
        return data


@dataclass
class PagePlan:
    components: dict
    fingerprint: str | None  # None when an input could not be read, so the page is never reused
    prior: dict | None = None
    reason: str = 'no earlier archive'


@dataclass
class Plan:
    pages: list[PagePlan]
    audit: str
    prior: Prior | None = None
    notes: list[str] = field(default_factory=list)
    unchanged: bool = False

    @property
    def reused(self) -> int:
        return sum(p.prior is not None for p in self.pages)

    def describe(self) -> None:
        for note in self.notes:
            print(f'REVIEW: {note}')
        if self.prior:
            print(f'Earlier archive: {self.prior.archive}')
        for number, page in enumerate(self.pages, 1):
            print(f'PAGE {number:03d}: ' + ('reuse' if page.prior else f'render ({page.reason})'))
        print(f'Plan: {self.reused} pages reused, {len(self.pages) - self.reused} rendered' +
              ('; archive is already current' if self.unchanged else ''))


def _find_prior(candidates: list[Path], group: str | None, notes: list[str]) -> Prior | None:
    for path in candidates:
        try:
            prior = Prior.load(path)
        except (ArchiveError, OSError) as exc:
            notes.append(f'Cannot reuse {path.name}: {exc}')
            continue
        if prior.record.get('group') == group:
            return prior
    return None


def make_plan(root: Path, layout, groups, ignored, warnings, settings: dict, session, candidates: list[Path],
              group: str | None = None) -> Plan:
    """Fingerprint every page from the originals as they are now, and match it against an earlier archive."""
    notes: list[str] = []
    prior = _find_prior(candidates, group, notes)
    total, pages = len(groups), []
    count = math.ceil(total / layout.per_page)
    shared = {'layout': dataclasses.asdict(layout), 'settings': settings,
              'environment': {**environment(), 'font': font_identity()}}
    known = {page['fingerprint']: page for page in prior.pages if page['fingerprint']} if prior else {}
    for number in range(1, count + 1):
        part = groups[(number - 1) * layout.per_page:number * layout.per_page]
        readable, content = True, []
        for photo in part:
            digests: list[str | None] = []
            for path in photo:
                try:
                    digests.append(session.digest(path))
                except OSError:
                    digests.append(None)
                    readable = False
            content.append(digests)
        components = json.loads(json.dumps({
            **shared, 'header': [root.name, number, count, total],
            'names': [[str(p.relative_to(root)) for p in photo] for photo in part], 'content': content}))
        plan = PagePlan(components, digest_of(components) if readable else None)
        if prior:
            _match(plan, prior, known, number)
        pages.append(plan)
    # Archives are skipped here: a new version beside the photographs must not count as a change.
    outside = [entry for entry in ignored if not os.path.isfile(root / entry[0] / MARKER)]
    result = Plan(pages, digest_of([str(root), outside, warnings]), prior, notes)
    if prior:
        now = {name for page in pages for photo in page.components['names'] for name in photo}
        gone = {name for page in prior.pages for photo in page['components']['names'] for name in photo} - now
        if gone:
            notes.append(f'{len(gone)} files from the earlier archive are no longer present, such as {min(gone)}')
        if result.reused == count == len(prior.pages) and prior.record.get('audit') == result.audit:
            try:
                verify_archive(prior.archive)
                result.unchanged = True
            except (ArchiveError, OSError) as exc:
                notes.append(f'{prior.archive.name}: {exc}')
    return result


def _match(plan: PagePlan, prior: Prior, known: dict[str, dict], number: int) -> None:
    if plan.fingerprint is None:
        plan.reason = 'a source file could not be read'
        return
    if page := known.get(plan.fingerprint):
        try:
            prior.read(page)
            plan.prior = page
        except ArchiveError as exc:
            plan.reason = str(exc)
        return
    if number > len(prior.pages):
        plan.reason = 'new page'
        return
    before = prior.pages[number - 1]['components']
    plan.reason = ', '.join(text for key, text in DESCRIBE.items() if before.get(key) != plan.components[key])
