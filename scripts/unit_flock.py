#!/usr/bin/env python3
"""Per-unit kernel lock + event file (awto-ddc#376 option c1): one holder per monitor unit across every tree, tool and the GUI.
- Lock: flock on <lock root>/tmp/locks/<serial>.flock. The kernel drops it when the last fd closes (kill -9 included); never LOCK_UN,
  so a child that inherited the fd (pass_fds()) keeps the unit while it runs.
- Holder record in the lock file (key=value): pid, src, tool, cmd, tree, since, since_s, limit_s, long. Waiters name it.
- Re-entrant: same process (per-serial RLock; other threads wait their turn), children through env AWTO_UNIT_FLOCK (inherited fd,
  else a live ancestor that is the recorded holder).
- Wait: a `long` holder (flash class) = refused at once; else up to the holder's own limit_s (its modelled job limit), DEFAULT_WAIT_S
  when it has none. Env AWTO_LOCK_WAIT_S caps a waiter (0 = refuse at once). Expiry: Busy (SystemExit) naming the holder.
- Events: <serial>.events, append-only, one decoded line per action (event()); the GUI tails it. Line format: parse_event().
usage: unit_flock.py status [SERIAL]           holders (pid, command, since)
       unit_flock.py run SERIAL -- CMD ...     run CMD (and its children) under one hold: a stream of tool runs
       unit_flock.py tail SERIAL [-n N]        the last N event lines
Log: tmp/logs/unit_flock.log
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isostamp
from _log import shared
from _repo import repo_root


def lock_root(cwd: Path | None = None) -> Path:
    """The locks guard shared hardware: one dir for every worktree = the main checkout (git common dir's parent)."""
    try:
        c = subprocess.check_output(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd or Path(__file__).parent,
                                    text=True, stderr=subprocess.DEVNULL).strip()
        return Path(c).parent
    except (subprocess.CalledProcessError, FileNotFoundError):
        return repo_root()


ROOT = repo_root()
LOCKS = Path(os.environ.get("AWTO_LOCK_DIR") or lock_root() / "tmp" / "locks")   # env: tests keep real unit locks out of it
ENV = "AWTO_UNIT_FLOCK"                  # held by an ancestor: "serial:pid:fd:bus/bus,..."
WAIT_ENV = "AWTO_LOCK_WAIT_S"            # waiter cap in s; 0 = refuse at once (the GUI's workers)
SRC_ENV = "AWTO_EVENT_SRC"               # event line source tag: "cli" unless set (the GUI tags its own: gui<pid>)
# re-try pace of a waiter: one flock syscall per try; 50 ms = the latency after the holder's release
WAIT_POLL_S = 0.05
# holder with no limit_s (a script run on its own): the longest modelled short job, dev.py health on the NVIDIA bus
# (gui_client.job_limit 20.9 s). Expiry: Busy naming the holder. Value for Dan (#376).
DEFAULT_WAIT_S = 21.0
EVENTS_MAX = 1 << 20                     # event file rotated to .events.1 past 1 MiB (~10k lines); the GUI reads only new bytes
LOG = ROOT / "tmp/logs/unit_flock.log"


def log(s: str) -> None:
    shared(LOG, echo=None).say(s)


class Busy(SystemExit):
    """the unit is held by someone else (refused at once or after the wait); .holder = their record"""

    def __init__(self, msg: str, holder: dict | None = None):
        super().__init__(msg)
        self.holder = holder or {}


def alive(pid: int) -> bool:
    if pid <= 0:
        return False                        # os.kill(0, 0) signals our own process group and succeeds
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:                                    # a zombie (dead, not yet reaped by its parent) still answers signal 0: not alive
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _ppid(pid: int) -> int:
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return 0


def is_ancestor(pid: int) -> bool:
    p = os.getppid()
    for _ in range(64):
        if p == pid:
            return True
        if p <= 1:
            return False
        p = _ppid(p)
    return False


def lock_path(serial: str) -> Path:
    return LOCKS / f"{serial}.flock"


def events_path(serial: str) -> Path:
    return LOCKS / f"{serial}.events"


def read(serial: str) -> dict:
    """the last holder's record ({} = never held); says nothing about whether it still holds: holder()"""
    try:
        return dict(ln.split("=", 1) for ln in lock_path(serial).read_text().splitlines() if "=" in ln)
    except OSError:
        return {}


def _held_by_kernel(path: Path) -> bool | None:
    """a FLOCK entry on the file's inode in /proc/locks; None = no /proc/locks to tell"""
    try:
        ino = os.stat(path).st_ino
        text = Path("/proc/locks").read_text()
    except FileNotFoundError:
        return False if not path.exists() else None
    except OSError:
        return None
    for ln in text.splitlines():
        f = ln.replace("->", "").split()
        if len(f) >= 6 and f[1] == "FLOCK" and f[5].rsplit(":", 1)[-1] == str(ino):
            return True
    return False


def holder(serial: str) -> dict | None:
    """the live holder's record, None = free. Side-effect free (/proc/locks); this process's own hold included (pid = ours)"""
    with _REG:
        if serial in _HELD:
            return {**read(serial), "pid": str(os.getpid()), "here": "1"}
    k = _held_by_kernel(lock_path(serial))
    if k is None:                                     # no /proc/locks: a non-blocking probe (holds the lock for one syscall)
        try:
            fd = os.open(lock_path(serial), os.O_RDWR | os.O_CLOEXEC)
        except FileNotFoundError:
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            k = False
        except BlockingIOError:
            k = True
        finally:
            os.close(fd)
    return read(serial) if k else None


def describe(h: dict) -> str:
    """'pid 123 (dev.py synclog --unit 3) since 2026-...: 4.2 s ago' for a refusal / wait line"""
    pid = int(h.get("pid") or 0)
    age = f", {time.time() - float(h['since_s']):.1f} s ago" if h.get("since_s") else ""
    gone = "" if alive(pid) else " (exited; a child it started holds the fd)"
    return f"pid {pid}{gone} ({h.get('cmd') or h.get('tool', '?')}) since {h.get('since', '?')}{age}, tree {h.get('tree', '?')}"


# --- events
EVENT_RE = re.compile(r"^(?P<t>\S+) (?P<src>\S+) pid (?P<pid>\d+) (?P<kind>\w+) (?P<tool>\S+): (?P<text>.*)$")


def event(serial: str, kind: str, text: str, tool: str | None = None) -> None:
    """append one decoded line: '<ISO ms> <src> pid <pid> <kind> <tool>: <text>'. kind: start end wait log out. Never raises."""
    h = _HELD.get(serial)
    tool = (tool or (h.tool if h else None) or Path(sys.argv[0]).name or "python").replace(" ", "_")
    line = f"{isostamp.now_ms()} {os.environ.get(SRC_ENV, 'cli')} pid {os.getpid()} {kind} {tool}: {' '.join(str(text).split())}\n"
    p = events_path(serial)
    try:
        LOCKS.mkdir(parents=True, exist_ok=True)
        if h is not None and p.exists() and p.stat().st_size > EVENTS_MAX:
            os.replace(p, p.with_name(p.name + ".1"))             # only a holder rotates: no two rotations at once
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_CLOEXEC, 0o644)
        try:
            os.write(fd, line.encode())                           # one write per line: O_APPEND keeps lines whole
        finally:
            os.close(fd)
    except OSError:
        pass


def parse_event(line: str) -> dict | None:
    m = EVENT_RE.match(line.rstrip("\n"))
    return m.groupdict() if m else None


# --- holding
@dataclass
class Held:
    serial: str
    tool: str
    fd: int | None                       # the lock file fd we hold, or inherited from the ancestor (None: not passed to us)
    t0: float
    quiet: bool
    depth: int = 1
    own: bool = True                     # False = an ancestor holds the unit: never closed / no end line here
    buses: list[int] = field(default_factory=list)


_REG = threading.Lock()                  # guards _HELD / _RL and our own flock tries (no probe of ours races our take)
_HELD: dict[str, Held] = {}
_RL: dict[str, threading.RLock] = {}


def _ancestor_entry(serial: str) -> list[str] | None:
    for ent in filter(None, os.environ.get(ENV, "").split(",")):
        f = ent.split(":")
        if len(f) >= 3 and f[0] == serial:
            return f
    return None


def _inherited(serial: str) -> tuple[bool, int | None]:
    """(an ancestor holds the unit, its fd if we inherited it): we have its fd on the lock file, or it is alive, our ancestor
    and the recorded holder"""
    f = _ancestor_entry(serial)
    if f is None:
        return False, None
    try:
        if f[2] and os.fstat(int(f[2])).st_ino == os.stat(lock_path(serial)).st_ino:
            return True, int(f[2])
    except (OSError, ValueError):
        pass
    pid = int(f[1]) if f[1].isdigit() else 0
    return alive(pid) and is_ancestor(pid) and read(serial).get("pid") == str(pid), None


def _env_set(drop: str | None = None) -> None:
    """env marker for children: our holds + the ancestors' entries; `drop` = a unit we just released"""
    ents = [e for e in filter(None, os.environ.get(ENV, "").split(",")) if e.split(":")[0] not in (*_HELD, drop)]
    for s, h in _HELD.items():
        if h.own:
            ents.append(f"{s}:{os.getpid()}:{h.fd}:{'/'.join(map(str, h.buses))}")
        elif (f := _ancestor_entry(s)) is not None:            # inherited: the ancestor's entry + the buses we found
            old = f[3].split("/") if len(f) > 3 else []
            ents.append(":".join([*f[:3], "/".join(dict.fromkeys(filter(None, [*old, *map(str, h.buses)])))]))
    if ents:
        os.environ[ENV] = ",".join(ents)
    else:
        os.environ.pop(ENV, None)


def _wait_limit(h: dict, cap: float | None) -> tuple[float, str]:
    """(s to wait for holder h, why)"""
    try:
        lim = float(h["limit_s"])
        left = float(h.get("since_s") or time.time()) + lim - time.time()
        w, why = max(0.0, left), f"its own limit {lim:g} s, {max(0.0, left):.1f} s left"
    except (KeyError, ValueError):
        w, why = DEFAULT_WAIT_S, f"no limit recorded: DEFAULT_WAIT_S {DEFAULT_WAIT_S:g} s"
    if cap is not None and cap < w:
        w, why = cap, f"capped at {cap:g} s ({WAIT_ENV} / caller)"
    return w, why


def take(serial: str, tool: str, *, cmd: str | None = None, wait_s: float | None = None, quiet: bool = False,
         limit_s: float | None = None, long: bool = False) -> Held:
    """hold the unit until release() (or process exit). Busy when someone else holds it past the wait (see module doc).
    quiet: no start / end event lines (the GUI's status passes, the host-time service). limit_s: how long we expect to hold
    it (waiters wait that long); long: waiters are refused at once (flash class)."""
    if wait_s is None and os.environ.get(WAIT_ENV):
        wait_s = float(os.environ[WAIT_ENV])
    with _REG:
        rl = _RL.setdefault(serial, threading.RLock())
    # another thread of this process (the GUI's unit workers): same wait rule, DEFAULT_WAIT_S when uncapped
    ok = rl.acquire(blocking=False) if wait_s == 0 else rl.acquire(timeout=DEFAULT_WAIT_S if wait_s is None else wait_s)
    if not ok:
        raise Busy(f"unit {serial} is held by another thread of this process (pid {os.getpid()}); refused", read(serial))
    try:
        with _REG:
            h = _HELD.get(serial)
            if h is not None:
                h.depth += 1
                return h
        inh, ifd = _inherited(serial)
        if inh:
            with _REG:
                h = _HELD[serial] = Held(serial, tool, ifd, time.monotonic(), True, own=False)
                _env_set()
            return h
        h = _acquire(serial, tool, cmd, wait_s, quiet, limit_s, long)
    except BaseException:
        rl.release()
        raise
    if not quiet:
        event(serial, "start", f"{cmd or tool} (tree {ROOT}" + (f", limit {limit_s:g} s)" if limit_s else ")"))
    return h


def _acquire(serial, tool, cmd, wait_s, quiet, limit_s, long) -> Held:
    LOCKS.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path(serial), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    t0, deadline, seen = time.monotonic(), None, None
    try:
        while True:
            with _REG:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    got = True
                except BlockingIOError:
                    got = False
            if got:
                break
            h = read(serial)
            who = describe(h)
            if h.get("long") == "1":
                raise Busy(f"unit {serial} is held by {who}: a long job (flash class); refused at once, not waited for", h)
            key = (h.get("pid"), h.get("since_s"))
            if key != seen:                                    # a new holder: its own limit starts the wait again
                seen = key
                w, why = _wait_limit(h, wait_s)
                deadline = time.monotonic() + w
                if w > 0:
                    log(f"{serial}: {tool} pid {os.getpid()} waits up to {w:.1f} s ({why}) for {who}")
                    print(f"unit {serial} busy: held by {who}; waiting up to {w:.1f} s ({why})", file=sys.stderr, flush=True)
                    if not quiet:
                        event(serial, "wait", f"{cmd or tool} waits up to {w:.1f} s for pid {h.get('pid')}", tool=tool)
            if time.monotonic() >= deadline:
                msg = (f"unit {serial} is held by {who}; refused after {time.monotonic() - t0:.1f} s"
                       f" (limit {_wait_limit(h, wait_s)[1]}). Nothing done")
                log(f"{serial}: {tool} pid {os.getpid()}: {msg}")
                raise Busy(msg, h)
            time.sleep(WAIT_POLL_S)                            # re-try pace, see WAIT_POLL_S
        rec = {"pid": os.getpid(), "src": os.environ.get(SRC_ENV, "cli"), "host": socket.gethostname(), "tool": tool, "cmd": cmd or tool, "tree": ROOT,
               "since": isostamp.now_ms(), "since_s": f"{time.time():.3f}", "limit_s": "" if limit_s is None else f"{limit_s:g}",
               "long": "1" if long else "0"}
        os.ftruncate(fd, 0)
        os.pwrite(fd, "".join(f"{k}={v}\n" for k, v in rec.items() if v != "").encode(), 0)
        if time.monotonic() - t0 > WAIT_POLL_S:
            log(f"{serial}: {tool} pid {os.getpid()} got the unit after {time.monotonic() - t0:.1f} s")
    except BaseException:
        os.close(fd)
        raise
    with _REG:
        h = _HELD[serial] = Held(serial, tool, fd, time.monotonic(), quiet)
        _env_set()
    return h


def release(serial: str, rc: int | None = None) -> None:
    """one level of take(); the last one closes the fd (children holding it keep the unit) and writes the end line"""
    with _REG:
        h = _HELD.get(serial)
        if h is None:
            return
        h.depth -= 1
        if h.depth > 0:
            _RL[serial].release()
            return
        del _HELD[serial]
        _env_set(serial if h.own else None)
    if h.own:
        if not h.quiet:
            event(serial, "end", f"{'rc ' + str(rc) if rc is not None else 'released'} after {time.monotonic() - h.t0:.1f} s", tool=h.tool)
        os.close(h.fd)
    _RL[serial].release()


def release_all(rc: int | None = None) -> None:
    for s in list(_HELD):
        while s in _HELD:
            release(s, rc)


@contextlib.contextmanager
def hold(serial: str, tool: str, **kw):
    h = take(serial, tool, **kw)
    rc = 1
    try:
        yield h
        rc = 0
    finally:
        release(serial, rc)


@contextlib.contextmanager
def hold_many(serials, tool: str, **kw):
    """several units in sorted serial order (two multi-unit holders never deadlock)"""
    with contextlib.ExitStack() as st:
        for s in sorted(set(serials)):
            st.enter_context(hold(s, tool, **kw))
        yield


def held_serials() -> list[str]:
    return list(_HELD)


def note_bus(serial: str, bus: int) -> None:
    """the unit was found on `bus`: a dbg_link session on it is ours (serial_of_bus) without an EDID read"""
    with _REG:
        h = _HELD.get(serial)
        if h is not None and bus not in h.buses:
            h.buses.append(int(bus))
            _env_set()


def serial_of_bus(bus: int) -> str | None:
    """a unit this process (or an ancestor) holds on `bus` (note_bus), else None"""
    with _REG:
        for s, h in _HELD.items():
            if bus in h.buses:
                return s
    for ent in filter(None, os.environ.get(ENV, "").split(",")):
        f = ent.split(":")
        if len(f) > 3 and str(bus) in f[3].split("/"):
            return f[0]
    return None


def pass_fds() -> tuple[int, ...]:
    """fds a child must inherit to keep our units held while it runs (subprocess pass_fds)"""
    return tuple(h.fd for h in _HELD.values() if h.fd is not None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=("status", "run", "tail"))
    ap.add_argument("serial", nargs="?")
    ap.add_argument("-n", type=int, default=20)
    ap.add_argument("argv", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.cmd == "status":
        for p in sorted(LOCKS.glob(f"{a.serial or '*'}.flock")) if LOCKS.exists() else []:
            h = holder(p.stem)
            print(f"{p.stem}: " + (f"held by {describe(h)}" if h else "free"))
        return 0
    if not a.serial:
        ap.error(f"{a.cmd} needs SERIAL")
    if a.cmd == "tail":
        try:
            print("".join(events_path(a.serial).read_text(errors="replace").splitlines(True)[-a.n:]), end="")
        except FileNotFoundError:
            print(f"no events for {a.serial}")
        return 0
    argv = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
    if not argv:
        ap.error("run SERIAL -- CMD ...")
    with hold(a.serial, "unit_flock-run", cmd=shlex.join(argv)):
        return subprocess.run(argv, pass_fds=pass_fds(), check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
