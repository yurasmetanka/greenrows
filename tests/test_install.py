#!/usr/bin/env python3
"""The card installer on a fake MMX: the card as build.assemble makes it, run as the RCC would (dlphi.sh at
each insert).

Fresh install (lsd.sh as shipped, with an add-on's line in it, another software's with odd bytes, ones it must
not edit), same version -> nothing, NO_INSTALL, a damaged card -> refused and nothing changed, a failure after
the swap -> no VERSION and the next insert installs again, an upgrade keeps conf/ and the running drive logger,
uninstall puts back the lsd.sh it found byte for byte, an add-on's own lsd.sh line next to ours in both orders,
the rescue marker.

    python3 -m unittest discover -s tests -p test_install.py
"""
from __future__ import annotations

import re
import shutil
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
from fakeunit import SHELLS, put, run_gr, run_sh  # noqa: E402
from greenrows import build  # noqa: E402
from test_addons import DEMO, HELLO, card_build  # noqa: E402

SKIP = ("tmp", "fakestate", "fs")
STOCK = fakeunit.STOCK_LSD
DEMO_LINE = (DEMO / "pkg-src/lsd.line").read_text().strip()


def lib_value(name: str) -> str:
    """A single-quoted NAME='...' value from unit/lib.sh (the boot line, the anchor)."""
    return re.search(rf"^{name}='(.*)'$", (ROOT / "unit/lib.sh").read_text(), re.M).group(1)


GR_LINE = lib_value("LSD_LINE")
ANCHOR = lib_value("LSD_ANCHOR")


def edited(text: str, before: str | None = None, after: str | None = None) -> str:
    """text with `before` on the line ahead of the anchor and `after` on the line behind it."""
    return text.replace(ANCHOR + "\n", (before + "\n" if before else "") + ANCHOR + "\n" + (after + "\n" if after else ""), 1)


V = {"lsd.sh.gr": edited(STOCK, GR_LINE), "lsd.sh.demo": edited(STOCK, after=DEMO_LINE),
     "lsd.sh.gr-demo": edited(STOCK, GR_LINE, DEMO_LINE)}
# another software's lsd.sh: tabs, backslashes, quotes, globs, $, leading/trailing blanks, empty lines, CR inside
ODD = ("#!/bin/sh\n\t# tab-indented comment\\\n  echo 'a\\nb' \"$X\"   \n\nfor f in *; do :; done\t\n"
       "VMOPTIONS=\"\"\n" + ANCHOR + "\n   \nX='\\\\'\r here\n-n\n-e \\t\n$J9 $VMOPTIONS &\n")


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grinst"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        self.cards = {}

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    # helpers
    def fresh(self) -> None:
        self.tearDown()
        self.setUp()

    def card(self, version: int = 1, name: str = "v") -> Path:
        if name not in self.cards:
            (self.tmp / f"c-{name}").mkdir()
            self.cards[name] = card_build(self.tmp / f"c-{name}", version)
        return self.cards[name]

    def insert(self, card: Path, slot: str = "sdb0", extra: dict[str, str] | None = None) -> Path:
        dst = self.unit / "fs" / slot
        if dst.exists():
            fakeunit.pull_card(self.unit, slot)
        shutil.copytree(card, dst)
        for rel, data in (extra or {}).items():
            put(dst, rel, data)
        (dst / "MHS2_LOG").mkdir(exist_ok=True)
        return fakeunit.insert_card(self.unit, slot)

    def dlphi(self, slot: str = "sdb0", shell: str = "sh"):
        return run_sh(self.unit, self.unit / "net/mmx/fs" / slot / "dlphi.sh", [], shell)

    def lsd(self) -> Path:
        return self.unit / "mnt/app/eso/hmi/lsd/lsd.sh"

    def set_lsd(self, text: str) -> None:
        fakeunit.set_writable(self.unit / "mnt/app", True)
        self.lsd().write_text(text)
        fakeunit.set_writable(self.unit / "mnt/app", False)

    def sbdir(self) -> Path:
        return self.unit / "mnt/app/greenrows"

    def mounts(self) -> list[str]:
        """the /mnt/app remounts so far (a card's own remount at insert is not one)"""
        p = self.unit / "fakestate/mount.log"
        return [ln for ln in (p.read_text() if p.exists() else "").splitlines() if ln.endswith("/mnt/app")]

    def forget_repair(self) -> None:
        """what an MMI restart does to the once-per-start repair flag (/tmp is RAM)"""
        (self.unit / "tmp/greenrows.repair.tried").unlink(missing_ok=True)

    def drop_page(self) -> None:
        fakeunit.set_writable(self.unit / "mnt/app", True)
        (self.unit / "mnt/app/eso/hmi/engdefs/GreenRows.esd").unlink()
        fakeunit.set_writable(self.unit / "mnt/app", False)

    def log(self, slot: str = "sdb0") -> str:
        p = self.unit / "fs" / slot / "GREENROWS/install.log"
        return p.read_text() if p.exists() else ""

    # tests
    def test_fresh_install_on_stock(self):
        for i, sh in enumerate(SHELLS):
            with self.subTest(shell=sh):
                if i:
                    self.fresh()
                self.insert(self.card())
                r = self.dlphi(shell=sh)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertRegex(self.log(), r"DONE: greenrows 1 installed \(was 0\); build [0-9a-f]{16}; "
                                             r"boot hook: installed")
                self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
                self.assertEqual((self.sbdir() / "VERSION").read_text(), "1\n")
                self.assertEqual((self.unit / "mnt/app/eso/hmi/engdefs/GreenRows.esd").read_bytes(),
                                 (self.card() / "GREENROWS/unit/GreenRows.esd").read_bytes())
                self.assertEqual((self.unit / "mnt/app/eso/hmi/lsd/lsd.sh.greenrows-orig").read_text(), STOCK)
                self.assertFalse(any(p.name.endswith((".part", ".new", ".old")) or p.name in ("greenrows.new",)
                                     for p in (self.unit / "mnt/app").rglob("*")))
                self.assertFalse((self.unit / "mnt/app/eso").stat().st_mode & 0o200, "mnt/app left writable")
                st = run_gr(self.unit, ["status"], sh).stdout.splitlines()
                self.assertEqual(st[0], "greenrows 1, boot hook: installed")
                self.assertIn("telnet: off - pf enabled (telnet closed)", st)
                self.assertIn("demo add-on: not installed", st)

    def test_fresh_install_with_an_addon_line_in(self):
        self.set_lsd(V["lsd.sh.demo"])
        self.insert(self.card())
        self.dlphi()
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr-demo"])
        self.assertIn("boot hook: installed", self.log())

    def test_another_softwares_lsd_sh_gets_the_line_and_comes_back_byte_for_byte(self):
        for i, sh in enumerate(SHELLS):
            with self.subTest(shell=sh):
                if i:
                    self.fresh()
                self.set_lsd(ODD)
                self.insert(self.card())
                self.dlphi(shell=sh)
                self.assertIn("boot hook: installed", self.log())
                self.assertEqual(self.lsd().read_bytes(), edited(ODD, GR_LINE).encode())
                r = run_gr(self.unit, ["uninstall"], sh)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.lsd().read_bytes(), ODD.encode())
                self.assertFalse((self.unit / "mnt/app/eso/hmi/lsd/lsd.sh.greenrows-orig").exists())

    def test_an_lsd_sh_it_must_not_edit_installs_without_the_hook(self):
        cases = {"no start line": STOCK.replace(ANCHOR, "# another train"),
                 "two start lines": STOCK + ANCHOR + "\n",
                 "no newline at the end": STOCK.rstrip("\n"),
                 "CRLF": STOCK.replace("\n", "\r\n")}
        for name, text in cases.items():
            with self.subTest(case=name):
                self.fresh()
                self.set_lsd(text)
                self.insert(self.card())
                self.dlphi()
                self.assertRegex(self.log(), r"boot hook: not installed: .*; switches hold till restart only")
                self.assertEqual(self.lsd().read_bytes(), text.encode())
                self.assertFalse((self.unit / "mnt/app/eso/hmi/lsd/lsd.sh.greenrows-orig").exists())
                self.assertFalse(any(p.name.startswith("lsd.sh.greenrows") for p in self.lsd().parent.iterdir()))
                st = run_gr(self.unit, ["status"]).stdout.splitlines()
                self.assertEqual(st[0], "greenrows 1, boot hook: not installed (settings are not applied at boot)")

    def test_lsd_sh_that_cannot_be_put_over_is_left_as_it_was(self):
        # mv onto lsd.sh fails (a full or read-only flash): lsd.sh is the old file, no temp file or backup left
        put(self.unit, "fakebin/mv", '#!/bin/sh\ncase "$3" in */lsd.sh) exit 1;; esac\nexec /bin/mv "$@"\n', exe=True)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("boot hook: not installed: lsd.sh could not be written", self.log())
        self.assertEqual(self.lsd().read_text(), STOCK)
        self.assertEqual(sorted(p.name for p in self.lsd().parent.iterdir() if p.name.startswith("lsd.sh")), ["lsd.sh"])

    def test_same_version_does_nothing_and_no_install_marker(self):
        self.insert(self.card())
        self.dlphi()
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.insert(self.card())
        self.dlphi()
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)
        self.assertNotIn("DONE", self.log())  # the installer never ran
        # a fresh unit and a card that says NO_INSTALL: nothing at all
        self.fresh()
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.insert(self.card(), extra={"GREENROWS/NO_INSTALL": "uninstalled\n"})
        r = self.dlphi()
        self.assertEqual(r.returncode, 0)
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_the_same_card_puts_back_a_page_and_boot_line_a_software_update_took(self):
        for i, sh in enumerate(SHELLS):
            with self.subTest(shell=sh):
                if i:
                    self.fresh()
                self.insert(self.card())
                self.dlphi(shell=sh)
                run_gr(self.unit, ["telnet", "on"], sh)
                installed = fakeunit.snapshot(self.unit, skip=SKIP)
                # a software update: stock lsd.sh, no page; greenrows' own tree and its saved switch stay
                self.set_lsd(STOCK)
                self.drop_page()
                self.insert(self.card())
                self.dlphi(shell=sh)
                self.assertIn("putting back: the page the boot line", self.log())
                self.assertIn("DONE: greenrows 1 repaired; boot hook: installed", self.log())
                self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), installed)
                self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
                # only the page gone (after another restart): only the page comes back
                self.forget_repair()
                self.drop_page()
                self.insert(self.card())
                self.dlphi(shell=sh)
                self.assertIn("putting back: the page\n", self.log())
                self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), installed)

    def test_an_installed_card_again_writes_nothing_not_even_a_log_line(self):
        self.insert(self.card())
        self.dlphi()
        mounts = self.mounts()
        self.assertTrue(mounts)   # the install's own remounts are seen
        self.insert(self.card())   # a fresh copy of the card: no install.log on it
        self.dlphi()
        self.assertEqual((self.log(), self.mounts()), ("", mounts))
        # nor when lsd.sh can't take the boot line: no retry at every insert
        self.fresh()
        self.set_lsd(STOCK.replace(ANCHOR, "# another train"))
        self.insert(self.card())
        self.dlphi()
        self.assertIn("boot hook: not installed", self.log())
        mounts = self.mounts()
        self.assertTrue(mounts)   # the install's own remounts are seen
        self.insert(self.card())   # a fresh copy of the card: no install.log on it
        self.dlphi()
        self.assertEqual((self.log(), self.mounts()), ("", mounts))

    def test_a_repair_that_cannot_write_is_tried_once_per_mmi_start(self):
        self.insert(self.card())
        self.dlphi()
        self.set_lsd(STOCK)
        put(self.unit, "fakebin/mv", '#!/bin/sh\ncase "$3" in */lsd.sh) exit 1;; esac\nexec /bin/mv "$@"\n', exe=True)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("boot hook: not installed: lsd.sh could not be written", self.log())
        mounts = self.mounts()
        self.insert(self.card())
        self.dlphi()
        self.assertEqual((self.log(), self.mounts()), ("", mounts))   # not again before a restart
        self.forget_repair()
        (self.unit / "fakebin/mv").unlink()
        self.insert(self.card())
        self.dlphi()
        self.assertIn("DONE: greenrows 1 repaired; boot hook: installed", self.log())
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])

    def test_a_repair_puts_back_the_units_own_page_with_rows_added_over_wifi(self):
        self.insert(self.card())
        self.dlphi()
        page = self.sbdir() / "GreenRows.esd"
        fakeunit.set_writable(self.unit / "mnt/app", True)
        page.write_text(page.read_text() + 'script\n    value sys 1 0x0102 "x"\n    label "added on the unit"\n')
        fakeunit.set_writable(self.unit / "mnt/app", False)
        self.drop_page()
        self.insert(self.card())
        self.dlphi()
        self.assertIn("DONE: greenrows 1 repaired", self.log())
        self.assertEqual((self.unit / "mnt/app/eso/hmi/engdefs/GreenRows.esd").read_text(), page.read_text())

    def test_an_upgrade_keeps_an_installed_addon_the_new_card_lacks(self):
        self.insert(self.card())
        self.dlphi()
        self.assertEqual(run_gr(self.unit, ["demo", "install"]).returncode, 0)
        (self.tmp / "c-nodemo").mkdir()
        self.insert(card_build(self.tmp / "c-nodemo", 2, extra=(HELLO,)))
        self.dlphi()
        self.assertIn("kept add-on demo: installed, not on this card", self.log())
        self.assertIn("DONE: greenrows 2 installed (was 1)", self.log())
        self.assertTrue((self.sbdir() / "pkg/demo/demo.jar").is_file())
        self.assertNotIn("demo add-on", (self.sbdir() / "GreenRows.esd").read_text())   # the page is the card's
        r = run_gr(self.unit, ["uninstall"])
        self.assertEqual(r.returncode, 1, r.stdout)   # still waits for the add-on
        self.assertIn("demo add-on", r.stdout.splitlines()[-1])
        # no row for it on this page: the rescue marker on this card (which lacks it) runs the unit's kept copy
        self.insert(card_build(self.tmp / "c-nodemo", 2, extra=(HELLO,)), extra={"GREENROWS/uninstall-demo": ""})
        self.dlphi()
        rescue = (self.unit / "fs/sdb0/GREENROWS/rescue-demo.log").read_text()
        self.assertIn("the unit kept it", rescue)
        self.assertIn("rc=0", rescue)
        self.assertFalse((self.unit / "mnt/app/eso/hmi/lsd/jars/demo.jar").exists())
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
        self.assertEqual(run_gr(self.unit, ["uninstall"]).returncode, 0)
        self.assertEqual(self.lsd().read_text(), STOCK)
        # an add-on that is not installed is not kept
        self.fresh()
        self.insert(self.card())
        self.dlphi()
        (self.tmp / "c-nodemo2").mkdir()
        self.insert(card_build(self.tmp / "c-nodemo2", 2, extra=(HELLO,)))
        self.dlphi()
        self.assertFalse((self.sbdir() / "modules/demo").exists())

    def test_a_start_line_after_a_continued_line_is_not_edited(self):
        text = STOCK.replace(ANCHOR, "X=1 \\\n" + ANCHOR)
        self.set_lsd(text)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("boot hook: not installed: the line before lsd.sh's start line goes on with a backslash",
                      self.log())
        self.assertEqual(self.lsd().read_text(), text)

    def test_damaged_card_is_refused_and_nothing_changes(self):
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.insert(self.card(), extra={"GREENROWS/unit/modules/telnet/apply": "#!/bin/sh\necho evil\n"})
        self.dlphi()
        self.assertIn("REFUSED: card copy damaged: modules/telnet/apply", self.log())
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_no_main_screen_is_refused(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        (self.unit / "mnt/app/eso/hmi/engdefs/main.esd").write_text("screen other\n")
        fakeunit.set_writable(self.unit / "mnt/app", False)
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("REFUSED: no 'screen main'", self.log())
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_failure_after_the_swap_leaves_no_version_and_the_next_insert_installs(self):
        fakeunit.set_writable(self.unit / "mnt/app", True)
        part = self.unit / "mnt/app/eso/hmi/engdefs/GreenRows.esd.part"
        part.mkdir()  # cp onto a folder fails: the page can't be written
        fakeunit.set_writable(self.unit / "mnt/app", False)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("FAILED: GreenRows.esd", self.log())
        self.assertIn("VERSION is not: the next insert of this card installs again", self.log())
        self.assertFalse((self.sbdir() / "VERSION").exists())
        self.assertEqual(self.lsd().read_text(), STOCK)
        self.assertFalse((self.unit / "mnt/app/eso").stat().st_mode & 0o200, "mnt/app left writable")
        fakeunit.set_writable(self.unit / "mnt/app", True)
        shutil.rmtree(part)
        fakeunit.set_writable(self.unit / "mnt/app", False)
        self.insert(self.card())
        self.dlphi()
        self.assertIn("DONE: greenrows 1 installed (was 0)", self.log())
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])

    def test_failure_before_the_swap_keeps_the_old_tree(self):
        self.insert(self.card(1, "v1"))
        self.dlphi()
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        # the copy of the 2nd file fails: a fake cp that works once
        put(self.unit, "fakebin/cp", '#!/bin/sh\nf=$GREENROWS_ROOT/fakestate/cp.n\nn=`cat $f 2>/dev/null || echo 0`\n'
            'echo $((n+1)) > $f\n[ $n -ge 1 ] && exit 1\nexec /bin/cp "$@"\n', exe=True)
        self.insert(self.card(2, "v2"))
        self.dlphi()
        self.assertIn("FAILED: copy ", self.log())
        self.assertIn("the unit is as before", self.log())
        (self.unit / "fakebin/cp").unlink()
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP + ("fakebin",)),
                         {k: v for k, v in before.items() if not k.startswith("fakebin")})

    def test_upgrade_keeps_conf_and_the_one_logger(self):
        self.insert(self.card(1, "v1"))
        self.dlphi()
        r = run_gr(self.unit, ["drivelog", "on"])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        run_gr(self.unit, ["telnet", "on"])
        pid = (self.unit / "tmp/greenrows.drivelog.pid").read_text().split()[0]
        # the new card goes into SD1: the logging card stays in SD2 (pulling it ends the run, by design)
        self.insert(self.card(2, "v2"), "sda0")
        r = self.dlphi("sda0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("DONE: greenrows 2 installed (was 1)", self.log("sda0"))
        self.assertIn("kept the saved switch states", self.log("sda0"))
        self.assertEqual((self.sbdir() / "conf/drivelog").read_text().strip(), "on")
        self.assertEqual((self.sbdir() / "conf/telnet").read_text().strip(), "on")
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
        time.sleep(0.3)
        self.assertEqual([str(p) for p in fakeunit.pids(self.unit) if fakeunit.alive(p)
                          and (self.unit / "tmp/greenrows.drivelog.pid").read_text().split()[0] == str(p)], [pid])
        st = run_gr(self.unit, ["status"]).stdout.splitlines()
        self.assertEqual(st[0], "greenrows 2, boot hook: installed")
        self.assertTrue(any(s.startswith("drive log: on (every boot) - logging to /fs/sdb0 run1 tick") for s in st), st)

    def test_uninstall_restores_the_lsd_sh_it_found(self):
        for start, name in ((STOCK, "stock"), (V["lsd.sh.demo"], "add-on line in")):
            with self.subTest(start=name):
                self.fresh()
                self.set_lsd(start)
                before = fakeunit.snapshot(self.unit, skip=SKIP)
                self.insert(self.card())
                self.dlphi()
                r = run_gr(self.unit, ["uninstall"])
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.lsd().read_text(), start)
                self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)
                self.assertTrue((self.unit / "fs/sdb0/GREENROWS/NO_INSTALL").is_file())
                # the same card back in: stays uninstalled
                self.dlphi()
                self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_an_addon_line_and_ours_in_both_orders(self):
        self.insert(self.card())
        self.dlphi()
        self.assertEqual(run_gr(self.unit, ["demo", "install"]).stdout.splitlines()[-1],
                         "demo add-on: installed - takes effect at the next MMI restart")
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr-demo"])
        self.assertEqual(run_gr(self.unit, ["demo", "uninstall"]).stdout.splitlines()[-1],
                         "demo add-on: uninstalled - takes effect at the next MMI restart")
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
        # the add-on first (as if installed before greenrows), then greenrows' uninstall keeps its line
        run_gr(self.unit, ["demo", "install"])
        run_gr(self.unit, ["demo", "uninstall"])
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])

    def test_uninstall_is_refused_while_an_addon_is_installed(self):
        self.insert(self.card())
        self.dlphi()
        run_gr(self.unit, ["telnet", "on"])
        run_gr(self.unit, ["demo", "install"])
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        r = run_gr(self.unit, ["uninstall"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "uninstall greenrows: refused: uninstall these first, they "
                         "can only be removed from here: demo add-on (nothing changed)")
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)
        self.assertEqual(run_gr(self.unit, ["demo", "uninstall"]).returncode, 0)
        self.assertEqual(run_gr(self.unit, ["uninstall"]).returncode, 0)
        self.assertEqual(self.lsd().read_text(), STOCK)

    def test_two_cards_in_never_reinstall_over_each_other(self):
        # two of our cards in (SD1 and SD2): an older VERSION never goes in, and a card with the same VERSION but
        # other files doesn't either, so the two never swap the tree back and forth at each pass
        self.insert(self.card(5, "v5"), "sdb0")
        self.insert(self.card(3, "v3"), "sda0")
        self.dlphi("sdb0")
        self.dlphi("sda0")
        self.assertEqual((self.sbdir() / "VERSION").read_text(), "5\n")
        (self.tmp / "c-v5b").mkdir()
        self.insert(card_build(self.tmp / "c-v5b", 5, extra=()), "sda0")
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        for slot in ("sdb0", "sda0", "sdb0", "sda0"):
            self.dlphi(slot)
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)
        self.assertNotIn("DONE: greenrows 3", self.log("sda0"))

    def test_a_cut_off_manifest_is_refused(self):
        card = self.card()
        cut = self.tmp / "card-cut"
        shutil.copytree(card, cut)
        m = cut / "GREENROWS/MANIFEST"
        lines = m.read_text().splitlines(keepends=True)
        m.write_text("".join(ln for ln in lines if not ln.rstrip().endswith(" greenrows.sh")))
        before = fakeunit.snapshot(self.unit, skip=SKIP)
        self.insert(cut)
        self.dlphi()
        self.assertIn("REFUSED: card copy damaged: MANIFEST", self.log())
        self.assertEqual(fakeunit.snapshot(self.unit, skip=SKIP), before)

    def test_an_interrupted_swap_keeps_the_saved_switches(self):
        self.insert(self.card(1, "v1"))
        self.dlphi()
        run_gr(self.unit, ["telnet", "on"])
        # power lost between "mv greenrows greenrows.old" and "mv greenrows.new greenrows"
        fakeunit.set_writable(self.unit / "mnt/app", True)
        self.sbdir().rename(self.unit / "mnt/app/greenrows.old")
        fakeunit.set_writable(self.unit / "mnt/app", False)
        self.insert(self.card(2, "v2"))
        self.dlphi()
        self.assertIn("DONE: greenrows 2 installed", self.log())
        self.assertEqual((self.sbdir() / "conf/telnet").read_text().strip(), "on")
        self.assertFalse((self.unit / "mnt/app/greenrows.old").exists())

    def test_rescue_marker(self):
        self.insert(self.card())
        self.dlphi()
        run_gr(self.unit, ["demo", "install"])
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr-demo"])
        self.insert(self.card(), extra={"GREENROWS/uninstall-demo": ""})
        r = self.dlphi()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sw = self.unit / "fs/sdb0/GREENROWS"
        self.assertIn("rc=0", (sw / "rescue-demo.log").read_text())
        self.assertTrue((sw / "uninstall-demo.done").is_file())
        self.assertFalse((sw / "uninstall-demo").exists())
        self.assertEqual(self.lsd().read_text(), V["lsd.sh.gr"])
        self.assertFalse((self.unit / "mnt/app/eso/hmi/lsd/jars/demo.jar").exists())
        # the .done marker never runs again
        self.dlphi()
        self.assertEqual((sw / "rescue-demo.log").read_text().count("=== demo rescue"), 1)

    def test_rescue_marker_for_a_module_the_card_lacks_is_refused(self):
        (self.tmp / "c-small").mkdir()
        self.insert(card_build(self.tmp / "c-small", 1, extra=()), extra={"GREENROWS/uninstall-demo": ""})
        self.dlphi()
        sw = self.unit / "fs/sdb0/GREENROWS"
        self.assertIn("REFUSED: this card has no add-on module demo", (sw / "rescue-demo.log").read_text())
        self.assertTrue((sw / "uninstall-demo").is_file())
        self.assertFalse((sw / "uninstall-demo.done").exists())


class BootLine(unittest.TestCase):
    def test_the_line_is_backgrounded_and_skips_software_updates(self):
        self.assertTrue(GR_LINE.startswith('[ "$RUN_MODE" != swdl ] && [ -x /mnt/app/greenrows/greenrows.sh ] && '))
        self.assertTrue(GR_LINE.endswith(" </dev/null >/dev/null 2>&1 &"))
        self.assertEqual(ANCHOR, fakeunit.LSD_ANCHOR)


class Assemble(unittest.TestCase):
    def test_manifest_covers_every_file_and_mac_side_files_stay_off_the_unit(self):
        tmp = Path(tempfile.mkdtemp(prefix="grasm"))
        try:
            card = card_build(tmp, 3)
            unit = card / "GREENROWS/unit"
            listed = {ln.split()[2] for ln in (card / "GREENROWS/MANIFEST").read_text().splitlines()}
            self.assertEqual(listed, {str(p.relative_to(unit)) for p in unit.rglob("*") if p.is_file()})
            self.assertEqual(sorted(p.name for p in (unit / "modules").iterdir()),
                             ["audit", "demo", "drivelog", "hello", "telnet", "wifi"])
            for gone in ("modules/demo/build", "modules/demo/pkg-src", "lsd",
                         "modules/hello/pkg", "modules/wifi/card-seed"):
                self.assertFalse((unit / gone).exists(), gone)
            self.assertTrue((unit / "pkg/demo/lsd.line").is_file())
            self.assertTrue((unit / "pkg/hello/Hello.esd").is_file())
            self.assertTrue((card / "WIFI/hotspot.txt").is_file())
            self.assertEqual((card / "GREENROWS/CARD_DIRS").read_text().split(),
                             ["GREENROWS", "MHS2_AUDIT", "demo_log", "MHS2_LOG", "WIFI"])
            self.assertEqual((card / "GREENROWS/VERSION").read_text(), "3\n")
            self.assertTrue((card / "dlphi.sh").is_file())
            # rebuilding over an earlier build is fine; over a foreign folder it is refused
            card_build(tmp, 3)
            (tmp / "x").mkdir()
            (tmp / "x/keep").write_text("mine")
            with self.assertRaises(build.BuildError):
                build.assemble(tmp / "x", {}, 3)
        finally:
            shutil.rmtree(tmp)

    def test_without_leaves_a_module_and_its_rows_out(self):
        tmp = Path(tempfile.mkdtemp(prefix="grasm"))
        try:
            card = card_build(tmp, 1, without=frozenset({"demo", "wifi"}))
            unit = card / "GREENROWS/unit"
            self.assertEqual(sorted(p.name for p in (unit / "modules").iterdir()),
                             ["audit", "drivelog", "hello", "telnet"])
            self.assertNotIn("demo", (unit / "GreenRows.esd").read_text())
        finally:
            shutil.rmtree(tmp)

    def test_a_failing_module_build_stops_the_build(self):
        tmp = Path(tempfile.mkdtemp(prefix="grasm"))
        try:
            bad = tmp / "bad"
            shutil.copytree(DEMO, bad)
            (bad / "build").write_text("#!/bin/sh\necho no compiler here; exit 1\n")
            with self.assertRaisesRegex(build.BuildError, "demo: its build failed .*\n.*no compiler here"):
                card_build(tmp, 1, extra=(bad,))
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
