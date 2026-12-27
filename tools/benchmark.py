"""Benchmark FrameIndex on generated files. Each case runs in its own process.

    uv run python tools/benchmark.py /empty/work/folder [--reference "python original.py"]

All inputs are synthetic. Results describe this machine and these files, not cameras or photographs in general.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from synthetic import dng_bytes, jpeg_bytes, quadrants  # noqa: E402

LAYOUT = ['-n', '4', '-w', '1600']


def build(root: Path, jpegs: int, raws: int, size=(3000, 2000)) -> None:
    root.mkdir(parents=True)
    base = Image.effect_mandelbrot(size, (-2, -1.2, 1, 1.2), 60).convert('RGB')
    for i in range(jpegs):
        base.paste((i % 256, i * 7 % 256, 90), (0, 0, 400, 400))
        base.save(root / f'J{i:04d}.jpg', quality=90)
    preview = jpeg_bytes(quadrants(size)), *size
    for i in range(raws):
        (root / f'R{i:04d}.dng').write_bytes(dng_bytes(*size, preview=preview, color=(9000 + i, 16000, 6000)))


def measure(command: list[str]) -> dict:
    with tempfile.TemporaryFile('w+') as log:
        start = time.perf_counter()
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        _, status, usage = os.wait4(process.pid, 0)
        elapsed = time.perf_counter() - start
        process.returncode = os.waitstatus_to_exitcode(status)
        log.seek(0)
        text = log.read()
    if process.returncode:
        sys.exit(f'{command} failed:\n{text[-2000:]}')
    found = {name: sum(map(int, re.findall(rf'(\d+) {name}', text)))
             for name in ('full decodes', 'embedded previews', 'cache hits')}
    rss = usage.ru_maxrss / (1 if sys.platform == 'darwin' else 1 / 1024) / 1e6
    return {'seconds': round(elapsed, 2), 'peak_rss_mb': round(rss), **found, 'text': text}


def pixels(folder: Path) -> dict[str, str]:
    result = {}
    for path in sorted(folder.glob('ContactSheet-*.jpg')):
        with Image.open(path) as img:
            result[path.name] = hashlib.sha256(img.tobytes()).hexdigest()
    return result


def tree(root: Path) -> dict[str, str]:
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob('*')) if p.is_file()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('work', type=Path)
    parser.add_argument('--reference', help='Command of an earlier version to compare with')
    parser.add_argument('--jpegs', type=int, default=80)
    parser.add_argument('--raws', type=int, default=20)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if any(work.iterdir()):
        sys.exit('The work folder must be empty')
    tool, root, rows = [sys.executable, '-m', 'frameindex'], work / 'project', []
    build(root, args.jpegs, args.raws)
    originals = tree(root)
    cache = ['--cache-dir', str(work / 'cache')]

    def case(name: str, out: str, *extra: str, command=tool, result: str | None = None, like: str | None = None):
        r = measure([*command, str(root), *LAYOUT, '-o', str(work / out), *extra])
        folder, text = work / (result or out), r.pop('text')
        total = len(pixels(folder))
        counts = re.search(r'Pages: (\d+) reused, (\d+) rendered', text)
        reused, new = map(int, counts.groups()) if counts else (total, 0) if 'nothing written' in text else (0, total)
        if not r['full decodes'] and not r['cache hits'] and new and 'Decoding' not in text:
            r['full decodes'] = args.jpegs + args.raws  # these modes decode every photograph and keep no counters
        same = '-' if like is None else str(pixels(folder) == pixels(work / like))
        rows.append([name, r['seconds'], r['peak_rss_mb'], r['full decodes'], r['embedded previews'], r['cache hits'],
                     new, reused, same])

    if args.reference:
        case('reference version', 'reference', command=shlex.split(args.reference))
    case('default', 'default', like='reference' if args.reference else None)
    case('embedded previews', 'embedded', '--raw-preview')
    case('cold cache', 'cold', *cache, like='default')
    case('warm cache', 'warm', *cache, like='default')
    case('first incremental', 'series', '--incremental', like='default')
    case('unchanged incremental', 'series', '--incremental', like='default')
    if tree(root) != originals:
        sys.exit('Sources changed')
    Image.new('RGB', (3000, 2000), 'white').save(root / 'J0005.jpg')
    case('one edit, incremental', 'series', '--incremental', result='series-2')
    case('one edit, full build', 'edited', like='series-2')
    print(f'{platform.platform()}, {platform.machine()}, {os.cpu_count()} CPUs, Python {platform.python_version()}')
    size = sum(p.stat().st_size for p in root.iterdir()) / 1e6
    print(f'{args.jpegs} JPEG and {args.raws} synthetic DNG files, 3000x2000, {size:.0f} MB, 4 per page\n')
    print('| Case | Seconds | Peak RSS MB | Full decodes | Embedded previews | Cache hits | Pages rendered | '
          'Pages reused | Same pixels as counterpart |\n|---' + '|---:' * 7 + '|---|')
    for row in rows:
        print('| ' + ' | '.join(map(str, row)) + ' |')

    print('\nMemory growth\n\n| Version | Pages | Seconds | Peak RSS MB |\n|---|---:|---:|---:|')
    for pages in (10, 100):
        build(work / f'pages-{pages}', pages * 4, 0)
        for name, command in (('reference', shlex.split(args.reference or '')), ('current', tool)):
            if command:
                out = work / f'pages-{pages}-{name}'
                r = measure([*command, str(work / f'pages-{pages}'), *LAYOUT, '-o', str(out)])
                print(f"| {name} | {pages} | {r['seconds']} | {r['peak_rss_mb']} |")

    shoots = work / 'shoots'
    for shoot in 'abc':
        build(shoots / shoot, 6, 3)
    options = [*LAYOUT, '--raw-preview']
    batch = [*tool, 'batch', str(shoots), '-o', str(work / 'batch'), *options, '--incremental',
             '--cache-dir', str(work / 'batch-cache')]
    measure(batch)
    Image.new('RGB', (3000, 2000), 'white').save(shoots / 'b' / 'J0005.jpg')
    measure(batch)
    measure([*tool, 'batch', str(shoots), '-o', str(work / 'batch-clean'), *options])
    status = json.loads((work / 'batch' / 'ContactSheets-Batch' / 'run-002' / 'status.json').read_text())
    print('\nBatch after changing one shoot, embedded previews, warm cache, incremental:')
    for group in status['groups']:
        same = pixels(work / 'batch' / group['output']) == pixels(work / 'batch-clean' / group['group'] /
                                                                 'ContactSheets')
        print(f"- {group['group']}: {group['status']}, {group['pages_rendered']} rendered, "
              f"{group['pages_reused']} reused, equal to a full uncached render: {same}")


if __name__ == '__main__':
    main()
