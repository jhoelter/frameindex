"""Command line interface shared by ``frameindex`` and ``contactsheet``."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from frameindex import __version__
from frameindex.archive import run
from frameindex.batch import run_batch
from frameindex.core.cache import ThumbnailCache
from frameindex.review import run_review

DESCRIPTION = 'FrameIndex: create non-destructive, JPEG-first photo contact sheet archives (including PSD and RAW).'
EPILOG = ('Also available: "batch ROOT --output DIR" archives every project below ROOT; "review ROOT --output DIR" '
          'compares same-named files side by side; "cache status|prune|clear DIR" manages thumbnails. '
          'Each has its own --help.')
LEGACY_LONG = ('--per-page', '--width', '--columns', '--quality', '--output', '--no-cross-folder-match',
               '--no-recursive', '--full-raw', '--dry-run', '--help')


def _layout_options(p):
    p.add_argument('-n', '--per-page', type=int, default=48, help='Maximum photos per sheet')
    p.add_argument('-w', '--width', type=int, default=2656, help='Sheet width in pixels')
    p.add_argument('-c', '--columns', type=int, help='Override automatic columns')
    p.add_argument('-q', '--quality', type=int, default=90, help='JPEG quality 1–100')


def _render_options(p):
    p.add_argument('--full-raw', action='store_true', help='Force full-resolution RAW development')
    p.add_argument('--raw-preview', action='store_true',
                   help="Use the camera's embedded JPEG when it is large enough; colours may differ from development")
    p.add_argument('--cache-dir', metavar='DIR', help='Keep rendered thumbnails here for later runs (relative to here)')
    p.add_argument('--cache-max-mb', type=int, default=1000, metavar='MB', help='Evict old thumbnails beyond this size')
    p.add_argument('--no-cache', action='store_true', help='Ignore --cache-dir for this run')
    p.add_argument('--incremental', action='store_true',
                   help='Reuse verified pages of the previous archive and write a new version beside it')
    p.add_argument('--plan-only', action='store_true', help='With --incremental: show what would be rendered')
    p.add_argument('--dry-run', action='store_true', help='Print plan without writing or decoding photos')


def parser(cls=argparse.ArgumentParser):
    p = cls(description=DESCRIPTION, epilog=EPILOG, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument('directory', nargs='?', default='.', help='Photo project directory')
    _layout_options(p)
    p.add_argument('-o', '--output', default='ContactSheets', help='Relative to source, or absolute path')
    p.add_argument('--no-cross-folder-match', action='store_true', help='Match stems only in same folder')
    p.add_argument('--no-recursive', action='store_true', help='Only scan source directory')
    _render_options(p)
    p.add_argument('--prior', metavar='DIR', help='With --incremental: reuse pages of this archive instead')
    p.add_argument('--version', action='version', version=f'FrameIndex {__version__}')
    return p


def batch_parser(prog):
    p = argparse.ArgumentParser(prog=f'{prog} batch', allow_abbrev=False,
                                description='Archive every photo project below one root, without changing the sources.',
                                formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    p.add_argument('root', help='Directory to scan recursively')
    p.add_argument('-o', '--output', required=True, help='Separate directory for all archives (relative to here)')
    p.add_argument('--group-by', choices=['folder', 'depth', 'tree'], default='folder',
                   help='One series per folder, per folder at --depth, or one for the whole tree')
    p.add_argument('--depth', type=int, help='Directory levels below the root that define a project')
    p.add_argument('--project', action='append', default=[], metavar='DIR',
                   help='Treat this directory, relative to the root, as one project (repeatable)')
    p.add_argument('--project-marker', metavar='NAME', help='Treat any directory containing this file as one project')
    p.add_argument('--exclude', action='append', default=[], metavar='GLOB',
                   help='Skip matching names or root-relative paths (repeatable)')
    _layout_options(p)
    p.add_argument('--no-cross-folder-match', action='store_true', help='Never pair names across folders')
    _render_options(p)
    return p


def review_parser(prog):
    p = argparse.ArgumentParser(prog=f'{prog} review', allow_abbrev=False,
                                description='Show every same-named candidate side by side for manual comparison.')
    p.add_argument('root', help='Directory to scan recursively')
    p.add_argument('-o', '--output', required=True, help='New directory outside the source (relative to here)')
    p.add_argument('--annotations', metavar='CSV',
                   help='Extra facts to print: columns path, role, date, owner, source, evidence')
    p.add_argument('--exclude', action='append', default=[], metavar='GLOB', help='Skip matching names or paths')
    p.add_argument('--columns', type=int, choices=range(2, 9), default=4, help='Candidates per row (default: 4)')
    p.add_argument('--all', action='store_true', help='Include files without a same-named candidate')
    return p


def cache_parser(prog):
    p = argparse.ArgumentParser(prog=f'{prog} cache', allow_abbrev=False,
                                description='Inspect or shrink a thumbnail cache. Only FrameIndex entries are touched.')
    p.add_argument('action', choices=['status', 'prune', 'clear'])
    p.add_argument('cache_dir', metavar='DIR')
    p.add_argument('--max-mb', type=int, default=1000, help='Size to prune to (default: 1000)')
    return p


def run_cache(args):
    if args.max_mb < 0:
        raise ValueError('--max-mb cannot be negative')
    cache = ThumbnailCache(Path(args.cache_dir).expanduser().resolve(), args.max_mb * 1_000_000, create=False)
    if args.action != 'status':
        result = cache.prune(0 if args.action == 'clear' else None)
        print(f"Removed {result['removed']} entries, {result['freed_bytes']} bytes")
    print('{entries} entries, {bytes} bytes'.format(**cache.status()))
    for message in cache.diagnostics:
        print(f'CACHE: {message}', file=sys.stderr)
    return 1 if cache.diagnostics else 0


SUBCOMMANDS = {'batch': (batch_parser, run_batch), 'review': (review_parser, run_review),
               'cache': (cache_parser, run_cache)}


class _Unparsable(Exception):
    pass


class _Trial(argparse.ArgumentParser):
    def error(self, message):
        raise _Unparsable(message)


def _is_subcommand(argv):
    """An argument list the original command accepted keeps its meaning, even for a directory named ``batch``."""
    if not argv or argv[0] not in SUBCOMMANDS or '--version' in argv:
        return False
    if '-h' in argv or '--help' in argv:
        return True
    try:
        parser(_Trial).parse_args(argv)
    except _Unparsable:
        return True
    return False


def _expand_legacy(argv):
    """Resolve abbreviations against the original options only, so newer options cannot make them ambiguous."""
    known = {o for a in parser()._actions for o in a.option_strings}
    out: list[str] = []
    for i, arg in enumerate(argv):
        if arg == '--':
            return out + argv[i:]
        name, eq, value = arg.partition('=')
        if name.startswith('--') and name not in known:
            matches = [o for o in LEGACY_LONG if o.startswith(name)]
            arg = matches[0] + eq + value if len(matches) == 1 else arg
        out.append(arg)
    return out


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if getattr(stream, 'errors', None) == 'strict' and hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')  # undecodable file names must not abort a run
    argv = _expand_legacy(list(sys.argv[1:] if argv is None else argv))
    if _is_subcommand(argv):
        build, action = SUBCOMMANDS[argv[0]]
        args = build(parser().prog).parse_args(argv[1:])
    else:
        args, action = parser().parse_args(argv), run
    try:
        return action(args)
    except (OSError, ValueError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        if action is run and args.directory in SUBCOMMANDS and not Path(args.directory).exists():
            print(f'For the {args.directory} command see: {parser().prog} {args.directory} --help', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Interrupted: archive incomplete. Keep all originals.', file=sys.stderr)
        return 130
