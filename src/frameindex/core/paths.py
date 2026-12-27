"""Path relationships decided by file identity."""
from __future__ import annotations

from pathlib import Path


def is_inside(child: Path, parent: Path) -> bool:
    """True if ``child`` is ``parent`` or below it, seeing through links, case aliases and firmlinks."""
    return parent.exists() and any(p.exists() and p.samefile(parent) for p in (child, *child.parents))


def overlaps(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents or is_inside(a, b) or is_inside(b, a)
