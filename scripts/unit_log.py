#!/usr/bin/env python3
"""Unit log saver (awto-ddc log-keep): the monitor's sync ring, APPENDED to <main checkout>/tmp/logs/units/<serial>-sync.log
(tree-independent: $AWTO_DDC_REPO, else the git common dir's checkout), never wiped.

usage: unit_log.py follow --unit N [--interval S] [--once]     poll the ring, append new lines (also `./dev.py synclog --follow --save`)
       (library) Store(serial, dir).ingest(snapshot) -> lines appended; note_written(serial, seq, text) (host_note.py)
- Read = `./dev.py synclog --unit N --whole --json` under the unit flock, never waiting for it (AWTO_LOCK_WAIT_S=0): a unit
  held by another tool (a flash, a dev.py command) = this poll skipped, logged, the next one tries again (#376).
- Dedupe by ring sequence: the ring entry at (last seq - 1) must still equal the saved raw bytes, else a gap marker and every
  entry is saved again (cold power-up restarted the ring, or N or more lines came between two polls: not told apart).
  A warm reset keeps the ring (RL6449_Project.h AWTO_SYNC_ADDR), so it continues; its new "boot:" line is the boundary.
- Line = ISO host time (host-sync event time, else poll join: read time - fw ms since the entry, marked '~'; read time only without fw clock), ring seq, decoded text.
- Host notes: host_note.py appends its own line (text at write time) + a notes registry; the ring entry of that note is skipped.
- Poll interval: the ring takes 80 lines, a boot makes ~40 in ~2 s and idle ~1 line / min; 30 s keeps a burst of <= 80 lines whole
  and costs one debug-link swap (~100 ms) per poll. Expiry of a read: dev.py's own limit; a failed poll is logged and retried.
Log: tmp/logs/unit_log.log
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
import time
from pathlib import Path

from _log import log_line as _log_line
from _repo import ROOT


def _shared_root() -> Path:
    """$AWTO_DDC_REPO, else the main checkout (git common dir): unit logs + notes outlive any worktree (#358)"""
    import os
    if os.environ.get("AWTO_DDC_REPO"):
        return Path(os.environ["AWTO_DDC_REPO"])
    from unit_flock import lock_root
    return lock_root()


LOGDIR = _shared_root() / "tmp/logs/units"
LOG = ROOT / "tmp/logs/unit_log.log"
INTERVAL_S = 30
NOTE_EV = 0xEE
DRAM_FIRST = 64                            # first poll of a unit with the DRAM log: the newest entries (the history is read on demand: dev.py synclog --dram --all)


def say(s: str) -> None:
    _log_line(s, LOG)


def now_iso() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def log_path(serial: str, d: Path | None = None) -> Path:
    return (d or LOGDIR) / f"{serial}-sync.log"


def parse_output(out: str) -> dict | None:
    """the SYNCJSON line of a `dev.py synclog --json` output (dev.py prefixes its own timestamp)"""
    for ln in out.splitlines():
        i = ln.find("SYNCJSON ")
        if i >= 0:
            return json.loads(ln[i + 9:])
    return None


class Store:
    def __init__(self, serial: str, d: Path | None = None):
        self.serial, self.dir = serial, d or LOGDIR
        self.log, self.state = log_path(serial, self.dir), self.dir / f"{serial}-sync.state.json"
        self.notes = self.dir / f"{serial}-notes.tsv"

    def _state(self) -> dict | None:
        try:
            return json.loads(self.state.read_text())
        except (OSError, ValueError):
            return None

    def _noted(self) -> set[int]:
        try:
            return {int(x.split("\t")[0]) for x in self.notes.read_text().splitlines() if x}
        except OSError:
            return set()

    def _append(self, lines: list[str]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.log.open("a") as f:
            f.writelines(x + "\n" for x in lines)

    def ingest_dram(self, snap: dict) -> list[str]:
        """DRAM log image: the entries come with their absolute DDR index, so there is no ring-lap dedupe: append the ones after the saved index.
        Line = host time (current boot: poll join, marked '~'; an older boot: its ms since reset only), boot counter, index, text"""
        prev, read = self._state(), snap["read"]
        if snap.get("status") == "error":
            raise OSError(f"DRAM log read failed, cursor kept: {snap.get('error')}")      # #391: never a smaller read, never the ring
        last = prev.get("abs") if prev else None
        out: list[str] = []
        end = snap.get("end")
        ents = [e for e in snap["entries"] if end is None or e["abs"] < end]      # past an unread slot: the next poll reads them again
        if snap.get("cursor_reset") or (prev and prev.get("gen") not in (None, snap.get("gen"))):
            out.append(f"# {read} ---- DDR log generation {prev.get('gen') if prev else '?'} -> {snap.get('gen')}: indexes start again ----")
            last = None
        for a, b, why in snap.get("missing", []):
            if why == "other" and (end is None or a < end):
                out.append(f"# {read} ---- entries {a}..{b - 1}: the slot holds other data (overwritten) ----")
        if last is not None and ents and ents[0]["abs"] > last + 1 and not any(m[0] == last + 1 for m in snap.get("missing", [])):
            out.append(f"# {read} ---- gap: {ents[0]['abs'] - last - 1} entries between two polls are not in this read ----")
        noted = self._noted()
        pe = None
        for e in ents:
            if last is not None and e["abs"] <= last:
                continue
            if e["id"] == NOTE_EV and e["val"] in noted:
                continue                                   # host_note.py logged its text at write time
            if pe is not None and out and joins(pe, e, e["ms"] & 0xFFFF, pe["ms"] & 0xFFFF):
                out[-1] += join_text(e)
            else:
                when = e["poll_wall"] or f"boot {e['boot']}"
                out.append(f"{when}~ {e['abs']:6d} {e['text']}")
            pe = e
        cur = end - 1 if end is not None else (ents[-1]["abs"] if ents else last)
        if out:
            self._append(out)
        if cur is not None and (cur != last or prev is None or prev.get("gen") != snap.get("gen")):
            self.dir.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps({"abs": cur, "gen": snap.get("gen"), "read": read}))
        return out

    def ingest(self, snap: dict) -> list[str]:
        """append the entries the log does not have yet; returns the lines written"""
        if snap.get("dram"):
            return self.ingest_dram(snap)
        ents, wrap, n, seq = snap["entries"], snap["wrap"], snap["n"], snap["seq"]
        prev, read = self._state(), snap["read"]
        out: list[str] = []
        new = ents
        if prev is not None:
            d = (seq - prev["seq"]) % wrap
            tail_ok = any(e["seq"] == (prev["seq"] - 1) % wrap and e["raw"] == prev["raw"] for e in ents)
            if d < n and tail_ok:
                new = [e for e in ents if (e["seq"] - prev["seq"]) % wrap < d]       # d == 0: nothing new
            elif d >= n:
                out.append(f"# {read} ---- gap: the ring took {n} or more lines between two polls, or restarted (cold power-up) ----")
            else:
                out.append(f"# {read} ---- gap: unit ring restarted (cold power-up or a ring that was not kept) ----")
        noted = self._noted()
        pe = None
        for e in new:
            when = e["wall"] or e.get("poll_wall") or read
            mark = " " if e["wall"] and e["sure"] else "~"
            if e["id"] == NOTE_EV and e["val"] in noted:
                continue                                   # host_note.py logged its text at write time
            if pe is not None and out and joins(pe, e, int(e["raw"][4:8], 16), int(pe["raw"][4:8], 16)):
                out[-1] += join_text(e)
            else:
                out.append(f"{when}{mark} {e['seq']:3d} {e['text']}")
            pe = e
        if ents:
            last = ents[-1]
            self._append(out)
            self.dir.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps({"seq": seq, "raw": last["raw"], "read": read}))
        return out


def joins(pe: dict, e: dict, ms: int, pms: int) -> bool:
    """e shares the saved line of pe, as on the console (sync_log.joins: listed pair, within JOIN_MS)"""
    import sync_log as S
    arg = lambda x: x["arg"] if "arg" in x else int(x["raw"][2:4], 16) if "raw" in x else 0     # DRAM entries carry arg, ring entries the raw bytes
    return S.joins((pe["id"], arg(pe), pms), (e["id"], arg(e), ms))


def join_text(e: dict) -> str:
    import sync_log as S
    t = e["text"].split(":", 1)[1]                          # after the "nnnnn:" / "  1.234s:" time
    return S.join_part(e["id"], t)


def note_written(serial: str, seq: int, text: str, d: Path | None = None) -> None:
    """host_note.py: the note's text with the write time, in the unit log and the registry (the ring keeps one text slot only)"""
    s = Store(serial, d)
    s.dir.mkdir(parents=True, exist_ok=True)
    with s.notes.open("a") as f:
        f.write(f"{seq}\t{now_iso()}\t{text}\n")
    with s.log.open("a") as f:
        f.write(f"{now_iso()}  --- host note {seq}: {text}\n")


def unit_busy(unit: str) -> str:
    """'held by ...' while another tool holds the unit's flock (#376), else ''"""
    import unit_flock
    try:
        serial = json.loads((ROOT / "scripts/devices.json").read_text())["units"][unit]["serial"]
    except (OSError, ValueError, KeyError):
        return ""
    h = unit_flock.holder(serial)
    return f"held by {unit_flock.describe(h)}" if h else ""


def read_limit_s(unit: str, args: list[str]) -> float:
    """dev.py synclog run = its job limit from the unit's bus (gui_client.job_limit, #404). Expiry: subprocess TimeoutExpired,
    logged by the follow loop."""
    import gui_client as G
    return G.job_limit(["synclog", *args], *G.unit_bus(unit))[0]


def _run_stoppable(cmd: list[str], limit_s: float, unit: str) -> subprocess.CompletedProcess:
    """subprocess.run with a TERM first: on expiry the group gets SIGTERM (dev.py turns the debug link off), SIGKILL
    after gui_client.term_grace_s; then TimeoutExpired as subprocess.run"""
    import contextlib
    import os
    import signal

    import gui_client as G
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
                         env={**os.environ, "AWTO_LOCK_WAIT_S": "0"})                      # a held unit: skip this poll, never queue
    try:
        out, err = p.communicate(timeout=limit_s)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGTERM)
        try:
            p.communicate(timeout=G.term_grace_s(G.unit_bus(unit)[0]))
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
        raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def read_snapshot(unit: str) -> dict:
    """a DRAM log image answers `--dram` (only the entries after the saved index); any other image: the ring"""
    for args in (["--dram", "--json", *_dram_range(unit)], ["--whole", "--json"]):
        r = _run_stoppable([sys.executable, str(ROOT / "dev.py"), "synclog", "--unit", unit, *args], read_limit_s(unit, args), unit)
        snap = parse_output(r.stdout + r.stderr)
        if snap is not None:
            break                                          # a DRAM log error is an answer too: no ring fallback (#391)
    if snap is None:
        raise OSError(f"no ring in the synclog output (rc {r.returncode}): {(r.stdout + r.stderr).strip().splitlines()[-1:]}")
    return snap


def _dram_range(unit: str) -> list[str]:
    """--since saved index + 1 (the unit's saved state), else the newest DRAM_FIRST entries"""
    for p in LOGDIR.glob("*-sync.state.json"):
        try:
            st = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if "abs" in st and unit_of(p) == unit:
            return ["--since", str(st["abs"] + 1), *(["--since-gen", str(st["gen"])] if st.get("gen") is not None else [])]
    return ["--last", str(DRAM_FIRST)]


def unit_of(state: Path) -> str:
    """serial from the state file name; the unit argument may be a number: matched through scripts/devices.json"""
    serial = state.name.split("-sync.state.json")[0]
    try:
        units = json.loads((ROOT / "scripts/devices.json").read_text())["units"]
    except (OSError, ValueError, KeyError):
        return serial
    return next((n for n, u in units.items() if u.get("serial") == serial), serial)


def poll_once(unit: str, store_for=None, read=read_snapshot, busy=unit_busy) -> list[str]:
    if why := busy(unit):
        say(f"unit {unit}: {why}; not polling this time")
        return []
    snap = read(unit)
    st = (store_for or Store)(snap["serial"] or unit)
    out = st.ingest(snap)
    say(f"unit {unit} ({snap['serial']}): {len(out)} new lines -> {st.log}")
    return out


def follow(unit: str, interval: float, once: bool) -> int:
    while True:
        try:
            poll_once(unit)
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as e:
            say(f"unit {unit}: poll failed: {e}")
        if once:
            return 0
        time.sleep(interval)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["follow"])
    ap.add_argument("--unit", required=True)
    ap.add_argument("--interval", type=float, default=INTERVAL_S)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    return follow(a.unit, a.interval, a.once)


if __name__ == "__main__":
    sys.exit(main())
