#!/usr/bin/env python3
"""#494: every duration a sync / boot log line states equals the difference of the [fw N ms] stamps of the lines it refers to.

One base: the stamps are ms from the MCU reset. Input = printed rows (`dev.py synclog`, a saved boot log). Exit 1 on any mismatch.
Usage: sync_time_check.py LOG [LOG ...]    (also `dev.py synclog --check-times LOG`)
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_log as S

TOL = 2       # ms: a text's number and the line's stamp are two reads of the 1 ms tick (a handler between them)
DELTA = re.compile(r"^\+\s*(\d+)\s*ms$")

# (text pattern with the stated ms as group 1 (last group of the pattern for the second number), the line it counts from)
PAIR_RULES = (
    (r"^D\d search dwell re-armed, (\d+)ms after reaching", "port reached"),
    (r"^left D\d after (\d+)ms", "port reached"),
    (r"^panel:backlight on .*?, (\d+)ms after power-up", "panel VDD"),
    (r"^panel:backlight PWM duty set, (\d+)ms after the pin", "backlight pin"),
    (r"^panel:backlight off wanted, PWM dark \((\d+)ms lit\)", "backlight pin"),
    (r".*\b(\d+)ms after ACTIVE$", "ACTIVE"),
)


def rows_of(text: str) -> list[dict]:
    """printed rows with their delta cell: {fw, delta (ms, None = not ms / blank), start, text}"""
    out = []
    for ln in text.splitlines():
        m = S.TEXT_ROW.match(S.ANSI.sub("", ln))
        if not m:
            continue
        t = m["text"]
        st = t.startswith("-- ") and t.endswith(S.START_TAIL)
        d = DELTA.match(m["delta"].strip())
        out.append({"fw": None if m["fw"] in (None, "?") else int(m["fw"]), "delta": int(d[1]) if d else None, "start": st,
                    "text": t[3:-len(S.START_TAIL)] if st else t})
    return out


def check(text: str) -> list[str]:
    """mismatches, one line each; empty = every stated duration agrees with its stamps"""
    bad: list[str] = []
    rows = rows_of(text)
    anchor: dict[str, int] = {}          # kind -> stamp of the latest line of that kind (this boot)
    epoch = 0                            # stamp of the episode start: a boot's is the reset (0)
    prev_sys = prev_pnl = 0
    scan_fw = timing_fw = None
    slow: dict[str, tuple[int, str]] = {}   # state -> (longest slow-stage ms, stage)

    def say(r, stated, want, why):
        if stated is not None and abs(stated - want) > TOL:
            bad.append(f"fw {r['fw']}: '{r['text'][:90]}' says {stated} ms, the stamps give {want} ({why})")

    for r in rows:
        fw, t = r["fw"], r["text"]
        if fw is None:
            continue
        if r["start"]:
            if t.startswith("boot:"):
                anchor, epoch, prev_sys, prev_pnl, scan_fw, timing_fw, slow = {}, 0, 0, 0, None, None, {}
                if r["delta"] is not None and r["delta"] != fw:
                    bad.append(f"fw {fw}: boot row delta {r['delta']} ms, its stamp (ms from the reset) is {fw}")
            else:
                epoch, scan_fw, timing_fw = fw, None, None
        if m := S.T2_START.match(t):
            say(r, int(m[1]), fw, "the Timer2 start is stamped on the same clock")
        if m := re.match(r"^system:in .+? for (\d+)ms->", t):
            say(r, int(m[1]), fw - prev_sys, "since the previous system transition (the reset for the first)")
            prev_sys = fw
            if re.search(r"->ACTIVE:", t):
                anchor["ACTIVE"] = fw
        if m := re.match(r"^panel:in (.+?) for (\d+)ms->", t):
            say(r, int(m[2]), fw - prev_pnl, "since the previous panel transition (the reset for the first)")
            prev_pnl = fw
            if re.search(r"->VDD:", t):
                anchor["panel VDD"] = fw
        if re.match(r"^panel:backlight pin on", t):
            anchor["backlight pin"] = fw
            if m := re.search(r"(\d+)ms after wanted", t):
                say(r, int(m[1]), 0, "wanted = every condition met, the pin follows in the same step")
        if m := re.match(r"^search reached (D\d)", t):
            anchor["port reached"] = fw
        if re.match(r"^scan ok:D\d", t) and scan_fw is None:
            scan_fw = fw
        if re.match(r"^D\d timing \d", t) and timing_fw is None:
            timing_fw = fw
        for pat, ref in PAIR_RULES:
            if (m := re.match(pat, t)) and ref in anchor:
                say(r, int(m[1]), fw - anchor[ref], f"since the line it counts from ({ref})")
        if m := re.search(r"sync DONE .*?scan ok \+?(\d+)ms, timing \+?(\d+)ms, ACTIVE (\d+)ms", t):
            say(r, int(m[3]), fw - epoch, "ACTIVE from the episode start")
            if scan_fw is not None:
                say(r, int(m[1]), scan_fw - epoch, "scan ok from the episode start")
            if timing_fw is not None:
                say(r, int(m[2]), timing_fw - epoch, "timing from the episode start")
        if m := re.search(r"\(fw \+(\d+) ms", t):
            say(r, int(m[1]), fw, "the host-time line states its own stamp")
        if m := re.match(r"^slow pass stage (.+?) took (\d+)ms in (.+?) \(#\d+\)$", t):
            if int(m[2]) > slow.get(m[3], (0, ""))[0]:
                slow[m[3]] = (int(m[2]), m[1])
        if m := re.match(r"^boot passes:(.+?) longest (\d+)ms in stage (.+)$", t):
            if m[1] in slow:
                ms, stage = slow[m[1]]
                if int(m[2]) < ms or (stage == m[3] and int(m[2]) != ms):
                    bad.append(f"fw {fw}: '{t}' vs the slow line 'stage {stage} took {ms}ms in {m[1]}'")
    return bad


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    rc = 0
    for f in sys.argv[1:]:
        bad = check(Path(f).read_text(errors="replace"))
        print(f"{f}: " + (f"{len(bad)} duration(s) disagree with their stamps" if bad else "every stated duration matches its stamps"))
        for b in bad:
            print("  " + b)
        rc |= bool(bad)
    return rc


if __name__ == "__main__":
    sys.exit(main())
