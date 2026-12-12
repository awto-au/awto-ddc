"""Printed sync log text back to rows (#468): sync_log.text_rows / --stages, ontime_matrix.parse, sync_bench.parse.
Fixture: tests/data/boot-trimmed-unit3-20261212.log (unit 3, 9132067a+ (#497), `dev.py synclog` 2026-12-12)."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import ontime_matrix as O
import sync_bench as B
import sync_log as S

FIX = ROOT / "tests/data/boot-trimmed-unit3-20261212.log"
TEXT = FIX.read_text()
ROWS = S.load_rows(ROOT / "fw/awto/sync.tsv")


def test_text_rows_fixture():
    rows = S.text_rows(TEXT)
    assert rows[0]["start"] and rows[0]["text"].startswith("boot:warm reset") and rows[0]["fw"] == 42
    assert rows[0]["real"] == "u00:00:00.042"
    assert not any("dev.py" in r["text"] or r["text"].startswith("host time:") for r in rows)
    last = rows[-1]
    assert last["fw"] == 2425 and last["text"].startswith("D3 EDID read")      # "+1.2 s" delta column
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
        (1057, 9, 102, 905, 970, 64, 15, "ok")
    assert "DISPLAY SETTING/machine work=69" in r["slow"]


def test_sync_bench_parse_current_format():
    r = B.parse(TEXT)
    assert (r["first"], r["edid"], r["scan"], r["scan_start"], r["measure"], r["display"], r["colour"], r["picture"]) == \
        (43, 393, 244, 661, 64, 64, 5, 1057)
    assert r["to_picture"] == 1014


def test_boot_stages_fixture():
    (boot,) = S.log_boots(TEXT)
    st = S.boot_stages(boot)
    assert st == {"pre-Timer2": (44, 44), "INITIAL": (101, 9), "HPD -> link trained": (661, 409), "scan": (905, 244), "measure": (970, 64),
                  "display setting": (1037, 64), "colour": (1042, 5), "ACTIVE wait tail": (1057, 15), "backlight on": (245, 196),
                  "stream on": (245, 41), "picture (ACTIVE)": (1057, 1057)}


def test_same_boot_read_twice_counts_once():
    short = "\n".join(TEXT.splitlines()[:30])                    # an earlier read of the same boot
    assert len(S.log_boots(short + "\n" + TEXT)) == 1


def test_stages_median_over_boots():
    other = TEXT.replace("scan ok:D1, 244ms  [fw 905 ms", "scan ok:D1, 301ms  [fw 962 ms")
    third = TEXT.replace("scan ok:D1, 244ms  [fw 905 ms", "scan ok:D1, 260ms  [fw 921 ms")
    boots = S.log_boots(TEXT + other + third)
    assert len(boots) == 3
    row = next(ln for ln in S.stages_table(boots) if ln.startswith("scan "))
    assert row.split() == ["scan", "921", "244", "301", "260", "260", "244", "301"]


def test_stage_patterns_match_decoder_lines():
    """each stage pattern against the decoder's own line from fw/awto/sync.tsv: a text change there fails here"""
    INITIAL, SEARCH, DISP, ACTIVE = 2, 3, 4, 5
    port_d1 = S.D0 + 1
    cases = {S.T2_START.pattern: (0xD2, 0x01, 8 << 16 | 171),
             dict(S.STAGE_ROWS)["INITIAL"]: (0x13, INITIAL << 4 | SEARCH, 70),
             dict(S.STAGE_ROWS)["scan"]: (0xF2, 0x01, port_d1 << 16 | 247),
             dict(S.STAGE_ROWS)["measure"]: (0xF1, 0x01, 62),
             dict(S.STAGE_ROWS)["display setting"]: (0xF1, 0x02, 97),
             dict(S.STAGE_ROWS)["colour"]: (0xF1, 0x03, 7),
             dict(S.STAGE_ROWS)["backlight on"]: (0x11, 0xE6, 120 << 16 | 295),
             dict(S.STAGE_ROWS)["stream on"]: (0x11, 0x34, 29 << 16 | 61),
             S.HPD_HIGH: (0xFA, 0x05, 1 << 8 | 1),
             S.DP_TRAINED.format(1): (0xFC, 0x01, port_d1 << 16 | 110),
             S.PICTURE: (0x13, DISP << 4 | ACTIVE, 240)}
    import re
    for pat, (i, a, v) in cases.items():
        text = S.line(ROWS, (i, a, 0, v), 0).split(":", 1)[1]
        assert re.search(pat, text), (pat, text)


def test_stages_cli_offline():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/sync_log.py"), "--stages", str(FIX)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    assert "HPD -> link trained" in r.stdout and "1 boot(s)" in r.stdout


def test_every_boot_stage_found_in_trimmed_boot():
    """#497: the trimmed boot log (zero-information lines gone) still has a row for every stage of sync_log --stages"""
    (boot,) = S.log_boots(TEXT)
    assert [n for n in S.STAGE_ORDER if n not in S.boot_stages(boot)] == []


PH_FIX = ROOT / "tests/data/boot-phases-unit3-20261212.log"     # unit 3 after a video flash, 221baaca+ (#497 commit B)


def test_boot_phase_lines_join_the_line_after_them():
    texts = [r["text"] for r in S.text_rows(PH_FIX.read_text())]
    assert any(t.startswith("EDID prelude ms:init/reset+M2PLL/LDO/memory 19/12/0/4 | EDID load:") for t in texts)
    assert any(t.startswith("OSD ms:start/card/console 9/6/32 | console opened") for t in texts)
    assert any(t.startswith("CEC ms:init/function/block 0/1/0 | CEC block on") for t in texts)
    assert any(t.startswith("display setting ms:vars/I-domain/D-domain 12/0/0 | M-domain set-up:start") for t in texts)
    assert next(i for i, t in enumerate(texts) if t.startswith("CEC ms:")) + 1 <= 59      # boot lines up to CEC block on (#497)


def test_phase_values_and_manifest_id_decode():
    assert S.value("ms4", 1, 19 << 24 | 12 << 16 | 255 << 8 | 4) == "19/12/255+/4"
    assert S.value("id", 2, 0x6A45EC22) == "6A45EC22"
    assert S.value("x", 0, 0x01AB) == "0001AB"
    assert S.joins((0xC3, 1, 100), (0xFA, 3, 100)) and not S.joins((0xFA, 3, 100), (0xC3, 1, 100))


HDMI = (ROOT / "tests/data/boot-hdmi-unit1-20261213.log").read_text()      # unit 1, D2 HDMI boot, be2be735 (#502)
HOLD_SET = ("  u00:00:00.600 +  1 ms:boot after a flash:device manifest image id 6A45EC22 is new; console held 30s after the picture"
            "  [fw 600 ms, ring 600]")
HOLD_CLOSE = ("  u00:00:30.480 +30.0 s:console (opened by itself) closed 30s after the picture came (boot after a flash)"
              "  [fw 30480 ms, ring 30480]")


def test_tmds_stable_row_on_hdmi_boot():
    (boot,) = S.log_boots(HDMI)
    assert S.boot_stages(boot)["TMDS stable"] == (344, None)
    assert any(ln.startswith("TMDS stable") for ln in S.stages_table([boot]))
    (dp,) = S.log_boots(TEXT)                                   # a DP boot has no such row at all
    assert not any(ln.startswith("TMDS stable") for ln in S.stages_table([dp]))


def test_lost_initial_line_keeps_the_other_stages():
    lost = "\n".join(ln for ln in HDMI.splitlines() if "in INITIAL for" not in ln)
    (boot,) = S.log_boots(lost)
    st = S.boot_stages(boot)
    assert st["INITIAL"] == (98, None)                         # SEARCH row at 345 ms, 247 ms long
    assert "line lost" in "\n".join(S.stages_table([boot]))
    full = S.boot_stages(S.log_boots(HDMI)[0])
    assert {k: v for k, v in st.items() if k not in ("INITIAL", "_lost")} == {k: v for k, v in full.items() if k != "INITIAL"}


def test_post_flash_hold_close_row():
    assert S.hold_wait_s(HDMI) is None                         # no hold set in this boot
    open_ = HDMI + HOLD_SET + "\n"
    assert abs(S.hold_wait_s(open_) - (30 + 0.476 - 3.049)) < 1e-9     # picture 476 ms + 30 s hold, newest row 3049 ms
    closed = open_ + HOLD_CLOSE + "\n"
    assert S.hold_wait_s(closed) is None
    (boot,) = S.log_boots(closed)
    assert S.boot_stages(boot)["console closed"] == (30480, 30480 - 476)
    assert any(ln.startswith("console closed") for ln in S.stages_table([boot]))
