#!/usr/bin/env python3
"""console_mode (registry id 110, awto-ddc#218, #464) in fw_sim: Off / Until signal / Always / After sync, the holds, key dismissal.

usage: console_mode_sim.py BIN MAP
  Until signal: the console that opened itself is up at ACTIVE, closes AWTO_CON_HOLD_MS after it (ring event E0 0C once);
                a key (UP) closes it at once, event E0 0B, nothing else happens (no menu, no backlight bar).
  Always: still open long after the hold, no close event; test cmd 0x27 closes it, logged E0 0F (#472).   Off: never opens.
  After sync: no console open / step / open event before ACTIVE; open after it, still open past the Until hold, closes
              AWTO_CON_AFTER_HOLD_MS after ACTIVE (E0 0E once); UP closes it at once (E0 0B). No signal: opens at the settled episode, as Until signal.
Exit 1 on any failed check. Log: ./tmp/logs/console_mode_sim.log
"""
import argparse
import re
import sys
from pathlib import Path

from _log import Logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as S

LOG = S.ROOT / "tmp/logs/console_mode_sim.log"
SET_ID_CONSOLE_MODE = 110
OFF, UNTIL, ALWAYS, AFTER = 0, 1, 2, 3
EV_CONSOLE = 0xCA                         # AWTO_SYNC_EV_CONSOLE: the console opened by itself
SYNC_OPEN_REQ = 10                        # StAwtoSync.ucOpenReq offset (RL6449_Project.h)
SETTLED_S = 4.0                           # no-signal episode settled (Until signal control opens ~2.8 s), before power saving
NOSIG_S = 12.0                            # late signal: ACTIVE within this
EV_SEL, EV_CON_KEY, EV_CON_DONE, EV_CON_AFTER, EV_CON_HOST = 0xE0, 0x0B, 0x0C, 0x0E, 0x0F
DIAG, TESTCMD_OFF, CMD_CLEAR = 0xF6D0, 0x28, 0x27   # isr_g_stAwtoDiag.ucTestCmd; 0x27 = clear (dbg_link.py CMD_CLEAR)
A0, IDLE = 0xFF09, 0xF8                   # key ADC cells (deadport_sim.py)
KEY_UP = (A0, 0x38)
STEP_S = 0.1                              # poll step for the ACTIVE edge: the hold is 3 s, so 0.1 s resolves it
SRC = (S.ROOT / "fw/osd/console.h", S.ROOT / "fw/osd/console.c", S.ROOT / "fw/sdk/Project/Header/RL6449_Project.h")


def const(name: str) -> int:
    for f in SRC:
        m = re.search(rf"^#define {name}\s+(\d+)", f.read_text(), re.MULTILINE)
        if m:
            return int(m.group(1))
    raise SystemExit(f"{name} not found in {[p.name for p in SRC]}")


HOLD_S = const("AWTO_CON_HOLD_MS") / 1000.0
AFTER_S = const("AWTO_CON_AFTER_HOLD_MS") / 1000.0


def test_cmd(bus, c: int):
    bus.m.wr(DIAG + TESTCMD_OFF, bytes([c]))       # as the debug-link write (dbg_link.py); the main loop takes it next pass
    bus.wait(0.5)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    a = ap.parse_args()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    lf = Logger(LOG)
    fails = []

    say = lf.say

    def check(name, ok, detail=""):
        say(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")
        if not ok:
            fails.append(name)

    def run(mode: int, signal: bool = True):
        """one boot with the registry forced to `mode`; returns (bus, events [(arg, fw s)], open(), tap, active_at);
        console open events (EV_CONSOLE) go in evs as (EV_CONSOLE, fw s)"""
        bus = S.SimBus(a.bin, a.map, video="1080p60", port="D3", boot=False)
        bus.hdmi.present = signal
        m = bus.m
        evs, con_modes = [], []

        def set_get(m_, r):
            return {"val": mode} if (r["a1"] & 0xFF) == SET_ID_CONSOLE_MODE else None

        def push(m_, r):
            if (r["a1"] & 0xFF) == EV_SEL:
                evs.append(((r["a2"] & 0xFF), round(bus.now(), 3)))
            elif ((r["a1"] & 0xFF) == EV_CONSOLE) and ((r["a2"] & 0xFF) == 0):     # arg 0 = open started; arg 1 = stepped open done (#463)
                evs.append((EV_CONSOLE, round(bus.now(), 3)))
                con_modes.append(bus.mode_state())         # mode state at the open: 3 = ACTIVE

        m.stub("set_get", set_get)
        m.stub("AwtoSyncPushL", push)
        bus.boot()
        gpio = bus.addr("g_stAwtoGpio") + 3

        def is_open():
            return m.rd(gpio)[0] != 0

        def tap(key, ms=150, gap=0.4):
            m.wr(key[0], bytes([key[1]])); bus.wait(ms / 1000.0)
            m.wr(key[0], bytes([IDLE])); bus.wait(gap)

        step = bus.addr("g_ucAwtoConStep")

        def active_at(limit_s=40.0, seen=None):
            """fw s of the first ACTIVE; seen (list) collects the times the console was open / stepping before it"""
            t0 = bus.now()
            while bus.now() - t0 < limit_s:
                if bus.mode_state() == 3:
                    return bus.now()
                if seen is not None and (is_open() or m.rd(step)[0] != 0):
                    seen.append(round(bus.now(), 3))
                bus.wait(STEP_S)
            return None

        run.con_modes = con_modes
        return bus, evs, is_open, tap, active_at

    say(f"console_mode_sim {a.bin.name}: hold {HOLD_S:.1f} s")

    bus, evs, is_open, tap, active_at = run(UNTIL)
    t_act = active_at()
    check("until: reaches ACTIVE", t_act is not None)
    if t_act is not None:
        bus.wait(1.0)
        check("until: console open 1 s after ACTIVE", is_open())
        bus.wait(HOLD_S + 1.5)
        done = [t for ev, t in evs if ev == EV_CON_DONE]
        check("until: console closed after the hold", not is_open(), f"events {evs}")
        check("until: one close event, hold..hold+1 s after ACTIVE", len(done) == 1 and HOLD_S - 0.1 <= done[0] - t_act <= HOLD_S + 1.0,
              f"ACTIVE at {t_act:.2f} s, events {evs}")

    bus, evs, is_open, tap, active_at = run(UNTIL)
    t_act = active_at()
    if t_act is not None:
        bus.wait(0.8)
        check("key: console open before the key", is_open())
        tap(KEY_UP)
        check("key: UP closed the console at once", not is_open(), f"events {evs}")
        check("key: event 'closed by a key', not the 3 s one", [ev for ev, _ in evs if ev in (EV_CON_KEY, EV_CON_DONE)] == [EV_CON_KEY],
              f"events {evs}")
        bus.wait(HOLD_S + 1.0)
        check("key: no second close event", [ev for ev, _ in evs if ev in (EV_CON_KEY, EV_CON_DONE)] == [EV_CON_KEY])

    bus, evs, is_open, tap, active_at = run(ALWAYS)
    t_act = active_at()
    if t_act is not None:
        bus.wait(HOLD_S * 3)
        check("always: console still open 3 holds after ACTIVE", is_open(), f"events {evs}")
        check("always: no close event", not [ev for ev, _ in evs if ev in (EV_CON_KEY, EV_CON_DONE)])
        tap(KEY_UP)
        check("always: a key does not close it", is_open())
        n0 = len(evs)
        test_cmd(bus, CMD_CLEAR)
        check("host clear: test cmd 0x27 closed the console", not is_open())
        check("host clear: the close is logged once (E0 0F, #472)", [ev for ev, _ in evs[n0:]] == [EV_CON_HOST], f"events {evs[n0:]}")

    bus, evs, is_open, tap, active_at = run(OFF)
    t_act = active_at()
    if t_act is not None:
        bus.wait(1.0)
        check("off: console never opened by itself", not is_open())

    bus, evs, is_open, tap, active_at = run(AFTER)
    early = []
    t_act = active_at(seen=early)
    check("after: reaches ACTIVE", t_act is not None)
    if t_act is not None:
        check("after: no console open / step before ACTIVE", not early, f"open at {early[:5]}")
        check("after: console opened in mode ACTIVE", run.con_modes and all(md == 3 for md in run.con_modes), f"modes at open {run.con_modes}")
        bus.wait(1.0)
        check("after: console open 1 s after ACTIVE", is_open(), f"events {evs}")
        bus.wait(HOLD_S + 1.0)
        check("after: still open past the Until signal hold", is_open(), f"events {evs}")
        bus.wait(AFTER_S - HOLD_S)
        done = [t for ev, t in evs if ev == EV_CON_AFTER]
        check("after: console closed after its hold", not is_open(), f"events {evs}")
        check("after: one close event, hold..hold+1 s after ACTIVE", len(done) == 1 and AFTER_S - 0.1 <= done[0] - t_act <= AFTER_S + 1.0,
              f"ACTIVE at {t_act:.2f} s, events {evs}")
        bus.wait(2.0)
        check("after: one console open in all", len([1 for ev, _ in evs if ev == EV_CONSOLE]) == 1, f"events {evs}")

    bus, evs, is_open, tap, active_at = run(AFTER)
    t_act = active_at()
    if t_act is not None:
        bus.wait(1.0)
        check("after key: console open before the key", is_open())
        tap(KEY_UP)
        check("after key: UP closed the console at once", not is_open(), f"events {evs}")
        check("after key: event 'closed by a key'", [ev for ev, _ in evs if ev in (EV_CON_KEY, EV_CON_DONE, EV_CON_AFTER)] == [EV_CON_KEY], f"events {evs}")

    for mode, name in ((UNTIL, "until"), (AFTER, "after")):      # no signal: both show the console at the settled episode (Dan 2026-12-12)
        bus, evs, is_open, tap, active_at = run(mode, signal=False)
        seen = []
        t_act = active_at(limit_s=SETTLED_S, seen=seen)
        check(f"no signal {name}: never ACTIVE", t_act is None, f"mode {bus.mode_state()}")
        check(f"no signal {name}: console opened at the settled episode", bool(seen), f"events {evs}")
        req = bus.m.rd(bus.addr("g_stAwtoSync") + SYNC_OPEN_REQ)[0]
        check(f"no signal {name}: no open request pending (loop stays paced)", req == 0, f"ucOpenReq {req}")
        if mode == AFTER:
            bus.hdmi.present = True                     # the source comes back: the console stays, closes its hold after ACTIVE
            t_act = active_at(limit_s=NOSIG_S)
            check("late signal after: ACTIVE, console still open", t_act is not None and is_open(), f"ACTIVE {t_act}, events {evs}")
            if t_act is not None:
                bus.wait(AFTER_S + 1.0)
                shut = [t for ev, t in evs if ev == EV_CON_AFTER]
                check("late signal after: closed once, its hold after ACTIVE", not is_open() and len(shut) == 1 and AFTER_S - 0.1 <= shut[0] - t_act <= AFTER_S + 1.0,
                      f"ACTIVE {t_act:.2f}, events {evs}")

    say(f"{'FAIL' if fails else 'PASS'} console_mode_sim {a.bin.name}: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
