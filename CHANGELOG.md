# Changes

The command and the library are versioned separately. The library contract is `frameindex.api.CONTRACT_VERSION`.

| FrameIndex | Library contract | Python | Pillow | rawpy | psd-tools |
|---|---|---|---|---|---|
| 0.4.0 | 1.0.0 | 3.11 to 3.15 | 10.4 or later | 0.22 or later | 1.10 or later |
| 0.3.1 | 1.0.0 | 3.11 to 3.14 | 10.4 or later | 0.22 or later | 1.10 or later |
| 0.3.0 | 1.0.0 | 3.11 to 3.14 | 10.4 or later | 0.22 or later | 1.10 or later |

These are the declared minimums. Tests run against the versions in `uv.lock`.

## 0.4.0

- Python 3.15 is supported and is the recommended version. Python 3.11 to 3.14 still work.

## 0.3.1

First version for PyPI. The command and the library work as in 0.3.0.

- The README describes installation from PyPI, and its links work outside GitHub.

## 0.3.0

First public version. It continues the `contactsheet` tool, whose command, options, output and Python module still work.

### Added

- `frameindex` command and an installable package. RAW and Photoshop support are optional extras.
- `frameindex batch` archives every project below one root.
- `frameindex review` shows same-named files side by side.
- `frameindex.api`, a small typed library.
- `--raw-preview`, `--cache-dir` and `--incremental`, all off by default.
- Apache License 2.0.

### Changed since contactsheet 0.2

- Pages are written to a staging folder and appear together when the run is finished. An interrupted run leaves only its markers, and the same command can be repeated.
- Sheets are byte-for-byte repeatable. The colour profile no longer contains the time of the run.
- A missing RAW or Photoshop reader is reported before anything is written.
- File names with characters such as `²` no longer stop a run.
- Interrupting a run exits with 130 and a short message.
