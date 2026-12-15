# Install and use

## 1. Make the card

Any genuine SD card, 4–32 GB, formatted **FAT32** (macOS Disk Utility: Erase, "MS-DOS (FAT)", "Master Boot
Record"). A microSD card in a plain adapter is fine. An audit writes about 360 MB per run, so a few GB is plenty.

The quickest way: `greenrows-card.zip` from the
[latest release](https://github.com/yurasmetanka/greenrows/releases/latest), with the bundled modules. Copy
everything inside it onto the empty card, so `dlphi.sh` is at the card's top. To pick modules or add your own,
build it:

```sh
python3 -m greenrows build                        # -> build/GREENROWS_CARD/
python3 -m greenrows prepare /Volumes/MYCARD
python3 -m greenrows zip                          # or: build/greenrows-card.zip, the same card as a zip
```

`build` options:

| Option | What it does |
|---|---|
| `--modules PATH` | a module folder, or a folder of them, to put on the card too (repeatable). `local-modules/` in this repo is always read |
| `--without NAME` | leave a module and its rows off the card (repeatable) |
| `--out DIR` | where the card tree goes (default `build/`) |

`prepare` takes an empty card or a greenrows card. On a greenrows card it replaces only the scripts: logs, runs
and the files you edited (`WIFI/hotspot.txt`) stay. It refuses any other card. It checks every copied file against
the build's `MANIFEST` and makes the folders the modules write to (`MHS2_LOG/`, `MHS2_AUDIT/`, `WIFI/`, ...). The
card is synced when it returns, so you can just pull it.

## 2. First insert: the install

Start the MMI and wait about a minute after the screen comes on. Then put the card into either slot (SD2 if SD1
holds your maps). A card in the other slot (maps, music) is fine and never touched: the unit runs nothing from it,
and greenrows writes only to its own cards (those with a `GREENROWS/` folder). With a greenrows card in both
slots, logs, audits and Wi-Fi backups go to the one in SD2 (a drive log already running keeps its card until it
ends). Nothing shows on the screen. The unit's card runner starts the card's `dlphi.sh`, which checks
every file again on the unit (size + CRC-32), then installs:

- `/mnt/app/greenrows/` (scripts, modules, add-on packages) and the page `/mnt/app/eso/hmi/engdefs/GreenRows.esd`,
- the boot hook (below): one line in `lsd.sh` that runs `greenrows.sh boot` at every MMI start. The first
  time, a byte-exact backup `lsd.sh.greenrows-orig` goes next to it.

`GREENROWS/install.log` on the card ends with one of:

- `DONE: greenrows N installed (was M); build ...; boot hook: installed`
- `REFUSED: <why>`: nothing was changed
- `FAILED: <why>`: the unit is as before, or (when the new files were already in) the next insert installs again

**Nothing is switched on by the install.** Close and reopen the green menu: it has a **GreenRows** entry.

A newer card upgrades the unit when it goes in and keeps the saved switches. Its `VERSION` is the build time, so
every build is newer. The same card again does nothing, and an older one never installs, so two cards in both slots
never swap versions back and forth.

### The boot hook

*on (every boot)* needs something to run at every MMI start. The HMI's start script `lsd.sh` is the only one we
know of on a writable partition, so the installer adds one line to it, backgrounded so it never slows the HMI
start. The edit is checked before it is written: exactly one more line, nothing else changed (taking the line
out again gives the old file back byte for byte), and it is renamed into place, so `lsd.sh` is always the old or
the new file. Uninstall takes the line out the same way.

When `lsd.sh` doesn't look the way greenrows expects (no single trace-config line, CRLF line ends, another
tool's edit that broke it), it is left alone: greenrows still installs, `status` says `boot hook: not installed`,
and *on till restart* works as usual; tap it again after a restart.

## 3. The page

Each row runs `/mnt/app/greenrows/greenrows.sh` on GEM's console screen and shows one result line.

| Row | What it does |
|---|---|
| `greenrows: status` | one line per module (its state and what the unit really shows), the boot hook, the last boot run |
| `<switch>: off` / `on (every boot)` / `on till restart` | **on** is saved and applied at every MMI start; **on till restart** applies now, saves nothing and ends at the next real MMI restart; **off** saves off and undoes it now |
| `<action>` | runs it once (an audit, a Wi-Fi backup...) |
| `<add-on>: install` / `uninstall` | the add-on's own installer from its package on the unit; takes effect at the next MMI restart |
| `uninstall greenrows` | everything off, our `lsd.sh` line out, our files gone; writes `GREENROWS/NO_INSTALL` on the cards that are in so they don't install it again. Refused while an add-on is installed: uninstall those first |

Saved states live in `/mnt/app/greenrows/conf/`. `/mnt/app` is made writable only for that one write, then
read-only again. If saving fails the row says `not saved: ...` and changes nothing. "On till restart" is a flag in
the unit's RAM (`/tmp`), so a restart forgets it. Standby (car off and on) is not a restart.

## 4. The bundled modules

### telnet

`telnet: on till restart` switches the unit's packet filter off (`pfctl -d`: every port on every interface, not
only telnet), so telnet answers on the car's Wi-Fi hotspot
at **10.173.189.1** port 23. The stock filter allows telnet only from a USB-Ethernet adapter. Join the hotspot
with a laptop or phone, then `telnet 10.173.189.1`. The login is `root` with a password that depends on the
software train: see [unit-notes.md](unit-notes.md#telnet). `off` turns the filter back on, and a restart reloads
it anyway.

**While it is open, anyone on the hotspot has a root shell.** Use *on till restart* for a session, and *on
(every boot)* only if you really mean it. At boot the switch waits until the unit has loaded its filter, then
lifts it.

### drive log

`drive log: on` (or *on till restart*) logs to `MHS2_LOG/runN/` on the card (SD2 first when both slots hold a
greenrows card):

- every 10 s: the MMX process table with CPU time per process (`ticks/tN.txt` and a `ticks.csv` row);
- at the first tick, every 5 minutes and at the end: the system log, which has the unit's own CPU and free-memory
  heartbeats;
- once per run: the PPS tree, the boot timing log, the RCC processes, open ports, card space.

There is no time limit. A pulled card ends the run within a tick, and the next insert starts a new run. When
the unit slept (its clock jumped), a new run starts. It stops and writes `MHS2_LOG/FULL` when less than 50 MB are
free or 99 runs are on the card. The unit's clock starts at about 2013-01-01 at every boot, so times are roughly
time since MMI start.

### audit

`audit to card now` makes one read-only run to `MHS2_AUDIT/runN/` (about 4 minutes and 360 MB). It saves versions,
raw NOR dumps, RCC persistence (coding, SWaP, datasets), the HMI tree with copies of `lsd/` and every Java
archive, database copies, network and processes. It writes nothing to the unit. Personal data (VIN, serials, MAC
addresses) goes only to `raw/private/`, but the whole run is yours alone: don't publish it. `status` shows
`running runN`, then `finished, complete` (or `degraded, missing: ...`). Don't pull the card while it runs.

### Wi-Fi hotspot

Changes the hotspot password, visibility and channel for good (until changed again or a factory reset). The unit
keeps them in one text value (persistence partition `0x3F57B91D` key 2). The rows change only the password,
visibility and channel fields in it, with the unit's own `pc` tool.

- Edit `WIFI/hotspot.txt` on the card (`prepare` puts an example there). Lines starting with `#` are never
  applied. `password=` takes 8..63 characters out of `A-Z a-z 0-9 # * + _ -`, the MMI's own rule. Also
  `visible=yes|no` and `channel=` 1..11 or a 5 GHz channel (untested).
- `Wi-Fi: back up settings to card` writes `WIFI/backup.txt`. The first time it also writes
  `WIFI/original.txt`, which is never replaced.
- `Wi-Fi: set from card WIFI/hotspot.txt` checks, backs up, writes and reads back. Then **restart the MMI for real
  right away** (on ours: hold the knob and both buttons; the 10 s knob hold is only standby). Do it before you
  touch any Wi-Fi setting on the screen, because the running Wi-Fi service saves its old copy over ours.
- `Wi-Fi: restore the first backup` puts `WIFI/original.txt` back, then a real restart as above.

`collect` never copies `WIFI/`: it holds the password.

## 5. Back at the computer: collect

```sh
python3 -m greenrows collect /Volumes/MYCARD --dest ~/mmi-logs/today
```

It copies everything the unit wrote and checks it. `MHS2_AUDIT/runN`: the RESULT line, with `raw/` checked
against the unit's own file listing. `MHS2_LOG/runN`: ticks, the END line, the busiest processes, plus
`cpu.csv` and `heartbeat.csv`. It also copies the other folders the modules use and `GREENROWS/*.log`, then
writes `collect-report.txt`. Exit 0 means no problems.

## 6. Uninstall, rescue, another car

- **Uninstall:** uninstall any add-ons first, then the `uninstall greenrows` row. The uninstall writes
  `GREENROWS/NO_INSTALL` on the cards that are in, so they don't put it straight back. To install again later
  (or on another car), delete that file from the card, or run `prepare` on it (that removes it too).
- **An add-on keeps the HMI from starting** (so no green menu): put an empty file
  `GREENROWS/uninstall-<module>` on the card (for example `GREENROWS/uninstall-hello`) and insert it. The card
  runner works without the HMI. It runs that add-on's own uninstall from the card's copy, writes
  `GREENROWS/rescue-<module>.log` and, when the uninstall worked, renames the marker to `uninstall-<module>.done`
  (a failed one keeps the marker, so the next insert tries again). Then restart the MMI.
  With the boot hook in and telnet *on*, telnet still opens too, because the hook runs before the HMI starts.
- **Another car:** the same card works (unless it carries `NO_INSTALL`, above). The installer checks the unit (the green menu's layout, `lsd.sh`), and
  each add-on checks its own requirements. What doesn't fit shows on `status` as `not for this unit: <why>`.

## 7. When something is off

- **No GreenRows entry, no `install.log`:** the unit didn't run the card. Restart the MMI with the card in, or
  try the other slot. Check that the card is FAT32 and that `dlphi.sh` is at its root.
- **`install.log` says REFUSED:** it says why. `card copy damaged` means `prepare` the card again.
  `no 'screen main'` means this green menu isn't laid out the way greenrows knows.
- **A row says `not saved`:** `/mnt/app` could not be made writable. Nothing changed.
- **`status` says `boot hook: not installed`:** `install.log` says why; see [The boot hook](#the-boot-hook).
  After a software update of the unit, put the same card in again: it puts back the page and the boot line.
- **The unit's log:** `/tmp/greenrows.log` (over telnet) has a line for everything greenrows did since the
  last restart.
