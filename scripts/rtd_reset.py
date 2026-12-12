#!/usr/bin/env python3
"""Reboot the scaler MCU over the ISP slave 0x4A (no mains cycle): enter ISP (0x6F <- 0x80), then 0xEE <- 0x02.

usage: rtd_reset.py <bus> --serial AWT2611000N [--identity TEXT]
  Same reset the flasher sends at the end of every flash. Takes <1 s vs the 8 s relay OFF time.
  Does not help when 0x4A itself is silent (hard wedge): use `./dev.py power-cycle`.
Log: ./tmp/logs/rtd_reset.log (decoded) + rtd_reset.raw.log
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i2cbus
import rtd_proto
from rtd_flash_sector import Rtd

ISP_EN, ISP_EN_VAL = 0x6F, 0x80
RESET, RESET_VAL = 0xEE, 0x02


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bus", type=int)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--identity", default="", help="unit proven another way (EDID silent); logged")
    a = ap.parse_args()
    lg = rtd_proto.setup_logs("rtd_reset")
    i2cbus.require_unit(a.bus, a.serial, a.identity or None)
    isp = Rtd(a.bus)
    try:
        isp.write(ISP_EN, ISP_EN_VAL)
        if not isp.read(ISP_EN) & ISP_EN_VAL:
            lg.log(f"bus {a.bus}: ISP enable did not read back; resetting anyway")
    except OSError as e:
        lg.log(f"bus {a.bus}: ISP slave 0x4A not answering ({e}); use ./dev.py power-cycle")
        print(f"reset failed: 0x4A not answering ({e})")
        return 1
    try:
        isp.write(RESET, RESET_VAL)
    except OSError as e:
        # the reset cuts its own ACK: AMD AUX reports errno 110 although it happened (#474, #498; flasher: rtd_flash_image recover_isp)
        lg.log(f"bus {a.bus}: write 0xEE dropped ({e}); checking ISP enable is off")
        if not _reset_done(isp, lg):
            lg.log(f"bus {a.bus}: ISP enable still set after the dropped write: reset not done; use ./dev.py power-cycle")
            print(f"reset failed: 0xEE write dropped ({e}) and ISP still enabled")
            return 1
    lg.log(f"bus {a.bus}: scaler reset sent (0xEE <- 0x02)")
    print("scaler reset sent (0xEE <- 0x02)")
    return 0


# ISP enable (0x6F bit7) reads 0 once the MCU runs again; the slave may NAK while the scaler restarts.
# Expected: fw "warm reset" line at 42 ms after the reset (sync log, unit 2 2026-12-12); limit 1.25 x 0.5 s probes; expiry = not done.
RESET_CHECK_S = 0.6
RESET_CHECK_POLL_S = 0.02


def _reset_done(isp, lg) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < RESET_CHECK_S:
        try:
            if not isp.read(ISP_EN) & ISP_EN_VAL:
                lg.log(f"ISP enable off {time.monotonic() - t0:.2f} s after the dropped write: reset happened")
                return True
        except OSError:
            pass
        time.sleep(RESET_CHECK_POLL_S)
    return False


if __name__ == "__main__":
    sys.exit(main())
