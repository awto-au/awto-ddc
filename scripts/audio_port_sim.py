#!/usr/bin/env python3
"""Per-port audio set-up in the firmware sim (#476): which port's audio PLL is set up when, relative to ACTIVE.

usage: AWTO_SIM_CORE=fast audio_port_sim.py BIN MAP [--input hdmi|dp|both] [--mode 1080p60] [--after-ms 600] [--tone]
- hdmi: source on D2 (HDMI); dp: source on D1 (DP, fw_sim_dp.session_dp). Boot to ACTIVE, run --after-ms more.
- Watched: ScalerAudioD1DPAudioInitial (D1), ScalerAudioHdmiAudioInitial (arg = D2 / D3 HDMI audio index); fw ms per call.
- --tone: alert tone (test cmd AWTO_TC_SND + 2) after the run: the generator's block (D2) must be set up before the generator.
- PASS: no port set up before ACTIVE (images with #476), the selected port set up once after ACTIVE, no other port
  (except D2 for --tone), SDK audio state PREPARING or PLAYBACK (g_stAudioInfo b2AudioState) at the end.
Log: tmp/logs/audio_port_sim.log
"""
import argparse
import sys
from pathlib import Path

from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as FS
import fw_sim_dp as DP
import osd_render as R
from _repo import ROOT

LOG = ROOT / "tmp/logs/audio_port_sim.log"
HDMI_IDX = {0: "D2", 1: "D3"}                 # _AUDIO_HDMI_D2 / _D3 (RL6449_Series_AudioInterface.h)
STATE = {0: "POWER_OFF", 1: "PREPARING", 2: "PLAYBACK"}   # EnumAudioState (Global.h)
STATE_SHIFT, STATE_MASK = 4, 3                # StructAudioInfoType: b4 search index (bits 3:0), b2 state (bits 5:4)
TC_SND_ALERT = 0xBD + 2
MODE_MASK, MODE_ACTIVE = 0x1F, 3              # isr_g_stModeInfo mode bits (fw_sim_dp), _MODE_STATUS_ACTIVE                       # RL6449_Project.h AWTO_TC_SND + 2


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


def run(binp: Path, mapp: Path, inp: str, mode: str, after_ms: int, tone: bool) -> bool:
    calls = []
    want = "D2" if inp == "hdmi" else "D1"
    s = R.Session(binp, mapp, mode, devs=[FS.Cells(DP.DP_CABLE)] if inp == "dp" else ())
    m = s.bus.m
    if inp == "dp":
        s.bus.hdmi.present = False
        DP.session_dp(m, s.bus.hdmi.PCLK)

    mode_at = m.addr("isr_g_stModeInfo")

    def watch(port_of):
        def fn(m_, r):
            calls.append((m.rd(mode_at)[0] & MODE_MASK, port_of(r)))
        return fn
    m.stub("ScalerAudioD1DPAudioInitial", watch(lambda r: "D1"))
    m.stub("ScalerAudioHdmiAudioInitial", watch(lambda r: HDMI_IDX.get(r["a1"] & 0xFF, "?")))
    s.boot()
    t_act = s.t0 * 1000
    s.bus.wait(after_ms / 1000)
    want_tone = tone
    if tone:
        s.bus.ddc = FS.PORT_DDC[want]                   # the debug slave follows DDC/CI to the active port's DDC
        a = s.diag + R.T.TESTCMD_OFF
        sent = s.bus.write(0x6A, 0x01, bytes([a >> 8])) and s.bus.write(0x6A, 0x03, bytes([TC_SND_ALERT])) and \
            s.bus.write(0x6A, 0x3B, bytes([a & 0xFF]))
        s.bus.wait(0.3)
        tone = bool(sent)
    st = (m.rd(m.addr("g_stAudioInfo"))[0] >> STATE_SHIFT) & STATE_MASK
    before = [p for md, p in calls if md != MODE_ACTIVE]
    after = [p for md, p in calls if md == MODE_ACTIVE]
    extra = [p for p in after if p != want and not (tone and p == "D2")]
    ok = not before and after.count(want) == 1 and not extra and st in (1, 2) and (not want_tone or (tone and "D2" in after))
    say(f"{binp.name} {inp}: {'PASS' if ok else 'FAIL'} ACTIVE at fw {t_act:.0f} ms; audio set-ups "
        + (", ".join(f"{p} in {FS.MODE_NAMES[md] if md < len(FS.MODE_NAMES) else md}" for md, p in calls) or "none") + f"; before ACTIVE {before or 'none'}; "
        f"audio state {STATE.get(st, st)}" + (" (tone sent)" if tone else (" (tone NOT sent)" if want_tone else "")))
    m.close()
    return ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--input", choices=("hdmi", "dp", "both"), default="both")
    ap.add_argument("--mode", default="1080p60")
    ap.add_argument("--after-ms", type=int, default=600)
    ap.add_argument("--tone", action="store_true")
    a = ap.parse_args()
    ok = True
    for inp in (("hdmi", "dp") if a.input == "both" else (a.input,)):
        ok &= run(a.bin, a.map, inp, a.mode, a.after_ms, a.tone)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
