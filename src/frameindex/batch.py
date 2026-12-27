"""Scan one root and write a separate archive for every project found below it."""
from __future__ import annotations

import csv
import fnmatch
import hashlib
import json
import math
import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from frameindex import __version__
from frameindex.archive import Job, make_session, report_session, settings_of, write_archive
from frameindex.core.formats import missing_codec
from frameindex.core.ordering import total
from frameindex.core.paths import overlaps
from frameindex.core.scan import EntryStatus, MediaEntry, scan
from frameindex.grouping import MARKER, pair
from frameindex.incremental import destination, make_plan, versions
from frameindex.layout import Layout
from frameindex.verify import ArchiveError, verify_archive

# Every directory whose name starts with "ContactSheets" is excluded from scanning, so a mirrored source
# directory can never collide with this leaf name.
LEAF = 'ContactSheets'
REPORTS = 'ContactSheets-Batch'
LIBRARIES = ('.photoslibrary', '.photolibrary', '.migratedphotolibrary', '.aplibrary', '.lrlibrary', '.lrdata',
             '.cocatalog', '.imovielibrary', '.fcpbundle')
PLATFORM = {'@eadir', '__macosx', '$recycle.bin', 'system volume information', 'lost+found'}
RESERVED = re.compile(r'(con|prn|aux|nul|com\d|lpt\d)(\..*)?', re.I)
Parts = tuple[str, ...]


@dataclass
class Group:
    base: Parts
    scope: str  # folder, direct, depth, tree or project
    entries: list[MediaEntry] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    output: Path = Path()
    finished: Path | None = None
    photographs: list[list[Path]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return '/'.join(self.base) or '.'


@dataclass
class Survey:
    groups: list[Group]
    skipped: list[tuple[str, str]]
    errors: list[tuple[str, str]]


def _excluded_directory(path: Path, relative: str, excludes: list[str]) -> str | None:
    name = path.name.casefold()
    if name.startswith('.'):
        return 'hidden directory'
    if name.startswith('contactsheets') or os.path.isfile(path / MARKER):  # False, not an error, when unreadable
        return 'contact sheet archive'
    if name in PLATFORM:
        return 'platform metadata'
    if name.endswith(LIBRARIES):
        return 'photo library or catalogue'
    return _excluded(relative, excludes)


def _excluded(relative: str, excludes: list[str]) -> str | None:
    name = relative.rsplit('/', 1)[-1]
    for pattern in excludes:
        if fnmatch.fnmatchcase(relative, pattern.rstrip('/')) or fnmatch.fnmatchcase(name, pattern.rstrip('/')):
            return f'--exclude {pattern}'
    return None


def assign(folder: Parts, mode: str, depth: int | None, projects: set[Parts]) -> tuple[Parts, str]:
    """Decide which group owns the files directly inside ``folder``."""
    for i in range(len(folder), -1, -1):  # nearest explicit boundary wins
        if folder[:i] in projects:
            return folder[:i], 'project'
    if mode == 'tree':
        return (), 'tree'
    if mode == 'depth':
        assert depth is not None
        return (folder[:depth], 'depth') if len(folder) >= depth else (folder, 'direct')
    return folder, 'folder'


def survey(root: Path, mode: str = 'folder', depth: int | None = None, excludes: list[str] | None = None,
           projects: list[str] | None = None, marker: str | None = None, cross_folder: bool = True) -> Survey:
    excludes = excludes or []
    boundaries: set[Parts] = set()
    for text in projects or []:
        pure = PurePosixPath(text)
        if pure.is_absolute() or '..' in pure.parts or not (root / pure).is_dir():
            raise ValueError(f'--project must name a directory inside the root: {text}')
        boundaries.add(pure.parts)
    eligible: list[tuple[Parts, MediaEntry]] = []
    unread: list[tuple[Parts, str]] = []
    skipped, errors = [], []
    for entry in scan(root, True, lambda path, relative: _excluded_directory(path, relative, excludes)):
        parts = tuple(entry.relative_path.split('/'))
        if marker and parts[-1] == marker and entry.status is EntryStatus.OK:
            boundaries.add(parts[:-1])
            skipped.append((entry.relative_path, 'project boundary marker'))
        elif entry.status in (EntryStatus.SYMLINK, EntryStatus.SPECIAL):
            skipped.append((entry.relative_path, entry.reason or 'not a regular file'))
        elif parts[-1].startswith('.'):
            skipped.append((entry.relative_path, 'hidden file'))
        elif why := _excluded(entry.relative_path, excludes):
            skipped.append((entry.relative_path, why))
        elif entry.status is EntryStatus.UNREADABLE and (entry.reason or '').startswith('directory'):
            errors.append((entry.relative_path, f'unreadable {entry.reason}'))
            unread.append((parts, entry.relative_path))
        elif not entry.kind.decodable:
            skipped.append((entry.relative_path, 'unsupported extension'))
        else:  # an unreadable photograph stays eligible, so its failure shows up in the manifest
            eligible.append((parts[:-1], entry))
    groups: dict[Parts, Group] = {}
    for folder, entry in eligible:
        base, scope = assign(folder, mode, depth, boundaries)
        groups.setdefault(base, Group(base, scope)).entries.append(entry)
    for folder, relative in unread:
        base, scope = assign(folder, mode, depth, boundaries)
        if scope not in ('folder', 'direct') and base in groups:
            groups[base].blocked.append(relative)
    for group in groups.values():
        stems = defaultdict(list)
        for entry in group.entries:
            stems[(entry.path.parent, entry.path.stem.casefold())].append(entry.path)
        # A tree holds unrelated projects, so equal names in different folders are never evidence there.
        group.photographs, group.notes = pair(stems, root.joinpath(*group.base),
                                              cross_folder and group.scope in ('depth', 'project'))
    ordered = sorted(groups.values(), key=lambda g: [total(p) for p in g.base])
    return Survey(ordered, skipped, errors)


def _safe(name: str) -> str:
    return re.sub(r'[<>:"|?*\\\x00-\x1f]', '_', name).rstrip('. ') or '_'


def place_outputs(groups: list[Group], out: Path) -> None:
    """Mirror source folders, disambiguating names that collide on case-insensitive or restricted filesystems."""
    def key(parts: Parts) -> str:
        return unicodedata.normalize('NFC', unicodedata.normalize('NFC', '/'.join(parts)).casefold())

    def suffix(group: Group) -> str:
        return '~' + hashlib.sha256(os.fsencode(group.id)).hexdigest()[:8]

    chosen: dict[int, Parts] = {}
    for i, group in enumerate(groups):
        parts = tuple(_safe(p) for p in group.base)
        if parts != group.base or any(RESERVED.fullmatch(p) for p in parts):
            parts = tuple('_' + p if RESERVED.fullmatch(p) else p for p in parts)
            parts = (*parts[:-1], parts[-1] + suffix(group))
        chosen[i] = parts
    counts = Counter(key(p) for p in chosen.values())
    for i, group in enumerate(groups):
        parts = chosen[i]
        if counts[key(parts)] > 1:
            parts = (*parts[:-1], parts[-1] + suffix(group))
            group.notes.append(f'Output name collision; written to {"/".join(parts)}')
        chosen[i] = parts
        group.output = out.joinpath(*parts)
    if len({key(p) for p in chosen.values()}) != len(groups):
        raise ValueError('Output names still collide; use --project or --exclude to separate the groups')


def check_roots(root: Path, out: Path) -> None:
    if overlaps(root, out):
        raise ValueError(f'Batch output must be separate from the source: {out}')


def signature(group: Group, layout: Layout, args) -> str:
    """Cheap fingerprint of a group's inputs and settings, used to keep finished work on a retry."""
    record = [[repr(layout), settings_of(args)], group.scope,
              [[e.relative_path, e.size, e.mtime_ns] for e in group.entries],
              [[str(p.relative_to(group_root(group))) for p in photo] for photo in group.photographs]]
    return hashlib.sha256(json.dumps(record).encode()).hexdigest()


def group_root(group: Group) -> Path:
    entry = group.entries[0]
    up = len(entry.relative_path.split('/')) - len(group.base)
    return entry.path.parents[up - 1]


def _destination(group: Group, out: Path) -> Path:
    here = out
    for part in group.output.relative_to(out).parts:
        here /= part
        if here.is_symlink():
            raise ValueError(f'Refusing to write through a symbolic link: {here}')
    return destination(group.output / LEAF)


def _finished(group: Group, layout: Layout, args) -> Path | None:
    for _, path in versions(group.output / LEAF):
        try:
            record = verify_archive(path)
        except (ArchiveError, OSError):
            continue
        if record.get('group') == group.id:
            return path if record.get('inputs') == signature(group, layout, args) else None
    return None


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8',
                         errors='surrogateescape')
    temporary.replace(path)


def _report_directory(out: Path) -> Path:
    base = out / REPORTS
    base.mkdir(exist_ok=True)
    number = max([int(p.name[4:]) for p in base.glob('run-*') if p.name[4:].isdecimal()], default=0) + 1
    path = base / f'run-{number:03d}'
    path.mkdir()
    return path


def run_batch(args) -> int:
    layout = Layout(args.per_page, args.width, args.columns, args.quality)
    if (args.group_by == 'depth') != (args.depth is not None):
        raise ValueError('--depth and --group-by depth must be used together')
    if args.depth is not None and args.depth < 1:
        raise ValueError('--depth must be at least 1')
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Not a directory: {root}')
    out = Path(args.output).expanduser().resolve()
    check_roots(root, out)
    session = make_session(args)
    found = survey(root, args.group_by, args.depth, args.exclude, args.project, args.project_marker,
                   not args.no_cross_folder_match)
    if not found.groups:
        raise ValueError(f'No supported photos found below {root}' +
                         (f'; unreadable: {len(found.errors)}' if found.errors else ''))
    if out.exists() and (not out.is_dir() or (any(out.iterdir()) and not (out / MARKER).is_file())):
        raise ValueError(f'Batch output exists and was not created by FrameIndex: {out}')
    place_outputs(found.groups, out)
    describe(found, root, out, args, layout)
    if args.dry_run:
        return 1 if found.errors else 0
    if args.plan_only:
        for group in found.groups:
            print(f'\n== {group.id}')
            _plan(group, layout, args, session).describe()
        return 1 if found.errors else 0

    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text('Contact sheet archives; not a source directory.\n', encoding='utf-8')
    report = _report_directory(out)
    (report / 'INCOMPLETE').write_text('Batch not finished. Do not delete source files.\n', encoding='utf-8')
    with (report / 'inventory.csv').open('w', newline='', encoding='utf-8', errors='surrogateescape') as f:
        writer = csv.writer(f)
        writer.writerow(['path', 'disposition', 'group', 'reason'])
        writer.writerows([e.relative_path, 'grouped', g.id, ''] for g in found.groups for e in g.entries)
        writer.writerows([path, 'skipped', '', reason] for path, reason in found.skipped)
        writer.writerows([path, 'error', '', reason] for path, reason in found.errors)
    results: list[dict] = []
    status = dict(schema=1, generator=f'FrameIndex {__version__}', state='running', source=str(root),
                  group_by=args.group_by, depth=args.depth, groups_planned=len(found.groups),
                  files_grouped=sum(len(g.entries) for g in found.groups), entries_skipped=len(found.skipped),
                  scan_errors=len(found.errors), review_required=True, groups=results)
    _write_json(report / 'status.json', status)
    try:
        for number, group in enumerate(found.groups, 1):
            print(f'\n== [{number}/{len(found.groups)}] {group.id}')
            results.append(_run_group(group, out, layout, args, session))
            print(f"== {group.id}: {results[-1]['status']}" +
                  (f" ({results[-1]['error']})" if results[-1]['error'] else ''))
            _write_json(report / 'status.json', status)
    except KeyboardInterrupt:
        status['state'] = 'interrupted'
        _write_json(report / 'status.json', status)
        raise
    tally = Counter(r['status'] for r in results)
    complete = not found.errors and tally['complete'] + tally['kept'] == len(results)
    status['state'] = 'complete' if complete else 'incomplete'
    _write_json(report / 'status.json', status)
    if session:
        report_session(session)
    if complete:
        (report / 'INCOMPLETE').unlink()
    print(f'\nBatch {status["state"]}: ' + ', '.join(f'{n} {k}' for k, n in sorted(tally.items())) +
          f'; {len(found.errors)} scan errors\nReport: {report}')
    return 0 if complete else 1


def _plan(group: Group, layout: Layout, args, session):
    return make_plan(group_root(group), layout, group.photographs, [], group.notes, settings_of(args), session,
                     [p for _, p in versions(group.output / LEAF)], group.id)


def _run_group(group: Group, out: Path, layout: Layout, args, session) -> dict:
    result = dict(group=group.id, scope=group.scope, status='failed', output=None, files=len(group.entries),
                  photographs=len(group.photographs), sheets=0, failed_photographs=0,
                  matching_warnings=len(group.notes), pages_reused=0, pages_rendered=0, error=None)
    try:
        if group.blocked:
            raise OSError('unreadable directories inside the group: ' + ', '.join(group.blocked))
        if done := group.finished:
            sheets = math.ceil(len(group.photographs) / layout.per_page)
            result.update(status='kept', output=str(done.relative_to(out)), sheets=sheets)
            return result
        if missing := sorted({hint for photo in group.photographs if (hint := missing_codec(photo[0]))}):
            raise ValueError('; '.join(missing))
        plan = _plan(group, layout, args, session) if args.incremental else None
        if plan:
            plan.describe()
            if plan.unchanged:
                result.update(status='kept', output=str(plan.prior.archive.relative_to(out)), sheets=len(plan.pages),
                              pages_reused=len(plan.pages))
                return result
        target = _destination(group, out)
        result['output'] = str(target.relative_to(out))
        job = Job(group_root(group), target, layout, group.photographs, [], group.notes, args.full_raw,
                  provenance=dict(schema=1, generator=f'FrameIndex {__version__}', group=group.id,
                                  inputs=signature(group, layout, args)), plan=plan, session=session)
        code = write_archive(job)
        result.update(status='incomplete' if code else 'complete', failed_photographs=job.stats['FAILED'],
                      pages_reused=job.stats['pages_reused'], pages_rendered=job.stats['pages_rendered'],
                      sheets=math.ceil(len(group.photographs) / layout.per_page))
    except Exception as exc:  # one damaged project must not stop the others
        result['error'] = f'{type(exc).__name__}: {exc}'
    return result


def describe(found: Survey, root: Path, out: Path, args, layout: Layout) -> None:
    print(f'Root: {root}\nOutput: {out}\nGrouping: {args.group_by}' + (f' {args.depth}' if args.depth else '') +
          f'; {len(found.groups)} groups; {sum(len(g.entries) for g in found.groups)} files; '
          f'{len(found.skipped)} skipped; {len(found.errors)} errors')
    for group in found.groups:
        done = group.finished = None if args.incremental else _finished(group, layout, args)
        try:
            target = str((done or _destination(group, out)).relative_to(out))
        except ValueError as exc:
            target = f'BLOCKED: {exc}'
        print(f'GROUP: {group.id} [{group.scope}] {len(group.entries)} files, {len(group.photographs)} photographs, '
              f'{math.ceil(len(group.photographs) / layout.per_page)} sheets -> '
              f'{target}{" (already complete)" if done else ""}')
        for note in group.notes:
            print(f'  REVIEW: {note}')
        if args.dry_run:
            base = group_root(group)
            for photo in group.photographs:
                print('  SELECT:', photo[0].relative_to(base))
                for alternative in photo[1:]:
                    print('    ALTERNATIVE:', alternative.relative_to(base))
    for name, reason in found.skipped:
        print(f'SKIPPED: {name} ({reason})')
    for name, reason in found.errors:
        print(f'ERROR: {name} ({reason})')
