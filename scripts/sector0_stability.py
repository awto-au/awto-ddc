#!/usr/bin/env python3
"""Which code areas stay byte-identical across past builds: candidates for a rarely-changing sector 0 (awto-ddc#403,
docs/video-flash-design.md section 14). Report only.

usage: sector0_stability.py [--images DIR] [--last N ...] [--top N]
  Images: DIR/<hash>/*.bin + *.map (default tmp/flashed/images: every image flashed to a unit), ordered by .bin mtime,
  duplicates (same .bin bytes) dropped. Areas from the map's area table (CH_* chunks, HOME, GSINIT*, GSFINAL, CSEG,
  XINIT, VECTORS*; ST* stubs skipped: they follow their target). Area bytes = image[address, address + size).
  Stable over the last N images = present in all N with one byte content (absolute operands included, so a stable
  area also had stable callee / XDATA addresses in those builds). Also: how often bank 0 sector 0 itself changed.
Log: ./tmp/logs/sector0_stability.log
"""
import argparse
import hashlib
import itertools
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _log import log_line as _log_line
from _repo import repo_root

ROOT = repo_root()
LOG = ROOT / "tmp/logs/sector0_stability.log"
AREA = re.compile(r"^([A-Za-z_]\w*)\s+([0-9A-F]{8})\s+([0-9A-F]{8}) =\s+\d+\. bytes \((?:REL|ABS),CON,CODE\)", re.MULTILINE)
RUNTIME = re.compile(r"^(HOME|GSINIT\d*|GSFINAL|CSEG|XINIT|VECTORS\w*)$")
SECTOR = 0x1000


CONST_NAME = re.compile(r"^CH_(t[A-Zsc_]|_+str|s_t)")      # SDK / our CONST naming: tables are not decoded
LEN = [1] * 256                                             # 8051 instruction lengths
for _op in (0x02, 0x10, 0x12, 0x20, 0x30, 0x43, 0x53, 0x63, 0x75, 0x85, 0x90, 0xD5, *range(0xB4, 0xC0)):
    LEN[_op] = 3
for _op in (0x05, 0x15, 0x24, 0x25, 0x34, 0x35, 0x40, 0x42, 0x44, 0x45, 0x50, 0x52, 0x54, 0x55, 0x60, 0x62, 0x64, 0x65,
            0x70, 0x72, 0x74, 0x76, 0x77, 0x80, 0x82, 0x86, 0x87, 0x92, 0x94, 0x95, 0xA0, 0xA2, 0xA6, 0xA7, 0xB0, 0xB2,
            0xC0, 0xC2, 0xC5, 0xD0, 0xD2, 0xE5, 0xF5, *range(0x78, 0x80), *range(0x88, 0x90), *range(0xA8, 0xB0),
            *range(0xD8, 0xE0), *range(0x01, 0x100, 0x20), *range(0x11, 0x100, 0x20)):
    LEN[_op] = 2


def masked(code: bytes) -> bytes:
    """Absolute operands zeroed (LJMP / LCALL / MOV DPTR 16 bit, AJMP / ACALL 11 bit): content if the area's targets
    were pinned. Linear decode; data inside code can desync it (heuristic)."""
    out, i = bytearray(code), 0
    while i < len(out):
        op = out[i]
        if op in (0x02, 0x12, 0x90) and i + 2 < len(out):
            out[i + 1] = out[i + 2] = 0
        elif op & 0x1F in (0x01, 0x11) and i + 1 < len(out):
            out[i] &= 0x1F
            out[i + 1] = 0
        i += LEN[op]
    return bytes(out)


def log(s: str) -> None:
    _log_line(s, LOG)


def load(d: Path):
    bins, maps = sorted(d.glob("*.bin")), sorted(d.glob("*.map"))
    if not bins or not maps:
        return None
    img = bins[0].read_bytes()
    areas = {}                                              # name -> (address, size, raw hash, masked hash)
    for m in AREA.finditer(maps[0].read_text(errors="replace")):
        name, addr, size = m.group(1), int(m.group(2), 16), int(m.group(3), 16)
        if name.startswith("ST") or size == 0 or name in areas:
            continue
        b = img[addr:addr + size]
        mb = b if CONST_NAME.match(name) or name.startswith("VECTORS") or name == "XINIT" else masked(b)
        areas[name] = (addr, size, hashlib.sha1(b).hexdigest(), hashlib.sha1(mb).hexdigest())
    return bins[0].stat().st_mtime, hashlib.sha1(img).hexdigest(), img[:SECTOR], areas, d.name


def stable(win, col: int) -> dict:
    """{area: size in the newest image} present in every image of win with one content (col 2 raw, 3 masked)"""
    vers = defaultdict(set)
    for w in win:
        for k, v in w[3].items():
            vers[k].add(v[col])
    last = win[-1][3]
    return {k: last[k][1] for k, v in vers.items() if len(v) == 1 and k in last and all(k in w[3] for w in win)}


def graph(tree: Path):
    """{CH area name: (callees, refs)} from tree/tmp/sdcc-port/asm (current build), names cut like the map (32 chars)"""
    import sdcc_bank as SB
    key = lambda n: ("CH_" + n.removeprefix("_"))[:32]
    out = {}
    for p in sorted((tree / "tmp/sdcc-port/asm").glob("*.asm")):
        for c in SB.Module(p).chunks:
            out[key(c.name)] = ({key(t) for t in c.calls}, {key(r) for r in c.refs})
    return out


def closed(cand: dict, g: dict) -> dict:
    """drop candidates whose calls / CONST refs leave the set (they would move); runtime library calls (__x) stay in"""
    s = dict(cand)
    while True:
        drop = [k for k in s if k in g and any((t not in s and not t.startswith("CH__")) for t in g[k][0] | (g[k][1] & set(g)))]
        if not drop:
            return s
        for k in drop:
            del s[k]


def split(s: dict, last: dict) -> str:
    rt = sum(v for k, v in s.items() if RUNTIME.match(k))
    com = sum(v for k, v in s.items() if not RUNTIME.match(k) and last[k][0] < 0x10000)
    return f"{len(s)} areas {sum(s.values())} B (runtime / startup {rt}, common {com}, banked {sum(s.values()) - rt - com})"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", type=Path, default=ROOT / "tmp/flashed/images")
    ap.add_argument("--tree", type=Path, default=ROOT, help="build tree whose asm gives the call graph for the closure")
    ap.add_argument("--last", type=int, nargs="+", default=[10, 25, 50, 100])
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--fill-window", type=int, default=0, help="window for the fill (default: the largest --last)")
    ap.add_argument("--fill-common", action="store_true", help="fill only from common chunks (frees common space 1:1)")
    ap.add_argument("--budget", type=int, default=0, help="bytes of sector 0 left for chunks: greedy fill from the closed set")
    a = ap.parse_args()
    seen, imgs = set(), []
    for d in sorted(p for p in a.images.iterdir() if p.is_dir()):
        r = load(d)
        if r and r[1] not in seen:
            seen.add(r[1])
            imgs.append(r)
    imgs.sort()
    g = graph(a.tree.resolve())
    log(f"{len(imgs)} distinct images in {a.images} ({imgs[0][4]} .. {imgs[-1][4]}); call graph {a.tree}")
    s0 = sum(1 for p, q in itertools.pairwise(imgs) if p[2] != q[2])
    log(f"bank 0 sector 0 changed between consecutive images: {s0} of {len(imgs) - 1}")
    for n in a.last:
        win = imgs[-n:]
        last = win[-1][3]
        raw, msk = stable(win, 2), stable(win, 3)
        cl = closed(msk, g)
        log(f"last {len(win)}: raw-identical {split(raw, last)}; masked {split(msk, last)}; masked + closed {split(cl, last)}")
    win = imgs[-a.last[-1]:]
    last = win[-1][3]
    cl = closed(stable(win, 3), g)
    log(f"largest closed candidates over the last {len(win)} (bytes, address in the newest image, area):")
    for k, s in sorted(cl.items(), key=lambda kv: -kv[1])[:a.top]:
        log(f"   {s:6} 0x{last[k][0]:06X}  {k}")
    if a.budget:
        fw = imgs[-(a.fill_window or a.last[-1]):]
        fcl, flast = closed(stable(fw, 3), g), fw[-1][3]
        left, fill = a.budget, []
        for k, s in sorted(fcl.items(), key=lambda kv: -kv[1]):
            if not RUNTIME.match(k) and s <= left and (not a.fill_common or flast[k][0] < 0x10000):
                fill.append((k, s))
                left -= s
        log(f"greedy fill (last {len(fw)}{', common only' if a.fill_common else ''}) of {a.budget} B: {a.budget - left} B in {len(fill)} chunks, {left} B left: "
            + ", ".join(f"{k.removeprefix('CH_')} {s}" for k, s in fill))
    for k in sorted(k for k in last if RUNTIME.match(k)):
        seq = [(w[3][k][3], w[0]) for w in win if k in w[3]]
        ch = [b[1] for a_, b in itertools.pairwise(seq) if a_[0] != b[0]]
        when = time.strftime("%Y-%m-%dT%H:%M", time.localtime(ch[-1])) if ch else "never"
        log(f"   runtime {k}: {last[k][1]} B, masked content changed {len(ch)}x over {len(seq)} images, "
            f"last {when} ({sum(1 for s in seq if ch and s[1] > ch[-1])} images since)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
