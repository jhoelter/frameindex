#!/usr/bin/env bash
# Test the built wheel in a new environment, away from the checkout.
# Usage: tools/test_wheel.sh [EXTRAS]   for example: tools/test_wheel.sh '[all]'
set -euo pipefail
extras="${1:-}"
root="$(cd "$(dirname "$0")/.." && pwd)"
wheels=("$root"/dist/frameindex-*.whl)
[ "${#wheels[@]}" -eq 1 ] && [ -f "${wheels[0]}" ] || { echo "Expected exactly one wheel in dist" >&2; exit 1; }
work="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/away from checkout.XXXXXX")"
cp -R "$root/tests" "$root/examples" "$work"
cd "$work"
uv venv --python "${WHEEL_PYTHON:-3.15}"
uv pip install "${wheels[0]}$extras" pytest
. .venv/bin/activate
python -m pytest -q tests
python examples/make_demo.py demo
frameindex demo/project -n 12 -w 1600
contactsheet demo/project --dry-run
