"""Side-by-side sheets of every same-named candidate, for a person to compare."""
from __future__ import annotations

import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw

from frameindex import api
from frameindex.batch import check_roots, survey
from frameindex.core.decode import ICC
from frameindex.core.ordering import total
from frameindex.grouping import MARKER
from frameindex.render import fit, font

FIELDS = ['sheet', 'set', 'id', 'path', 'role', 'width', 'height', 'date', 'owner', 'source', 'size', 'sha256',
          'evidence', 'preview']
TILE, TEXT, PAD, ROWS = 320, 18, 10, 4


def _annotations(path: str | None) -> dict[str, dict[str, str]]:
    """Optional CSV with a ``path`` column and any of role, date, owner, source, evidence."""
    if not path:
        return {}
    with Path(path).expanduser().open(newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        if 'path' not in (reader.fieldnames or []):
            raise ValueError('Annotations need a "path" column')
        return {row['path']: row for row in reader}


def run_review(args) -> int:
    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f'Not a directory: {root}')
    out = Path(args.output).expanduser().resolve()
    check_roots(root, out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f'Output already exists and is not empty: {out}; choose --output')
    notes = _annotations(args.annotations)
    found = survey(root, 'tree', excludes=args.exclude)
    sets = defaultdict(list)
    for entry in (e for g in found.groups for e in g.entries):
        sets[entry.path.stem.casefold()].append(entry)
    chosen = [sets[k] for k in sorted(sets, key=total) if args.all or len(sets[k]) > 1]
    if not chosen:
        raise ValueError('No photographs with several candidates found; use --all to include single files')
    out.mkdir(parents=True, exist_ok=True)
    (out / MARKER).write_text('Review sheets; not a source directory.\n', encoding='utf-8')
    (out / 'INCOMPLETE').write_text('Review not finished.\n', encoding='utf-8')
    # A set wider than the sheet continues on the next row, so no candidate is ever left out.
    rows = [(number, group[i:i + args.columns]) for number, group in enumerate(chosen, 1)
            for i in range(0, len(group), args.columns)]
    failed = 0
    with (out / 'review.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, FIELDS)
        writer.writeheader()
        for page in range(math.ceil(len(rows) / ROWS)):
            batch = rows[page * ROWS:(page + 1) * ROWS]
            records = _draw(out / f'Review-{page + 1:03d}.jpg', batch, args.columns, notes, page + 1)
            failed += sum(r['preview'].startswith('FAILED') for r in records)
            writer.writerows(records)
    for path, reason in found.errors:
        print(f'ERROR: {path} ({reason})')
    print(f'{len(chosen)} sets, {sum(map(len, chosen))} candidates, {failed} preview failures: {out}')
    if failed or found.errors:
        return 1
    (out / 'INCOMPLETE').unlink()
    return 0


def _draw(target: Path, rows, columns: int, notes, page: int) -> list[dict]:
    height = TILE * 3 // 4 + 7 * TEXT + PAD
    sheet = Image.new('RGB', (columns * (TILE + PAD) + PAD, PAD + len(rows) * (height + PAD)), '#151515')
    draw, face, records = ImageDraw.Draw(sheet), font(13), []
    for r, (number, entries) in enumerate(rows):
        for c, entry in enumerate(entries):
            record = _describe(entry, notes.get(entry.relative_path, {}), number, page)
            x, y = PAD + c * (TILE + PAD), PAD + r * (height + PAD)
            box = (TILE, TILE * 3 // 4)
            try:
                with api.decode_preview(entry.path, max_edge=TILE) as preview:
                    preview.image.thumbnail(box, Image.Resampling.LANCZOS)
                    sheet.paste(preview.image, (x + (box[0] - preview.image.width) // 2,
                                                y + (box[1] - preview.image.height) // 2))
                    record['preview'] = '; '.join((preview.decoder, *preview.warnings))
            except (api.FrameIndexError, OSError) as exc:
                record['preview'] = f'FAILED: {exc}'
                draw.rectangle((x, y, x + box[0] - 1, y + box[1] - 1), outline='#ff6666')
                draw.text((x + box[0] // 2, y + box[1] // 2), 'PREVIEW FAILED', font=face, fill='#ff6666', anchor='mm')
            lines = [f"#{number}  ID {record['id']}  {record['role']}", record['path'],
                     f"{record['width']}x{record['height']}  {record['size']} bytes", f"Date: {record['date'] or '-'}",
                     f"Owner: {record['owner'] or '-'}", f"Source: {record['source'] or '-'}",
                     f"Evidence: {record['evidence']}"]
            for i, line in enumerate(lines):
                draw.text((x, y + box[1] + 2 + i * TEXT), fit(draw, line, face, TILE), font=face, fill='#dddddd')
            records.append(record)
    sheet.save(target, 'JPEG', quality=92, subsampling=0, icc_profile=ICC)
    sheet.close()
    return records


def _describe(entry, note: dict, number: int, page: int) -> dict:
    try:
        info, digest = api.probe(entry.path), api.digest_file(entry.path)
        facts = dict(width=info.width or '?', height=info.height or '?', date=info.captured_at or '')
        evidence = f'same name; sha256 {digest[:12]}'
    except OSError as exc:
        digest, facts = '', dict(width='?', height='?', date='')
        evidence = f'same name; unreadable: {exc.strerror or exc}'
    # The ID depends on location and content only, so it survives reruns and unrelated additions.
    stable = hashlib.sha256(f'{entry.relative_path}\0{digest}'.encode('utf-8', 'surrogateescape')).hexdigest()[:10]
    record = dict(sheet=page, set=number, id=stable, path=entry.relative_path, role=str(entry.kind), owner='',
                  source='', size=entry.size, sha256=digest, evidence=evidence, preview='', **facts)
    record.update({k: note[k] for k in ('role', 'date', 'owner', 'source') if note.get(k)})
    if note.get('evidence'):
        record['evidence'] = f"{note['evidence']}; {evidence}"
    return record
