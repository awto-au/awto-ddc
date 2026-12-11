#!/usr/bin/env python3
"""Build the AWTO fixed fonts from native Spleen and Tamzen bitmaps: Spleen 8x16 = the text font; the smaller ones = diagnostic test fonts.

The RTD OSD always stores 12 x 18, 1-bpp tiles.  Each 8-pixel-wide source is
copied pixel for pixel into tile columns 2..9 (the 8-pixel cell is a centred window, zone 0) and vertically centred;
the character map selects an eight-pixel display width.  There is deliberately
no scaling, antialiasing, or outline-font rasterisation in this path.
"""
import argparse
import os
import sys
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DDC = Path(os.environ.get("AWTO_DDC_MAIN", "/mnt/2tb/git/awto-ddc"))
OSD = ROOT / "awto/osd"
# name, hex file, glyph rows, cell width px, row height px (the RTD row command 5-bit height), top tile row of the glyph.
# 8-wide fonts keep the 18 px row; smaller fonts use their own height from the top of the 12x18 tile.
FONT_SPECS = [
    ("spleen", "spleen-8x16.hex", 16, 8, 18, 1),
    ("spleen6", "spleen-6x12.hex", 12, 6, 12, 0),
    ("spleen5", "spleen-5x8.hex", 8, 5, 8, 0),
    ("tamzen5", "tamzen-5x9.hex", 9, 5, 9, 0),
    ("tamzen6", "tamzen-6x12.hex", 12, 6, 12, 0),
    ("tamzen7", "tamzen-7x13.hex", 13, 7, 13, 0),
]
sys.path.insert(0, str(DDC / "scripts"))
import osd_vlc  # noqa: E402

CW, CH, TILE_BYTES = 12, 18, 27
FIRST, LAST = 0x20, 0x7E
LOG = ROOT / "tmp/logs/gen_font.log"


def log(s):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = time.strftime("%Y-%m-%dT%H:%M:%S%z ") + s
    print(line)
    with LOG.open("a") as f:
        f.write(line + "\n")


def charset():
    """Every printable ASCII character: the diagnostic console shows arbitrary text, so the set is not limited to the menu strings."""
    return [chr(c) for c in range(FIRST, LAST + 1)]


def packed(rows):
    """Pack 18 rows into nine little-endian 24-bit OSD font words."""
    out = bytearray()
    for k in range(0, CH, 2):
        upper = sum(p << (CW - 1 - x) for x, p in enumerate(rows[k]))
        lower = sum(p << (CW - 1 - x) for x, p in enumerate(rows[k + 1]))
        word = upper << 12 | lower
        out.extend((word & 0xFF, word >> 8 & 0xFF, word >> 16 & 0xFF))
    return bytes(out)


def unpacked(tile):
    """Decode a final little-endian OSD SRAM tile (the inverse of packed)."""
    rows = []
    for k in range(0, TILE_BYTES, 3):
        word = tile[k] | tile[k + 1] << 8 | tile[k + 2] << 16
        for shift in (12, 0):
            row = word >> shift & 0xFFF
            rows.append([(row >> bit) & 1 for bit in range(CW - 1, -1, -1)])
    return rows


def bitmap_glyphs(path, height, name, cw, top):
    """Read a vendored printable-ASCII subset; preserve every source pixel."""
    glyphs = {}
    for line in path.read_text().splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        cp_text, raw_text = line.split(":", 1)
        raw = bytes.fromhex(raw_text)
        if len(raw) != height:
            raise SystemExit(f"bad {name} glyph U+{cp_text}: {len(raw)} rows")
        rows = [[0] * CW for _ in range(CH)]
        x0 = (CW - cw + 1) // 2                # the cell is a centred window of the tile (zone 0); odd widths start on the right column (seen on hardware, 5 px)
        for y, value in enumerate(raw, top):
            for x in range(cw):
                rows[y][x0 + x] = (value >> (7 - x)) & 1
        tile = packed(rows)
        assert unpacked(tile) == rows
        glyphs[chr(int(cp_text, 16))] = tile
    return glyphs


def glyph_ids(chars=None):
    """Character -> glyph id, the same in every atlas: space = 0 (blank), then charset order. Also the flash warning screen's text ids
    (scripts/gen_flash_screen.py)."""
    ids = {" ": 0}
    for ch in chars if chars is not None else charset():
        if ch != " ":
            ids[ch] = len(ids)
    return ids


def atlas(chars, glyphs):
    """Use identical character IDs in every atlas so the map need not change."""
    fallback = glyphs["?"]
    ids = glyph_ids(chars)
    tiles = [bytes(TILE_BYTES)] + [glyphs.get(ch, fallback) for ch in ids if ch != " "]
    return tiles, ids


def emit_blob(out, name, tiles):
    data = b"".join(tiles)
    chunks = osd_vlc.encode_chunks(data, TILE_BYTES, limit=4096)
    joined = b"".join(blob for _, _, blob in chunks)
    out.append("#pragma place group(font)  /* read by font_blob() via movc: same bank (awto-ddc#149) */")
    out.append(f"static const uint8_t __code font_blob_{name}[{len(joined)}] = {{")
    for k in range(0, len(joined), 16):
        out.append("    " + ", ".join(f"0x{x:02X}" for x in joined[k:k + 16]) + ",")
    out.append("};")
    offset, load = 0, []
    for first, count, blob in chunks:
        load.append(f"font_blob(font_blob_{name} + {offset}, {first});")
        offset += len(blob)
        assert osd_vlc.decode(blob) == data[first * TILE_BYTES:(first + count) * TILE_BYTES]
    out.append(f"#define FONT_LOAD_{name.upper()} " + " ".join(load))
    out.append("")
    return len(joined)


ICONS = OSD / "icons.txt"                   # scripts/gen_osd_icons.py (Material Symbols, #265 m99)
ICON_CW = 8                                 # icons are cut into 8 px cells (the 8 x 18 text font, Spleen 8 wide)
ICON_TILES = 8                              # per icon: small 16 x 16 = 2 cells x 1 row, large 24 x 24 = 3 cells x 2 rows
HDR = ROOT.parent / "sdk/Project/Header/RL6449_Project.h"


def icon_grids():
    """icons.txt -> {(name, size): rows of 0/1}, file order"""
    out, cur = {}, None
    for ln in ICONS.read_text().splitlines():
        if ln.startswith("icon "):
            _, name, n = ln.split()
            cur = out.setdefault((name, int(n)), [])
        elif ln and not ln.startswith("#") and cur is not None:
            cur.append([1 if c == "#" else 0 for c in ln])
    return out


def icon_tiles(grids):
    """per icon: small (2 tiles, glyph rows 1..16 as the 8 x 16 font) then large (3 x 2 tiles, 24 rows centred in 36)"""
    x0 = (CW - ICON_CW + 1) // 2
    names = list(dict.fromkeys(n for n, _ in grids))
    tiles = []
    for name in names:
        for size, top, nrow, ncol in ((16, 1, 1, 2), (24, 6, 2, 3)):
            g = grids[(name, size)]
            assert len(g) == size and all(len(r) == size for r in g), (name, size)
            canvas = [[0] * (ncol * ICON_CW) for _ in range(nrow * CH)]
            for y, row in enumerate(g):
                canvas[top + y][:size] = row
            for r in range(nrow):
                for c in range(ncol):
                    rows = [[0] * CW for _ in range(CH)]
                    for y in range(CH):
                        rows[y][x0:x0 + ICON_CW] = canvas[r * CH + y][c * ICON_CW:(c + 1) * ICON_CW]
                    tiles.append(packed(rows))
    assert len(tiles) == ICON_TILES * len(names)
    return names, tiles


def check_icon_ids(names):
    """AWTO_ICON_<NAME> in RL6449_Project.h = the icons.txt order (the firmware picks tiles by it)"""
    import re
    t = HDR.read_text()
    for i, n in enumerate(names):
        m = re.search(rf"^#define AWTO_ICON_{n.upper()}\s+(\d+)", t, re.MULTILINE)
        if not m or int(m.group(1)) != i:
            raise SystemExit(f"AWTO_ICON_{n.upper()} in {HDR.name} must be {i} (icons.txt order)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", type=Path)
    ap.add_argument("--preview-font", default="spleen")
    args = ap.parse_args()
    chars = charset()
    fonts = {n: bitmap_glyphs(OSD / f, h, n, cw, top) for n, f, h, cw, rh, top in FONT_SPECS}
    atlases = {name: atlas(chars, glyphs) for name, glyphs in fonts.items()}
    ids = atlases["spleen"][1]
    rows = [f"    {ids.get(chr(c), ids.get('?', 0))},  /* {chr(c)!r} */"
            for c in range(FIRST, LAST + 1)]
    out = ["/* font_data.inc: GENERATED by tools/gen_font.py from Spleen and Tamzen bitmaps (FONT_SPECS; index 0 = the text font).",
           f" * {len(chars)} characters, {len(atlases['spleen'][0])} tiles per atlas. Do not edit. */",
           f"#define OSD_FONT_FIRST  0x{FIRST:02X}", f"#define OSD_FONT_LAST   0x{LAST:02X}",
           f"#define OSD_FONT_TILES  {len(atlases['spleen'][0])}",
           f"#define OSD_FONT_N      {len(FONT_SPECS)}",
           f"static const uint8_t __code font_ids[{LAST - FIRST + 1}] = {{"] + rows + ["};", "",
           f"static const uint8_t __code font_cw[{len(FONT_SPECS)}] = {{" + ", ".join(str(f[3]) for f in FONT_SPECS) + "};",
           f"static const uint8_t __code font_rh[{len(FONT_SPECS)}] = {{" + ", ".join(str(f[4]) for f in FONT_SPECS) + "};", ""]
    sizes = {name: emit_blob(out, name, tiles) for name, (tiles, _) in atlases.items()}
    inames, itiles = icon_tiles(icon_grids())
    check_icon_ids(inames)
    first = len(atlases["spleen"][0])
    out += [f"#define OSD_ICON_FIRST  {first}         /* icon tiles follow the font's (#265 m99) */",
            f"#define OSD_ICON_N      {len(inames)}", f"#define OSD_ICON_TILES  {ICON_TILES}", f"#define OSD_ICON_CW     {ICON_CW}"]
    data = b"".join(itiles)
    blob = osd_vlc.encode(data)
    assert osd_vlc.decode(blob) == data
    out.append("#pragma place bank(8)  /* read by icon_blob() via movc: same bank (awto-ddc#149) */")
    out.append(f"static const uint8_t __code font_blob_icons[{len(blob)}] = {{")
    out += ["    " + ", ".join(f"0x{x:02X}" for x in blob[k:k + 16]) + "," for k in range(0, len(blob), 16)]
    out += ["};", ""]
    sizes["icons"] = len(blob)
    (ROOT / "awto/osd/font_data.inc").write_text("\n".join(out) + "\n")
    if args.png:
        spec = next(f for f in FONT_SPECS if f[0] == args.preview_font)
        normal, cwp = fonts[args.preview_font], spec[3]
        x0 = (CW - cwp + 1) // 2
        fallback = normal["?"]
        cols = 16
        im = Image.new("1", (cols * (CW + 2), ((len(chars) + cols - 1) // cols) * (CH + 2)))
        for i, ch in enumerate(chars):
            tile_rows = unpacked(normal.get(ch, fallback))
            glyph = Image.new("1", (cwp, CH))
            glyph.putdata([255 if p else 0 for row in tile_rows for p in row[x0:x0 + cwp]])
            im.paste(glyph, ((i % cols) * (CW + 2), (i // cols) * (CH + 2)))
        args.png.parent.mkdir(parents=True, exist_ok=True)
        im.resize((im.width * 3, im.height * 3), Image.Resampling.NEAREST).save(args.png)
    log(f"fixed fonts: {len(chars)} chars, {len(atlases['spleen'][0])} tiles each, "
        + ", ".join(f"{n} {sz} B" for n, sz in sizes.items()) + " VLC; native bitmap round trips byte-exact")


if __name__ == "__main__":
    main()
