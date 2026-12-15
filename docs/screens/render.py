#!/usr/bin/env python3
"""Draw the README pictures without a car: there is no emulator for the MHS2's green menu.

- page.svg: the GreenRows page as a sketch of the green menu, its rows read from the page the build generates
  (tests/expected_page.esd, the bundled modules);
- status.svg: GEM's console after the `greenrows: status` row, with the text the real greenrows.sh prints on
  the fake unit of tests/ (telnet on till restart, drive log on, boot hook in).

Both are sketches, not photos, and say so. tests/test_screens.py fails when a checked-in picture is not what
this script draws now, so a page or status change shows up here too.

    python3 docs/screens/render.py          # rewrite docs/screens/*.svg
"""
from __future__ import annotations

import re
import sys
import tempfile
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W = 800
FONT = "font-family=\"DejaVu Sans Mono, Menlo, Consolas, monospace\""
BG, FG, DIM, SEL, ACCENT = "#0b0d0e", "#e6e9ea", "#8a9296", "#1f3b2a", "#5fd38d"
NOTE = "sketch drawn from the generated page, not a photo"


def labels(esd_text: str) -> list[str]:
    return re.findall(r'^\s*label "(.*)"$', esd_text, re.M)


def frame(title: str, body: list[str], note: str, H: int) -> str:
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="{escape(title)}: {escape(note)}">',
        f'<rect width="{W}" height="{H}" rx="14" fill="{BG}"/>',
        f'<rect x="0" y="0" width="{W}" height="44" rx="14" fill="#15191b"/>',
        f'<rect x="0" y="30" width="{W}" height="14" fill="#15191b"/>',
        f'<text x="20" y="29" {FONT} font-size="17" fill="{ACCENT}">{escape(title)}</text>',
        *body,
        f'<text x="{W - 16}" y="{H - 12}" {FONT} font-size="11" fill="{DIM}" text-anchor="end" '
        f'font-style="italic">{escape(note)}</text>',
        "</svg>", ""])


def page_svg(esd_text: str, selected: int = 3) -> str:
    rows = labels(esd_text)
    top, step = 58, 30
    body = []
    for i, lb in enumerate(rows):
        y = top + i * step
        if i == selected:
            body.append(f'<rect x="12" y="{y - 4}" width="{W - 24}" height="{step - 4}" rx="4" fill="{SEL}" '
                        f'stroke="{ACCENT}" stroke-width="1"/>')
        body.append(f'<text x="28" y="{y + 16}" {FONT} font-size="16" fill="{FG}">{escape(lb)}</text>')
    return frame("GreenRows", body, NOTE, top + len(rows) * step + 36)


def wrap(line: str, width: int) -> list[str]:
    return [line[i:i + width] for i in range(0, len(line), width)] or [""]


def status_svg(lines: list[str]) -> str:
    body = [f'<text x="20" y="72" {FONT} font-size="14" fill="{DIM}">$ greenrows.sh status</text>']
    y = 100
    for ln in lines:
        for part in wrap(ln, 84):
            body.append(f'<text x="20" y="{y}" {FONT} font-size="14" fill="{FG}">{escape(part)}</text>')
            y += 24
    return frame("GreenRows - console", body, "real greenrows.sh output on the test suite's fake unit, not a photo",
                 y + 20)


def status_lines() -> list[str]:
    """What `status` prints on the fake unit with the boot hook in, telnet on till restart, drive log on."""
    sys.path.insert(0, str(ROOT / "tests"))
    import fakeunit
    from test_wifi import FAKE_PC, profile
    with tempfile.TemporaryDirectory(prefix="grshot") as tmp:
        unit = Path(tmp)
        lib = (ROOT / "unit/lib.sh").read_text()
        boot = re.search(r"^LSD_LINE='(.*)'$", lib, re.M).group(1)
        lsd = fakeunit.STOCK_LSD.replace(fakeunit.LSD_ANCHOR, boot + "\n" + fakeunit.LSD_ANCHOR, 1)
        fakeunit.make_unit(unit, lsd=lsd, cards={"sdb0": 1000})
        fakeunit.install_tree(unit)
        fakeunit.set_writable(unit / "mnt/app", True)
        fakeunit.put(unit, "mnt/app/eso/bin/apps/pc", FAKE_PC, exe=True)
        fakeunit.set_writable(unit / "mnt/app", False)
        fakeunit.put(unit, "fakestate/pc.0x3F57B91D:2", profile())
        try:
            for args in (["telnet", "once"], ["drivelog", "on"]):
                fakeunit.run_gr(unit, args)
            out = fakeunit.run_gr(unit, ["status"]).stdout
        finally:
            fakeunit.run_gr(unit, ["drivelog", "off"])
    # the drive logger may or may not have ticked once yet when status reads it: the picture shows it before
    return [re.sub(r" tick \d+$", "", ln.replace(str(unit), "")) for ln in out.splitlines()]


def pictures() -> dict[str, str]:
    return {"page.svg": page_svg((ROOT / "tests/expected_page.esd").read_text()),
            "status.svg": status_svg(status_lines())}


def main() -> int:
    for name, svg in pictures().items():
        (HERE / name).write_text(svg)
        print(HERE / name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
