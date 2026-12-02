#!/usr/bin/env python3
"""Mixed-image check before `flash --banks 14` + `video-flash image` (#403): until the video write ends the unit runs the NEW bank 14
(incl. its common copy) with the RUNNING image's other banks. Lists every link between the two that does not mean the same.

usage: vf_mixed_check.py NEW.map RUNNING.map        (NEW.bin / RUNNING.bin next to the maps)
- entry: a bank-14 fn other banks call (their stub targets) must keep its address.
- call: a fn outside common / bank 14 that bank-14 code calls (bank-14 stubs) must keep its address and bytes.
- data: an XDATA / DATA symbol must keep its address (old banks and new bank 14 share RAM).
Exit 1 when anything differs. Log: ./tmp/logs/vf_mixed_check.log
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/vf_mixed_check.log"
COMMON_END = 0x2800                     # bank_layout '#common'
BANK14 = (0xE0000, 0xF0000)
SYM = re.compile(r"^([CD]):\s+([0-9A-F]{8})\s+(_\w+)\s")
AREA = re.compile(r"^(CH_\w+)\s+([0-9A-F]{8})\s+([0-9A-F]{8}) =")
STUB = re.compile(r"^ST(\d+)__(\w+)\s+[0-9A-F]{8}")


def say(s: str) -> None:
    _log_line(s, LOG)


def load(mp: Path) -> tuple[dict, dict, set]:
    syms, sizes, stubs = {}, {}, set()
    for ln in mp.read_text(errors="replace").splitlines():
        if m := SYM.match(ln):
            syms.setdefault(m.group(3), (m.group(1), int(m.group(2), 16)))
        elif m := AREA.match(ln):
            sizes["_" + m.group(1)[3:]] = int(m.group(3), 16)
        elif m := STUB.match(ln):
            stubs.add((int(m.group(1)), "_" + m.group(2)))
    return syms, sizes, stubs


def in14(a: int) -> bool:
    return BANK14[0] <= a < BANK14[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("new", type=Path)
    ap.add_argument("old", type=Path)
    a = ap.parse_args()
    (sn, zn, tn), (so, zo, to) = load(a.new), load(a.old)
    bn, bo = a.new.with_suffix(".bin").read_bytes(), a.old.with_suffix(".bin").read_bytes()
    bad = []
    entries = {f for b, f in to if b != 14 and f in so and in14(so[f][1])}
    for f in sorted(entries):
        if sn.get(f, (None, -1))[1] != so[f][1]:
            bad.append(f"entry {f}: {so[f][1]:#x} -> {sn.get(f, (None, -1))[1]:#x}")
    calls = {f for b, f in tn if b == 14 and f in sn and not in14(sn[f][1]) and sn[f][1] >= COMMON_END}
    for f in sorted(calls):
        an, ao, n = sn[f][1], so.get(f, (None, -1))[1], zn.get(f, 0)
        if an != ao:
            bad.append(f"call {f}: {ao:#x} -> {an:#x}")
        elif n != zo.get(f, -1) or bn[an:an + n] != bo[ao:ao + n]:
            bad.append(f"call {f}: code at {an:#x} differs ({zo.get(f)} -> {n} B)")
    data = [f for f, (k, _) in sn.items() if k == "D" and f in so and so[f][1] != sn[f][1]]
    bad += [f"data {f}: {so[f][1]:#x} -> {sn[f][1]:#x}" for f in sorted(data)]
    say(f"vf_mixed_check {a.new.name} vs running {a.old.name}: {len(entries)} entries, {len(calls)} calls out of bank 14, "
        f"{sum(1 for k, _ in sn.values() if k == 'D')} data symbols; {len(bad)} differ")
    for b in bad:
        say(f"  DIFFERS {b}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
