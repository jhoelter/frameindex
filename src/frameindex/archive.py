"""Write one contact sheet archive."""
from __future__ import annotations

import csv
import json
import math
import os
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from frameindex import __version__
from frameindex.core.cache import CacheUnavailable, ThumbnailCache
from frameindex.core.decode import ICC
from frameindex.core.digest import sha256
from frameindex.core.errors import SourceChangedError
from frameindex.core.formats import JPEG, PSD, RAW, missing_codec
from frameindex.core.paths import overlaps
from frameindex.core.staging import HashingWriter, Staging, is_unpublished
from frameindex.grouping import MARKER, discover
from frameindex.incremental import PagePlan, Plan, Prior, destination, make_plan, versions
from frameindex.layout import Layout
from frameindex.render import make_sheet, place
from frameindex.select import EMBEDDED, Session, select_photo
from frameindex.verify import ArchiveError

PROVENANCE = 'frameindex.json'


@dataclass
class Job:
    """One archive to write. Source names are relative to ``root``, whose name titles the sheets."""
    root: Path
    out: Path
    layout: Layout
    groups: list[list[Path]]
    ignored: list[tuple[str, str]]
    notes: list[str]
    full_raw: bool = False
    provenance: dict | None = None  # extra record written as PROVENANCE; the default command writes none
    plan: Plan | None = None  # set in incremental mode, which always has a session
    session: Session | None = None  # None keeps the original decoding path
    stats: Counter[str] = field(default_factory=Counter)


def make_session(args) -> Session | None:
    raw_preview = getattr(args, 'raw_preview', False)
    if raw_preview and args.full_raw:
        raise ValueError('--raw-preview and --full-raw contradict each other')
    cache = open_cache(args)
    incremental = getattr(args, 'incremental', False)
    if not incremental and (getattr(args, 'plan_only', False) or getattr(args, 'prior', None)):
        raise ValueError('--plan-only and --prior need --incremental')
    return Session(raw_preview, cache) if raw_preview or cache or incremental else None


def settings_of(args) -> dict:
    return {'full_raw': args.full_raw, 'raw_preview': getattr(args, 'raw_preview', False)}


def open_cache(args) -> ThumbnailCache | None:
    """Open the opt-in cache. An unusable cache is reported and ignored; one inside the photographs is an error."""
    if not getattr(args, 'cache_dir', None) or args.no_cache:
        return None
    if args.cache_max_mb < 1:
        raise ValueError('--cache-max-mb must be positive')
    folder = Path(args.cache_dir).expanduser().resolve()
    for name, other in (('source', _source(args)), ('output', _output(args))):
        if overlaps(folder, other):
            raise ValueError(f'The cache must be outside the {name} directory: {folder}')
    if args.dry_run or args.plan_only:
        return None
    try:
        return ThumbnailCache(folder, args.cache_max_mb * 1_000_000)
    except CacheUnavailable as exc:
        print(f'CACHE: disabled: {exc}', file=sys.stderr)
        return None


def _source(args) -> Path:
    return Path(args.root if hasattr(args, 'root') else args.directory).expanduser().resolve()


def _output(args) -> Path:
    base = Path() if hasattr(args, 'root') else _source(args)  # the original option is relative to the source
    return (base / Path(args.output).expanduser()).resolve()


def report_session(session: Session) -> None:
    if session.stats:
        print('Decoding: ' + ', '.join(f'{n} {k.replace("_", " ")}' for k, n in sorted(session.stats.items())))
    if session.cache is None:
        return
    session.cache.finish()
    for message in session.cache.diagnostics:
        print(f'CACHE: {message}', file=sys.stderr)


def run(args):
    layout = Layout(args.per_page, args.width, args.columns, args.quality)
    root = Path(args.directory).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Not a directory: {root}')
    out = (root / Path(args.output).expanduser()).resolve()
    if out == root or out in root.parents:
        raise ValueError('Output cannot be the source or its ancestor')
    session = make_session(args)
    groups, ignored, notes = discover(root, out, not args.no_recursive, not args.no_cross_folder_match)
    if not groups:
        raise ValueError('No supported photos found')
    total = len(groups)
    pages = math.ceil(total / layout.per_page)
    source_files = sum(map(len, groups))
    print(f'Project: {root}\nOutput: {out}\nFiles: {source_files}; groups: {total}; alternatives: {source_files-total}')
    print(f'{pages} sheets; grid {layout.cols}x{layout.rows}; {layout.width}x{layout.height} px; '
          f'thumbnail <= {layout.thumb_w}x{layout.thumb_h}; Q{layout.quality}')
    print(f'Ignored entries: {len(ignored)}; matching warnings: {len(notes)}')
    for note in notes:
        print(f'REVIEW: {note}')
    missing = sorted({hint for group in groups if (hint := missing_codec(group[0]))})
    if missing and not args.dry_run:
        raise ValueError('; '.join(missing))
    for hint in missing:
        print(f'REVIEW: {hint}')
    if args.dry_run:
        for group in groups:
            print('SELECT:', group[0].relative_to(root))
            for p in group[1:]:
                print('  ALTERNATIVE:', p.relative_to(root))
        for path, reason in ignored:
            print(f'IGNORED: {path} ({reason})')
        return 0
    plan = None
    provenance = {'schema': 1, 'generator': f'FrameIndex {__version__}'} if session else None
    if getattr(args, 'incremental', False):
        assert session is not None
        earlier = ([Path(args.prior).expanduser().resolve()] if args.prior else [p for _, p in versions(out)])
        plan = make_plan(root, layout, groups, ignored, notes, settings_of(args), session, earlier)
        plan.describe()
        if args.plan_only:
            return 0
        if plan.unchanged:
            assert plan.prior is not None
            print(f'Unchanged: {plan.prior.archive} is current; nothing written.')
            return 0
        out = destination(out)
        print(f'Writing: {out}')
    if out.exists() and (not out.is_dir() or any(out.iterdir())) and not is_unpublished(out, MARKER):
        raise ValueError(f'Output already exists and is not empty: {out}; choose --output')
    code = write_archive(Job(root, out, layout, groups, ignored, notes, args.full_raw, provenance, plan, session))
    if session:
        report_session(session)
    return code


def save_sheet(sheet, path: Path, layout: Layout) -> str:
    """Encode one sheet, prove that it decodes, and return the digest of the bytes written."""
    with path.open('xb') as f:
        writer = HashingWriter(f)
        sheet.save(writer, format='JPEG', quality=layout.quality, subsampling=0, optimize=True, icc_profile=ICC)
        f.flush()
        os.fsync(f.fileno())
    with Image.open(path) as check:
        if check.size != (layout.width, layout.height):
            raise ValueError(f'Invalid dimensions: {path}')
        check.load()
    return writer.hexdigest()


def write_archive(job: Job) -> int:
    """Render the job. Returns 1, leaving INCOMPLETE in place, if any photograph could not be decoded."""
    with Staging(job.out, MARKER, 'Contact sheet archive; not a source directory.\n',
                 'Run not yet verified. Do not delete source files.\n') as stage:
        return _render(job, stage)


HEADER = ['sheet', 'position', 'source', 'source_type', 'decoded_width', 'decoded_height',
          'thumbnail_width', 'thumbnail_height', 'status', 'candidates_json', 'warnings_json']


def _reuse(planned: PagePlan, prior: Prior, dest: Path) -> str | None:
    """Copy a verified earlier page. None means it must be rendered after all."""
    assert planned.prior is not None
    try:
        data = prior.read(planned.prior)
    except ArchiveError as exc:
        planned.prior, planned.reason = None, str(exc)
        return None
    with dest.open('xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return planned.prior['sha256']


def _render(job: Job, stage: Staging) -> int:
    root, out, layout, groups, ignored, notes = job.root, stage.path, job.layout, job.groups, job.ignored, job.notes
    total = len(groups)
    pages = math.ceil(total / layout.per_page)
    source_files = sum(map(len, groups))
    source_bytes = sum(p.stat().st_size for group in groups for p in group)
    stats, session = job.stats, job.session
    record: list[dict] = []
    with (out / 'ignored.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f); w.writerow(['path', 'reason']); w.writerows(ignored)
    (out / 'matching-warnings.txt').write_text('\n'.join(notes) + ('\n' if notes else ''), encoding='utf-8')
    checksums = []
    with (out / 'manifest.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for page in range(1, pages + 1):
            dest = out / f'ContactSheet-{page:03d}.jpg'
            planned = job.plan.pages[page - 1] if job.plan else None
            if planned and planned.prior and job.plan and job.plan.prior and (
                    digest := _reuse(planned, job.plan.prior, dest)):
                rows = planned.prior['rows']
                for row in rows:
                    stats[row[3]] += 1
                    stats['warnings'] += row[-1] != '[]'
                writer.writerows(rows)
                checksums.append((digest, dest.name))
                record.append({**planned.prior, 'file': dest.name})
                stats['pages_reused'] += 1
                print(f'[page {page}/{pages}] REUSED: {len(rows)} photographs', flush=True)
                continue
            rows = []
            sheet, draw = make_sheet(root, layout, page, pages, total)
            start = (page - 1) * layout.per_page
            items: list[dict] = []
            for slot, group in enumerate(groups[start:start + layout.per_page]):
                if session is None:
                    img, path, size, warnings = select_photo(group, layout, job.full_raw)
                else:
                    img, path, size, warnings = select_photo(group, layout, job.full_raw, session)
                    items.append({'source': str(path.relative_to(root)), **session.origin})
                kind = ('FAILED' if img is None else 'JPEG' if path.suffix.lower() in JPEG else
                        'PSD' if path.suffix.lower() in PSD else
                        'RAW embedded preview' if session and session.origin['decoder'] == EMBEDDED else
                        'RAW developed' if path.suffix.lower() in RAW else 'Other')
                stats[kind] += 1
                if warnings:
                    stats['warnings'] += 1
                place(sheet, draw, layout, img, path, slot)
                rows.append([page, slot + 1, str(path.relative_to(root)), kind,
                             *(size or ('', '')), *(img.size if img else ('', '')),
                             'FAILED' if img is None else 'OK',
                             json.dumps([str(p.relative_to(root)) for p in group], ensure_ascii=False),
                             json.dumps(warnings, ensure_ascii=False)])
                writer.writerow(rows[-1])
                print(f'[{start+slot+1}/{total}] {kind}: {path.relative_to(root)}', flush=True)
                for warning in warnings:
                    print(f'  WARNING: {warning}', flush=True)
                if img is not None:
                    img.close()
            digest = save_sheet(sheet, dest, layout)
            checksums.append((digest, dest.name))
            sheet.close()
            stats['pages_rendered'] += 1
            entry: dict = {'file': dest.name, 'photographs': items}
            if planned and session:
                if planned.fingerprint and not all(session.unchanged(p) for g in groups[start:start + layout.per_page]
                                                   for p in g):
                    raise SourceChangedError('A source file changed during the run; nothing was published')
                entry.update(sha256=digest, fingerprint=planned.fingerprint, components=planned.components, rows=rows)
            record.append(entry)
            f.flush()
    output_bytes = sum((out / name).stat().st_size for _, name in checksums)
    summary = dict(project=root.name, source=str(root), source_files=source_files, unique_groups=total,
                   alternatives=source_files-total, jpeg_used=stats['JPEG'], raw_developed=stats['RAW developed'],
                   psd_used=stats['PSD'], other_used=stats['Other'], failed=stats['FAILED'],
                   groups_with_warnings=stats['warnings'],
                   matching_warnings=len(notes), ignored_entries=len(ignored), pages=pages,
                   per_page=layout.per_page, columns=layout.cols, rows=layout.rows,
                   sheet_width=layout.width, sheet_height=layout.height, thumbnail_width=layout.thumb_w,
                   thumbnail_height=layout.thumb_h, jpeg_quality=layout.quality, source_bytes=source_bytes,
                   sheet_bytes=output_bytes,
                   sheet_saving_percent=round(100*(1-output_bytes/source_bytes), 2) if source_bytes else None,
                   review_required=True)
    if session is not None and session.raw_preview:
        summary['raw_embedded_previews'] = stats['RAW embedded preview']
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    text = '\n'.join(f'{k}: {v}' for k, v in summary.items()) + '\n'
    (out / 'summary.txt').write_text(text, encoding='utf-8')
    audit = ['manifest.csv', 'ignored.csv', 'matching-warnings.txt', 'summary.json', 'summary.txt']
    if job.provenance is not None:
        if session is not None:
            job.provenance['pages'] = record
        if job.plan is not None:
            job.provenance['audit'] = job.plan.audit
            job.provenance['run'] = {'earlier': job.plan.prior.archive.name if job.plan.prior else None,
                                     'pages_reused': stats['pages_reused'], 'pages_rendered': stats['pages_rendered'],
                                     'reasons': {str(n): p.reason for n, p in enumerate(job.plan.pages, 1)
                                                 if not p.prior}}
        (out / PROVENANCE).write_text(json.dumps(job.provenance, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
        audit.append(PROVENANCE)
    for name in audit:
        checksums.append((sha256(out / name), name))
    (out / 'SHA256SUMS').write_text(''.join(f'{digest}  {name}\n' for digest, name in checksums), encoding='utf-8')
    stage.publish([name for _, name in checksums] + ['SHA256SUMS'], complete=not stats['FAILED'])
    print('\n' + text)
    if job.plan:
        print(f"Pages: {stats['pages_reused']} reused, {stats['pages_rendered']} rendered")
    if stats['FAILED']:
        print('Decode failures: archive incomplete. Review manifest; keep all originals.', file=sys.stderr)
        return 1
    print('Sheets decoded and checksummed. Manual review and backup still required.')
    return 0
