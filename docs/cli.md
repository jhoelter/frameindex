# Commands

`frameindex` and `contactsheet` are the same program with the same options and output.

## One project

```sh
frameindex [DIRECTORY] [options]
```

`DIRECTORY` defaults to the current folder. Subfolders are included and form one series.

| Option | Meaning |
|---|---|
| `-n`, `--per-page` | Most photographs on a sheet (48) |
| `-w`, `--width` | Sheet width in pixels (2656) |
| `-c`, `--columns` | Override the automatic grid |
| `-q`, `--quality` | JPEG quality, 1 to 100 (90) |
| `-o`, `--output` | Output folder, relative to `DIRECTORY` or absolute (`ContactSheets`) |
| `--dry-run` | Print the plan. Nothing is written or decoded |
| `--no-recursive` | Use only the files directly in `DIRECTORY` |
| `--no-cross-folder-match` | Never treat files in different folders as one photograph |
| `--full-raw` | Develop RAW at full resolution |
| `--raw-preview` | Prefer the camera's embedded JPEG |
| `--cache-dir`, `--cache-max-mb`, `--no-cache` | Thumbnail cache, its size limit (1000), and a bypass |
| `--incremental`, `--plan-only`, `--prior DIR` | Reuse pages of an earlier archive |

### Which file is shown

Files with the same name, ignoring case and extension, are treated as versions of one photograph. The sheet shows JPEG first, then Photoshop, RAW, and other formats. If that file cannot be decoded, the next version is used and the failure is recorded.

Files in different folders are paired only if exactly two folders hold that name and their formats do not overlap, for example `JPEG/IMG_1.jpg` and `RAW/IMG_1.CR2`. Every such pair is listed for review. A shared name does not prove that two files are the same photograph. If your cameras reuse numbers, add `--no-cross-folder-match`.

Photographs are ordered by path, with numbers in natural order. They are not ordered by capture time.

## Many projects

```sh
frameindex batch ROOT --output DIR [options]
```

Batch finds every folder with photographs below `ROOT` and gives each its own archive. `DIR` is relative to the current folder and must be separate from `ROOT`.

| Option | Meaning |
|---|---|
| `--group-by folder` | One series for each folder's own files (default) |
| `--group-by depth --depth N` | One series for each folder N levels below `ROOT`, including everything beneath it. Files above that level get a series per folder |
| `--group-by tree` | One series for the whole tree |
| `--project DIR` | Treat this folder, relative to `ROOT`, as one project. Repeatable |
| `--project-marker NAME` | Treat every folder that contains a file called `NAME` as one project |
| `--exclude GLOB` | Skip matching names or paths. Repeatable |

The layout, RAW, cache and incremental options work as above. `--prior` is not needed because each project finds its own earlier archive.

Files are paired across folders only inside a `depth` or `--project` group. `folder` and `tree` never do this, because equal names in unrelated folders say nothing.

Batch skips earlier archives, hidden files, symbolic links, Photos, Lightroom and Capture One libraries, and system folders. Every skipped path is listed.

If one project fails, the others continue and the command exits with 1. Run the same command again to finish. Completed projects whose files and settings are unchanged are kept. Anything else is written as a new version, such as `ContactSheets-2`, and the old one stays.

### A folder called "batch"

Any command line the original program accepted keeps its meaning. `contactsheet batch` still processes a folder named `batch`. The same applies to `review` and `cache`.

## Compare same-named files

```sh
frameindex review ROOT --output DIR [--annotations facts.csv] [--all]
```

This shows every file with a shared name side by side, with a stable ID, dimensions, date and digest. A failed preview is marked and is never replaced by a sibling. The optional CSV has a `path` column and any of `role`, `date`, `owner`, `source` and `evidence`.

## Reuse earlier work

```sh
frameindex . --incremental               # first run records what each page depends on
frameindex . --incremental --plan-only   # later: what would be rendered, and why
frameindex . --incremental               # writes ContactSheets-2 if anything changed
```

Every original is read and hashed on each run. A page is reused only if its photographs, names, contents, layout, caption, font and software versions are all unchanged and the earlier page still matches its checksum. If the earlier archive cannot be trusted, everything is rendered. Earlier archives are never modified. If nothing changed, nothing is written.

Adding or removing one photograph changes the total printed on every sheet, so all pages are rendered. The cache makes that quick.

## Manage the cache

```sh
frameindex cache status DIR
frameindex cache prune DIR --max-mb 500
frameindex cache clear DIR
```

The cache must be outside your photographs and archives. It holds small copies of your images, so treat it as private. Only files FrameIndex created are removed. A damaged or unusable cache is reported and ignored. You can delete the folder at any time.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Finished. Review is still required |
| 1 | Error, failed photograph, or incomplete batch |
| 2 | Invalid arguments |
| 130 | Interrupted |

## Run from a checkout

This keeps your current folder and passes all arguments on:

```sh
uv run --project /absolute/path/to/frameindex contactsheet . --dry-run
```

`uv run python contactsheet.py` also works from inside the checkout. To use a shorter name, you can add an alias to your own shell configuration:

```sh
alias contactsheet='uv run --project /absolute/path/to/frameindex contactsheet'
```
