"""#434 / #437: video install bookkeeping in dev.py: no-change installs, records, a failed run 2 (mixed + resume), the resumed last run,
the shared flash-state manifest, the ACTIVE wait before the arm. No hardware."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
U = {"serial": "AWT26110001", "gdctl": "HDMI-2", "test": True}


@pytest.fixture()
def dev(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("dev_vf_under_test", REPO / "dev.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["dev_vf_under_test"] = m
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "REPO", tmp_path)
    (tmp_path / "tmp/logs").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(m, "_dbg_py", lambda *a, **k: calls.append(("dbg", a)) or 0)
    monkeypatch.setattr(m, "_video_manifest_isp", lambda *a: calls.append(("isp", a)) or 0)
    monkeypatch.setattr(m, "_video_record", lambda *a: calls.append(("record", a)) or 0)
    monkeypatch.setattr(m, "_flash_prepare", lambda *a: calls.append(("prepare", a)) or True)
    monkeypatch.setattr(m, "_host_off", lambda u: "")
    monkeypatch.setattr(m, "_live_bus", lambda u: "17")
    monkeypatch.setattr(m, "_fwmap", lambda u, given: Path("x.map"))
    m.calls = calls
    return m


def _res(tmp_path, **kw):
    (tmp_path / "tmp/logs/video_flash_image.json").write_text(json.dumps(kw))


def test_nochange_runs_and_done(dev, tmp_path):
    new = tmp_path / "n.bin"
    new.write_bytes(b"\0" * 16)
    new.with_suffix(".map").write_text("")
    for runs in (0, []):                                  # [] = the writer before #434
        _res(tmp_path, image=str(new), runs=runs, nochange=True)
        assert dev._video_install_runs("1", U, "17", [], [], ["image", "--image", str(new)], new, new) == 0
    assert dev._video_install_done(U, "1", new) == 0
    assert not [c for c in dev.calls if c[0] in ("isp", "record")]


def test_identical_images_send_nothing(dev, tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"\x11" * 64)
    b.write_bytes(b"\x11" * 64)
    assert dev._video_flash_run("1", U, ["image", "--image", str(a), "--changed-from", str(b)], False) == 0
    assert dev.calls == []


def test_whole_run_recorded(dev, tmp_path):
    a = tmp_path / "a.bin"
    a.write_bytes(b"\x11" * 64)
    _res(tmp_path, image=str(a), runs=2, manifest=False, result={})
    assert dev._video_flash_run("1", U, ["image", "--image", str(a), "--map", "x.map"], False) == 0
    kinds = [c[0] for c in dev.calls]
    assert kinds[0] == "prepare" and "dbg" in kinds and "isp" in kinds


def _runs_dbg(dev, tmp_path, rcs: dict):
    """_dbg_py stand-in: run k writes the writer's result json (2 runs) and returns rcs[k]."""
    def f(*a, **k):
        run = int(a[a.index("--run") + 1])
        _res(tmp_path, image="n.bin", run=run, runs=2, copy="ab"[run - 1], manifest=False, result={})
        dev.calls.append(("dbg", a))
        return rcs[run]
    return f


def test_failed_run2_marks_mixed_with_resume(dev, tmp_path, monkeypatch):
    new, old = tmp_path / "n.bin", tmp_path / "o.bin"
    new.write_bytes(b"\x22" * 64)
    old.write_bytes(b"\x11" * 64)
    new.with_suffix(".map").write_text("")
    reg = []
    monkeypatch.setattr(dev, "_dbg_py", _runs_dbg(dev, tmp_path, {1: 0, 2: 3}))
    monkeypatch.setattr(dev.flash_registry, "invalidate", lambda *a: reg.append(("invalidate", a)))
    monkeypatch.setattr(dev.flash_registry, "update", lambda s, **kv: reg.append(("update", kv)))
    monkeypatch.setattr(dev, "_video_run_retry", lambda *a: False)         # no auto-repeat: the resume command is the way on
    rc = dev._video_flash_run("3", U, ["image", "--image", str(new), "--changed-from", str(old), "--map", "x.map"], False)
    assert rc == 3
    assert [c[0] for c in dev.calls] == ["prepare", "dbg", "dbg"]          # no record, no manifest step
    run2 = dev.calls[2][1]
    assert run2[run2.index("--map") + 1] == str(new.with_suffix(".map"))   # run 2 polls with NEW's map
    assert reg[0][0] == "invalidate" and reg[0][1][1] == new
    cmd = reg[1][1]["resume"]
    assert f"--image {new}" in cmd and f"--changed-from {old}" in cmd and cmd.endswith("--run 2") and f"--map {new.with_suffix('.map')}" in cmd


def test_failed_run2_repeated_once(dev, tmp_path, monkeypatch):
    """#491 / #496: run 2 failed with the unit alive: it is run again once; a second failure marks mixed."""
    new, old = tmp_path / "n.bin", tmp_path / "o.bin"
    new.write_bytes(b"\x22" * 64)
    old.write_bytes(b"\x11" * 64)
    new.with_suffix(".map").write_text("")
    seq = iter([0, 1, 0])                                                   # run 1 ok, run 2 fails, run 2 repeated ok
    inner = _runs_dbg(dev, tmp_path, {1: 0, 2: 0})

    def dbg(*a, **k):
        inner(*a, **k)
        return next(seq)
    monkeypatch.setattr(dev, "_dbg_py", dbg)
    monkeypatch.setattr(dev, "_video_run_retry", lambda *a: True)
    monkeypatch.setattr(dev.flash_registry, "invalidate", lambda *a: pytest.fail("mixed marked after a successful repeat"))
    rc = dev._video_install_runs("3", U, "20", ["--image", str(new)], ["--map", "x.map"], ["image", "--changed-from", str(old)], new, old)
    assert rc == 0 and [c[0] for c in dev.calls] == ["dbg", "dbg", "dbg"]


def test_resumed_last_run_records(dev, tmp_path, monkeypatch):
    new, old = tmp_path / "n.bin", tmp_path / "o.bin"
    new.write_bytes(b"\x22" * 64)
    old.write_bytes(b"\x11" * 64)
    monkeypatch.setattr(dev, "_dbg_py", _runs_dbg(dev, tmp_path, {1: 0, 2: 0}))
    rc = dev._video_flash_run("3", U, ["image", "--image", str(new), "--changed-from", str(old), "--map", "x.map", "--run", "2"], False)
    assert rc == 0 and [c[0] for c in dev.calls] == ["prepare", "dbg", "isp"]
    dev.calls.clear()
    assert dev._video_flash_run("3", U, ["image", "--image", str(new), "--changed-from", str(old), "--map", "x.map", "--run", "1"], False) == 0
    assert [c[0] for c in dev.calls] == ["prepare", "dbg"]                 # not the last run: nothing recorded


def test_flash_state_manifest_is_shared():
    sys.path.insert(0, str(REPO / "scripts"))
    import flash_state
    import unit_flock
    assert flash_state.manifest_path("AWT0") == unit_flock.lock_root() / "tmp/fw/AWT0-flash-state.json"


class _Dbg:
    def __init__(self, modes):
        self.modes, self.io = list(modes), self

    def block(self, addr, n):
        m = self.modes.pop(0) if len(self.modes) > 1 else self.modes[0]
        if m is None:
            raise OSError("nak")
        return bytes([m])

    def close(self):
        pass


@pytest.mark.parametrize(("modes", "active", "name"), [([None, 1, 2, 3], True, "ACTIVE"), ([2, 4], False, "NOSUPPORT"), ([None], False, "no answer")])
def test_wait_active(monkeypatch, modes, active, name):
    sys.path.insert(0, str(REPO / "scripts"))
    import ddr_frame_test
    import video_flash_check as V
    monkeypatch.setattr(V.SL, "sym", lambda p, s: 0xF000)
    monkeypatch.setattr(ddr_frame_test, "Dbg", lambda unit, bus: _Dbg(modes))
    monkeypatch.setattr(V, "POLL_S", 0.001)
    ok, got, _waited = V.wait_active(type("A", (), {"map": "x.map", "unit": 3, "bus": 20})(), limit_s=0.05)
    assert (ok, got) == (active, name)
