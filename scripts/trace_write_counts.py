#!/usr/bin/env python3
"""Register write counts reset -> first ACTIVE, two fw_sim_trace.py traces side by side (#479 / #480: what a change removed).

usage: trace_write_counts.py A.tsv.gz B.tsv.gz [--match REGEX] [--top N]
- Counts W rows per (addr, reg name) up to the first STATE row ACTIVE; prints the registers whose count differs (A, B, B - A),
  largest change first; --match keeps reg names matching REGEX (e.g. 'GAMMA|CTS|PWM').
- Final values at ACTIVE: trace_full_diff.py (this tool counts writes only).
Log: ./tmp/logs/trace_write_counts.log
"""
import argparse
import csv
import gzip
import re
import sys
from collections import Counter
from pathlib import Path

from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/trace_write_counts.log"


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def counts(path: Path) -> tuple[Counter, Counter]:
    """(writes per (addr, reg), writes per writing function) up to the first ACTIVE"""
    regs, funcs = Counter(), Counter()
    with gzip.open(path, "rt", newline="") as f:
        for row in csv.reader(f, delimiter="\t"):
            if len(row) < 12:
                continue
            if row[6] == "STATE" and row[8] == "ACTIVE":
                break
            if row[6] == "W":
                regs[(row[7], row[8])] += 1
                funcs[row[5].split("+")[0]] += 1
    return regs, funcs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    ap.add_argument("--match", default="")
    ap.add_argument("--top", type=int, default=40)
    a = ap.parse_args()
    ra, fa = counts(a.a)
    rb, fb = counts(b := a.b)
    pat = re.compile(a.match, re.IGNORECASE) if a.match else None
    say(f"reset -> ACTIVE writes: {a.a.name} {sum(ra.values())}, {b.name} {sum(rb.values())}")
    diff = [(k, ra[k], rb[k]) for k in set(ra) | set(rb) if ra[k] != rb[k] and (pat is None or pat.search(k[1] or k[0]))]
    diff.sort(key=lambda t: -abs(t[2] - t[1]))
    say(f"registers with a different count: {len(diff)}")
    for (addr, reg), x, y in diff[: a.top]:
        say(f"  {addr} {reg:32s} {x:7d} {y:7d} {y - x:+7d}")
    fd = [(k, fa[k], fb[k]) for k in set(fa) | set(fb) if fa[k] != fb[k]]
    fd.sort(key=lambda t: -abs(t[2] - t[1]))
    say("writing functions with a different count:")
    for fn, x, y in fd[: a.top]:
        say(f"  {fn:40s} {x:7d} {y:7d} {y - x:+7d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
