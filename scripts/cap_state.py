#!/usr/bin/env python3
"""Read-only capture state of a unit over the debug link (#415 / #418): P5_AC memory mode, CAP_M1/M2 FREEZE (bit 2 = freeze request),
CAP_M1/M2 STATUS (bit 5 cap_frz_on). Answers "is the capture stuck frozen?" when a flash frame never lands in DDR.

usage: cap_state.py --unit 3 --bus 11      (debug link on first: ./dev.py link on --unit 3)
Log: ./tmp/logs/cap_state.log"""
import argparse

import ddr_frame_test as T
import ddr_freeze_test as FT

REGS = {"P5_AC mem mode": 0x05AC, "CAP_M1_FREEZE": 0x0527, "CAP_M2_FREEZE": 0x4527, "CAP_M1_STATUS": 0x052A, "CAP_M2_STATUS": 0x452A}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", type=int, required=True)
    ap.add_argument("--bus", type=int, required=True)
    a = ap.parse_args()
    T.LOG = T.ROOT / "tmp/logs/cap_state.log" if hasattr(T, "ROOT") else None
    d = T.Dbg(a.unit, a.bus)
    try:
        for name, reg in REGS.items():
            v = FT.prd(d.io, reg)
            T.log(f"{name} ({reg:#06x}) = {v:#04x}" + (f"  freeze req {v >> 2 & 1}" if "FREEZE" in name else "")
                  + (f"  cap_frz_on {v >> 5 & 1}" if "STATUS" in name else ""))
    finally:
        d.io.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
