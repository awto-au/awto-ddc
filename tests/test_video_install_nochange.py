"""#434: a no-change video install neither crashes dev.py nor starts the ISP manifest step; whole-image runs are recorded. No hardware."""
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
        assert dev._video_install_runs("1", U, "17", [], [], ["image", "--image", str(new)], new) == 0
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
