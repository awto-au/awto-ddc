"""Flash progress from the flash's own log lines (rtd_flash_image / dev.py): what the GUI window's flash panel shows.
The GUI follows a flash (any tree, `dev.py flash` from the CLI) through the unit flock's event file (#376): its "out" lines are
fed here line by line. Details: docs/monitor-gui.md "Flash"."""
from __future__ import annotations

import re
import time

LAST_LINES = 20                                      # log lines kept for the panel
ERR_RE = re.compile(r"\bERROR\b|refuse|REFUSED|FAILED|Traceback")
RECOVER_RE = re.compile(r"\brecover \(|ISP recoveries (\d+)")
REDO_RE = re.compile(r"redo sector|burst failures redone in byte mode: (\d+)")
SECTORS_RE = re.compile(r"(erased|written\+verified) (\d+)/(\d+) sectors")
PER_SECTOR_RE = re.compile(r"per-sector mode: (\d+) sectors")
ERASED_ALL_RE = re.compile(r"erased (\d+) sectors \(")
SUMMARY_RE = re.compile(r"burst failures redone in byte mode: (\d+); ISP recoveries (\d+)")


class Progress:
    """incremental parse of the flash log (rtd_flash_image / dev.py lines) into what the GUI shows"""

    def __init__(self, started_wall: float):
        self.t0 = started_wall
        self.phase, self.total, self.erased, self.written = "starting", 0, 0, 0
        self.per_sector, self.errors, self.recoveries, self.redo = False, 0, 0, 0
        self.last: list[str] = []
        self.rc: int | None = None

    def feed(self, line: str) -> None:
        line = line.rstrip()
        if not line:
            return
        self.last = (self.last + [line])[-LAST_LINES:]
        if m := PER_SECTOR_RE.search(line):
            self.per_sector, self.total = True, int(m.group(1))
        if m := SECTORS_RE.search(line):
            k, n = int(m.group(2)), int(m.group(3))
            self.total = n
            if m.group(1) == "erased":
                self.erased, self.phase = k, "erase"
            else:
                self.written, self.phase = k, "write"
        elif m := ERASED_ALL_RE.search(line):
            self.erased = self.total = int(m.group(1))
        if "ISP enter" in line or "status reg" in line:
            self.phase = self.phase if self.phase in ("erase", "write") else "isp"
        if "final CRC OK" in line or "VERIFY OK" in line:
            self.phase = "verify"
        if m := SUMMARY_RE.search(line):
            self.redo, self.recoveries = int(m.group(1)), int(m.group(2))
        else:
            if RECOVER_RE.search(line):
                self.recoveries += 1
            if "redo sector" in line:
                self.redo += 1
        if ERR_RE.search(line):
            self.errors += 1

    def percent(self) -> float:
        if not self.total:
            return 0.0
        done = self.written if self.per_sector else (self.erased + self.written) / 2
        return round(min(100.0, 100.0 * done / self.total), 1)

    def snapshot(self, now: float | None = None) -> dict:
        el = (now or time.time()) - self.t0
        pct = self.percent()
        return {"phase": "done" if self.rc == 0 else "failed" if self.rc else self.phase, "percent": pct, "erased": self.erased,
                "written": self.written, "total": self.total, "elapsed_s": round(el, 1),
                "eta_s": round(el * (100 - pct) / pct, 1) if 0 < pct < 100 and self.rc is None else None,
                "errors": self.errors, "recoveries": self.recoveries, "redo": self.redo, "rc": self.rc, "last": list(self.last)}
