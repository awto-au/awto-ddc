#!/usr/bin/env python3
"""Keep a unit's stored settings across a flash (awto-ddc#219, #404): read only what the flash can change, restore it after.

usage: settings_keep.py snapshot --bus B --serial S --map MAP [--table T] [--new-table T1] [--full] --out FILE
       settings_keep.py prepare  --bus B --serial S --map MAP
       settings_keep.py restore  --bus B --serial S --map MAP [--table T] --snapshot FILE
  --table: the image's own host table (tmp/fw/<tag>.settings_table.py); snapshot: the running image, restore: the new one.
  --new-table: the image about to be flashed. Without it (or --full) every stored row is read.
  Stored rows live in flash 0xFB000-0xFCFFF (SDK EEPROM emulation), never erased by a flash: a part whose layout is the same in
  both images (compare()) keeps its bytes and meaning, so it is not read. Parts:
    aux: rows without an SDK field (settings.c aux block); same = same ordered (id, name, type, min, max, step) + STORE['aux'].
    sdk: rows on SDK store fields (nv_gate.c set_sdk_get); same = same (id, name, type, min, max) set + STORE['sdk'].
  aux rows: one bulk XDATA read of settings.c val[] (block path, validated by settings.c `row`); sdk rows: per row (mailbox).
  prepare (dev.py flash, after the snapshot, before ISP): test cmd AWTO_TC_FLASH_PREP: the firmware saves every pending item
           and panel time (unsaved RAM changes survive the flash), sets the LED to both colours, then counts g_ucAwtoFlashPrep.
  restore: per read row that still exists, a value the flash reset is written back, saved once; a row that held the OLD default
           follows a changed default (#358), also when its layout is unchanged (read after the flash, only those rows).
  dev.py flash runs both around every flash; a failure here only warns, it never fails the flash.
Log: ./tmp/logs/settings_keep.log
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import isostamp
from _log import log_line as _log_line

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _repo import ROOT

LOG = ROOT / "tmp/logs/settings_keep.log"
# a flashed unit answers the mailbox ~1.5 s after the reset (boot log: ACTIVE at ~1.5 s); 5 s = the repo's monitor-wait limit,
# expiry: nothing restored, the snapshot file stays for a manual `restore`
BOOT_WAIT_S = 5.0
POLL_S = 0.5            # one mailbox probe (debug link on + schema read) per poll; the link probe itself waits ~0.5 s
AUX_AREA = "XS_awto_settings_settings"      # settings.c XDATA statics in declaration order: val[SET_COUNT], row, rec[SET_AUX_MAX]
ROW_BYTES = 19                              # sizeof(struct setting), awto/include/settings.h (SDCC: no padding)
TC_FLASH_PREP = 0x71                        # RL6449_Project.h AWTO_TC_FLASH_PREP
NV_WHY_FLASH = 8                            # RL6449_Project.h AWTO_NV_WHY_FLASH
LED_FLASH = 3                               # RL6449_Project.h AWTO_LED_FLASH
LED_PINS = 0x60                             # P3.5 (bLED_ON) | P3.6 (bLED_STANDBY) in g_ucAwtoLedPins (MCU_FFE3)
# prepare waits for: main loop reaching the test cmd (blocked <= 375 ms by an OSD draw, #60) + the flush (flash halt 80-600 ms,
# #150) = 975 ms; x 1.25 -> 1.22 s. Expiry: logged with the elapsed time, the flash goes on (pending changes may be lost)
PREP_LIMIT_S = 1.22
TYPES = {"bool": 0, "enum": 1, "int": 2, "action": 3}   # settings_gen.TYPES


def say(s: str):
    _log_line(s, LOG)


def load_table(p) -> dict:
    ns: dict = {}
    exec(compile(Path(p).read_text(), str(p), "exec"), ns)      # noqa: S102 - our generated table
    return {"ROWS": ns["ROWS"], "STORE": ns.get("STORE")}


def stored_rows(rows):
    return [r for r in rows if "nv" in r["flags"] and "ro" not in r["flags"] and r["type"] != "action"]


def is_sdk(r) -> bool:
    return "sdk" in r["flags"]


def compare(old: dict, new: dict | None) -> dict:
    """{'aux': same?, 'sdk': same?, 'why': [...], 'defaults': {name: (old, new)}} of two image tables"""
    if new is None:
        return {"aux": False, "sdk": False, "why": ["no table of the new image"], "defaults": {}}
    o, n = stored_rows(old["ROWS"]), stored_rows(new["ROWS"])
    aux = lambda rows: [(r["id"], r["name"], r["type"], r["min"], r["max"], r["step"]) for r in rows if not is_sdk(r)]
    sdk = lambda rows: sorted((r["id"], r["name"], r["type"], r["min"], r["max"]) for r in rows if is_sdk(r))
    st0, st1 = old.get("STORE") or {}, new.get("STORE") or {}
    out, why = {}, []
    for part, sig in (("aux", aux), ("sdk", sdk)):
        if sig(o) != sig(n):
            why.append(f"{part} rows differ")
        elif not st0.get(part) or st0.get(part) != st1.get(part):
            why.append(f"{part} store code " + ("unknown (table without STORE)" if not st0.get(part) or not st1.get(part) else "differs"))
        out[part] = not any(w.startswith(part) for w in why)
    nd = {r["name"]: r["default"] for r in n}
    out["defaults"] = {r["name"]: (r["default"], nd[r["name"]]) for r in o if r["name"] in nd and nd[r["name"]] != r["default"]}
    out["why"] = why
    return out


# ---- aux rows: settings.c val[] in one bulk read ----
def aux_width(r) -> int:
    """settings_gen.aux_width (mirrors settings.c st_byte / st_step); 0 = step-coded byte"""
    if r["type"] != "int" or (r["min"] >= 0 and r["max"] <= 255):
        return 1
    span = r["max"] - r["min"]
    return 0 if r["step"] > 1 and span % r["step"] == 0 and span // r["step"] <= 255 else 2


def aux_check(rows) -> int:
    """settings.c st_aux_check: the aux block's layout byte"""
    c = 0x5A
    for r in rows:
        if "nv" in r["flags"] and not is_sdk(r):
            w = aux_width(r)
            byte = r["type"] == "int" and r["min"] >= 0 and r["max"] <= 255
            c = (((c << 1) | (c >> 7)) ^ r["id"] ^ (TYPES[r["type"]] << 6) ^ (0x35 if byte else 0) ^ (0x6B if w == 0 else 0)) & 0xFF
    return c


def aux_unpack(rows, rec: bytes) -> dict:
    """settings.c set_aux_unpack: {name: value} of the aux block (rec[0] = check byte)"""
    out, n = {}, 1
    for r in rows:
        if "nv" not in r["flags"] or is_sdk(r):
            continue
        w, v = aux_width(r), rec[n]
        n += 1
        if w == 0:
            v = r["min"] + v * r["step"]
        elif w == 2:
            v = int.from_bytes(bytes([v, rec[n]]), "little", signed=True)
            n += 1
        out[r["name"]] = v
    return out


def aux_bytes(rows) -> int:
    return 1 + sum(aux_width(r) or 1 for r in rows if "nv" in r["flags"] and not is_sdk(r))


def area(map_text: str, name: str) -> int | None:
    import re
    m = re.search(rf"^{name}=0x([0-9a-fA-F]+)", map_text, re.MULTILINE)
    return int(m.group(1), 16) & 0xFFFF if m else None


def read_aux_bulk(io, map_text: str, rows, be: bool, names) -> dict | None:
    """{name: RAM value} of aux rows `names` from val[]; None (logged) when the area is unknown, unreadable or fails validation"""
    import dbg_xdata
    base = area(map_text, AUX_AREA)
    if base is None:
        say(f"  bulk read: {AUX_AREA} not in the map")
        return None
    n = len(rows)
    t0 = time.monotonic()
    raw = dbg_xdata.read_blocks(io, base, 2 * n + ROW_BYTES + aux_bytes(rows))
    if raw is None:
        say(f"  bulk read: no answer at 0x{base:04X}")
        return None
    w = lambda b, o: int.from_bytes(b[o:o + 2], "big" if be else "little", signed=True)
    rw, rec = raw[2 * n:2 * n + ROW_BYTES], raw[2 * n + ROW_BYTES:]
    last = next((r for r in rows if r["id"] == rw[0]), None)        # `row` = the last row settings.c loaded: layout check
    if last is None or (rw[1], w(rw, 5), w(rw, 7), w(rw, 9), w(rw, 11)) != \
            (TYPES[last["type"]], last["min"], last["max"], last["step"], last["default"]):
        say(f"  bulk read: settings.c `row` at 0x{base + 2 * n:04X} ({rw[:13].hex()}) is no row of the table: layout of {AUX_AREA} not as expected")
        return None
    val = {r["name"]: w(raw, 2 * k) for k, r in enumerate(rows)}
    out = {nm: val[nm] for nm in names}
    by = {r["name"]: r for r in rows}
    bad = [f"{nm}={v}" for nm, v in out.items() if not by[nm]["min"] <= v <= by[nm]["max"]]
    if bad:
        say(f"  bulk read: values out of range ({', '.join(bad[:5])}): byte order / layout wrong")
        return None
    if rec[0] == aux_check(rows):
        flash = aux_unpack(rows, rec)
        unsaved = [f"{nm} {flash[nm]}->{v}" for nm, v in out.items() if flash.get(nm) != v]
        note = f"; not yet saved: {', '.join(unsaved)}" if unsaved else ""
    else:
        note = f"; aux block not loaded / saved since boot (check byte 0x{rec[0]:02X}, table 0x{aux_check(rows):02X})"
    say(f"  bulk read: {len(out)} aux rows, {len(raw)} B at 0x{base:04X} in {time.monotonic() - t0:.2f} s{note}")
    return out


def fast_box(C):
    class FastBox(C.Box):
        """The VCP mailbox with the 12 B box read in one block read (dbg_xdata 0x3C, 2 messages) instead of byte reads
        (3 messages each); fields already holding the value are not rewritten. Block path unavailable -> settings_cli Box."""

        def _box(self):
            import dbg_xdata
            return dbg_xdata.read_chunk(self.bus, self.base, len(C.BOX))

        def call(self, cmd: int, code: int, v: int = 0):
            b = self._box()
            if b is None:
                return super().call(cmd, code, v)
            if b[0] != ord("V"):
                raise SystemExit("mailbox magic missing: firmware has not run vcp_box_service (old image or not booted)")
            seq = b[C.BOX["seq"]]
            for off, x in (("code", code), ("val_lo", v & 0xFF), ("val_hi", v >> 8 & 0xFF)):
                if b[C.BOX[off]] != x:
                    self.wr(C.BOX[off], x)
            self.wr(C.BOX["cmd"], cmd)
            t0 = time.monotonic()
            for _ in range(C.POLLS if self.sim else 1 << 30):
                if self.sim:
                    self.bus.wait(0.01)
                r = self._box()
                if r is not None and r[C.BOX["cmd"]] == 0 and r[C.BOX["seq"]] != seq:
                    break
                if not self.sim and time.monotonic() - t0 > C.MAILBOX_S:
                    raise SystemExit(f"mailbox: no answer to cmd {cmd} code 0x{code:02X} ({time.monotonic() - t0:.2f} s host time)")
            else:
                raise SystemExit(f"mailbox: no answer to cmd {cmd} code 0x{code:02X} after {C.POLLS} polls")
            if not r[C.BOX["result"]]:
                raise SystemExit(f"menu command {code} arg {v}: refused" if cmd == 3 else f"VCP 0x{code:02X}: unsupported (no such row or code)")
            g = lambda o: r[C.BOX[o + "_lo"]] | r[C.BOX[o + "_hi"]] << 8
            return g("cur"), g("max"), r[C.BOX["type"]]
    return FastBox


def read_rows(io, box, map_text: str, rows, names, be: bool) -> dict:
    """{name: value} of `names`: aux rows in one bulk read (per row if it fails), sdk rows per row"""
    by = {r["name"]: r for r in rows}
    aux = [n for n in names if not is_sdk(by[n])]
    out = read_aux_bulk(io, map_text, rows, be, aux) if aux else {}
    if out is None:
        say(f"  bulk read failed: {len(aux)} aux rows per row instead")
        out = {}
    t0 = time.monotonic()
    per = [n for n in names if n not in out]
    for n in per:
        out[n] = box.get_row(by[n])
    if per:
        say(f"  per-row read: {len(per)} rows in {time.monotonic() - t0:.1f} s")
    return out


def session(a, map_path, fn, schema=True):
    """fn(io, box, map_text) inside a debug-link session; None while the unit does not answer"""
    import dbg_link
    import rtd_i2c_bridge as B
    import settings_cli as C
    try:
        with dbg_link.linked(a.bus):
            io = B.Real(a.bus, allow_write=True, regread=True)
            try:
                mt = Path(map_path).read_text(errors="replace")
                box = fast_box(C)(io, mt)
                if schema:
                    box.schema()
                return fn(io, box, mt)
            finally:
                io.close()
    except SystemExit as e:
        say(f"  debug link: {e}")
        return None


def plan(old: dict, now: dict, rows: dict, old_defs: dict | None = None, old_names=None):
    """(rows to write [(row, target, now, why)], log notes, number kept): what a flash changed in the stored settings.
    old_defs: the old image's defaults. A unit on the old default follows a changed default (Dan's choice), never the old one.
    old_names: every stored row of the old image (new-row notes); default: the keys of old."""
    todo, notes, kept = [], [], 0
    for name, v in old.items():
        r = rows.get(name)
        if r is None:
            notes.append(f"{name}: no longer a stored row (was {v}); dropped")
        elif old_defs and old_defs.get(name) == v and r.get("default", v) != v:
            if now[name] == r["default"]:
                notes.append(f"{name}: was the old default {v}; the new default {r['default']} stays (registry default changed)")
            else:
                todo.append((r, r["default"], now[name], f"held the old default {v}, follows the new default"))
        elif not r["min"] <= v <= r["max"]:
            notes.append(f"{name}: was {v}, outside the new range {r['min']}..{r['max']}; default {now.get(name, r.get('default'))} stays")
        elif now[name] != v:
            todo.append((r, v, now[name], "flash reset it"))
        else:
            kept += 1
    seen = set(old_names) if old_names is not None else set(old)
    notes += [f"{n}: new row, default {r.get('default', now.get(n))}" for n, r in rows.items() if n not in seen]
    return todo, notes, kept


def snapshot(a, C) -> int:
    t_start = time.monotonic()
    old = load_table(a.table) if a.table else {"ROWS": C.T.ROWS, "STORE": getattr(C.T, "STORE", None)}
    new = load_table(a.new_table) if a.new_table and Path(a.new_table).is_file() and not a.full else None
    lay = compare(old, new)
    rows = stored_rows(old["ROWS"])
    be = "-be" in Path(a.map).name
    why = ["--full"] if a.full else lay["why"]
    names = [r["name"] for r in rows if (not lay["aux"] if not is_sdk(r) else not lay["sdk"])]
    vals = {}
    if names:
        import i2cbus
        i2cbus.require_unit(a.bus, a.serial)
        vals = session(a, a.map, lambda io, box, mt: read_rows(io, box, mt, old["ROWS"], names, be))
        if vals is None:
            say(f"snapshot {a.serial}: the unit does not answer over the debug link; nothing saved")
            return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps({"serial": a.serial, "map": Path(a.map).name, "time": isostamp.now(), "mode": "read" if names else "skip",
                                 "layout": lay, "values": vals, "defaults": {r["name"]: r["default"] for r in rows},
                                 "rows": [r["name"] for r in rows]}, indent=1))
    dt = time.monotonic() - t_start
    dflt = f"; default changed: {', '.join(lay['defaults'])} (checked after the flash)" if lay["defaults"] else ""
    if not names:
        say(f"settings layout unchanged: snapshot/restore skipped{dflt}; {dt:.1f} s -> {a.out}")
    else:
        say(f"snapshot {a.serial}: {len(vals)} of {len(rows)} stored rows of {Path(a.map).name} ({'; '.join(why)}){dflt}; "
            f"{dt:.1f} s -> {a.out}")
    return 0


def prep_run(io, box, mt: str, sim: bool = False) -> str | None:
    """AWTO_TC_FLASH_PREP and wait for g_ucAwtoFlashPrep to change; None = done (pins / flush checked), else what failed"""
    import dbg_xdata
    import nv_test
    from osd_test import TESTCMD_OFF
    cnt, diag, nv = (nv_test.sym(mt, n) for n in ("g_ucAwtoFlashPrep", "isr_g_stAwtoDiag", "g_stAwtoNv"))
    pins, mode = nv_test.sym(mt, "g_ucAwtoLedPins"), nv_test.sym(mt, "isr_g_ucAwtoLedMode")
    if None in (cnt, diag, nv, pins, mode):
        return "image without the prepare command (g_ucAwtoFlashPrep / isr_g_stAwtoDiag / g_stAwtoNv / LED variables)"
    c0 = dbg_xdata.read_blocks(io, cnt, 1)
    n0 = dbg_xdata.read_blocks(io, nv, nv_test.NV_SIZE)
    if c0 is None or n0 is None:
        return "no answer before the command"
    box.xwr(diag + TESTCMD_OFF, bytes([TC_FLASH_PREP]))
    t0 = time.monotonic()
    for _ in range(200 if sim else 1 << 30):
        if sim:
            io.wait(0.01)
        c = dbg_xdata.read_blocks(io, cnt, 1)
        if c is not None and c != c0:
            break
        if not sim and time.monotonic() - t0 > PREP_LIMIT_S:
            return f"no done count after {time.monotonic() - t0:.2f} s (limit {PREP_LIMIT_S} s)"
    else:
        return "no done count in the sim budget"
    dt = time.monotonic() - t0
    d0, d = nv_test.decode(n0), nv_test.decode(dbg_xdata.read_blocks(io, nv, nv_test.NV_SIZE) or bytes(nv_test.NV_SIZE))
    p = (dbg_xdata.read_blocks(io, pins, 1) or b"\0")[0]
    lm = (dbg_xdata.read_blocks(io, mode, 1) or b"\xff")[0]
    say(f"  prepare: done in {dt * 1000:.0f} ms host time; flush why {d['why']}, items written +{d['item_wr'] - d0['item_wr']}, "
        f"flash ops +{d['ops'] - d0['ops']}, mask 0x{d['mask']:02X}; LED mode {lm}, pins 0x{p:02X}")
    if d["why"] != NV_WHY_FLASH or d["flush"] == d0["flush"]:
        return f"no prepare flush seen (why {d['why']}, flushes {d0['flush']} -> {d['flush']})"
    if lm != LED_FLASH or (not sim and p & LED_PINS != LED_PINS):        # the sim does not model the FFE3 pin read
        return f"LED mode {lm}, pins 0x{p:02X}: both colours not on"
    return None


def prepare(a) -> int:
    import i2cbus
    i2cbus.require_unit(a.bus, a.serial)
    t0 = time.monotonic()
    err = session(a, a.map, lambda io, box, mt: prep_run(io, box, mt) or "ok", schema=False)
    if err != "ok":
        say(f"prepare {a.serial}: FAILED: {err or 'no answer over the debug link'}; pending settings may be lost in this flash ({time.monotonic() - t0:.1f} s)")
        return 1
    say(f"prepare {a.serial}: NVRAM saved, LED both colours ({time.monotonic() - t0:.1f} s)")
    return 0


def restore(a, C) -> int:
    snap = json.loads(a.snapshot.read_text())
    if snap["serial"] != a.serial:
        say(f"restore refused: snapshot is of {snap['serial']}, not {a.serial}")
        return 2
    t_start = time.monotonic()
    new = load_table(a.table) if a.table else {"ROWS": C.T.ROWS}
    rows = {r["name"]: r for r in stored_rows(new["ROWS"])}
    old_defs = snap.get("defaults")
    vals = snap["values"]
    dflt = [n for n in rows if old_defs and n in old_defs and old_defs[n] != rows[n]["default"] and n not in vals]
    names = [n for n in vals if n in rows] + dflt
    if not vals and not dflt:
        say(f"restore {a.serial}: nothing to restore (snapshot {snap.get('mode', 'read')}, no default changed)")
        return 0
    be = "-be" in Path(a.map).name
    t0, now = time.monotonic(), (None if names else {})
    while now is None and time.monotonic() - t0 < BOOT_WAIT_S:
        now = session(a, a.map, lambda io, box, mt: read_rows(io, box, mt, new["ROWS"], names, be))
        if now is None:
            time.sleep(POLL_S)
    if now is None:
        say(f"restore {a.serial}: the unit did not answer within {BOOT_WAIT_S:.0f} s; snapshot {a.snapshot} kept")
        return 1
    import i2cbus
    i2cbus.require_unit(a.bus, a.serial)            # EDID serial: never write another unit's values
    old = {**vals, **{n: now[n] for n in dflt}}     # a default row in an unchanged part: the flash kept its value
    todo, notes, kept = plan(old, now, rows, old_defs, snap.get("rows"))
    for n in notes:
        say("  " + n)
    if not todo:
        say(f"restore {a.serial}: all {kept} read rows unchanged by the flash ({time.monotonic() - t_start:.1f} s)")
        return 0

    def write(io, box, mt):
        bad = 0
        for r, target, cur, why in todo:
            got = box.set_row(r, target, True)
            say(f"  {r['name']}: {why} ({cur}), set {target}" if got == target else
                f"  {r['name']}: {why} ({cur}), set {target} REFUSED (firmware kept {got})")
            bad += got != target
        box.call(2, C.CMD, 2)                   # save: VCP 0xE3 = 2
        return bad
    bad = session(a, a.map, write)
    if bad is None:
        say(f"restore {a.serial}: the unit stopped answering before the writes; snapshot {a.snapshot} kept")
        return 1
    say(f"restore {a.serial}: {len(todo) - bad} restored, {bad} refused, {kept} unchanged; saved ({time.monotonic() - t_start:.1f} s)")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["snapshot", "prepare", "restore"])
    ap.add_argument("--bus", type=int, required=True)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--map", required=True)
    ap.add_argument("--table", type=Path)
    ap.add_argument("--new-table", type=Path)
    ap.add_argument("--full", action="store_true", help="snapshot: read every stored row, no layout comparison")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--snapshot", type=Path)
    a = ap.parse_args()
    if a.table and not a.table.is_file():
        a.table = None
    if a.table:
        os.environ["AWTO_SETTINGS_TABLE"] = str(a.table.resolve())      # before settings_table is imported
    import settings_cli as C
    if a.cmd == "prepare":
        return prepare(a)
    return snapshot(a, C) if a.cmd == "snapshot" else restore(a, C)


if __name__ == "__main__":
    sys.exit(main())
