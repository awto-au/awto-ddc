"""#397: host displays woken before a unit job (host_dpms.wake_for via dev._unit); 'host display off' in failure lines.
Fake gdbus (subprocess.run) + fake sysfs (DRM dir); no session bus, no hardware."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import host_dpms as H

CONN = "card1-DP-3"


class FakeMutter:
    """gdbus Get / Set of PowerSaveMode; a Set 0 turns the connector's dpms On after `on_after` Get/Set calls"""

    def __init__(self, drm: Path, mode: int, on_after: int | None = 0):
        self.drm, self.mode, self.on_after, self.calls = drm, mode, on_after, []

    def __call__(self, argv, **_kw):
        self.calls.append(argv)
        if "org.freedesktop.DBus.Properties.Get" in argv:
            return subprocess.CompletedProcess(argv, 0, f"(<{self.mode}>,)\n", "")
        self.mode = int(argv[-1].split()[1].rstrip(">"))
        if self.mode == 0 and self.on_after is not None:
            (self.drm / CONN / "dpms").write_text("On\n")
        return subprocess.CompletedProcess(argv, 0, "()\n", "")

    def sets(self):
        return [a[-1] for a in self.calls if "org.freedesktop.DBus.Properties.Set" in a]


@pytest.fixture()
def host(tmp_path, monkeypatch):
    (tmp_path / CONN).mkdir()
    (tmp_path / CONN / "dpms").write_text("Off\n")
    monkeypatch.setattr(H, "DRM", tmp_path)
    monkeypatch.setattr(H, "TOKEN", tmp_path / "guard")
    monkeypatch.setattr(H, "log", lambda _m: None)
    monkeypatch.delenv("AWTO_NO_HW", raising=False)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/fake")

    def make(mode: int, on_after: int | None = 0) -> FakeMutter:
        fm = FakeMutter(tmp_path, mode, on_after)
        monkeypatch.setattr(H.subprocess, "run", fm)
        return fm
    return make


def test_no_session_bus_does_nothing(host, monkeypatch):
    fm = host(3)
    monkeypatch.setenv("AWTO_NO_HW", "1")
    assert H.wake_for(CONN) is None and fm.calls == []
    monkeypatch.delenv("AWTO_NO_HW")
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/nonexistent-runtime-dir")
    assert H.wake_for(CONN) is None and fm.calls == []


def test_on_already_no_set(host):
    fm = host(0)
    assert H.wake_for(CONN) is None and fm.sets() == []


def test_blanked_is_woken_and_waits_for_dpms_on(host):
    fm = host(3)
    msg = H.wake_for(CONN)
    assert fm.sets() == ["<int32 0>"]
    assert msg.startswith("woke the host displays (PowerSaveMode 3 -> 0)") and f"{CONN} dpms On after" in msg


def test_dpms_stays_off_expires_at_limit(host, monkeypatch):
    host(3, on_after=None)
    monkeypatch.setattr(H, "WAKE_LIMIT_S", 0.1)
    t0 = time.monotonic()
    msg = H.wake_for(CONN)
    assert time.monotonic() - t0 < 0.1 + 0.5
    assert "dpms is Off" in msg and "WAKE_LIMIT_S 0.1" in msg


def test_guarded_sleep_test_not_woken(host):
    fm = host(3)
    H.TOKEN.write_text(f"{time.time() + 60:.3f}\n")
    msg = H.wake_for(CONN)
    assert fm.sets() == [] and "test guard: not woken" in msg


def test_stale_guard_token_does_not_block(host):
    fm = host(3)
    H.TOKEN.write_text(f"{time.time() - 60:.3f}\n")
    H.wake_for(CONN)
    assert fm.sets() == ["<int32 0>"]


@pytest.mark.parametrize("out,want", [("(<3>,)\n", 3), ("(<int32 0>,)\n", 0), ("", None)])
def test_get_mode_parse(monkeypatch, out, want):
    monkeypatch.setattr(H.subprocess, "run", lambda argv, **_k: subprocess.CompletedProcess(argv, 0 if out else 1, out, "err"))
    monkeypatch.setattr(H, "log", lambda _m: None)
    assert H.get_mode() == want


def test_off_reason(host):
    host(3)
    r = H.off_reason(CONN)
    assert r.startswith(f"host display off ({CONN} dpms Off, Mutter PowerSaveMode 3)")
    (H.DRM / CONN / "dpms").write_text("On\n")
    assert H.off_reason(CONN) is None
    assert H.off_reason("card9-none") is None


@pytest.fixture()
def dev():
    spec = importlib.util.spec_from_file_location("dev_wake_test", REPO / "dev.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["dev_wake_test"] = m
    spec.loader.exec_module(m)
    yield m
    sys.modules.pop("dev_wake_test", None)


def test_dev_unit_wakes_its_connector(dev, monkeypatch):
    seen, logged = [], []
    monkeypatch.setattr(H, "wake_for", lambda c: seen.append(c) or f"woke the host displays (PowerSaveMode 3 -> 0): {c} dpms On after 900 ms")
    monkeypatch.setattr(dev, "log", lambda m, level="INFO": logged.append((level, m)))
    _n, u = dev._unit(["--unit", dev._default_unit()])
    assert seen == [u["connector"]] and logged[0][0] == "INFO" and "woke the host displays" in logged[0][1]


def test_dev_unit_working_screen_refused_before_wake(dev, monkeypatch):
    seen = []
    monkeypatch.setattr(H, "wake_for", lambda c: seen.append(c))
    off = next((k for k, v in dev._units().items() if not v.get("test")), None)
    if off is None:
        pytest.skip("no working screen in devices.json")
    with pytest.raises(SystemExit, match="working screen"):
        dev._unit(["--unit", off])
    assert seen == []


def test_dev_host_off_hint(dev, monkeypatch):
    monkeypatch.setattr(H, "off_reason", lambda c: f"host display off ({c} dpms Off)")
    u = {"connector": CONN}
    assert dev._host_off(u) == f"; host display off ({CONN} dpms Off)"
    monkeypatch.setattr(H, "off_reason", lambda c: None)
    assert dev._host_off(u) == ""
