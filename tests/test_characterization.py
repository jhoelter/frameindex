"""Behaviour of the original contactsheet command, pinned before the code was reorganised."""
import csv
import hashlib
import json
import os

import pytest
from PIL import Image

import contactsheet as cs
from synthetic import corners, dng_bytes, photo, psd_bytes, quadrants

SMALL = ['-n', '4', '-w', '800']
HEADER = ['sheet', 'position', 'source', 'source_type', 'decoded_width', 'decoded_height',
          'thumbnail_width', 'thumbnail_height', 'status', 'candidates_json', 'warnings_json']
SUMMARY = ['project', 'source', 'source_files', 'unique_groups', 'alternatives', 'jpeg_used', 'raw_developed',
           'psd_used', 'other_used', 'failed', 'groups_with_warnings', 'matching_warnings', 'ignored_entries',
           'pages', 'per_page', 'columns', 'rows', 'sheet_width', 'sheet_height', 'thumbnail_width',
           'thumbnail_height', 'jpeg_quality', 'source_bytes', 'sheet_bytes', 'sheet_saving_percent',
           'review_required']


def rows(out):
    with (out / 'manifest.csv').open(encoding='utf-8') as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize('args, expected', [
    ((), (8, 6, 2656, 320, 240)), ((24, 3200), (6, 4, 3200, 519, 389)), ((12, 4000), (4, 3, 4000, 982, 736)),
    ((6, 6000), (3, 2, 6000, 1972, 1479)), ((4, 4000), (2, 2, 4000, 1982, 1486)), ((96, 4000), (12, 8, 4000, 315, 236)),
    ((10, 2656), (4, 3, 2656, 652, 489)), ((1, 800), (1, 1, 800, 788, 591))])
def test_every_layout_geometry(args, expected):
    lay = cs.Layout(*args)
    assert (lay.cols, lay.rows, lay.width, lay.thumb_w, lay.thumb_h) == expected


@pytest.mark.parametrize('args', [(0,), (4, 319), (4, 800, None, 0), (4, 800, None, 101),
                                  (4, 800, 5), (96, 400), (6, 20000)])
def test_invalid_layouts(args):
    with pytest.raises(ValueError):
        cs.Layout(*args)


def test_cli_defaults():
    args = vars(cs.parser().parse_args([]))
    expected = dict(directory='.', per_page=48, width=2656, columns=None, quality=90, output='ContactSheets',
                    no_cross_folder_match=False, no_recursive=False, full_raw=False, dry_run=False)
    assert {k: args[k] for k in expected} == expected


def test_abbreviated_legacy_flags(tmp_path, capsys):
    photo(tmp_path / 'a.jpg')
    argv = ['--p', '4', '--w', '800', '--c', '2', '--q', '80', '--o', 'X', '--no-c', '--no-r', '--f', '--d']
    assert cs.main([str(tmp_path), *argv]) == 0
    assert 'grid 2x2; 800x' in capsys.readouterr().out


def test_output_inventory_and_schemas(tmp_path):
    root = tmp_path / 'my project'
    photo(root / 'a.jpg'); (root / 'notes.txt').write_text('x')
    assert cs.main([str(root), *SMALL]) == 0
    out = root / 'ContactSheets'
    assert {p.name for p in out.iterdir()} == {
        cs.MARKER, 'ContactSheet-001.jpg', 'SHA256SUMS', 'ignored.csv', 'manifest.csv',
        'matching-warnings.txt', 'summary.json', 'summary.txt'}
    assert (out / 'manifest.csv').read_text().splitlines()[0].split(',') == HEADER
    summary = json.loads((out / 'summary.json').read_text())
    assert list(summary) == SUMMARY
    assert summary['project'] == 'my project' and summary['source'] == str(root)
    assert [line.split('  ')[1] for line in (out / 'SHA256SUMS').read_text().splitlines()] == [
        'ContactSheet-001.jpg', 'manifest.csv', 'ignored.csv', 'matching-warnings.txt', 'summary.json', 'summary.txt']
    for line in (out / 'SHA256SUMS').read_text().splitlines():
        digest, name = line.split('  ')
        assert hashlib.sha256((out / name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize('count, pages', [(1, 1), (4, 1), (5, 2), (10, 3)])
def test_page_boundaries_and_natural_order(tmp_path, count, pages):
    for i in range(1, count + 1):
        photo(tmp_path / f'IMG_{i}.jpg', (i * 20, 0, 0))
    assert cs.main([str(tmp_path), *SMALL]) == 0
    out = tmp_path / 'ContactSheets'
    assert sorted(p.name for p in out.glob('*.jpg')) == [f'ContactSheet-{i:03d}.jpg' for i in range(1, pages + 1)]
    got = rows(out)
    assert [r['source'] for r in got] == [f'IMG_{i}.jpg' for i in range(1, count + 1)]
    assert [(int(r['sheet']), int(r['position'])) for r in got] == [(i // 4 + 1, i % 4 + 1) for i in range(count)]
    lay = cs.Layout(4, 800)
    with Image.open(out / f'ContactSheet-{pages:03d}.jpg') as sheet:
        assert sheet.size == (lay.width, lay.height)
        slot = (count - 1) % 4
        x = slot % 2 * lay.cell_w + lay.pad + lay.thumb_w // 2
        y = lay.header_h + slot // 2 * lay.cell_h + lay.pad + lay.thumb_h // 2
        assert abs(sheet.getpixel((x, y))[0] - count * 20) <= 3
        if slot < 3:  # unused cells stay blank
            blank = sheet.getpixel((lay.width - lay.pad - 20, lay.height - lay.label_h - 40))
            assert all(abs(c - 21) <= 2 for c in blank)


def test_empty_project_is_an_error_without_output(tmp_path, capsys):
    assert cs.main([str(tmp_path)]) == 1
    assert 'No supported photos found' in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('orientation, expected', [
    (1, 'red lime blue white'), (2, 'lime red white blue'), (3, 'white blue lime red'), (4, 'blue white red lime'),
    (5, 'red blue lime white'), (6, 'blue red white lime'), (7, 'white lime blue red'), (8, 'lime white red blue')])
def test_exif_orientation(tmp_path, orientation, expected):
    exif = Image.Exif(); exif[274] = orientation
    path = tmp_path / 'o.jpg'; quadrants().save(path, exif=exif, quality=95)
    img, notes = cs.load_photo(path, cs.Layout())
    assert corners(img) == expected.split() and not notes


def test_real_raw_decoder(tmp_path):
    pytest.importorskip('rawpy')
    path = tmp_path / 'shot.dng'; path.write_bytes(dng_bytes(orientation=6))
    assert cs.load_photo(path, cs.Layout())[0].size == (240, 320)
    assert cs.load_photo(path, cs.Layout(), full_raw=True)[0].size == (480, 640)


def test_all_formats_and_counts(tmp_path):
    pytest.importorskip('rawpy'); pytest.importorskip('psd_tools')
    photo(tmp_path / 'a.jpg'); photo(tmp_path / 'b.png'); photo(tmp_path / 'c.tif')
    (tmp_path / 'd.dng').write_bytes(dng_bytes()); (tmp_path / 'e.psd').write_bytes(psd_bytes())
    (tmp_path / 'f.heic').touch(); (tmp_path / 'g.jxl').touch(); (tmp_path / 'a.xmp').touch()
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    assert cs.main([str(tmp_path), *SMALL]) == 0
    out = tmp_path / 'ContactSheets'
    s = json.loads((out / 'summary.json').read_text())
    assert (s['jpeg_used'], s['other_used'], s['raw_developed'], s['psd_used'], s['ignored_entries']) == (1, 2, 1, 1, 3)
    assert [r['source_type'] for r in rows(out)] == ['JPEG', 'Other', 'Other', 'RAW developed', 'PSD']
    assert all(p.read_bytes() == data for p, data in before.items())


def test_scan_exclusions(tmp_path):
    photo(tmp_path / 'keep.jpg'); photo(tmp_path / '.hidden.jpg'); photo(tmp_path / '.cache' / 'x.jpg')
    os.symlink(tmp_path / 'keep.jpg', tmp_path / 'link.jpg'); os.symlink(tmp_path, tmp_path / 'loop')
    photo(tmp_path / 'sub' / 'deep.jpg')
    groups, ignored, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert [g[0].name for g in groups] == ['keep.jpg', 'deep.jpg']
    assert dict(ignored) == {'.cache': 'excluded directory', 'loop': 'excluded directory',
                             '.hidden.jpg': 'hidden, symlink or nonregular file',
                             'link.jpg': 'hidden, symlink or nonregular file'}
    groups, ignored, _ = cs.discover(tmp_path, tmp_path / 'ContactSheets', recursive=False)
    assert len(groups) == 1 and ('sub', 'recursion disabled') in ignored


def test_multiple_jpegs_and_same_format_folders_stay_reported(tmp_path):
    photo(tmp_path / 'x.jpg'); photo(tmp_path / 'x.jpeg')
    photo(tmp_path / 'A' / 'y.jpg'); photo(tmp_path / 'B' / 'y.jpg')
    groups, _, notes = cs.discover(tmp_path, tmp_path / 'ContactSheets')
    assert len(groups) == 3
    assert sorted(notes) == ['Multiple JPEG candidates (review): x.jpeg, x.jpg',
                             'Same stem in multiple folders, kept separate: y']


def test_source_output_overlap(tmp_path, capsys):
    root = tmp_path / 'p'; photo(root / 'a.jpg')
    for bad in ('.', '..', str(tmp_path)):
        assert cs.main([str(root), '-o', bad]) == 1
        assert 'Output cannot be the source or its ancestor' in capsys.readouterr().err
    assert [p.name for p in root.iterdir()] == ['a.jpg']


def test_interruption_leaves_incomplete_archive(tmp_path, monkeypatch):
    for i in range(6):
        photo(tmp_path / f'{i}.jpg')
    original, seen = cs.load_photo, []

    def load(path, *args, **kwargs):
        seen.append(path)
        if len(seen) == 6:
            raise KeyboardInterrupt
        return original(path, *args, **kwargs)
    monkeypatch.setattr(cs, 'load_photo', load)
    try:
        code = cs.main([str(tmp_path), *SMALL])
    except KeyboardInterrupt:
        code = 130
    assert code != 0
    out = tmp_path / 'ContactSheets'
    assert (out / 'INCOMPLETE').exists() and (out / cs.MARKER).exists()
    assert not (out / 'SHA256SUMS').exists() and not (out / 'summary.json').exists()


def test_relative_path_with_spaces_and_directory_named_batch(tmp_path, monkeypatch):
    photo(tmp_path / 'my shoot' / 'a.jpg'); photo(tmp_path / 'batch' / 'b.jpg')
    monkeypatch.chdir(tmp_path)
    assert cs.main(['my shoot', *SMALL]) == 0
    assert (tmp_path / 'my shoot' / 'ContactSheets' / 'SHA256SUMS').exists()
    assert cs.main(['batch', *SMALL]) == 0
    assert (tmp_path / 'batch' / 'ContactSheets' / 'SHA256SUMS').exists()


def test_invalid_arguments_exit_2(tmp_path):
    with pytest.raises(SystemExit) as exc:
        cs.main([str(tmp_path), '--nope'])
    assert exc.value.code == 2
