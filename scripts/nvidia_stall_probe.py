#!/usr/bin/env python3
"""Desktop-stall probe for I2C-over-AUX jobs on the NVIDIA card (awto-ddc#406). Read-only: EDID reads at 0x50 only.

Subcommands:
  sample  --secs N                       sample desktop responsiveness (no load); needs /usr/bin/python3 (gi)
  load    --kind K --rate R --secs N     EDID read loop on unit 3's bus; logs per-message start/end
  run     [--secs N]                     matrix: sample + load per condition, summary table
  control                                known 30 ms busy event inside the sampler, to prove detection

Probes (3 threads, each loops with a 5 ms period; all timestamps CLOCK_MONOTONIC):
  mutter : Properties.Get PowerSaveMode on org.gnome.Mutter.DisplayConfig (served by gnome-shell's main loop)
  drm    : DRM_IOCTL_MODE_GETCRTC on /dev/dri/card1 (takes the kernel modeset locks)
  cpu    : sleep(5 ms) overshoot, scheduling control (no desktop/driver involvement)
Logs: ./tmp/logs/nvidia_stall_probe.log, per-run raw data ./tmp/logs/nvidia_stall_<tag>.json
"""
from __future__ import annotations

import argparse
import ctypes
import fcntl
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _repo import ROOT

LOG = ROOT / "tmp" / "logs" / "nvidia_stall_probe.log"
SERIAL = "AWT26110003"          # unit 3 (devices.json), found by EDID serial on the NVIDIA adapters
PERIOD_S = 0.005                # sample period: 5 ms = 1/4 of the 21 ms message, resolves a 1-message stall
DRM_DEV = "/dev/dri/card1"
KINDS = ("w1", "r128", "r255", "idx128")    # 1 B write | 128 B read | 255 B read | write [0] + 128 B read, one ioctl
KIND_PLAN = {"w1": [bytes([0])], "r128": [128], "r255": [255], "idx128": [bytes([0]), 128]}


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


# ---- samplers ---------------------------------------------------------------------------------------------
def _drm_ids(fd):
    ids = (ctypes.c_uint32 * 16)()
    buf = ctypes.create_string_buffer(64)
    ctypes.memmove(ctypes.byref(buf, 8), ctypes.byref(ctypes.c_uint64(ctypes.addressof(ids))), 8)
    ctypes.memmove(ctypes.byref(buf, 32 + 4), ctypes.byref(ctypes.c_uint32(16)), 4)
    fcntl.ioctl(fd, (3 << 30) | (64 << 16) | (0x64 << 8) | 0xA0, buf)
    n = int.from_bytes(buf.raw[36:40], "little")
    return list(ids)[:n]


def sampler_threads(stop: threading.Event, out: dict, busy_at: float | None = None):
    """Return started threads; out[name] = list of (t_start_ns, dt_ns)."""
    from gi.repository import Gio, GLib
    conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    args = GLib.Variant("(ss)", ("org.gnome.Mutter.DisplayConfig", "PowerSaveMode"))
    drm_fd = os.open(DRM_DEV, os.O_RDWR)
    crtc = _drm_ids(drm_fd)[0]
    crtc_buf = ctypes.create_string_buffer(104)

    def mutter():
        while not stop.is_set():
            t = time.monotonic_ns()
            conn.call_sync("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                           "org.freedesktop.DBus.Properties", "Get", args, None, Gio.DBusCallFlags.NONE, 5000, None)
            out["mutter"].append((t, time.monotonic_ns() - t))
            time.sleep(PERIOD_S)

    def drm():
        while not stop.is_set():
            ctypes.memset(crtc_buf, 0, 104)
            crtc_buf[8 + 4:8 + 8] = crtc.to_bytes(4, "little")
            t = time.monotonic_ns()
            fcntl.ioctl(drm_fd, (3 << 30) | (104 << 16) | (0x64 << 8) | 0xA1, crtc_buf)
            out["drm"].append((t, time.monotonic_ns() - t))
            time.sleep(PERIOD_S)

    def cpu():
        while not stop.is_set():
            t = time.monotonic_ns()
            time.sleep(PERIOD_S)
            out["cpu"].append((t, time.monotonic_ns() - t - int(PERIOD_S * 1e9)))   # overshoot only

    ths = [threading.Thread(target=f, daemon=True) for f in (mutter, drm, cpu)]
    for k in ("mutter", "drm", "cpu"):
        out[k] = []
    for t in ths:
        t.start()
    return ths


def pct(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, int(len(s) * p / 100))] if s else 0.0


def lag(samples):
    """(t, lag): lag = max(call latency, start-to-start interval - period): catches a stall inside the call and between calls."""
    out = []
    for i, (t, dt) in enumerate(samples):
        iv = samples[i + 1][0] - t - int(PERIOD_S * 1e9) if i + 1 < len(samples) else 0
        out.append((t, max(dt, iv)))
    return out


def stats(samples):
    samples = lag(samples)
    ms = [dt / 1e6 for _, dt in samples]
    return {"n": len(ms), "med": round(pct(ms, 50), 2), "p99": round(pct(ms, 99), 2), "max": round(max(ms, default=0), 2),
            "n_gt10": sum(1 for x in ms if x > 10)}


def cmd_sample(a) -> None:
    stop, out = threading.Event(), {}
    ths = sampler_threads(stop, out)
    time.sleep(a.secs)       # sampling window, set by caller
    stop.set()
    for t in ths:
        t.join(2)
    if a.out:
        Path(a.out).write_text(json.dumps(out))
    log(f"sample {a.secs}s " + json.dumps({k: stats(v) for k, v in out.items()}))


def cmd_control(a) -> None:
    """Known event: a 30 ms GIL-holding usleep 3 times (t = 1, 2, 3 s). All three probes must report ~30 ms gaps.
    Proves the sampling/analysis pipeline only; a gnome-shell main-loop stall cannot be injected without touching the desktop."""
    stop, out = threading.Event(), {}
    ths = sampler_threads(stop, out)
    t0 = time.monotonic_ns()
    for _ in range(3):
        time.sleep(1)
        ctypes.PyDLL(None).usleep(30000)    # PyDLL keeps the GIL: every probe thread stalls for 30 ms
    time.sleep(1)
    stop.set()
    for t in ths:
        t.join(2)
    for k, v in out.items():
        log(f"control {k}: {json.dumps(stats(v))} big(>10ms)={[(round((t - t0) / 1e6), round(d / 1e6, 1)) for t, d in v if d > 10e6]}")


# ---- load -----------------------------------------------------------------------------------------------
def find_bus() -> int:
    import i2cbus
    for b in i2cbus.list_buses(display_only=True):
        if i2cbus.adapter_name(b).startswith("NVIDIA") and i2cbus.edid_serial(b) == SERIAL:
            return b
    raise SystemExit(f"no NVIDIA bus with EDID serial {SERIAL}")


def cmd_load(a) -> None:
    import i2cbus
    bus = a.bus or find_bus()
    kind, gap = a.kind, (1.0 / a.rate if a.rate else 0.0)
    plan = KIND_PLAN[kind]
    msgs = []
    end = time.monotonic() + a.secs
    nxt = time.monotonic()
    with i2cbus.Bus(bus) as b:
        while time.monotonic() < end:
            t = time.monotonic_ns()
            try:
                b.ops(0x50, plan)
                ok = 1
            except OSError:
                ok = 0
            msgs.append((t, time.monotonic_ns(), ok))
            if gap:
                nxt += gap
                d = nxt - time.monotonic()
                if d > 0:
                    time.sleep(d)       # rate limit: fixed schedule, gap = 1/rate
    Path(a.out).write_text(json.dumps(msgs))
    dur = [(e - s) / 1e6 for s, e, _ in msgs]
    log(f"load bus={bus} kind={kind} rate={a.rate} n={len(msgs)} ok={sum(m[2] for m in msgs)} "
        f"msg ms med={pct(dur, 50):.1f} max={max(dur, default=0):.1f}")


# ---- orchestrate --------------------------------------------------------------------------------------------
def analyse(samples, msgs, probe):
    """Per probe sample > 8 ms: does it overlap a message window; gap vs message duration."""
    if not msgs:
        return {}
    samples = lag(samples)
    wins = [(s, e) for s, e, _ in msgs]
    big = [(t, dt) for t, dt in samples if dt > 8e6]
    inside = 0
    for t, dt in big:
        if any(s < t + dt and e > t for s, e in wins):
            inside += 1
    dur = [(e - s) / 1e6 for s, e in wins]
    return {"msg_ms_med": round(pct(dur, 50), 1), "gaps_gt8": len(big), "gaps_overlapping_msg": inside}


def cmd_run(a) -> None:
    py = sys.executable
    me = str(Path(__file__).resolve())
    tmp = ROOT / "tmp" / "logs"
    tmp.mkdir(parents=True, exist_ok=True)
    conds = [("baseline", None, 0)]
    for kind in a.kinds.split(","):
        for rate in (float(r) for r in a.rates.split(",")):
            conds.append((f"{kind}@{'max' if rate == 0 else rate}", kind, rate))
    rows = []
    for name, kind, rate in conds:
        tag = name.replace("@", "_")
        sj, lj = tmp / f"nvidia_stall_{tag}_s.json", tmp / f"nvidia_stall_{tag}_l.json"
        sp = subprocess.Popen([py, me, "sample", "--secs", str(a.secs), "--out", str(sj)])
        lp = None
        if kind:
            lp = subprocess.Popen([py, me, "load", "--kind", kind, "--rate", str(rate), "--secs", str(a.secs - 2),
                                   "--out", str(lj), "--bus", str(a.bus)])    # load starts with the sampler, ends 2 s early
        sp.wait()
        if lp:
            lp.wait()
        s = json.loads(Path(sj).read_text())
        m = json.loads(Path(lj).read_text()) if lp else []
        row = {"cond": name, **{k: stats(s[k]) for k in ("mutter", "drm", "cpu")}}
        for k in ("mutter", "drm"):
            row[k + "_an"] = analyse(s[k], m, k)
        rows.append(row)
        log("RESULT " + json.dumps(row))
    log("=== summary (ms): cond | mutter med/p99/max | drm med/p99/max | cpu max | msg ms")
    for r in rows:
        mu, dr, cp = r["mutter"], r["drm"], r["cpu"]
        log(f"{r['cond']:14} | {mu['med']}/{mu['p99']}/{mu['max']} (n>10: {mu['n_gt10']}) | "
            f"{dr['med']}/{dr['p99']}/{dr['max']} (n>10: {dr['n_gt10']}) | {cp['max']} | {r['mutter_an'].get('msg_ms_med', '-')}")


def cmd_yield(a) -> None:
    """One condition: sampler + back-to-back load through i2cbus.Bus with AWTO_I2C_YIELD_MS=--ms (unset = shipped default)."""
    bus = a.bus or find_bus()
    env = dict(os.environ)
    if a.ms is not None:
        env["AWTO_I2C_YIELD_MS"] = str(a.ms)
    me = str(Path(__file__).resolve())
    tmp = ROOT / "tmp" / "logs"
    tag = f"yield_{'default' if a.ms is None else a.ms}"
    sj, lj = tmp / f"nvidia_stall_{tag}_s.json", tmp / f"nvidia_stall_{tag}_l.json"
    sp = subprocess.Popen([sys.executable, me, "sample", "--secs", str(a.secs), "--out", str(sj)])
    time.sleep(1)      # sampler start-up (D-Bus + DRM open) before the load begins
    lp = subprocess.Popen([sys.executable, me, "load", "--kind", a.kind, "--secs", str(a.secs - 2), "--out", str(lj),
                           "--bus", str(bus)], env=env)
    sp.wait(); lp.wait()
    s, m = json.loads(Path(sj).read_text()), json.loads(Path(lj).read_text())
    lg = [dt / 1e6 for _, dt in lag(s["mutter"])]
    stalled = sum(x for x in lg if x > 8) / 1000
    nmsg = len(m) * len(KIND_PLAN[a.kind])
    dur = (m[-1][1] - m[0][0]) / 1e9
    log(f"YIELD ms={a.ms} kind={a.kind} med={pct(lg, 50):.2f} p99={pct(lg, 99):.1f} max={max(lg):.1f} "
        f"stalled>8ms={stalled:.2f}s of {a.secs:g}s ({100 * stalled / a.secs:.1f}%) ops/s={len(m) / dur:.1f} msgs/s={nmsg / dur:.1f} "
        f"fail={sum(1 for x in m if not x[2])}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample"); s.add_argument("--secs", type=float, default=10); s.add_argument("--out")
    sub.add_parser("control")
    l = sub.add_parser("load"); l.add_argument("--kind", choices=KINDS, default="r128")
    l.add_argument("--rate", type=float, default=0, help="messages/s, 0 = back to back"); l.add_argument("--secs", type=float, default=10)
    l.add_argument("--bus", type=int, default=0); l.add_argument("--out", required=True)
    r = sub.add_parser("run"); r.add_argument("--secs", type=float, default=20)
    r.add_argument("--kinds", default="w1,r128,r255,idx128"); r.add_argument("--rates", default="0,50,10,1")
    r.add_argument("--bus", type=int, default=0)
    y = sub.add_parser("yield"); y.add_argument("--ms", type=float, default=None); y.add_argument("--secs", type=float, default=16)
    y.add_argument("--kind", choices=KINDS, default="idx128"); y.add_argument("--bus", type=int, default=0)
    a = p.parse_args()
    if a.cmd == "run" and not a.bus:
        a.bus = find_bus()
        log(f"unit 3 ({SERIAL}) on NVIDIA bus {a.bus}")
    {"sample": cmd_sample, "load": cmd_load, "run": cmd_run, "control": cmd_control, "yield": cmd_yield}[a.cmd](a)


if __name__ == "__main__":
    main()
