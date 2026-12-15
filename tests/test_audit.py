#!/usr/bin/env python3
"""GreenRows audit action ("audit to card now") on a fake MHS2: the old audit card's reads, run from the page.

The fake MMX is the greenrows fake unit (its /net/mmx points at itself) plus the files the audit reads, the
RCC under /net/rcc. The audit runs detached, changes nothing on the unit, and writes MHS2_AUDIT/runN/ with
RESULT; a second tap while one runs refuses; each tap is a new run.

    python3 -m unittest discover -s tests -p test_audit.py
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakeunit  # noqa: E402
from fakeunit import SHELLS, put, run_gr  # noqa: E402

SKIP = ("tmp", "fakestate", "fs")


def add_audit_files(root: Path) -> None:
    """What the old audit card's tests gave the fake unit."""
    fakeunit.set_writable(root / "mnt/app", True)
    put(root, "mnt/app/version_info.txt", "Region = NAR\nVariant = FM2-HS-S-US-AU-MLE-DE\n")
    put(root, "mnt/app/eso/hmi/lsd/lsd.jxe", b"J9JXEfake")
    put(root, "mnt/app/eso/j9/lib/jclFoundation11/classes.zip", b"PK\x03\x04jcl")
    put(root, "mnt/app/eso/bin/apps/not_java", b"\x7fELF")
    put(root, "mnt/app/eso/j9/lib/ext/with space.jar", b"PK\x03\x04sp")
    fakeunit.set_writable(root / "mnt/app", False)
    put(root, "dev/fs0", os.urandom(4096))
    put(root, "net/rcc/dev/fs0", os.urandom(8192))
    put(root, "net/rcc/ffs/etc/envsettings", "export PATH=/extbin/apps/bin:/proc/boot\n")
    put(root, "net/rcc/ffs/extbin/apps/bin/SWaP", b"\x7fELF fake swap")
    put(root, "net/rcc/apps/lib/libMetainfoParser.so", b"\x7fELF fake")
    put(root, "net/rcc/persistence/SWaP/el_dat_S.datsig", "fake EL")
    put(root, "etc/boot/startup.sh", "#!/bin/sh\nesac\n")
    put(root, "mnt/persist/a.dat", b"\x00\x01")
    put(root, "mnt/system/etc/x.cfg", "x")
    put(root, "mnt/ota/system/logs/boot.log", "boot ok\n")
    put(root, "net/rcc/apps/bin/APUpdate", "#!/bin/sh\necho 'STDF: vers 1078 , MHS2_NAR_AU HS_AP_180427_P'\n", exe=True)
    put(root, "net/rcc/ffs/usr/bin/APUpdateLight", "#!/bin/sh\necho 'variant FM2-HS-S-US-AU-MLE-DE'\n", exe=True)
    for db, sql in (("vip_sys_db.sql", "create table vipDB(obj_id int, obj_data text);"
                     "insert into vipDB values (100,'0185'),(121,'FAZIT-TEST'),(156,'MHS2_US_AU_P2037 ')"),
                    ("pers_db.sql", "create table sysDB(app_id int, obj_id int, obj_data text);"
                     "insert into sysDB values (31,4,'TESTVIN0000000000')")):
        con = sqlite3.connect(root / "net/rcc/persistence" / db)
        con.executescript(sql)
        con.commit()
        con.close()


class Audit(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="graudit"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        add_audit_files(self.unit)
        fakeunit.install_tree(self.unit, ("telnet", "audit"))
        fakeunit.set_writable(self.unit / "net/rcc", False)
        self.before = fakeunit.snapshot(self.unit, skip=SKIP)

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    def gr(self, *args: str, shell: str = "sh"):
        return run_gr(self.unit, list(args), shell)

    def finished(self, card: str, n: int, timeout: float = 60) -> Path:
        res = self.unit / "fs" / card / "MHS2_AUDIT" / f"run{n}" / "RESULT"
        deadline = time.time() + timeout
        while time.time() < deadline and not res.exists():
            time.sleep(0.1)
        self.assertTrue(res.exists(), f"run{n} did not finish")
        deadline = time.time() + 10
        while time.time() < deadline and any(fakeunit.alive(p) for p in fakeunit.pids(self.unit)):
            time.sleep(0.05)
        return res.parent

    def test_runs_in_every_shell_and_changes_nothing_on_the_unit(self):
        fakeunit.insert_card(self.unit, "sdb0")
        for n, sh in enumerate(SHELLS, 1):
            with self.subTest(shell=sh):
                t0 = time.time()
                r = self.gr("audit", "run", shell=sh)
                self.assertLess(time.time() - t0, 10)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1],
                                 f"audit to card now: audit started -> /fs/sdb0/MHS2_AUDIT/run{n} "
                                 "(a few minutes; status shows when it is done)")
                run = self.finished("sdb0", n)
                self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), self.before)
                log = (run / "audit.log").read_text()
                self.assertNotIn("REFUSED", log)
                self.assertEqual((run / "raw/nor/mmx_fs0.bin").read_bytes(), (self.unit / "dev/fs0").read_bytes())
                self.assertEqual((run / "raw/nor/rcc_fs0.bin").read_bytes(), (self.unit / "net/rcc/dev/fs0").read_bytes())
                eso = self.unit / "mnt/app/eso"
                for rel in ("lsd/jars/Navigation.jar", "lsd/lsd.sh", "lsd/lsd.jxe"):
                    self.assertEqual((run / "raw/hmi" / rel).read_bytes(), (eso / "hmi" / rel).read_bytes(), rel)
                self.assertEqual((run / "raw/hmi/eso/j9/lib/ext/with space.jar").read_bytes(), b"PK\x03\x04sp")
                self.assertIn("STDF", (run / "txt/apupdate_info.txt").read_text())
                self.assertTrue((run / "raw/swap/SWaP").is_file())
                sql = (run / "raw/private/sqlite_persistence.txt").read_text()
                self.assertIn("TESTVIN0000000000", sql)
                for f in [run / "audit.log", *(run / "txt").iterdir()]:
                    self.assertNotIn("TESTVIN0000000000", f.read_text(errors="replace"), f.name)
                self.assertRegex((run / "RESULT").read_text(), rf"^MHS2_AUDIT run{n} finished, (complete|degraded)")
                self.assertIn(f"audit to card now: last: MHS2_AUDIT run{n} finished", self.gr("status").stdout)

    def test_second_tap_refuses(self):
        fakeunit.insert_card(self.unit, "sdb0")
        slow = self.unit / "fakebin/sqlite3"
        slow.write_text(f'#!/bin/sh\n/bin/sleep 2\nexec {shutil.which("sqlite3")} "$@"\n')
        slow.chmod(0o755)
        self.assertEqual(self.gr("audit", "run").returncode, 0)
        r = self.gr("audit", "run")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], "audit to card now: audit already running (/fs/sdb0/MHS2_AUDIT/run1)")
        self.assertIn("audit to card now: running run1", self.gr("status").stdout)
        self.finished("sdb0", 1)
        self.assertFalse((self.unit / "fs/sdb0/MHS2_AUDIT/run2").exists())

    def test_each_tap_new_run(self):
        fakeunit.insert_card(self.unit, "sda0")
        for n in (1, 2):
            self.assertEqual(self.gr("audit", "run").returncode, 0)
            self.finished("sda0", n)

    def test_no_card_refuses(self):
        r = self.gr("audit", "run")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1],
                         "audit to card now: no log card in SD2 or SD1 (a card greenrows prepare made): nothing started")
        foreign = self.unit / "fs/sda0"
        foreign.mkdir()
        (foreign / "maps").mkdir()
        self.assertEqual(self.gr("audit", "run").returncode, 1)
        self.assertEqual(sorted(p.name for p in foreign.iterdir()), ["maps"])

    def test_writes_only_on_card(self):
        card = fakeunit.insert_card(self.unit, "sdb0")
        self.gr("audit", "run")
        self.finished("sdb0", 1)
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), self.before)
        self.assertEqual(sorted(p.name for p in card.iterdir()), ["GREENROWS", "MHS2_AUDIT", "MHS2_LOG"])
        self.assertEqual([p.name for p in (self.unit / "tmp").iterdir() if not p.name.startswith("greenrows.")], [])

    def test_refuses_a_non_card_target(self):
        r = fakeunit.run_sh(self.unit, self.unit / "mnt/app/greenrows/modules/audit/audit.sh",
                            [str(self.unit / "mnt/app")])
        self.assertEqual(r.returncode, 2)
        self.assertIn("refusing", r.stderr)
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), self.before)


if __name__ == "__main__":
    unittest.main()
