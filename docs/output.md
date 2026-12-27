# What an archive contains

| File | Content |
|---|---|
| `ContactSheet-001.jpg` and so on | Sheets in sRGB, with the file name under each image |
| `manifest.csv` | One row per photograph: position, file shown, dimensions, status, versions and warnings |
| `ignored.csv` | Files and folders that were not used, with the reason |
| `matching-warnings.txt` | Uncertain or cross-folder matches |
| `summary.json`, `summary.txt` | Counts, settings and sizes |
| `SHA256SUMS` | Checksums of all files above |
| `.contactsheet-archive` | Marks the folder so that later scans skip it |
| `INCOMPLETE` | Present until a run has finished without failures |
| `frameindex.json` | How each image was decoded and what each page depends on. Written by batch and by the preview, cache and incremental options |

Check an archive with:

```sh
cd ContactSheets
shasum -a 256 -c SHA256SUMS     # on Linux: sha256sum -c SHA256SUMS
```

Checksums detect damage. They do not prove who made an archive.

## Completion

Pages are written to a private `.staging` folder and moved into place together at the end. If a run is interrupted, the output holds only the two marker files and the same command can be repeated. If a photograph cannot be decoded, the sheets are published with `DECODE FAILED` in its place, `INCOMPLETE` stays, and the exit code is 1.

A folder that already contains published files is never overwritten.

## manifest.csv

`sheet`, `position`, `source`, `source_type`, `decoded_width`, `decoded_height`, `thumbnail_width`, `thumbnail_height`, `status`, `candidates_json`, `warnings_json`

`source_type` is `JPEG`, `PSD`, `RAW developed`, `RAW embedded preview`, `Other` or `FAILED`. RAW files are usually developed at half size, and `decoded_width` shows that size.

`summary.json` contains the absolute source path. Check it before you share an archive.

## Batch output

Source folders are mirrored below the output folder, and each archive sits in a folder called `ContactSheets`:

```text
/proofs/ContactSheets/                      files directly in the root
/proofs/2020/wedding/ContactSheets/         first version
/proofs/2020/wedding/ContactSheets-2/       after a change
/proofs/ContactSheets-Batch/run-001/        status.json and inventory.csv
```

`inventory.csv` lists every file once as `grouped`, `skipped` or `error`. A skipped folder is one entry, and its contents are not listed. `status.json` gives the result for each project.

Folder names that would collide on a case-insensitive disk, or that some systems reserve, get a short suffix such as `Trip~1a2b3c4d`.

## Repeatability

The same files, options and software versions give identical sheets. `frameindex.json` also records source modification times in batch mode.
