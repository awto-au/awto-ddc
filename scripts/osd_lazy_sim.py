#!/usr/bin/env python3
"""OSD set-up on first use (#479) in fw_sim: nothing OSD before the picture; a key during bring-up still opens a screen.

usage: AWTO_SIM_CORE=fast osd_lazy_sim.py BIN MAP [--mode 1080p60] [--png DIR]
- boot_splash forced off (set_get stub, as splash_sim) so only a key or the console can open the OSD.
- picture: cold boot to ACTIVE with no key: g_ucAwtoOsdReady still 0 at ACTIVE (no OSD set-up before the picture).
- key in INITIAL / SEARCH (one fresh boot each): SOURCE pressed as soon as the mode state is reached (MENU acts only in
  ACTIVE / no signal / no support, keys.c); the selector opens before ACTIVE, the set-up ran (g_ucAwtoOsdReady = 1), a map
  is open (g_ucOsdWidth != 0). PNG of the selector.
Exit 1 on a failed check. Log: ./tmp/logs/osd_lazy_sim.log
"""
import argparse
import os
import sys
from pathlib import Path

from _log import log_line as _log_line

os.environ.setdefault("AWTO_SIM_CORE", "fast")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import key_sim_test as K
import osd_render as R
import osd_test as T
from fw_sim import SimError

ROOT = R.ROOT
LOG = ROOT / "tmp/logs/osd_lazy_sim.log"
SET_ID_BOOT_SPLASH = 122            # registry id boot_splash
MODE_INITIAL, MODE_SEARCH, MODE_ACTIVE = 0, 1, 3     # Global.h EnumModeStatus
POWER_ON_INSTR = 20_000_000         # reset -> mode INITIAL after the power-on ~6.4 M instr (fw_sim_trace 63486054) x ~3
STEP = 20_000                       # 1.6 ms of fw time: a key lands within the mode state it is aimed at
OPENERS = ("AwtoOsdEnsure", "osd_tc_open_part", "AwtoOsdScreenBeginLow", "OsdDispOsdMessage", "osd_tc_font_resident", "AwtoSourceOpen")
OPENS_KEPT = 12                     # first OSD users listed per boot (diagnosis of a failed check)
POLL_MS = 10                        # sim time between checks after the key
TC_KEY_SOURCE = 0x05                # test cmd: injected SOURCE (key_sim_test: 0x01..0x05 = AUTO UP DOWN MENU SOURCE)
SHOW_MS = 100                       # open -> shown: the selector draws over a few main passes before AwtoOsdShow
SEL_OPEN_MS = 300                  # injected key -> AwtoSourceOpen: next main pass; Keys.cmd's 300 ms settle as the bound; expiry = FAIL


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


class Run:
    def __init__(self, a):
        self.a, self.fails = a, 0

    def check(self, ok, what, detail=""):
        say(f"  {'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        self.fails += 0 if ok else 1

    def session(self):
        s = R.Session(self.a.bin, self.a.map, self.a.mode)
        s.bus.m.stub("set_get", lambda m_, q: {"val": 0} if (q["a1"] & 0xFF) == SET_ID_BOOT_SPLASH else None)
        self.opens = []
        for fn in OPENERS:
            if "_" + fn in s.bus.m.sym:
                s.bus.m.stub(fn, self._watch(s, fn))
        return s, K.Keys(s)

    def _watch(self, s, fn):
        def f(m_, q):
            if len(self.opens) < OPENS_KEPT:
                self.opens.append(f"{fn}@mode{s.bus.mode_state()}")
        return f

    def ready(self, s):
        """g_ucAwtoOsdReady; None for an image before #479 (no such flag: the ready checks pass, the others still apply)"""
        try:
            return s.bus.m.rd(s.bus.m.addr("g_ucAwtoOsdReady"))[0]
        except SimError:                    # symbol not in the map
            return None

    def to_mode(self, s, want, after_power_off=True):
        """run until the mode state is `want` (after the POWER_OFF at boot when asked); False on the budget"""
        m, used, seen_off = s.bus.m, 0, not after_power_off
        while used < POWER_ON_INSTR:
            st = s.bus.mode_state()
            seen_off = seen_off or st not in (MODE_INITIAL,)
            if seen_off and st == want:
                return True
            m.run(STEP); used += STEP
        return False

    def picture(self):
        s, _k = self.session()
        try:
            ok = s.bus.run_until_mode(MODE_ACTIVE, chunk=STEP)
            self.check(ok, "cold boot reaches ACTIVE", f"instr {s.bus.m.instr} (splash off)")
            early = [o for o in self.opens if not o.endswith(f"@mode{MODE_ACTIVE}")]
            self.check(self.opens != [] and early == [], "no OSD user before the picture (first one in ACTIVE)", f"OSD users {self.opens}")
        finally:
            s.bus.close()

    def key_in(self, name, mode):
        s, k = self.session()
        try:
            ok = self.to_mode(s, mode)
            self.check(ok, f"{name}: mode state reached", f"mode {s.bus.mode_state()}")
            if not ok:
                return
            self.check(self.ready(s) in (0, None), f"{name}: no OSD set-up yet", f"{self.ready(s)}")
            s.bus.dbg_link_on()                         # #79: the test-cmd slave answers only with the link on (Session.boot does this)
            s.t0 = s.bus.now()
            ad = k.diag + T.TESTCMD_OFF                 # injected SOURCE (test cmd), no wait after it (Keys.cmd waits 300 ms)
            s.bus.write(0x6A, 0x01, bytes([ad >> 8])); s.bus.write(0x6A, 0x03, bytes([TC_KEY_SOURCE])); s.bus.write(0x6A, 0x3B, bytes([ad & 0xFF]))
            waited, opened = 0, []
            while not opened and waited < SEL_OPEN_MS:
                k.wait(POLL_MS); waited += POLL_MS
                opened = [o for o in self.opens if o.startswith("AwtoSourceOpen")]
            self.check(opened != [], f"{name}: SOURCE opens the selector", f"{waited} ms; OSD users {self.opens}")
            self.check(opened != [] and not opened[0].endswith(f"@mode{MODE_ACTIVE}"), f"{name}: opened before the picture", f"{opened}")
            self.check(self.ready(s) in (1, None), f"{name}: OSD set-up ran (g_ucAwtoOsdReady 1)")
            w = s.bus.m.rd(k.osd_w)[0]                  # at the poll that saw the open (display setting may close it later, main too)
            self.check(w != 0, f"{name}: a map is open", f"g_ucOsdWidth {w}, mode {s.bus.mode_state()}")
            if self.a.png:
                k.wait(SHOW_MS)
                self.a.png.mkdir(parents=True, exist_ok=True)
                R.save(s.snap(), self.a.png / f"selector_key_{name}.png", "grey", 1)
        finally:
            s.bus.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--png", type=Path)
    a = ap.parse_args()
    r = Run(a)
    say(f"osd_lazy_sim {a.bin.name}")
    r.picture()
    r.key_in("INITIAL", MODE_INITIAL)
    r.key_in("SEARCH", MODE_SEARCH)
    say(f"{'PASS' if r.fails == 0 else 'FAIL'} osd_lazy_sim {a.bin.name}: {r.fails} failed")
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
