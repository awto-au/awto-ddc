#!/usr/bin/env python3
"""Flash-in-video pre-validate (fw/test/video_flash.c, test cmd 0x12) in fw_sim against a simulated DDR on MCU_DC port B (awto-ddc#403 stage 3, offline).

usage: AWTO_SIM_CORE=fast video_flash_sim.py BIN MAP [--image IMG] [--sectors 1] [--case NAME ...]
- Frame = scripts/video_flash_encode.py (plan + memory levels), stored = sent value of the level (full range, as measured on unit 3 / NVIDIA); DDR line order per chip:
  flip (memory line L holds encoded line 1079 - L) or plain; the firmware finds it from the ladder (#405: CAP_M1_ROTATION does not predict it). The real firmware image runs
  the real command; the host reads g_stAwtoVf and the sync ring.
- Cases: clean (flip) | plain (identity) | copy0-record (one record bad in copy 0 -> read from copy 1) | all-copies (one record bad everywhere -> lost) |
  sector-crc (header CRC of one sector wrong) | live (capture not frozen -> refused) | no-ladder (neither line 0 nor line 1079 holds a ladder -> refused) | timeouts (bursts missing -> re-reads, next copy).
Log: tmp/logs/video_flash_sim.log ; exit 1 on a failed check.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as FS
import osd_render as R
import sync_log as S
import video_flash_encode as E
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/video_flash_sim.log"
TC_VFLASH = 0x12                                    # RL6449_Project.h AWTO_TC_VFLASH
R_CAP_M1_FREEZE, R_CAP_M2_FREEZE = 0x0527, 0x4527
FREEZE_BIT = 0x04
CHUNK = 2_000_000                                   # instructions per poll of the state byte
BUDGET = 600_000_000                                # instructions for one command: 17 records ~ 4 M instr each in the sim, x 8 margin
ST_RUN, ST_OK, ST_FAIL = 1, 2, 3
WHY = {0: "ok", 1: "not frozen", 2: "header", 3: "lost", 4: "sector", 5: "stall", 6: "rotation"}


def say(s: str) -> None:
    _log_line(s, LOG, stamp_stdout=False)


class PortB(FS.DdrPort):
    """MCU_DC port B (0x3740..): same model as port A, its own memory; `drop` = {unit: n}: the first n reads of that unit never raise READ_FLAG (read-flag timeouts)."""
    R_CMD, R_ADDR, R_WBUF, R_RBUF, R_FLAG = 0x3740, 0x3744, 0x3750, 0x3760, 0x3774
    writes = (R_CMD,)

    def __init__(self):
        self.mem: dict[int, bytes] = {}
        self.bursts_w = self.bursts_r = 0
        self.busy = False
        self.drop: dict[int, int] = {}              # unit -> reads that get no READ_FLAG (CMD completes, the answer never comes)
        self.n_reads = 0

    def on_write(self, m, a):
        cmd = m.rd(self.R_CMD)[0]
        if cmd != self.CMD_READ:
            return
        h, mid, lo, u0 = m.rd(self.R_ADDR, 4)
        unit = h << 24 | mid << 16 | lo << 8 | u0
        self.n_reads += 1
        if self.drop.get(unit, 0) > 0:
            self.drop[unit] -= 1
            m.wr(self.R_FLAG, b"\x00")                  # a data read clears the flag on the chip (regdb); the sim cell keeps the last 1
            m.wr(self.R_CMD, b"\x00")
            return                                   # no flag: the firmware's 50 ms limit expires, it re-reads
        mem = self.mem.get(unit, bytes(16))
        m.wr(self.R_RBUF, bytes(mem[(j - 8) % 16] for j in range(16)))
        m.wr(self.R_FLAG, b"\x01")
        m.wr(self.R_CMD, b"\x00")


def ddr_of(b: int, rotation: str) -> int:
    return ((F.LINES - 1 - b // 720) * 720 + b % 720) if rotation == "180" else b


def ddr_bursts(plan: E.Plan, rotation: str, filler: int = E.FILLER_LEVEL) -> dict[int, bytes]:
    """DDR unit -> 16 B as the chip stores them: copies' ladder + records only (the rest reads as zeros: never a valid record)."""
    lv = E.memory_levels(plan, 1, filler)
    sent = F.level_sent()
    out = {}
    nb = len(plan.records) * F.REC_BURSTS + F.LADDER_BURSTS
    for c in range(plan.header.copies):
        for b in range(F.copy_base(c, plan.header.copies), F.copy_base(c, plan.header.copies) + nb):
            d = ddr_of(b, rotation)
            out[2 * d] = sent[lv[b * 16:(b + 1) * 16]].tobytes()
    return out


class Run:
    def __init__(self, a):
        self.a = a
        self.pb = PortB()
        self.s = R.Session(a.bin, a.map, "1080p60", devs=[self.pb])
        self.m = self.s.bus.m
        self.sym = S.sym(a.map, "g_stAwtoVf")
        self.diag = self.s.diag + R.T.TESTCMD_OFF
        self.ring = S.sym(a.map, "g_stAwtoSync")
        self.fails = 0
        self.s.boot(sync_console=False)

    def check(self, ok, what, detail=""):
        say(f"  {'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        self.fails += 0 if ok else 1

    def vf(self) -> dict:
        b = bytes(self.m.rd(self.sym, 20))
        w = lambda o: int.from_bytes(b[o:o + 2], "big")
        return {"go": b[0], "seq": b[1], "state": b[2], "why": b[3], "sectors": w(4), "pages": w(6), "alt": w(8), "lost": w(10),
                "sec_ok": w(12), "sec_bad": w(14), "retry": w(16), "ms": w(18)}

    def lines(self) -> list[str]:
        rows = S.load_rows(S.tsv_for(self.a.map))
        _, lines = S.decode(S.read_ring(self.m.rd, self.ring), rows, whole=True)
        return [ln for ln in lines if "flash frame check" in ln]

    def run_cmd(self, frozen: bool = True) -> tuple[dict, float, list[str]]:
        self.m.wr(R_CAP_M1_FREEZE, bytes([FREEZE_BIT if frozen else 0]))
        self.m.wr(R_CAP_M2_FREEZE, bytes([FREEZE_BIT if frozen else 0]))
        seq0 = self.vf()["seq"]
        n0 = len(self.lines())
        w0 = self.m.wall_ms
        b = self.s.bus
        b.write(0x6A, 0x01, bytes([self.diag >> 8])) and b.write(0x6A, 0x03, bytes([TC_VFLASH])) and b.write(0x6A, 0x3B, bytes([self.diag & 0xFF]))
        used = 0
        while used < BUDGET:
            self.m.run(CHUNK)
            used += CHUNK
            v = self.vf()
            if v["seq"] != seq0:
                break
        return self.vf(), self.m.wall_ms - w0, self.lines()[n0:]


def load(a):
    img = Path(a.image).read_bytes() if a.image else bytes(np.random.default_rng(3).integers(0, 256, 4 * F.SECTOR, dtype=np.uint8))
    sec = [int(x) for x in a.sectors.split(",")]
    return img, sec, E.plan(img, sec, None, 0x403)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--image")
    ap.add_argument("--sectors", default="1,2")
    ap.add_argument("--case", action="append")
    a = ap.parse_args()
    cases = a.case or ["clean", "plain", "copy0-record", "all-copies", "sector-crc", "live", "no-ladder", "timeouts"]
    _img, sec, plan = load(a)
    r = Run(a)
    n_pages = plan.header.pages
    npg = len(plan.records)
    say(f"video_flash_sim {a.bin.name}: sectors {sec}, {n_pages} page records + {plan.header.hdr_records} header")
    for case in cases:
        rot = "off" if case == "plain" else "180"
        mem = ddr_bursts(plan, rot)
        if case == "copy0-record" or case == "all-copies":
            k = 3
            for c in range(1 if case == "copy0-record" else F.COPIES):
                u = 2 * ddr_of(F.record_burst(c, k) + 5, rot)
                mem[u] = bytes(x ^ 0x5A for x in mem[u]) if u in mem else bytes(16)
        if case == "no-ladder":
            mem = {u: bytes([0x7B] * 16) for u in mem}                # flat grey everywhere: no ladder at either end
        r.pb.mem = mem
        r.pb.drop = {}
        r.pb.n_reads = 0
        if case == "timeouts":
            r.pb.drop = {2 * ddr_of(F.record_burst(0, 2) + 7, rot): 5}      # 5 timeouts (< 8 tries): the burst is re-read, the record passes
        if case == "sector-crc":                          # a valid header (all CRCs pass) whose table lists a wrong CRC32 for sector 1
            h = plan.header
            h.sectors = [(h.sectors[0][0], h.sectors[0][1], h.sectors[0][2] ^ 1), *h.sectors[1:]]
            blob = h.pack().ljust(h.hdr_records * F.PAGE, b"\0")
            sent = F.level_sent()
            for k in range(h.hdr_records):
                lv0 = F.to_symbols(F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]))
                for c in range(F.COPIES):
                    for i in range(F.REC_BURSTS):
                        mem[2 * ddr_of(F.record_burst(c, k) + i, rot)] = sent[lv0[i * 16:(i + 1) * 16]].tobytes()
        v, ms, lines = r.run_cmd(frozen=case != "live")
        say(f"[{case}] state {v['state']} why {WHY.get(v['why'])} sectors {v['sectors']} pages {v['pages']} alt {v['alt']} lost {v['lost']} "
            f"sec ok/bad {v['sec_ok']}/{v['sec_bad']} burst retries {v['retry']} fw {v['ms']} ms, sim wall {ms:.1f} ms, MCU_DC reads {r.pb.n_reads}")
        for ln in lines:
            say(f"      {ln}")
        if case in ("clean", "plain"):
            r.check(v["state"] == ST_OK and v["pages"] == n_pages and v["sec_ok"] == len(sec) and v["sec_bad"] == 0 and v["lost"] == 0 and v["alt"] == 0,
                    f"{case}: every record CRC ok, every sector CRC matches the header table", str(v))
            r.check(r.pb.n_reads == F.LADDER_BURSTS + F.REC_BURSTS * (npg + len(sec)) + (case == "clean"), f"{case}: port B only, ladder + every record + one header re-read per sector (+1 burst: the plain ladder probe before the flipped one)", f"{r.pb.n_reads} reads")
            if case == "clean":
                per = ms / max(n_pages + plan.header.hdr_records * (1 + len(sec)), 1)
                say(f"  [clean] sim wall {ms:.1f} ms for {n_pages} pages + {plan.header.hdr_records} header records + {len(sec)} entry re-reads: {per:.2f} ms per record (with the free-running DDR model)")
            r.check(any("sector(s) match" in ln for ln in lines) and not any("differ" in ln or "lost" in ln for ln in lines), f"{case}: sync log lines say so", "; ".join(lines))
        elif case == "copy0-record":
            r.check(v["state"] == ST_OK and v["alt"] == 1 and v["lost"] == 0 and v["sec_ok"] == len(sec), "one bad record in copy 0: read from copy 1, result ok", str(v))
        elif case == "all-copies":
            r.check(v["state"] == ST_FAIL and v["why"] == 3 and v["lost"] == 1 and v["sec_bad"] >= 1, "a record bad in every copy: lost, its sector not verified, result FAIL", str(v))
            r.check(any("lost in every copy" in ln for ln in lines), "all-copies: the log says a record was lost")
        elif case == "sector-crc":
            r.check(v["state"] == ST_FAIL and v["sec_bad"] == 1 and v["sec_ok"] == len(sec) - 1 and v["lost"] == 0, "a wrong sector CRC in the header table: that sector bad, the others ok", str(v))
        elif case == "live":
            r.check(v["state"] == ST_FAIL and v["why"] == 1 and r.pb.n_reads == 0, "capture not frozen: refused, no DDR read", str(v))
        elif case == "no-ladder":
            r.check(v["state"] == ST_FAIL and v["why"] == 6 and v["pages"] == 0, "no ladder at DDR line 0 or 1079: refused, nothing decoded", str(v))
        elif case == "timeouts":
            r.check(v["state"] == ST_OK and v["retry"] >= 1 and v["lost"] == 0, "a burst that times out is re-read, the record still passes", str(v))
    say(f"{'PASS' if not r.fails else 'FAIL'}: {r.fails} failed check(s)")
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
