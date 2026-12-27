import csv
import enum
import json
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

import contactsheet as cs
from frameindex.cli import main
from synthetic import corners, dng_bytes, jpeg_bytes, photo, quadrants

np = pytest.importorskip('numpy')
SMALL = ['-n', '4', '-w', '800']
FLIPS = {1: 0, 2: 1, 3: 3, 4: 2, 5: 4, 6: 6, 7: 7, 8: 5}
UPRIGHT = {1: 'red lime blue white', 2: 'lime red white blue', 3: 'white blue lime red', 4: 'blue white red lime',
           5: 'red blue lime white', 6: 'blue red white lime', 7: 'white lime blue red', 8: 'lime white red blue'}


class ThumbFormat(enum.Enum):
    JPEG = 1
    BITMAP = 2


class FakeRaw:
    """rawpy double that counts development."""

    def __init__(self, thumb, flip=0, size=(1200, 800), broken=False):
        self.thumb, self.broken, self.developed, self.opened = thumb, broken, 0, 0
        self.sizes = SimpleNamespace(flip=flip, iwidth=size[0], iheight=size[1], width=size[0], height=size[1])

    def __enter__(self): return self
    def __exit__(self, *exc): pass

    def extract_thumb(self):
        if isinstance(self.thumb, Exception):
            raise self.thumb
        return self.thumb

    def postprocess(self, **kwargs):
        self.developed += 1
        self.settings = kwargs
        if self.broken:
            raise RuntimeError('development failed')
        return np.full((400, 600, 3), 90, dtype=np.uint8)

    def install(self, monkeypatch):
        module = SimpleNamespace(imread=lambda path: self, ThumbFormat=ThumbFormat, ColorSpace=SimpleNamespace(sRGB=1))
        monkeypatch.setitem(sys.modules, 'rawpy', module)
        return self


def jpeg(data):
    return SimpleNamespace(format=ThumbFormat.JPEG, data=data)


def result(root):
    out = root / 'ContactSheets'
    with (out / 'manifest.csv').open() as f:
        rows = list(csv.DictReader(f))
    record = json.loads((out / 'frameindex.json').read_text())
    return rows, [p for page in record['pages'] for p in page['photographs']]


@pytest.mark.parametrize('orientation', range(1, 9))
@pytest.mark.parametrize('tagged', [True, False])
def test_valid_preview_avoids_development(tmp_path, monkeypatch, orientation, tagged):
    exif = Image.Exif()
    if tagged:
        exif[274] = orientation
    raw = FakeRaw(jpeg(jpeg_bytes(quadrants((900, 600)), exif=exif)), FLIPS[orientation]).install(monkeypatch)
    (tmp_path / 'a.CR2').write_bytes(b'raw')
    assert main([str(tmp_path), *SMALL, '--raw-preview']) == 0
    rows, items = result(tmp_path)
    size = ('600', '900') if orientation >= 5 else ('900', '600')
    assert raw.developed == 0 and rows[0]['source_type'] == 'RAW embedded preview'
    assert (rows[0]['decoded_width'], rows[0]['decoded_height']) == size
    assert items[0]['decoder'] == 'raw-embedded-jpeg' and items[0]['preview_width'] == int(size[0])
    lay = cs.Layout(4, 800)
    with Image.open(tmp_path / 'ContactSheets' / 'ContactSheet-001.jpg') as sheet:
        w, h = int(rows[0]['thumbnail_width']), int(rows[0]['thumbnail_height'])
        x, y = lay.pad + (lay.thumb_w - w) // 2, lay.header_h + lay.pad + (lay.thumb_h - h) // 2
        assert corners(sheet.crop((x, y, x + w, y + h))) == UPRIGHT[orientation].split()


def test_preview_stored_upright_is_not_rotated_twice(tmp_path, monkeypatch):
    exif = Image.Exif(); exif[274] = 1
    raw = FakeRaw(jpeg(jpeg_bytes(quadrants((600, 900)), exif=exif)), FLIPS[6]).install(monkeypatch)
    img, path, size, _ = cs.select_photo([tmp_path / 'a.cr2'], cs.Layout(), False, cs.Session(raw_preview=True))
    assert raw.developed == 0 and size == (600, 900) and corners(img) == 'red lime blue white'.split()


GOOD = jpeg_bytes(quadrants((900, 600)))


def _tagged(orientation):
    exif = Image.Exif(); exif[274] = orientation
    return jpeg(jpeg_bytes(quadrants((900, 600)), exif=exif))


@pytest.mark.parametrize('thumb, flip, reason', [
    (RuntimeError('No thumbnail in file'), 0, 'no usable embedded preview'),
    (jpeg(GOOD[:len(GOOD) // 2]), 0, 'invalid embedded JPEG'),
    (jpeg(b'\x89PNG not a jpeg'), 0, 'invalid embedded JPEG'),
    (jpeg(jpeg_bytes(quadrants((150, 100)))), 0, 'preview too small'),
    (jpeg(jpeg_bytes(quadrants((900, 500)))), 0, 'preview crop differs'),
    (SimpleNamespace(format=ThumbFormat.BITMAP, data=np.zeros((600, 900, 3), dtype=np.uint8)), 0,
     'unsupported embedded'),
    (_tagged(1), 3, 'orientation conflict'), (_tagged(8), 6, 'orientation conflict')])
def test_unusable_previews_fall_back_exactly_once(tmp_path, monkeypatch, thumb, flip, reason):
    raw = FakeRaw(thumb, flip).install(monkeypatch)
    (tmp_path / 'a.CR2').write_bytes(b'raw')
    assert main([str(tmp_path), *SMALL, '--raw-preview']) == 0
    rows, items = result(tmp_path)
    assert raw.developed == 1 and rows[0]['source_type'] == 'RAW developed'
    assert items[0]['decoder'] == 'raw-developed' and reason in items[0]['fallback_reason']
    assert raw.settings == dict(use_camera_wb=True, output_color=1, output_bps=8, half_size=True, no_auto_bright=False)


def test_both_paths_exhausted_keeps_the_original_failure(tmp_path, monkeypatch):
    raw = FakeRaw(RuntimeError('none'), broken=True).install(monkeypatch)
    (tmp_path / 'a.CR2').write_bytes(b'raw')
    assert main([str(tmp_path), *SMALL, '--raw-preview']) == 1
    rows, _ = result(tmp_path)
    assert raw.developed == 1 and rows[0]['status'] == 'FAILED'
    assert json.loads(rows[0]['warnings_json']) == ['a.CR2: RuntimeError: development failed']
    assert (tmp_path / 'ContactSheets' / 'INCOMPLETE').exists()


def test_selection_policy_is_unchanged(tmp_path, monkeypatch):
    raw = FakeRaw(jpeg(GOOD)).install(monkeypatch)
    photo(tmp_path / 'a.jpg'); (tmp_path / 'a.CR2').touch()
    (tmp_path / 'b.jpg').write_bytes(b'broken'); (tmp_path / 'b.CR2').touch()
    monkeypatch.setattr(raw, 'extract_thumb', lambda seen=[]: seen.append(1) or jpeg(GOOD))  # noqa: B006
    assert main([str(tmp_path), *SMALL, '--raw-preview']) == 0
    rows, _ = result(tmp_path)
    assert [(r['source'], r['source_type']) for r in rows] == [('a.jpg', 'JPEG'), ('b.CR2', 'RAW embedded preview')]
    assert 'b.jpg' in rows[1]['warnings_json']


def test_default_mode_never_extracts_previews(tmp_path, monkeypatch):
    raw = FakeRaw(AssertionError('must not be called')).install(monkeypatch)
    (tmp_path / 'a.CR2').touch()
    assert main([str(tmp_path), *SMALL]) == 0
    assert raw.developed == 1 and not (tmp_path / 'ContactSheets' / 'frameindex.json').exists()


def test_contradictory_options(tmp_path, capsys):
    photo(tmp_path / 'r' / 'a.jpg')
    assert main([str(tmp_path / 'r'), '--raw-preview', '--full-raw']) == 1
    assert main(['batch', str(tmp_path / 'r'), '-o', str(tmp_path / 'o'), '--raw-preview', '--full-raw']) == 1
    assert capsys.readouterr().err.count('contradict') == 2 and not (tmp_path / 'o').exists()


@pytest.mark.parametrize('orientation', range(1, 9))
def test_native_libraw_preview(tmp_path, orientation):
    pytest.importorskip('rawpy')
    path = tmp_path / 'a.dng'
    path.write_bytes(dng_bytes(preview=(jpeg_bytes(quadrants((600, 450))), 600, 450), orientation=orientation))
    session = cs.Session(raw_preview=True)
    img, _, size, notes = cs.select_photo([path], cs.Layout(), False, session)
    assert session.origin['decoder'] == 'raw-embedded-jpeg' and not notes
    assert size == ((450, 600) if orientation >= 5 else (600, 450))
    assert corners(img) == UPRIGHT[orientation].split()


def test_native_libraw_without_preview(tmp_path):
    pytest.importorskip('rawpy')
    path = tmp_path / 'a.dng'; path.write_bytes(dng_bytes())
    session = cs.Session(raw_preview=True)
    img, *_ = cs.select_photo([path], cs.Layout(), False, session)
    assert session.stats['full_decodes'] == 1 and 'LibRawNoThumbnailError' in session.origin['fallback_reason']
    plain, *_ = cs.select_photo([path], cs.Layout())
    assert img.tobytes() == plain.tobytes()


def test_batch_records_and_distinguishes_preview_mode(tmp_path):
    pytest.importorskip('rawpy')
    root, out = tmp_path / 'r', tmp_path / 'o'; root.mkdir()
    (root / 'a.dng').write_bytes(dng_bytes(preview=(jpeg_bytes(quadrants((600, 450))), 600, 450)))
    argv = ['batch', str(root), '-o', str(out), *SMALL]
    assert main(argv) == 0 and main([*argv, '--raw-preview']) == 0
    summary = json.loads((out / 'ContactSheets-2' / 'summary.json').read_text())
    assert summary['raw_embedded_previews'] == 1 and summary['raw_developed'] == 0
