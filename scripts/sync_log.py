#!/usr/bin/env python3
"""Decode the #139 sync / power-on log ring (firmware g_stAwtoSync) into the same lines the monitor shows.

usage: sync_log.py BUS --map MAP [--tsv TSV] [--serial SERIAL]      read over the debug slave 0x35 and print the episode
       (library) decode(raw, rows) -> (header dict, [lines]); load_rows(tsv); tsv_for(map)
- Texts and value formats: the firmware tree's fw/awto/sync.tsv (one file for screen and host; the console wraps a long line
  to a second row, the host prints it on one). Default TSV = the image's
  <map stem>.sync.tsv (dev.py build copies it beside the image), else $AWTO_SYNC_TSV.
- Ring layout (RL6449_Project.h StAwtoSync, bytes only): 14 B header, N x 8 B entries {id, arg, ms hi, ms lo, value BE x4}.
  Header byte 12 = N, byte 13 = seq wrap: read the header, then N x 8 B (read_ring); nothing is hardcoded here.
- Line = the console's columns: real time (host clock 'HH:MM:SS.mmm' of the line's boot with a host sync, else 'u' + uptime),
  +delta since the line above, text, then the raw times [fw 32-bit ms, ring ms16] (docs/sync-log-design.md).
- Full times: DRAM log images (version 4) carry 32-bit ms per entry (tail + DDR); version 3 rings are 16 bit, unwrapped from
  anchors (C0 fw ms bits 31..16, D8 full fw ms). A delta not known for certain is a red row "relative time reset: counter wrap".
- Groups of one call share a row as on the console (JOIN pairs: monitor, frame buffers + memory, frame rate + scaling + FRC width).
Log: tmp/logs/sync_log.log
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import sync_classes
from _log import shared
from _repo import ROOT

LOG = ROOT / "tmp/logs/sync_log.log"
NOTE_EV = 0xEE                            # RL6449_Project.h AWTO_SYNC_EV_NOTE: arg = length, value = note sequence (#273)
HDR, EV = 14, 8                           # header bytes, bytes per entry; N = header[12], seq wrap = header[13]
D0 = 3                                                   # _D0_INPUT_PORT
SRC = {2: "DVI", 3: "HDMI", 4: "DP"}
DP_RATE = {0x06: "RBR", 0x0A: "HBR", 0x14: "HBR2", 0x1E: "HBR3"}
KINDS = {1: "power on", 2: "switch", 3: "wake", 4: "power key on", 5: "picture lost"}
SYMBOLIZE = None                                         # set_map(): (bank, pc) -> "fn+0x.." for the pc fmt


def set_map(map_path: Path) -> None:
    """symbols for the pc fmt (boot reason line); rtd_crash's map reader"""
    global SYMBOLIZE
    import rtd_crash as C
    syms = C.load_syms(Path(map_path).read_text(errors="replace"))
    SYMBOLIZE = lambda bank, pc: C.symbolize(syms, bank, pc)


def log(s: str, shown: str | None = None):
    """s -> console + log file; shown = the console copy (class colour on a TTY), the file always gets the plain s"""
    shared(LOG).say(s, shown=shown)


def load_rows(tsv: Path) -> list[dict]:
    out = []
    for ln in tsv.read_text().splitlines():
        if not ln.strip() or ln.startswith("#"):
            continue
        i, a, f, t, *c = ln.split("\t")                  # optional 5th column: colour class (fw/awto/sync_classes.tsv)
        port = f.startswith("port")
        out.append({"id": int(i, 16), "arg": None if a == "*" else int(a, 16), "port": port, "fmt": f[4:] if port else f, "text": t,
                        "cls": sync_classes.check(c[0] if c else "")})
    return out


def tsv_for(map_path: Path) -> Path:
    p = map_path.with_suffix(".sync.tsv")
    if p.exists():
        return p
    env = os.environ.get("AWTO_SYNC_TSV")
    if env:
        return Path(env)
    raise SystemExit(f"no sync.tsv beside {map_path} and no $AWTO_SYNC_TSV")


def milli(v: int) -> str:
    return f"{v // 1000}.{v % 1000:03d}"


def tenths(v: int) -> str:
    return f"{v // 10}.{v % 10}"


SD_KIND = ("DVI", "HDMI 1.4 (1:10)", "HDMI 2.0 (1:40)", "DP")     # sdone / slink arg bits 3:2 (RL6449_Project.h AWTO_SD_*)
SD_NONE12, SD_MAX12, SD_NONE8 = 0xFFF, 0xFFE, 0xFF
SD_NA = 0x80


def _t12(x: int) -> str:
    return "-" if x == SD_NONE12 else (f"+{x}+ms" if x == SD_MAX12 else f"+{x}ms")


def _sat(x: int, mx: int) -> str:
    return f"{x}+" if x >= mx else str(x)


def sync_done(a: int, v: int, ms: int) -> str:
    """fmt sdone (firmware copy: fw/osd/log_fmt.c AwtoPutSdone): arg = port idx | kind << 2 | scan retries << 4 | set-ups / trainings << 6,
    value = scan ok ms << 20 | timing ms << 8 | PHY / link ms (0xFF = none); scan ok / timing / ACTIVE are all ms since the episode start (the power-on episode: the MCU reset)"""
    kind, r, n, phy = (a >> 2) & 3, (a >> 4) & 3, a >> 6, v & 0xFF
    tries = "first try" if r == 0 else f"after {_sat(r, 3)} retr{'y' if r == 1 else 'ies'}"
    if kind == 3:
        what = f"link trained {'-' if phy == SD_NONE8 else f'{phy}ms'} ({_sat(n, 3)} training{'' if n == 1 else 's'})"
    else:
        what = f"PHY {'-' if phy == SD_NONE8 else f'{phy}ms'} ({_sat(n, 3)} set-up{'' if n == 1 else 's'})"
    return (f"D{(a & 3) + 1} {SD_KIND[kind]}, {tries}: {what}, scan ok {_t12(v >> 20)}, timing {_t12((v >> 8) & 0xFFF)}, ACTIVE {ms}ms")


def sync_link(a: int, v: int) -> str:
    """fmt slink: arg = port idx | kind << 2 | flags << 4 (HDMI bit 0 / 1 = SCDC 20h scrambling / ratio bits as the source left them (sources leave them 0, docs/input-sync-timeline.md section 5; the PHY mode in the head is the authority), bit 2 scrambled data seen; DP bits 2:0 lanes) | 0x80 n/a,
    value = ms after ACTIVE << 24 | HDMI errors ch0 / 1 / 2 (each 255 max) or DP rate / DPCD 202h / 203h"""
    kind, f, after = (a >> 2) & 3, (a >> 4) & 7, f"{v >> 24}ms after ACTIVE"
    head = f"D{(a & 3) + 1} {SD_KIND[kind]}"
    if a & SD_NA:
        return f"{head}: no link health on this input, {after}"
    if kind == 3:
        st = (v >> 8) & 0xFF, v & 0xFF                   # DPCD 202h lanes 0 / 1, 203h lanes 2 / 3: bit 0 CR, 1 EQ, 2 symbol lock per lane
        bits = [(st[i // 2] >> (4 * (i % 2))) for i in range(f)]
        cnt = [sum((b >> k) & 1 for b in bits) for k in range(3)]
        r = (v >> 16) & 0xFF
        return f"{head} {DP_RATE.get(r, f'{r:02X}')} x{f}: lanes CR {cnt[0]}/{f}, EQ {cnt[1]}/{f}, symbol lock {cnt[2]}/{f}, {after}"
    e = [_sat((v >> s) & 0xFF, 255) for s in (16, 8, 0)]
    return (f"{head}: {'scrambled data seen' if f & 4 else 'no scrambled data'}, SCDC 20h as the source left it: ratio bit {(f >> 1) & 1} "
            f"scrambling bit {f & 1}, errors {e[0]}/{e[1]}/{e[2]}, {after}")


DPLT_RESULT = ("trained", "failed at CR", "failed at EQ", "stopped in CR", "stopped in EQ")


def sync_dplt(a: int, v: int) -> str:
    """fmt dplt (#506; firmware copy: fw/osd/log_fmt.c AwtoPutDplt): arg = lanes | result << 3 | attempts (3+) << 6,
    value = DPCD 100h (rate the source wrote) << 24 | 202h << 16 | 203h << 8 | 204h (nibble per lane: bit 0 CR, 1 EQ, 2 symbol lock; 204h bit 0 aligned)"""
    n, res = a & 7, DPLT_RESULT[min((a >> 3) & 7, 4)]
    r = v >> 24
    cnt = [sum(((v >> (16 if i < 2 else 8)) >> (4 * (i % 2)) >> k) & 1 for i in range(n)) for k in range(3)]
    return (f"{DP_RATE.get(r, f'{r:02X}')} x{n} {res}, lanes CR {cnt[0]}/{n} EQ {cnt[1]}/{n} lock {cnt[2]}/{n}, "
            f"{'aligned' if v & 1 else 'not aligned'}, {_sat(a >> 6, 3)} {'try' if a >> 6 == 1 else 'tries'}")


def sync_visit(a: int, v: int) -> str:
    """fmt visit (firmware copy: fw/osd/log_fmt.c AwtoPutVisit): arg bit 7 = reached (bit 0 predetect on, bit 1 cable detected), else left
    (bit 2 predetect seen, bit 1 port disabled, bit 3 dwell re-armed); value = predetect edges << 24 | port << 16 | ms on the port"""
    port = f"D{((v >> 16) & 0xFF) - D0}"
    if a & 0x80:
        return f"reached {port}: predetect {'on' if a & 1 else 'off'}, {'cable detected' if a & 2 else 'no cable'}"
    out = f"left {port} after {v & 0xFFFF}ms: " + ("port disabled, skipped" if a & 2 else
                                                 f"{'predetect seen' if a & 4 else 'no signal'}, {_sat(v >> 24, 255)} edges")
    return out + (", dwell re-armed" if a & 8 else "")


def value(fmt: str, arg: int, v: int) -> str:
    if fmt == "vport":
        return "auto" if (v & 0xFF) == 0xFF else f"D{(v & 0xFF) - D0}"
    if fmt == "res":
        return f"{v >> 16}x{v & 0xFFFF}"
    if fmt == "mhz1":
        return tenths(v) + "MHz"
    if fmt == "hz1":
        return tenths(v) + "Hz"
    if fmt == "hz3":
        return milli(v) + "Hz"
    if fmt == "mhz3":
        return milli(v) + "MHz"
    if fmt == "dp":
        r = (v >> 8) & 0xFF
        return f"{DP_RATE.get(r, f'{r:02X}')} x{v & 0xFF}"
    if fmt == "src":
        return SRC.get(v, str(v))
    if fmt == "visit":
        return sync_visit(arg, v)
    if fmt == "dplt":
        return sync_dplt(arg, v)
    if fmt == "ms3":                                     # #216 three parts' ms from bit 23, 255 = "255+" (console AwtoPutPart)
        return "/".join(f"{b}+" if b == 255 else str(b) for b in ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF))
    if fmt == "ms4":                                     # #497 four parts' ms, part 0 in bits 31..24 (console case 39)
        return "/".join(f"{b}+" if b == 255 else str(b) for b in ((v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF))
    if fmt == "pins":                                    # #359 value = changed mask << 8 | levels: "D1 low, D2 high" (console AwtoPutPins)
        return ", ".join(f"D{i + 1} {'high' if (v >> i) & 1 else 'low'}" for i in range(3) if (v >> (8 + i)) & 1)
    if fmt == "pms":                                     # #139 value = port << 16 | ms: "D2, 188ms"
        return f"D{((v >> 16) & 0xFF) - D0}, {v & 0xFFFF}ms"
    if fmt == "psrc":                                    # value = port << 8 | source type: "D2 HDMI"
        return f"D{((v >> 8) & 0xFF) - D0} {SRC.get(v & 0xFF, str(v & 0xFF))}"
    if fmt == "lim":                                     # value = width << 16 | limit
        return f"{(v >> 16) & 0xFFFF} of {v & 0xFFFF} px"
    if fmt == "rms":                                     # value = register / argument << 16 | ms: "71A4 40ms"
        return f"{(v >> 16) & 0xFFFF:04X} {v & 0xFFFF}ms"
    if fmt == "dly":                                     # fw/timer/delay.c: arg = bank | (N - 1) << 4, value = caller PC << 16 | us
        more = f" +{arg >> 4} more" if arg >> 4 else ""
        return f"{arg & 0x0F:02X}:{(v >> 16) & 0xFFFF:04X} took {v & 0xFFFF} us{more}"
    if fmt == "harg":
        return f"{arg:02X}"
    if fmt == "ms":                                      # #150 NVRAM save timing
        return f"{v}ms"
    if fmt == "wdt":                                     # #162 watchdog run-time:warning ms << 16 | reset ms
        return f"warning {v >> 16}ms, reset {v & 0xFFFF}ms"
    if fmt == "n":                                       # #150 collapsed repeats
        return str(v)
    if fmt == "id":                                      # #497 manifest image id
        return f"{v:08X}"
    if fmt == "x":                                       # #150 value in hex (firmware prints the low 3 bytes)
        return f"{v:06X}"
    if fmt == "htime":                                   # #157 host unix s, arg = UTC offset (15 min, signed)
        return iso(v, arg - 256 if arg >= 128 else arg)
    if fmt == "sms":                                     # #157 signed ms
        return f"{v - (1 << 32) if v >= 1 << 31 else v:+d}ms"
    if fmt == "mon":                                     # fw/diag/monitor.c: arg 1 ADC, 2 IOSC trim, 3 loop + watchdog gap, 4 uptime + stack
        return mon_text(arg, v)
    if fmt == "nvw":                                     # #151 NVRAM flush result
        return nv_flush(v)
    if fmt == "cec":                                     # docs/cec.md (firmware copy: fw/osd/log_fmt.c AwtoPutCec)
        return cec_line(arg, v)
    if fmt == "pc":                                      # #29 boot reason: cause << 24 | bank << 16 | PC
        c, bank, pc = v >> 24, (v >> 16) & 0xFF, v & 0xFFFF
        where = f"{bank:02X}:{pc:04X}" if pc >= 0x5000 else f"C:{pc:04X}"
        sym = SYMBOLIZE(bank, pc) if SYMBOLIZE else ""
        return ("STALL TEST" if c & 0x80 else "STALL") + f", PC {where}" + (f" {sym}" if sym else "")
    return ""


CEC_NAMES = {int(ln.split("\t")[0], 16): ln.split("\t")[1] for ln in
             (Path(__file__).resolve().parents[1] / "fw/cec/opcodes.tsv").read_text().splitlines() if ln.strip() and not ln.startswith("#")}
CEC_TXRES = {1: "acked", 2: "line error", 3: "no ack (header)", 4: "no ack (data)"}
CEC_HOOKS = {1: "Standby", 2: "wake", 3: "Active Source", 4: "User Control"}


def cec_line(arg: int, v: int) -> str:
    """arg = flags | len << 3 | kind (RL6449_Project.h AWTO_CEC_*), v = header << 24 | opcode << 16 | operand 1 << 8 | operand 2"""
    kind, n = arg & 7, (arg >> 3) & 15
    if kind == 2:
        return "tx result:" + CEC_TXRES.get(v & 0xFF, "line error")
    if kind == 3:
        return "block on" if v & 0xFF else "block off"
    if kind == 4:
        return f"hook:{CEC_HOOKS.get(v & 0xFF, v & 0xFF)} (no action)"
    if kind == 5:
        return "rx reply dropped, the last reply is not sent"
    hdr = (v >> 24) & 0xFF
    dest = "?" if arg & 0x80 else f"{hdr & 15:X}"
    head = f"{'rx' if kind == 0 else 'tx'} {hdr >> 4:X}>{dest} "
    if n == 0:
        return head + "poll"
    op = (v >> 16) & 0xFF
    ops = [(v >> 8) & 0xFF, v & 0xFF][:max(0, min(n - 1, 2))]
    return head + CEC_NAMES.get(op, f"op {op:02X}") + "".join(f" {b:02X}" for b in ops) + ("+" if n > 3 else "")


ADC_NAMES = ("A0 key ladder", "A1 key ladder", "A2 pin 96 (unused)", "A3 DP HPD out (pin 97)")   # docs/monitoring.md (console AwtoPutMon)


def mon_text(arg: int, v: int) -> str:
    """health monitor rows in words; a heartbeat's rows share one row, joined by MON_JOIN (firmware copy: fw/osd/log_fmt.c AwtoPutMon)"""
    if arg == 1:                                         # an ADC channel moved: channel << 16 | old << 8 | new
        ch = (v >> 16) & 0xFF
        return f"ADC {ADC_NAMES[ch] if ch < len(ADC_NAMES) else ch} {(v >> 8) & 0xFF:02X} -> {v & 0xFF:02X}"
    if arg == 2:
        return f"IOSC trim {v}"
    if arg == 3:
        return f"loop {v >> 16}/s, longest watchdog gap {(v & 0xFFFF) // 10}.{(v & 0xFFFF) % 10} ms"
    if arg == 5:
        return f"CPU busy {v >> 24} %, worst pass {(((v >> 12) & 0xFFF) * 1000 // 16) / 1000:.3f} ms, headroom {v & 0xFFF}/s"
    if arg == 4:
        return f"up {uptime(v >> 8)}, stack {v & 0xFF:02X}"
    if arg == 6:                                         # #422 cache meter (heartbeat, or a move > 5 points): k reads/s << 16 | misses per 1000 reads
        return f"cache miss {(v & 0xFFFF) // 10}.{(v & 0xFFFF) % 10} % of {v >> 16} k reads/s"
    return f"{arg:02X} {v:08X}"


def uptime(s: int) -> str:
    """"3 h 5 min 12 s": leading zero units left out (console AwtoPutMon)"""
    return (f"{s // 3600} h " if s >= 3600 else "") + (f"{s // 60 % 60} min " if s >= 60 else "") + f"{s % 60} s"


MON_PREFIX = "health: "                                  # sync.tsv EA row text before the %
MON_JOIN = ", "                                          # heartbeat rows joined (console AwtoLnNext); other joined pairs: " | "


def join_part(ev_id: int, text: str) -> str:
    """a joined row's text after the first: heartbeat rows without their prefix, after MON_JOIN"""
    return MON_JOIN + text.split(MON_PREFIX, 1)[-1] if ev_id == MON_EV else " | " + text


NV_GROUPS = ("system data", "OSD data", "colour", "panel time", "awto settings")    # RL6449_Project.h AWTO_NV_LOG_G_* bits 0..4


def nv_flush(v: int) -> str:
    """#151 fmt nvw (firmware copy: fw/osd/log_fmt.c AwtoPutNvFlush): groups << 27 | erases << 25 | programs << 19 |
    bytes << 9 | ms; each field saturates at its max ("+")"""
    def f(x, mx):
        return f"{x}+" if x >= mx else str(x)
    ms, by, pr, er, g = v & 0x1FF, (v >> 9) & 0x3FF, (v >> 19) & 0x3F, (v >> 25) & 3, v >> 27
    if v >> 19 == 0:
        return f"nothing changed, no flash write ({f(ms, 0x1FF)}ms)"
    grp = ", ".join(n for k, n in enumerate(NV_GROUPS) if g >> k & 1)
    return (f"wrote {f(by, 0x3FF)}B" + (f" ({grp})" if grp else "") + f" in {f(pr, 0x3F)} program{'' if pr == 1 else 's'}, "
            f"{f(er, 3)} erase{'' if er == 1 else 's'}, {f(ms, 0x1FF)}ms")


def iso(t: float, ofs15: int, ms: bool = False) -> str:
    tz = dt.timezone(dt.timedelta(minutes=15 * ofs15))
    return dt.datetime.fromtimestamp(t, tz).isoformat(timespec="milliseconds" if ms else "seconds")


# ---- #157 host time: g_stAwtoHt (RL6449_Project.h StAwtoHt, BE words) ----------------------------------------------------
HT_SIZE = 16
T2_READ_AT = None                                        # host datetime right after read_ht read usT2Isr (snapshot poll join)
DIAG_T2 = 0x16                                           # StAwtoDiag.usT2Isr (docs/diag-block.md)


def ht_decode(b: bytes) -> dict:
    return {"syncs": b[0], "ofs": b[1] - 256 if b[1] >= 128 else b[1], "frac": int.from_bytes(b[2:4], "big"),
                "epoch": int.from_bytes(b[4:8], "big"), "fw": int.from_bytes(b[8:12], "big"),
                "drift": int.from_bytes(b[12:14], "big", signed=True), "up_hi": int.from_bytes(b[14:16], "big")}


def fw_now(ht: dict, t2: int) -> int:
    """32-bit fw ms now: high word bumped by the Timer2 ISR (AwtoMs) + a usT2Isr read after the struct"""
    return (ht["up_hi"] << 16) | t2


def host_time(ht: dict, fw32: int) -> str:
    """fw ms -> host ISO 8601 from the latest sync pair (offset of that sync)"""
    return iso(ht["epoch"] + (ht["frac"] + fw32 - ht["fw"]) / 1000.0, ht["ofs"], ms=True)


def step(a: int, b: int) -> int:
    """ms from 16-bit time a to b: forward, except a step back of < 256 ms (a line stamped just before the time it carries)"""
    d = (b - a) & 0xFFFF
    return d - 0x10000 if d >= 0xFF00 else d


def signed32(x: int) -> int:
    return x - (1 << 32) if x >= 1 << 31 else x


def unwrap(evs: list, now32: int | None, ms32: list | None = None) -> list:
    """ring events (id, arg, ms16, v) -> [(fw32 or None, sure)]. Full times: the entry's 32-bit ms (ms32, DRAM log), C0 (fw ms
    bits 31..16 in the value), D8 (full fw ms), now32 after the last line. Others are chained by 16-bit steps from the anchor
    before; sure only when the chain lands exactly on the next full time (no wrap hidden between), else False"""
    def full(k):
        i, _a, ms, v = evs[k]
        if ms32 and ms32[k] is not None:
            return signed32(ms32[k])
        if i == 0xC0:
            hi = (v >> 8) & 0xFFFF
            return hi << 16 | ms
        return v if i == 0xD8 else None
    out, cur, seg = [], None, []                         # seg: chained line indexes since the last anchor
    for k, ev in enumerate(evs):
        f = full(k)
        if f is not None:
            if cur is not None and cur + step(cur & 0xFFFF, ev[2]) == f:
                for j in seg:
                    out[j][1] = True
            cur, seg = f, []
            out.append([f, True])
            continue
        cur = None if cur is None else cur + step(cur & 0xFFFF, ev[2])
        seg.append(k)
        out.append([cur, False])
    if seg and cur is not None and now32 is not None and cur + step(cur & 0xFFFF, now32 & 0xFFFF) == now32:
        for j in seg:
            out[j][1] = True
    first = next((k for k, (t, _) in enumerate(out) if t is not None), None)
    if first is None and now32 is not None and evs:
        first, out[-1][0] = len(out) - 1, now32 - ((now32 - evs[-1][2]) & 0xFFFF)
    if first is not None:
        for k in range(first - 1, -1, -1):
            out[k][0] = out[k + 1][0] - step(evs[k][2], evs[k + 1][2])
    return [tuple(x) for x in out]


BOOT_EV, BEGIN_EV, K_POWER_ON, BEGIN_IN = 0xD0, 0xC0, 1, 0x01    # RL6449_Project.h AWTO_SYNC_EV_BOOT / _BEGIN, AWTO_SYNC_K_POWER_ON, AWTO_SYNC_BEGIN_IN


def is_start(ev: tuple) -> bool:
    """an episode start (console red row): the boot line, or a BEGIN that is not power-on / a switch inside an unsettled episode"""
    i, a, _, v = ev
    return i == BOOT_EV or (i == BEGIN_EV and a != K_POWER_ON and isinstance(v, int) and v >> 24 != BEGIN_IN)


def fmt_delta(d: int | None) -> str:
    """console time column (fw/osd/console_log.c AwtoPutDelta): 7 cells, "+xxx ms" / "+xx.x s" / "+xxxx s" / "+xxxx h"; None = blank"""
    if d is None:
        return " " * 7
    sg, u = ("-" if d < 0 else "+"), abs(d)
    if u <= 999:
        return f"{sg}{u:3d} ms"
    if u <= 99_999:
        return f"{sg}{u // 1000:2d}.{u // 100 % 10} s"
    return f"{sg}{u // 1000:4d} s" if u <= 9_999_999 else f"{sg}{u // 3_600_000:4d} h"


# Joined rows (fw/osd/console_log.c AWTO_LN_PAIR / AWTO_LN_JOIN_MS): the next line shares the row when the pair is listed and it came within JOIN_MS
JOIN_MS = 3
MON_EV = 0xEA                                            # AWTO_SYNC_EV_MON: a joined monitor line shows its values only
JOIN_PAIRS = {(MON_EV, MON_EV), (0xF5, 0xF6), (0xF7, 0xF8), (0xF8, 0xF9), (0xC7, 0xC8), (0xC9, 0xC7)}
PHASE_EV = 0xC3                                          # AWTO_SYNC_EV_PHASE (#497): a boot phase detail line joins the line after it
MSTEP_EV = 0xE2                                          # #216 AwtoMparts rows (console AWTO_LN_PART): E2 40 -> 43 -> 46 -> 49, 4B -> 4E -> 51; fine tune 24 / 2C / 34 -> +3 -> +6
PART_LEADS = (0x40, 0x43, 0x46, 0x4B, 0x4E, 0x24, 0x27, 0x2C, 0x2F)    # heartbeat rows (not an ADC move, arg 1), FBUF -> MCFG, DVF -> SCALE -> LIMIT, VFREQ -> PCLK (#359)
MON_ADC = 1
MON_OWN = (MON_ADC,)                                     # own row, never joined: ADC move (the cache rate joins the heartbeat, #422)
HOST_EV, HOSTFW_EV = 0xD7, 0xD8                          # AWTO_SYNC_EV_HOST / _HOSTFW
START_WORD = "started"                                  # after an episode start row's text, as the console (#358)
WRAP_TEXT = "relative time reset: counter wrap"          # a delta that is not known for certain (16-bit times only, Dan 2026-11-27)
REAL_W = 13                                              # real-time column: marker + 12 cells
S_PER_DAY = 86400


def joins(a: tuple, b: tuple) -> bool:
    """b (id, arg, ms16, ...) shares a's row"""
    if any(x in MON_OWN for x in ((a[1] if a[0] == MON_EV else None), (b[1] if b[0] == MON_EV else None))):
        return False
    part = a[0] == b[0] == MSTEP_EV and a[1] in PART_LEADS and b[1] == a[1] + 3
    return ((a[0], b[0]) in JOIN_PAIRS or part or a[0] == PHASE_EV) and (b[2] - a[2]) & 0xFFFF <= JOIN_MS


def real_col(t: int | None, ht: dict | None, wall: bool) -> str:
    """console AwtoPutReal: ' ' + host clock HH:MM:SS.mmm (wall: the line's boot has the host sync), else 'u' + uptime
    (fw ms = ms since the MCU reset)"""
    if t is None:
        return " " * REAL_W
    if wall and ht and ht["syncs"]:
        ms = t - ht["fw"] + ht["frac"]
        sec, r = divmod(ms, 1000)
        sod = (sec + ht["epoch"] + ht["ofs"] * 900) % S_PER_DAY
        return f" {sod // 3600:02d}:{sod // 60 % 60:02d}:{sod % 60:02d}.{r:03d}"
    sec = t // 1000
    if sec // 3600 < 100:
        return f"u{sec // 3600:02d}:{sec // 60 % 60:02d}:{sec % 60:02d}.{t % 1000:03d}"
    return f"u{sec // 3600:4d}:{sec // 60 % 60:02d}:{sec % 60:02d}.{t // 100 % 10}"


def con_rows(evs: list, texts: list[str], ts: list, ht: dict | None = None, boots: list | None = None, cur_boot=None, join: bool = True) -> list[dict]:
    """console rows: {i: entry indexes, real, delta, start, wrap (a wrap row goes before), text}. ts = [(fw ms or None, sure)].
    Host clock only for the current boot (boots: per entry boot, cur_boot; else the lines after the newest boot line)."""
    last_boot = max((k for k, e in enumerate(evs) if e[0] == BOOT_EV), default=0)
    out, k = [], 0
    while k < len(evs):
        g = [k]
        while join and g[-1] + 1 < len(evs) and joins(evs[g[-1]], evs[g[-1] + 1]):
            g.append(g[-1] + 1)
        ev, (t, sure) = evs[k], ts[k]
        cur = (boots[k] == cur_boot) if boots is not None else (k >= last_boot)
        st, wrap, d = is_start(ev), False, None
        same_boot = boots is None or (k > 0 and boots[k - 1] == boots[k])
        if st:
            d = (t if t is not None else ev[2]) if ev[0] == BOOT_EV else 0   # boot: since the MCU reset
        elif k > 0 and same_boot:
            tp, sp = ts[k - 1]
            if t is not None and tp is not None and sure and sp:
                d = t - tp
            else:
                wrap = True
        txt = texts[k] + "".join(join_part(evs[j][0], texts[j]) for j in g[1:])
        if evs[g[-1]][0] == HOST_EV and g[-1] + 1 < len(evs) and evs[g[-1] + 1][0] == HOSTFW_EV:
            g.append(g[-1] + 1)                          # as the console (AwtoConLogTail): the D8 fw line on the D7 host time row
            txt += " " + texts[g[-1]]
        out.append({"i": g, "real": real_col(t if sure else None, ht, cur), "delta": d, "start": st, "wrap": wrap, "text": txt})
        k = g[-1] + 1
    return out


def row_lines(rs: list[dict], ts: list | None = None, evs: list | None = None) -> list[str]:
    """rows as text: the console columns, then the raw times [fw ms, ring ms16] of the row's first line"""
    out = []
    for r in rs:
        if r["wrap"]:
            out.append(f"{' ' * REAL_W} {fmt_delta(None)}:-- {WRAP_TEXT} --")
        raw = ""
        if ts is not None and evs is not None:
            t = ts[r["i"][0]][0]
            raw = f"  [fw {'?' if t is None else t} ms, ring {evs[r['i'][0]][2]}]"
        out.append(f"{r['real']} {fmt_delta(r['delta'])}:" + (f"-- {r['text']} {START_WORD} --" if r["start"] else r["text"]) + raw)
    return out


SYS_STATE, SYS_WHY, SYS_REQ, SYS_OUT = 0x15, 0x16, 0x17, 0x18    # #162 step 3 name tables (sync.tsv), read by the sys / sysreq fmts
SYS_MODE, PNL_BY = 0x1A, 0x1B            # #162 s3b: mode text per state (sys, why bit 7), panel requester (pby)
SYS_MS_MAX = 0xFFFFFF
WHY_CODE, WHY_MODE = 0x3F, 0x80          # RL6449_Project.h AWTO_SYS_WHY_CODE / AWTO_SYS_WHY_MODE


def name(rows: list[dict], i: int, a: int) -> str:
    row = next((r for r in rows if r["id"] == i and (r["arg"] is None or r["arg"] == a)), None)
    return row["text"] if row else f"{a:02X}"


PASS_SLOW = 0x96


def pass_names(header: Path | None = None) -> list[str]:
    """AWTO_PSTG_NAMES of RL6449_Project.h: stage names by id, then the line words from AWTO_PSTG_WORD0 (firmware: fw/osd/log_fmt.c tAwtoPassName)"""
    h = header or Path(__file__).resolve().parents[1] / "fw/sdk/Project/Header/RL6449_Project.h"
    txt = h.read_text()
    m = re.search(r"^#define AWTO_PSTG_NAMES\s+(.*)$", txt, re.MULTILINE)
    w = re.search(r"^#define AWTO_PSTG_WORD0\s+(\d+)", txt, re.MULTILINE)
    if not m or not w:
        raise SystemExit(f"AWTO_PSTG_NAMES / AWTO_PSTG_WORD0 not in {h.name}")
    return re.findall(r'"((?:[^"\\]|\\.)*)\\0"', m.group(1)), int(w.group(1))


def pass_value(rows: list[dict], i: int, a: int, v: int) -> str:
    """fmt pass (firmware copy: fw/osd/log_fmt.c AwtoPutPass): 96 slow stage (value = state << 24 | count << 16 | ms), 97 boot passes (state << 24 | ms)"""
    names, w0 = pass_names()
    st, stage, ms = name(rows, SYS_STATE, v >> 24), names[a] if a < w0 else f"{a:02X}", v & 0xFFFF
    if i == PASS_SLOW:
        return f"{names[w0]}{stage}{names[w0 + 1]}{ms}{names[w0 + 2]}{st}{names[w0 + 3]}{(v >> 16) & 0xFF})"
    return f"{names[w0 + 5]}{st}{names[w0 + 4]}{ms}{names[w0 + 2]}{names[w0 + 6]}{stage}"


def sys_value(rows: list[dict], fmt: str, a: int, v: int) -> str:
    """#162 step 3 system machine: transition (arg old << 4 | new, value why << 24 | ms) / request (value who << 8 | outcome)"""
    if fmt == "sys":
        old, why = name(rows, SYS_STATE, a >> 4), v >> 24
        mode = f"; {name(rows, SYS_MODE, a & 0x0F)}" if why & WHY_MODE else ""        # s3b: the SDK mode changed
        return f"in {old} for {v & SYS_MS_MAX}ms->{name(rows, SYS_STATE, a & 0x0F)}:{name(rows, SYS_WHY, why & WHY_CODE)}{mode}"
    return f"{name(rows, SYS_REQ, a)} by {name(rows, SYS_WHY, (v >> 8) & 0xFF)} ({name(rows, SYS_OUT, v & 0xFF)})"


def note_defs(header: Path | None = None) -> dict:
    """host note slot layout from RL6449_Project.h (one source with the firmware): chars, tag / length / text offsets"""
    h = header or ROOT / "fw/sdk/Project/Header/RL6449_Project.h"
    txt = h.read_text()
    out = {}
    for k in ("CHARS", "TAG", "LEN", "TXT"):
        m = re.search(rf"^#define\s+AWTO_NOTE_{k}\s+(\d+)", txt, re.MULTILINE)
        if not m:
            raise SystemExit(f"AWTO_NOTE_{k} not in {h.name}")
        out[k] = int(m.group(1))
    out["SIZE"] = out["TXT"] + out["CHARS"]
    return out


NOTE_DDR = None                          # callable(seq) -> text | None: the DDR note store (docs/note-store.md), set by main() on an image that has it


def note_text(slot: bytes | None, length: int, seq: int, d: dict | None = None) -> str:
    """text of note `seq` from the slot bytes: explicit when a newer note took the slot (tag != seq) or the slot was not read"""
    d = d or note_defs()
    if slot is None:
        return f"text not read ({length} chars)"
    if int.from_bytes(slot[d["TAG"]:d["TAG"] + 2], "big") != seq & 0xFFFF:
        return (NOTE_DDR(seq) if NOTE_DDR else None) or "text overwritten"
    return "".join(chr(c) if 0x20 <= c <= 0x7E else "?" for c in slot[d["TXT"]:d["TXT"] + min(length, d["CHARS"])])


def line(rows: list[dict], ev: tuple, t0: int) -> str:
    i, a, ms, v = ev
    dt = (ms - t0) & 0xFFFF
    head = f"{dt:5d}:"
    row = next((r for r in rows if r["id"] == i and (r["arg"] is None or r["arg"] == a)), None)
    if row is None:
        return head + f"event {i:02X} {a:02X}"
    pre = f"D{a - D0} " if row["port"] else ""
    if row["fmt"] == "ms2":                              # #162 s3b: two values, two % (second ms << 16 | first ms)
        p0, p1, p2 = row["text"].split("%")
        return head + pre + f"{p0}{v & 0xFFFF}ms{p1}{v >> 16}ms{p2}"
    if row["fmt"] == "msn":                              # #359 value = number << 16 | ms: "took 0ms (HPD mask 6)"
        p0, p1, p2 = row["text"].split("%")
        return head + pre + f"{p0}{v & 0xFFFF}ms{p1}{v >> 16}{p2}"
    before, _, after = row["text"].partition("%")
    val = (sync_done(a, v, dt) if row["fmt"] == "sdone" else sync_link(a, v) if row["fmt"] == "slink" else
           v if row["fmt"] == "note" else pass_value(rows, i, a, v) if row["fmt"] == "pass" else sys_value(rows, row["fmt"], a, v) if row["fmt"] in ("sys", "sysreq") else
           name(rows, PNL_BY, v & 0xFF) if row["fmt"] == "pby" else
           name(rows, SYS_STATE, v & 0xFF) if row["fmt"] == "sname" else value(row["fmt"], a, v))     # sname: #95 LED line
    return head + pre + before + val + after


use_colour = sync_classes.use_colour


def row_class(rows: list[dict], ev: tuple) -> str:
    """colour class of a ring entry (the row `line` picks; an unlisted event is normal)"""
    row = next((r for r in rows if r["id"] == ev[0] and (r["arg"] is None or r["arg"] == ev[1])), None)
    return row["cls"] if row else sync_classes.DEFAULT


def paint_lines(h: dict, lines: list[str], rows: list[dict], tty: bool) -> list[str]:
    """one output line per decoded line, same order; class colour only on a TTY (a file or pipe gets the plain text)"""
    evs = h.get("events", [])
    if not tty or len(evs) != len(lines):
        return list(lines)
    classes = sync_classes.load()
    return [sync_classes.paint(ln, row_class(rows, ev), True, classes) for ev, ln in zip(evs, lines)]


DDR_MEM = None                           # the sim's DDR content (fw_sim.DdrPort.mem: unit -> 16 B), for inject_lines
DDR_UNIT = None                          # callable(units) -> 16 B (memory order) | None: the DDR over a debug link or the sim's DDR model (DRAM log, scripts/dram_log.py)
V4_HDR, V4_TAIL, V4_TL = 24, 32, 10     # version 4 header (14 B + gen, boot, pend, lost, head, 32 bit write index, old), tail entries of 10 B (8 B entry + ms bits 31..16)


class Ring(bytes):
    """ring bytes (version 3 layout) + ms32: ring seq -> the entry's 32-bit fw ms (DRAM log images; bytes() drops it);
    entries: [(seq, 8 B entry, ms32)] oldest first when the episode is longer than a seq lap (decode uses them instead of the slots)"""
    def __new__(cls, b, ms32: dict | None = None, entries: list | None = None):
        o = super().__new__(cls, b)
        o.ms32, o.entries = ms32, entries
        return o


# Tail read consistency (#504): a read is good when seq, head and the next line index (wr + pend) are the same before and after it.
# Tries: the boot logs for ~1.1 s (unit 3 2026-12-13, #504) and one tail read takes ~0.3 s: 6 tries cover it; expiry keeps the last read and sets read_ring.torn.
RING_READ_TRIES = 6
RC_TORN = 4                                      # sync_log.py exit code: the ring was still changing after every try


def _tail_key(b: bytes) -> tuple:
    return b[3], b[18], int.from_bytes(b[19:23], "big") + b[16]


def _ring_v4(rd, addr: int, whole: bool = True, ep_abs: int | None = None):
    """DRAM log image (version 4) as the old version 3 ring bytes: the newest N lines from the XDATA tail and the DDR, entry of seq s at slot s % N.
    Lines the DDR cannot give (no reader, stalled, overwritten) stay all 0 = never written; `read_ring.dram_missing` counts them."""
    import dram_log as D
    t0 = time.monotonic()
    for k in range(1, RING_READ_TRIES + 1):
        b = rd(addr, V4_HDR + V4_TAIL * V4_TL)
        if b is None:
            return None
        b = bytes(b)
        h2 = rd(addr, V4_HDR)                                # header again after the tail: the tail chunks and the header are read at different times
        if h2 is None or _tail_key(b) == _tail_key(bytes(h2)):
            read_ring.torn = False
            break
        read_ring.torn = True                                # the firmware pushed lines during the read (#504): slots of newer lines under the older header
    if read_ring.torn:
        read_ring.torn_info = f"{RING_READ_TRIES} tail reads in {time.monotonic() - t0:.1f} s, the firmware kept logging"
    seq, n, wrap, gen, pend, head, wr = b[3], b[12], b[13], b[14], b[16], b[18], int.from_bytes(b[19:23], "big")
    nxt = wr + pend                                          # index of the next line to be made
    n = n if whole else wrap                                 # one episode: all its lines from the DDR (up to wrap - 1; a boot is ~130), not the newest N
    ring = bytearray(HDR + n * EV)
    ring[:HDR] = b[:HDR]
    ring[2], ring[12] = 3, n
    missing, ms32, ents = 0, {}, []
    want = n if whole else min(wrap - 1, (seq - b[4]) % wrap)    # the current episode only: no DDR reads for older lines
    if not whole and ep_abs is not None and 0 < nxt - ep_abs <= D.C["AWTO_DLOG_SLOTS"]:
        want = nxt - ep_abs                                  # g_ulAwtoEpAbs: the episode from its start row, any length (#358)
    for d in range(1, min(want, nxt) + 1):
        a = nxt - d
        if d <= V4_TAIL:
            o = V4_HDR + V4_TL * ((head - d) & (V4_TAIL - 1))
            e = b[o:o + EV]
            m32 = int.from_bytes(b[o + 8:o + 10], "big") << 16 | e[2] << 8 | e[3]
        else:
            ent = D.entry(DDR_UNIT, a, gen) if DDR_UNIT else None
            if ent is None:
                missing += 1
                continue
            e = bytes([ent["id"], ent["arg"], (ent["ms"] >> 8) & 0xFF, ent["ms"] & 0xFF]) + ent["val"].to_bytes(4, "big")
            m32 = ent["ms"]
        s = (seq - d) % wrap
        ents.append((s, bytes(e), m32))
        if d < wrap:
            ring[HDR + EV * (s % n):HDR + EV * (s % n) + EV] = e
            ms32[s] = m32
    read_ring.dram_missing = missing
    return Ring(ring, ms32, ents[::-1] if want >= wrap else None)


def inject_lines(rd, wr, addr: int, evs, ms2: bytes, hi: int = 0) -> None:
    """sim tests: ring lines (id, arg, value) as AwtoSyncPush leaves them, at time ms2 (2 B BE), fw ms bits 31..16 = hi. Version 3: XDATA ring slots.
    Version 4: the XDATA tail and the sim's DDR (DDR_MEM) as a flushed line, so a burst of any size fits (no pending lines)."""
    h = bytes(rd(addr, V4_HDR))
    seq, n, wrap = h[3], h[12], h[13]
    for i, a, v in evs:
        if h[2] != 4:
            wr(addr + HDR + EV * (seq % n), bytes([i, a, *ms2]) + v.to_bytes(4, "big"))
        else:
            gen, boot, pend, head, w = h[14], h[15], h[16], h[18], int.from_bytes(h[19:23], "big")
            assert pend == 0 and DDR_MEM is not None, "inject into a DRAM log image needs a drained tail and the sim DDR"
            wr(addr + V4_HDR + V4_TL * (head % V4_TAIL), bytes([i, a, *ms2]) + v.to_bytes(4, "big") + hi.to_bytes(2, "big"))
            import dram_log as D
            ent = bytes([i, a, *hi.to_bytes(2, "big"), *ms2]) + v.to_bytes(4, "big") + (w & 0xFFFFFF).to_bytes(3, "big") + bytes([gen, boot, 0])
            ent = ent[:15] + bytes([D._sum(ent + b"\0")])
            u = D.C["AWTO_DLOG_UNITS0"] + (w % D.C["AWTO_DLOG_SLOTS"]) * D.C["AWTO_DLOG_ENTRY_UNITS"]
            DDR_MEM[u] = ent
            head, w = (head + 1) & 0xFF, w + 1
            h = h[:18] + bytes([head]) + w.to_bytes(4, "big")
            wr(addr + 18, h[18:23])
        seq = (seq + 1) % wrap
    wr(addr + 3, bytes([seq]))


def read_ring(rd, addr: int, whole: bool = True, ep_abs: int | None = None):
    """the whole ring at addr: header first, then HDR + N x EV (N from the header). rd(addr, n) -> bytes or None.
    Version 4 (DRAM log): the same bytes, older lines from the DDR through DDR_UNIT"""
    h = rd(addr, HDR)
    if h is None:
        return None
    h = bytes(h)
    if h[:2] != b"SY":
        return h
    if h[2] == 4:
        return _ring_v4(rd, addr, whole, ep_abs)
    return rd(addr, HDR + h[12] * EV)


read_ring.dram_missing = 0
read_ring.torn = False
read_ring.torn_info = ""


def decode(raw: bytes, rows: list[dict], whole: bool = False, note: bytes | None = None, ms32: dict | None = None):
    """whole=True: every entry still in the ring (all episodes), times relative to the current episode's t0.
    ms32: ring seq -> 32-bit fw ms (DRAM log), default the Ring's own (bytes(raw) drops it: pass it on)"""
    h = {"magic": raw[0:2], "version": raw[2], "seq": raw[3], "ep_seq": raw[4], "kind": raw[5], "port": raw[6],
             "t0": raw[7] << 8 | raw[8], "done": raw[9], "open_req": raw[10]}
    if h["magic"] != b"SY":
        return h, []
    n_, wrap = raw[12], raw[13]
    n = n_ if whole else (h["seq"] - h["ep_seq"]) % wrap
    lost = max(0, n - n_)
    evs, seqs, raws = [], [], []
    big = getattr(raw, "entries", None) if not whole else None     # an episode longer than a seq lap, from the DDR
    if big:
        lost, n, n_ = 0, len(big), len(big)                         # seqs repeat past a lap: h["ms32"] by position
    for k in range(min(n, n_)):
        s = (h["seq"] - min(n, n_) + k) % wrap
        e = raw[HDR + EV * (s % n_):HDR + EV * (s % n_) + EV] if not big else big[k][1]
        if whole and e[0] == 0:
            continue                                     # never written (a young ring)
        seqs.append(s)                                   # ring seq + raw bytes per decoded line: the unit log saver (unit_log.py) dedupes on them
        raws.append(bytes(e))
        v = int.from_bytes(e[4:8], "big")
        evs.append((e[0], e[1], e[2] << 8 | e[3], note_text(note, e[1], v) if e[0] == NOTE_EV else v))   # #273: text via the slot
    h["lost"] = lost
    h["n"], h["wrap"] = raw[12], wrap
    h["events"], h["seqs"], h["raws"] = evs, seqs, raws
    m = ms32 if ms32 is not None else getattr(raw, "ms32", None)
    h["ms32"] = [x[2] for x in big] if big else ([m.get(s) for s in seqs] if m is not None else None)
    return h, [line(rows, ev, h["t0"]) for ev in evs]


def snapshot(h: dict, lines: list[str], ht: dict | None, t2: int | None, serial: str | None = None) -> dict:
    """machine form of one ring read (decode(..., whole=True)): per entry ring seq, raw bytes, decoded line, host time when synced"""
    evs = h.get("events", [])
    now32 = fw_now(ht, t2) if ht and t2 is not None else None
    ts = unwrap(evs, now32, h.get("ms32")) if (now32 is not None or h.get("ms32")) else [(None, False)] * len(evs)
    read_at = T2_READ_AT or dt.datetime.now().astimezone()
    synced = bool(ht and ht["syncs"])
    last_boot = max((k for k, e in enumerate(evs) if e[0] == BOOT_EV), default=0)
    ents = []
    for k, (s, r, ln, ev, (t, sure)) in enumerate(zip(h["seqs"], h["raws"], lines, evs, ts)):
        cur = k >= last_boot                             # older lines are another boot's: its fw clock, not this sync's / now's
        # poll join (#284): host time of the read minus the fw ms elapsed since the entry; exact to the read latency, needs no host sync
        poll = None if t is None or now32 is None or not cur else (read_at - dt.timedelta(milliseconds=now32 - t)).isoformat(timespec="milliseconds")
        ents.append({"seq": s, "raw": r.hex(), "text": ln, "id": ev[0], "fw": t, "poll_wall": poll,
                     "val": int.from_bytes(r[4:8], "big"), "wall": host_time(ht, t) if synced and cur and t is not None else None, "sure": bool(sure)})
    return {"serial": serial, "read": read_at.isoformat(timespec="milliseconds"), "fw_now": now32, "seq": h["seq"], "n": h["n"],
            "wrap": h["wrap"], "ep_seq": h["ep_seq"], "kind": KINDS.get(h["kind"], h["kind"]), "lost": h.get("lost", 0), "entries": ents}


def stamp(h: dict, lines: list[str], ht: dict | None, t2: int | None) -> list[str]:
    """#157: each line prefixed with its host ISO time, '~' = not sure (no sync yet: unchanged); 31 blanks = no time known"""
    if not ht or not ht["syncs"] or t2 is None:
        return lines
    ts = unwrap(h.get("events", []), fw_now(ht, t2), h.get("ms32"))
    return [(host_time(ht, t) + ("~ " if not sure else "  ") if t is not None else " " * 31) + ln for (t, sure), ln in zip(ts, lines)]


def ring_rows(h: dict, lines: list[str], ht: dict | None, t2: int | None, join: bool = True, rows: list[dict] | None = None) -> list[tuple[str, str]]:
    """decoded ring as the console shows it (con_rows / row_lines): real time, +delta, joined groups, wrap rows; raw times last.
    -> [(plain, painted)]: painted = class colour of the row's first line on a TTY (rows = sync.tsv rows), else plain"""
    evs = h.get("events", [])
    ts = unwrap(evs, fw_now(ht, t2) if ht and t2 is not None else None, h.get("ms32"))
    rs = con_rows(evs, [ln.split(":", 1)[1] for ln in lines], ts, ht, join=join)
    out, classes = [], (sync_classes.load() if rows is not None and sync_classes.use_colour() else None)
    for r in rs:
        for ln in row_lines([r], ts, evs):
            cls = "error" if (r["wrap"] and WRAP_TEXT in ln) or r["start"] else row_class(rows, evs[r["i"][0]]) if rows is not None else None
            out.append((ln, sync_classes.paint(ln, cls, True, classes) if classes else ln))
    return out


# ---- printed rows back (#468): the one reader of saved / captured synclog text (ontime_matrix, sync_bench, --stages) ----------
ANSI = re.compile(r"\x1b\[[0-9;]*m")
# optional log stamp, then row_lines' columns: real (13), delta (7), ':', text, raw times [fw ms, ring ms16]
TEXT_ROW = re.compile(r"^(?:\S+)?\s*?(?P<real>[ u][\d:. -]{12}) (?P<delta>[-+][ \d.]{3,4} (?:ms|s|h)| {7}):(?P<text>.*?)"
                      r"(?:  \[fw (?P<fw>-?\d+|\?) ms, ring \d+\])?$")
START_TAIL = f" {START_WORD} --"


def text_rows(text: str) -> list[dict]:
    """rows of printed sync log text (dev.py synclog output, a saved log): {real, fw (None = not known), start, text};
    a start row's text without its '-- ' / ' started --'; other lines (host time, dev.py, i2cbus) skipped"""
    out = []
    for ln in text.splitlines():
        m = TEXT_ROW.match(ANSI.sub("", ln))
        if not m:
            continue
        t = m["text"]
        st = t.startswith("-- ") and t.endswith(START_TAIL)
        out.append({"real": m["real"].strip(), "fw": None if m["fw"] in (None, "?") else int(m["fw"]), "start": st,
                    "text": t[3:-len(START_TAIL)] if st else t})
    return out


def episodes(rows: list[dict]) -> list[list[dict]]:
    """rows split at start rows (boot / episode begin); rows before the first start row are a group of their own"""
    out: list[list[dict]] = []
    for r in rows:
        if r["start"] or not out:
            out.append([])
        out[-1].append(r)
    return out


T2_START = re.compile(r"^MCU init:crystal clock, Timer2 1ms tick running (\d+)ms after the reset")    # sync.tsv D2 01: the Timer2 start, this many ms after the reset


def is_boot(ep: list[dict]) -> bool:
    return bool(ep) and ep[0]["start"] and ep[0]["text"].startswith("boot:")


def ep_ms(ep: list[dict]) -> list[int | None]:
    """ms from the episode start per row: a boot's from the MCU reset (fw ms is that already), else from the start row"""
    base = 0 if is_boot(ep) else -ep[0]["fw"] if ep and ep[0]["fw"] is not None else None
    return [None if r["fw"] is None or base is None else r["fw"] + base for r in ep]


# Boot stages (--stages): name, text pattern of the row that ends it (sync.tsv), group 1 = its own ms (None: the row has none)
STAGE_ROWS = (
    ("INITIAL", r"^system:in INITIAL for (\d+)ms->"),
    ("scan", r"^scan ok:D\d, (\d+)ms"),
    ("measure", r"^stage:measure took (\d+)ms"),
    ("display setting", r"^stage:display setting took (\d+)ms"),
    ("colour", r"^stage:colour set-up took (\d+)ms"),
    ("backlight on", r"^panel:backlight on\b(?:.*?(\d+)ms after power-up)?"),
    ("stream on", r"^panel:in \S+ for (\d+)ms->VIDEO:.*stream on"),
    ("TMDS stable", r"^D\d TMDS clock stable"),                          # HDMI boots only (sync.tsv FA 13); no own length
    ("console closed", r"^console .*closed .*after the picture came"),    # E0 0C/0D/0E: at = hold end, took = hold length (#501)
)
OPTIONAL_STAGES = ("TMDS stable", "console closed")                       # not in every boot: a row only when some boot has it
# a lost INITIAL line (#503): SEARCH starts when INITIAL ends, so "in SEARCH for Nms->" at T puts the INITIAL end at T - N
INITIAL_END_FROM_SEARCH = r"^system:in SEARCH for (\d+)ms->"
HPD_HIGH, DP_TRAINED = r"^HPD: .*\bD(\d) high", r"^DP link trained:D{}\b"
PICTURE = r"^system:in .* for \d+ms->ACTIVE:"
STAGE_ORDER = ("pre-Timer2", "INITIAL", "HPD -> link trained", "scan", "measure", "display setting", "colour", "ACTIVE wait tail",
               "backlight on", "stream on", "picture (ACTIVE)")
TABLE_ORDER = (*STAGE_ORDER[:-1], "TMDS stable", STAGE_ORDER[-1], "console closed")


def boot_stages(ep: list[dict]) -> dict:
    """one boot episode -> {stage: (at, took)}: at = ms from the MCU reset when the stage ended, took = its own length;
    first row of each kind; a stage without its row is left out. Empty without the Timer2 start line (no reset time)."""
    t = ep_ms(ep)
    base = next((int(m[1]) for r in ep if (m := T2_START.match(r["text"]))), None)
    if base is None:
        return {}

    def find(pat: str, k0: int = 0):
        return next(((k, m) for k in range(k0, len(ep)) if t[k] is not None and (m := re.search(pat, ep[k]["text"]))), (None, None))

    out = {"pre-Timer2": (base, base)}
    for name, pat in STAGE_ROWS:
        k, m = find(pat)
        if k is not None:
            out[name] = (t[k], int(m[1]) if m.lastindex and m[1] else None)
    if "INITIAL" not in out:                             # line lost (#503): keep every other stage, derive the end from the SEARCH row
        k, m = find(INITIAL_END_FROM_SEARCH)
        if k is not None:
            out["INITIAL"] = (t[k] - int(m[1]), None)
        out["_lost"] = ["INITIAL"] if k is None else ["INITIAL (end derived from the SEARCH row, length unknown)"]
    for k1 in range(len(ep)):                            # a pins row lists several ports: the first one with a later DP trained row
        for port in re.findall(r"\bD(\d) high", ep[k1]["text"]) if re.match(r"^HPD: ", ep[k1]["text"]) and t[k1] is not None else []:
            k2, _ = find(DP_TRAINED.format(port), k1)
            if k2 is not None and "HPD -> link trained" not in out:
                out["HPD -> link trained"] = (t[k2], t[k2] - t[k1])
    k, _ = find(PICTURE)
    if k is not None:
        out["picture (ACTIVE)"] = (t[k], t[k])
        if "console closed" in out:                      # hold length = close row - picture row (its own text states only the limit)
            out["console closed"] = (out["console closed"][0], out["console closed"][0] - t[k])
        prev = [t[j] for j in range(k) if t[j] is not None and re.match(r"^stage:", ep[j]["text"])]
        if prev:                                         # the ACTIVE wait line is gone (#497): last stage row -> ACTIVE
            out["ACTIVE wait tail"] = (t[k], t[k] - prev[-1])
    return out


def log_boots(text: str) -> list[list[dict]]:
    """boot episodes of a log; the same boot read twice (one row list a prefix of the other) counts once, the longer read kept"""
    out: list[list[dict]] = []
    for ep in (e for e in episodes(text_rows(text)) if is_boot(e)):
        key = [(r["fw"], r["text"]) for r in ep]
        same = next((i for i, o in enumerate(out) if [(r["fw"], r["text"]) for r in o][:len(key)] == key[:len(o)]), None)
        if same is None:
            out.append(ep)
        elif len(ep) > len(out[same]):
            out[same] = ep
    return out


HOLD_SET = re.compile(r"^boot after a flash.*console held (\d+)s after the picture")      # sync.tsv CA 02
HOLD_CLOSED = re.compile(r"^console .*closed ")                                              # sync.tsv E0 0A..0F


def hold_wait_s(text: str) -> float | None:
    """#501: seconds until the newest boot's post-flash console hold closes, by the newest row's fw ms; None = no hold set, or its close
    row is already in the text (nothing to wait for)"""
    ep = next((e for e in reversed(episodes(text_rows(text))) if is_boot(e)), None)
    if not ep:
        return None
    hold = next((int(m[1]) for r in ep if (m := HOLD_SET.match(r["text"]))), None)
    pic = next((r["fw"] for r in ep if r["fw"] is not None and re.match(PICTURE, r["text"])), None)
    now = max((r["fw"] for r in ep if r["fw"] is not None), default=None)
    if hold is None or pic is None or now is None or any(HOLD_CLOSED.match(r["text"]) for r in ep):
        return None
    return max(0.0, pic / 1000 + hold - now / 1000)


def _num(x) -> str:
    return "-" if x is None else f"{x:g}" if isinstance(x, float) else str(x)


def stages_table(boots: list[list[dict]]) -> list[str]:
    """one table: a row per stage, took per boot (column = the boot row's real time), median / min / max of took, median at"""
    import statistics
    st = [boot_stages(b) for b in boots]
    heads = [b[0]["real"].split(".")[0] or f"boot {k + 1}" for k, b in enumerate(boots)]
    w = max([9, *map(len, heads)])
    out = [f"boot stages, ms: at = stage end from the MCU reset (median), took per boot (column = boot time), then over {len(boots)} boot(s)",
           f"{'stage':<20}{'at':>6}  " + "".join(f"{h:>{w}}" for h in heads) + f"{'median':>8}{'min':>6}{'max':>6}"]
    for name in TABLE_ORDER:
        if name in OPTIONAL_STAGES and not any(name in s for s in st):
            continue
        took = [s[name][1] if name in s else None for s in st]
        at = [s[name][0] for s in st if name in s and s[name][0] is not None]
        have = [x for x in took if x is not None]
        stat = [statistics.median(have), min(have), max(have)] if have else [None] * 3
        out.append(f"{name:<20}{_num(statistics.median(at) if at else None):>6}  " + "".join(f"{_num(x):>{w}}" for x in took)
                   + f"{_num(stat[0]):>8}{_num(stat[1]):>6}{_num(stat[2]):>6}")
    for h, s in zip(heads, st):
        out += [f"line lost, boot {h}: {x}" for x in s.get("_lost", [])]
    return out


def read_note(io, map_path: Path) -> bytes | None:
    """the host note text slot over 0x35; None on an image without #273 or a failed read"""
    import dbg_xdata as X
    if " _g_aucAwtoNote " not in map_path.read_text(errors="replace"):
        return None
    b = X.read_blocks(io, sym(map_path, "g_aucAwtoNote"), note_defs()["SIZE"])
    return None if b is None else bytes(b)


def read_ht(io, map_path: Path):
    """(ht dict, usT2Isr read after it) over 0x35; (None, None) on an image without #157"""
    import dbg_xdata as X
    mt = map_path.read_text(errors="replace")
    if " _g_stAwtoHt " not in mt:
        return None, None
    b = X.read_blocks(io, sym(map_path, "g_stAwtoHt"), HT_SIZE)
    d = X.read_blocks(io, 0xF6D0, DIAG_T2 + 2)           # diag block: fixed address (RL6449_Project.h)
    if b is None or d is None:
        return None, None
    global T2_READ_AT
    T2_READ_AT = dt.datetime.now().astimezone()          # host time right after the fw clock read: the join point of the poll
    return ht_decode(bytes(b)), int.from_bytes(bytes(d[DIAG_T2:DIAG_T2 + 2]), "big")


def ht_line(ht: dict | None, t2: int | None) -> str:
    if ht is None:
        return "host time: image without #157 (or read failed)"
    if not ht["syncs"]:
        return "host time: no sync since boot (scripts/host_time.py)"
    now = fw_now(ht, t2)
    return (f"host time: {ht['syncs']} sync(s), last at fw {ht['fw']} ms = {iso(ht['epoch'] + ht['frac'] / 1000, ht['ofs'], True)}, "
            f"drift then {ht['drift']:+d} ms; fw now {now} ms = {host_time(ht, now)} (sync age {(now - ht['fw']) / 1000:.1f} s)")


def pin_line(raw8: bytes, rows: list[dict]) -> str | None:
    """#150: the pinned boot-reason entry (g_stAwtoSyncPin, 8 B, ring entry layout), time as stored (ms since reset)"""
    if not raw8 or len(raw8) < EV or raw8[0] == 0:
        return None
    return line(rows, (raw8[0], raw8[1], raw8[2] << 8 | raw8[3], int.from_bytes(raw8[4:8], "big")), 0)


def sym(map_path: Path, name: str) -> int:
    m = re.search(rf"^(?:D:\s+|\s+)([0-9A-Fa-f]{{8}})\s+_{name}\b", map_path.read_text(errors="replace"), re.MULTILINE)
    if not m:
        raise SystemExit(f"{name} not in {map_path}: image without the #139 sync log")
    return int(m.group(1), 16) & 0xFFFF


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bus", type=int, nargs="?")
    ap.add_argument("--map", type=Path)
    ap.add_argument("--stages", nargs="?", const=True, metavar="LOG",
                    help="boot stages table (reset-relative, median / min / max over the boots): of a saved log (no unit), or alone after a live read")
    ap.add_argument("--check-times", metavar="LOG", help="saved log: fail when a stated duration disagrees with the stamps of its lines (#494, scripts/sync_time_check.py)")
    ap.add_argument("--save", type=Path, metavar="FILE", help="live read: the printed rows also written to FILE (plain, for --stages FILE)")
    ap.add_argument("--tsv", type=Path)
    ap.add_argument("--serial", help="EDID serial the bus must belong to (i2cbus.require_unit)")
    ap.add_argument("--whole", action="store_true", help="every entry still in the ring (all episodes), times vs the current episode")
    ap.add_argument("--json", action="store_true", help="one 'SYNCJSON {...}' line with every entry (ring seq, raw bytes, text, host time) for scripts/unit_log.py")
    ap.add_argument("--dram", action="store_true", help="DRAM log image: the history from the DDR ring (all boots), per boot ms since reset (scripts/dram_log.py)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--last", type=int, help="with --dram: the newest K entries (default 64)")
    g.add_argument("--all", action="store_true", help="with --dram: every entry in the DDR ring (77.7 entries/s over the debug link, unit 3 2026-11-27)")
    g.add_argument("--boot", type=int, help="with --dram: only the entries of this boot counter value")
    g.add_argument("--since", type=int, help="with --dram: the entries with absolute index >= N (the unit log saver)")
    ap.add_argument("--count", type=int, help="with --dram --since N: K entries from N on (a page of the history)")
    ap.add_argument("--since-gen", type=int, help="with --dram --since N: the DDR log generation N belongs to; another one restarts at its oldest entry")
    a = ap.parse_args()
    if a.check_times:
        import sync_time_check
        sys.argv = ["sync_time_check.py", a.check_times]
        return sync_time_check.main()
    if isinstance(a.stages, str):                        # offline: a saved log, no unit
        boots = log_boots(Path(a.stages).read_text(errors="replace"))
        if not boots:
            log(f"stages: no boot episode in {a.stages}")
            return 1
        for ln in stages_table(boots):
            log(ln)
        return 0
    if a.bus is None or a.map is None:
        ap.error("BUS and --map are needed for a live read (only --stages LOG works without a unit)")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import dbg_xdata as X
    import i2cbus
    import rtd_i2c_bridge as B
    if a.serial:
        i2cbus.require_unit(a.bus, a.serial)
    rows = load_rows(a.tsv or tsv_for(a.map))
    io = B.Real(a.bus, allow_write=True, regread=True)
    global DDR_UNIT, NOTE_DDR
    dram_img = " _AwtoDlFlush " in a.map.read_text(errors="replace")
    stats: dict = {}
    if dram_img:                                         # DRAM log image: older ring lines and the whole history are in the DDR
        import ddr_frame_test as T
        import ddr_note_read as DN
        import dram_log as D
        dbg = T.Dbg.__new__(T.Dbg)
        dbg.io, dbg.bus, dbg.n_tx = io, None, 0
        DDR_UNIT = D.ddr_reader(dbg, DN.regs(), stats)
    if a.dram and not dram_img:
        io.close()
        log("sync: --dram needs an image with the DRAM log (_AWTO_DRAM_LOG=_ON)")
        return 3
    if a.dram:
        import ddr_note_read as DN2
        notes: dict = {}
        NOTE_DDR = lambda seq: notes.setdefault(seq, DN2.text_of(io, seq))      # note text from the DDR note store, as the ring path
        sys.modules.setdefault("sync_log", sys.modules[__name__])                # run as a script: dram_log's `import sync_log` must see this copy
        ht, t2 = read_ht(io, a.map)
        read_at = T2_READ_AT or dt.datetime.now().astimezone()
        xh = X.read_blocks(io, sym(a.map, "g_stAwtoSync"), V4_HDR)
        wr = int.from_bytes(bytes(xh[19:23]), "big") if xh else None
        snap = D.snapshot(DDR_UNIT, rows, None if a.all or a.boot is not None else (a.last or 64), a.boot, a.serial,
                          fw_now(ht, t2) if ht and t2 is not None else None, read_at, a.since, wr, a.count,
                          lambda k, n: log(f"dram log: {k} of {n} entries read"), a.since_gen)      # progress: a reader's stall guard
        io.close()
        for ln in D.report(snap):
            log(ln)
        if a.json:
            print("SYNCJSON " + json.dumps({"dram": True, **snap}), flush=True)     # also an error: the saver keeps its cursor, no ring fallback
        if snap["status"] == "error":
            return 2
        if a.json:
            return 0
        log(f"dram log: gen {snap['gen']} boot {snap['boot']} next index {snap['next']} (wraps {snap['next'] // snap['slots']}), {len(snap['entries'])} entries, "
            f"{stats.get('bursts', 0)} DDR bursts in {stats.get('s', 0):.1f} s")
        for ln in D.con_lines(rows, snap["entries"], snap["boot"], ht):
            log(ln)
        return 0
    ep_abs = None
    if dram_img and " _g_ulAwtoEpAbs " in a.map.read_text(errors="replace"):          # the episode's start row index (#358): read it whole
        b = X.read_blocks(io, sym(a.map, "g_ulAwtoEpAbs"), 4)
        ep_abs = int.from_bytes(bytes(b), "big") if b is not None else None
    raw = read_ring(lambda ad, n: X.read_blocks(io, ad, n), sym(a.map, "g_stAwtoSync"), a.whole, ep_abs)
    ht, t2 = read_ht(io, a.map) if raw is not None else (None, None)
    note = read_note(io, a.map) if raw is not None else None
    if raw is not None and " _AwtoDdrNoteWrite " in a.map.read_text(errors="replace"):
        import ddr_note_read as DN
        cache: dict = {}
        NOTE_DDR = lambda seq: cache.setdefault(seq, DN.text_of(io, seq))
    try:
        h, lines = (decode(raw if isinstance(raw, Ring) else bytes(raw), rows, a.whole, note, getattr(raw, "ms32", None))
                    if raw is not None else (None, []))      # a Ring keeps ms32 + the long-episode entries
    finally:
        io.close()
    if raw is None:
        log("sync: read over 0x35 failed")
        return 1
    if h["magic"] != b"SY":                              # #158: wrong map (not the running image) reads another address
        import flash_registry
        img = (flash_registry.current(a.serial).get("tag") or "?") if a.serial else "? (pass --serial)"
        log(f"sync: header {bytes(raw[:HDR]).hex(' ')} has no 'SY' magic at {a.map.name}'s g_stAwtoSync: the map is not the "
            f"running image's? flash-state image {img}")
        return 2
    torn = read_ring.torn
    if torn:
        log(f"sync: ring changed during the read ({read_ring.torn_info}): rows may be out of order or missing, read again (#504)")
    if a.json:
        if torn:
            return RC_TORN                                   # the saver keeps its cursor and reads again
        print("SYNCJSON " + json.dumps(snapshot(h, lines, ht, t2, a.serial)), flush=True)
        return 0
    log(ht_line(ht, t2))
    log(f"sync episode: {KINDS.get(h['kind'], h['kind'])}, {len(lines)} lines" + (f", {h['lost']} older lines overwritten" if h.get("lost") else "")
        + ("; the boot and earlier episodes: --whole / --dram" if h["kind"] != K_POWER_ON and not a.whole else ""))
    printed = []
    for ln, pl in ring_rows(h, lines, ht, t2, rows=rows):
        log("  " + ln, "  " + pl)                         # as the console: real time, +delta, text; raw times last
        printed.append("  " + ln)
    if a.save:
        a.save.parent.mkdir(parents=True, exist_ok=True)
        a.save.write_text(f"{ht_line(ht, t2)}\n" + "\n".join(printed) + "\n")
    if a.stages:
        boots = log_boots("\n".join(printed))
        for ln in stages_table(boots) if boots else ["stages: no boot episode in this read (--whole: every episode in the ring)"]:
            log(ln)
    return RC_TORN if torn else 0                            # the rows are printed / saved either way; the caller reads again


if __name__ == "__main__":
    sys.exit(main())
