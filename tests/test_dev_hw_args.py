"""dev.py hardware commands refuse bad arguments BEFORE touching a bus (#48). No hardware: every case exits at validation.
A valid unit command runs in dev.py itself under the unit flock (#376); conftest.py gives this run its own lock dir (#358)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

DEV = Path(__file__).resolve().parents[1] / "dev.py"
sys.path.insert(0, str(DEV.parent / "scripts"))
import i2cbus
import unit_flock

pytestmark = pytest.mark.skipif(os.environ.get("AWTO_NO_HW") != "1", reason="needs the no-hardware run (conftest.py, not --hw)")
DEV_LIMIT_S = 30    # one dev.py run that stops at validation (~0.3 s); 30 s = hung


def dev(*args):
    return subprocess.run([sys.executable, str(DEV), *args, "--unit", "3"], capture_output=True, text=True, timeout=DEV_LIMIT_S, check=False)


@pytest.mark.parametrize("args", [
    ["osd", "--bogus"], ["osd"], ["osd", "nosuchaction"],
    ["poke", "zz"], ["poke"], ["poke", "--nope", "FE34=1"],
    ["dump", "--pages"], ["dump", "extra"],
    ["dbg-write", "1234"], ["dbg-read", "--nope"], ["dbg-read"],
    ["ddc", "get"], ["ddc", "bogus"],
])
def test_refused_before_hardware(args):
    r = dev(*args)
    assert r.returncode != 0
    assert "nothing done" in r.stderr + r.stdout


def test_unit_command_runs_direct_under_the_flock():
    """a valid ddc read runs in dev.py (no GUI app), takes the unit flock in this run's lock dir, reaches no bus (NoHardware)
    and leaves its start / end lines in the unit's event file"""
    serial = "AWT26110003"
    ev = Path(os.environ["AWTO_LOCK_DIR"]) / f"{serial}.events"
    n0 = len(ev.read_text().splitlines()) if ev.exists() else 0
    r = dev("ddc", "get", "0x10")
    assert r.returncode != 0 and "AWTO_NO_HW=1" in r.stdout + r.stderr, r.stdout + r.stderr
    kinds = [unit_flock.parse_event(ln)["kind"] for ln in ev.read_text().splitlines()[n0:]]
    assert kinds[0] == "start" and kinds[-1] == "end", kinds
    assert unit_flock.holder(serial) is None


def test_unit_command_refused_while_another_tool_flashes(monkeypatch):
    """a long holder (a flash) in another process: dev.py refuses at once, naming it; nothing of dev.py's in the event file"""
    monkeypatch.delenv(unit_flock.ENV, raising=False)
    serial = "AWT26110003"
    with unit_flock.hold(serial, "dev.py-flash", cmd="dev.py flash --unit 3", long=True):
        os.environ.pop(unit_flock.ENV, None)                    # the dev.py below is not our child in the flock's sense
        r = dev("ddc", "get", "0x10")
    out = r.stdout + r.stderr
    assert r.returncode != 0 and "long job" in out and f"pid {os.getpid()}" in out and "dev.py flash --unit 3" in out, out


def test_bus_open_refused():
    with pytest.raises(i2cbus.NoHardware):
        i2cbus.Bus(11)


@pytest.mark.parametrize("args", [["scdc", "--help"], ["bench", "--help"], ["identify", "--help"], ["ddc", "list", "--help"],
                                  ["build", "--help"], ["flash", "-h"]])
def test_help_prints_usage_and_runs_nothing(args):
    """#72: --help is intercepted in main(): usage, exit 0, handler never called (build --help used to build)."""
    r = dev(*args)
    assert r.returncode == 0
    assert r.stdout.startswith(f"./dev.py {args[0]}") and "run:" not in r.stdout + r.stderr


def test_video_flash_changed_from_missing_file_is_a_clean_error():
    """#483: a missing --changed-from file stops before any host / unit action, no traceback, and names the flash record's image"""
    r = dev("video-flash", "image", "--image", "/nonexistent/new.bin", "--changed-from", "/nonexistent/old.bin")
    assert r.returncode != 0
    assert "Traceback" not in r.stderr + r.stdout
    assert "--changed-from /nonexistent/old.bin not found; nothing sent" in r.stderr + r.stdout
