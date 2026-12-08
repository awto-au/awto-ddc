"""Per-unit kernel lock (#376 c1): multi-process exclusion, kill -9 release, child inheritance, named waits, multi-unit order,
events. Offline: lock dir = tmp_path (AWTO_LOCK_DIR), no bus."""
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import unit_flock as F

# a helper process start (python + import) is ~0.1 s; 10 s = a loaded box. Expiry: the test fails naming the step.
PROC_S = 10


@pytest.fixture
def locks(tmp_path, monkeypatch):
    d = tmp_path / "locks"
    monkeypatch.setattr(F, "LOCKS", d)
    monkeypatch.setenv("AWTO_LOCK_DIR", str(d))
    monkeypatch.delenv(F.ENV, raising=False)
    monkeypatch.delenv(F.WAIT_ENV, raising=False)
    monkeypatch.delenv(F.SRC_ENV, raising=False)
    yield d
    F.release_all()


def holder_proc(serial: str, *, limit: float | None = None, long: bool = False, extra: str = "") -> subprocess.Popen:
    """a process that takes the unit, prints 'held', then runs `extra` (default: waits for stdin to close)"""
    code = textwrap.dedent(f"""
        import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import unit_flock as F
        F.take({serial!r}, "holder", cmd="holder-cmd", limit_s={limit!r}, long={long!r})
        print("held", flush=True)
        {extra or 'sys.stdin.read()'}
    """)
    p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "held"
    return p


def test_exclusion_named_refusal_and_kill9_release(locks):
    p = holder_proc("S1")
    try:
        h = F.holder("S1")
        assert h and h["pid"] == str(p.pid) and h["cmd"] == "holder-cmd"
        with pytest.raises(F.Busy, match=rf"held by pid {p.pid} \(holder-cmd\)"):
            F.take("S1", "me", wait_s=0)
        os.kill(p.pid, signal.SIGKILL)                       # no cleanup runs: the kernel drops the flock
        p.wait(PROC_S)
        assert F.holder("S1") is None
        with F.hold("S1", "me", wait_s=0):
            assert F.holder("S1")["here"] == "1"
    finally:
        p.kill()


def test_long_holder_is_refused_at_once(locks):
    p = holder_proc("S2", long=True)
    try:
        t0 = time.monotonic()
        with pytest.raises(F.Busy, match="long job"):
            F.take("S2", "me", wait_s=5)
        assert time.monotonic() - t0 < 1                      # never waited for
    finally:
        p.kill()
        p.wait(PROC_S)


def test_waiter_gets_the_unit_when_the_holder_ends(locks):
    p = holder_proc("S3", limit=5)
    threading.Timer(0.3, p.stdin.close).start()              # holder exits 0.3 s from now
    t0 = time.monotonic()
    with F.hold("S3", "me"):
        assert 0.2 < time.monotonic() - t0 < 5
    p.wait(PROC_S)
    kinds = [F.parse_event(ln)["kind"] for ln in F.events_path("S3").read_text().splitlines()]
    assert kinds == ["start", "wait", "start", "end"]          # holder start, our wait, our start / end (the killed-free holder wrote none)


def test_wait_is_bounded_by_the_holders_limit(locks):
    p = holder_proc("S4", limit=0.3)
    try:
        t0 = time.monotonic()
        with pytest.raises(F.Busy, match="its own limit 0.3 s"):
            F.take("S4", "me")
        assert time.monotonic() - t0 < 2
    finally:
        p.kill()
        p.wait(PROC_S)


def test_env_cap_zero_refuses_at_once(locks, monkeypatch):
    p = holder_proc("S5", limit=30)
    try:
        monkeypatch.setenv(F.WAIT_ENV, "0")
        with pytest.raises(F.Busy, match="capped at 0 s"):
            F.take("S5", "me")
    finally:
        p.kill()
        p.wait(PROC_S)


def test_child_inherits_and_keeps_the_unit_after_the_parent_dies(locks):
    """parent holds, child re-enters (env + inherited fd); parent killed -> the child still holds; child ends -> free"""
    child = f"import sys; sys.path.insert(0, {str(SCRIPTS)!r}); import unit_flock as F; F.take('S6', 'child', wait_s=0); print('child in', flush=True); import signal; signal.pause()"
    extra = (f"import subprocess; c = subprocess.Popen([sys.executable, '-c', {child!r}], stdout=subprocess.PIPE, "
             "stdin=subprocess.DEVNULL, text=True, pass_fds=F.pass_fds(), start_new_session=True); print(c.stdout.readline().strip(), c.pid, flush=True); sys.stdin.read()")
    p = holder_proc("S6", extra=extra)
    line = p.stdout.readline().split()
    assert line[:2] == ["child", "in"]
    cpid = int(line[2])
    try:
        os.kill(p.pid, signal.SIGKILL)
        p.wait(PROC_S)
        assert F.holder("S6") is not None                     # the child's inherited fd keeps the flock
        with pytest.raises(F.Busy, match="exited; a child it started holds the fd"):
            F.take("S6", "me", wait_s=0)
    finally:
        os.kill(cpid, signal.SIGKILL)
    t0 = time.monotonic()
    while F.holder("S6") is not None and time.monotonic() - t0 < PROC_S:
        time.sleep(0.02)                                      # the killed child is reaped by init; its fd closes then
    assert F.holder("S6") is None


def test_same_process_reentry_and_threads(locks):
    with F.hold("S7", "outer"):
        with F.hold("S7", "inner"):                           # same thread: depth 2
            pass
        assert F.holder("S7") is not None
        got = []
        t = threading.Thread(target=lambda: got.append(pytest.raises(F.Busy, F.take, "S7", "other", wait_s=0)))
        t.start()
        t.join(PROC_S)
        assert got                                            # another thread waits its turn (here: refused at once)
    assert F.holder("S7") is None


def test_multi_unit_sorted_order(locks):
    order = []
    real = F.take

    def spy(s, tool, **kw):
        order.append(s)
        return real(s, tool, **kw)
    F.take, saved = spy, F.take
    try:
        with F.hold_many(["U9", "U1", "U5"], "kvm"):
            assert sorted(F.held_serials()) == ["U1", "U5", "U9"]
    finally:
        F.take = saved
    assert order == ["U1", "U5", "U9"]
    assert F.held_serials() == []


def test_bus_note_and_serial_of_bus(locks):
    with F.hold("S8", "dev.py"):
        F.note_bus("S8", 7)
        assert F.serial_of_bus(7) == "S8" and F.serial_of_bus(8) is None
        assert ":7" in os.environ[F.ENV]
    assert F.serial_of_bus(7) is None and F.ENV not in os.environ


def test_event_line_round_trip(locks, monkeypatch):
    monkeypatch.setenv(F.SRC_ENV, "gui42")
    F.event("S9", "log", "INFO run: sync_log.py   5", tool="dev.py synclog")
    e = F.parse_event(F.events_path("S9").read_text())
    assert e["src"] == "gui42" and e["kind"] == "log" and e["tool"] == "dev.py_synclog" and e["text"] == "INFO run: sync_log.py 5"
