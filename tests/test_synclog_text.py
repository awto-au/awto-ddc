"""Printed sync log text back to rows (#468): sync_log.text_rows / --stages, ontime_matrix.parse, sync_bench.parse.
Fixture: tests/data/synclog-vf-update-unit3.log (unit 3, fffc5346, `dev.py synclog` 2026-12-12, trimmed)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ontime_matrix as O
import sync_bench as B
import sync_log as S

FIX = ROOT / "tests/data/synclog-vf-update-unit3.log"
TEXT = FIX.read_text()
ROWS = S.load_rows(ROOT / "fw/awto/sync.tsv")


def test_text_rows_fixture():
    rows = S.text_rows(TEXT)
    assert rows[0]["start"] and rows[0]["text"].startswith("boot:warm reset") and rows[0]["fw"] == 167
    assert rows[0]["real"] == "10:01:53.126"
    assert not any("dev.py" in r["text"] or r["text"].startswith("host time:") for r in rows)
    last = rows[-1]
    assert last["fw"] == 22097 and last["text"].startswith("pop-up closed")      # "+10.9 s" delta column
    assert not any("[fw" in r["text"] for r in rows)


def test_text_rows_plain_colour_uptime_and_unknown_fw():
    lines = ["  u00:00:01.234 +  5 ms:scan ok:D1, 247ms  [fw 1063 ms, ring 1063]",       # --save form, no stamp, no host sync
             f"\x1b[33m2026-12-12T10:02:34+11:00   {' ' * S.REAL_W} {S.fmt_delta(None)}:D1 EDID read  [fw ? ms, ring 450]\x1b[0m",
             f"  {' ' * S.REAL_W} {S.fmt_delta(None)}:-- {S.WRAP_TEXT} --"]
    r = S.text_rows("\n".join(lines))
    assert [x["text"] for x in r] == ["scan ok:D1, 247ms", "D1 EDID read", "-- relative time reset: counter wrap --"]
    assert [x["fw"] for x in r] == [1063, None, None]
    assert r[0]["real"] == "u00:00:01.234"


def test_ontime_parse_current_format():
    r = O.parse(TEXT)
    assert (r["active"], r["init"], r["reached"], r["scan_ok"], r["timing"], r["disp"], r["tail"], r["link"]) == \
        (1443, 70, 368, 1131, 1195, 97, 133, "ok")
    assert "DISPLAY SETTING/machine work=121" in r["slow"]


def test_sync_bench_parse_current_format():
    r = B.parse(TEXT)
    assert (r["first"], r["edid"], r["scan"], r["scan_start"], r["measure"], r["display"], r["colour"], r["picture"]) == \
        (169, 621, 247, 884, 62, 97, 7, 1442)
    assert r["to_picture"] == 1273


def test_boot_stages_fixture():
    (boot,) = S.log_boots(TEXT)
    st = S.boot_stages(boot)
    assert st == {"pre-Timer2": (171, 171), "INITIAL": (366, 70), "HPD -> link trained": (886, 401), "scan": (1131, 247),
                  "measure": (1197, 62), "display setting": (1301, 97), "colour": (1308, 7), "ACTIVE wait tail": (1443, 133),
                  "backlight on": (480, 295), "stream on": (480, 61), "picture (ACTIVE)": (1442, 1442)}


def test_same_boot_read_twice_counts_once():
    short = "\n".join(TEXT.splitlines()[:30])                    # an earlier read of the same boot
    assert len(S.log_boots(short + "\n" + TEXT)) == 1


def test_stages_median_over_boots():
    other = TEXT.replace("scan ok:D1, 247ms  [fw 1131 ms", "scan ok:D1, 301ms  [fw 1185 ms").replace("10:01:5", "10:11:5")
    third = TEXT.replace("scan ok:D1, 247ms  [fw 1131 ms", "scan ok:D1, 260ms  [fw 1144 ms").replace("10:01:5", "10:21:5")
    boots = S.log_boots(TEXT + other + third)
    assert len(boots) == 3
    row = next(ln for ln in S.stages_table(boots) if ln.startswith("scan "))
    assert row.split() == ["scan", "1144", "247", "301", "260", "260", "247", "301"]


def test_stage_patterns_match_decoder_lines():
    """each stage pattern against the decoder's own line from fw/awto/sync.tsv: a text change there fails here"""
    INITIAL, SEARCH, DISP, ACTIVE = 2, 3, 4, 5
    port_d1 = S.D0 + 1
    cases = {S.T2_START.pattern: (0xD2, 0x02, 171),
             dict(S.STAGE_ROWS)["INITIAL"]: (0x13, INITIAL << 4 | SEARCH, 70),
             dict(S.STAGE_ROWS)["scan"]: (0xF2, 0x01, port_d1 << 16 | 247),
             dict(S.STAGE_ROWS)["measure"]: (0xF1, 0x01, 62),
             dict(S.STAGE_ROWS)["display setting"]: (0xF1, 0x02, 97),
             dict(S.STAGE_ROWS)["colour"]: (0xF1, 0x03, 7),
             dict(S.STAGE_ROWS)["ACTIVE wait tail"]: (0x94, 0x01, 134 << 16 | 133),
             dict(S.STAGE_ROWS)["backlight on"]: (0x11, 0xE6, 120 << 16 | 295),
             dict(S.STAGE_ROWS)["stream on"]: (0x11, 0x34, 29 << 16 | 61),
             S.HPD_HIGH: (0xFA, 0x05, 1 << 8 | 1),
             S.DP_TRAINED.format(1): (0xFC, 0x01, port_d1 << 16 | 110),
             S.PICTURE: (0x13, DISP << 4 | ACTIVE, 240)}
    import re
    for pat, (i, a, v) in cases.items():
        text = S.line(ROWS, (i, a, 0, v), 0).split(":", 1)[1]
        assert re.search(pat, text), (pat, text)


def test_active_tail_frame_confirm_line():
    """#467: the tail stage also ends at the frame-confirm line (image tsv: {AWTO_ACT_CONFIRM_IVS} resolved)"""
    import re
    t = "ACTIVE wait:timing confirmed by 2 IVS at 36ms, panel ready 37ms"
    assert re.search(dict(S.STAGE_ROWS)["ACTIVE wait tail"], t).group(1) == "36"


def test_stages_cli_offline():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/sync_log.py"), "--stages", str(FIX)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    assert "HPD -> link trained" in r.stdout and "1 boot(s)" in r.stdout
