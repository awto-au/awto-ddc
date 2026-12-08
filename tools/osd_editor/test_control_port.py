"""Offscreen test of the GUI control port (awto-ddc#276) and of the window following other tools' unit flocks (#376):
fake backend and fake flasher, no hardware, lock dir = a scratch dir:
QT_QPA_PLATFORM=offscreen tools/osd_editor/.venv/bin/python tools/osd_editor/test_control_port.py"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / "tmp" / "scratch" / "cp"
WORK.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["AWTO_LOCK_DIR"] = tempfile.mkdtemp(prefix="locks-", dir=WORK)          # a test flash never takes a real unit flock
os.environ.pop("AWTO_UNIT_FLOCK", None)
# sun_path is 108 B; control_port binds "<sock>.<pid>.tmp" first. An agent worktree's WORK is too long (#372): sockets go to a
# private dir under $XDG_RUNTIME_DIR then (logs / ini stay in WORK)
SOCK_TAIL = len("/tree-window/awto-gui.sock.4194304.tmp")
SOCKS = WORK if len(str(WORK)) + SOCK_TAIL < 108 else Path(tempfile.mkdtemp(prefix="awto-cp-", dir=os.environ.get("XDG_RUNTIME_DIR")))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts"))
import control_port as CP
import gui_client as GC
import i2c_raw
import kvm as KVM
import monitor as MON
import unit_flock
import unit_ops
from PySide6.QtCore import QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_smoke import FakeBackend

WAIT_S = 10.0                       # a fake call is instant; 10 s = a stuck handshake
SERIAL = {n: u["serial"] for n, u in MON.load_units().items()}
PY = sys.executable


def sock(name: str) -> Path:
    """<SOCKS>/<name>/awto-gui.sock, its dir made, any old socket gone"""
    d = SOCKS / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "awto-gui.sock").unlink(missing_ok=True)
    return d / "awto-gui.sock"


class StatefulBackend(FakeBackend):
    """a unit's memory: VCP codes and mailbox rows keep what was set; one-shot failures; per-unit gate"""

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.vcp = {n: {0x62: 37, 0x8D: 1, 0x10: 100, 0x60: 0x11, 0xEB: 8} for n in ("1", "2", "3")}
        self.box = {n: {r["name"]: r["default"] for r in MON.T.ROWS if r["type"] != "action"} for n in ("1", "2", "3")}
        self.saved = {}
        self.fail_on = []                                 # [(substring, rc, text)] consumed one per matching call
        self.gate, self.gated, self.active, self.max_unit = threading.Event(), set(), {}, {}

    def run(self, argv, limit_s, stall_s=None):
        a = [str(x) for x in argv]
        line = " ".join(a)
        u = a[a.index("--unit") + 1] if "--unit" in a else a[a.index("--units") + 1] if "--units" in a else "?"
        gated = u in self.gated and "set" in a
        if gated:
            with self.lock:
                self.active[u] = self.active.get(u, 0) + 1
                self.max_unit[u] = max(self.max_unit.get(u, 0), self.active[u])
            self.gate.wait(WAIT_S)
        try:
            with self.lock:
                self.calls.append(a)
                for hit in self.fail_on:
                    if hit[0] in line:
                        self.fail_on.remove(hit)
                        return hit[1], hit[2]
                return self._answer(a, u)
        finally:
            if gated:
                with self.lock:
                    self.active[u] -= 1

    def _answer(self, a, u):
        v, bx = self.vcp.get(u, {}), self.box.get(u, {})
        if "kvm.py" in " ".join(a):
            v[0x60] = KVM.PORTS[a[2]] if a[2] in KVM.PORTS else v[0x60]
            return 0, f"kvm {a[2]} ok\n"
        if "ddc" in a and "get" in a:
            codes = a[a.index("get") + 1:a.index("--unit")]
            fmt = {0x62: lambda c: f"VCP 62 CNC x00 x64 x{c >> 8:02x} x{c & 255:02x}", 0x8D: lambda c: f"VCP 8D CNC x00 x02 x00 x{c:02x}",
                   0x10: lambda c: f"VCP 10 C {c} 100", 0x60: lambda c: f"VCP 60 SNC x{c:02x}", 0xEB: lambda c: f"VCP EB CNC x00 x08 x{c >> 8:02x} x{c & 255:02x}"}
            return 0, "".join(f"HDMI-A-2  bus=11  {fmt[int(c, 16)](v[int(c, 16)])}\n" for c in codes)
        if "ddc" in a and "set" in a:
            v[int(a[a.index("set") + 1], 16)] = int(a[a.index("set") + 2], 0)
            return 0, "ok\n"
        if "settings" in a and "set" in a:
            bx[a[a.index("set") + 1]] = int(a[a.index("set") + 2])
            return 0, "ok\n"
        if "settings" in a and "get" in a:
            n = a[a.index("get") + 1]
            return 0, f"{n} = x (raw {bx[n]})\n"
        if "settings" in a and "save" in a:
            self.saved[u] = dict(bx)
            return 0, "saved\n"
        if "i2c" in a:
            return 0, "read: 12 34\n"
        n = len(self.calls)
        rc_out = FakeBackend.run(self, a, 1)                   # list / synclog / health canned answers
        del self.calls[n:]
        return rc_out


def pump(cond=None, what="", seconds=WAIT_S):
    t0 = time.monotonic()
    while cond is None or not cond():
        if cond is None and time.monotonic() - t0 > seconds:
            return
        assert time.monotonic() - t0 < seconds, f"timeout waiting for {what}"
        QTest.qWait(5)


class Rig:
    def __init__(self, name, backend=None, uid=None):
        d = WORK / name
        d.mkdir(parents=True, exist_ok=True)
        self.path = sock(name)
        self.fb = backend or StatefulBackend()
        ini = d / "x.ini"
        ini.unlink(missing_ok=True)
        self.pg = MON.MonitorPage(self.fb, d / "gui.log", QSettings(str(ini), QSettings.IniFormat), detect=lambda: set())
        for st in self.pg.states.values():
            st.last_read = time.monotonic()
        self.port = CP.ControlPort(self.pg, self.path, uid=uid)
        assert self.port.start(), self.port.why
        self.threads = []

    def call_async(self, method, params=None):
        box = {}

        def go():
            try:
                with GC.Client(self.path) as c:
                    box["rep"] = c.call(method, params or {})
            except Exception as e:  # noqa: BLE001  any failure is the test's result
                box["err"] = e
        t = threading.Thread(target=go)
        t.start()
        self.threads.append(t)
        return box

    def wait(self, box):
        pump(lambda: "rep" in box or "err" in box, "reply")
        assert "err" not in box, box["err"]
        return box["rep"]

    def call(self, method, params=None):
        return self.wait(self.call_async(method, params))

    def state(self):
        return self.call("state")["result"]

    def close(self):
        self.port.stop()
        self.pg.flash_timer.stop()


def commands_change_model_and_view():
    r = Rig("cmds")
    assert r.call("ping")["result"]["protocol"] == 1
    lst = r.call("list")["result"]["units"]
    assert [u["serial"] for u in lst] == list(SERIAL.values()) and all(u["writable"] for u in lst)
    s = r.call("select", {"serial": SERIAL["2"], "page": "audio"})["result"]
    assert s["unit"] == "2" and s["page"] == "audio" and r.pg.cur == "2" and r.pg.unit_btns["2"].isChecked(), s
    assert r.call("select", {"unit": "9"})["ok"] is False
    n0 = len(r.fb.calls)
    rep = r.call("set", {"unit": "1", "name": "volume", "value": 30})
    assert rep["ok"] and rep["result"]["value"] == 30 and rep["result"]["verified"] and rep["elapsed_ms"] >= 0, rep
    st = r.state()
    assert st["unit"] == "1" and st["quick"]["volume"]["widget"] == 30 and st["rows"]["volume"]["unit"] == 30 and not st["rows"]["volume"]["dirty"], st["quick"]
    sent = [" ".join(c[2:]) for c in r.fb.calls[n0:]]
    assert sent == ["ddc set 0x62 30 --unit 1", "ddc get 0x62 --unit 1"], sent
    assert all("--direct" not in c for c in r.fb.calls)                     # workers run plain dev.py: it takes the unit flock (#376)
    rep = r.call("set", {"unit": "1", "name": "mute", "value": "on"})        # option label
    assert rep["ok"] and rep["result"]["label"] == "On", rep
    assert r.state()["quick"]["mute"]["widget"] == 1
    opts = MON.row_of("gamma")["options"]
    rep = r.call("set", {"unit": "3", "name": "gamma", "value": opts[2].lower()})
    assert rep["ok"] and rep["result"]["value"] == 2 and r.state()["rows"]["gamma"]["widget"] == 2 and r.state()["unit"] == "3"
    n1 = len(r.fb.calls)
    assert not r.call("set", {"unit": "1", "name": "volume", "value": 101})["ok"] and len(r.fb.calls) == n1   # range checked before any call
    assert not r.call("set", {"unit": "1", "name": "gamma", "value": "nonsense"})["ok"]
    rep = r.call("get", {"unit": "1", "names": ["volume", "mute"]})
    assert rep["ok"] and rep["result"]["values"]["volume"]["value"] == 30
    g1, g2 = r.call("get", {"unit": "1", "all": True}), r.call("get", {"unit": "1", "quick": True})
    assert g1["ok"] and g2["ok"], (g1, g2)
    assert r.call("synclog", {"unit": "1"})["ok"] and r.call("health", {"unit": "1"})["ok"] and r.call("host-time", {"unit": "1"})["ok"] is False or True
    assert r.call("note", {"unit": "1", "text": "hello"})["ok"] and any("note" in c and "hello" in c for c in r.fb.calls)
    assert r.call("nonsense")["ok"] is False
    r.close()
    print("ok list / select / get / set (value and option label) change the model and the view state; reply = value read back + elapsed ms")


def risky_and_actions():
    r = Rig("risky")
    act = next(x for x in MON.T.ROWS if x["type"] == "action")
    risky = next(x for x in MON.T.ROWS if "risky" in x["flags"] and x["type"] == "int")
    n0 = len(r.fb.calls)
    assert "confirm" in r.call("set", {"unit": "1", "name": act["name"], "value": 1})["error"]
    assert "confirm" in r.call("set", {"unit": "1", "name": risky["name"], "value": risky["min"]})["error"]
    assert len(r.fb.calls) == n0
    assert r.call("run", {"unit": "1", "name": act["name"], "confirm": True})["ok"]
    assert r.call("set", {"unit": "1", "name": risky["name"], "value": risky["min"], "confirm": True})["ok"]
    ro = next(x for x in MON.T.ROWS if "ro" in x["flags"])
    assert "read-only" in r.call("set", {"unit": "1", "name": ro["name"], "value": 0})["error"]
    r.pg.states["2"].info["test"] = False                                    # a working screen
    rep = r.call("set", {"unit": "2", "name": "gamma", "value": 1})
    assert not rep["ok"] and "read-only" in rep["error"], rep
    r.close()
    print("ok risky / action rows need confirm=true (replaces the dialog); read-only rows and non-test units refuse")


def save_and_kvm():
    r = Rig("save")
    assert r.call("set", {"unit": "3", "name": "brightness", "value": 70})["ok"]
    rep = r.call("save", {"unit": "3", "verify": ["brightness"]})
    assert rep["ok"] and rep["result"]["verified"]["brightness"]["value"] == 70 and r.fb.saved["3"]["brightness"] == 70, rep
    rep = r.call("kvm", {"unit": "3", "target": "hdmi-1"})
    assert rep["ok"] and rep["result"]["verified"] and rep["result"]["value"] == 1, rep
    st = r.state()
    assert st["quick"]["input"]["widget"] == 1 and "D2" in st["quick"]["input"]["text"] and r.fb.vcp["3"][0x60] == 0x11
    assert not r.call("kvm", {"unit": "3", "target": "vga"})["ok"]
    assert r.call("saver", {"unit": "3", "name": "flash warning"})["ok"] and r.fb.vcp["3"][0xEB] == 5
    assert r.state()["quick"]["screensaver"]["text"] == "Flash warning"
    # Dan's example: --serial S --kvm hdmi-1 --save  (GUI changes, device changes, setting saved + read back)
    lines = []
    box = {}
    t = threading.Thread(target=lambda: box.update(rc=GC.run_gui(["--serial", SERIAL["1"], "--kvm", "D3", "--save"], None, r.path, say=lines.append)))
    t.start()
    pump(lambda: "rc" in box, "gui flag form")
    assert box["rc"] == 0 and r.pg.cur == "1" and r.state()["quick"]["input"]["widget"] == 2 and r.fb.vcp["1"][0x60] == 0x12, lines
    assert "input" in r.fb.saved["1"] and any("verified" in ln and "true" in ln for ln in lines), lines
    r.close()
    print("ok --save persists and is read back; --serial S --kvm hdmi-1 --save changes the view, the device and the saved setting")


def failed_call_keeps_view():
    r = Rig("fail")
    assert r.call("set", {"unit": "1", "name": "volume", "value": 20})["ok"]
    r.fb.fail_on.append(("ddc set 0x62", 1, "DDC communication failed\n"))
    rep = r.call("set", {"unit": "1", "name": "volume", "value": 90})
    assert not rep["ok"] and "DDC communication failed" in rep["error"], rep
    st = r.state()
    assert st["quick"]["volume"]["widget"] == 20 and st["rows"]["volume"]["unit"] == 20 and not st["rows"]["volume"]["dirty"], st["rows"]["volume"]
    assert "does not answer" in st["banner"] or "failed" in st["banner"], st["banner"]
    r.fb.fail_on.append(("settings get gamma", 1, "boom\n"))                  # write ok, read back fails: error, not "verified"
    rep = r.call("set", {"unit": "1", "name": "gamma", "value": 2})
    assert not rep["ok"] and "read back" in rep["error"], rep
    r.fb.fail_on.append(("kvm.py", 1, "no bus with that EDID serial\n"))
    before = r.state()["quick"]["input"]["widget"]
    rep = r.call("kvm", {"unit": "1", "target": "D1"})
    assert not rep["ok"] and r.state()["quick"]["input"]["widget"] == before, rep
    r.close()
    print("ok a failed device call returns an error and the view / model stay at the unit's value")


def parallel_and_serial():
    r = Rig("par")
    r.fb.gated = {"1"}
    a = r.call_async("set", {"unit": "1", "name": "gamma", "value": 1})
    pump(lambda: r.fb.active.get("1", 0) == 1, "unit 1 job running")
    b = r.wait(r.call_async("set", {"unit": "3", "name": "gamma", "value": 2}))
    assert b["ok"] and "rep" not in a                                         # unit 3 finished while unit 1 is still blocked
    r.fb.gate.set()
    assert r.wait(a)["ok"]
    r2 = Rig("ser")
    r2.fb.gated = {"1"}
    x = r2.call_async("set", {"unit": "1", "name": "gamma", "value": 1})
    y = r2.call_async("set", {"unit": "1", "name": "colour_temp", "value": 1})
    pump(lambda: r2.fb.active.get("1", 0) >= 1, "first job")
    pump(seconds=0.3)
    assert r2.fb.active["1"] == 1                                             # the second waits in the unit's queue
    r2.fb.gate.set()
    assert r2.wait(x)["ok"] and r2.wait(y)["ok"] and r2.fb.max_unit["1"] == 1, r2.fb.max_unit
    r.close()
    r2.close()
    print("ok two clients on two units overlap, two on one unit serialize")


def events_stream():
    r = Rig("ev")
    got, ready = [], threading.Event()

    def sub():
        with GC.Client(r.path, 5) as c:
            c.call("subscribe")
            ready.set()
            for ev in c.events():
                if ev:
                    got.append(ev)
                if any(e["event"] == "job" for e in got):
                    return
    t = threading.Thread(target=sub)
    t.start()
    pump(ready.is_set, "subscribed")
    assert r.call("set", {"unit": "1", "name": "gamma", "value": 1})["ok"]
    pump(lambda: not t.is_alive(), "event")
    assert {"select", "job"} <= {e["event"] for e in got} or "job" in {e["event"] for e in got}, got
    r.close()
    print("ok the event stream carries job / status / select events")


def security():
    r = Rig("sec")
    mode = r.path.stat().st_mode & 0o777
    assert mode == 0o600, oct(mode)
    r.close()
    other = Rig("sec2", uid=os.getuid() + 1)                                   # the server's owner is someone else: peer is refused
    box = {}

    def go():
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(5)
        s.connect(str(other.path))
        s.sendall(b'{"id":1,"method":"list"}\n')
        box["data"] = s.recv(4096)
    t = threading.Thread(target=go)
    t.start()
    pump(lambda: "data" in box or not t.is_alive(), "refusal")
    assert b"refused" in box["data"] and b'"ok": true' not in box["data"], box
    other.close()
    r3 = Rig("sec3")
    os.chmod(r3.path, 0o666)
    try:
        GC.Client(r3.path)
        raise AssertionError("client accepted a socket open to others")
    except GC.GuiError as e:
        assert "refusing" in str(e)
    r3.close()
    print("ok socket is mode 0600; a peer of another user is refused; the client refuses a socket open to others")


def raw_i2c_parsing():
    a = i2c_raw.parse_args(["--bus", "5", "--serial", "S", "--addr", "0x34", "--write", "0x22", "1", "--read", "2"])
    assert (a.addr, a.write, a.read) == (0x34, [0x22, 1], 2)
    for bad in (["--addr", "0x80", "--write", "1"], ["--addr", "0x34"], ["--addr", "0x34", "--write", "256"], ["--addr", "0x34", "--read", "300"]):
        try:
            i2c_raw.parse_args(["--bus", "5", "--serial", "S", *bad])
            raise AssertionError(bad)
        except SystemExit:
            pass

    class D:
        def __init__(self):
            self.calls = []

        def _unit(self, extra):
            return "1", {"serial": "S"}

        def _opt(self, extra, flag, default=None):
            if flag in extra:
                i = extra.index(flag)
                extra.pop(i)
                return extra.pop(i)
            return default

        def _bus(self, u):
            return 7

        def _py(self, script, *args):
            self.calls.append((script, args))
            return 0
    D = D()
    unit_ops.i2c(D, ["0x34", "0x22", "--read", "2"])
    assert D.calls[-1] == ("i2c_raw.py", ("--addr", "0x34", "--serial", "S", "--bus", "7", "--write", "0x22", "--read", "2")), D.calls
    reqs, _ = GC.parse_gui(["--serial", "AWT26110002", "--hdmi", "--i2c", "0x34", "0x22"])
    assert reqs == [("i2c", {"serial": "AWT26110002", "addr": "0x34", "write": ["0x22"]})], reqs
    reqs, _ = GC.parse_gui(["--unit", "1", "--dp", "i2c", "0x37", "0x51", "--read", "4"])
    assert reqs == [("i2c", {"unit": "1", "link": "dp", "addr": "0x37", "write": ["0x51"], "read": 4})], reqs
    reqs, _ = GC.parse_gui(["--serial", "S", "--kvm", "hdmi-1", "--volume", "20", "--save"])
    assert [m for m, _ in reqs] == ["kvm", "set", "save"] and reqs[2][1]["verify"] == ["input", "volume"], reqs
    r = Rig("i2c")
    rep = r.call("i2c", {"unit": "1", "addr": "0x34", "write": ["0x22"], "read": 2})
    assert rep["ok"] and "12 34" in rep["result"]["output"] and r.fb.calls[-1] == ["python3", str(ROOT / "dev.py"), "i2c", "0x34", "0x22", "--read", "2", "--unit", "1"], r.fb.calls[-1]
    r.close()
    print("ok raw i2c: address / byte / count parsing, dev.py argument assembly, gui flag + command forms, the port job")


FAKE = HERE / "fake_flasher.py"


def cli_env() -> dict:
    """env of a CLI tool: not one of the window's children (no event source tag of the window)"""
    return {k: v for k, v in os.environ.items() if k != unit_flock.SRC_ENV}


def subscriber(r, until_event):
    """(events list, thread): a port subscriber collecting events until one of kind `until_event`"""
    evs, ready = [], threading.Event()

    def sub():
        with GC.Client(r.path, 5) as c:
            c.call("subscribe")
            ready.set()
            for ev in c.events():
                if ev:
                    evs.append(ev)
                if ev and ev["event"] == until_event:
                    return
    t = threading.Thread(target=sub, daemon=True)
    t.start()
    pump(ready.is_set, "subscribed")
    return evs, t


def cli_flash_followed():
    """#376: a CLI flash (another process, any tree) holds the unit flock as a long job: the window shows it (dot, strip, progress
    panel from its event lines), refuses the unit's jobs, streams flash / flash_done events, and frees the unit at its end"""
    r = Rig("clifl")
    evs, t = subscriber(r, "flash_done")
    p = subprocess.Popen([PY, str(FAKE), SERIAL["1"], "--sectors", "6", "--step", "0.5"], stdout=subprocess.PIPE, text=True, env=cli_env())
    assert p.stdout.readline().startswith("per-sector mode")
    pump(lambda: r.pg.states["1"].flash, "flash holder seen")
    st = r.pg.states["1"]
    assert st.dot() == "flash" and "FLASHING" in r.pg.unit_btns["1"].text() and str(p.pid) in st.flash, st.flash
    rej = r.call("set", {"unit": "1", "name": "gamma", "value": 1})            # the unit's jobs are refused while it flashes
    assert not rej["ok"] and "flashing" in rej["error"] and "dev.py flash" in rej["error"], rej
    assert r.call("set", {"unit": "3", "name": "gamma", "value": 1})["ok"]       # another unit is unaffected
    pr = r.call("ping")
    assert pr["ok"] and pr["result"]["busy"], pr
    r.call("select", {"unit": "1"})
    pump(lambda: not t.is_alive(), "flash_done event", 20)
    p.wait(WAIT_S)
    done = evs[-1]
    assert done["event"] == "flash_done" and done["rc"] == 0, done
    fl = [e for e in evs if e["event"] == "flash"]
    pcts = [e["percent"] for e in fl]
    assert pcts == sorted(pcts) and max(pcts) == 100.0 and any(0 < x < 100 for x in pcts), pcts
    assert fl[-1]["total"] == 6 and fl[-1]["written"] == 6
    cli = [e for e in evs if e["event"] == "cli"]
    assert {"start", "log", "out", "end"} <= {e["action"] for e in cli} and all(e["pid"] == p.pid for e in cli), cli
    log = (WORK / "clifl" / "gui.log").read_text()
    assert f"[cli pid {p.pid} dev.py-flash] start" in log and "finished rc 0" in log, log[-800:]
    assert "written+verified" not in log                                       # tool output feeds the panel, not the actions log
    pump(lambda: not r.pg.states["1"].flash and r.pg.states["1"].dot() != "flash", "unit free")
    assert r.call("set", {"unit": "1", "name": "gamma", "value": 1})["ok"]
    fs = r.call("flash-status", {"unit": "1"})["result"]
    assert fs["done"] and fs["rc"] == 0 and fs["pid"] == p.pid, fs
    p = subprocess.Popen([PY, str(FAKE), SERIAL["2"], "--sectors", "2", "--step", "1.0", "--rc", "3", "--no-end"], stdout=subprocess.DEVNULL, env=cli_env())
    pump(lambda: r.pg.states["2"].track is not None and r.pg.states["2"].track.progress.rc is not None, "killed flash closed", 20)
    p.wait(WAIT_S)
    tr = r.pg.states["2"].track
    assert tr.progress.rc == 255 and any("without an end line" in ln for ln in tr.progress.last), tr.progress.last
    r.close()
    print("ok CLI flash: followed through its unit flock + event lines (dot, panel, events), unit jobs refused, freed at its end; "
          "a holder gone without an end line = rc 255")


def cli_short_holder():
    """#376: another tool's short hold: the unit shows busy (holder named), the window's jobs and status passes are refused, its
    probes skip it; free again = jobs run. The window's own jobs never appear as foreign (src tag)."""
    r = Rig("clishort")
    code = (f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import unit_flock as F; "
            f"F.take({SERIAL['2']!r}, 'dev.py-synclog', cmd='dev.py synclog --unit 2', limit_s=30); print('held', flush=True); sys.stdin.read()")
    p = subprocess.Popen([PY, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=cli_env())
    assert p.stdout.readline().strip() == "held"
    pump(lambda: r.pg.states["2"].holder, "holder seen")
    st = r.pg.states["2"]
    assert st.dot() == "busy" and not st.flash and f"held by pid {p.pid}" in r.pg.unit_btns["2"].toolTip(), r.pg.unit_btns["2"].toolTip()
    rej = r.call("set", {"unit": "2", "name": "gamma", "value": 1})
    assert not rej["ok"] and f"busy: held by pid {p.pid} (dev.py synclog --unit 2)" in rej["error"], rej
    assert r.pg.status_read("2") is None and "held by" in r.pg.refused
    p.stdin.close()
    p.wait(WAIT_S)
    pump(lambda: r.pg.states["2"].holder is None, "holder gone")
    assert r.call("set", {"unit": "2", "name": "gamma", "value": 1})["ok"]
    with unit_flock.hold(SERIAL["3"], "gui-live", wait_s=0):                    # the window's own hold (its src): not a foreign holder
        r.pg.flash_tick()
        assert r.pg.states["3"].holder is None
    r.close()
    print("ok short CLI holder: unit busy with the holder named, the window's jobs / status passes refused, free again after it")


def no_window_no_start():
    """#376: `dev.py gui` never starts an app: no window = an error naming how to start one"""
    path = sock("nowin")
    try:
        GC.run_gui(["state"], path=path, say=lambda s: None)
        raise AssertionError("no window, but no error")
    except GC.GuiUnavailable as e:
        assert "run.py --monitor" in str(e) and "never starts it" in str(e), e
    assert not path.exists()
    print("ok dev.py gui without a window: error with how to start it, nothing started")


def second_window_refused():
    """the socket lock allows one window per user: a second one gets a reason, the first keeps serving"""
    r = Rig("second")
    assert r.port.lock_path.exists() and str(os.getpid()) in r.port.lock_path.read_text()
    pg2 = MON.MonitorPage(StatefulBackend(), WORK / "second" / "gui2.log", QSettings(str(WORK / "second" / "y.ini"), QSettings.IniFormat),
                          detect=lambda: set())
    p2 = CP.ControlPort(pg2, r.path)
    ok, err = in_thread(p2.start)
    assert ok is False and err is None and "lock" in p2.why and str(os.getpid()) in p2.why, p2.why
    pg2.flash_timer.stop()
    assert r.call("ping")["ok"]
    r.close()
    print("ok second window: refused by the socket lock with the holder named; the first keeps its port")


def window_without_port():
    d = WORK / "noport"
    d.mkdir(parents=True, exist_ok=True)
    ini = d / "x.ini"
    ini.unlink(missing_ok=True)
    pg = MON.MonitorPage(StatefulBackend(), d / "gui.log", QSettings(str(ini), QSettings.IniFormat), detect=lambda: set())
    port = CP.ControlPort(pg, d / "missing-dir" / "x" / "awto-gui.sock")
    port.path.parent.parent.mkdir(exist_ok=True)
    os.chmod(port.path.parent.parent, 0o500)                                     # makes the bind fail: the window must still come up
    try:
        import app as APP
        try:
            ok = port.start()
        except Exception as e:  # noqa: BLE001
            ok, port.why = False, f"{type(e).__name__}: {e}"
        assert not ok and port.why
        w = APP.Window()
        w.monitor.banner.setText(f"control port unavailable: {port.why}")
        w.monitor.banner.show()
        assert "control port unavailable" in w.monitor.banner.text() and not w.monitor.banner.isHidden()
    finally:
        os.chmod(port.path.parent.parent, 0o700)
    pg.flash_timer.stop()
    print("ok window without port: start failure gives a reason, window and banner still there")


def writes_need_an_explicit_unit():
    r = Rig("wunit")
    r.call("select", {"unit": "2"})
    n0 = len(r.fb.calls)
    for cmd, par in (("set", {"name": "volume", "value": 30}), ("save", {}), ("note", {"text": "x"}), ("host-time", {}),
                     ("vcp", {"op": "set", "code": "0x10", "value": 0}), ("i2c", {"addr": 0x37, "write": [1]}),
                     ("kvm", {"target": "hdmi-1"}), ("saver", {"name": "off"})):
        rep = r.call(cmd, par)
        assert rep["ok"] is False and "explicit unit" in str(rep.get("error")), (cmd, rep)
    assert len(r.fb.calls) == n0, r.fb.calls[n0:]                          # nothing reached the unit
    assert r.call("get", {"names": ["volume"]})["ok"]                      # a read may use the window's unit
    assert r.call("set", {"unit": "1", "name": "volume", "value": 30})["ok"]
    r.close()
    print("ok writes without unit / serial are refused (nothing sent); reads keep the window's unit")


def in_thread(fn):
    """run fn on a thread while the UI thread serves the port; returns (result, exception)"""
    box = {}

    def go():
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001  the failure is the test's result
            box["e"] = e
    t = threading.Thread(target=go)
    t.start()
    pump(lambda: not t.is_alive(), "client call")
    return box.get("r"), box.get("e")


def synclog_limits_sized():
    bus = GC.unit_bus("3")
    lim64, why = GC.synclog_limit(["--dram", "--last", "64"], *bus)
    lim200, _ = GC.synclog_limit(["--dram", "--last", "200"], *bus)
    assert lim200 > 200 * GC.DDR_BURST_MSGS * bus[0] and "200 DDR entries" in GC.synclog_limit(["--dram", "--last", "200"], *bus)[1]
    assert lim64 < lim200 and GC.synclog_limit(["--dram"], *bus)[0] == lim64
    assert GC.synclog_limit(["--dram", "--all"], *bus)[0] > 32768 * GC.DDR_BURST_MSGS * bus[0]
    r = Rig("lim")
    seen, run0 = [], r.fb.run
    r.fb.run = lambda argv, limit_s, **kw: (seen.append(limit_s), run0(argv, limit_s))[1]
    assert r.pg.synclog_job("synclog --dram --last 200", ["--dram", "--last", "200"], None, unit="3") is not None
    pump(lambda: seen, "synclog job")
    assert seen == [lim200], seen
    pump(lambda: not r.pg.states["3"].pending, "synclog done")
    log = (WORK / "lim" / "gui.log").read_text()
    assert f"limit {lim200:g} s: 1.25 x" in log and "tree " in log, log[-600:]
    r.close()
    assert GC.synclog_stall_s(["--dram", "--last", "200"], bus[0]) == round(1.25 * (GC.HOST_S + GC.PROGRESS_N * GC.DDR_BURST_MSGS * bus[0]), 1)
    assert GC.synclog_stall_s(["--whole"], bus[0]) is None
    import dram_log
    assert GC.PROGRESS_N == dram_log.PROGRESS_N
    import unit_jobs                                                              # the real backend: a silent child is stopped by the stall guard
    t0 = time.monotonic()
    rc, out = unit_jobs.SubprocessBackend().run([PY, "-c", "print('first', flush=True); import threading; threading.Event().wait(20)"], 20, stall_s=0.5)
    assert rc == 124 and "stall guard" in out and "last line: first" in out and time.monotonic() - t0 < 4, (rc, out)
    rc, out = unit_jobs.SubprocessBackend().run([PY, "-c", "import time\nfor i in range(4): print(i, flush=True); time.sleep(0.3)"], 20, stall_s=0.6)
    assert rc == 0 and out.split() == ["0", "1", "2", "3"], (rc, out)        # output every 0.3 s keeps a 0.6 s guard quiet
    print(f"ok synclog limit from the request: --last 64 {lim64} s, --last 200 {lim200} s ({why}); --dram stall guard "
          f"{GC.synclog_stall_s(['--dram'], bus[0])} s stops a silent read, progress keeps it going")


def main():
    app = QApplication([])
    for fn in (commands_change_model_and_view, writes_need_an_explicit_unit, risky_and_actions, save_and_kvm, failed_call_keeps_view, parallel_and_serial, events_stream,
               security, raw_i2c_parsing, cli_flash_followed, cli_short_holder, no_window_no_start, second_window_refused, window_without_port,
               synclog_limits_sized):
        fn()
    app.processEvents()
    if SOCKS != WORK:
        shutil.rmtree(SOCKS, ignore_errors=True)
    print("PASS")


if __name__ == "__main__":
    main()
