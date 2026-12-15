#!/usr/bin/env python3
"""The MMX's gawk as the offline tests' fake unit uses it: GNU gawk, but everything it READS loses its NUL bytes
and its bytes >= 0x80, as on the car (QNX's C locale is multibyte, so LC_ALL=C does not help: on a real unit, reading back a 46528-byte jar
gave 798 bytes, every NUL and high byte gone). What it writes (printf "%c") is byte-exact, as the car's size checks showed.

Usage: qnx_gawk_sim.py <gawk args...>   (env QNX_GAWK_REAL: the real gawk, default `gawk` on PATH)
File operands and stdin are filtered; the program text and -v/-F values are passed as they are.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading

LOST = bytes([0]) + bytes(range(0x80, 0x100))


def mangle(data: bytes) -> bytes:
    return data.translate(None, LOST)


def main(argv: list[str]) -> int:
    # the fake unit's shell has a bare PATH: look where Homebrew puts gawk too
    real = (os.environ.get("QNX_GAWK_REAL") or shutil.which("gawk")
            or next((g for g in ("/opt/homebrew/bin/gawk", "/usr/local/bin/gawk") if os.path.exists(g)), None))
    if not real:
        print("qnx_gawk_sim: no gawk", file=sys.stderr)
        return 2
    args, tmps, i, prog_seen = [], [], 0, False
    while i < len(argv):
        a = argv[i]
        if not prog_seen and a in ("-v", "-F", "-f") and i + 1 < len(argv):
            args += [a, argv[i + 1]]
            prog_seen = prog_seen or a == "-f"
            i += 2
            continue
        if not prog_seen and a.startswith("-") and len(a) > 1:
            args.append(a)
        elif not prog_seen:
            args.append(a)              # the program text
            prog_seen = True
        elif os.path.isfile(a):
            with open(a, "rb") as f:
                data = mangle(f.read())
            t = tempfile.NamedTemporaryFile(delete=False)
            t.write(data)
            t.close()
            tmps.append(t.name)
            args.append(t.name)
        else:
            args.append(a)              # a var=value assignment, or a missing file (gawk reports it)
        i += 1
    try:
        env = dict(os.environ, LC_ALL="C")
        if tmps or sys.stdin.isatty():            # gawk reads its files, not stdin
            return subprocess.run([real] + args, env=env).returncode
        # stdin is streamed through the filter (gawk may never read it: a BEGIN-only program)
        proc = subprocess.Popen([real] + args, stdin=subprocess.PIPE, env=env)

        def feed() -> None:
            try:
                for chunk in iter(lambda: os.read(0, 65536), b""):
                    proc.stdin.write(mangle(chunk))
                proc.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass
        threading.Thread(target=feed, daemon=True).start()
        return proc.wait()
    finally:
        for t in tmps:
            os.unlink(t)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
