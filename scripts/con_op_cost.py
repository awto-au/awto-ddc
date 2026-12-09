#!/usr/bin/env python3
"""Per-operation CPU cost of the console / cards / selector in fw_sim: inclusive clk per call of named functions.

usage: AWTO_SIM_CORE=fast con_op_cost.py BIN MAP [--fn A,B,...] [--wait S]
- One boot at 1080p60 with the sync console on (boot backfill + live lines), then the card_shot.py shot list (osd_golden order).
- Per function: calls, total / mean / max clk (DW8051 clocks, interrupts inside the call included). Hook: PC at entry,
  return = the stacked return address with SP back to entry SP - 2.
- Sim clocks, not unit time: compare images with each other, not with the unit.
Log: tmp/logs/con_op_cost.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_shot as CS
import osd_render as R
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/con_op_cost.log"
FNS = ["AwtoConLogInit", "AwtoConLogSync", "AwtoSyncLine", "AwtoDiagConsole", "AwtoConTitleBar", "AwtoCardOpenW",
       "AwtoCardShow", "AwtoInfoCard", "AwtoSourceOpen", "AwtoSrcSigs", "AwtoSourceKey", "AwtoOsdSyncPoll"]
SP, ALL_BANKS = 0x81 - 0x80, 0xFFFF            # sfr view starts at 0x80


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def hook(m, names):
    stats = {n: [0, 0, 0] for n in names}                  # calls, total clk, max clk
    frames = []                                            # (name, sp at entry, clk at entry)
    c = m.core

    def on_ret(m2, _r):
        sp = c.sfr[SP]
        while frames and frames[-1][1] - 2 == sp:
            n, _sp, k0 = frames.pop()
            d = m2.p.clk - k0
            st = stats[n]
            st[0] += 1; st[1] += d; st[2] = max(st[2], d)

    def on_entry(name):
        def f(m2, _r):
            sp = c.sfr[SP]
            ret = c.iram[sp] << 8 | c.iram[sp - 1]
            frames.append((name, sp, m2.p.clk))
            lst = m2.stubs.setdefault(ret, [])
            if not any(n == "__ret" for _b, n, _f in lst):
                lst.append((None, "__ret", on_ret))
                c.pch[ret] |= ALL_BANKS
        return f

    for n in names:
        if "_" + n in m.sym:
            m.stub(n, on_entry(n))
        else:
            say(f"{n}: not in the map (macro, inlined or dead), not measured")
    return stats


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--fn", default=",".join(FNS))
    ap.add_argument("--wait", type=float, default=0.6, help="fw s after each shot's commands (osd_golden's default)")
    a = ap.parse_args()
    names = [n for n in a.fn.split(",") if n]
    s = R.Session(a.bin, a.map, "1080p60")
    try:
        stats = hook(s.bus.m, names)
        s.boot(sync_console=True)
        say(f"{a.bin.name}: boot done")
        for name, cmds in CS.SHOTS:
            if name not in CS.CHAIN:
                CS.send(s, CS.CLEAR)
                CS.send(s, CS.K_MENU)
            for cmd in cmds:
                CS.send(s, cmd)
            s.bus.wait(a.wait)
    finally:
        s.bus.close()
    say(f"{'function':<18}{'calls':>7}{'total_clk':>14}{'mean_clk':>11}{'max_clk':>11}")
    for n in names:
        k, t, mx = stats[n]
        say(f"{n:<18}{k:>7}{t:>14}{(t // k if k else 0):>11}{mx:>11}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
