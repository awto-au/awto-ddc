#!/usr/bin/env python3
"""Unit log saver (awto-ddc log-keep): the monitor's sync ring, APPENDED to <main checkout>/tmp/logs/units/<serial>-sync.log
(tree-independent: $AWTO_DDC_REPO, else the git common dir's checkout), never wiped.

usage: unit_log.py follow --unit N [--interval S] [--once]     poll the ring, append new lines (also `./dev.py synclog --follow --save`)
       (library) Store(serial, dir).ingest(snapshot) -> lines appended; note_written(serial, seq, text) (host_note.py)
- Read = `./dev.py synclog --unit N --whole --json` (GUI control port, one device-op path); never while a flash runs (flash_status).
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
    from unit_lock import lock_root
    return lock_root()


LOGDIR = _shared_root() / "tmp/logs/units"
LOG = ROOT / "tmp/logs/unit_log.log"
INTERVAL_S = 30
CLIENT_START_S = 2.2                       # the dev.py thin client's own start (gui_client.HOST_S); + its port wait = read_limit_s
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
        if snap.get("status") == "unavailable":
            raise OSError(f"DRAM log unavailable: {snap.get('diagnostics')}")
        prev, read = self._state(), snap["read"]
        changed = prev is not None and snap.get("gen") != prev.get("gen")
        if changed:
            prev = None
        last = prev.get("abs") if prev else None
        seen = set(prev.get("seen", [])) if prev else set()
        out: list[str] = []
        ents = snap["entries"]
        if snap.get("status") in ("partial", "unverified", "generation_changed", "boot_changed"):
            out.append(f"# {read} ---- DRAM {snap['status']}: {snap.get('diagnostics', {})} ----")
        if changed:
            out.append(f"# {read} ---- DRAM generation changed; new index namespace (cold boot or reinitialization) ----")
        if last is not None and ents and ents[0]["abs"] > last + 1:
            out.append(f"# {read} ---- gap: {ents[0]['abs'] - last - 1} entries between two polls are not in this read ----")
        noted = self._noted()
        pe = None
        for e in ents:
            if (last is not None and e["abs"] <= last) or e["abs"] in seen:
                continue
            seen.add(e["abs"])
            if e["id"] == NOTE_EV and e["val"] in noted:
                continue                                   # host_note.py logged its text at write time
            if pe is not None and out and joins(pe, e, e["ms"] & 0xFFFF, pe["ms"] & 0xFFFF):
                out[-1] += join_text(e)
            else:
                when = e["poll_wall"] or f"boot {e['boot']}"
                out.append(f"{when}~ {e['abs']:6d} {e['text']}")
            pe = e
        if ents or snap.get("next") is not None:
            self._append(out)
            self.dir.mkdir(parents=True, exist_ok=True)
            resume = snap.get("resume", ents[-1]["abs"] + 1 if ents else 0)
            # A post-read header failure cannot advance an established cursor.
            if snap.get("status") == "unverified":
                resume = min(resume, (last + 1) if last is not None else (ents[0]["abs"] if ents else 0))
            self.state.write_text(json.dumps({"abs": resume - 1, "gen": snap.get("gen"), "read": read,
                                              "seen": sorted(a for a in seen if a >= resume)}))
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


def flash_running(unit: str) -> bool:
    import gui_client as G
    rep = G.try_call(G.socket_path(), "flash_status", {"unit": unit})
    res = (rep or {}).get("result") or {}
    return bool(rep and rep.get("ok") and res.get("job") and not res.get("done", True))


DIRECT = False                              # --direct: dev.py talks to the bus itself (no GUI app running / an app from another tree)


def read_limit_s(unit: str, args: list[str]) -> float:
    """dev.py synclog run: the client's start + the port request limit (job limit from the unit's bus + queueing, #404) + the
    client's reply margin. Expiry: subprocess TimeoutExpired, logged by the follow loop."""
    import gui_client as G
    return CLIENT_START_S + G.request_limit_s("passthrough", {"unit": unit, "name": "synclog", "args": args}) + G.CLIENT_LIMIT_S - G.SERVER_LIMIT_S


def _run_stoppable(cmd: list[str], limit_s: float, unit: str) -> subprocess.CompletedProcess:
    """subprocess.run with a TERM first: on expiry the group gets SIGTERM (a --direct dev.py turns the debug link off), SIGKILL
    after gui_client.term_grace_s; then TimeoutExpired as subprocess.run"""
    import contextlib
    import os
    import signal

    import gui_client as G
    p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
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
        r = _run_stoppable([sys.executable, str(ROOT / "dev.py"), "synclog", "--unit", unit, *args, *(["--direct"] if DIRECT else [])],
                           read_limit_s(unit, args), unit)
        snap = parse_output(r.stdout + r.stderr)
        if snap is not None:
            break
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
            if st.get("gen") is None:
                return ["--last", str(DRAM_FIRST)]       # migrate a pre-generation cursor conservatively
            return ["--since", str(st["abs"] + 1), "--generation", str(st["gen"])]
    return ["--last", str(DRAM_FIRST)]


def unit_of(state: Path) -> str:
    """serial from the state file name; the unit argument may be a number: matched through scripts/devices.json"""
    serial = state.name.split("-sync.state.json")[0]
    try:
        units = json.loads((ROOT / "scripts/devices.json").read_text())["units"]
    except (OSError, ValueError, KeyError):
        return serial
    return next((n for n, u in units.items() if u.get("serial") == serial), serial)


def poll_once(unit: str, store_for=None, read=read_snapshot, busy=flash_running) -> list[str]:
    if busy(unit):
        say(f"unit {unit}: flash running, not polling")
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
    ap.add_argument("--direct", action="store_true")
    a = ap.parse_args()
    global DIRECT
    DIRECT = a.direct
    return follow(a.unit, a.interval, a.once)


if __name__ == "__main__":
    sys.exit(main())
