"""greenrows command line: build the card, put it on an SD card, collect what the unit wrote.

    python3 -m greenrows build [--modules PATH ...] [--without NAME ...] [--out DIR]
    python3 -m greenrows prepare /Volumes/CARD [--build DIR]
    python3 -m greenrows zip [--build DIR] [--out FILE]
    python3 -m greenrows collect /Volumes/CARD [--dest DIR]
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import build, card

DEFAULT_OUT = build.HOME / "build"


def cmd_build(a: argparse.Namespace) -> int:
    try:
        out, version, mods = build.build(a.out, a.modules, set(a.without))
    except build.BuildError as e:
        print(f"build stopped: {e}", file=sys.stderr)
        return 1
    print(f"greenrows {version}: {out} (modules: {', '.join(mods) or 'none'})")
    print("next: python3 -m greenrows prepare /Volumes/<card>")
    return 0


def cmd_prepare(a: argparse.Namespace) -> int:
    try:
        print("\n".join(card.prepare(a.card, a.build)))
    except card.CardError as e:
        print(f"prepare: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_zip(a: argparse.Namespace) -> int:
    try:
        print("\n".join(card.zip_card(a.build, a.out)))
    except card.CardError as e:
        print(f"zip: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_collect(a: argparse.Namespace) -> int:
    dest = a.dest or Path.cwd() / f"greenrows-card-{dt.date.today().isoformat()}"
    try:
        report, problems = card.collect(a.card, dest)
    except card.CardError as e:
        print(f"collect: {e}", file=sys.stderr)
        return 2
    print("\n".join(report))
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="greenrows", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the card tree")
    b.add_argument("--modules", type=Path, action="append", default=[],
                   help="a module folder, or a folder of them (repeatable)")
    b.add_argument("--without", action="append", default=[], help="leave a module out (repeatable)")
    b.add_argument("--out", type=Path, default=DEFAULT_OUT)
    b.set_defaults(func=cmd_build)
    p = sub.add_parser("prepare", help="put the card build on an SD card (empty FAT32, or a greenrows card)")
    p.add_argument("card", type=Path)
    p.add_argument("--build", type=Path, default=DEFAULT_OUT / build.CARD_DIR)
    p.set_defaults(func=cmd_prepare)
    z = sub.add_parser("zip", help="the card build as a zip, to unzip onto an empty card")
    z.add_argument("--build", type=Path, default=DEFAULT_OUT / build.CARD_DIR)
    z.add_argument("--out", type=Path, default=DEFAULT_OUT / "greenrows-card.zip")
    z.set_defaults(func=cmd_zip)
    c = sub.add_parser("collect", help="copy and check what the unit wrote on the card")
    c.add_argument("card", type=Path)
    c.add_argument("--dest", type=Path)
    c.set_defaults(func=cmd_collect)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
