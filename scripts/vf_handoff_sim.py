#!/usr/bin/env python3
"""Cross-version handoff of a flash-in-video install in fw_sim (awto-ddc#403).

usage: AWTO_SIM_CORE=fast vf_handoff_sim.py OLD.bin NEW.bin [--bad-check]   (maps next to the bins)
- Session 1 = OLD: copy A writes every sector of NEW that differs except bank 14 (install_runs run 1, test cmd 0x14), then resets. At the
  reset the model's flash (OLD bank 14 + NEW elsewhere) and the no-init XDATA (0xF531..0xF6FF: run record, sync ring, diag) are taken.
- Session 2 = that mixed flash with NEW's map, the no-init XDATA put back before the boot (a warm reset keeps it; one session cannot run
  rewritten code against the old map's stubs). NEW must report OLD's run (g_stAwtoVf seq + 1, ok, sectors; record cleared), refuse copy A
  (bank 14 is OLD's), accept B; then run 2 = copy B over bank 14 + the device manifest (test cmd 0x16), reset.
- --skip-edid: run 1 leaves the EDID sector out (as the 67f7cd10 host did): bank 6 keeps OLD's common copy, NEW's bank-6 code misbehaves.
- --bad-check: the record's check byte is broken before session 2: NEW must clear it and log it ('unreadable'), never leave it.
Log: tmp/logs/vf_handoff_sim.log ; exit 1 on a failed check.
"""
from __future__ import annotations

import argparse
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash_manifest as FM
import sync_log as S
import video_flash_check as K
import video_flash_encode as E
import video_flash_fmt as F
import video_flash_sim as V
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/vf_handoff_sim.log"
NOINIT = (0xF531, 0xF700)               # RL6449_Project.h AWTO_VFRES_ADDR .. the end of the diag block: kept over a warm reset
MIXED = ROOT / "tmp/scratch/vf_handoff_mixed.bin"
UNIT = 3                                # the EDIDs the unit holds (build_fw_edid_sector); the sim flash starts as OLD with them


def say(s: str) -> None:
    _log_line(s, LOG, stamp_stdout=False)


def live_code(r) -> None:
    """Erases / programs of the flash model also land in the core's code memory: the copy then runs what the flash holds (#485)."""
    fl, m = r.fl, r.m
    m.wr(0, bytes(fl.mem[:len(r.img0)]), "flash")
    n = {"e": len(fl.erases), "p": len(fl.programs)}
    on_write0, page0 = fl.on_write, fl._page_engine

    def sync():
        for ad in fl.erases[n["e"]:]:
            m.wr(ad, bytes(fl.mem[ad:ad + F.SECTOR]), "flash")
        for p in fl.programs[n["p"]:]:
            m.wr(p, bytes(fl.mem[p:p + 1]), "flash")
        n["e"], n["p"] = len(fl.erases), len(fl.programs)

    def on_write(mm, ad):
        on_write0(mm, ad)
        sync()

    def page(mm):
        page0(mm)
        sync()
    fl.on_write, fl._page_engine = on_write, page


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("old", type=Path)
    ap.add_argument("new", type=Path)
    ap.add_argument("--bad-check", action="store_true")
    ap.add_argument("--skip-edid", action="store_true", help="reproduce 67f7cd10's install: the EDID sector not sent (bank 6 keeps OLD's common copy)")
    ap.add_argument("--live-code", action="store_true", help="run 1: the core executes what the flash model holds (rewritten banks too, #485)")
    a = ap.parse_args()
    shared = a.new.read_bytes()
    old, new = K.unit_image(a.old.read_bytes(), UNIT), K.unit_image(shared, UNIT)
    nmap = a.new.with_suffix(".map")
    secs = [i for i in K.image_sectors(new)[0] if new[i * F.SECTOR:(i + 1) * F.SECTOR] != old[i * F.SECTOR:(i + 1) * F.SECTOR]]
    if a.skip_edid:                                     # the 67f7cd10 host: the EDID sector (bank 6 common copy + EDIDs) left out
        from build_fw_edid_sector import edid_offsets
        secs = [i for i in secs if i != edid_offsets(new)[0] // F.SECTOR]
    runs = K.install_runs(secs)
    say(f"vf_handoff_sim {a.old.name} -> {a.new.name}: {len(secs)} sectors differ, runs {[(k, len(s)) for k, s in runs]}")
    fails = 0

    def check(ok, what, detail=""):
        nonlocal fails
        say(f"  {'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        fails += 0 if ok else 1

    # ---- session 1: OLD runs copy A
    r = V.Run(types.SimpleNamespace(bin=a.old, map=a.old.with_suffix(".map"), image=None, sectors="1"))
    r.fl.mem[:len(old)] = old
    if a.live_code:
        live_code(r)
    key, rs = runs[0]
    plan = E.plan(new, rs, None, 0x403)
    r.pb.mem, r.pb.n_reads, r.pb.drop = V.ddr_bursts(plan, "180"), 0, {}
    seq0 = r.vf()["seq"]
    snap: dict = {}
    reset0 = r.chip.reset

    def at_reset(m):                                    # the self-reset: flash + no-init XDATA as the next boot finds them
        if "flash" not in snap:
            snap["flash"] = bytes(r.fl.mem)
            snap["xram"] = bytes(m.rd(NOINIT[0], NOINIT[1] - NOINIT[0]))
        reset0(m)
    r.chip.reset = at_reset
    r.run_cmd(tc=V.TC_VFIMAGE, budget=V.BUDGET + V.REC_INSTR * len(plan.records), until_reset=True)
    rec = K.parse_res(snap.get("xram", bytes(16))[:14])
    say(f"[run 1, OLD copy {key.upper()}] {len(rs)} sectors; record at the reset {snap.get('xram', b'')[:14].hex()} = {rec}")
    check(rec is not None and rec["why"] == 0 and rec["wr_done"] == len(rs) and rec["seq"] == seq0, "run 1: OLD's copy wrote its run record", str(rec))
    check(all(snap["flash"][s * F.SECTOR:(s + 1) * F.SECTOR] == new[s * F.SECTOR:(s + 1) * F.SECTOR] for s in rs), "run 1: flash == NEW in run 1's sectors")
    if a.live_code:
        check(r.m.rd(0, len(r.img0), "flash") == bytes(r.fl.mem[:len(r.img0)]), "run 1 (--live-code): the core's code memory == the flash model")
    r.s.bus.close()

    # ---- session 2: the mixed flash boots with NEW's map
    MIXED.parent.mkdir(parents=True, exist_ok=True)
    MIXED.write_bytes(snap["flash"])
    xr = bytearray(snap["xram"])
    if a.bad_check:
        xr[13] ^= 0xFF

    def pre(run):
        run.m.wr(NOINIT[0], bytes(xr))
    r2 = V.Run(types.SimpleNamespace(bin=MIXED, map=nmap, image=None, sectors="1", pre_boot=pre, boot_any=True))
    for _ in range(10):
        r2.m.run(V.CHUNK)
    got = r2.vf()
    left = bytes(r2.m.rd(NOINIT[0], 14))
    rows = S.load_rows(S.tsv_for(nmap))
    _, lines = S.decode(S.read_ring(r2.m.rd, S.sym(nmap, "g_stAwtoSync")), rows, whole=True)
    for ln in lines:
        if "flash frame" in ln:
            say(f"      {ln}")
    say(f"[NEW boot] g_stAwtoVf {got}; record now {left.hex()}")
    check(left[0] not in K.RES_MAGICS, "NEW cleared the run record (never left for a later boot)", left.hex())
    if a.bad_check:
        check(got["seq"] != (seq0 + 1) & 0xFF and any("run record unreadable" in ln for ln in lines),
              "bad check byte: not reported as a run, 'unreadable, cleared' logged")
        say(f"{'PASS' if not fails else 'FAIL'}: {fails} failed check(s)")
        return 1 if fails else 0
    check(got["seq"] == (seq0 + 1) & 0xFF and got["state"] == V.ST_OK and got["wr_done"] == len(rs) and got["copy"] == 0,
          "NEW reports OLD's run (seq + 1, ok, sectors, copy A)", str(got))
    check(got["a_ok"] == 0 and got["b_ok"] == 1, "copy A (bank 14 = OLD's) refused, copy B (NEW) ok", str(got))
    if len(runs) < 2:
        say(f"{'PASS' if not fails else 'FAIL'}: {fails} failed check(s)")
        return 1 if fails else 0

    # ---- run 2: NEW's copy B over bank 14 + the device manifest
    key2, rs2 = runs[1]
    plan2 = E.plan(new, rs2, None, 0x403, manifest=True, man_of=shared)
    r2.pb.mem, r2.pb.n_reads, r2.pb.drop = V.ddr_bursts(plan2, "180"), 0, {}
    r2.fl.mem[FM.MANIFEST_ADDR:FM.MANIFEST_ADDR + F.SECTOR] = FM.build(old)      # OLD's valid manifest (the legacy path never invalidated it)
    v, ms, ln2 = r2.run_cmd(tc=V.TC_VFIMAGE_B, budget=V.BUDGET + V.REC_INSTR * len(plan2.records))
    for ln in ln2:
        say(f"      {ln}")
    m2, why = FM.parse(bytes(r2.fl.mem[FM.MANIFEST_ADDR:FM.MANIFEST_ADDR + F.SECTOR]))
    say(f"[run 2, NEW copy {key2.upper()}] {v}; reset {r2.reset_seen}; manifest {'valid' if m2 else why}; sim wall {ms:.0f} ms")
    check(v["state"] == V.ST_OK and v["wr_done"] == len(plan2.header.sectors) and r2.reset_seen == 1,
          f"run 2: B writes bank 14 ({len(rs2)} sectors) + the manifest, self-reset", str(v))
    check(all(r2.fl.mem[s * F.SECTOR:(s + 1) * F.SECTOR] == new[s * F.SECTOR:(s + 1) * F.SECTOR] for s in secs),
          "flash == NEW in every changed sector")
    check(m2 is not None and m2.image_id == FM.image_id(shared), "device manifest = NEW's (shared image), valid", why)
    check(any("boot after a flash (video)" in ln and "copies A bank 14 + B bank 13 ok" in ln for ln in ln2) and not any("MIXED" in ln or "another build" in ln for ln in ln2),
          "boot after run 2 (good install): descriptor check, both copies ok, no MIXED (#466)", str([ln for ln in ln2 if "copies" in ln]))

    # ---- #466: an ordinary warm reset after the install: no writer copy check at all
    n0 = set(r2.sys_lines())
    r0 = r2.resets()
    r2.chip.reset(r2.m)
    r2.wait_boot(r0)
    new3 = r2.sys_lines(n0)
    say(f"[plain warm reset after the install] {len(new3)} new lines; copies lines {[ln for ln in new3 if 'writer copies' in ln]}")
    check(r2.resets() == r0 + 1 and not any("writer copies" in ln for ln in new3) and r2.m.rd(r2.m.addr("g_ucAwtoMixedBank"))[0] == 0,
          "ordinary boot: no writer copy check, no MIXED (#466)")
    say(f"{'PASS' if not fails else 'FAIL'}: {fails} failed check(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
