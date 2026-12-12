#!/usr/bin/env python3
"""FRC frame-buffer / freeze / rotation register snapshot over the debug link, decoded by regdb field names (awto-ddc#418).

Used by `./dev.py video-flash send --regs` (video_flash_check.py): one decoded line per snapshot, raw bytes in the JSON.
- Capture M1/M2: DDR_CTRL1 (cap_db_en, cap_frz_en, ...), DDR_CTRL3 (cap_3buf_en), STATUS (cap_blk_sel), ROTATION (cw180).
- Display M1/M2: DISP_CTRL1 (disp_db_en, disp_src_sel), DISP_STATUS (disp_blk_sel, disp_frz_on), CTRL2 (disp_buf_sel), CTRL3 (disp_3buf_en).
- Rotation block ROTATION_CTRL0, I/D double-buffer control.
"""
from __future__ import annotations

import csv
import gzip
import time
from functools import lru_cache

from _repo import ROOT

# (page, regdb register name): page disambiguates DISP_STATUS (05 / 45)
REGS = [("05", "CAP_M1_DDR_CTRL1"), ("45", "CAP_M2_DDR_CTRL1"), ("05", "CAP_M1_DDR_CTRL3"), ("45", "CAP_M2_DDR_CTRL3"),
        ("05", "CAP_M1_STATUS"), ("45", "CAP_M2_STATUS"), ("05", "CAP_M1_ROTATION"), ("45", "CAP_M2_ROTATION"),
        ("05", "DISP_M1_DISP_CTRL1"), ("45", "DISP_M2_DISP_CTRL1"), ("05", "DISP_STATUS"), ("45", "DISP_STATUS"),
        ("05", "DISP_M1_DISP_CTRL2"), ("45", "DISP_M2_DISP_CTRL2"), ("05", "DISP_M1_DISP_CTRL3"), ("45", "DISP_M2_DISP_CTRL3"),
        ("20", "ROTATION_CTRL0"), ("31", "I_DB_CTRL0"), ("31", "D_DB_CTRL0")]
# capture write addresses (#431): 28-bit values in 8 B units, regdb MSB register = first of 4 bytes (MSB, H, M, L); LINE_NUM 2 bytes (H, L)
ADDR_REGS = [(pg, f"CAP_{m}_{r}_MSB") for pg, m in (("05", "M1"), ("45", "M2"))
             for r in ("MEM_ADDR", "BL2_ADDR", "BL3_ADDR", "BL4_ADDR", "BLOCK_STEP", "LINE_STEP")]
LINE_NUM = [("05", "CAP_M1_LINE_NUM_H"), ("45", "CAP_M2_LINE_NUM_H")]
# fast-changing status pair sampled back to back (does a block select toggle frame to frame?)
STATUS = [("05", "CAP_M1_STATUS"), ("05", "DISP_STATUS"), ("45", "CAP_M2_STATUS"), ("45", "DISP_STATUS")]
SKIP = ("dummy", "reserved", "rsv")


@lru_cache(maxsize=1)
def _db() -> dict[tuple[str, str], tuple[int, list[tuple[str, int, int]]]]:
    out: dict = {}
    with gzip.open(ROOT / "re/regdb/RTD2795T-CG.tsv.gz", "rt") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            k = (r["page"], r["register"])
            ent = out.setdefault(k, (int(r["address"], 0), []))
            if r["kind"] == "FIELD" and not r["field"].lower().startswith(SKIP):
                ent[1].append((r["field"], int(r["bit_high"]), int(r["bit_low"])))
    return out


def addr(page: str, name: str) -> int:
    return _db()[(page, name)][0]


def field(page: str, name: str, fld: str) -> tuple[int, int]:
    """(address, mask) of one regdb field."""
    a, flds = _db()[(page, name)]
    hi, lo = next((h, low) for f, h, low in flds if f == fld)
    return a, ((1 << (hi - lo + 1)) - 1) << lo


def decode(page: str, name: str, v: int | None) -> str:
    if v is None:
        return f"{name}@{page}=NAK"
    flds = " ".join(f"{f}={(v >> lo) & ((1 << (hi - lo + 1)) - 1)}" for f, hi, lo in _db()[(page, name)][1])
    return f"{name}@{page}={v:02X}({flds})"


def snapshot(rd) -> dict[str, int | None]:
    """rd(addr) -> byte | None. Keys 'PP:NAME'."""
    return {f"{p}:{n}": rd(addr(p, n)) for p, n in REGS}


def addresses(rd) -> dict[str, int | None]:
    """Capture block addresses / steps (28 bit, 8 B units) and line counts; None if any byte NAKed. Keys = regdb name without _MSB / _H."""
    out: dict[str, int | None] = {}
    for regs, n, cut in ((ADDR_REGS, 4, "_MSB"), (LINE_NUM, 2, "_H")):
        for p, nm in regs:
            b = [rd(addr(p, nm) + k) for k in range(n)]
            out[nm.removesuffix(cut)] = None if None in b else int.from_bytes(bytes(b), "big") & 0x0FFFFFFF
    return out


def fmt_addresses(a: dict[str, int | None]) -> str:
    return " ".join(f"{k}={'NAK' if v is None else hex(v)}" for k, v in a.items())


def fmt(snap: dict[str, int | None]) -> str:
    return " | ".join(decode(*k.split(":", 1), v) for k, v in snap.items())


def status_run(rd, n: int) -> list[dict]:
    """n back-to-back reads of the STATUS registers, with host time: block-select toggling shows here."""
    t0 = time.monotonic()
    out = []
    for _ in range(n):
        out.append({"t": round(time.monotonic() - t0, 4), **{f"{p}:{nm}": rd(addr(p, nm)) for p, nm in STATUS}})
    return out


def fmt_status(run: list[dict]) -> str:
    """Per register: distinct blk_sel values seen and how often (top two bits)."""
    parts = []
    for p, nm in STATUS:
        seq = [None if s[f"{p}:{nm}"] is None else s[f"{p}:{nm}"] >> 6 for s in run]
        parts.append(f"{nm}@{p} blk_sel seq {''.join('-' if x is None else str(x) for x in seq)}")
    span = run[-1]["t"] if run else 0
    return f"{len(run)} samples in {span:.3f} s: " + " | ".join(parts)
