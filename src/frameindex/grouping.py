"""Display selection policy: which files belong to one photograph, and which is preferred.

This is a presentation choice. It is not an inventory; see ``frameindex.api.iter_media``.
"""
from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path

from frameindex.core.formats import JPEG, PSD, RAW, SUPPORTED
from frameindex.core.ordering import natural

MARKER = '.contactsheet-archive'


def priority(path):
    ext = path.suffix.lower()
    return 0 if ext in JPEG else 1 if ext in PSD else 2 if ext in RAW else 3


def discover(root, out, recursive=True, cross_folder=True):
    """Group exact, case-insensitive stems; no fuzzy or content matching."""
    groups = defaultdict(list)
    ignored = []
    scan_errors = []
    for directory, dirs, files in os.walk(root, onerror=lambda e: scan_errors.append(str(e))):
        base = Path(directory)
        retained = []
        for name in sorted(dirs, key=natural):
            p = base / name
            if (name.startswith('.') or p.is_symlink() or p.resolve() == out
                    or name.casefold().startswith('contactsheets') or (p / MARKER).is_file()):
                ignored.append((str(p.relative_to(root)), 'excluded directory'))
            elif recursive:
                retained.append(name)
            else:
                ignored.append((str(p.relative_to(root)), 'recursion disabled'))
        dirs[:] = retained
        for name in sorted(files, key=natural):
            p = base / name
            if name.startswith('.') or p.is_symlink() or not p.is_file():
                ignored.append((str(p.relative_to(root)), 'hidden, symlink or nonregular file'))
            elif p.suffix.lower() not in SUPPORTED:
                ignored.append((str(p.relative_to(root)), 'unsupported extension'))
            else:
                groups[(base, p.stem.casefold())].append(p)
    if scan_errors:
        raise OSError('Incomplete directory scan: ' + '; '.join(scan_errors))
    result, warnings = pair(groups, root, cross_folder)
    return result, ignored, warnings


def pair(groups, root, cross_folder=True):
    """Turn {(folder, casefolded stem): files} into ordered photographs, reporting every uncertain match."""
    by_stem = defaultdict(list)
    for key in groups:
        by_stem[key[1]].append(key)
    warnings = []
    for stem, keys in by_stem.items():
        if len(keys) < 2:
            continue
        if cross_folder and len(keys) == 2:
            a, b = keys
            ea, eb = ({p.suffix.lower() for p in groups[k]} for k in keys)
            # Only pair disjoint format families in two same-stem folders.
            # Keep any three-way or repeated-format matches separate for review.
            def pairable(first, second):
                return ((first <= JPEG and second <= (PSD | RAW))
                        or (first <= PSD and second <= RAW))
            if pairable(ea, eb) or pairable(eb, ea):
                groups[a].extend(groups.pop(b))
                warnings.append(f'Cross-folder filename match (review): {stem}')
                continue
        warnings.append(f'Same stem in multiple folders, kept separate: {stem}')
    result = []
    for paths in groups.values():
        paths.sort(key=lambda p: (priority(p), natural(p.relative_to(root))))
        if len(paths) > 1 and sum(p.suffix.lower() in JPEG for p in paths) > 1:
            warnings.append('Multiple JPEG candidates (review): ' + ', '.join(str(p.relative_to(root)) for p in paths))
        result.append(paths)
    result.sort(key=lambda g: natural(g[0].relative_to(root)))
    return result, warnings
