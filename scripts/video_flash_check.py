#!/usr/bin/env python3
"""Flash-over-video stage 2 (awto-ddc#403): show a stage-1 encoded frame on the unit, read a sample back from DDR, decode it on the host.

usage: ./dev.py video-flash [--unit N] fw [--image BIN] [--sectors 1,2,3|all]   stage 3: the unit's own pre-validate of the frozen frame (test cmd 0x12, writes nothing)
       ./dev.py video-flash [--unit N] write --sector 0xF8000 [--isp-verify]         stage 4: test pattern frame, the unit writes its scratch sector (test cmd 0x13);
                                                                                    --isp-verify: an extra ISP read-back (isp-read) + compare; host displays woken first
       ./dev.py video-flash [--unit N] isp-read --sector 0xF8000 [--expect blank|pattern]   ISP read of one sector + compare (MCU halted, scaler reset after)
       ./dev.py video-flash [--unit N] write --engine                                same with the bank-14 engine (EA = 0, test cmd 0x15)
       ./dev.py video-flash [--unit N] image                                          stage 7: the unit rewrites its running image (banks 0-13, boot_last) from the frame
       ./dev.py video-flash [--unit N] image --image NEW.bin --changed-from RUNNING.bin [--isp-verify]  install NEW: only its sectors that differ (bank 14 first
                                                                                    by `flash --banks 14`); --isp-verify: ISP read of the last sector written
       ./dev.py video-flash [--unit N] send [--image BIN] [--sectors 45,108,138] [--cap-s S]   hardware: frame on screen, freeze, read, restore
       ./dev.py video-flash check [READS.json]                                                  offline: decode + compare a saved read set
- No flash write, no firmware change: flash-frame mode 0x19 (frame buffer, rotation off) + firmware freeze 0x1A of both chips on one frame
  (images with g_stAwtoFrz, #418; older: 0x0C + host P5_27 / P45_27 writes), the host window, MCU_DC reads (ddr_capture_check).
- Frame = incremental sector list of IMAGE (default: the unit's flashed image), 7 copies, 16 levels, filler everywhere else.
- Read plan, port B first (a timeout falls back to port A for that burst, no retries): copy 0 = ladder + every record, copy 1 = ladder + header record,
  then port A ladder of copy 0. Reads stop at the screen cap; marker = ladder + sync of copy 0 seen after the window starts.
- Decode = video_flash_decode (ports b,a; one read per burst); pass = every record CRC, every sector CRC, sectors byte-identical to IMAGE.
Log: ./tmp/logs/video_flash_check.log ; reads: ./tmp/logs/video_flash_check.reads.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_log as SL
import video_flash_decode as D
import video_flash_encode as E
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/video_flash_check.log"
READS = ROOT / "tmp/logs/video_flash_check.reads.json"
HOST_LOG = ROOT / "tmp/logs/host_pattern.log"
DRAW_WAIT_S = 1.5                        # first draw of the host window: 0.2-0.35 s measured idle, x4; expiry is logged and the run goes on
LAND_S = 0.25                            # draw -> frame in DDR: ~2 frames (data-channels.md) = 33 ms, x7 at 60 Hz
SECTORS_DEFAULT = (45, 108, 138)         # sparse sectors of the main image: 1 + 1 + 2 non-blank pages = 4 page records
SCREEN_CAP_S = 4.5                       # Dan's 5 s hard cap for a visible test minus margin (short-visible-tests)
READ_STOP_MARGIN_S = 0.3                 # last read starts this long before the cap: finish() needs ~0.2 s to restore
SESSION = 0x403
BURST_TRIES = 8                          # Dan, #403 Q2 (2026-12-02): re-reads per spot before the port is given up
BURST_S = 0.36                           # measured 0.355 s per MCU_DC read over NVIDIA I2C-over-AUX (2026-12-02, two runs)
ORIENT_S = 3.5                           # orientation detection: 8 reads x 0.36 s + slack
PRE_READ_S = 0.9                         # window start -> freeze, measured
HOLD_MARGIN_COPY_S = 10.0                # whole copy 0: room for port B timeouts / retries (each 50 ms, up to 8 per burst)
HOLD_MARGIN_S = 1.0                      # slack after the last planned read (room for 2 port A bursts)
HEAD_BURSTS = 7                          # 112 symbols = sync + tag + first payload bytes of header record 0
FILLER_SEED = 1
PANEL_WIN = (0, 0, 3840, 200)            # --regs: DCR window, top 200 panel rows (differs between the frame and its 180-degree turn)
PANEL_TH1, PANEL_TH2 = 512, 768          # DCR thresholds (10 bit): mid grey, 3/4
DCR_READY_S = 1.0                        # DCR ready poll: 2 frames (33 ms) but one register read is ~65 ms over NVIDIA (3 messages x 20 ms pause, #406); ~15 polls


TC_MEM_FLASH, TC_FLASH_FREEZE = 0x19, 0x1A     # RL6449_Project.h AWTO_TC_MEM_FLASH / AWTO_TC_FLASH_FREEZE (#418)
FRZ_OK, FRZ_BOTH = 1, 3                        # AWTO_FRZ_ST_OK; g_stAwtoFrz.ucHeld = cap_frz_on M1 | M2 << 1
FRZ_BYTES = 5                                  # StAwtoFrz: seq, state, try, held, frames
FRZ_ST = {0: "no result", 1: "same frame", 2: "a frame start split the M1 / M2 writes on every try", 3: "refused: not in frame-buffer mode",
          4: "no input frame start (IVS timeout)"}
FRZ_WAIT_S = 0.5                         # firmware freeze: <= (3 tries + 4 held polls) x 16.7 ms (IVS at 60 Hz) = 117 ms, one struct read ~60 ms
                                         # over NVIDIA (#406): ~6 polls; expiry raises (capture state unknown)
MODE_WAIT_S = 2.5                        # test cmd -> FRC display on (P5_AC 0x01): SELECT_LIMIT_S of mem_mode.py; expiry is logged
P5_AC_FRAME = 0x01                       # DISP_M1_DISP_CTRL1: disp_disp_en, disp_src_sel 00 (from capture) = frame buffer
CAP_ROT = (0x0549, 0x4549)               # regdb CAP_M1_ROTATION / CAP_M2_ROTATION (bit 0 rotation_cw180_en)
CAP_STATUS = (0x052A, 0x452A)            # regdb CAP_M1_STATUS / CAP_M2_STATUS (bit 5 cap_frz_on)
DIAG_HOLD = 0xF6FF                       # diag block + 0x2F: hold byte (docs/diag-block.md)


class Capture:
    """Frame mode + freeze for the running image (#418). An image whose map has g_stAwtoFrz: flash-frame mode (test cmd 0x19: frame buffer,
    rotation off whatever the user's Rotate), firmware freeze of both chips after one IVS (0x1A), frame drawn unmirrored, both ports
    plain. Older images: 0x0C + host P5_27 / P45_27 writes (frames apart over NVIDIA), Rotate 180 frame, orientation per chip (#405)."""

    def __init__(self, map_path: str | None):
        self.addr = None
        if map_path:
            try:
                self.addr = SL.sym(Path(map_path), "g_stAwtoFrz")
            except SystemExit:
                pass
        self.flash = self.addr is not None
        say(f"capture: {'flash-frame mode 0x19 + firmware freeze 0x1A' if self.flash else 'legacy 0x0C + host freeze (image without g_stAwtoFrz)'}")

    def frame(self, lv: np.ndarray) -> np.ndarray:
        return E.frame_from_levels(lv, rotate180=not self.flash)

    def mode(self, d, FT) -> None:
        if not self.flash:
            FT.frame_mode(d.io)
            return
        FT.cmd(d.io, TC_MEM_FLASH)
        t = time.monotonic()
        while time.monotonic() - t < MODE_WAIT_S and FT.prd(d.io, FT.P5_AC) != P5_AC_FRAME:
            pass
        v = FT.prd(d.io, FT.P5_AC)
        say(f"flash-frame mode: P5_AC {v:02x} after {time.monotonic() - t:.2f} s ({'frame buffer' if v == P5_AC_FRAME else 'NOT frame buffer'}), "
            f"CAP_M1_ROTATION {FT.prd(d.io, CAP_ROT[0]):02x} CAP_M2_ROTATION {FT.prd(d.io, CAP_ROT[1]):02x}")

    def freeze(self, d, FT) -> None:
        if not self.flash:
            FT.freeze(d.io, True)
            return
        seq0 = d.block(self.addr, FRZ_BYTES)[0]
        FT.cmd(d.io, TC_FLASH_FREEZE)
        t = time.monotonic()
        r = d.block(self.addr, FRZ_BYTES)
        while r[0] == seq0 and time.monotonic() - t < FRZ_WAIT_S:
            r = d.block(self.addr, FRZ_BYTES)
        st, tr, held, fr = r[1], r[2], r[3], r[4]
        say(f"firmware freeze: {FRZ_ST.get(st, st) if r[0] != seq0 else 'no result in ' + str(FRZ_WAIT_S) + ' s'}, try {tr}; "
            f"cap_frz_on M1 {held & 1} M2 {held >> 1 & 1} after {fr} frame start(s)")
        if r[0] == seq0 or st != FRZ_OK:
            raise RuntimeError(f"firmware freeze not on one frame on both chips: {list(r)}")
        if held != FRZ_BOTH:                     # #418: the firmware's status read came too early on 31dedf36; the host reads it again
            v = [FT.prd(d.io, a) for a in CAP_STATUS]
            say(f"cap_frz_on read by the host {time.monotonic() - t:.2f} s after the request: M1 {v[0] >> 5 & 1} M2 {v[1] >> 5 & 1} "
                f"(CAP_M1_STATUS {v[0]:02x} CAP_M2_STATUS {v[1]:02x})")

    def release(self, d, FT, proc=None, t_on: float | None = None) -> None:
        """Window closed (proc), then both chips unfrozen and the user's rotation / SDK memory choice back (0x0D; the firmware unfreezes M1 + M2 together)."""
        if not self.flash:
            if proc is not None:
                FT.finish(d, proc, t_on, clear=False)
            else:
                FT.freeze(d.io, False)
                FT.cmd(d.io, FT.TC_SDK)
            return
        if proc is not None:
            FT.pattern_cmd("quit")
            T_log(f"pattern on screen {time.monotonic() - t_on:.2f} s")
            proc.wait(timeout=3)
        FT.cmd(d.io, FT.TC_SDK)
        T_log(f"hold byte (diag+0x2F) {FT.prd(d.io, DIAG_HOLD):02x} P5_AC {FT.prd(d.io, FT.P5_AC):02x}")


def T_log(s: str) -> None:
    import ddr_frame_test as T
    T.log(s)


def host_lines() -> list[str]:
    """host_pattern.py log lines; [] before the first run in a fresh worktree (the file does not exist yet)."""
    return HOST_LOG.read_text().splitlines() if HOST_LOG.exists() else []


def say(s: str) -> None:
    _log_line(s, LOG)


# ---------------------------------------------------------------- plan (pure)
def sample_plan(plan: E.Plan, copies: int, record: int | None = None, whole: bool = False) -> list[tuple[str, int, int]]:
    """(label, first burst, count) in read order, port B. The screen cap cuts the list, so the cheapest proofs come first:
    copy 0 ladder, the first 7 bursts of header record 0, copy 1 ladder; then the rest of copy 0 and header record 0 of copy 1."""
    c0, c1 = F.copy_base(0, copies), F.copy_base(1, copies)
    if whole:                                  # Dan 2026-12-02: the screen cap is lifted; copy 0 complete = ladder + every record
        return [("c0 ladder", c0, F.LADDER_BURSTS)] + [(f"c0 rec {k}", F.record_burst(0, k, copies), F.REC_BURSTS) for k in range(len(plan.records))]
    if record is not None:                     # one whole record of copy 0: ladder + 34 bursts
        return [("c0 ladder", c0, F.LADDER_BURSTS), (f"c0 rec {record}", F.record_burst(0, record, copies), F.REC_BURSTS)]
    r0 = F.record_burst(0, 0, copies)
    out = [("c0 ladder", c0, F.LADDER_BURSTS), ("c0 rec 0 head", r0, HEAD_BURSTS), ("c1 ladder", c1, F.LADDER_BURSTS),
           ("c0 rec 0 rest", r0 + HEAD_BURSTS, F.REC_BURSTS - HEAD_BURSTS)]
    out += [(f"c0 rec {k}", F.record_burst(0, k, copies), F.REC_BURSTS) for k in range(1, len(plan.records))]
    out.append(("c1 rec 0", F.record_burst(1, 0, copies), F.REC_BURSTS))
    return out


LINE_BURSTS = F.LINE_B // F.BURST_SYM        # 720 bursts per memory line


def flip_burst(b: int) -> int:
    """Encoded burst <-> DDR burst when memory line L holds encoded line 1079 - L, same pixel (unit 3 on NVIDIA DP, 2026-12-02: reads at DDR 0..9 =
    encoded line 1079). An involution."""
    return (F.LINES - 1 - b // LINE_BURSTS) * LINE_BURSTS + b % LINE_BURSTS


def remap_of(flip) -> dict:
    """reads-file `flip`: a bool for both ports (older runs) or {"a": bool, "b": bool}. The orientation is a property of each chip in each run (#405)."""
    f = flip if isinstance(flip, dict) else {"a": bool(flip), "b": bool(flip)}
    return {p: flip_burst if f.get(p) else None for p in ("a", "b")}


def ladder_like(raw_hex: str | None) -> bool:
    """First ladder burst (levels 0..5, B G R each) of a read: five ascending plateaus of three bytes. Filler, black and a desktop never look like it."""
    if not raw_hex:
        return False
    g = np.frombuffer(bytes.fromhex(raw_hex), np.uint8).astype(int)
    pl = [g[3 * i:3 * i + 3] for i in range(5)]
    return all(int(x.max() - x.min()) <= 3 for x in pl) and all(int(pl[i + 1].min() - pl[i].max()) >= 8 for i in range(4))


def burst_levels(lv: np.ndarray, b: int) -> np.ndarray:
    return lv[b * F.BURST_SYM:(b + 1) * F.BURST_SYM]


# ---------------------------------------------------------------- analysis (pure, offline)
def port_a_vs_b(reads: list[dict], say_) -> None:
    ba = {x["addr"]: x["hex"] for x in reads if x.get("port") == "a" and x.get("hex")}
    bb = {x["addr"]: x["hex"] for x in reads if x.get("port", "b") == "b" and x.get("hex")}
    if ba:
        say_(f"#405 port A vs port B, first bursts of the record: {[(a_ // 2, ba[a_] == bb.get(a_)) for a_ in sorted(ba)]} (True = raw 16 B identical)")


def record_check(j: dict, plan: E.Plan, img: bytes, reads: list[dict], remap, say_) -> bool:
    """One record of copy 0 end to end: sync / tag / CRC32 via the decoder, payload against the source, sector CRC of a one-page sector."""
    k = j["record"]
    hdr = plan.header.hdr_records
    sync = F.SYNC_HDR if k < hdr else F.SYNC_PAGE
    r = D.Reader(D.ReadsDdr(reads, remap), D.Policy(1, ("b",), j["copies"])).record("b", 0, k, sync)
    if isinstance(r, str):
        say_(f"record {k}: refused: {r}")
        return False
    tag, payload = r
    want = plan.records[k][F.OFF_PAY:F.OFF_CRC]
    same = payload == want
    say_(f"record {k}: sync {sync.decode()}, tag {tag}, CRC32 ok, payload {len(payload)} B {'IDENTICAL to the encoder source' if same else 'DIFFERENT from the encoder source'}")
    if k >= hdr:
        s, page = tag // F.PAGES_PER_SECTOR, tag % F.PAGES_PER_SECTOR
        ent = next((e for e in plan.header.sectors if e[0] == s), None)
        if ent and ent[1] == 1 << page:
            sec = bytearray([F.BLANK]) * F.SECTOR
            sec[page * F.PAGE:(page + 1) * F.PAGE] = payload
            c = F.crc32(bytes(sec))
            say_(f"sector {s} (one non-blank page): CRC32 {c:#010x} vs header entry of the encoder {ent[2]:#010x}: {'match' if c == ent[2] else 'MISMATCH'} (the header record itself was not read)")
            same = same and c == ent[2]
    return same



def ladder_report(reads: list[dict], copies: int, remap=None) -> list[str]:
    """Ladder as seen: stored bytes per level and channel, deviation from the level centres, midpoints."""
    out = []
    ddr = D.ReadsDdr(reads, remap)
    cen = F.level_centres()
    for port in ("b", "a"):
        for c in range(2):
            raw = [ddr.read_burst(port, F.copy_base(c, copies) + i) for i in range(F.LADDER_BURSTS)]
            if None in raw:
                continue
            st = np.frombuffer(b"".join(g for g in raw), np.uint8).reshape(F.NLEVELS, 3)
            dev = st.astype(int) - cen[:, None]
            thr = F.thresholds(st.reshape(-1))
            out.append(f"ladder port {port.upper()} copy {c}: stored B/G/R per level 0..15 = "
                       + " ".join(f"{int(a)}/{int(g)}/{int(r)}" for a, g, r in st))
            out.append(f"  deviation from centres {list(map(int, cen))}: min {int(dev.min())} max {int(dev.max())}; "
                       + ("midpoints B " + str(thr[0].tolist()) if not isinstance(thr, str) else thr))
    return out


def symbol_errors(reads: list[dict], lv: np.ndarray, copies: int, remap=None) -> tuple[Counter, int, int, list[str], dict]:
    """Every sampled burst decoded with the ladder of its own copy / port and compared with the encoded levels."""
    ddr = D.ReadsDdr(reads, remap)
    thr_cache: dict = {}
    dev: Counter = Counter()
    offsets = {"a": Counter(), "b": Counter()}
    n = bad = 0
    notes = []
    for r in reads:
        if not r.get("hex"):
            continue
        port = r.get("port", "b")
        b = D.port_remap(remap, port)(r["addr"] // 2)
        c = min(b // F.copy_stride(copies), copies - 1)
        k = (port, c)
        if k not in thr_cache:
            raw = [ddr.read_burst(port, F.copy_base(c, copies) + i) for i in range(F.LADDER_BURSTS)]
            thr_cache[k] = None if None in raw else F.thresholds(np.frombuffer(b"".join(g for g in raw), np.uint8))
        thr = thr_cache[k]
        got = np.frombuffer(bytes.fromhex(r["hex"]), np.uint8)
        exp = burst_levels(lv, b)
        for v, lev in zip(got, exp, strict=True):
            dev[int(v) - int(F.level_centres()[lev])] += 1
        if thr is None or isinstance(thr, str):
            continue
        n += 1
        errs = int((F.decode_symbols(got, (b * F.BURST_SYM) % 3, thr) != exp).sum())
        off = 0
        if errs:                                           # #405: does the burst hold the neighbouring 8 B beat instead?
            off = "none"
            for sh in (-8, 8, -16, 16):
                lo = b * F.BURST_SYM + sh
                if 0 <= lo and lo + 16 <= len(lv) and not (F.decode_symbols(got, lo % 3, thr) != lv[lo:lo + 16]).any():
                    off = sh // 8
                    break
        offsets[port][off] += 1
        if errs:
            bad += 1
            if len(notes) < 6:
                alt = {"unswapped": np.frombuffer(bytes.fromhex(r["hex"]), np.uint8), "byte-reversed": got[::-1].copy()}
                fit = {nm: int((F.decode_symbols(v, (b * F.BURST_SYM) % 3, thr) != exp).sum()) for nm, v in alt.items()}
                notes.append(f"  burst {b} (port {port.upper()}): {errs}/16 symbols wrong; with other lane orders {fit}")
    return dev, bad, n, notes, offsets


def analyse(j: dict) -> bool:
    img = Path(j["image"]).read_bytes()
    copies = j["copies"]
    plan = E.plan(img, j["sectors"], None, j["session"], copies)
    lv = E.memory_levels(plan, j["seed"])
    reads = j["reads"]
    remap = remap_of(j.get("flip"))
    say("orientation per port (flip = memory line L holds encoded line 1079 - L): "
        + ", ".join(f"{p.upper()} {'flip' if D.port_remap(remap, p) is flip_burst else 'plain'}" for p in ("b", "a")))
    got = [r for r in reads if r.get("hex")]
    say(f"reads {len(reads)}: with data {len(got)}, read-flag timeouts {len(reads) - len(got)} "
        f"(port B {sum(1 for r in reads if r.get('port') == 'b' and not r.get('hex'))}, port A {sum(1 for r in reads if r.get('port') == 'a' and not r.get('hex'))}); "
        f"read time {j.get('read_s', '?')} s, on screen {j.get('screen_s', '?')} s")
    for ln in ladder_report(reads, copies, remap):
        say(ln)
    dev, bad, n_sym, notes, offsets = symbol_errors(reads, lv, copies, remap)
    say(f"stored byte - level centre over {sum(dev.values())} sampled bytes: {dict(sorted(dev.items()))}; bursts decoded {n_sym}, with a wrong symbol {bad}")
    for ln in notes:
        say(ln)
    for port in ("b", "a"):
        rp = [r for r in reads if r.get("port", "b") == port]
        if rp:
            say(f"#405 port {port.upper()}: {len(rp)} reads, {sum(1 for r in rp if not r.get('hex'))} timeouts, "
                f"beat offset of mismatching bursts (units of 8 B, 0 = as modelled, none = no neighbour fits) {dict(offsets[port])}, "
                f"first read {rp[0].get('t')} s, last {rp[-1].get('t')} s after window start")
    say("#405 read order (port, burst, t s, ok): " + " ".join(f"{r.get('port', 'b')}{D.port_remap(remap, r.get('port', 'b'))(r['addr'] // 2)}@{r.get('t')}{'' if r.get('hex') else '!'}" for r in reads))
    res = D.decode(D.ReadsDdr(reads, remap), D.Policy(1, ("b", "a"), copies))
    say(D.summary(res))
    for k, att in sorted(res.attempts.items()):
        say(f"  record {k} ({'header' if k < plan.header.hdr_records else 'page'}): "
            + ", ".join(f"{a.port.upper()}{a.copy} {a.why}" for a in att))
    rec_ok = {"b": 0, "a": 0}
    rec_bad = {"b": 0, "a": 0}
    for att in res.attempts.values():
        for x in att:
            (rec_ok if x.why == "ok" else rec_bad)[x.port] += 1
    say(f"#405 record attempts per port: good B {rec_ok['b']} A {rec_ok['a']}; failed B {rec_bad['b']} A {rec_bad['a']} (a copy with no reads counts as failed)")
    exact = res.header is not None and all(res.sectors.get(s) == img[s * F.SECTOR:(s + 1) * F.SECTOR] for s in j["sectors"])
    first = None
    for port in ("b", "a"):
        for c in range(2):
            r = D.Reader(D.ReadsDdr(reads, remap), D.Policy(1, (port,), copies)).record(port, c, 0, F.SYNC_HDR)
            say(f"header record 0, port {port.upper()} copy {c}: " + (r if isinstance(r, str) else "CRC ok" + ("" if first is None or r == first else ", DIFFERS from the first good one")))
            first = first if first is not None or isinstance(r, str) else r
    port_a_vs_b(reads, say)
    rec_ok = record_check(j, plan, img, reads, remap, say) if j.get("record") is not None else None
    ok = res.ok and exact
    if rec_ok is not None:
        say("VERDICT " + ("RECORD OK: sync, tag, CRC32 passed, payload identical to the source page" if rec_ok else "RECORD FAILED (see above)"))
        return rec_ok
    if ok:
        say("VERDICT BYTE-EXACT: every record CRC and sector CRC passed, sectors identical to the source image")
    elif n_sym and not bad:
        say(f"VERDICT SYMBOLS EXACT on {n_sym} sampled bursts (every 16-level symbol equals the encoder's), but no complete record was read "
            f"(screen cap): record CRC / sector CRC / byte comparison NOT done")
    else:
        say("VERDICT NOT decoded byte-exact")
    return ok


def detect_flips(read, mode: str = "auto") -> dict:
    """{"a": bool|None, "b": ...}: True = memory line L holds encoded line 1079 - L on that chip. The orientation differs per chip and per run (#405:
    run 1 B plain / A flipped, run 2 B flipped / A plain), so each port is asked: the ladder of copy 0 is at DDR line 0 (plain) or 1079 (flip). 4 reads per port (each line twice: a read can return the previous burst).
    read(port, ddr_burst) -> 16 B or None."""
    if mode != "auto":
        return {"a": mode == "on", "b": mode == "on"}
    out: dict = {}
    for port in ("b", "a"):
        def hexof(fl: bool, port: str = port) -> str | None:
            g = read(port, flip_burst(0) if fl else 0)
            return g.hex() if g else None
        hit = {fl: all(ladder_like(hexof(fl)) for _ in range(2)) for fl in (False, True)}
        out[port] = True if hit[True] and not hit[False] else False if hit[False] and not hit[True] else None
    return out


# ---------------------------------------------------------------- port A / B line probe (#405)
def probe_plan(copies: int = F.COPIES, which: tuple[int, ...] = (0, 1)) -> list[tuple[str, int, int]]:
    """(port, DDR burst, copy) = first ladder burst of each copy at every DDR line it could be on: its encoded line e, 1079 - e, and +-1 of both,
    on both ports. Raw DDR bursts, no flip applied."""
    out = []
    for c in which:
        base = F.copy_base(c, copies)
        e, off = base // LINE_BURSTS, base % LINE_BURSTS
        lines = sorted({x for ln in (e, F.LINES - 1 - e) for x in (ln - 1, ln, ln + 1) if 0 <= x < F.LINES})
        out += [(p, ln * LINE_BURSTS + off, c) for p in ("b", "a") for ln in lines]
    return out


def classify(raw_hex: str | None) -> str:
    """Nearest-level decode of a ladder burst 0 read (halves swapped): which copy-ladder / filler it is."""
    if not raw_hex:
        return "timeout"
    got = np.frombuffer(bytes.fromhex(raw_hex), np.uint8).astype(int)
    lv = np.abs(got[:, None] - F.level_centres()[None, :]).argmin(1)
    if ladder_like(raw_hex):
        return "LADDER"
    if len(set(lv.tolist())) == 1:
        return f"flat level {int(lv[0])}"
    return "other " + "".join(f"{int(x):x}" for x in lv)


def probe(a) -> int:
    """Hardware: frame on screen, freeze, read the probe_plan (both ports, candidate lines), report where each copy's ladder is on each port."""
    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    T.LOG = LOG
    cap = Capture(a.map)
    img = Path(a.image).read_bytes()
    plan = E.plan(img, [int(x, 0) for x in a.sectors.split(",")], None, SESSION, F.COPIES)
    E.write_frame(cap.frame(E.memory_levels(plan, FILLER_SEED)), C.FRAME_FILE)
    todo = probe_plan(F.COPIES) * a.repeat
    say(f"probe: {len(todo)} reads, ports b/a, copies 0,1, candidate lines e, 1079-e, +-1")
    d = T.Dbg(a.unit, a.bus)
    rdr = {}
    out = []
    proc = t_on = None
    try:
        cap.mode(d, FT)
        snap = C.snapshot(d)
        say(f"CAP_M1_ROTATION {snap.get('CAP_M1_ROTATION')}, CAP_M2_ROTATION {snap.get('CAP_M2_ROTATION')}")
        rdr = {"b": C.Reader(d, "b"), "a": C.Reader(d, "a")}
        n_log = len(host_lines())
        t_on = time.monotonic()
        proc = C.pattern_start(FT, a.connector)
        while time.monotonic() - t_on < DRAW_WAIT_S and not any(" raw " in x for x in host_lines()[n_log:]):
            pass
        t = time.monotonic()
        while time.monotonic() - t < LAND_S:
            pass
        cap.freeze(d, FT)
        t_frz = time.monotonic() - t_on
        for port, b, c in todo:
            t0 = time.monotonic()
            g = rdr[port].read(2 * b)
            out.append({"port": port, "addr": 2 * b, "copy": c, "line": b // LINE_BURSTS, "hex": g.hex() if g else None,
                        "t": round(time.monotonic() - t_on, 3), "ms": round(1000 * (time.monotonic() - t0))})
        say(f"probe reads {len(out)} in {time.monotonic() - t_on - t_frz:.1f} s after the freeze")
    finally:
        cap.release(d, FT, proc, t_on)
        d.io.close()
    for r in out:
        r["what"] = classify(r["hex"])
        say(f"  copy {r['copy']} port {r['port'].upper()} DDR line {r['line']:4d} burst {r['addr'] // 2}: {r['what']} ({r['ms']} ms)")
    (ROOT / "tmp/logs/video_flash_probe.json").write_text(json.dumps({"snap": snap, "reads": out}))
    say(f"#405 probe: {len(out)} reads, {sum(1 for r in out if not r['hex'])} timeouts (A {sum(1 for r in out if r['port'] == 'a' and not r['hex'])}, B {sum(1 for r in out if r['port'] == 'b' and not r['hex'])})")
    return 0


# ---------------------------------------------------------------- hardware session
def send(a) -> int:
    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    T.LOG = LOG
    if not a.image:
        raise SystemExit("--image BIN needed (dev.py video-flash passes the unit's flashed image)")
    img_path = Path(a.image)
    img = img_path.read_bytes()
    sectors = [int(x, 0) for x in a.sectors.split(",")]
    plan = E.plan(img, sectors, None, SESSION, F.COPIES)
    cap = Capture(a.map)
    lv = E.memory_levels(plan, FILLER_SEED)
    E.write_frame(cap.frame(lv), C.FRAME_FILE)
    h = plan.header
    steps = sample_plan(plan, F.COPIES, a.record, a.copy0)
    both_plan = [(p_, lab, first, n) for p_, c in (("a", 0), ("a", 1), ("b", 1))
                 for lab, first, n in ((f"c{c} ladder", F.copy_base(c, F.COPIES), F.LADDER_BURSTS), (f"c{c} rec 0", F.record_burst(c, 0, F.COPIES), F.REC_BURSTS))]
    n_plan = sum(n for _, _, n in steps) + (sum(n for *_, n in both_plan) if a.both else 0)
    if a.cap_s is None:
        a.cap_s = SCREEN_CAP_S if a.record is None and not a.copy0 else round(PRE_READ_S + ORIENT_S + n_plan * BURST_S + (HOLD_MARGIN_S if not a.copy0 else HOLD_MARGIN_COPY_S), 1)
    say(f"hold: {a.cap_s} s on screen ({PRE_READ_S} + {n_plan} bursts x {BURST_S} + margin)")
    say(f"frame: {img_path.name}, sectors {[s for s, _, _ in h.sectors]} (write order), {h.pages} page records + {h.hdr_records} header record(s), "
        f"{F.COPIES} copies, filler seed {FILLER_SEED}; file {C.FRAME_FILE}; read plan {sum(n for _, _, n in steps)} bursts on port B")
    d = T.Dbg(a.unit, a.bus)
    reads: list[dict] = []
    marks: dict = {}
    proc = t_on = None
    rdr: dict = {}
    snap = {}
    screen_s = read_s = 0.0

    flips: dict = {}

    def rd(port: str, b: int) -> dict:
        if port not in rdr:
            rdr[port] = C.Reader(d, port)
        ddr_b = flip_burst(b) if flips.get(port) else b
        g = rdr[port].read(2 * ddr_b)
        return {"port": port, "addr": 2 * ddr_b, "hex": g.hex() if g else None, "t": round(time.monotonic() - t_on, 3)}

    regs: list[dict] = []

    def regsnap(tag: str, n_status: int = 0) -> None:
        """--regs (#418): FRC buffer / freeze / rotation registers + n back-to-back block-select reads."""
        if not a.regs:
            return
        import frc_buf_regs as R
        from p037_test import rd as prd
        s = R.snapshot(lambda x: prd(d.io, x))
        say(f"regs {tag}: {R.fmt(s)}")
        run = R.status_run(lambda x: prd(d.io, x), n_status) if n_status else []
        if run:
            say(f"regs {tag} status: {R.fmt_status(run)}")
        regs.append({"tag": tag, "t": None if t_on is None else round(time.monotonic() - t_on, 3), "snap": s, "status": run})

    def orient_samples(tag: str, rounds: int) -> None:
        """--regs (#418): copy-0 ladder at DDR line 0 vs 1079, `rounds` times per port, each spot read twice (a read can return the previous
        burst; the second counts). Live capture: both lines seen = the CW180 write order changes frame to frame; frozen: one line only."""
        if not a.regs:
            return
        for port in ("b", "a"):
            if port not in rdr:
                rdr[port] = C.Reader(d, port)
            seq = []
            for _ in range(rounds):
                hit = []
                for fl in (False, True):
                    rdr[port].read(2 * (flip_burst(0) if fl else 0))
                    g = rdr[port].read(2 * (flip_burst(0) if fl else 0))
                    hit.append(ladder_like(g.hex() if g else None))
                seq.append("P" if hit == [True, False] else "F" if hit == [False, True] else "B" if all(hit) else "-")
            say(f"orientation {tag} port {port.upper()}: {''.join(seq)} (P = ladder at line 0 only, F = at line 1079 only, B both, - neither)")
            regs.append({"tag": f"orient {tag}", "port": port, "seq": "".join(seq)})

    def panel_samples(tag: str, n: int) -> None:
        """--regs (#418): DCR count in a window over the top PANEL_WIN rows, n frames (D domain = what the panel shows).
        One value = the panel holds still; two values = it alternates between two pictures."""
        if not a.regs:
            return
        hlw = {k: d.hlw_rd(k) for k in T.HLW_IDX}
        vals = []
        try:
            for _ in range(n):
                r = T.dcr_measure(d, PANEL_TH1, PANEL_TH2, 0, PANEL_WIN, timeout_s=DCR_READY_S)
                vals.append(r.get("th1_num"))
        finally:
            for k, v in hlw.items():
                d.hlw_wr(k, v)
        say(f"panel {tag}: DCR above-th1 count in window {PANEL_WIN}, {n} frames: {vals} -> {len(set(vals))} distinct")
        regs.append({"tag": f"panel {tag}", "vals": vals})

    def rot_cw180(on: bool) -> None:
        import frc_buf_regs as R
        for pg, nm in (("05", "CAP_M1_ROTATION"), ("45", "CAP_M2_ROTATION")):
            ad, m = R.field(pg, nm, "rotation_cw180_en")
            v = d.rd(ad)
            d.wr(ad, (v | m) if on else (v & ~m & 0xFF))
        say(f"rotation_cw180_en M1+M2 -> {int(on)}")

    try:
        cap.mode(d, FT)
        regsnap("frame mode, before window", 3)
        snap = C.snapshot(d)
        rdr["b"] = C.Reader(d, "b")
        n_log = len(host_lines())
        t_on = time.monotonic()
        proc = C.pattern_start(FT, a.connector)
        c0 = F.copy_base(0, F.COPIES)
        # no DDC traffic until the window has drawn: with the NVIDIA AUX bus busy the first draw did not come in 4.7 s (idle: 0.2-0.35 s)
        while time.monotonic() - t_on < DRAW_WAIT_S and not any(" raw " in x for x in host_lines()[n_log:]):
            pass
        marks["draw_logged_s"] = round(time.monotonic() - t_on, 2)
        t = time.monotonic()
        while time.monotonic() - t < LAND_S:
            pass
        say(f"host window drawn at {marks['draw_logged_s']} s (limit {DRAW_WAIT_S} s); capture settle {LAND_S} s with no bus traffic")
        regsnap("window up, before freeze", 3)
        orient_samples("live (not frozen)", 4)
        panel_samples("live (not frozen)", 8)
        cap.freeze(d, FT)
        t_frz = time.monotonic() - t_on
        say(f"freeze on at {t_frz:.2f} s after window start")
        regsnap("just after freeze", 3)
        orient_samples("frozen", 4)
        panel_samples("frozen", 8)
        if a.rot_hold:                                   # #418 trial: rotation double switch held off while frozen
            rot_cw180(False)
            panel_samples("frozen, cw180 off", 8)
            orient_samples("frozen, cw180 off", 2)
            regsnap("frozen, cw180 off", 3)
            rot_cw180(True)
            panel_samples("frozen, cw180 back on", 8)
        rdr["a"] = C.Reader(d, "a")
        flips = detect_flips(lambda p, b: rdr[p].read(2 * b), a.flip)
        say(f"orientation detected (ladder of copy 0 at DDR line 0 = plain, at line 1079 = flip): {flips}")
        regsnap("hold, after orientation reads", 3)
        if None in flips.values():
            raise RuntimeError(f"orientation of a port not found: {flips}")
        if cap.flash and any(flips.values()):            # rotation off: one fixed write order, the ladder is at line 0 on both chips
            raise RuntimeError(f"flash-frame mode but a port is not plain: {flips}")
        stop = False
        a_ladder: list[dict] = []
        for label, first, n in steps:
            got = []
            for b in range(first, first + n):
                if time.monotonic() - t_on > a.cap_s - READ_STOP_MARGIN_S:
                    stop = True
                    break
                for _try in range(BURST_TRIES):                   # Dan Q2 (#403): 8 reads per spot, every attempt is logged
                    r = rd("b", b)
                    reads.append(r)
                    if r["hex"]:
                        break
                got.append(r)
            if stop:
                say(f"screen cap reached inside '{label}'")
                break
            if any(r["hex"] is None for r in got):            # the decoder takes a whole record from one port: re-read it on port A
                say(f"port B timeout in '{label}': record re-read on port A")
                if not a_ladder:
                    a_ladder = [rd("a", c0 + i) for i in range(F.LADDER_BURSTS)]
                    reads += a_ladder
                reads += [rd("a", b) for b in range(first, first + n)]
        for port, label, first, n in both_plan if a.both else []:
            for b in range(first, first + n):
                if time.monotonic() - t_on > a.cap_s - READ_STOP_MARGIN_S:
                    say(f"screen cap reached inside '{label}' port {port.upper()}")
                    stop = True
                    break
                for _try in range(BURST_TRIES):
                    r = rd(port, b)
                    reads.append(r)
                    if r["hex"]:
                        break
            if stop:
                break
        if not stop and not a_ladder and not a.both:
            extra = range(c0, c0 + F.LADDER_BURSTS) if a.record is None and not a.copy0 else range(steps[1][1], steps[1][1] + 3)
            for b in extra:                                   # record mode: first bursts of the record on port A, for the #405 comparison
                if time.monotonic() - t_on <= a.cap_s - READ_STOP_MARGIN_S:
                    reads.append(rd("a", b))
        read_s = round(time.monotonic() - t_on - t_frz, 2)
        say(f"reads: {len(reads)} bursts in {read_s} s after the freeze ({1000 * read_s / max(len(reads), 1):.1f} ms each)")
        regsnap("hold, after the read plan", 3)
    finally:
        if a.rot_hold:
            rot_cw180(True)                              # idempotent: never leave the double switch off
        cap.release(d, FT, proc, t_on)
        if proc is not None:
            screen_s = round(time.monotonic() - t_on, 2)
        regsnap("restored")
        d.io.close()
        if a.regs:
            (ROOT / "tmp/logs/video_flash_regs.json").write_text(json.dumps(regs))
        READS.write_text(json.dumps({"image": str(img_path), "sectors": sectors, "session": SESSION, "seed": FILLER_SEED, "copies": F.COPIES, "flip": flips, "copy0": a.copy0, "record": a.record, "cap_s": a.cap_s,
                                     "unit": a.unit, "markers": marks, "read_s": read_s, "screen_s": screen_s, "regs": snap, "reads": reads}))
        say(f"reads saved: {READS}")
    return 0 if analyse(json.loads(READS.read_text())) else 1


VF_FIELDS = ("go", "seq", "state", "why", "sectors", "pages", "alt", "lost", "sec_ok", "sec_bad", "retry", "ms")
VF_WR_FIELDS = ("wr_sector", "wr_before", "wr_pages", "wr_bad", "wr_ms")
VF_WHY = {0: "ok", 1: "capture not frozen", 2: "header refused", 3: "record(s) lost", 4: "sector CRC mismatch", 5: "stall", 6: "no ladder at DDR line 0 or 1079",
          7: "address guard", 8: "record lost after the erase", 9: "erase WIP timeout", 10: "read-back CRC", 11: "not one sector", 12: "status register: block protect set or WIP after the run",
          13: "flash-mode run limit", 14: "watchdog counts flash halts", 15: "flash chip is not MX25L8006E", 16: "writer copy is not this build's (stale or cut)", 17: "ladder not on 16k+8 (wrong range / dither)",
          18: "armed run: no flash frame in DDR before the arm limit (nothing written)"}
VF_WR_BYTES = 38                         # StAwtoVf with the stage 4 / 7 fields + ucWrCopy / ucAOk / ucBOk (fw/test/video_flash.h)
VF_TC_IMAGE, VF_TC_ENGINE = 0x14, 0x15   # AWTO_TC_VFIMAGE / AWTO_TC_VFENGINE: copy A (bank 14)
VF_TC_ENGINE_B = 0x18                    # AWTO_TC_VFENGINE_B: scratch sector with copy B (bank 13)
COPY_TC = {"a": 0x14, "b": 0x16}         # AWTO_TC_VFIMAGE / AWTO_TC_VFIMAGE_B
COPY_BANK = {"a": 14, "b": 13}           # the bank each copy never writes (vf_writer.COPIES)
IMG_END = 0xF0000                        # video_flash.h VFW_IMG_END: banks 0-14 (bank 15 = settings / manifest / scratch)
VF_GO_VERIFY = 0x80                      # video_flash.h VFW_GO_VERIFY (g_stAwtoVf.ucGo)
RELINK_S = 2.0                           # image run, polls NAK (engine EA = 0, then the self-reset parks 0x35): try the debug link this often
ISP_READS_MAX = 4                        # isp-read: sector reads until two in a row agree
BLK = 24                                 # dbg_xdata.BLK_MAX
POLL_S = 0.25                            # struct poll period (one poll ~30-60 ms over NVIDIA I2C-over-AUX)
POLL_IMAGE_S = 0.5                       # stage 7: result latency; polls in the engine phase (EA = 0, debug slave deaf) NAK and are counted
BOOT_ACTIVE_S = 1.64                     # warm reset -> ACTIVE, worst measured on unit 3 (sync log fw ms, #437)
ACTIVE_WAIT_S = round(BOOT_ACTIVE_S * 1.25, 2)   # image run: wait for ACTIVE before the arm; expiry: nothing sent, mode logged, rc 3
PAGE_B = 256
SE_TYP_S, SE_MAX_S = 0.040, 0.200        # MX25L8006E Table (datasheet v1.6): tSE, tW, tBP typ / max
TW_TYP_S, TW_MAX_S = 0.005, 0.040
TBP_TYP_S, TBP_MAX_S = 9e-6, 50e-6

VF_TC_WRITE = 0x13                       # AWTO_TC_VFWRITE
WR_WORST_S = 3.2                         # one scratch-sector run at MX25L8006E maxima (tW 40 ms, tSE 200 ms, tBP 50 us): video_flash.c VF_RUN_LIMIT_MS
WR_FLAGS_ALL = 0x0D                      # video_flash.c VF_WR_F_ERASED | VERIFIED | SR_OPEN (0x02 blank check dropped)
WR_F_WRSR = 0x20                         # VF_WR_F_WRSR: the run found block protect set and wrote SR = 0
WR_F_RETRY = 0x40                        # VF_WR_F_RETRY: a sector failed its read-back once and was rewritten (#485)
WR_F_ERASED = 0x01                       # VF_WR_F_ERASED: the run erased a sector (an image run's flash is mixed from here)
SR_PROT = 0x9C                           # SRWD | BP2..0 (MX25L8006E): kept 0 since Dan 2026-12-02 (block protect off)
POLL_ERR_MAX = 40                        # struct polls that NAK in a row (flash halts make the MCU deaf <= 200 ms; ~30 ms per poll) before the host gives up
VF_BYTES = 20                            # StAwtoVf (fw/test/video_flash.c): 4 bytes, then 8 big-endian words
VF_TC = 0x12                             # AWTO_TC_VFLASH
VF_ST_RUN = 1
FW_REC_S = 0.0044                        # per record on the unit: ~3.1 ms decode + sector CRC (fw_sim, design section 12) + 1.3 ms MCU_DC read (#267)
FW_MARGIN = 1.25
FW_FIXED_S = 3.0                         # orientation probe, header, struct polls (~60 ms each over NVIDIA I2C-over-AUX), restore
WR_PAGES_OFF = VF_BYTES + 2 * 2          # g_stAwtoVf.usWrPages (VF_WR_FIELDS[2]): the poll's progress counter
# no page programmed for this long while the run reads RUN = stalled: a sector retry (2 erases at tSE max) + one byte-path page, x1.25, + one poll period
STALL_S = round(FW_MARGIN * (2 * (SE_MAX_S + FW_REC_S) + PAGE_B * TBP_MAX_S) + POLL_IMAGE_S, 2)
ISP_RESCUE = "ISP rescue needed: ./dev.py flash --reason rescue --unit {unit} --full"


def parse_vf(b: bytes) -> dict:
    """g_stAwtoVf as the firmware lays it out (big endian words)."""
    return dict(zip(VF_FIELDS, [*b[:4], *(int.from_bytes(b[o:o + 2], "big") for o in range(4, VF_BYTES, 2))], strict=True))


def parse_vfw(b: bytes) -> dict:
    """g_stAwtoVf incl. the stage 4 write fields."""
    r = parse_vf(b[:VF_BYTES])
    r.update({k: int.from_bytes(b[VF_BYTES + 2 * i:VF_BYTES + 2 * i + 2], "big") for i, k in enumerate(VF_WR_FIELDS)})
    r.update({"wr_flags": b[30], "wr_sr": b[31], "wr_ign": b[32], "wr_done": int.from_bytes(b[33:35], "big")})
    r.update({"copy": b[35], "a_ok": b[36], "b_ok": b[37]})
    return r


def install_runs(secs: list[int]) -> list[tuple[str, list[int]]]:
    """Dual writer (#403): (copy, sectors) per run. A copy never writes its own bank; a bank-13 change rewrites main code that copy B's run
    would leave mixed, so bank 13 always goes with A. Run 1 = the copy whose bank is untouched; both touched = A (all but 14), reset, B (14)."""
    s14 = [s for s in secs if s * F.SECTOR // 0x10000 == COPY_BANK["a"]]
    s13 = [s for s in secs if s * F.SECTOR // 0x10000 == COPY_BANK["b"]]
    if not s14:
        return [("a", secs)]
    if not s13:
        return [("b", secs)]
    return [("a", [s for s in secs if s not in s14]), ("b", s14)]


def _console_note(d, a, text: str) -> None:
    """open the diag console and log one host note (Dan 2026-12-02: every flash with the diag window up); a failed note is logged, not fatal"""
    import host_note
    try:
        host_note.note_io(d.io, Path(a.map), text, open_console=True)
    except (OSError, SystemExit) as e:
        say(f"WARN diag console note not shown: {e}")


TC_VFARM = 0x1B                          # RL6449_Project.h AWTO_TC_VFARM: one-command run (mode, frame seen in DDR, freeze, write)
ARM_CODE = {0x14: 0, 0x16: 1, 0x15: 2, 0x18: 3, 0x13: 4}     # write test cmd -> video_flash.h VFW_GO_ARM_* code (ucGo bits 3..1)
ARM_SHIFT = 1
ARM_LIMIT_S = 2.8                        # video_flash.c VF_ARM_LIMIT_MS: the firmware gives up (why 18) after this, restored, nothing written
VF_HEAD = 4                              # go, seq, state, why: the poll reads only these (one block read), the whole struct once at the end


def has_sym(map_path: str | None, name: str) -> bool:
    try:
        return map_path is not None and SL.sym(Path(map_path), name) is not None
    except SystemExit:
        return False


def arm_ok(map_path: str | None) -> bool:
    """The image runs the one-command arm (AwtoVfArm) and writes the device manifest from the frame (same build generation, #403).
    A code symbol: its map line starts with 'C:' (SL.sym reads XDATA lines only)."""
    import re
    return map_path is not None and re.search(r"^C:\s+[0-9A-F]{8}\s+_AwtoVfArm\b", Path(map_path).read_text(errors="replace"), re.MULTILINE) is not None


class MsgCount:
    """I2C transfers on the debug-link io (each write / read = one message); `mark(name)` snapshots the count (#403 setup cost)."""

    def __init__(self, io):
        self.io, self.n, self.at = io, 0, {}

    def write(self, *x, **k):
        self.n += 1
        return self.io.write(*x, **k)

    def read(self, *x, **k):
        self.n += 1
        return self.io.read(*x, **k)

    def mark(self, name: str) -> None:
        self.at[name] = self.n

    def __getattr__(self, k):
        return getattr(self.io, k)


def _run_armed(a, plan: E.Plan, tc: int, hold: float, poll_s: float, addr_after: int | None) -> dict:
    """Images with AwtoVfArm (#403): window first, then ONE test cmd (+ ucGo when not 0 = image A, no verify); the firmware switches to
    flash-frame mode, opens the console, waits for the frame's ladder in DDR, freezes both chips and runs `tc`; its end restores the SDK
    memory mode itself (or resets into the new image). Host traffic: seq read, arm, result polls of 4 bytes."""
    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    T.LOG = LOG
    E.write_frame(E.frame_from_levels(E.memory_levels(plan, FILLER_SEED), rotate180=False), C.FRAME_FILE)
    addr = SL.sym(Path(a.map), "g_stAwtoVf")
    go = ARM_CODE[tc] << ARM_SHIFT | (VF_GO_VERIFY if getattr(a, "verify", False) else 0)
    d = T.Dbg(a.unit, a.bus)
    d.io = mc = MsgCount(d.io)
    n_log = len(host_lines())
    proc = t_on = None
    res: dict = {}
    errs = 0
    sent = False
    try:
        seq0 = d.block(addr, VF_HEAD)[1]
        mc.mark("before window")
        t_on = time.monotonic()
        proc = C.pattern_start(FT, a.connector)
        while time.monotonic() - t_on < DRAW_WAIT_S and not any(" raw " in x for x in host_lines()[n_log:]):
            pass
        if go:
            d.wr(addr, go)
        d.wr(FT.TESTCMD, TC_VFARM)                   # raises on a NAK: nothing armed, the window closes below
        sent = True
        mc.mark("arm")
        t_cmd = time.monotonic()
        say(f"armed (test cmd {TC_VFARM:#04x}, ucGo {go:#04x} = run {tc:#04x}{' + verify' if go & VF_GO_VERIFY else ''}) {t_cmd - t_on:.2f} s after the window start")
        done = False
        cur, want = addr, None
        t_link = time.monotonic()
        prog, t_prog = None, time.monotonic()
        while time.monotonic() - t_cmd < hold:
            t = time.monotonic()
            try:
                h = d.block(cur, VF_HEAD)
                if (h[1] != seq0 if want is None else h[1] == want) and h[2] != VF_ST_RUN:
                    res = parse_vfw(vf_block(d, cur))
                    done = True
                    break
                if want is None and h[2] == VF_ST_RUN:       # #485: pages programmed so far (0x35 reads XDATA while the copy runs with EA = 0)
                    pg = int.from_bytes(d.block(cur + WR_PAGES_OFF, 2), "big")
                    if pg != prog:
                        prog, t_prog = pg, t
                    elif pg and t - t_prog >= STALL_S:
                        res = {**parse_vfw(vf_block(d, cur)), "stalled_s": round(t - t_prog, 2)}
                        say(f"STALL: no page programmed for {t - t_prog:.2f} s (limit {STALL_S} s) at {pg} pages, {res.get('wr_done')} sectors done")
                        break
            except OSError:
                errs += 1
                if addr_after is not None and time.monotonic() - t_link >= RELINK_S:
                    t_link = time.monotonic()
                    res, done = _after_reset(a, addr_after, seq0, res)
                    if res.get("reset"):                 # NEW answers: poll only its address (the old one returned zeros taken as a result, #403)
                        cur, want = addr_after, (seq0 + 1) & 0xFF
                    if done:
                        break
            while time.monotonic() - t < poll_s:
                pass
        if not done and "stalled_s" not in res:
            say(f"hold limit {hold} s reached before the firmware finished (last {res})")
        res["host_s"] = round(time.monotonic() - t_cmd, 2)
        res["poll_errors"] = errs
        res["done"] = done
    finally:
        if proc is not None:                         # the firmware restores its own mode (or reset); a run still going keeps its freeze
            FT.pattern_cmd("quit")
            say(f"flash frame on screen {time.monotonic() - t_on:.2f} s"
                + ("" if res.get("done") or not sent else " (run not finished: capture left frozen)"))
        mc.mark("end")
        d.io.close()
    at = mc.at
    say(f"I2C messages on 0x35 (this process; the debug link on / off is dev.py's): before the window {at.get('before window', 0)}, "
        f"arm {at.get('arm', 0) - at.get('before window', 0)}, result polls {at.get('end', 0) - at.get('arm', 0)} "
        f"({errs} NAKed in the flash halts / reset; after-reset reads on their own link not counted)")
    res["msgs"] = dict(at)
    say(f"firmware result: {res} ({VF_WHY.get(res.get('why', -1), '?')})")
    return res


def _run_write(a, plan: E.Plan, tc: int, hold: float, poll_s: float, addr_after: int | None = None) -> dict:
    if arm_ok(a.map):
        return _run_armed(a, plan, tc, hold + ARM_LIMIT_S, poll_s, addr_after)
    """Frame of `plan` on the unit, freeze, test cmd `tc`, poll g_stAwtoVf every poll_s until the run ends or `hold`; restore (unfreeze, SDK
    memory mode, console). Poll NAKs are counted, not fatal: the MCU is deaf in a flash halt, and for the whole engine phase (EA = 0).
    addr_after (image runs): the run ends in a self-reset into the new image, whose debug link starts parked: while polls NAK, the link is
    re-enabled every RELINK_S and g_stAwtoVf read at the new image's address (VfBoot reports the run with seq + 1)."""
    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    T.LOG = LOG
    cap = Capture(a.map)
    E.write_frame(cap.frame(E.memory_levels(plan, FILLER_SEED)), C.FRAME_FILE)
    addr = SL.sym(Path(a.map), "g_stAwtoVf")
    d = T.Dbg(a.unit, a.bus)
    n_log = len(host_lines())
    proc = t_on = None
    res: dict = {}
    errs = 0
    sent = False
    try:
        _console_note(d, a, f"video flash: test cmd {tc:#04x}, {len(plan.header.sectors)} sector(s), {plan.header.pages} page(s): start")
        cap.mode(d, FT)
        t_on = time.monotonic()
        proc = C.pattern_start(FT, a.connector)
        while time.monotonic() - t_on < DRAW_WAIT_S and not any(" raw " in x for x in host_lines()[n_log:]):
            pass
        t = time.monotonic()
        while time.monotonic() - t < LAND_S:
            pass
        cap.freeze(d, FT)
        seq0 = parse_vfw(vf_block(d, addr))["seq"]
        if getattr(a, "verify", False):
            d.wr(addr, VF_GO_VERIFY)                    # ucGo bit 7: the full pre-pass before the erase (default off, Dan 2026-12-02)
        FT.pwr(d.io, FT.TESTCMD, tc)
        sent = True
        t_cmd = time.monotonic()
        say(f"test cmd {tc:#04x} sent {t_cmd - t_on:.2f} s after the window start")
        done = False
        cur, want = addr, None
        t_link = time.monotonic()
        while time.monotonic() - t_cmd < hold:
            t = time.monotonic()
            try:
                res = parse_vfw(vf_block(d, cur))
                if (res["seq"] != seq0 if want is None else res["seq"] == want) and res["state"] != VF_ST_RUN:
                    done = True
                    break
            except OSError:
                errs += 1
                if addr_after is not None and time.monotonic() - t_link >= RELINK_S:
                    t_link = time.monotonic()
                    res, done = _after_reset(a, addr_after, seq0, res)
                    if res.get("reset"):                 # NEW answers: poll only its address (the old one returned zeros taken as a result, #403)
                        cur, want = addr_after, (seq0 + 1) & 0xFF
                    if done:
                        break
            while time.monotonic() - t < poll_s:
                pass
        if not done:
            say(f"hold limit {hold} s reached before the firmware finished (last {res})")
        res["host_s"] = round(time.monotonic() - t_cmd, 2)
        res["poll_errors"] = errs
        res["done"] = done
    finally:
        if proc is not None and res.get("reset"):        # the unit rebooted: nothing frozen any more, its registers are fresh
            FT.pattern_cmd("quit")
            say(f"run ended in the self-reset; host window closed after {time.monotonic() - t_on:.2f} s")
        elif proc is not None and (res.get("done", False) or not sent):
            cap.release(d, FT, proc, t_on)
            say(f"flash frame on screen {time.monotonic() - t_on:.2f} s")
            if not getattr(a, "changed_from", None):     # an install: the map is the old image's, the exit reset boots NEW (console Always)
                _console_note(d, a, f"video flash: {VF_WHY.get(res.get('why', -1), '?')}, {res.get('wr_done', 0)} sector(s) written, "
                                    f"{res.get('host_s', 0)} s")
        elif proc is not None:                       # sent, run not finished: the frame stays frozen (a mode set now could unfreeze it mid-write)
            FT.pattern_cmd("quit")
            say(f"run not finished: capture left frozen, host window closed after {time.monotonic() - t_on:.2f} s")
        d.io.close()
    say(f"firmware result: {res} ({VF_WHY.get(res.get('why', -1), '?')})")
    return res


RES_ADDR = 0xF531                        # RL6449_Project.h AWTO_VFRES_ADDR (pinned, tAwtoVfResPin): StAwtoVfRes, 14 B no-init
RES_MAGICS = {0x56: 1, 0x57: 2}          # video_flash.h VFW_RES_MAGIC_V1 / VFW_RES_MAGIC: the magic byte is the record version
RES_SEED, RES_N = 0x5A, 13               # VFW_RES_SEED, VFW_RES_N (check = seed ^ bytes 0..12)


def parse_res(b: bytes) -> dict | None:
    """The copy's run record as it sits in no-init XDATA (video_flash.h StAwtoVfRes); None = no record of a known version / bad check."""
    c = RES_SEED
    for x in b[:RES_N]:
        c ^= x
    if b[0] not in RES_MAGICS or b[RES_N] != c:
        return None
    return {"ver": RES_MAGICS[b[0]], "copy": b[1], "why": b[2], "wr_flags": b[3], "wr_sr": b[4], "seq": b[5], "wr_done": int.from_bytes(b[6:8], "big"),
            "wr_pages": int.from_bytes(b[8:10], "big"), "halt": b[10], "wr_ms": int.from_bytes(b[11:13], "big")}


def _after_reset(a, addr: int, seq0: int, last: dict) -> tuple[dict, bool]:
    """One try: debug link on (the new image parks 0x35 at boot), g_stAwtoVf at the new image's address. (result, done).
    The new image reports the run with seq + 1; if it has not, the raw run record at the pinned address (seq of the run) is the result
    (#403: a booted image that did not pick the record up must not hide the run)."""
    import dbg_link
    import ddr_frame_test as T
    try:
        dbg_link.on(int(a.bus))
        d = T.Dbg(a.unit, a.bus)
        try:
            res = parse_vfw(vf_block(d, addr))
            raw = d.block(RES_ADDR, RES_N + 1)
        finally:
            d.io.close()
    except (OSError, SystemExit):
        return last, False
    res["reset"] = True
    if res["seq"] == (seq0 + 1) & 0xFF and res["state"] != VF_ST_RUN:
        return res, True
    rec = parse_res(raw)
    if rec is None or rec["seq"] != seq0:
        return res, False
    say(f"WARN the new image has not reported the run (g_stAwtoVf seq {res['seq']}, want {(seq0 + 1) & 0xFF}); result from the raw run record "
        f"at {RES_ADDR:#06x}: {raw.hex()} = {rec}")
    res.update({k: v for k, v in rec.items() if k in VF_WR_FIELDS or k in ("why", "wr_flags", "wr_sr", "wr_done", "copy")})
    res.update({"seq": (seq0 + 1) & 0xFF, "state": 2 if rec["why"] == 0 and not rec["halt"] else 3, "from_record": rec["ver"]})
    return res, True


def vf_block(d, addr: int) -> bytes:
    """g_stAwtoVf in debug-slave blocks (dbg_xdata BLK_MAX = 24 B per read)."""
    return d.block(addr, BLK) + d.block(addr + BLK, VF_WR_BYTES - BLK)


def write_ok(res: dict, plan: E.Plan) -> bool:
    return (res.get("state") == 2 and res.get("why") == 0 and res.get("wr_pages") == plan.header.pages and res.get("wr_bad") == 0
            and res.get("wr_flags", 0) & WR_FLAGS_ALL == WR_FLAGS_ALL and res.get("wr_sr", 0xFF) & SR_PROT == 0)


def write(a) -> int:
    """Stage 4 on the unit: test-pattern frame for the scratch sector, test cmd 0x13 (SDK path) or 0x15 (--engine: the bank-14 engine, EA = 0).
    An extra ISP read-back is `isp-read` (dev.py --isp-verify, outside the debug link)."""
    sector = int(a.sector, 0)
    if sector != E.SCRATCH_ADDR:
        raise SystemExit(f"refused: {sector:#x} is not the scratch sector {E.SCRATCH_ADDR:#x} (the firmware's address guard would refuse it too); nothing sent")
    idx = sector // F.SECTOR
    plan = E.plan(E.test_image(idx), [idx], None, SESSION, F.COPIES)
    n_rec = 2 * len(plan.records) + len(plan.header.sectors)
    hold = round(PRE_READ_S + FW_FIXED_S + FW_MARGIN * (FW_REC_S * n_rec + WR_WORST_S), 1)
    say(f"write ({'bank-14 engine, test cmd 0x15' if a.engine else 'SDK path, test cmd 0x13'}): sector {sector:#x} (index {idx:#x}), test pattern, "
        f"{plan.header.pages} page records; hold limit {hold} s ({PRE_READ_S} + {FW_FIXED_S} + {FW_MARGIN} x ({FW_REC_S} s x {n_rec} records + {WR_WORST_S} s datasheet write worst case))")
    res = _run_write(a, plan, (VF_TC_ENGINE_B if a.copy == "b" else VF_TC_ENGINE) if a.engine else VF_TC_WRITE, hold, POLL_S)
    ok = write_ok(res, plan)
    say(f"VERDICT {'FIRMWARE WRITE OK: pre-validate, erase, ' + str(plan.header.pages) + ' pages, read-back CRC32, SR ' + hex(res.get('wr_sr', 0)) if ok else 'FIRMWARE WRITE NOT OK'}")
    (ROOT / "tmp/logs/video_flash_write.json").write_text(json.dumps({"sector": sector, "engine": a.engine, "result": res}))
    return 0 if ok else 1


def image_sectors(img: bytes) -> tuple[list[int], list[str]]:
    """Every non-blank image sector of banks 0-14 (install_runs splits them over the two copies). The EDID sector is one of them: it also
    holds its bank's copy of the common area (bank 6, 0x62000-0x627FF), so skipping it left old common code under bank 6 (#403, 67f7cd10)."""
    n = min(len(img) // F.SECTOR, IMG_END // F.SECTOR)
    return [i for i in range(n) if img[i * F.SECTOR:(i + 1) * F.SECTOR] != bytes([F.BLANK]) * F.SECTOR], []


def unit_image(img: bytes, unit: int) -> bytes:
    """The image as the unit holds it: the EDID sector with this unit's three EDIDs (build_fw_edid_sector, as dev.py deploy writes it)."""
    import build_fw_edid_sector as B
    import ddr_frame_test as T
    base, _plain, patched = B.build_sectors(img, T.SERIALS[unit])
    return img[:base] + patched + img[base + F.SECTOR:]


def wait_active(a, limit_s: float = ACTIVE_WAIT_S) -> tuple[bool, str, float]:
    """Poll the mode state (isr_g_stModeInfo, a.map) until ACTIVE or limit_s (#437: run 2 armed while the fresh boot was still in DISPLAY
    SETTING). -> (active, last mode name, seconds waited). A NAK counts as not ACTIVE (the boot may still park the debug slave)."""
    import ddr_frame_test as T
    import unit_health as UH
    addr = SL.sym(Path(a.map), "isr_g_stModeInfo")
    name, t0 = "no answer", time.monotonic()
    d = T.Dbg(a.unit, a.bus)
    try:
        while True:
            t = time.monotonic()
            try:
                ms = UH.decode_mode(d.block(addr, 1))
                name = UH.MODE_NAMES[ms] if ms < len(UH.MODE_NAMES) else f"mode {ms}"
                if ms == UH.MODE_ACTIVE:
                    return True, name, round(t - t0, 2)
            except OSError:
                name = "no answer"
            if t - t0 >= limit_s:
                return False, name, round(t - t0, 2)
            while time.monotonic() - t < POLL_S:
                pass
    finally:
        d.io.close()


def image(a) -> int:
    """The unit rewrites image sectors from the frame with one writer copy (--copy a: 0x14, bank 14; b: 0x16, bank 13), boot_last order; the run
    ends in a self-reset. --run k: the k-th run of install_runs (dev.py drives both). Without --changed-from: the running image, every sector
    the copy may write (identical content, no byte changes)."""
    shared = Path(a.image).read_bytes()
    img = unit_image(shared, a.unit)
    secs, skipped = image_sectors(img)
    if a.changed_from:                           # install a new image: only the sectors that differ from the running one
        old = unit_image(Path(a.changed_from).read_bytes(), a.unit)
        import vf_writer as VW
        if not (VW.copy_ok(old, "a") and VW.copy_ok(old, "b")):
            raise SystemExit(f"refused: {Path(a.changed_from).name} has no dual writer (copies A / B, #403): the layout migration is one I2C full "
                             "flash (dev.py flash); nothing sent")
        gone =[i for i in range(min(len(img), IMG_END) // F.SECTOR) if img[i * F.SECTOR:(i + 1) * F.SECTOR] != old[i * F.SECTOR:(i + 1) * F.SECTOR]
                and i not in secs and not any(s.startswith(f"{i:#x}:") for s in skipped)]
        if gone:
            raise SystemExit(f"refused: sectors {[hex(i) for i in gone]} are blank in {Path(a.image).name} but not in the running image "
                             "(the frame lists non-blank sectors only); nothing sent")
        n0 = len(secs)
        secs = [i for i in secs if img[i * F.SECTOR:(i + 1) * F.SECTOR] != old[i * F.SECTOR:(i + 1) * F.SECTOR]]
        skipped.append(f"unchanged vs {Path(a.changed_from).name}: {n0 - len(secs)} of {n0}")
        if not secs:
            say("no changed sector in banks 0-14: nothing sent")
            (ROOT / "tmp/logs/video_flash_image.json").write_text(json.dumps({"image": a.image, "runs": 0, "nochange": True}))   # #434
            return 0
    runs = install_runs(secs)
    if a.run:
        if a.run > len(runs):
            say(f"run {a.run} of {len(runs)}: nothing to send")
            (ROOT / "tmp/logs/video_flash_image.json").write_text(json.dumps({"image": a.image, "runs": len(runs)}))   # no stale result for dev.py
            return 0
        key, secs = runs[a.run - 1]
        skipped.append(f"run {a.run}/{len(runs)}: copy {key.upper()}")
    else:
        key = a.copy
        own = [s for s in secs if s * F.SECTOR // 0x10000 == COPY_BANK[key]]
        secs = [s for s in secs if s not in own]
        if own:
            skipped.append(f"bank {COPY_BANK[key]} (copy {key.upper()}'s own): {len(own)} sector(s)")
    if a.part:                                   # k/n: the k-th of n runs over the boot_last order (bank 0 common in the last run)
        k, n = (int(x) for x in a.part.split("/"))
        order = E.sector_order(secs)
        size = -(-len(order) // n)
        secs = order[(k - 1) * size:k * size]
        skipped.append(f"part {k}/{n}: {len(secs)} of {len(order)} sectors")
    last_run = (not a.run or a.run == len(runs)) and (not a.part or a.part.split("/")[0] == a.part.split("/")[1])
    man = last_run and arm_ok(a.map)             # the executing image writes the device manifest last; earlier runs only invalidate it
    plan = E.plan(img, secs, None, SESSION, F.COPIES, manifest=man, man_of=shared)
    if man:
        skipped.append(f"device manifest of {Path(a.image).name} = last sector {E.MAN_SECTOR:#x} (no ISP step)")
    nsec = len(plan.header.sectors)
    pages = plan.header.pages
    pre = FW_REC_S * (len(plan.records) + nsec) if getattr(a, "verify", False) else 0.0     # the record pre-pass runs only with --verify (#485)
    typ = (nsec + man) * (SE_TYP_S + FW_REC_S) + pages * (FW_REC_S + PAGE_B * TBP_TYP_S)    # FF7B byte programs; no WRSR; + the manifest invalidation erase
    retry = SE_MAX_S + F.PAGES_PER_SECTOR * (FW_REC_S + PAGE_B * TBP_MAX_S)               # one sector retry (VF_WR_F_RETRY, #485)
    worst = (nsec + man) * (SE_MAX_S + FW_REC_S) + pages * (FW_REC_S + PAGE_B * TBP_MAX_S) + TW_MAX_S + retry   # byte-path fallback
    hold = round(PRE_READ_S + FW_FIXED_S + FW_MARGIN * (pre + worst), 1)
    say(f"stage 7 starting: {nsec} sectors ({pages} pages, {len(plan.records)} records), projected {pre + typ:.0f} s "
        f"(pre-pass {pre:.1f} s + write {typ:.1f} s at datasheet typ), datasheet worst {pre + worst:.0f} s, hold limit {hold} s; "
        f"image {Path(a.image).name}; skipped {skipped}; order boot_last, first {plan.header.sectors[0][0]:#x}, last {plan.header.sectors[-1][0]:#x}")
    after = SL.sym(Path(a.map_after), "g_stAwtoVf") if a.map_after else SL.sym(Path(a.map), "g_stAwtoVf")
    active, mode, waited = wait_active(a)
    say(f"mode state before the arm: {mode} after {waited} s (limit {ACTIVE_WAIT_S} s)")
    if not active:
        say(f"VERDICT IMAGE SELF-WRITE NOT SENT: the unit is not ACTIVE ({mode}) {waited} s after the wait start: no flash frame can land (#437)")
        (ROOT / "tmp/logs/video_flash_image.json").write_text(json.dumps({"image": a.image, "copy": key, "run": a.run, "runs": len(runs),
                                                                          "sectors": secs, "not_active": mode}))
        return 3
    res = _run_write(a, plan, COPY_TC[key], hold, POLL_IMAGE_S, addr_after=after)
    ok = (res.get("state") == 2 and res.get("why") == 0 and res.get("wr_done") == nsec and res.get("wr_pages") == pages
          and res.get("wr_bad") == 0 and res.get("wr_flags", 0) & WR_FLAGS_ALL == WR_FLAGS_ALL and res.get("copy") == (0 if key == "a" else 1))
    say(f"VERDICT {'IMAGE SELF-WRITE OK: copy ' + key.upper() + ', ' + str(nsec) + ' sectors erased, programmed and CRC-verified' + (' (device manifest last)' if man else '') + ', self-reset' if ok else 'IMAGE SELF-WRITE NOT OK'}"
        f"; copies after the run: A ok {res.get('a_ok')}, B ok {res.get('b_ok')}")
    if res.get("wr_flags", 0) & WR_F_RETRY:
        say("WARN a sector failed its read-back once and was rewritten from frame copy 1 by the byte path (VF_WR_F_RETRY, #485)")
    state, rescue = (None, False) if ok else unit_state(a, res, plan)
    (ROOT / "tmp/logs/video_flash_image.json").write_text(json.dumps({"image": a.image, "copy": key, "run": a.run, "runs": len(runs), "sectors": secs,
                                                                      "last": secs and E.sector_order(secs)[-1], "manifest": bool(man and ok), "result": res,
                                                                      "unit_state": state, "isp_rescue": rescue}))
    return 0 if ok else 1


def unit_state(a, res: dict, plan: E.Plan) -> tuple[str, bool]:
    """After a failed image run: what the unit is doing, and whether only ISP can recover it (#485). An erase = old / new banks mixed."""
    secs = [s for s, _m, _c in plan.header.sectors]
    done = res.get("wr_done")
    at = f"sector {secs[done]:#x} ({done + 1} of {len(secs)} in run order)" if isinstance(done, int) and done < len(secs) else f"{done} sectors done"
    why = f"{VF_WHY.get(res.get('why', -1), '?')}, why {res.get('why')}"
    erased = bool(res.get("wr_flags", 0) & WR_F_ERASED)
    if res.get("reset"):
        state, rescue = f"the run reset into the new image and reported {why}", False
    elif "state" not in res:
        state, rescue = "no result since the arm (copy wedged with EA = 0 before its first page, or 0x35 deaf); flash content unknown", True
    elif res["state"] == VF_ST_RUN:
        state, rescue = f"writer copy still RUN, no progress ({res.get('wr_pages')} pages) at {at}" + (": banks mixed old / new" if erased else ""), erased
    elif erased:
        state, rescue = (f"writer copy halted ({why}) at {at}: banks mixed old / new, MCU looping with EA = 0 "
                         "(0x35 reads XDATA, DDC/CI 0x37 deaf)"), True
    else:
        state, rescue = f"refused before any erase ({why}): flash unchanged, the running image is back (DDC/CI reachable)", False
    say(f"UNIT STATE: {state}" + (f"; {ISP_RESCUE.format(unit=a.unit)}" if rescue else ""))
    return state, rescue


def isp_read(a) -> int:
    """ISP read of one sector over the unit's bus (MCU halted), compare with blank / the test pattern; status register; scaler reset after."""
    import rtd_flash_sector as RS
    sector = int(a.sector, 0)
    want = (bytes([F.BLANK]) * F.SECTOR if a.expect == "blank" else Path(a.image).read_bytes()[sector:sector + F.SECTOR] if a.expect == "image"
            else E.test_pattern(sector // F.SECTOR))
    (ROOT / "tmp/logs").mkdir(parents=True, exist_ok=True)
    with open(ROOT / "tmp/logs/video_flash_isp.log", "a") as lg:
        RS.LOG = lg
        return _isp_read(a, RS, sector, want)


def _isp_read(a, RS, sector: int, want: bytes) -> int:
    import isostamp
    isp = RS.Rtd(a.bus)
    t0 = time.monotonic()
    isp.write(0x6F, 0x80)                        # ISP mode (rtd_flash_sector main)
    try:
        if not isp.read(0x6F) & 0x80:
            say("ISP mode not entered: nothing read")
            return 3
        jid = isp.common(RS.T_READ, 0x9F, nr=3).to_bytes(3, "big")
        sr = isp.status()
        got = [isp.read_flash(sector, F.SECTOR) for _ in range(2)]
        while got[-1] != got[-2] and len(got) < ISP_READS_MAX:          # NVIDIA I2C-over-AUX: a 64 B chunk now and then reads as zeros (2026-12-02)
            got.append(isp.read_flash(sector, F.SECTOR))
        cur = got[-1]
        if got[-1] != got[-2]:
            say(f"isp-read: {len(got)} reads, no two in a row equal")
    finally:
        try:
            isp.write(0xEE, 0x02)                # scaler reset: leaves ISP (as rtd_flash_sector); a dropped transfer is expected
        except OSError:
            pass
    nd = sum(x != y for x, y in zip(cur, want, strict=True))
    nb = sum(x != F.BLANK for x in cur)
    say(f"{isostamp.now()} isp-read {sector:#x}: JEDEC {jid.hex()}, status register {sr:#04x}, {nb} non-blank bytes, vs {a.expect}: {nd} bytes differ, "
        f"CRC32 {F.crc32(cur):#010x} (want {F.crc32(want):#010x}), {len(got)} reads (two in a row equal), {time.monotonic() - t0:.1f} s incl. ISP entry; scaler reset sent")
    ok = nd == 0                                 # SR is reported only: protected (old images) and open (Dan 2026-12-02) both pass
    say(f"VERDICT {'ISP READ-BACK EQUAL to ' + a.expect if ok else 'ISP READ-BACK DIFFERS from ' + a.expect}")
    return 0 if ok else 1


def fwrun(a) -> int:
    """Stage 3 on the unit: flash frame on screen, capture frozen, the firmware's own pre-validate (test cmd 0x12, nothing written to flash), result struct read back."""
    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    T.LOG = LOG
    img_path = Path(a.image)
    img = img_path.read_bytes()
    sectors = None if a.sectors == "all" else [int(x, 0) for x in a.sectors.split(",")]
    plan = E.plan(img, sectors, None, SESSION, F.COPIES)
    cap = Capture(a.map)
    E.write_frame(cap.frame(E.memory_levels(plan, FILLER_SEED)), C.FRAME_FILE)
    n_rec = len(plan.records) + len(plan.header.sectors)              # + one header re-read per sector
    hold = round(PRE_READ_S + FW_REC_S * n_rec * FW_MARGIN + FW_FIXED_S, 1)
    say(f"fw pre-validate: {len(plan.header.sectors)} sectors, {plan.header.pages} page records; hold limit {hold} s "
        f"({PRE_READ_S} + {FW_REC_S} s x {n_rec} records x {FW_MARGIN} + {FW_FIXED_S})")
    addr = SL.sym(Path(a.map), "g_stAwtoVf")
    d = T.Dbg(a.unit, a.bus)
    n_log = len(host_lines())
    proc = t_on = None
    res: dict = {}
    try:
        cap.mode(d, FT)
        t_on = time.monotonic()
        proc = C.pattern_start(FT, a.connector)
        while time.monotonic() - t_on < DRAW_WAIT_S and not any(" raw " in x for x in host_lines()[n_log:]):
            pass
        t = time.monotonic()
        while time.monotonic() - t < LAND_S:
            pass
        cap.freeze(d, FT)
        seq0 = parse_vf(d.block(addr, VF_BYTES))["seq"]
        FT.pwr(d.io, FT.TESTCMD, VF_TC)
        t_cmd = time.monotonic()
        while time.monotonic() - t_on < hold:
            res = parse_vf(d.block(addr, VF_BYTES))
            if res["seq"] != seq0 and res["state"] != VF_ST_RUN:
                break
        res["host_s"] = round(time.monotonic() - t_cmd, 2)
    finally:
        cap.release(d, FT, proc, t_on)
        d.io.close()
    n_sec = len(plan.header.sectors)
    ok = (res.get("state") == 2 and res["why"] == 0 and res["sectors"] == n_sec and res["pages"] == plan.header.pages
          and res["sec_ok"] == n_sec and res["lost"] == 0)
    say(f"firmware result: {res} ({VF_WHY.get(res.get('why', -1), '?')}); expected {n_sec} sectors, {plan.header.pages} pages")
    say(f"VERDICT {'FIRMWARE PRE-VALIDATE OK: every record CRC and every sector CRC matched, nothing written' if ok else 'FIRMWARE PRE-VALIDATE NOT OK'}")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("send", "check", "probe", "fw", "write", "isp-read", "image"))
    ap.add_argument("--part", help="image: k/n = the k-th of n runs (the pre-pass limit of a run, #403 stage 7)")
    ap.add_argument("--changed-from", help="image: the running image; only sectors that differ from it are sent (install a new image)")
    ap.add_argument("--engine", action="store_true", help="write: the bank-14 engine (EA = 0, test cmd 0x15) instead of the SDK path")
    ap.add_argument("--verify", action="store_true", help="write / image: the firmware decodes every record before the first erase (default: header + "
                    "address guard only, each record checked as it is written)")
    ap.add_argument("--copy", choices=("a", "b"), default="a", help="image: writer copy (a = bank 14, test cmd 0x14; b = bank 13, 0x16); its own bank is skipped")
    ap.add_argument("--run", type=int, help="image --changed-from: the k-th run of the dual-writer split (1 or 2; install_runs)")
    ap.add_argument("--map-after", help="image: map of the image the unit boots after the run's self-reset (default --map)")
    ap.add_argument("reads", nargs="?")
    ap.add_argument("--unit", type=int, default=3)
    ap.add_argument("--bus", type=int)
    ap.add_argument("--connector", default="DP-3")
    ap.add_argument("--image")
    ap.add_argument("--map", help="map of the running image: g_stAwtoVf (fw / write / image), g_stAwtoFrz = flash-frame capture (#418)")
    ap.add_argument("--sectors", default=",".join(map(str, SECTORS_DEFAULT)))
    ap.add_argument("--sector", default=hex(E.SCRATCH_ADDR), help="write / isp-read: flash address of the sector (write: the scratch sector only)")
    ap.add_argument("--expect", choices=("blank", "pattern", "image"), default="pattern", help="isp-read: compare with a blank sector, the test pattern or --image")
    ap.add_argument("--flip", choices=("auto", "on", "off"), default="auto", help="memory line L holds encoded line 1079 - L: per port and per run (#405); auto = look for the ladder of copy 0")
    ap.add_argument("--cap-s", type=float, help="screen hold; default 4.5 s, or computed from the plan with --record")
    ap.add_argument("--copy0", action="store_true", help="read all of copy 0 (ladder + every record) on port B, hold computed (Dan lifted the cap 2026-12-02)")
    ap.add_argument("--both", action="store_true", help="after the plan: ladder + header record 0 of copy 0 and 1 on port A and of copy 1 on port B (#405: every copy/port combination readable?)")
    ap.add_argument("--repeat", type=int, default=1, help="probe: repeat the line plan N times (does a line change during one hold?)")
    ap.add_argument("--rot-hold", action="store_true", help="send --regs: trial, rotation_cw180_en off while frozen, panel DCR samples, then back on (#418)")
    ap.add_argument("--regs", action="store_true", help="send: FRC buffer / freeze / rotation register snapshots around the freeze and in the hold (#418), tmp/logs/video_flash_regs.json")
    ap.add_argument("--record", type=int, help="read one whole record of copy 0 (k = 0 header, 1.. pages) instead of the sample: needs a ~15 s hold")
    a = ap.parse_args()
    if a.what == "check":
        return 0 if analyse(json.loads(Path(a.reads or READS).read_text())) else 1
    if a.what == "fw":
        return fwrun(a)
    if a.what == "write":
        return write(a)
    if a.what == "isp-read":
        return isp_read(a)
    if a.what == "image":
        return image(a)
    return probe(a) if a.what == "probe" else send(a)


if __name__ == "__main__":
    sys.exit(main())
