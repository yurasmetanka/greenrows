"""Build the card tree: one SD card that installs greenrows on an MHS2 unit and is its log card.

Card layout (build/GREENROWS_CARD/, copied to the card root by `greenrows prepare`):
  dlphi.sh                 the unit's card runner starts it at every insert (SD1 or SD2)
  GREENROWS/VERSION        the build time (seconds since 2026-01-01 UTC): the card installs only when the unit's
                           is missing or lower, so a newer build upgrades and two cards never swap back and forth
  GREENROWS/BUILD          a hash of MANIFEST (shown in install.log, decides nothing)
  GREENROWS/MANIFEST       "<crc32> <size> <path>" of every file under unit/ (checked on the unit with its gzip)
  GREENROWS/MANIFEST.CRC   "<crc32> <size>" of MANIFEST itself: a cut-off or damaged MANIFEST is refused
  GREENROWS/CARD_DIRS      folders `prepare` makes on the card (the modules' card_dirs=)
  GREENROWS/install.sh     install / upgrade, run on the unit
  GREENROWS/rescue.sh      uninstall one add-on from the card, without the HMI
  GREENROWS/unit/          -> /mnt/app/greenrows/: the core, modules/, GreenRows.esd (made from the modules),
                           lsd/ (the known lsd.sh files, when the build had the unit's lsd.sh), pkg/ (add-on packages)
  <seed files>             each module's card-seed/ files (copied to the card only when not there yet)

Modules come from modules/ (bundled), local-modules/ (your own, git-ignored) and every --modules PATH.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import zlib
from pathlib import Path

from . import esd, lsd

HOME = Path(__file__).resolve().parent.parent
VERSION_EPOCH = 1767225600   # 2026-01-01 00:00 UTC: card VERSIONs stay far below 2**31 (pdksh on a 32-bit unit)
CARD_DIR = "GREENROWS_CARD"
TOP = "GREENROWS"
UNIT_FILES = ("greenrows.sh", "lib.sh", "addon.sh", "uninstall-lsd.sh")
CORE_CARD_DIRS = (TOP,)
# computer-side files of a module folder: used by the build, never copied to the unit
BUILD_ONLY = {"build", "lsd.line", "card-seed", "pkg", "pkg-src", "README.md", "tests", "__pycache__", ".DS_Store"}
NAME_OK = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.")


class BuildError(RuntimeError):
    pass


def crc32(path: Path) -> str:
    return "%08x" % (zlib.crc32(path.read_bytes()) & 0xFFFFFFFF)


MODULE_NAME = re.compile(r"[a-z0-9_]+")
RESERVED = {"status", "boot", "boot-run", "card", "uninstall"}   # greenrows.sh's own first words


def build_version() -> int:
    return int(time.time()) - VERSION_EPOCH


def find_modules(paths: list[Path], without: set[str] = frozenset()) -> dict[str, Path]:
    """name -> module folder. Each path is a module folder (has module.conf) or a folder of them."""
    found: dict[str, Path] = {}
    for p in paths:
        if not p.is_dir():
            raise BuildError(f"{p}: no such module folder")
        p = p.resolve()   # module build hooks run with the module folder as cwd: no relative paths past here
        cands = [p] if (p / "module.conf").is_file() else sorted(d for d in p.iterdir() if (d / "module.conf").is_file())
        for m in cands:
            name = esd.read_conf(m / "module.conf").get("name", "")
            if not MODULE_NAME.fullmatch(name):
                raise BuildError(f"{m}/module.conf: name= must be lower-case letters, digits, _")
            if name in RESERVED:
                raise BuildError(f"{m}/module.conf: name={name} is one of greenrows.sh's own actions "
                                 f"({', '.join(sorted(RESERVED))})")
            if name in found and found[name].resolve() != m.resolve():
                raise BuildError(f"two modules named {name}: {found[name]} and {m}")
            found[name] = m
    for name in without:
        if name not in found:
            raise BuildError(f"--without {name}: no such module")
    return {n: m for n, m in sorted(found.items()) if n not in without}


def module_extras(name: str, folder: Path) -> tuple[dict[str, str], str | None, list[str]]:
    """(module.conf, its lsd.sh line or None, its card_dirs), checked."""
    conf = esd.read_conf(folder / "module.conf")
    line = None
    if conf.get("lsd"):
        if conf.get("kind") != "addon":
            raise BuildError(f"{name}: lsd= is for add-on modules only")
        f = folder / "lsd.line"
        if not f.is_file():
            raise BuildError(f"{name}: lsd={conf['lsd']} but no lsd.line file")
        line = f.read_text().strip("\n")
    dirs = conf.get("card_dirs", "").split()
    for d in dirs:
        if not set(d) <= NAME_OK or d.startswith("."):
            raise BuildError(f"{name}: card_dirs: {d!r} is not a plain folder name")
    if conf.get("kind") == "addon" and not conf.get("pkg"):
        raise BuildError(f"{name}: add-on modules need pkg=<package folder>")
    return conf, line, dirs


def run_module_build(name: str, folder: Path, pkg_out: Path, stock_lsd: Path | None) -> None:
    """A module's own `build` script makes its package into pkg_out (computer side)."""
    script = folder / "build"
    pkg_out.mkdir(parents=True)
    env = dict(os.environ, GREENROWS_HOME=str(HOME), GREENROWS_PYTHON=sys.executable, GREENROWS_LSD=str(stock_lsd or ""),
               PYTHONPATH=os.pathsep.join(filter(None, (str(HOME), os.environ.get("PYTHONPATH")))))
    cmd = [str(script), str(pkg_out)] if os.access(script, os.X_OK) else ["/bin/sh", str(script), str(pkg_out)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=folder)
    except OSError as e:
        raise BuildError(f"{name}: its build could not run: {e}") from None
    if r.returncode != 0:
        raise BuildError(f"{name}: its build failed (leave it out with --without {name}):\n"
                         f"{(r.stdout + r.stderr).strip()[-800:]}")
    if not any(pkg_out.iterdir()):
        raise BuildError(f"{name}: its build made an empty package")


def copy_module(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst, ignore=lambda d, names: [n for n in names if n in BUILD_ONLY or n.startswith("._")])


def assemble(out: Path, modules: dict[str, Path], stock_lsd: Path | None, version: int,
             prebuilt: dict[str, Path] | None = None) -> Path:
    """The card tree at out/. prebuilt: module -> a package folder to use instead of running its build."""
    if out.exists() and any(out.iterdir()) and not (out / TOP / "VERSION").is_file():
        raise BuildError(f"{out} exists and is not an earlier card build: not deleting it")
    part = out.with_name(out.name + ".part")   # built here, renamed to out only when complete
    if part.exists():
        shutil.rmtree(part)
    try:
        _assemble(part, modules, stock_lsd, version, prebuilt or {})
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    if out.exists():
        shutil.rmtree(out)
    part.rename(out)
    return out


def _assemble(out: Path, modules: dict[str, Path], stock_lsd: Path | None, version: int,
              prebuilt: dict[str, Path]) -> None:
    unit = out / TOP / "unit"
    (unit / "modules").mkdir(parents=True)
    for f in UNIT_FILES:
        shutil.copyfile(HOME / "unit" / f, unit / f)
    extra_lines: dict[str, str] = {}
    card_dirs = list(CORE_CARD_DIRS)
    for name, folder in modules.items():
        conf, line, dirs = module_extras(name, folder)
        if line is not None:
            if conf["lsd"] in extra_lines:
                raise BuildError(f"{name}: lsd={conf['lsd']} is used by another module too")
            extra_lines[conf["lsd"]] = line
        card_dirs += [d for d in dirs if d not in card_dirs]
        copy_module(folder, unit / "modules" / name)
        if conf.get("kind") == "addon":
            dst = unit / "pkg" / conf["pkg"]
            if dst.exists():
                raise BuildError(f"{name}: pkg={conf['pkg']} is used by another module too")
            if name in prebuilt:
                shutil.copytree(prebuilt[name], dst)
            elif (folder / "build").is_file():
                run_module_build(name, folder, dst, stock_lsd)
            elif (folder / "pkg").is_dir():
                shutil.copytree(folder / "pkg", dst)
            else:
                raise BuildError(f"{name}: an add-on needs a build script or a pkg/ folder")
            if not (dst / "install.sh").is_file() or not (dst / "uninstall.sh").is_file():
                raise BuildError(f"{name}: its package has no install.sh and uninstall.sh")
        seed = folder / "card-seed"
        if seed.is_dir():
            shutil.copytree(seed, out, dirs_exist_ok=True,
                            ignore=lambda d, names: [n for n in names if n == ".DS_Store" or n.startswith("._")])
    if stock_lsd is not None:
        try:
            lsd.write_variants(stock_lsd.read_bytes(), unit / "lsd", extra_lines)
        except lsd.VariantError as e:
            raise BuildError(str(e)) from None
    elif extra_lines:
        print("warning: no --lsd: the add-ons that change lsd.sh will refuse to install", file=sys.stderr)
    try:
        page = esd.render(esd.read_modules(unit / "modules"))
    except esd.EsdError as e:
        raise BuildError(str(e)) from None
    (unit / "GreenRows.esd").write_text(page)
    top = out / TOP
    for f in ("install.sh", "rescue.sh"):
        shutil.copyfile(HOME / "card" / f, top / f)
    shutil.copyfile(HOME / "card/dlphi.sh", out / "dlphi.sh")
    files = sorted(p for p in unit.rglob("*") if p.is_file())
    for p in files:
        if " " in str(p.relative_to(unit)):
            raise BuildError(f"{p}: no spaces in card paths (MANIFEST is read word by word on the unit)")
    manifest = "".join(f"{crc32(p)} {p.stat().st_size} {p.relative_to(unit)}\n" for p in files)
    (top / "MANIFEST").write_text(manifest)
    (top / "BUILD").write_text(hashlib.sha256(manifest.encode()).hexdigest()[:16] + "\n")
    (top / "MANIFEST.CRC").write_text(f"{crc32(top / 'MANIFEST')} {len(manifest.encode())}\n")
    (top / "CARD_DIRS").write_text("".join(f"{d}\n" for d in card_dirs))
    (top / "VERSION").write_text(f"{version}\n")


def default_module_paths() -> list[Path]:
    paths = [HOME / "modules"]
    if (HOME / "local-modules").is_dir():
        paths.append(HOME / "local-modules")
    return paths


def build(out_root: Path, extra_paths: list[Path], without: set[str], stock_lsd: Path | None) -> tuple[Path, int, list[str]]:
    mods = find_modules(default_module_paths() + extra_paths, without)
    version = build_version()
    card = assemble(out_root.resolve() / CARD_DIR, mods, stock_lsd.resolve() if stock_lsd else None, version)
    return card, version, list(mods)
