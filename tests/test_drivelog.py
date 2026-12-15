#!/usr/bin/env python3
"""GreenRows drive log switch on a fake MMX: SD2 before SD1, one logger, card out/in, clock jumps, full card.

The fake sleep takes 0.05 s and moves the fake clock (fakestate/clock, GREENROWS_CLOCK) by its argument, so
10 s ticks run fast and a standby (the clock jumping) can be made by writing the clock file.

    python3 -m unittest discover -s tests -p test_drivelog.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakeunit  # noqa: E402
from fakeunit import SHELLS, run_gr  # noqa: E402


class DriveLog(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grlog"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        fakeunit.install_tree(self.unit, ("telnet", "drivelog"))
        self.env = {"GREENROWS_CLOCK": str(self.unit / "fakestate/clock")}

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    def gr(self, *args: str, shell: str = "sh"):
        return run_gr(self.unit, list(args), shell, self.env)

    def wait_for(self, cond, timeout: float = 15.0) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def ticks(self, card: str, run: int = 1) -> int:
        d = self.unit / "fs" / card / "MHS2_LOG" / f"run{run}" / "ticks"
        return len(list(d.glob("t*.txt"))) if d.is_dir() else 0

    def loggers(self) -> list[int]:
        return [p for p in fakeunit.pids(self.unit) if fakeunit.alive(p)]

    def no_logger(self) -> bool:
        return not self.loggers()

    def test_prefers_sd2(self):
        for sh in SHELLS:
            with self.subTest(shell=sh):
                fakeunit.insert_card(self.unit, "sda0")
                fakeunit.insert_card(self.unit, "sdb0")
                r = self.gr("drivelog", "on", shell=sh)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertRegex(r.stdout.splitlines()[-1], r"^drive log: on \(every boot\) - logging to /fs/sdb0 run1")
                self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 3))
                self.assertFalse((self.unit / "fs/sda0/MHS2_LOG/run1").exists())
                run = self.unit / "fs/sdb0/MHS2_LOG/run1"
                self.assertIn("j9", (run / "ticks/t1.txt").read_text())
                self.assertEqual((run / "ticks.csv").read_text().splitlines()[0], "tick,elapsed_s,date,ps_rc")
                self.assertTrue((run / "raw/private/pps/services/hmi/status").is_file())
                self.assertFalse((run / "raw/private/pps/.all").exists())
                self.assertIn("HB:", (run / "raw/private/slog_t1.txt").read_text())
                self.gr("drivelog", "off", shell=sh)
                self.assertTrue(self.wait_for(self.no_logger))
                self.assertIn("stopped by switch", (run / "END").read_text())
                for c in ("sda0", "sdb0"):
                    fakeunit.pull_card(self.unit, c)

    def test_falls_back_to_sd1(self):
        fakeunit.insert_card(self.unit, "sda0")
        r = self.gr("drivelog", "once")
        self.assertRegex(r.stdout.splitlines()[-1], r"^drive log: on till restart - logging to /fs/sda0 run1")
        self.assertTrue(self.wait_for(lambda: self.ticks("sda0") >= 2))

    def test_a_foreign_card_in_sd2_is_never_written(self):
        # SD2: another card that happens to have an MHS2_LOG folder (no GREENROWS/); SD1: ours
        foreign = fakeunit.insert_card(self.unit, "sdb0", dirs=("MHS2_LOG",))
        fakeunit.set_writable(foreign, True)   # even writable, it is not ours
        fakeunit.insert_card(self.unit, "sda0")
        r = self.gr("drivelog", "once")
        self.assertRegex(r.stdout.splitlines()[-1], r"^drive log: on till restart - logging to /fs/sda0 run1")
        self.assertTrue(self.wait_for(lambda: self.ticks("sda0") >= 2))
        self.assertEqual(list((self.unit / "fs/sdb0/MHS2_LOG").iterdir()), [])
        self.gr("drivelog", "off")
        self.assertTrue(self.wait_for(self.no_logger))

    def test_no_card_says_so(self):
        r = self.gr("drivelog", "on")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout.splitlines()[-1], "drive log: on (every boot) - no log card (a greenrows card with MHS2_LOG/ in "
                                                    "SD2 or SD1): starts when one goes in")
        self.assertIn("drive log: on (every boot) - not logging: no log card (a greenrows card with MHS2_LOG/) in SD2 or SD1",
                      self.gr("status").stdout.splitlines())

    def test_card_in_later_starts_logging(self):
        self.gr("drivelog", "on")
        fakeunit.insert_card(self.unit, "sdb0")
        r = self.gr("card", str(self.unit / "fs/sdb0"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 2))

    def test_card_out_ends_run_card_back_new_run(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 2))
        keep = self.tmp / "mac"
        fakeunit.pull_card(self.unit, "sdb0", keep)
        self.assertTrue(self.wait_for(self.no_logger))
        self.assertIn("drive log: on (every boot) - not logging: no log card (a greenrows card with MHS2_LOG/) in SD2 or SD1",
                      self.gr("status").stdout.splitlines())
        card = self.unit / "fs/sdb0"
        shutil.copytree(keep, card)
        fakeunit.set_writable(card, False)
        self.gr("card", str(card))
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0", 2) >= 2))
        self.assertEqual(len(self.loggers()), 1)

    def test_clock_jump_starts_new_run(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 2))
        clock = self.unit / "fakestate/clock"
        clock.write_text(f"{int(clock.read_text()) + 3600}\n")  # an hour in standby
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0", 2) >= 2))
        end = (self.unit / "fs/sdb0/MHS2_LOG/run1/END").read_text()
        self.assertRegex(end, r"clock jumped 36\d\ds \(standby\)")

    def test_full_card_writes_FULL_and_stops(self):
        fakeunit.insert_card(self.unit, "sdb0", free_mb=49)
        r = self.gr("drivelog", "on")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.wait_for(self.no_logger))
        full = (self.unit / "fs/sdb0/MHS2_LOG/FULL").read_text()
        self.assertIn("less than 50 MB free (49 MB)", full)
        self.assertFalse((self.unit / "fs/sdb0/MHS2_LOG/run1").exists())
        self.assertIn("drive log: on (every boot) - stopped: MHS2_LOG full: less than 50 MB free", self.gr("status").stdout)
        # freed on the computer: the next insert logs again and FULL goes
        (self.unit / "fakestate/df.sdb0").write_text("900\n")
        self.gr("card", str(self.unit / "fs/sdb0"))
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 1))
        self.assertFalse((self.unit / "fs/sdb0/MHS2_LOG/FULL").exists())

    def test_card_fills_while_logging(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 2))
        (self.unit / "fakestate/df.sdb0").write_text("10\n")
        self.assertTrue(self.wait_for(self.no_logger))
        self.assertIn("card full: less than 50 MB free", (self.unit / "fs/sdb0/MHS2_LOG/run1/END").read_text())

    def test_run99_writes_FULL(self):
        card = fakeunit.insert_card(self.unit, "sdb0")
        fakeunit.set_writable(card, True)
        for n in range(1, 100):
            (card / "MHS2_LOG" / f"run{n}").mkdir()
        fakeunit.set_writable(card, False)
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: (card / "MHS2_LOG/FULL").exists()))
        self.assertTrue(self.wait_for(self.no_logger))
        self.assertIn("99 runs on the card", (card / "MHS2_LOG/FULL").read_text())
        self.assertFalse((card / "MHS2_LOG/run100").exists())

    def test_double_on_one_logger(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.gr("drivelog", "on")
        self.gr("drivelog", "once")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 3))
        self.assertEqual(len(self.loggers()), 1)
        self.assertFalse((self.unit / "fs/sdb0/MHS2_LOG/run2").exists())

    def test_on_while_once_logger_runs_one_logger(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "once")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 1))
        self.gr("drivelog", "on")
        self.gr("card", str(self.unit / "fs/sdb0"))
        self.gr("boot")
        time.sleep(1)
        self.assertEqual(len(self.loggers()), 1)
        self.assertFalse((self.unit / "fs/sdb0/MHS2_LOG/run2").exists())

    def test_off_stops_at_next_tick(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 1))
        r = self.gr("drivelog", "off")
        self.assertEqual(r.stdout.splitlines()[-1], "drive log: off - stops at its next tick")
        self.assertTrue(self.wait_for(self.no_logger))
        self.assertEqual((self.unit / "mnt/app/greenrows/conf/drivelog").read_text(), "off\n")

    def test_on_survives_restart(self):
        fakeunit.insert_card(self.unit, "sdb0")
        self.gr("drivelog", "on")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0") >= 1))
        fakeunit.fake_restart(self.unit)
        self.gr("boot")
        self.assertTrue(self.wait_for(lambda: self.ticks("sdb0", 2) >= 1))

    def test_card_made_writable_even_when_off(self):
        card = fakeunit.insert_card(self.unit, "sdb0", dirs=("GREENROWS", "other_log"))
        self.gr("card", str(card))
        self.assertTrue((card / "other_log").stat().st_mode & 0o200)
        self.assertEqual(self.loggers(), [])
        fakeunit.fake_restart(self.unit)
        fakeunit.set_writable(card, False)
        self.gr("boot")
        self.assertTrue(self.wait_for(lambda: (card / "other_log").stat().st_mode & 0o200))

    def test_writes_only_on_card_and_tmp(self):
        fakeunit.insert_card(self.unit, "sda0")
        self.gr("drivelog", "on")  # saves conf/drivelog first
        self.gr("drivelog", "off")
        self.assertTrue(self.wait_for(self.no_logger))
        before = fakeunit.snapshot(self.unit, skip=("tmp", "fakestate", "fs"))
        self.gr("drivelog", "once")
        self.assertTrue(self.wait_for(lambda: self.ticks("sda0", 2) >= 3))
        self.gr("drivelog", "off")
        self.assertTrue(self.wait_for(self.no_logger))
        after = fakeunit.snapshot(self.unit, skip=("tmp", "fakestate", "fs"))
        self.assertEqual(after, before)
        top = {p.name for p in (self.unit / "fs/sda0").iterdir()}
        self.assertEqual(top, {"GREENROWS", "MHS2_LOG"})


if __name__ == "__main__":
    unittest.main()
