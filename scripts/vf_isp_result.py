#!/usr/bin/env python3
"""Read the flash-in-video writer's run result over ISP (MCU halted): for a unit the writer left halted (#403 / #420).

usage: vf_isp_result.py BUS --serial S --map IMAGE.map [--reset] [--identity TEXT]
- Enters ISP (MCU halted), reads the 14 B no-init run record (StAwtoVfRes at AWTO_VFRES_ADDR) and, as a control,
  the diag block magic ('AD'): a zero control means ISP XDATA reads don't return RAM, so the record can't be trusted.
- --reset: scaler reset after the read (the unit reboots). Without it the MCU is left halted (ISP still entered).
Log: tmp/logs/vf_isp_result.log
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i2cbus
import rtd_isp_probe as P
import rtd_proto
import rtd_tech_osd as T

RES_N = 14                                   # sizeof(StAwtoVfRes), fw/test/video_flash.h
WHY = {0: "ok", 1: "not frozen", 2: "header", 3: "lost", 4: "sector", 5: "stall", 6: "no ladder", 7: "guard", 8: "write lost",
       9: "erase", 10: "verify", 11: "not one sector", 12: "status register", 13: "time", 14: "watchdog", 15: "chip",
       16: "copy refused", 17: "ladder not 16k+8", 18: "no frame"}


def sym(map_text: str, name: str) -> int | None:
    m = re.search(r"([0-9A-F]{8})\s+_?" + re.escape(name) + r"\b", map_text)
    return int(m.group(1), 16) & 0xFFFF if m else None


def define(name: str) -> int | None:
    """value of a RL6449_Project.h #define: a number, or (OTHER - N) / (OTHER + N)"""
    h = (P.repo_root() / "fw/sdk/Project/Header/RL6449_Project.h").read_text(errors="replace")
    m = re.search(r"#define\s+" + re.escape(name) + r"\s+(.+?)\s*(//|$)", h, re.MULTILINE)
    if not m:
        return None
    v = m.group(1).strip().strip("()").strip()
    e = re.fullmatch(r"(\w+)\s*([-+])\s*(0x[0-9A-Fa-f]+|\d+)", v)
    if e:
        base = define(e.group(1))
        return None if base is None else base + (1 if e.group(2) == "+" else -1) * int(e.group(3), 0)
    return int(v, 0) if re.fullmatch(r"0x[0-9A-Fa-f]+|\d+", v) else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bus", type=int)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--identity")
    a = ap.parse_args()
    (P.repo_root() / "tmp/logs").mkdir(parents=True, exist_ok=True)
    P.LOG = rtd_proto.setup_logs("vf_isp_result").main
    i2cbus.require_unit(a.bus, a.serial, a.identity)
    mt = Path(a.map).read_text(errors="replace")
    res_at = define("AWTO_VFRES_ADDR")
    diag_at = sym(mt, "isr_g_stAwtoDiag") or sym(mt, "g_stAwtoDiag")
    if res_at is None or diag_at is None:
        raise SystemExit(f"need AWTO_VFRES_ADDR ({res_at}) and the diag block symbol ({diag_at})")
    t = T.TechOsd(a.bus)
    t.enter()
    try:
        o = t.o
        ctl = bytes(o.rd(diag_at + i) for i in range(2))
        rec = bytes(o.rd(res_at + i) for i in range(RES_N))
    finally:
        if a.reset:
            t.reset()
    P.log(f"control: diag magic at 0x{diag_at:04X} = {ctl!r} ({'RAM readable' if ctl == b'AD' else 'NOT the diag magic: ISP XDATA reads untrusted'})")
    P.log(f"record at 0x{res_at:04X}: {rec.hex(' ')}")
    chk = 0x5A
    for b in rec[:13]:
        chk ^= b
    P.log(f"magic 0x{rec[0]:02X} ({'v2' if rec[0] == 0x57 else 'v1' if rec[0] == 0x56 else 'none'}), copy {rec[1]}, why {rec[2]} = "
          f"{WHY.get(rec[2], '?')}, flags 0x{rec[3]:02X}, SR 0x{rec[4]:02X}, seq {rec[5]}, sectors done "
          f"{rec[6] << 8 | rec[7]}, pages {rec[8] << 8 | rec[9]}, halt {rec[10]}, write ms {rec[11] << 8 | rec[12]}, "
          f"check {'ok' if chk == rec[13] else f'BAD (want 0x{chk:02X})'}")
    P.log("scaler reset sent: the unit reboots" if a.reset else "MCU left halted (no reset)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
