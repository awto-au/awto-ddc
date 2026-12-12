#!/usr/bin/env python3
"""#478 sim check: power actions and power-cut / isolation calls from reset to ACTIVE (HDMI D2 boot, NVRAM target NORMAL).

PASS = no AC_ON_INITIAL power cut and ACTIVE reached; the memory + timing gen check line comes from boot_prof_sim.py.
Log: tmp/logs/power_iso_sim.log.
"""
import argparse
import sys
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import osd_render as R
from _repo import ROOT

LOG = ROOT / "tmp" / "logs" / "power_iso_sim.log"
# EnumPowerAction (fw/sdk/Kernel/Common/Global.h)
ACTIONS = ("OFF_TO_NORMAL", "OFF_TO_FAKE_OFF", "AC_ON_TO_NORMAL", "AC_ON_TO_OFF", "AC_ON_INITIAL", "PS_TO_NORMAL",
           "PS_TO_OFF", "NORMAL_TO_PS", "NORMAL_TO_OFF", "NORMAL_TO_FAKE_OFF", "SWITCH_INTERFACE_TO_OFF",
           "NORMAL_TO_FAKE_PS", "FAKE_PS_TO_NORMAL", "FAKE_OFF_TO_NORMAL")
WATCH = ("SysPowerIsolation", "ScalerPowerIsolation", "ScalerPowerGroupAPowerCut", "ScalerPowerGroupDPowerCut",
         "ScalerPowerGroupADIPowerCut", "ScalerPowerAllGroupPowerCutReset", "SysPowerSwitch")


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def run(binp: Path, mapp: Path, mode: str) -> bool:
    calls = []
    s = R.Session(binp, mapp, mode)
    m = s.bus.m

    def watch(name):
        def fn(m_, r):
            a = r["a1"] & 0xFF
            calls.append(f"{name}({ACTIONS[a] if name in ('SysPowerIsolation', 'SysPowerSwitch') and a < len(ACTIONS) else a})")
        return fn
    for n in WATCH:
        if ("_" + n) in m.sym:
            m.stub(n, watch(n))
    s.boot()
    cut = [c for c in calls if "AC_ON_INITIAL" in c]
    ok = not cut                                    # s.boot() raises without ACTIVE
    say(f"{binp.name}: {'PASS' if ok else 'FAIL'} ACTIVE reached; calls to ACTIVE: {', '.join(calls) or 'none'}")
    m.close()
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    a = ap.parse_args()
    return 0 if run(a.bin, a.map, a.mode) else 1


if __name__ == "__main__":
    sys.exit(main())
