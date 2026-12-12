"""#494: a stated duration must equal the stamp difference of its lines (scripts/sync_time_check.py)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_time_check as C

OLD = ROOT / "tests/data/boot-three-bases-20261212.log"       # unit 3, f8b42154 (three time bases mixed)


def test_old_log_fails_on_each_base_mix():
    bad = "\n".join(C.check(OLD.read_text()))
    for want in ("boot row delta 42", "'Timer2 1ms tick running, 45ms after the reset' says 45 ms", "RESET for 83ms", "160 ms, the stamps give 0",
                 "574 ms, the stamps give 560", "boot passes:DISPLAY SETTING longest 104ms", "says 1075 ms", "says 802 ms", "says 867 ms"):
        assert want in bad, want


def row(fw, text, delta="+  1 ms"):
    return f"  u00:00:00.{fw:03d} {delta}:{text}  [fw {fw} ms, ring {fw}]"


def test_consistent_rows_pass_and_a_wrong_number_fails():
    good = "\n".join([row(45, "-- boot:cold power-up started --", "+ 45 ms"), row(45, "Timer2 1ms tick running, 45ms after the reset"),
                      row(88, "system:in RESET for 88ms->AC ON:x"), row(90, "system:in AC ON for 2ms->INITIAL:x"),
                      row(100, "search reached D1: predetect off, cable detected"), row(160, "D1 search dwell re-armed, 60ms after reaching")])
    assert C.check(good) == []
    assert C.check(good.replace("60ms after reaching", "70ms after reaching"))


def test_fresh_boot_of_the_one_clock_image_passes():
    """unit 3, 8f86d35b (one clock, 2026-12-12): every stated duration matches its stamps"""
    assert C.check((ROOT / "tests/data/boot-one-clock-20261212.log").read_text()) == []
