"""Control-port client (`dev.py gui`) and flash progress parsing, no Qt (the offscreen port tests: tools/osd_editor/test_control_port.py;
#276, #376)."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flash_job
import gui_client as GC
import i2c_raw


def test_gui_forms():
    reqs, _ = GC.parse_gui(["--serial", "S", "--kvm", "hdmi-1", "--save"])
    assert reqs == [("kvm", {"serial": "S", "target": "hdmi-1"}), ("save", {"serial": "S", "verify": ["input"]})]
    reqs, _ = GC.parse_gui(["get", "volume", "--unit", "1"])
    assert reqs == [("get", {"unit": "1", "names": ["volume"]})]
    reqs, _ = GC.parse_gui(["list"], default_unit="1")
    assert reqs == [("list", {})]                                  # no unit invented for a list
    reqs, _ = GC.parse_gui(["set", "mute", "on"], default_unit="2")
    assert reqs[0][1]["unit"] == "2"
    with pytest.raises(GC.PortCannotCarry):
        GC.parse_gui(["--bogus"])


def test_i2c_args_are_bounded():
    for bad in (["--addr", "0x80", "--write", "1"], ["--addr", "0x34"], ["--addr", "0x34", "--write", "256"]):
        with pytest.raises(SystemExit):
            i2c_raw.parse_args(["--bus", "1", "--serial", "S", *bad])


def test_flash_progress_parse():
    p = flash_job.Progress(time.time() - 10)
    for ln in ("per-sector mode: 4 sectors, boot/common last", "written+verified 2/4 sectors (3s)",
               "0x001000: 'x'; try 1/3", "ERROR: boom", "redo sector alone", "recover (x): ok",
               "burst failures redone in byte mode: 2; ISP recoveries 3; aux"):
        p.feed(ln)
    s = p.snapshot()
    assert (s["total"], s["written"], s["percent"], s["phase"]) == (4, 2, 50.0, "write")
    assert s["errors"] == 1 and (s["redo"], s["recoveries"]) == (2, 3) and s["eta_s"] > 0
    p.rc = 7
    assert p.snapshot()["phase"] == "failed" and p.snapshot()["eta_s"] is None


def test_flash_progress_erase_all_mode():
    p = flash_job.Progress(time.time())
    p.feed("erased 8/8 sectors (1s)")
    p.feed("written+verified 4/8 sectors (2s)")
    assert p.percent() == 75.0


def test_event_stream_survives_repeated_read_timeouts(tmp_path):
    """flash client: the 5 s event read timed out twice and the second read raised OSError (dead makefile reader), crashing the client mid-flash"""
    import json
    import socket
    sock = tmp_path / "s.sock"
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(str(sock))
    srv.listen(1)
    sock.chmod(0o600)
    c = GC.Client(sock, timeout=0.05)
    conn, _ = srv.accept()
    ev = c.events()
    assert next(ev) is None and next(ev) is None          # two timeouts in a row
    conn.sendall(json.dumps({"event": "flash"}).encode() + b"\n" + b'{"event": "fl')
    assert next(ev) == {"event": "flash"}
    conn.sendall(b'ash_done"}\n')
    assert next(ev) == {"event": "flash_done"}            # a line split across reads is joined
    c.close()
    conn.close()
    srv.close()


def test_synclog_limit_is_sized_from_the_request():
    cost, nb = 0.0005, 2
    lim, why = GC.synclog_limit(["--dram", "--last", "200"], cost, nb)
    msgs = nb * GC.EDID_MSGS + 1 + GC.EDID_MSGS + GC.LINK_MSGS + GC.SYNC_XDATA_MSGS + (200 + GC.DDR_FIXED_BURSTS + GC.NOTE_TEXTS * GC.NOTE_BURSTS) * GC.DDR_BURST_MSGS
    assert lim == round(GC.LIMIT_MULT * (GC.HOST_S + GC.LINK_WAIT_S + msgs * cost), 1) and "200 DDR entries" in why and "1.25 x" in why
    assert GC.synclog_limit(["--dram"], cost, nb)[0] == GC.synclog_limit(["--dram", "--last", "64"], cost, nb)[0]
    assert GC.synclog_limit(["--whole"], cost, nb)[0] < GC.synclog_limit([], cost, nb)[0]   # ring view 88 < one episode up to 175 from the DDR
    assert GC.request_limit_s("ping", {}) == GC.SERVER_LIMIT_S
    assert GC.request_limit_s("synclog", {"unit": "3", "whole": False}) == round(GC.synclog_limit([], *GC.unit_bus("3"))[0] + GC.SERVER_LIMIT_S, 1)


def test_gui_never_starts_an_app(tmp_path):
    """#376: no window on the socket = GuiUnavailable naming how to start one; nothing is launched"""
    with pytest.raises(GC.GuiUnavailable, match="run.py --monitor"):
        GC.run_gui(["state"], path=tmp_path / "none.sock", say=lambda s: None)
    assert not (tmp_path / "none.sock").exists()
