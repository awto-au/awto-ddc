#!/usr/bin/env python3
"""#139 in fw_sim: power-on log, selector with per-port status, D2 -> D3 -> D2 switch log; PNGs, ring decode, loop rate.

usage: AWTO_SIM_CORE=fast sync_sim.py BIN MAP [--mode 1080p60] [--out tmp/sync]
       AWTO_SIM_CORE=fast sync_sim.py --rate BIN MAP     loop rate only (console auto-open off): idle ACTIVE, selector open;
                                                          works on images without #139 (A/B)
- Boot with the console auto-open ON (firmware default): the power-on episode opens the console once settled.
  Checks: ring magic, power-on lines (-> ACTIVE, backlight pin on (delay 100 ms default, registry 127), timing), console opened by itself, no chip reset.
  #162 s3b: the SDK mode is in the system transition line ('system:A -> B (N ms): why; mode'), the backlight pin in the panel machine's.
- Console closed, selector opened (SOURCE): PNG; loop rate with the selector open vs closed (diag usLoopRate).
- Test cmd 0x33 (D3, no source in the sim) then 0x32 (back to D2): switch episodes decoded by scripts/sync_log.py
  (the host decoder), console auto-open on each; PNG per episode.
- Watchdog ages from the crash record (rtd_crash) after all of it.
PNGs: <out>/poweron_console.png, selector_status.png, switch_d3_console.png, switch_d2_console.png (+ _crop).
Log: tmp/logs/sync_sim.log
"""
import argparse
import re
import sys
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import osd_model as M
import osd_render as R
import osd_test as T
import rtd_crash as C
import sync_log as S
from _repo import ROOT
from PIL import Image

LOG = ROOT / "tmp/logs/sync_sim.log"
K_MENU, K_SOURCE, CON_CLOSE = 0x04, 0x05, 0x44     # injected MENU / SOURCE; test cmd 0x44 = console close (fw/test/testcmd.c)
POWER_KEY = 0x3E                                    # test cmd 0x3E = the POWER key (soft off / on, #151)
CON_LOOK_S = 1.5                                # after ACTIVE: the console that opened itself is up (closes at 3 s, AWTO_CON_HOLD_MS)
SETTLE_S = 3.0      # a switch to ACTIVE + console open: AWTO_SYNC_OPEN_MS 2 s + one console draw (~0.3 s sim) x ~1.25
RATE_S = 2.5        # usLoopRate covers the last ~1 s; 2.5 s = two full windows after a change


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def rate_only(a) -> int:
    s = R.Session(a.bin, a.map, a.mode)
    try:
        s.boot()
        s.bus.wait(RATE_S)
        rd = lambda: int.from_bytes(s.bus.m.rd(s.diag + 42, 2), "big")
        idle = rd()
        addr = s.diag + T.TESTCMD_OFF
        s.bus.write(0x6A, 0x01, bytes([addr >> 8])) and s.bus.write(0x6A, 0x03, bytes([K_SOURCE])) and \
            s.bus.write(0x6A, 0x3B, bytes([addr & 0xFF]))
        s.bus.wait(RATE_S)
        say(f"  measured, sim loop rate {a.bin.name}: idle ACTIVE {idle}/s, selector open {rd()}/s")
    finally:
        s.bus.close()
    return 0


EVENT_IVS = 0x01                                    # Global.h _EVENT_IVS


def confirm_expiry(r):
    """#467: ivs_start held off for SysMachineConfirm's read only (other IVS waits see the sim's flag): the switch D3 -> auto
    search D2 must expire the frame confirm (94 10 line), go back to search, never ACTIVE; fault off -> ACTIVE again."""
    m = r.m
    mm = re.search(r"^CH_SysMachineConfirm=0x([0-9a-f]+)$", m.map_text, re.MULTILINE)      # static: its code segment = its entry
    if not mm:
        r.check(False, "frame confirm expiry: SysMachineConfirm in the map")
        return
    m.sym["_SysMachineConfirm"] = int(mm.group(1), 16)
    st = {"on": True, "in": False}

    def entry(m_, regs):
        st["in"] = True                             # watch only: the next IVS status read is the confirm's

    def ivs(m_, regs):
        mine, st["in"] = st["in"], False
        if st["on"] and mine and (regs["a1"] & 255) == EVENT_IVS:
            return {"val": 0}
        return None
    m.stub("SysMachineConfirm", entry)
    m.stub("ScalerTimerGetEventStatus", ivs)
    r.cmd(0x33, 0.2)                                # D3 (no source), the auto search lands on D2
    r.s.bus.wait(2.0)                               # SDK no-signal + D2 search + display setting + the 71 ms limit, a few rounds
    mode_held = r.s.bus.mode_state()
    _h, lines = S.decode(S.read_ring(m.rd, r.ring), r.rows, whole=True)
    txt = "\n".join(lines)
    say(f"  frame confirm expiry (fault on): {len(lines)} ring lines; mode state {mode_held}")
    for ln in lines[-40:]:
        say(f"    {ln}")
    r.check("ACTIVE frame confirm EXPIRED:no IVS in " in txt, "fault on: 'ACTIVE frame confirm EXPIRED:no IVS' line")
    r.check("->SEARCH:judge:frame confirm expired" in txt, "fault on: DISPLAY SETTING -> SEARCH by 'judge:frame confirm expired'")
    first = next((i for i, ln in enumerate(lines) if "frame confirm EXPIRED" in ln), len(lines))
    r.check(mode_held != 3 and not any("->ACTIVE:" in ln for ln in lines[first:]), "fault on: never ACTIVE without the confirm",
            f"mode state {mode_held}")
    st["on"] = False
    r.check(r.s.bus.run_until_mode(3), "fault off: ACTIVE again")
    r.s.bus.wait(0.5)
    _h, lines = r.episode("frame confirm, fault off")
    r.check(any("ACTIVE wait:timing confirmed by" in ln for ln in lines), "fault off: 'ACTIVE wait:timing confirmed by' line")


class Run:
    def __init__(self, a):
        self.a, self.fails = a, 0
        self.s = R.Session(a.bin, a.map, a.mode)
        self.m = self.s.bus.m
        self.rows = S.load_rows(S.tsv_for(a.map))
        self.ring = S.sym(a.map, "g_stAwtoSync")
        self.gpio = self.m.addr("g_stAwtoGpio")
        self.key = self.m.addr("g_stAwtoKey")
        self.cr = next(d for d in self.m.devs if type(d).__name__ == "ChipReset")
        mt = a.map.read_text(errors="replace")
        self.caddr, self.csyms = C.map_addr(mt), C.load_syms(mt)

    def check(self, ok, what, detail=""):
        say(f"  {'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        self.fails += 0 if ok else 1

    def cmd(self, c, wait=0.5):
        addr = self.s.diag + T.TESTCMD_OFF
        b = self.s.bus
        ok = b.write(0x6A, 0x01, bytes([addr >> 8])) and b.write(0x6A, 0x03, bytes([c])) and b.write(0x6A, 0x3B, bytes([addr & 0xFF]))
        if not ok:
            say(f"  test cmd 0x{c:02X} NAK")
        b.wait(wait)

    def episode(self, title):
        h, lines = S.decode(S.read_ring(self.m.rd, self.ring), self.rows)
        say(f"  {title}: episode {S.KINDS.get(h['kind'], h['kind'])}, {len(lines)} lines, done {h['done']}, lost {h.get('lost', 0)}")
        for ln in lines:
            say(f"    {ln}")
        return h, lines

    def sync_summary(self, lines, title, want_done, want_fail):
        """docs/sync-log-design.md: one 'sync DONE' per episode at ACTIVE, 'sync FAILED' when the episode ends in NO SIGNAL / NO SUPPORT; times in order"""
        done = [ln for ln in lines if "sync DONE" in ln]
        fail = [ln for ln in lines if "sync FAILED" in ln]
        self.check(len(done) == want_done and len(fail) == want_fail, f"{title}: {want_done} 'sync DONE', {want_fail} 'sync FAILED' line(s)",
                   f"{len(done)} / {len(fail)}")
        for ln in done:
            m = re.search(r"scan ok \+(\d+)ms, timing \+(\d+)ms, ACTIVE (\d+)ms", ln)
            if m:
                s, ti, ac = map(int, m.groups())
                self.check(s <= ti <= ac, f"{title}: DONE times in order (scan ok <= timing <= ACTIVE)", ln.strip())
            else:
                self.check("ACTIVE " in ln, f"{title}: DONE line has the ACTIVE time (unseen stamps print '-')", ln.strip())

    def console(self):
        return self.m.rd(self.gpio + 3)[0] | self.m.rd(self.key + 3)[0]

    def loop_rate(self):
        return int.from_bytes(self.m.rd(self.s.diag + 42, 2), "big")     # StAwtoDiag.usLoopRate at 42 (BE image)

    def shot(self, name):
        st = self.s.snap()
        out = self.a.out / f"{name}.png"
        img = np.array(R.render_snap(st, "grey", 1))
        Image.fromarray(img).resize((R.PANEL_W // 2, R.PANEL_H // 2), Image.BOX).save(out)
        mask = np.any(img != np.array(R.BGS["grey"], np.uint8), axis=2)
        if M.summary(st)["en"] and mask.any():
            ys, xs = np.nonzero(mask)
            Image.fromarray(img[max(0, ys.min() - 16):ys.max() + 17, max(0, xs.min() - 16):xs.max() + 17]).save(
                out.with_name(name + "_crop.png"))
        say(f"  png {out} (OSD {'on' if M.summary(st)['en'] else 'OFF'}, grid {M.summary(st)['cols']}x{M.summary(st)['rows']})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--out", type=Path, default=ROOT / "tmp/sync")
    ap.add_argument("--rate", action="store_true", help="loop rate only (A/B against older images)")
    a = ap.parse_args()
    if a.rate:
        return rate_only(a)
    a.out.mkdir(parents=True, exist_ok=True)
    say(f"sync_sim {a.bin.name}")
    r = Run(a)
    try:
        r.s.boot(sync_console=True)
        r.s.bus.wait(CON_LOOK_S)
        con_open = r.console() != 0                 # Until signal closes it 3 s after ACTIVE (#218): look before that
        r.s.bus.wait(max(SETTLE_S - CON_LOOK_S, 0.0))
        h, lines = r.episode("power-on")
        txt = "\n".join(lines)
        r.check(h["magic"] == b"SY" and h["kind"] == 1, "ring: power-on episode", f"magic {h['magic']!r} kind {h['kind']}")
        for want in ("power on", "->ACTIVE:", "backlight pin on", "timing ", "console opened"):
            r.check(want in txt, f"power-on log has '{want}'")
        for want in ("INITIAL:first exit check", ", longest gap between checks ", "search reached D2", "ACTIVE wait:timing confirmed by ","EDID load: took ", "HPD: D1 ", "boot passes:INITIAL longest"):
            r.check(want in txt, f"power-on gap log has '{want}'")      # #284
        r.sync_summary(lines, "power-on", 1, 0)
        r.check(con_open, "console opened by itself after power-on")
        r.shot("poweron_console")
        r.cmd(CON_CLOSE, 1.0)
        r.check(r.console() == 0, "console closed (test cmd 0x44)")
        r.s.bus.wait(RATE_S)
        idle = r.loop_rate()
        r.cmd(K_SOURCE, 1.5)
        r.shot("selector_status")
        r.s.bus.wait(RATE_S)
        sel = r.loop_rate()
        say(f"  measured, sim loop rate: idle ACTIVE {idle}/s, selector open {sel}/s")
        r.cmd(K_MENU, 1.0)
        for port, c, name, want in ((3, 0x33, "switch_d3", "->NO SIGNAL:"), (2, 0x32, "switch_d2", "->ACTIVE:")):
            r.cmd(c, 0.2)
            r.s.bus.run_until_mode(3)               # D3: its auto search lands on D2
            r.s.bus.wait(CON_LOOK_S)                # #467: look at the console from ACTIVE (it closes 3 s after), not from the switch
            con_open = r.console() != 0
            r.shot(f"{name}_console")
            r.s.bus.wait(max(SETTLE_S - CON_LOOK_S, 0.0))
            h, lines = r.episode(f"switch to D{port}")
            txt = "\n".join(lines)
            r.check(h["kind"] == 2 and h["port"] == port + 3, f"switch episode for D{port}", f"kind {h['kind']} port {h['port']}")
            r.check(want in txt and "console opened" in txt, f"D{port} log has '{want}' and the console opened")
            r.sync_summary(lines, f"switch to D{port}", 1, int(port == 3))     # D3: no source in the sim, FAILED, then the auto search lands on D2
            r.check(con_open, f"console open after the switch to D{port}")
            r.cmd(CON_CLOSE, 0.5)
        for c in range(0x50, 0x5A):                 # #266: every compiled message card logs one 'pop-up' line when it opens (or is suppressed)
            r.cmd(c, 0.3)
        r.cmd(0x44, 0.3)
        h, lines = r.episode("message cards 0x50..0x59")
        n = sum("pop-up opened" in ln or "pop-up suppressed" in ln for ln in lines)
        r.check(n >= 8, "message cards log a pop-up line each (repeats beyond two collapse to a 'repeated' line)", f"{n} lines")
        r.cmd(0x44, 0.3)
        r.cmd(POWER_KEY, 1.5)                       # off, then on: the episode must hold the INITIAL handler's lines (#144)
        r.cmd(POWER_KEY, 0.2)
        r.s.bus.run_until_mode(3)
        r.s.bus.wait(SETTLE_S)
        h, lines = r.episode("power key on")
        txt = "\n".join(lines)
        r.check(h["kind"] == 4, "power key episode", f"kind {h['kind']}")
        # #162 step 2: the panel machine's first step ('panel:in OFF for N ms->VDD') replaces the display-setting 'panel on requested'
        for want in ("system:in OFF for ", "backlight on by ", ("panel on by", "->VDD:VDD on"), "->ACTIVE:"):
            alt = want if isinstance(want, tuple) else (want,)
            r.check(any(w in txt for w in alt), f"power key log has '{' or '.join(alt)}' (episode began before the INITIAL handler)")
        confirm_expiry(r)
        d = C.decode(C.read(r.s.bus, r.caddr))
        say(f"  measured, watchdog: {C.ages(d)}")
        r.check(r.cr.resets == 0, "no chip reset (watchdog) over power-on, selector and two switches", f"resets {r.cr.resets}")
    finally:
        r.s.bus.close()
    say(f"{'PASS' if r.fails == 0 else 'FAIL'} sync_sim {a.bin.name}: {r.fails} failed")
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
