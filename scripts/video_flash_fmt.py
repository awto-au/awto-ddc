"""Frame format of the flash-over-video path (awto-ddc#403, docs/video-flash-design.md section 3a): constants + pack / unpack shared by
video_flash_encode.py and video_flash_decode.py. Pure functions, no hardware.

- Symbol = one memory byte, 16 levels (one nibble); image byte = 2 symbols, high nibble first.
- Burst = 16 symbols = 8 image bytes; record = 34 bursts = 544 symbols = 272 B; copy = ladder (3 bursts) + header records + page records.
- Format 2 (Dan 2026-12-02): level k sent as 16k + 8, full range (stored = sent +-1 on NVIDIA): high nibble = level, no thresholds;
  each burst pre-swapped in memory (MCU_DC returns data order); record check = Fletcher-16 (trailer), sectors keep CRC32.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
TABLE = _HERE / "ddr_levels.json"

# geometry of block 1 (docs/ddr-map.md, scripts/ddr_levels.py)
W, H = 3840, 2160
LINES = H // 2
LINE_B = W * 3
CAP_SYMBOLS = LINES * LINE_B            # one memory byte per symbol
BURST_SYM = 16
CAP_BURSTS = CAP_SYMBOLS // BURST_SYM   # 777 600

# levels
NLEVELS = 16
LEVEL_BASE = 8                          # format 2: sent / stored centre of level 0; level = stored >> 4
LEVEL_STEP = 16                         # decision margin +-7

# flash geometry (docs/flash-registry.md)
SECTOR = 4096
PAGE = 256
PAGES_PER_SECTOR = SECTOR // PAGE
BLANK = 0xFF

# records
SYNC_PAGE, SYNC_HDR = b"AWVP", b"AWVF"
REC_BURSTS = 34
REC_SYM = REC_BURSTS * BURST_SYM        # 544
REC_B = REC_SYM // 2                    # 272: sync 4, tag 2, ~tag 2, payload 256, Fletcher-16 2, reserved 6
OFF_TAG, OFF_PAY, OFF_CRC, REC_CRC_SPAN = 4, 8, 264, 264      # OFF_CRC: the Fletcher-16 trailer (sum2, sum1)
LADDER_BURSTS = 3                       # 48 symbols = 16 pixels (B G R) of level 0..15; keeps every copy start on a pixel boundary (48 B)
COPIES = 7
FORMAT = 2

HDR_FIXED = 16
HDR_ENTRY = 7                           # sector u8, page mask u16, crc32 u32
_HDR_FMT = ">BBIIHHH"                   # format, copies, session, image id, sector count, page count, hdr_len


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def copy_stride(copies: int = COPIES) -> int:
    """Bursts between copy starts: equal share of block 1, multiple of 3 bursts (48 B = whole pixels)."""
    return CAP_BURSTS // copies // 3 * 3


def level_centres() -> np.ndarray:
    return LEVEL_BASE + LEVEL_STEP * np.arange(NLEVELS, dtype=np.int32)


def level_sent() -> np.ndarray:
    """Sent byte for each of the 16 levels (format 2): 16k + 8, full range; NVIDIA stores sent +-1 (design 11). ddr_levels.json is not used."""
    return level_centres().astype(np.uint8)


def swap_halves(b: bytes) -> bytes:
    """MCU_DC read returns the two 8 B halves of a burst swapped (docs/ddr-draw.md): the physical read of memory bytes."""
    return b[8:] + b[:8]


def preswap(lv: np.ndarray) -> np.ndarray:
    """Memory content from symbols in data order: each 16-symbol burst half-swapped, so the MCU_DC read gives data order (format 2)."""
    return np.asarray(lv).reshape(-1, 2, 8)[:, ::-1].reshape(-1)


def fletcher16(data: bytes) -> int:
    s1 = s2 = 0
    for b in data:
        s1 = (s1 + b) % 255
        s2 = (s2 + s1) % 255
    return s2 << 8 | s1


# ---- bytes <-> symbols
def to_symbols(data: bytes) -> np.ndarray:
    a = np.frombuffer(data, np.uint8)
    return np.stack([a >> 4, a & 15], 1).reshape(-1)


def from_symbols(sym: np.ndarray) -> bytes:
    s = np.asarray(sym, np.uint8).reshape(-1, 2)
    return ((s[:, 0] << 4) | s[:, 1]).astype(np.uint8).tobytes()


# ---- records
def pack_record(sync: bytes, tag: int, payload: bytes) -> bytes:
    if len(payload) != PAGE or len(sync) != 4:
        raise ValueError("record payload is 256 B, sync 4 B")
    body = sync + struct.pack(">HH", tag, tag ^ 0xFFFF) + payload
    return body + struct.pack(">H", fletcher16(body)) + bytes(6)


def unpack_record(rec: bytes, sync: bytes) -> tuple[int, bytes] | str:
    """(tag, payload) or the reason it was refused. CRC32 first: nothing of a failing record is returned."""
    if len(rec) != REC_B:
        return "length"
    if struct.unpack(">H", rec[OFF_CRC:OFF_CRC + 2])[0] != fletcher16(rec[:REC_CRC_SPAN]):
        return "crc"
    if rec[:4] != sync:
        return "sync"
    tag, ctag = struct.unpack(">HH", rec[OFF_TAG:OFF_PAY])
    if tag ^ ctag != 0xFFFF:
        return "tag"
    return tag, rec[OFF_PAY:OFF_CRC]


# ---- header payload
@dataclass
class Header:
    session: int
    image_id: int
    copies: int
    sectors: list[tuple[int, int, int]]      # (sector index, page mask, crc32 of the full 4096 B target sector), in write order
    pages: int = 0                           # page records that follow

    @property
    def hdr_len(self) -> int:
        return HDR_FIXED + HDR_ENTRY * len(self.sectors) + 4

    @property
    def hdr_records(self) -> int:
        return -(-self.hdr_len // PAGE)

    def page_tags(self) -> list[int]:
        """Page tag (flash address / 256) of every page record, in record order: write order, ascending pages."""
        return [s * PAGES_PER_SECTOR + p for s, m, _ in self.sectors for p in range(PAGES_PER_SECTOR) if m >> p & 1]

    def pack(self) -> bytes:
        body = struct.pack(_HDR_FMT, FORMAT, self.copies, self.session, self.image_id, len(self.sectors), self.pages, self.hdr_len)
        for s, m, c in self.sectors:
            body += struct.pack(">BHI", s, m, c)
        return body + struct.pack(">I", crc32(body))


def parse_header(blob: bytes) -> Header | str:
    if len(blob) < HDR_FIXED:
        return "short"
    fmt, copies, session, iid, nsec, pages, hlen = struct.unpack(_HDR_FMT, blob[:HDR_FIXED])
    if fmt != FORMAT:
        return f"format {fmt}"
    if hlen != HDR_FIXED + HDR_ENTRY * nsec + 4 or len(blob) < hlen:
        return "hdr_len"
    if struct.unpack(">I", blob[hlen - 4:hlen])[0] != crc32(blob[:hlen - 4]):
        return "crc"
    secs = [struct.unpack(">BHI", blob[HDR_FIXED + HDR_ENTRY * i:HDR_FIXED + HDR_ENTRY * (i + 1)]) for i in range(nsec)]
    h = Header(session, iid, copies, secs, pages)
    if len(h.page_tags()) != pages:
        return "page count"
    return h


# ---- placement
def copy_base(c: int, copies: int = COPIES) -> int:
    """Burst index of the ladder of copy c."""
    return c * copy_stride(copies)


def record_burst(c: int, k: int, copies: int = COPIES) -> int:
    """Burst index of record k (header records first, then page records) of copy c."""
    return copy_base(c, copies) + LADDER_BURSTS + k * REC_BURSTS


def copy_records_max(copies: int = COPIES) -> int:
    return (copy_stride(copies) - LADDER_BURSTS) // REC_BURSTS


def ladder_symbols() -> np.ndarray:
    """48 symbols: pixel k = (k, k, k), so symbol j carries level j // 3 on channel j % 3."""
    return np.repeat(np.arange(NLEVELS, dtype=np.uint8), 3)


def thresholds(stored: np.ndarray) -> np.ndarray | str:
    """Ladder check (format 2, as the firmware): the reason it is unusable, else the (3, 15) nominal midpoints 16k (unused by the decode)."""
    s = np.asarray(stored, np.int32).reshape(NLEVELS, 3)
    if (np.diff(s, axis=0) <= 0).any():
        return "ladder not ascending"
    if ((s >> 4) != np.arange(NLEVELS)[:, None]).any():
        return "ladder not on 16k+8"
    return np.tile(LEVEL_STEP * np.arange(1, NLEVELS), (3, 1)).astype(np.int32)


def decode_symbols(stored: np.ndarray, phase: int, thr: np.ndarray) -> np.ndarray:
    """Stored bytes -> levels: the high nibble (format 2; phase / thr kept for the callers)."""
    return (np.asarray(stored, np.uint8) >> 4).astype(np.uint8)
