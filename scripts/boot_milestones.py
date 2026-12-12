#!/usr/bin/env python3
"""Boot-to-picture milestones of one power-on episode from `./dev.py synclog --json` output (#464 / #465).

usage: boot_milestones.py SYNCJSON_FILE [SYNCJSON_FILE ...]
  Per file: power on (C0 01), sync DONE (EF), stream on (11 34), backlight on (11 E1 / the panel backlight rows),
  boot passes (D7) and slow pass rows, console open / close rows; the ring text carries ms since the reset.
Log: ./tmp/logs/boot_milestones.log
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from _log import log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/boot_milestones.log"
KEEP = ("power on", "sync DONE", "stream on", "backlight on", "boot passes", "slow pass", "console", "ACTIVE wait")


def entries(path: Path) -> list[dict]:
    for ln in path.read_text().splitlines():
        if "SYNCJSON " in ln:
            return json.loads(ln.split("SYNCJSON ", 1)[1])["entries"]
    raise SystemExit(f"{path}: no SYNCJSON line")


def main() -> int:
    for f in map(Path, sys.argv[1:]):
        log_line(f"== {f.name}", LOG)
        for e in entries(f):
            if any(k in e["text"] for k in KEEP):
                log_line(f"  {e['raw'][:4].upper()} {e['text'].strip()}", LOG)
    return 0


if __name__ == "__main__":
    sys.exit(main())
