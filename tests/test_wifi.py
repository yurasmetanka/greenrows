#!/usr/bin/env python3
"""GreenRows Wi-Fi hotspot module (rows "Wi-Fi: ...") on a fake MHS2 with a fake `pc` persistence tool.

The hotspot profile is one text value, persistence partition 0x3F57B91D key 2. The module backs it up to the card
(WIFI/original.txt once, WIFI/backup.txt every time), sets password / visible / channel from WIFI/hotspot.txt,
restores the first backup, and only ever writes key 2: never keys 3/4, never another partition, never /mnt/app.

    python3 -m unittest discover -s tests -p test_wifi.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fakeunit  # noqa: E402
from fakeunit import SHELLS, put, run_gr  # noqa: E402

NS = "0x3F57B91D"
RESTART = ("Now restart the MMI for real (knob + both buttons; the 10 s knob hold is only standby) before any Wi-Fi "
           "setting on the screen; status then shows if it stuck")
STOCK_PW = "Stock4Pass99"
CH_RULE = "channel must be 1..11 (2.4 GHz) or 36 40 44 48 149 153 157 161 165 (5 GHz)"


def profile(layout: str = "lines", key0: str = STOCK_PW, bc: str = "false", ch: str = "11") -> str:
    """The hotspot profile text as connectionmanager stores it (one field per line, or all on one line)."""
    inner = [f'"Active": true', '"AuthenticationModel": 1', f'"Channel": {ch}', '"CryptoModel": 7',
             '"Identifier": 1', f'"Key0": "{key0}"', '"KeyNumber": 0', '"Name": "Default WLAN Name"',
             '"SSID": "Audi_MMI_1234"', f'"SSIDBroadcast": {bc}']
    if layout == "real":   # as this unit's pc printed it, live 2026-12-15 (WIFI/pc-read.txt; password replaced)
        return ('{ "Role": 1\n, "WLANAP": { ' + "\n, ".join(inner) + '\n }\n, "WLANActive": true\n'
                ', "WLANClient": [  ]\n }')
    if layout == "one":
        return ('{ "Role": 1, "WLANAP": { ' + ", ".join(inner) + ' }, "WLANActive": true, "WLANClient": [ ] }')
    return ("{\n  \"Role\": 1,\n  \"WLANAP\": {\n" + ",\n".join("    " + f for f in inner) +
            "\n  },\n  \"WLANActive\": true,\n  \"WLANClient\": [ ]\n}")


# pc <type>:<ns>:<key> [value]: values live in fakestate/pc.<ns>:<key>; like the real one it prints its errors on
# stdout and exits 0. fakestate/pc.readonly: writes fail. Every call is logged (writes as "<arg> SET").
FAKE_PC = r'''#!/bin/sh
S="$GREENROWS_ROOT/fakestate"
if [ $# -ge 2 ]; then echo "$1 SET" >> "$S/pc.log"; else echo "$1" >> "$S/pc.log"; fi
[ "$IPL_CONFIG_DIR" = /etc/eso/production ] || { echo "[PersistenceClient::openResult] error: handle == NULL"; exit 0; }
case "$1" in s:*:*|i:*:*) ;; *) echo "usage: pc <type>:<namespace>:<key>"; exit 0 ;; esac
f="$S/pc.${1#?:}"
if [ $# -ge 2 ]; then
  [ -f "$S/pc.readonly" ] && { echo "[PersistenceClient::setResult] error: result == FAILED"; exit 0; }
  printf '%s' "$2" > "$f"
  exit 0
fi
[ -f "$f" ] || { echo "[PersistenceClient::getStringResult] error: result == DOES_NOT_EXIST"; exit 0; }
cat "$f"
echo
'''


class Wifi(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grwifi"))
        self.unit = self.tmp / "unit"
        fakeunit.make_unit(self.unit)
        fakeunit.set_writable(self.unit / "mnt/app", True)
        put(self.unit, "mnt/app/eso/bin/apps/pc", FAKE_PC, exe=True)
        fakeunit.set_writable(self.unit / "mnt/app", False)
        fakeunit.install_tree(self.unit, ("telnet", "wifi"))
        self.set_profile(profile())
        self.state("3", "11")
        self.state("4", "9")
        self.before = fakeunit.snapshot(self.unit, skip=("tmp", "fakestate", "fs"))

    def tearDown(self):
        fakeunit.remove(self.tmp, self.unit)

    # -- helpers
    def state(self, key: str, value: str) -> None:
        (self.unit / f"fakestate/pc.{NS}:{key}").write_text(value)

    def set_profile(self, text: str) -> None:
        self.state("2", text)

    def key2(self) -> str:
        return (self.unit / f"fakestate/pc.{NS}:2").read_text()

    def card(self, name: str = "sdb0", hotspot: str | None = None) -> Path:
        c = fakeunit.insert_card(self.unit, name)
        if hotspot is not None:
            fakeunit.set_writable(c, True)
            put(c, "WIFI/hotspot.txt", hotspot)
            fakeunit.set_writable(c, False)
        return c

    def gr(self, *args: str, shell: str = "sh"):
        return run_gr(self.unit, list(args), shell)

    def last(self, r) -> str:
        return r.stdout.strip().splitlines()[-1]

    def pc_writes(self) -> list[str]:
        log = self.unit / "fakestate/pc.log"
        return [ln for ln in log.read_text().splitlines() if ln.endswith(" SET")] if log.exists() else []

    def assert_unit_unchanged(self):
        self.assertEqual(fakeunit.snapshot(self.unit, skip=("tmp", "fakestate", "fs")), self.before)

    # -- status
    def test_status_shows_the_hotspot(self):
        for layout in ("real", "lines", "one"):
            with self.subTest(layout=layout):
                self.set_profile(profile(layout))
                out = self.gr("status").stdout
                self.assertIn(f"Wi-Fi hotspot: Audi_MMI_1234, hidden, channel 11, password {STOCK_PW}", out)
                self.assertEqual(self.pc_writes(), [])

    def test_status_when_pc_prints_something_else(self):
        (self.unit / f"fakestate/pc.{NS}:2").unlink()
        out = self.gr("status").stdout
        self.assertIn("Wi-Fi hotspot: can't read hotspot: pc printed "
                      "[PersistenceClient::getStringResult] error: result == DOES_NOT_EXIST", out)

    # -- backup
    def test_backup_keeps_the_first_one_and_changes_nothing_on_the_unit(self):
        c = self.card()
        for n, sh in enumerate(SHELLS):
            with self.subTest(shell=sh):
                self.set_profile(profile(key0=f"Other{n}Pass99" if n else STOCK_PW))
                r = self.gr("wifi", "backup", shell=sh)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.last(r), "Wi-Fi hotspot: backed up to /fs/sdb0/WIFI/backup.txt "
                                 "(the first backup stays in WIFI/original.txt)")
                orig = (c / "WIFI/original.txt").read_text()
                self.assertIn(f'"Key0": "{STOCK_PW}"', orig)
                self.assertEqual((c / "WIFI/backup.txt").read_text().split("---\n", 1)[1], self.key2() + "\n")
                self.assertIn("key 3 (default channel) = 11, key 4 (tx power dBm) = 9",
                              (c / "WIFI/backup.txt").read_text())
                self.assertEqual(self.pc_writes(), [])
                self.assert_unit_unchanged()

    def test_backup_needs_our_card(self):
        r = self.gr("wifi", "backup")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.last(r), "Wi-Fi hotspot: no card of ours in SD2 or SD1 (a card greenrows prepare made): "
                                       "nothing done")

    def test_unreadable_profile_is_kept_on_the_card_and_nothing_written(self):
        c = self.card(hotspot="password=NewPass_123\n")
        self.set_profile("value = " + profile())
        for verb in ("backup", "set"):
            with self.subTest(verb=verb):
                r = self.gr("wifi", verb)
                self.assertEqual(r.returncode, 1)
                self.assertIn("can't read hotspot: pc printed value = {", self.last(r))
                self.assertIn("nothing changed", self.last(r))
                self.assertEqual((c / "WIFI/pc-read.txt").read_text(), "value = " + profile() + "\n")
                self.assertFalse((c / "WIFI/original.txt").exists())
                self.assertEqual(self.pc_writes(), [])

    # -- set
    def test_set_changes_only_the_named_fields_in_every_shell(self):
        c = self.card(hotspot="# my hotspot\npassword=NewPass_123\nvisible=yes\nchannel=6\n")
        for layout in ("real", "lines", "one"):
            for sh in SHELLS:
                with self.subTest(layout=layout, shell=sh):
                    self.set_profile(profile(layout))
                    r = self.gr("wifi", "set", shell=sh)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    self.assertEqual(self.key2(), profile(layout, key0="NewPass_123", bc="true", ch="6"))
                    self.assertEqual(self.last(r), "Wi-Fi hotspot: saved: Audi_MMI_1234, visible, channel 6, "
                                     "password NewPass_123. " + RESTART)
                    self.assertIn(f'"Key0": "{STOCK_PW}"', (c / "WIFI/original.txt").read_text())
                    self.assertEqual(self.pc_writes(), [f"s:{NS}:2 SET"])
                    self.assertIn("saved, takes effect at the next MMI restart", self.gr("status").stdout)
                    self.assert_unit_unchanged()
                    (self.unit / "fakestate/pc.log").unlink()
                    fakeunit.fake_restart(self.unit)

    def test_set_only_the_password(self):
        self.card(hotspot="password=Abc#*+_-9\r\nvisible=\r\n")
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.key2(), profile(key0="Abc#*+_-9"))

    def test_bad_files_are_refused_and_nothing_written(self):
        cases = {"password=short7\n": "password must be 8..63 characters",
                 "password=" + "a" * 64 + "\n": "password must be 8..63 characters",
                 'password=has"quote\n': "password may only hold A-Z a-z 0-9 # * + _ -",
                 "password=has space1\n": "password may only hold A-Z a-z 0-9 # * + _ -",
                 "password=back\\slash1\n": "password may only hold A-Z a-z 0-9 # * + _ -",
                 "visible=maybe\n": "visible must be yes or no",
                 "channel=12\n": CH_RULE, "channel=52\n": CH_RULE, "channel=06\n": CH_RULE,
                 "channel=036\n": CH_RULE, "channel=0\n": CH_RULE,
                 "ssid=Mine\n": "unknown line ssid=Mine",
                 "# nothing\npassword=\n": "nothing to change"}
        c = self.card()
        for text, why in cases.items():
            with self.subTest(text=text):
                fakeunit.set_writable(c, True)
                put(c, "WIFI/hotspot.txt", text)
                fakeunit.set_writable(c, False)
                r = self.gr("wifi", "set")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(why, self.last(r))
                self.assertIn("nothing changed", self.last(r))
                self.assertEqual(self.key2(), profile())
                self.assertEqual(self.pc_writes(), [])

    def test_the_example_file_applies_nothing_and_commented_lines_never_apply(self):
        example = (HERE.parent / "modules/wifi/card-seed/WIFI/hotspot.txt").read_text()
        c = self.card(hotspot=example)
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 1)
        self.assertIn("nothing to change", self.last(r))
        fakeunit.set_writable(c, True)
        put(c, "WIFI/hotspot.txt", example + "visible=yes\n")
        fakeunit.set_writable(c, False)
        self.assertEqual(self.gr("wifi", "set").returncode, 0)
        self.assertEqual(self.key2(), profile(bc="true"))

    def test_5ghz_channels_can_be_set(self):
        for ch in ("36", "165"):
            with self.subTest(ch=ch):
                self.set_profile(profile())
                self.card(hotspot=f"channel={ch}\n")
                r = self.gr("wifi", "set")
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertEqual(self.key2(), profile(ch=ch))
                self.assertIn(f"channel {ch} (5 GHz, untested), password", self.last(r))
                fakeunit.fake_restart(self.unit)

    def test_profiles_that_are_not_the_hotspot_shape_are_refused(self):
        self.card(hotspot="password=NewPass_123\n")
        for bad in (profile().replace('"WLANAP"', '"WLANClient"').replace('"WLANClient": [ ]', '"WLANAP": [ ]'),
                    profile().replace('"SSIDBroadcast": false', '"SSIDBroadcast": ,')):
            with self.subTest(bad=bad[:60]):
                self.set_profile(bad)
                r = self.gr("wifi", "set")
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("can't read hotspot", self.last(r))
                self.assertEqual(self.pc_writes(), [])

    def test_a_visible_value_that_is_not_true_false_still_lets_the_password_change(self):
        """Live 2026-12-15: this unit's SSIDBroadcast is not a bare true/false (the screen showed "SSIDE...")."""
        for raw in ('"SSIDEnabled"', "SSIDE_ON"):
            for sh in SHELLS:
                with self.subTest(raw=raw, shell=sh):
                    odd = profile().replace('"SSIDBroadcast": false', f'"SSIDBroadcast": {raw}')
                    self.set_profile(odd)
                    self.assertIn(f"Wi-Fi hotspot: Audi_MMI_1234, visible={raw}, channel 11, password {STOCK_PW}",
                                  self.gr("status", shell=sh).stdout)
                    c = self.card(hotspot="password=NewPass_123\nvisible=yes\n")
                    r = self.gr("wifi", "set", shell=sh)
                    self.assertEqual(r.returncode, 1)
                    self.assertIn(f"visible= can't be changed yet: this unit stores it as {raw}", self.last(r))
                    self.assertEqual(self.pc_writes(), [])
                    fakeunit.set_writable(c, True)
                    put(c, "WIFI/hotspot.txt", "password=NewPass_123\n")
                    fakeunit.set_writable(c, False)
                    r = self.gr("wifi", "set", shell=sh)
                    self.assertEqual(r.returncode, 0, r.stdout)
                    self.assertEqual(self.key2(), odd.replace(STOCK_PW, "NewPass_123"))
                    (self.unit / "fakestate/pc.log").unlink()
                    fakeunit.fake_restart(self.unit)
                    fakeunit.pull_card(self.unit, "sdb0")

    def test_an_unusable_first_backup_stops_every_write(self):
        c = self.card(hotspot="password=NewPass_123\n")
        fakeunit.set_writable(c, True)
        (c / "WIFI").mkdir(exist_ok=True)
        for kind in ("empty", "dir", "not a profile"):
            with self.subTest(kind=kind):
                o = c / "WIFI/original.txt"
                if o.is_dir():
                    o.rmdir()
                o.unlink(missing_ok=True)
                if kind == "empty":
                    o.write_text("")
                elif kind == "dir":
                    o.mkdir()
                else:
                    o.write_text("# x\n---\n" + profile().replace('"WLANAP"', '"Other"') + "\n")
                fakeunit.set_writable(c, False)
                r = self.gr("wifi", "set")
                fakeunit.set_writable(c, True)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("WIFI/original.txt", self.last(r))
                self.assertIn("nothing changed", self.last(r))
                self.assertEqual(self.pc_writes(), [])
                self.assertEqual(self.key2(), profile())

    def test_a_stock_password_outside_the_rule_is_still_backed_up_and_can_be_replaced(self):
        c = self.card(hotspot="password=NewPass_123\n")
        self.set_profile(profile(key0="bad"))
        for verb in ("backup", "set", "backup"):
            with self.subTest(verb=verb):
                self.assertEqual(self.gr("wifi", verb).returncode, 0, verb)
        self.assertIn('"Key0": "bad"', (c / "WIFI/original.txt").read_text())
        self.assertEqual(self.key2(), profile(key0="NewPass_123"))

    def test_restore_never_writes_a_password_the_unit_would_reject(self):
        c = self.card()
        fakeunit.set_writable(c, True)
        put(c, "WIFI/original.txt", "# x\n---\n" + profile(key0="bad") + "\n")
        fakeunit.set_writable(c, False)
        self.set_profile(profile(key0="Other_Pass1"))
        r = self.gr("wifi", "restore")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("password must be 8..63 characters", self.last(r))
        self.assertEqual(self.pc_writes(), [])

    def test_no_write_while_an_audit_runs(self):
        self.card(hotspot="password=NewPass_123\n")
        self.assertEqual(self.gr("wifi", "backup").returncode, 0)
        self.set_profile(profile(key0="Other_Pass1"))
        audit = subprocess.Popen(["sleep", "60"])   # a stand-in audit (cleanup kills it by its pid file)
        self.addCleanup(audit.wait)
        (self.unit / "tmp/greenrows.audit.pid").write_text(f"{audit.pid}\n")
        for verb in ("set", "restore"):
            with self.subTest(verb=verb):
                r = self.gr("wifi", verb)
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("an audit is running", self.last(r))
                self.assertEqual(self.pc_writes(), [])

    def test_a_setting_given_twice_is_refused(self):
        self.card(hotspot="password=NewPass_123\npassword=\nvisible=yes\n")
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 1)
        self.assertIn("password= is there twice", self.last(r))
        self.assertEqual(self.pc_writes(), [])

    def test_set_without_the_file(self):
        self.card()
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.last(r), "Wi-Fi hotspot: no WIFI/hotspot.txt on the card in /fs/sdb0 (greenrows "
                                       "prepare puts one there): nothing changed")

    def test_same_settings_write_nothing(self):
        self.card(hotspot=f"password={STOCK_PW}\nvisible=no\n")
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 0)
        self.assertIn("already set: nothing written", self.last(r))
        self.assertEqual(self.pc_writes(), [])

    def test_a_write_pc_refuses_is_reported(self):
        self.card(hotspot="password=NewPass_123\n")
        (self.unit / "fakestate/pc.readonly").write_text("")
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.last(r), "Wi-Fi hotspot: FAILED: key 2 reads back unchanged (pc said: "
                                       "[PersistenceClient::setResult] error: result == FAILED); the old settings "
                                       "stay")
        self.assertEqual(self.key2(), profile())

    def test_a_card_backup_that_fails_stops_the_set(self):
        self.card(hotspot="password=NewPass_123\n")
        (self.unit / "fakestate/mount.fail").write_text("-uw /fs/sdb0\n")
        r = self.gr("wifi", "set")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot write the backup", self.last(r))
        self.assertEqual(self.pc_writes(), [])

    # -- restore
    def test_restore_puts_the_first_backup_back(self):
        c = self.card(hotspot="password=NewPass_123\nvisible=yes\nchannel=3\n")
        self.assertEqual(self.gr("wifi", "set").returncode, 0)
        fakeunit.fake_restart(self.unit)
        r = self.gr("wifi", "restore")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.key2(), profile())
        self.assertIn("restored the first backup: Audi_MMI_1234, hidden, channel 11, password "
                      f"{STOCK_PW}. " + RESTART, self.last(r))
        self.assertIn('"Key0": "NewPass_123"', (c / "WIFI/backup.txt").read_text())

    def test_the_backup_is_synced_before_key_2_is_written(self):
        put(self.unit, "fakebin/sync", '#!/bin/sh\necho sync >> "$GREENROWS_ROOT/fakestate/pc.log"\n', exe=True)
        self.card(hotspot="password=NewPass_123\n")
        self.assertEqual(self.gr("wifi", "set").returncode, 0)
        log = (self.unit / "fakestate/pc.log").read_text().splitlines()
        self.assertIn("sync", log[:log.index(f"s:{NS}:2 SET")])

    def test_restore_mends_a_broken_profile_with_the_whole_first_backup(self):
        c = self.card()
        self.assertEqual(self.gr("wifi", "backup").returncode, 0)
        for broken in ("{ garbled", profile().replace('"Active": true', '"Active": false')
                       .replace('"Channel": 11', '"Channel": 11, "Channel": 3')):
            with self.subTest(broken=broken[:20]):
                self.set_profile(broken)
                r = self.gr("wifi", "restore")
                self.assertEqual(r.returncode, 0, r.stdout)
                self.assertEqual(self.key2(), profile())
                self.assertIn("restored the first backup: Audi_MMI_1234, hidden", self.last(r))
                self.assertEqual((c / "WIFI/pc-read.txt").read_text(), broken + "\n")

    def test_restore_without_a_backup(self):
        self.card()
        r = self.gr("wifi", "restore")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.last(r), "Wi-Fi hotspot: no WIFI/original.txt on the card in /fs/sdb0 (tap "
                                       "\"back up\" first): nothing changed")

    # -- page wiring
    def test_unknown_row(self):
        r = self.gr("wifi", "run")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.last(r), "Wi-Fi hotspot: no such choice: run")


if __name__ == "__main__":
    unittest.main()
