#!/usr/bin/env python3
"""GreenRows core (greenrows.sh) and the telnet switch, on a fake MMX.

Three states per switch: off / on (every boot) / on till restart (a flag in the MMX's /tmp, so an MMI restart
forgets it). Nothing is on after install. Saving goes through a remount of /mnt/app; when that fails nothing
is applied. The boot hook never prints and always exits 0, and waits for startup.sh to load pf before it
opens telnet (startup.sh starts the network and the HMI in parallel).

    python3 -m unittest discover -s tests -p test_core.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakeunit  # noqa: E402
from fakeunit import SHELLS, run_gr  # noqa: E402

FAST = {"GREENROWS_PF_POLL": "0.1", "GREENROWS_PF_TRIES": "30"}


class Core(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grcore"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        fakeunit.install_tree(self.unit, ("telnet",))

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    def pf(self) -> str:
        return (self.unit / "fakestate/pf").read_text().strip()

    def conf(self, mod: str) -> str | None:
        p = self.unit / "mnt/app/greenrows/conf" / mod
        return p.read_text().strip() if p.exists() else None

    def gr(self, *args: str, shell: str = "sh", env: dict | None = None):
        return run_gr(self.unit, list(args), shell, {**FAST, **(env or {})})

    def boot(self, shell: str = "sh", env: dict | None = None):
        (self.unit / "tmp/greenrows.boot").unlink(missing_ok=True)
        r = self.gr("boot", shell=shell, env=env)
        deadline = time.time() + 10
        while time.time() < deadline and not (self.unit / "tmp/greenrows.boot").exists():
            time.sleep(0.05)
        deadline = time.time() + 10
        while time.time() < deadline and "running" in (self.unit / "tmp/greenrows.boot").read_text():
            time.sleep(0.05)
        return r

    def test_nothing_on_after_install(self):
        for sh in SHELLS:
            with self.subTest(shell=sh):
                r = self.gr("status", shell=sh)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("telnet: off - pf enabled (telnet closed)", r.stdout.splitlines())
                self.assertEqual(self.pf(), "Enabled")
                self.assertIsNone(self.conf("telnet"))

    def test_on_survives_restart(self):
        for sh in SHELLS:
            with self.subTest(shell=sh):
                r = self.gr("telnet", "on", shell=sh)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.splitlines()[-1], "telnet: on (every boot) - pf disabled (telnet open)")
                self.assertEqual(self.conf("telnet"), "on")
                fakeunit.fake_restart(self.unit)
                self.assertEqual(self.pf(), "Enabled")
                r = self.boot(sh)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
                self.assertEqual(self.pf(), "Disabled")
                self.assertIn("1 applied", (self.unit / "tmp/greenrows.boot").read_text())
                self.gr("telnet", "off", shell=sh)

    def test_boot_waits_for_startup_to_load_pf(self):
        self.gr("telnet", "on")
        fakeunit.fake_restart(self.unit)
        (self.unit / "fakestate/pf").write_text("Disabled\n")  # startup.sh has not run pfctl -ef yet

        def startup_loads_pf():
            time.sleep(0.8)
            (self.unit / "fakestate/pf").write_text("Enabled\n")
        t = threading.Thread(target=startup_loads_pf)
        t.start()
        self.boot()
        t.join()
        self.assertEqual(self.pf(), "Disabled")
        log = (self.unit / "fakestate/pfctl.log").read_text().splitlines()
        self.assertEqual(log.count("-d"), 2)  # once from the tap, once at boot after startup loaded pf

    def test_once_forgotten_at_restart(self):
        for sh in SHELLS:
            with self.subTest(shell=sh):
                r = self.gr("telnet", "once", shell=sh)
                self.assertEqual(r.stdout.splitlines()[-1], "telnet: on till restart - pf disabled (telnet open)")
                self.assertEqual(self.pf(), "Disabled")
                self.assertIn(self.conf("telnet"), (None, "off"))
                fakeunit.fake_restart(self.unit)
                self.boot(sh)
                self.assertEqual(self.pf(), "Enabled")
                self.assertIn("telnet: off - pf enabled (telnet closed)", self.gr("status", shell=sh).stdout.splitlines())

    def test_once_from_on_saves_off(self):
        self.gr("telnet", "on")
        r = self.gr("telnet", "once")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.conf("telnet"), "off")
        self.assertIn("telnet: on till restart - pf disabled (telnet open)", self.gr("status").stdout.splitlines())

    def test_off_closes_now(self):
        for start in ("on", "once"):
            with self.subTest(start=start):
                self.gr("telnet", start)
                self.assertEqual(self.pf(), "Disabled")
                r = self.gr("telnet", "off")
                self.assertEqual(r.stdout.splitlines()[-1], "telnet: off - pf enabled (telnet closed)")
                self.assertEqual(self.pf(), "Enabled")
                self.assertFalse((self.unit / "tmp/greenrows.telnet.once").exists())
                self.assertIn(self.conf("telnet"), (None, "off"))

    def test_status_lines(self):
        self.gr("telnet", "once")
        out = self.gr("status").stdout.splitlines()
        self.assertEqual(out[0], "greenrows 1, boot hook: not installed (settings are not applied at boot)")
        self.assertIn("telnet: on till restart - pf disabled (telnet open)", out)
        self.assertEqual(out[-1], "boot: no boot run since the last restart")

    def test_unknown_module_or_state_refuses(self):
        before = fakeunit.snapshot(self.unit, skip=("tmp",))
        for args in (("nosuch", "on"), ("telnet", "maybe"), ("telnet",), (), ("telnet", "install"), ("../telnet", "on")):
            with self.subTest(args=args):
                r = self.gr(*args)
                self.assertEqual(r.returncode, 2, r.stdout)
                self.assertTrue(r.stdout.strip())
        self.assertEqual(fakeunit.snapshot(self.unit, skip=("tmp",)), before)

    def test_not_saved_applies_nothing(self):
        (self.unit / "fakestate/mount.fail").write_text("-uw /mnt/app\n")
        before = fakeunit.snapshot(self.unit, skip=("tmp", "fakestate"))
        r = self.gr("telnet", "on")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], "telnet: not saved: mount -uw /mnt/app failed (nothing changed)")
        self.assertEqual(self.pf(), "Enabled")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=("tmp", "fakestate")), before)

    def test_once_works_without_saving(self):
        # another train's unit, or a full /mnt/app: "on till restart" still opens telnet for the session
        (self.unit / "fakestate/mount.fail").write_text("-uw /mnt/app\n")
        r = self.gr("telnet", "once")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.pf(), "Disabled")

    def test_boot_never_prints_and_exits_0_on_error(self):
        self.gr("telnet", "on")
        for sh in SHELLS:
            with self.subTest(shell=sh):
                fakeunit.fake_restart(self.unit)
                (self.unit / "fakestate/pfctl.fail").write_text("")
                r = self.boot(sh, env={"GREENROWS_PF_TRIES": "3"})
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
                self.assertIn("telnet", (self.unit / "tmp/greenrows.boot").read_text())

    def test_boot_returns_at_once(self):
        self.gr("telnet", "on")
        fakeunit.fake_restart(self.unit)
        (self.unit / "fakestate/pf").write_text("Disabled\n")  # pf never loads: the telnet apply waits
        t0 = time.time()
        r = self.gr("boot", env={"GREENROWS_PF_TRIES": "30"})
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(r.returncode, 0)

    def test_uninstall_closes_telnet_and_removes_everything(self):
        self.gr("telnet", "on")
        r = self.gr("uninstall")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.pf(), "Enabled")
        self.assertFalse((self.unit / "mnt/app/greenrows").exists())
        self.assertFalse((self.unit / "mnt/app/eso/hmi/engdefs/GreenRows.esd").exists())
        self.assertFalse(list((self.unit / "tmp").glob("greenrows.*.once")))
        self.assertEqual((self.unit / "fakestate/mount.log").read_text().splitlines()[-1].split()[0], "-ur")


if __name__ == "__main__":
    unittest.main()
