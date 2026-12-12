#!/usr/bin/env python3
"""Where does the firmware spend a window of boot time? PC sampling in fw_sim (#216).

usage: sim_pcprofile.py BIN MAP --from MS --to MS [--mode 1080p60|2160p60] [--every N] [--top 20]
       sim_pcprofile.py BIN MAP --pre-t2 [--top 20]
  --pre-t2 (#466): reset -> AwtoSyncT2Start (crystal clock, before the Timer2 tick), every instruction: wall ms per function
  (dw8051 clock + flash-fetch model: uncached fetch until the cache is on) and each function's first entry.
  Boots from reset; at fw time --from starts sampling the PC every N instructions until --to (fw ms, the ring's clock).
  Prints functions by share of the samples (the function the PC is in, banked code resolved by bank + pc).
  The sim has no peripherals: hardware polls and frame waits (ScalerTimerWaitForEvent) are not modelled; CPU-bound stretches
  (OSD draws, flash reads, loops) are real. A function that dominates a window the unit also spends is where to look.
Log: ./tmp/logs/sim_pcprofile.log
"""
import argparse
import collections
import sys
from pathlib import Path

import isostamp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as S

LOG = S.ROOT / "tmp/logs/sim_pcprofile.log"
STEP = 20_000            # instructions between clock checks while skipping to --from (1.6 ms of fw time)
PRE_T2_MAX = 500_000     # --pre-t2 bound: 10x the 48.6 k instructions of the fffc5346 image (#466); expiry = exit with the last function


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--from", dest="t0", type=float)
    ap.add_argument("--to", dest="t1", type=float)
    ap.add_argument("--pre-t2", action="store_true")
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--every", type=int, default=500)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    bus = S.SimBus(a.bin, a.map, video=a.mode, port="D2", boot=False)
    m = bus.m
    if a.pre_t2:
        lines = pre_t2(m, a)
    elif a.t0 is None or a.t1 is None:
        ap.error("--from and --to, or --pre-t2")
    else:
        lines = window(bus, m, a)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(isostamp.now() + " " + "\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def pre_t2(m, a) -> list[str]:
    if m.wall_ms is None:
        raise SystemExit("--pre-t2 needs the dw8051 core (real time from its clock model)")
    excl, first, n = collections.Counter(), {}, 0
    while True:
        fn = str(m.where(m.p.bank, m.p.pc)).split("+")[0]
        first.setdefault(fn, m.wall_ms)
        if fn == "_AwtoSyncT2Start":
            break
        if n >= PRE_T2_MAX:
            raise SystemExit(f"--pre-t2: no AwtoSyncT2Start within {PRE_T2_MAX} instructions (last {fn})")
        w = m.wall_ms
        m.run(1)
        excl[fn] += m.wall_ms - w
        n += 1
    lines = [f"{a.bin.name} reset -> Timer2 start: {m.wall_ms:.2f} ms wall, {n} instr"]
    lines += [f"  {v:7.2f} ms  {f}" for f, v in excl.most_common(a.top)]
    lines += ["first entry (ms):"] + [f"  {v:7.2f}  {f}" for f, v in sorted(first.items(), key=lambda kv: kv[1])[:3 * a.top]]
    return lines


def window(bus, m, a) -> list[str]:
    while bus.now() * 1000 < a.t0:
        m.run(STEP)
    hits, n = collections.Counter(), 0
    while bus.now() * 1000 < a.t1:
        m.run(a.every)
        hits[m.where(m.p.bank, m.p.pc)] += 1
        n += 1
    lines = [f"{a.bin.name} window {a.t0:.0f}..{a.t1:.0f} ms ({n} samples every {a.every} instr)"]
    return lines + [f"  {100 * c / n:5.1f} %  {f}" for f, c in hits.most_common(a.top)]


if __name__ == "__main__":
    sys.exit(main())
