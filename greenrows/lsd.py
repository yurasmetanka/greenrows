"""The known contents of lsd.sh: the unit's file plus any of our lines, every combination.

lsd.sh (/mnt/app/eso/hmi/lsd/lsd.sh) starts the HMI's Java VM at every MMI start. greenrows adds one line to it
(the boot hook), and an add-on module may add one more (module.conf `lsd=<key>` + its `lsd.line` file). The
scripts on the unit never edit text: they compare the unit's lsd.sh with these prebuilt files (size + CRC-32)
and replace it with another one of them, written next to it, checked, then renamed over it. An lsd.sh that
matches none of them is "unknown" and stays as it is.

Lines and where they go:
  the boot hook (key "gr")    right before the anchor line below; backgrounded, so it never delays the HMI
  each add-on line (its key)  right after the anchor, in key order

File names: lsd.sh.orig (the unit's own), lsd.sh.<keys joined by "-">, "gr" first, the others sorted:
  lsd.sh.gr, lsd.sh.demo, lsd.sh.gr-demo, ...
"""
from __future__ import annotations

import itertools
import re
from pathlib import Path

ANCHOR = 'VMOPTIONS="$VMOPTIONS -Dde.audi.tghu.traceConfig=$BASE_DIR/lsd/traceConfig.properties"'
CORE = "gr"
# Not during a software update (swdl). Acts only while greenrows is installed; "&" so it never blocks.
CORE_LINE = ('[ "$RUN_MODE" != swdl ] && [ -x /mnt/app/greenrows/greenrows.sh ] && '
             '/mnt/app/greenrows/greenrows.sh boot </dev/null >/dev/null 2>&1 &')
KEY = re.compile(r"[a-z0-9]{1,16}")


class VariantError(ValueError):
    pass


def check_lines(extra: dict[str, str]) -> None:
    for key, line in extra.items():
        if key == CORE or not KEY.fullmatch(key):
            raise VariantError(f"lsd.sh line key {key!r}: 1..16 lower-case letters or digits, not {CORE!r}")
        if not line.strip() or "\n" in line or "\r" in line:
            raise VariantError(f"lsd.sh line {key!r} must be one non-empty line")


def check_stock(stock: str, extra: dict[str, str] | None = None) -> None:
    """The unit's lsd.sh as greenrows found it: the anchor once, none of our lines in it yet."""
    lines = {CORE: CORE_LINE, **(extra or {})}
    rows = stock.split("\n")
    for key, line in lines.items():
        if line in rows or (key == CORE and "/mnt/app/greenrows" in stock):
            raise VariantError(f"lsd.sh already has our {key!r} line: give the lsd.sh from before any install")
    hits = rows.count(ANCHOR)
    if hits != 1:
        raise VariantError(f"lsd.sh: anchor line found {hits} times, expected once: {ANCHOR}")


def name_of(keys: frozenset[str] | set[str]) -> str:
    if not keys:
        return "lsd.sh.orig"
    return "lsd.sh." + "-".join(([CORE] if CORE in keys else []) + sorted(set(keys) - {CORE}))


def variant(stock: str, keys: frozenset[str] | set[str], extra: dict[str, str] | None = None) -> str:
    """stock lsd.sh (text; the unit's file is LF) with the lines named by `keys` at their places."""
    extra = extra or {}
    check_lines(extra)
    check_stock(stock, extra)
    unknown = set(keys) - {CORE} - set(extra)
    if unknown:
        raise VariantError(f"unknown lsd.sh line(s): {sorted(unknown)}")
    rows = stock.split("\n")
    i = rows.index(ANCHOR)
    before = [CORE_LINE] if CORE in keys else []
    after = [extra[k] for k in sorted(set(keys) - {CORE})]
    return "\n".join(rows[:i] + before + [rows[i]] + after + rows[i + 1:])


def table(stock: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """file name -> contents, for every combination of the boot hook and the extra lines."""
    keys = [CORE, *sorted(extra or {})]
    return {name_of(set(c)): variant(stock, set(c), extra)
            for n in range(len(keys) + 1) for c in itertools.combinations(keys, n)}


def write_variants(stock: bytes, out: Path, extra: dict[str, str] | None = None) -> list[str]:
    """Every lsd.sh file into `out` (bytes as latin-1: no newline translation). Returns their names."""
    out.mkdir(parents=True, exist_ok=True)
    names = []
    for name, text in table(stock.decode("latin-1"), extra).items():
        (out / name).write_bytes(text.encode("latin-1"))
        names.append(name)
    return names
