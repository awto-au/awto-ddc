#!/usr/bin/env python3
"""Code size of a stand-alone video-recovery firmware (awto-ddc#403, docs/video-flash-design.md section 14). Report only.

usage: vf_recovery_size.py [--tree DIR] [--layout TSV] [--top N]
  Call graph: the build's per-module asm (DIR/tmp/sdcc-port/asm, sdcc_bank.Module call sites); sizes: the linked
  bank_layout.tsv of the same build (fn + const rows). Function pointers are not followed (direct lcall / ljmp only).
  Per group: roots -> transitive callees, minus CUT (code a recovery image does not carry: logs, other inputs, panel /
  display side, settings). Bytes count once, in the first group that reaches them (GROUPS order). Cut edges are listed.
Log: ./tmp/logs/vf_recovery_size.log
"""
import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _log import log_line as _log_line
from _repo import repo_root

ROOT = repo_root()
LOG = ROOT / "tmp/logs/vf_recovery_size.log"

# (group, roots): one fixed input mode on DP D1 (the only DP RX in our build)
GROUPS = [
    ("services: timer / delay / WDT / LED", ["_ScalerTimerDelayXms", "_ScalerTimerPollingFlagProc", "_AwtoWdtInit",
                                             "_AwtoWdtPoke", "_AwtoDelayXus", "_AwtoMs", "_AwtoLedSet", "_AwtoLedFlash"]),
    ("chip init: MCU, clock, pinshare, DDC + EDID RAM", ["_ScalerMcuInitial", "_SysPowerMcuClock", "_ScalerPinshareInitial",
                                                         "_ScalerMcuDdcRamEnable", "_UserCommonInterfaceLoadEmbeddedEdidDataByPort"]),
    ("DDR: DDR PLL + DDR2 PHY / DC init", ["_ScalerMemoryPowerControl"]),
    ("DP RX bring-up: AUX, DPCD, PHY, MAC, HPD", ["_ScalerDpInitial", "_ScalerDpScanInitial", "_ScalerDpRx1BeforeHpdToggleProc",
                                                  "_ScalerDpRx1AfterHpdToggleProc", "_ScalerDpHotPlugHandler"]),
    ("DP RX link training (EXINT0)", ["_SysEXINT0"]),
    ("DP RX stream: pre-detect, stable detect, MSA, stream clock", ["_ScalerDpRx1NormalPreDetect", "_ScalerDpRx1ValidSignalDetection",
                                                                    "_ScalerDpRx1StableDetect", "_ScalerDpScanInputPort",
                                                                    "_ScalerDpRx1LinkStatusIRQ"]),
    ("capture: VGIP, FmtCnv, M-domain capture, FRC input", ["_ScalerVgipInputInitial", "_ScalerIDomainVgipSetInputCapture",
                                                            "_ScalerFmtCnvInitialSetting", "_ScalerFmtCnvFtoPControl",
                                                            "_ScalerFmtCnvFinalSetting", "_ScalerMemoryInitial",
                                                            "_ScalerMemorySetFifoCapture", "_ScalerMDomainMemorySettings",
                                                            "_ScalerFRCInputCtrl", "_ScalerMeasureInputInfo"]),
    ("updater: MCU_DC read, decode, CRC, stage 3/4", ["_AwtoVfStart", "_AwtoVfPoll", "_AwtoVfWriteStart"]),
    ("flash write: SDK erase / program / WREN / WRSR", ["_UserCommonFlashErasePage", "_UserCommonFlashWrite",
                                                         "_ScalerFlashReadSR", "_AwtoFlashWrBegin", "_AwtoFlashWrEnd"]),
]

# not carried by a recovery image (reason per pattern); a cut function's callees are not followed either
CUT = [
    (r"^_Awto(Sync|WaitLog|WaitPump|Msg|Diag|Dlog|Bprof|Freq|Mstep|Meas|Stack|Ddc|Rb|Pct|Ps|Osd|Wdt(Show|Bite|Probe|Irq))", "log / diag / DDC-CI / power-save"),
    (r"^_(set|vcp|st|vo)_", "settings"),
    (r"TMDS|Cec|Hdcp|Audio|MHL|Vga|Adc", "other inputs / HDCP / audio"),
    (r"PhyCts|PhyCTS", "DP PHY compliance-test mode (test equipment only)"),
    ((r"DisplayDPTx|DPLL|DDomain|Panel|Backlight|Osd|Rotation|_ScalerFRCDisplayCtrl|IVS2DVS|FrameTracking|FrameSync|Dclk|"
     r"DVtotal|DHtotal|_ScalerMDomainSetDisplayFormat|_ScalerMDomainCheckDisplayFormat|DisplayTiming|Dither|Color(?!imetry)"), "panel / display side"),
    ((r"^_UserCommon(?!Flash(ErasePage|Write)$|InterfaceLoadEmbeddedEdidDataByPort$)|^_User[A-Z]|^_RTD|NVRam|Ddcci|"
     r"^_SysMachine|^_SysSource|^_SysPower(?!McuClock$)"), "user / system layers"),
]
CUT_RE = [(re.compile(p), why) for p, why in CUT]


# register-replay bound for a fixed mode: RW bytes != regdb reset in a live dump (page, address regex or None)
REPLAY = [
    ("DDR controller + PHY (2 chips)", ["88", "8A", "8B", "8C", "8D", "8E", "8F", "90", "A0", "A3", "A4", "A5", "A6",
                                        "A7", "A8", "AB", "AC", "AD", "AE", "AF", "C8", "CA", "CB", "CC", "CD", "CE", "CF", "D0"], None),
    ("DP RX D1 MAC / stream / AUX + DPCD", ["B8", "B9", "BA", "BF"], None),
    ("DP RX PHY (pages 1D + 7A; one of them is D1)", ["1D", "7A"], None),
    ("capture: I-domain / VGIP / sync (page 00 0x00-0x5F)", ["00"], r"^0x00[0-5]"),
    ("capture: M1 / M2 CAP_* (pages 05, 45)", ["05", "45"], "CAP_"),
    ("capture: format conversion (page 31)", ["31"], None),
    ("capture: M-domain misc (page 37, not MCU_DC)", ["37"], r"^M_"),
]


def replay_bound(dump: Path) -> None:
    import gzip
    d = json.loads(dump.read_text())
    reset, name, rw = {}, {}, set()
    with gzip.open(ROOT / "re/regdb/RTD2795T-CG.tsv.gz", "rt") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["port_idx"]:
                continue                                  # behind an index/data port: not in the page dump
            a = int(r["address"], 16)
            if r["kind"] == "REG" and r["reset"].startswith("0x"):
                reset[a], name[a] = int(r["reset"], 16), r["register"]
            elif r["kind"] == "FIELD" and "W" in r["access"]:
                rw.add(a)
    log(f"replay bound from {dump.name} (input: {(d.get('state_before') or {}).get('input', '?')})")
    tot = 0
    for label, pages, sel in REPLAY:
        n = 0
        for p in pages:
            vals = d["pages"].get(p) or []
            for lo, v in enumerate(vals):
                a = (int(p, 16) << 8) | lo
                if v is None or a not in rw or a not in reset or v == reset[a]:
                    continue
                if sel and not (re.search(sel, f"0x{a:04X}") or re.search(sel, name[a])):
                    continue
                n += 1
        tot += n
        log(f"   {n:5} bytes != reset  {label}")
    log(f"   {tot:5} total (x3 B per (address, value) = {3 * tot} B table, upper bound: counters / status included)")


def log(s: str) -> None:
    _log_line(s, LOG)


def cut_why(f: str):
    for r, why in CUT_RE:
        if r.search(f):
            return why
    return None


def load(tree: Path, layout: Path):
    import sdcc_bank as SB
    size, bank = {}, {}
    for r in csv.reader(layout.open(), delimiter="\t"):
        if r and r[0] in ("fn", "const") and len(r) >= 5:
            size[r[1]], bank[r[1]] = int(r[4]), r[2]
    calls, refs = defaultdict(set), defaultdict(set)
    for p in sorted((tree / "tmp/sdcc-port/asm").glob("*.asm")):
        for c in SB.Module(p).chunks:
            if c.area == "CSEG":
                calls[c.name] |= c.calls
                refs[c.name] |= c.refs
    return size, bank, calls, refs


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tree", type=Path, default=ROOT)
    ap.add_argument("--layout", type=Path, help="linked bank_layout.tsv of that build (default: newest in TREE/tmp/fw)")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--dump", type=Path, help="live page dump (tmp/regs/live/*.json): register-replay bound per block")
    a = ap.parse_args()
    if a.dump:
        replay_bound(a.dump)
    tree = a.tree.resolve()
    layout = a.layout or max((tree / "tmp/fw").glob("*-be.bank_layout.tsv"), key=lambda p: p.stat().st_mtime)
    size, bank, calls, refs = load(tree, layout)
    log(f"tree {tree} layout {layout.name}")
    claimed, total_fn, total_tab = set(), 0, 0
    rows = []
    for name, roots in GROUPS:
        missing = [r for r in roots if r not in size]
        seen, cut, st = set(), defaultdict(int), [r for r in roots if r in size]
        while st:
            f = st.pop()
            if f in seen:
                continue
            seen.add(f)
            for t in calls.get(f, ()):
                w = cut_why(t)
                if w:
                    cut[(t, w)] = size.get(t, 0)
                elif t not in seen:
                    st.append(t)
        own = seen - claimed
        claimed |= seen
        fn_b = sum(size.get(f, 0) for f in own)
        tabs = {r for f in own for r in refs.get(f, ()) if r in size and r not in calls and not r.startswith("___str")}
        tabs -= claimed
        claimed |= tabs
        tab_b = sum(size[t] for t in tabs)
        total_fn, total_tab = total_fn + fn_b, total_tab + tab_b
        rows.append((name, fn_b, tab_b, len(own)))
        log(f"== {name}: code {fn_b} B in {len(own)} fn (closure {sum(size.get(f, 0) for f in seen)} B), tables {tab_b} B"
            + (f"; roots not in this build: {missing}" if missing else ""))
        for f in sorted(own, key=lambda f: -size.get(f, 0))[:a.top]:
            log(f"   {size.get(f, 0):6} bank {bank.get(f, '-'):>2}  {f}")
        for t in sorted(tabs, key=lambda t: -size[t])[:4]:
            log(f"   {size[t]:6} const    {t}")
        big = sorted(cut.items(), key=lambda kv: -kv[1])[:5]
        if big:
            log("   cut edges: " + ", ".join(f"{t} {s} ({w})" for (t, w), s in big))
    log("| group | code B | tables B | fn |")
    for name, fn_b, tab_b, n in rows:
        log(f"| {name} | {fn_b} | {tab_b} | {n} |")
    log(f"| total (runtime library / startup / vectors not included) | {total_fn} | {total_tab} | |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
