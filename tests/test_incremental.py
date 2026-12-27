import hashlib
import json
import os

import pytest

import contactsheet as cs
from frameindex import archive, incremental, render, verify
from frameindex.cli import main
from synthetic import photo, psd_bytes

SMALL = ['-n', '4', '-w', '800']


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'p'
    for i in range(10, 20):  # three pages: 4 + 4 + 2
        photo(root / f'{i}.jpg', (i * 10, 40, 90))
    return root


@pytest.fixture
def rendered(monkeypatch):
    pages, save = [], archive.save_sheet
    monkeypatch.setattr(archive, 'save_sheet', lambda sheet, path, layout: pages.append(path.name) or save(
        sheet, path, layout))
    return pages


def files(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


def update(root, *extra):
    return main([str(root), *SMALL, '--incremental', *extra])


def assert_matches_full_build(root, result, tmp_path, *extra):
    """The incremental archive must be what a clean full build of the same inputs produces."""
    clean = tmp_path / f'clean-{len(list(tmp_path.iterdir()))}'
    assert main([str(root), *SMALL, *extra, '-o', str(clean)]) == 0
    a, b = files(result), files(clean)
    same = [n for n in b if n.startswith('ContactSheet-') or n in ('manifest.csv', 'matching-warnings.txt')]
    assert {n: a.get(n) for n in same} == {n: b[n] for n in same}
    assert len([n for n in a if n.endswith('.jpg')]) == len([n for n in b if n.endswith('.jpg')])
    verify.verify_archive(result)


def reasons(folder):
    return json.loads((folder / 'frameindex.json').read_text())['run']


def test_unchanged_input_renders_nothing(project, tmp_path, rendered, capsys):
    assert update(project) == 0 and len(rendered) == 3
    before = files(project / 'ContactSheets'); rendered.clear()
    assert update(project) == 0
    assert not rendered and not (project / 'ContactSheets-2').exists()
    assert 'nothing written' in capsys.readouterr().out and files(project / 'ContactSheets') == before


def test_one_changed_image_renders_one_page(project, tmp_path, rendered):
    update(project); before = files(project / 'ContactSheets'); rendered.clear()
    photo(project / '15.jpg', 'white')
    assert update(project) == 0
    new = project / 'ContactSheets-2'
    assert rendered == ['ContactSheet-002.jpg']
    assert reasons(new) == {'earlier': 'ContactSheets', 'pages_reused': 2, 'pages_rendered': 1,
                            'reasons': {'2': 'file contents changed'}}
    assert files(project / 'ContactSheets') == before
    assert not os.path.samefile(new / 'ContactSheet-001.jpg', project / 'ContactSheets' / 'ContactSheet-001.jpg')
    assert_matches_full_build(project, new, tmp_path)


@pytest.mark.parametrize('change, pages', [
    (lambda r: photo(r / '20.jpg'), 3),  # total in every caption
    (lambda r: (r / '14.jpg').unlink(), 3),  # deletion at a page boundary
    (lambda r: photo(r / '135.jpg'), 3),
    (lambda r: (r / '19.jpg').rename(r / '19b.jpg'), 1),  # same page, new caption
    (lambda r: (r / '10.jpg').rename(r / '99.jpg'), 3),  # moves everything by one
    (lambda r: photo(r / '13.jpeg', 'white'), 1),  # newly preferred JPEG: sorts before .jpg
    (lambda r: photo(r / '16.png'), 1)])  # new alternative is part of the record
def test_changes_match_a_full_build(project, tmp_path, rendered, change, pages):
    update(project); before = files(project / 'ContactSheets'); rendered.clear()
    change(project)
    assert update(project) == 0
    assert len(rendered) == pages
    assert files(project / 'ContactSheets') == before
    assert_matches_full_build(project, project / 'ContactSheets-2', tmp_path)


def test_page_count_in_captions(project, tmp_path, rendered):
    update(project); rendered.clear()
    for i in range(20, 24):
        photo(project / f'{i}.jpg')
    assert update(project) == 0 and len(rendered) == 4
    assert reasons(project / 'ContactSheets-2')['reasons']['1'] == 'title or pagination changed'
    assert reasons(project / 'ContactSheets-2')['reasons']['4'] == 'new page'


def test_repaired_photoshop_file_replaces_its_fallback(tmp_path, rendered):
    pytest.importorskip('psd_tools')
    root = tmp_path / 'p'; photo(root / 'a.png', 'blue'); (root / 'a.psd').write_bytes(b'damaged')
    assert update(root) == 0
    (root / 'a.psd').write_bytes(psd_bytes(60, 40)); rendered.clear()
    assert update(root) == 0 and len(rendered) == 1
    assert 'a.psd' in (root / 'ContactSheets-2' / 'manifest.csv').read_text().splitlines()[1].split(',')[2]
    assert_matches_full_build(root, root / 'ContactSheets-2', tmp_path)


def test_layout_font_and_software_changes(project, tmp_path, rendered, monkeypatch):
    update(project); rendered.clear()
    assert update(project, '-q', '80') == 0 and len(rendered) == 3
    assert 'layout changed' in reasons(project / 'ContactSheets-2')['reasons']['1']
    with monkeypatch.context() as m:
        m.setattr(incremental, 'font_identity', lambda: {'file': 'other'})
        rendered.clear()
        assert update(project, '-q', '80') == 0 and len(rendered) == 3
        assert reasons(project / 'ContactSheets-3')['reasons']['1'] == 'software or font changed'
    assert set(render.font_identity()) == {'file', 'freetype', 'raqm'}


@pytest.mark.parametrize('damage, text', [
    (lambda p: p.write_bytes(p.read_bytes()[:-1] + b'x'), 'earlier page is damaged'),
    (lambda p: p.unlink(), 'earlier page unavailable'),
    (lambda p: (p.rename(p.parent / 'moved'), os.symlink(p.parent / 'moved', p)), 'earlier page unavailable')])
def test_damaged_pages_are_rendered_again(project, tmp_path, rendered, damage, text):
    update(project); damage(project / 'ContactSheets' / 'ContactSheet-002.jpg'); rendered.clear()
    assert update(project) == 0 and rendered == ['ContactSheet-002.jpg']
    assert text in reasons(project / 'ContactSheets-2')['reasons']['2']
    assert_matches_full_build(project, project / 'ContactSheets-2', tmp_path)


def rewrite(folder, change):
    """Alter provenance and re-sign it, as a hostile or foreign tool could."""
    path = folder / 'frameindex.json'; record = json.loads(path.read_text()); change(record)
    path.write_text(json.dumps(record))
    sums = (folder / 'SHA256SUMS').read_text().splitlines()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (folder / 'SHA256SUMS').write_text(''.join(
        f'{digest}  frameindex.json\n' if line.endswith('frameindex.json') else line + '\n' for line in sums))


@pytest.mark.parametrize('change', [
    lambda r: r.update(schema=99), lambda r: r.pop('pages'), lambda r: r.update(pages=[{}]),
    lambda r: r['pages'][0].update(file='../../secret.jpg'), lambda r: r['pages'][0].update(file='/etc/hosts'),
    lambda r: r['pages'][0].update(sha256='0' * 64), lambda r: r['pages'][0].update(rows=[['x']]),
    lambda r: r['pages'][0]['components'].update(header=['forged'])])
def test_unsafe_or_unknown_provenance_forces_a_full_render(project, rendered, change):
    update(project); rewrite(project / 'ContactSheets', change); rendered.clear()
    assert update(project) == 0
    assert len(rendered) == 3 and reasons(project / 'ContactSheets-2')['earlier'] is None


@pytest.mark.parametrize('line', ['0' * 64 + '  ../escape.jpg', '0' * 64 + '  /etc/hosts', 'nonsense'])
def test_unsafe_checksum_lists_are_rejected(project, rendered, line):
    update(project)
    with (project / 'ContactSheets' / 'SHA256SUMS').open('a') as f:
        f.write(line + '\n')
    with pytest.raises(verify.ArchiveError):
        incremental.Prior.load(project / 'ContactSheets')
    rendered.clear()
    assert update(project) == 0 and len(rendered) == 3


def test_archives_without_usable_provenance(project, rendered, capsys):
    assert main([str(project), *SMALL]) == 0  # default archive
    assert update(project) == 0 and len(rendered) == 6
    assert 'Cannot reuse ContactSheets: archive has no FrameIndex provenance' in capsys.readouterr().out
    (project / 'ContactSheets-2' / 'INCOMPLETE').touch(); rendered.clear()
    assert update(project) == 0 and len(rendered) == 3
    assert 'Cannot reuse ContactSheets-2: archive is incomplete' in capsys.readouterr().out


def test_missing_source_never_replaces_an_archive(project, tmp_path):
    out = tmp_path / 'proofs'
    assert update(project, '-o', str(out)) == 0
    before = files(out); project.rename(tmp_path / 'unmounted')
    assert update(project, '-o', str(out)) == 1
    project.mkdir()
    assert update(project, '-o', str(out)) == 1
    assert files(out) == before and not (tmp_path / 'proofs-2').exists()


def test_disappearing_files_are_reported(project, capsys):
    update(project); (project / '12.jpg').unlink()
    assert update(project) == 0
    assert '1 files from the earlier archive are no longer present, such as 12.jpg' in capsys.readouterr().out


def test_interruption_and_retry(project, tmp_path, monkeypatch, rendered):
    update(project); before = files(project / 'ContactSheets')
    photo(project / '10.jpg', 'white'); photo(project / '18.jpg', 'white')
    save = archive.save_sheet

    def broken(sheet, path, layout):
        if path.name == 'ContactSheet-003.jpg':
            raise KeyboardInterrupt
        return save(sheet, path, layout)
    with monkeypatch.context() as m:
        m.setattr(archive, 'save_sheet', broken)
        assert update(project) == 130
    assert {p.name for p in (project / 'ContactSheets-2').iterdir()} == {cs.MARKER, 'INCOMPLETE'}
    rendered.clear()
    assert update(project) == 0
    assert rendered == ['ContactSheet-001.jpg', 'ContactSheet-003.jpg']
    assert files(project / 'ContactSheets') == before
    assert_matches_full_build(project, project / 'ContactSheets-2', tmp_path)


def test_source_changing_during_the_run_is_an_error(project, monkeypatch, capsys):
    save = archive.save_sheet

    def meddle(sheet, path, layout):
        photo(project / '10.jpg', 'white')
        return save(sheet, path, layout)
    monkeypatch.setattr(archive, 'save_sheet', meddle)
    assert update(project) == 1 and 'changed during the run' in capsys.readouterr().err
    assert (project / 'ContactSheets' / 'INCOMPLETE').exists()


def test_plan_only_writes_nothing(project, tmp_path, rendered, capsys):
    update(project); photo(project / '15.jpg', 'white'); rendered.clear()
    before = sorted(tmp_path.rglob('*')); capsys.readouterr()
    assert update(project, '--plan-only', '--cache-dir', str(tmp_path / 'cache')) == 0
    out = capsys.readouterr().out
    assert 'PAGE 002: render (file contents changed)' in out and 'Plan: 2 pages reused, 1 rendered' in out
    assert not rendered and sorted(tmp_path.rglob('*')) == before


def test_explicit_prior(project, tmp_path, rendered):
    assert update(project, '-o', str(tmp_path / 'one')) == 0
    photo(project / '15.jpg', 'white'); rendered.clear()
    assert update(project, '-o', str(tmp_path / 'two'), '--prior', str(tmp_path / 'one')) == 0
    assert len(rendered) == 1 and (tmp_path / 'two' / 'SHA256SUMS').exists()


def test_options_need_incremental(project, capsys):
    assert main([str(project), '--plan-only']) == 1 and main([str(project), '--prior', 'x']) == 1
    assert capsys.readouterr().err.count('need --incremental') == 2


def test_audit_only_change_is_recorded_without_rendering(project, rendered):
    update(project); (project / 'movie.mov').touch(); rendered.clear()
    assert update(project) == 0 and not rendered
    assert 'movie.mov' in (project / 'ContactSheets-2' / 'ignored.csv').read_text()


def test_batch_renders_only_the_changed_neighbour(tmp_path, rendered, capsys):
    root, out = tmp_path / 'r', tmp_path / 'o'
    for shoot in ('a', 'b', 'c'):
        for i in range(6):
            photo(root / shoot / f'{i}.jpg', (i * 30, 0, ord(shoot)))
    argv = ['batch', str(root), '-o', str(out), *SMALL, '--incremental', '--cache-dir', str(tmp_path / 'cache')]
    assert main(argv) == 0 and len(rendered) == 6
    before = {p: p.read_bytes() for p in out.rglob('*') if p.is_file()}; rendered.clear()
    photo(root / 'b' / '5.jpg', 'white')
    listing = sorted(tmp_path.rglob('*'))
    assert main([*argv, '--plan-only']) == 0 and sorted(tmp_path.rglob('*')) == listing
    assert main(argv) == 0 and rendered == ['ContactSheet-002.jpg']
    status = json.loads((out / 'ContactSheets-Batch' / 'run-002' / 'status.json').read_text())
    assert [(g['status'], g['pages_reused'], g['pages_rendered']) for g in status['groups']] == [
        ('kept', 2, 0), ('complete', 1, 1), ('kept', 2, 0)]
    assert all(p.read_bytes() == data for p, data in before.items())
    clean = tmp_path / 'clean'
    assert main(['batch', str(root), '-o', str(clean), *SMALL]) == 0
    for shoot, name in (('a', 'ContactSheets'), ('b', 'ContactSheets-2'), ('c', 'ContactSheets')):
        for page in ('ContactSheet-001.jpg', 'ContactSheet-002.jpg', 'manifest.csv'):
            assert (out / shoot / name / page).read_bytes() == (clean / shoot / 'ContactSheets' / page).read_bytes()
