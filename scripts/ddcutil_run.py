#!/usr/bin/env python3
"""ddcutil with a bounded retry: one place for what alert.py, flash_screen.py and dev.py need (#232 review: the wrapper was copy-pasted).

Library: ddc(bus, *args, tries=DDC_TRIES) -> CompletedProcess | None (None = every try failed or ddcutil missing).
  DDC/CI is back ~0.1 s after the debug link goes off or a unit resets (dev.py log "DDC/CI 0x37 back after 52..102 ms"): 4 tries x 0.5 s = 2 s at most.
  One call is limited to DDC_LIMIT_S (ddcutil's own retry budget on a busy unit is ~10 s); expiry = None, the caller goes on.
Also: paged settings write for any registry row, set_row(bus, name, value) -> bool (VCP 0xE0 = row id, 0xE1 = option index; settings_table.py).
"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DDC_TRIES = 4
DDC_RETRY_S = 0.5
DDC_LIMIT_S = 20
VCP_PAGED_ID, VCP_PAGED_VAL = 0xE0, 0xE1


def ddc(bus: int, *args: str, tries: int = DDC_TRIES):
    for k in range(tries):
        try:
            r = subprocess.run(["ddcutil", "--bus", str(bus), *args], capture_output=True, text=True, timeout=DDC_LIMIT_S, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode == 0:
            return r
        if k + 1 < tries:
            time.sleep(DDC_RETRY_S)
    return None


def _row_raw(name: str, value: str) -> tuple[int, int]:
    """(row id, raw paged value) for an option label (enum) or a number"""
    import settings_table as T
    row = T.BY_NAME[name]
    opts = row.get("options") or []
    idx = opts.index(value) if value in opts else int(value)
    ids = row.get("option_vcp") or list(range(len(opts)))
    return row["id"], (ids[idx] if opts else idx)


def _get_val(bus: int) -> int | None:
    """current paged value (VCP 0xE1) via `getvcp --brief`: 'VCP E1 CNC x<mh> x<ml> x<sh> x<sl>' (max, current bytes) on our units"""
    r = ddc(bus, "getvcp", f"{VCP_PAGED_VAL:02X}", "--brief")
    t = r.stdout.split() if r is not None else []
    if len(t) >= 7 and t[2] == "CNC":
        return int(t[5].lstrip("x"), 16) << 8 | int(t[6].lstrip("x"), 16)
    if len(t) >= 5 and t[2] == "C":
        return int(t[3])
    return None


def set_row(bus: int, name: str, value: str) -> bool:
    """Set a registry row through the paged pair; value = option label (enum) or number."""
    rid, raw = _row_raw(name, value)
    return (ddc(bus, "setvcp", f"{VCP_PAGED_ID:02X}", str(rid)) is not None
            and ddc(bus, "setvcp", f"{VCP_PAGED_VAL:02X}", str(raw)) is not None)


def ensure_row(bus: int, name: str, value: str) -> str | None:
    """Set a row only when it differs: 'same' (nothing sent), 'set', or None (DDC/CI failed).
    An unchanged write is not free: disp_rotate re-runs the display setting (picture blanks ~190 ms)."""
    rid, raw = _row_raw(name, value)
    if ddc(bus, "setvcp", f"{VCP_PAGED_ID:02X}", str(rid)) is None:
        return None
    if _get_val(bus) == raw:
        return "same"
    return "set" if ddc(bus, "setvcp", f"{VCP_PAGED_VAL:02X}", str(raw)) is not None else None
