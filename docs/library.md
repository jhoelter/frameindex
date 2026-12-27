# Python library

`frameindex.api` is the only supported import, apart from the older `contactsheet` module. Everything else may change without notice. The interface has its own version, `api.CONTRACT_VERSION`, which follows [SemVer](https://semver.org/).

```python
from frameindex import api

for entry in api.iter_media("/photos"):
    if entry.status is not api.EntryStatus.OK:
        print("not read:", entry.relative_path, entry.reason)
        continue
    digest = api.digest_file(entry.path)
    if entry.kind.decodable:
        try:
            with api.decode_preview(entry.path, max_edge=512) as preview:
                print(digest, entry.relative_path, preview.image.size, preview.decoder)
        except api.FrameIndexError as error:
            print(digest, entry.relative_path, "no preview:", error)
```

## Functions

### `iter_media(root, *, recursive=True) -> Iterator[MediaEntry]`

Yields every file below `root`, one entry per occurrence. Sidecars, hidden files and unknown types are included. Nothing is grouped or filtered.

- Order is stable. A folder's own files come first in natural name order, then its subfolders.
- Symbolic links are reported and never followed.
- Unreadable files and folders are yielded as `UNREADABLE`, and the scan continues.
- If `root` itself cannot be read, `OSError` is raised at the call, before iteration.

`MediaEntry` has `path`, `relative_path`, `kind`, `status`, `size`, `mtime_ns` and `reason`. `kind` is judged by extension: `JPEG`, `PHOTOSHOP`, `RAW`, `RASTER`, `SIDECAR` or `UNKNOWN`. `status` is `OK`, `UNREADABLE`, `SYMLINK` or `SPECIAL`.

### `probe(path) -> ProbeResult`

Reads dimensions and similar facts without decoding pixels. `width` and `height` are as displayed, after rotation. `captured_at` is the unmodified EXIF text, which carries no time zone, and is not read from RAW or Photoshop files.

`status` is `OK`, `UNSUPPORTED`, `MISSING_CODEC` or `INVALID`, with the reason in `error`. Only filesystem problems raise `OSError`.

### `decode_preview(path, *, max_edge) -> Preview`

Decodes exactly this file to an sRGB Pillow image that fits in `max_edge` and is never enlarged. If it fails, it raises. It never falls back to another file.

The caller owns `Preview.image` and should close it or use `with`. The pixels remain valid after the source file is gone. `decoded_size` is the size before scaling. `decoder` is `pillow`, `raw-developed`, `psd-composite` or `psd-layers`. `warnings` lists anything approximate.

### `thumbnail(path, *, max_edge) -> Thumbnail`

The same as an encoded JPEG: `data`, `width`, `height`, `decoder`, `warnings` and `media_type`. It holds no open resources.

### `digest_file(path, *, algorithm="sha256") -> str`

Lowercase hex digest of the original bytes, read as a stream. Raises `ValueError` for an unavailable algorithm and `SourceChangedError` if the file changes while it is read.

## Errors

| Exception | Meaning |
|---|---|
| `OSError` | The file could not be read. `SourceChangedError` is a subclass |
| `UnsupportedFormatError` | Not a format FrameIndex decodes |
| `MissingCodecError` | Supported, but an extra is not installed. A subclass of the above |
| `DecodeError` | The file was read but is damaged or unsupported by the decoder |

All except `OSError` derive from `FrameIndexError`.

## Identity

Preview pixels are for looking at. They depend on software versions and camera settings, so they never show that two originals are the same or intact. Use `digest_file` for that.

The functions keep no shared state and make no network requests.
