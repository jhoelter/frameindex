# Working on FrameIndex

FrameIndex makes contact sheet archives of photographs. It runs locally. Never send photographs, metadata or file names to an external service, and never add telemetry or network requests.

## Safety rules

- Sources are read-only. Never delete, move, rename or change photographs, RAW, PSD or PSB files, sidecars or catalogues. Never add a deletion feature. An archive is not permission to remove originals.
- Never overwrite a published archive. Write a new version or use another output folder. Never read output sheets as sources.
- A shared file name is not proof of identity. Report uncertain matches and do not deduplicate more aggressively.
- Do not claim full coverage if files were ignored, folders were excluded, or `INCOMPLETE` is present. Exit code 0 does not mean that every file was included.
- Contact sheets are lossy. Never say that they preserve metadata, resolution or editing latitude.
- Preview pixels never identify or validate an original. Use digests of the original bytes.

## Archiving a project

1. Confirm the exact source folder. Do not scan its parents.
2. Run with `--dry-run`. Review the selection, ignored files and warnings. If camera numbers may repeat, use `--no-cross-folder-match`.
3. Run the conversion. To retry a published archive, choose a new output folder.
4. Check the exit code, that `INCOMPLETE` is absent, the number of sheets, and `shasum -a 256 -c SHA256SUMS`.
5. Look at the first and last sheets, portraits, RAW and Photoshop images. Compare any layer-rendering warning with Photoshop or a trusted JPEG.
6. Report scope, output, counts, failures, ignored files, uncertain matches and anything not checked. The owner decides what to keep.

## Code

- Use uv for everything: `uv sync --locked`, `uv run pytest -q`, `uv run ruff check .`, `uv run mypy`. Install nothing globally.
- `src/frameindex/api.py` is the only supported library interface. It may use `frameindex.core` and nothing else from the application. Update `CONTRACT_VERSION`, `docs/library.md` and `tests/test_api.py` together.
- `contactsheet` remains a permanent name for the command and module. Any arguments the original command accepted must keep their meaning, including abbreviations.
- The default command must keep its selection, appearance and output files. New behaviour that changes any of them is opt-in.
- If decoding, scaling or drawing changes pixels, increase `RENDERER` in `core/environment.py`. Otherwise caches and incremental runs will reuse outdated images.
- Selection prefers JPEG, then Photoshop, RAW and other formats, because an existing JPEG may contain finished edits.
- Test with generated images from `tests/synthetic.py`. Never commit photographs, real metadata or personal paths.
- Say so if something could not be tested. Never invent a result or a lockfile.
