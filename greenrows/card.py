"""Put the card build on an SD card, and collect what the unit wrote to it.

prepare: copies build/GREENROWS_CARD/ (dlphi.sh, GREENROWS/, seed files) to the card root, checks every file
         against GREENROWS/MANIFEST and makes the folders in GREENROWS/CARD_DIRS. The card must be empty (FAT32,
         nothing but what the OS adds) or one of ours: then the scripts are replaced; logs, runs and the seed
         files you edited stay. A card with anything else on it is refused.
collect: copies MHS2_AUDIT/runN (each run's RESULT, its raw/ files checked against the unit's own listing),
         MHS2_LOG/runN (ticks -> cpu.csv, sloginfo heartbeats -> heartbeat.csv), the other card folders the
         modules use, and GREENROWS/*.log into one folder, and writes collect-report.txt. Never copies WIFI/
         (it holds the hotspot password).
"""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

TOP = "GREENROWS"
AUDIT_DIR = "MHS2_AUDIT"
LOG_DIR = "MHS2_LOG"
PRIVATE_DIRS = ("WIFI",)   # never collected
# What macOS (or Windows) leaves on a fresh card; anything else means the card is not empty.
OS_LITTER = {".Spotlight-V100", ".fseventsd", ".Trashes", ".TemporaryItems", "System Volume Information",
             ".DS_Store", ".metadata_never_index",
             "WMPInfo.xml"}   # the MMI itself writes this to cards it reads
MIB = 1 << 20
PART = re.compile(r"\.part\d+$")


class CardError(Exception):
    pass


def apple_double(_d: str, names: list[str]) -> list[str]:
    """copytree ignore: macOS's \"._<name>\" xattr files on FAT cards."""
    return [n for n in names if n.startswith("._")]


def card_entries(card: Path) -> list[str]:
    return sorted(p.name for p in card.iterdir() if p.name not in OS_LITTER and not p.name.startswith("._"))


def fat32_note(card: Path) -> str | None:
    """None when the card is FAT32 (or we can't tell off macOS), else a warning."""
    if sys.platform != "darwin" or not shutil.which("diskutil"):
        return None
    out = subprocess.run(["diskutil", "info", str(card)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "File System Personality" in line or "Type (Bundle)" in line:
            if "FAT32" in line or "msdos" in line:
                return None
            return f"not FAT32 ({line.split(':', 1)[1].strip()}); format it FAT32 (MS-DOS) first"
    return None


def crc_size(path: Path) -> str:
    data = path.read_bytes()
    return "%08x %d" % (zlib.crc32(data) & 0xFFFFFFFF, len(data))


def check_card_copy(card: Path) -> list[str]:
    """Files under the card's GREENROWS/unit/ that are missing or differ from GREENROWS/MANIFEST."""
    unit = card / TOP / "unit"
    bad = []
    for line in (card / TOP / "MANIFEST").read_text().splitlines():
        crc, size, rel = line.split(None, 2)
        f = unit / rel
        if not f.is_file() or crc_size(f) != f"{crc} {size}":
            bad.append(rel)
    return bad


def card_dirs(build: Path) -> list[str]:
    f = build / TOP / "CARD_DIRS"
    return f.read_text().split() if f.is_file() else [TOP]


def prepare(card: Path, src: Path, check_fs: bool = True) -> list[str]:
    if not card.is_dir():
        raise CardError(f"{card} is not a mounted card")
    if not (src / TOP / "MANIFEST").is_file() or not (src / "dlphi.sh").is_file():
        raise CardError(f"no card build at {src}: run `greenrows build` first")
    seeds = [e for e in card_entries(src) if e not in ("dlphi.sh", TOP)]
    dirs = card_dirs(src)
    ours = {"dlphi.sh", TOP, *dirs, *seeds}
    entries = card_entries(card)
    left = [e for e in entries if e not in ours]
    if left:
        raise CardError(f"{card} is not empty and not a greenrows card ({', '.join(left[:6])}); use an empty "
                        "FAT32 card (or move those files off it first)")
    if entries and not set(entries) & {"dlphi.sh", TOP}:
        raise CardError(f"{card} holds {', '.join(entries[:6])} but no card scripts: not a greenrows card")
    note = fat32_note(card) if check_fs else None
    if note:
        raise CardError(f"{card}: {note}")
    updating = bool(entries)
    top = card / TOP
    # the unit's logs on the card stay (install.log, rescue logs); NO_INSTALL goes: preparing = install again
    keep = {p.name: p.read_bytes() for p in top.glob("*.log")} if top.is_dir() else {}
    if top.exists():
        shutil.rmtree(top)
    shutil.copytree(src / TOP, top)
    for name, data in keep.items():
        (top / name).write_bytes(data)
    (card / "dlphi.sh").write_bytes((src / "dlphi.sh").read_bytes())
    for s in seeds:   # seed files: only what is not on the card yet (you may have edited them)
        for f in sorted((src / s).rglob("*")) if (src / s).is_dir() else [src / s]:
            dst = card / f.relative_to(src)
            if f.is_dir():
                dst.mkdir(parents=True, exist_ok=True)
            elif not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
    # macOS keeps xattrs on FAT as AppleDouble "._<name>" files: ours, drop them
    for p in [card / "._dlphi.sh", *top.rglob("._*")]:
        p.unlink(missing_ok=True)
    for d in dirs:
        (card / d).mkdir(exist_ok=True)
    bad = check_card_copy(card)
    if bad:
        raise CardError(f"the copy on {card} differs from the build: {', '.join(bad[:6])}; prepare again "
                        "(or try another card)")
    os.sync()
    version = (top / "VERSION").read_text().strip()
    return [f"{'updated' if updating else 'made'} the greenrows card on {card}: version {version}, "
            f"{len(list((top / 'unit').rglob('*')))} files checked; {', '.join(dirs)} ready",
            "next: pull the card (it is synced; no eject needed). In the car: MMI up, card into SD1 or SD2; the "
            "first insert installs greenrows (GREENROWS/install.log on the card says DONE); then green menu -> "
            "GreenRows"]


def zip_card(src: Path, out: Path) -> list[str]:
    """The card as a zip: what prepare puts on an empty card (folders included), to unzip onto one."""
    with tempfile.TemporaryDirectory(prefix="greenrows-zip") as tmp:
        prepare(Path(tmp), src, check_fs=False)
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name(out.name + ".part")
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(Path(tmp).rglob("*")):
                z.write(p, p.relative_to(tmp).as_posix() + ("/" if p.is_dir() else ""))
        part.replace(out)
        n = sum(1 for p in Path(tmp).rglob("*") if p.is_file())
    version = (src / TOP / "VERSION").read_text().strip()
    return [f"{out}: greenrows {version}, {n} files",
            "copy everything inside it onto the root of an empty FAT32 card (dlphi.sh at the top), then into the car"]


# ---- collect ----

def verify_run(run: Path) -> list[str]:
    """Problems with one audit runN dir: unfinished, files that differ from the unit's listing, odd NOR sizes."""
    problems = []
    listing = run / "txt" / "raw_listing.txt"
    if not listing.is_file():
        problems.append(f"{run.name}: no txt/raw_listing.txt (the run did not get to its last step)")
    else:
        problems += [f"{run.name}: {p}" for p in check_listing(run / "raw", listing.read_text(errors="replace"))]
    for name in ("mmx_fs0.bin", "rcc_fs0.bin"):
        f = run / "raw" / "nor" / name
        if not f.is_file():
            problems.append(f"{run.name}: no NOR dump {name}")
            continue
        size = f.stat().st_size
        if size < 8 * MIB or size & (size - 1):
            problems.append(f"{run.name}: {name} is {size} bytes, expected a power of two >= 8 MiB")
    return problems


LS_FILE = re.compile(r"^-\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+\w{3}\s+\d+\s+[\d:]+\s(.+)$")


def check_listing(raw: Path, listing: str) -> list[str]:
    """raw/ on the computer against the unit's `ls -lR raw` (sizes; the unit has no cksum): what is missing,
    a different size, or not listed. NAME.partN files (an interrupted copy) are skipped on both sides. Names are
    compared without case: FAT keeps 8.3-fitting names upper case, and the unit and the computer may show either."""
    want: dict[str, int] = {}
    where = None
    for line in listing.splitlines():
        if line.endswith(":") and "/raw" in line:
            where = line[:-1].split("/raw", 1)[1].strip("/")
            continue
        m = LS_FILE.match(line)
        if m and where is not None and not PART.search(m.group(2)):
            want[f"{where}/{m.group(2)}".lstrip("/")] = int(m.group(1))
    have = {f.relative_to(raw).as_posix().lower(): f for f in (raw.rglob("*") if raw.is_dir() else [])
            if f.is_file() and not PART.search(f.name)}
    problems = []
    for rel, size in sorted(want.items()):
        f = have.get(rel.lower())
        if f is None:
            problems.append(f"missing on the computer: raw/{rel}")
        elif f.stat().st_size != size:
            problems.append(f"size differs (unit {size}, computer {f.stat().st_size}): raw/{rel}")
    listed = {r.lower() for r in want}
    problems += [f"not in the unit's listing: raw/{f.relative_to(raw).as_posix()}"
                 for k, f in sorted(have.items()) if k not in listed]
    return problems


def summary(run: Path) -> list[str]:
    log = run / "audit.log"
    lines = log.read_text(errors="replace").splitlines() if log.is_file() else []
    missing = [ln for ln in lines if ln.startswith(("missing", "FAILED", "PARTIAL", "REFUSED"))]
    keys = [ln for ln in lines if ln.startswith(("tools missing", "status:"))]
    for name in ("apupdate_info", "apupdatelight_info"):
        t = run / "txt" / f"{name}.txt"
        if t.is_file():
            keys += [ln.strip() for ln in t.read_text(errors="replace").splitlines()
                     if any(k in ln for k in ("STDF", "variant", "Variant", "region", "Region"))][:6]
    v = run / "raw" / "versions" / "mmx_app_version_info.txt"
    if v.is_file():
        keys += [ln.strip() for ln in v.read_text(errors="replace").splitlines()
                 if ln.split("=")[0].strip() in ("Region", "Variant", "HMI", "Project", "OEM")]
    raw = run / "raw"
    parts = sorted(p for p in raw.rglob("*") if PART.search(p.name)
                   and not any(PART.search(q.name) for q in p.relative_to(raw).parents if q.name)) if raw.is_dir() else []
    finished = (run / "steps" / "finished").is_file()
    return ([f"{run.name}: {len(lines)} log lines (all attempts), finished: {'yes' if finished else 'NO'}"]
            + [f"  {k}" for k in keys] + [f"  {m}" for m in missing]
            + [f"  not a complete copy (interrupted or failed attempt): {p.relative_to(run)}" for p in parts])


def run_dirs(top: Path) -> list[Path]:
    return sorted((p for p in top.iterdir() if p.is_dir() and p.name.startswith("run")),
                  key=lambda p: int(p.name[3:]) if p.name[3:].isdigit() else 0)


def collect_audit(src: Path, dest: Path) -> tuple[list[str], list[str]]:
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=apple_double)
    runs = run_dirs(dest)
    report = [f"{AUDIT_DIR}: {len(runs)} run(s)"]
    problems: list[str] = []
    for run in runs:
        result = run / "RESULT"
        report.append(f"  {run.name}: {result.read_text().strip()}" if result.is_file()
                      else f"  {run.name}: no RESULT: the audit did not finish (run it again from the page)")
        report += [f"  {ln}" for ln in summary(run)]
        problems += verify_run(run)
    return report, problems


PS_ROW = re.compile(r"^\s*(\d+)\s+\S+\s+(\d+):(\d\d):(\d\d)\s+(\S.*?)\s*$")
HB_ROW = re.compile(r"^(\w{3} \d\d \d\d:\d\d:\d\d)\s.*\bHB: T=(\w+), CPU=(\d+)%, Free mem=(\d+)MB")


def tick_number(p: Path) -> int:
    return int(p.stem[1:]) if p.stem[1:].isdigit() else -1


def parse_ticks(run: Path) -> list[tuple[int, int, str, int]]:
    """(tick, pid, command, cumulative CPU seconds) from ticks/tN.txt (`ps -Ae` on the MMX)."""
    rows = []
    for t in sorted((run / "ticks").glob("t*.txt"), key=tick_number):
        n = tick_number(t)
        for line in t.read_text(errors="replace").splitlines():
            m = PS_ROW.match(line)
            if m:
                cpu = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4))
                rows.append((n, int(m.group(1)), m.group(5), cpu))
    return rows


def parse_heartbeats(run: Path) -> list[tuple[str, str, int, int]]:
    """(slog time, T, CPU %, free MB), de-duplicated across the overlapping sloginfo copies."""
    seen: dict[tuple[str, str], tuple[str, str, int, int]] = {}
    priv = run / "raw" / "private"
    for f in sorted(priv.glob("slog_*.txt")) if priv.is_dir() else []:
        for line in f.read_text(errors="replace").splitlines():
            m = HB_ROW.match(line)
            if m:
                seen[(m.group(1), m.group(2))] = (m.group(1), m.group(2), int(m.group(3)), int(m.group(4)))
    return sorted(seen.values())


def csv_text(header: tuple, rows: list[tuple]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def busiest(rows: list[tuple[int, int, str, int]], top: int = 5) -> tuple[int, int, list[tuple[int, str]]]:
    """(first tick, last tick, [(CPU seconds used, command)]) for processes (pid + name) alive at both ticks."""
    first = min(r[0] for r in rows)
    last = max(r[0] for r in rows)
    at = {t: {(p, c): s for tt, p, c, s in rows if tt == t} for t in (first, last)}
    both = [(at[last][k] - at[first][k], k[1]) for k in at[first].keys() & at[last].keys()]
    return first, last, sorted(both, reverse=True)[:top]


def log_run_summary(run: Path) -> list[str]:
    csv_path = run / "ticks.csv"
    ticks = max(0, len(csv_path.read_text(errors="replace").splitlines()) - 1) if csv_path.is_file() else 0
    end = run / "END"
    rows = parse_ticks(run)
    (run / "cpu.csv").write_text(csv_text(("tick", "pid", "command", "cpu_s"), rows))
    hbs = parse_heartbeats(run)
    (run / "heartbeat.csv").write_text(csv_text(("slog_time", "t", "cpu_pct", "free_mb"), hbs))
    out = [f"{run.name}: {ticks} ticks, " + (end.read_text().strip() if end.is_file() else "no END (card pulled mid-run)")]
    if rows:
        first, last, busy = busiest(rows)
        out.append(f"  MMX CPU seconds, tick {first} -> {last}: " + ", ".join(f"{c} {d}" for d, c in busy))
    out.append(f"  heartbeats: {len(hbs)}" + (f", CPU {min(h[2] for h in hbs)}-{max(h[2] for h in hbs)}%, "
                                               f"free {min(h[3] for h in hbs)}-{max(h[3] for h in hbs)} MB" if hbs else ""))
    log = run / "log.log"
    for ln in log.read_text(errors="replace").splitlines() if log.is_file() else []:
        if ln.startswith(("tools missing", "missing", "FAILED", "REFUSED")) or (ln.startswith("rc=") and not ln.startswith("rc=0")):
            out.append(f"  {ln}")
    return out


def log_run_problems(run: Path) -> list[str]:
    log = run / "log.log"
    lines = log.read_text(errors="replace").splitlines() if log.is_file() else []
    problems = [f"{run.name}: {ln}" for ln in lines if ln.startswith(("FAILED", "REFUSED"))]
    if any((run / "ticks").glob("t*.txt")) and not parse_ticks(run):
        problems.append(f"{run.name}: ticks/ has files but no `ps -Ae` row parsed (format differs?); cpu.csv is empty")
    return problems


def collect_log(src: Path, dest: Path) -> tuple[list[str], list[str]]:
    shutil.copytree(src, dest, dirs_exist_ok=True, ignore=apple_double)
    runs = run_dirs(dest)
    report = [f"{LOG_DIR}: {len(runs)} run(s)" + (f"; FULL: {(dest / 'FULL').read_text().strip()}"
                                                   if (dest / "FULL").is_file() else "")]
    problems: list[str] = []
    for run in runs:
        report += log_run_summary(run)
        problems += log_run_problems(run)
    return report, problems


def other_dirs(card: Path) -> list[str]:
    """Card folders the modules write to (CARD_DIRS) other than the ones collect reads itself."""
    names = card_dirs(card)
    return [d for d in names if d not in (TOP, AUDIT_DIR, LOG_DIR, *PRIVATE_DIRS)
            and (card / d).is_dir() and card_entries(card / d)]


def collect(card: Path, dest: Path) -> tuple[list[str], list[str]]:
    """Copy everything the unit wrote on the card into dest and check it."""
    logs = sorted((card / TOP).glob("*.log")) if (card / TOP).is_dir() else []
    parts = [d for d in (AUDIT_DIR, LOG_DIR) if (card / d).is_dir() and run_dirs(card / d)]
    others = other_dirs(card)
    if not parts and not others and not logs:
        raise CardError(f"{card} has nothing from the unit yet (no runs in {AUDIT_DIR}/ or {LOG_DIR}/, no "
                        f"{TOP}/*.log)")
    if dest.exists() and any(dest.iterdir()):
        raise CardError(f"{dest} already exists and is not empty; pass --dest")
    dest.mkdir(parents=True, exist_ok=True)
    report: list[str] = [f"copied from {card} -> {dest}"]
    problems: list[str] = []
    if AUDIT_DIR in parts:
        r, p = collect_audit(card / AUDIT_DIR, dest / AUDIT_DIR)
        report += r
        problems += p
    if LOG_DIR in parts:
        r, p = collect_log(card / LOG_DIR, dest / LOG_DIR)
        report += r
        problems += p
    for d in others:
        shutil.copytree(card / d, dest / d, dirs_exist_ok=True,
                        ignore=apple_double)
        report.append(f"{d}/: {len(card_entries(card / d))} entries copied")
    if logs:
        (dest / TOP).mkdir()
        for f in logs:
            shutil.copy2(f, dest / TOP / f.name)
            lines = f.read_text(errors="replace").splitlines()
            report.append(f"{TOP}/{f.name}: " + next((ln for ln in reversed(lines) if ln.startswith(
                ("DONE", "REFUSED", "FAILED", "rc="))), lines[-1] if lines else "empty"))
            problems += [f"{TOP}/{f.name}: {ln}" for ln in lines if ln.startswith(("REFUSED", "FAILED"))]
    report += ["problems:"] + [f"  {p}" for p in problems] if problems else ["no problems found"]
    (dest / "collect-report.txt").write_text("\n".join(report) + "\n")
    return report, problems
