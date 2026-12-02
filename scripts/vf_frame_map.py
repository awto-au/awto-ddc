#!/usr/bin/env python3
"""Picture of a flash-in-video frame with each redundant copy outlined (#403): where copy 1..7 sit on the screen.

  vf_frame_map.py IMAGE [--changed-from RUNNING] [--out tmp/vf-frame-map.png] [--scale 2]

The frame is the one video_flash_check `image` sends (same plan, levels, rotate-180 mapping); each copy's ladder + records
are tinted and labelled, the rest is the flat filler. Log: tmp/logs/vf_frame_map.log
"""
import argparse
import os
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(os.environ.get("AWTO_DDC_REPO") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(ROOT / "scripts"))
import video_flash_encode as E  # noqa: E402
import video_flash_fmt as F  # noqa: E402

LOG = ROOT / "tmp/logs/vf_frame_map.log"
TINTS = [(230, 60, 60), (240, 160, 40), (220, 220, 50), (70, 200, 80), (60, 170, 230), (110, 90, 230), (220, 80, 200)]


def say(s: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {s}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(line + "\n")


def copy_mask(p: E.Plan, body_sym: int) -> np.ndarray:
    """(H, W) copy index per screen pixel (-1 = filler), through the same mapping as frame_from_levels (rotate 180)"""
    m = np.full(F.CAP_SYMBOLS, -1, np.int8)
    for c in range(p.header.copies):
        at = F.copy_base(c, p.header.copies) * F.BURST_SYM
        m[at:at + 48 + body_sym] = c
    px = m.reshape(F.LINES, F.W, 3)[:, ::-1, 0]
    out = np.empty((F.H, F.W), np.int8)
    out[0::2] = px
    out[1::2] = px
    return out


def main() -> int:
    import video_flash_check as VC
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image")
    ap.add_argument("--changed-from")
    ap.add_argument("--out", default=str(ROOT / "tmp/vf-frame-map.png"))
    ap.add_argument("--scale", type=int, default=2, help="shrink factor of the saved picture")
    a = ap.parse_args()
    img = Path(a.image).read_bytes()
    secs, _ = VC.image_sectors(img)
    if a.changed_from:
        old = Path(a.changed_from).read_bytes()
        secs = [i for i in secs if img[i * F.SECTOR:(i + 1) * F.SECTOR] != old[i * F.SECTOR:(i + 1) * F.SECTOR]]
    p = E.plan(img, secs, None, VC.SESSION, F.COPIES)
    body = sum(len(F.to_symbols(r)) for r in p.records)
    frame = E.frame_from_levels(E.memory_levels(p, VC.FILLER_SEED))[..., ::-1].astype(np.float32)   # B G R -> R G B
    mask = copy_mask(p, body)
    for c in range(p.header.copies):
        sel = mask == c
        frame[sel] = frame[sel] * 0.45 + np.array(TINTS[c], np.float32) * 0.55
    pic = Image.fromarray(frame.clip(0, 255).astype(np.uint8)).resize((F.W // a.scale, F.H // a.scale))
    d = ImageDraw.Draw(pic)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 44 // a.scale + 8)
    except OSError:
        font = ImageFont.load_default()
    slot_rows = F.H // p.header.copies
    for c in range(p.header.copies):
        rows = np.nonzero((mask == c).any(axis=1))[0]
        r0, r1 = int(rows.min()), int(rows.max())
        y0 = c * slot_rows // a.scale
        d.line([(0, y0), (pic.width, y0)], fill=(255, 255, 255), width=2)
        d.text((12, (r0 + r1) // 2 // a.scale - 14), f"copy {c + 1}: screen rows {r0}-{r1}", fill=(255, 255, 255), font=font,
               stroke_width=3, stroke_fill=(0, 0, 0))
        say(f"copy {c + 1}: screen rows {r0}..{r1} ({r1 - r0 + 1} rows) of its slot {c * slot_rows}..{(c + 1) * slot_rows - 1}")
    d.text((12, pic.height - 60), f"{len(secs)} sectors, {len(p.records)} records x {F.COPIES} copies; grey = filler (level {E.FILLER_LEVEL})",
           fill=(255, 255, 255), font=font, stroke_width=3, stroke_fill=(0, 0, 0))
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    pic.save(a.out)
    say(f"{Path(a.image).name}: {len(secs)} sectors, {len(p.records)} records per copy, body {body} symbols; picture {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
