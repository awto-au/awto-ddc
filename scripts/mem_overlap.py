#!/usr/bin/env python3
"""Memory overlap gate for a linked image (#442): IRAM and XDATA ranges from the final .map + the .rel files it names.

Independent of sdcc_link.py's own layout bookkeeping (dseg_runs, -M grid): DDOVL5 once sat on console statics because of it.
- IRAM CON parts (DSEG, ISEG, DDOVL*): base = map address of the part's own symbol - its .rel offset; size from the .rel.
  sdld puts each module's DSEG part in the first free gap, so the map's DSEG line (synthetic total from 0x00) is never used.
- OVR areas (REG_BANK_n, BIT_BANK, OSEG) and BSEG_BYTES: the map line. Stack: __start__stack .. IRAM end.
- Findings: two owners share a byte; a direct-only area at/above DIRECT_END; BSEG bits outside BSEG_BYTES; a part with no
  symbol to place it; absolute IRAM (IABS, `__at`: not modelled); a .rel symbol or the BSEG bit total that disagrees with the map (.rel files not this image's build).
- XDATA: every XDATA area line of the map: pairwise disjoint, inside the pool, clear of the DDC RAM windows (chip_mem).
usage: mem_overlap.py MAP   exit 1 on any finding. Log: tmp/logs/mem_overlap.log
"""
import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chip_mem as CM
from _log import Logger
from _repo import ROOT

IRAM_END = 0x100             # 8052 indirect RAM top
DIRECT_END = CM.DIRECT_END
XRAM_END = max(CM.XRAM[1], CM.XRAM_DRAM_LOG_END)    # the map alone can't tell the DRAM log variant: its (larger) pool
MAP_NAME_W = 32              # sdld prints at most this many characters of a symbol name in the map
BIT_RAM_BASE = 0x20          # bit address b lives in byte BIT_RAM_BASE + b // 8 (8051 bit-addressable RAM)
OVR = 0x04                   # ASxxxx area flag: parts overlap (size = max)
ABS = 0x08                   # ASxxxx area flag: absolute (.org placement)
IRAM_PARTS = re.compile(r"(DSEG|ISEG|IABS|DDOVL\w*)$")             # placed per module part, located by symbol
IRAM_LINES = re.compile(r"(REG_BANK_\d|BIT_BANK|OSEG|BSEG_BYTES)$")  # the map line is the real range
DIRECT_ONLY = re.compile(r"(DSEG|OSEG|BSEG_BYTES|BIT_BANK|REG_BANK_\d|DDOVL\w*)$")

AREA_LINE = re.compile(r"^(\S+)\s+([0-9A-F]{8})\s+([0-9A-F]{8}) =\s+\d+\. bytes \(([^)]*)\)", re.MULTILINE)
SYM_LINE = re.compile(r"^(?:[A-Z]:)?\s+([0-9A-F]{8})\s+(\S+)", re.MULTILINE)
LINKED = re.compile(r"^(\S+\.(?:rel|lib))\s*\n\s+\[\s*([^\]]*?)\s*\]", re.MULTILINE)


def map_areas(mt: str) -> dict:
    """area name -> (addr, size, attributes) from the map's area lines (an area printed twice is one area)."""
    return {n: (int(a, 16), int(s, 16), at) for n, a, s, at in AREA_LINE.findall(mt)}


def map_syms(mt: str) -> dict:
    return {n: int(a, 16) for a, n in SYM_LINE.findall(mt)}


def rel_areas(text: str) -> list:
    """[(area, size, flags, addr, [(symbol, offset)])] of one .rel module."""
    out = []
    for ln in text.splitlines():
        if ln.startswith("A "):
            f = ln.split()
            out.append((f[1], int(f[3], 16), int(f[5], 16), int(f[7], 16), []))
        elif ln.startswith("S ") and out and " Def" in ln:
            n, d = ln.split()[1:3]
            out[-1][4].append((n, int(d[3:], 16)))
    return out


def ar_members(lib: Path) -> dict:
    """member name -> text of an ar archive (sdar: GNU '//' long names or BSD '#1/len')."""
    b, out, longs, i = lib.read_bytes(), {}, b"", 8
    while i + 60 <= len(b):
        name, size = b[i:i + 16].decode().strip(), int(b[i + 48:i + 58].decode().strip())
        data = b[i + 60:i + 60 + size]
        if name == "//":
            longs = data
        elif name.startswith("#1/"):
            k = int(name[3:])
            name, data = data[:k].rstrip(b"\0").decode(), data[k:]
        elif name.startswith("/") and name[1:].isdigit():
            o = int(name[1:])
            name = longs[o:longs.index(b"/\n", o)].decode()
        name = name.rstrip("/")
        if name:
            out[name] = data.decode(errors="replace")
        i += 60 + size + (size & 1)
    return out


def linked_modules(mt: str) -> tuple:
    """({label: .rel text}, {label: .rst path}) of every file the map lists as linked (library members by name)."""
    out, rst, libs = {}, {}, {}
    for path, member in LINKED.findall(mt):
        p = Path(path)
        if p.suffix == ".rel":
            out[p.stem], rst[p.stem] = p.read_text(errors="replace"), p.with_suffix(".rst")
        else:
            libs.setdefault(p, ar_members(p) if p.is_file() else {})
            out[f"{p.name}({member})"] = libs[p].get(member, "")
    return out, rst


def rst_base(text: str, area: str):
    """First linked address after `.area AREA` in a sdld -u listing (.rst), else None: places a part with no global."""
    m = re.search(rf"^.*\.area\s+{re.escape(area)}\b.*$((?:\n(?!.*\.area\b).*)*)", text, re.MULTILINE)
    a = re.search(r"^\s+([0-9A-F]{6})\s", m.group(1), re.MULTILINE) if m else None
    return int(a.group(1), 16) if a else None


def check(mt: str, mods: dict, xdata: bool = True, rst: dict | None = None) -> tuple:
    """(findings, ranges) for map text + {module: .rel text} (+ {module: .rst path} for parts with no global symbol).
    ranges = [(lo, hi, owner, space)]."""
    bad, ranges = [], []
    areas, syms = map_areas(mt), map_syms(mt)
    bits = 0
    for mod, text in mods.items():
        if not text:
            bad.append(f"{mod}: .rel text not found")
            continue
        for area, size, flags, _, defs in rel_areas(text):
            if area == "BSEG":
                bits += size
            if not size or not IRAM_PARTS.match(area):
                continue
            if flags & ABS:                                  # size = top .org, not bytes used: extend the gate when one appears
                bad.append(f"{area}:{mod}: absolute IRAM ({size} B span) not modelled by this gate")
                continue
            if flags & OVR:
                bad.append(f"{area}:{mod}: OVR part, not a placed part (this gate only knows CON parts)")
                continue
            at = {n: syms.get(n, syms.get(n[:MAP_NAME_W])) for n, _ in defs}
            missing = [n for n, v in at.items() if v is None]
            bases = {at[n] - o for n, o in defs if at[n] is not None}
            if not defs and (rp := (rst or {}).get(mod)) and rp.is_file() and (b := rst_base(rp.read_text(errors="replace"), area)) is not None:
                bases = {b}                          # function statics: local labels only, the .rst has the address
            if missing or len(bases) != 1:
                why = f"symbols {missing[:3]} not in the map" if missing else \
                    "no symbol to place it" if not bases else f"symbols disagree on the base {sorted(map(hex, bases))}"
                bad.append(f"{area}:{mod} ({size} B): {why} (.rel not this image's build?)")
                continue
            lo = bases.pop()
            ranges.append((lo, lo + size, f"{area}:{mod}", "iram"))
    for n, (a, s, at) in areas.items():
        if s and IRAM_LINES.match(n) and "XDATA" not in at:
            ranges.append((a, a + s, n, "iram"))
    stack = syms.get("__start__stack")
    if stack is None:
        bad.append("no __start__stack in the map")
    else:
        ranges.append((stack, IRAM_END, "stack", "iram"))
    if "s_BSEG" in syms and "l_BSEG" in syms:
        lb = syms["l_BSEG"]
        if lb != bits:
            bad.append(f"BSEG: map {lb} bits, .rel parts {bits} bits (.rel not this image's build?)")
        if lb:
            sb = syms["s_BSEG"]
            lo, hi = BIT_RAM_BASE + sb // 8, BIT_RAM_BASE + -(-(sb + lb) // 8)
            ba, bs, _ = areas.get("BSEG_BYTES", (0, 0, ""))
            if not (ba <= lo and hi <= ba + bs):
                bad.append(f"BSEG bits 0x{sb:x}+{lb} -> bytes 0x{lo:02x}..0x{hi - 1:02x} outside BSEG_BYTES 0x{ba:02x}+{bs}")
    for lo, hi, who, _ in ranges:
        end = DIRECT_END if DIRECT_ONLY.match(who.split(":")[0]) else IRAM_END
        if lo < 0 or hi > end:
            bad.append(f"{who} 0x{lo:02x}..0x{hi - 1:02x} past 0x{end:02x}")
    if xdata:
        for n, (a, s, at) in areas.items():
            if s and "XDATA" in at:
                ranges.append((a, a + s, n, "xdata"))
                if a < CM.XRAM[0] or a + s > XRAM_END:
                    bad.append(f"{n} 0x{a:04x}+{s} outside the XDATA pool 0x{CM.XRAM[0]:04x}..0x{XRAM_END:04x}")
        ranges += [(lo, hi, f"ddc_ram 0x{lo:04x}", "xdata") for lo, hi in CM.DDC_RAM]
    for sp in ("iram", "xdata"):
        rs = sorted(r for r in ranges if r[3] == sp)
        top = None                                   # widest range so far: catches overlaps that skip a neighbour
        for r in rs:
            if top and r[0] < top[1]:
                bad.append(f"{sp} overlap: {top[2]} 0x{top[0]:04x}..0x{top[1] - 1:04x} and {r[2]} 0x{r[0]:04x}..0x{r[1] - 1:04x}")
            if not top or r[1] > top[1]:
                top = r
    return bad, ranges



def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("map", type=Path, help="linker map of the image (tmp/fw/<stem>.map)")
    ap.add_argument("--no-xdata", action="store_true", help="IRAM only")
    a = ap.parse_args()
    log = Logger(ROOT / "tmp/logs/mem_overlap.log").say
    t0 = time.monotonic()
    mt = a.map.read_text(errors="replace")
    try:
        mods, rst = linked_modules(mt)
    except OSError as e:
        log(f"FAIL {a.map.name}: linked .rel unreadable: {e}")
        return 1
    if not mods:
        log(f"FAIL {a.map.name}: no 'Files Linked' list in the map")
        return 1
    bad, ranges = check(mt, mods, xdata=not a.no_xdata, rst=rst)
    for lo, hi, who, sp in sorted(r for r in ranges if r[3] == "iram"):
        log(f"  iram 0x{lo:02x}..0x{hi - 1:02x} {hi - lo:3d} B {who}")
    nx = sum(1 for r in ranges if r[3] == "xdata")
    for b in bad:
        log(f"  FINDING {b}")
    dt = time.monotonic() - t0
    log(f"{'FAIL' if bad else 'PASS'} {a.map.name}: {len(mods)} modules, "
        f"{len(ranges) - nx} IRAM + {nx} XDATA ranges, {len(bad)} findings, {dt:.2f} s")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
