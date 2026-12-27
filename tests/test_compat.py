"""``import contactsheet`` and both commands stay one implementation."""
import subprocess
import sys
from pathlib import Path

import pytest

import contactsheet as cs
from frameindex import cli, select
from synthetic import photo


def test_original_names_remain():
    for name in ('Layout', 'discover', 'select_photo', 'load_photo', 'load_psd', 'MARKER', 'main', 'run', 'parser',
                 'natural', 'priority', 'flatten_rgb', 'font', 'fit', 'make_sheet', 'place', 'sha256', 'SRGB', 'ICC',
                 'JPEG', 'RAW', 'PSD', 'OTHER', 'SUPPORTED'):
        assert hasattr(cs, name), name
        assert name in dir(cs)
    with pytest.raises(AttributeError):
        _ = cs.does_not_exist


def test_replacements_reach_and_leave_the_implementation(monkeypatch):
    original = select.load_photo
    with monkeypatch.context() as m:
        m.setattr(cs, 'load_photo', 'fake')
        assert select.load_photo == 'fake' and cs.load_photo == 'fake'
    assert select.load_photo is original and cs.load_photo is original
    cs.custom = 1
    assert cs.custom == 1
    del cs.custom
    assert not hasattr(cs, 'custom')


def test_natural_handles_non_decimal_digits():
    assert sorted(['a²3', 'a10', 'a2'], key=cs.natural) == ['a2', 'a10', 'a²3']


@pytest.mark.parametrize('command', [['-m', 'frameindex'], ['-m', 'contactsheet'],
                                     [str(Path(__file__).parents[1] / 'contactsheet.py')]])
def test_module_and_script_invocation(tmp_path, command):
    if command[0].endswith('.py') and not Path(command[0]).exists():
        pytest.skip('the script shim exists only in a checkout')
    photo(tmp_path / 'my shoot' / 'a.jpg')
    r = subprocess.run([sys.executable, *command, 'my shoot', '--dry-run'], cwd=tmp_path,
                       capture_output=True, text=True)
    assert r.returncode == 0 and 'SELECT: a.jpg' in r.stdout
    r = subprocess.run([sys.executable, *command, '--version'], cwd=tmp_path, capture_output=True, text=True)
    assert r.stdout == f'FrameIndex {cli.__version__}\n'
