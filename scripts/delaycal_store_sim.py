#!/usr/bin/env python3
"""#243 sim check: stored delay calibration (HDMI D2 boot, first 1 s tick after ACTIVE runs AwtoDiagT3Mark).

Cases (AwtoManId / AwtoNvDcalLoad stubbed after ACTIVE only; the boot's own manifest read runs as built):
  none    no manifest: measure, no store
  first   manifest, no stored item: measure + store (item = image id + the 5 words)
  stored  manifest + matching stored item: no measurement, the 5 words come from the item
Log: tmp/logs/delaycal_store_sim.log.
"""
import argparse
import sys
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import osd_render as R
from _repo import ROOT

LOG = ROOT / "tmp" / "logs" / "delaycal_store_sim.log"
DIAG = 0xF6D0                       # isr_g_stAwtoDiag (RL6449_Project.h)
WORDS = (27, 29, 32, 34, 36)        # usDelayXms10, usDelay5us10, usDelayXus100, usDelayXusIsr100, usDelay5usIsr10
T3_WAIT = 38                        # usT3Wait64: set once the mark pair ran
IMG_ID = bytes((0x12, 0x34, 0x56, 0x78))
STORED = (0x1111, 0x2222, 0x3333, 0x4444, 0x5555)
ITEM_LEN = 14
# sdcccall 3 (Keil order): generic pointer arg R3:R2:R1, __xdata pointer arg R6:R7, char result R7


def gptr(r):
    return r["r"][2] << 8 | r["r"][1]


def xptr(r):
    return r["r"][6] << 8 | r["r"][7]


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def run(binp: Path, mapp: Path, mode: str, case: str) -> bool:
    s = R.Session(binp, mapp, mode)
    m = s.bus.m
    armed, cal, store = [False], [0], []

    def be16(b, o):
        return b[o] << 8 | b[o + 1]

    def man_id(m_, r):
        if not armed[0]:
            return None
        if case == "none":
            return {"r7": 0}
        m.wr(gptr(r), IMG_ID)
        return {"r7": 1}

    def load(m_, r):
        if not armed[0]:
            return None
        if case != "stored":
            return {"r7": 0}
        m.wr(xptr(r), IMG_ID + b"".join(w.to_bytes(2, "big") for w in STORED))
        return {"r7": 1}

    def on_cal(m_, r):
        cal[0] += 1

    def on_store(m_, r):
        store.append(bytes(m.rd(xptr(r), ITEM_LEN)))
    m.stub("AwtoManId", man_id)
    m.stub("AwtoNvDcalLoad", load)
    m.stub("AwtoDiagDelayCal", on_cal)
    m.stub("AwtoNvDcalStore", on_store)
    s.boot()
    armed[0] = True
    s.bus.wait(1.5)                 # first 1 s diag tick after ACTIVE + margin for the ~11 ms measurement
    d = bytes(m.rd(DIAG, 48))
    words = tuple(be16(d, o) for o in WORDS)
    ran = be16(d, T3_WAIT) != 0
    if case == "none":
        ok = ran and cal[0] == 1 and not store
    elif case == "first":
        ok = ran and cal[0] == 1 and len(store) == 1 and store[0][:4] == IMG_ID and \
            tuple(be16(store[0], 4 + 2 * i) for i in range(5)) == words
    else:
        ok = ran and cal[0] == 0 and not store and words == STORED
    say(f"{binp.name} {case}: {'PASS' if ok else 'FAIL'} mark pair {'ran' if ran else 'NOT run'}; measurements {cal[0]}; "
        f"stores {[x.hex() for x in store] or 'none'}; diag words {[hex(w) for w in words]}")
    m.close()
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--case", choices=("none", "first", "stored", "all"), default="all")
    a = ap.parse_args()
    cases = ("none", "first", "stored") if a.case == "all" else (a.case,)
    res = [run(a.bin, a.map, a.mode, c) for c in cases]     # every case runs
    return 0 if all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
