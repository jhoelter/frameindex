import hashlib
import os
import threading

import pytest
from PIL import Image, ImageCms

import contactsheet as cs
from frameindex import select
from frameindex.cli import main
from frameindex.core.cache import CacheUnavailable, ThumbnailCache, make_key
from synthetic import dng_bytes, photo, psd_bytes, quadrants

SMALL = ['-n', '4', '-w', '800']
LAYOUT = cs.Layout(4, 800)
KEY = make_key({'a': 1})


@pytest.fixture
def decodes(monkeypatch):
    seen, original = [], cs.load_photo
    monkeypatch.setattr(cs, 'load_photo', lambda path, *a, **k: seen.append(path.name) or original(path, *a, **k))
    return seen


def sheets(folder):
    return {p.name: p.read_bytes() for p in sorted(folder.glob('*.jpg'))}


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob('*')) if p.is_file()}


def session(tmp_path, **kwargs):
    return cs.Session(cache=ThumbnailCache(tmp_path / 'cache', 10_000_000), **kwargs)


def render(paths, s, layout=LAYOUT):
    return cs.select_photo(paths, layout, False, s)


def test_cold_warm_and_bypassed_runs_are_identical(tmp_path, decodes):
    root, cache = tmp_path / 'p', ['--cache-dir', str(tmp_path / 'cache')]
    photo(root / 'a.jpg'); photo(root / 'b.png', 'blue'); (root / 'c.jpg').write_bytes(b'bad'); photo(root / 'c.png')
    formats = 3
    try:
        import psd_tools  # noqa: F401
        import rawpy  # noqa: F401
        (root / 'd.dng').write_bytes(dng_bytes()); (root / 'e.psd').write_bytes(psd_bytes(60, 40)); formats = 5
    except ImportError:
        pass
    before = tree(root)
    assert main([str(root), *SMALL, *cache, '-o', str(tmp_path / 'cold')]) == 0
    assert len(decodes) == formats + 1
    decodes.clear()
    assert main([str(root), *SMALL, *cache, '-o', str(tmp_path / 'warm')]) == 0
    assert decodes == ['c.jpg']  # failures are never cached
    decodes.clear()
    assert main([str(root), *SMALL, *cache, '--no-cache', '-o', str(tmp_path / 'bypassed')]) == 0
    assert main([str(root), *SMALL, '-o', str(tmp_path / 'plain')]) == 0
    assert len(decodes) == 2 * (formats + 1)
    assert sheets(tmp_path / 'cold') == sheets(tmp_path / 'warm') == sheets(tmp_path / 'bypassed') == sheets(
        tmp_path / 'plain')
    for name in ('manifest.csv', 'summary.json'):
        assert (tmp_path / 'cold' / name).read_bytes() == (tmp_path / 'plain' / name).read_bytes()
    assert (tmp_path / 'cold' / 'frameindex.json').read_bytes() == (tmp_path / 'warm' / 'frameindex.json').read_bytes()
    assert tree(root) == before


def test_changed_content_with_preserved_name_size_and_time(tmp_path):
    path = tmp_path / 'a.bmp'; Image.new('RGB', (50, 50), 'red').save(path)
    info = path.stat()
    assert render([path], session(tmp_path))[0].getpixel((0, 0)) == (255, 0, 0)
    Image.new('RGB', (50, 50), 'blue').save(path); os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (info.st_size, info.st_mtime_ns)
    assert render([path], session(tmp_path))[0].getpixel((0, 0)) == (0, 0, 255)


def test_keys_cover_every_rendering_dependency(tmp_path, monkeypatch, decodes):
    path = tmp_path / 'a.jpg'; quadrants((900, 600)).save(path)

    def misses(p=path, layout=LAYOUT, **kwargs):
        decodes.clear(); render([p], session(tmp_path, **kwargs), layout)
        return len(decodes)
    assert (misses(), misses()) == (1, 0)
    assert misses(layout=cs.Layout(4, 1000)) == 1  # tile dimensions
    assert misses(raw_preview=True) == 1  # preview policy
    with monkeypatch.context() as m:
        m.setattr(select, 'environment', lambda kind: {'pillow': 'other'})
        assert misses() == 1  # decoder version
    same_name = tmp_path / 'other' / 'a.jpg'; photo(same_name)
    assert misses(same_name) == 1
    exif = Image.Exif(); exif[274] = 6
    quadrants((900, 600)).save(path, exif=exif)
    assert misses() == 1  # orientation
    assert render([path], session(tmp_path))[2] == (600, 900)
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    quadrants((900, 600)).save(path, icc_profile=lab)
    assert misses() == 1  # colour profile
    twin = tmp_path / 'moved.jpg'; twin.write_bytes(path.read_bytes())
    assert misses(twin) == 0  # content, not location


def test_repaired_preferred_sibling_is_used(tmp_path):
    jpg = tmp_path / 'a.jpg'; jpg.write_bytes(b'broken'); png = photo(tmp_path / 'a.png', 'blue')
    for _ in range(2):
        assert render([jpg, png], session(tmp_path))[1] == png
    photo(jpg)
    assert render([jpg, png], session(tmp_path))[1] == jpg


def test_file_changed_during_decoding_is_not_cached(tmp_path, monkeypatch):
    path, original = photo(tmp_path / 'a.jpg'), cs.load_photo

    def load(p, *args, **kwargs):
        result = original(p, *args, **kwargs)
        photo(p, 'blue', (181, 120))
        return result
    monkeypatch.setattr(cs, 'load_photo', load)
    s = session(tmp_path)
    render([path], s)
    assert s.cache.status()['entries'] == 0


@pytest.mark.parametrize('damage', [lambda b: b[:50], lambda b: b'', lambda b: b[:-1] + b'!', lambda b: b'x' * 200])
def test_damaged_entries_are_ignored_and_replaced(tmp_path, damage, decodes):
    path = photo(tmp_path / 'a.jpg')
    good = render([path], session(tmp_path))[0].tobytes()
    entry, = (tmp_path / 'cache').rglob('*.thumb')
    entry.write_bytes(damage(entry.read_bytes()))
    s = session(tmp_path)
    assert render([path], s)[0].tobytes() == good and len(decodes) == 2
    assert 'damaged cache entry' in s.cache.diagnostics[0]
    render([path], session(tmp_path))
    assert len(decodes) == 2


def test_swapped_entries_are_detected(tmp_path):
    cache = ThumbnailCache(tmp_path / 'c', 10_000_000)
    cache.put(KEY, Image.new('RGB', (5, 5)), {})
    other = make_key({'a': 2})
    target = cache._path(other); target.parent.mkdir(exist_ok=True); target.write_bytes(cache._path(KEY).read_bytes())
    assert cache.get(other) is None and cache.get(KEY) is not None


def test_interrupted_write_leaves_no_entry(tmp_path, monkeypatch):
    cache = ThumbnailCache(tmp_path / 'c', 10_000_000)

    def fail(*args):
        raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(os, 'replace', fail)
        with pytest.raises(KeyboardInterrupt):
            cache.put(KEY, Image.new('RGB', (5, 5)), {})
    assert cache.get(KEY) is None and not [p for p in (tmp_path / 'c' / 'v1').rglob('*') if p.is_file()]


def test_concurrent_readers_writers_and_eviction(tmp_path):
    keys, errors = [make_key({'n': i}) for i in range(8)], []

    def work(seed):
        try:
            cache = ThumbnailCache(tmp_path / 'c', 2_000)
            for i in range(60):
                n = (i * 7 + seed) % 8
                hit = cache.get(keys[n])
                assert hit is None or hit.image.getpixel((0, 0)) == (n, n, n)
                cache.put(keys[n], Image.new('RGB', (20, 20), (n, n, n)), {'n': n})
            errors.extend(cache.diagnostics)
        except BaseException as exc:
            errors.append(exc)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for t in threads: t.start()
    for t in threads: t.join()
    assert not errors


def test_eviction_is_bounded_and_least_recently_used(tmp_path):
    cache = ThumbnailCache(tmp_path / 'c', 10_000_000)
    keys = [make_key({'n': i}) for i in range(5)]
    for i, key in enumerate(keys):
        cache.put(key, Image.new('RGB', (20, 20)), {})
        os.utime(cache._path(key), (i, i))
    assert cache.get(keys[0])  # now the most recent
    size = cache.status()['bytes'] // 5
    assert cache.prune(size * 2 + 5)['removed'] == 3
    assert [cache.get(k) is not None for k in keys] == [True, False, False, False, True]


def test_small_runs_cannot_outgrow_the_limit(tmp_path):
    root = tmp_path / 'p'
    limit = 1_000_000
    for i in range(4):  # each run writes well below the in-run pruning threshold
        photo(root / f'{i}.jpg', (i, i, i))
    cache = ThumbnailCache(tmp_path / 'c', limit)
    filler = Image.frombytes('RGB', (600, 600), os.urandom(600 * 600 * 3))
    cache.put(KEY, filler, {})
    assert main([str(root), *SMALL, '--cache-dir', str(tmp_path / 'c'), '--cache-max-mb', '1']) == 0
    assert cache.status()['bytes'] <= limit


def test_unavailable_cache_degrades_with_a_diagnostic(tmp_path, capsys):
    root = tmp_path / 'p'; photo(root / 'a.jpg')
    foreign = tmp_path / 'documents'; foreign.mkdir(); (foreign / 'thesis.txt').write_text('mine')
    blocked = tmp_path / 'file'; blocked.touch()
    for i, bad in enumerate((foreign, blocked, blocked / 'below')):
        assert main([str(root), *SMALL, '--cache-dir', str(bad), '-o', str(tmp_path / f'o{i}')]) == 0
        assert 'CACHE: disabled' in capsys.readouterr().err
    assert [p.name for p in foreign.iterdir()] == ['thesis.txt']


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores permissions')
def test_read_only_cache_still_renders(tmp_path, capsys):
    root, folder = tmp_path / 'p', tmp_path / 'c'; photo(root / 'a.jpg')
    ThumbnailCache(folder, 1000); (folder / 'v1').chmod(0o500)
    try:
        assert main([str(root), *SMALL, '--cache-dir', str(folder)]) == 0
    finally:
        (folder / 'v1').chmod(0o700)
    assert 'cache write failed' in capsys.readouterr().err


@pytest.mark.parametrize('where', ['p/cache', '.', 'alias/cache', 'proofs/cache'])
def test_cache_inside_photographs_or_output_is_refused(tmp_path, where):
    root = tmp_path / 'p'; photo(root / 'a.jpg'); os.symlink(root, tmp_path / 'alias'); (tmp_path / 'proofs').mkdir()
    argv = [str(root), '-o', str(tmp_path / 'proofs'), '--cache-dir', str(tmp_path / where)]
    assert main(argv) == 1 and main(['batch', *argv]) == 1
    assert [p.name for p in root.iterdir()] == ['a.jpg']


def test_dry_run_creates_no_cache(tmp_path):
    photo(tmp_path / 'p' / 'a.jpg')
    assert main([str(tmp_path / 'p'), '--dry-run', '--cache-dir', str(tmp_path / 'c')]) == 0
    assert not (tmp_path / 'c').exists()


def test_symlinks_cannot_redirect_the_cache(tmp_path):
    root, victim = tmp_path / 'c', tmp_path / 'victim'
    cache = ThumbnailCache(root, 10_000_000); victim.mkdir()
    precious = victim / f'{KEY}.thumb'; precious.write_bytes(b'precious')
    os.symlink(victim, root / 'v1' / KEY[:2])
    cache.put(KEY, Image.new('RGB', (5, 5)), {})
    assert cache.get(KEY) is None and 'symbolic link' in cache.diagnostics[0]
    assert cache.status()['entries'] == 0 and cache.prune(0)['removed'] == 0
    other = 'ff' + KEY[2:]; (root / 'v1' / 'ff').mkdir(exist_ok=True)
    os.symlink(precious, root / 'v1' / 'ff' / f'{other}.thumb')
    assert cache.get(other) is None and cache.prune(0)['removed'] == 0
    assert precious.read_bytes() == b'precious' and len(list(victim.iterdir())) == 1
    os.symlink(root, tmp_path / 'link')
    with pytest.raises(CacheUnavailable):
        ThumbnailCache(tmp_path / 'link', 1)


def test_cache_command_touches_only_owned_entries(tmp_path, capsys):
    root, folder = tmp_path / 'p', tmp_path / 'c'; photo(root / 'a.jpg'); photo(root / 'b.jpg', 'blue')
    out = tmp_path / 'proofs'
    assert main([str(root), *SMALL, '--cache-dir', str(folder), '-o', str(out)]) == 0
    strange = folder / 'v1' / 'notes.txt'; strange.write_text('keep')
    before = tree(root), tree(out)
    capsys.readouterr()
    assert main(['cache', 'status', str(folder)]) == 0 and capsys.readouterr().out.startswith('2 entries')
    assert main(['cache', 'prune', str(folder)]) == 0 and 'Removed 0' in capsys.readouterr().out
    assert main(['cache', 'clear', str(folder)]) == 0 and '0 entries' in capsys.readouterr().out
    assert strange.read_text() == 'keep' and (tree(root), tree(out)) == before
    for bad in (root, out, tmp_path / 'missing'):
        assert main(['cache', 'clear', str(bad)]) == 1
    assert (tree(root), tree(out)) == before and not (tmp_path / 'missing').exists()


def test_missing_source_creates_no_cache(tmp_path):
    for command in ([], ['batch']):
        argv = [*command, str(tmp_path / 'unmounted'), '-o', str(tmp_path / 'o'), '--cache-dir', str(tmp_path / 'c')]
        assert main(argv) == 1
    assert not list(tmp_path.iterdir())
