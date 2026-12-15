#!/usr/bin/env python3
"""Computer side: the generated green-menu page, the command line, prepare / collect.

- render() of the bundled modules equals tests/expected_page.esd (a page change shows up in review as a diff);
- the unit's own GEM parser (AppDevelopment.jar copied off a unit, path in GREENROWS_GEM_JAR; skipped without
  it or a JDK) takes the page with 0 errors, and GEM's own Script element keeps each row's whole command;
- bad module.conf files are refused;
- prepare: an empty card, our card again (scripts replaced, logs and runs kept, NO_INSTALL gone), a foreign card
  refused, a copy that differs from the build refused;
- collect, end to end: a fake unit runs the real audit and drive log onto the card, the card goes to the
  computer, collect copies and checks it (audit raw/ against the unit's own listing) with no problems.

    python3 -m unittest discover -s tests -p test_build.py
"""
from __future__ import annotations

import contextlib
import io

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import fakeunit  # noqa: E402
from fakeunit import run_gr  # noqa: E402
from greenrows import __main__ as cli  # noqa: E402
from greenrows import build, card as audit_card, esd  # noqa: E402
from test_addons import DEMO  # noqa: E402
from test_addons import card_build as full_build  # noqa: E402
from test_audit import add_audit_files  # noqa: E402

GEM_JAR = Path(os.environ.get("GREENROWS_GEM_JAR", "/nonexistent/AppDevelopment.jar"))
HAVE_JDK = bool(shutil.which("javac") and shutil.which("java"))
EXPECTED = HERE / "expected_page.esd"


def card_build(tmp: Path, version: int = 1) -> Path:
    """A card of the bundled modules only."""
    return full_build(tmp, version, extra=())



def quiet(fn, *args):
    """fn(*args) with its stdout/stderr kept out of the test output."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return fn(*args)

class Page(unittest.TestCase):
    def test_render_matches_the_checked_in_page(self):
        self.assertEqual(esd.render(esd.read_modules(ROOT / "modules")),
                         EXPECTED.read_text())

    def test_rows(self):
        page = esd.render(esd.read_modules(ROOT / "modules"))
        labels = [ln.split('"')[1] for ln in page.splitlines() if ln.strip().startswith("label")]
        self.assertEqual(labels[0], "greenrows: status")
        self.assertEqual(labels[-1], "uninstall greenrows")
        self.assertEqual(labels[1:4], ["telnet: off", "telnet: on (every boot)", "telnet: on till restart"])
        self.assertIn("audit to card now", labels)
        self.assertIn("Wi-Fi: set from card WIFI/hotspot.txt", labels)
        self.assertIn('"/mnt/app/greenrows/greenrows.sh wifi restore"', page)
        self.assertEqual(page.count("value sys 1 0x0102 "), len(labels))

    def test_bad_module_conf_is_refused(self):
        good = "name=x\nkind=switch\nlabel=x\norder=1\n"
        for conf in (good.replace("name=x", "name=y"), good.replace("kind=switch", "kind=other"),
                     good.replace("label=x", 'label=a "b"'), good.replace("label=x", "label=" + "x" * 41),
                     good.replace("order=1", "order=first"), good.replace("label=x\n", ""),
                     good + "verbs=go\nrow.go=x\n",
                     good.replace("kind=switch", "kind=action") + "verbs=go\n",
                     good.replace("kind=switch", "kind=action") + "verbs=Go\nrow.Go=x\n",
                     good.replace("kind=switch", "kind=action") + 'verbs=go\nrow.go=a "b"\n'):
            with self.subTest(conf=conf), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "x").mkdir()
                (Path(tmp) / "x/module.conf").write_text(conf)
                with self.assertRaises(esd.EsdError):
                    esd.read_modules(Path(tmp))

    @unittest.skipUnless(HAVE_JDK and GEM_JAR.is_file(), "no JDK, or GREENROWS_GEM_JAR is not the unit's AppDevelopment.jar")
    def test_the_units_gem_parses_the_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = subprocess.run(["javac", "--release", "8", "-nowarn", "-d", tmp, "-cp", str(GEM_JAR),
                                str(HERE / "GemPageCheck.java")], capture_output=True, text=True)
            self.assertEqual(c.returncode, 0, c.stderr)
            r = subprocess.run(["java", "-cp", os.pathsep.join((tmp, str(GEM_JAR))), "GemPageCheck",
                                str(EXPECTED), tmp], capture_output=True, text=True,
                               timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("start 0 screens 2 errors 0", r.stdout)
            page = EXPECTED.read_text().splitlines()
            want = [f"row {v.split(chr(34))[1]}|{lb.split(chr(34))[1]}"
                    for v, lb in zip(page, page[1:]) if v.strip().startswith("value sys") and "label" in lb]
            self.assertEqual([ln for ln in r.stdout.splitlines() if ln.startswith("row ")], want)


class BuildCli(unittest.TestCase):
    def test_a_module_that_does_not_build_stops_the_build_unless_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, bad = Path(tmp) / "o", Path(tmp) / "demo"
            shutil.copytree(DEMO, bad)
            (bad / "build").write_text("#!/bin/sh\necho no compiler here; exit 1\n")
            self.assertEqual(quiet(cli.main, ["build", "--out", str(out), "--modules", str(bad)]), 1)
            self.assertFalse((out / build.CARD_DIR).exists())
            self.assertEqual(quiet(cli.main, ["build", "--out", str(out), "--modules", str(bad), "--without", "demo"]), 0)
            self.assertTrue((out / build.CARD_DIR / "GREENROWS/BUILD").is_file())
            self.assertFalse((out / build.CARD_DIR / "GREENROWS/unit/pkg/demo").exists())

    def test_relative_paths_work_with_a_build_hook(self):
        # the hook runs with its module folder as cwd: --modules and --out given relative to here must work
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(DEMO, Path(tmp) / "mods/demo")
            old = os.getcwd()
            os.chdir(tmp)
            try:
                rc = quiet(cli.main, ["build", "--out", "o", "--modules", "mods"])
            finally:
                os.chdir(old)
            self.assertEqual(rc, 0)
            pkg = Path(tmp) / "o" / build.CARD_DIR / "GREENROWS/unit/pkg/demo"
            self.assertTrue((pkg / "lsd.line").is_file())
            self.assertFalse((Path(tmp) / "mods/demo/o").exists(), "the hook wrote under the module folder")

    def test_a_module_named_like_a_core_action_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = Path(tmp) / "status"
            m.mkdir()
            (m / "module.conf").write_text("name=status\nkind=action\nlabel=x\norder=1\n")
            with self.assertRaisesRegex(build.BuildError, "greenrows.sh's own actions"):
                build.find_modules([m])

    def test_cli_version_is_the_build_time_and_goes_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            versions = []
            for n in (1, 2):
                self.assertEqual(quiet(cli.main, ["build", "--out", f"{tmp}/o{n}", "--modules", str(DEMO)]), 0)
                card = Path(tmp) / f"o{n}" / build.CARD_DIR
                versions.append(int((card / "GREENROWS/VERSION").read_text()))
                self.assertTrue((card / "GREENROWS/unit/pkg/demo/demo.jar").is_file())
                time.sleep(1.1)
            self.assertLess(versions[0], versions[1])
            self.assertLess(versions[1], 2 ** 31 - 1)   # pdksh arithmetic on a 32-bit unit

    def test_crlf_module_files_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = Path(tmp) / "win"
            shutil.copytree(ROOT / "modules/telnet", m)
            conf = m / "module.conf"
            conf.write_bytes(conf.read_bytes().replace(b"\n", b"\r\n").replace(b"name=telnet", b"name=win"))
            with self.assertRaisesRegex(build.BuildError, "CR \\(Windows\\) line ends"):
                full_build(Path(tmp), 1, extra=(m,))

    def test_a_brace_in_a_row_label_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = Path(tmp) / "br"
            m.mkdir()
            (m / "module.conf").write_text("name=br\nkind=action\nlabel=x\norder=1\nverbs=go\nrow.go=a } b\n")
            with self.assertRaises(esd.EsdError):
                esd.read_modules(Path(tmp))

    def test_two_modules_with_one_name_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            twin = Path(tmp) / "twin"
            shutil.copytree(ROOT / "modules/telnet", twin)
            with self.assertRaisesRegex(build.BuildError, "two modules named telnet"):
                build.find_modules([ROOT / "modules", twin])

    def test_build_id_follows_the_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            for d in ("a", "b", "c"):
                (t / d).mkdir()
            a = full_build(t / "a", 1, extra=())
            b = full_build(t / "b", 1, extra=())
            c = full_build(t / "c", 1)   # with the demo add-on
            ida, idb, idc = ((x / "GREENROWS/BUILD").read_text() for x in (a, b, c))
            self.assertRegex(ida, r"^[0-9a-f]{16}\n$")
            self.assertEqual(ida, idb)
            self.assertNotEqual(ida, idc)


class Prepare(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grprep"))
        self.src = card_build(self.tmp)
        self.card = self.tmp / "CARD"
        self.card.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_zip_unzipped_onto_a_card_is_the_prepared_card(self):
        import zipfile
        z = self.tmp / "greenrows-card.zip"
        self.assertEqual(quiet(cli.main, ["zip", "--build", str(self.src), "--out", str(z)]), 0)
        audit_card.prepare(self.card, self.src)
        un = self.tmp / "UNZIPPED"
        with zipfile.ZipFile(z) as zf:
            zf.extractall(un)
        def tree(root):
            return {p.relative_to(root).as_posix(): (p.read_bytes() if p.is_file() else None)
                    for p in root.rglob("*")}
        self.assertEqual(tree(un), tree(self.card))
        self.assertIn("MHS2_LOG", tree(un))           # the empty folders the modules write to are in too
        self.assertEqual(audit_card.check_card_copy(un), [])

    def test_empty_card(self):
        (self.card / ".Spotlight-V100").mkdir()
        (self.card / "WMPInfo.xml").write_text("<DeviceInfo/>")   # what the MMI leaves on a card
        out = audit_card.prepare(self.card, self.src)
        self.assertIn("made the greenrows card", out[0])
        for d in ("MHS2_LOG", "MHS2_AUDIT", "WIFI", "GREENROWS/unit/modules/telnet"):
            self.assertTrue((self.card / d).is_dir(), d)
        self.assertEqual((self.card / "dlphi.sh").read_bytes(), (self.src / "dlphi.sh").read_bytes())
        self.assertEqual(audit_card.check_card_copy(self.card), [])

    def test_wifi_file_is_made_once_and_kept(self):
        audit_card.prepare(self.card, self.src)
        f = self.card / "WIFI/hotspot.txt"
        self.assertIn("\n#password=", f.read_text())
        self.assertFalse([ln for ln in f.read_text().splitlines() if ln and not ln.startswith("#")])
        f.write_text("password=Mine_1234\n")
        audit_card.prepare(self.card, card_build(self.tmp, 2))
        self.assertEqual(f.read_text(), "password=Mine_1234\n")

    def test_our_card_again_keeps_logs_and_runs(self):
        audit_card.prepare(self.card, self.src)
        sw = self.card / "GREENROWS"
        (sw / "install.log").write_text("DONE: greenrows 1 installed\n")
        (sw / "NO_INSTALL").write_text("uninstalled\n")
        (self.card / "MHS2_LOG/run1").mkdir()
        (self.card / "MHS2_LOG/run1/END").write_text("x\n")
        (self.card / "._dlphi.sh").write_text("apple")
        out = audit_card.prepare(self.card, card_build(self.tmp, 2))
        self.assertIn("updated the greenrows card", out[0])
        self.assertIn("version 2", out[0])
        self.assertEqual((sw / "install.log").read_text(), "DONE: greenrows 1 installed\n")
        self.assertFalse((sw / "NO_INSTALL").exists())
        self.assertFalse((self.card / "._dlphi.sh").exists())
        self.assertTrue((self.card / "MHS2_LOG/run1/END").is_file())

    def test_a_card_with_only_our_folders_and_scripts_is_ours(self):
        (self.card / "dlphi.sh").write_text("old")
        (self.card / "MHS2_LOG/run3").mkdir(parents=True)
        audit_card.prepare(self.card, self.src)
        self.assertTrue((self.card / "MHS2_LOG/run3").is_dir())

    def test_foreign_card_is_refused(self):
        for junk in ("photos", "MHS2_LOG"):
            with self.subTest(junk=junk):
                shutil.rmtree(self.card)
                self.card.mkdir()
                (self.card / junk).mkdir()
                with self.assertRaises(audit_card.CardError):
                    audit_card.prepare(self.card, self.src)
                self.assertFalse((self.card / "dlphi.sh").exists())

    def test_no_build_is_refused(self):
        with self.assertRaisesRegex(audit_card.CardError, "greenrows build"):
            audit_card.prepare(self.card, self.tmp / "nothing")

    def test_bad_copy_is_refused(self):
        audit_card.prepare(self.card, self.src)
        (self.card / "GREENROWS/unit/lib.sh").write_text("broken")
        self.assertEqual(audit_card.check_card_copy(self.card), ["lib.sh"])


class Listing(unittest.TestCase):
    def test_sizes_names_without_case_and_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            (raw / "nor").mkdir(parents=True)
            (raw / "nor/MMX_FS0.BIN").write_bytes(b"x" * 10)
            (raw / "nor/b.txt").write_bytes(b"y" * 3)
            (raw / "nor/c.bin.part1").write_bytes(b"z")
            (raw / "extra").write_bytes(b"e")
            listing = ("/fs/sdb0/MHS2_AUDIT/run1/raw:\n"
                       "drwxrwxrwx  2 root root 0 Jan 01 00:01 nor\n\n"
                       "/fs/sdb0/MHS2_AUDIT/run1/raw/nor:\n"
                       "-rw-rw-rw-  1 root root 10 Jan 01 00:01 mmx_fs0.bin\n"
                       "-rw-rw-rw-  1 root root 4 Jan 01 00:01 b.txt\n"
                       "-rw-rw-rw-  1 root root 9 Jan 01 00:01 c.bin.part1\n"
                       "-rw-rw-rw-  1 root root 9 Jan 01 00:01 gone.txt\n")
            self.assertEqual(audit_card.check_listing(raw, listing),
                             ["size differs (unit 4, computer 3): raw/nor/b.txt", "missing on the computer: raw/nor/gone.txt",
                              "not in the unit's listing: raw/extra"])


class Collect(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grcoll"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        add_audit_files(self.unit)
        fakeunit.install_tree(self.unit, ("audit", "drivelog"))
        fakeunit.set_writable(self.unit / "net/rcc", False)

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    def wait(self, path: Path, timeout: float = 90) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline and not path.exists():
            time.sleep(0.1)
        self.assertTrue(path.exists(), path)

    def test_end_to_end(self):
        card = self.tmp / "CARD"
        card.mkdir()
        audit_card.prepare(card, full_build(self.tmp, extra=(DEMO,)))
        (card / "WIFI/hotspot.txt").write_text("password=Secret_123\n")
        (card / "GREENROWS/install.log").write_text("=== install\nDONE: greenrows 1 installed (was 0)\n")
        shutil.copytree(card, self.unit / "fs/sdb0")
        fakeunit.insert_card(self.unit, "sdb0")
        r = run_gr(self.unit, ["audit", "run"])
        self.assertIn("audit started", r.stdout)
        self.wait(self.unit / "fs/sdb0/MHS2_AUDIT/run1/RESULT")
        while any(fakeunit.alive(p) for p in fakeunit.pids(self.unit)):
            time.sleep(0.05)
        run_gr(self.unit, ["drivelog", "once"])
        self.wait(self.unit / "fs/sdb0/MHS2_LOG/run1/ticks/t3.txt")
        run_gr(self.unit, ["drivelog", "off"])
        self.wait(self.unit / "fs/sdb0/MHS2_LOG/run1/END", 30)
        other = self.unit / "fs/sdb0/demo_log"
        fakeunit.set_writable(other, True)
        (other / "A001.CSV").write_text("unix_ms,x\n1765600000000,1\n")
        time.sleep(0.3)
        back = self.tmp / "back"
        fakeunit.pull_card(self.unit, "sdb0", keep=back)
        report, problems = audit_card.collect(back, self.tmp / "out")
        text = "\n".join(report)
        self.assertEqual([p for p in problems if "_fs0.bin is" not in p], [], text)  # the fake NOR dumps are small
        self.assertRegex(text, r"MHS2_AUDIT run1 finished, (complete|degraded)")
        self.assertIn("MHS2_LOG: 1 run(s)", text)
        self.assertIn("stopped by switch", text)
        self.assertIn("demo_log/: 1 entries copied", text)
        self.assertIn("GREENROWS/install.log: DONE: greenrows 1 installed (was 0)", text)
        out = self.tmp / "out"
        self.assertTrue((out / "MHS2_LOG/run1/cpu.csv").is_file())
        self.assertTrue((out / "MHS2_AUDIT/run1/raw").is_dir())
        self.assertTrue((out / "collect-report.txt").is_file())
        self.assertTrue((out / "demo_log/A001.CSV").is_file())
        self.assertFalse((out / "WIFI").exists())   # the hotspot password never leaves the card
        # a changed file on the computer's copy shows up against the unit's listing
        f = next(p for p in (out / "MHS2_AUDIT/run1/raw").rglob("*") if p.is_file() and p.stat().st_size > 2)
        f.write_bytes(f.read_bytes()[:-1])
        self.assertTrue(any("size differs" in p for p in audit_card.verify_run(out / "MHS2_AUDIT/run1")))

    def test_empty_card_says_nothing_yet(self):
        card = self.tmp / "CARD"
        card.mkdir()
        audit_card.prepare(card, card_build(self.tmp))
        with self.assertRaisesRegex(audit_card.CardError, "nothing from the unit yet"):
            audit_card.collect(card, self.tmp / "out")


if __name__ == "__main__":
    unittest.main()
