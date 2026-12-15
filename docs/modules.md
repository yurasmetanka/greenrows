# Writing modules

A module is a folder with a `module.conf` and a few shell scripts. The build turns every module into rows on the
GreenRows page and copies it to `/mnt/app/greenrows/modules/<name>/` on the unit. The core
(`greenrows.sh`) never changes for a new module.

Where the build looks:

- `modules/`: the bundled ones,
- `local-modules/`: yours (git-ignored). Drop a module folder in and build. That's all it takes,
- `--modules PATH`: any module folder, or a folder of them, anywhere (repeatable).

```sh
cp -R examples/hello-page local-modules/hello
python3 -m greenrows build
```

## Three kinds

| Kind | Rows | Scripts the module provides |
|---|---|---|
| `switch` | `<label>: off`, `on (every boot)`, `on till restart` | `apply`, `check`, optional `card` |
| `action` | `<label>` (or one row per verb) | `run`, `check` |
| `addon` | `<label>: install`, `uninstall` | `install`, `uninstall`, `check` (one-line wrappers), optional `compat`, and a package |

Every script runs on the unit as root, with `/bin/sh` (QNX pdksh). **The last non-empty line it prints is
what the green menu shows**; anything before it only lands in the log. Exit 0 means it worked.

### module.conf

```ini
name=hello            # = the folder name on the unit: a-z 0-9 _
kind=addon            # switch | action | addon
label=hello page      # up to 40 characters, no double quotes
order=90              # position on the page (bundled: telnet 10, drive log 20, audit 30, Wi-Fi 35)
```

More keys:

| Key | For | Meaning |
|---|---|---|
| `verbs=backup set restore` | action | one row per verb instead of one `run` row; `run` gets the verb as `$1` |
| `row.<verb>=Wi-Fi: back up settings` | action | that row's label (up to 40 characters) |
| `pkg=hello` | addon | the package folder on the unit: `/mnt/app/greenrows/pkg/hello/` |
| `files=engdefs/Hello.esd=Hello.esd ...` | addon | what an install puts under `/mnt/app/eso/hmi/`, as `<unit path>=<package file>`. Decides `installed` / `not installed` / `a different build` |
| `args=` | addon | options passed to the package's `install.sh` and `uninstall.sh` |
| `env=HELLO` | addon | tests only: the fake unit's root and tools reach the package's scripts as `HELLO_ROOT`, `HELLO_AWK`, `HELLO_WC`, `HELLO_GZIP` |
| `card_dirs=MY_LOG` | any | folders `prepare` makes on the card |

### Switches

```sh
#!/bin/sh
# apply: on | once | off
. "${0%/modules/*}/lib.sh"
case "$1" in
    on|once) ...; echo "running" ;;
    off) ...; echo "stopped" ;;
esac
```

- `apply on|once|off` does the thing. greenrows has already saved the state (`on`) or set the RAM flag (`once`)
  before it calls `apply`. At boot it calls `apply on` with `GR_BOOT=1` set, for every switch saved *on*, in
  parallel and detached from the HMI start. Don't wait for anything the HMI needs.
- `check` prints what is true right now (`pf enabled (telnet closed)`). `status` shows it after the saved state.
- `card <state> <mount>` (optional) runs when a greenrows card goes in while the switch is not *off*. The drive
  log uses it to start logging.

### Actions

`run [verb]` does it once and returns quickly. For anything long, start it detached and return:
`( $SH "$D/job.sh" </dev/null >/dev/null 2>&1 & ) </dev/null >/dev/null 2>&1`. The audit does this, keeping a
pid file in `/tmp`. `check` says what happened last, for `status`.

### Add-ons

An add-on installs files on the unit outside greenrows' own folder: a page, a jar, a patched file. Its
`install`, `uninstall` and `check` scripts are one-line wrappers around greenrows' `addon.sh`. Copy them from
[`examples/hello-page`](../examples/hello-page). The real work is in its **package**, which goes to
`/mnt/app/greenrows/pkg/<pkg>/`:

- `install.sh`, `uninstall.sh`: the only code that touches the add-on's files on the unit. Contract:
  - exit 0 when done;
  - exit 1 with a line `REFUSED: <why>` when it changes nothing (the row shows `refused: <why> (nothing changed)`);
  - any other exit is shown as `failed: <last line>`;
  - make `/mnt/app` writable with `app_rw` and read-only again with `app_ro`, and write each file as `X.part`,
    check it with `same`, then `mv` it into place;
  - they may source greenrows' helpers: `. "${0%/pkg/*}/lib.sh"` (this also works from the card, for the rescue).
- the files themselves.

After an install, greenrows compares the files in `files=` with the package. Only an exact match counts as
installed. Install and uninstall take effect at the next MMI restart, and `status` says so. A `compat` script
(optional) gets the package folder as `$1`. It exits non-zero with a reason when this unit is not one the add-on
was built for (another HMI build, another jar). Then the row says `not for this unit: <why>` and nothing runs.

Where the package comes from, in this order:

1. a **`build`** script in the module folder, run by `greenrows build` on the computer as `build <package dir>`,
   with the module folder as the working directory. Use it when the package has to be made: compiled, or built
   from files you have and the repo must not carry. Environment: `GREENROWS_HOME` (this repo),
   `GREENROWS_PYTHON`. A failing build stops the whole build unless the user passes
   `--without <name>`.
2. a **`pkg/`** folder in the module, copied as it is.

Files that stay on the computer: `build`, `pkg/`, `pkg-src/`, `card-seed/`, `README.md`, `tests/`.

### An add-on that changes lsd.sh

`lsd.sh` starts the HMI's Java VM, so a broken one means no HMI. lib.sh has the one safe way to add a line to it:

```sh
lsd_put "$LINE" after     # or before: next to the VM's trace-config line; nothing if LINE is already in
lsd_drop "$LINE"          # every copy of LINE out; nothing if it isn't in
```

The edit is made in a RAM copy, then checked: the new file has exactly the expected size and one copy of the line,
and taking the line out again gives the old file back byte for byte. Only then is it written next to `lsd.sh`,
checked again and renamed over it, so `lsd.sh` is always the old or the new file, never half of one. On any
failure both return 1 with the reason in `$GR_WHY` and leave `lsd.sh` as it was. An `lsd.sh` without exactly
one trace-config line, with CRLF line ends or without a final newline is never edited. greenrows' boot line goes
*before* that line, add-on lines *after* it, so any order of installs and uninstalls works.
[`tests/fixtures/demo`](../tests/fixtures/demo) is a complete one.

### Card files

- `card_dirs=` folders are made by `prepare`. greenrows makes a card it prepared writable at every insert
  (the unit mounts cards read-only), so modules can write there.
- `card-seed/` in a module: files copied onto the card by `prepare`, but only when they are not there yet
  (the Wi-Fi module's `WIFI/hotspot.txt` example). The user's edits survive the next `prepare`.

## lib.sh: what modules get

Every module script starts with `. "${0%/modules/*}/lib.sh"`.

| Name | What |
|---|---|
| `$APP`, `$GR`, `$T` | `/mnt/app`, `/mnt/app/greenrows`, the RAM prefix `/tmp/greenrows.` (flat files only: `/tmp` on the unit holds no folders) |
| `$R` | empty on the unit; the fake unit's root in tests. Put it in front of every unit path you build yourself |
| `$SH`, `$SLEEP` | the shell to run other scripts with; `sleep` (faked in tests) |
| `$WC`, `$GZ`, `$AWK` | the unit's `wc`, `gzip`, `gawk` under `/mnt/app/armle` |
| `say MSG` / `note MSG` | print and log / only log, to `/tmp/greenrows.log` |
| `size F`, `crc32 F`, `same A B` | byte size; `CRC SIZE` from the unit's gzip; are two files identical |
| `app_rw` / `app_ro` | `/mnt/app` writable (reason in `$GR_WHY` on failure) / back to read-only |
| `lsd_put LINE before\|after`, `lsd_drop LINE`, `count_lines F LINE` | add a line to `lsd.sh` / take it out, checked ([above](#an-add-on-that-changes-lsdsh)); how often a whole line is in F |
| `put_over SRC DST` | replace DST with SRC's content: written next to it, checked, synced, renamed, checked again |
| `conf_val FILE KEY` | a `key=value` from a module.conf-style file |
| `state_of MOD` | `off`, `on` or `once` |
| `our_card M`, `log_card`, `card_rw M` | is the card at M a greenrows card; the first of our cards with `MHS2_LOG/` (SD2 first); make one writable |
| `pid_alive FILE` | the pid in FILE runs |
| `u PATH` | the path without `$R`, for messages |

## The unit's shell

QNX 6.5's `/bin/sh` is pdksh, and the unit has few tools. `tests/test_static.py` rejects scripts that use what
isn't there:

- no `[[ ]]`, `local`, `function`, arrays, `<<<`, `$'...'`, `printf`, `echo -e`, `source`, `select`;
- no `grep`, `cksum`, `cmp`, `od`, `tr`, `md5`, `sha1sum`, `seq`, `mktemp`, `nohup`, `readlink`;
- its `gawk` drops NUL and every byte >= 0x80 it reads, so never read binaries with it. Compare files with `same`;
- no function named like a ksh alias (`stop`, `r`, `type`, `history`, `hash`, ...): it would never be called;
- typed lines (on the console, over telnet) are at most 255 characters.

## Testing on a fake unit

`tests/fakeunit.py` builds an MMX tree in a temp folder with fake `mount`, `pfctl`, `on`, `df`, `sleep` and a
`gawk` that loses bytes the way the unit's does. The scripts reach it through `GREENROWS_ROOT`. Tests run every
script under each POSIX shell found on the machine (`sh`, `dash`, `ksh`, `mksh`, `bash`).

```python
import fakeunit
from fakeunit import run_gr

fakeunit.make_unit(root, cards={"sdb0": 1000})
fakeunit.install_tree(root, ("telnet",), extra=(Path("my-modules/mything"),))  # yours from anywhere
r = run_gr(root, ["telnet", "once"])
assert r.stdout.splitlines()[-1] == "telnet: on till restart - pf disabled (telnet open)"
```

`fakeunit.snapshot(root)` before and after an action shows every file it wrote. Most tests assert that
nothing outside the allowed places changed.

```sh
python3 -m unittest discover -s tests                 # everything (a few minutes)
python3 -m unittest discover -s tests -p test_core.py
```
