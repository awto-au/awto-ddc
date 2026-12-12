#!/usr/bin/env python3
"""Dual flash-in-video writer (awto-ddc#403): patch the two writer copies' descriptors at build time and check them in an image.

usage: vf_writer.py check --bin IMAGE.bin --map IMAGE.map [--asm-dir tmp/sdcc-port/asm_bank]     gate `vfdual`
       library: patch(img, map_text, asm_dir) (fw_build.py, before fw.bin is written); copy_ok(img, copy) (host / sims)
- Copy A = module vf_writer_a in bank 14, copy B = vf_writer_b in bank 13, both from 0x2800 (sdcc_layout.ZONES), at most 0x2800 B.
- Descriptor (16 B at 0x2800, fw/test/video_flash.h): 'AWVW', copy, bank, len BE, tag = CRC32 of video_flash.h, CRC32 over the bank's
  common [0, 0x2800) + descriptor [0, 12) + copy [16, len). Main's tcAwtoVfCrc = both CRCs: a copy runs only if it is this build's.
- Checks: zone bounds, bank 14 holds copy A only, the bank-13 zone copy B only, no call out of a copy except into the common area,
  descriptor / CRC / main's constants, the per-unit EDID tables in one 4 KB sector, no writer XDATA under the page engine's window.
- Window (#427): VfuProgram swaps the page into XDATA 0xE000..0xE0FF around the page program; XDATA the copy writes in that span
  (its own locals, g_stAwtoVfw) lands in the page buffer. fw_build keeps WINDOW_FREE modules out of it (xdata_layout avoid).
Log: ./tmp/logs/vf_writer.log
"""
from __future__ import annotations

import argparse
import re
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/vf_writer.log"
HEADER = ROOT / "fw/test/video_flash.h"
BANK = 0x10000
BASE = 0x2800                                   # chip_mem common_end: first banked address
ZONE = 0x2800                                   # video_flash.h VFW_ZONE
DESC = 16
D_LEN, D_TAG, D_CRC = 6, 8, 12
MAGIC = b"AWVW"
COPIES = {"a": (0, 14, "vf_writer_a", "_A"), "b": (1, 13, "vf_writer_b", "_B")}     # key -> (copy id, bank, module, name suffix)
EXCLUSIVE = {14}                                # sdcc_layout.ZONES: bank 14 holds copy A only
MAIN_CRC = "_tcAwtoVfCrc"                       # video_flash.c: expected CRC32 of A, B
PROG_WIN = (0xE000, 0xE100)                     # vf_engine.inc VF_PROG_WIN + 256: the page engine's data window
WINDOW_FREE = ("vf_writer_a", "vf_writer_b", "video_flash", "video_flash_buf", "video_flash_bc")  # XDATA the copies touch while the window is swapped in
CALL = re.compile(r"^\s+(?:lcall|ljmp|acall|ajmp)\s+(\S+)", re.MULTILINE)
AREA = re.compile(r"^\s*\.area\s+(CH\w+)", re.MULTILINE)


def say(s: str) -> None:
    _log_line(s, LOG, stamp_stdout=False)


def map_areas(map_text: str) -> dict[str, tuple[int, int]]:
    """Code areas of the link: name -> (address, length), from the map's s_<area> / l_<area> symbols."""
    s = {m[2]: int(m[1], 16) for m in re.finditer(r"^C:\s+([0-9A-F]+)\s+s_(\S+)", map_text, re.MULTILINE)}
    n = {m[2]: int(m[1], 16) for m in re.finditer(r"^C:\s+([0-9A-F]+)\s+l_(\S+)", map_text, re.MULTILINE)}
    return {k: (v, n.get(k, 0)) for k, v in s.items()}


def map_syms(map_text: str) -> dict[str, int]:
    return {m[2]: int(m[1], 16) for m in re.finditer(r"^C:\s+([0-9A-F]+)\s+(_\w+)", map_text, re.MULTILINE)}


def zone_of(key: str) -> tuple[int, int]:
    _cid, bank, _mod, _suf = COPIES[key]
    return bank * BANK + BASE, bank * BANK + BASE + ZONE


def module_areas(asm_dir: Path, mod: str) -> set[str]:
    return set(AREA.findall((asm_dir / f"{mod}.asm").read_text(errors="replace"))) if (asm_dir / f"{mod}.asm").exists() else set()


def window_errors(map_text: str) -> list[str]:
    """XDATA areas of WINDOW_FREE modules that overlap PROG_WIN (map lines 'XS_<module>  addr  len')."""
    errs = []
    for mod in WINDOW_FREE:
        m = re.search(r"^XS_" + mod + r"\s+([0-9A-F]{8})\s+([0-9A-F]{8})", map_text, re.MULTILINE)
        if m and int(m[2], 16) and int(m[1], 16) < PROG_WIN[1] and int(m[1], 16) + int(m[2], 16) > PROG_WIN[0]:
            errs.append(f"XDATA of {mod} at {int(m[1], 16):#06x}+{int(m[2], 16)} under the page engine's window {PROG_WIN[0]:#06x}..{PROG_WIN[1]:#06x}")
    return errs


def layout_errors(map_text: str, asm_dir: Path) -> tuple[list[str], dict[str, int]]:
    """(errors, copy key -> length) from the link map + the banked asm of the copy modules."""
    areas, syms = map_areas(map_text), map_syms(map_text)
    errs, lens = window_errors(map_text), {}
    for key, (_cid, bank, mod, _suf) in COPIES.items():
        lo, hi = zone_of(key)
        mine = {a for a in module_areas(asm_dir, mod) if a in areas}
        if not mine:
            errs.append(f"copy {key.upper()}: no areas of {mod} in the map")
            continue
        out = sorted(a for a in mine if not (lo <= areas[a][0] and areas[a][0] + areas[a][1] <= hi))
        if out:
            errs.append(f"copy {key.upper()}: areas outside {lo:#x}..{hi:#x}: {out[:5]}")
        lens[key] = max(areas[a][0] + areas[a][1] for a in mine) - lo
        desc = [a for a in mine if a.startswith("CH_tcVfwDesc")]
        entry = [a for a in mine if a.startswith("CH_AwtoVfw")]
        if not desc or areas[desc[0]][0] != lo or not entry or areas[entry[0]][0] != lo + DESC:
            errs.append(f"copy {key.upper()}: descriptor not at {lo:#x} or entry not at {lo + DESC:#x}")
        top = bank * BANK + BANK if bank in EXCLUSIVE else hi
        other = sorted(a for a, (ad, ln) in areas.items() if ln and lo <= ad < top and a not in mine)
        if other:
            errs.append(f"copy {key.upper()}: other code in {'bank ' + str(bank) if bank in EXCLUSIVE else 'its zone'}: {other[:6]}")
        text = "\n".join(x for x in re.split(r"(?m)^(?=\s*\.area\s)", (asm_dir / f"{mod}.asm").read_text(errors="replace"))
                         if re.match(r"\s*\.area\s+CH", x))         # the copy's chunks only (ST* = its stubs, they sit in the callers' banks)
        for tgt in sorted(set(CALL.findall(text))):
            if re.fullmatch(r"\d+\$", tgt):
                continue
            ad = areas.get("CH" + tgt, (syms.get(tgt), 0))[0]
            if tgt.startswith("__bs") or ad is None or not (ad < BASE or lo <= ad < hi):
                errs.append(f"copy {key.upper()}: calls {tgt} ({'?' if ad is None else hex(ad)}): only its own code and the common area may run")
    return errs, lens


def crc_of(img: bytes, key: str, desc: bytes, n: int) -> int:
    lo, _hi = zone_of(key)
    bank0 = lo - BASE
    return zlib.crc32(img[bank0:bank0 + BASE] + desc[:D_CRC] + img[lo + DESC:lo + n]) & 0xFFFFFFFF


def patch(img: bytearray, map_text: str, asm_dir: Path) -> dict:
    """Descriptor len / tag / CRC of both copies + main's tcAwtoVfCrc, in place. SystemExit on a layout error."""
    errs, lens = layout_errors(map_text, asm_dir)
    if errs:
        raise SystemExit("vf_writer: " + "; ".join(errs))
    tag = zlib.crc32(HEADER.read_bytes()) & 0xFFFFFFFF
    out = {}
    for key, (cid, bank, _mod, _suf) in COPIES.items():
        lo, _hi = zone_of(key)
        d = bytearray(img[lo:lo + DESC])
        if d[:4] != MAGIC or d[4] != cid or d[5] != bank:
            raise SystemExit(f"vf_writer: copy {key.upper()} descriptor at {lo:#x} reads {bytes(d).hex()}")
        d[D_LEN:D_LEN + 2] = lens[key].to_bytes(2, "big")
        d[D_TAG:D_TAG + 4] = tag.to_bytes(4, "big")
        crc = crc_of(img, key, d, lens[key])
        d[D_CRC:D_CRC + 4] = crc.to_bytes(4, "big")
        img[lo:lo + DESC] = d
        hi = lo + ZONE                                   # zone tail 0x00, never run: no blank sector a video install could not send (#415)
        img[lo + lens[key]:hi] = bytes(hi - lo - lens[key])
        out[key] = {"len": lens[key], "crc": crc, "free": ZONE - lens[key]}
    at = map_areas(map_text).get("CH" + MAIN_CRC, (None, 0))[0]
    if at is None or at % BANK < BASE or any(zone_of(k)[0] <= at < zone_of(k)[1] for k in COPIES):
        raise SystemExit(f"vf_writer: {MAIN_CRC} at {at} must be banked code outside the copies (else it changes what it checks)")
    img[at:at + 8] = out["a"]["crc"].to_bytes(4, "big") + out["b"]["crc"].to_bytes(4, "big")
    say(f"patched: A len {out['a']['len']} crc {out['a']['crc']:#010x} free {out['a']['free']}, "
        f"B len {out['b']['len']} crc {out['b']['crc']:#010x} free {out['b']['free']}; {MAIN_CRC} at {at:#x}, tag {tag:#010x}")
    return out


def copy_ok(img: bytes, key: str, want: int | None = None) -> bool:
    """The copy in `img` (an image or a flash read) is intact: magic, id, bank, length, CRC32 (= want when given)."""
    cid, bank, _mod, _suf = COPIES[key]
    lo, _hi = zone_of(key)
    d = img[lo:lo + DESC]
    n = int.from_bytes(d[D_LEN:D_LEN + 2], "big")
    if d[:4] != MAGIC or d[4] != cid or d[5] != bank or not DESC < n <= ZONE:
        return False
    crc = int.from_bytes(d[D_CRC:D_CRC + 4], "big")
    return crc_of(img, key, d, n) == crc and (want is None or crc == want)


def expected(img: bytes, map_text: str) -> dict[str, int]:
    """Main's tcAwtoVfCrc of this image: copy key -> CRC32 it accepts."""
    at = map_areas(map_text)["CH" + MAIN_CRC][0]
    return {"a": int.from_bytes(img[at:at + 4], "big"), "b": int.from_bytes(img[at + 4:at + 8], "big")}


def check(img: bytes, map_text: str, asm_dir: Path) -> list[str]:
    errs, _lens = layout_errors(map_text, asm_dir)
    want = expected(img, map_text)
    for key in COPIES:
        if not copy_ok(img, key, want[key]):
            errs.append(f"copy {key.upper()}: descriptor / CRC32 does not match main's tcAwtoVfCrc")
    try:
        from build_fw_edid_sector import edid_offsets
        edid_offsets(img)
    except ValueError as e:
        errs.append(f"EDID: {e}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("check",))
    ap.add_argument("--bin", required=True, type=Path)
    ap.add_argument("--map", required=True, type=Path)
    ap.add_argument("--asm-dir", type=Path, default=ROOT / "tmp/sdcc-port/asm_bank")
    a = ap.parse_args()
    errs = check(a.bin.read_bytes(), a.map.read_text(errors="replace"), a.asm_dir)
    for e in errs:
        say(f"FAIL {e}")
    say(f"{'PASS' if not errs else 'FAIL'} vf_writer check {a.bin.name}: {len(errs)} error(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
