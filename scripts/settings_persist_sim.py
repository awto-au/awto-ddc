#!/usr/bin/env python3
"""Settings survive a reset (awto-ddc#486): mailbox set -> save -> reset -> read back, real SDK item store in fw_sim.

usage: settings_persist_sim.py BIN MAP
  Rows: console_mode, kvm_prefill, search_dp_ms (aux block, enum / bool / step grid), osd_timeout (SDK OSD field).
  Rounds, each ends in a fresh boot from the same NOR (rgb_controls_sim.Nor, store sectors erased at the start):
    gate    save (VCP 0xE3 = 2), host quiet past the gate (AWTO_NV_STABLE_MS / DDC idle 10 s x 1.25) -> kept
    reset   save, test cmd 0x4C (warm reset by watchdog bite, as dev.py osd wdt-bite) right after -> kept (#486)
    prep    save, test cmd AWTO_TC_FLASH_PREP (dev.py reset / flash run it before the ISP reset) -> kept
    nosave  set only, reset at once: INFO line (a reset with no command inside the gate window; not a check)
Exit 1 on a failed check. Log: ./tmp/logs/settings_persist_sim.log
"""
import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("AWTO_SIM_CORE", "fast")
os.environ.setdefault("AWTO_SDCC_BE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import osd_render as R
import osd_test as OT
import rgb_controls_sim as RG
import settings_cli as C
import settings_table as T
from _log import log_line as _log_line

LOG = R.ROOT / "tmp/logs/settings_persist_sim.log"
TC_WDT_BITE = OT.CMD_ONLY["wdt-bite"]
TC_FLASH_PREP = 0x71        # RL6449_Project.h AWTO_TC_FLASH_PREP
GATE_WAIT_S = 12.5          # AWTO_NV_DDC_IDLE_MS 10 s x 1.25 (sim s); expiry: the read back after the reboot fails
CMD_WAIT_S = 1.0            # main loop takes the test cmd (<= 375 ms OSD draw, #60) + flush halts (sector erase 400 ms max, FlashHalt)
ROWS = ("console_mode", "kvm_prefill", "search_dp_ms", "osd_timeout")
VALUES = {"gate": (2, 1, 5000, 60), "reset": (0, 0, 4200, 45), "prep": (1, 1, 6100, 90), "nosave": (2, 0, 7000, 20)}


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


class Run:
    def __init__(self, a, mem):
        self.nor = RG.Nor(mem)
        self.s = R.Session(a.bin, a.map, "1080p60", devs=[self.nor])
        self.s.boot()
        self.box = C.Box(self.s.bus, a.map.read_text(), sim=True)

    def get(self):
        return tuple(self.box.get_row(T.BY_NAME[n]) for n in ROWS)

    def set(self, vals):
        for n, v in zip(ROWS, vals):
            self.box.set_row(T.BY_NAME[n], v)

    def cmd(self, c):
        a, bus = self.s.diag + OT.TESTCMD_OFF, self.s.bus
        ok = bus.write(0x6A, 0x01, bytes([a >> 8])) and bus.write(0x6A, 0x03, bytes([c])) and bus.write(0x6A, 0x3B, bytes([a & 0xFF]))
        if not ok:
            raise SystemExit(f"test cmd 0x{c:02X}: NAK")
        bus.wait(CMD_WAIT_S)

    def close(self):
        self.s.bus.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    a = ap.parse_args()
    say(f"settings_persist_sim {a.bin.name}")
    mem = bytearray(a.bin.read_bytes().ljust(0x100000, b"\xff"))
    mem[RG.NV_START:RG.NV_END] = b"\xff" * (RG.NV_END - RG.NV_START)
    fails, last, prev, kept = 0, None, "", None
    for name, vals in VALUES.items():
        r = Run(a, mem)
        try:
            if last is not None:
                got = r.get()
                ok = got == last
                fails += 0 if ok else 1
                say(f"{'PASS' if ok else 'FAIL'} {prev} -> reboot: {dict(zip(ROWS, got))} (want {dict(zip(ROWS, last))})")
            r.set(vals)
            p0 = r.nor.programs
            if name == "gate":
                r.box.call(2, C.CMD, 2)
                r.s.bus.wait(GATE_WAIT_S)
            elif name == "reset":
                r.box.call(2, C.CMD, 2)
                r.cmd(TC_WDT_BITE)
            elif name == "prep":
                r.box.call(2, C.CMD, 2)
                r.cmd(TC_FLASH_PREP)
            say(f"  {name}: set {dict(zip(ROWS, vals))}, store bytes programmed {r.nor.programs - p0}")
            if name == "nosave":
                kept = last
        finally:
            r.close()
        last, prev = vals, name
    r = Run(a, mem)
    try:
        got = r.get()
        say(f"INFO nosave -> reboot: {dict(zip(ROWS, got))} ({'pending values lost: no command before the reset' if got == kept else 'kept'})")
    finally:
        r.close()
    say(f"{'FAIL' if fails else 'PASS'} settings_persist_sim: {fails} failed of {len(VALUES) - 1}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
