"""Offscreen smoke test: QT_QPA_PLATFORM=offscreen tools/osd_editor/.venv/bin/python tools/osd_editor/test_smoke.py"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app as A  # noqa: E402
import monitor as MON  # noqa: E402
import sync_fixture  # noqa: E402
import model as M  # noqa: E402

ROOT = A.ROOT
SHOTS = ROOT / "tmp" / "osdedit" / "shots"
TTF = "/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf"

# Offscreen GUI tests run on this fixed unit list, never the live scripts/devices.json (its test flags / cabling change by hand: #372).
# Real serials (dev.py / gui_client look them up); all writable; unit 3 on DDC, unit 2 on DP AUX (light probe).
FIXTURE_UNITS = {
    "1": {"serial": "AWT26110001", "input": "HDMI", "connector": "card1-HDMI-A-1", "bus_kind": "ddc", "test": True},
    "2": {"serial": "AWT26110002", "input": "DP", "connector": "card1-DP-1", "bus_kind": "dp-aux", "test": True},
    "3": {"serial": "AWT26110003", "input": "HDMI", "connector": "card1-HDMI-A-2", "bus_kind": "ddc", "test": True},
}
MON.load_units = lambda: json.loads(json.dumps(FIXTURE_UNITS))
MON.load_references = lambda: {}                 # no reference monitor: its serial is the tests' "unknown monitor" (test_reference_pane covers #390)


def roundtrip(bpp, geom, win):
    gs = M.import_ttf(TTF, bpp, geom)
    win.load_set(gs)
    n = len(gs.tiles)
    win.glyphs.list.setCurrentRow(40)                              # 'A'
    ed = win.glyphs.editor
    ed.color = (1 << bpp) - 1
    before = gs.tiles[40][3, 3]
    assert ed.set_pixel(3, 3, (int(before) + 1) % (1 << bpp))      # edit one pixel
    edited = [t.copy() for t in gs.tiles]
    with tempfile.TemporaryDirectory() as d:
        for vlc in (True, False):
            p = Path(d) / f"f_{bpp}_{geom}_{vlc}.inc"
            M.export_c(gs, p, vlc=vlc)
            back = M.import_c(p)
            assert (back.bpp, back.geom, len(back.tiles)) == (bpp, geom, n), (back.bpp, back.geom, len(back.tiles))
            assert all((a == b).all() for a, b in zip(edited, back.tiles)), "tiles differ after re-import"
            assert M.GlyphSet(bpp, geom, back.tiles).raw() == gs.raw(), "raw bytes differ"
    ed.undo_last()
    assert gs.tiles[40][3, 3] == before
    b = gs.budget()
    print(f"ok {bpp} bpp {geom}: {n} tiles, {b['font_words']} words ({b['pct']:.1f} %), raw {b['raw']} B, vlc {b['vlc']} B")


class FakeBackend:
    """canned script output; records every argv (no hardware, no subprocess).
    live_set / live_get = the in-process DDC/CI writes of the live sliders: `live_latency_s` per call, recorded in `live_calls`"""

    live_latency_s = 0.0

    def __init__(self):
        self.calls, self.limits, self.fail, self.direct = [], [], None, 0
        self.fail_on = []                                # [(substring of the argv, rc, text)] consumed by the first matching call
        self.live_calls, self.live_active, self.live_max, self.live_value, self.live_fail, self.live_times = [], 0, 0, {}, None, []
        self._live_lock = threading.Lock()

    def _live(self, call):
        with self._live_lock:
            self.live_active += 1
            self.live_max = max(self.live_max, self.live_active)
            self.live_calls.append(call)
            self.live_times.append(time.monotonic())
        try:
            time.sleep(self.live_latency_s)                 # the fake write time (a test stand-in for the bus latency)
            if self.live_fail:
                return 1, self.live_fail
            return 0, ""
        finally:
            with self._live_lock:
                self.live_active -= 1

    def live_set(self, u, code, value, row_id, reselect):
        rc, out = self._live(("set", u["serial"], code, value, row_id, reselect))
        if rc == 0:
            self.live_value[(u["serial"], code, row_id)] = value
        return rc, out

    def live_get(self, u, code, row_id):
        rc, out = self._live(("get", u["serial"], code, row_id))
        v = self.live_value.get((u["serial"], code, row_id), 0)
        return (0, f"value {v} max 100") if rc == 0 else (rc, out)

    status_reply = {"ddc": {"volume": 50, "mute": 1, "brightness": 51, "contrast": 75, "power_mode": 0, "input": 1}, "ddc_err": "",
                    "dbg": {"stage": 8, "loop": 4100, "clk": {"cpu": 350.8, "pll": 350.8, "spi": 116.9}, "pwm": 125,
                            "timing": {"w": 1920, "h": 1080, "hz": 60.0}, "timing_why": ""}, "dbg_err": "", "tag": "wb-test",
                    "info": {"info_hres": 1920, "info_vres": 1080, "info_vfreq": 600, "info_loop": 4100}}
    status_calls: list = []

    def status_read(self, u):
        self.status_calls = [*self.status_calls, (time.monotonic(), u["serial"])]
        time.sleep(self.live_latency_s)
        return 0, json.dumps({**self.status_reply, "serial": u["serial"]})

    def run(self, argv, limit_s):
        a = [str(x) for x in argv]
        if "--direct" in a:                              # the app's workers run dev.py --direct; recorded without it (own test checks it)
            a.remove("--direct")
            self.direct += 1
        self.calls.append(a)
        self.limits.append(limit_s)
        if self.fail:
            rc, text, self.fail = self.fail[0], self.fail[1], None
            return rc, text
        for hit in self.fail_on:
            if hit[0] in " ".join(a):
                self.fail_on.remove(hit)
                return hit[1], hit[2]
        if "ddc" in a and "get" in a:
            vals = {"0x62": "VCP 62 CNC x00 x64 x00 x25", "0x8D": "VCP 8D CNC x00 x01 x00 x01", "0x10": "VCP 10 C 64 100",
                    "0x60": "VCP 60 SNC x11", "0xEB": "VCP EB CNC x00 x07 x00 x00"}
            codes = a[a.index("get") + 1:a.index("--unit") if "--unit" in a else None]
            return 0, "".join(f"HDMI-A-2         bus=11  {vals[c]}\n" for c in codes)
        if "settings" in a and ("list" in a or "changes" in a):
            return 0, "\n".join(f"{r['name']} = x (raw {51 if r['name'] == 'brightness' else r['default']})"
                                for r in MON.T.ROWS if r["type"] != "action") + "\nchanges seq 7: all rows read\n"
        if "synclog" in a:
            return 0, sync_fixture.ring_text()                    # the current decoder's own output (scripts/sync_log.py)
        if "health" in a:
            return 0, "diag ok\nPASS\n"
        return 0, "ok\n"


def sync_rows_on_decoder_output():
    """#358: the Sync table takes the decoder's real / delta / start / wrap columns (docs/sync-log-design.md "Host decoded row"),
    never a 16-bit step of its own (moved here from tests/test_log_times.py)"""
    rows = MON.sync_rows(sync_fixture.ring_text())
    assert [r["ms"] for r in rows] == [5, 40, 350, 30, 285_000, 0, 120], rows
    assert [r["delta"] for r in rows][4] == "+ 285 s" and MON.delta_ms("+ 285 s") == 285_000 and MON.delta_ms("+12.3 s") == 12_300
    assert [r["start"] for r in rows] == [True, False, False, False, False, True, False] and not any(r["wrap"] for r in rows)
    assert rows[0]["text"] == "boot: power on started" and rows[1]["text"] == "panel on" and rows[1]["real"] == "15:18:14.045", rows[:2]
    assert rows[1]["raw"] == "[fw 45 ms, ring 45]" and [r["slow"] for r in rows] == [False, False, True, False, True, False, True]
    v3 = MON.sync_rows(sync_fixture.ring_text(False, ms32=False))                  # 16-bit ring: the decoder's wrap rows
    assert sum(r["wrap"] for r in v3) == 5 and v3[1]["text"] == MON.WRAP_TEXT and v3[2]["ms"] is None and v3[2]["real"] == "", v3[:3]
    dr = MON.sync_rows(sync_fixture.dram_text())
    assert [r["boot"] for r in dr] == [7, None, None, None, None, None, 8, None, None], dr
    assert [r["ms"] for r in dr if r["boot"] is None] == [5, 40, 350, 30, 285_000, 0, 120] and dr[1]["start"] and dr[7]["start"]
    assert dr[1]["real"] == "u00:00:00.005"
    summ = MON.sync_summary(rows)
    assert "2 episode starts" in summ and "0 wrap rows" in summ and "slowest step + 285 s" in summ, summ
    print("ok sync_rows: ring (32-bit and 16-bit with wrap rows), --dram; start / wrap / boot rows from the decoder; no own arithmetic")


def settle(app, pg):
    pg.wait_idle()
    app.processEvents()


def quick_test(app, pg, fb):
    """Quick group, read-only rows, enum labels, refresh vs drag, limits, error banner"""
    pg.select_unit("3", read=False)
    n = len(fb.calls)
    pg.saver.setCurrentText("Boot splash")
    pg.saver_start()
    pg.saver_stop()
    pg.saver.setCurrentText("Flash warning")
    pg.saver_start()
    pg.quick["volume"].set_value(33)
    pg.set_row(pg.quick["volume"])
    pg.quick["mute"].w.setCurrentIndex(1)                          # On -> VCP 0x8D = 1
    pg.set_row(pg.quick["mute"])
    pg.rows["disp_rotate"].w.setCurrentIndex(0)
    pg.set_row(pg.rows["disp_rotate"])
    settle(app, pg)
    sent = [" ".join(c[2:]) for c in fb.calls[n:]]
    assert sent == ["ddc set 0xEB 7 --unit 3", "ddc set 0xEB 0 --unit 3", "ddc set 0xEB 5 --unit 3", "ddc set 0x62 33 --unit 3",
                    "ddc set 0x8D 1 --unit 3", "settings set disp_rotate 0 --unit 3", "ddc get 0x62 --unit 3", "ddc get 0x8D --unit 3",
                    "settings get disp_rotate --unit 3"], sent          # every row write reads back (#275)
    pg.quick["brightness"].set_value(70)                         # quick brightness: mailbox row like the tree
    pg.set_row(pg.quick["brightness"])
    settle(app, pg)
    assert [" ".join(c[2:]) for c in fb.calls[-2:]] == ["settings set brightness 70 --unit 3", "settings get brightness --unit 3"], fb.calls[-2:]
    assert pg.rows["brightness"].w.value() == 70
    assert pg.rows["volume"].w.value() == 37 and pg.rows["mute"].w.currentIndex() == 1       # main rows follow the read-back (fake unit: 37)
    pg.quick_get()
    settle(app, pg)
    assert pg.quick["volume"].w.value() == 37 and pg.quick["mute"].w.currentIndex() == 1
    # read-only rows stay disabled on the writable unit; enum rows show the option label
    ro = [sr for sr in pg.rows.values() if sr.read_only]
    assert ro and all(not sr.w.isEnabled() and not sr.btn.isEnabled() for sr in ro), ro
    assert pg.rows["gamma"].label_of(3).strip("( )") == pg.rows["gamma"].r["options"][3]
    assert len(pg.page_items) == 15 and len(pg.all_rows) == len(MON.T.ROWS)
    # a refresh keeps a touched row and a dragged slider
    sr = pg.rows["brightness"]
    sr.set_value(80)
    pg.get_all()
    settle(app, pg)
    assert sr.w.value() == 80 and sr.cur.text() == "unit: 51", (sr.w.value(), sr.cur.text())
    sr.dirty = False
    pg.get_all()
    settle(app, pg)
    assert sr.w.value() == 51
    # timer tick refreshes only when idle, only the rows changed since the last counter (#412); limits from the job and the bus
    n = len(fb.calls)
    pg.refresh_tick()
    settle(app, pg)
    assert len(fb.calls) == n + 1 and fb.calls[-1][2:5] == ["settings", "changes", "7"], fb.calls[-1]
    assert fb.limits[-1] == MON.gui_client.job_limit(["settings", "changes", "7", "--unit", pg.cur], *pg.bus_cost(pg.cur))[0]
    # unit does not answer / call timed out: banner, never a hang, one log line each
    fb.fail = (1, "AWT26110003: no bus with that EDID serial (unit off, wedged, or cabled elsewhere)\n")
    pg.health()
    settle(app, pg)
    assert not pg.banner.isHidden() and "does not answer" in pg.banner.text(), pg.banner.text()
    hl = MON.gui_client.job_limit(["health"], *pg.bus_cost(pg.cur))[0]
    fb.fail = (124, f"limit {hl} s expired, process stopped\n")
    pg.health()
    settle(app, pg)
    assert f"did not finish in {hl} s" in pg.banner.text(), pg.banner.text()
    pg.health()
    settle(app, pg)
    assert pg.banner.isHidden()
    log = pg.log_path.read_text()
    assert "NO ANSWER rc 1" in log and f"TIMEOUT limit {hl} s" in log
    print("ok quick controls, read-only rows, enum labels, refresh vs drag, limits, error banner")


def screens_2bpp_test(app, win):
    """a 2 bpp glyph rendered by osd_model shows on the Screens page (bit-plane layout, tests/test_osd_model.py)"""
    sys.path.insert(0, str(ROOT / "scripts"))
    import osd_model as OM
    import osd_vlc
    lv = [[(x // 3 + y) % 4 for x in range(12)] for y in range(18)]
    data = osd_vlc.pack_planes(lv, 2)
    regs = bytearray(256)
    regs[0x02], regs[0x0A] = 1, 0
    regs[0x0C], regs[0x0D], regs[0x0E] = 2, 0x00, 0x10
    st = OM.OsdState(regs=bytes(regs), font={}, ovl=(1, 0))
    st.pal[1], st.pal[2], st.pal[3] = (50, 0, 0), (150, 0, 0), (250, 0, 0)
    for k in range(18):
        st.font[0x100 + 18 * 3 + k] = list(data[3 * k:3 * k + 3])
    st.font[0], st.font[1], st.font[2] = [0x80, 17, 1], [0, 0, 0], [0x80 | 0x20 | 0x04 | 0x02, 3, 0x08 | 0x01 | 0x40]
    img = OM.render(st, 32, 32, bg=(9, 9, 9))
    d = ROOT / "tmp" / "osdedit" / "catalog_2bpp"
    d.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    Image.fromarray(img).save(d / "glyph2.png")
    (d / "catalog.tsv").write_text(f"name\twhat\tpng\nglyph2\t2 bpp glyph\t{d / 'glyph2.png'}\n")
    win.screens.dirs.addItem("smoke 2 bpp", str(d))
    win.screens.dirs.setCurrentIndex(win.screens.dirs.count() - 1)
    win.go(1)
    app.processEvents()
    assert len(win.screens.rows) == 1 and not win.screens.img.pixmap().isNull()
    shown = {tuple(int(x) for x in img[y, x]) for y in range(18) for x in range(12)}
    assert len(shown - {(9, 9, 9)}) >= 2, shown                        # more than one non-background level drawn
    print("ok screens page shows a 2 bpp glyph rendered by osd_model:", len(shown), "colours")


def monitor_test(app, win):
    fb = FakeBackend()
    logf = ROOT / "tmp" / "osdedit" / "monitor_test.log"
    logf.unlink(missing_ok=True)
    ini = ROOT / "tmp" / "osdedit" / "monitor_test.ini"
    ini.unlink(missing_ok=True)
    pg = MON.MonitorPage(fb, logf, QSettings(str(ini), QSettings.IniFormat), detect=lambda: set())
    pg.select_unit("3", read=False)
    win.stack.addWidget(pg)
    win.stack.setCurrentWidget(pg)                                 # shown: the stale view is read, status probes run
    settle(app, pg)
    fb.calls.clear()
    assert pg.writable() and pg.n() == "3", pg.n()
    pg.get_all()
    pg.wait_idle()
    app.processEvents()
    assert fb.calls[-1][-5:] == ["settings", "list", "--unit", "3"][-4:] or fb.calls[-1][2:] == ["settings", "list", "--unit", "3"]
    assert pg.rows["brightness"].w.value() == 51 and pg.rows["gamma"].w.currentIndex() == 0
    pg.rows["brightness"].set_value(60)
    pg.rows["gamma"].w.setCurrentIndex(3)
    pg.set_row(pg.rows["brightness"])
    pg.set_row(pg.rows["gamma"])
    pg.save()
    pg.inp.setCurrentText("D2")
    pg.input_select()
    pg.host_time()
    pg.health()
    pg.sync_log()
    pg.wait_idle()
    app.processEvents()
    sent = [" ".join(c[1:]) for c in fb.calls]
    for want in ("settings set brightness 60", "settings set gamma 3", "settings save", "kvm.py D2 --units 3",
                 "host_time.py --unit 3 --once", "health", "synclog --whole"):
        assert any(want in x for x in sent), (want, sent)
    assert pg.sync.rowCount() == 7
    assert [pg.sync.item(i, 1).text() for i in range(7)] == ["+  5 ms", "+ 40 ms", "+350 ms", "+ 30 ms", "+ 285 s", "+  0 ms", "+120 ms"]
    assert pg.sync.item(1, 0).text() == "15:18:14.045" and pg.sync.item(1, 2).text() == "panel on"
    assert pg.sync.item(2, 1).foreground().color().name() == "#ff5050" and pg.sync.item(1, 1).foreground().color().name() != "#ff5050"
    assert all(pg.sync.item(i, 2).background().color().name() == MON.START_BG.color().name() for i in (0, 5))      # red start rows
    log = logf.read_text().splitlines()
    iso = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d unit 3 ")
    assert sum(bool(iso.match(x)) for x in log) >= 8 and any("health: ok, PASS" in x for x in log), log
    quick_test(app, pg, fb)
    n = len(fb.calls)
    pg.states["1"].info = {**pg.states["1"].info, "test": False}  # a working screen: read-only
    pg.select_unit("1", read=False)
    assert not pg.writable() and not pg.rows["brightness"].btn.isEnabled()
    pg.run("probe", ["x"], None)
    assert len(fb.calls) == n
    SHOTS.mkdir(parents=True, exist_ok=True)
    pg.states["1"].info = {**pg.states["1"].info, "test": True}
    pg.select_unit("3", read=False)
    win.resize(1400, 900)
    app.processEvents()
    win.grab().save(str(SHOTS / "editor_monitor.png"))
    print("ok monitor page: get/set/save/input/host time/health/sync log through the fake backend,", len(log), "log lines")


def main():
    app = QApplication([])
    win = A.Window()
    win.show()
    for bpp, geom in ((1, "12x18"), (2, "24x36"), (4, "24x36")):
        roundtrip(bpp, geom, win)
    # OsdEdit 2523V txt (scratch output of the vendor tool, not committed) decodes to a 1 bpp 12x18 tile
    ox = ROOT / "tmp" / "osdedit" / "o_2523v.txt"
    if ox.exists():
        gs = M.import_c(ox)
        assert gs.tiles and gs.tiles[0].shape == (18, 12), gs.tiles[:1]
        print("ok OsdEdit 2523V txt import:", len(gs.tiles), "tile(s)")
    SHOTS.mkdir(parents=True, exist_ok=True)
    win.load_set(M.import_ttf(TTF, 2, "24x36"))
    win.glyphs.list.setCurrentRow(40)
    win.go(0)
    app.processEvents()
    win.grab().save(str(SHOTS / "editor_glyphs.png"))
    win.go(1)
    win.screens.load_dir()
    win.resize(1280, 760)
    app.processEvents()
    win.grab().save(str(SHOTS / "editor_screens.png"))
    print("screens loaded:", len(win.screens.rows))
    screens_2bpp_test(app, win)
    sync_rows_on_decoder_output()
    monitor_test(app, win)
    print("PASS")


if __name__ == "__main__":
    main()
