#!/usr/bin/env python3
"""Worst main-loop pass with the console held open, fw_sim (awto-ddc#463): busy time per pass, top passes.

usage: AWTO_SIM_CORE=fast con_pass_sim.py BIN MAP [--mode 2160p60] [--secs 14] [--top 8] [--fn A,B,...]
- console_mode forced to --cmode (default Always; open for the whole run, as the post-flash hold); boot to ACTIVE + --secs fw s.
- busy pass = clk from an AwtoLoopPace exit to the next entry minus idle clk (as g_stAwtoHead); ms via clk per Timer2 ms.
- console = inclusive clk of the outermost CON_FNS calls in the pass (hook as con_op_cost.py); --fn: inclusive clk of
  more functions, shown for the top passes. --pc A,B: PC samples (every --every instr) in fw s A..B, by function, for
  the busiest pass in that window.
- Sim clocks: compare images with each other, not with the unit.
Log: tmp/logs/con_pass_sim.log
"""
import argparse
import collections
import sys
from pathlib import Path

from _log import Logger

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fw_sim as S
import sync_log as SL

LOG = S.ROOT / "tmp/logs/con_pass_sim.log"
SET_ID_CONSOLE_MODE, ALWAYS = 110, 2
CON_FNS = ("AwtoConLogSync", "AwtoConLogInit", "AwtoConTitlePoll", "AwtoDiagConsole")
SP, ALL_BANKS = 0x81 - 0x80, 0xFFFF            # sfr view starts at 0x80


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--mode", default="2160p60")
    ap.add_argument("--secs", type=float, default=14.0)
    ap.add_argument("--cmode", type=int, default=ALWAYS, help="console_mode value: 1 Until, 2 Always (default), 3 After sync")
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--fn", default="", help="more functions: inclusive ms per top pass")
    ap.add_argument("--pc", default="", help="A,B fw s: PC samples of the busiest pass in the window")
    ap.add_argument("--every", type=int, default=200)
    a = ap.parse_args()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    say = Logger(LOG).say
    bus = S.SimBus(a.bin, a.map, video=a.mode, port="D3", boot=False)
    m = bus.m
    p = m.p
    extra = [n for n in a.fn.split(",") if n]
    passes = []                                   # (fw s, busy clk, console clk, {fn: clk})
    last = [None, None, 0, {}]                    # clk, idle clk at the previous pace exit; console clk, --fn clk since
    frames = []                                   # open hooked calls: (name, sp at entry, clk at entry)
    c = m.core

    def on_ret(m2, _r):
        while frames and frames[-1][1] - 2 == c.sfr[SP]:
            n, _sp, k0 = frames.pop()
            d = m2.p.clk - k0
            if n == "AwtoLoopPace":
                last[:] = [p.clk, p.idle_clk, 0, {}]
                continue
            if n in CON_FNS and not any(f[0] in CON_FNS for f in frames):
                last[2] += d
            if n in extra and not any(f[0] == n for f in frames):
                last[3][n] = last[3].get(n, 0) + d

    def on_entry(name):
        def f(m2, _r):
            sp = c.sfr[SP]
            ret = c.iram[sp] << 8 | c.iram[sp - 1]
            frames.append((name, sp, m2.p.clk))
            lst = m2.stubs.setdefault(ret, [])
            if not any(n == "__ret" for _b, n, _f in lst):
                lst.append((None, "__ret", on_ret))
                c.pch[ret] |= ALL_BANKS
        return f

    def set_get(_m, r):
        return {"val": a.cmode} if (r["a1"] & 0xFF) == SET_ID_CONSOLE_MODE else None

    pace_ret = on_entry("AwtoLoopPace")

    def pace(m2, r):
        if last[0] is not None:
            passes.append((round(bus.now(), 3), (p.clk - last[0]) - (p.idle_clk - last[1]), last[2], last[3]))
        pace_ret(m2, r)

    m.stub("set_get", set_get)
    m.stub("AwtoLoopPace", pace)
    for n in (*CON_FNS, *extra):
        m.stub(n, on_entry(n))
    try:
        bus.boot()
        if not bus.run_until_mode(3, chunk=20_000):
            say(f"FAIL {a.bin.name}: never reached ACTIVE")
            return 1
        t_act = bus.now()
        t0, c0 = bus._t2(), p.clk
        hits = {}                                 # pass index -> Counter of functions
        if a.pc:
            w0, w1 = (float(x) for x in a.pc.split(","))
            while bus.now() < w0:
                m.run(20_000)
            while bus.now() < w1:
                m.run(a.every)
                hits.setdefault(len(passes), collections.Counter())[m.where(p.bank, p.pc)] += 1
        bus.wait(max(0.0, a.secs - (bus._t2() - t0) / 1000))
        lines = SL.decode(SL.read_ring(m.rd, SL.sym(a.map, "g_stAwtoSync")), SL.load_rows(SL.tsv_for(a.map)))[1]
        clk_ms = (p.clk - c0) / max(1, bus._t2() - t0)
    finally:
        bus.close()
    say(f"con_pass_sim {a.bin.name} {a.mode}: {len(passes)} passes, {clk_ms:.0f} clk per fw ms")
    for t, busy, n, fx in sorted(passes, key=lambda x: -x[1])[:a.top]:
        more = " ".join(f"{k} {v / clk_ms:.2f}" for k, v in sorted(fx.items(), key=lambda x: -x[1]))
        say(f"  {t:8.3f} s  busy {busy / clk_ms:6.2f} ms  console {n / clk_ms:6.2f} ms  {more}")
    say("by console share:")
    for t, busy, n, fx in sorted(passes, key=lambda x: -x[2])[:a.top]:
        more = " ".join(f"{k} {v / clk_ms:.2f}" for k, v in sorted(fx.items(), key=lambda x: -x[1]))
        say(f"  {t:8.3f} s  busy {busy / clk_ms:6.2f} ms  console {n / clk_ms:6.2f} ms  {more}")
    if hits:
        k = max((i for i in hits if i < len(passes)), key=lambda i: passes[i][1])
        tot = sum(hits[k].values())
        say(f"PC samples of the pass at {passes[k][0]:.3f} s (busy {passes[k][1] / clk_ms:.2f} ms, {tot} samples):")
        for f, c_ in hits[k].most_common(15):
            say(f"  {100 * c_ / tot:5.1f} %  {f}")
    for ln in lines:
        if "->ACTIVE:" in ln or "console open" in ln or "pop-up opened" in ln:
            say(f"  ring {ln}")
    post = [x for x in passes if x[0] >= t_act]
    say(f"after ACTIVE ({t_act:.3f} s): worst pass {max(x[1] for x in post) / clk_ms:.2f} ms at {max(post, key=lambda x: x[1])[0]:.3f} s")
    t_w, b_w, n_w, _fx = max(passes, key=lambda x: x[2])
    say(f"worst pass {max(x[1] for x in passes) / clk_ms:.2f} ms; worst console share {n_w / clk_ms:.2f} ms "
        f"(pass at {t_w:.3f} s, busy {b_w / clk_ms:.2f} ms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
