"""DRAM log host side (scripts/dram_log.py, sync_log.read_ring version 4, unit_log.Store.ingest_dram): DDR entry / header format, newest-entry scan,
virtual ring for the version 3 decoders, saver dedupe by absolute index."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dram_log as D
import sync_log as S
import unit_log as U

SLOTS, U0, HDR_U, EU = D.C["AWTO_DLOG_SLOTS"], D.C["AWTO_DLOG_UNITS0"], D.C["AWTO_DLOG_HDR_UNITS"], D.C["AWTO_DLOG_ENTRY_UNITS"]
GEN = 3


def burst(id_: int, arg: int, ms: int, val: int, a: int, boot: int, gen: int = GEN) -> bytes:
    b = bytes([id_, arg]) + ms.to_bytes(4, "big") + val.to_bytes(4, "big") + (a & 0xFFFFFF).to_bytes(3, "big") + bytes([gen, boot])
    return b + bytes([D._sum(b + b"\0")])


def header(hint: int, boot: int = 2, gen: int = GEN) -> bytes:
    b = b"DL" + bytes([1, gen, boot]) + hint.to_bytes(4, "big") + bytes(6)
    return b + bytes([D._sum(b + b"\0")])


class Ddr:
    def __init__(self):
        self.mem: dict[int, bytes] = {}

    def put(self, a: int, **kw) -> None:
        self.mem[U0 + (a % SLOTS) * EU] = burst(a=a, **kw)

    def __call__(self, u: int) -> bytes | None:
        return self.mem.get(u, bytes(16))                       # an unwritten burst reads as zeros; None = no answer


def fill(d: Ddr, n: int, boot: int = 2) -> None:
    for a in range(n):
        d.put(a, id_=0x01, arg=a & 0xFF, ms=1000 + a, val=a, boot=boot)


def test_header_and_entry_validate():
    d = Ddr()
    d.mem[HDR_U] = header(64)
    d.put(5, id_=0xE6, arg=1, ms=0x12345678, val=0xDEADBEEF, boot=2)
    assert D.header(d) == {"gen": GEN, "boot": 2, "hint": 64}
    e = D.entry(d, 5, GEN)
    assert (e["id"], e["arg"], e["ms"], e["val"], e["boot"]) == (0xE6, 1, 0x12345678, 0xDEADBEEF, 2)
    assert D.entry(d, 5, GEN + 1) is None                      # another generation (a cold power-up bumped it)
    assert D.entry(d, 6, GEN) is None                          # an empty slot
    d.mem[U0 + 5 * EU] = bytes([d.mem[U0 + 5 * EU][0] ^ 1]) + d.mem[U0 + 5 * EU][1:]
    assert D.entry(d, 5, GEN) is None                          # check byte
    d.mem[HDR_U] = header(64)[:15] + b"\0"
    assert D.header(d) is None


def test_slot_of_another_lap_is_not_the_entry():
    d = Ddr()
    d.put(SLOTS + 7, id_=1, arg=0, ms=0, val=0, boot=1)        # index SLOTS + 7 sits in slot 7
    assert D.entry(d, 7, GEN) is None
    assert D.entry(d, SLOTS + 7, GEN)["abs"] == SLOTS + 7


def test_newest_scans_forward_from_the_hint():
    d = Ddr()
    d.mem[HDR_U] = header(64)
    fill(d, 100)
    assert D.newest(d, D.header(d)) == 100
    fill(d, 64 + 2 * D.C["AWTO_DLOG_HINT_EVERY"] + 50)          # a hint further behind than the scan reach: stops at the reach, never past the end
    assert D.newest(d, D.header(d)) == 64 + 2 * D.C["AWTO_DLOG_HINT_EVERY"] + 2


def test_entries_newest_k_after_a_wrap():
    d = Ddr()
    d.mem[HDR_U] = header(SLOTS + 128)
    n = SLOTS + 200
    for a in range(n - 300, n):                                 # the ring has lapped: older slots hold the newer lap
        d.put(a, id_=1, arg=a & 0xFF, ms=a, val=a, boot=2)
    h = D.header(d)
    assert D.newest(d, h) == n
    got = D.entries(d, h, n, 50)
    assert [e["abs"] for e in got] == list(range(n - 50, n))


def test_decode_prints_ms_since_boot_and_episode_time():
    rows = S.load_rows(ROOT / "fw/awto/sync.tsv")
    ents = [{"abs": 0, "id": 0xC0, "arg": 1, "ms": 5, "val": 0, "boot": 1},
            {"abs": 1, "id": 0xC0, "arg": 2, "ms": 70000, "val": 5, "boot": 1}]
    out = D.decode(rows, ents)
    assert out[0].startswith("    0.005s:") and "power on" in out[0]
    assert out[1].startswith("   70.000s:")                      # 32 bit stamp: no 16 bit wrap at 65.5 s


def xdata_v4(seq: int, ep: int, head: int, pend: int, wr: int, tail: dict[int, bytes], old: int = 0) -> bytes:
    h = bytearray(S.V4_HDR)
    h[0:3] = b"SY\x04"
    h[3], h[4], h[12], h[13] = seq, ep, 88, 176
    h[14:19] = bytes([GEN, 2, pend, 0, head])
    h[19:23] = wr.to_bytes(4, "big")
    h[23] = old
    t = bytearray(S.V4_TAIL * S.V4_TL)
    for slot, e in tail.items():
        t[slot * S.V4_TL:slot * S.V4_TL + 8] = e
    return bytes(h + t)


def test_read_ring_v4_is_a_version3_ring_with_the_older_lines_from_the_ddr():
    d = Ddr()
    fill(d, 40)                                                 # 40 lines written; the newest 32 also in the tail (flushed), 0 pending
    tail = {a % S.V4_TAIL: bytes([1, a & 0xFF, 0, 1, 0, 0, 0, a]) for a in range(8, 40)}
    img = xdata_v4(seq=40, ep=10, head=40, pend=0, wr=40, tail=tail)
    S.DDR_UNIT = d
    try:
        raw = S.read_ring(lambda a, n: img[:n], 0)
    finally:
        S.DDR_UNIT = None
    h, _ = S.decode(raw, S.load_rows(ROOT / "fw/awto/sync.tsv"), whole=True)
    assert h["seq"] == 40 and len(h["events"]) == 40
    assert [e[1] for e in h["events"]] == list(range(40))     # older than the tail: DDR; in the tail: XDATA; oldest first
    assert S.read_ring.dram_missing == 0


def test_read_ring_v4_without_a_ddr_reader_leaves_older_lines_unwritten():
    tail = {a % S.V4_TAIL: bytes([1, a & 0xFF, 0, 1, 0, 0, 0, a]) for a in range(8, 40)}
    img = xdata_v4(seq=40, ep=10, head=40, pend=0, wr=40, tail=tail)
    S.DDR_UNIT = None
    raw = S.read_ring(lambda a, n: img[:n], 0)
    h, _ = S.decode(raw, S.load_rows(ROOT / "fw/awto/sync.tsv"), whole=True)
    assert [e[1] for e in h["events"]] == list(range(8, 40))   # the 32 tail lines; the 8 older ones are zero entries (skipped)
    assert S.read_ring.dram_missing == 8


def _tail_img(n: int, d: Ddr) -> bytes:
    """firmware state with n lines written (line a = arg a), all in the DDR, the newest 32 in the tail"""
    fill(d, n)
    tail = {a % S.V4_TAIL: bytes([1, a & 0xFF, 0, 1, 0, 0, 0, a]) for a in range(max(0, n - S.V4_TAIL), n)}
    return xdata_v4(seq=n, ep=0, head=n, pend=0, wr=n, tail=tail)


def test_tail_pushed_during_the_read_is_read_again_in_order():
    """#504: header read at 50 lines, tail chunks read after the firmware pushed 12 more: the stale header over newer slots
    printed the newer lines before the older ones and lost lines. A header re-read after the tail catches it; the read repeats."""
    d = Ddr()
    img50 = _tail_img(50, d)
    img62 = _tail_img(62, d)
    reads = iter([img62, img50[:S.V4_HDR] + img62[S.V4_HDR:], img62[:S.V4_HDR], img62, img62[:S.V4_HDR]])
    S.DDR_UNIT = d
    try:
        raw = S.read_ring(lambda a, n: next(reads)[:n], 0)
    finally:
        S.DDR_UNIT = None
    h, _ = S.decode(raw, S.load_rows(ROOT / "fw/awto/sync.tsv"), whole=True)
    assert not S.read_ring.torn
    assert [e[1] for e in h["events"]] == [a & 0xFF for a in range(62)]


def test_tail_still_changing_after_every_try_is_kept_and_flagged():
    d = Ddr()
    img50 = _tail_img(50, d)
    img62 = _tail_img(62, d)
    stale = img50[:S.V4_HDR] + img62[S.V4_HDR:]
    calls = []

    def rd(a, n):
        calls.append(n)
        return (stale if n > S.V4_HDR else img62[:S.V4_HDR])[:n]
    S.DDR_UNIT = d
    try:
        raw = S.read_ring(rd, 0)
    finally:
        S.DDR_UNIT = None
    assert S.read_ring.torn and raw is not None             # no line dropped, the caller is told
    assert len(calls) == 1 + 2 * S.RING_READ_TRIES          # bounded: the ring header, then tail + header per try


def test_saver_appends_by_absolute_index(tmp_path):
    s = U.Store("T1", tmp_path)

    def snap(lo: int, hi: int, boot: int = 2) -> dict:
        return {"dram": True, "serial": "T1", "read": "2026-11-22T10:00:00.000+10:00",
                "entries": [{"abs": a, "boot": boot, "ms": a, "id": 1, "val": a, "text": f"{a / 1000:9.3f}s:line {a}", "poll_wall": None} for a in range(lo, hi)]}

    assert len(s.ingest(snap(0, 10))) == 10
    assert s.ingest(snap(5, 10)) == []                          # re-read: nothing new
    out = s.ingest(snap(10, 13))
    assert [x.split()[2] for x in out] == ["10", "11", "12"]
    out = s.ingest(snap(20, 22))
    assert out[0].startswith("# ") and "gap: 7 entries" in out[0]


class SlowPort:
    """#413: MCU_DC port A over a slow bus. Every register poll costs `poll_s` (clock advanced by the fake); READ_FLAG answers come
    from `flags` per read command (a list of poll results), the data is a fixed 16 B burst."""

    def __init__(self, poll_s: float, flags: list[list[int]]):
        import ddr_frame_test as T
        import ddr_note_read as DN
        self.r, self.now, self.poll_s, self.flags, self.cmds = DN.regs(), 0.0, poll_s, flags, 0
        self.d = T.Dbg.__new__(T.Dbg)
        self.d.io, self.d.bus, self.d.n_tx = None, None, 0
        self.d._raw = lambda s: None
        self.d.rdv = self.rdv
        self.d.wr = self.wr
        self.d.block = lambda a, n: bytes(range(n))

    def clock(self) -> float:
        return self.now

    def wr(self, a: int, v: int) -> None:
        if a == self.r["AWTO_R_MCU_DC_CMD_A"] and v:
            self.cmds += 1

    def rdv(self, a: int) -> int:
        self.now += self.poll_s
        if a == self.r["AWTO_R_MCU_DC_READ_FLAG_A"]:
            seq = self.flags[min(self.cmds, len(self.flags)) - 1]
            return seq.pop(0) if len(seq) > 1 else seq[0]
        return 0


def test_port_poll_limit_counts_polls_started_after_it_and_a_taken_flag_is_read_again(monkeypatch):
    import ddr_frame_test as T
    monkeypatch.setattr(D, "log", lambda s: None)       # no fake expiries in tmp/logs/dram_log.log
    p = SlowPort(0.112, [[0, 1]])                       # NVIDIA: one poll (2 messages) ~112 ms > the 62.5 ms limit; flag up on the 2nd poll
    monkeypatch.setattr(T.time, "monotonic", p.clock)
    monkeypatch.setattr(D.time, "monotonic", p.clock)
    st: dict = {}
    assert D.ddr_reader(p.d, p.r, st)(0) is not None and st.get("expired") is None and st["repolls"] == 1
    p = SlowPort(0.112, [[0], [1]])                     # first read command never answers (flag taken), the second does
    monkeypatch.setattr(T.time, "monotonic", p.clock)
    monkeypatch.setattr(D.time, "monotonic", p.clock)
    st = {}
    assert D.ddr_reader(p.d, p.r, st)(0) is not None and st["expired"] == 1 and p.cmds == 2
    p = SlowPort(0.112, [[0], [0]])                     # both taken: unread after FLAG_TRIES commands
    monkeypatch.setattr(T.time, "monotonic", p.clock)
    monkeypatch.setattr(D.time, "monotonic", p.clock)
    assert D.ddr_reader(p.d, p.r, {})(0) is None and p.cmds == D.FLAG_TRIES


# --- #391: reads that overlap firmware port A ops / header rewrites

AT = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.UTC)
ROWS = S.load_rows(ROOT / "fw/awto/sync.tsv")


class Script(Ddr):
    """Ddr whose reads of a unit follow a script first: each queued value (16 B or None) answers one read, then the memory"""

    def __init__(self):
        super().__init__()
        self.q: dict[int, list] = {}
        self.reads: dict[int, int] = {}

    def __call__(self, u: int) -> bytes | None:
        self.reads[u] = self.reads.get(u, 0) + 1
        if self.q.get(u):
            return self.q[u].pop(0)
        return super().__call__(u)


def slot(a: int) -> int:
    return U0 + (a % SLOTS) * EU


def ring(n: int = 300) -> Script:
    d = Script()
    d.mem[HDR_U] = header(n - n % 64)
    fill(d, n)
    return d


def snap(d, **kw) -> dict:
    return D.snapshot(d, ROWS, kw.pop("last", None), None, "T1", None, AT, **kw)


def test_header_read_during_a_firmware_op_is_read_again():
    d = ring()
    d.q[HDR_U] = [d.mem[slot(299)]]                             # the host's read went to the firmware's entry address
    st: dict = {}
    assert D.header(d, st) == {"gen": GEN, "boot": 2, "hint": 256}
    assert st["retried"] == 1 and st["header_raw"] == d.mem[slot(299)].hex()


def test_whole_read_survives_one_bad_header_read_and_one_bad_entry_read():
    """#391: one read showed 2276 valid instead of ~5142: a bad header / entry read must not shrink the result"""
    d = ring()
    d.q[HDR_U] = [header(256)[:15] + b"\0"]                    # torn / other burst on the first header read
    d.q[slot(100)] = [d.mem[slot(101)]]                        # entry 100's read gets entry 101's burst once
    s = snap(d)
    assert s["status"] == "ok" and [e["abs"] for e in s["entries"]] == list(range(300)) and s["end"] == 300
    assert s["retried"] == 2 and D.report(s)[0].startswith("dram log: 2 bad burst read(s)")


def test_header_never_valid_is_an_error_not_an_empty_log():
    d = ring()
    d.mem[HDR_U] = bytes(range(16))
    s = snap(d)
    assert s["status"] == "error" and s["entries"] == [] and "no valid DDR log header" in s["error"]


def test_unread_slot_holds_the_cursor_and_the_saver_reads_it_again(tmp_path):
    d = ring(40)
    d.q[slot(30)] = [None] * D.READ_TRIES                       # the port never answered for entry 30
    s = snap(d, since=20, wr=40)
    assert s["status"] == "partial" and s["missing"] == [[30, 31, "unread"]] and s["end"] == 30
    assert [e["abs"] for e in s["entries"]] == [a for a in range(20, 40) if a != 30]
    st = U.Store("T1", tmp_path)
    st.state.write_text(json.dumps({"abs": 19, "gen": GEN}))
    out = st.ingest({"dram": True, **s})
    assert [x.split()[2] for x in out] == [str(a) for a in range(20, 30)]          # stops before the hole
    out = st.ingest({"dram": True, **snap(d, since=30, since_gen=GEN)})            # next poll: the slot answers now
    assert [x.split()[2] for x in out] == [str(a) for a in range(30, 40)]


def test_overwritten_run_is_a_gap_read_once_per_slot_and_passed():
    d = ring(300)
    for a in range(100, 200):                                   # pixel data over the ring (a frame capture)
        d.mem[slot(a)] = bytes([0x08, 0x58, a & 0xFF]) + bytes(13)
    s = snap(d, since=50)
    assert s["status"] == "partial" and s["missing"] == [[100, 200, "other"]] and s["end"] == 300
    assert sum(d.reads.get(slot(a), 0) for a in range(100, 200)) == 2 + 99          # the first slot twice (stable), the run once each
    assert "overwritten" in D.report(s)[0]


def test_generation_change_during_the_read_is_an_error():
    d = ring()
    d.q[HDR_U] = [header(256)]
    d.mem[HDR_U] = header(0, boot=0, gen=GEN + 1)               # a cold power-up between the two header reads
    s = snap(d, wr=300)
    assert s["status"] == "error" and "generation" in s["error"] and s["entries"] == []


def test_cursor_of_another_generation_restarts_at_the_oldest_entry():
    d = ring(40)
    s = snap(d, since=500, since_gen=GEN - 1)
    assert s["cursor_reset"] and [e["abs"] for e in s["entries"]] == list(range(40))
    s = snap(d, since=500)                                      # same generation, past the ring end (index restart): reset too
    assert s["cursor_reset"] and s["entries"][0]["abs"] == 0
    s = snap(d, since=30, since_gen=GEN)
    assert not s["cursor_reset"] and [e["abs"] for e in s["entries"]] == list(range(30, 40))


def test_saver_keeps_its_cursor_on_an_error_and_marks_a_new_generation(tmp_path):
    st = U.Store("T1", tmp_path)
    st.state.write_text(json.dumps({"abs": 500, "gen": GEN - 1}))
    with pytest.raises(OSError):
        st.ingest({"dram": True, "status": "error", "error": "x", "entries": [], "read": "r"})
    assert json.loads(st.state.read_text())["abs"] == 500
    out = st.ingest({"dram": True, **snap(ring(10), since=501, since_gen=GEN - 1)})
    assert out[0].startswith("# ") and "generation" in out[0] and len(out) == 11
    assert json.loads(st.state.read_text()) | {"read": None} == {"abs": 9, "gen": GEN, "read": None}


def test_ring_end_never_answering_is_an_error():
    d = ring(300)
    d.q[slot(300)] = [None] * D.READ_TRIES
    s = snap(d)
    assert s["status"] == "error" and "ring end unknown" in s["error"]
