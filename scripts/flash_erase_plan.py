"""Conservative 64 KiB block-erase planning for the flasher (#393, #380).

Planner idea and protections from origin/review/block-erase-393 (1968e4df); its journal/executor is not used:
rtd_flash_image.program() already persists every to-be-written sector as unknown before the first erase (flash_state).
Rule, per 64 KiB bank block (opcode D8):
- not bank zero (reset vector, DDR/startup init), fully inside the image, below the settings banks;
- no member in a reserved range (chip_mem.RESERVED) or a volatile (runtime-written) sector;
- every member is rewritten (in `diff`) OR is unchanged AND blank in the target (device == target == all FF, so the erase
  leaves it as it is). An unchanged non-blank member disqualifies the block: it is never erased and rebuilt.
- at least MIN_DIFF members rewritten, else sector erases;
- resumed / mixed runs and an uncalibrated CRC use sector erases only (recovery never replays a block).
"""
from __future__ import annotations

import chip_mem as CM

SECTOR = 4096
BLOCK = CM.BANK_SIZE
PER = BLOCK // SECTOR
CODE_END = CM.CODE_BANKS * BLOCK
MIN_DIFF = 4                        # a block erase pays from 2 sectors up; 4 keeps the exposure for clear wins only
POLICIES = ("sector", "block64")
BLANK = b"\xff" * SECTOR


def _hits(sector: int, ranges) -> bool:
    lo, hi = sector * SECTOR, (sector + 1) * SECTOR
    return any(a < hi and lo < a + n for a, n in ranges)


def plan_blocks(img: bytes, diff, *, volatile=(), protected=(), policy: str = "block64", recovery: bool = False,
                crc_ok: bool = True) -> list[int]:
    """Block indices (bank numbers, >= 1) to erase as one 64 KiB unit; the rest of `diff` keeps sector erases."""
    if policy not in POLICIES:
        raise ValueError(f"unknown erase policy {policy!r}")
    if policy == "sector" or recovery or not crc_ok:
        return []
    n = len(img) // SECTOR
    d, vol = set(diff), set(volatile)
    ranges = tuple(CM.RESERVED.values()) + tuple(protected)
    out = []
    for b in range(1, n // PER):
        members = range(b * PER, (b + 1) * PER)
        if (b + 1) * BLOCK > CODE_END or any(m in vol or _hits(m, ranges) for m in members):
            continue
        if sum(m in d for m in members) < MIN_DIFF:
            continue
        if all(m in d or img[m * SECTOR:(m + 1) * SECTOR] == BLANK for m in members):
            out.append(b)
    return out
