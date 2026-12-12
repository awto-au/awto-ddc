#!/usr/bin/env python3
"""Lost picture on a unit (awto-ddc#489): source gone -> backlight on, console + card, power saving no_input_min after the loss.

usage: lost_picture_test.py --unit 3 [--how drop|dpms] [--min 1] [--snap-at 8] [--hold-s 75] [--rest-min 10]
- Sets no_input_min = --min, then takes the source away:
  drop = this unit's host output only (scripts/host_output_drop.py, temporary gdctl: 2 layout changes, restored exactly);
  dpms = all host outputs (scripts/host_dpms.py, guard; refused while the desktop is in use).
- Camera still at --snap-at s (cam_frames snap -> tmp/logs/lost_picture_<ts>.png); source back at --hold-s; whole sync log.
- --hold-s: the minute + power saving entry (SDK switch ~1.3 s in the sim) + ~14 s to see it settle.
- Always: source back, no_input_min back to --rest-min (finally).
Log: tmp/logs/lost_picture_test.log
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import host_dpms as H
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/lost_picture_test.log"
GUARD_S = 150                                   # dpms: host back on even if this script dies (--hold-s 75 x2)


def say(s: str) -> None:
    _log_line(s, LOG)


def dev(*args: str, timeout: float = 120) -> str:
    """dev.py sub-command; 120 s = a settings write / whole-ring synclog read over DDC (~10 s) plus the dev.py job lock wait."""
    r = subprocess.run([str(ROOT / "dev.py"), *args], capture_output=True, text=True, timeout=timeout, cwd=ROOT, check=False)
    out = (r.stdout + r.stderr).strip()
    say(f"dev.py {' '.join(args)} rc={r.returncode}")
    for ln in out.splitlines():
        say(f"  {ln}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", type=int, default=3)
    ap.add_argument("--how", choices=("drop", "dpms"), default="drop")
    ap.add_argument("--min", type=int, default=1)
    ap.add_argument("--snap-at", type=float, default=8.0)
    ap.add_argument("--hold-s", type=float, default=75.0)
    ap.add_argument("--rest-min", type=int, default=10)
    a = ap.parse_args()
    u = str(a.unit)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dev("settings", "--unit", u, "--no-confirm", "set", "no_input_min", str(a.min))
    drop = None
    t0 = time.monotonic()
    try:
        if a.how == "drop":
            drop = subprocess.Popen([sys.executable, str(ROOT / "scripts/host_output_drop.py"), u, "--hold-s", str(a.hold_s)], cwd=ROOT)
        else:
            H.off(GUARD_S)
        say(f"source off ({a.how}) at {time.strftime('%Y-%m-%dT%H:%M:%S%z')}")
        time.sleep(a.snap_at)                   # camera still a few s into the loss (picture -> console + card)
        dev("camframes", "snap", "--out", str(ROOT / f"tmp/logs/lost_picture_{stamp}.png"), timeout=60)
        if drop is not None:
            drop.wait(timeout=a.hold_s + 30)    # its own restore at --hold-s; +30 s = two gdctl sets (15 s each, its SET_S)
        else:
            time.sleep(max(0.0, a.hold_s - (time.monotonic() - t0)))
    finally:
        if drop is not None and drop.poll() is None:
            drop.terminate()                    # its SIGTERM handler restores the layout
            drop.wait(timeout=30)
        if a.how == "dpms":
            H.on()
        say(f"source back after {time.monotonic() - t0:.1f} s")
    time.sleep(10)                              # wake + full search to ACTIVE (DP search 3 s x1.25 + panel), then read
    dev("synclog", "--unit", u, "--whole")
    dev("settings", "--unit", u, "--no-confirm", "set", "no_input_min", str(a.rest_min))
    return 0


if __name__ == "__main__":
    sys.exit(main())
