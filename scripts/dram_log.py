#!/usr/bin/env python3
"""DRAM log (docs/dram-log-design.md): the sync ring's history in the DDR, read over the debug link or from the sim's DDR model.

usage: dram_log.py --unit N --bus B --map MAP [--last K | --boot N | --all] [--json]
  Reads the DDR header burst and the entries (16 B burst each, MCU_DC port A, as fw/log/hostnote.c) and prints the decoded lines
  per boot as the console: real time (uptime of that boot; host clock for the current boot when synced), +delta (32 bit, no wrap logic).
library: ddr_reader(dbg) -> read_burst(units) -> 16 B memory order; entry(read, abs, gen) -> dict | None;
         header(read) -> dict | None; newest(read, hdr) -> next absolute index; entries(read, hdr, nxt, count) -> [dict];
         snapshot(...) -> dict with status ok / partial / error, end = the next cursor; report(snap) -> status lines.
         A burst that fails its check is read again (READ_TRIES, #391); header before and after the range (generation check)
Log: ./tmp/logs/dram_log.log
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _log import log_line as _log_line
from _repo import ROOT

HDRH = ROOT / "fw/sdk/Project/Header/RL6449_Project.h"
LOG = ROOT / "tmp/logs/dram_log.log"
CHECK = 0x5A                      # fw/log/hostnote.c AWTO_DLOG_CHECK
HDR_ID, HDR_VER = b"DL", 1


def hdef(name: str) -> int:
    m = re.search(rf"^#define\s+{name}\s+\(?(0x[0-9A-Fa-f]+|\d+)", HDRH.read_text(), re.MULTILINE)
    if not m:
        raise SystemExit(f"{name} not in {HDRH.name}")
    return int(m.group(1), 0)


C = {n: hdef(n) for n in ("AWTO_DLOG_SLOTS", "AWTO_DLOG_UNITS0", "AWTO_DLOG_HDR_UNITS", "AWTO_DLOG_ENTRY_UNITS", "AWTO_DLOG_HINT_EVERY")} \
    if "AWTO_DLOG_SLOTS" in HDRH.read_text() else {}


def log(s: str) -> None:
    _log_line(s, LOG, stamp_stdout=False)


def _sum(b: bytes) -> int:
    x = CHECK
    for v in b[:15]:
        x ^= v
    return x


READ_TRIES = 3                    # reads per burst that fails its check: a firmware port A op between the host's address and command
                                  # writes makes the host read another burst (#391); a read again gets the right one


def _try(read, u: int, ok, stats: dict | None, tries: int = READ_TRIES) -> tuple[bytes | None, str]:
    """(16 B that pass ok | None, why): 'ok'; 'unread' = no answer from the port; 'other' = the same wrong bytes twice (the slot
    holds something else; tries 1: wrong bytes once); 'unstable' = different wrong bytes on every read"""
    seen: list[bytes | None] = []
    stable = False
    for _ in range(tries):
        try:
            b = read(u)
        except OSError:
            b = None
        b = bytes(b) if b is not None and len(b) == 16 else None
        if b is not None and ok(b):
            if stats is not None and seen:
                stats["retried"] = stats.get("retried", 0) + len(seen)     # bad reads before a good one (#391)
            return b, "ok"
        stable = b is not None and (b in seen or tries == 1)
        seen.append(b)
        if stable:
            break                                        # reading again changes nothing
    if all(x is None for x in seen):
        return None, "unread"
    return None, "other" if stable else "unstable"


def header(read, stats: dict | None = None) -> dict | None:
    """the DDR header; None when no read passes its check. stats: 'header' = why (see _try), 'header_raw' = the first bad read (#391)"""
    bad: list[bytes] = []

    def ok(b: bytes) -> bool:
        good = b[:2] == HDR_ID and b[2] == HDR_VER and _sum(b) == b[15]
        if not good:
            bad.append(b)
        return good

    b, why = _try(read, C["AWTO_DLOG_HDR_UNITS"], ok, stats)
    if stats is not None:
        stats["header"] = why
        if bad:
            stats.setdefault("header_raw", bad[0].hex())
    if b is None:
        return None
    return {"gen": b[3], "boot": b[4], "hint": int.from_bytes(b[5:9], "big")}


def signed32(x: int) -> int:
    """fw ms of a line made before the Timer2 start is stored re-based below 0 (two's complement)"""
    return x - (1 << 32) if x >= 1 << 31 else x


def entry_why(read, a: int, gen: int, stats: dict | None = None, tries: int = READ_TRIES) -> tuple[dict | None, str]:
    """(entry with absolute index a of generation gen | None, why: see _try)"""
    u = C["AWTO_DLOG_UNITS0"] + (a % C["AWTO_DLOG_SLOTS"]) * C["AWTO_DLOG_ENTRY_UNITS"]
    b, why = _try(read, u, lambda b: _sum(b) == b[15] and int.from_bytes(b[10:13], "big") == a & 0xFFFFFF and b[13] == gen, stats, tries)
    if b is None:
        return None, why
    return {"abs": a, "id": b[0], "arg": b[1], "ms": int.from_bytes(b[2:6], "big"), "val": int.from_bytes(b[6:10], "big"), "boot": b[14]}, why


def entry(read, a: int, gen: int, stats: dict | None = None) -> dict | None:
    """DDR entry with absolute index a of generation gen; None when the slot holds something else (or no read answered)"""
    return entry_why(read, a, gen, stats)[0]


class ReadError(OSError):
    """no consistent read (header, ring end, generation): the caller keeps its cursor and reads again later"""


def newest(read, hdr: dict, ahead: int | None = None, stats: dict | None = None) -> int:
    """index of the next entry to be written: scan forward from the header hint over slots that carry the expected index.
    A slot that never answered is not the end: ReadError"""
    a = hdr["hint"]
    for _ in range(ahead or 2 * C["AWTO_DLOG_HINT_EVERY"] + 2):
        e, why = entry_why(read, a, hdr["gen"], stats)
        if e is None:
            if why != "other":
                raise ReadError(f"ring end unknown: entry {a} {why} after {READ_TRIES} reads")
            break
        a += 1
    return a


FLAG_TRIES = 2                    # read commands per burst: the first READ_FLAG can be taken by the firmware's own port A op (#413)
PROGRESS_N = 100                  # entries between progress lines: ~1.3 s at the measured 77.7 entries/s (unit 3, 2026-11-27), a reader's stall guard sees them


def entries(read, hdr: dict, nxt: int, count: int, first: int | None = None, progress=None, stats: dict | None = None,
            missing: list | None = None) -> list[dict]:
    """the newest `count` entries (oldest first), or `count` from abs index `first` on; fewer when the ring is young or an older slot
    no longer validates. progress(done, total): every PROGRESS_N entries. missing: gets [first, end, why] runs of slots without the entry"""
    a0 = max(0, nxt - min(count, C["AWTO_DLOG_SLOTS"])) if first is None else max(first, nxt - C["AWTO_DLOG_SLOTS"], 0)
    a1 = nxt if first is None else min(nxt, max(first, 0) + count)
    out: list[dict] = []
    missing = [] if missing is None else missing
    n = [0, 0]                                           # bursts read, bursts at the last progress line

    def rd(u: int):
        n[0] += 1
        return read(u)

    for a in range(a0, a1):
        run = bool(missing) and missing[-1][1] == a and missing[-1][2] == "other"
        e, why = entry_why(rd, a, hdr["gen"], stats, 1 if run else READ_TRIES)     # interleaved reads hit single slots; a run of
        if e is not None:                                                           # overwritten slots: one read each (job limits)
            out.append(e)
        elif missing and missing[-1][1] == a and missing[-1][2] == why:
            missing[-1][1] = a + 1
        else:
            missing.append([a, a + 1, why])
        if progress and ((a - a0 + 1) % PROGRESS_N == 0 or n[0] - n[1] >= PROGRESS_N):     # every PROGRESS_N entries or bursts
            n[1] = n[0]
            progress(a - a0 + 1, a1 - a0)
    return out


def ddr_reader(d, r: dict, stats: dict | None = None):
    """read_burst(units) over a Dbg-like object (rd / wr / block); the port registers `r` from AwtoRegs.h. A failed read returns None"""
    from ddr_note_read import hdef as ndef
    from ddr_note_read import port_wait_s

    lim = port_wait_s()

    def expired(op: str, u: int, n: int, s: float, last: bool) -> None:
        if stats is not None:
            stats["expired"] = stats.get("expired", 0) + 1
        log(f"DDR read unit {u:#x}: {op} not seen in {lim * 1000:.1f} ms (limit), {n} polls, {s * 1000:.1f} ms elapsed: "
            + ("entry unread" if last else "read issued again"))

    def burst(u: int, last: bool) -> tuple[bytes | None, int, bool]:
        """(16 B | None, polls beyond the first, READ_FLAG expired: worth issuing again)"""
        ok, n, s = d.poll(r["AWTO_R_MCU_DC_CMD_A"], r["AWTO_F_MCU_DC_CMD_A_DDR_A_CMD"], 0, lim)
        if not ok:
            expired("CMD idle", u, n, s, True)
            return None, n - 1, False
        extra = n - 1
        for reg, sh in (("AWTO_R_MCU_DC_ADDR_H_A", 24), ("AWTO_R_MCU_DC_ADDR_M_A", 16), ("AWTO_R_MCU_DC_ADDR_L_A", 8), ("AWTO_R_MCU_DC_ADDR_A", 0)):
            d.wr(r[reg], (u >> sh) & 0xFF)
        d.wr(r["AWTO_R_MCU_DC_CMD_A"], ndef("AWTO_DDRN_CMD_READ"))
        ok, n, s = d.poll(r["AWTO_R_MCU_DC_READ_FLAG_A"], ndef("AWTO_DDRN_READ_FLAG"), ndef("AWTO_DDRN_READ_FLAG"), lim)
        if not ok:
            expired("READ_FLAG", u, n, s, last)
            return None, extra + n - 1, True
        return d.block(r["AWTO_R_MCU_DC_DATABUF_R_00_A"], 16), extra + n - 1, False     # one block read, not 16 byte-path reads

    def read_burst(u: int) -> bytes | None:
        t0, extra = time.monotonic(), 0
        try:
            for k in range(FLAG_TRIES):                  # a firmware port A op in our window takes the READ_FLAG (#413): issue again
                buf, x, again = burst(u, k == FLAG_TRIES - 1)
                extra += x
                if not again:
                    break
        except OSError:
            return None
        if buf is None:
            return None
        if stats is not None:
            stats["bursts"] = stats.get("bursts", 0) + 1
            stats["s"] = stats.get("s", 0.0) + time.monotonic() - t0
            stats["repolls"] = stats.get("repolls", 0) + extra           # polls beyond the first (port busy / flag late)
        half = ndef("AWTO_DDRN_HALF")
        return bytes(buf[(j + half) % 16] for j in range(16))

    return read_burst


def decode(rows: list[dict], ents: list[dict]) -> list[str]:
    """one decoded line per entry, oldest first: `ms since boot` + sync_log.line's text; the episode time of `sync DONE` etc. is relative to the
    episode start (the BEGIN entry, 0 for a power-on episode) as on the console"""
    import sync_log as S
    out, t0, boot = [], 0, None
    for e in ents:
        if e["boot"] != boot:
            boot, t0 = e["boot"], 0
        if e["id"] == 0xC0:                                  # AWTO_SYNC_EV_BEGIN: arg = kind (1 power on: the episode prints ms since reset)
            t0 = 0 if e["arg"] == 1 else e["ms"]
        v = e["val"]
        ln = S.line(rows, (e["id"], e["arg"], e["ms"] & 0xFFFF, ((S.NOTE_DDR(v) if S.NOTE_DDR else None) or "text overwritten") if e["id"] == S.NOTE_EV else v), t0 & 0xFFFF)
        ms = e["ms"] - (1 << 32 if e["ms"] >= 1 << 31 else 0)          # lines made before the Timer2 start are re-based: a few ms below 0
        out.append(f"{ms / 1000:9.3f}s:{ln.split(':', 1)[1]}")
    return out


def snapshot(read, rows: list[dict], last: int | None, boot: int | None, serial: str | None, fw_now: int | None, read_at, since: int | None = None,
             wr: int | None = None, count: int | None = None, progress=None, since_gen: int | None = None, stats: dict | None = None) -> dict:
    """machine form (unit_log.py): header, the entries asked for with abs index, boot, fw ms, text, host time of the read for the current boot.
    since + count: a page of `count` entries from abs index since (a history view); since alone: everything after it (the saver).
    since_gen: the generation `since` belongs to; another one (or since past the ring end) restarts at the oldest kept entry (cursor_reset).
    status: 'ok' | 'partial' (missing: [first, end, why] runs) | 'error' (no entries; the caller keeps its cursor, #391).
    end: the cursor for the next read: entries below it are read or stably something else; an unread / unstable slot holds it"""
    import datetime as dt
    st = stats if stats is not None else {}
    base = {"serial": serial, "read": read_at.isoformat(timespec="milliseconds"), "slots": C["AWTO_DLOG_SLOTS"], "entries": [], "status": "error"}
    h = header(read, st)
    if h is None:
        return {**base, "error": f"no valid DDR log header in {READ_TRIES} reads ({st.get('header')}; first read {st.get('header_raw')})"}
    base.update(gen=h["gen"], boot=h["boot"])
    try:
        # wr = the firmware's write index from its XDATA header (one block read): saves the forward scan from the header hint (up to 130 bursts)
        nxt = wr if wr is not None and wr >= h["hint"] and (wr == 0 or entry(read, wr - 1, h["gen"], st) is not None) else newest(read, h, stats=st)
    except ReadError as e:
        return {**base, "error": str(e)}
    reset = since is not None and ((since_gen is not None and since_gen != h["gen"]) or since > nxt)
    if reset:
        since = max(0, nxt - C["AWTO_DLOG_SLOTS"])          # a new generation reuses the indexes: all of it
    missing: list = []
    page = count
    count = C["AWTO_DLOG_SLOTS"] if (last is None or boot is not None) else last
    if since is not None and page is not None:              # one page of the history
        ents = entries(read, h, nxt, page, since, progress, st, missing)
        end = min(nxt, since + page)
    else:
        if since is not None:                                # the saver: only what came after the last entry it has
            count = max(0, nxt - since)
        ents = entries(read, h, nxt, count, None, progress, st, missing)
        end = nxt
    h2 = header(read, st)                                   # header again: a generation change during the read voids it (the hint moves: normal)
    if h2 is None or h2["gen"] != h["gen"]:
        return {**base, "error": f"DDR log header {'unreadable' if h2 is None else 'generation ' + str(h2['gen'])} after the read "
                                 f"(generation {h['gen']} before it): read again"}
    end = next((m[0] for m in missing if m[2] != "other"), end)
    if boot is not None:
        ents = [e for e in ents if e["boot"] == boot]
    lines = decode(rows, ents)
    out = []
    for e, ln in zip(ents, lines):
        poll = None
        if fw_now is not None and e["boot"] == h["boot"]:
            poll = (read_at - dt.timedelta(milliseconds=fw_now - signed32(e["ms"]))).isoformat(timespec="milliseconds")   # before Timer2: < 0
        out.append({"abs": e["abs"], "boot": e["boot"], "ms": e["ms"], "id": e["id"], "arg": e["arg"], "val": e["val"], "text": ln, "poll_wall": poll})
    return {**base, "status": "partial" if missing else "ok", "next": nxt, "end": end, "fw_now": fw_now, "entries": out, "missing": missing,
            "cursor_reset": reset, "boot_after": h2["boot"], "retried": st.get("retried", 0)}


def report(snap: dict) -> list[str]:
    """the status lines of a snapshot: error, re-reads, missing runs, cursor reset (one line each; nothing for a clean read)"""
    if snap["status"] == "error":
        return [f"dram log: read failed: {snap['error']}"]
    out = []
    if snap.get("retried"):
        out.append(f"dram log: {snap['retried']} bad burst read(s), right when read again (a firmware port A op between the host's writes, #391)")
    for a, b, why in snap.get("missing", []):
        out.append(f"dram log: entries {a}..{b - 1} ({b - a}) not readable: "
                   + ("the slot holds other data (overwritten)" if why == "other" else f"{why} after {READ_TRIES} reads; the next read starts here"))
    if snap.get("cursor_reset"):
        out.append(f"dram log: cursor reset: generation {snap['gen']} (index restart), read from its oldest kept entry")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--unit", type=int, default=3)
    ap.add_argument("--bus", type=int)
    ap.add_argument("--map", type=Path, required=True)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--last", type=int, default=64)
    g.add_argument("--all", action="store_true")
    g.add_argument("--boot", type=int, help="only the entries of this boot counter value (newest boot = header boot)")
    a = ap.parse_args()
    import ddr_frame_test as T
    import ddr_note_read as DN
    import sync_log as S

    d = T.Dbg(a.unit, a.bus)
    stats: dict = {}
    rd = ddr_reader(d, DN.regs(), stats)
    rows = S.load_rows(a.tsv if hasattr(a, "tsv") and a.tsv else S.tsv_for(a.map))
    import datetime as dt
    snap = snapshot(rd, rows, None if a.all or a.boot is not None else a.last, a.boot, None, None, dt.datetime.now().astimezone())
    for ln in report(snap):
        log(ln)
    if snap["status"] == "error":
        return 2
    log(f"dram log: gen {snap['gen']} boot {snap['boot']} next index {snap['next']} (wraps {snap['next'] // C['AWTO_DLOG_SLOTS']}), "
        f"{len(snap['entries'])} entries read, {stats.get('bursts', 0)} bursts in {stats.get('s', 0):.1f} s")
    for ln in con_lines(rows, snap["entries"], snap["boot"]):
        log(ln)
    return 0


def con_lines(rows: list[dict], ents: list[dict], cur_boot: int, ht: dict | None = None, boot_base: int | None = None) -> list[str]:
    """entries as the console shows them (sync_log.con_rows: real time, +delta, joined groups), "--- boot N" per boot, abs index first.
    boot_base: g_usAwtoBootBase of the current boot (its zero when its Timer2 start line is not among ents)"""
    import sync_log as S
    evs = [(e["id"], e["arg"], e["ms"] & 0xFFFF, e["val"]) for e in ents]
    ts = [(S.signed32(e["ms"]), True) for e in ents]
    lines = [e["text"] for e in ents] if all("text" in e for e in ents) else decode(rows, ents)   # snapshot texts: decoded while the link was open
    rs = S.con_rows(evs, [x.split(":", 1)[1] for x in lines], ts, ht, [e["boot"] for e in ents], cur_boot, boot_base=boot_base)
    out, boot = [], None
    for r, ln in zip(rs, S.row_lines(rs, ts, evs)):        # 32-bit times: no wrap row, one line per row
        e = ents[r["i"][0]]
        if e["boot"] != boot:
            boot = e["boot"]
            out.append(f"--- boot {boot}")
        out.append(f"  {e['abs']:6d} {ln}")
    return out


if __name__ == "__main__":
    sys.exit(main())
