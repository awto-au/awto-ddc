#!/usr/bin/env python3
"""Flash image (or an incremental sector list) -> 16-level video frame for the flash-over-video path (awto-ddc#403, stage 1, offline).

usage: video_flash_encode.py IMAGE [--sectors 3,5,17 | --base OLD_IMAGE] [--session N] [--seed N] [--filler 7|random] [--copies 7]
                             [--out FILE.png|FILE.raw] [--memory FILE.bin]
- Format spec: docs/video-flash-design.md section 3a. Symbol = one memory byte = one nibble; ladder + header + page records, 7 copies down block 1.
- Sectors sent: all with a non-blank page (default), the --sectors list, or the sectors that differ from --base. Write order = boot_last (rtd_flash_image).
- Frame: memory (L, p, c) -> frame row 2L, x 3839 - p (rotate 180 capture), odd rows repeat the row above (chip B), sent = measured LUT value of the level centre.
- .raw = BGRX 3840x2160 for `host_pattern.py --initial "raw FILE"`; .png = RGB; --memory = the 12 441 600 levels in memory order (one byte each).
Log: ./tmp/logs/video_flash_encode.log
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash_manifest as FM
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/video_flash_encode.log"


def say(s: str) -> None:
    _log_line(s, LOG)


@dataclass
class Plan:
    header: F.Header
    records: list[bytes]            # header records then page records, 272 B each


SCRATCH_ADDR = 0xF8000                  # stage 4 scratch sector = fw/test/video_flash.c VF_WR_SECTOR_ADDR (docs/video-flash-design.md 13)


def test_pattern(sector: int) -> bytes:
    """Stage 4 test payload of one sector: per page 'AWVW' + flash address (3 B) + page index, then a counter; never a blank page."""
    out = bytearray()
    for pg in range(F.PAGES_PER_SECTOR):
        a = sector * F.SECTOR + pg * F.PAGE
        head = b"AWVW" + a.to_bytes(3, "big") + bytes([pg])
        out += head + bytes((i + pg * 17 + sector) & 0xFF for i in range(len(head), F.PAGE))
    return bytes(out)


def test_image(sector: int) -> bytes:
    """1 MiB blank flash with test_pattern in `sector` (the frame's image; only that sector is listed)."""
    img = bytearray([F.BLANK]) * (256 * F.SECTOR)
    img[sector * F.SECTOR:(sector + 1) * F.SECTOR] = test_pattern(sector)
    return bytes(img)


def page_mask(sector: bytes) -> int:
    return sum(1 << p for p in range(F.PAGES_PER_SECTOR) if sector[p * F.PAGE:(p + 1) * F.PAGE] != bytes([F.BLANK]) * F.PAGE)


def sector_order(idx: list[int]) -> list[int]:
    import rtd_flash_image as R
    return R.boot_last(sorted(set(idx)))


MAN_SECTOR = FM.MANIFEST_ADDR // F.SECTOR      # fw/test/video_flash.h VFW_MANIFEST: the writer copy takes it only as the last listed sector


def plan(image: bytes, sectors: list[int] | None = None, base: bytes | None = None, session: int = 0, copies: int = F.COPIES,
         manifest: bool = False, man_of: bytes | None = None) -> Plan:
    """sectors None and base None: every sector with a non-blank page. base: sectors that differ from it. Else the given list.
    manifest: the device manifest (flash_manifest.build, as rtd_flash_image writes it) appended as the LAST sector (#403), of `man_of`
    (the shared image: rtd_flash_image's manifest holds its EDID sector CRC, the unit holds its own EDIDs) or else of `image`."""
    iid = FM.image_id(man_of if man_of is not None else image)
    if manifest:
        if len(image) > FM.MANIFEST_ADDR:
            raise ValueError(f"image of {len(image)} B reaches the manifest sector {FM.MANIFEST_ADDR:#x}")
        man = FM.build(man_of if man_of is not None else image)
        image = bytes(image).ljust(FM.MANIFEST_ADDR, bytes([F.BLANK])) + man
    n = len(image) // F.SECTOR
    if len(image) % F.SECTOR or n > 256:
        raise ValueError("image must be whole 4096 B sectors, at most 256")
    sec = lambda i: image[i * F.SECTOR:(i + 1) * F.SECTOR]
    if sectors is None:
        if base is not None:
            if len(base) != len(image):
                raise ValueError("--base size differs from the image")
            sectors = [i for i in range(n) if sec(i) != base[i * F.SECTOR:(i + 1) * F.SECTOR]]
        else:
            sectors = [i for i in range(n) if page_mask(sec(i))]
    if any(not 0 <= i < n for i in sectors):
        raise ValueError(f"sector index outside 0..{n - 1}")
    order = sector_order([i for i in sectors if not manifest or i != MAN_SECTOR]) + ([MAN_SECTOR] if manifest else [])
    ent = [(i, page_mask(sec(i)), F.crc32(sec(i))) for i in order]
    h = F.Header(session & 0xFFFFFFFF, iid, copies, ent)
    h.pages = len(h.page_tags())
    blob = h.pack().ljust(h.hdr_records * F.PAGE, b"\0")
    recs = [F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]) for k in range(h.hdr_records)]
    for t in h.page_tags():
        a = t * F.PAGE
        recs.append(F.pack_record(F.SYNC_PAGE, t, image[a:a + F.PAGE]))
    if len(recs) > F.copy_records_max(copies):
        raise ValueError(f"{len(recs)} records do not fit a copy ({F.copy_records_max(copies)} at {copies} copies): send fewer sectors or use fewer copies")
    return Plan(h, recs)


FILLER_LEVEL = 7                        # flat mid-grey: the screen shows the data only (Dan 2026-12-02)


def memory_levels(p: Plan, seed: int = 1, filler: int | str = FILLER_LEVEL) -> np.ndarray:
    """All CAP_SYMBOLS levels of block 1 in memory order (uint8, 0..15; bursts pre-swapped): copies at fixed stride; filler = one flat level, or "random" (PRNG, tests)."""
    if filler == "random":
        lv = np.random.default_rng(seed).integers(0, F.NLEVELS, F.CAP_SYMBOLS, dtype=np.uint8)
    else:
        lv = np.full(F.CAP_SYMBOLS, int(filler), np.uint8)
    body = np.concatenate([F.to_symbols(r) for r in p.records])
    for c in range(p.header.copies):
        at = F.copy_base(c, p.header.copies) * F.BURST_SYM
        lv[at:at + 48] = F.ladder_symbols()
        lv[at + 48:at + 48 + len(body)] = body
    return F.preswap(lv)                                # format 2: MCU_DC reads give data order


def frame_from_levels(lv: np.ndarray, rotate180: bool = True) -> np.ndarray:
    """(H, W, 3) sent bytes B G R. Rotate 180 capture: memory (L, p, c) -> row 2L, x 3839 - p (the DDR line order flips, see the check tool).
    Rotation off: x = p. Odd rows copy the row above either way."""
    m = F.level_sent()[lv].reshape(F.LINES, F.W, 3)
    f = np.empty((F.H, F.W, 3), np.uint8)
    f[0::2] = m[:, ::-1, :] if rotate180 else m
    f[1::2] = f[0::2]
    return f


def write_frame(f: np.ndarray, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix == ".png":
        from PIL import Image
        Image.fromarray(f[..., ::-1]).save(out)
        return
    x = np.empty((F.H, F.W, 4), np.uint8)
    x[..., :3] = f
    x[..., 3] = 0xFF
    out.write_bytes(x.tobytes())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", type=Path)
    ap.add_argument("--sectors", help="comma list of sector indexes (incremental)")
    ap.add_argument("--base", type=Path, help="previous image: send only differing sectors")
    ap.add_argument("--session", type=lambda v: int(v, 0), default=0)
    ap.add_argument("--seed", type=lambda v: int(v, 0), default=1, help="filler PRNG seed")
    ap.add_argument("--filler", default=str(FILLER_LEVEL), help="level 0..15 of every symbol outside ladder and records, or random")
    ap.add_argument("--rotation", choices=("180", "off"), default="180", help="capture rotation of the target unit: 180 mirrors x, off does not")
    ap.add_argument("--copies", type=int, default=F.COPIES)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--memory", type=Path)
    a = ap.parse_args()
    img = a.image.read_bytes()
    sec = [int(x, 0) for x in a.sectors.split(",")] if a.sectors else None
    p = plan(img, sec, a.base.read_bytes() if a.base else None, a.session, a.copies)
    h = p.header
    say(f"{a.image.name}: image id {h.image_id:#010x}, {len(h.sectors)} sectors, {h.pages} page records + {h.hdr_records} header records per copy, "
        f"{h.copies} copies, record {F.REC_BURSTS} bursts, copy stride {F.copy_stride(h.copies)} bursts, session {h.session}")
    say(f"  copy fill {(len(p.records) * F.REC_BURSTS + F.LADDER_BURSTS) / F.copy_stride(h.copies) * 100:.1f} % of its stride; "
        f"{len(p.records) * F.REC_BURSTS} bursts = {len(p.records) * F.REC_BURSTS * 16 // F.LINE_B + 1} memory lines")
    if a.out or a.memory:
        lv = memory_levels(p, a.seed, a.filler if a.filler == "random" else int(a.filler))
        if a.memory:
            a.memory.write_bytes(lv.tobytes())
            say(f"memory levels -> {a.memory}")
        if a.out:
            write_frame(frame_from_levels(lv, a.rotation == "180"), a.out)
            say(f"frame -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
