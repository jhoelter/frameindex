import csv
import hashlib
import json
import sys
from types import SimpleNamespace

from PIL import Image

import contactsheet as cs


def photo(path, color='red'):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (180, 120), color).save(path)
    return path


def test_layout_presets():
    assert (cs.Layout().cols, cs.Layout().rows, cs.Layout().thumb_w) == (8, 6, 320)
    assert (cs.Layout(24).cols, cs.Layout(24).rows) == (6, 4)
    assert (cs.Layout(12, 4000).cols, cs.Layout(12, 4000).thumb_w) == (4, 982)
    assert (cs.Layout(4, 4000).cols, cs.Layout(4, 4000).rows) == (2, 2)


def test_same_folder_jpeg_preferred(tmp_path):
    photo(tmp_path / 'IMG_01.JPG')
    (tmp_path / 'img_01.CR2').write_bytes(b'RAW')
    groups, _, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert len(groups) == 1
    assert groups[0][0].suffix == '.JPG'
    img, path, _, _ = cs.select_photo(groups[0], cs.Layout())
    assert path.suffix == '.JPG'
    assert img.size == (180, 120)  # no upscaling


def test_cross_folder_matching_and_ambiguity(tmp_path):
    photo(tmp_path / 'JPEG' / 'IMG_01.jpg')
    (tmp_path / 'RAW').mkdir()
    (tmp_path / 'RAW' / 'IMG_01.CR2').write_bytes(b'RAW')
    out = tmp_path / 'ContactSheets'
    groups, _, notes = cs.discover(tmp_path, out)
    assert len(groups) == 1 and len(notes) == 1
    assert len(cs.discover(tmp_path, out, cross_folder=False)[0]) == 2
    photo(tmp_path / 'Camera2' / 'IMG_01.jpg')
    assert len(cs.discover(tmp_path, out)[0]) == 3


def test_ignores_previous_archives_and_unsupported(tmp_path):
    photo(tmp_path / 'img.jpg')
    photo(tmp_path / 'ContactSheets-12' / 'ContactSheet-001.jpg')
    photo(tmp_path / 'old-output' / 'ContactSheet-001.jpg')
    (tmp_path / 'old-output' / cs.MARKER).touch()
    (tmp_path / 'movie.mov').touch()
    groups, ignored, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert len(groups) == 1
    assert {x[0] for x in ignored} == {'ContactSheets-12', 'old-output', 'movie.mov'}


def test_raw_fallback_after_broken_jpeg(tmp_path, monkeypatch):
    jpg = tmp_path / 'img.jpg'; jpg.write_bytes(b'broken')
    raw = tmp_path / 'img.CR2'; raw.write_bytes(b'RAW')
    original = cs.load_photo
    def load(path, layout, full_raw=False):
        if path == raw:
            return Image.new('RGB', (640, 480)), []
        return original(path, layout, full_raw)
    monkeypatch.setattr(cs, 'load_photo', load)
    img, selected, size, notes = cs.select_photo([jpg, raw], cs.Layout())
    assert selected == raw and size == (640, 480) and notes
    assert img.size == (320, 240)


def test_raw_postprocess_configuration(tmp_path, monkeypatch):
    import pytest
    np = pytest.importorskip('numpy')
    called = {}
    class FakeRaw:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def postprocess(self, **kwargs):
            called.update(kwargs)
            return np.zeros((100, 150, 3), dtype=np.uint8)
    fake = SimpleNamespace(imread=lambda path: FakeRaw(), ColorSpace=SimpleNamespace(sRGB=1))
    monkeypatch.setitem(sys.modules, 'rawpy', fake)
    img, _ = cs.load_photo(tmp_path / 'test.CR2', cs.Layout())
    assert img.size == (150, 100)
    assert called['use_camera_wb'] and called['half_size'] and called['output_bps'] == 8
    cs.load_photo(tmp_path / 'test.CR2', cs.Layout(), full_raw=True)
    assert not called['half_size']


def test_end_to_end_no_overwrite_and_checksums(tmp_path):
    paths = [photo(tmp_path / f'IMG_{i}.jpg') for i in (1, 2, 10, 11, 12)]
    before = {p: p.read_bytes() for p in paths}
    args = [str(tmp_path), '-n', '4', '-w', '800']
    assert cs.main(args + ['--dry-run']) == 0
    out = tmp_path / 'ContactSheets'
    assert not out.exists()
    assert cs.main(args) == 0
    assert not (out / 'INCOMPLETE').exists()
    summary = json.loads((out / 'summary.json').read_text())
    assert summary['pages'] == 2 and summary['jpeg_used'] == 5 and summary['failed'] == 0
    with (out / 'manifest.csv').open() as f:
        rows = list(csv.DictReader(f))
    assert [row['source'] for row in rows] == [p.name for p in paths]
    for line in (out / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ', 1)
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest
    assert cs.main(args) == 1
    assert all(p.read_bytes() == before[p] for p in paths)


def test_failed_decode_leaves_incomplete(tmp_path):
    (tmp_path / 'broken.jpg').write_bytes(b'bad')
    assert cs.main([str(tmp_path), '-n', '4', '-w', '800']) == 1
    out = tmp_path / 'ContactSheets'
    assert (out / 'INCOMPLETE').exists()
    assert json.loads((out / 'summary.json').read_text())['failed'] == 1


def test_output_cannot_be_source(tmp_path):
    photo(tmp_path / 'img.jpg')
    assert cs.main([str(tmp_path), '-o', '.']) == 1


def test_psd_priority_and_pairing(tmp_path):
    jpg = photo(tmp_path / 'shot.JPG')
    psd = tmp_path / 'shot.PSD'; psd.touch()
    raw = tmp_path / 'shot.CR2'; raw.touch()
    groups, ignored, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert groups == [[jpg, psd, raw]] and not ignored
    jpg.unlink()
    groups, _, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert groups == [[psd, raw]]
    (tmp_path / 'RAW').mkdir()
    raw.rename(tmp_path / 'RAW' / raw.name)
    groups, _, notes = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert len(groups) == 1 and groups[0][0] == psd and notes


def test_psd_saved_composite(tmp_path, monkeypatch):
    calls = []
    class FakePSD:
        def has_preview(self): return True
        def topil(self, **kwargs):
            calls.append(kwargs)
            return Image.new('RGBA', (180, 120), (255, 0, 0, 0))
        def composite(self, **kwargs):
            raise AssertionError('Must not re-render saved composite')
    monkeypatch.setitem(sys.modules, 'psd_tools', SimpleNamespace(
        PSDImage=SimpleNamespace(open=lambda path: FakePSD())))
    img, notes = cs.load_photo(tmp_path / 'image.PSD', cs.Layout())
    assert img.mode == 'RGB' and img.getpixel((0, 0)) == (21, 21, 21)
    assert calls == [{'apply_icc': True}] and not notes


def test_psd_render_fallback_and_reporting(tmp_path, monkeypatch):
    class FakePSD:
        def has_preview(self): return False
        def composite(self, **kwargs):
            assert kwargs == {'ignore_preview': True, 'apply_icc': True}
            return Image.new('RGB', (180, 120), 'red')
    monkeypatch.setitem(sys.modules, 'psd_tools', SimpleNamespace(
        PSDImage=SimpleNamespace(open=lambda path: FakePSD())))
    path = tmp_path / 'image.psb'; path.write_bytes(b'fake')
    assert cs.main([str(tmp_path), '-n', '4', '-w', '800']) == 0
    out = tmp_path / 'ContactSheets'
    summary = json.loads((out / 'summary.json').read_text())
    assert summary['psd_used'] == 1 and summary['groups_with_warnings'] == 1
    with (out / 'manifest.csv').open() as f:
        row = next(csv.DictReader(f))
    assert row['source_type'] == 'PSD' and 'layer rendering fallback' in row['warnings_json']
    assert path.read_bytes() == b'fake'


def test_psd_broken_preview_falls_back(tmp_path, monkeypatch):
    class FakePSD:
        def has_preview(self): return True
        def topil(self, **kwargs): raise OSError('bad preview')
        def composite(self, **kwargs): return Image.new('RGB', (40, 30), 'blue')
    monkeypatch.setitem(sys.modules, 'psd_tools', SimpleNamespace(
        PSDImage=SimpleNamespace(open=lambda path: FakePSD())))
    img, notes = cs.load_psd(tmp_path / 'file.psd')
    assert img.getpixel((0, 0)) == (0, 0, 255) and len(notes) == 2


def test_real_psd_flattened(tmp_path):
    import struct

    import pytest
    pytest.importorskip('psd_tools')
    # Minimal flattened RGB PSD, no layers, raw planar pixel data.
    w, h = 8, 6
    data = struct.pack('>4sH6xHIIHH', b'8BPS', 1, 3, h, w, 8, 3)
    data += struct.pack('>IIIH', 0, 0, 0, 0)
    data += bytes([255]) * (w*h) + bytes(w*h*2)
    path = tmp_path / 'real.psd'; path.write_bytes(data)
    img, notes = cs.load_psd(path)
    assert img.size == (w, h) and img.getpixel((0, 0)) == (255, 0, 0)
