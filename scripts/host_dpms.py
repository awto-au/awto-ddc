#!/usr/bin/env python3
"""Host display power (Mutter PowerSaveMode) for tests, with a guard that always turns the displays back on (#159).

usage: host_dpms.py on | off --guard-s S | status | guard TOKEN DEADLINE
- wake_for(connector): before every dev.py unit job (dev._unit, #397): PowerSaveMode != 0 -> 0, wait for the connector's
  dpms On; skipped without a session bus / under AWTO_NO_HW and while a guarded off() test runs. Layout never touched.
- awake(why): context for a run that shows a host frame (video-flash): screensaver shield off, idle inhibit held to the end.
- off(guard_s): PowerSaveMode 3, then starts a detached guard process (own session: survives the test's death, SIGKILL,
  agent teardown) that sets PowerSaveMode 0 at the deadline unless on() ran first. on(): PowerSaveMode 0, guard cancelled.
- A test that hangs or dies leaves the displays off for at most guard_s, never until Dan reboots (2026-11-12 12:03).
- off() refuses while Dan is at the desk (desktop idle < IDLE_MIN_S): blank screens look like a dead PC and get the
  reset switch (09:06, 12:03, 12:14 that day). AWTO_DPMS_FORCE=1 overrides.
Log: tmp/logs/host_dpms.log
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from _log import log_line as _log_line
from _repo import repo_root as _repo

ROOT = _repo()
LOG = ROOT / "tmp" / "logs" / "host_dpms.log"
TOKEN = ROOT / "tmp" / "host_dpms.guard"      # present = displays off under a guard; content = deadline (epoch s)
GDBUS_S = 5.0                                  # one D-Bus property set, normally < 0.1 s; expiry -> logged, guard still runs
GUARD_POLL_S = 0.5                             # guard checks for a cancel; displays come back within 0.5 s of the deadline
IDLE_MIN_S = 300.0                             # = GNOME idle-delay: the desktop would blank itself by then anyway
DRM = Path("/sys/class/drm")
DPMS_FILES = sorted(DRM.glob("card*-*/dpms"))
WAKE_SEEN_S = 1.0                              # PowerSaveMode 0 -> connector dpms On: ~1 s seen (unit 3 DP-1, 2026-11-28, #397)
WAKE_LIMIT_S = 1.25 * WAKE_SEEN_S              # expiry: logged, the unit job goes on (its own failure then names the host)
WAKE_POLL_S = 0.05                             # sysfs read pace while waiting for On
_DC = ["--dest", "org.gnome.Mutter.DisplayConfig", "--object-path", "/org/gnome/Mutter/DisplayConfig"]


def log(msg: str) -> None:
    _log_line(msg, LOG)


def set_mode(mode: int) -> bool:
    try:
        r = subprocess.run(["gdbus", "call", "--session", *_DC, "--method", "org.freedesktop.DBus.Properties.Set",
                            "org.gnome.Mutter.DisplayConfig", "PowerSaveMode", f"<int32 {mode}>"],
                           capture_output=True, text=True, timeout=GDBUS_S, check=False)
    except subprocess.TimeoutExpired:
        log(f"PowerSaveMode {mode}: gdbus timed out after {GDBUS_S} s")
        return False
    if r.returncode:
        log(f"PowerSaveMode {mode}: gdbus rc={r.returncode} {r.stderr.strip()}")
    return r.returncode == 0


def session_bus() -> bool:
    """a session bus to talk to Mutter; tests (AWTO_NO_HW=1), cron and ssh shells have none -> host power is not ours"""
    if os.environ.get("AWTO_NO_HW") == "1":
        return False
    rt = os.environ.get("XDG_RUNTIME_DIR")
    return bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS")) or bool(rt and (Path(rt) / "bus").exists())


def get_mode() -> int | None:
    """Mutter PowerSaveMode (0 on, 3 off), None = no answer"""
    try:
        r = subprocess.run(["gdbus", "call", "--session", *_DC, "--method", "org.freedesktop.DBus.Properties.Get",
                            "org.gnome.Mutter.DisplayConfig", "PowerSaveMode"],
                           capture_output=True, text=True, timeout=GDBUS_S, check=False)
    except (subprocess.TimeoutExpired, OSError) as e:
        log(f"PowerSaveMode get: {e!r}")
        return None
    m = re.search(r"(-?\d+)>", r.stdout) if r.returncode == 0 else None   # "(<3>,)" or "(<int32 3>,)"
    return int(m.group(1)) if m else None


def dpms(conn: str) -> str | None:
    try:
        return (DRM / conn / "dpms").read_text().strip()
    except OSError:
        return None


def guarded() -> bool:
    """a test's off() is running (guard token, deadline ahead): its blank is deliberate"""
    try:
        return float(TOKEN.read_text().strip()) > time.time()
    except (OSError, ValueError):
        return False


def wake_for(conn: str) -> str | None:
    """before a unit job: host displays on, then wait for `conn` dpms On. Returns the one line to log, None = nothing done."""
    if not session_bus():
        return None
    mode = get_mode()
    if not mode:                                 # 0 = on; None = Mutter did not answer (logged)
        return None
    if guarded():
        return f"host displays off (PowerSaveMode {mode}) under a host_dpms test guard: not woken; {conn} dpms {dpms(conn)}"
    t0 = time.monotonic()
    if not set_mode(0):
        return f"host displays off (PowerSaveMode {mode}); wake failed (gdbus, tmp/logs/host_dpms.log)"
    while (st := dpms(conn)) != "On" and time.monotonic() - t0 < WAKE_LIMIT_S:
        time.sleep(WAKE_POLL_S)
    ms = (time.monotonic() - t0) * 1000
    msg = (f"woke the host displays (PowerSaveMode {mode} -> 0): {conn} dpms On after {ms:.0f} ms" if st == "On" else
           f"woke the host displays (PowerSaveMode {mode} -> 0) but {conn} dpms is {st} after {ms:.0f} ms "
           f"(limit WAKE_LIMIT_S {WAKE_LIMIT_S} s)")
    log(msg)
    return msg


def off_reason(conn: str) -> str | None:
    """why a unit's DDC/CI may be silent from the host side: its connector's dpms is not On (#397); None = host side fine"""
    st = dpms(conn)
    if st is None or st == "On":
        return None
    mode = get_mode() if session_bus() else None
    return f"host display off ({conn} dpms {st}" + (f", Mutter PowerSaveMode {mode}" if mode is not None else "") + \
        "): the unit has no signal, so 0x37 / 0x35 NAKs are expected; wake the host before suspecting the image or bus"


def status() -> str:
    return " ".join(f"{f.parent.name.split('-', 1)[1]}={f.read_text().strip()}" for f in DPMS_FILES
                    if (f.parent / "status").read_text().strip() == "connected")


def idle_s() -> float | None:
    try:
        r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor", "--object-path",
                            "/org/gnome/Mutter/IdleMonitor/Core", "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"],
                           capture_output=True, text=True, timeout=GDBUS_S, check=False)
        return int(r.stdout.split()[1].rstrip(",)")) / 1000 if r.returncode == 0 else None
    except (subprocess.TimeoutExpired, IndexError, ValueError):
        return None


class UserPresent(RuntimeError):
    pass


_SS = ["--dest", "org.gnome.ScreenSaver", "--object-path", "/org/gnome/ScreenSaver"]
INHIBIT_IDLE = "idle"                          # gnome-session-inhibit --inhibit idle = org.gnome.SessionManager.Inhibit flag 8


def _gdbus(args: list[str]) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["gdbus", "call", "--session", *args], capture_output=True, text=True, timeout=GDBUS_S, check=False)
    except subprocess.TimeoutExpired:
        log(f"gdbus {' '.join(args[-1:])}: timed out after {GDBUS_S} s")
        return None


@contextmanager
def awake(why: str):
    """Dan 2026-12-02 (#397 'tool keeps screen awake'): a host frame must be visible for the whole run. Screensaver shield up ->
    SetActive false; idle inhibit (flag 8) held by a gnome-session-inhibit child until exit, errors included. No gsettings."""
    proc = None
    if session_bus():
        r = _gdbus([*_SS, "--method", "org.gnome.ScreenSaver.GetActive"])
        if r is not None and r.returncode == 0 and "true" in r.stdout:
            w = _gdbus([*_SS, "--method", "org.gnome.ScreenSaver.SetActive", "false"])
            g = _gdbus([*_SS, "--method", "org.gnome.ScreenSaver.GetActive"])
            log(f"{why}: screensaver was active: SetActive false rc {w.returncode if w else 'timeout'}, now active "
                f"{'yes' if g is not None and 'true' in g.stdout else 'no'}")
        try:
            proc = subprocess.Popen(["gnome-session-inhibit", "--inhibit", INHIBIT_IDLE, "--inhibit-only", "--app-id", "awto-ddc",
                                     "--reason", why], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            log(f"{why}: idle inhibit held (gnome-session-inhibit pid {proc.pid})")
        except OSError as e:
            log(f"{why}: idle inhibit not taken ({e!r}); the run goes on")
    try:
        yield
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=GDBUS_S)
            except subprocess.TimeoutExpired:
                proc.kill()
            log(f"{why}: idle inhibit released (pid {proc.pid}, rc {proc.returncode})")


def off(guard_s: float) -> bool:
    """displays off; a detached guard turns them on after guard_s unless on() runs first.
    Raises UserPresent if someone used the desktop in the last IDLE_MIN_S."""
    idle = idle_s()
    if os.environ.get("AWTO_DPMS_FORCE") != "1" and (idle is None or idle < IDLE_MIN_S):
        log(f"off refused: desktop idle {idle} s < {IDLE_MIN_S:.0f} s (Dan at the desk); AWTO_DPMS_FORCE=1 overrides")
        raise UserPresent(f"host screens stay on: desktop idle {idle} s < {IDLE_MIN_S:.0f} s")
    deadline = time.time() + guard_s
    TOKEN.parent.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(f"{deadline:.3f}\n")
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "guard", str(TOKEN), f"{deadline:.3f}"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, cwd=ROOT)
    log(f"off: guard armed, displays forced on in {guard_s:.0f} s if nobody turns them on")
    return set_mode(3)


def on() -> bool:
    TOKEN.unlink(missing_ok=True)
    return set_mode(0)


def guard(token: Path, deadline: float) -> int:
    while time.time() < deadline:
        if not token.exists() or token.read_text().strip() != f"{deadline:.3f}":
            return 0                           # on() ran, or a newer off() armed its own guard
        time.sleep(GUARD_POLL_S)
    if token.exists() and token.read_text().strip() == f"{deadline:.3f}":
        token.unlink(missing_ok=True)
        log("ALERT guard: deadline passed with the displays still off (test died or hung); PowerSaveMode 0")
        set_mode(0)
    return 0


def main() -> int:
    a = sys.argv[1:]
    if a[:1] == ["on"]:
        ok = on()
        log(f"on: {status()}")
        return 0 if ok else 1
    if a[:1] == ["off"] and a[1:2] == ["--guard-s"] and len(a) == 3:
        try:
            return 0 if off(float(a[2])) else 1
        except UserPresent as e:
            print(e)
            return 3
    if a[:1] == ["status"]:
        print(status())
        return 0
    if a[:1] == ["guard"] and len(a) == 3:
        return guard(Path(a[1]), float(a[2]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
