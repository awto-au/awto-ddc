#!/usr/bin/env python3
"""Read-only capture state of a unit over the debug link (#415 / #418 / #419): P5_AC memory mode, CAP_M1/M2 FREEZE (bit 2 = freeze request),
CAP_M1/M2 STATUS (bit 5 cap_frz_on), the MCU_DC chip mux; with --map also the firmware's flash-frame state (memory force, set-up count,
freeze record, video-flash result head, M-domain info). Answers "is the capture stuck frozen?" when a flash frame never lands in DDR.

usage: ./dev.py cap-state --unit 3 [--flash-mode | --pattern]   (scripts/cap_state.py --unit N --bus B [--map MAP])
--pattern CONNECTOR: host solid pattern on the unit; DDR lines + DCR picture counts in SDK and flash-frame mode (#419)
Log: ./tmp/logs/cap_state.log"""
import argparse
import time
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


LOG_SAMPLES = 48                                         # bursts spread over the DRAM log + note store region (chip A, port A)
MODE_WAIT_S = 2.5                                        # test cmd -> P5_AC frame buffer: video_flash_check.MODE_WAIT_S; expiry is logged
CAPTURE_WAIT_S = 0.1                                     # 6 frames at 60 Hz (16.7 ms each) so the capture has written after the set-up


def log_units() -> list[int]:
    import dram_log as D
    lo, hi = D.C["AWTO_DLOG_HDR_UNITS"], CHIP_UNITS
    return [(lo + k * (hi - lo) // LOG_SAMPLES) & ~1 for k in range(LOG_SAMPLES)]   # bursts at even units (docs/ddr-draw.md)


def log_samples(d) -> dict[int, bytes | None]:
    return {u: T.dc_burst_read(d, "a", u, 2) for u in log_units()}


def flash_mode_probe(d) -> int:
    import ddr_freeze_test as FT2
    import frc_buf_regs as R

    def state(tag: str) -> dict[int, bytes | None]:
        T.log(f"[{tag}] {R.fmt(R.snapshot(d.rdv))}")
        T.log(f"[{tag}] addresses (8 B units): {R.fmt_addresses(R.addresses(d.rdv))}")
        return log_samples(d)

    def diff(tag: str, a: dict, b: dict) -> None:
        ch = [u for u in a if a[u] != b[u]]
        T.log(f"[{tag}] DRAM log region: {len(ch)} of {len(a)} sampled bursts changed" + (f", units {', '.join(hex(u) for u in ch)}" if ch else ""))
        for u in ch[:6]:
            T.log(f"    {u:#08x}: {a[u].hex() if a[u] else None} -> {b[u].hex() if b[u] else None}")

    s0 = state("normal")
    s1 = log_samples(d)
    diff("normal, re-read", s0, s1)
    FT2.cmd(d.io, 0x19)                                  # AWTO_TC_MEM_FLASH: frame buffer, rotation off
    t = time.monotonic()
    while time.monotonic() - t < MODE_WAIT_S and FT2.prd(d.io, FT2.P5_AC) != 0x01:
        pass
    T.log(f"flash-frame mode: P5_AC {FT2.prd(d.io, FT2.P5_AC):#04x} after {time.monotonic() - t:.2f} s (limit {MODE_WAIT_S} s)")
    t = time.monotonic()
    while time.monotonic() - t < CAPTURE_WAIT_S:
        pass
    s2 = state("flash-frame")
    diff("flash-frame vs normal", s1, s2)
    FT2.cmd(d.io, FT2.TC_SDK)                            # 0x0D: SDK memory choice + user rotation back
    t = time.monotonic()
    while time.monotonic() - t < MODE_WAIT_S and FT2.prd(d.io, FT2.P5_AC) == 0x01:
        pass
    s3 = state("after 0x0D")
    diff("after 0x0D vs flash-frame", s2, s3)
    return 0


# #419: double-buffer / FIFO / input state by regdb name, read beside the line samples
PROBE_REGS = [("00", "STATUS0"), ("00", "WATCH_DOG_CTRL0"), ("00", "M1_VGIP_CTRL"), ("00", "VIDEO_DISPLAY_CONTROL_REG"),
              ("31", "I_DB_CTRL"), ("31", "D_DB_CTRL"), ("31", "IMD_DB_STATUS"), ("31", "IMD_DB_STATUS1"), ("31", "FC_INPUT_SEL_P01"),
              ("05", "CAP_M1_FIFO_STATUS"), ("05", "CAP_M1_ONEF_STATUS"), ("45", "CAP_M2_FIFO_STATUS"), ("45", "CAP_M2_ONEF_STATUS")]
PATTERN = "solid 64 128 192"                             # host window colour: any non-zero pixel shows the capture wrote it
PATTERN_DRAW_S = 1.0                                     # window map + first frames: draw logged at 0.45 s (video-flash send) x ~2
LINES = (0, 540, 1079)


def lines(d, tag: str) -> int:
    """Logs lines 0 / 540 / 1079 on both ports; returns how many of the 6 bursts hold non-zero bytes."""
    n = 0
    for p in ("a", "b"):
        for ln in LINES:
            b = T.dc_burst_read(d, p, ln * LINE_UNITS, 2)
            n += bool(b and any(b))
            T.log(f"[{tag}] DDR port {p} line {ln}: {b.hex(' ') if b else None}")
    return n


def dcr(d, tag: str) -> None:
    """D-domain DCR count of the displayed picture (after the DDR read): pixels above 32 = the display shows the window, 0 = black"""
    r = T.dcr_measure(d, 32, 768, 0)
    T.log(f"[{tag}] DCR (displayed picture, {3840 * 2160} px): above 32 {r.get('th1_num')}, above 768 {r.get('th2_num')}")


def pattern_probe(d, connector: str) -> int:
    """#419: host window of one colour, then DDR lines + named state in the SDK mode and in flash-frame mode (0x19), then 0x0D.
    Tells "capture writes nothing / zeros" from "frame lands" without the arm path. Changes only the memory mode."""
    import frc_buf_regs as R

    def regs(tag: str) -> None:
        T.log(f"[{tag}] " + " | ".join(R.decode(p, n, d.rdv(R.addr(p, n))) for p, n in PROBE_REGS))
        T.log(f"[{tag}] {R.fmt(R.snapshot(d.rdv))}")
        T.log(f"[{tag}] addresses (8 B units): {R.fmt_addresses(R.addresses(d.rdv))}")

    if FT.FIFO.exists():
        FT.FIFO.unlink()
    import subprocess
    with open(ROOT / "tmp/logs/host_pattern.out", "w") as out:
        proc = subprocess.Popen(["/usr/bin/python3", str(ROOT / "scripts/host_pattern.py"), "--connector", connector, "--fifo", str(FT.FIFO),
                                 "--initial", PATTERN], stdout=out, stderr=subprocess.STDOUT)
        try:
            t = time.monotonic()
            while time.monotonic() - t < PATTERN_DRAW_S:
                pass
            FT.pattern_cmd(" ".join(["solid"] + PATTERN.split()[1:]))   # host_pattern logs fullscreen / monitor on a command
            regs("SDK mode")
            n0 = lines(d, "SDK mode")
            dcr(d, "SDK mode")
            FT.cmd(d.io, 0x19)                               # AWTO_TC_MEM_FLASH: frame buffer, rotation off
            t = time.monotonic()
            while time.monotonic() - t < MODE_WAIT_S and FT.prd(d.io, FT.P5_AC) != 0x01:
                pass
            t = time.monotonic()
            while time.monotonic() - t < CAPTURE_WAIT_S:
                pass
            regs("flash-frame")
            n1 = lines(d, "flash-frame")
            dcr(d, "flash-frame")
            FT.cmd(d.io, FT.TC_SDK)
            T.log(f"pattern probe: non-zero bursts SDK mode {n0}/6, flash-frame mode {n1}/6 (0 = the capture writes no picture)")
        finally:
            FT.pattern_cmd("quit")
            proc.wait(timeout=3)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", type=int, required=True)
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--map", type=Path)
    ap.add_argument("--scan", type=int, default=0, help="N bursts spread over chip A: where is there data at all")
    ap.add_argument("--flash-mode", action="store_true", help="#431: capture addresses + DRAM log region samples before, in flash-frame mode "
                    "(test cmd 0x19) and after 0x0D; changes only the memory mode, no flash write")
    ap.add_argument("--pattern", metavar="CONNECTOR", help="#419: one-colour host window on CONNECTOR, DDR lines + double-buffer state "
                    "in the SDK mode and flash-frame mode (0x19, then 0x0D); no flash write")
    a = ap.parse_args()
    T.LOG = ROOT / "tmp/logs/cap_state.log"
    d = T.Dbg(a.unit, a.bus)
    if a.pattern:
        try:
            return pattern_probe(d, a.pattern)
        finally:
            d.io.close()
    if a.flash_mode:
        try:
            return flash_mode_probe(d)
        finally:
            d.io.close()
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
