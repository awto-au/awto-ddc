#!/usr/bin/env python3
"""Flash warning screen (#232): red screen, a static 36 x 36 px Pac-Man (drawn once by the firmware), progress text, while the host flashes.

usage: flash_screen.py show --bus N [--image BIN]   start the screen in the running firmware (DDC/CI VCP 0xEB = 5); BIN = the image it runs
       flash_screen.py test --bus N [--ticks K]   show, enter ISP, K updates with fake progress, OSD off, reset (a flash dry run for the screen)
  Library (rtd_flash_image.py): show(bus), tick(isp, n, info) per sector, clear(isp) before the exit reset. Every call is best effort:
  a failure is logged and never fails the flash.
  The firmware (fw/test/flash_screen.c) draws the screen; the OSD circuit keeps it while the MCU is held in ISP; this module rewrites map words
  (char commands) over the ISP F4/F5 window (rtd_osd.Osd): the text rows only, the cells that changed, as runs of consecutive words.
  When: first update always; then at most once per THROTTLE_S and only while the updates after the first stay within SCREEN_SHARE of
  the time since it (#404); a change of the error counts and the last sector draw at once. The Pac-Man is never rewritten.
  Layout = scripts/gen_flash_screen.py. Host-written: the progress row (address / sector / percent) only, the errors row once non-zero
  (Dan 2026-12-02, #404); TEXT = False (flasher: short run) = no text at all.
  Display Rotate 180 (marker file): logical cell c is written at cells - 1 - c; the firmware already turned the glyphs.
  Glyph ids = gen_flash_screen.ids (the text font's map, #443). A running image without this layout's title bytes (an older screen with its
  own glyph set) gets the red screen without host text: the marker's "text" is false.
Log: ./tmp/logs/flash_screen.log
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

import isostamp
from _log import log_line as _log_line
from ddcutil_run import ddc as _ddc

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_flash_screen as L
from _repo import ROOT

LOG = ROOT / "tmp/logs/flash_screen.log"
BUS = None                      # set by show() / the flasher: one marker per bus so flashes of several units can run in parallel
# marker: written by show() (JSON: rot), read by tick / clear in the flasher process, removed by clear
VCP_SAVER = 0xEB
VCP_FLASH_SCREEN = 5            # screensaver_now value "Flash warning" (registry row 121)
VCP_PAGED_ID, VCP_PAGED_VAL = 0xE0, 0xE1
ROW_DISP_ROTATE = 32            # registry row id of disp_rotate
DRAW_WAIT_S = 0.6               # firmware draws in one main-loop pass: ~330 cells + 90 glyphs of data port writes (~0.1 s) after the DDC write; 6 x
THROTTLE_S = 5.0                # text rows redraw at most once per 5 s on every bus (Dan 2026-11-20); errors and the last sector draw at once
SCREEN_SHARE = 0.05             # proposal #404 (Dan's value): updates after the first cost <= 5 % of the time since it; slow buses update less often
# ISP messages per update (rtd_osd.Osd, each register = F4 index + F5 value): page select + write option, per run address MSB + LSB + data index,
# per cell B0 B1 B2. tests/test_flash_screen.py counts them on the port model
SETUP_MSGS = 4
RUN_MSGS = 5
CELL_MSGS = 3
RUN_BRIDGE = RUN_MSGS // CELL_MSGS  # unchanged cells rewritten to join two runs: cheaper than a new run up to this gap
GLYPH_BLANK = L.BLANK           # the firmware draws the text rows blank (FsCellId), so the first update writes the text only
UNKNOWN = -1                    # map word state after a failed write: rewritten next time
ENV_IFACE = "AWTO_FLASH_IFACE"
ENV_OFF = "AWTO_FLASH_SCREEN_OFF"   # =1: never show (a flash from an image whose screen layout differs from this script)
# Values mirrored from fw/test/flash_screen.c (tests/test_flash_screen.py checks them)
CHAR_B0 = 0x4C
FG_SHIFT = 4
BG, YELLOW, WHITE = 1, 2, 3
CHAR_WORD = L.ROWS + 1          # first char command word (row commands 0..ROWS-1, end word ROWS)
CELLS = L.COLS * L.ROWS

COLOR = (WHITE << FG_SHIFT) | BG
_paint = None                   # Painter of this flash session (first tick creates it, clear() drops it)
TEXT = True                     # rtd_flash_image.project_s: False when the run is short (SCREEN_TEXT_MIN_S): the red screen only
ROW_PROGRESS, ROW_ERRORS = 1, 3     # rows_text indexes the host writes


def _marker() -> Path:
    return ROOT / f"tmp/flash_screen.{BUS}.shown"


def say(s: str) -> None:
    _log_line(s, LOG)


def _vcp_max(bus: int) -> int:
    """Highest value the running firmware accepts for VCP 0xEB (the registry row's max); 0 when it does not answer."""
    r = _ddc(bus, "getvcp", f"{VCP_SAVER:02X}")
    m = re.search(r"ml=0x([0-9a-f]+)", r.stdout) if r else None
    return int(m.group(1), 16) if m else 0


def _rotated(bus: int) -> int:
    """1 when display Rotate 180 is stored (registry row 32 through the paged pair 0xE0 / 0xE1)."""
    if _ddc(bus, "setvcp", f"{VCP_PAGED_ID:02X}", str(ROW_DISP_ROTATE)) is None:
        return 0
    r = _ddc(bus, "getvcp", f"{VCP_PAGED_VAL:02X}")
    m = re.search(r"sl=0x([0-9a-f]+)", r.stdout) if r else None
    return 1 if m and int(m.group(1), 16) == 1 else 0


def layout_ok(image: Path | None) -> bool:
    """The running image draws this layout (its title glyph ids are in it); unknown image (None, unreadable) = assume yes."""
    if image is None:
        return True
    try:
        return L.title_bytes() in Path(image).read_bytes()
    except OSError as e:
        say(f"show: running image {image} unreadable ({e}): host text assumed to match")
        return True


def show(bus: int, image: Path | None = None) -> bool:
    """Ask the running firmware for the screen. False = not shown (old firmware, DDC busy): the flash goes on without it."""
    global BUS
    BUS = bus
    _marker().unlink(missing_ok=True)
    if os.environ.get(ENV_OFF) == "1":
        say(f"show: {ENV_OFF}=1: no flash screen")
        return False
    top = _vcp_max(bus)
    if top < VCP_FLASH_SCREEN:                              # an older image clamps the value to its max (a scope would start instead)
        say(f"show: firmware accepts VCP {VCP_SAVER:02X} up to {top} < {VCP_FLASH_SCREEN}: no flash screen this time")
        return False
    rot = _rotated(bus)
    text = layout_ok(image)
    ok = _ddc(bus, "setvcp", f"{VCP_SAVER:02X}", str(VCP_FLASH_SCREEN)) is not None
    say(f"show: setvcp {VCP_SAVER:02X} {VCP_FLASH_SCREEN} on bus {bus} (rotate 180: {rot}): {'ok' if ok else 'FAILED'}"
        + ("" if text else f"; running image {Path(image).name} has another screen layout: no host text this flash"))
    if ok:
        _marker().parent.mkdir(parents=True, exist_ok=True)
        _marker().write_text(json.dumps({"rot": rot, "text": text, "at": isostamp.now()}))
        time.sleep(DRAW_WAIT_S)
    return ok


def _osd(isp):
    import rtd_osd as O
    o = O.Osd.__new__(O.Osd)            # the flasher's ISP session, not a second one
    o.isp, o.path, o.page, o.halted = isp, "f4f5", None, True
    return o


def _mmss(sec: float) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def rows_text(info: dict) -> list[str]:
    """The five text rows for a progress dict: phase, bank, addr, sec, nsec, pct, iface, bad, recov, t (s since the first sector); optional skip + nimg."""
    eta = info["t"] * (info["nsec"] - info["sec"]) / info["sec"] if info["sec"] else 0
    skip = f" SKIP {info['skip']}/{info['nimg']}" if info.get("nimg") else ""     # sectors already matching / image sectors
    return [f"{info['phase']} BANK {info['bank']:02d}/{info['nbank']:02d}{skip}",
            f"ADDR {info['addr']:05X} SEC {info['sec']}/{info['nsec']} {info['pct']}%",
            info.get("iface") or os.environ.get(ENV_IFACE, ""),
            f"BURST FAIL {info['bad']} RECOVER {info['recov']}",
            f"TIME {_mmss(info['t'])} ETA {_mmss(eta)}"]


def _cells(info: dict) -> dict[int, int]:
    """Logical cell -> glyph id for everything the host owns: the progress row, the errors row once non-zero."""
    out = {}
    rows = rows_text(info)
    for i in (ROW_PROGRESS, *((ROW_ERRORS,) if info.get("bad") or info.get("recov") else ())):
        row, txt = L.ROW_LINES[i], rows[i]
        for c, g in enumerate(L.ids(txt.upper().replace("_", "-"))):
            out[row * L.COLS + c] = g
    return out


class Painter:
    """Text-row writer of one flash session: what the OSD map holds, runs of changed cells, and the time budget (#404)."""

    def __init__(self, rot: int = 0, clock=time.monotonic, share: float = SCREEN_SHARE, log=say):
        self.rot, self.clock, self.share, self.log = rot, clock, share, log
        self.held: dict[int, int] = {}      # physical cell -> glyph id the map holds (absent = blank, as the firmware drew it)
        self.errs: tuple = ()               # (bad, recov) at the last update
        self.first_end = None               # clock at the end of the first update
        self.last_end = 0.0
        self.first_s = 0.0                  # cost of the first update (the progress row)
        self.spent = 0.0                    # cost of the updates after the first
        self.msg_s = 0.0                    # seconds per ISP message, measured by the last update
        self.updates = self.msgs = 0

    def plan(self, info: dict) -> tuple[list[tuple[int, list[int]]], int]:
        """Runs (first physical cell, glyph ids) covering the changed cells, and their ISP message count."""
        want = {(CELLS - 1 - c if self.rot else c): g for c, g in _cells(info).items()}
        runs: list[tuple[int, list[int]]] = []
        for p in sorted(p for p, g in want.items() if self.held.get(p, GLYPH_BLANK) != g):
            if runs:
                start, ids = runs[-1]
                gap = range(start + len(ids), p)
                if len(gap) <= RUN_BRIDGE and all(q in want for q in gap):
                    ids.extend(want[q] for q in gap)
                    ids.append(want[p])
                    continue
            runs.append((p, [want[p]]))
        msgs = SETUP_MSGS + sum(RUN_MSGS + CELL_MSGS * len(ids) for _, ids in runs) if runs else 0
        return runs, msgs

    def write(self, o, runs) -> None:
        import rtd_osd as O
        o.set_opt(O.SRAM_FONT)
        for start, ids in runs:
            cells = range(start, start + len(ids))
            for p in cells:
                self.held[p] = UNKNOWN                     # a failure part-way leaves these unknown: rewritten next time
            o.write_words(CHAR_WORD + start, [(CHAR_B0, g, COLOR) for g in ids])
            self.held.update(zip(cells, ids))

    def due(self, info: dict, now: float, msgs: int) -> bool:
        """First update, last sector, changed error counts: always. Else THROTTLE_S since the last one and the updates after the
        first within SCREEN_SHARE of the time since it, this one included (its cost = messages x the measured message time)."""
        if self.first_end is None or info["sec"] >= info["nsec"] or (info["bad"], info["recov"]) != self.errs:
            return True
        return now - self.last_end >= THROTTLE_S and self.spent + msgs * self.msg_s <= self.share * (now - self.first_end)

    def tick(self, o, info: dict) -> bool:
        """One sector's chance to update; True = written."""
        now = self.clock()
        if self.first_end is not None and now - self.last_end < THROTTLE_S and info["sec"] < info["nsec"] \
                and (info["bad"], info["recov"]) == self.errs:
            return False                                    # cheap exit before planning: most sectors end here
        runs, msgs = self.plan(info)
        if not runs or not self.due(info, now, msgs):
            return False
        self.write(o, runs)
        end = self.clock()
        cost = end - now
        self.msg_s = cost / msgs
        if self.first_end is None:
            self.first_end, self.first_s = end, cost
        else:
            self.spent += cost
        self.last_end, self.errs = end, (info["bad"], info["recov"])
        self.updates += 1
        self.msgs += msgs
        share = self.spent / (end - self.first_end) if end > self.first_end else 0.0
        self.log(f"update {self.updates} at sector {info['sec']}/{info['nsec']}: {sum(len(i) for _, i in runs)} cells in {len(runs)} runs, "
                 f"{msgs} msgs, {cost:.2f} s; first {self.first_s:.1f} s + later {self.spent:.1f} s = {share * 100:.1f} % of the time since the first")
        return True

    def summary(self) -> str:
        return f"{self.updates} updates, {self.msgs} msgs, first {self.first_s:.1f} s + later {self.spent:.1f} s = {self.first_s + self.spent:.1f} s"


class SimClock:
    """Fake monotonic clock: the port model and the simulated flash work advance it."""

    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class PortModel:
    """Fake ISP that decodes the F4 / F5 OSD port writes as the scaler does (docs/osd/glyph-load.md: word address MSB / LSB, data port,
    address auto-increment per 3-byte word) and charges msg_s per message on the clock. Words land in `words`."""

    def __init__(self, clock: SimClock | None = None, msg_s: float = 0.0):
        import rtd_osd as O
        self.O, self.clock, self.msg_s = O, clock, msg_s
        self.words: dict[int, tuple] = {}
        self.msgs, self.idx, self.page, self.addr, self.buf = 0, 0, None, 0, []

    def write(self, reg: int, val: int) -> None:
        O = self.O
        self.msgs += 1
        if self.clock is not None:
            self.clock.now += self.msg_s
        if reg == 0xF4:
            self.idx = val
            return
        if self.idx == O.PAGE_SEL:
            self.page = val
        elif self.page != 0:
            return
        elif self.idx == O.OSD_ADR_MSB:
            self.addr, self.buf = (self.addr & 0xFF) | (val & 0x7F) << 8, []
        elif self.idx == O.OSD_ADR_LSB:
            self.addr, self.buf = (self.addr & 0x7F00) | val, []
        elif self.idx == O.OSD_DATA:
            self.buf.append(val)
            if len(self.buf) == CELL_MSGS:                 # one data byte per message: B0 B1 B2 = one word
                self.words[self.addr], self.addr, self.buf = tuple(self.buf), self.addr + 1, []

    def read(self, reg: int) -> int:
        return 0


def simulate(nsec: int, work_s: float, msg_s: float, info_at, share: float = SCREEN_SHARE) -> Painter:
    """A flash of nsec sectors, work_s seconds of flash work spread evenly, msg_s per ISP message: the real tick path on the port model.
    info_at(k, t) = the progress dict after sector k (0-based) at t s. Returns the painter (first_s, spent, updates, msgs)."""
    clk = SimClock()
    port = PortModel(clk, msg_s)
    p = Painter(0, clk, share, log=lambda _s: None)
    o = _osd(port)
    for k in range(nsec):
        clk.now += work_s / nsec
        p.tick(o, info_at(k, clk.now))
    return p


def shown() -> bool:
    """The screen is up for this bus (show() succeeded): the flasher counts its cost in the projection."""
    return os.environ.get(ENV_OFF) != "1" and _marker().exists()


def tick(isp, n: int, info: dict) -> None:
    """Update the text rows for sector n: the changed cells, when the time budget allows (Painter.due)."""
    global _paint
    if not TEXT or not _marker().exists():
        return
    try:
        if _paint is None:
            m = json.loads(_marker().read_text())
            _paint = Painter(m.get("rot", 0)) if m.get("text", True) else False
        if _paint:
            _paint.tick(_osd(isp), info)
    except Exception as e:                                  # noqa: BLE001 - best effort: never fail a flash for the picture
        import traceback
        say(f"tick {n}: {e!r}: " + " <- ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-5:])))


def clear(isp) -> None:
    """OSD circuit off before the exit reset: the new firmware starts with an empty OSD."""
    global _paint
    if not _marker().exists():
        return
    _marker().unlink(missing_ok=True)
    if _paint:
        say(f"screen: {_paint.summary()}")
    _paint = None
    try:
        _osd(isp).osd_enable(False)
        say("clear: OSD off")
    except Exception as e:                                  # noqa: BLE001
        say(f"clear: {e!r}")


def test(bus: int, ticks: int) -> int:
    import rtd_isp_probe as P
    import rtd_osd as O
    if not show(bus):
        return 1
    P.LOG = (ROOT / "tmp/logs/flash_screen_isp.log").open("a")          # rtd_osd logs through the probe module
    o = O.Osd(bus)
    o.enter()
    os.environ.setdefault(ENV_IFACE, "I2C DDC 100KHZ BURST")
    for k in range(ticks):
        tick(o.isp, k, {"phase": ("BANKED", "BANK0", "COMMON", "BOOT")[k * 4 // ticks], "bank": k * 14 // max(1, ticks - 1), "nbank": 15, "addr": k * 0x10000 + 0x1000,
                        "sec": k * 10 + 1, "nsec": ticks * 10, "pct": k * 100 // max(1, ticks - 1), "bad": k // 3, "recov": 0, "t": k * 7.0})
        time.sleep(0.5)                                     # human-visible pacing for the dry run only
    clear(o.isp)
    o.reset()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("show", "test"))
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--ticks", type=int, default=12)
    ap.add_argument("--image", type=Path, help="the image the unit runs (show: host text only when its layout matches)")
    a = ap.parse_args()
    if a.cmd == "show":
        show(a.bus, a.image)                                # not shown = logged, not an error: the flash goes on
        return 0
    return test(a.bus, a.ticks)


if __name__ == "__main__":
    sys.exit(main())
