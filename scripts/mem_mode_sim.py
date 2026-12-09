#!/usr/bin/env python3
"""#165 step 2 in fw_sim: test cmds 0x0C (frame buffer forced) / 0x0D (SDK memory choice) at the sim's timing.

usage: AWTO_SIM_CORE=fast mem_mode_sim.py BIN MAP [--mode 2160p60] [--no-frc | --flash [--rotate]]
- Boot to ACTIVE, 0x0C, 0x0D; each step's sync-log lines decoded by scripts/sync_log.py (the image's .sync.tsv).
- FRC image: 0x0C -> 'frame buffer forced' + 'memory select:frame-sync frame buffer' + back to ACTIVE;
  0x0D -> 'back to the SDK choice' + 'memory select:frame-sync line buffer'.
- --flash (#418, FRC image): 0x19 -> 'flash-frame mode' + frame buffer (force 2); 0x1A -> g_stAwtoFrz result (sim: IVS flag reads set, so split on every try);
  0x0D -> both unfrozen together + line buffer.
- --rotate (#431): disp_rotate 180 stubbed (unit 3). Every write to CAP_Mx_DDR_CTRL1 / CAP_Mx_ROTATION with the capture on checks the
  capture footprint (forward from MEM_ADDR / BL2, backward from BL3 / BL4 when rotation_cw180_en, 2^22-unit wrap) against the DRAM log +
  note store (AWTO_DLOG_HDR_UNITS .. chip end): an overlap is a FAIL.
- --no-frc (default build): 0x0C -> 'refused: FRC not built', no memory-select line.
- DDR status polls are not modelled in the sim (#26): this checks the firmware path, not the DDR.
Log: tmp/logs/mem_mode_sim.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as FS
import osd_render as R
import osd_test as T
import sync_log as S
from _log import shared
from _repo import ROOT

LOG = ROOT / "tmp/logs/mem_mode_sim.log"
BOOT_S = 3.0      # boot to ACTIVE at 4K60 in the sim ~2 s firmware time (h2160 gate) x 1.25, rounded up
TC_MEM_FLASH, TC_FLASH_FREEZE = 0x19, 0x1A     # RL6449_Project.h AWTO_TC_MEM_FLASH / AWTO_TC_FLASH_FREEZE (#418)
FRZ_SPLIT, FRZ_TRIES = 2, 3                    # AWTO_FRZ_ST_SPLIT, AWTO_FRZ_TRIES
CAP_CTRL1, CAP_FRZ_EN = (0x0527, 0x4527), 0x04  # regdb CAP_M1_DDR_CTRL1 / CAP_M2_DDR_CTRL1, cap_frz_en
SET_DISP_ROTATE, ROT_180 = 32, 1                # registry id 32 disp_rotate, value 180 (card_window_sim)
CHIP_UNITS = 1 << 22                           # one chip = 2^22 units of 8 B; capture addresses wrap there (docs/ddr-map.md)
CMD_S = 0.03      # test cmd consumed (one main pass, ~3 ms) before the re-run's M-domain lines (hardware: +37 ms); x~1 (sim time)
STEP_S = 1.0      # one display-setting re-run: 217 ms on hardware (#26 meas4k), FineTune + IVS waits; x ~4 for the frame-buffer path


def say(s):
    shared(LOG).say(s)


def segs(lo: int, hi: int) -> list[tuple[int, int]]:
    """[lo, hi) in units, split at the chip wrap."""
    span = min(hi - lo, CHIP_UNITS)
    lo %= CHIP_UNITS
    n = lo + span
    return [(lo, n)] if n <= CHIP_UNITS else [(lo, CHIP_UNITS), (0, n - CHIP_UNITS)]


class CapFoot(FS.Dev):
    """#431: capture write footprint per chip at every capture control / rotation write, vs the DRAM log region [lo, CHIP_UNITS)."""

    def __init__(self, lo: int):
        import frc_buf_regs as RB
        self.RB, self.lo, self.bad, self.seen = RB, lo, [], set()
        self.ch = (("05", "M1"), ("45", "M2"))
        self.writes = tuple(RB.addr(pg, f"CAP_{m}_{r}") for pg, m in self.ch for r in ("DDR_CTRL1", "ROTATION"))

    def _u(self, m, pg, name, n=4) -> int:
        return int.from_bytes(bytes(m.rd(self.RB.addr(pg, name), n)), "big") & 0x0FFFFFFF

    def foot(self, m, pg, ch) -> tuple[list[tuple[int, int]], str]:
        rb = self.RB
        a1, msk_en = rb.field(pg, f"CAP_{ch}_DDR_CTRL1", "cap_cap_en")
        v1 = m.rd(a1)[0]
        if not v1 & msk_en:
            return [], ""
        db = v1 & rb.field(pg, f"CAP_{ch}_DDR_CTRL1", "cap_db_en")[1]
        a3, m3 = rb.field(pg, f"CAP_{ch}_DDR_CTRL3", "cap_3buf_en")
        ar, mr = rb.field(pg, f"CAP_{ch}_ROTATION", "rotation_cw180_en")
        cw = m.rd(ar)[0] & mr
        step, lines = self._u(m, pg, f"CAP_{ch}_LINE_STEP_MSB"), self._u(m, pg, f"CAP_{ch}_LINE_NUM_H", 2)
        mem, bl2, bl3, bl4 = (self._u(m, pg, f"CAP_{ch}_{r}_ADDR_MSB") for r in ("MEM", "BL2", "BL3", "BL4"))
        fwd = [mem] + ([bl2] if db else []) + ([bl3] if db and m.rd(a3)[0] & m3 and not cw else [])
        out = [sg for b in fwd for sg in segs(b, b + lines * step)]
        if cw:                                       # CW180: frames written backward from BL3 (BL4 in 2-buffer), alternating with forward (#418)
            for b in [bl3] + ([bl4] if db else []):
                out += segs(b - (lines - 1) * step, b + step)
        desc = (f"mem {mem:#x} bl2 {bl2:#x} bl3 {bl3:#x} bl4 {bl4:#x} step {step:#x} lines {lines} db {int(bool(db))} cw180 {int(bool(cw))}")
        return out, desc

    def on_write(self, m, a):
        for pg, ch in self.ch:
            sg, desc = self.foot(m, pg, ch)
            hit = [(x, y) for x, y in sg if y > self.lo]
            key = (ch, desc)
            if desc and key not in self.seen:
                self.seen.add(key)
                say(f"  capture {ch} on: {desc}; writes {', '.join(f'{x:#x}..{y - 1:#x}' for x, y in sg)}"
                    + (f"  OVERLAPS the DRAM log region {self.lo:#x}.." if hit else ""))
                if hit:
                    self.bad.append(f"{ch}: {desc}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="2160p60")
    ap.add_argument("--no-frc", action="store_true")
    ap.add_argument("--flash", action="store_true", help="#418 flash-frame sequence only: 0x19, 0x1A, 0x0D")
    ap.add_argument("--rotate", action="store_true", help="#431: disp_rotate 180 + capture footprint vs the DRAM log region")
    a = ap.parse_args()
    say(f"mem_mode_sim {a.bin.name} mode {a.mode}{' (FRC off)' if a.no_frc else ''}{' rotate 180' if a.rotate else ''}")
    foot = None
    if a.rotate:
        import dram_log as D
        foot = CapFoot(D.C["AWTO_DLOG_HDR_UNITS"])
    s = R.Session(a.bin, a.map, a.mode, devs=[foot] if foot else ())
    if a.rotate:
        s.bus.m.stub("set_get", lambda m_, r: {"val": ROT_180} if (r["a1"] & 0xFF) == SET_DISP_ROTATE else None)
    rows, ring, fails, last = S.load_rows(S.tsv_for(a.map)), S.sym(a.map, "g_stAwtoSync"), 0, None

    def new_lines(title):                     # ring keeps 24 entries: new = after the last line seen (lines carry ms stamps)
        nonlocal last
        _h, lines = S.decode(S.read_ring(s.bus.m.rd, ring), rows)
        out = lines[lines.index(last) + 1:] if last in lines else lines
        last = lines[-1] if lines else last
        say(f"  {title}: {len(out)} new lines")
        for ln in out:
            say(f"    {ln}")
        return "\n".join(out)

    def check(ok, what):
        nonlocal fails
        say(f"  {'PASS' if ok else 'FAIL'} {what}")
        fails += 0 if ok else 1

    def cmd(c, wait_s=STEP_S):
        addr = s.diag + T.TESTCMD_OFF
        b = s.bus
        if not (b.write(0x6A, 0x01, bytes([addr >> 8])) and b.write(0x6A, 0x03, bytes([c])) and b.write(0x6A, 0x3B, bytes([addr & 0xFF]))):
            say(f"  test cmd 0x{c:02X} NAK")
        b.wait(wait_s)

    try:
        s.boot()
        s.bus.wait(BOOT_S)
        t = new_lines("boot")
        check("ACTIVE" in t, "boot reaches ACTIVE")
        if a.flash:                          # #418 alone: the sim heartbeat at ~10 s drains the ring before a longer run is read
            cmd(TC_MEM_FLASH)
            t = new_lines("test cmd 0x19 (flash-frame mode)")
            check("flash-frame mode (test cmd 0x19)" in t, "0x19 request line")
            if not a.rotate:                 # Rotate 180 is frame buffer already: no select change, no line
                check("memory select:frame-sync frame buffer (force 2)" in t, "memory select -> frame buffer, force 2")
            check("->ACTIVE:display set" in t, "back to ACTIVE in flash-frame mode")
            frz = S.sym(a.map, "g_stAwtoFrz")
            seq0 = s.bus.m.rd(frz)[0]
            cmd(TC_FLASH_FREEZE)
            t = new_lines("test cmd 0x1A (freeze)")
            st = list(s.bus.m.rd(frz, 4))
            frz_bits = [s.bus.m.rd(r)[0] & CAP_FRZ_EN for r in CAP_CTRL1]
            say(f"  g_stAwtoFrz seq {st[0]} (was {seq0}) state {st[1]} try {st[2]} held {st[3]}; cap_frz_en M1 M2 {frz_bits}")
            check(st[0] == (seq0 + 1) & 0xFF, "freeze result posted (seq + 1)")
            # sim: event flags are plain cells, the IVS flag reads set after its clear -> every try counts as split (hardware proves the same-frame path)
            check(st[1] == FRZ_SPLIT and st[2] == FRZ_TRIES and "on all 3 tries, capture left live" in t, "freeze: 3 tries, split logged (sim IVS flag)")
            check(frz_bits == [0, 0], "split: both chips left live (cap_frz_en 0)")
            cmd(0x0D, CMD_S)                 # read before the re-run: its M-domain step lines (#216, 24) push the unfreeze line out of the tail
            t = new_lines("test cmd 0x0D after the freeze")
            s.bus.wait(STEP_S - CMD_S)
            t += "\n" + new_lines("test cmd 0x0D re-run")
            check("capture unfrozen on M1 + M2 together" in t, "0x0D unfreezes both chips")
            if not a.rotate:
                check("memory select:frame-sync line buffer" in t, "memory select -> line buffer")
        else:
            cmd(0x0C)
            t = new_lines("test cmd 0x0C")
            if a.no_frc:
                check("refused: FRC not built" in t, "0x0C refused in the FRC-off image")
                check("memory select" not in t, "no memory-select change")
            else:
                check("frame buffer forced" in t, "0x0C request line")
                check("memory select:frame-sync frame buffer" in t, "memory select -> frame-sync frame buffer")
                check("->ACTIVE:display set" in t, "back to ACTIVE in frame-buffer mode")
                check("test cmd 0x0C / 0x0D (memory mode)" in t, "request line names the memory test cmd")
                cmd(0x0C)
                check("already forced" in new_lines("test cmd 0x0C again"), "repeat logged as already")
                cmd(0x0D)
                t = new_lines("test cmd 0x0D")
                check("back to the SDK choice" in t, "0x0D request line")
                check("memory select:frame-sync line buffer" in t, "memory select -> line buffer")
                check("->ACTIVE:display set" in t, "back to ACTIVE in line-buffer mode")
            cmd(0x0D)
            check("already" in new_lines("test cmd 0x0D again"), "0x0D with nothing forced logged as already")
        if foot:
            check(not foot.bad, f"capture never writes the DRAM log region (#431){': ' + '; '.join(foot.bad) if foot.bad else ''}")
            check(len(foot.seen) > 0, "capture footprint seen at least once (the rotate boot is in frame-buffer mode)")
    finally:
        s.bus.close()
    say(f"mem_mode_sim: {'PASS' if not fails else f'FAIL ({fails})'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
