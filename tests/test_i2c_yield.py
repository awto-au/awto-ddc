"""#406: pause after every message on NVIDIA adapters only (i2cbus.Bus), env override. Fake fd/ioctl/sleep, no hardware."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import i2cbus


class FakeFcntl:
    def __init__(self):
        self.calls = []

    def ioctl(self, fd, req, arg=0):
        self.calls.append((req, arg.nmsgs if hasattr(arg, "nmsgs") else arg))


@pytest.fixture
def bus_for(monkeypatch):
    def make(name, env=None):
        fake, sleeps = FakeFcntl(), []
        monkeypatch.delenv(i2cbus.NO_HW_ENV, raising=False)
        monkeypatch.delenv(i2cbus.YIELD_ENV, raising=False)
        if env is not None:
            monkeypatch.setenv(i2cbus.YIELD_ENV, env)
        monkeypatch.setattr(i2cbus.os, "open", lambda *a, **k: 99)
        monkeypatch.setattr(i2cbus, "adapter_name", lambda bus: name)
        monkeypatch.setattr(i2cbus, "fcntl", fake)
        monkeypatch.setattr(i2cbus.time, "sleep", sleeps.append)
        return i2cbus.Bus(7), fake, sleeps
    return make


OPS = [bytes([0x64, 1, 2]), bytes([0x70]) + bytes(8), 4]


def test_nvidia_pauses_after_every_message(bus_for):
    b, fake, sleeps = bus_for("NVIDIA i2c adapter 6 at 1:00.0")
    b.ops(0x50, OPS)
    assert [n for _, n in fake.calls] == [1, 1, 1]          # one ioctl per message
    assert sleeps == [i2cbus.NVIDIA_YIELD_MS / 1000] * 3


def test_other_adapters_unchanged(bus_for):
    for name in ("i915 gmbus dpb", "AUX B/DDI B/PHY B", ""):
        b, fake, sleeps = bus_for(name)
        b.ops(0x50, OPS)
        assert [n for _, n in fake.calls] == [3] and sleeps == []


def test_env_override(bus_for):
    b, fake, sleeps = bus_for("NVIDIA i2c adapter 6 at 1:00.0", env="0")
    b.ops(0x50, OPS)
    assert [n for _, n in fake.calls] == [3] and sleeps == []
    b, fake, sleeps = bus_for("i915 gmbus dpb", env="1.5")
    b.ops(0x50, OPS[:1])
    assert sleeps == [0.0015]
