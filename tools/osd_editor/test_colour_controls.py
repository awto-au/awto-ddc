"""#371 GUI dependency refresh, using the fake backend. No monitor access."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtWidgets import QApplication
import monitor as MON
from test_monitor_gui import ReadbackBackend, make, settle


def main():
    app = QApplication.instance() or QApplication([])
    MON.flash_state = lambda serial: ""
    fb = ReadbackBackend()
    fb.readback = dict(colour_temp=5, user_red=1, user_green=118, user_blue=111)
    pg, _, _ = make("gui_colour_controls", fb)
    pg.select_unit("3", read=False)
    settle(pg)
    for name, got in (("user_red", 1), ("colour_temp", 5)):
        fb.calls.clear()
        pg.live_finished(dict(unit="3", name=name, readback=got, to=got, error="", **{
            "from": 128, "cancelled": False, "values": 1, "writes": 1, "skipped": 0,
            "saves": 0, "duration_s": .1, "median_write_ms": 10, "floor_ms": 30, "verified": True}))
        settle(pg)
        reads = [c[c.index("get") + 1] for c in fb.calls if "settings" in c and "get" in c]
        assert set(reads) == set(fb.readback) - {name}, reads
        assert all(pg.states["3"].values[n] == v for n, v in fb.readback.items())
        assert all(c[c.index("--unit") + 1] == "3" for c in fb.calls if "--unit" in c)
    # A failed write must not refresh dependencies or announce a successful mode switch.
    fb.calls.clear()
    pg.live_finished(dict(unit="3", name="user_red", readback=None, to=254, error="refused", **{
        "from": 1, "cancelled": False, "values": 1, "writes": 1, "skipped": 0, "saves": 0,
        "duration_s": .1, "median_write_ms": 10, "floor_ms": 30, "verified": False}))
    settle(pg)
    assert not fb.calls and pg.states["3"].values["user_red"] == 1
    pg.close()
    print("PASS GUI: RGB/preset dependent readback, unit isolation, refusal")


if __name__ == "__main__":
    main()
