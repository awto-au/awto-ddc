"""ddcutil_run.ensure_row: an unchanged row is not written (a disp_rotate write re-runs the display setting)."""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ddcutil_run as d


def _fake(cur: int):
    calls = []

    def ddc(_bus, *args, **_k):
        calls.append(args)
        out = f"VCP E1 CNC x00 x03 x{cur >> 8:02x} x{cur & 0xFF:02x}\n" if args[0] == "getvcp" else ""
        return types.SimpleNamespace(stdout=out)
    return ddc, calls


def test_unchanged_not_sent(monkeypatch):
    ddc, calls = _fake(3)
    monkeypatch.setattr(d, "ddc", ddc)
    assert d.ensure_row(0, "console_mode", "After sync") == "same"
    assert not [c for c in calls if c[:2] == ("setvcp", "E1")]


def test_changed_sent(monkeypatch):
    ddc, calls = _fake(2)
    monkeypatch.setattr(d, "ddc", ddc)
    assert d.ensure_row(0, "console_mode", "After sync") == "set"
    assert ("setvcp", "E1", "3") in calls
