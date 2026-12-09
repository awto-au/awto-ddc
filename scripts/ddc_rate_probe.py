#!/usr/bin/env python3
"""DDC clock sweep, READS only (#433): time per transfer + errors per rate on one unit's HDMI DDC bus.

usage: ddc_rate_probe.py --bus 17 --unit AWT26110001 [--rates 100,400,1000,2000] [--n 200]
  Per rate (i2cbus.fast_bus, module unloaded after each): n x each read below, compared with a 100 kHz reference.
  - edid128 / edid256: 0x50 offset 0, one write + repeated-start read (EDID served by the scaler's DDC hardware)
  - isp1 / isp3: ISP slave 0x4A, the read-only set of rtd_isp_probe (0x6F ISP control, 0x67-0x69 SPI read data)
  scl kHz = 128 B x 9 clocks / (t edid256 - t edid128): wire rate with the fixed per-transfer overhead removed.
Log: ./tmp/logs/ddc_rate_probe.log
"""
import argparse
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i2cbus
from _log import log_line

LOG = i2cbus.ROOT / "tmp" / "logs" / "ddc_rate_probe.log"
EDID, ISP = 0x50, 0x4A
ISP_CTRL, ISP_RDATA = 0x6F, 0x67           # rtd_isp_probe.py read-only set
READS = {
    "edid128": (EDID, 0x00, 128),
    "edid256": (EDID, 0x00, 256),
    "isp1": (ISP, ISP_CTRL, 1),
    "isp3": (ISP, ISP_RDATA, 3),
}


def say(s: str) -> None:
    log_line(s, LOG)


def one(b: i2cbus.Bus, addr: int, reg: int, n: int) -> bytes:
    return b.ops(addr, [bytes([reg]), n])[0]


def sweep(bus: int, ref: dict, n: int) -> dict:
    out = {}
    with i2cbus.Bus(bus) as b:
        for k, (addr, reg, ln) in READS.items():
            ts, err, bad = [], 0, 0
            for _ in range(n):
                t = time.perf_counter()
                try:
                    d = one(b, addr, reg, ln)
                except OSError:
                    err += 1
                    continue
                ts.append(time.perf_counter() - t)
                bad += d != ref[k]
            out[k] = (statistics.median(ts) * 1e3 if ts else float("nan"), err, bad)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--unit", required=True, help="EDID serial the bus must carry")
    ap.add_argument("--rates", default="100,400,1000,2000")
    ap.add_argument("--n", type=int, default=200)
    a = ap.parse_args()
    i2cbus.require_unit(a.bus, a.unit)
    i2cbus.reset_rate()
    with i2cbus.Bus(a.bus) as b:
        ref = {k: one(b, *v) for k, v in READS.items()}
    say(f"bus {a.bus} ({i2cbus.adapter_name(a.bus)}, driver {i2cbus.adapter_driver(a.bus)}) unit {a.unit}, n={a.n}; "
        f"ref isp 0x6F={ref['isp1'].hex()} 0x67..69={ref['isp3'].hex()}")
    for khz in (int(r) for r in a.rates.split(",")):
        with i2cbus.fast_bus(a.bus, khz) as got:
            if got != khz:
                say(f"{khz} kHz: load gave {got} kHz: skipped")
                continue
            r = sweep(a.bus, ref, a.n)
        d = r["edid256"][0] - r["edid128"][0]
        scl = 128 * 9 / d if d > 0 else float("nan")       # bits / ms = kHz
        say(f"{khz} kHz: " + "  ".join(f"{k} {ms:.3f} ms err {e} bad {x}" for k, (ms, e, x) in r.items())
            + f"  scl ~{scl:.0f} kHz")
    i2cbus.reset_rate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
