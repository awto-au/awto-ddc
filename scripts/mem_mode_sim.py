#!/usr/bin/env python3
"""#165 step 2 in fw_sim: test cmds 0x0C (frame buffer forced) / 0x0D (SDK memory choice) at the sim's timing.

usage: AWTO_SIM_CORE=fast mem_mode_sim.py BIN MAP [--mode 2160p60] [--no-frc | --flash]
- Boot to ACTIVE, 0x0C, 0x0D; each step's sync-log lines decoded by scripts/sync_log.py (the image's .sync.tsv).
- FRC image: 0x0C -> 'frame buffer forced' + 'memory select:frame-sync frame buffer' + back to ACTIVE;
  0x0D -> 'back to the SDK choice' + 'memory select:frame-sync line buffer'.
- --flash (#418, FRC image): 0x19 -> 'flash-frame mode' + frame buffer (force 2); 0x1A -> g_stAwtoFrz result (sim: IVS flag reads set, so split on every try);
  0x0D -> both unfrozen together + line buffer.
- --no-frc (default build): 0x0C -> 'refused: FRC not built', no memory-select line.
- DDR status polls are not modelled in the sim (#26): this checks the firmware path, not the DDR.
Log: tmp/logs/mem_mode_sim.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
STEP_S = 1.0      # one display-setting re-run: 217 ms on hardware (#26 meas4k), FineTune + IVS waits; x ~4 for the frame-buffer path


def say(s):
    shared(LOG).say(s)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="2160p60")
    ap.add_argument("--no-frc", action="store_true")
    ap.add_argument("--flash", action="store_true", help="#418 flash-frame sequence only: 0x19, 0x1A, 0x0D")
    a = ap.parse_args()
    say(f"mem_mode_sim {a.bin.name} mode {a.mode}{' (FRC off)' if a.no_frc else ''}")
    s = R.Session(a.bin, a.map, a.mode)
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

    def cmd(c):
        addr = s.diag + T.TESTCMD_OFF
        b = s.bus
        if not (b.write(0x6A, 0x01, bytes([addr >> 8])) and b.write(0x6A, 0x03, bytes([c])) and b.write(0x6A, 0x3B, bytes([addr & 0xFF]))):
            say(f"  test cmd 0x{c:02X} NAK")
        b.wait(STEP_S)

    try:
        s.boot()
        s.bus.wait(BOOT_S)
        t = new_lines("boot")
        check("ACTIVE" in t, "boot reaches ACTIVE")
        if a.flash:                          # #418 alone: the sim heartbeat at ~10 s drains the ring before a longer run is read
            cmd(TC_MEM_FLASH)
            t = new_lines("test cmd 0x19 (flash-frame mode)")
            check("flash-frame mode (test cmd 0x19)" in t, "0x19 request line")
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
            cmd(0x0D)
            t = new_lines("test cmd 0x0D after the freeze")
            check("capture unfrozen on M1 + M2 together" in t, "0x0D unfreezes both chips")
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
    finally:
        s.bus.close()
    say(f"mem_mode_sim: {'PASS' if not fails else f'FAIL ({fails})'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
