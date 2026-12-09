# OSD icons (#265 m99)

Material-style icons as 1-bpp font tiles, VLC-encoded in the build, decoded by the chip's VLC unit on download.

- Source: Material Symbols SVGs (Apache-2.0, google/material-design-icons), stored in `/vendors/google/material-symbols/web/`, fetched by `scripts/gen_osd_icons.py fetch`.
- Raster: `scripts/gen_osd_icons.py raster` -> `fw/rtdfw/awto/osd/icons.txt` (committed; `#` = ink). cairosvg, 8x box downsample, coverage >= 0.5, hand fixes in `CLEAR` (the filled warning at 16 px loses its "!"). Sheet: `tmp/icons/osd_icons.png`.
- DisplayPort has no Material symbol: drawn in the script (plug face, chamfered corner, Material 24 grid, 2 px stroke).
- Set (`AWTO_ICON_*`, icons.txt order, checked by gen_font.py): dp, hdmi, warning, info, bright, sound, power; each 16 x 16 (opsz 20) and 24 x 24 (opsz 24).
- Tiles (`fw/rtdfw/tools/gen_font.py`): 8 px cell windows of the 12 x 18 tile (columns 2..9, as the 8 px fonts). Small = 2 cells x 1 row (glyph rows 1..16); large = 3 cells x 2 rows (24 rows centred in 36). 8 tiles per icon, glyph ids after the font: `OSD_ICON_FIRST` 95..150.
- Blob: one VLC blob `font_blob_icons`, 694 B (56 tiles, 1512 B raw), and its reader `icon_blob` + `osd_icons_load` pinned to bank 8 (movc reads in the blob's bank; bank 6, the fonts', has no room).
- Firmware: `osd_icons_load()` downloads on first use after a font load (8 px fonts only, else 0: the caller leaves the cells blank); `osd_icon_tile(AWTO_ICON_*, part)` = glyph id, part 0..1 small, 2..7 large (row-major).
- Colour: 1 bpp, one foreground per cell = the row's text style.
- Glyph SRAM: icons sit after the font tiles (+504 words); the selector map is small, so no budget issue.
- Rotate 180: downloaded turned like the font (`osd_tc_vlc_begin`); not modelled in the sim (glyphs show upright there).

## In use
- Source selector (`AwtoPortIcon`, `fw/osd/con_text.c`): 16 px DP / HDMI icon in cells 1..2 of each port's name line, row style (white on blue when selected).
- Test: `tests/test_osd_icons.py` (icons.txt -> tiles -> same pixels; committed blob = generated).
