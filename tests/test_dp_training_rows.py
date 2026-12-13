"""#506 D1 DP link-training rows of the sync log: host decoder + tsv rows (firmware copy: fw/osd/log_fmt.c AwtoPutDplt)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_log as S

ROWS = S.load_rows(ROOT / "fw/awto/sync.tsv")
DPTRAIN, HPD = 0xAA, 0xFA


def arg(lanes, result, tries):
    return lanes | (result << 3) | (tries << 6)


def val(rate, s202, s203, s204):
    return (rate << 24) | (s202 << 16) | (s203 << 8) | s204


def test_eq_fail_four_lanes():
    assert S.sync_dplt(arg(4, 2, 2), val(0x14, 0x11, 0x11, 0x00)) == \
        "HBR2 x4 failed at EQ, lanes CR 4/4 EQ 0/4 lock 0/4, not aligned, 2 tries"


def test_trained_aligned_one_try():
    assert S.sync_dplt(arg(4, 0, 1), val(0x14, 0x77, 0x77, 0x01)) == \
        "HBR2 x4 trained, lanes CR 4/4 EQ 4/4 lock 4/4, aligned, 1 try"


def test_cr_fail_two_lanes_saturated_tries():
    assert S.sync_dplt(arg(2, 1, 3), val(0x0A, 0x01, 0x00, 0x00)) == \
        "HBR x2 failed at CR, lanes CR 1/2 EQ 0/2 lock 0/2, not aligned, 3+ tries"


def test_stopped_in_eq():
    assert "stopped in EQ" in S.sync_dplt(arg(4, 4, 1), val(0x14, 0x77, 0x33, 0x00))


def test_rows_decode():
    line = S.line(ROWS, (DPTRAIN, arg(4, 2, 2), 18_950, val(0x14, 0x11, 0x11, 0x00)), 0)
    assert line.endswith("D1 DP training:HBR2 x4 failed at EQ, lanes CR 4/4 EQ 0/4 lock 0/4, not aligned, 2 tries")
    down = S.line(ROWS, (HPD, 0x21, 24_490, (17 << 16) | 4540), 0)
    assert down.endswith("D1 DP link down:4540ms span, 17 more")
    cap = S.line(ROWS, (HPD, 0x22, 24_500, 2), 0)
    assert cap.endswith("D1 DP DPCD 2200h reads:2")
