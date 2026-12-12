#!/usr/bin/env python3
"""No input hold (awto-ddc#489, registry 137 no_input_min) in fw_sim: no-signal boot, the hold, power saving, a late signal.

usage: noinput_hold_sim.py BIN MAP [--only zero,one,signal,key]
  zero:   N = 0: hold start + end lines at the settled search, power saving request at once, no no-signal card.
  one:    N = 1: console + no-signal card up, mode NO SIGNAL, power normal and no power-saving card through the minute;
          end line one minute after the start line, then the power-saving request and mode POWER SAVING.
  signal: N = 1, a source appears 10 s into the hold: ACTIVE, no end line and no power saving past the minute.
  key:    N = 1, UP 40 s into the hold restarts it: no end line at the minute, end line one minute after the key.
  N is set by stubbing set_ap_power for the row (the boot's set_apply_all), so the image keeps its registry default.
Exit 1 on any failed check. Log: ./tmp/logs/noinput_hold_sim.log
"""
import argparse
import re
import sys
from pathlib import Path

from _log import Logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as S

LOG = S.ROOT / "tmp/logs/noinput_hold_sim.log"
HDR = S.ROOT / "fw/sdk/Project/Header/RL6449_Project.h"
SET_ID_NO_INPUT_MIN = 137                       # registry id (AwtoSetIds.h AWTO_SET_NO_INPUT_MIN)
EV_SEL, EV_CARD, EV_SYSREQ = 0xE0, 0xED, 0x14   # AWTO_SYNC_EV_SEL / _CARD, AWTO_SW_EV_SYS_REQ
CT_NOSIGNAL, CT_NOCABLE, CT_PSAVE = 10, 11, 16  # console.h AWTO_CT_*
REQ_SAVING = 3                                  # _POWER_STATUS_SAVING (request arg)
MODE_NOSIGNAL, MODE_PS, MODE_ACTIVE = 5, 6, 3
A0, IDLE = 0xFF09, 0xF8                         # key ADC cell (deadport_sim.py)
KEY_UP = (A0, 0x38)
STEP_S = 0.25                                   # poll step: the checks resolve seconds of a one-minute hold
SLACK_S = 1.0                                   # end line vs start + N min: the poll runs every main-loop pass (ms), 1 s covers the step
PS_WITHIN_S = 3.0                               # end line -> mode POWER SAVING: SDK power switch (~1.3 s in the baseline sim)


def const(name: str) -> int:
    m = re.search(rf"^#define {name}\s+(0x[0-9A-Fa-f]+|\d+)", HDR.read_text(), re.MULTILINE)
    if not m:
        raise SystemExit(f"{name} not in {HDR.name}")
    return int(m.group(1), 0)


EV_HOLD, EV_END = const("AWTO_SEL_EV_NOIN_HOLD"), const("AWTO_SEL_EV_NOIN_END")
MIN_S = const("AWTO_NOIN_MS_PER_MIN") / 1000.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--only", default="zero,one,signal,key")
    a = ap.parse_args()
    lf = Logger(LOG)
    say, fails = lf.say, []

    def check(name, ok, detail=""):
        say(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")
        if not ok:
            fails.append(name)

    def run(n_min: int):
        bus = S.SimBus(a.bin, a.map, video="1080p60", port="D3", boot=False)
        bus.hdmi.present = False
        m, evs = bus.m, []
        cell = [None]

        def ap_power(m_, r):
            if (r["a1"] & 0xFF) != SET_ID_NO_INPUT_MIN:
                return None
            m_.wr(cell[0], bytes([n_min]))
            return {}

        def push(m_, r):
            evs.append((r["a1"] & 0xFF, r["a2"] & 0xFF, round(bus.now(), 3)))

        cell[0] = bus.addr("g_ucAwtoNoInMin")
        m.stub("set_ap_power", ap_power)
        m.stub("AwtoSyncPushL", push)
        bus.boot()
        gpio = bus.addr("g_stAwtoGpio") + 3
        pw = bus.addr("isr_g_stPowerInfo")
        return bus, evs, (lambda: m.rd(gpio)[0] != 0), (lambda: m.rd(pw)[0] & 0x0F)

    def at(evs, ev, arg):
        return [t for e, g, t in evs if e == ev and g == arg]

    def tap(bus, key, ms=150, gap=0.4):
        bus.m.wr(key[0], bytes([key[1]])); bus.wait(ms / 1000.0)
        bus.m.wr(key[0], bytes([IDLE])); bus.wait(gap)

    def wait_until(bus, pred, limit_s):
        t0 = bus.now()
        while bus.now() - t0 < limit_s:
            if pred():
                return bus.now()
            bus.wait(STEP_S)
        return None

    only = set(a.only.split(","))
    say(f"noinput_hold_sim {a.bin.name}: minute = {MIN_S:g} s, events E0 {EV_HOLD:02X} / {EV_END:02X}")

    if "zero" in only:
        bus, evs, con, _pwr = run(0)
        t = wait_until(bus, lambda: bus.mode_state() == MODE_PS, 10.0)
        h, e, rq = at(evs, EV_SEL, EV_HOLD), at(evs, EV_SEL, EV_END), at(evs, EV_SYSREQ, REQ_SAVING)
        check("zero: one hold start and one end line", len(h) == 1 and len(e) == 1, f"start {h} end {e}")
        check("zero: end at the start", h and e and e[0] - h[0] <= 0.1, f"start {h} end {e}")
        check("zero: power saving requested within 0.1 s of the end", e and rq and 0 <= rq[0] - e[0] <= 0.1, f"end {e} request {rq}")
        check("zero: mode POWER SAVING", t is not None, f"mode {bus.mode_state()}")
        cards = [g for ev, g, _ in evs if ev == EV_CARD]
        check("zero: no no-signal / power-saving card", not {CT_NOSIGNAL, CT_NOCABLE, CT_PSAVE} & set(cards), f"cards {cards}")
        bus.close()

    if "one" in only:
        bus, evs, con, _pwr = run(1)
        bus.wait(4.0)
        h = at(evs, EV_SEL, EV_HOLD)
        check("one: hold start line at the settled search", len(h) == 1 and bus.mode_state() == MODE_NOSIGNAL, f"start {h} mode {bus.mode_state()}")
        check("one: console open", con())
        cards = [g for ev, g, _ in evs if ev == EV_CARD]
        check("one: no-signal / no-cable card shown", bool({CT_NOSIGNAL, CT_NOCABLE} & set(cards)), f"cards {cards}")
        bus.wait(MIN_S - 4.0 - 2 * SLACK_S)
        check("one: still NO SIGNAL, console open, no end line before the minute",
              bus.mode_state() == MODE_NOSIGNAL and con() and not at(evs, EV_SEL, EV_END), f"mode {bus.mode_state()} events {evs[-5:]}")
        check("one: no power-saving card / request during the hold",
              CT_PSAVE not in [g for ev, g, _ in evs if ev == EV_CARD] and not at(evs, EV_SYSREQ, REQ_SAVING))
        t = wait_until(bus, lambda: bus.mode_state() == MODE_PS, 4 * SLACK_S + PS_WITHIN_S)
        e, rq = at(evs, EV_SEL, EV_END), at(evs, EV_SYSREQ, REQ_SAVING)
        check("one: end line one minute after the start", h and len(e) == 1 and abs(e[0] - h[0] - MIN_S) <= SLACK_S, f"start {h} end {e}")
        check("one: power saving requested at the end", e and rq and 0 <= rq[0] - e[0] <= 0.1, f"end {e} request {rq}")
        check("one: mode POWER SAVING", t is not None and e and t - e[0] <= PS_WITHIN_S, f"mode {bus.mode_state()} at {t}")
        bus.close()

    if "signal" in only:
        bus, evs, con, _pwr = run(1)
        bus.wait(10.0)
        bus.hdmi.present = True
        t = wait_until(bus, lambda: bus.mode_state() == MODE_ACTIVE, 15.0)
        check("signal: ACTIVE after the source appears in the hold", t is not None, f"mode {bus.mode_state()}")
        h = at(evs, EV_SEL, EV_HOLD)
        if h:
            bus.wait(max(0.0, h[0] + MIN_S + 2 * SLACK_S - bus.now()))
        check("signal: past the minute still ACTIVE, no end line, no power saving",
              bus.mode_state() == MODE_ACTIVE and not at(evs, EV_SEL, EV_END) and not at(evs, EV_SYSREQ, REQ_SAVING),
              f"mode {bus.mode_state()} end {at(evs, EV_SEL, EV_END)}")
        bus.close()

    if "key" in only:
        bus, evs, con, _pwr = run(1)
        h = at(evs, EV_SEL, EV_HOLD)
        bus.wait(40.0)
        t_key = bus.now()
        tap(bus, KEY_UP)
        bus.wait(max(0.0, (h[0] if h else 0) + MIN_S + 2 * SLACK_S - bus.now()))
        check("key: no end line at the first minute", not at(evs, EV_SEL, EV_END) and bus.mode_state() == MODE_NOSIGNAL,
              f"mode {bus.mode_state()} end {at(evs, EV_SEL, EV_END)}")
        wait_until(bus, lambda: bool(at(evs, EV_SEL, EV_END)), MIN_S)
        e = at(evs, EV_SEL, EV_END)
        check("key: end line one minute after the key", len(e) == 1 and abs(e[0] - t_key - MIN_S) <= SLACK_S, f"key {t_key:.2f} end {e}")
        bus.close()

    say(f"{'FAIL' if fails else 'PASS'} noinput_hold_sim {a.bin.name}: {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
