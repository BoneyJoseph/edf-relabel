"""Command line.

    edf-relabel copy SOURCE.edf TARGET [TARGET ...] [--include-held] [--dry-run]
    edf-relabel restore TARGET [TARGET ...]
    edf-relabel clear-backups TARGET [TARGET ...]

TARGET may be EDF/BDF files or folders (subfolders included unless
--no-subfolders). Exit code 0 when every target ended up with the source's
names (or nothing needed doing), 1 otherwise.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import APP_NAME, __version__, core


def _targets(args) -> list[Path]:
    return core.find_edfs([Path(p) for p in args.targets], recursive=not args.no_subfolders)


def cmd_copy(args) -> int:
    try:
        src = core.read_header(Path(args.source))
    except (OSError, core.EdfError) as e:
        print(f"source: {e}")
        return 1
    if core.looks_default(src.channel_labels):
        print("source: its channel names look like default names (C1, C2, ...)")
        return 1
    ok = True
    for t in _targets(args):
        if core.same_file(t, src.path):
            continue
        try:
            chk = core.compare(src, core.read_header(t))
        except (OSError, core.EdfError) as e:
            print(f"{t}: unreadable: {e}")
            ok = False
            continue
        if chk.status == core.MATCHES:
            print(f"{t}: names already match")
            continue
        if chk.status == core.MISMATCH:
            print(f"{t}: not changed: {'; '.join(chk.problems)}")
            ok = False
            continue
        if chk.status == core.HELD and not args.include_held:
            print(f"{t}: held back (use --include-held): {'; '.join(chk.cautions)}")
            ok = False
            continue
        for n in chk.notes:
            print(f"{t}: note: {n}")
        if args.dry_run:
            print(f"{t}: would change {chk.changes} names")
            continue
        try:
            core.copy_names(src, t)
            print(f"{t}: {chk.changes} names copied (backup: {core.backup_path(t).name})")
        except core.EdfError as e:
            print(f"{t}: failed: {e}")
            ok = False
    return 0 if ok else 1


def cmd_restore(args) -> int:
    ok = True
    for t in _targets(args):
        if not core.backup_path(t).exists():
            continue
        try:
            core.restore(t)
            print(f"{t}: original names restored")
        except core.EdfError as e:
            print(f"{t}: failed: {e}")
            ok = False
    return 0 if ok else 1


def cmd_clear(args) -> int:
    ok = True
    for t in _targets(args):
        try:
            if core.clear_backup(t):
                print(f"{t}: backup deleted")
        except core.EdfError as e:
            print(f"{t}: failed: {e}")
            ok = False
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="edf-relabel", description=APP_NAME)
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("copy", help="copy channel names from SOURCE onto TARGETs")
    c.add_argument("source")
    c.add_argument("targets", nargs="+")
    c.add_argument("--include-held", action="store_true",
                   help="also change targets that already have their own names")
    c.add_argument("--dry-run", action="store_true")
    c.set_defaults(func=cmd_copy)
    for name, func, text in (("restore", cmd_restore, "put the original names back"),
                             ("clear-backups", cmd_clear, "delete the header backups")):
        s = sub.add_parser(name, help=text)
        s.add_argument("targets", nargs="+")
        s.set_defaults(func=func)
    for s in sub.choices.values():
        s.add_argument("--no-subfolders", action="store_true")
    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
