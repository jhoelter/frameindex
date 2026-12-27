import csv
import hashlib
import json
import os

import pytest
from PIL import Image

import contactsheet as cs
from frameindex import batch, verify
from frameindex.cli import main
from synthetic import dng_bytes, photo

SMALL = ['-n', '4', '-w', '800']


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}


def report(out, run=1):
    folder = out / 'ContactSheets-Batch' / f'run-{run:03d}'
    with (folder / 'inventory.csv').open(encoding='utf-8') as f:
        return json.loads((folder / 'status.json').read_text(encoding='utf-8')), list(csv.DictReader(f))


def sources(archive):
    with (archive / 'manifest.csv').open(encoding='utf-8') as f:
        return [r['source'] for r in csv.DictReader(f)]


@pytest.fixture
def library(tmp_path):
    root = tmp_path / 'my photos'
    photo(root / 'loose.jpg')
    photo(root / '2019' / 'IMG_1.jpg')
    photo(root / '2020' / 'été ☀' / 'IMG_1.jpg', 'blue')
    photo(root / '2020' / 'wedding' / 'Exports' / 'IMG_1.jpg', 'lime')
    (root / '2020' / 'wedding' / 'RAW').mkdir()
    (root / '2020' / 'wedding' / 'RAW' / 'IMG_1.CR2').write_bytes(b'raw')
    photo(root / 'empty parent' / 'deeper' / 'wedding' / 'x.jpg')
    (root / 'notes.txt').write_text('x')
    return root


def test_folder_mode_mirrors_every_directory(library, tmp_path):
    before = tree(library)
    (library / '2020' / 'wedding' / 'RAW' / 'IMG_1.CR2').unlink()  # no decoder needed for this case
    before.pop('2020/wedding/RAW/IMG_1.CR2')
    out = tmp_path / 'proofs'
    assert main(['batch', str(library), '--output', str(out), *SMALL]) == 0
    for folder in ('.', '2019', '2020/été ☀', '2020/wedding/Exports', 'empty parent/deeper/wedding'):
        assert (out / folder / 'ContactSheets' / 'ContactSheet-001.jpg').is_file(), folder
        assert verify.verify_archive(out / folder / 'ContactSheets')['group'] == folder
    status, inventory = report(out)
    assert status['state'] == 'complete' and len(status['groups']) == 5
    assert {r['path']: r['disposition'] for r in inventory} == {
        **{p: 'grouped' for p in before if p.endswith('.jpg')}, 'notes.txt': 'skipped'}
    assert len(inventory) == len({r['path'] for r in inventory})
    assert tree(library) == before


def test_folder_output_matches_the_single_command(library, tmp_path):
    out = tmp_path / 'proofs'
    main(['batch', str(library), '-o', str(out), *SMALL])
    assert main([str(library / '2019'), '-o', str(tmp_path / 'single'), '--no-recursive', *SMALL]) == 0
    a, b = (p / 'ContactSheet-001.jpg' for p in (out / '2019' / 'ContactSheets', tmp_path / 'single'))
    assert a.read_bytes() == b.read_bytes()


@pytest.mark.parametrize('mode, expected', [
    (['--group-by', 'depth', '--depth', '2'],
     {'.': 1, '2019': 1, '2020/été ☀': 1, '2020/wedding': 1, 'empty parent/deeper': 1}),
    # Three folders share a name below 2020, so all three stay separate.
    (['--group-by', 'depth', '--depth', '1'], {'.': 1, '2019': 1, '2020': 3, 'empty parent': 1}),
    (['--group-by', 'tree'], {'.': 6}),
    (['--project', '2020/wedding'],
     {'.': 1, '2019': 1, '2020/été ☀': 1, '2020/wedding': 1, 'empty parent/deeper/wedding': 1})])
def test_grouping_modes(library, tmp_path, capsys, mode, expected):
    args = batch_args(library, tmp_path / 'proofs', *mode)
    found = batch.survey(library, args.group_by, args.depth, projects=args.project)
    assert {g.id: len(g.photographs) for g in found.groups} == expected
    files = sorted(e.relative_path for g in found.groups for e in g.entries)
    assert len(files) == len(set(files)) == 6  # nothing dropped or counted twice


def batch_args(root, out, *extra):
    from frameindex.cli import batch_parser
    return batch_parser('frameindex').parse_args([str(root), '-o', str(out), *extra])


def test_pairing_stays_inside_a_project(library):
    wedding = next(g for g in batch.survey(library, 'depth', 2).groups if g.id == '2020/wedding')
    assert [[p.name for p in photo] for photo in wedding.photographs] == [['IMG_1.jpg', 'IMG_1.CR2']]
    assert any('Cross-folder' in n for n in wedding.notes)
    tree_group, = batch.survey(library, 'tree').groups
    assert all(len(photo) == 1 for photo in tree_group.photographs)
    assert any('kept separate: img_1' in n for n in tree_group.notes)
    apart = next(g for g in batch.survey(library, 'depth', 2, cross_folder=False).groups if g.id == '2020/wedding')
    assert len(apart.photographs) == 2


def test_ambiguous_shoot_keeps_distinct_candidates(tmp_path):
    for folder in ('A', 'B'):
        photo(tmp_path / 'shoot' / folder / 'x.jpg')
    (tmp_path / 'shoot' / 'RAW').mkdir(); (tmp_path / 'shoot' / 'RAW' / 'x.cr2').touch()
    group, = batch.survey(tmp_path, 'depth', 1).groups
    assert len(group.photographs) == 3 and any('kept separate' in n for n in group.notes)


def test_project_marker_file(tmp_path):
    photo(tmp_path / 'a' / 'shoot' / 'x' / '1.jpg'); photo(tmp_path / 'a' / 'shoot' / 'y' / '2.jpg')
    (tmp_path / 'a' / 'shoot' / '.project').touch()
    group, = batch.survey(tmp_path, marker='.project').groups
    assert (group.id, group.scope, len(group.photographs)) == ('a/shoot', 'project', 2)


@pytest.mark.parametrize('bad', ['../x', '/etc', 'missing'])
def test_project_must_be_inside_root(tmp_path, bad):
    photo(tmp_path / 'a.jpg')
    with pytest.raises(ValueError, match='--project'):
        batch.survey(tmp_path, projects=[bad])


def test_dry_run_is_deterministic_and_writes_nothing(library, tmp_path, capsys):
    out, before = tmp_path / 'proofs', sorted(tmp_path.rglob('*'))
    argv = ['batch', str(library), '--output', str(out), '--group-by', 'tree', '--dry-run']
    assert main(argv) == 0
    first = capsys.readouterr().out
    assert main(argv) == 0
    assert capsys.readouterr().out == first
    assert 'SELECT: 2019/IMG_1.jpg' in first and 'SKIPPED: notes.txt (unsupported extension)' in first
    assert sorted(tmp_path.rglob('*')) == before


def test_exclusions(tmp_path):
    root = tmp_path / 'r'
    for name in ('keep/a.jpg', 'ContactSheets-old/a.jpg', 'arch/a.jpg', '.git/a.jpg', 'Lib.photoslibrary/a.jpg',
                 'cat.lrdata/a.jpg', '@eaDir/a.jpg', 'private/a.jpg', 'keep/skip.jpg', 'keep/.hidden.jpg'):
        photo(root / name)
    (root / 'arch' / cs.MARKER).touch()
    os.symlink(root, root / 'keep' / 'cycle'); os.symlink(root / 'keep' / 'a.jpg', root / 'link.jpg')
    found = batch.survey(root, excludes=['private', 'keep/skip*'])
    assert [e.relative_path for g in found.groups for e in g.entries] == ['keep/a.jpg']
    assert dict(found.skipped) == {
        'ContactSheets-old': 'contact sheet archive', 'arch': 'contact sheet archive', '.git': 'hidden directory',
        'Lib.photoslibrary': 'photo library or catalogue', 'cat.lrdata': 'photo library or catalogue',
        '@eaDir': 'platform metadata', 'private': '--exclude private', 'keep/skip.jpg': '--exclude keep/skip*',
        'keep/.hidden.jpg': 'hidden file', 'keep/cycle': 'symbolic link, not followed',
        'link.jpg': 'symbolic link, not followed'}


def test_failure_continues_and_retry_preserves_finished_groups(tmp_path):
    root, out = tmp_path / 'r', tmp_path / 'proofs'
    photo(root / 'a' / '1.jpg'); photo(root / 'c' / '3.jpg')
    (root / 'b').mkdir(); (root / 'b' / '2.jpg').write_bytes(b'broken')
    argv = ['batch', str(root), '-o', str(out), *SMALL]
    assert main(argv) == 1
    status, _ = report(out)
    assert [g['status'] for g in status['groups']] == ['complete', 'incomplete', 'complete']
    assert status['state'] == 'incomplete' and (out / 'ContactSheets-Batch' / 'run-001' / 'INCOMPLETE').exists()
    assert (out / 'b' / 'ContactSheets' / 'INCOMPLETE').exists()
    before = tree(out)
    photo(root / 'b' / '2.jpg')
    assert main(argv) == 0
    assert [(g['status'], g['output']) for g in report(out, 2)[0]['groups']] == [
        ('kept', 'a/ContactSheets'), ('complete', 'b/ContactSheets-2'), ('kept', 'c/ContactSheets')]
    after = tree(out)
    assert {k: after[k] for k in before} == before  # nothing overwritten


def test_changed_or_damaged_groups_get_a_new_version(tmp_path):
    root, out = tmp_path / 'r', tmp_path / 'proofs'
    photo(root / 'a' / '1.jpg'); photo(root / 'b' / '1.jpg')
    argv = ['batch', str(root), '-o', str(out), *SMALL]
    assert main(argv) == 0
    photo(root / 'a' / '2.jpg')
    (out / 'b' / 'ContactSheets' / 'ContactSheet-001.jpg').write_bytes(b'damaged')
    assert main(argv) == 0
    assert sources(out / 'a' / 'ContactSheets-2') == ['1.jpg', '2.jpg']
    assert (out / 'b' / 'ContactSheets-2').is_dir()
    assert main([*argv, '-q', '80']) == 0  # different settings are not the same archive
    assert (out / 'a' / 'ContactSheets-3').is_dir()


def test_interrupted_batch(tmp_path, monkeypatch):
    root, out = tmp_path / 'r', tmp_path / 'proofs'
    photo(root / 'a' / '1.jpg'); photo(root / 'b' / '1.jpg', 'blue')
    original = cs.load_photo

    def load(path, *args, **kwargs):
        if path.parent.name == 'b':
            raise KeyboardInterrupt
        return original(path, *args, **kwargs)
    argv = ['batch', str(root), '-o', str(out), *SMALL]
    with monkeypatch.context() as m:
        m.setattr(cs, 'load_photo', load)
        assert main(argv) == 130
    status, _ = report(out)
    assert status['state'] == 'interrupted' and [g['status'] for g in status['groups']] == ['complete']
    assert main(argv) == 0
    assert [g['status'] for g in report(out, 2)[0]['groups']] == ['kept', 'complete']


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores permissions')
def test_unreadable_branch(tmp_path):
    root = tmp_path / 'r'
    photo(root / 'ok' / '1.jpg'); photo(root / 'shoot' / '1.jpg'); locked = root / 'shoot' / 'locked'; locked.mkdir()
    locked.chmod(0)
    try:
        assert main(['batch', str(root), '-o', str(tmp_path / 'f'), *SMALL]) == 1
        assert main(['batch', str(root), '-o', str(tmp_path / 'd'), '--group-by', 'depth', '--depth', '1', *SMALL]) == 1
    finally:
        locked.chmod(0o700)
    status, inventory = report(tmp_path / 'f')
    assert [g['status'] for g in status['groups']] == ['complete', 'complete'] and status['scan_errors'] == 1
    assert [r['path'] for r in inventory if r['disposition'] == 'error'] == ['shoot/locked']
    # A combined shoot with an unreadable part must not look complete.
    assert [g['status'] for g in report(tmp_path / 'd')[0]['groups']] == ['complete', 'failed']


def test_overlapping_and_aliased_roots_are_rejected(tmp_path, capsys):
    root = tmp_path / 'r'; photo(root / 'a.jpg')
    os.symlink(root, tmp_path / 'alias')
    for bad in (root, root / 'proofs', tmp_path, tmp_path / 'alias' / 'proofs', tmp_path / 'alias'):
        assert main(['batch', str(root), '-o', str(bad)]) == 1
        assert 'must be separate' in capsys.readouterr().err
    if (tmp_path / 'R').exists():  # case-insensitive filesystem
        assert main(['batch', str(root), '-o', str(tmp_path / 'R' / 'x')]) == 1
    assert [p.name for p in root.iterdir()] == ['a.jpg']


def test_foreign_or_redirected_output_is_refused(tmp_path):
    root, out = tmp_path / 'r', tmp_path / 'o'
    photo(root / 'a' / '1.jpg'); photo(root / 'b' / '1.jpg'); out.mkdir(); (out / 'mine.txt').touch()
    argv = ['batch', str(root), '-o', str(out), *SMALL]
    assert main(argv) == 1 and [p.name for p in out.iterdir()] == ['mine.txt']
    (out / cs.MARKER).touch(); os.symlink(root / 'a', out / 'a')
    assert main(argv) == 1
    assert [g['status'] for g in report(out)[0]['groups']] == ['failed', 'complete']
    assert [p.name for p in (root / 'a').iterdir()] == ['1.jpg']


def test_output_name_collisions_are_separated(tmp_path):
    def group(*base):
        return batch.Group(base, 'folder')
    groups = [group('Trip'), group('trip'), group('caf\u00e9'), group('cafe\u0301'), group('CON'), group('a:b'),
              group('a_b'), group('dot.'), group('plain'), group()]
    batch.place_outputs(groups, tmp_path)
    names = [str(g.output.relative_to(tmp_path)) for g in groups]
    assert len({n.casefold() for n in names}) == len(names)
    assert names[8] == 'plain' and names[6] == 'a_b' and names[9] == '.'
    assert all('~' in names[i] for i in (0, 1, 2, 3, 4, 5, 7))
    assert groups[0].notes and names == [str(g.output.relative_to(tmp_path)) for g in groups]


def test_missing_or_empty_source_writes_nothing(tmp_path):
    (tmp_path / 'empty').mkdir()
    for root in ('empty', 'unmounted'):
        assert main(['batch', str(tmp_path / root), '-o', str(tmp_path / 'proofs')]) == 1
    assert not (tmp_path / 'proofs').exists()


def test_directory_named_batch_keeps_its_meaning(tmp_path, monkeypatch, capsys):
    photo(tmp_path / 'batch' / 'a.jpg'); photo(tmp_path / 'photos' / 'b.jpg')
    monkeypatch.chdir(tmp_path)
    assert main(['batch', '--dry-run']) == 0
    assert 'SELECT: a.jpg' in capsys.readouterr().out
    assert main(['batch', 'photos', '-o', 'proofs', '--dry-run']) == 0
    assert 'GROUP: . [folder]' in capsys.readouterr().out
    monkeypatch.chdir(tmp_path / 'photos')
    assert main(['batch', '--dry-run']) == 1
    assert 'batch --help' in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:
        main(['batch', '--help'])
    assert exc.value.code == 0 and '--group-by' in capsys.readouterr().out


@pytest.mark.parametrize('extra', [['--group-by', 'depth'], ['--depth', '2'], ['--group-by', 'depth', '--depth', '0']])
def test_depth_options_are_validated(tmp_path, extra):
    photo(tmp_path / 'r' / 'a.jpg')
    assert main(['batch', str(tmp_path / 'r'), '-o', str(tmp_path / 'o'), *extra]) == 1


def test_reruns_are_deterministic(library, tmp_path):
    (library / '2020' / 'wedding' / 'RAW' / 'IMG_1.CR2').unlink()
    for name in ('one', 'two'):
        assert main(['batch', str(library), '-o', str(tmp_path / name), '--group-by', 'tree', *SMALL]) == 0
    assert tree(tmp_path / 'one') == tree(tmp_path / 'two')


def test_real_raw_in_split_shoot(tmp_path):
    pytest.importorskip('rawpy')
    root = tmp_path / 'r'
    photo(root / 's' / 'jpg' / '1.jpg'); (root / 's' / 'raw').mkdir()
    for n in '12':
        (root / 's' / 'raw' / f'{n}.dng').write_bytes(dng_bytes())
    argv = ['batch', str(root), '-o', str(tmp_path / 'o'), '--group-by', 'depth', '--depth', '1', *SMALL]
    assert main(argv) == 0
    assert sources(tmp_path / 'o' / 's' / 'ContactSheets') == ['jpg/1.jpg', 'raw/2.dng']
    with Image.open(tmp_path / 'o' / 's' / 'ContactSheets' / 'ContactSheet-001.jpg') as img:
        assert img.size == (800, cs.Layout(4, 800).height)


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores permissions')
@pytest.mark.parametrize('mode', [[], ['--incremental']])
def test_unreadable_earlier_archive_does_not_stop_the_batch(tmp_path, mode):
    root, out = tmp_path / 'r', tmp_path / 'o'
    photo(root / 'a' / '1.jpg'); photo(root / 'b' / '1.jpg')
    argv = ['batch', str(root), '-o', str(out), *SMALL, *mode]
    assert main(argv) == 0
    locked = out / 'a' / 'ContactSheets' / 'summary.txt'; locked.chmod(0)
    try:
        assert main(argv) == 0
    finally:
        locked.chmod(0o600)
    assert (out / 'a' / 'ContactSheets-2').is_dir() and not (out / 'b' / 'ContactSheets-2').exists()


def test_status_accepts_undecodable_names(tmp_path):
    batch._write_json(tmp_path / 's.json', {'group': os.fsdecode(b'caf\xe9')})
    assert b'caf\xe9' in (tmp_path / 's.json').read_bytes()
