"""Natural, case-insensitive ordering."""
from __future__ import annotations

import re


def natural(value):
    # re.split with one group alternates text and digits, so odd positions are numbers.
    return tuple((0, int(p)) if i % 2 else (1, p.casefold())
                 for i, p in enumerate(re.split(r'(\d+)', str(value))))


def total(name: str):
    """Natural order with a deterministic tie-break for names differing only by case."""
    return natural(name), name
