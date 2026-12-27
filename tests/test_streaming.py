"""Pages are produced one at a time in private staging and published together."""
import errno
import gc
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import weakref

import pytest

import contactsheet as cs
from frameindex import archive
from frameindex.cli import main
from frameindex.core import staging
from synthetic import photo

SMALL = ['-n', '4', '-w', '800']


def project(root, count=10):
    for i in range(count):
        photo(root / f'{i}.jpg', (i * 20, 40, 90))
    return root


def digests(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()}


def test_pages_stream_and_buffers_are_released(tmp_path, monkeypatch):
    project(tmp_path)
    out, live, events, peak = tmp_path / 'ContactSheets', [], [], []
    original, save = cs.load_photo, archive.save_sheet

    def load(path, *args, **kwargs):
        gc.collect()
        peak.append(sum(ref() is not None for ref in live))
        staged = sorted(p.name for p in (out / '.staging').glob('*.jpg'))
        events.append((path.name, staged, sorted(p.name for p in out.glob('*.jpg'))))
        img, notes = original(path, *args, **kwargs)
        live.append(weakref.ref(img))
        return img, notes

    def save_page(sheet, *args):
        live.append(weakref.ref(sheet))
        return save(sheet, *args)
    monkeypatch.setattr(cs, 'load_photo', load)
    monkeypatch.setattr(archive, 'save_sheet', save_page)
    assert main([str(tmp_path), *SMALL]) == 0
    assert events[4][1] == ['ContactSheet-001.jpg'] and len(events[9][1]) == 2  # written before later decodes
    assert all(not published for _, _, published in events)  # nothing visible until the end
    assert max(peak) <= 2, peak
    assert not (out / '.staging').exists() and len(list(out.glob('*.jpg'))) == 3


def test_recorded_digest_is_of_the_bytes_on_disk(tmp_path):
    sheet, _ = cs.make_sheet(tmp_path, cs.Layout(4, 800), 1, 1, 1)
    path = tmp_path / 'x.jpg'
    assert archive.save_sheet(sheet, path, cs.Layout(4, 800)) == hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        archive.save_sheet(sheet, path, cs.Layout(4, 800))


@pytest.mark.parametrize('failure', [OSError(errno.ENOSPC, 'No space left on device'), KeyboardInterrupt()])
def test_failure_on_a_later_page_publishes_nothing_and_can_be_retried(tmp_path, monkeypatch, failure):
    root = project(tmp_path / 'p')
    assert main([str(root), *SMALL, '-o', 'earlier']) == 0
    earlier = digests(root / 'earlier')
    out, save, calls = root / 'ContactSheets', archive.save_sheet, []

    def broken(*args):
        calls.append(1)
        if len(calls) == 3:
            raise failure
        return save(*args)
    with monkeypatch.context() as m:
        m.setattr(archive, 'save_sheet', broken)
        assert main([str(root), *SMALL]) in (1, 130)
    assert {p.name for p in out.iterdir()} == {cs.MARKER, 'INCOMPLETE'}
    assert main([str(root), *SMALL]) == 0
    assert not (out / 'INCOMPLETE').exists()
    assert digests(root / 'earlier') == earlier
    names = [f'ContactSheet-{i:03d}.jpg' for i in (1, 2, 3)]
    assert [digests(out)[n] for n in names] == [earlier[n] for n in names]


def test_decode_failure_on_a_later_page_is_published_as_incomplete(tmp_path):
    project(tmp_path, 9); (tmp_path / '9.jpg').write_bytes(b'broken')
    assert main([str(tmp_path), *SMALL]) == 1
    out = tmp_path / 'ContactSheets'
    assert (out / 'INCOMPLETE').exists() and len(list(out.glob('*.jpg'))) == 3
    assert json.loads((out / 'summary.json').read_text())['failed'] == 1
    before = digests(out)
    photo(tmp_path / '9.jpg')
    assert main([str(tmp_path), *SMALL]) == 1  # published output is never replaced, even if incomplete
    assert digests(out) == before
    assert main([str(tmp_path), *SMALL, '-o', 'ContactSheets-2']) == 0


def test_killed_process_is_recoverable(tmp_path):
    project(tmp_path)
    code = ('import sys, time, contactsheet as cs; load = cs.load_photo\n'
            'def slow(p, *a, **k):\n    if p.name == "9.jpg": print("READY", flush=True); time.sleep(60)\n'
            '    return load(p, *a, **k)\ncs.load_photo = slow; cs.main(sys.argv[1:])')
    process = subprocess.Popen([sys.executable, '-c', code, str(tmp_path), *SMALL], stdout=subprocess.PIPE, text=True)
    assert process.stdout is not None
    while 'READY' not in process.stdout.readline():
        time.sleep(0)
    out = tmp_path / 'ContactSheets'
    if staging.fcntl is not None:  # a live run cannot be mistaken for an abandoned one
        assert main([str(tmp_path), *SMALL]) == 1
    os.kill(process.pid, signal.SIGKILL); process.wait(); process.stdout.close()
    assert (out / 'INCOMPLETE').exists() and len(list((out / '.staging').glob('*.jpg'))) == 2
    assert not list(out.glob('*.jpg'))
    assert main([str(tmp_path), *SMALL]) == 0
    assert not (out / '.staging').exists() and len(list(out.glob('*.jpg'))) == 3


def test_unknown_content_is_never_treated_as_abandoned(tmp_path):
    project(tmp_path, 1)
    out = tmp_path / 'ContactSheets'; out.mkdir()
    for name in (cs.MARKER, 'INCOMPLETE', 'ContactSheet-001.jpg'):
        (out / name).write_bytes(b'legacy interrupted run')
    before = digests(out)
    assert main([str(tmp_path), *SMALL]) == 1 and digests(out) == before


def test_file_descriptors_do_not_accumulate(tmp_path, monkeypatch):
    if not os.path.isdir('/dev/fd'):
        pytest.skip('no /dev/fd')
    project(tmp_path, 24)
    counts, save = [], archive.save_sheet
    monkeypatch.setattr(archive, 'save_sheet', lambda *a: counts.append(len(os.listdir('/dev/fd'))) or save(*a))
    assert main([str(tmp_path), *SMALL]) == 0
    assert len(counts) == 6 and max(counts) == min(counts)
