#!/usr/bin/env python3
"""Build/load/unload tools/amdgpu_ddc_rate (amdgpu DM HW I2C = HDMI DDC clock, #433).

usage: amdgpu_ddc_rate.py build | load <kHz> --adapter N | unload | status
  load: rmmod any previous instance, insmod with adapter/rate. Needs `sudo -n`; if refused it stops.
  status: rate / link / commands rewritten from /sys/module/amdgpu_ddc_rate/parameters.
Log: ./tmp/logs/amdgpu_ddc_rate.log. Repo root: $AWTO_DDC_REPO -> git -> file-relative.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

from _log import log_line as _log_line
from _repo import repo_root
from gmbus_rate import vermagic_release

ROOT = repo_root()
NAME = "amdgpu_ddc_rate"
SRC = ROOT / "tools" / NAME
KO = SRC / f"{NAME}.ko"
PARAMS = Path(f"/sys/module/{NAME}/parameters")
LOG = ROOT / "tmp" / "logs" / f"{NAME}.log"
KHZ_MIN, KHZ_MAX = 10, 5000          # module's accepted range
# Stall guard as gmbus_rate.py: make ~5 s cold, each sudo step well under 1 s.
T_MAKE, T_SUDO = 60, 10


def log(msg):
    _log_line(msg, LOG)


def run(cmd, timeout):
    log("$ " + " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)  # rc ignored: callers read it from the returned result
    for l in (r.stdout + r.stderr).splitlines():
        log("  " + l)
    return r


def sudo(cmd):
    r = run(["sudo", "-n"] + cmd, T_SUDO)
    if r.returncode != 0 and "password" in (r.stderr or "").lower():
        log("sudo -n refused: STOP")
        sys.exit(2)
    return r


def ensure_built() -> int:
    """Build for the running kernel unless the .ko already matches it (vermagic); 0 = ready."""
    if KO.exists():
        r = subprocess.run(["modinfo", "-F", "vermagic", str(KO)], capture_output=True, text=True, timeout=T_SUDO, check=False)
        if r.returncode == 0 and vermagic_release(r.stdout) == os.uname().release:
            return 0
        run(["make", "-C", str(SRC), "clean"], T_MAKE)
    log(f"module missing or built for another kernel (running {os.uname().release}): building")
    return run(["make", "-C", str(SRC)], T_MAKE).returncode


def param(name: str) -> str:
    return (PARAMS / name).read_text().strip()


def status() -> int | None:
    """Live rate in kHz, None when the module is not loaded (amdgpu default 100 kHz)."""
    if not PARAMS.exists():
        log("status: module not loaded (100 kHz, amdgpu_dm default)")
        return None
    log(f"status: rate {param('rate')} kHz on i2c-{param('adapter')} (link {param('link')}), "
        f"{param('hits')} commands rewritten, {param('skips')} skipped")
    return int(param("rate"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "load", "unload", "status"])
    ap.add_argument("khz", nargs="?", type=int)
    ap.add_argument("--adapter", type=int)
    a = ap.parse_args()
    if a.cmd == "build":
        sys.exit(ensure_built())
    if a.cmd == "status":
        status()
    elif a.cmd == "unload":
        if PARAMS.exists():
            sudo(["rmmod", NAME])
        status()
    else:
        if a.khz is None or not KHZ_MIN <= a.khz <= KHZ_MAX or a.adapter is None:
            sys.exit(f"load needs <kHz> in {KHZ_MIN}..{KHZ_MAX} and --adapter N")
        if ensure_built():
            sys.exit(1)
        if PARAMS.exists():
            sudo(["rmmod", NAME])
        r = sudo(["insmod", str(KO), f"adapter={a.adapter}", f"rate={a.khz}"])
        status()
        sys.exit(r.returncode)


if __name__ == "__main__":
    main()
