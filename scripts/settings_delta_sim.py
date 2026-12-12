#!/usr/bin/env python3
"""Offline check + message counts of the settings change tracking (awto-ddc#412) in fw_sim: settings_cli list / changes on a
#412 image (map symbol _set_chg), the I2C messages each step costs, and that the map follows host, VCP and menu-path writes.

usage: settings_delta_sim.py BIN [--map MAP]
  Steps: attach (changes -1 = every row + ack), idle poll, one host set (brightness), poll -> that row only, idle again,
  VCP set of contrast (the DDC/CI path: vcp_set), poll -> that row only. Counts = one per I2C write or read (settings_cli.Counted).
Exit 1 on a failed check. Log: ./tmp/logs/settings_delta_sim.log
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i2cbus
import settings_cli as C
import settings_table as T
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/settings_delta_sim.log"
SERVICE_S = 0.01                         # fw time for a main-loop pass to run set_service (one pass is ~3 ms)


def say(s: str):
    _log_line(s, LOG, stamp_stdout=False)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bin", type=Path)
    ap.add_argument("--map", type=Path)
    a = ap.parse_args()
    mp = a.map or a.bin.with_suffix(".map")
    import fw_sim
    bus = C.Counted(fw_sim.SimBus(a.bin, mp))
    box = C.Box(bus, mp.read_text(errors="replace"), sim=True)
    if box.chg is None:
        raise SystemExit(f"{a.bin.name}: no _set_chg in the map (image before #412)")
    nv = i2cbus.msg_cost_s(i2cbus.NVIDIA_ADAPTER_PREFIX)
    fails, counts = [], {}
    idx = {r["name"]: i for i, r in enumerate(T.ROWS)}

    def step(name: str, fn):
        n0 = bus.msgs
        out = fn()
        counts[name] = bus.msgs - n0
        say(f"{name}: {counts[name]} I2C messages ({counts[name] * nv:.2f} s at {nv * 1000:.0f} ms NVIDIA msg_cost_s)")
        bus.wait(SERVICE_S)
        return out

    def check(ok: bool, what: str):
        say(f"{'ok  ' if ok else 'FAIL'} {what}")
        if not ok:
            fails.append(what)

    seq, vals = step("attach: changes -1 (every row, ack + host token)", lambda: C.read_changes(box, -1))
    check(len(vals) == len(T.ROWS), f"attach read {len(vals)} of {len(T.ROWS)} rows")
    check(box.changes()[2] == set(), "map clear after the attach ack")
    seq2, vals = step("idle poll", lambda: C.read_changes(box, seq))
    check(seq2 == seq and vals == {}, "idle poll: no row read")
    bl = T.BY_NAME["brightness"]
    v = 37 if box.rows([idx["brightness"]])[idx["brightness"]] != 37 else 38
    step("host set brightness (settings_cli set)", lambda: box.set_row(bl, v))
    seq3, vals = step("poll after one host set", lambda: C.read_changes(box, seq2))
    check(seq3 != seq2 and vals == {idx["brightness"]: v}, f"one changed row read: {vals}")
    seq4, vals = step("idle poll after the ack", lambda: C.read_changes(box, seq3))
    check(seq4 == seq3 and vals == {}, "map cleared by the ack")
    ct = T.BY_NAME["contrast"]
    cv = 41 if box.rows([idx["contrast"]])[idx["contrast"]] != 41 else 42
    step("VCP 0x12 set contrast (vcp_set, the DDC/CI path)", lambda: box.call(2, ct["vcp"], cv))
    _seq5, vals = step("poll after the VCP set", lambda: C.read_changes(box, seq4))
    check(vals == {idx["contrast"]: cv}, f"VCP-path change seen: {vals}")
    say(f"VERDICT {'OK' if not fails else 'FAIL ' + '; '.join(fails)}; counts {counts}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
