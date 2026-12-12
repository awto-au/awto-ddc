#!/usr/bin/env python3
"""MIXED image console row in fw_sim (awto-ddc#437): a boot whose writer copy A (bank 14) is not this build's holds the console with a red row.

usage: AWTO_SIM_CORE=fast mixed_row_sim.py BIN [--map MAP] [--other OTHER_BIN] [--out tmp/len/mixed_row]
Mixed image: BIN with bank 14 from OTHER_BIN (a real older build), else BIN with copy A's descriptor CRC byte flipped (VfCopyCheck fails
the same way). Cold boot 1080p60, console_mode default (After sync, #464).
PASS: ring line `MIXED image:bank 14 ...` (BA 27); at ACTIVE + AWTO_CON_AFTER_HOLD_MS x1.25 the console is still open; the row under the title
reads `MIXED image: bank 14 from another build - finish the install` in palette AWTO_PAL_DIAG_ALERT (red).
Out: <out>/<stem>/mixed.txt / .png. Log: tmp/logs/mixed_row_sim.log
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import con_src
import con_wrap_sim as W
import osd_model as M
import osd_render as R
from _log import log_line as _log_line
from _repo import ROOT

LOG = ROOT / "tmp/logs/mixed_row_sim.log"
_VF = (ROOT / "fw/test/video_flash.h").read_text()
_PRJ = (ROOT / "fw/sdk/Project/Header/RL6449_Project.h").read_text()


def _def(src: str, name: str) -> int:
    return int(re.search(rf"^#define {name}\s+(\w+)", src, re.MULTILINE).group(1), 0)


A_BANK = _def(_VF, "VFW_A_BANK")
BANK_B = 1 << 16                                         # VF_BANK_SHIFT: one code bank in the flash image
DESC_CRC = BANK_B * A_BANK + _def(_VF, "VFW_BASE") + _def(_VF, "VFW_D_CRC")
HOLD_S = _def(_PRJ, "AWTO_CON_AFTER_HOLD_MS") / 1000 * 1.25   # After sync (default) closes the console this long after ACTIVE; x1.25
ALERT = int(re.search(r"^#define AWTO_PAL_DIAG_ALERT\s+(\d+)", con_src.text(ROOT) + _PRJ, re.MULTILINE).group(1))
WANT = f"MIXED image: bank {A_BANK} from another build - finish the install"


def say(s: str):
    _log_line(s, LOG)


def mixed_image(binp: Path, other: Path | None, out: Path) -> Path:
    img = bytearray(binp.read_bytes())
    if other is not None:
        o = other.read_bytes()
        img[BANK_B * A_BANK:BANK_B * (A_BANK + 1)] = o[BANK_B * A_BANK:BANK_B * (A_BANK + 1)]
        what = f"bank {A_BANK} from {other.name}"
    else:
        img[DESC_CRC] ^= 0xFF
        what = f"copy A descriptor CRC byte 0x{DESC_CRC:05X} flipped"
    if bytes(img) == binp.read_bytes():
        raise SystemExit(f"mixed_row_sim: bank {A_BANK} of {other} equals {binp.name}'s: not a mixed image; nothing done")
    p = out / f"{binp.stem}-mixed.bin"
    p.write_bytes(img)
    say(f"mixed image {p.name}: {what}")
    return p


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bin", type=Path)
    ap.add_argument("--map", type=Path)
    ap.add_argument("--other", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "tmp/len/mixed_row")
    a = ap.parse_args()
    mapp = a.map or a.bin.with_suffix(".map")
    out = a.out / a.bin.stem
    out.mkdir(parents=True, exist_ok=True)
    say(f"=== mixed_row_sim {a.bin.name} ===")
    s = W.Sim(mixed_image(a.bin, a.other, out), mapp)
    s.check(s.until(lambda: s.bus.mode_state() == W.MODE_ACTIVE, W.ON_S + W.PS_S), "cold boot: ACTIVE")
    s.check(s.logged(f"MIXED image:bank {A_BANK}"), f"ring: MIXED image:bank {A_BANK} line (BA 27)")
    s.bus.wait(HOLD_S + W.DRAW_S)
    t = s.text()
    st = s.model.snapshot(s.m, 0)
    (out / "mixed.txt").write_text("\n".join(r.rstrip() for r in t) + "\n")
    R.render_snap(st, "black", 1).save(out / "mixed.png")
    s.check(bool(t) and "AWTO DIAGNOSTICS" in t[0], f"console still open {HOLD_S:.2f} s after ACTIVE (After sync would have closed it)",
            (t or [""])[0].strip()[:60])
    row = t[1].strip() if len(t) > 1 else ""
    s.check(row == WANT, "row under the title is the MIXED row", repr(row[:80]))
    lay = M.layout_rows(st, M.frame_geometry(st))
    fg = {c["fg"] for c, ch in zip(lay[1]["chars"], t[1]) if c["kind"] == "1bit" and ch != " "} if len(lay) > 1 else set()
    s.check(fg == {ALERT}, f"MIXED row colour = palette {ALERT} (AWTO_PAL_DIAG_ALERT)", str(sorted(fg)))
    say(f"{'PASS' if s.fails == 0 else 'FAIL'} mixed_row_sim ({s.fails} failed); page {out / 'mixed.txt'}")
    return 1 if s.fails else 0


if __name__ == "__main__":
    sys.exit(main())
