# FrameIndex

FrameIndex turns folders of photographs into contact sheets with a checkable record of what is on them. It works offline, reads your originals and never changes them.

![A contact sheet made from generated images](https://raw.githubusercontent.com/jhoelter/frameindex/main/docs/example-sheet.jpg)

Each sheet is a labelled JPEG. Beside the sheets, FrameIndex writes a manifest of every photograph, a list of ignored files, warnings about uncertain matches, and SHA-256 checksums.

Contact sheets are not a backup. They lose resolution, metadata and editing latitude. Keep your originals.

## Install

FrameIndex needs Python 3.11 to 3.15 on macOS or Linux. Install it with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install --python 3.15 'frameindex[all]'
```

uv downloads Python 3.15 if you do not have it.

To use it as a library, run `uv add frameindex` in your project.

| Install | Reads |
|---|---|
| `frameindex` | JPEG, TIFF, PNG, BMP, WebP |
| `frameindex[raw]` | adds camera RAW through rawpy and LibRaw |
| `frameindex[psd]` | adds Photoshop PSD and PSB through psd-tools |
| `frameindex[all]` | everything above |

If a project needs a reader that is not installed, FrameIndex says which one and stops before writing.

## Quick start

```sh
cd '/photos/2020/wedding'
frameindex . --dry-run     # show the plan, write nothing
frameindex .               # write ./ContactSheets
```

`contactsheet` is the same command under its original name. It is permanently supported, so `contactsheet . --dry-run` works too, as does `import contactsheet`.

To archive a whole library, give one root and a separate output folder:

```sh
frameindex batch /photos --output /proofs --dry-run
frameindex batch /photos --output /proofs
frameindex batch /photos --output /proofs-by-shoot --group-by depth --depth 2
```

To try it without your own photographs:

```sh
git clone https://github.com/jhoelter/frameindex.git
cd frameindex
uv run python examples/make_demo.py demo
uv run frameindex demo/project --dry-run
uv run frameindex demo/project -n 12 -w 1600
```

## Common layouts

| Use | Options | Grid | Largest image |
|---|---|---|---|
| Default | `-n 48 -w 2656 -q 90` | 8×6 | 320×240 |
| Medium | `-n 24 -w 3200 -q 90` | 6×4 | 519×389 |
| Large | `-n 12 -w 4000 -q 95` | 4×3 | 982×736 |
| Detailed | `-n 6 -w 6000 -q 95` | 3×2 | 1972×1479 |
| Four up | `-n 4 -w 4000 -q 95` | 2×2 | 1982×1486 |

Images are never cropped or enlarged.

## Faster reruns

These options are off by default:

- `--incremental` reuses verified pages of the previous archive and writes a new version beside it.
- `--cache-dir DIR` keeps rendered thumbnails for later runs.
- `--raw-preview` uses the JPEG your camera stored inside a RAW file. Its colours can differ from a developed RAW.

## Before you delete anything

A successful run means the selected files were decoded and the sheets were checksummed. It does not mean every file was included. Look at every sheet, read `ignored.csv` and `matching-warnings.txt`, and confirm that you have an independent backup you have tested. FrameIndex has no option to delete sources.

## Documentation

- [Commands](https://github.com/jhoelter/frameindex/blob/main/docs/cli.md)
- [What an archive contains](https://github.com/jhoelter/frameindex/blob/main/docs/output.md)
- [Python library](https://github.com/jhoelter/frameindex/blob/main/docs/library.md)
- [Formats, limits and troubleshooting](https://github.com/jhoelter/frameindex/blob/main/docs/troubleshooting.md)
- [Changes](https://github.com/jhoelter/frameindex/blob/main/CHANGELOG.md)
- [Third-party software](https://github.com/jhoelter/frameindex/blob/main/THIRD_PARTY_NOTICES.md)

## Development

```sh
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run mypy
```

All test images are generated. Please never add photographs to this repository.

## Licence

Copyright 2026 Jérémie Hoelter. FrameIndex is available under the [Apache License 2.0](https://github.com/jhoelter/frameindex/blob/main/LICENSE). Packages it depends on have [their own licences](https://github.com/jhoelter/frameindex/blob/main/THIRD_PARTY_NOTICES.md).
