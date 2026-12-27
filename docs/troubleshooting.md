# Formats, limits and troubleshooting

## Formats

| Format | Notes |
|---|---|
| JPEG | EXIF rotation and embedded colour profiles are applied |
| PSD, PSB | Uses the merged image Photoshop saves with "Maximize Compatibility". Without it, layers are rendered approximately and a warning is recorded |
| RAW | Depends on LibRaw. Developed with camera white balance and automatic brightness. Lightroom and XMP edits are not applied |
| TIFF, PNG, BMP, WebP | First image only. 16-bit greyscale and floating-point files can look too bright |

HEIC, AVIF, JPEG XL, video and sidecar files are not read. They are listed in `ignored.csv`.

A listed RAW extension does not mean that every camera is supported. Test some of your own files first.

## Embedded RAW previews

`--raw-preview` uses the camera's JPEG only if it is complete, large enough for the sheet, not cropped differently, and its rotation is certain. Otherwise the RAW is developed as usual, and the reason is recorded in `frameindex.json`.

The camera's JPEG has its own picture style, sharpening and noise reduction. Colour and brightness can therefore differ from a developed RAW. A preview in Adobe RGB without an embedded profile will look slightly dull.

## Common messages

| Message | What to do |
|---|---|
| `support is not installed` | Install the extra it names, for example `frameindex[raw]` |
| `Output already exists and is not empty` | Choose another folder with `-o`, or use `--incremental` |
| `Batch output must be separate from the source` | Choose an output outside the photographs |
| `Another run is writing to` | Wait for the other run to finish |
| `Incomplete directory scan` | A folder could not be read. Fix its permissions and run again |
| `CACHE: disabled` | The run continues without the cache. Check the folder named in the message |
| `The archive is incomplete` or an `INCOMPLETE` file | Look for `FAILED` in `manifest.csv` |

## The command does something unexpected

An old alias or another package may hide it. This shows every match without changing anything:

```sh
type -a frameindex contactsheet
frameindex --version
```

An unrelated project on PyPI is also called `contactsheet`. Do not install both in one environment, because each provides a module and a command with that name.

## Speed and memory

Pages are produced one at a time, so memory does not grow with the number of pages. Very large PSB and RAW files still need memory for one image at a time.

Results from `tools/benchmark.py` with 80 JPEG and 20 generated DNG files of 3000×2000 pixels, on an Apple M5 Max with Python 3.14:

| Case | Seconds | Files decoded | Pages rendered |
|---|---:|---:|---:|
| Default | 3.5 | 100 | 25 |
| Empty cache | 4.1 | 100 | 25 |
| Filled cache | 0.9 | 0 | 25 |
| Incremental, nothing changed | 0.3 | 0 | 0 |
| Incremental, one file edited | 0.6 | 4 | 1 |

Peak memory was 135 MB for 10 pages and 138 MB for 100. `--raw-preview` made no difference here because the generated DNG files are trivial to develop. Its effect on real camera files has not been measured.

Your own results will differ, mostly with file size and disk speed.
