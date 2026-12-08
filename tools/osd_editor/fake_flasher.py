"""Stand-in for a CLI `dev.py flash` in the GUI tests (#376): takes the unit flock as a long holder, writes the real flasher's
progress lines to stdout and to the unit's event file ("out"), ends with the "end rc N" line; no hardware.
usage: fake_flasher.py SERIAL [--sectors N] [--step S] [--rc RC] [--no-end] (S seconds between sectors; --no-end = dies without its end line)"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import unit_flock as F  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("serial")
ap.add_argument("--sectors", type=int, default=6)
ap.add_argument("--step", type=float, default=0.1)
ap.add_argument("--rc", type=int, default=0)
ap.add_argument("--no-end", action="store_true")
a = ap.parse_args()
F.take(a.serial, "dev.py-flash", cmd=f"dev.py flash --unit x (fake, {a.sectors} sectors)", long=True)


def out(line: str) -> None:
    print(line, flush=True)
    F.event(a.serial, "out", line)


F.event(a.serial, "log", "INFO flash: bus 99 kind fake, write mode burst")
out(f"per-sector mode: {a.sectors} sectors, boot/common last")
for k in range(a.sectors):
    time.sleep(a.step)                                    # the fake write time of one sector
    out(f"written+verified {k + 1}/{a.sectors} sectors ({k}s)")
out("burst failures redone in byte mode: 1; ISP recoveries 0; aux-fast pages 0, done-polls 0")
if a.no_end:
    os._exit(a.rc)                                        # like a kill: no end line, the kernel drops the flock
F.release(a.serial, a.rc)
sys.exit(a.rc)
