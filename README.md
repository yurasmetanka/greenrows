# greenrows

**Your own page in the hidden green engineering menu (GEM) of an Audi MMI MHS2 head unit (MIB2, QNX 6.5),
installed from one SD card.** Each row on the page is a switch, an action or an add-on install. Switch telnet over
the car's Wi-Fi hotspot on and off, log what the unit is busy with while you drive, back up the unit to the card, change
the hotspot password, or plug in your own scripts.

<p>
  <img src="docs/screens/page.svg" alt="The GreenRows page: status, telnet, drive log, audit, Wi-Fi and uninstall rows" width="49%">
  <img src="docs/screens/status.svg" alt="The status row's output: boot hook installed, telnet on till restart, drive log on" width="49%">
</p>

<sub>Drawn from the page the build generates and from greenrows.sh's real output on the test suite's fake unit
(there is no emulator for this green menu). Not photos.</sub>

- **Three states per switch.** *on* is saved on the unit and applied at every MMI start. *on till restart* is
  forgotten at the next restart. *off* undoes it now. Nothing is switched on by the install.
- **One card does everything.** The first insert installs greenrows (or upgrades it, if the card is newer).
  After that the card is where logs and backups go. It works in SD1 or SD2, next to a maps or music card in
  the other slot: greenrows only ever writes to its own card (the one with a `GREENROWS/` folder). With a
  greenrows card in both slots, logs, audits and backups go to the one in SD2 (a drive log already running keeps
  its card until it ends).
- **Modules are folders.** A module is a `module.conf` and a few shell scripts, and it gets its rows on the page
  without changes to the core. Drop yours into `local-modules/`, or point `--modules` at any folder.
- **Careful by design.** Every file is checked (size + CRC-32) before and after it is copied. An install is refused
  before it touches anything when a check fails, and a failure halfway is picked up again by the next insert.
  The one line it adds to the HMI's start script is checked before it is written (taking it out again must give
  the old file back byte for byte). One row uninstalls everything.

## What you need

- An **Audi MHS2** head unit (Audi's name for this MIB2 variant). greenrows is developed and tested on one
  unit: an A3 8V (2019) with software MU 0185. Other MHS2 trains should work for the core; see
  [Limitations](#limitations).
- **The green engineering menu switched on.** greenrows adds a page to it, so it can't do anything without it.
  Developer mode is a 5F (infotainment) adaptation over OBD (VCDS, OBDeleven, VCP...), see
  [vag-coding.net: activate the hidden MMI menu](https://www.vag-coding.net/audi/q2-ga/q2-ga-activate-hidden-mmi-menu)
  and the [MIB wiki](https://mibwiki.latealways.dev/MHS2%20Delphi). On ours it opens by holding
  MENU + the right control button for a few seconds.
- A FAT32 SD card. Only to add your own modules: Python 3.10+ (macOS or Linux; nothing to install).

## Quick start

1. **Green menu on** (see above, once per car).
2. **Make the card.** Download `greenrows-card.zip` from the
   [latest release](https://github.com/yurasmetanka/greenrows/releases/latest) and copy everything inside it onto an
   empty FAT32 SD card, so `dlphi.sh` is at the top.

3. **Put it in the car.** MMI on, card into SD1 or SD2 (a maps card can stay in the other one), wait a minute. Open the green menu: **GreenRows** is
   there. Tap `greenrows: status` to see what's on.

That one insert is the whole install: switches you set to *on (every boot)* stay on after restarts. Leave the
card in for logs and audits, or take it out. Every row, upgrading, uninstalling and troubleshooting:
**[docs/install.md](docs/install.md)**.

## Bundled modules

| Module | Kind | What it does |
|---|---|---|
| `telnet` | switch | opens the unit's packet filter, so `telnet 10.173.189.1` from a device on the car's hotspot reaches a root shell ([login](docs/unit-notes.md#telnet)) |
| `drivelog` | switch | while a card is in: every 10 s the process table with CPU times, plus the system log's CPU and memory heartbeats, to `MHS2_LOG/runN/` |
| `audit` | action | a read-only audit and backup of the unit (versions, file listings, NOR dumps, persistence copies) to `MHS2_AUDIT/runN/` |
| `wifi` | action | backs up the hotspot settings to the card, sets password, visibility and channel from `WIFI/hotspot.txt`, restores the first backup |

`python3 -m greenrows collect /Volumes/MYCARD` copies the logs and audits off the card and checks them.

## Your own modules

Writing a switch, an action, or an add-on that installs files on the unit (even one that adds a line to `lsd.sh`)
is explained in **[docs/modules.md](docs/modules.md)**. [`examples/hello-page`](examples/hello-page) is a
complete add-on: a page of its own in the green menu. A card with your modules is built instead of downloaded:

```sh
git clone https://github.com/yurasmetanka/greenrows && cd greenrows
python3 -m greenrows build --modules examples/hello-page   # or your own folder; local-modules/ is always read
python3 -m greenrows prepare /Volumes/MYCARD
```

## Using an AI coding agent?

Point it at this repo. [AGENTS.md](AGENTS.md) tells it how the project is laid out, the unit's shell limits, the
rules for anything that touches the unit, and how to test on the fake unit without a car. "Add a module that
does X" is a good first ask.

## Docs

- [docs/install.md](docs/install.md): build, card, the page, states, upgrade, uninstall, rescue, troubleshooting
- [docs/modules.md](docs/modules.md): writing modules and add-ons, the lib.sh helpers, testing on a fake unit
- [docs/unit-notes.md](docs/unit-notes.md): what greenrows relies on in the unit (GEM, the card runner,
  `lsd.sh`, telnet login, shell limits) and links to the community docs

## Limitations

- **Tested on one unit** (MHS2, MU 0185). On another software train the core should work, but GEM layouts,
  tool paths or `lsd.sh` may differ. The installer refuses rather than guess: no GEM `screen main` means no
  install, and an `lsd.sh` it can't edit safely means no boot hook (*on till restart* still works).
- **No green menu, no page.** greenrows can't switch developer mode on. That takes an OBD tool.
- **A software update** of the unit can remove the page and the boot line. Put the card in again.
- **Telnet is a root shell** with a well-known password, open to anyone on the hotspot while it is on. Keep it
  off when you don't need it, and keep the hotspot password strong.
- The unit's shell is QNX 6.5 pdksh with few tools (no `grep`, `printf`, `cksum`...). Modules have to live
  with that; [docs/modules.md](docs/modules.md) lists what is there.

## Disclaimer

greenrows changes files on your car's head unit. It is careful about it (see above), but it is unofficial
software, used at your own risk, with no warranty. It never flashes firmware. It writes only to
`/mnt/app/greenrows`, its page, one line in `lsd.sh` and the card, plus the hotspot setting when you use the
Wi-Fi rows and whatever the add-ons you install do. Audits hold your VIN, serial numbers and copies of the unit's settings and databases (likely Wi-Fi and
Bluetooth pairing data too): don't publish them.
Not affiliated with or endorsed by Audi, Volkswagen, Harman or Delphi. All trademarks belong to their owners.

## License

[MIT](LICENSE)
