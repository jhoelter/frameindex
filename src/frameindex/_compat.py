"""Backs ``import contactsheet``.

The original project was one module. Callers read its names and tests replace them, expecting the replacement to
be used by the other functions. This module object presents the names together and forwards assignments to every
implementation module that uses the name.
"""
from __future__ import annotations

import types

from frameindex import archive, cli, grouping, layout, render, select
from frameindex.core import decode, digest, formats, ordering

_MODULES = (cli, archive, select, grouping, layout, render, decode, digest, formats, ordering)

_ORIGINALS: dict[tuple[str, str], object] = {}


class _Compat(types.ModuleType):
    def __getattr__(self, name):
        for module in _MODULES:
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(f'module {self.__name__!r} has no attribute {name!r}')

    def __setattr__(self, name, value):
        owners = [] if name.startswith('__') else [m for m in _MODULES if name in vars(m)]
        for module in owners:
            _ORIGINALS.setdefault((module.__name__, name), vars(module)[name])
            setattr(module, name, value)
        if not owners:
            super().__setattr__(name, value)

    def __delattr__(self, name):
        # Deleting a replacement restores the implementation, which is how pytest undoes a patch.
        restored = [(m, key) for m in _MODULES if (key := (m.__name__, name)) in _ORIGINALS]
        for module, key in restored:
            setattr(module, name, _ORIGINALS.pop(key))
        if not restored:
            super().__delattr__(name)

    def __dir__(self):
        return sorted({*super().__dir__(), *(n for m in _MODULES for n in vars(m) if not n.startswith('_'))})


module = _Compat('contactsheet', 'FrameIndex under its original module name.')
