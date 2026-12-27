import csv
import os

from PIL import Image

from frameindex.cli import main
from synthetic import photo


def test_every_candidate_is_shown_and_failures_are_marked(tmp_path):
    root, out = tmp_path / 'r', tmp_path / 'review'
    photo(root / 'a' / 'x.jpg'); photo(root / 'b' / 'x.jpg', 'blue'); photo(root / 'x.png', 'lime')
    (root / 'b' / 'X.jpeg').write_bytes(b'broken'); photo(root / 'c' / 'x.jpg'); photo(root / 'alone.jpg')
    notes = tmp_path / 'notes.csv'
    notes.write_text('path,owner,source,evidence\na/x.jpg,Example Owner,camera card,signed print\n')
    before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    argv = ['review', str(root), '-o', str(out), '--annotations', str(notes)]
    assert main(argv) == 1  # a failed preview is never a clean result
    with (out / 'review.csv').open() as f:
        rows = {r['path']: r for r in csv.DictReader(f)}
    assert set(rows) == {'a/x.jpg', 'b/x.jpg', 'x.png', 'b/X.jpeg', 'c/x.jpg'}
    assert rows['b/X.jpeg']['preview'].startswith('FAILED') and (out / 'INCOMPLETE').exists()
    assert rows['a/x.jpg']['owner'] == 'Example Owner' and 'signed print' in rows['a/x.jpg']['evidence']
    assert rows['a/x.jpg']['sha256'] == rows['c/x.jpg']['sha256'] and rows['a/x.jpg']['id'] != rows['c/x.jpg']['id']
    with Image.open(out / 'Review-001.jpg') as img:
        img.load()
    assert main(argv) == 1  # refuses to overwrite
    photo(root / 'unrelated.jpg'); (root / 'b' / 'X.jpeg').unlink()
    argv[3] = str(tmp_path / 'second')
    assert main(argv) == 0
    with (tmp_path / 'second' / 'review.csv').open() as f:
        assert all(r['id'] == rows[r['path']]['id'] for r in csv.DictReader(f))
    assert all(p.read_bytes() == data for p, data in before.items() if p.name != 'X.jpeg')


def test_review_output_stays_outside_sources(tmp_path):
    photo(tmp_path / 'r' / 'a' / 'x.jpg'); photo(tmp_path / 'r' / 'b' / 'x.jpg')
    os.symlink(tmp_path / 'r', tmp_path / 'alias')
    for bad in ('r/out', 'alias/out', '.'):
        assert main(['review', str(tmp_path / 'r'), '-o', str(tmp_path / bad)]) == 1
    assert sorted(p.name for p in (tmp_path / 'r').iterdir()) == ['a', 'b']


def test_nothing_to_compare(tmp_path):
    photo(tmp_path / 'r' / 'x.jpg')
    assert main(['review', str(tmp_path / 'r'), '-o', str(tmp_path / 'o')]) == 1 and not (tmp_path / 'o').exists()
    assert main(['review', str(tmp_path / 'r'), '-o', str(tmp_path / 'o'), '--all']) == 0
