"""scripts/flash_screen.py and scripts/gen_flash_screen.py mirror constants of fw/test/flash_screen.c (#232): they must agree."""
import itertools
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import flash_screen as FS
import gen_flash_screen as L


@pytest.fixture(autouse=True)
def _text_on(monkeypatch):
    # rtd_flash_image.project_s sets FS.TEXT globally; another test's short run must not leak in
    monkeypatch.setattr(FS, "TEXT", True)


def c_define(name: str, text: str | None = None) -> int:
    src = text if text is not None else (ROOT / "fw/test/flash_screen.c").read_text()
    m = re.search(rf"#define\s+{name}\s+(\S+)", src)
    assert m, name
    return eval(m.group(1), {}, {})       # numbers / simple expressions of numbers only


def test_layout_matches_generated_header():
    inc = (ROOT / "fw/test/flash_screen_data.inc").read_text()
    for name, val in (("COLS", L.COLS), ("ROWS", L.ROWS), ("PM_COLS", L.PM_COLS), ("PM_ROWS", L.PM_ROWS), ("PM_COL0", L.PM_COL0),
                      ("PM_ROW0", L.PM_ROW0), ("PM_TILES", L.PM_TILES), ("TEXT_ID0", L.TEXT_ID0), ("BLANK", L.BLANK)):
        assert c_define(f"AWTO_FS_{name}", inc) == val, name


def font_inc_define(name: str) -> int:
    return c_define(name, (ROOT / "fw/rtdfw/awto/osd/font_data.inc").read_text())


def text_font_base() -> int:
    """OSD_FONT_AT of fw/rtdfw/awto/osd/font.c from its generated inputs."""
    src = (ROOT / "fw/rtdfw/awto/osd/font.c").read_text()
    words, tile = c_define("OSD_SRAM_WORDS", src.replace("u ", " ")), c_define("OSD_TILE_WORDS", src.replace("u ", " "))
    return words - tile * (font_inc_define("OSD_ICON_FIRST") + font_inc_define("OSD_ICON_N") * font_inc_define("OSD_ICON_TILES"))


def test_text_ids_are_the_text_font_map():
    """Text glyph id = TEXT_ID0 + the firmware's font_ids entry (osd_font_glyph); ids stay 8-bit (B0 id bit 8 = 0)."""
    inc = (ROOT / "fw/rtdfw/awto/osd/font_data.inc").read_text()
    assert len(L.FONT) == font_inc_define("OSD_FONT_TILES") == L.FONT["~"] + 1
    assert all(f"{n},  /* {ch!r} */" in inc for ch, n in L.FONT.items())
    assert L.ids("A ")[:2] == [L.TEXT_ID0 + L.FONT["A"], L.BLANK] and max(L.ids(L.FONT_CHARS[-L.COLS:])) < 256


def test_screen_stays_below_the_text_font():
    """Map words and the Pac-Man tiles end at or below the text font's base: the screen never touches the font (#443)."""
    words = L.ROWS + 1 + L.COLS * L.ROWS
    assert words <= text_font_base() - L.PM_TILES * 9


def test_qc_osd_below_text_font():
    """fw/test/qc_osd.c (AwtoOsdScreenBeginLow): map 856 words, 1-bit + 2-bit tiles reserved, then the decoded 4-bit blob."""
    import re

    import osd_vlc
    t = (ROOT / "fw/test/qc_osd_data.inc").read_text()
    m = re.search(r"g_qcLuffy\[[^\]]*\]\s*=\s*\{([^}]*)\}", t)
    luffy = osd_vlc.decode(bytes(int(x, 0) for x in m.group(1).split(",") if x.strip()))
    src = (ROOT / "fw/test/qc_osd.c").read_text()
    end = c_define("AWTO_QC_MAP_WORDS", src) + 9 * (c_define("AWTO_QC_1BIT_TILES", src) + c_define("AWTO_QC_2BIT_TILES", src)) + len(luffy) // 3
    assert end <= text_font_base()


def test_layout_check_finds_the_title(tmp_path):
    img = tmp_path / "a.bin"
    img.write_bytes(b"\xff" * 100 + L.title_bytes() + b"\x00")
    assert FS.layout_ok(img) and FS.layout_ok(None)
    img.write_bytes(b"\xff" * 200)
    assert not FS.layout_ok(img)


def test_char_commands():
    assert FS.CHAR_B0 == c_define("AWTO_FS_CHAR_B0")
    assert FS.BG == c_define("AWTO_FS_BG") and FS.YELLOW == c_define("AWTO_FS_YELLOW") and FS.WHITE == c_define("AWTO_FS_WHITE")
    assert FS.FG_SHIFT == c_define("AWTO_FS_FG_SHIFT")
    assert FS.CHAR_WORD == L.ROWS + 1 == c_define("AWTO_FS_ROWS", (ROOT / "fw/test/flash_screen_data.inc").read_text()) + 1


def test_generated_file_current():
    assert (ROOT / "fw/test/flash_screen_data.inc").read_text() == L.text()


def test_vcp_value():
    reg = next(r for r in (ROOT / "fw/rtdfw/settings/registry.tsv").read_text().splitlines() if r.startswith("121\t")).split("\t")
    assert reg[14].split("|")[FS.VCP_FLASH_SCREEN] == "Flash warning"
    assert reg[11] == f"0x{FS.VCP_SAVER:02X}"


def test_text_rows_fit():
    info = {"phase": "BANKED", "bank": 14, "nbank": 15, "addr": 0xFF000, "sec": 224, "nsec": 224, "pct": 100, "iface": "DP-AUX 1000 KHZ BURST", "bad": 12, "recov": 3, "t": 3599, "skip": 224, "nimg": 224}
    assert len(FS.rows_text(info)) == len(L.ROW_LINES)
    assert FS.rows_text(info)[0].endswith("SKIP 224/224")
    for t in FS.rows_text(info):
        assert len(t) <= L.COLS and all(ch in L.FONT for ch in t.upper()), t


INFO = {"phase": "BANKED", "bank": 0, "nbank": 15, "addr": 0, "sec": 1, "nsec": 10, "pct": 10, "bad": 0, "recov": 0, "t": 1.0}
SECTOR, BANK = 0x1000, 0x10000                              # rtd_flash_image geometry: 4 KiB sector, 64 KiB code bank
IFACE = "DP-AUX 100 KHZ BURST"
NVIDIA_MSG_S = 0.041                                        # #404: 21 ms per ISP message + the 20 ms per-message pause (#406 / #408)
INTEL_MSG_S = 0.002                                         # Intel GMBUS, per the #404 brief
FULL_NSEC = 240                                             # 2026-12-02 full flash of unit 3 (#404)
NVIDIA_WORK_S = 540.2 - 169.5                               # its total minus its screen bucket
INTEL_WORK_S = 23.7                                         # Intel 1 MHz full flash with the screen off (docs/flash-screen.md)


def info_at(nsec):
    def f(k, t):
        s = k * SECTOR
        return {"phase": "BANKED", "bank": s // BANK, "nbank": 15, "addr": s, "sec": k + 1, "nsec": nsec, "pct": (k + 1) * 100 // nsec,
                "bad": 0, "recov": 0, "t": t, "skip": 0, "nimg": nsec, "iface": IFACE}
    return f


def cell_of(word: int, rot: int) -> int:
    p = word - FS.CHAR_WORD
    return FS.CELLS - 1 - p if rot else p


def test_pacman_static_and_smaller():
    assert (L.PM_DISC, L.PM_DISC) == (3 * L.TILE_W, 2 * L.TILE_H)       # 36 x 36 px = 3 x 2 tiles
    assert len(L.glyph_list()) == L.PM_TILES == L.PM_COLS * L.PM_ROWS    # one frame, no closed-mouth tiles


def test_blank_glyph_is_the_firmware_fill():
    assert FS.GLYPH_BLANK == L.TEXT_ID0 + L.FONT[" "]
    assert re.search(r"AWTO_FS_ROW_TITLE\)\s*\?.*:\s*AWTO_FS_BLANK;", (ROOT / "fw/test/flash_screen.c").read_text())   # FsCellId: text rows blank


@pytest.mark.parametrize("rot", [0, 1])
def test_port_model_holds_the_text_after_updates(rot):
    """Runs of words land where per-cell writes did: the map equals the text rows (blank where no text), never a Pac-Man cell."""
    clk = FS.SimClock()
    port = FS.PortModel(clk, NVIDIA_MSG_S)
    p = FS.Painter(rot, clk, log=lambda _s: None)
    o = FS._osd(port)
    f = info_at(30)
    pm = {(L.PM_ROW0 + r) * L.COLS + L.PM_COL0 + c for r in range(L.PM_ROWS) for c in range(L.PM_COLS)}
    for k in range(30):
        clk.now += 3.0
        info = f(k, clk.now)
        if p.tick(o, info):
            cells = FS._cells(info)
            for word, (b0, g, col) in port.words.items():
                c = cell_of(word, rot)
                assert c not in pm and (b0, col) == (FS.CHAR_B0, FS.COLOR) and g == cells[c], (k, c)
            assert {c for c, g in cells.items() if g != FS.GLYPH_BLANK} <= {cell_of(w, rot) for w in port.words}


def test_message_count_matches_the_port():
    clk = FS.SimClock()
    port = FS.PortModel(clk, 0.0)
    p = FS.Painter(1, clk, log=lambda _s: None)
    f = info_at(40)
    for k in range(40):
        clk.now += FS.THROTTLE_S
        before = port.msgs
        runs, msgs = p.plan(f(k, clk.now))
        assert p.tick(FS._osd(port), f(k, clk.now)) == bool(runs)
        assert port.msgs - before == msgs


def test_runs_bridge_one_cell_gaps():
    p = FS.Painter(0, log=lambda _s: None)
    runs, _ = p.plan({**INFO, "iface": IFACE})
    p.held.update({s + i: g for s, ids in runs for i, g in enumerate(ids)})
    runs, msgs = p.plan({**INFO, "sec": 2, "addr": 0x1000, "pct": 20, "iface": IFACE})   # ADDR 00000 -> 01000, SEC 1 -> 2, 10% -> 20%
    gaps = [b - (a + len(ia)) for (a, ia), (b, _) in itertools.pairwise(runs)]
    assert all(g > FS.RUN_BRIDGE for g in gaps)
    assert msgs == FS.SETUP_MSGS + sum(FS.RUN_MSGS + FS.CELL_MSGS * len(ids) for _, ids in runs)


def _times(nsec, work_s, msg_s, share=FS.SCREEN_SHARE):
    """simulate with the update times recorded: (painter, [(sec, clock) of each update])."""
    secs = []
    clk = FS.SimClock()
    port = FS.PortModel(clk, msg_s)
    p = FS.Painter(0, clk, share, log=lambda _s: None)
    f = info_at(nsec)
    for k in range(nsec):
        clk.now += work_s / nsec
        if p.tick(FS._osd(port), f(k, clk.now)):
            secs.append((k + 1, clk.now))
    return p, secs


def test_slow_bus_within_budget_first_and_last_drawn():
    p, ups = _times(FULL_NSEC - 1, NVIDIA_WORK_S, NVIDIA_MSG_S)         # within the budget, + the forced last update
    assert ups[0][0] == 1 and len(ups) > 2
    assert p.spent <= FS.SCREEN_SHARE * (ups[-1][1] - p.first_end) * 1.1
    _, period_only = _times(FULL_NSEC, NVIDIA_WORK_S, NVIDIA_MSG_S, share=float("inf"))
    assert len(ups) < len(period_only) / 4                              # budget-limited, not period-limited
    p, ups = _times(FULL_NSEC, NVIDIA_WORK_S, NVIDIA_MSG_S)
    assert ups[0][0] == 1 and ups[-1][0] == FULL_NSEC                  # first and last update always


def test_fast_bus_unchanged_every_THROTTLE_S():
    assert FS.THROTTLE_S == 5.0
    _, ups = _times(224, INTEL_WORK_S, INTEL_MSG_S)
    _, period_only = _times(224, INTEL_WORK_S, INTEL_MSG_S, share=float("inf"))   # no budget = the THROTTLE_S period alone
    assert [s for s, _ in ups] == [s for s, _ in period_only]
    assert ups[0][0] == 1 and ups[-1][0] == 224 and len(ups) >= INTEL_WORK_S // FS.THROTTLE_S


def test_errors_and_last_sector_draw_at_once():
    clk = FS.SimClock()
    port = FS.PortModel(clk, NVIDIA_MSG_S)
    p = FS.Painter(0, clk, log=lambda _s: None)
    o = FS._osd(port)
    f = info_at(10)
    assert p.tick(o, f(0, 1.0))
    clk.now += 0.1
    assert not p.tick(o, f(1, 1.1))
    assert p.tick(o, {**f(2, 1.2), "bad": 1})
    clk.now += 0.1
    assert p.tick(o, f(9, 1.3) | {"bad": 1})


def test_no_text_for_another_layout(monkeypatch, tmp_path):
    marker = tmp_path / "shown"
    marker.write_text('{"rot": 0, "text": false}')
    monkeypatch.setattr(FS, "_marker", lambda: marker)
    monkeypatch.setattr(FS, "_paint", None)
    monkeypatch.setattr(FS, "say", lambda _s: None)
    port = FS.PortModel()
    FS.tick(port, 0, {**INFO, "iface": IFACE})
    assert FS._paint is False and not port.words
    FS.clear(port)
    assert FS._paint is None and not marker.exists()


def test_tick_best_effort_and_clear(monkeypatch, tmp_path):
    marker = tmp_path / "shown"
    marker.write_text('{"rot": 1}')
    monkeypatch.setattr(FS, "_marker", lambda: marker)
    monkeypatch.setattr(FS, "_paint", None)
    monkeypatch.setattr(FS, "say", lambda _s: None)
    port = FS.PortModel()
    FS.tick(port, 0, {**INFO, "iface": IFACE})
    assert FS._paint is not None and FS._paint.rot == 1 and port.words
    FS.tick(None, 1, {**INFO, "sec": 10, "pct": 100})                   # a broken bus: logged, no raise
    FS.clear(port)
    assert FS._paint is None and not marker.exists()


@pytest.mark.parametrize("shown", [False, True])
def test_projection_adds_the_screen_budget(monkeypatch, shown):
    import rtd_flash_image as I
    monkeypatch.setattr(I, "dry_page", lambda *a: 0.1)
    monkeypatch.setattr(I, "_msg_cost", lambda isp: (NVIDIA_MSG_S, 2 * NVIDIA_MSG_S))
    monkeypatch.setattr(I.FSCR, "shown", lambda: shown)
    monkeypatch.setattr(I, "log", lambda _s: None)
    monkeypatch.setattr(I.RUN, "screen_s", -1.0)                       # restored after the test (RUN is the flasher's global)
    img =b"\x00" * (FULL_NSEC * SECTOR)
    total = I.project_s(None, img, list(range(FULL_NSEC)), True)
    if not shown:
        assert I.RUN.screen_s == 0.0
        return
    work = total - I.RUN.screen_s
    p = FS.simulate(FULL_NSEC, work, NVIDIA_MSG_S, lambda k, t: I._screen_info(list(range(FULL_NSEC)), k, t))
    assert I.RUN.screen_s == pytest.approx(p.first_s + p.spent) and I.RUN.screen_s > 0
    assert p.spent <= FS.SCREEN_SHARE * work * 1.1                       # the budget, + the forced last update


def test_estimate_nvidia_full_flash(monkeypatch):
    """Model numbers for the 2026-12-02 NVIDIA full flash (docs/flash-screen.md): printed for the doc (-s), bounded here.
    'old' = the per-cell writes before #404 (8 messages a cell, every text cell on the first update, period only)."""
    with monkeypatch.context() as m:
        m.setattr(FS, "RUN_BRIDGE", -1)
        m.setattr(FS, "GLYPH_BLANK", UNSEEN := -2)
        assert UNSEEN not in L.ids("")
        for msg_s in (0.021, NVIDIA_MSG_S):
            print(f"old, msg {msg_s * 1e3:.0f} ms: {FS.simulate(FULL_NSEC, NVIDIA_WORK_S, msg_s, info_at(FULL_NSEC), float('inf')).summary()}")
    for msg_s in (0.021, NVIDIA_MSG_S):
        for share in (FS.SCREEN_SHARE, 0.10, float("inf")):
            p = FS.simulate(FULL_NSEC, NVIDIA_WORK_S, msg_s, info_at(FULL_NSEC), share)
            print(f"msg {msg_s * 1e3:.0f} ms share {share}: {p.summary()}")
        p = FS.simulate(FULL_NSEC, NVIDIA_WORK_S, msg_s, info_at(FULL_NSEC))
        assert p.first_s + p.spent < 169.5 / 3
