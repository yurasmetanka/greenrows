#!/usr/bin/env python3
"""GreenRows: every shipped unit/card script is pdksh-safe and writes only where it may; lib.sh helpers.

Static: each script under unit/, modules/, card/ parses in every POSIX shell here, is LF with #!/bin/sh, uses
nothing QNX 6.5's pdksh or the MMX lacks, never writes to a literal unit path except the few allowed ones,
and never kills anything (kill -0 only). The dynamic tests in the other test_*.py files compare the whole
fake unit before and after, which is the real guard against stray writes.
Dynamic (lib.sh): conf_set saves through a remount and leaves /mnt/app read-only; a failing remount prints
"not saved: ..." and changes nothing.

    python3 -m unittest discover -s tests -p test_static.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakeunit  # noqa: E402
from fakeunit import SHELLS  # noqa: E402

ROOT = HERE.parent
LIB = ROOT / "unit/lib.sh"


def shipped_scripts() -> list[Path]:
    out = []
    for top in ("unit", "modules", "card", "examples"):
        d = ROOT / top
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if p.is_file() and p.name != "module.conf" and "card-seed" not in p.parts and p.suffix != ".esd":
                out.append(p)
    return out


def code_lines(path: Path) -> list[tuple[int, str]]:
    """(line number, code) with comments and blank lines removed (a # inside quotes is kept)."""
    out = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        code = re.sub(r"(^|\s)#.*$", "", line).rstrip()
        if code.strip():
            out.append((n, code))
    return out


BANNED = {
    r"\[\[": "[[ ]]", r"\blocal\b": "local", r"^\s*function\b": "function keyword", r"<<<": "here-string",
    r"\$'": "$'...'", r"\bprintf\b": "printf (not on the MMX)", r"echo -e": "echo -e", r"\bsource\b": "source",
    r"\b\w+=\(": "arrays", r"\bselect\s+\w+\s+in\b": "select", r"(^|[|;&(]\s*)grep\b": "grep (not on the MMX)",
    r"\bcksum\b": "cksum (not on the MMX)", r"(^|[|;&(`]\s*)cmp\b": "cmp", r"(^|[|;&(`]\s*)od\b": "od",
    r"(^|[|;&(`]\s*)tr\b": "tr", r"\bmd5\b": "md5", r"\bsha1sum\b": "sha1sum", r"\bseq\b": "seq",
    r"\bmktemp\b": "mktemp", r"\bnohup\b": "nohup", r"\breadlink\b": "readlink",
    # ksh/pdksh predefine these as aliases: a function with such a name is never called
    r"^\s*(stop|r|type|history|hash|integer|functions|autoload|suspend|nohup|login|newgrp)\(\)": "a ksh alias name",
}
# literal unit paths a script may write (everything else goes through $GR, ${T}, $CARD/$OUT... variables)
WRITABLE_LITERALS = ("/dev/null",)


class Static(unittest.TestCase):
    def test_there_are_scripts(self):
        self.assertTrue(shipped_scripts())
        self.assertIn(LIB, shipped_scripts())

    def test_parses_in_every_shell(self):
        self.assertTrue(SHELLS)
        for sh in SHELLS:
            for f in shipped_scripts():
                r = subprocess.run([sh, "-n", str(f)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"{sh} -n {f.relative_to(ROOT)}: {r.stderr}")

    def test_lf_and_shebang(self):
        for f in shipped_scripts():
            data = f.read_bytes()
            self.assertNotIn(b"\r", data, f.name)
            self.assertTrue(data.startswith(b"#!/bin/sh\n"), f.relative_to(ROOT))
            self.assertTrue(data.endswith(b"\n"), f.relative_to(ROOT))

    def test_no_constructs_the_mmx_lacks(self):
        for f in shipped_scripts():
            for n, code in code_lines(f):
                for pat, what in BANNED.items():
                    self.assertIsNone(re.search(pat, code), f"{f.relative_to(ROOT)}:{n} uses {what}: {code}")

    def test_no_writes_to_literal_paths(self):
        for f in shipped_scripts():
            for n, code in code_lines(f):
                code = re.sub(r'(>>?\s*)?"[^"]*"', lambda m: m.group(0) if m.group(1) else '""', code)  # text in quotes
                for m in re.finditer(r"(?<![<-])>>?\s*(&\d|\"[^\"]*\"|[^\s;)|`]+)", code):
                    t = m.group(1)
                    ok = t.startswith(("&", '"$')) or t in WRITABLE_LITERALS or t.startswith("$")
                    self.assertTrue(ok, f"{f.relative_to(ROOT)}:{n}: redirect to {t}: {code}")
                for m in re.finditer(r"(?:^|[;&|(]\s*)(?:cp|mv|rm|mkdir|ln|touch)\b([^;&|]*)", code):
                    for word in m.group(1).split():
                        self.assertFalse(word.strip('"').startswith("/") and word.strip('"') not in WRITABLE_LITERALS,
                                         f"{f.relative_to(ROOT)}:{n}: literal write target {word}: {code}")

    def test_kill_only_probes(self):
        for f in shipped_scripts():
            for n, code in code_lines(f):
                for m in re.finditer(r"\b(kill|slay)\b(.*)", code):
                    self.assertTrue(m.group(1) == "kill" and m.group(2).strip().startswith("-0 "),
                                    f"{f.relative_to(ROOT)}:{n}: {code}")

    def test_no_reboot_or_flash_commands(self):
        banned = r"\b(shutdown|reboot|flashctl|format_flash|VIPCmd|dd|umount|chmod|chown|sed\s+-i)\b|/dev/ooc|" \
                 r"gem-reset|hmi-sys-reset|\bpc\s+b:"
        for f in shipped_scripts():
            for n, code in code_lines(f):
                if f == ROOT / "card/install.sh" and re.fullmatch(r'chmod -R 755 "\$NEWSB" \|\| fail "chmod"', code.strip()):
                    continue  # the installer makes its own fresh copy executable (cards are FAT: no x bits)
                self.assertIsNone(re.search(banned, code), f"{f.relative_to(ROOT)}:{n}: {code}")

    def test_pc_only_in_the_wifi_module_and_only_key_2_written(self):
        """The persistence tool only reads 0x3F57B91D keys 2-4 and writes key 2, from the wifi module."""
        calls = re.compile(r"\bhs_pc ([si]):\$HS_NS:(\d)\b(.*)")
        for f in shipped_scripts():
            txt = f.read_text()
            for n, code in code_lines(f):
                self.assertNotIn("1B800E1", code.upper(), f"{f.relative_to(ROOT)}:{n}: the AP trigger partition")
            if f.parent.name != "wifi":
                self.assertNotRegex(txt, r"apps/pc\b|\bhs_pc\b", f.relative_to(ROOT))
                continue
            for n, code in code_lines(f):
                if "apps/pc" in code:
                    self.assertEqual(code.strip(), "PC=$APP/eso/bin/apps/pc", f"{f.name}:{n}")
                for m in re.finditer(r"\bhs_pc\b(?!\(\))", code):
                    c = calls.match(code[m.start():])
                    self.assertIsNotNone(c, f"{f.name}:{n}: {code}")
                    self.assertIn(c.group(2), "234", f"{f.name}:{n}")
                    if c.group(3).strip().strip("`"):
                        self.assertEqual((c.group(1), c.group(2)), ("s", "2"), f"{f.name}:{n}: a write: {code}")
        self.assertIn("HS_NS=0x3F57B91D\n", (ROOT / "modules/wifi/hotspot.sh").read_text())

    def test_pf_only_through_the_telnet_module(self):
        for f in shipped_scripts():
            if "pfctl" in f.read_text() and f.parent.name != "telnet":
                self.assertIn(f.name, ("lib.sh",), f"{f.relative_to(ROOT)} calls pfctl")


class Lib(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grlib"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit, cards={"sda0": 1000})

    def tearDown(self):
        fakeunit.set_writable(self.tmp, True)
        shutil.rmtree(self.tmp)

    def lib(self, cmd: str, shell: str = "sh") -> subprocess.CompletedProcess:
        return subprocess.run([shutil.which(shell), "-c", f'. "{LIB}"; {cmd}'], env=fakeunit.env_for(self.unit),
                              capture_output=True, text=True, timeout=30)

    def test_conf_set_saves_and_leaves_app_read_only(self):
        for sh in SHELLS:
            with self.subTest(shell=sh):
                r = self.lib("conf_set telnet on && conf_get telnet && state_of telnet", sh)
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                self.assertEqual(r.stdout.split(), ["on", "on"])
                self.assertEqual((self.unit / "mnt/app/greenrows/conf/telnet").read_text(), "on\n")
                self.assertFalse((self.unit / "mnt/app/greenrows/conf/telnet.part").exists())
                log = (self.unit / "fakestate/mount.log").read_text().splitlines()
                self.assertEqual(log[-1].split()[0], "-ur")
                self.assertEqual(self.lib('[ -w "$APP" ] && echo writable || echo ro', sh).stdout.strip(), "ro")
                self.lib("conf_set telnet off", sh)

    def test_conf_set_when_remount_fails_changes_nothing(self):
        self.lib("conf_set telnet on")
        before = fakeunit.snapshot(self.unit, skip=("fakestate", "tmp"))
        (self.unit / "fakestate/mount.fail").write_text("-uw /mnt/app\n")
        r = self.lib("conf_set telnet off; echo rc=$?")
        self.assertEqual(r.stdout.splitlines(), ["not saved: mount -uw /mnt/app failed", "rc=1"])
        self.assertEqual(fakeunit.snapshot(self.unit, skip=("fakestate", "tmp")), before)

    def test_unchanged_state_writes_nothing(self):
        self.lib("conf_set telnet on")
        n = len((self.unit / "fakestate/mount.log").read_text().splitlines())
        self.assertEqual(self.lib("conf_set telnet on; echo $?").stdout.strip(), "0")
        self.assertEqual(len((self.unit / "fakestate/mount.log").read_text().splitlines()), n)

    def test_once_lives_in_tmp_only(self):
        r = self.lib("once_set drivelog 1; state_of drivelog; once_set drivelog 0; state_of drivelog")
        self.assertEqual(r.stdout.split(), ["once", "off"])
        self.assertFalse((self.unit / "mnt/app/greenrows/conf").exists())

    def test_same_compares_bytes_the_gawk_would_lose(self):
        a, b = self.unit / "tmp/a.bin", self.unit / "tmp/b.bin"
        a.write_bytes(b"\x00\x80\x81abc")
        b.write_bytes(b"\x00\x80\x82abc")  # same size, differs only in a high byte
        self.assertEqual(self.lib(f'same "{a}" "{a}" && echo y; same "{a}" "{b}" || echo n').stdout.split(), ["y", "n"])

    def test_log_card_prefers_sd2(self):
        self.assertEqual(self.lib("log_card").stdout.strip(), str(self.unit / "fs/sda0"))
        fakeunit.insert_card(self.unit, "sdb0")
        self.assertEqual(self.lib("log_card").stdout.strip(), str(self.unit / "fs/sdb0"))

    def test_card_rw_only_our_cards(self):
        card = self.unit / "fs/sda0"
        self.assertEqual(self.lib(f'card_rw "{card}" && [ -w "{card}/MHS2_LOG" ] && echo ok').stdout.strip(), "ok")
        foreign = self.unit / "fs/sdb0"
        foreign.mkdir()
        (foreign / "maps").mkdir()
        fakeunit.set_writable(foreign, False)
        self.assertEqual(self.lib(f'card_rw "{foreign}" || echo no').stdout.strip(), "no")
        self.assertFalse(any("sdb0" in ln for ln in (self.unit / "fakestate/mount.log").read_text().splitlines()))


if __name__ == "__main__":
    unittest.main()
