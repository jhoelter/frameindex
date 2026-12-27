"""Script shim so ``uv run python contactsheet.py`` keeps working from a checkout."""
import sys

from frameindex import _compat

if __name__ == '__main__':
    sys.exit(_compat.module.main())
sys.modules[__name__] = _compat.module
