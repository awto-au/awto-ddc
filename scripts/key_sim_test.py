#!/usr/bin/env python3
"""Front-key path test in fw_sim (awto-ddc#129, key map #132): physical presses through the ADC result cells, injected keys through the test cmd.

usage: AWTO_SIM_CORE=fast key_sim_test.py BIN MAP [--mode 1080p60] [--shots DIR]
- Boots to ACTIVE (HDMI D2), then per screen (docs/keys.md):
  - nothing open, picture: UP / DOWN = backlight bar (value up / down, held key repeats, bar closes on the OSD timeout, value
    stored by the NVRAM gate); no info pop-up; MENU = awto menu; AUTO = auto source select (request by the AUTO key, picture back).
  - selector: SOURCE opens it and steps forward, UP forward, DOWN back (wrap, no repeat); AUTO takes, MENU cancels; the
    highlighted input is taken after AWTO_SRC_IDLE_COMMIT_MS without a key (every step restarts it); no OSD timeout (#139).
  - awto menu: AUTO = enter (menu_key 0), DOWN moves, held DOWN repeats at the rate limit, MENU = back / close.
  - console: UP+DOWN opens (no single-key leak); main page only MENU / POWER act; GPIO page DOWN scrolls + repeats.
  - injected test cmd keys (0x01..0x05 = AUTO UP DOWN MENU SOURCE) under the same rules; MENU+DOWN no combo; POWER off / on.
- Key click (#229, registry key_click): the call to AwtoPmSoundTone per press (every build); the 1200 Hz tone from the
  audio tap: ~30 ms, once per press (no repeat), none for POWER / muted / default off / while another sound plays, generator off at the end.
- Physical key = ADC_A0 (0xFF09) / ADC_A1 (0xFF0A) cell value in a fw/awto/inputs.tsv band; idle = regdb reset 0xF8; POWER = P3.0 low.
- Actions are counted with call watches (fw_sim Machine.watch): the assertions name the function that must / must not run.
- --shots DIR: PNG renders of the screens (menu, inert row, backlight bar, selector, auto select result).
Log: tmp/logs/key_sim_test.log
"""
import argparse
import sys
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audio_sim as A
import osd_render as R
import osd_test as T
from _repo import ROOT

LOG = ROOT / "tmp/logs/key_sim_test.log"
A0, A1, IDLE = 0xFF09, 0xFF0A, 0xF8
KEY_ADC = {"MENU": (A0, 0xD0), "AUTO": (A0, 0x80), "UP": (A0, 0x38), "SOURCE": (A1, 0x80), "DOWN": (A1, 0x38)}   # band centres
WATCH = ("AwtoPmSoundTone", "AwtoKeyNoOsd", "OsdDispOsdMessage", "AwtoSourceOpen", "AwtoSourceRows", "AwtoSrcSet", "AwtoSourceKey", "AwtoSourceStep",
         "menu_open", "menu_key", "AwtoKeyTestSet", "AwtoConScroll", "SysPowerSetTargetPowerStatus", "SysMachineRequest",
         "AwtoPsField", "AwtoSrcPortFields", "AwtoBlKey", "AwtoResetCard", "set_defaults", "AwtoSourceIdle", "AwtoSourceAuto", "AwtoNvWrite", "AwtoSaveCard",
         "ScalerFRCDisplayFreeze")
PWR = "SysPowerSetTargetPowerStatus"             # power requests: counted from SysMachineRequest (#162 step 3) when the image has it
SET_ID_MUTE, SET_ID_KEY_CLICK = 89, 123          # registry ids mute, key_click (AwtoSetIds.h)
CLICK_SC, CLICK_MS, CLICK_TOL_MS = 40, 30, 10    # RL6449_Project.h AWTO_KEY_CLICK_SC / _MS; main-pass resolution (~4 ms) x 2.5
CLICK_HZ = 48000 // CLICK_SC                     # audio_sim K = 48 kHz sample rate / S code
SND_CAL, SND_STOP = 0xBD, 0xBE                   # test cmd AWTO_TC_SND + 0 calibration tone (held), + 1 stop
ADC_DEADBAND = 2                                 # RL6449_Project.h AWTO_ADC_DEADBAND: the stored ADC rows may lag a live value by less than this
REPEAT_MS, RATE_MS = 500, 100                    # RL6449_Project.h AWTO_KEY_REPEAT_MS / AWTO_KEY_RATE_MS


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


class Keys:
    def __init__(self, s):
        self.s, self.m = s, s.bus.m
        self.hits = {}
        self.args = {}
        self.who = []
        self.shots = None
        for n in WATCH:
            if "_" + n in self.m.sym:                           # older images lack the #134 names: those checks then fail
                self.m.stub(n, self._watch(n))
        mt = s.mapp.read_text(errors="replace")
        self.diag = T.diag_addr(s.mapp)
        self.osd = T.osdinfo_addr(s.mapp)
        self.menu_on = self.m.addr("g_ucAwtoMenuOn")
        self.gpio = self.m.addr("g_stAwtoGpio")
        self.key = self.m.addr("g_stAwtoKey")
        self.osd_w = self.m.addr("g_ucOsdWidth")
        self.fails = 0
        self.mt = mt

    def _watch(self, n):
        def f(m, r):
            a = r["a1"] & 0xFF
            if n == "SysMachineRequest":             # #162 step 3: the one request entry; power targets are < 0x10
                self.who.append((a, r["a2"] & 0xFF))            # (request, who): AWTO_SYS_BY_* of the request line
                if a >= 0x10:
                    return
                n2 = PWR
            else:
                n2 = n
            self.hits[n2] = self.hits.get(n2, 0) + 1
            self.args.setdefault(n2, []).append(a)
            return
        return f

    def wait(self, ms):
        self.s.bus.wait(ms / 1000.0)

    def adc(self, a0=IDLE, a1=IDLE):
        self.m.wr(A0, bytes([a0]))
        self.m.wr(A1, bytes([a1]))

    def down(self, *keys):
        v = {A0: IDLE, A1: IDLE}
        for k in keys:
            a, x = KEY_ADC[k]
            v[a] = x
        self.adc(v[A0], v[A1])

    def tap(self, *keys, ms=150, gap=300):
        self.down(*keys)
        self.wait(ms)
        self.adc()
        self.wait(gap)

    def power(self, pressed):
        p3 = self.m.rd(0xB0, 1, "sfr")[0]
        self.m.wr(0xB0, bytes([(p3 & 0xFE) | (0 if pressed else 1)]), "sfr")

    def cmd(self, c):
        a = self.diag + T.TESTCMD_OFF
        bus = self.s.bus
        ok = (bus.write(0x6A, 0x01, bytes([a >> 8])) and bus.write(0x6A, 0x03, bytes([c])) and bus.write(0x6A, 0x3B, bytes([a & 0xFF])))
        self.wait(300)
        return ok

    def osd_state(self):
        ofs = self.m.rd(self.diag + 44)[0]
        b = self.m.rd(self.osd + ofs, 2)
        return b[0] << 8 | b[1]

    def menu(self):
        return self.m.rd(self.menu_on)[0]

    def console(self):
        return self.m.rd(self.gpio + 3)[0] | self.m.rd(self.key + 3)[0]

    def osd_on(self):
        return self.m.rd(self.osd_w)[0] != 0                    # the map width is 0 once the OSD is closed (the enable bit stays)

    def n(self, name):
        return self.hits.get(name, 0)

    def snap(self):
        return dict(self.hits)

    def delta(self, before, name):
        return self.hits.get(name, 0) - before.get(name, 0)

    def shot(self, name):
        if self.shots is not None:
            path = self.shots / f"{name}.png"
            R.render_snap(self.s.snap(), "grey", 2).save(path)
            say(f"  png {path}")

    def backlight(self):
        b = self.m.rd(self.m.addr("g_stOSDUserData"), 2)            # StructOSDUserDataType.usBackLight (first field, SDK raw 0..255)
        return b[0] << 8 | b[1]

    def check(self, what, ok, detail=""):
        say(f"{'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        self.fails += 0 if ok else 1


SRC_COLS = 46               # fw/osd/console.h AWTO_SRC_COLS (#139: per-port status lines)
OSD_TIMEOUT_S = 30          # an SDK OSD timeout > 10 s (RTD2014Key: <= 10 = never); registry osd_timeout default is 30
OSD_TIMEOUT_OFF = 4         # StructOSDUserDataType.ucOsdTimeout (RTD2014NVRamOsd.h: usBackLight, ucOsdHPos, ucOsdVPos first)
SDK_PSAVE_S = 3 + 2         # SDK no-signal way in: power-saving card after 3 s, power saving 2 s later (RTD2014Osd.c)
OSDEV_NOSUPPORT = 3         # RTD2014Include.h _OSDEVENT_SHOW_NOSUPPORT_MSG (test cmd 0x13 is the video-flash write, not this event)


def stay_open(k):
    """#139: an open selector without a step closes only on a choice or a cancel (no OSD timeout, no stale bar timeout, no 3 s sleep)."""
    to = k.m.addr("g_stOSDUserData") + OSD_TIMEOUT_OFF
    old = k.m.rd(to)[0]
    k.m.wr(to, bytes([OSD_TIMEOUT_S]))                          # SDK OSD timeout armed (sim NVRAM default is <= 10 s = never)
    k.tap("SOURCE")
    sel = k.osd_state()
    k.wait((OSD_TIMEOUT_S + 5) * 1000)
    k.check(f"selector: still open {OSD_TIMEOUT_S + 5} s after the last key (no OSD timeout)", sel != 0 and k.osd_state() == sel,
            f"osd state {k.osd_state()} (open {sel})")
    k.tap("MENU")
    k.tap("DOWN")                                               # backlight bar: arms the OSD timeout close
    k.tap("SOURCE")                                             # closes the bar, opens the selector
    k.wait((OSD_TIMEOUT_S + 2) * 1000)
    k.check("selector: the bar's pending close does not close a selector opened after it", k.osd_state() == sel,
            f"osd state {k.osd_state()}")
    k.tap("MENU")
    b = k.snap()
    k.cmd(0x17)                                                 # OSD event 7, the no-signal way in
    k.wait((SDK_PSAVE_S + 2) * 1000)
    k.check(f"selector (no-signal way in, picture on): open after {SDK_PSAVE_S + 2} s, no power saving",
            k.osd_state() == sel and k.delta(b, "SysPowerSetTargetPowerStatus") == 0,
            f"osd state {k.osd_state()}, power requests {k.delta(b, 'SysPowerSetTargetPowerStatus')}")
    b = k.snap()                                                # #141 q3: no support must not replace the open selector
    k.m.wr(k.osd + k.m.rd(k.diag + 45)[0], bytes([OSDEV_NOSUPPORT]))   # diag ucOsdOfsEvent: the SDK's no-support event
    k.wait((SDK_PSAVE_S + 2) * 1000)
    k.check(f"selector: the no-support card does not replace it (open after {SDK_PSAVE_S + 2} s, no card, no power saving)",
            k.osd_state() == sel and k.osd_on() and k.delta(b, "OsdDispOsdMessage") == 1 and k.delta(b, "SysPowerSetTargetPowerStatus") == 0,
            f"osd state {k.osd_state()}, cards {k.delta(b, 'OsdDispOsdMessage')}, power requests {k.delta(b, 'SysPowerSetTargetPowerStatus')}")
    k.tap("MENU")
    k.check("selector: MENU closes it", k.osd_state() == 0)
    k.m.wr(to, bytes([old]))


D3_CABLE = 0xFE2C            # D3 cable-detect pin (fw_sim CABLE, board header bD3_CONNECT), low = cable


def status_rows(k):
    """#139: the selector's port fields are polled; only a changed value is redrawn (field update)."""
    k.tap("SOURCE")
    k.wait(1500)
    b = k.snap()
    k.wait(1500)                                                # >= 5 polls (AWTO_SRC_POLL_MS 250) with nothing changing
    k.check("selector status: polled, nothing redrawn while nothing changes",
            k.delta(b, "AwtoSrcPortFields") >= 4 and k.delta(b, "AwtoPsField") == 0,
            f"port polls {k.delta(b, 'AwtoSrcPortFields')}, signal fields drawn {k.delta(b, 'AwtoPsField')}")
    old = k.m.rd(D3_CABLE)[0]
    b = k.snap()
    k.m.wr(D3_CABLE, bytes([old ^ 1]))                          # D3 cable pin flips: its cable field (and later cbl) change
    k.wait(800)
    k.check("selector status: a D3 cable-pin change redraws its fields only", 1 <= k.delta(b, "AwtoPsField") <= 4,
            f"signal fields drawn {k.delta(b, 'AwtoPsField')}")
    k.m.wr(D3_CABLE, bytes([old]))
    k.wait(800)
    k.tap("MENU")


BL_MAX = 255                # usBackLight top: _BACKLIGHT_MAX (RTD2014Include.h, 8-bit PWM build)
SRC_IDLE_MS = 2000          # RL6449_Project.h AWTO_SRC_IDLE_COMMIT_MS (#132)
OSD_TIMEOUT_BAR_S = 11      # a timeout above the SDK's old "<= 10 = never" rule
OSD_TIMEOUT_SHORT_S = 6     # <= 10 s: closes too (#132 item 6, Dan 2026-11-18)
SYS_BY_KEY_AUTO, SYS_BY_SELECTOR, SYS_BY_SELECTOR_IDLE = 0x1C, 0x06, 0x1E    # RL6449_Project.h AWTO_SYS_BY_*
REQ_SEARCH = 0x10 | 0x01    # AWTO_SYS_REQ_MODE | _MODE_ACTION_RESET_TO_SEARCH


def backlight_bar(k, sel):
    """#132: UP / DOWN with a picture and nothing open = backlight bar; repeat; OSD timeout close; NVRAM gate write."""
    bar = sel + 1                                               # _MENU_HOTKEY_BACKLIGHT follows _MENU_HOTKEY_SOURCE
    to = k.m.addr("g_stOSDUserData") + OSD_TIMEOUT_OFF
    old = k.m.rd(to)[0]
    k.m.wr(to, bytes([OSD_TIMEOUT_BAR_S]))
    v0 = k.backlight()
    b = k.snap()
    k.tap("UP")
    v1 = k.backlight()
    up = (v1 > v0) if v0 < BL_MAX else (v1 == BL_MAX)          # brightness default 100 = the top (#355): UP holds it there, no wrap
    k.check("no OSD: UP -> backlight bar open, value up (held at the top when already there)", k.osd_state() == bar and k.osd_on()
            and k.delta(b, "AwtoBlKey") == 1 and up and k.delta(b, "OsdDispOsdMessage") == 0, f"osd state {k.osd_state()} (bar {bar}), backlight {v0} -> {v1}")
    k.shot("backlight_bar")
    b = k.snap()
    k.tap("DOWN")
    k.tap("DOWN")
    v2 = k.backlight()
    k.check("bar: DOWN x2 -> value down, no info pop-up", k.delta(b, "AwtoBlKey") == 2 and v2 < v1 and k.delta(b, "OsdDispOsdMessage") == 0,
            f"backlight {v1} -> {v2}")
    b = k.snap()
    hold = 1500
    k.down("UP")
    k.wait(hold)
    k.adc()
    k.wait(300)
    want = 1 + (hold - REPEAT_MS) // RATE_MS
    got = k.delta(b, "AwtoBlKey")
    k.check(f"bar: UP held {hold} ms -> about {want} steps (repeat)", want - 3 <= got <= want + 2, f"{got}, backlight {k.backlight()}")
    k.shot("backlight_bar_held")
    b = k.snap()
    k.wait((OSD_TIMEOUT_BAR_S + 1) * 1000)
    k.check(f"bar: closed by the OSD timeout ({OSD_TIMEOUT_BAR_S} s)", k.osd_state() == 0 and not k.osd_on(), f"osd state {k.osd_state()}")
    k.wait(4000)                                                # gate: ACTIVE 3 s stable, written within AWTO_NV_SAVE_MS of the last change
    k.check("bar: value written by the NVRAM gate", k.delta(b, "AwtoNvWrite") + k.n("AwtoNvWrite") >= 1,
            f"gate writes {k.n('AwtoNvWrite')}, saving cards {k.n('AwtoSaveCard')}")
    b = k.snap()
    k.tap("UP")
    k.tap("SOURCE")                                             # another key closes the bar, then acts as with nothing open
    k.check("bar: SOURCE closes it and opens the selector", k.osd_state() == sel and k.delta(b, "AwtoSourceOpen") == 1, f"osd {k.osd_state()}")
    k.tap("MENU")
    k.m.wr(to, bytes([old]))


def timer_restart(k, sel):
    """#132 item 6: a key restarts the OSD timer (does not cancel it); the bar closes TIMEOUT after the LAST key, timeout <= 10 s too."""
    bar = sel + 1
    to = k.m.addr("g_stOSDUserData") + OSD_TIMEOUT_OFF
    old = k.m.rd(to)[0]
    s = OSD_TIMEOUT_SHORT_S
    k.m.wr(to, bytes([s]))
    k.tap("UP")
    k.wait((s - 2) * 1000)
    k.check(f"timeout {s} s: bar open {s - 2} s after the first key", k.osd_state() == bar, f"osd {k.osd_state()}")
    k.tap("UP")
    k.wait((s - 2) * 1000)                                      # {2 * (s - 2)} s after the first key, {s - 2} after the last
    k.check(f"timeout {s} s: second key restarted the timer (still open {2 * (s - 2)} s after the first key)", k.osd_state() == bar,
            f"osd {k.osd_state()}")
    k.wait(3000)
    k.check(f"timeout {s} s: closed {s} s after the last key", k.osd_state() == 0 and not k.osd_on(), f"osd {k.osd_state()}")
    k.m.wr(to, bytes([old]))
    k.wait(4000)                                                # let the NVRAM gate write the changed backlight


RESET_WARN_S, RESET_S = 8, 10                                   # RL6449_Project.h AWTO_KEY_RESET_WARN_MS / AWTO_KEY_RESET_MS (#132 item 7)
SYNC_EV_KEYBOOT = 0x9B                                          # RL6449_Project.h AWTO_SYNC_EV_KEYBOOT (#421)


def hold_reset(k):
    """#132 item 7: any key held 10 s = all settings to defaults; the card (2 s countdown) shows from 8 s; an earlier release cancels."""
    to = k.m.addr("g_stOSDUserData") + OSD_TIMEOUT_OFF
    old = k.m.rd(to)[0]
    k.m.wr(to, bytes([77]))                                     # a changed stored value: the reset must bring it back
    b = k.snap()
    k.down("MENU")
    k.wait((RESET_WARN_S - 1) * 1000)
    k.check(f"hold: no card and no reset {RESET_WARN_S - 1} s into the hold", k.delta(b, "AwtoResetCard") == 0 and k.delta(b, "set_defaults") == 0)
    k.wait(1500)
    k.check(f"hold: card up at {RESET_WARN_S + 0.5} s (2 s left), no reset yet", k.delta(b, "AwtoResetCard") == 1 and k.osd_on()
            and k.delta(b, "set_defaults") == 0 and k.m.rd(to)[0] == 77, f"cards {k.delta(b, 'AwtoResetCard')} osd {k.osd_on()}")
    k.shot("reset_card")
    k.adc()
    k.wait(600)
    k.check(f"hold: released at {RESET_WARN_S + 0.5} s cancels (card gone, nothing reset)", k.delta(b, "set_defaults") == 0 and not k.osd_on()
            and k.m.rd(to)[0] == 77, f"osd {k.osd_on()}")
    k.tap("MENU")                                               # menu opened by the next press: close it again
    for _ in range(4):
        if k.menu() == 0:
            break
        k.tap("MENU")
    b = k.snap()
    k.down("MENU")
    k.wait(int((RESET_S - 0.5) * 1000))
    k.check(f"hold: second card (1 s left) at {RESET_S - 0.5} s", k.delta(b, "AwtoResetCard") == 2 and k.delta(b, "set_defaults") == 0,
            f"cards {k.delta(b, 'AwtoResetCard')}")
    k.wait(1000)
    v = k.m.rd(to)[0]
    k.check(f"hold: reset at {RESET_S} s (once, settings back to default)", k.delta(b, "set_defaults") == 1 and v != 77, f"stored {v}")
    k.wait(3000)
    k.check("hold: still held after the reset: no second reset, no repeats", k.delta(b, "set_defaults") == 1 and k.delta(b, "AwtoResetCard") == 2)
    k.adc()
    k.wait(500)
    k.check("hold: release after the reset: nothing more", k.delta(b, "set_defaults") == 1)
    k.wait(4000)                                                # the gate stores the defaults
    for _ in range(4):
        if k.menu() == 0 and k.osd_state() == 0:
            break
        k.tap("MENU")
    k.m.wr(to, bytes([old]))


def selector(k):
    b = k.snap()                                                # SOURCE = selector; SOURCE / UP / DOWN step, no repeat
    k.tap("SOURCE")
    sel = k.osd_state()
    w = k.m.rd(k.osd_w)[0]
    k.check(f"SOURCE -> selector on the text layer ({SRC_COLS}-cell rows drawn)", k.delta(b, "AwtoSourceOpen") == 1 and sel != 0 and w == SRC_COLS
            and k.delta(b, "AwtoSourceRows") == 1, f"osd state {sel}, map width {w}, rows drawn {k.delta(b, 'AwtoSourceRows')}")
    k.shot("selector_open")
    n_items = 4                                                 # Auto + D2 HDMI 1, D3 HDMI 2, D1 DP (#137 q1)
    b = k.snap()
    rows = []
    for _ in range(n_items):
        k.tap("SOURCE", ms=100, gap=150)                        # steps 250 ms apart: inside the idle commit
        rows.append(k.args.get("AwtoSrcSet", [None])[-1])
    k.check(f"selector: {n_items} SOURCE steps visit every item once and wrap, rows redrawn each step",
            sorted(rows) == list(range(n_items)) and rows[0] == (rows[-1] + 1) % n_items and k.delta(b, "AwtoSourceRows") == n_items
            and k.osd_state() == sel, f"rows {rows}, redraws {k.delta(b, 'AwtoSourceRows')}")
    b = k.snap()
    k.tap("UP", ms=100, gap=150)
    k.tap("DOWN", ms=100, gap=150)
    back = k.args.get("AwtoSrcSet", [None])[-1]
    k.check("selector: UP steps forward, DOWN back", k.delta(b, "AwtoSourceStep") == 2 and back == rows[-1], f"row {back} after {rows[-1]}")
    b = k.snap()
    k.down("DOWN")
    k.wait(1200)
    k.adc()
    k.wait(150)
    k.check("selector: held DOWN steps once (no repeat)", k.delta(b, "AwtoSourceStep") == 1, f"steps {k.delta(b, 'AwtoSourceStep')}")
    k.tap("MENU")
    k.check("selector: MENU cancels (closed, no request)", k.osd_state() == 0 and not any(w in (SYS_BY_SELECTOR, SYS_BY_SELECTOR_IDLE) for _, w in k.who))
    b = k.snap()                                                # idle commit: steps back to the current input -> closes, no switch
    k.tap("SOURCE")
    k.tap("SOURCE", ms=100, gap=150)
    k.tap("DOWN", ms=100, gap=SRC_IDLE_MS - 600)
    k.check(f"selector: still open {SRC_IDLE_MS - 600 + 100} ms after the last step", k.osd_state() == sel and k.delta(b, "AwtoSourceIdle") == 0)
    k.tap("UP", ms=100, gap=SRC_IDLE_MS - 600)
    k.check("selector: a step restarts the idle wait", k.osd_state() == sel and k.delta(b, "AwtoSourceIdle") == 0)
    k.tap("DOWN", ms=100, gap=SRC_IDLE_MS + 400)
    k.check(f"selector: idle commit after {SRC_IDLE_MS} ms (current input highlighted: closes, no switch)",
            k.delta(b, "AwtoSourceIdle") == 1 and k.osd_state() == 0 and k.delta(b, PWR) == 0
            and not any(r == REQ_SEARCH for r, _ in k.who[len(k.who) - 3:]), f"idle {k.delta(b, 'AwtoSourceIdle')}, osd {k.osd_state()}")
    b = k.snap()                                                # opening alone arms no idle commit (#139 stays)
    k.tap("SOURCE")
    k.wait(SRC_IDLE_MS + 1000)
    k.check("selector: open without a step stays (no idle commit)", k.osd_state() == sel and k.delta(b, "AwtoSourceIdle") == 0)
    b = k.snap()
    k.down("AUTO")
    k.wait(40)                                                  # debounce 20 ms < 40 ms < the 80 ms UP / DOWN combo window
    k.check("selector: AUTO acts at once (no combo wait): takes the current input = closes", k.delta(b, "AwtoSourceKey") == 1
            and k.osd_state() == 0, f"osd state {k.osd_state()}")
    k.adc()
    k.wait(300)
    return sel


PORT = {"D1": 0x04, "D2": 0x05, "D3": 0x06}                # Global.h _D1.._D3_INPUT_PORT
ROW = {"Auto": 0, "D2": 1, "D3": 2, "D1": 3}                  # selector rows: Auto, HDMI 1, HDMI 2, DP (#137 q1, con_text.c tAwtoSrcType)
CABLED = {0xFE33: 1, 0xFE34: 1, 0xFE35: 0, 0xFE2C: 0}        # D1 DP pins 15 / 16 high + 17 low, D3 P9.4 low = cable (deadport_sim)
MODE_ACTIVE, MODE_NOSIGNAL = 3, 5
SWITCH_S = 6.0              # take -> settled: DP search 3 s (no DP source in the sim) + display setting ~1 s; x1.25 + key time


def port_now(k):
    m = k.m
    pri = m.rd(m.addr("g_pucSourceSearchPriority"), 10)
    return pri[m.rd(m.addr("g_ucSearchIndex"))[0] % 10]


def live_ports(k, ports):
    """Sim board: HDMI video on every port in `ports` (fw_sim models one source; D3 added here), every cable in."""
    m, hdmi = k.m, k.s.bus.hdmi
    live = {PORT[p] for p in ports}

    def scan(m_, r):
        if (r["a1"] & 255) not in live:
            return {"val": 5}                                   # _SOURCE_NONE
        m_.wr(m_.addr("isr_g_usInputPixelClk"), hdmi.PCLK.to_bytes(2, "big"))
        return {"val": 3}                                       # _SOURCE_HDMI
    for name, fn in (("ScalerTMDSNormalPreDetect", lambda m_, r: {"carry": (r["a1"] & 255) in live}), ("ScalerTMDSScanInputPort", scan)):
        pc = m.sym["_" + name] & 0xFFFF
        m.stubs[pc] = [e for e in m.stubs.get(pc, []) if e[1] != name]
        m.stub(name, fn)
    for a, v in CABLED.items():
        m.wr(a, bytes([v]))


def clicks(k, t0):
    """(audible lengths ms of the 1200 Hz tone segments since t0, generator silent at the end) from the audio tap"""
    out, start = [], None
    for t, hz in A.segments(k.audio.events, k.s.bus.now() + 1):
        if t < t0:
            continue
        if abs(hz - CLICK_HZ) < 1:
            start = t
        elif start is not None:
            out.append((t - start) * 1000)
            start = None
    return out, start is None


def key_click(k):
    """#229: key click only when enabled and not muted, once per press, not POWER, not while another sound plays, never stuck."""
    st = k.st = {SET_ID_KEY_CLICK: 1, SET_ID_MUTE: 0}
    audio = "_PsStart" in k.m.sym                              # static names are in the map; true in every build since #229
    k.m.stub("set_get", lambda m_, q: {"val": st[q["a1"] & 0xFF]} if (q["a1"] & 0xFF) in st else None)
    seq = ("DOWN", "UP", "MENU", "MENU", "SOURCE", "AUTO")        # bar, bar, closes it + menu, menu back, selector, take
    st[SET_ID_KEY_CLICK] = 0
    b, t0 = k.snap(), k.s.bus.now()
    for key in ("DOWN", "MENU", "MENU", "SOURCE", "MENU"):
        k.tap(key)
    k.check("key click off (default): no tone request, no tone", k.delta(b, "AwtoPmSoundTone") == 0 and not clicks(k, t0)[0],
            f"requests {k.delta(b, 'AwtoPmSoundTone')}")
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")
    st[SET_ID_KEY_CLICK] = 1
    b = k.snap()
    for key in seq:
        k.tap(key)
    k.check(f"key click on: one tone request per front-key press ({'/'.join(seq)})", k.delta(b, "AwtoPmSoundTone") == len(seq),
            f"{k.delta(b, 'AwtoPmSoundTone')} of {len(seq)}")
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")
    b, t0 = k.snap(), k.s.bus.now()
    k.down("UP")
    k.wait(REPEAT_MS + 4 * RATE_MS + 300)
    k.adc()
    k.wait(300)
    k.check("key click: a held key clicks once (no repeat click)", k.delta(b, "AwtoPmSoundTone") == 1, f"{k.delta(b, 'AwtoPmSoundTone')}")
    k.tap("DOWN")
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")
    b, t0 = k.snap(), k.s.bus.now()
    k.cmd(0x04)
    k.cmd(0x04)                                                # injected keys take the same route: a press = a click
    k.check("key click: injected keys click too", k.delta(b, "AwtoPmSoundTone") == 2, f"{k.delta(b, 'AwtoPmSoundTone')}")
    st[SET_ID_MUTE] = 1
    b, t0 = k.snap(), k.s.bus.now()
    for key in ("SOURCE", "MENU"):
        k.tap(key)
    k.check("key click on, muted: nothing (no request, no tone)", k.delta(b, "AwtoPmSoundTone") == 0 and not clicks(k, t0)[0],
            f"requests {k.delta(b, 'AwtoPmSoundTone')}")
    st[SET_ID_MUTE] = 0
    b, t0 = k.snap(), k.s.bus.now()
    k.tap("UP", "DOWN", ms=300)                                # combo: console opens, no click
    k.tap("UP", "DOWN", ms=300)
    k.check("key click: the UP+DOWN combo does not click", k.delta(b, "AwtoPmSoundTone") == 0, f"{k.delta(b, 'AwtoPmSoundTone')}")
    lines = ring(k)
    if not audio:
        st[SET_ID_KEY_CLICK] = 0
        k.check("key click, no audio image: 'unavailable' logged, no tone", any("key click unavailable" in x for x in lines) and not clicks(k, 0)[0],
                "ring line missing")
        return
    b, t0 = k.snap(), k.s.bus.now()
    for key in seq:
        k.tap(key)
    ln, silent = clicks(k, t0)
    k.check(f"key click audio: {len(seq)} presses -> {len(seq)} tones of {CLICK_HZ} Hz", len(ln) == len(seq), f"{len(ln)} tones")
    k.check(f"key click audio: each tone {CLICK_MS} ms +- {CLICK_TOL_MS}", bool(ln) and all(abs(x - CLICK_MS) <= CLICK_TOL_MS for x in ln),
            " ".join(f"{x:.1f}" for x in ln))
    k.check("key click audio: generator off after the last click (no stuck tone)", silent)
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")
    k.cmd(SND_CAL)
    b, t0 = k.snap(), k.s.bus.now()
    k.tap("SOURCE")
    k.tap("MENU")
    n_busy = len([x for x in ring(k) if "key click skipped" in x])
    k.cmd(SND_STOP)
    k.wait(200)
    ln, silent = clicks(k, t0)
    st[SET_ID_KEY_CLICK] = 0
    k.check("key click audio: no click while another sound plays (skipped lines logged), generator off after its stop",
            not ln and silent and n_busy >= 2, f"tones {len(ln)}, skipped lines {n_busy}")
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")


def ring(k):
    """every line still in the sync ring, decoded (sync.tsv beside the map)"""
    import sync_log as SL
    rows = SL.load_rows(SL.tsv_for(k.s.mapp))
    _, lines = SL.decode(SL.read_ring(lambda a, n: k.m.rd(a, n), k.m.addr("g_stAwtoSync")), rows, whole=True)
    return lines


def fresh(old, new):
    """lines of `new` after the last 3 lines of `old`: compared by text, the ring's times are relative to the current episode.
    The ring is a window sliding over `old`: of the places where old's last 3 lines occur, the one that lines the most of old up
    with new wins (the new episode ends in the same pop-up / console opened lines as old)"""
    txt = lambda ls: [ln.split(":", 1)[-1] for ln in ls]
    o, n = txt(old), txt(new)
    best = None
    for i in range(len(n) - 3, -1, -1):
        if o and n[i:i + 3] == o[-3:]:
            same = sum(1 for a, b in zip(o[max(0, len(o) - i - 3):], n) if a == b)
            if best is None or same > best[0]:
                best = (same, i)
    return new[best[1] + 3:] if best else new


def take(k, frm, to, how):
    """Selector switch frm -> to: SOURCE opens it on frm, SOURCE steps to `to`, the idle commit or AUTO takes it.
    D1 is DP: no DP source in the sim, so a switch to D1 ends in no signal ON D1 (the switch itself is what is checked)."""
    b = k.snap()
    n0 = len(k.who)
    con = k.console()
    k.tap("SOURCE")
    opened = k.osd_state()
    if con:                                                     # unit 2 sel3: the console opened by itself at no signal swallowed SOURCE
        k.check(f"selector {frm} -> {to}: SOURCE with the console (opened by itself) up closes it and opens the selector",
                k.console() == 0 and opened != 0, f"console {k.console()}, osd {opened}")
    rows = []
    while len(rows) < len(ROW) and (not rows or rows[-1] != ROW[to]):    # step until the highlight is on `to` (Auto when auto-scanning)
        k.tap("SOURCE", ms=100, gap=150)
        rows.append(k.args.get("AwtoSrcSet", [None])[-1])
    if how == "idle":
        k.wait(SRC_IDLE_MS + 500)
    else:
        k.tap("AUTO")
    who = SYS_BY_SELECTOR_IDLE if how == "idle" else SYS_BY_SELECTOR
    req = k.who[n0:]
    k.check(f"selector {frm} -> {to} by {how}: one search request by the selector", opened != 0 and req.count((REQ_SEARCH, who)) == 1,
            f"opened {opened}, rows stepped {rows}, requests {req}")
    want = (MODE_ACTIVE,) if to != "D1" else (MODE_NOSIGNAL,)
    t0 = k.s.ms()
    while k.s.ms() - t0 < SWITCH_S * 1000 and not (port_now(k) == PORT[to] and k.s.bus.mode_state() in want):
        k.wait(200)
    k.wait(1000)                                                # a reopen would show within this
    new = ring(k)
    new = fresh(k.ring0, new)
    k.ring0 = ring(k)
    say("  ring:\n" + "\n".join("    " + ln for ln in new))
    by = "no key for" if how == "idle" else "by input selector (accepted)"
    k.check(f"selector {frm} -> {to} by {how}: ring lines (opened on {frm} / auto, switch to {to}, request by the selector)",
            any(ln.endswith((f"input selector opened (SOURCE key) on {frm}", "input selector opened (SOURCE key) on auto")) for ln in new) and any(ln.endswith(f"switch to {to}") for ln in new)
            and any("reset to search by input selector" in ln and by in ln for ln in new))
    k.check(f"selector {frm} -> {to} by {how}: one search (no kept reset searching again after display setting)",
            not any(("in DISPLAY SETTING for " in ln and "->SEARCH:" in ln) for ln in new))
    return new
    k.check(f"selector {frm} -> {to} by {how}: on {to} (mode {want[0]}), selector closed and not reopened",
            port_now(k) == PORT[to] and k.s.bus.mode_state() in want and k.osd_state() != opened and k.delta(b, "AwtoSourceOpen") == 1,
            f"port 0x{port_now(k):02X}, mode {k.s.bus.mode_state()} {k.s.ms() - t0:.0f} ms after the take, osd {k.osd_state()}, "
            f"opens {k.delta(b, 'AwtoSourceOpen')}")


def boot_latch(k):
    """#421: MENU down from power-on (k.down before s.boot) is latched: past RESET_S no reset card, no reset, no menu; release = keys work."""
    while k.s.bus.now() < RESET_S + 1:
        k.wait(500)
    k.check("boot key: one sync line 'key down at boot' (AWTO_SYNC_EV_KEYBOOT)", k.args.get("AwtoSyncPushW", []).count(SYNC_EV_KEYBOOT) == 1,
            str(k.args.get("AwtoSyncPushW", []).count(SYNC_EV_KEYBOOT)))
    k.check(f"boot key: MENU down from power-on, {k.s.bus.now():.1f} s: no reset card, no reset, no menu",
            k.n("AwtoResetCard") == 0 and k.n("set_defaults") == 0 and k.n("menu_open") == 0 and k.menu() == 0,
            f"cards {k.n('AwtoResetCard')} resets {k.n('set_defaults')} menu_open {k.n('menu_open')}")
    k.adc()
    k.wait(300)
    b = k.snap()
    k.tap("MENU")
    k.check("boot key: released, the next MENU press opens the menu", k.delta(b, "menu_open") == 1, f"menu_open {k.delta(b, 'menu_open')}")
    for _ in range(4):
        if k.menu() == 0:
            break
        k.tap("MENU")


def switches(k):
    """Dan 2026-11-12 "cannot switch to input with cable": the selector takes ANOTHER input, by the idle commit and by AUTO."""
    live_ports(k, ("D2", "D3"))
    k.m.wr(k.m.addr("g_ucAwtoSyncCon"), b"\x01")             # the firmware default: the console opens itself at a settled episode
    k.ring0 = ring(k)
    k.wait(500)
    st = k.m.rd(k.m.addr("g_stPortCableStatus"))[0]
    k.check("switch board: D1 / D2 / D3 cabled", st & 0x70 == 0x70, f"cable status 0x{st:02X} (bit4 D1, bit5 D2, bit6 D3)")
    for how in ("idle", "auto"):
        for frm, to in (("D2", "D3"), ("D3", "D2"), ("D2", "D1"), ("D1", "D2")):
            take(k, frm, to, how)
    quick(k)


def quick(k):
    """Unit 2 (wb-p14ui-sel2): the selector opened while a switch is still settling must keep its choice: D2 -> D1 (no signal),
    D1 -> D2, and right after that take (display setting) SOURCE + steps to D3: ends on D3, opened once, one search per take."""
    take(k, "D2", "D1", "idle")
    b = k.snap()
    k.tap("SOURCE")
    for _ in range(4):
        if k.args.get("AwtoSrcSet", [None])[-1] == ROW["D2"]:
            break
        k.tap("SOURCE", ms=100, gap=150)
    k.wait(SRC_IDLE_MS + 50)                                    # the idle commit to D2 has just run: its search is on
    k.tap("SOURCE")
    for _ in range(4):
        if k.args.get("AwtoSrcSet", [None])[-1] == ROW["D3"]:
            break
        k.tap("SOURCE", ms=100, gap=150)
    t0 = k.s.ms()
    while k.s.ms() - t0 < (SRC_IDLE_MS + SWITCH_S * 1000) and not (port_now(k) == PORT["D3"] and k.s.bus.mode_state() == MODE_ACTIVE):
        k.wait(200)
    new = ring(k)
    new = fresh(k.ring0, new)
    k.ring0 = ring(k)
    say("  ring:\n" + "\n".join("    " + ln for ln in new))
    k.check("selector opened during a switch: its choice (D3) is taken, opened twice (no reopen), no second search",
            port_now(k) == PORT["D3"] and k.s.bus.mode_state() == MODE_ACTIVE and k.delta(b, "AwtoSourceOpen") == 2
            and not any(("in DISPLAY SETTING for " in ln and "->SEARCH:" in ln) for ln in new) and any(ln.endswith("switch to D3") for ln in new),
            f"port 0x{port_now(k):02X} mode {k.s.bus.mode_state()} opens {k.delta(b, 'AwtoSourceOpen')}")
    k.wait(1000)                                                # main loop blocked ~150 ms after ACTIVE: a press then is not sampled
    take(k, "D3", "D2", "idle")


def auto_select(k, how):
    """#132: AUTO with nothing open = auto source select through SysMachineRequest (who = AUTO key); the search finds D2 again."""
    b = k.snap()
    n0 = len(k.who)
    if how == "front":
        k.tap("AUTO")
    else:
        k.cmd(0x01)
    req = k.who[n0:]
    k.check(f"{how} AUTO, nothing open -> auto source select (request by the AUTO key)", k.delta(b, "AwtoSourceAuto") == 1
            and (REQ_SEARCH, SYS_BY_KEY_AUTO) in req and k.menu() == 0 and k.delta(b, "menu_open") == 0, f"requests {req}")
    t0 = k.s.ms()
    while k.s.bus.mode_state() != 3 and k.s.ms() - t0 < 8000:
        k.wait(200)
    k.check(f"{how} AUTO: picture back after the auto search", k.s.bus.mode_state() == 3, f"mode {k.s.bus.mode_state()} after {k.s.ms() - t0:.0f} ms")
    k.wait(1500)


def band_edges(k):
    """#214 edge values: every 5-bit code per ladder + each band's lo - 1 / lo / hi - 1 / hi through the ADC result cells, with the
    GPIO page open (key actions are off there). The decoded rows of the input monitor (StAwtoGpio.ucIn 39..43) and the debounced mask
    (g_stAwtoKey.ucMask) must equal what the table (fw/awto/inputs.tsv = Dahua key_scan_adc bands) says; the stored ADC rows follow within the deadband."""
    import key_bands as KB
    tab = KB.ours()
    k.cmd(0x43)
    k.wait(500)
    rows = {"SOURCE": 39, "MENU": 40, "DOWN": 41, "UP": 42, "AUTO": 43}
    bad, n = [], 0
    for lad, v in KB.edge_values(tab):
        a0, a1 = (v, IDLE) if lad == "A0" else (IDLE, v)
        k.adc(a0, a1)
        k.wait(45)                                              # >= 2 samples AWTO_KEY_SAMPLE_MS apart and one input pass
        got = {nm for nm, i in rows.items() if k.m.rd(k.gpio + 16 + i)[0] != 0}
        mask = k.m.rd(k.key + 9)[0]                             # StAwtoKey.ucMask
        want = KB.keys_for(tab, a0, a1)
        wmask = sum(KB.KM[x] for x in want)
        la = k.m.rd(k.gpio + 16 + 8, 2)                         # stored ADC0 / ADC1 rows
        n += 1
        if got != want or mask != wmask or abs(la[0] - a0) >= ADC_DEADBAND or abs(la[1] - a1) >= ADC_DEADBAND:
            bad.append(f"{lad} 0x{v:02X}: rows {sorted(got)} mask 0x{mask:02X} adc {la[0]:02X}/{la[1]:02X}, want {sorted(want)} 0x{wmask:02X}")
    k.adc()
    k.wait(300)
    k.cmd(0x44)
    k.wait(300)
    k.check(f"key bands: {n} edge / code values decode as the table (A0 + A1)", not bad, "; ".join(bad[:6]))


TC_FREEZE_ON, TC_FREEZE_OFF = 0xFE, 0xFF          # RL6449_Project.h AWTO_TC_FREEZE_ON / _OFF (_AWTO_FREEZE images only)


def freeze(k):
    """#255 freeze build: while frozen every key but MENU / POWER is dropped, MENU releases it; keys work again after."""
    if "_ScalerFRCDisplayFreeze" not in k.m.sym:
        say("SKIP freeze keys: image without _AWTO_FREEZE")
        return
    b = k.snap()
    k.cmd(TC_FREEZE_ON)
    k.check("freeze: test cmd 0xFE -> ScalerFRCDisplayFreeze(on)", k.delta(b, "ScalerFRCDisplayFreeze") == 1,
            str(k.n("ScalerFRCDisplayFreeze")))
    for key in ("AUTO", "UP", "DOWN", "SOURCE"):
        b = k.snap()
        k.tap(key)
        k.check(f"frozen: {key} dropped (no menu, no selector, no backlight bar, no freeze change)",
                k.delta(b, "menu_open") == 0 and k.delta(b, "AwtoSourceOpen") == 0 and k.delta(b, "AwtoBlKey") == 0
                and k.delta(b, "ScalerFRCDisplayFreeze") == 0 and k.menu() == 0,
                f"menu_open {k.delta(b, 'menu_open')} src {k.delta(b, 'AwtoSourceOpen')} bl {k.delta(b, 'AwtoBlKey')} frz {k.delta(b, 'ScalerFRCDisplayFreeze')} menu {k.menu()}")
    b = k.snap()
    k.tap("MENU")
    k.check("frozen: MENU releases the freeze, no menu opens", k.delta(b, "ScalerFRCDisplayFreeze") == 1
            and k.delta(b, "menu_open") == 0, f"frz {k.delta(b, 'ScalerFRCDisplayFreeze')} menu_open {k.delta(b, 'menu_open')}")
    b = k.snap()
    k.tap("UP")
    k.check("released: UP works again (backlight bar)", k.delta(b, "AwtoBlKey") == 1, str(k.delta(b, "AwtoBlKey")))
    k.cmd(TC_FREEZE_OFF)


def run(k):
    s = k.s
    k.wait(1000)                                                # main loop is blocked ~150 ms after ACTIVE (pop-up, panel on): a press then is not sampled
    gi =[k.m.rd(k.gpio + 16 + i)[0] for i in range(44)]        # StAwtoGpio.ucIn starts at byte 16
    keys = {n: gi[i] for n, i in (("SOURCE", 39), ("MENU", 40), ("DOWN", 41), ("UP", 42), ("AUTO", 43), ("POWER", 11))}
    k.check("idle: no key decoded", not any(keys.values()), str(keys))
    k.check("idle: no OSD, menu, console", k.osd_state() == 0 and k.menu() == 0 and k.console() == 0,
            f"osd {k.osd_state()} menu {k.menu()} console {k.console()}")

    band_edges(k)
    sel = selector(k)
    backlight_bar(k, sel)
    timer_restart(k, sel)
    stay_open(k)
    hold_reset(k)
    status_rows(k)
    key_click(k)
    freeze(k)

    b = k.snap()                                                # awto menu: MENU opens, AUTO enters, keys go to menu_key, repeat rate-limited
    k.tap("MENU")
    k.check("MENU -> awto menu", k.delta(b, "menu_open") == 1 and k.menu() == 1, f"menu {k.menu()}")
    k.shot("menu_open")
    b = k.snap()
    k.tap("DOWN")
    k.check("menu: DOWN -> menu_key(2)", k.delta(b, "menu_key") == 1 and k.args["menu_key"][-1] == 2, str(k.args.get("menu_key", [])[-3:]))
    b = k.snap()
    k.tap("AUTO")
    k.check("menu: AUTO -> menu_key(0) (enter, roles kept)", k.delta(b, "menu_key") == 1 and k.args["menu_key"][-1] == 0 and k.menu() == 1,
            str(k.args.get("menu_key", [])[-3:]))
    k.shot("menu_page")
    b = k.snap()
    hold = 1500
    k.down("DOWN")
    k.wait(hold)
    k.adc()
    k.wait(300)
    want = 1 + (hold - REPEAT_MS) // RATE_MS
    got = k.delta(b, "menu_key")
    k.check(f"menu: DOWN held {hold} ms -> about {want} keys (repeat {REPEAT_MS} ms, then every {RATE_MS} ms)", want - 3 <= got <= want + 2, f"{got}")
    b = k.snap()
    k.tap("SOURCE")
    k.check("menu: SOURCE closes it from a sub-page (no selector)", k.delta(b, "menu_key") == 0 and k.delta(b, "AwtoSourceOpen") == 0
            and k.menu() == 0 and k.osd_state() == 0, f"menu {k.menu()} osd {k.osd_state()}")
    k.tap("MENU")
    k.tap("AUTO")
    for _ in range(4):
        if k.menu() == 0:
            break
        k.tap("MENU")
    k.check("menu: MENU backs out and closes", k.menu() == 0)

    b = k.snap()                                                # UP + DOWN combo: console, no single-key leak
    k.down("UP")
    k.wait(30)
    k.down("UP", "DOWN")
    k.wait(300)
    k.adc()
    k.wait(500)
    k.check("UP+DOWN -> console open", k.delta(b, "AwtoKeyTestSet") == 1 and k.console() != 0, f"console {k.console()}")
    k.check("UP+DOWN: no UP / DOWN action leaked", k.delta(b, "AwtoBlKey") == 0 and k.delta(b, "AwtoSourceOpen") == 0
            and k.delta(b, "AwtoConScroll") == 0, str({n: k.delta(b, n) for n in ("AwtoBlKey", "AwtoSourceOpen", "AwtoConScroll")}))
    b = k.snap()                                                # main page = terminal: only MENU / POWER act (Dan, 2026-11-12)
    for key in ("DOWN", "UP", "AUTO", "SOURCE"):
        k.tap(key)
    k.check("console main page: DOWN / UP / AUTO / SOURCE do nothing", k.console() != 0 and k.delta(b, "menu_open") == 0
            and k.delta(b, "AwtoSourceOpen") == 0 and k.menu() == 0 and k.delta(b, "AwtoBlKey") == 0 and k.delta(b, "AwtoSourceAuto") == 0,
            f"console {k.console()}")
    b = k.snap()
    k.cmd(0x02)                                                 # injected keys follow the same page rules
    k.check("console main page: injected UP does nothing", k.console() != 0 and k.delta(b, "AwtoBlKey") == 0)
    k.cmd(0x04)
    k.check("console main page: injected MENU closes it", k.console() == 0 and k.menu() == 0, f"console {k.console()} menu {k.menu()}")
    b = k.snap()
    k.cmd(0x43)                                                 # GPIO (key test) page: UP / DOWN scroll, the rest swallowed
    k.tap("DOWN")
    k.check("console GPIO page: DOWN scrolls once", k.delta(b, "AwtoConScroll") == 1, f"{k.delta(b, 'AwtoConScroll')}")
    b = k.snap()
    k.down("UP")
    k.wait(hold)
    k.adc()
    k.wait(300)
    got = k.delta(b, "AwtoConScroll")
    k.check(f"console GPIO page: UP held {hold} ms -> about {want} scrolls", want - 3 <= got <= want + 2, f"{got}")
    b = k.snap()
    k.tap("AUTO")
    k.tap("SOURCE")
    k.check("console GPIO page: AUTO / SOURCE swallowed", k.console() != 0 and k.delta(b, "menu_open") == 0
            and k.delta(b, "AwtoSourceOpen") == 0 and k.menu() == 0 and k.delta(b, "AwtoSourceAuto") == 0, f"console {k.console()}")
    b = k.snap()
    k.tap("UP", "DOWN", ms=300)
    k.check("UP+DOWN -> console closed, no scroll", k.console() == 0 and k.delta(b, "AwtoConScroll") == 0, f"console {k.console()}")

    b = k.snap()                                                # injected keys (test cmd 0x01..0x05 = messages 0..4)
    k.cmd(0x04)
    k.check("injected MENU -> menu", k.delta(b, "menu_open") == 1 and k.menu() == 1)
    for _ in range(4):
        if k.menu() == 0:
            break
        k.cmd(0x04)
    k.check("injected MENU closes the menu", k.menu() == 0)
    b = k.snap()
    k.cmd(0x05)
    k.check("injected SOURCE -> selector", k.delta(b, "AwtoSourceOpen") == 1 and k.osd_state() != 0)
    k.cmd(0x05)
    k.cmd(0x02)
    k.check("injected SOURCE / UP step the selector", k.delta(b, "AwtoSourceStep") == 2)
    k.cmd(0x04)
    k.check("injected MENU cancels the selector", k.osd_state() == 0)
    b = k.snap()
    k.cmd(0x03)
    k.check("injected DOWN -> backlight bar", k.delta(b, "AwtoBlKey") == 1 and k.osd_state() == sel + 1)
    k.cmd(0x05)
    k.tap("MENU")

    auto_select(k, "front")
    k.shot("auto_select_result")
    auto_select(k, "injected")
    switches(k)

    dbg = k.m.addr("g_ucAwtoDbgLink")
    link0 = k.m.rd(dbg)[0]
    b = k.snap()                                                # MENU + DOWN: no combo any more; the debug link is not toggled
    k.down("DOWN")
    k.wait(30)
    k.down("MENU", "DOWN")
    k.wait(300)
    k.adc()
    k.wait(300)
    k.check("MENU+DOWN: no debug link (DOWN acts alone, as the waiting key)", k.m.rd(dbg)[0] == link0)
    for _ in range(4):
        if k.osd_state() == 0 and k.menu() == 0:
            break
        k.tap("MENU")
    s.bus.dbg_link_on()

    b = k.snap()                                                # POWER: off, then on
    k.st[SET_ID_KEY_CLICK] = 1                                  # key_click on: POWER must still not click
    k.power(True)
    k.wait(150)
    k.power(False)
    k.wait(500)
    a = k.args.get("SysPowerSetTargetPowerStatus", [])[-1:] if k.delta(b, "SysPowerSetTargetPowerStatus") else []
    k.check("POWER -> power off requested", bool(a), f"SysPowerSetTargetPowerStatus args {a}")
    k.check("key click on: POWER does not click", k.delta(b, "AwtoPmSoundTone") == 0, f"{k.delta(b, 'AwtoPmSoundTone')}")
    k.power(True)
    k.wait(150)
    k.power(False)
    k.wait(1500)
    a2 = k.args.get("SysPowerSetTargetPowerStatus", [])[-1:]
    k.check("POWER again -> power on requested", k.delta(b, "SysPowerSetTargetPowerStatus") >= 2 and a2 != a, f"args {k.args.get('SysPowerSetTargetPowerStatus', [])[-4:]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--shots", type=Path, help="write PNG renders of the screens here")
    ap.add_argument("--only", choices=("switch",), help="one section: switch = selector takes another input (idle commit / AUTO)")
    ap.add_argument("--boot-key", action="store_true", help="#421: MENU down from power-on, latched until released (checked first)")
    a = ap.parse_args()
    say(f"key_sim_test {a.bin.name}")
    tap = A.AudioTap(lambda: s.bus.now())
    s = R.Session(a.bin, a.map, a.mode, devs=[tap])
    if a.boot_key:
        k = Keys(s)                                             # watches before the boot: a boot-time reset is counted
        k.m.stub("AwtoSyncPushW", k._watch("AwtoSyncPushW"))     # a BYTE value: the W entry of AwtoSyncPush
        k.down("MENU")
        s.boot()
        boot_latch(k)
    else:
        s.boot()
        k = Keys(s)
    k.audio = tap
    if a.shots:
        a.shots.mkdir(parents=True, exist_ok=True)
        k.shots = a.shots
    try:
        if a.only == "switch":
            k.wait(1000)
            switches(k)
        else:
            run(k)
    finally:
        s.bus.close()
    say(f"{'PASS' if k.fails == 0 else 'FAIL'} key_sim_test {a.bin.name}: {k.fails} failed")
    return 1 if k.fails else 0


if __name__ == "__main__":
    sys.exit(main())
