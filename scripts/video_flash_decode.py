#!/usr/bin/env python3
"""Reference decoder of the flash-over-video frame (awto-ddc#403, stage 1, offline): defines the format, tests the encoder, models the firmware loop.

usage: video_flash_decode.py (--reads READS.json | --dump MEM.bin) --burst-tries N --ports b[,a] [--copies 7] [--out IMAGE.bin] [--base OLD_IMAGE]
- --reads: a ddr_capture_check reads file (addr in 8 B units, hex = 16 B as MCU_DC returns it: halves swapped; a null hex = read timeout).
- --dump: block 1 stored bytes in memory order (12 441 600 B), as a simulated or captured DDR image; both ports see the same bytes.
- --burst-tries and --ports are required, no default: retry limits are Dan's open question Q2 (#403).
- Per record: ports in the given order, copies 0..N-1; the first copy whose CRC32 + sync + tag check passes wins. Nothing of a failing record is used.
- Exit 0 only if every record was recovered and every sector CRC32 matches the header table. --out writes the sent sectors over --base (or 0xFF).
Log: ./tmp/logs/video_flash_decode.log
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/video_flash_decode.log"


def say(s: str) -> None:
    _log_line(s, LOG)


def port_remap(remap, port):
    """The burst remap of one port: remap may be None, one callable for every port, or a dict port -> callable / None."""
    if isinstance(remap, dict):
        remap = remap.get(port)
    return remap or (lambda b: b)


class Ddr(Protocol):
    def read_burst(self, port: str, burst: int) -> bytes | None:
        """16 B as the MCU_DC read returns them (data order in format 2), None = read-flag timeout."""


class DumpDdr:
    """Both ports from one memory-order byte array (chip B repeats chip A)."""

    def __init__(self, mem: np.ndarray):
        self.mem = mem

    def read_burst(self, port: str, burst: int) -> bytes | None:
        return F.swap_halves(self.mem[burst * 16:burst * 16 + 16].tobytes())


class ReadsDdr:
    """ddr_capture_check reads file: unit address // 2 = burst index; bursts not sampled read as timeouts.
    A read with a "port" key answers only that port; without one it answers both (chip B repeats chip A)."""

    def __init__(self, reads: list[dict], remap=None):
        """remap: DDR burst -> encoded burst (an involution, e.g. a vertical line flip); None = identity.
        Or a dict port -> that (a port missing = identity): the two chips can be flipped differently (#405)."""
        m = lambda r: port_remap(remap, r.get("port"))(r["addr"] // 2)
        self.d = {(r.get("port"), m(r)): bytes.fromhex(r["hex"]) for r in reads if r.get("hex")}
        self.tried = {(r.get("port"), m(r)) for r in reads}     # includes real read-flag timeouts (hex null)

    def attempted(self, port: str, burst: int) -> bool:
        """False = the burst was never read in this run (not a timeout; #405 copy 1 was simply not sampled)."""
        return (port, burst) in self.tried or (None, burst) in self.tried

    def read_burst(self, port: str, burst: int) -> bytes | None:
        return self.d.get((port, burst)) or self.d.get((None, burst))


@dataclass(frozen=True)
class Policy:
    """No defaults: the retry count and the port order are decisions (#403 Q2)."""
    burst_tries: int                # reads of one burst before the record attempt fails
    ports: tuple[str, ...]          # order tried per record, e.g. ("b", "a")
    copies: int = F.COPIES


@dataclass
class Attempt:
    port: str
    copy: int
    why: str                        # "ok" or the refusal


@dataclass
class Result:
    header: F.Header | None = None
    pages: dict[int, bytes] = field(default_factory=dict)      # tag -> 256 B, only CRC-verified records
    attempts: dict[int, list[Attempt]] = field(default_factory=dict)
    lost: list[int] = field(default_factory=list)              # record indexes with no good copy
    bad_sectors: list[int] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    sectors: dict[int, bytes] = field(default_factory=dict)    # only sectors whose CRC32 matches the header

    @property
    def ok(self) -> bool:
        return self.header is not None and not self.lost and not self.bad_sectors and not self.errors

    def image(self, base: bytes | None = None, size: int | None = None) -> bytes:
        if not self.ok:
            raise ValueError("decode failed: " + "; ".join(self.errors or [f"{len(self.lost)} lost records, bad sectors {self.bad_sectors}"]))
        n = size or (len(base) if base else (max(self.sectors) + 1) * F.SECTOR)
        img = bytearray(base if base else bytes([F.BLANK]) * n)
        for s, d in self.sectors.items():
            img[s * F.SECTOR:(s + 1) * F.SECTOR] = d
        return bytes(img)


class Reader:
    def __init__(self, ddr: Ddr, pol: Policy):
        self.ddr, self.pol = ddr, pol
        self.thr: dict[tuple[str, int], np.ndarray | str] = {}

    def _burst(self, port: str, b: int) -> bytes | None:
        for _ in range(self.pol.burst_tries):
            g = self.ddr.read_burst(port, b)
            if g is not None:
                return g                                # format 2: reads are in data order (the host pre-swapped the halves)
        return None

    def _thr(self, port: str, c: int) -> np.ndarray | str:
        k = port, c
        if k not in self.thr:
            at = F.copy_base(c, self.pol.copies)
            raw = [self._burst(port, at + i) for i in range(F.LADDER_BURSTS)]
            if None in raw:
                seen = getattr(self.ddr, "attempted", lambda p, b: True)
                self.thr[k] = "ladder read timeout" if any(seen(port, at + i) for i in range(F.LADDER_BURSTS)) else "ladder not read"
            else:
                self.thr[k] = F.thresholds(np.frombuffer(b"".join(raw), np.uint8))
        return self.thr[k]

    def record(self, port: str, c: int, k: int, sync: bytes) -> tuple[int, bytes] | str:
        thr = self._thr(port, c)
        if isinstance(thr, str):
            return thr
        at = F.record_burst(c, k, self.pol.copies)
        raw = []
        for i in range(F.REC_BURSTS):
            g = self._burst(port, at + i)
            if g is None:
                seen = getattr(self.ddr, "attempted", lambda p, b: True)
                return "burst timeout" if seen(port, at + i) else "burst not read"
            raw.append(g)
        stored = np.frombuffer(b"".join(raw), np.uint8)
        lv = F.decode_symbols(stored, (at * F.BURST_SYM) % 3, thr)
        return F.unpack_record(F.from_symbols(lv), sync)

    def best(self, k: int, sync: bytes, want_tag: int | None, att: list[Attempt]) -> tuple[int, bytes] | None:
        for port in self.pol.ports:
            for c in range(self.pol.copies):
                r = self.record(port, c, k, sync)
                if not isinstance(r, str) and want_tag is not None and r[0] != want_tag:
                    r = "tag mismatch"
                att.append(Attempt(port, c, "ok" if not isinstance(r, str) else r))
                if not isinstance(r, str):
                    return r
        return None


def decode(ddr: Ddr, pol: Policy) -> Result:
    res, rd = Result(), Reader(ddr, pol)
    att: list[Attempt] = []
    r0 = rd.best(0, F.SYNC_HDR, 0, att)
    res.attempts[0] = att
    if r0 is None:
        res.errors.append("header record 0 unreadable in every copy")
        return res
    hlen = struct.unpack(">H", r0[1][14:16])[0]
    nrec = -(-hlen // F.PAGE)
    blob = bytearray(r0[1])
    for k in range(1, nrec):
        att = res.attempts.setdefault(k, [])
        r = rd.best(k, F.SYNC_HDR, k, att)
        if r is None:
            res.errors.append(f"header record {k} unreadable in every copy")
            return res
        blob += r[1]
    h = F.parse_header(bytes(blob))
    if isinstance(h, str):
        res.errors.append(f"header refused: {h}")
        return res
    res.header = h
    if h.copies != pol.copies:
        res.errors.append(f"header says {h.copies} copies, reader was told {pol.copies}")
        return res
    for i, tag in enumerate(h.page_tags()):
        k = nrec + i
        att = res.attempts.setdefault(k, [])
        r = rd.best(k, F.SYNC_PAGE, tag, att)
        if r is None:
            res.lost.append(k)
        else:
            res.pages[tag] = r[1]
    for s, mask, crc in h.sectors:
        d = bytearray([F.BLANK]) * F.SECTOR
        for p in range(F.PAGES_PER_SECTOR):
            if mask >> p & 1 and s * F.PAGES_PER_SECTOR + p in res.pages:
                d[p * F.PAGE:(p + 1) * F.PAGE] = res.pages[s * F.PAGES_PER_SECTOR + p]
        if all(not mask >> p & 1 or s * F.PAGES_PER_SECTOR + p in res.pages for p in range(F.PAGES_PER_SECTOR)):
            if F.crc32(bytes(d)) == crc:
                res.sectors[s] = bytes(d)
            else:
                res.bad_sectors.append(s)
    return res


def summary(res: Result) -> str:
    if res.header is None:
        return "FAIL: " + "; ".join(res.errors)
    h = res.header
    used: dict[str, int] = {}
    retried = 0
    for a in res.attempts.values():
        retried += len(a) > 1
        if a and a[-1].why == "ok":
            used[f"{a[-1].port}{a[-1].copy}"] = used.get(f"{a[-1].port}{a[-1].copy}", 0) + 1
    return (f"{'OK' if res.ok else 'FAIL'}: image id {h.image_id:#010x} session {h.session}, {len(res.sectors)}/{len(h.sectors)} sectors verified, "
            f"{len(res.pages)}/{h.pages} pages, records needing another copy {retried}, lost {len(res.lost)}, bad sectors {res.bad_sectors}, "
            f"source (port+copy): {dict(sorted(used.items()))}" + (f", errors {res.errors}" if res.errors else ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reads", type=Path)
    ap.add_argument("--dump", type=Path)
    ap.add_argument("--burst-tries", type=int, required=True)
    ap.add_argument("--ports", required=True)
    ap.add_argument("--copies", type=int, default=F.COPIES)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--base", type=Path)
    a = ap.parse_args()
    if bool(a.reads) == bool(a.dump):
        ap.error("exactly one of --reads / --dump")
    ddr: Ddr = ReadsDdr(json.loads(a.reads.read_text())["reads"]) if a.reads else DumpDdr(np.fromfile(a.dump, np.uint8))
    res = decode(ddr, Policy(a.burst_tries, tuple(a.ports.split(",")), a.copies))
    say(summary(res))
    if a.out and res.ok:
        a.out.write_bytes(res.image(a.base.read_bytes() if a.base else None))
        say(f"image -> {a.out}")
    return 0 if res.ok else 1


if __name__ == "__main__":
    sys.exit(main())
