# greenrows

**Your own page in the hidden green engineering menu (GEM) of an Audi MMI MHS2 head unit (MIB2, QNX 6.5),
installed from one SD card.** Each row on the page is a switch, an action or an add-on install. Switch telnet over
the car's Wi-Fi hotspot on and off, log what the unit is busy with while you drive, back up the unit to the card, change
the hotspot password, or plug in your own scripts.

```
GreenRows                          (green menu -> GreenRows)
  greenrows: status
  telnet: off / on (every boot) / on till restart
  drive log: off / on (every boot) / on till restart
  audit to card now
  Wi-Fi: back up settings to card / set from card WIFI/hotspot.txt / restore the first backup
  <your modules here>
  uninstall greenrows
```

- **Three states per switch.** *on* is saved on the unit and applied at every MMI start. *on till restart* is
  forgotten at the next restart. *off* undoes it now. Nothing is switched on by the install.
- **One card does everything.** The first insert installs greenrows (or upgrades it, if the card is newer).
  After that the card is where logs and backups go. It works in SD1 or SD2.
- **Modules are folders.** A module is a `module.conf` and a few shell scripts, and it gets its rows on the page
  without changes to the core. Drop yours into `local-modules/`, or point `--modules` at any folder.
- **Careful by design.** Every file is checked (size + CRC-32) before and after it is copied. An install is refused
  before it touches anything when a check fails, and a failure halfway is picked up again by the next insert. `lsd.sh` is only ever swapped for a prebuilt file greenrows knows byte
  for byte. One row uninstalls everything.

## What you need

- An **Audi MHS2** head unit (Audi's name for this MIB2 variant). greenrows is developed and tested on one
  unit: an A3 8V (2019) with software MU 0185. Other MHS2 trains should work for the core; see
  [Limitations](#limitations).
- **The green engineering menu switched on.** greenrows adds a page to it, so it can't do anything without it.
  Developer mode is a 5F (infotainment) adaptation over OBD (VCDS, OBDeleven, VCP...), see
  [vag-coding.net: activate the hidden MMI menu](https://www.vag-coding.net/audi/q2-ga/q2-ga-activate-hidden-mmi-menu)
  and the [MIB wiki](https://mibwiki.latealways.dev/MHS2%20Delphi). On ours it opens by holding
  MENU + the right control button for a few seconds.
- A computer with Python 3.10+ (macOS or Linux; nothing to install), and a FAT32 SD card.

## Quick start

```sh
git clone https://github.com/yurasmetanka/greenrows && cd greenrows
python3 -m greenrows build                      # -> build/GREENROWS_CARD/
python3 -m greenrows prepare /Volumes/MYCARD    # empty FAT32 card
```

In the car: MMI running, card into SD1 or SD2, wait a minute. `GREENROWS/install.log` on the card should end with
`DONE`. Close and reopen the green menu: there is a **GreenRows** entry.

That first build has no **boot hook**, so *on* switches only hold until the next MMI restart. The hook needs a
copy of your unit's own `lsd.sh`, and the first audit puts one on the card. Run *audit to card now*, then build
again with `--lsd <card>/MHS2_AUDIT/run1/raw/hmi/lsd/lsd.sh` and put the new card in. Details, every row,
upgrading, uninstalling and troubleshooting: **[docs/install.md](docs/install.md)**.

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
complete add-on: a page of its own in the green menu. To build a card with it:

```sh
python3 -m greenrows build --modules examples/hello-page
```

## Docs

- [docs/install.md](docs/install.md): build, card, the page, states, upgrade, uninstall, rescue, troubleshooting
- [docs/modules.md](docs/modules.md): writing modules and add-ons, the lib.sh helpers, testing on a fake unit
- [docs/unit-notes.md](docs/unit-notes.md): what greenrows relies on in the unit (GEM, the card runner,
  `lsd.sh`, telnet login, shell limits) and links to the community docs

## Limitations

- **Tested on one unit** (MHS2, MU 0185). On another software train the core should work, but GEM layouts,
  tool paths or `lsd.sh` may differ. The installer refuses rather than guess: no GEM `screen main` means no
  install, and an unknown `lsd.sh` means no boot hook.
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
Wi-Fi rows and whatever the add-ons you install do. Audits hold your VIN and serial numbers: don't publish them.
Not affiliated with or endorsed by Audi, Volkswagen, Harman or Delphi. All trademarks belong to their owners.

## License

[MIT](LICENSE)
