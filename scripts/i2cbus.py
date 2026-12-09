#!/usr/bin/env python3
"""The ONLY code that opens /dev/i2c-N (awto-ddc#48). tests/test_i2c_single_layer.py fails otherwise.

Layers: Bus (open, I2C_RDWR, raw read/write, retries/timeout ioctls, protocol-decoder taps) ->
        helpers (edid_serial, require_unit, gmbus_nudge, bus listing) -> fast_bus (1 MHz around ISP flashing only).
Everything else (rtd_isp_probe.Isp, rtd_i2c_bridge.Real, rtd_osd, ...) goes through Bus.
Direct script runs print dev_hint(); ./dev.py <command> is the entry point (unit -> bus by EDID serial, rate, logs).
"""
from __future__ import annotations

import ctypes
import fcntl
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rtd_proto
from _repo import ROOT  # also re-exported: i2cbus.ROOT

I2C_RETRIES, I2C_TIMEOUT, I2C_SLAVE, I2C_RDWR = 0x0701, 0x0702, 0x0703, 0x0707   # linux/i2c-dev.h
I2C_SMBUS = 0x0720
I2C_M_RD = 1
NVIDIA_ADAPTER_PREFIX = "NVIDIA i2c adapter"
YIELD_ENV = "AWTO_I2C_YIELD_MS"       # override in ms for bench runs; 0 = off
# NVIDIA RM takes the API + GPU locks per message; back-to-back messages starve gnome-shell (desktop/mouse freeze, awto-ddc#406).
# Pause after every message lets the waiting compositor take the locks. Value: measurement in #406. Other adapters: none.
NVIDIA_YIELD_MS = 20.0
_yield_logged: set[int] = set()
I2C_RETRIES_DEFAULT = 1     # i915 gmbus sets adapter.retries = 1 (intel_gmbus.c); restored after a page


class Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16),
                ("len", ctypes.c_uint16), ("buf", ctypes.c_void_p)]


class SmbusArg(ctypes.Structure):
    _fields_ = [("rw", ctypes.c_uint8), ("cmd", ctypes.c_uint8), ("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


class RdWr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.c_void_p), ("nmsgs", ctypes.c_uint32)]


def run_ops(xfer, addr: int, ops) -> list[bytes]:
    """Build Msg structs for ops (bytes = write msg, int n = read msg, (addr, op) = op to another address),
    call xfer(msgs), return the read buffers. xfer is a parameter so a fake bus (tests) can sit below it."""
    keep, msgs, reads = [], [], []
    for op in ops:
        a = addr
        if isinstance(op, tuple):
            a, op = op
        if isinstance(op, int):
            b = ctypes.create_string_buffer(op)
            msgs.append(Msg(a, I2C_M_RD, op, ctypes.addressof(b)))
            reads.append(b)
        else:
            b = ctypes.create_string_buffer(bytes(op), len(op))
            msgs.append(Msg(a, 0, len(op), ctypes.addressof(b)))
        keep.append(b)
    xfer(msgs)
    return [b.raw for b in reads]


def dev_hint(cmd: str, script: str) -> None:
    """One-line pointer printed when a script is run directly (it still works); silent under dev.py."""
    if os.environ.get("AWTO_VIA_DEV"):
        return
    print(f"note: ./dev.py {cmd} is the entry point (unit/EDID guard, bus rate, logs); running {script} directly",
          file=sys.stderr)


NO_HW_ENV = "AWTO_NO_HW"       # set by tests/conftest.py unless --hw: `./dev.py test` never reaches a unit (#358)


class NoHardware(RuntimeError):
    """not an OSError: a NAK-tolerant caller must not read it as 'no answer' and go on"""


class Bus:
    """One open /dev/i2c-N. Every transfer is shown to the rtd_proto taps (decoded + raw logs)."""

    def __init__(self, bus: int):
        self.bus = bus
        self.fd = None
        if os.environ.get(NO_HW_ENV) == "1":
            raise NoHardware(f"/dev/i2c-{bus}: {NO_HW_ENV}=1 (test run without --hw): no bus opened")
        self.fd = os.open(f"/dev/i2c-{bus}", os.O_RDWR)
        self.yield_s = yield_seconds(adapter_name(bus))
        if bus not in _yield_logged:
            _yield_logged.add(bus)
            print(f"i2cbus: bus {bus} ({adapter_name(bus)!r}): pause after every message {self.yield_s * 1000:g} ms (#406)",
                  file=sys.stderr, flush=True)

    def _yield(self) -> None:
        if self.yield_s:
            os.sched_yield()              # hand the CPU to a runnable compositor thread first
            time.sleep(self.yield_s)      # lets a compositor waiting on the RM locks run; length = NVIDIA_YIELD_MS

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # -- ioctl knobs ------------------------------------------------------------------------------------
    def set_retries(self, n: int) -> None:
        fcntl.ioctl(self.fd, I2C_RETRIES, n)          # adapter-wide, not per fd

    def set_timeout_ms(self, ms: int) -> None:
        fcntl.ioctl(self.fd, I2C_TIMEOUT, max(1, ms // 10))   # kernel unit is 10 ms

    # -- transfers ----------------------------------------------------------------------------------------
    def xfer(self, msgs) -> None:
        """One I2C_RDWR over Msg structs. Raises OSError (ENXIO = NAK, EAGAIN = GMBUS timeout, ETIMEDOUT)."""
        if self.yield_s:                  # one ioctl per message (the NVIDIA driver runs them one by one anyway), pause after each
            for m in msgs:
                arr = (Msg * 1)(m)
                try:
                    fcntl.ioctl(self.fd, I2C_RDWR, RdWr(ctypes.addressof(arr), 1))
                finally:
                    self._yield()
            return
        arr = (Msg * len(msgs))(*msgs)
        fcntl.ioctl(self.fd, I2C_RDWR, RdWr(ctypes.addressof(arr), len(msgs)))

    def ops(self, addr: int, ops) -> list[bytes]:
        """One I2C_RDWR to 7-bit addr: ops = bytes (write msg) | int n (read msg). Returns the read buffers."""
        return run_ops(self.xfer, addr, ops)

    def read(self, addr: int, reg: int, n: int) -> bytes:
        """Write [reg], repeated start, read n. Traced; OSError re-raised after the tap saw it."""
        try:
            data = self.ops(addr, [bytes([reg]), n])[0]
        except OSError as e:
            rtd_proto.trace(addr, "r", reg, None, n, str(e))
            raise
        rtd_proto.trace(addr, "r", reg, data, n)
        return data

    def write(self, addr: int, reg: int, data: bytes) -> None:
        """Write [reg] + data in one message. Traced; OSError re-raised after the tap saw it."""
        data = bytes(data)
        try:
            self.ops(addr, [bytes([reg]) + data])
        except OSError as e:
            rtd_proto.trace(addr, "w", reg, data, 0, str(e))
            raise
        rtd_proto.trace(addr, "w", reg, data)

    def raw_read(self, addr: int, n: int) -> bytes:
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)
        try:
            return os.read(self.fd, n)
        finally:
            self._yield()

    def raw_write(self, addr: int, data: bytes) -> None:
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)
        try:
            os.write(self.fd, data)
        finally:
            self._yield()

    def smbus_read(self, addr: int, size: int, cmd: int, n: int = 0) -> bytes:
        """I2C_SMBUS read (ioctl 0x0720): size 2 = byte data, 3 = word, 5 = block, 8 = I2C block of n. Index write + repeated
        start inside the adapter (NVIDIA RM does this itself; its I2C_RDWR sends a STOP between messages). Returns the data buf."""
        buf = ctypes.create_string_buffer(34)
        if size == 8:
            buf[0] = bytes([n])
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)
        arg = SmbusArg(1, cmd, size, ctypes.addressof(buf))
        try:
            fcntl.ioctl(self.fd, I2C_SMBUS, arg)
        finally:
            self._yield()
        return buf.raw[1:1 + n] if size == 8 else buf.raw

    def probe(self, addr: int) -> bool:
        """Does addr ACK a 1-byte read (no write)."""
        try:
            self.raw_read(addr, 1)
            return True
        except OSError:
            return False


# ---- helpers ------------------------------------------------------------------------------------------------
def list_buses(display_only: bool = False) -> list[int]:
    """Bus numbers present; display_only = i915 gmbus / NVIDIA / DP AUX adapters (where monitors hang)."""
    out = []
    for d in Path("/sys/class/i2c-dev").iterdir():
        if display_only and not any(k in (d / "name").read_text() for k in ("i915 gmbus", "NVIDIA", "AUX", "AMDGPU DM")):
            continue
        out.append(int(d.name.split("-")[1]))
    return sorted(out)


def yield_seconds(name: str) -> float:
    """Pause after every message: AWTO_I2C_YIELD_MS if set, else NVIDIA_YIELD_MS on NVIDIA adapters, else 0."""
    env = os.environ.get(YIELD_ENV)
    if env is not None:
        return max(0.0, float(env)) / 1000
    return NVIDIA_YIELD_MS / 1000 if name.startswith(NVIDIA_ADAPTER_PREFIX) else 0.0


def adapter_name(bus: int) -> str:
    try:
        return Path(f"/sys/class/i2c-dev/i2c-{bus}/name").read_text().strip()
    except OSError:
        return ""


# Nominal time of one I2C message per adapter family, pause not included (values + sources: docs/monitor-gui.md "Job limits").
# Unknown adapter: the slowest known (NVIDIA), so a limit is never short on a new bus.
NOMINAL_MSG_S = {"nvidia": 0.025, "i915": 0.0005, "amdgpu": 0.0038, "amdgpu-ddc": 0.0005}


def adapter_family(name: str) -> str:
    """'nvidia' | 'i915' (gmbus DDC or DP AUX) | 'amdgpu' (DM DP AUX) | 'amdgpu-ddc' (DM HW I2C, HDMI DDC) | 'unknown',
    from an adapter name."""
    if name.startswith(NVIDIA_ADAPTER_PREFIX):
        return "nvidia"
    if name.startswith(("i915 gmbus", "AUX ")):
        return "i915"
    if name.startswith("AMDGPU DM aux"):
        return "amdgpu"
    if name.startswith("AMDGPU DM i2c hw bus"):
        return "amdgpu-ddc"
    return "unknown"


def msg_cost_s(bus: int | str) -> float:
    """Host time of one I2C message on `bus` (number, or an adapter name): nominal message time + the pause after it (#406)"""
    name = bus if isinstance(bus, str) else adapter_name(bus)
    return NOMINAL_MSG_S.get(adapter_family(name), NOMINAL_MSG_S["nvidia"]) + yield_seconds(name)


def connector_bus(conn: str, drm: Path = Path("/sys/class/drm")) -> int | None:
    """A DRM connector's own I2C bus from sysfs: its DP AUX adapter (i2c-N child of a drm_dp_aux connector), else its ddc link.
    amdgpu DP links ddc to a hw i2c bus that does not reach the sink; the AUX child does (unit 3 on card1-DP-4, #420)."""
    if not conn:
        return None
    for c in sorted((drm / conn).glob("i2c-*")):
        if c.name[4:].isdigit():
            return int(c.name[4:])
    link = (drm / conn / "ddc").resolve()
    return int(link.name.split("-")[1]) if link.name.startswith("i2c-") else None


def connector_adapter(conn: str, drm: Path = Path("/sys/class/drm")) -> str:
    """Adapter name a DRM connector's I2C runs on, from sysfs only (no bus traffic): connector_bus, else by the card's driver
    (NVIDIA has no link; i915 DP without a link is AUX). '' = not known."""
    if not conn:
        return ""
    if (b := connector_bus(conn, drm)) is not None:
        return adapter_name(b)
    drv = (drm / conn.split("-", 1)[0] / "device" / "driver").resolve().name
    if drv == "nvidia":
        return NVIDIA_ADAPTER_PREFIX
    if drv == "i915":
        return "AUX " + conn if "-DP-" in conn else "i915 gmbus"
    return ""


def poll_limit_s(window_s: float, poll_msgs: int, bus: int | str) -> float:
    """limit of a firmware window watched by polls: the window (already x1.25) + one poll's messages, so a poll still starts
    after the window ends (an NVIDIA poll of 8 messages is ~0.36 s, longer than most windows, #404)"""
    return window_s + poll_msgs * msg_cost_s(bus)


def unit_msg_cost_s(u: dict) -> float:
    """msg_cost_s of a devices.json unit before its bus is known (job limits are set before the job finds the bus)"""
    return msg_cost_s(connector_adapter(str(u.get("_conn") or u.get("connector") or "")))


BUS_KINDS = ("ddc", "dp-aux")


def bus_kind(bus: int, hint: str | None = None) -> str:
    """'ddc' (HDMI/DVI DDC wires) / 'dp-aux' (I2C over DP AUX) / 'unknown'. Decides the safe flash write mode (#177).
    - Adapter name decides where it can: 'i915 gmbus *' = DDC, 'AUX *' = DP AUX; else a DRM connector's ddc link.
    - NVIDIA names DP and HDMI alike ('NVIDIA i2c adapter N') and has no ddc link: `hint` (devices.json bus_kind)."""
    n = adapter_name(bus)
    if n.startswith("i915 gmbus"):
        return "ddc"
    if n.startswith(("AUX ", "AMDGPU DM aux")):
        return "dp-aux"
    for c in Path("/sys/class/drm").glob("card*-*"):
        link = c / "ddc"
        if link.exists() and link.resolve().name == f"i2c-{bus}":
            return "dp-aux" if c.name.split("-", 1)[1].startswith(("DP-", "eDP-")) else "ddc"
    return hint if hint in BUS_KINDS else "unknown"


def parse_edid_serial(e: bytes) -> str | None:
    for i in range(54, 126, 18):
        if e[i:i + 3] == b"\0\0\0" and e[i + 3] == 0xFF:
            return e[i + 5:i + 18].split(b"\n")[0].decode("latin-1").strip()
    return None


def edid_serial(bus: int) -> str | None:
    """Text serial (descriptor 0xFF) of the EDID block 0 at 0x50, or None (no EDID / not readable / bus missing)."""
    try:
        b = Bus(bus)
    except OSError:
        return None
    try:
        b.raw_write(0x50, b"\x00")
        e = b.raw_read(0x50, 128)
        rtd_proto.trace(0x50, "w", 0, b"")
        rtd_proto.trace(0x50, "r", 0, e, 128)
    except OSError as ex:
        rtd_proto.trace(0x50, "r", 0, None, 128, str(ex))
        return None
    finally:
        b.close()
    return parse_edid_serial(e)


def reference_serials() -> set[str]:
    """EDID serials of the reference monitors (devices.json `reference`): never flashed, ISP'd, debug-linked or tested"""
    try:
        refs = json.loads((ROOT / "scripts" / "devices.json").read_text()).get("reference", {})
    except (OSError, ValueError):
        return set()
    return {r["serial"] for r in refs.values() if r.get("serial")}


def require_unit(bus: int, serial: str, identity: str | None = None) -> str | None:
    """Unit guard: the EDID serial on `bus` must equal `serial` (a recabled unit once took a flash meant for another).
    EDID silent (MCU halted in ISP) is accepted only with identity='<how the caller proved the bus>'.
    Returns the serial read; SystemExit on mismatch."""
    s = edid_serial(bus)
    if s is not None and s in reference_serials():
        raise SystemExit(f"bus {bus}: EDID serial {s!r} is a reference monitor (devices.json `reference`, #390): "
                         "no unit tool touches it; refusing")
    if s != serial and not (s is None and identity):
        raise SystemExit(f"bus {bus}: EDID serial {s!r} != {serial!r}; refusing"
                         + (" (EDID silent: pass --identity '<how proven>')" if s is None else ""))
    return s


NUDGE_ADDR = 0x08          # reserved I2C address: nothing answers, so the transfer NAKs
NUDGE_COUNT = 20           # one NAK did not take on 2026-11-06; 20 did (#26)


def gmbus_nudge(bus: int) -> None:
    """i915 falls back to bit-banging after a GMBUS timeout and returns to GMBUS only after a bit-banged
    transfer fails: NAK a few transfers to an empty address (#26: 25 s -> 2.5 s per sector)."""
    with Bus(bus) as b:
        for _ in range(NUDGE_COUNT):
            b.probe(NUDGE_ADDR)


# ---- bus rate (kernel modules: tools/gmbus_rate i915 #12, tools/amdgpu_ddc_rate amdgpu #433) -------------------
# Fast ISP clock per DDC controller family; rated max | allowed | run | why: docs/flash-burst.md "Bus rate".
FAST_KHZ = {"i915": 1000, "amdgpu": 800}
RATE_PARAM = Path("/sys/module/gmbus_rate/parameters/reg0")
AMD_RATE_PARAM = Path("/sys/module/amdgpu_ddc_rate/parameters/rate")
RATE_KHZ = {0: 100, 1: 50, 2: 100, 3: 1000}      # GMBUS0 bits 10:8; code 2 ("400 kHz") measured at 100 kHz on UHD 770
RATE_SCRIPT = {"i915": "gmbus_rate.py", "amdgpu": "amdgpu_ddc_rate.py"}
OPT_IN = {"amdgpu"}     # Dan 2026-12-09 (#433): off unless asked (dev.py flash --fast-ddc); unit 2 lockup during the first 800 kHz flash
# gmbus_rate.py / amdgpu_ddc_rate.py: make <= 60 s cold, sudo steps <= 10 s each; stall backstop 3x measured (load ~1 s warm).
T_LOAD, T_UNLOAD = 90, 20


def adapter_driver(bus: int) -> str:
    """Kernel driver of the device that registered i2c-N ('i915', 'amdgpu', 'nvidia', ...); '' if none."""
    d = Path(f"/sys/class/i2c-dev/i2c-{bus}/device/../driver")
    return d.resolve().name if d.exists() else ""


def ddc_rate_family(bus: int) -> str | None:
    """'i915' (GMBUS) / 'amdgpu' (DM HW I2C engine): a DDC controller whose clock a module can raise; else None
    (NVIDIA, DP AUX: no I2C clock of their own)."""
    name, drv = adapter_name(bus), adapter_driver(bus)
    if drv == "i915" and name.startswith("i915 gmbus"):
        return "i915"
    if drv == "amdgpu" and name.startswith("AMDGPU DM i2c hw bus"):
        return "amdgpu"
    return None


def rate_khz() -> int:
    """Live DDC clock of a raised bus (either module): 100 when neither module is loaded (driver default)."""
    try:
        return RATE_KHZ.get((int(RATE_PARAM.read_text().strip(), 16) >> 8) & 7, 100)
    except (OSError, ValueError):
        pass
    try:
        return int(AMD_RATE_PARAM.read_text().strip())
    except (OSError, ValueError):
        return 100


def _rate_tool(fam: str, *args, timeout) -> int:
    cmd = [sys.executable, str(Path(__file__).resolve().parent / RATE_SCRIPT[fam]), *map(str, args)]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False).returncode
    except subprocess.TimeoutExpired:
        print(f"{RATE_SCRIPT[fam]} {' '.join(map(str, args))}: timeout {timeout}s", file=sys.stderr)
        return 124


def reset_rate() -> bool:
    """Back to the 100 kHz default (unload a module a crashed session left). True if one was loaded."""
    left = [f for f, p in (("i915", RATE_PARAM), ("amdgpu", AMD_RATE_PARAM)) if p.exists()]
    for f in left:
        _rate_tool(f, "unload", timeout=T_UNLOAD)
    return bool(left)


@contextmanager
def fast_bus(bus: int, khz: int | None = None, opt_in: bool = False):
    """Fast DDC clock (FAST_KHZ of the bus's driver) around ISP flashing (slave 0x4A) only; unloaded in finally.
    Yields the rate in effect. Debug slave 0x35 stays at 100 kHz (#12), so diag/OSD/EDID/DDC run unraised.
    No raisable DDC controller (NVIDIA, DP AUX), an OPT_IN family without opt_in, or load refused (sudo): yields 100."""
    fam = ddc_rate_family(bus)
    if fam is None or (fam in OPT_IN and not opt_in):
        yield 100
        return
    khz = khz or FAST_KHZ[fam]
    try:
        rc = _rate_tool(fam, "load", khz, "--adapter", bus, timeout=T_LOAD)
        got = rate_khz()
        if rc or got != khz:
            print(f"fast_bus: load rc={rc} rate={got} kHz (wanted {khz}); continuing at {got} kHz", file=sys.stderr)
        yield got
    finally:
        _rate_tool(fam, "unload", timeout=T_UNLOAD)


if __name__ == "__main__":
    dev_hint("<command>", "i2cbus.py")
    print(f"buses: {list_buses()}  display: {list_buses(True)}  rate: {rate_khz()} kHz")
