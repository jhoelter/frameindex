"""Permanent compatibility module: ``import contactsheet`` is FrameIndex under its original name."""
import sys

from frameindex import _compat

if __name__ == '__main__':
    sys.exit(_compat.module.main())
sys.modules[__name__] = _compat.module
