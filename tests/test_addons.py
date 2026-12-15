#!/usr/bin/env python3
"""Add-on rows on a fake MMX: the hello-page example (a green-menu page) and the demo fixture (a jar + an lsd.sh
line, its package made by its own build script).

The rows run each package's install.sh / uninstall.sh unchanged: install -> installed + pending restart;
uninstall -> the unit exactly as before; a unit the add-on was not built for -> "not for this unit: <reason>"
and nothing changed; a refusing or failing installer -> "refused" / "failed".

    python3 -m unittest discover -s tests -p test_addons.py
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import fakeunit  # noqa: E402
from fakeunit import SHELLS, put, run_gr  # noqa: E402
from greenrows import build  # noqa: E402

SKIP = ("tmp", "fakestate", "fs")
HELLO = ROOT / "examples/hello-page"
DEMO = HERE / "fixtures/demo"


def card_build(tmp: Path, version: int = 1, extra: tuple[Path, ...] = (HELLO, DEMO),
               lsd: str | None = fakeunit.STOCK_LSD, without: frozenset[str] = frozenset()) -> Path:
    """The card tree build.assemble makes from the bundled modules plus `extra` (default: hello + demo)."""
    stock = None
    if lsd is not None:
        stock = tmp / f"lsd-{version}.sh"
        stock.write_text(lsd)
    mods = build.find_modules([ROOT / "modules", *extra], set(without))
    return build.assemble(tmp / f"build{version}", mods, stock, version)


def install_from(unit: Path, card: Path) -> None:
    """The card's unit tree into the fake unit, as install.sh would put it (no lsd.sh line)."""
    gr = unit / "mnt/app/greenrows"
    fakeunit.set_writable(unit / "mnt/app", True)
    if gr.exists():
        shutil.rmtree(gr)
    shutil.copytree(card / "GREENROWS/unit", gr)
    for p in gr.rglob("*"):
        if p.is_file():
            p.chmod(0o755)
    (gr / "VERSION").write_text("1\n")
    fakeunit.set_writable(unit / "mnt/app", False)


class Addons(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="graddon"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        install_from(self.unit, card_build(self.tmp))
        self.before = fakeunit.snapshot(self.unit, skip=SKIP)

    def tearDown(self):
        fakeunit.set_writable(self.tmp, True)
        shutil.rmtree(self.tmp)

    def gr(self, *args: str, shell: str = "sh"):
        return run_gr(self.unit, list(args), shell)

    def hmi(self, rel: str) -> Path:
        return self.unit / "mnt/app/eso/hmi" / rel

    def test_install_and_uninstall_each(self):
        cases = {"hello": ("hello page", ["engdefs/Hello.esd"]), "demo": ("demo add-on", ["lsd/jars/demo.jar"])}
        for sh in SHELLS:
            for mod, (label, files) in cases.items():
                with self.subTest(shell=sh, module=mod):
                    self.assertIn(f"{label}: not installed", self.gr("status", shell=sh).stdout.splitlines())
                    r = self.gr(mod, "install", shell=sh)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(r.stdout.splitlines()[-1], f"{label}: installed - takes effect at the next MMI restart")
                    for f in files:
                        self.assertTrue(self.hmi(f).is_file(), f)
                    self.assertIn(f"{label}: installed, pending restart", self.gr("status", shell=sh).stdout.splitlines())
                    self.assertEqual(self.gr(mod, "install", shell=sh).stdout.splitlines()[-1], f"{label}: already installed")
                    r = self.gr(mod, "uninstall", shell=sh)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(r.stdout.splitlines()[-1], f"{label}: uninstalled - takes effect at the next MMI restart")
                    self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), self.before)
                    self.assertIn(f"{label}: uninstalled, pending restart", self.gr("status", shell=sh).stdout.splitlines())
                    fakeunit.fake_restart(self.unit)
                    self.assertEqual(self.gr(mod, "uninstall", shell=sh).stdout.splitlines()[-1],
                                     f"{label}: not installed, nothing to do")

    def test_the_demo_line_goes_into_lsd_sh_and_out_again(self):
        lsd = self.hmi("lsd/lsd.sh")
        stock = lsd.read_bytes()
        self.gr("demo", "install")
        self.assertIn((DEMO / "lsd.line").read_text().strip(), lsd.read_text())
        self.gr("demo", "uninstall")
        self.assertEqual(lsd.read_bytes(), stock)

    def test_compat_script_says_why_not_for_this_unit(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        put(self.unit, "mnt/app/greenrows/modules/hello/compat", "#!/bin/sh\necho 'needs another HMI build'\nexit 1\n",
            exe=True)
        fakeunit.set_writable(self.unit / "mnt/app", False)
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.assertIn("hello page: not for this unit: needs another HMI build", self.gr("status").stdout.splitlines())
        r = self.gr("hello", "install")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], "hello page: not for this unit: needs another HMI build (nothing changed)")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_unknown_lsd_sh_is_refused_by_the_package(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        self.hmi("lsd/lsd.sh").write_text(fakeunit.STOCK_LSD + "# another train\n")
        fakeunit.set_writable(self.unit / "mnt/app", False)
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        r = self.gr("demo", "install")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1],
                         "demo add-on: refused: lsd.sh is not one this package knows (nothing changed)")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_installer_refusal_is_passed_on(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        put(self.unit, "mnt/app/eso/hmi/engdefs/Hello.esd", "screen Hello main\n")
        fakeunit.set_writable(self.unit / "mnt/app", False)
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.assertIn("hello page: installed, a different build (uninstall, then install)", self.gr("status").stdout)
        r = self.gr("hello", "install")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], "hello page: refused: another Hello.esd is there (nothing changed)")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_failing_remount_is_refused(self):
        (self.unit / "fakestate/mount.fail").write_text("-uw /mnt/app\n")
        r = self.gr("hello", "install")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1],
                         "hello page: refused: mount -uw /mnt/app failed (nothing changed)")
        self.assertFalse(self.hmi("engdefs/Hello.esd").exists())

    def test_failing_install_says_failed(self):
        put(self.unit, "fakebin/cp", "#!/bin/sh\nexit 1\n", exe=True)  # every copy fails after the remount
        r = self.gr("hello", "install")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1],
                         "hello page: failed: FAILED: copy Hello.esd: the unit is as before (log: /tmp/greenrows.hello.out)")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP + ("fakebin",)),
                         {k: v for k, v in self.before.items() if not k.startswith("fakebin")})

    def test_missing_package(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        shutil.rmtree(self.unit / "mnt/app/greenrows/pkg/hello")
        fakeunit.set_writable(self.unit / "mnt/app", False)
        self.assertIn("hello page: package not in this greenrows build (pkg/hello)", self.gr("status").stdout)
        self.assertEqual(self.gr("hello", "install").returncode, 1)


if __name__ == "__main__":
    unittest.main()
