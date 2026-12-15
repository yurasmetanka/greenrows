# greenrows: notes for coding agents

greenrows puts a page into the green engineering menu (GEM) of Audi MHS2 head units (MIB2, QNX 6.5). The page's
rows run shell scripts on the unit. An SD card installs it. The user guide is `README.md`, then `docs/`.

## Layout

| Path | What | Runs on |
|---|---|---|
| `unit/` | the core: `greenrows.sh` (the one entry point every row calls), `lib.sh` (helpers), `addon.sh` (add-on rows), `uninstall-lsd.sh` | the unit (MMX) |
| `card/` | `dlphi.sh` (the card runner starts it), `install.sh` (install / upgrade), `rescue.sh` (add-on uninstall without the HMI) | the unit |
| `modules/` | bundled modules: `telnet`, `drivelog` (switches), `audit`, `wifi` (actions) | the unit |
| `greenrows/` | Python, stdlib only: `build.py` (card tree), `esd.py` (the page from module.conf), `card.py` (prepare / zip / collect), `__main__.py` (CLI) | the computer |
| `examples/` | `hello-page`: a complete add-on (its own GEM page) | |
| `tests/` | `fakeunit.py` (a fake MMX tree), `test_*.py`, `fixtures/demo` (an add-on with an lsd.sh line and a build hook), `expected_page.esd`, `GemPageCheck.java` | the computer |
| `docs/screens/` | `render.py` draws the README pictures from the generated page and the fake unit's real output (`test_screens.py` keeps them current) | the computer |

## Rules

1. **Unit scripts are QNX 6.5 pdksh with almost no tools.** No `[[ ]]`, `local`, arrays, `printf`, `grep`, `tr`,
   `cksum`, `cmp`, `od`, `seq`, `mktemp`... (`tests/test_static.py` has the full list and enforces it). The unit's
   `gawk` drops NUL and bytes >= 0x80: never read binaries with it. Compare files with `same` (size + gzip CRC-32).
   `/tmp` holds no folders. No function named like a ksh alias (`stop`, `r`, `type`, ...).
2. **Every unit path goes through `$R`** (`$APP`, `$GR`, `$T` already include it). It is empty on the unit and the
   fake unit's root in tests. A literal `/mnt/...` write breaks the tests' isolation and is rejected.
3. **Write safely.** `app_rw`, then write `X.part`, check it with `same`, `mv` it into place, then `app_ro`. Each
   change either completes or leaves the unit as it was. Writes go only to `/mnt/app/greenrows`, its page,
   `lsd.sh` (one line in or out, only through lib.sh's `lsd_put` / `lsd_drop`, which check the edit before
   writing it), the card, `/tmp/greenrows.*`, and what a module
   is explicitly about (the Wi-Fi module's persistence key 2).
4. **Never block the HMI start.** The boot hook is backgrounded and must never print, wait on the HMI or fail
   `lsd.sh`. Nothing may reboot, flash, `dd`, `chmod`/`chown` unit files (the installer's own fresh tree
   excepted), or kill anything (`kill -0` probes only).
5. **The last non-empty stdout line of a module script is what the user sees** on GEM's console. Keep it one
   plain sentence.
6. **Nothing is on after install.** A switch comes on only when the user picks it.
7. A new module is a folder (see `docs/modules.md`). The core does not change for one. A page change shows up as a
   diff of `tests/expected_page.esd`: regenerate it on purpose, never to silence a test.

## Tests

```sh
python3 -m unittest discover -s tests                 # all, a few minutes
python3 -m unittest discover -s tests -p test_core.py # one file
```

Tests run each unit script under every POSIX shell installed (`sh`, `dash`, `ksh`, `mksh`, `bash`). Most of them
snapshot the fake unit before and after and assert that nothing else changed. A new behaviour gets a fake-unit
test. `GREENROWS_GEM_JAR=<AppDevelopment.jar copied off a unit>` turns on the test that runs the page through
GEM's own parser (needs a JDK). Without the jar it is skipped. Never commit unit files: they are the
manufacturer's.

## Don't

- Don't add files copied off a unit (jars, `lsd.sh`, dumps, audits) to the repo. They are copyrighted and personal.
  A module that needs one takes it as an input in its `build` hook.
- Don't add a Python dependency. The computer side is stdlib only, Python 3.10+.
- Don't promise a feature works on units it was never run on. Say which unit it was tested on.
