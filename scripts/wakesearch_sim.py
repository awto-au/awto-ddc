#!/usr/bin/env python3
"""#510 wake search order in fw_sim: power saving, D1 = last used port without signal, D2 has a TMDS clock (+ picture).

usage: AWTO_SIM_CORE=fast wakesearch_sim.py BIN MAP [--mode 1080p60]
- Boot to ACTIVE on D2, D1 fixed (test cmd 0x31, no source), auto search again (0x30), stored search port = D1 (b4SearchPort), power saving.
- Case 1: the D2 clock + picture come up while asleep. FAIL: the first port the wake search visits is not D2 (the wake-trigger
  port), or the unit is not ACTIVE within WAKE_MS, or it is not ACTIVE and awake SETTLE_MS later.
- Case 2: D2 clock, no picture. FAIL: the visit order after the wake line is not D2, D1, D3 (wake port, then the boot order D1, D3, D2 without it).
Log: tmp/logs/wakesearch_sim.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wake_sim as W
from _repo import ROOT

LOG = ROOT / "tmp/logs/wakesearch_sim.log"
MODE_ACTIVE = 3
WAKE_MS = 500       # wake line -> ACTIVE: sim 31 ms (D2 first); a D1 dwell first = 1 s + 31 ms, over the bound
SEARCH_PORT_OFF, D1_PORT = 6, 4     # g_stSystemData byte of b4SearchPort (bit-field layout), Global.h _D1_INPUT_PORT
DWELL_MS = 6000     # case 2: first-port dwell of the wake search (SDK reactive HDMI time 4.5 s) + the next two ports
SETTLE_MS = 3000    # after ACTIVE: no new power saving / wake episode inside this window


def visits(lines):
    """Ports of the 'search reached Dn' lines after the last 'wake on' line."""
    k = max((i for i, x in enumerate(lines) if "wake on D" in x), default=0)
    return [x.split("search reached ")[1][:2] for x in lines[k:] if "search reached D" in x]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--out", type=Path, default=ROOT / "tmp/boot")
    ap.add_argument("--trace", action="store_true")
    a = ap.parse_args()
    W.LOG = LOG
    say = W.say
    say(f"wakesearch_sim {a.bin.name}")
    r = W.Run(a)
    try:
        if not r.bus.run_until_mode(3):
            r.check(False, "boot to ACTIVE")
            return 1
        r.bus.dbg_link_on()
        r.bus.hdmi.present = False
        r.cmd(0x31, 0.2)                                # D1 fixed: no source
        t0 = r.t2()
        while r.bus.mode_state() != W.MODE_NOSIGNAL and (r.t2() - t0) & 0xFFFF < 5000:
            r.m.run(200_000)
        r.check(r.bus.mode_state() == W.MODE_NOSIGNAL, "D1 fixed: NO SIGNAL")
        r.cmd(0x30, 0.2)                                # auto search in group again, no switch
        sd = r.m.addr("g_stSystemData") + SEARCH_PORT_OFF   # StructSystemDataType b4SearchPort (the port in use before the sleep)
        r.m.wr(sd, bytes([(r.m.rd(sd)[0] & 0xF0) | D1_PORT]))
        r.fd.set_clock(r.m, 0x71, None)
        r.watch(1500)
        r.check(r.sleep(), "case 1: power saving reached")
        r.bus.hdmi.present = True                       # the host picture on D2 comes up while D1 stays empty
        r.fd.set_clock(r.m, 0x71, 148_500)
        r.watch(WAKE_MS + 100)
        ln = r.lines()
        for x in ln[-40:]:
            say(f"    {x}")
        vis = visits(ln)
        r.check(vis[:1] == ["D2"], "case 1: the wake search visits D2 first", f"visits {vis[:4]}")
        r.check(r.bus.mode_state() == MODE_ACTIVE, f"case 1: ACTIVE within {WAKE_MS} ms of the wake", f"mode {r.bus.mode_state()}")
        r.watch(SETTLE_MS)
        r.check(r.bus.mode_state() == MODE_ACTIVE and r.power() == W.PWR_NORMAL, f"case 1: still ACTIVE {SETTLE_MS} ms later")
        r.bus.hdmi.present = False                      # case 2: the picture is gone, the clock stays
        r.watch(300)
        r.check(r.sleep(), "case 2: power saving reached")
        r.fd.set_clock(r.m, 0x71, 148_500)
        r.watch(DWELL_MS)
        vis = visits(r.lines())
        say(f"  case 2 visits after the wake line: {vis[:8]}")
        r.check(vis[:3] == ["D2", "D1", "D3"], "case 2: order D2 (wake port), D1, D3 (boot order)", f"visits {vis[:4]}")
        r.check(r.cr.resets == 0, "no chip reset (watchdog)", f"resets {r.cr.resets}")
    finally:
        r.bus.close()
    say(f"{'PASS' if r.fails == 0 else 'FAIL'} wakesearch_sim {a.bin.name}: {r.fails} failed")
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
