"""#96 / #82 ports from fix/96-flash-recovery-safety: durable manifest saves, manifest-save errors never stop or mask a flash,
unit-log errors never stop ISP or the output drain, debug link off before a flash. Fake ISP / bus, no hardware."""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))
import dbg_link
import flash_state as S
import rtd_flash_image as I
import rtd_flash_sector as F
from test_flash_incremental import NIMG, SECTOR, FakeIsp, image, opts


@pytest.fixture(autouse=True)
def _log():
    F.LOG = open(os.devnull, "w")  # noqa: SIM115 - test-lifetime null sink
    yield


def test_save_is_fsynced_and_leaves_no_tmp(tmp_path, monkeypatch):
    synced = []
    real = os.fsync
    monkeypatch.setattr(S.os, "fsync", lambda fd: synced.append(fd) or real(fd))
    st = S.FlashState.empty(tmp_path / "AWT0-flash-state.json", "AWT0")
    st.sectors[3] = "ab" * 32
    st.save(image="t", source="write")
    assert len(synced) == 2                                  # the file, then its directory
    assert [p.name for p in tmp_path.iterdir()] == ["AWT0-flash-state.json"]
    assert S.FlashState.load(tmp_path / "AWT0-flash-state.json", "AWT0").sectors[3] == "ab" * 32


def _failing_saves(monkeypatch, ok_calls: int):
    """FlashState.save works for the first ok_calls calls, then raises ENOSPC"""
    real, n = S.FlashState.save, [0]

    def save(self, *a, **kw):
        n[0] += 1
        if n[0] > ok_calls:
            raise OSError(28, "No space left on device")
        return real(self, *a, **kw)
    monkeypatch.setattr(S.FlashState, "save", save)


def test_manifest_save_failure_after_first_erase_does_not_stop_the_flash(tmp_path, monkeypatch):
    img, isp = image(), FakeIsp()
    _failing_saves(monkeypatch, ok_calls=1)                  # only the mandatory pre-erase save lands
    assert I.flash(isp, img, opts(tmp_path)) == 0
    assert bytes(isp.flash[:len(img)]) == img
    st = S.FlashState.load(tmp_path / "AWT0-flash-state.json", "AWT0")
    assert st.source == "write-in-progress" and st.sectors[:NIMG] == [None] * NIMG   # on disk: conservative, rerun reads back


def test_pre_erase_save_failure_stops_before_any_erase(tmp_path, monkeypatch):
    img, isp = image(), FakeIsp()
    _failing_saves(monkeypatch, ok_calls=0)
    with pytest.raises(OSError):
        I.flash(isp, img, opts(tmp_path))
    assert isp.erased == []


def test_save_failure_does_not_mask_the_flash_error(tmp_path, monkeypatch):
    img, isp = image(), FakeIsp()
    isp.corrupt = {9 * SECTOR}
    _failing_saves(monkeypatch, ok_calls=1)
    with pytest.raises(RuntimeError, match="VERIFY FAILED"):
        I.flash(isp, img, opts(tmp_path))


def test_unit_log_error_is_logged_not_raised(tmp_path, monkeypatch):
    (tmp_path / "tmp").mkdir()
    (tmp_path / "tmp" / "logs").write_text("a file where the log dir should be")
    monkeypatch.setattr(F, "repo_root", lambda: tmp_path)
    I.unit_log("AWT0", "ISP enter")                          # no exception


@pytest.fixture()
def dev():
    spec = importlib.util.spec_from_file_location("dev_flash_safety_test", REPO / "dev.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["dev_flash_safety_test"] = m
    spec.loader.exec_module(m)
    yield m
    sys.modules.pop("dev_flash_safety_test", None)


@pytest.mark.parametrize("on,off_ok,raises,offs", [(False, True, False, 0), (True, True, False, 1), (True, False, True, 1)])
def test_debug_link_off_before_flash(dev, monkeypatch, on, off_ok, raises, offs):
    calls = []
    monkeypatch.setattr(dbg_link, "dbg_ok", lambda bus: on)
    monkeypatch.setattr(dbg_link, "off", lambda bus: calls.append(bus) or off_ok)
    monkeypatch.setattr(dev, "log", lambda *a, **k: None)
    if raises:
        with pytest.raises(SystemExit, match="did not turn off"):
            dev._debug_link_off(15)
    else:
        dev._debug_link_off(15)
    assert len(calls) == offs


def test_py_drains_all_output_when_the_unit_log_fails(dev, monkeypatch, tmp_path, capsys):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "lines.py").write_text("for i in range(50):\n    print(f'line {i}')\nraise SystemExit(3)\n")
    (tmp_path / "unit.log").mkdir()                          # open() fails: IsADirectoryError
    monkeypatch.setattr(dev, "REPO", tmp_path)
    monkeypatch.setattr(dev, "LOGS", tmp_path / "logs")
    monkeypatch.setattr(dev, "LOG", tmp_path / "logs" / "dev.log")
    monkeypatch.setattr(dev, "_UNIT_LOG", tmp_path / "unit.log")
    assert dev._py("lines.py") == 3
    out = capsys.readouterr().out
    assert "line 49" in out and "tee stopped" in out
