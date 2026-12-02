#!/usr/bin/env python3
"""Read-only capture state of a unit over the debug link (#415 / #418 / #419): P5_AC memory mode, CAP_M1/M2 FREEZE (bit 2 = freeze request),
CAP_M1/M2 STATUS (bit 5 cap_frz_on), the MCU_DC chip mux; with --map also the firmware's flash-frame state (memory force, set-up count,
freeze record, video-flash result head, M-domain info). Answers "is the capture stuck frozen?" when a flash frame never lands in DDR.

usage: ./dev.py cap-state --unit 3        (scripts/cap_state.py --unit N --bus B [--map MAP])
Log: ./tmp/logs/cap_state.log"""
import argparse
from pathlib import Path

import ddr_frame_test as T
import ddr_freeze_test as FT
from _repo import ROOT

REGS = {"P5_AC mem mode": 0x05AC, "CAP_M1_FREEZE": 0x0527, "CAP_M2_FREEZE": 0x4527, "CAP_M1_STATUS": 0x052A, "CAP_M2_STATUS": 0x452A,
        "M_DOMAIN_CLIENT_MUX_CTRL0": 0x37B0, "M_DOMAIN_CLIENT_MUX_CTRL1": 0x37B1}
SYMS = {"g_ucAwtoMemForce": 1, "g_ucAwtoMemSetN": 1, "g_ucAwtoMstepN": 1, "g_stAwtoFrz": 6, "g_ucAwtoFlashMode": 1, "g_ucAwtoFlashIgn": 1,
        "g_stAwtoVf": 8, "g_stMDomainInfo": 3}           # bytes shown per symbol (struct heads: state / seq / why fields first)
CHIP_UNITS = 1 << 22                                     # one chip = 2^22 units of 8 B (32 MiB): the port address wraps there (docs/ddr-draw.md)
LINE_UNITS = 3840 * 3 // 8                               # one DDR line = 3840 px x 3 B (docs/video-flash-design.md: 11 520 B) in 8 B units


def sym(mp: str, name: str) -> int | None:
    for ln in mp.splitlines():
        p = ln.split()
        if len(p) >= 3 and p[2] == "_" + name:
            return int(p[1], 16)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", type=int, required=True)
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--map", type=Path)
    ap.add_argument("--scan", type=int, default=0, help="N bursts spread over chip A: where is there data at all")
    a = ap.parse_args()
    T.LOG = ROOT / "tmp/logs/cap_state.log"
    d = T.Dbg(a.unit, a.bus)
    try:
        for name, reg in REGS.items():
            v = FT.prd(d.io, reg)
            T.log(f"{name} ({reg:#06x}) = {v:#04x}" + (f"  freeze req {v >> 2 & 1}" if "FREEZE" in name else "")
                  + (f"  cap_frz_on {v >> 5 & 1}" if "STATUS" in name else ""))
        if a.map:
            mp = a.map.read_text(errors="replace")
            for name, n in SYMS.items():
                ad = sym(mp, name)
                if ad is None:
                    T.log(f"{name}: not in {a.map.name}")
                    continue
                T.log(f"{name} ({ad:#06x}) = {d.block(ad, n).hex(' ')}")
        for p in ("a", "b"):
            r = T.MCU_DC[p]
            T.log(f"MCU_DC port {p}: CMD {d.rdv(r['cmd']):#04x} LEN {d.rdv(r['len']):#04x} READ_FLAG {d.rdv(r['flag']):#04x}")
        import ddr_note_read as DN
        import dram_log as D
        hdr = D.ddr_reader(d, DN.regs())(D.C["AWTO_DLOG_HDR_UNITS"])   # port A: is the DRAM log header still readable?
        T.log(f"DRAM log header burst (port A, unit {D.C['AWTO_DLOG_HDR_UNITS']:#x}): {hdr.hex(' ') if hdr else None}, "
              f"valid {D.header(lambda u: hdr) is not None}")
        for p in ("a", "b"):                              # frame lines 0 / 540 / 1079 (1440 units of 8 B per DDR line): all 0 = no capture data
            for line in (0, 540, 1079):
                b = T.dc_burst_read(d, p, line * LINE_UNITS, 2)
                T.log(f"DDR port {p} line {line}: {b.hex(' ') if b else None}")
        for k in range(a.scan):                           # where does any data sit? chip A wraps at 2^22 units (docs/ddr-draw.md)
            u = k * (CHIP_UNITS // a.scan)
            b = T.dc_burst_read(d, "a", u, 2)
            T.log(f"DDR port a unit {u:#08x}: {b.hex(' ') if b else None}")
    finally:
        d.io.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
