#!/usr/bin/env python3
"""Where do long watchdog poke gaps go in the sim (#138)? PC samples between pokes, per gap over --over ms.

usage: AWTO_SIM_CORE=fast poke_gap_sim.py BIN MAP [--mode 1080p60] [--over 40] [--ms 3000] [--step 5000]
- Runs from reset for --ms fw ms (ChipReset model clock); samples function + bank every --step instructions.
- Each gap over --over ms (ChipReset.long): its ends and the functions sampled inside it (count, share).
Log: tmp/logs/poke_gap_sim.log
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as S
from _repo import ROOT

LOG = ROOT / "tmp/logs/poke_gap_sim.log"


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--over", type=float, default=40.0, help="gap ms worth listing")
    ap.add_argument("--ms", type=float, default=3000.0, help="fw ms to run from reset")
    ap.add_argument("--step", type=int, default=5000, help="instructions per PC sample")
    ap.add_argument("--top", type=int, default=12)
    a = ap.parse_args()
    bus = S.SimBus(a.bin, a.map, "pgap-" + a.bin.stem, None, boot=False, video=a.mode)
    m = bus.m
    cr = next(d for d in m.devs if type(d).__name__ == "ChipReset")
    cr.LONG_MS = a.over
    say(f"poke_gap_sim {a.bin.name}: {a.ms:.0f} fw ms, gaps over {a.over} ms")
    samples, seen, n0 = Counter(), 0, cr.nclears
    while cr.advance(m) < a.ms:
        m.run(a.step)
        if cr.nclears != n0:                         # a poke since the last sample: a new gap starts
            n0 = cr.nclears
            if len(cr.long) > seen:
                for t, g, fr, to in cr.long[seen:]:
                    tot = sum(samples.values()) or 1
                    say(f"gap {g:.1f} ms ending at {t:.0f} ms: from {fr} to {to}; {tot} samples")
                    for f, c in samples.most_common(a.top):
                        say(f"    {c:6d} {100 * c / tot:5.1f} %  {f}")
                seen = len(cr.long)
            samples.clear()
        samples[f"{m.where(m.p.bank, m.p.pc)}@{m.p.bank}"] += 1
    say(f"done: {cr.nclears} pokes, longest {cr.max_gap:.1f} ms (ended by {cr.max_who}), {len(cr.long)} gaps over {a.over} ms, "
        f"stage {bus.diag()['stage']}, mode {bus.mode_state()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
