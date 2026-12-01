#!/usr/bin/env python3
"""Code / XDATA / cycle cost of the firmware-shaped decode loop (fw/test/video_flash.c) on the DW8051 core (awto-ddc#403 stage 1, offline).

usage: video_flash_fw_cost.py [--mhz 87.7]
- Compiles tests/video_flash_cyc.c with the firmware flags (fw_compile.sdcc_cmd: large model, code-size, keil-compat, big-endian, sdcccall 3), links standalone at 0x0000,
  runs it on the fw_sim fast core (DW8051 cycle model, no flash fetch stall) and prints per-piece cycles.
- Pieces: ladder, 34 x vf_burst (a 16 MOVX copy, NOT the MCU_DC read), record = whole run minus ladder minus the burst stand-in.
- Size = the module's own areas from the .rel (CSEG / XSEG / DSEG), constants included.
Log: ./tmp/logs/video_flash_fw_cost.log
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/video_flash_fw_cost.log"
OUT = ROOT / "tmp/video_flash_cost"
SDCC = "/usr/local/bin/sdcc"
FLAGS = ["-mmcs51", "--model-large", "--std-sdcc23", "--opt-code-size", "--fsigned-char", "--norestartseqatomics", "--nooverlay", "--noinvariant",
         "--nogenconstprop", "--keil-compat", "--big-endian", "--sdcccall", "3"]
COMPILE_TIMEOUT_S = 60       # 3 small units, ~1 s each
RUN_BUDGET = 400_000         # instructions: record decode ~ 100 k expected; expiry = FAIL


def say(s: str) -> None:
    _log_line(s, LOG)


def build(v: int) -> tuple[bytes, dict[str, int], Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    src = ROOT / "tests/video_flash_cyc.c"
    (OUT / "ddr_data.h").write_text("__xdata u8 ddr[] = {" + ",".join(str(x) for x in ddr_image()) + "};\n")
    ihx = OUT / f"cyc{v}.ihx"
    r = subprocess.run([SDCC, *FLAGS, *os.environ.get("VF_COST_EXTRA", "").split(), f"-DVF_V={v}", "-DVF_HOST", f"-I{ROOT / 'fw/test'}", f"-I{ROOT / 'tests'}", f"-I{OUT}", str(src), "-o", str(ihx)], capture_output=True, text=True, timeout=COMPILE_TIMEOUT_S, check=False)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    b = subprocess.run(["makebin", "-p"], input=ihx.read_bytes(), capture_output=True, timeout=COMPILE_TIMEOUT_S, check=True).stdout
    mp = ihx.with_suffix(".map").read_text()
    sym = {m.group(2): int(m.group(1), 16) for m in re.finditer(r"^\w:\s+([0-9A-F]{8})\s+_(\w+)\s", mp, re.MULTILINE)}
    return b, sym, ihx.with_suffix(".rel")


def module_rel() -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([SDCC, *FLAGS, f"-I{ROOT / 'tests'}", "-c", "-DVF_HOST", f"-I{ROOT / 'fw/test'}", str(ROOT / "fw/test/video_flash.c"), "-o", str(OUT / "dec.rel")], capture_output=True, text=True, timeout=COMPILE_TIMEOUT_S, check=False)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    return OUT / "dec.rel"


def areas(rel: Path) -> dict[str, int]:
    """Bytes per area of the module (sum over the .rel's A lines)."""
    out: dict[str, int] = {}
    for m in re.finditer(r"^A (\S+) size ([0-9A-F]+)", rel.read_text(), re.MULTILINE):
        out[m.group(1)] = out.get(m.group(1), 0) + int(m.group(2), 16)
    return out


def ddr_image() -> bytes:
    """Ladder + one page record, stored bytes = level centres (as the capture sees a clean frame)."""
    cen = F.level_centres()
    lv = [*F.ladder_symbols().tolist(), *F.to_symbols(F.pack_record(F.SYNC_PAGE, 0x0123, bytes(range(256)))).tolist()]
    return bytes(int(cen[x]) for x in lv)


def run(v: int) -> tuple[int, int, bytes]:
    import fastmachine as FMa
    b, sym, _ = build(v)
    core = FMa.Core(b)
    mdl = json.loads((Path(__file__).resolve().parent / "dw8051_model.json").read_text())
    core.set_dw(mdl)
    core.set_fetch(None)
    core.reset()
    dn = sym["done"]
    n = 0
    while not core.xram[dn] and n < RUN_BUDGET:
        core.run(1)
        n += 1
    if n >= RUN_BUDGET:
        sys.exit(f"variant {v}: done flag not set in {RUN_BUDGET} instructions")
    return n, core.p.clk, bytes(core.xram[sym["result"]:sym["result"] + 4])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mhz", type=float, default=350.8, help="CPU clk rate = 4 x the 87.7 MHz machine-cycle clock (docs/data-channels.md:49; startup_clear_cost.py)")
    a = ap.parse_args()
    r = {v: run(v) for v in (0, 1, 2, 3)}
    base_clk = r[0][1]
    ladder = r[1][1] - base_clk
    bursts = r[2][1] - base_clk
    rec = r[3][1] - base_clk - ladder - bursts
    res = r[3][2]
    ok = res[:2] == b"\0\0" and res[2:] == bytes([0x01, 0x23])
    say(f"result bytes {res.hex()} (ladder status, record status, tag): {'OK' if ok else 'FAIL'}")
    for nm, c in (("ladder (3 bursts, incl. 3 stand-in bursts)", ladder), ("34 x vf_burst stand-in (16 MOVX byte copy each)", bursts),
                  ("record decode + CRC32 (without the burst read)", rec)):
        say(f"{nm}: {c} CPU clk = {c / a.mhz:.1f} us at {a.mhz} MHz")
    # sdcc_clk: CPU clocks as the core counts them (1 machine cycle = 4 clk, dw8051_model.json clk_per_cycle)
    ar = {k: v for k, v in areas(module_rel()).items() if v}
    say(f"fw/test/video_flash.c alone (bytes): code {ar.get('CSEG', 0)}, const tables in code {ar.get('CONST', 0)}, XDATA {ar.get('XSEG', 0)} "
        f"(+ the caller's 256 B page buffer), DATA overlay {ar.get('DSEG', 0)} (all of vf_record + vf_ladder locals, not shared); all areas {ar}")
    say(f"per page: record decode {rec / a.mhz:.1f} us + MCU_DC read 34 x 38.7 us measured (#267) = {rec / a.mhz + 34 * 38.7:.0f} us; decode share {100 * rec / a.mhz / (rec / a.mhz + 34 * 38.7):.1f} %")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
