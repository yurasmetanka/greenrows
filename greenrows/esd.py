"""The green-menu page (GreenRows.esd), generated from the modules' module.conf files.

Each row is the stock GEM `script` element (de.audi.gem.elements.Script). Key 0x0102 of the `sys` namespace
(SystemAccessor SYSTEM_SHELLEXEC_ENTER_CONSOLE_SCREEN_WITH_PARAM) opens GEM's console screen and runs the file
named by the first word of the string with the other words as parameters, so every row calls the one core
script: /mnt/app/greenrows/greenrows.sh <module> <verb>. Adding a module folder adds its rows.
module.conf format and the module kinds: docs/modules.md.
"""
from __future__ import annotations

import re
from pathlib import Path

CORE = "/mnt/app/greenrows/greenrows.sh"
KINDS = {"switch": (("off", "{label}: off"), ("on", "{label}: on (every boot)"), ("once", "{label}: on till restart")),
         "addon": (("install", "{label}: install"), ("uninstall", "{label}: uninstall")),
         "action": (("run", "{label}"),)}
MAX_LABEL = 40


class EsdError(ValueError):
    pass


def read_conf(path: Path) -> dict[str, str]:
    conf = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            k, _, v = line.partition("=")
            conf[k.strip()] = v.strip()
    return conf


def read_modules(root: Path) -> list[dict[str, str]]:
    """Every modules/<name>/module.conf under root, checked, in page order."""
    mods = []
    for conf in sorted(root.glob("*/module.conf")):
        m = read_conf(conf)
        name = conf.parent.name
        if m.get("name") != name:
            raise EsdError(f"{conf}: name={m.get('name')!r}, folder {name!r}")
        if not re.fullmatch(r"[a-z0-9_]+", name):
            raise EsdError(f"{conf}: module names are lower-case letters, digits, _")
        if name in ("status", "boot", "boot-run", "card", "uninstall"):
            raise EsdError(f"{conf}: {name} is one of greenrows.sh's own actions")
        if m.get("kind") not in KINDS:
            raise EsdError(f"{conf}: kind must be one of {sorted(KINDS)}")
        label = m.get("label", "")
        if not label or '"' in label or len(label) > MAX_LABEL:
            raise EsdError(f"{conf}: label must be 1..{MAX_LABEL} characters without a double quote")
        for verb in m.get("verbs", "").split():
            text = m.get(f"row.{verb}", "")
            if m["kind"] != "action" or not verb.isalpha() or verb != verb.lower():
                raise EsdError(f"{conf}: verbs= are lower-case words, only for kind=action")
            if not text or '"' in text or len(text) > MAX_LABEL or "{" in text or "}" in text:
                raise EsdError(f"{conf}: row.{verb} must be 1..{MAX_LABEL} characters without a double quote or brace")
        try:
            m["order"] = int(m.get("order", ""))
        except ValueError:
            raise EsdError(f"{conf}: order must be a whole number") from None
        mods.append(m)
    return sorted(mods, key=lambda m: (m["order"], m["name"]))


def rows_of(m: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """(verb, label) per page row; an action with verbs= has one row per verb, labelled by row.<verb>="""
    if m["kind"] == "action" and m.get("verbs"):
        return tuple((v, m[f"row.{v}"]) for v in m["verbs"].split())
    return KINDS[m["kind"]]


def row(args: str, label: str) -> str:
    return f'script\n    value sys 1 0x0102 "{CORE} {args}"\n    label "{label}"\n'


def render(mods: list[dict[str, str]]) -> str:
    out = ["# GreenRows (https://github.com/yurasmetanka/greenrows), generated from the modules; do not edit.\n"
           "# Every row runs /mnt/app/greenrows/greenrows.sh with parameters (GEM key 0x0102) and shows its\n"
           "# result on GEM's console screen. States: off / on (every boot) / on till restart (the next MMI restart).\n"
           "screen GreenRows main\n",
           row("status", "greenrows: status")]
    for m in mods:
        for verb, text in rows_of(m):
            out.append(row(f"{m['name']} {verb}", text.format(label=m["label"])))
    out.append(row("uninstall", "uninstall greenrows"))
    return "".join(out)
