#!/usr/bin/env python3
"""Input selector on a unit with injected keys (awto-ddc#137 q1 order, #141 q3 no support keeps it open).

usage (via dev.py): ./dev.py selector-check [--unit N] [--map F]
        selector_check.py MAP --bus N --serial S   (MAP = the map of the image ON the unit; dev.py passes the flashed one)
- SOURCE (test cmd 0x05) opens the selector: map width AWTO_SRC_COLS, item = the current input.
- No support: the SDK event (g_stOsdInfo.ucOsdEventMsg = 3, direct write; NOT test cmd 0x13 = video-flash write) with the
  selector open: still open after NOSUP_S, item unchanged.
- Order: 4 SOURCE steps go round once (Auto, D2 HDMI-1, D3 HDMI-2, D1 DP-1 = items 0, 4, 5, 3, from the current input on);
  then MENU cancels at once (the steps end on the input it opened on: an idle commit there switches nothing).
- Reads: g_stOSDUserData.ucOsdInputPort (ITEM_OFS), g_ucOsdWidth. Ring lines: ./dev.py synclog afterwards.
Log: tmp/logs/selector_check.log
"""
import argparse
import sys
import time
from pathlib import Path

from _log import log_line as _log_line
from _repo import ROOT

sys.path.insert(0, str(ROOT / "scripts"))
LOG = ROOT / "tmp/logs/selector_check.log"
TESTCMD_OFF = 0x28                              # isr_g_stAwtoDiag test cmd byte
OSD_EV_OFS_AT = 45                              # diag byte: offsetof(StructOsdInfo, ucOsdEventMsg)
ITEM_OFS = 19                                   # g_stOSDUserData.ucOsdInputPort (selector_switch_unit.py, fw_sim probe)
K_MENU, K_SOURCE = 4, 5                         # test cmd = key message + 1 (keymap_unit.py)
OSDEV_NOSUPPORT = 3                             # RTD2014Include.h _OSDEVENT_SHOW_NOSUPPORT_MSG
SRC_COLS = 46                                   # console.h AWTO_SRC_COLS
ITEM = {0: "Auto", 3: "D1 DP-1", 4: "D2 HDMI-1", 5: "D3 HDMI-2"}
ORDER = [0, 4, 5, 3]                            # #137 q1: Auto, HDMI 1, HDMI 2, DisplayPort
# A key: taken by the next AwtoKeyPoll (one main pass, ~3 ms at 300 passes/s) + the selector draw (~175 ms in the sim, #139)
# = 0.2 s; x1.25 -> 0.25 s. Expiry = the step reads FAIL with its value.
KEY_S = 0.25
# No support with the selector open: the card would replace it in the same pass; the SDK's 3 s power-saving timer is the
# other path, so watch 3 s x1.25.
NOSUP_S = 3.75


def say(s):
    _log_line(s, LOG)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("map", type=Path)
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--serial", required=True)
    a = ap.parse_args()
    import dbg_link
    import i2cbus
    import settings_cli as C
    from rtd_i2c_bridge import Real
    bus = a.bus
    i2cbus.require_unit(bus, a.serial)
    mt = a.map.read_text(errors="replace")
    fails = 0

    def check(what, ok, detail=""):
        nonlocal fails
        fails += 0 if ok else 1
        say(f"  {'PASS' if ok else 'FAIL'} {what}" + (f": {detail}" if detail else ""))

    with dbg_link.linked(bus, 5):
        io = Real(bus, allow_write=True)
        box = C.Box(io, mt)
        x = lambda n: C.xaddr(mt, n)
        diag, osdi, ud, width = x("isr_g_stAwtoDiag"), x("g_stOsdInfo"), x("g_stOSDUserData"), x("g_ucOsdWidth")
        item = lambda: box.xrd(ud + ITEM_OFS, 1)[0]
        wid = lambda: box.xrd(width, 1)[0]

        def key(k, what):
            t0 = time.monotonic()
            box.xwr(diag + TESTCMD_OFF, bytes([k]))
            while box.xrd(diag + TESTCMD_OFF, 1)[0] != 0 and time.monotonic() - t0 < KEY_S:
                pass                                        # cleared when the firmware takes it
            while time.monotonic() - t0 < KEY_S:
                pass                                        # its draw (KEY_S bound, see above)
            say(f"  key {what}: item {item()} ({ITEM.get(item(), '?')}), map width {wid()}")

        say(f"selector_check bus {bus} {a.serial} {a.map.name}")
        it0 = item()
        want = ORDER[ORDER.index(it0) + 1:] + ORDER[:ORDER.index(it0) + 1] if it0 in ORDER else ORDER
        key(K_SOURCE, "SOURCE (open)")
        if wid() != SRC_COLS:                               # a console a key opened swallows SOURCE: MENU, then again
            key(K_MENU, "MENU (close the console)")
            key(K_SOURCE, "SOURCE (open)")
        check("SOURCE opens the selector on the current input", wid() == SRC_COLS and item() == it0,
              f"width {wid()}, item {item()} (was {it0})")
        ev = box.xrd(diag + OSD_EV_OFS_AT, 1)[0]
        box.xwr(osdi + ev, bytes([OSDEV_NOSUPPORT]))
        say(f"  no-support event written (g_stOsdInfo + {ev} = {OSDEV_NOSUPPORT})")
        t0 = time.monotonic()
        closed = None
        while time.monotonic() - t0 < NOSUP_S:
            if wid() != SRC_COLS:
                closed = time.monotonic() - t0
                break
        check(f"#141 q3: no support does not replace the open selector ({NOSUP_S} s)", closed is None and item() == it0,
              f"width {wid()}, item {item()}" + (f", closed after {closed:.2f} s" if closed is not None else ""))
        steps = []
        for _ in want:
            key(K_SOURCE, "SOURCE (step)")
            steps.append(item())
        key(K_MENU, "MENU (cancel)")
        check("#137 q1: order Auto, HDMI-1, HDMI-2, DP-1", steps == want,
              " -> ".join(ITEM.get(s, str(s)) for s in steps))
        check("MENU cancels: closed, input item back", wid() != SRC_COLS and item() == it0, f"width {wid()}, item {item()}")
        io.close()
    say(f"{'PASS' if fails == 0 else 'FAIL'} selector_check: {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
