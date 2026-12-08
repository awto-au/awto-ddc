"""Job limits follow the bus's message cost (NVIDIA + #406 pause), and a job stopped by its limit turns the debug link off (#404)."""
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import gui_client as GC
import i2cbus

NV = "NVIDIA i2c adapter 3 at 1:00.0"
INTEL = "AUX USBC1/DDI TC1/PHY TC1"
# driver + fake script start: python start + `import dev` (0.08 s measured 2026-12-02); 5 s = backstop on a loaded box. Expiry = FAIL
START_LIMIT_S = 5.0


def test_msg_cost_follows_the_adapter(monkeypatch):
    monkeypatch.delenv(i2cbus.YIELD_ENV, raising=False)
    assert i2cbus.msg_cost_s(NV) == i2cbus.NOMINAL_MSG_S["nvidia"] + i2cbus.NVIDIA_YIELD_MS / 1000
    assert i2cbus.msg_cost_s(INTEL) == i2cbus.NOMINAL_MSG_S["i915"]
    assert i2cbus.msg_cost_s("AMDGPU DM aux hw bus 0") == i2cbus.NOMINAL_MSG_S["amdgpu"]      # unit 3 card1-DP-4 (#425)
    assert i2cbus.msg_cost_s("AMDGPU DM i2c hw bus 0") == i2cbus.NOMINAL_MSG_S["nvidia"]      # amdgpu DDC: not measured
    assert i2cbus.msg_cost_s("Synopsys DesignWare I2C adapter") == i2cbus.NOMINAL_MSG_S["nvidia"]   # unknown: slowest known
    monkeypatch.setenv(i2cbus.YIELD_ENV, "5")
    assert i2cbus.msg_cost_s(NV) == i2cbus.NOMINAL_MSG_S["nvidia"] + 0.005


def test_connector_adapter_from_sysfs_without_bus_traffic(tmp_path):
    drm = tmp_path / "drm"
    (tmp_path / "drv" / "nvidia").mkdir(parents=True)
    (tmp_path / "drv" / "i915").mkdir()
    for card, drv in (("card1", "nvidia"), ("card0", "i915")):
        (drm / card / "device").mkdir(parents=True)
        (drm / card / "device" / "driver").symlink_to(tmp_path / "drv" / drv)
    (drm / "card1-DP-3").mkdir()
    (drm / "card0-DP-1").mkdir()
    (drm / "card0-HDMI-A-2").mkdir()
    assert i2cbus.connector_adapter("card1-DP-3", drm).startswith(i2cbus.NVIDIA_ADAPTER_PREFIX)
    assert i2cbus.adapter_family(i2cbus.connector_adapter("card0-DP-1", drm)) == "i915"
    assert i2cbus.adapter_family(i2cbus.connector_adapter("card0-HDMI-A-2", drm)) == "i915"
    assert i2cbus.connector_adapter("", drm) == ""


def test_limits_scale_with_the_nvidia_cost(monkeypatch):
    monkeypatch.delenv(i2cbus.YIELD_ENV, raising=False)
    nv, intel, nb = i2cbus.msg_cost_s(NV), i2cbus.msg_cost_s(INTEL), 5
    get4 = ["settings", "get", "console_mode", "osd_font", "panel_hours", "panel_min"]
    # per row: select (set call) + get call, one poll each, box reads as blocks (#412); the byte path was ~4.4 s per row (#404)
    assert GC.job_limit(get4, nv, nb)[0] > 4 * (GC.BOX_SET_MSGS + GC.BOX_GET_MSGS) * nv + GC.HOST_S
    # the ring read run directly took ~80 s on NVIDIA; the old fixed limit was 5.6 s
    assert GC.job_limit(["synclog"], nv, nb)[0] > 80
    for cmd in (get4, ["settings", "list"], ["synclog", "--dram", "--last", "200"], ["note", "x" * 30], ["health"], ["i2c", "0x35"],
                ["ddc", "get", "0x62"], ["kvm", "D1", "--units", "3"], ["host_time", "--unit", "3", "--once"]):
        lo, hi = GC.job_limit(cmd, intel, nb)[0], GC.job_limit(cmd, nv, nb)[0]
        msgs, waits, _ = GC.job_msgs(cmd, nb)
        assert hi == round(GC.LIMIT_MULT * (GC.HOST_S + waits + msgs * nv), 1) and hi > lo, (cmd, lo, hi)
    assert GC.job_limit(["settings", "list"], intel, nb)[0] > GC.LIMIT_MULT * GC.HOST_S + 238 * GC.BOX_PASS_S   # one pass per call
    assert GC.synclog_stall_s(["--dram"], nv) > GC.synclog_stall_s(["--dram"], intel)
    assert GC.term_grace_s(nv) > GC.term_grace_s(intel)


def test_request_and_worker_argv_use_the_units_bus(monkeypatch):
    monkeypatch.setattr(GC, "unit_bus", lambda unit: (i2cbus.NOMINAL_MSG_S["nvidia"] + 0.020, 5))
    req = GC.request_limit_s("note", {"unit": "3", "text": "hello"})
    assert req == round(GC.SERVER_LIMIT_S + GC.job_limit(["note", "hello"], 0.045, 5)[0], 1) and req > GC.SERVER_LIMIT_S + 5 * GC.DBG_WR_MSGS * 0.045
    assert GC.job_cmd(["python3", ROOT / "dev.py", "settings", "list", "--unit", "3"])[:2] == ["settings", "list"]
    assert GC.job_cmd(["python3", ROOT / "scripts" / "kvm.py", "D1", "--units", "3"]) == ["kvm", "D1", "--units", "3"]


def _wait_file(p: Path, limit_s: float) -> str:
    t0 = time.monotonic()
    while not (p.is_file() and p.read_text().strip()):
        assert time.monotonic() - t0 < limit_s, f"{p.name} not written in {limit_s} s (limit), {time.monotonic() - t0:.1f} s elapsed"
        time.sleep(0.02)                                     # file poll pace
    return p.read_text()


def test_sigterm_stops_the_script_and_turns_the_link_off(tmp_path):
    """the worker's TERM on expiry -> dev.py SystemExit -> its script stopped -> dbg_link.linked's finally: link off"""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "hang.py").write_text(textwrap.dedent(f"""
        import os, pathlib, threading
        pathlib.Path({str(tmp_path / 'child.pid')!r}).write_text(str(os.getpid()))
        threading.Event().wait(60)                           # a bus read that outlives its job limit
    """))
    rec = tmp_path / "calls.txt"
    driver = tmp_path / "driver.py"
    driver.write_text(textwrap.dedent(f"""
        import signal, sys
        from pathlib import Path
        sys.path[:0] = [{str(ROOT)!r}, {str(ROOT / 'scripts')!r}]
        import dbg_link, dev
        rec = Path({str(rec)!r})
        def note(s):
            with rec.open("a") as f:
                f.write(s + "\\n")
        dbg_link.on = lambda bus, minutes=10: (note("on"), "swapped")[1]
        dbg_link.hold = lambda bus: 0
        dbg_link.off = lambda bus: (note("off"), True)[1]
        dev.REPO, dev.LOG, dev._UNIT_LOG = Path({str(tmp_path)!r}), Path({str(tmp_path / 'dev.log')!r}), None
        signal.signal(signal.SIGTERM, dev._on_sigterm)
        dev._dbg_py(11, "hang.py")
        note("not stopped")
    """))
    p = subprocess.Popen([sys.executable, str(driver)], cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        child = int(_wait_file(tmp_path / "child.pid", START_LIMIT_S))
        p.send_signal(signal.SIGTERM)                        # dev.py only, as a plain kill: dev.py must stop its script itself
        out, _ = p.communicate(timeout=START_LIMIT_S)
    finally:
        if p.poll() is None:
            p.kill()
    assert p.returncode == 128 + signal.SIGTERM, (p.returncode, out)
    assert rec.read_text().split() == ["on", "off"], (rec.read_text(), out)
    try:
        os.kill(child, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive, "the script kept running after dev.py was stopped"
    assert "SIGTERM" in (tmp_path / "dev.log").read_text()
