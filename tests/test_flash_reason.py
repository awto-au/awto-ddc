"""dev.py flash / deploy refuse an I2C flash without --reason (video-refused|video-failed|rescue|dan-asked); recover passes rescue.
No hardware: the flash itself is mocked or stops at the refusal."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import dev


@pytest.mark.parametrize("reason", dev.FLASH_REASONS)
def test_each_reason_accepted_and_removed(reason):
    extra = ["--unit", "3", "--reason", reason, "x.bin"]
    assert dev._flash_reason(extra, "flash") == reason
    assert extra == ["--unit", "3", "x.bin"]


@pytest.mark.parametrize("extra", [["--unit", "3"], ["--reason"], ["--reason", "convenience"], ["--reason", "--full"]])
def test_missing_or_bad_reason_refused(extra):
    with pytest.raises(SystemExit) as e:
        dev._flash_reason(extra, "flash")
    msg = str(e.value)
    assert "nothing done" in msg and "video-flash" in msg and "Flash over video every time" in msg


def test_cmd_flash_refuses_before_any_work(monkeypatch):
    monkeypatch.setattr(dev, "_layout_watch", lambda: pytest.fail("work done before the reason check"))
    with pytest.raises(SystemExit):
        dev.cmd_flash(["--unit", "3"])


def test_cmd_flash_logs_reason_first(monkeypatch):
    lines = []
    monkeypatch.setattr(dev, "_layout_watch", lambda: None)
    monkeypatch.setattr(dev, "log", lambda m, *a, **k: lines.append(m))

    def stop(_extra):
        raise RuntimeError("stop")
    monkeypatch.setattr(dev, "_unit", stop)
    with pytest.raises(RuntimeError):
        dev.cmd_flash(["--reason", "dan-asked"])
    assert lines == ["flash: I2C flash reason: dan-asked"]


def test_deploy_refuses_without_reason():
    with pytest.raises(SystemExit) as e:
        dev.cmd_deploy(["--unit", "3", "x.bin"])
    assert "--reason" in str(e.value)
