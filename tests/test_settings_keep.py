"""settings_keep (awto-ddc#219, #404): plan, layout comparison, bulk aux read, what a snapshot reads. Offline (fake bus; sim test
needs the fw_image fixture). Run: python3 -m pytest tests/test_settings_keep.py"""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import settings_keep as K

ROWS = {"disp_rotate": {"name": "disp_rotate", "min": 0, "max": 1}, "osd_font": {"name": "osd_font", "min": 0, "max": 1},
        "console_mode": {"name": "console_mode", "min": 0, "max": 2}, "contrast": {"name": "contrast", "min": 0, "max": 100}}
STORE = {"sdk": "s" * 16, "aux": "a" * 16}
AUX_BASE = 0xEDF0
MAP = f"XS_awto_settings_settings=0x{AUX_BASE:x}\n"


def table():
    return {"ROWS": copy.deepcopy(K.load_table(ROOT / "scripts/settings_table.py")["ROWS"]), "STORE": dict(STORE)}


# ---- plan ----
def test_wiped_rows_are_restored():
    todo, notes, kept = K.plan({"disp_rotate": 1, "osd_font": 1, "contrast": 50},
                               {"disp_rotate": 0, "osd_font": 0, "contrast": 50, "console_mode": 1}, ROWS)
    assert [(r["name"], v, cur) for r, v, cur, _ in todo] == [("disp_rotate", 1, 0), ("osd_font", 1, 0)]
    assert kept == 1 and notes == ["console_mode: new row, default 1"]


def test_unchanged_flash_does_nothing():
    todo, _notes, kept = K.plan({"disp_rotate": 1, "contrast": 40}, {"disp_rotate": 1, "contrast": 40, "osd_font": 0, "console_mode": 1}, ROWS)
    assert todo == [] and kept == 2


def test_dropped_and_out_of_range_rows_are_reported_not_guessed():
    todo, notes, kept = K.plan({"sync_console": 1, "console_mode": 7}, {"disp_rotate": 0, "osd_font": 0, "contrast": 50, "console_mode": 1}, ROWS)
    assert todo == [] and kept == 0
    assert "sync_console: no longer a stored row (was 1); dropped" in notes
    assert "console_mode: was 7, outside the new range 0..2; default 1 stays" in notes


def test_changed_default_is_not_undone():
    """#358: unit 1 held backlight_on_delay 100 = the old default; the new image's default is 120: 120 stays.
    A value the user set (not the old default) is still restored."""
    rows = {"backlight_on_delay": {"name": "backlight_on_delay", "min": 0, "max": 255, "default": 120}}
    todo, notes, _kept = K.plan({"backlight_on_delay": 100}, {"backlight_on_delay": 120}, rows, {"backlight_on_delay": 100})
    assert todo == [] and any("old default 100" in n for n in notes)
    todo, _n, _k = K.plan({"backlight_on_delay": 140}, {"backlight_on_delay": 120}, rows, {"backlight_on_delay": 100})
    assert [(r["name"], v) for r, v, _c, _w in todo] == [("backlight_on_delay", 140)]
    todo, _n, _k = K.plan({"backlight_on_delay": 100}, {"backlight_on_delay": 120}, rows, None)     # an old snapshot without defaults
    assert len(todo) == 1


def test_old_default_kept_by_an_unchanged_layout_follows_the_new_default():
    """#404: layout unchanged, so the flash kept 100 (the old default): it is moved to the new default 120"""
    rows = {"backlight_on_delay": {"name": "backlight_on_delay", "min": 0, "max": 255, "default": 120}}
    todo, _n, _k = K.plan({"backlight_on_delay": 100}, {"backlight_on_delay": 100}, rows, {"backlight_on_delay": 100}, ["backlight_on_delay"])
    assert [(r["name"], v, cur) for r, v, cur, _ in todo] == [("backlight_on_delay", 120, 100)]


# ---- layout comparison ----
def test_same_tables_are_the_same_layout():
    lay = K.compare(table(), table())
    assert lay["aux"] and lay["sdk"] and lay["defaults"] == {} and lay["why"] == []


def test_changed_default_only_keeps_the_layout():
    t1 = table()
    r = next(r for r in t1["ROWS"] if r["name"] == "contrast")
    r["default"] += 1
    lay = K.compare(table(), t1)
    assert lay["aux"] and lay["sdk"] and list(lay["defaults"]) == ["contrast"]


def test_aux_row_change_or_unknown_store_is_a_layout_change():
    t1 = table()
    k = next(i for i, r in enumerate(t1["ROWS"]) if "nv" in r["flags"] and not K.is_sdk(r))
    t1["ROWS"][k]["max"] += 1
    lay = K.compare(table(), t1)
    assert not lay["aux"] and lay["sdk"]
    t0 = table()
    t0["STORE"] = None                                  # an image table from before #404
    lay = K.compare(t0, table())
    assert not lay["aux"] and not lay["sdk"] and any("unknown" in w for w in lay["why"])
    assert not K.compare(table(), None)["aux"]


# ---- fake debug slave: dbg_xdata block path over a byte array ----
class FakeIo:
    def __init__(self, mem: dict):
        self.mem, self.cmd, self.msgs = mem, None, 0

    def write(self, dev8, sub, data):
        self.msgs += 1
        if sub == 0x3C:
            self.cmd = bytes(data)
        return True

    def read(self, dev8, sub, n):
        self.msgs += 1
        lo, hi, ln, seq = self.cmd
        a = hi << 8 | lo
        d = bytes(self.mem.get(a + i, 0) for i in range(ln))
        return d + bytes([(seq + lo + hi + sum(d)) & 0xFF])


class FakeBox:
    def __init__(self, vals):
        self.vals, self.gets = vals, []

    def get_row(self, r):
        self.gets.append(r["name"])
        return self.vals[r["name"]]


def pack(rows, vals: dict) -> bytes:
    """settings.c set_aux_pack"""
    out = bytearray([K.aux_check(rows)])
    for r in rows:
        if "nv" not in r["flags"] or K.is_sdk(r):
            continue
        v, w = vals[r["name"]], K.aux_width(r)
        out += bytes([(v - r["min"] + r["step"] // 2) // r["step"]]) if w == 0 else (v & 0xFFFF).to_bytes(2, "little")[:w]
    return bytes(out)


def xdata(rows, vals: dict, saved: dict | None = None) -> dict:
    """val[] (big-endian int16, every row), struct row, rec = the aux block as last saved"""
    r0 = rows[-1]                                       # settings.c `row`: the last row loaded
    st = bytes([r0["id"], K.TYPES[r0["type"]], 0, 0, 0]) + b"".join(r0[k].to_bytes(2, "big") for k in ("min", "max", "step", "default"))
    b = b"".join((vals.get(r["name"], 0) & 0xFFFF).to_bytes(2, "big") for r in rows) + st + bytes(K.ROW_BYTES - len(st))
    b += pack(rows, saved or vals)
    mem = {AUX_BASE + i: x for i, x in enumerate(b)}
    return mem


def values(rows):
    return {r["name"]: min(r["max"], max(r["min"], r["default"] + (1 if r["max"] > r["default"] else 0)))
            for r in K.stored_rows(rows)}


def test_bulk_read_decodes_every_aux_row_and_reports_unsaved():
    rows = table()["ROWS"]
    vals = values(rows)
    aux = [r["name"] for r in K.stored_rows(rows) if not K.is_sdk(r)]
    saved = dict(vals, **{aux[0]: rows[[r["name"] for r in rows].index(aux[0])]["min"]})
    io = FakeIo(xdata(rows, vals, saved))
    got = K.read_aux_bulk(io, MAP, rows, True, aux)
    assert got == {n: vals[n] for n in aux}
    assert io.msgs <= 2 * ((2 * len(rows) + K.ROW_BYTES + K.aux_bytes(rows)) // 24 + 2)    # 2 messages per 24 B chunk
    assert K.read_aux_bulk(FakeIo(xdata(rows, vals)), MAP, rows, False, aux) is None     # wrong byte order: out of range, refused


def test_bulk_read_refuses_a_wrong_layout_and_read_rows_falls_back_per_row():
    rows = table()["ROWS"]
    vals = values(rows)
    mem = xdata(rows, vals)
    mem[AUX_BASE + 2 * len(rows) + 6] ^= 0x01         # `row`.min of the last row: not the table's
    aux = [r["name"] for r in K.stored_rows(rows) if not K.is_sdk(r)]
    box = FakeBox(vals)
    assert K.read_rows(FakeIo(mem), box, MAP, rows, aux, True) == {n: vals[n] for n in aux}
    assert box.gets == aux                              # logged fallback: per row


# ---- what a snapshot reads ----
def run_snapshot(tmp_path, monkeypatch, t0, t1, full=False):
    rows = t0["ROWS"]
    vals = values(rows)
    io, box = FakeIo(xdata(rows, vals)), FakeBox(vals)
    box.sessions = 0
    p0, p1 = tmp_path / "old.settings_table.py", tmp_path / "new.settings_table.py"
    for p, t in ((p0, t0), (p1, t1)):
        p.write_text(f"STORE = {t['STORE']!r}\nROWS = {t['ROWS']!r}\n")
    (tmp_path / "x-be.map").write_text(MAP)

    def session(a, m, fn, schema=True):
        box.sessions += 1
        return fn(io, box, MAP)
    monkeypatch.setattr(K, "session", session)
    monkeypatch.setattr(K, "LOG", tmp_path / "keep.log")
    import i2cbus
    monkeypatch.setattr(i2cbus, "require_unit", lambda *a, **k: None)
    a = SimpleNamespace(bus=1, serial="S", map=str(tmp_path / "x-be.map"), table=p0, new_table=p1, full=full, out=tmp_path / "snap.json")
    assert K.snapshot(a, None) == 0
    return json.loads(a.out.read_text()), box, (tmp_path / "keep.log").read_text()


def test_unchanged_layout_skips_the_snapshot(tmp_path, monkeypatch):
    snap, box, log = run_snapshot(tmp_path, monkeypatch, table(), table())
    assert snap["mode"] == "skip" and snap["values"] == {} and box.gets == [] and box.sessions == 0     # the bus is not touched
    assert "settings layout unchanged: snapshot/restore skipped" in log


def test_changed_default_only_reads_nothing_before_the_flash(tmp_path, monkeypatch):
    t1 = table()
    next(r for r in t1["ROWS"] if r["name"] == "contrast")["default"] += 1
    snap, box, _ = run_snapshot(tmp_path, monkeypatch, table(), t1)
    assert snap["mode"] == "skip" and box.gets == [] and list(snap["layout"]["defaults"]) == ["contrast"]


def test_aux_layout_change_reads_aux_in_bulk_only(tmp_path, monkeypatch):
    t1 = table()
    next(r for r in t1["ROWS"] if "nv" in r["flags"] and not K.is_sdk(r))["max"] += 1
    snap, box, _ = run_snapshot(tmp_path, monkeypatch, table(), t1)
    aux = {r["name"] for r in K.stored_rows(table()["ROWS"]) if not K.is_sdk(r)}
    assert set(snap["values"]) == aux and box.gets == []


def test_restore_after_skip_touches_only_changed_default_rows(tmp_path, monkeypatch):
    t1 = table()
    rows1 = {r["name"]: r for r in t1["ROWS"]}
    rows1["contrast"]["default"] += 1
    old_def = rows1["contrast"]["default"] - 1
    snap = {"serial": "S", "mode": "skip", "values": {}, "defaults": {r["name"]: r["default"] for r in K.stored_rows(table()["ROWS"])},
            "rows": [r["name"] for r in K.stored_rows(table()["ROWS"])]}
    (tmp_path / "snap.json").write_text(json.dumps(snap))
    (tmp_path / "new.settings_table.py").write_text(f"STORE = {STORE!r}\nROWS = {t1['ROWS']!r}\n")
    writes = []

    class Box(FakeBox):
        def set_row(self, r, v, confirm):
            writes.append((r["name"], v))
            return v

        def call(self, *a):
            writes.append(("save",))

    box = Box({"contrast": old_def})
    monkeypatch.setattr(K, "session", lambda a, m, fn, schema=True: fn(FakeIo({}), box, MAP))
    monkeypatch.setattr(K, "LOG", tmp_path / "keep.log")
    import i2cbus
    monkeypatch.setattr(i2cbus, "require_unit", lambda *a, **k: None)
    a = SimpleNamespace(bus=1, serial="S", map="x-be.map", table=tmp_path / "new.settings_table.py", snapshot=tmp_path / "snap.json")
    assert K.restore(a, SimpleNamespace(CMD=0xE3)) == 0
    assert box.gets == ["contrast"] and writes == [("contrast", old_def + 1), ("save",)]


# ---- bulk == per row on the real image (sim) ----
@pytest.mark.slow
def test_bulk_read_matches_the_mailbox_in_the_sim(fw_image):
    import fw_sim
    import settings_cli as C
    t = K.load_table(fw_image.settings_table)
    mt = Path(fw_image.map).read_text(errors="replace")
    bus = fw_sim.SimBus(fw_image.bin, fw_image.map)
    try:
        aux = [r["name"] for r in K.stored_rows(t["ROWS"]) if not K.is_sdk(r)]
        bulk = K.read_aux_bulk(bus, mt, t["ROWS"], "-be" in Path(fw_image.map).name, aux)
        box = K.fast_box(C)(bus, mt, sim=True)
        by = {r["name"]: r for r in t["ROWS"]}
        assert bulk is not None and bulk == {n: box.get_row(by[n]) for n in aux}
    finally:
        bus.close()


@pytest.mark.slow
def test_prepare_saves_pending_settings_and_sets_the_led_in_the_sim(fw_image):
    """#404 AWTO_TC_FLASH_PREP: a dirty aux row and panel time are written (mask clear, flush why 8), LED pins both on, done count"""
    import dbg_xdata
    import fw_sim
    import nv_test
    import settings_cli as C
    mt = Path(fw_image.map).read_text(errors="replace")
    if nv_test.sym(mt, "g_ucAwtoFlashPrep") is None:
        pytest.skip("image without the prepare command")
    t = K.load_table(fw_image.settings_table)
    bus = fw_sim.SimBus(fw_image.bin, fw_image.map)
    try:
        box = K.fast_box(C)(bus, mt, sim=True)
        r = next(r for r in t["ROWS"] if r["name"] == "osd_transparency" or (not K.is_sdk(r) and "nv" in r["flags"] and r["max"] > r["min"]))
        box.set_row(r, r["max"] if box.get_row(r) != r["max"] else r["min"], True)    # dirty, the gate would wait >= 10 s
        nv = nv_test.sym(mt, "g_stAwtoNv")
        d0 = nv_test.decode(dbg_xdata.read_blocks(bus, nv, nv_test.NV_SIZE))
        assert d0["mask"] & ~0x20 != 0
        assert K.prep_run(bus, box, mt, sim=True) is None
        d = nv_test.decode(dbg_xdata.read_blocks(bus, nv, nv_test.NV_SIZE))
        assert d["mask"] == 0 and d["why"] == K.NV_WHY_FLASH and d["item_wr"] > d0["item_wr"]
        bus.wait(0.05)                                  # 50 Timer2 ticks: the breathe ISR must leave the pins alone
        assert bus.m.rd(0xB0, 1, "sfr")[0] & K.LED_PIN == 0                  # P3.5 latch: LED off through the ISP halt
        assert bus.xdata(nv_test.sym(mt, "isr_g_ucAwtoLedMode"))[0] == K.LED_FLASH
    finally:
        bus.close()
