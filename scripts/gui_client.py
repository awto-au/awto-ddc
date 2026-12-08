#!/usr/bin/env python3
"""Client of the monitor GUI window's control port (awto-ddc#276, docs/monitor-gui.md "Control port"): `dev.py gui` only.
The window is never started from here; no window answering = an error naming how to start it. Unit commands do not come
through here: dev.py talks to the unit itself under the unit flock (#376, scripts/unit_flock.py).
Also the unit job limit model (job_limit, #404 / #406): the GUI's job limits and the flock holders' wait limits."""
from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
from pathlib import Path

from _repo import ROOT

PROTOCOL = 1
# Server side: one request waits for its chain of device calls (write + read back + save, each <= 5 s) plus queueing behind
# other units' serialised ddc calls (<= 2 x 5 s): worst ~25 s, x1.8 = 45 s. Expiry: error reply, the jobs finish in the app.
SERVER_LIMIT_S = 45
CLIENT_LIMIT_S = SERVER_LIMIT_S + 5      # the server always answers within its limit; +5 s = a reply in flight
PING_S = 2                               # a ping is answered on the UI thread's next turn (ms); 2 s = the UI thread is stuck

# Unit job limits from the bus (awto-ddc#404, #406; docs/monitor-gui.md "Job limits"):
# 1.25 x (HOST_S + fixed waits + messages x i2cbus.msg_cost_s). Message counts: one count = one I2C message, from the code path.
# Expiry: the worker TERMs the job (dev.py turns the debug link off), logs label, limit and elapsed time.
LIMIT_MULT = 1.25
HOST_S = 2.2                             # non-bus part of one job: python starts, map, decode (synclog fixed part, Intel, docs "Job limits")
EDID_MSGS = 2                            # i2cbus.edid_serial: index write + 128 B read
DBG_RD_MSGS, DBG_WR_MSGS = 4, 3          # one XDATA byte over 0x35: stage hi + lo + (index + read) / stage hi + data + commit
LINK_MSGS = 10 + 2 * DBG_RD_MSGS + 7     # dbg_link.linked: on (NAK probe, VCP E3, 8-message 'AD' probe), ucHold before / after, off (test byte + 2 checks)
LINK_WAIT_S = 2 * 0.050                  # MCCS waits of on + off (dbg_link.MCCS_WAIT_S)
# settings_cli.Box (#412): box reads are one 0x3C block (write + read); one poll per call (the firmware answers within a message)
BLK_MSGS = 2
BOX_GET_MSGS = 2 * DBG_WR_MSGS + BLK_MSGS                 # code + cmd, one poll (get / row page)
BOX_SET_MSGS = 4 * DBG_WR_MSGS + BLK_MSGS                 # code + value lo / hi + cmd, one poll
BOX_PRE_MSGS = BLK_MSGS                                   # first call of a run: magic + seq
CHG_MSGS, CHG_ACK_MSGS = BLK_MSGS, 4 * DBG_WR_MSGS        # _set_chg read; ack lo / hi + ack_req + host token
BOX_PASS_S = 0.003                       # per mailbox call: the main loop serves the box once per pass (~3 ms, settings_cli POLLS)
DDR_BURST_MSGS = BLK_MSGS + 5 * DBG_WR_MSGS + BLK_MSGS + BLK_MSGS   # dram_log.ddr_reader: CMD idle poll, 5 port writes, READ_FLAG poll, 16 B block (#413)
DDR_FIXED_BURSTS = 2                     # dram_log.snapshot: DDR header + the entry before the XDATA write index
NOTE_BURSTS = 8                          # ddr_note_read.read_line: one note text = AWTO_DDRN_BURSTS bursts
NOTE_TEXTS = 1                           # note texts per job in the model (98 s run, #416: one); each further note adds NOTE_BURSTS
SYNC_XDATA_MSGS = 60                     # ring header + 32-line tail (344 B = 15 blocks x 3) + host time, boot base, episode start, note
SYNC_TAIL = 32                           # sync_log.V4_TAIL: the newest lines come from XDATA, not the DDR
HEALTH_MSGS = 148                        # fw_probe + unit_health: 66 transfers traced on unit 3, 2026-12-02 12:20 (<= 2 messages each) + fw_probe
HEALTH_WAIT_S = 3 * 1.0 + 1.2 + 0.5 + 0.1   # unit_health: RATE_REPEATS x RATE_WINDOW_S, headroom wait, CONSUME_WAIT_S, diag retry
DDCUTIL_S, DDCUTIL_MSGS = 1.37, 4        # one ddcutil get/set: worst call (docs/ddc-control.md 2026-11-04); EDID + request + reply
NOTE_WAIT_S = 0.32                       # host_note.NOTE_WAIT_S: the firmware takes the note in its next main pass
HOST_TIME_WAIT_S = 0.05 + 0.04           # host_time: WRITE_GAP_S + REPLY_WAIT_S
KVM_WAIT_S = 4 * 0.040                   # kvm: REPLY_WAIT_S before up to READ_TRIES reads + the gap after a get
HDR = ROOT / "fw/sdk/Project/Header/RL6449_Project.h"


def hdr_int(name: str, default: int) -> int:
    import re
    try:
        m = re.search(rf"^#define\s+{name}\s+(\d+)", HDR.read_text(), re.MULTILINE)
    except OSError:
        return default
    return int(m.group(1)) if m else default


def synclog_entries(args: list[str]) -> tuple[int, str]:
    """(DDR entries a `dev.py synclog ARGS` read may fetch at most, what decides it)"""
    x = list(args)
    if "--dram" in x:
        cnt = _take(list(x), "--count")
        if "--since" in x and cnt not in (None, True) and str(cnt).isdigit():
            return int(cnt), "--since A --count K: K entries"
        if any(f in x for f in ("--all", "--boot", "--since")):
            return hdr_int("AWTO_DLOG_SLOTS", 32768), "--all / --boot / --since: up to the whole DDR ring (AWTO_DLOG_SLOTS)"
        last = _take(x, "--last")
        return (int(last), "--last") if last not in (None, True) and str(last).isdigit() else (64, "--dram default --last 64")
    if "--whole" in x:
        return hdr_int("AWTO_SYNC_N", 88), "--whole: the ring view (AWTO_SYNC_N)"
    return hdr_int("AWTO_SYNC_WRAP", 176) - 1, "one episode: up to the seq window (AWTO_SYNC_WRAP - 1) from the DDR"


def unit_bus(unit) -> tuple[float, int]:
    """(i2cbus.msg_cost_s, display buses a bus scan reads) of a unit (number or devices.json dict), from sysfs only"""
    import i2cbus
    u = unit if isinstance(unit, dict) else None
    if u is None:
        try:
            u = json.loads((ROOT / "scripts/devices.json").read_text())["units"].get(str(unit))
        except (OSError, ValueError, KeyError):
            u = None
    try:
        nb = len(i2cbus.list_buses(display_only=True))
    except OSError:
        nb = 0
    return (i2cbus.unit_msg_cost_s(u) if u else i2cbus.msg_cost_s("")), nb


def _positional(args: list[str]) -> list[str]:
    """args without the flags dev.py / the worker add (--unit N, --map F, --dp, --no-confirm)"""
    x = list(args)
    for f in ("--unit", "--map"):
        _take(x, f)
    return [a for a in x if a not in ("--dp", "--no-confirm")]


def job_msgs(cmd: list[str], nbuses: int) -> tuple[int, float, str]:
    """(I2C messages, fixed waits s, what) of one unit job; cmd = [dev.py command | 'kvm' | 'host_time', args...]"""
    name, args = str(cmd[0]), [str(a) for a in cmd[1:]]
    scan = nbuses * EDID_MSGS                                 # dev.py _bus / _live_bus: EDID of every display bus (NVIDIA has no link)
    live = scan + 1 + EDID_MSGS                               # + 0x37 ACK + the script's own require_unit
    pos = _positional(args)
    if name == "settings":
        return settings_msgs(pos, _take(list(args), "--unit"), live)
    if name == "synclog":
        n, why = synclog_entries(args)
        ddr = n if "--dram" in args else max(0, n - SYNC_TAIL)
        more = (DDR_FIXED_BURSTS if "--dram" in args else 0) + NOTE_TEXTS * NOTE_BURSTS
        return (live + LINK_MSGS + SYNC_XDATA_MSGS + (ddr + more) * DDR_BURST_MSGS, LINK_WAIT_S,
                f"{ddr} DDR entries + {more} header / note bursts; {why}")
    if name == "note":
        text = pos[-1] if pos else ""
        m = 7 + 3 * DBG_WR_MSGS + (3 + len(text)) * DBG_WR_MSGS + 7 * 2    # counter, console + cmd, tag/len/text, two counter polls
        return live + LINK_MSGS + m, LINK_WAIT_S + NOTE_WAIT_S, f"note of {len(text)} chars"
    if name == "health":
        return live + 2 * LINK_MSGS + HEALTH_MSGS, 2 * LINK_WAIT_S + HEALTH_WAIT_S, "fw_probe + unit_health, each linked"
    if name == "ddc":
        n = max(1, len(pos) - 1) if pos[:1] == ["get"] else 1
        return scan + n * DDCUTIL_MSGS, n * DDCUTIL_S, f"{n} ddcutil call(s)"
    if name == "i2c":
        return live + 3, 0.0, "one raw transfer"
    if name == "kvm":
        import kvm
        get = 1 + 3 if (pos[:1] and pos[0] in ("next", "here")) or "--verify" in args else 0
        return (scan + 1 + EDID_MSGS + 1 + get, kvm.LOOKUP_S + (KVM_WAIT_S if get else 0.0),
                "worker start + bus scan + VCP 0x60 set" + (" + get" if get else ""))
    if name == "host_time":
        return scan + 1 + 3, HOST_TIME_WAIT_S, "bus scan + table write + VCP get"
    return live + LINK_MSGS, LINK_WAIT_S + DDCUTIL_S, f"{name}: not modelled (bus scan + link + one ddcutil call)"


def paged_image(unit) -> bool:
    """the unit's flashed image has the #412 row pages + change map (map symbol _set_chg); unknown unit / image = False"""
    if unit in (None, True):
        return False
    try:
        import flash_registry
        u = json.loads((ROOT / "scripts/devices.json").read_text())["units"][str(unit)]
        cur = flash_registry.current(u["serial"])
        return bool(cur) and " _set_chg" in Path(cur["map"]).read_text(errors="replace")
    except (OSError, ValueError, KeyError, TypeError):
        return False


def settings_msgs(pos: list[str], unit, live: int) -> tuple[int, float, str]:
    """(messages, waits, what) of one `dev.py settings SUB` job (settings_cli.py); list / changes: worst case = every row"""
    import settings_table as T
    sub = pos[0] if pos else "list"
    rows = sum(r["type"] != "action" for r in T.ROWS)
    base = live + LINK_MSGS + BOX_PRE_MSGS + BOX_GET_MSGS                     # + schema
    if sub in ("list", "changes") and paged_image(unit):
        import settings_cli
        pages = -(-len(T.ROWS) // settings_cli.PAGE_ROWS)
        m = CHG_MSGS + pages * BOX_GET_MSGS + (CHG_MSGS + CHG_ACK_MSGS if sub == "changes" else 0)
        return base + m, LINK_WAIT_S + (1 + pages) * BOX_PASS_S, f"settings {sub}: schema + {pages} row pages (worst case: every row)"
    per = {"list": rows, "changes": rows, "get": len(pos[1:])}.get(sub)
    if per is not None:
        return (base + per * (BOX_SET_MSGS + BOX_GET_MSGS), LINK_WAIT_S + (1 + 2 * per) * BOX_PASS_S,
                f"settings {sub}: schema + {per} rows x (select + get)")
    calls = 3 if sub == "set" else 1                                          # select, set, confirm / one VCP 0xE3 command
    return base + calls * BOX_SET_MSGS, LINK_WAIT_S + (1 + calls) * BOX_PASS_S, f"settings {sub}: schema + {calls} mailbox calls"


def job_limit(cmd: list[str], cost_s: float, nbuses: int) -> tuple[float, str]:
    """(limit s, the arithmetic) of one unit job on a bus costing cost_s per message"""
    msgs, waits, what = job_msgs(cmd, nbuses)
    lim = round(LIMIT_MULT * (HOST_S + waits + msgs * cost_s), 1)
    return lim, f"{LIMIT_MULT} x ({HOST_S} s + {waits:.2f} s waits + {msgs} msgs x {cost_s * 1000:.1f} ms) = {lim} s ({what})"


def job_cmd(argv: list) -> list[str]:
    """worker argv (python dev.py CMD ... / python scripts/kvm.py ... / python scripts/host_time.py ...) -> [CMD, args...]"""
    a = [str(x) for x in argv]
    for i, x in enumerate(a):
        stem = Path(x).name
        if stem == "dev.py":
            return a[i + 1:]
        if stem in ("kvm.py", "host_time.py"):
            return [stem[:-3], *a[i + 1:]]
    return a


def synclog_limit(args: list[str], cost_s: float, nbuses: int) -> tuple[float, str]:
    """(limit s, the arithmetic) of one synclog job"""
    return job_limit(["synclog", *args], cost_s, nbuses)


PROGRESS_N = 100                         # dram_log.PROGRESS_N: a --dram read prints "dram log: K of N entries read" every 100 entries


def synclog_stall_s(args: list[str], cost_s: float) -> float | None:
    """--dram reads print progress: no line for 1.25 x (HOST_S + PROGRESS_N bursts) = stalled (TERM, rc 124). Others: None"""
    return round(LIMIT_MULT * (HOST_S + PROGRESS_N * DDR_BURST_MSGS * cost_s), 1) if "--dram" in args else None


def term_grace_s(cost_s: float) -> float:
    """TERM -> KILL wait of an expired job: dev.py's finally turns the debug link off (ucHold read, a console close,
    dbg_link.off worst case: OFF_ATTEMPTS x (window + test byte, check and test-byte read messages)). Expiry: KILL, link left to
    the firmware timer (dbg_link.DEFAULT_MIN)."""
    import dbg_link
    off = dbg_link.OFF_ATTEMPTS * (dbg_link.OFF_WINDOW_S + (DBG_WR_MSGS + 1 + 8 + DBG_RD_MSGS + 1) * cost_s)
    return round(LIMIT_MULT * (2 * DBG_RD_MSGS * cost_s + 2 * dbg_link.CLOSE_LIMIT_S + off), 1)


def request_jobs(method: str, params: dict) -> list[list[str]]:
    """the unit jobs one port request queues (control_port m_*), as job_msgs commands"""
    p = params
    if method == "get":
        return [["settings", "list"]] if p.get("all") else [["settings", "get", str(p.get("name", ""))]]
    if method == "set":
        return [["settings", "set", str(p.get("name", "")), str(p.get("value", ""))], ["settings", "get", str(p.get("name", ""))], ["settings", "save"]]
    if method == "save":
        return [["settings", "save"]]
    if method == "vcp":
        return [["ddc", "get", *map(str, p.get("codes", []))]] if p.get("op", "get") == "get" else [["ddc", "set", "x", "x"], ["ddc", "get", "x"]]
    if method == "synclog":
        return [["synclog", *(["--whole"] if p.get("whole", True) else [])]]
    if method == "note":
        return [["note", str(p.get("text", ""))]]
    if method in ("i2c", "health", "host_time"):
        return [[method]]
    if method == "kvm":
        return [["kvm", str(p.get("target", "")), "--verify"]]
    return []


def request_limit_s(method: str, params: dict) -> float:
    """server wait for one request: SERVER_LIMIT_S (queueing, meta requests) + the limits of the unit jobs it queues"""
    jobs = request_jobs(method, params)
    if not jobs:
        return SERVER_LIMIT_S
    cost, nb = unit_bus(params.get("unit"))
    return round(SERVER_LIMIT_S + sum(job_limit(c, cost, nb)[0] for c in jobs), 1)


class GuiError(Exception):
    pass


class GuiUnavailable(GuiError):
    pass


class PortCannotCarry(GuiError):
    pass


def socket_path() -> Path:
    env = os.environ.get("AWTO_GUI_SOCKET")
    if env:
        return Path(env)
    run = os.environ.get("XDG_RUNTIME_DIR")
    return Path(run) / "awto-gui.sock" if run else ROOT / "tmp" / "run" / "awto-gui.sock"


def check_socket(path: Path) -> None:
    """refuse a socket that is not ours or is open to others (a planted socket would receive our commands)"""
    st = path.stat()
    if not stat.S_ISSOCK(st.st_mode):
        raise GuiError(f"{path} is not a socket")
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise GuiError(f"{path}: owner uid {st.st_uid} mode {stat.S_IMODE(st.st_mode):04o}; refusing (need our uid, mode 0600)")


class Client:
    def __init__(self, path: Path | None = None, timeout: float = CLIENT_LIMIT_S):
        self.path = Path(path or socket_path())
        self.timeout = timeout
        self.n = 0
        try:
            check_socket(self.path)
        except FileNotFoundError as e:
            raise GuiUnavailable(f"no control port at {self.path}") from e
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(timeout)
        try:
            self.s.connect(str(self.path))
        except OSError as e:
            self.s.close()
            raise GuiUnavailable(f"control port {self.path} does not answer: {e}") from e
        self.buf = b""                       # own line buffer: a makefile() reader is dead after its first timeout (OSError on the next read)

    def close(self):
        self.s.close()

    def readline(self) -> bytes:
        """one line, b"" when the peer closed; TimeoutError after the socket timeout with the buffer kept (the next call continues)"""
        while b"\n" not in self.buf:
            chunk = self.s.recv(65536)
            if not chunk:
                rest, self.buf = self.buf, b""
                return rest
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line + b"\n"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def call(self, method: str, params: dict | None = None) -> dict:
        """one request, one reply: {"ok", "result" | "error", "elapsed_ms", ...}"""
        self.n += 1
        self.s.sendall(json.dumps({"id": self.n, "method": method, "params": params or {}}).encode() + b"\n")
        try:
            line = self.readline()
        except TimeoutError as e:
            raise GuiError(f"{method}: no reply in {self.timeout} s") from e
        if not line:
            raise GuiError(f"{method}: the app closed the connection")
        return json.loads(line)

    def events(self):
        """after subscribe(): yields event dicts until the connection ends; None on a read timeout"""
        while True:
            try:
                line = self.readline()
            except TimeoutError:
                yield None
                continue
            if not line:
                return
            yield json.loads(line)


def try_call(path: Path, method: str, params: dict, timeout: float = PING_S) -> dict | None:
    try:
        with Client(path, timeout) as c:
            return c.call(method, params)
    except (GuiError, OSError, ValueError):
        return None


GIT_LIMIT_S = 2                          # local `git rev-parse` ~5 ms; 2 s = a cold exec on a loaded box (as _repo.py). Expiry: head "?"


def git_head(root: Path | None = None) -> str:
    """short HEAD of a tree ('?' when git does not answer)"""
    try:
        r = subprocess.run(["git", "-C", str(root or ROOT), "rev-parse", "--short=10", "HEAD"], capture_output=True, text=True,
                           timeout=GIT_LIMIT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return "?"
    return (r.stdout.strip() or "?") if r.returncode == 0 else "?"


def tree_of(ping: dict) -> str:
    return f"{ping.get('root', '?')} @{ping.get('head', '?')}"


def app_live(path: Path | None = None) -> bool:
    r = try_call(Path(path or socket_path()), "ping", {})
    return bool(r and r.get("ok"))


# --- argument helpers
def _take(extra: list[str], flag: str, default=None):
    if flag in extra:
        i = extra.index(flag)
        extra.pop(i)
        if i < len(extra) and not extra[i].startswith("--"):
            return extra.pop(i)
        return True
    return default


def _flag(extra: list[str], flag: str) -> bool:
    if flag in extra:
        extra.remove(flag)
        return True
    return False


# --- `dev.py gui`
SUBCOMMANDS = ("ping", "list", "state", "select", "get", "set", "save", "kvm", "saver", "run", "health", "status", "synclog", "note", "host-time",
               "vcp", "i2c", "drag", "flash-status", "events", "quit")


def parse_gui(argv: list[str], default_unit: str | None = None) -> tuple[list[tuple[str, dict]], dict]:
    """`dev.py gui` arguments -> (requests, options). Two spellings:
    command form   gui [--serial S|--unit N] get volume | set mute on | kvm hdmi-1 | i2c 0x34 0x22 --read 2 ...
    flag form      gui --serial S --kvm hdmi-1 --save   (actions run in the order given; --save verifies what was set before it)"""
    x = list(argv)
    opts = {"json": _flag(x, "--json"), "timeout": _take(x, "--timeout")}
    p: dict = {}
    if (v := _take(x, "--serial")) not in (None, True):
        p["serial"] = v
    if (v := _take(x, "--unit")) not in (None, True):
        p["unit"] = v
    if _flag(x, "--dp"):
        p["link"] = "dp"
    _flag(x, "--hdmi")
    confirm = _flag(x, "--confirm")
    if default_unit and "serial" not in p and "unit" not in p and not (x and x[0] in ("ping", "list", "state", "quit", "events", "select")):
        p["unit"] = default_unit                             # like every dev.py command: the first test unit, never a working screen
    if x and x[0] in SUBCOMMANDS:
        return [(*_command_form(x, p, confirm),)], opts
    return _flag_form(x, p, confirm), opts


def _command_form(x: list[str], p: dict, confirm: bool) -> tuple[str, dict]:
    c, a = x[0], x[1:]
    m = c.replace("-", "_")
    try:
        if c in ("ping", "list", "state", "quit", "health", "status", "host-time", "events"):
            return ("subscribe" if c == "events" else m), p
        if c == "select":
            q = dict(p)
            if (v := _take(a, "--page")) is not None:
                q["page"] = v
            if (v := _take(a, "--row")) is not None:
                q["row"] = v
            if a and a[0] in (str(n) for n in range(1, 10)):
                q["unit"] = a[0]
            return "select", q
        if c == "get":
            if a == ["--all"]:
                return "get", {**p, "all": True}
            if a == ["--quick"]:
                return "get", {**p, "quick": True}
            return "get", {**p, "names": a}
        if c in ("set", "run"):
            if c == "set" and len(a) != 2:
                raise PortCannotCarry("set NAME VALUE")
            return "set", {**p, "name": a[0], **({"value": a[1]} if len(a) > 1 else {}), "confirm": confirm}
        if c == "drag":
            steps, step_ms = _take(a, "--steps"), _take(a, "--step-ms")
            return "drag", {**p, "name": a[0], "from": a[1], "to": a[2], **({"steps": steps} if steps not in (None, True) else {}),
                            **({"step_ms": step_ms} if step_ms not in (None, True) else {})}
        if c == "save":
            return "save", {**p, "verify": a}
        if c == "kvm":
            return "kvm", {**p, "target": a[0]}
        if c == "saver":
            return "saver", {**p, **({"stop": True} if a == ["stop"] else {"name": a[0]})}
        if c == "synclog":
            return "synclog", {**p, "whole": "--whole" in a, "json": "--json" in a}
        if c == "note":
            return "note", {**p, "text": a[0], "open_console": "--open-console" in a}
        if c == "vcp":
            return "vcp", {**p, "op": "get", "codes": a[1:]} if a[0] == "get" else {**p, "op": "set", "code": a[1], "value": a[2], "readback": True}
        if c == "i2c":
            r = _take(a, "--read")
            return "i2c", {**p, "addr": a[0], "write": a[1:], **({"read": int(r)} if r not in (None, True) else {})}
        if c == "flash-status":
            return "flash_status", p
    except IndexError as e:
        raise PortCannotCarry(f"gui {c}: missing argument") from e
    raise PortCannotCarry(f"gui {c}: unknown")


def _flag_form(x: list[str], p: dict, confirm: bool) -> list[tuple[str, dict]]:
    reqs: list[tuple[str, dict]] = []
    set_names: list[str] = []
    i = 0
    one = {"--volume": "volume", "--mute": "mute", "--brightness": "brightness"}
    while i < len(x):
        f = x[i]
        nxt = x[i + 1] if i + 1 < len(x) else None
        if f == "--kvm" and nxt:
            reqs.append(("kvm", {**p, "target": nxt}))
            set_names.append("input")
            i += 2
        elif f in one and nxt is not None:
            reqs.append(("set", {**p, "name": one[f], "value": nxt, "confirm": confirm}))
            set_names.append(one[f])
            i += 2
        elif f == "--set" and nxt and "=" in nxt:
            k, v = nxt.split("=", 1)
            reqs.append(("set", {**p, "name": k, "value": v, "confirm": confirm}))
            set_names.append(k)
            i += 2
        elif f == "--get" and nxt:
            reqs.append(("get", {**p, "names": [nxt]}))
            i += 2
        elif f == "--saver" and nxt:
            reqs.append(("saver", {**p, "name": nxt} if nxt != "stop" else {**p, "stop": True}))
            i += 2
        elif f == "--save":
            reqs.append(("save", {**p, "verify": list(dict.fromkeys(set_names))}))
            i += 1
        elif f in ("--health", "--synclog", "--state", "--list"):
            reqs.append((f[2:], p))
            i += 1
        elif f == "--i2c":
            j = i + 1
            args = []
            while j < len(x) and not (x[j].startswith("--") and not x[j].lstrip("-").isdigit()):
                args.append(x[j])
                j += 1
            r = None
            if j < len(x) and x[j] == "--read" and j + 1 < len(x):
                r, j = int(x[j + 1]), j + 2
            if not args:
                raise PortCannotCarry("--i2c ADDR [BYTES...] [--read N]")
            reqs.append(("i2c", {**p, "addr": args[0], "write": args[1:], **({"read": r} if r else {})}))
            i = j
        else:
            raise PortCannotCarry(f"gui: unknown argument {f!r}")
    if not reqs:
        raise PortCannotCarry("gui: nothing to do; see ./dev.py gui --help")
    return reqs


def run_gui(argv: list[str], default_unit: str | None = None, path: Path | None = None, say=print) -> int:
    reqs, opts = parse_gui(argv, default_unit)
    path = Path(path or socket_path())
    r = try_call(path, "ping", {})
    if not (r and r.get("ok")):
        raise GuiUnavailable(f"no GUI window answers on {path}; start it: python3 tools/osd_editor/run.py --monitor "
                             f"(dev.py never starts it; unit commands do not need it, #376)")
    if Path(r["result"].get("root") or ROOT).resolve() != ROOT.resolve():
        say(f"gui: the window runs {tree_of(r['result'])}; this call is from {ROOT} (its code, not this tree's, serves it)")
    rc = 0
    if reqs[0][0] == "subscribe":
        with Client(path, None) as c:
            c.call("subscribe")
            for ev in c.events():
                if ev:
                    say(json.dumps(ev))
        return 0
    with Client(path, float(opts["timeout"]) if opts["timeout"] not in (None, True) else CLIENT_LIMIT_S) as c:
        for method, params in reqs:
            rep = c.call(method, params)
            if opts["json"]:
                say(json.dumps(rep))
            else:
                ms = rep.get("elapsed_ms")
                if rep.get("ok"):
                    say(f"ok {method} {json.dumps(rep.get('result'))} ({ms} ms)")
                else:
                    say(f"error {method}: {rep.get('error')} ({ms} ms)")
            if not rep.get("ok"):
                rc = 1
                break                                        # a failed step stops the sequence: --save must not follow a failed set
    return rc
