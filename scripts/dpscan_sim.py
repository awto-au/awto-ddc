#!/usr/bin/env python3
"""DP Rx1 scan state machine in fw_sim (awto-ddc#438): one step per main-loop pass, no blocking frame wait inside the scan.

usage: AWTO_SIM_CORE=fast dpscan_sim.py BIN MAP [--hz 60] [--meas never|ok] [--instr 160000000] [--fn A,B]
- Boot with a DP source on D1 (fw_sim_dp's board: DP cable in, no HDMI). The SDK scan runs for real from the 2nd scramble
  setting on; stubbed: link checks in pre-detect (CDR / DFE / margin / align / decode), video stream / MSA / video info
  (the DP PHY and MSA decoder are not modelled), link training status forced to pass.
- Model (DpRx1Model): MN_MEAS (B858..B85C, regdb) done at the 2nd vertical BS (frame start) after meas_en rises, V / H BS-to-BS counts of --hz;
  VB-ID vblk (B901 bit 0) in the first 62 of 2222 lines of each frame (4K60 CVT-RB2: ~0.47 ms); PE flag (B8B7 b7) and FIFO flags (B821) write-1-to-clear, never raised.
  Auto-function now_af (P0_7D bit 0, regdb) clears at the 2nd frame start after it is set (#436).
- --meas never: meas_done never sets: the measure state must expire once (sync F2 3A) and the scan start over.
Report: measure stage (source found -> DISPLAY SETTING), g_ucAwtoMeasPre, the measured timing (g_stInputTimingData,
g_stMeasureSyncHV, g_stActiveRegion bytes: compare images for an identical result); per scan call (ScalerDpScanInputPort entry -> SysSourceJudge entry, wall ms + clk), calls, first call -> source found,
blocking waits (DelayXms / PollingFlagProc) inside scan calls. FAIL: a scan call over the 44.6 ms WDT warning (AWTO_WDT_THR),
no source found (ok), a missing expiry line (never). Log: tmp/logs/dpscan_sim.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import con_op_cost as COC
import fw_sim as S
from _log import Logger

LOG = S.ROOT / "tmp/logs/dpscan_sim.log"
D1, SOURCE_DP = 4, 4                    # Global.h _D1_INPUT_PORT, _SOURCE_DP
LT_PASS = 9                             # ScalerCommonSyncCommonInclude.h _DP_NORMAL_LINK_TRAINING_PASS
M2PLL_KHZ, IOSC_KHZ, XTAL_KHZ = 372_000, 28_000, 14_318   # _GDI_CLK_KHZ inputs (GDIPhyInclude.h, PLLInclude.h, Global.h)
LINK_HALF_KHZ = 270_000                 # HBR2 link clock / 2: H count clock (regdb B85B)
VBLK_LINES, VTOTAL = 62, 2222                 # 3840x2160@60 CVT-RB2 vertical blanking / total
WARN_MS = 44.6                          # AWTO_WDT_THR: 312 x 0.143 ms (docs/watchdog.md)
DP_CABLE = {0xFE33: 1, 0xFE34: 1, 0xFE35: 1}   # fw_sim_dp: PA3..PA5 high = D1 cable in
MSA = {0xB908: 0x08, 0xB909: 0x98, 0xB910: 0x04, 0xB911: 0x65,     # 1080p60 CEA: Htotal 2200, Vtotal 1125
       0xB90C: 0x07, 0xB90D: 0x80, 0xB916: 0x04, 0xB917: 0x38,     # Hwidth 1920, Vheight 1080
       0xB91D: 0x00, 0xB91E: 0x80, 0xB91F: 0x00, 0xB91A: 0x00, 0xB91B: 0x45, 0xB91C: 0xE8}
STUB_TRUE = ("ScalerDpRx1CDRCheck", "ScalerDpRx1DFECheck", "ScalerDpRx1MarginLinkCheck", "ScalerDpRx1AlignCheck",
             "ScalerDpRx1DecodeCheck", "ScalerDpRx1GetVideoStream", "ScalerDpRx1MSACheck",
             "ScalerDpRx1GetVideoInfo")
STUB_NOP = ("ScalerDpRx1SetColorInfo", "ScalerDpRx1ScrambleSetting")


class DpRx1Model(S.Dev):
    reads = (0xB858, 0xB901, 0x007D)
    writes = (0xB858, 0xB8B7, 0xB821, 0x007D)

    def __init__(self, hz: float, meas: str):
        self.frame = 1000.0 / hz
        self.meas = meas
        self.armed_at = None
        self.arms = 0
        self.cut = 0                    # meas_en dropped before meas_done: a wait expired (F2 3A / 3B)
        self.af_at = None               # auto-function started (now_af written 1)

    def _wall(self, m):
        return getattr(m, "wall_ms", 0.0)

    def on_write(self, m, a):
        v = m.rd(a)[0]
        if a == 0xB858:
            on = bool(v & 0x80)
            if on and self.armed_at is None:
                self.armed_at, self.arms = self._wall(m), self.arms + 1
            elif not on:
                if self.armed_at is not None and not v & 0x40:
                    self.cut += 1
                self.armed_at = None
            m.wr(a, bytes([v & ~0x60 & 0xFF if not on else v & ~0x20 & 0xFF]))
        elif a == 0x007D:
            self.af_at = self._wall(m) if v & 0x01 else None
        elif a == 0xB8B7:
            m.wr(a, bytes([v & 0x7F]))
        elif a == 0xB821:
            m.wr(a, bytes([v & 0x80]))

    @staticmethod
    def _gdi_khz(m):                    # MN_MEAS V count clock = the firmware's _GDI_CLK_KHZ, from the same registers
        div = m.rd(0x8006)[0]                   # P80_06_GDI_CLK_DIVIDER: [4] M2PLL, [3:0] divider
        if div & 0x10:
            return M2PLL_KHZ / max(1, div & 0x0F)
        return IOSC_KHZ if m.rd(0x0009)[0] & 0x08 else XTAL_KHZ     # P0_09 [3]: _SYS_USE_ISO_CLK

    def tick(self, m):                  # now_af clears with time: a single read (no poll) must see it (#436)
        if self.af_at is not None and self._wall(m) >= (self.af_at // self.frame + 2) * self.frame:
            m.wr(0x007D, bytes([m.rd(0x007D)[0] & 0xFE]))
            self.af_at = None

    def on_read(self, m, a):
        w = self._wall(m)
        if a == 0xB858:
            v = m.rd(a)[0]
            if self.meas == "ok" and self.armed_at is not None and w >= (self.armed_at // self.frame + 2) * self.frame:
                n = round(self._gdi_khz(m) * self.frame)
                h = round(LINK_HALF_KHZ * self.frame / 1125)
                m.wr(0xB858, bytes([(v & 0x80) | 0x40 | ((n >> 16) & 0x1F), (n >> 8) & 0xFF, n & 0xFF, h >> 8, h & 0xFF]))
        elif a == 0x007D:
            self.tick(m)
        elif a == 0xB901:
            vblk = (w % self.frame) < VBLK_LINES / VTOTAL * self.frame
            m.wr(a, bytes([(m.rd(a)[0] & 0xFE) | int(vblk)]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--hz", type=float, default=60.0)
    ap.add_argument("--meas", choices=["ok", "never"], default="ok")
    ap.add_argument("--instr", type=int, default=160_000_000)
    ap.add_argument("--fn", default="", help="comma list: inclusive clk per call of these functions (con_op_cost hook)")
    a = ap.parse_args()
    log = Logger(LOG, stamp_echo=False)
    say = log.say
    img = a.bin.read_bytes()
    devs, hdmi = S.video_devs(img, "1080p60")
    hdmi.present = False
    dp = DpRx1Model(a.hz, a.meas)
    devs += [S.Cells({**DP_CABLE, **MSA}), dp]
    m = S.Machine(img, a.map, f"{a.bin.stem}-dpscan", None, devs)
    m.t2_scale = S.T2_SCALE
    m.patch_const("ScalerTMDSStableDetect", 0)
    m.stub("ScalerTMDSNormalPreDetect", lambda m_, r: {"carry": 0})
    m.stub("ScalerSyncDpCheckUrgentHotPlugEventExist", lambda m_, r: {"carry": 0})
    m.stub("ScalerDpStableDetect", lambda m_, r: {"carry": 1})          # as fw_sim_dp: the on-line checks are not modelled
    for n in STUB_TRUE:
        m.stub(n, lambda m_, r: {"carry": 1})
    for n in STUB_NOP:
        m.stub(n, lambda m_, r: {})
    fstats = COC.hook(m, [n for n in a.fn.split(",") if n]) if a.fn else {}
    lt = m.addr("isr_g_ucDpRx1LTStatus")
    calls, clks, waits, found, outcomes = [], [], [], [], []
    state = {"in": None}

    def scan_in(m_, r):
        if (r["a1"] & 255) == D1:
            m_.wr(lt, bytes([LT_PASS]))
            state["in"] = m_.wall_ms
            state["clk"] = m_.p.clk

    def judge_in(m_, r):
        if state["in"] is not None:
            calls.append((state["in"], m_.wall_ms - state["in"]))
            clks.append(m_.p.clk - state["clk"])
            state["in"] = None

    def wait_in(name):
        def f(m_, r):
            if state["in"] is not None:
                waits.append((m_.wall_ms, name, r["a1"] & 0xFFFF))
        return f

    m.stub("ScalerDpScanInputPort", scan_in)
    m.stub("AwtoSyncScan", lambda m_, r: (outcomes.append((m_.wall_ms, r["a2"] & 255)), None)[1])
    m.stub("SysSourceJudge", judge_in)
    for n in ("ScalerTimerDelayXms", "ScalerTimerPollingFlagProc"):
        m.stub(n, wait_in(n))
    done = 0
    while done < a.instr:
        m.run(1_000_000)
        done += 1_000_000
        m.wr(lt, bytes([LT_PASS]))
        st = m.rd(m.addr("isr_g_stModeInfo"))[0] & 0x1F
        if st == 2 and not found:                       # DISPLAY SETTING: the search judged D1
            found.append(m.wall_ms)
            break
    def xd(n, k):                                       # a global's bytes, None if the image has no such symbol
        try:
            return m.rd(m.addr(n), k)
        except S.SimError:
            return None
    meas = {n: xd(n, k) for n, k in (("g_stInputTimingData", 21), ("g_stMeasureSyncHV", 15), ("g_stActiveRegion", 8))}
    pre = xd("g_ucAwtoMeasPre", 1)
    m.close()
    fails = 0
    say(f"dpscan_sim {a.bin.name} --hz {a.hz} --meas {a.meas}: {len(calls)} scan calls, MN_MEAS arms {dp.arms}")
    if calls:
        worst = max(calls, key=lambda c: c[1])
        say(f"  first scan call {calls[0][0]:.1f} ms, last {calls[-1][0]:.1f} ms; longest call {worst[1]:.1f} ms at {worst[0]:.1f}")
        say(f"  scan call clk: total {sum(clks)}, mean {sum(clks) // len(clks)}, max {max(clks)} (DW8051 clocks, ISRs included)")
        say("  calls (wall ms, duration ms): " + " ".join(f"{t:.0f}:{d:.1f}" for t, d in calls[-40:]))
        if worst[1] > WARN_MS:
            say(f"  FAIL a scan call took {worst[1]:.1f} ms > {WARN_MS} ms (WDT warning)"); fails += 1
        else:
            say(f"  PASS every scan call under {WARN_MS} ms")
    say("  scan outcomes (wall ms: SDK source type, 4 = DP, 5 = none): " + " ".join(f"{t:.0f}:{v}" for t, v in outcomes))
    for t, n, v in waits:
        say(f"  wait in a scan call @{t:.1f}: {n} {v}")
    if a.meas == "ok":
        if dp.cut:
            say(f"  FAIL {dp.cut} MN_MEAS wait(s) ended before meas_done (expiry)"); fails += 1
        if found:
            say(f"  PASS source found: DISPLAY SETTING at {found[0]:.1f} ms ({found[0] - calls[0][0]:.1f} ms after the first scan call)")
        else:
            say("  FAIL no DISPLAY SETTING (scan never returned DP)"); fails += 1
    else:
        if found:
            say("  FAIL DISPLAY SETTING without a measure"); fails += 1
        elif dp.arms >= 2:
            say(f"  PASS measure expired and the scan started over ({dp.arms} arms)")
        else:
            say(f"  FAIL measure armed {dp.arms} time(s): no expiry / restart"); fails += 1
    if found and outcomes:
        dp_at = [t for t, v in outcomes if v == SOURCE_DP]
        if dp_at:
            say(f"  measure stage: source found {dp_at[0]:.1f} -> DISPLAY SETTING {found[0]:.1f} = {found[0] - dp_at[0]:.1f} ms")
    say(f"  g_ucAwtoMeasPre {pre[0] if pre else None} (#436: 1 = measure armed in the scan and used, 4 used after a poll, 0 none, 2 stale, 3 auto not done)")
    for n, h in meas.items():
        say(f"  {n} {h.hex() if h else None}")
    for n, (k, t, mx) in fstats.items():
        say(f"  fn {n}: {k} calls, total {t} clk, mean {t // k if k else 0}, max {mx}")
    say(f"{'PASS' if fails == 0 else 'FAIL'} dpscan_sim: {fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
