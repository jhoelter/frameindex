"""Executable contract for frameindex.api."""
import hashlib
import io
import os
import subprocess
import sys

import pytest
from PIL import Image

from frameindex import api
from synthetic import corners, dng_bytes, photo, psd_bytes, quadrants


def test_enumeration_keeps_every_occurrence(tmp_path):
    photo(tmp_path / 'IMG_01.JPG'); photo(tmp_path / 'sub' / 'IMG_01.jpg')
    for name in ('img_01.CR2', 'IMG_01.PSD', 'IMG_01.XMP', 'notes.txt', '.DS_Store', 'IMG_2.jpg', 'IMG_10.jpg'):
        (tmp_path / name).write_bytes(b'x')
    os.symlink(tmp_path / 'IMG_01.JPG', tmp_path / 'link.jpg'); os.symlink(tmp_path, tmp_path / 'loop')
    entries = list(api.iter_media(tmp_path))
    got = {e.relative_path: (str(e.kind), str(e.status)) for e in entries}
    assert got == {'.DS_Store': ('unknown', 'ok'), 'IMG_01.JPG': ('jpeg', 'ok'), 'IMG_01.PSD': ('photoshop', 'ok'),
                   'IMG_01.XMP': ('sidecar', 'ok'), 'img_01.CR2': ('raw', 'ok'), 'IMG_2.jpg': ('jpeg', 'ok'),
                   'IMG_10.jpg': ('jpeg', 'ok'), 'link.jpg': ('jpeg', 'symlink'), 'loop': ('unknown', 'symlink'),
                   'notes.txt': ('unknown', 'ok'), 'sub/IMG_01.jpg': ('jpeg', 'ok')}
    names = [e.relative_path for e in entries]
    assert names.index('IMG_2.jpg') < names.index('IMG_10.jpg') < names.index('sub/IMG_01.jpg')
    assert names == [e.relative_path for e in api.iter_media(str(tmp_path))]
    assert not any('/' in e.relative_path for e in api.iter_media(tmp_path, recursive=False))
    first = next(e for e in entries if e.relative_path == 'notes.txt')
    assert first.size == 1 and first.mtime_ns == first.path.stat().st_mtime_ns


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores permissions')
def test_unreadable_entries_are_reported(tmp_path):
    locked, secret = tmp_path / 'locked', photo(tmp_path / 'secret.jpg')
    locked.mkdir(); photo(tmp_path / 'z' / 'after.jpg')
    locked.chmod(0); secret.chmod(0)
    try:
        got = {e.relative_path: e.status for e in api.iter_media(tmp_path)}
        with pytest.raises(OSError):
            api.iter_media(locked)  # raised immediately, before iteration
    finally:
        locked.chmod(0o700); secret.chmod(0o600)
    assert got == {'secret.jpg': 'unreadable', 'locked': 'unreadable', 'z/after.jpg': 'ok'}


def test_root_errors_are_immediate(tmp_path):
    with pytest.raises(FileNotFoundError):
        api.iter_media(tmp_path / 'missing')
    with pytest.raises(NotADirectoryError):
        api.iter_media(photo(tmp_path / 'a.jpg'))


def test_probe(tmp_path):
    exif = Image.Exif(); exif[274] = 6; exif.get_ifd(0x8769)[36867] = '2020:01:02 03:04:05'
    path = tmp_path / 'a.jpg'; quadrants((120, 80)).save(path, exif=exif)
    r = api.probe(path)
    assert (r.status, r.format, r.width, r.height, r.orientation, r.captured_at) == (
        'ok', 'JPEG', 80, 120, 6, '2020:01:02 03:04:05')
    (tmp_path / 'bad.jpg').write_bytes(b'bad'); (tmp_path / 'x.xmp').write_bytes(b'<x/>'); (tmp_path / 'c.heic').touch()
    assert api.probe(tmp_path / 'bad.jpg').status == 'invalid'
    assert api.probe(tmp_path / 'x.xmp').status == 'unsupported'
    assert api.probe(tmp_path / 'c.heic').status == 'unsupported'
    with pytest.raises(FileNotFoundError):
        api.probe(tmp_path / 'none.jpg')


def test_photoshop(tmp_path):
    pytest.importorskip('psd_tools')
    path = tmp_path / 'p.psd'; path.write_bytes(psd_bytes(60, 40))
    assert (api.probe(path).format, api.probe(path).width, api.probe(path).height) == ('PSD', 60, 40)
    with api.decode_preview(path, max_edge=30) as p:
        assert (p.image.size, p.decoded_size, p.decoder) == ((30, 20), (60, 40), 'psd-composite')


def test_raw(tmp_path):
    pytest.importorskip('rawpy')
    path = tmp_path / 'r.dng'; path.write_bytes(dng_bytes(orientation=6))
    r = api.probe(path)
    assert (r.format, r.width, r.height, r.orientation) == ('RAW', 480, 640, 6)
    with api.decode_preview(path, max_edge=320) as p:
        assert (p.decoder, p.decoded_size, p.image.size) == ('raw-developed', (240, 320), (240, 320))
    with api.decode_preview(path, max_edge=500) as p:  # half resolution would be too small
        assert (p.decoded_size, p.image.size) == ((480, 640), (375, 500))


def test_preview_is_oriented_bounded_and_owned(tmp_path):
    exif = Image.Exif(); exif[274] = 6
    path = tmp_path / 'a.jpg'; quadrants((120, 80)).save(path, exif=exif, quality=95)
    with api.decode_preview(path, max_edge=1000) as p:
        assert p.image.size == (80, 120) and p.image.mode == 'RGB'  # never enlarged
        path.unlink()
        assert corners(p.image) == ['blue', 'red', 'white', 'lime']  # pixels outlive the file
    with pytest.raises(ValueError):
        api.decode_preview(path, max_edge=0)


def test_failed_jpeg_never_uses_its_sibling(tmp_path):
    (tmp_path / 'a.jpg').write_bytes(b'broken'); (tmp_path / 'a.dng').write_bytes(dng_bytes())
    photo(tmp_path / 'a.png')
    with pytest.raises(api.DecodeError):
        api.decode_preview(tmp_path / 'a.jpg', max_edge=100)
    with pytest.raises(api.DecodeError):
        api.thumbnail(tmp_path / 'a.jpg', max_edge=100)


def test_decode_failure_types(tmp_path):
    (tmp_path / 'a.mov').touch()
    with pytest.raises(api.UnsupportedFormatError):
        api.decode_preview(tmp_path / 'a.mov', max_edge=10)
    with pytest.raises(FileNotFoundError):
        api.decode_preview(tmp_path / 'none.jpg', max_edge=10)


def test_thumbnail_is_an_srgb_jpeg(tmp_path):
    t = api.thumbnail(photo(tmp_path / 'a.png'), max_edge=60)
    assert (t.width, t.height, t.media_type, t.decoder) == (60, 40, 'image/jpeg', 'pillow')
    with Image.open(io.BytesIO(t.data)) as img:
        assert img.format == 'JPEG' and img.size == (60, 40) and img.info['icc_profile']
    assert t == api.thumbnail(tmp_path / 'a.png', max_edge=60)  # deterministic bytes


def test_digest_file(tmp_path):
    path = tmp_path / 'a.bin'; path.write_bytes(b'abc' * 100_000)
    assert api.digest_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()
    assert api.digest_file(path, algorithm='md5') == hashlib.md5(path.read_bytes()).hexdigest()
    for bad in ('nope', 'shake_128'):
        with pytest.raises(ValueError):
            api.digest_file(path, algorithm=bad)


def test_missing_optional_codec_is_explicit(tmp_path, monkeypatch):
    import importlib.util
    find = importlib.util.find_spec
    monkeypatch.delitem(sys.modules, 'rawpy', raising=False)
    monkeypatch.setattr(importlib.util, 'find_spec', lambda n, *a: None if n == 'rawpy' else find(n, *a))
    path = tmp_path / 'r.dng'; path.write_bytes(dng_bytes())
    with pytest.raises(api.MissingCodecError, match=r'frameindex\[raw\]'):
        api.decode_preview(path, max_edge=10)
    assert api.probe(path).status == 'missing-codec'
    from frameindex.cli import main
    assert main([str(tmp_path)]) == 1 and not (tmp_path / 'ContactSheets').exists()


def test_library_never_loads_the_application():
    code = ("import sys, frameindex.api; bad = [m for m in sys.modules if m.startswith('frameindex.') and m not in "
            "('frameindex.api', 'frameindex.core') and not m.startswith('frameindex.core.')]; "
            "bad += [m for m in ('rawpy', 'psd_tools', 'numpy', 'argparse') if m in sys.modules]; print(bad)")
    r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
    assert r.stdout.strip() == '[]'


def test_public_names():
    assert api.CONTRACT_VERSION == '1.0.0'
    assert {'iter_media', 'probe', 'decode_preview', 'thumbnail', 'digest_file'} <= set(api.__all__)
