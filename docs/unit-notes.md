# What greenrows relies on in the unit

The MHS2 unit has two QNX 6.5 nodes that see each other's files over qnet: the **MMX** (the HMI, Java, the green
menu, Wi-Fi) and the **RCC** (radio and car side, the SD card runner). greenrows runs everything on the MMX. These
facts come from one MHS2 unit (MU 0185) and its decompiled green menu. If your unit differs, open an issue with
what you saw.

## The green engineering menu (GEM)

- Needs developer mode, a 5F adaptation set over OBD. greenrows can't switch it on. Guides:
  [vag-coding.net](https://www.vag-coding.net/audi/q2-ga/q2-ga-activate-hidden-mmi-menu),
  [MIB wiki](https://mibwiki.latealways.dev/MHS2%20Delphi).
- Its pages are `.esd` files in `/mnt/app/eso/hmi/engdefs/`, read when the menu opens. A file with
  `screen <Name> main` adds an entry to the menu's first level. The installer refuses a unit where no
  `.esd` defines that root screen (a line starting `screen main`), because that is not a layout it knows.
- A `script` row with `value sys 1 0x0102 "<path> <args>"` opens GEM's console screen and runs the file as root
  with the arguments (key 0x0100 takes a path only). That is the only GEM element greenrows uses. GEM's own
  parser accepts the generated page with 0 errors (`tests/GemPageCheck.java`, run against the unit's
  `AppDevelopment.jar` when `GREENROWS_GEM_JAR` points at a copy).

## The SD card runner

The RCC checks both card slots about every 30 s. It runs `dlphi.sh` from the card root (`/net/mmx/fs/sda0/` for
SD1, `/net/mmx/fs/sdb0/` for SD2) once per insertion, as root, on the RCC. It needs no HMI and no green menu.
Cards are mounted read-only (FAT), and greenrows remounts its own cards writable. Background:
[MHS2 activator by Congo](https://mibwiki.latealways.dev/MHS2%20Delphi/Hardware%20and%20recovery%20via%20EFU/MHS2%20activator%20by%20Congo),
[congobg/MHS2_NAR_NAV](https://github.com/congobg/MHS2_NAR_NAV).

## lsd.sh

`/mnt/app/eso/hmi/lsd/lsd.sh` starts the HMI's Java VM at every MMI start (not during a software update, when
`RUN_MODE=swdl`). greenrows' boot line goes right before the line that sets the VM's trace config
(`VMOPTIONS="$VMOPTIONS -Dde.audi.tghu.traceConfig=..."`), and runs in the background. As far as we know it is
the only script on a writable partition that runs at every start, which is why the boot hook lives there. How
it is edited safely: [modules.md](modules.md#an-add-on-that-changes-lsdsh).

## Telnet

- `telnetd` listens on port 23 of the MMX. The stock packet filter (`/etc/pf.conf`, loaded at every boot) lets it
  through only from a USB-Ethernet adapter (the unit's address there is 172.16.250.248). The `telnet` module
  turns the filter off, which opens it on the car's hotspot at **10.173.189.1**.
- Login `root`. **The password depends on the software train** (the MU number and the region the MMX software
  is for). Table: [MIB wiki: Passwords for telnet access via root user](https://mibwiki.latealways.dev/MHS2%20Delphi/Passwords%20for%20telnet%20access%20via%20root%20user).
  A unit converted from one region to another uses the password of the software it runs now. If one doesn't
  work, try the other region's.
- The hotspot's own name and password: the Wi-Fi rows (`Wi-Fi: back up settings to card` writes them to the
  card), or the MMI's Wi-Fi settings screen.

## Shell and tools

- `/bin/sh` is pdksh. Missing on the MMX: `grep`, `printf`, `cksum`, `md5`, `sha1sum`, `cmp`, `od`, `hexdump`,
  `tr`, `diff`. Tools that are there: `/mnt/app/armle/{bin,sbin,usr/bin}` (`gzip`, `gawk`, `wc`, `pfctl`, ...),
  `/bin`, `/usr/sbin`.
- `gawk` drops NUL and every byte >= 0x80 it reads (the multibyte C locale), whatever `LC_ALL` says. File content
  is compared by size plus the CRC-32 that `gzip -lv` lists.
- `/tmp` holds no folders. Typed lines are at most 255 characters.
- `/mnt/app` is mounted read-only. `mount -uw /mnt/app` makes it writable, and greenrows always puts it back.

## The hotspot setting

connectionmanager keeps the whole hotspot profile as one text value, persistence partition `0x3F57B91D` key 2,
read only when it starts. It writes its own copy back on Wi-Fi actions in the HMI. The unit's `pc` tool
(`/mnt/app/eso/bin/apps/pc`) reads and writes it.

## Community docs

- [MIB wiki, MHS2 section](https://mibwiki.latealways.dev/MHS2%20Delphi): hardware, recovery, region
  conversion, maps, passwords
- [jilleb/mib2-toolbox](https://github.com/jilleb/mib2-toolbox) and
  [M.I.B.](https://github.com/Mr-MIBonk/M.I.B._More-Incredible-Bash): green-menu toolboxes for the Harman MIB2
  High units (MHI2/MHIG), not MHS2, but a lot of shared background
