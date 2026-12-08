#!/usr/bin/env python3
"""#371 full-image regression: DDC/CI, paged settings mailbox and OSD RGB edits.

Usage: AWTO_SIM_CORE=fast python scripts/rgb_controls_sim.py BIN MAP (big-endian image)
Uses the real settings, apply and SDK item-store code. Only the NOR peripheral
is extended: FF7B programming clears bits; FF60 sector erase sets them to one.
Persists the two SDK store sectors across fresh simulator boots. No hardware.
"""
import argparse
import os
from pathlib import Path

os.environ.setdefault("AWTO_SIM_CORE", "fast")
os.environ.setdefault("AWTO_SDCC_BE", "1")  # structures below are the project's big-endian firmware layout
import ctemp_sim as CT
import ddc_sim as D
import fw_sim as S
import menu_cli as MC
import osd_render as R
import settings_cli as C
import settings_table as T

RGB = ("user_red", "user_green", "user_blue")
EDGES = (0, 1, 127, 254, 255)
USER = T.BY_NAME["colour_temp"]["options"].index("User")
USER_VCP = 0x0B
# RL6449_Project.h: SDK EEPROM emulation in bank 15, pages 11 and 12.
NV_START, NV_END, SECTOR = 0xFB000, 0xFD000, 0x1000


class Nor(S.Dev):
    writes = (S.FlashPort.PORT, 0xFF60)

    def __init__(self, mem):
        self.mem, self.programs, self.erases = mem, 0, 0

    def init(self, m):
        self.flash = next(d for d in m.devs if isinstance(d, S.FlashDev))
        self.flash.fp.img = self.mem

    def on_write(self, m, a):
        if a == S.FlashPort.PORT:
            p = self.flash.fp.ptr
            assert NV_START <= p < NV_END, f"program outside SDK store: {p:#x}"
            self.mem[p] &= m.rd(a)[0]
            self.programs += 1
            self.flash.fp.ptr += 1
            self.flash._preload(m)
        elif m.rd(a)[0] & 1 and m.rd(0xFF61)[0] == 0x20:
            p = int.from_bytes(m.rd(0xFF64, 3), "big") & ~(SECTOR - 1)
            assert NV_START <= p < NV_END, f"erase outside SDK store: {p:#x}"
            self.mem[p:p + SECTOR] = b"\xff" * SECTOR
            self.erases += 1


class Run:
    def __init__(self, a, mem):
        self.nor, self.eng, self.trace = Nor(mem), D.DdcEngine(), CT.CtsTrace()
        self.s = R.Session(a.bin, a.map, "1080p60", devs=[self.nor, self.eng, self.trace])
        self.s.boot()
        self.m = self.s.bus.m
        self.ddc = D.Mccs(self.s.bus, self.eng)
        self.box = C.Box(self.s.bus, a.map.read_text(), sim=True)
        self.menu = MC.Menu(self.box, a.map.read_text(), sim=True)

    def gains(self):
        b = self.m.rd(self.m.addr("g_stColorProcData"), 6)
        return [int.from_bytes(b[k:k + 2], "big") for k in (0, 2, 4)]

    def mode(self):
        return self.box.get_row(T.BY_NAME["colour_temp"])

    def preset(self, name):
        self.ddc.set(0x14, CT.VCP_OF[name])
        self.s.bus.wait(0.4)  # Set has no reply; allow the main-loop apply to complete

    def save(self):
        self.ddc.tx(bytes([0x0C]), reply=False)  # real DDC/CI Save Current Settings
        self.s.bus.wait(13.0)

    def close(self):
        self.s.bus.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    a = ap.parse_args()
    mem = bytearray(a.bin.read_bytes().ljust(0x100000, b"\xff"))
    mem[NV_START:NV_END] = b"\xff" * (NV_END - NV_START)
    checks = 0

    def check(ok, text):
        nonlocal checks
        checks += 1
        if not ok:
            raise AssertionError(text)

    r = Run(a, mem)
    try:
        tbl = CT.table(R.ROOT)
        # Every preset/channel/edge through every real frontend. No User precondition.
        for path in ("ddc", "mailbox", "osd"):
            for preset, gains in tbl.items():
                for channel, name in enumerate(RGB):
                    row = T.BY_NAME[name]
                    for value in (*EDGES, gains[channel] >> 4):
                        r.preset(preset)
                        check(r.gains() == gains, f"{preset}: immutable table gains")
                        r.trace.seen.clear()
                        if path == "ddc":
                            r.ddc.set(row["vcp"], value)
                            r.s.bus.wait(0.4)
                        elif path == "mailbox":
                            check(r.box.set_row(row, value) == value, "mailbox success/readback")
                        else:
                            r.menu.cmd("open", row["page"])
                            r.menu.cmd("select", row["id"])
                            r.menu.cmd("set", value)  # MO_SET result must be success
                        want = list(gains)
                        want[channel] = value << 4
                        check(r.mode() == USER and r.ddc.get(0x14)["cur"] == USER_VCP,
                              f"{path} {preset} {name}={value}: User selected")
                        check(r.gains() == want, f"{path}: untouched gains preserved: {r.gains()} != {want}")
                        check(r.ddc.get(row["vcp"])["cur"] == value and r.box.get_row(row) == value,
                              f"{path}: gain readback")
                        check(r.trace.coef() is not None, f"{path}: hardware coefficient apply")
                    if path == "osd":
                        r.menu.cmd("close")
            print(f"PASS {path}: all five presets, three channels, five edges and equal-value transition", flush=True)

        # Explicit User selects its pending triple rather than seeding from the preset.
        want = [17, 89, 231]
        for name, value in zip(RGB, want):
            r.box.set_row(T.BY_NAME[name], value)
        r.preset("6500")
        r.ddc.set(0x14, USER_VCP)
        r.s.bus.wait(0.4)
        check(r.gains() == [v << 4 for v in want], "pending User survives preset round trip")
        # Real OSD key edit takes the same path; confirm with Menu.
        r.preset("7500")
        r.menu.cmd("open", T.BY_NAME["user_red"]["page"])
        r.menu.cmd("select", T.BY_NAME["user_red"]["id"])
        r.menu.cmd("enter")
        r.menu.cmd("key", MC.KEYS["right"])
        r.menu.cmd("key", MC.KEYS["menu"])
        check(r.mode() == USER and r.gains() == [tbl["7500"][0] + 16, *tbl["7500"][1:]], "OSD key edit")
        r.menu.cmd("close")
        want = r.gains()
        r.save()
        check(r.nor.programs > 0, "real SDK store programmed")
        check(r.m.rd(r.m.addr("g_stAwtoNv") + 3)[0] == 0, "no flash operations inside DDC handler")
        programs = r.nor.programs
        for name, value in zip(RGB, want):
            r.box.set_row(T.BY_NAME[name], value >> 4)
        r.save()
        check(r.nor.programs == programs, "equal User edits cause no flash writes")
    finally:
        r.close()

    r = Run(a, mem)
    try:
        check(r.mode() == USER and r.gains() == want, "cold reboot restores User mode and gains")
        r.preset("9300")
        r.save()
    finally:
        r.close()
    r = Run(a, mem)
    try:
        check(r.mode() != USER and r.gains() == tbl["9300"], "cold reboot restores selected preset")
        r.ddc.set(0x14, USER_VCP)
        r.s.bus.wait(0.4)
        check(r.gains() == want, "stored User survives preset and cold reboot")
        r.box.call(2, 0x04, 1)  # defaults are raw stores, not interactive RGB edits
        r.s.bus.wait(0.4)
        check(r.mode() == T.BY_NAME["colour_temp"]["default"] and r.gains() == tbl["SRGB"],
              "factory reset keeps the default preset")
        r.ddc.set(0x14, USER_VCP)
        r.s.bus.wait(0.4)
        check(r.gains() == [128 << 4] * 3, "factory reset also resets the stored User triple")
        # Inject an integrator refusal to exercise the real VCP return path.
        r.preset("SRGB")
        before = r.gains()
        r.m.stub("set_veto", lambda m, regs: {"val": 1})
        try:
            r.box.call(2, T.BY_NAME["user_red"]["vcp"], 1)
        except SystemExit as err:
            check("refused" in str(err), "mailbox reports refusal")
        else:
            raise AssertionError("mailbox falsely reported success")
        r.ddc.set(T.BY_NAME["user_red"]["vcp"], 1)
        check(r.mode() != USER and r.gains() == before, "refusal has no mode/gain side effects")
    finally:
        r.close()
    print(f"PASS rgb_controls_sim: {checks} checks", flush=True)


if __name__ == "__main__":
    main()
