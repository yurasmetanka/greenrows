"""A fake MHS2 MMX tree for the offline tests.

The unit scripts prefix every unit path with $R (GREENROWS_ROOT), so a temp folder stands in for the MMX:
  $R/mnt/app/...            the app partition (made read-only; the fake mount -uw / -ur toggles its write bits)
  $R/mnt/app/armle/...      wc, gzip (the host's), gawk (tests/qnx_gawk_sim.py: drops NUL and high bytes
                            like the car's), pfctl (fake, state in $R/fakestate/pf)
  $R/fs/sda0, $R/fs/sdb0    SD1 / SD2 (made read-only, as the unit mounts them)
  $R/net/mmx -> $R          so the RCC-side card script's /net/mmx paths land in the same tree
  $R/tmp                    the MMX's /tmp (flat files only)
  $R/fakebin                on, mount, df, sync, sleep: first on PATH (lib.sh puts it there only when $R is set)
  $R/fakestate              what the fakes record (mount.log, pf, mount.fail, df.<card> free MB)
"""
from __future__ import annotations

import hashlib
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QNX_GAWK_SIM = HERE / "qnx_gawk_sim.py"
SHELLS = [s for s in ("sh", "dash", "ksh", "mksh", "bash") if shutil.which(s)]
GR_SRC = HERE.parent  # unit/, modules/, card/

# the folders `greenrows prepare` makes on a card with the bundled modules
CARD_DIRS = ("GREENROWS", "MHS2_LOG")
# A stock-like lsd.sh: the anchor AA's build uses, then the j9 start.
LSD_ANCHOR = 'VMOPTIONS="$VMOPTIONS -Dde.audi.tghu.traceConfig=$BASE_DIR/lsd/traceConfig.properties"'
STOCK_LSD = ("#!/bin/sh\nexport BASE_DIR=/mnt/app/eso/hmi\nVMOPTIONS=\"\"\n" + LSD_ANCHOR + "\n"
             "$J9 $VMOPTIONS &\n")
MAIN_ESD = 'screen main Main\nkeyvalue\n  value String 1 0x0 "x"\n  label "stock"\n'

FAKE_ON = '#!/bin/sh\n[ "$1" = -f ] && shift 2\nexec "$@"\n'
# mount -uw PATH / mount -ur PATH: toggle the write bits under PATH; a line per call in mount.log;
# fakestate/mount.fail holding "-uw /mnt/app" (unit path) makes that call fail. Plain `mount` lists.
FAKE_MOUNT = r'''#!/bin/sh
S="$GREENROWS_ROOT/fakestate"
echo "$*" >> "$S/mount.log"
[ $# -eq 0 ] && { echo "/dev/hd0t77 on /fs/sda0 type dos"; exit 0; }
p="$2"
case "$p" in "$GREENROWS_ROOT"/*) u="${p#$GREENROWS_ROOT}" ;; *) u="$p"; p="$GREENROWS_ROOT$p" ;; esac
if [ -f "$S/mount.fail" ]; then
  while read -r f; do [ "$f" = "$1 $u" ] && exit 1; done < "$S/mount.fail"
fi
[ -e "$p" ] || exit 1
case "$1" in
  -uw) chmod -R u+w "$p" ;;
  -ur) chmod -R a-w "$p" ;;
  *) exit 1 ;;
esac
'''
# df -k MOUNT: free MB from fakestate/df.<name> (default 1000), in QNX's df -k layout (no header).
FAKE_DF = r'''#!/bin/sh
for a in "$@"; do p="$a"; done
n="${p##*/}"
mb=1000
[ -f "$GREENROWS_ROOT/fakestate/df.$n" ] && read -r mb < "$GREENROWS_ROOT/fakestate/df.$n"
echo "/dev/hd1t11      31154176      2240  $((mb * 1024))       1%  $p"
'''
FAKE_PFCTL = r'''#!/bin/sh
S="$GREENROWS_ROOT/fakestate"
echo "$*" >> "$S/pfctl.log"
[ -f "$S/pfctl.fail" ] && exit 1
st=Enabled
[ -f "$S/pf" ] && read -r st < "$S/pf"
case "$*" in
  "-d") [ "$st" = Disabled ] && { echo "pfctl: pf not enabled" >&2; exit 1; }; echo Disabled > "$S/pf"; echo "pf disabled" >&2 ;;
  "-e") [ "$st" = Enabled ] && { echo "pfctl: pf already enabled" >&2; exit 1; }; echo Enabled > "$S/pf"; echo "pf enabled" >&2 ;;
  "-ef /etc/pf.conf"|"-e -f /etc/pf.conf") echo Enabled > "$S/pf"; echo "pf enabled" >&2 ;;
  "-s info") echo "Status: $st for 0 days 00:01:02           Debug: Urgent" ;;
  # -R -f FILE: the filter rules from FILE (fakestate/pfctl.R.fail refuses); -s rules lists them as pfctl
  # prints ports ("port = N"); nothing loaded yet lists nothing
  "-R -f "*) [ -f "$S/pfctl.R.fail" ] && exit 1; cp "$3" "$S/pf.rules" ;;
  "-s rules") [ -f "$S/pf.rules" ] && sed 's/port \([0-9]\)/port = \1/g' "$S/pf.rules" ;;
  *) exit 1 ;;
esac
'''
# sleep N: 0.05 s of real time; N whole seconds are added to the fake clock (fakestate/clock) when it exists
FAKE_SLEEP = r'''#!/bin/sh
C="$GREENROWS_ROOT/fakestate/clock"
/bin/sleep 0.05
case "$1" in ""|*[!0-9]*) exit 0 ;; esac
[ -f "$C" ] || exit 0
read -r n < "$C"
echo $((n + $1)) > "$C.new" && mv "$C.new" "$C"
'''
FAKE_PS = """#!/bin/sh
echo "       PID TTY          TIME CMD"
echo "         1 ?        01:37:14 procnto-smp-instr"
echo "    892983 ?        00:04:11 j9"
"""


def put(root: Path, rel: str, data: bytes | str, exe: bool = False) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data.encode() if isinstance(data, str) else data)
    if exe:
        p.chmod(0o755)
    return p


def set_writable(path: Path, writable: bool) -> None:
    for p in [path, *path.rglob("*")]:
        if p.is_symlink():
            continue
        mode = p.stat().st_mode
        p.chmod(mode | stat.S_IWUSR if writable else mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def gawk_path() -> str:
    # QNX_GAWK_REAL: the host's gawk by full path; a PATH lookup could find this wrapper again (the audit puts the
    # fake unit's /mnt/app/armle/usr/bin on PATH) and recurse
    return (f'#!/bin/sh\nQNX_GAWK_REAL="{shutil.which("gawk")}" exec "{sys.executable}" "{QNX_GAWK_SIM}" "$@"\n'
            if shutil.which("gawk")
            else f'#!/bin/sh\nexec "{shutil.which("awk")}" "$@"\n')


def make_unit(root: Path, *, lsd: str = STOCK_LSD, pf_enabled: bool = True,
              cards: dict[str, int] | None = None, card_dirs: tuple[str, ...] = CARD_DIRS) -> None:
    """A fake MMX at `root`. cards: {"sda0"|"sdb0": free MB}; each card gets `card_dirs`."""
    root.mkdir(parents=True, exist_ok=True)
    put(root, "mnt/app/armle/usr/bin/wc", f'#!/bin/sh\nexec "{shutil.which("wc")}" "$@"\n', exe=True)
    put(root, "mnt/app/armle/bin/gzip", '#!/bin/sh\nexec /usr/bin/gzip "$@"\n', exe=True)
    put(root, "mnt/app/armle/usr/bin/gawk", gawk_path(), exe=True)
    put(root, "mnt/app/armle/sbin/pfctl", FAKE_PFCTL, exe=True)
    put(root, "mnt/app/eso/hmi/engdefs/main.esd", MAIN_ESD)
    put(root, "mnt/app/eso/hmi/lsd/lsd.sh", lsd)
    put(root, "mnt/app/eso/hmi/lsd/jars/Navigation.jar", b"PK\x03\x04nav")
    put(root, "etc/pf.conf", "pass all\n")
    (root / "tmp").mkdir(exist_ok=True)
    (root / "fs").mkdir(exist_ok=True)
    if not (root / "net").exists():
        (root / "net").mkdir()
        (root / "net/mmx").symlink_to(root)
    put(root, "fakebin/on", FAKE_ON, exe=True)
    put(root, "fakebin/mount", FAKE_MOUNT, exe=True)
    put(root, "fakebin/df", FAKE_DF, exe=True)
    put(root, "fakebin/sync", "#!/bin/sh\nexit 0\n", exe=True)
    put(root, "fakebin/sleep", FAKE_SLEEP, exe=True)
    put(root, "fakebin/sloginfo", "#!/bin/sh\necho 'Dec 13 HB: CPU=11%, Free mem=1139MB'\n", exe=True)
    put(root, "mnt/app/armle/bin/ps", FAKE_PS, exe=True)
    put(root, "usr/sbin/netstat", "#!/bin/sh\necho 'tcp 0 0 *.25010 *.* LISTEN'\n", exe=True)
    put(root, "ramdisk/pps/services/hmi/status", "state::up\n")
    put(root, "ramdisk/pps/.all", "never read\n")
    state = root / "fakestate"
    state.mkdir(exist_ok=True)
    (state / "pf").write_text("Enabled\n" if pf_enabled else "Disabled\n")
    (state / "clock").write_text("1000\n")
    for name, free in (cards or {}).items():
        insert_card(root, name, free, card_dirs)
    set_writable(root / "mnt/app", False)


def insert_card(root: Path, name: str, free_mb: int = 1000,
                dirs: tuple[str, ...] = CARD_DIRS) -> Path:
    card = root / "fs" / name
    card.mkdir(parents=True, exist_ok=True)
    for d in dirs:
        (card / d).mkdir(exist_ok=True)
    (root / "fakestate" / f"df.{name}").write_text(f"{free_mb}\n")
    set_writable(card, False)  # the unit mounts cards read-only
    return card


def pull_card(root: Path, name: str, keep: Path | None = None) -> None:
    """Take the card out (its files go to `keep` when given, as the computer would see them)."""
    card = root / "fs" / name
    set_writable(card, True)
    if keep is not None:
        shutil.copytree(card, keep, dirs_exist_ok=True)
    shutil.rmtree(card)


def snapshot(root: Path, skip: tuple[str, ...] = ()) -> dict[str, tuple]:
    snap = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if rel.split("/")[0] in skip:
            continue
        if p.is_symlink():
            snap[rel] = ("link", os.readlink(p))
            continue
        st = p.lstat()
        digest = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""
        snap[rel] = (stat.S_IFMT(st.st_mode), st.st_size, digest)
    return snap


def env_for(root: Path, extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GREENROWS_")}
    env["GREENROWS_ROOT"] = str(root)
    env.setdefault("GREENROWS_SH", shutil.which("sh"))
    env.update(extra or {})
    return env


def run_sh(root: Path, script: Path, args: list[str], shell: str = "sh", env: dict | None = None,
           timeout: float = 60) -> subprocess.CompletedProcess:
    env = {"GREENROWS_SH": shutil.which(shell), **(env or {})}
    return subprocess.run([shutil.which(shell), str(script), *args], env=env_for(root, env),
                          capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def run_gr(root: Path, args: list[str], shell: str = "sh", env: dict | None = None,
           timeout: float = 60) -> subprocess.CompletedProcess:
    """greenrows.sh as installed in the fake unit."""
    return run_sh(root, root / "mnt/app/greenrows/greenrows.sh", args, shell, env, timeout)


def install_tree(root: Path, modules: tuple[str, ...] | None = None, extra: tuple[Path, ...] = ()) -> None:
    """Put greenrows' unit files into the fake unit as the card installer would (no lsd.sh line).

    modules: the bundled modules to put in (None = all); extra: module folders from elsewhere (yours)."""
    gr = root / "mnt/app/greenrows"
    set_writable(root / "mnt/app", True)
    if gr.exists():
        shutil.rmtree(gr)
    gr.mkdir(parents=True)
    for f in (GR_SRC / "unit").iterdir():
        shutil.copy(f, gr / f.name)
    for m in sorted((GR_SRC / "modules").iterdir()):
        if m.is_dir() and (modules is None or m.name in modules):
            shutil.copytree(m, gr / "modules" / m.name, ignore=shutil.ignore_patterns("card-seed"))
    for m in extra:
        shutil.copytree(m, gr / "modules" / m.name, ignore=shutil.ignore_patterns(
            "build", "lsd.line", "card-seed", "pkg", "pkg-src", "tests", "__pycache__", "test_*"))
    for p in gr.rglob("*"):
        if p.is_file():
            p.chmod(0o755)
    (gr / "VERSION").write_text("1\n")
    set_writable(root / "mnt/app", False)


def pids(root: Path) -> list[int]:
    out = []
    for f in (root / "tmp").glob("greenrows.*.pid"):
        try:
            out.append(int(f.read_text().split()[0]))
        except (ValueError, IndexError, FileNotFoundError):
            pass  # half-written, or the job ended between glob and read
    return out


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # a zombie is dead for us
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return r.returncode == 0 and not r.stdout.strip().startswith("Z")


def kill_all(root: Path) -> None:
    for pid in pids(root):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def remove(tmp: Path, unit: Path) -> None:
    """Test cleanup: stop our background scripts, then delete tmp. A killed logger's last child (a ps or a card
    write) can still create a file for a moment, so the delete is retried."""
    kill_all(unit)
    for attempt in range(20):
        time.sleep(0.1)
        set_writable(tmp, True)
        try:
            shutil.rmtree(tmp)
            return
        except OSError:
            if attempt == 19:
                raise
            kill_all(unit)


def fake_restart(root: Path) -> None:
    """An MMI restart: every process we started dies, the MMX /tmp is empty, pf is loaded from pf.conf."""
    kill_all(root)
    for f in (root / "tmp").glob("greenrows.*"):
        f.unlink()
    (root / "fakestate/pf").write_text("Enabled\n")
    set_writable(root / "mnt/app", False)
