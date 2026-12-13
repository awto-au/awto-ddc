#!/usr/bin/env python3
"""Build the RL6449 firmware image with SDCC: port -> EDID -> asm -> RAM overlay -> banks -> link -> bin.

usage: fw_build.py --serial AWT26110003 [--skip-compile] [--common 0x5000]
  output: tmp/fw/<serial>/fw.ihx, fw.map, fw.bin (bank k at file offset k*64 KiB), build.json
  --skip-compile  reuse tmp/sdcc-port/asm (skip port/EDID/compile)
  --layout FILE   tracked bank map (fw/bank_map.tsv: region per fn / const, scripts/sdcc_layout.py); offsets are packed
                  compactly every build into tmp/sdcc-port/bank_layout.new.tsv (#44); missing/empty file = create the map
  --extra-fw DIR  extra source root (or $AWTO_EXTRA_FW): DIR/**/*.c *.h *.inc *.asm join the build like fw/ files and the AWTO_APP table
                  is generated; adds -D _AWTO_EXTRA_APPS=_ON; the build is a variant (tracked maps untouched), docs/extra-apps.md
  --src-patch F   JSON [{file, old, new}] applied to tmp/sdcc-port/src after `port` (measurement edits, no SDK change)
Memory (SDK + board, awto-ddc#8):
- XDATA window 0xD700-0xF6FF; fixed DDC RAM for D1-D3 at E280/E480/E680 (+256 B each) splits it
  into holes; each module's XSEG area is pinned to a slot in fw/xdata_layout.tsv (scripts/xdata_layout.py).
- Code: common [0, COMMON) copied into every bank; BANK<n> linked at n*0x10000 + COMMON.
Log: ./tmp/logs/fw_build.log
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import isostamp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import image_variant as IV
import msg_table as MT
import sdcc_link
import sdcc_tools as T
import xdata_layout as XL
from sdcc_overlay import repo_root

ROOT = repo_root()
LOG = None
import itertools

import chip_mem as CM
import fw_dirs as FD


def _xram() -> tuple:
    """pool from fw/rl6449_memory.toml; the sync ring is 718 B (default) or a 344 B tail with the DRAM log (-D _AWTO_DRAM_LOG=_ON / _OFF, else the header default)"""
    m = re.search(r"-D\s*_AWTO_DRAM_LOG=(_ON|_OFF)", os.environ.get("K2S_SDCC_EXTRA", ""))
    d = re.search(r"#define\s+_AWTO_DRAM_LOG\s+(_ON|_OFF)", (ROOT / "fw/sdk/Project/Header/RL6449_Project.h").read_text())
    on = (m.group(1) if m else d.group(1)) == "_ON"
    return (CM.XRAM[0], CM.XRAM_DRAM_LOG_END if on else CM.XRAM[1])


XRAM = _xram()                                                # fw/rl6449_memory.toml (#149 a)
EDID_RAM = CM.DDC_RAM
BANK = CM.BANK_SIZE
NBANKS = CM.CODE_BANKS
# Step timeouts = stall guards; measured: port 15 s, compile --asm 64 s worst file (whole run ~70 s), overlay 10 s,
# bank 5 s, link 20 s (first runs 2026-11-04). 3x cold worst case per awto-dan#53.
TIMEOUT = {"port": 60, "edid": 60, "pp": 180, "asm": 240, "overlay": 60, "isr": 60, "bank": 60, "link": 120,
           "osdfit": 5}                                  # osdfit: 0.03 s idle (2026-11-27); 5 s = a cold Python start at load ~25
LIB_UV2 = "Kernel/Scaler/RL6449_Series_Scaler/Lib/RL6449_Series_Lib.Uv2"   # Realtek ships it as a .LIB
WORK_DIR = ROOT / "tmp/sdcc-port"
ASM = ROOT / "tmp/sdcc-port/asm"
SEL = ROOT / "tmp/sdcc-port/asm_sel"


def log(s):
    line = f"{isostamp.now()} {s}"
    print(line); LOG.write(line + "\n"); LOG.flush()


def run(step, cmd):
    log(f"[{step}] {' '.join(map(str, cmd))}")
    env = dict(os.environ, PYTHONHASHSEED="0")              # set iteration order -> reproducible bank packing
    r = subprocess.run(list(map(str, cmd)), capture_output=True, text=True, timeout=TIMEOUT[step], cwd=ROOT, env=env, check=False)
    LOG.write(r.stdout + r.stderr); LOG.flush()
    if r.returncode:
        print((r.stdout + r.stderr)[-3000:])
        sys.exit(f"[{step}] failed rc={r.returncode}")
    return r.stdout


def apply_src_patch(p: Path):
    """Measurement edits on the derived tree (tmp/sdcc-port/src); each old string must occur exactly once."""
    for e in json.loads(p.read_text()):
        f = ROOT / "tmp/sdcc-port/src" / e["file"]
        t = f.read_text(errors="replace")
        if t.count(e["old"]) != 1:
            sys.exit(f"src-patch: {e['file']}: old text found {t.count(e['old'])}x")
        f.write_text(t.replace(e["old"], e["new"]))
        log(f"src-patch applied: {e['file']}")


def holes():
    h, cur = [], XRAM[0]
    for a, b in sorted(EDID_RAM):
        if a > cur:
            h.append((cur, a))
        cur = max(cur, b)
    if cur < XRAM[1]:
        h.append((cur, XRAM[1]))
    return h


def xclear_asm():
    """Startup RAM clear: one loop per XDATA hole at the fixed bounds (DDC RAM skipped); no l_XSEG, so no size reaches common.
    8 stores per loop pass (#471): the loop overhead was 2 of 5 cycles per byte; the remainder is straight-line."""
    out = []
    for i, (a, b) in enumerate(holes()):
        q, r = divmod(b - a, 8)
        body = ["\tmovx\t@dptr,a\n\tinc\tdptr"] * 8
        if q:
            out += [f"\tmov\tr1,#0x{q & 255:02x}", f"\tmov\tr2,#0x{(q + 255) >> 8:02x}", f"\tmov\tdptr,#0x{a:04x}", "\tclr\ta",
                    f"0000{i + 1}$:", *body, f"\tdjnz\tr1,0000{i + 1}$", f"\tdjnz\tr2,0000{i + 1}$"]
        else:
            out += [f"\tmov\tdptr,#0x{a:04x}", "\tclr\ta"]
        out += ["\tmovx\t@dptr,a\n\tinc\tdptr"] * r
    return "\n".join(out)


def area_sizes(rel: Path) -> dict:
    s = {}
    for m in re.finditer(r"^A (\w+) size (\w+)", rel.read_text(errors="replace"), re.MULTILINE):
        s[m.group(1)] = s.get(m.group(1), 0) + int(m.group(2), 16)
    return s


XLAYOUT = "fw/xdata_layout.tsv"
LIB_XSEG_MARGIN = 37      # SDCC lib XSEG (_mullong/_divulong params) x1.25, measured in awto-ddc#157; check_xdata catches an overrun


def check_xdata(mp: str, hs):
    """Every XDATA area must lie inside one hole (EDID DDC RAM between holes is hardware-owned)."""
    bad = []
    for m in re.finditer(r"^(X\w*SEG\d*|XS_\w+)\s+([0-9A-F]{8})\s+([0-9A-F]{8})", mp, re.MULTILINE):
        a, n = int(m.group(2), 16), int(m.group(3), 16)
        if n and not any(lo <= a and a + n <= hi for lo, hi in hs):
            bad.append(f"{m.group(1)} 0x{a:04x}+{n}")
    spans = sorted((int(m.group(2), 16), int(m.group(3), 16), m.group(1)) for m in re.finditer(
        r"^(X\w*SEG\d*|XS_\w+)\s+([0-9A-F]{8})\s+([0-9A-F]{8})", mp, re.MULTILINE) if int(m.group(3), 16))
    bad += [f"{p[2]} overlaps {q[2]}" for p, q in itertools.pairwise(spans) if p[0] + p[1] > q[0] and p[0] != q[0]]
    if bad:
        sys.exit(f"XDATA outside holes {[(hex(a), hex(b)) for a, b in hs]}: {sorted(set(bad))}")


def check_layout(mp: str, pins: dict, layout: str):
    """Every pinned area sits at its slot; residual areas (vectors/HOME/GSINIT/library/XINIT) end below resid_end."""
    got, want = {}, {}                                       # the map prints area names cut to 32 chars
    for m in re.finditer(r"^((?:CH|ST)\S*)\s+([0-9A-F]{8})\s+([0-9A-F]{8}) =", mp, re.MULTILINE):
        got.setdefault(m.group(1)[:32], []).append(int(m.group(2), 16))
    for n, v in pins.items():
        want.setdefault(n[:32], []).append(v)
    bad = [n for n in want if sorted(want[n]) != sorted(got.get(n, []))]
    if bad:
        sys.exit(f"layout: {len(bad)} areas not at their slot in the map: {bad[:5]}")
    end = 0
    for m in re.finditer(r"^(HOME|GSINIT\d*|GSFINAL|CSEG|CONST|XINIT)\s+([0-9A-F]{8})\s+([0-9A-F]{8})", mp, re.MULTILINE):
        lo, n = int(m.group(2), 16), int(m.group(3), 16)
        if n and lo < BANK:
            end = max(end, lo + n)
    resid = int(next((l.split()[1] for l in Path(layout).read_text().splitlines() if l.startswith("#resid_end")), "0"), 0)
    log(f"layout: {len(pins)} areas at their slots; residual areas end 0x{end:x} (resid_end 0x{resid:x})")
    if end > resid:
        sys.exit(f"layout: residual areas end 0x{end:x} > resid_end 0x{resid:x}: raise --resid-end (relayout)")


def promote_layout(new: Path, tracked: Path):
    """Copy the bank map sdcc_bank wrote onto the tracked file, only called after link + check_layout passed (#51.4)."""
    t = new.with_name("bank_map.new.tsv").read_text()
    if not tracked.exists() or tracked.read_text() != t:
        tracked.write_text(t)
        log(f"layout promoted: {tracked}")


XDATA_STAT = {}


def split_xseg(asm_dir: Path, compact: bool = False):
    """Rename each module's XSEG to XS_<module> and give it its slot from fw/xdata_layout.tsv (scripts/xdata_layout.py)."""
    hs = sorted(holes(), key=lambda h: h[0] - h[1])           # largest hole first: library XSEG at its start, XISEG at its tail
    rels = sorted(asm_dir.glob("*.rel"))
    sizes = {r.stem: area_sizes(r).get("XSEG", 0) for r in rels}
    sizes = {m: s for m, s in sizes.items() if s}
    xis = sum(area_sizes(r).get("XISEG", 0) for r in rels)
    reserved = [(hs[0][0], hs[0][0] + LIB_XSEG_MARGIN)] + ([(hs[0][1] - xis, hs[0][1])] if xis else [])
    old = XL.load(ROOT / XLAYOUT)
    import vf_writer as VW  # the writer's XDATA never under the page engine's window (#427)
    rows, info = XL.place(old, sizes, hs, reserved, compact=compact, avoid={m: [VW.PROG_WIN] for m in VW.WINDOW_FREE})
    if len({(XL.PREFIX + m)[:XL.MAPW] for m in rows}) != len(rows):
        sys.exit("xdata layout: two module names share their first 29 characters (the map cuts area names to 32)")
    for r in rels:
        if r.stem in rows:
            r.write_text(re.sub(r"^A XSEG size", f"A {XL.PREFIX}{r.stem} size", r.read_text(errors="replace"), count=1, flags=re.MULTILINE))
    new = ROOT / "tmp/sdcc-port/xdata_layout.new.tsv"
    new.write_text(XL.dump(rows))
    log(f"XDATA holes {[(hex(a), hex(b)) for a, b in hs]}; {len(rows)} modules, kept {info['kept']}, re-homed {len(info['moved'])} {info['moved'] if len(info['moved']) <= 12 else ''}"
        f"{', COMPACTED (full churn)' if info['compacted'] else ''}")
    for a, n, fr, big in info["per_hole"]:
        log(f"XDATA hole 0x{a:04x} size {n} B: free {fr} B, largest gap {big} B")
    pool = sum(b - a for a, b in hs)
    log(f"XDATA free {info['free']} B of {pool} B")
    XDATA_STAT.update(free=info["free"], pool=pool, per_hole=info["per_hole"], moved=info["moved"])
    return hs, rows, new


def select_lib():
    """Project asm + only the Lib modules needed to resolve its globals (like a linker pulling from a .LIB)."""
    import shutil
    if SEL.exists():
        shutil.rmtree(SEL)
    SEL.mkdir(parents=True)
    proj = sorted(ASM.glob("*.asm"))
    lib = sorted((ASM / Path(LIB_UV2).parent).rglob("*.asm"))
    globl = lambda t: set(re.findall(r"^\s+\.globl\s+(\w+)", t, re.MULTILINE))
    defs = lambda t: globl(t) & set(re.findall(r"^(\w+)::?\s*$", t, re.MULTILINE))     # SDCC: `_f:` + .globl
    # sdcc emits no .globl for an extern only used as an operand (`mov dptr,#_g_ucColAMax`): those count as refs too
    ops = lambda t: set(re.findall(r"\b(_[A-Za-z]\w*)\b", "\n".join(l for l in t.splitlines() if not l.lstrip().startswith(";"))))
    labels = lambda t: set(re.findall(r"^(\w+)::?", t, re.MULTILINE))
    refs = lambda t: (globl(t) | ops(t)) - defs(t) - labels(t)
    lib_def = {}
    for p in lib:
        for d in defs(p.read_text(errors="replace")):
            lib_def.setdefault(d, p)
    have, need, take = set(), set(), []
    for p in proj:
        t = p.read_text(errors="replace"); have |= defs(t); need |= refs(t)
    work = sorted(need - have)
    while work:
        x = work.pop()
        p = lib_def.get(x)
        if p is None or p in take:
            continue
        take.append(p)
        t = p.read_text(errors="replace"); have |= defs(t)
        work += sorted(refs(t) - have)
    for p in proj + take:
        if (SEL / p.name).exists():
            sys.exit(f"module name clash in selection: {p.name}")
        shutil.copy2(p, SEL / p.name)
    log(f"lib: {len(take)}/{len(lib)} modules selected: {', '.join(q.stem for q in take)}")


VEC_END = CM.VECTORS_END


ISR_RE = re.compile(r"^;\s+\S+:\d+: void (\w+)\s*\(void\)\s*__interrupt\s*\(\s*(\d+)\s*\)", re.MULTILINE)
VEC_COUNT = (VEC_END - 3) // 8
VEC_ALWAYS = {0: "EXINT0", 1: "Timer0", 2: "EXINT1", 5: "Timer2", 8: "WDT"}      # enabled in every image
VEC_PROBE = """#include "SysInclude.h"
#if(_UART_SUPPORT == _ON)
AWTO_VEC 4 serial
#endif
#if(_INSTANT_TIMER_EVENT_1 == _ON)
AWTO_VEC 3 Timer1
#endif
#if(_USB3_RETIMER_SUPPORT == _ON)
AWTO_VEC 9 EXINT3
#endif
"""


def required_vectors() -> dict:
    """Vectors this image needs a handler for: the always-on five plus those its config macros enable (one sdcpp run)."""
    import shlex

    import fw_compile as FC
    probe = ROOT / "tmp/sdcc-port/vec_probe.c"
    probe.write_text(VEC_PROBE)
    _files, defines, incs, model = FC.parse_uv2(FC.SRC / "STD_FW_1P.Uv2", "RL6449_Project")
    sysdir = FC.SRC / "Kernel/System/Code"
    cmd = FC.sdcc_cmd(sysdir / "SysMain.c", (FC.SRC / "STD_FW_1P.Uv2").parent, defines, incs, model) + [f"-I{sysdir}"] \
        + shlex.split(os.environ.get("K2S_SDCC_EXTRA", "")) + ["-E", str(probe)]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT["pp"], check=False)
    if r.returncode:
        sys.exit(f"vectors: preprocessing the config probe failed rc {r.returncode}: {r.stderr[-300:]}")
    req = dict(VEC_ALWAYS)
    req.update({int(n): name for n, name in re.findall(r"^AWTO_VEC (\d+) (\w+)", r.stdout, re.MULTILINE)})
    return req


def vector_table(asm_texts, required: dict):
    """-> (isr {n: '_Name'}, asm lines of the table). ValueError: no ISR found (SDCC comment format changed?),
    an ISR number outside the table, or a required vector without a handler. Unrequired free slots get `reti`."""
    isr = {}
    for t in asm_texts:
        for name, n in ISR_RE.findall(t):
            isr[int(n)] = "_" + name
    if not isr:
        raise ValueError("no `; file:line: void Name(void) __interrupt(N)` comment found in any banked asm: the SDCC asm comment format changed or no ISR was compiled")
    bad = sorted(n for n in isr if not 0 <= n < VEC_COUNT)
    if bad:
        raise ValueError(f"ISR number(s) {bad} outside the vector table (0..{VEC_COUNT - 1}, vectors end 0x{VEC_END:x}): {[isr[n] for n in bad]}")
    missing = sorted(n for n in required if n not in isr)
    if missing:
        raise ValueError("required interrupt vector(s) without a handler: " + ", ".join(f"{n} ({required[n]}, 0x{3 + 8 * n:x})" for n in missing))
    lines = ["\t.module awto_vectors", "\t.globl __sdcc_gsinit_startup"] + [f"\t.globl {v}" for v in isr.values()]
    lines += ["\t.area VECTORS (ABS,CODE)", "\t.org 0x0000", "\tljmp __sdcc_gsinit_startup"]
    for n in range(VEC_COUNT):
        lines += [f"\t.org 0x{3 + 8 * n:04x}", f"\tljmp {isr[n]}" if n in isr else "\treti"]
    return isr, lines


def write_vectors(bank_dir: Path, required: dict | None = None):
    """SDCC emits ISR vectors only in main's file when the ISR prototypes are visible there; SysMain.c does not
    see them, so the first image had no vectors (hardware died at the first interrupt, #8). Generate them:
    reset + ljmp per ISR found in the banked asm, reti elsewhere; HOME is based after the table.
    The build fails when a vector the image enables has no handler (required_vectors)."""
    required = required_vectors() if required is None else required
    try:
        isr, lines = vector_table([a.read_text(errors="replace") for a in sorted(bank_dir.glob("*.asm"))], required)
    except ValueError as e:
        sys.exit(f"vectors: {e}")
    (bank_dir / "awto_vectors.asm").write_text("\n".join(lines) + "\n")
    run("bank", [T.tool("sdas8051"), "-plosgffw", bank_dir / "awto_vectors.rel", bank_dir / "awto_vectors.asm"])
    log("vectors: " + ", ".join(f"0x{3 + 8 * n:x} {isr.get(n, 'reti')}{' [required]' if n in required else ''}" for n in range(VEC_COUNT)))


def parse_ihx(p: Path) -> dict:
    mem, base = {}, 0
    for line in p.read_text().split():
        n, addr, typ = int(line[1:3], 16), int(line[3:7], 16), int(line[7:9], 16)
        data = bytes.fromhex(line[9:9 + 2 * n])
        if typ == 0:
            for i, b in enumerate(data):
                mem[base + addr + i] = b
        elif typ == 4:
            base = int.from_bytes(data, "big") << 16
        elif typ == 2:
            base = int.from_bytes(data, "big") << 4
    return mem


RELEASE_HEADROOM = (0, 128, 256, 512, 1024, 2048)    # bytes free per bank tried in this order at each bank count (constants moved after the plan need a little room)


def bank_args(a, new_layout):
    """sdcc_bank.py command line of this build (scripts/bank_pack.py runs the same step alone)."""
    pin = ",".join(x for x in (a.pin_common, (ROOT / "tmp/sdcc-port/pin_common.txt").read_text().strip()
                               if (ROOT / "tmp/sdcc-port/pin_common.txt").exists() else "") if x)
    return ["scripts/sdcc_bank.py", "--common-max", hex(a.common), "--banks", NBANKS,
            *(["--layout", a.layout, "--layout-out", new_layout] if a.layout else []),
            *(["--local-stubs"] if a.local_stubs else []),
            *(["--inline-consts", str(a.inline_consts)] if a.inline_consts else []),
            *(["--const-to-callee"] if a.const_to_callee else []),
            *(["--ptr-safe", a.ptr_safe] if a.ptr_safe else []),
            *(["--cluster", a.cluster] if a.cluster else []),
            *(["--cluster-weights", a.cluster_weights] if a.cluster_weights else []),
            "--mode", a.layout_mode, *(["--headroom", str(a.headroom)] if a.layout_mode == "release" else []),
            *(["--repack", "--headroom", str(a.headroom)] if a.repack and a.layout_mode == "dev" else []),
            *(["--cluster-weights", "fw/cluster_weights.json"] if a.layout_mode and not a.cluster_weights else []),
            *(["--pin-common", pin] if pin else []),
            *(["--resid-end", a.resid_end] if a.resid_end else [])]


def release_bank_step(a, py, new_layout, out=None):
    """Fewest banks, then least headroom, that the whole bank step accepts (deterministic order); returns (banks, headroom)."""
    tried = []
    for nb in range(max(MT.MSG_BANK + 1, a.release_min_banks), CM.CODE_BANKS + 1):
        for hr in ((a.release_headroom,) if a.release_headroom else RELEASE_HEADROOM):
            a.headroom = hr
            cmd = [py, *bank_args(a, new_layout), "--banks", str(nb), *(["--out", str(out)] if out else [])]
            r = subprocess.run([str(x) for x in cmd], cwd=ROOT, capture_output=True, text=True, check=False)
            tried.append((nb, hr, r.returncode))
            if r.returncode == 0:
                log(f"release layout: {nb} banks, headroom {hr} B per bank (tried {tried})")
                return nb, hr
    sys.exit(f"release layout: no fit in {CM.CODE_BANKS} banks (tried {tried})")


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", required=True)
    ap.add_argument("--skip-compile", action="store_true")
    ap.add_argument("--common", type=lambda x: int(x, 0), default=CM.COMMON_END)
    ap.add_argument("--layout", default="fw/bank_map.tsv",
                    help="tracked bank map (default); '' = no map, first-fit packing")
    ap.add_argument("--local-stubs", action=argparse.BooleanOptionalAction, default=True, help="passed to sdcc_bank: bank-local stubs for fns called only from banks")
    ap.add_argument("--ptr-safe", default="_AwtoPutStr", help="passed to sdcc_bank (common readers that never forward a pointer)")
    ap.add_argument("--const-to-callee", action=argparse.BooleanOptionalAction, default=True, help="passed to sdcc_bank")
    ap.add_argument("--inline-consts", type=int, default=0, help="passed to sdcc_bank")
    ap.add_argument("--cluster", choices=["module", "fn"], default="",
                    help="call-graph bank placement; only valid while a layout is being created (missing/empty --layout file)")
    ap.add_argument("--cluster-weights", default="", help="passed to sdcc_bank (measured call counts, fw/cluster_weights.json)")
    ap.add_argument("--pin-common", default="_ScalerTimerDelayXms,_ScalerTimerPollingFlagProc,_AwtoPutStr,_AwtoStackPaint,_AwtoStackCheck,_AwtoStackDeepTest,_AwtoDbgIsrCmd_EXINT1,_ScalerTimerWaitForEvent,_AwtoWaitLog,_AwtoWaitPump,_AwtoPsPollSite,_AwtoDelayLoops,_AwtoDelayXus,_AwtoDelayCnt,_AwtoDelayEnd,_AwtoDelayLong,_AwtoWdtPoke,_AwtoPassStamp,_ScalerSyncDpHpdIrqAssertTimer2EventProc_EXINT,_RxRegGetBit,_RxRegGetByte,_RxRegSetBit,_RxRegSetByte",
                    help="passed to sdcc_bank (comma list of fns forced into common; OSD string helper: callers pass bank-local literals; stack canary fns read SP: no trampoline bytes in between; the EXINT1 debug reply: no banked call in the ISR; ScalerTimerWaitForEvent reads its caller's return address (#216): no stub; AwtoWaitLog / AwtoWaitPump / ScalerTimerDelayXms / PollingFlagProc read SP)")
    ap.add_argument("--layout-mode", choices=["dev", "release"], default="dev",
                    help="dev (default): code spread over all banks, per-chunk slots kept from fw/bank_map.tsv (a small edit rewrites few sectors); "
                         "release: densest packing in the fewest banks, regenerated every build, fw/bank_map.tsv untouched (docs/flash-layout.md)")
    ap.add_argument("--release-headroom", type=lambda x: int(x, 0), default=0, help="release layout: this headroom per bank only (a variant with more free tail)")
    ap.add_argument("--release-min-banks", type=int, default=0, help="release layout: start the search at this bank count (a variant with more banks)")
    ap.add_argument("--repack", action="store_true", help="one-time: re-assign every banked fn / const by call affinity into code_banks banks "
                    "(sdcc_bank --repack; the new fw/bank_map.tsv is a full relocation)")
    ap.add_argument("--headroom", type=lambda x: int(x, 0), default=0, help="--repack: bytes kept free in every bank")
    ap.add_argument("--src-patch", default="")
    ap.add_argument("--extra-fw", default=os.environ.get(FD.EXTRA_ENV, ""), help="extra source root (default $AWTO_EXTRA_FW), docs/extra-apps.md")
    # 0xc38: the --keil-compat /0 wrappers (_divulong_keil etc.) end the library at 0xc12 (awto-sdcc#36)
    ap.add_argument("--xdata-compact", action="store_true", help="re-place every module's XDATA from scratch (full-churn flash; fw/xdata_layout.tsv rewritten)")
    ap.add_argument("--xdata-floor", type=int, default=0, help="no-op, kept one release for old callers (the floor was removed)")
    ap.add_argument("--resid-end", default=hex(CM.RESID_END), help="passed to sdcc_bank: common bytes kept for vectors/library before "
                    "the chunk slots; a different value needs a new layout file")
    a = ap.parse_args(argv)
    if a.extra_fw:
        ex = Path(a.extra_fw).resolve()
        if not ex.is_dir():
            sys.exit(f"--extra-fw {a.extra_fw!r} is not a directory; nothing done")
        a.extra_fw = str(ex)
        os.environ[FD.EXTRA_ENV] = a.extra_fw                 # fw_compile / pp_audit / lints of this process tree read it (scripts/fw_dirs.py)
        if "_AWTO_EXTRA_APPS=_ON" not in os.environ.get("K2S_SDCC_EXTRA", ""):
            os.environ["K2S_SDCC_EXTRA"] = (os.environ.get("K2S_SDCC_EXTRA", "") + " -D_AWTO_EXTRA_APPS=_ON").strip()
    else:
        os.environ.pop(FD.EXTRA_ENV, None)
    if a.layout and Path(os.path.normpath(ROOT / a.layout)).is_relative_to(ROOT / "tmp"):
        sys.exit(f"layout: {a.layout!r} is under tmp/: the build uses only the tracked bank map (fw/bank_map.tsv), "
                 "so any worktree rebuilds the same image from git")
    if a.cluster:
        import sdcc_layout
        if not a.layout or sdcc_layout.Layout.load(ROOT / a.layout).rows:
            sys.exit(f"--cluster only applies while creating a layout: --layout {a.layout!r} is "
                     f"{'unset' if not a.layout else 'an existing layout (delete it to re-cluster)'}; nothing done")
    return a


def main() -> int:
    global LOG
    a = parse_args()
    (ROOT / "tmp/logs").mkdir(parents=True, exist_ok=True)
    LOG = (ROOT / "tmp/logs/fw_build.log").open("a")
    py = sys.executable
    log(f"byte order: {'BIG-endian (--big-endian, Keil order)' if T.BIG_ENDIAN else 'little-endian (default)'}, lib {T.LIB}")
    if not a.skip_compile:
        run("port", [py, "scripts/msg_tokenise.py", "port"])
        if a.src_patch:
            apply_src_patch(Path(a.src_patch))
        run("edid", [py, "scripts/fw_edid_tables.py", "--serial", a.serial])
        # #162: conditionals that pick a branch silently (undefined names, never-defined #ifdef, ...): fw/pp_audit_allow.tsv
        run("pp", [py, "scripts/pp_audit.py", "--check"])     # TIMEOUT pp: 3x the worst run (commit message)
        run("osdfit", [py, "scripts/osd_fit.py", "--check"])   # fixed-width OSD rows fit their boxes (fw/osd/osd_fit.tsv), fail fast
        for f in ASM.glob("*.asm"):                           # only this build's modules get linked: a stale one (a file no
            f.unlink()                                        # longer compiled) rode along until the new linker caught it
        run("asm",[py, "scripts/fw_compile.py", "compile", "STD_FW_1P.Uv2", "--target", "RL6449_Project", "--asm"])
        run("asm", [py, "scripts/fw_compile.py", "compile", LIB_UV2, "--asm"])
        # #66: every policy row must still match a warning of this build (stale rows fail), every warning a row
        run("edid", [py, "scripts/warn_policy_check.py", WORK_DIR / "warnings-STD_FW_1P.txt",
                     WORK_DIR / f"warnings-{Path(LIB_UV2).stem}.txt"])
    run("asm", [py, "scripts/fw_compile.py", "awto"])         # clean tree + shim (#68); no-op without clean sources
    select_lib()
    run("overlay", [py, "scripts/sdcc_overlay.py", "--asm", SEL])
    run("isr", [py, "scripts/sdcc_isr_libs.py"])              # ISR-private non-reentrant lib helpers (#19)
    new_layout = ROOT / "tmp/sdcc-port/bank_layout.new.tsv"
    new_layout.unlink(missing_ok=True)                        # only this run's output may be promoted
    if a.layout_mode == "release":
        release_bank_step(a, py, new_layout)
    else:
        run("bank", [py, *bank_args(a, new_layout)])
    bank_dir = ROOT / "tmp/sdcc-port/asm_bank"
    # / % * memcpy: library only (#204); % by 0 = Keil's result via the _keil entries (--keil-div)
    for extra in (ROOT / "fw/sdcc/bank.asm", ROOT / "fw/sdcc/crt_xinit.asm", ROOT / "fw/sdcc/crt_rtd_startup.asm",
                  *([ROOT / "fw/sdcc/a5_probe.asm"] if "_AWTO_PROBES" in os.environ.get("K2S_SDCC_EXTRA", "") else []),   # needs the C buffer: -D _AWTO_PROBES (#233)
                  ROOT / "tmp/sdcc-port/asm_ovl/__ovl.asm",
                  *sorted(Path(a.extra_fw).rglob("*.asm") if a.extra_fw else []),      # extra root assembler (docs/extra-apps.md)
                  *sorted((ROOT / "tmp/sdcc-port/isr_libs").glob("*_isr*.asm"))):
        (bank_dir / extra.name).write_text(extra.read_text().replace(";@XCLEAR@", xclear_asm()))
        run("bank", [T.tool("sdas8051"), "-plosgffw", bank_dir / extra.with_suffix(".rel").name, bank_dir / extra.name])
    write_vectors(bank_dir)
    hs, xrows, xnew = split_xseg(bank_dir, a.xdata_compact)
    out = ROOT / "tmp/fw" / a.serial
    out.mkdir(parents=True, exist_ok=True)
    rels = sorted(bank_dir.glob("*.rel"))
    used = sorted({int(m) for r in rels for m in re.findall(r"^A BANK(\d+) ", r.read_text(errors="replace"), re.MULTILINE)})
    pins = {}
    if a.layout:                                             # one area per chunk/stub, each pinned to its slot
        ab = json.loads((ROOT / "tmp/sdcc-port/area_bases.json").read_text())
        used, pins = ab["banks"], ab["areas"]
    # trunk sdld: area base = -a (asxxxx 5.50; -b gone); a base for an undefined area is an error
    wl = [] if pins else [f"-Wl-aBANK{n}=0x{n * BANK + a.common:x}" for n in used]
    wl += [f"-Wl-a{n}=0x{v:x}" for n, v in sorted(pins.items())]
    wl += [f"-Wl-a{XL.PREFIX}{m}=0x{XL.addr(v):x}" for m, v in sorted(xrows.items())]
    xis = sum(area_sizes(r).get("XISEG", 0) for r in rels)   # XISEG at the tail of hole 0: s_XISEG (in common) moves only with its own size
    wl += [f"-Wl-aXISEG=0x{hs[0][1] - xis:x}"] if xis else []
    wl += [f"-Wl-aHOME=0x{VEC_END:x}"]
    if pins and a.resid_end:    # XINIT floats to the first module that declares it, which can be after the stubs: pin it
        xi = sum(int(m, 16) for r in rels for m in re.findall(r"^A XINIT size (\w+)", r.read_text(errors="replace"), re.MULTILINE))
        wl += [f"-Wl-aXINIT=0x{(int(a.resid_end, 0) - xi) & ~3:x}"]       # last bytes of the residual area (#209)
    cmd = [T.tool("sdcc"), "-mmcs51", "--model-large", *T.CFLAGS_EXTRA, "--code-loc", "0", "--code-size", "0x100000",
           # --xram-size = all holes: sdld's -M summary sums every XDATA area (check_xdata checks each hole); libs: sdcc_link
           "--xram-loc", hex(hs[0][0]), "--xram-size", hex(sum(b - a for a, b in hs)), "--iram-size", "256",
           *wl, "-o", out / "fw.ihx", *rels]
    log(f"[link] {' '.join(map(str, cmd[:20]))} ... ({len(rels)} rels)")
    r, iram = sdcc_link.link(cmd, out / "fw.ihx", rels)
    LOG.write(r.stdout + r.stderr)
    undef = sorted(set(re.findall(r"Undefined Global '?(\w+)'?", r.stdout + r.stderr)))
    if r.returncode or undef:                                # undefined = resolves to 0 (#17 ar7, #18 lcall 0)
        print((r.stdout + r.stderr)[-3000:])
        sys.exit(f"[link] failed{' (undefined: ' + ', '.join(undef) + ')' if undef else ''}")
    log(f"IRAM: {iram}")
    check_xdata((out / "fw.map").read_text(errors="replace"), hs)
    if bad := XL.check(xnew, (out / "fw.map").read_text(errors="replace")):
        sys.exit(f"xdata layout: areas not at their slot in the map: {bad[:5]}")
    variant = IV.parse_defines(os.environ.get("K2S_SDCC_EXTRA", "").split())["variant"]   # test / other-clock image: never rewrites the tracked layouts (#268)
    if not variant and (not (ROOT / XLAYOUT).exists() or xnew.read_text() != (ROOT / XLAYOUT).read_text()):
        (ROOT / XLAYOUT).write_text(xnew.read_text())      # promoted only after link + checks passed
        log(f"xdata layout promoted: {XLAYOUT}")
    if pins:
        check_layout((out / "fw.map").read_text(errors="replace"), pins, new_layout)
        if a.layout_mode == "dev" and not variant and not re.search(r"-D_AWTO_SAVER_\w+=_OFF", os.environ.get("K2S_SDCC_EXTRA", "")):   # release / a build without a saver must not rewrite the tracked layout
            promote_layout(new_layout, ROOT / a.layout)   # absolute a.layout wins in the join
    mem = parse_ihx(out / "fw.ihx")
    common_end = max((x for x in mem if x < a.common), default=0) + 1
    nb = max(max(used) + 1, MT.MSG_BANK + 1)                 # image must reach the message block (#56)
    clash = sorted(x for x in mem if MT.MSG_ADDR <= x < MT.MSG_ADDR + MT.MSG_SIZE)
    if clash:
        sys.exit(f"message table region 0x{MT.MSG_ADDR:x}+0x{MT.MSG_SIZE:x} holds code/data: first byte at 0x{clash[0]:x}")
    img = bytearray(b"\xff" * (nb * BANK))
    for k in range(nb):
        for x in range(common_end):
            if x in mem:
                img[k * BANK + x] = mem[x]
    for x, v in mem.items():                                 # banked bytes (bank 0's sit at [common, 64K))
        if x >= a.common:
            img[x] = v
    blk = MT.build(MT.rows_from_tsv((ROOT / "fw/msgids.tsv").read_text()))   # enabled ids of this build's port step
    if len(blk) > MT.MSG_SIZE:
        sys.exit(f"message table is {len(blk)} B for {MT.parse(blk)['count']} enabled ids, the reserved block is {MT.MSG_SIZE} B "
                 f"(fw/rl6449_memory.toml msg size; every id enabled would need about 19.5 KB): enable fewer ids or raise the block")
    img[MT.MSG_ADDR:MT.MSG_ADDR + len(blk)] = blk
    minfo = MT.parse(blk)
    (out / "msgtable.bin").write_bytes(blk)
    log(f"msgtable: {minfo['count']} ids, {len(blk)} B of {MT.MSG_SIZE} at 0x{MT.MSG_ADDR:x}, hash {minfo['hash']}")
    import vf_writer  # #403 dual writer: descriptors + main's expected copy CRCs (after every other byte)
    vfw = vf_writer.patch(img, (out / "fw.map").read_text(errors="replace"), bank_dir)
    log(f"writer copies: A {vfw['a']['len']} B (free {vfw['a']['free']}), B {vfw['b']['len']} B (free {vfw['b']['free']}) of 0x{vf_writer.ZONE:x}")
    (out / "fw.bin").write_bytes(img)
    rep = {"vf_writer": vfw, "serial": a.serial, "layout_mode": a.layout_mode, "common_end": common_end, "common_max": a.common, "banks": used,
           "bin_bytes": len(img),
           "msgtable": {"addr": MT.MSG_ADDR, "bytes": len(blk), "ids": minfo["count"], "hash": minfo["hash"]}, "xdata_free": XDATA_STAT.get("free"), "xdata_pool": XDATA_STAT.get("pool"), "xdata_holes": [(hex(x), hex(y)) for x, y in hs], "iram": iram,
           "sdcccall": int(T.SDCCCALL), "compiler": T.stamp()}
    (out / "build.json").write_text(json.dumps(rep, indent=1))
    log(f"image {out / 'fw.bin'}: {nb} banks, common 0x{common_end:x}/0x{a.common:x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
