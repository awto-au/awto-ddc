#!/usr/bin/env python3
"""Fast-switch finish pass, call by call (awto-ddc#438): fw_sim, sysm_sim's signal lost -> HOLD L1 -> back -> FAST SWITCH -> ACTIVE.

usage: AWTO_SIM_CORE=fast fastsw_prof.py BIN MAP [--mode 1080p60]
  Watches the entries of the finish pass's calls (AwtoSwFastPoll and below), the blocking waits (delay / poll / frame event)
  and the main-loop stage stamps. Prints the passes from the switch to the finish pass: fw ms (Timer2, as the stage stamps) at each entry and
  the ms up to the next entry. The sim answers frame waits and hardware polls from its models, not the panel's timing.
Log: ./tmp/logs/fastsw_prof.log
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sysm_sim as Y
from _log import log_line as _log_line
from _repo import ROOT
from wait_log import EVENTS, caller_name, chunk_table

LOG = ROOT / "tmp/logs/fastsw_prof.log"
SFR_SP = 0x81
CALLS = ("AwtoSwFastPoll", "AwtoFastScalerMeasureOk", "SysSourceStableCheck", "ScalerMeasureTimingChange", "SysJudgeCheckStatus",
         "SysMachineCheck", "ScalerGlobalFirstActiveProc", "AwtoFastScalerFirstActive", "ScalerGlobalWatchDog", "ScalerGlobalDoubleBufferEnable",
         "ScalerTMDSFirstActiveProc", "ScalerDpFirstActiveProc", "AwtoSyncSettle", "UserCommonInterfaceOsdActiveProc",
         "ScalerFRCWaitWriteFrameBufFinish", "UserInterfaceAdjustOsdActiveProc", "UserCommonNVRamSetSystemData",
         "UserCommonInterfaceDdcciSwitch", "ScalerDDomainBackgroundEnable", "SysMachineRequest", "AwtoWakePoll", "AwtoDeadPortPoll",
         "AwtoFastScalerClearStatus")
WAITS = ("ScalerTimerDelayXms", "ScalerTimerPollingFlagProc", "ScalerTimerWaitForEvent")
STAMP = "AwtoPassStamp"


def say(s):
    _log_line(s, LOG, stamp_stdout=False)


class Prof(Y.Run):
    def __init__(self, a):
        super().__init__(a)
        self.calls, self.on = [], False
        self.table = chunk_table(Path(a.map))
        self.pend = self.m.addr("g_ucAwtoFastPending")
        for n in CALLS + WAITS + (STAMP,):
            if "_" + n in self.m.sym:
                self.hook(n)

    def caller(self):
        m = self.m
        sp = m.rd(SFR_SP, 1, "sfr")[0]
        lo, hi = m.rd(sp - 1, 2, "iram")
        return caller_name(self.table, hi << 8 | lo, m.p.bank)

    def hook(self, name):
        def rec(m_, r):
            if name == "AwtoSwFastPoll":
                self.on = self.m.rd(self.pend)[0] != 0 or self.on
            if self.on:
                arg = r["a1"] & 0xFFFF if name in WAITS else r["a1"] & 0xFF
                self.calls.append((self.bus.diag_t2(), self.m.wall_ms, name, arg, self.caller()))
        pc = self.m.sym["_" + name] & 0xFFFF
        old = self.m.stubs.get(pc)
        if old:                                       # already stubbed (delay fast-forward): record, then the stub
            b, n, f = old[0]
            old[0] = (b, n, lambda m_, r, f=f: (rec(m_, r), f(m_, r))[1])
        else:
            self.m.stub(name, lambda m_, r: (rec(m_, r), None)[1])

    def scenario(self):
        self.phase_lines = {}
        self.check(self.bus.run_until_mode(Y.MODE_ACTIVE, Y.BOOT_INSTR), "cold boot:ACTIVE")
        self.bus.dbg_link_on()
        self.bus.wait(Y.SETTLE_MS / 1000)
        self.ring_lines("cold boot")
        self.signal = False
        self.stable_detect(False)
        self.bus.wait(Y.HOLD_MS / 1000)
        self.ring_lines("signal lost")
        self.signal = True
        self.stable_detect(True)
        self.step("signal back", None, lambda: self.bus.mode_state() == Y.MODE_ACTIVE, Y.HOLD_MS, "signal back: ACTIVE")
        self.bus.wait(Y.SETTLE_MS / 1000)
        self.ring_lines("signal back")


def report(rows):
    """from the first pass with a fast switch pending to the end of the finish pass (the pass that reaches
    AwtoSyncSettle); stage stamps only where a segment took >= 1 ms"""
    fin = [i for i, x in enumerate(rows) if x[2] == "AwtoSyncSettle"]
    if not fin:
        return ["no finish pass (AwtoSyncSettle not reached)"]
    k = fin[-1]
    i1 = next((i for i in range(k, len(rows)) if rows[i][2] == STAMP), len(rows) - 1)
    win = rows[:i1 + 1]
    out = [f"fast switch pending fw ms {win[0][0]} .. finish pass end {win[-1][0]} (Timer2 ms; sim wall {win[-1][1] - win[0][1]:.1f} ms)",
           "   fw ms   +ms  wall ms  call (arg) <- caller"]
    for j, (t, w, n, arg, who) in enumerate(win):
        nt = win[j + 1][0] if j + 1 < len(win) else t
        nw = win[j + 1][1] if j + 1 < len(win) else w
        if n == STAMP and ((nt - t) & 0xFFFF) == 0 and (j == 0 or ((t - win[j - 1][0]) & 0xFFFF) == 0):
            continue
        a = (f"{arg} ms" if n == "ScalerTimerDelayXms" else EVENTS.get(arg, f"0x{arg:x}") if n == "ScalerTimerWaitForEvent"
             else f"stage {arg}" if n == STAMP else f"0x{arg:x}")
        out.append(f"  {t:6d} {(nt - t) & 0xFFFF:5d} {nw - w:8.2f}  {n} ({a}) <- {who}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="1080p60")
    a = ap.parse_args()
    a.report, a.tree = True, None
    say(f"fastsw_prof {a.bin.name}")
    r = Prof(a)
    try:
        r.scenario()
    finally:
        r.bus.close()
    for ln in report(r.calls):
        say(ln)
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
