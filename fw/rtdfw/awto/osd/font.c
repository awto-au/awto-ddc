/* font.c: fixed-cell loader for the native Spleen 8x16 text font (font 0) and the diagnostic test fonts.
 * tools/gen_font.py packs them losslessly into the RTD's 12x18 font tiles. */
#include <stdint.h>
#include "cc.h"
#include "osd.h"
#include "ui.h"
#include "font_data.inc"

static uint8_t __xdata fbuf[32];

uint8_t osd_font_glyph(char c)
{
    uint8_t k = (uint8_t)c;

    if (k < OSD_FONT_FIRST || k > OSD_FONT_LAST)
        k = '?';
    return font_ids[k - OSD_FONT_FIRST];
}

/* one blob = [8-byte value map][2-byte BE length N][N stream bytes] */
#pragma place group(font)                   /* reads the blobs via movc: same bank (awto-ddc#149) */
static void font_blob(const uint8_t __code *b, uint16_t tile)
{
    uint16_t n = (uint16_t)b[8] << 8 | b[9], o = 10;
    uint8_t k, m;

    for (k = 0; k < 8; k++)
        fbuf[k] = b[k];
    osd_tc_vlc_begin(fbuf, tile);
    while (n != 0) {
        m = n > sizeof fbuf ? (uint8_t)sizeof fbuf : (uint8_t)n;
        for (k = 0; k < m; k++)
            fbuf[k] = b[o + k];
        osd_tc_vlc_put(fbuf, m);
        o += m;
        n -= m;
    }
    osd_tc_vlc_end();
}

#pragma place bank(8)                       /* font_blob for the icon blob, in its bank (bank 6, the fonts', has no room) */
static void icon_blob(const uint8_t __code *b)
{
    uint16_t n = (uint16_t)b[8] << 8 | b[9], o = 10;
    uint8_t k, m;

    for (k = 0; k < 8; k++)
        fbuf[k] = b[k];
    osd_tc_vlc_begin(fbuf, OSD_ICON_FIRST);
    while (n != 0) {
        m = n > sizeof fbuf ? (uint8_t)sizeof fbuf : (uint8_t)n;
        for (k = 0; k < m; k++)
            fbuf[k] = b[o + k];
        osd_tc_vlc_put(fbuf, m);
        o += m;
        n -= m;
    }
    osd_tc_vlc_end();
}

uint8_t __xdata osd_cw = 8, osd_rh = 18;       /* cell width / row height of the loaded font */
static uint8_t __xdata osd_icons_in;            /* icon tiles in glyph SRAM since the last font load (#265 m99) */

/* Font cache (#443): the text font (font 0) at a fixed base (SRAM top) survives map changes. osd_font_in = loaded | turned 180,
 * 0 = unknown; diagnostic fonts load uncached; every other glyph SRAM writer calls osd_font_lost (docs/osd/glyph-load.md "Font cache"). */
#define OSD_SRAM_WORDS      12288u          /* OSD SRAM words (docs/osd/limits.md) */
#define OSD_TILE_WORDS      9u              /* one 1-bit 12 x 18 tile */
#define OSD_FONT_AT         (OSD_SRAM_WORDS - OSD_TILE_WORDS * (OSD_ICON_FIRST + OSD_ICON_N * OSD_ICON_TILES))
#define OSD_FONT_LOADED     0x01
#define OSD_FONT_ROT180     0x80
static uint8_t __xdata osd_font_in;
static uint8_t __xdata osd_font_fixed;          /* the open map ends below OSD_FONT_AT: glyphs sit there */
extern uint8_t osd_tc_rot180(void);

void osd_font_lost(void)
{
    osd_font_in = 0;
    osd_icons_in = 0;
}

uint16_t osd_font_at(uint16_t map_end)          /* glyph base for a map ending at map_end (OsdFuncApplyMap) */
{
#if defined(_AWTO_OSD_HWTEST) || defined(_AWTO_PROBES)
    osd_font_fixed = 0;                         /* host-addressed SRAM writes in these builds: no cache */
#else
    osd_font_fixed = (map_end <= OSD_FONT_AT);
#endif
    if (osd_font_fixed == 0) {
        osd_font_lost();
        return map_end;
    }
    return OSD_FONT_AT;
}

uint16_t osd_font_home(void)                   /* the fixed base, for a screen that draws its own map below it (flash warning screen) */
{
    return osd_font_at(OSD_FONT_AT);
}

uint8_t osd_icon_tile(uint8_t icon, uint8_t part)   /* glyph id: part 0..1 small 16 x 16, 2..7 large 24 x 24 (3 x 2, row-major) */
{
    return (uint8_t)(OSD_ICON_FIRST + icon * OSD_ICON_TILES + part);
}

#pragma place bank(8)                       /* takes the blob's address: same bank as the blob and its reader (link check) */
uint8_t osd_icons_load(void)                    /* after the font's tiles; the icons are cut for 8 px cells */
{
    if (osd_cw != OSD_ICON_CW)
        return 0;
    if (osd_icons_in == 0) {
        icon_blob(font_blob_icons);
        osd_icons_in = 1;
    }
    return 1;
}

uint8_t osd_font_cw(uint8_t font)             /* cell width of a font before it is loaded (the map's blanks match it) */
{
    return font_cw[(font < OSD_FONT_N) ? font : 0];
}

void osd_font_load(uint8_t font)
{
    uint8_t key;

    if (font >= OSD_FONT_N)
        font = 0;
    key = OSD_FONT_LOADED | (osd_tc_rot180() ? OSD_FONT_ROT180 : 0);
    osd_cw = font_cw[font];
    osd_rh = font_rh[font];
    if (font == 0 && key == osd_font_in) {      /* already in glyph SRAM: row heights only (the map was rewritten) */
        osd_tc_rowh(osd_rh);
        return;
    }
    osd_icons_in = 0;
    osd_font_in = (font == 0 && osd_font_fixed) ? key : 0;
    switch (font) {
    case 1: FONT_LOAD_SPLEEN6 break;
    case 2: FONT_LOAD_SPLEEN5 break;
    case 3: FONT_LOAD_TAMZEN5 break;
    case 4: FONT_LOAD_TAMZEN6 break;
    case 5: FONT_LOAD_TAMZEN7 break;
    default: FONT_LOAD_SPLEEN break;
    }
    osd_tc_rowh(osd_rh);
}
