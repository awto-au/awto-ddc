#include "UserCommonInclude.h"
#include <stddef.h>
#include "ScalerCommonFunctionInclude.h"                       // M2PLL / MCU clock registers (title clocks)
#include "video_flash.h"                                       // AwtoConVfRow: the writer copy's progress row (#416)

// awto OSD screens on the text layer: diagnostic console, debug pop-up (#34), message cards (#124), source selector (#134),
// backlight bar (#132), key test (#39), GPIO table (#139), watchdog panel (#131), NVRAM flush line (#151).
#if(_OSD_TYPE == _REALTEK_2014_OSD)
//---- debug pop-up + shared text helpers ----
// Shared text layer for every awto diagnostic screen (debug lines, key test, GPIO inputs): ASCII rows composed in s_pcAwtoRow,
// drawn with the menu's Spleen cells (ui_text); the SDK proportional font is not used here.
#ifdef _AWTO_NEW_SETTINGS
extern void osd_tc_open(BYTE ucChars, BYTE ucLines, BYTE ucFont);
extern void osd_tc_open_part(BYTE ucPart, BYTE ucChars, BYTE ucLines, BYTE ucFont);
extern void osd_tc_bar(BYTE ucWin, WORD usX0, WORD usY0, WORD usX1, WORD usY1, BYTE ucColour);
extern void osd_tc_place(BYTE ucH, BYTE ucV, BYTE ucBig);
extern void osd_tc_place_corner(WORD usLeft, WORD usBottom, BYTE ucBig);
extern void osd_tc_close(void);
extern void menu_close(void);
extern void osd_font_load(BYTE ucFont);
extern BYTE ui_font_selected(void);
extern BYTE __xdata osd_cw;
extern BYTE __xdata osd_rh;
extern void osd_tc_viewport(BYTE ucRows);
extern BYTE osd_tc_scroll(BYTE ucFirst);
extern BYTE osd_font_glyph(char c);
extern void osd_tc_cells(BYTE ucRow, BYTE ucCell, BYTE __xdata *pucTiles, BYTE ucN, BYTE ucStyle);
extern BYTE AwtoConWrapBreak(const __xdata char *pcRow, BYTE ucLen, BYTE ucTxt0, BYTE *pucDrop);    // fw/osd/conwrap.c (pure, host-tested)

#ifndef AWTO_HOLD_POPUP
#define AWTO_HOLD_POPUP     0x02                // same value as awto_testcmd.inc (another translation unit)
#endif
#define AWTO_CON_COLS       135                 // console map columns (map limits: see the console block below)
#define AWTO_T_MAXCOLS      (AWTO_CON_COLS - 1) // widest text row: cols 0..COLS-2, the last column = right margin + frame; probe clamped to this
#define AWTO_T_STYLE_TEXT   0
#define AWTO_T_STYLE_ONACC  2
#define AWTO_T_STYLE_ACCENT 3
#define AWTO_T_STYLE_ALERT  4                   // red: an input that is not in the I2C ring; log class error
#define AWTO_T_STYLE_WARN   5                   // sync log colour classes (fw/awto/sync_classes.tsv): warning, timing, boot / flash
#define AWTO_T_STYLE_TIMING 6
#define AWTO_T_STYLE_BOOT   7
__xdata BYTE g_ucAwtoProbeCols;                  // limit probe columns = 4 * (test cmd 0xC0 + n); 0 = 36
__xdata BYTE g_ucAwtoProbeLines;                 // limit probe line count (test cmd 0x80 + n); 0 = 24
__xdata BYTE g_ucAwtoDiagFont;                  // 0 = default (console Spleen 8x16, probe 5x8); else 1 + osd_font_load index (cmd 0x60 + n)
#define AwtoDiagFont(d)     ((g_ucAwtoDiagFont != 0) ? (g_ucAwtoDiagFont - 1) : (d))
static __xdata char s_pcAwtoRow[AWTO_T_MAXCOLS];  // #157: glyphs converted in place (no tile copy)
static __xdata BYTE s_ucAwtoCut;                // characters dropped past the box since the row began (OSD fit guard)
static __xdata BYTE s_ucFitMode;                // AWTO_FIT_*: what counts as cut for the box being drawn
#define AWTO_FIT_DROP       0                   // console panels: only characters dropped past the panel
#define AWTO_FIT_FRAME      1                   // framed box (card, selector): also text in its last cell, under the frame
#define AWTO_FIT_OFF        2                   // log rows, clipped to the pane by design
__xdata BYTE g_ucAwtoDiagSmall;                  // 0 = diagnostic screens at 2x size (default), 1 = 1x (test cmd 0x4B / 0x4A)
static BYTE __data d_s_ucAwtoLen;
static BYTE s_ucAwtoCols;
static __xdata _Bool s_bAwtoWrap;                         // main-page log line: a full row sets s_bAwtoOver (AwtoConWrapLine draws two rows)
static __xdata _Bool s_bAwtoOver;
static __xdata _Bool s_bAwtoSkip;                         // second pass of a wrapped line: the first s_ucLogI characters are dropped
static __xdata BYTE s_ucLnStyle;                // main-page log row: text style of its colour class (AwtoSyncLine sets it)
static __xdata BYTE s_ucLogI;                   // GPIO page backfill: change-ring seq; host-time row: shift index; wrap: skip count

// One diagnostic console (AwtoDiagConsole), #144: 135 x 50 shown, Spleen 8x16 at 2x (2160 x 1836 px on the 4K panel).
// Pages: main (power-on, auto-open) = title + sync / power event log, full width; GPIO (#157) = input table + input changes.
// Main page = terminal: lines added at the bottom, the map rolls up (hardware roll-up). GPIO page: key test, debug,
// watchdog below the view (UP / DOWN scroll). Map 135 x 56 + the map B room (#357): rows + 1 + room + cols x rows < 8192 (docs/osd.md);
// 6 rows roll-up room (8 before #357; one map row each to the map B card room, #357 2026-11-27 and the 15-row info card 2026-12-09).
#define AWTO_PANEL_ACTIVE_W_MM  597             // Innolux M280DCA-E3B active width (docs/monitors/panel-innolux-m280dca-e3b.md)
#define AWTO_CON_EDGE_MM    10                  // console box from the left and bottom edges (Dan 2026-11-13)
#define AWTO_CON_EDGE_PX    ((WORD)((DWORD)_PANEL_DH_WIDTH * AWTO_CON_EDGE_MM / AWTO_PANEL_ACTIVE_W_MM))   // 64 px
#define AWTO_CON_ROWS       55                  // map rows (+ the pad row AwtoTextOpen adds)
#define AWTO_OSD_FETCH_END  8192                // map fetch crosses this word wrong ([hw] unit 2, docs/osd/limits.md)
#define AWTO_OSD_FS_END     4096                // fs_base0 / fs_base1: 12 bit
static_assert((AWTO_CON_ROWS + 2) + AWTO_MAPB_WORDS + (WORD)AWTO_CON_COLS * (AWTO_CON_ROWS + 1) < AWTO_OSD_FETCH_END);
static_assert((AWTO_CON_ROWS + 2) + AWTO_MAPB_ROWS + 1 < AWTO_OSD_FS_END);
#define AWTO_VIEW_ROWS      50                  // rows shown at a time; UP / DOWN scroll the view over the map
#define AWTO_CON_FONT       0                   // osd_font_load index: Spleen 8x16 (8 x 18 cell)
#define AWTO_LOG_COL        ((d_s_ucConOpen == AWTO_CON_GPIO) ? 62 : 1)    // log pane: main page full width, GPIO page right of the table
#define AWTO_LOG_W_MAIN     (AWTO_T_MAXCOLS - 1)                     // main-page log row (cells, incl. the leading space)
#define AWTO_LOG_W          ((d_s_ucConOpen == AWTO_CON_GPIO) ? 57 : AWTO_LOG_W_MAIN)
#define AWTO_LOG_TIME_W     22                  // AwtoSyncLine time columns on the main console: "uHH:MM:SS.mmm +xxx ms:" (AwtoPutReal, AwtoPutDelta)
#define AWTO_LOG_TXT0       (1 + AWTO_LOG_TIME_W)                   // text column: a wrapped line continues here (gen_awto_sync.py)
#define AWTO_LOG_HDR        2                   // heading row, then lines to the bottom of the view
#define AWTO_LOG_ROW0       (AWTO_LOG_HDR + 1)
#define AWTO_LOG_LINES      (AWTO_VIEW_ROWS - AWTO_LOG_ROW0)
#define AWTO_LOG_FILL_N     (AWTO_CON_ROWS - AWTO_LOG_ROW0)   // lines a console open backfills: one map row each
#define AWTO_LOG_REDRAW_N   ((AWTO_CON_ROWS - AWTO_LOG_ROW0) / 2)   // lines a map-full redraw backfills (2 rows each at most)
#define AWTO_LOG_VIEW_N     (AWTO_VIEW_ROWS - AWTO_LOG_ROW0 - 2)    // backfill under an episode start row drawn first (2 rows at most): all in view
static __data BYTE d_s_ucConOpen;                // 0 closed, else the page: AWTO_CON_MAIN / AWTO_CON_GPIO
static BYTE s_ucPanelCol;
static BYTE s_ucPanelRow;
static const __code BYTE tAwtoPanelCol[3] = {1, 1, 40};
static const __code BYTE tAwtoPanelRow[3] = {2, 50, 50};    // GPIO page panels: first row below the view (map ends at row AWTO_CON_ROWS)
static const __code BYTE tAwtoPanelW[3] = {60, 36, 36};

// The console owns the OSD only while its map is the one in place. A mode reset or an SDK pop-up replaces the map: then drawing
// (field writes at console positions) would corrupt that screen, so the console lets go (no OSD change) and returns 1.
static bit AwtoConLost(void)
{
    if((d_s_ucConOpen == 0) || (g_ucAwtoMapBTo != 0) || ((g_ucOsdWidth == AWTO_CON_COLS) && (g_ucOsdHeight == AWTO_CON_ROWS + 1)))   // map B draw: card dims (#357)
    {
        return 0;
    }
    d_s_ucConOpen = 0;
    AwtoOsdRoll(0);                                                                            // the new map must not be shifted by our roll-up
    isr_g_stAwtoDiag.ucHold &= ~AWTO_HOLD_POPUP;
    AwtoGpioConSet(0);
    AwtoKeyConSet(0);
    return 1;
}

static __xdata BYTE s_ucConFirst;               // first map row shown (hardware roll-up)
static __xdata BYTE s_ucConRedraw;              // main page: map full, AwtoOsdSyncPoll redraws (next main-loop pass)

void AwtoConScroll(signed char cD)              // GPIO page UP / DOWN (main page scrolls itself, as a terminal)
{
    BYTE ucN;

    if((d_s_ucConOpen != AWTO_CON_GPIO) || (AwtoConLost() != 0))
    {
        return;
    }
    ucN = (cD < 0) ? ((s_ucConFirst != 0) ? (s_ucConFirst - 1) : 0) : (s_ucConFirst + 1);
    s_ucConFirst = osd_tc_scroll(ucN);
}

static void AwtoPanel(BYTE ucP)
{
    s_ucPanelCol = tAwtoPanelCol[ucP];
    s_ucPanelRow = tAwtoPanelRow[ucP];
    s_ucAwtoCols = tAwtoPanelW[ucP];
    s_ucFitMode = AWTO_FIT_DROP;
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
}

void AwtoOsdOfsInit(void)
{
    isr_g_stAwtoDiag.ucOsdOfsState = offsetof(StructOsdInfo, usOsdState);
    isr_g_stAwtoDiag.ucOsdOfsEvent = offsetof(StructOsdInfo, ucOsdEventMsg);
    isr_g_stAwtoDiag.ucOsdOfsKey = offsetof(StructOsdInfo, ucOsdKeyMessage);
}


// Grid + frame/surface windows (+ optional title bar), centred, 2x; the OSD stays off until AwtoTextShow.
// Pieces shared with the stepped boot open (AwtoConStepRun): the same calls, one per main-loop pass.
static void AwtoTextOpenInit(BYTE ucCols)
{
    s_ucAwtoCols = ucCols;
    s_ucFitMode = AWTO_FIT_DROP;
    s_pcAwtoRow[0] = ' ';              // every row starts one cell in, clear of the frame
    d_s_ucAwtoLen = 1;
}

static void AwtoTextDiagPal(void)
{
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_TEXT, AWTO_RGB_PHOSPHOR_GREEN);       // diagnostic look: green on black, title bar reversed
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_DIM, AWTO_RGB_PHOSPHOR_DIM);
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_BG, AWTO_RGB_BLACK);
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_ALERT, AWTO_RGB_ALERT_RED);
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_WARN, AWTO_RGB_WARN_YELLOW);
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_TIMING, AWTO_RGB_TIMING_CYAN);
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_BOOT, AWTO_RGB_WHITE);
}

static void AwtoTextWinFrame(BYTE ucCols, BYTE ucWin)
{
    osd_tc_bar(0, 0, 0, (WORD)ucCols * osd_cw - 1, (WORD)ucWin * osd_rh - 1, 1);   // frame (accent)
    AWTO_PSTG(AWTO_PSTG_CON_FRAME);
}

static void AwtoTextWinSurf(BYTE ucCols, BYTE ucWin)
{
    osd_tc_bar(1, 2, 2, (WORD)ucCols * osd_cw - 3, (WORD)ucWin * osd_rh - 3, 0);  // surface
    AWTO_PSTG(AWTO_PSTG_CON_SURF);
}

static void AwtoTextWinTitle(BYTE ucCols)
{
    osd_tc_bar(2, 2, 2, (WORD)ucCols * osd_cw - 3, osd_rh - 1, 1);              // one row high title bar
}

static void AwtoTextWinPlace(void)
{
    osd_tc_place_corner(AWTO_CON_EDGE_PX, AWTO_CON_EDGE_PX, (g_ucAwtoDiagSmall == 0) ? 1 : 0);   // lower left (Dan 2026-11-13)
    AWTO_PSTG(AWTO_PSTG_CON_WIN);
}

static void AwtoTextOpen(BYTE ucCols, BYTE ucLines, BYTE ucView, bit bTitleBar)   // ucView: rows shown (0 = all, no scrolling)
{
    BYTE ucWin;

    ucLines++;
    ucWin = (ucView != 0) ? (ucView + 1) : ucLines;                         // one blank pad row: the frame border covers the last 2 px of a full-height row
    AwtoTextOpenInit(ucCols);
    if(ucView != 0)
    {
        g_ucAwtoMapBAsk = 1;                    // the console map leaves the map B card room (#357); ApplyMap clears it
    }
    osd_tc_open(ucCols, ucLines, AwtoDiagFont((ucView != 0) ? AWTO_CON_FONT : 3));     // console / probe font
    UserCommonInterfacePanelPowerTick();        // #162: map clear and font load are the long parts of a console open (boot,
                                                // wake): panel steps due meanwhile (T3, backlight-to-PWM) are not held up
    AWTO_PSTG(AWTO_PSTG_CON_PNL1);
    AwtoTextDiagPal();
    UserCommonInterfacePanelPowerTick();
    if(ucView != 0)
    {
        osd_tc_viewport(ucWin);
    }
    AWTO_PSTG(AWTO_PSTG_CON_VIEW);
    AwtoTextWinFrame(ucCols, ucWin);
    AwtoTextWinSurf(ucCols, ucWin);
    if(bTitleBar != 0)
    {
        AwtoTextWinTitle(ucCols);
    }
    AWTO_PSTG(AWTO_PSTG_CON_TBAR);
    AwtoTextWinPlace();
}

static void AwtoTextShow(void)
{
    OsdFuncEnableOsd();                // not osd_tc_show: that would flag the settings menu as open
}

static void AwtoPutChar(char c)
{
    if(s_bAwtoSkip != 0)
    {
        if(--s_ucLogI == 0)
        {
            s_bAwtoSkip = 0;
        }
    }
    else if(d_s_ucAwtoLen < s_ucAwtoCols)
    {
        s_pcAwtoRow[d_s_ucAwtoLen++] = c;
    }
    else if(s_bAwtoWrap != 0)
    {
        s_bAwtoOver = 1;
    }
    else
    {
        s_ucAwtoCut++;                  // dropped: the row is wider than its box (AwtoFitCheck)
    }
}

static void AwtoPutCol(BYTE ucCol)
{
    while(d_s_ucAwtoLen < ucCol)
    {
        AwtoPutChar(' ');
    }
}

static void AwtoPutStr(const char *s)
{
    while(*s != 0)
    {
        AwtoPutChar(*s++);
    }
}

// Digits low first into the row, then reversed in place: no digit buffer (10 B XDATA), no extra local (deep DATA path).
static void AwtoPutNumL(unsigned long ulV, BYTE ucMin)
{
    BYTE ucN = d_s_ucAwtoLen;

    do                                          // ucMin counts the digits put (not the row length: a skipped pass drops them)
    {
        AwtoPutChar('0' + (ulV % 10));
        ulV /= 10;
        if(ucMin != 0)
        {
            ucMin--;
        }
    }
    while(ulV != 0);
    for(; ucMin != 0; ucMin--)
    {
        AwtoPutChar('0');
    }
    for(ucMin = d_s_ucAwtoLen; (BYTE)(ucN + 1) < ucMin; ucN++)
    {
        ucMin--;
        s_pcAwtoRow[ucN] ^= s_pcAwtoRow[ucMin];
        s_pcAwtoRow[ucMin] ^= s_pcAwtoRow[ucN];
        s_pcAwtoRow[ucN] ^= s_pcAwtoRow[ucMin];
    }
}

static void AwtoPutNumW(WORD usV, BYTE ucMin)         // value <= 16 bit: both arguments in registers
{
    AwtoPutNumL(usV, ucMin);
}
#define AwtoPutNum(v, min)  ((sizeof((v) + 0) <= 2) ? AwtoPutNumW((v), (min)) : AwtoPutNumL((v), (min)))

static void AwtoPutHex2(BYTE ucV)
{
    AwtoPutChar("0123456789ABCDEF"[ucV >> 4]);
    AwtoPutChar("0123456789ABCDEF"[ucV & 15]);
}

// ulV in thousandths -> "int.ddd" (#34: every frequency with 3 decimals)
static void AwtoPutMilli(unsigned long ulV)
{
    AwtoPutNum(ulV / 1000, 1);
    AwtoPutChar('.');
    AwtoPutNum(ulV % 1000, 3);
}

static void AwtoPutVolt(BYTE ucRaw)                 // 8 bit ADC code on a 3.3 V reference
{
    AwtoPutMilli(((unsigned long)ucRaw * 3300 + 127) / 255);
    AwtoPutChar('V');
}

// Generic text write: ucN characters of pc at map row ucRow, column ucCol. pc is overwritten with the glyph ids.
static void AwtoTextAt(BYTE ucRow, BYTE ucCol, char __xdata *pc, BYTE ucN, BYTE ucStyle)
{
    BYTE ucI;

    if(ucRow >= g_ucOsdHeight)
    {
        return;                                 // past the map: SRAM after it is the next map / the glyph table
    }
    for(ucI = 0; ucI < ucN; ucI++)
    {
        pc[ucI] = osd_font_glyph(pc[ucI]);
    }
    osd_tc_cells(ucRow, ucCol, (BYTE __xdata *)pc, ucN, ucStyle);
}

// Draw the composed row on text line ucLine, padded to the full width so the previous text of that line is overwritten.
// OSD fit guard: text in a framed box's last cell (under the frame) or dropped past it = cut. Logged by AwtoOsdSyncPoll
// (a push from the draw path closes a call cycle through the sync log), one line per cut row.
static __xdata BYTE s_ucFitEnd;                 // cells the row uses from column 0 (XDATA scratch: IRAM overlay is full)
static __xdata BYTE s_ucFitCut;                 // cells over of a cut row not logged yet (0 = none)

static void AwtoFitCheck(void)
{
    if((s_ucFitMode != AWTO_FIT_OFF) && ((s_ucAwtoCut != 0) || ((s_ucFitMode == AWTO_FIT_FRAME) && (s_ucFitEnd >= s_ucAwtoCols))))
    {
        s_ucFitCut = s_ucAwtoCut + 1;
    }
    s_ucAwtoCut = 0;
}

static void AwtoTextLine(BYTE ucLine, BYTE ucStyle)
{
    s_ucFitEnd = d_s_ucAwtoLen;
    while((s_ucFitEnd > 1) && (s_pcAwtoRow[s_ucFitEnd - 1] == ' '))
    {
        s_ucFitEnd--;                           // trailing blanks are no text
    }
    AwtoFitCheck();
    AwtoPutCol(s_ucAwtoCols);
    AwtoTextAt(s_ucPanelRow + ucLine, s_ucPanelCol, s_pcAwtoRow, s_ucAwtoCols, ucStyle);
    s_pcAwtoRow[0] = ' ';              // next row: leading space (the draw left glyph ids)
    d_s_ucAwtoLen = 1;
}

// Stack canary hit (AwtoStackCheck, fw/diag/wdt.c): a small red box, nothing else drawn after it.
#define AWTO_FATAL_COLS     30
#define AWTO_FATAL_LINES    2
void AwtoStackFatal(BYTE ucHigh)
{
    AwtoTextOpen(AWTO_FATAL_COLS, AWTO_FATAL_LINES, 0, 0);
    s_ucPanelRow = 0;
    s_ucPanelCol = 0;
    AwtoPutStr("Fatal error: Stack Error!!");
    AwtoTextLine(0, AWTO_T_STYLE_ALERT);
    AwtoPutStr("SP high 0x");
    AwtoPutHex2(ucHigh);
    AwtoPutStr(" guard 0x");
    AwtoPutHex2(AWTO_STACK_GUARD);
    AwtoTextLine(1, AWTO_T_STYLE_ALERT);
    AwtoTextShow();
}

// Field update: text composed with AwtoPut* since AwtoFieldBegin is written at exactly row ucRow, column ucCol (nothing else touched).
static void AwtoFieldBegin(void)
{
    d_s_ucAwtoLen = 0;
    s_ucAwtoCut = 0;
}

static void AwtoFieldEnd(BYTE ucRow, BYTE ucCol, BYTE ucStyle)
{
    s_ucFitEnd = ucCol + d_s_ucAwtoLen;
    AwtoFitCheck();
    AwtoTextAt(s_ucPanelRow + ucRow, s_ucPanelCol + ucCol, s_pcAwtoRow, d_s_ucAwtoLen, ucStyle);
    s_pcAwtoRow[0] = ' ';              // rows start with the leading space the field just overwrote
    d_s_ucAwtoLen = 1;
}

// Pop-up rows keep their SDK message-card row numbers: row _OSD_MESSAGE_ROW_START + n is text line n + 1 (line 0 = title).
static void AwtoShowLine(BYTE ucRow, BYTE ucPage)
{
    ucPage = ucPage;
    AwtoTextLine(ucRow - _OSD_MESSAGE_ROW_START + 1, AWTO_T_STYLE_TEXT);
}

// Rotate-xor hash of s_pcAwtoRow[ucFrom..ucTo): "did this text change" without a copy of it (XDATA).
static BYTE AwtoRowHash(BYTE ucFrom, BYTE ucTo)
{
    BYTE ucH = ucTo - ucFrom;

    while(ucFrom < ucTo)
    {
        ucH = (BYTE)((ucH << 3) | (ucH >> 5)) ^ (BYTE)s_pcAwtoRow[ucFrom++];
    }
    return ucH;
}

// Debug panel (#157): a row is written only when its text changed (hash per row); below the view only on the console open.
static __xdata BYTE s_pucDbgH[5];
static __xdata BYTE s_ucDbgAll;                 // 1 = draw every row (console open)

static void AwtoDbgShow(BYTE ucRow, BYTE ucPage)
{
    BYTE ucN = ucRow - _OSD_MESSAGE_ROW_START;
    BYTE ucH = AwtoRowHash(0, d_s_ucAwtoLen);

    if((s_ucDbgAll == 0) && (ucH == s_pucDbgH[ucN]))
    {
        s_pcAwtoRow[0] = ' ';
        d_s_ucAwtoLen = 1;
        return;
    }
    s_pucDbgH[ucN] = ucH;
    AwtoShowLine(ucRow, ucPage);
}

void AwtoOsdDebugLines(void)
{
    BYTE ucPort, ucMode, ucPwr;
    WORD usV;                                      // 0.1 Hz

    if(g_ucAwtoConStep != 0)
    {
        return;                        // the stepped open draws this panel
    }
    if(d_s_ucConOpen == 0)
    {
        AwtoDiagConsole(1);            // an SDK-triggered debug pop-up opens the console (which draws this panel)
        return;
    }
    if(AwtoConLost() != 0) return;
    if((d_s_ucConOpen != AWTO_CON_GPIO) || ((s_ucDbgAll == 0) && (s_ucConFirst + AWTO_VIEW_ROWS <= tAwtoPanelRow[2])))
    {
        return;                        // main page has no panel; below the view: the next refresh after a scroll
    }
    ucPort = SysSourceGetInputPort();
    ucMode = SysModeGetModeState();
    ucPwr = SysPowerGetPowerStatus();
    usV = GET_INPUT_TIMING_VFREQ();
    AwtoPanel(2);
    if(s_ucDbgAll != 0)
    {
        AwtoPutCol(1);
        AwtoPutStr("DEBUG");
        AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
    }

    AwtoPutStr((ucPort >= _D0_PORT) ? "D" : "A");
    AwtoPutNum((ucPort >= _D0_PORT) ? (ucPort - _D0_PORT) : 0, 1);
    AwtoPutStr(" ");
    AwtoPutNum(GET_INPUT_TIMING_HWIDTH(), 1);
    AwtoPutStr("x");
    AwtoPutNum(GET_INPUT_TIMING_VHEIGHT(), 1);
    AwtoPutStr(" ");
    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutMilli(g_stAwtoFreq.ulVFreqmHz);
    }
    else
    {
        AwtoPutNum(usV / 10, 1);      // SDK 0.1 Hz value: no exact count yet
        AwtoPutStr(".");
        AwtoPutNum(usV % 10, 1);
    }
    AwtoPutStr("Hz");
    AwtoDbgShow(_OSD_MESSAGE_ROW_START, _PFONT_PAGE_0);

    AwtoPutStr(ucMode == _MODE_STATUS_ACTIVE ? "ACTIVE" : (ucMode == _MODE_STATUS_NOSIGNAL ? "NOSIG" : (ucMode == _MODE_STATUS_POWER_SAVING ? "PSAVE" : "MODE")));
    AwtoPutStr(" ");
    AwtoPutNum(ucMode, 1);
    AwtoPutStr("  PWR ");
    AwtoPutStr(ucPwr == _POWER_STATUS_NORMAL ? "ON" : (ucPwr == _POWER_STATUS_SAVING ? "SAVE" : (ucPwr == _POWER_STATUS_OFF ? "OFF" : "AC")));
    AwtoPutNum(ucPwr, 1);
    AwtoDbgShow(_OSD_MESSAGE_ROW_START + 1, _PFONT_PAGE_1);

    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutStr("PCLK ");
        AwtoPutMilli(g_stAwtoFreq.ulPclkHz / 1000);
        AwtoPutStr(" ");
    }
    AwtoPutStr("DCLK ");
    AwtoPutMilli(GET_D_CLK_FREQ());               // kHz
    AwtoDbgShow(_OSD_MESSAGE_ROW_START + 2, _PFONT_PAGE_2);

    AwtoPutStr("LOOP ");
    AwtoPutNum(isr_g_stAwtoDiag.usLoopRate, 1);
    AwtoPutStr("/s");
#if(AWTO_LOOP_PACING > 0)
    AwtoPutStr(" busy "); AwtoPutNum((1005 - g_stAwtoHead.usSleepPm) / 10, 1); AwtoPutStr("%");
#endif
    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutStr("  H ");
        AwtoPutMilli(g_stAwtoFreq.ulHFreqHz);
        AwtoPutStr("kHz");
    }
    AwtoDbgShow(_OSD_MESSAGE_ROW_START + 3, _PFONT_PAGE_0);

    AwtoPutStr("FW ");
    AwtoPutStr(AWTO_FW_TAG);
    AwtoDbgShow(_OSD_MESSAGE_ROW_START + 4, _PFONT_PAGE_1);
    s_ucDbgAll = 0;
}

// #157 title row live part: "CPU 350.8 PLL 350.8 SPI 116.9  3840x2160 59.940Hz HOST 08:45:10" (HOST -> STALE); s_pucConTitleH = hash per 2 cells on screen.
// Clocks in MHz from the live registers: PLL = M2PLL M / N / O, CPU = PLL / FFED[5:2] / FFEE[5:2], SPI = PLL / FFED[5:2] / FFE9[3:0] (docs/clock-sweep.md).
#define AWTO_TITLE_COL      70                  // after " AWTO DIAGNOSTICS  FW <tag>  <port>  SN <serial>" (tags up to ~21 characters)
#define AWTO_TITLE_N        (AWTO_T_MAXCOLS - AWTO_TITLE_COL)   // to the right end of the title bar window
#define AWTO_CLK_DIV_SHIFT  2                   // FFED / FFEE divider field [5:2]
#define AWTO_CLK_DIV_MASK   0x0F                // FFED[5:2], FFEE[5:2], FFE9[3:0]: 4 bit dividers, 0 reads as 1
#define AWTO_CLK_PLL_O_SHIFT 4                  // 0x01E1[5:4] = O / 2
#define AWTO_CLK_PLL_O_MASK 0x03
#define AWTO_CLK_PLL_MSB_M  0x30                // 0x01E7[5:4] = M[9:8]
#define AWTO_CLK_PLL_MSB_N  0x0F                // 0x01E7[3:0] = N[7:4], 0x01E1[3:0] = N[3:0]
#define AWTO_CLK_PLL_CODE   2                   // M and N register codes = value - 2
#define AWTO_PLL_UNIT_KHZ   10                  // s_usAwtoPll unit (WORD: 2 B XDATA less than kHz in a DWORD)
#define AWTO_UNITS_PER_TENTH 10                 // units per 0.1 MHz
static __xdata BYTE s_pucConTitleH[AWTO_TITLE_N / 2];
static __xdata WORD s_usConTitleMs;
static __xdata WORD s_usAwtoPll;                // M2PLL, 10 kHz units (XDATA: the title runs on the deep DATA overlay path)

#define AWTO_MHZ10()        ((s_usAwtoPll / ucDiv + AWTO_UNITS_PER_TENTH / 2) / AWTO_UNITS_PER_TENTH)   // 0.1 MHz, rounded; evaluated twice: no XDATA for the result
static void AwtoPutMhz(BYTE ucDiv)              // s_usAwtoPll / ucDiv -> "350.8" (0.1 MHz, rounded)
{
    AwtoPutNum(AWTO_MHZ10() / 10, 1);
    AwtoPutChar('.');
    AwtoPutNum(AWTO_MHZ10() % 10, 1);
}

static BYTE AwtoClkField(BYTE ucV)              // divider field -> divider
{
    ucV &= AWTO_CLK_DIV_MASK;
    return (ucV == 0) ? 1 : ucV;
}

static WORD AwtoPllUnits(void)                  // M2PLL in 10 kHz units from the live registers (not on the crystal clock)
{
    BYTE ucN = ScalerGetByte(P1_E1_M2PLL_N);
    BYTE ucMsb = ScalerGetByte(P1_E7_M2PLL_M_N_MSB);
    BYTE ucO = ((ucN >> AWTO_CLK_PLL_O_SHIFT) & AWTO_CLK_PLL_O_MASK) * 2;

    return (WORD)(((DWORD)_EXT_XTAL * (((WORD)ScalerGetByte(P1_E0_M2PLL_M) | ((WORD)(ucMsb & AWTO_CLK_PLL_MSB_M) << 4)) + AWTO_CLK_PLL_CODE)) /
           ((((WORD)(ucMsb & AWTO_CLK_PLL_MSB_N) << 4) + (ucN & AWTO_CLK_PLL_MSB_N) + AWTO_CLK_PLL_CODE) * (ucO == 0 ? 1 : ucO)) / AWTO_PLL_UNIT_KHZ);
}

WORD AwtoClkMhz10(BYTE ucWhich)                 // 0.1 MHz of AWTO_CLK_CPU / _PLL / _SPI (info rows); crystal clock: CPU = crystal, PLL / SPI 0
{
    BYTE ucF = AwtoClkField(MCU_FFED_MCU_CONTROL >> AWTO_CLK_DIV_SHIFT);

    if((MCU_FFED_MCU_CONTROL & AWTO_F_MCU_CONTROL_MCU_CLK_SEL) == 0)
    {
        return (ucWhich == AWTO_CLK_CPU) ? ((_EXT_XTAL / AWTO_PLL_UNIT_KHZ + AWTO_UNITS_PER_TENTH / 2) / AWTO_UNITS_PER_TENTH) : 0;
    }
    if(ucWhich == AWTO_CLK_CPU)
    {
        ucF *= AwtoClkField(MCU_FFEE_MCU_CLOCK_CONTROL >> AWTO_CLK_DIV_SHIFT);
    }
    else if(ucWhich == AWTO_CLK_SPI)
    {
        ucF *= AwtoClkField(MCU_FFE9_MCU_CLK_CONTROL_1);
    }
    else
    {
        ucF = 1;
    }
    return (AwtoPllUnits() / ucF + AWTO_UNITS_PER_TENTH / 2) / AWTO_UNITS_PER_TENTH;
}

static void AwtoPutClocks(void)                 // "CPU 350.8 PLL 350.8 SPI 116.9"; on the crystal clock "CPU 14.3 PLL off"
{
    BYTE ucF = AwtoClkField(MCU_FFED_MCU_CONTROL >> AWTO_CLK_DIV_SHIFT);

    if((MCU_FFED_MCU_CONTROL & AWTO_F_MCU_CONTROL_MCU_CLK_SEL) == 0)
    {
        s_usAwtoPll = _EXT_XTAL / AWTO_PLL_UNIT_KHZ;
        AwtoPutStr("CPU ");
        AwtoPutMhz(1);
        AwtoPutStr(" PLL off");
        return;
    }
    s_usAwtoPll = AwtoPllUnits();
    AwtoPutStr("CPU ");
    AwtoPutMhz(ucF * AwtoClkField(MCU_FFEE_MCU_CLOCK_CONTROL >> AWTO_CLK_DIV_SHIFT));
    AwtoPutStr(" PLL ");
    AwtoPutMhz(1);
    AwtoPutStr(" SPI ");
    AwtoPutMhz(ucF * AwtoClkField(MCU_FFE9_MCU_CLK_CONTROL_1));
}

static void AwtoPutInput(void)                  // "3840x2160 59.940Hz": the active input's timing, exact refresh when counted (as AwtoSrcRate / health)
{
    if(SysModeGetModeState() != _MODE_STATUS_ACTIVE)
    {
        AwtoPutStr("NO INPUT");
        return;
    }
    AwtoPutNum(GET_INPUT_TIMING_HWIDTH(), 1);
    AwtoPutChar('x');
    AwtoPutNum(GET_INPUT_TIMING_VHEIGHT(), 1);
    AwtoPutChar(' ');
    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutMilli(g_stAwtoFreq.ulVFreqmHz);
    }
    else
    {
        AwtoPutNum(GET_INPUT_TIMING_VFREQ() / 10, 1);
        AwtoPutChar('.');
        AwtoPutNum(GET_INPUT_TIMING_VFREQ() % 10, 1);
    }
    AwtoPutStr("Hz");
}

// Time formatters keep their values in XDATA: they sit on the deepest DATA overlay path (flash save -> sync line).
static __xdata DWORD s_ulAwtoT;                 // AwtoPutClock input: seconds of the day

static void AwtoPutClock(void)                  // s_ulAwtoT -> hh:mm:ss
{
    AwtoPutNum(s_ulAwtoT / 3600, 2);
    AwtoPutChar(':');
    AwtoPutNum((s_ulAwtoT / 60) % 60, 2);
    AwtoPutChar(':');
    AwtoPutNum(s_ulAwtoT % 60, 2);
}

static void AwtoConTitle(BYTE ucAll)            // compose; draw the runs of 2-cell groups that changed (ucAll: every cell)
{
    DWORD ulUp = AwtoMs();
    BYTE ucI, ucJ, ucH;

    s_usConTitleMs = (WORD)ulUp;
    s_ucAwtoCols = AWTO_TITLE_N;
    AwtoFieldBegin();
    AwtoPutClocks();
    AwtoPutChar(' ');                           // one space: a 2560x1440 144 Hz input with STALE fills AWTO_TITLE_N (fw/osd/osd_fit.tsv)
    AwtoPutInput();
    AwtoPutStr(((g_stAwtoHt.ucSyncs != 0) && ((ulUp - g_stAwtoHt.ulFwMs) > AWTO_HT_STALE_MS)) ? " STALE " : " HOST ");
    if(g_stAwtoHt.ucSyncs == 0)
    {
        AwtoPutStr("--:--:--");
    }
    else
    {
        s_ulAwtoT = (g_stAwtoHt.ulEpoch + (long)g_stAwtoHt.cOfs * 900 + (ulUp - g_stAwtoHt.ulFwMs + g_stAwtoHt.usFrac) / 1000) % 86400;
        AwtoPutClock();
    }
    AwtoPutCol(AWTO_TITLE_N);
    for(ucI = 0; ucI < AWTO_TITLE_N; ucI = ucJ)
    {
        for(ucJ = ucI; ucJ < AWTO_TITLE_N; ucJ += 2)    // hash before the draw: AwtoTextAt turns the run into glyph ids
        {
            ucH = AwtoRowHash(ucJ, ucJ + 2);
            if((ucAll == 0) && (ucH == s_pucConTitleH[ucJ >> 1]))
            {
                break;
            }
            s_pucConTitleH[ucJ >> 1] = ucH;
        }
        if(ucJ != ucI)
        {
            AwtoTextAt(s_ucConFirst, AWTO_TITLE_COL + ucI, s_pcAwtoRow + ucI, ucJ - ucI, AWTO_T_STYLE_ONACC);
        }
        else
        {
            ucJ += 2;
        }
    }
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
}

void AwtoConTitlePoll(void)                     // every pass while the console is open (AwtoOsdSyncPoll)
{
    WORD usNow;

    usNow = (WORD)AwtoMs();
    if(((WORD)(usNow - s_usConTitleMs) < AWTO_TITLE_MS) || (d_s_ucConOpen != AWTO_CON_MAIN) || (AwtoConLost() != 0))
    {
        return;
    }
    AwtoConTitle(0);
}

// Title row at the top of the view (map row s_ucConFirst): the title bar window is fixed on screen, the map rolls under it.
static void AwtoPortName(BYTE ucPort);          // source selector section

// Title serial: the EDID of the port in use, descriptor tag 0xFF (up to 13 characters, 0x0A ends it); '-' if none.
// XDATA, no locals: AwtoConTitleBar also runs under AwtoConLogSync (deep DATA path); inline (no new stub in full common).
static __xdata BYTE s_ucAwtoSnI, s_ucAwtoSnJ;
static BYTE __xdata *__xdata s_pucAwtoSn;

static void AwtoConTitleBar(void)
{
    s_ucAwtoCols = AWTO_T_MAXCOLS;              // covers a log row (cols 1..AWTO_T_MAXCOLS - 1) rolled under it
    s_ucPanelCol = 0;
    s_ucPanelRow = s_ucConFirst;
    d_s_ucAwtoLen = 1;
    if(d_s_ucConOpen == AWTO_CON_GPIO)            // own screen, menu "GPIO inputs" only (Dan 2026-11-12)
    {
        AwtoPutStr("GPIO INPUTS  FW ");
        AwtoPutStr(AWTO_FW_TAG);
        AwtoTextLine(0, AWTO_T_STYLE_ONACC);
        return;
    }
    AwtoPutStr(" AWTO DIAGNOSTICS  FW ");      // Dan 2026-11-13: a space before AWTO, the port in use and the serial
    AwtoPutStr(AWTO_FW_TAG);
    AwtoPutStr("  ");
    AwtoPortName(SysSourceGetInputPort());
    AwtoPutStr("  SN ");
    s_pucAwtoSn = (SysSourceGetInputPort() == _D1_INPUT_PORT) ? MCU_DDCRAM_D1 : (SysSourceGetInputPort() == _D3_INPUT_PORT) ? MCU_DDCRAM_D3 : MCU_DDCRAM_D2;
    for(s_ucAwtoSnI = 54; s_ucAwtoSnI <= 108; s_ucAwtoSnI += 18)        // the four 18-byte descriptors of the base block
    {
        if((s_pucAwtoSn[s_ucAwtoSnI] == 0) && (s_pucAwtoSn[s_ucAwtoSnI + 1] == 0) && (s_pucAwtoSn[s_ucAwtoSnI + 3] == 0xFF))
        {
            break;
        }
    }
    for(s_ucAwtoSnJ = 5; (s_ucAwtoSnI <= 108) && (s_ucAwtoSnJ < 18) && (s_pucAwtoSn[s_ucAwtoSnI + s_ucAwtoSnJ] != 0x0A); s_ucAwtoSnJ++)
    {
        AwtoPutChar(s_pucAwtoSn[s_ucAwtoSnI + s_ucAwtoSnJ]);
    }
    AwtoTextLine(0, AWTO_T_STYLE_ONACC);
    AwtoConTitle(1);
}

// The console: 0 close, AWTO_CON_MAIN / AWTO_CON_GPIO open that page (another page open: drawn anew), 2 toggle the main page.
void AwtoDiagConsole(BYTE ucOn)
{
    if(g_ucAwtoConStep != 0)                    // a stepped boot open is under way: this call takes over (it redraws everything itself)
    {
        g_ucAwtoConStep = 0;
        d_s_ucConOpen = (ucOn == AWTO_CON_MAIN) ? 0 : AWTO_CON_MAIN;     // open again from scratch / close what is half open
    }
    if(ucOn == 2)
    {
        ucOn = (d_s_ucConOpen == 0) ? AWTO_CON_MAIN : 0;
    }
    if(ucOn == d_s_ucConOpen)
    {
        return;
    }
    isr_g_stAwtoDiag.ucHold &= ~AWTO_HOLD_POPUP;       // before the disable: a hold blocks it
    if(ucOn != 0)
    {
        osd_tc_b_keep(g_ucAwtoMapB);            // a redraw / page change keeps the map B card (#357)
        menu_close();
        OsdDispDisableOsd();
        AWTO_PSTG(AWTO_PSTG_CON_OFF);
        d_s_ucConOpen = ucOn;
        isr_g_stAwtoDiag.ucHold |= AWTO_HOLD_POPUP;
        AwtoGpioConSet(ucOn);
        AwtoKeyConSet(ucOn == AWTO_CON_GPIO);   // key test / debug / watchdog panels: GPIO page only (main page = terminal)
        AwtoTextOpen(AWTO_CON_COLS, AWTO_CON_ROWS, AWTO_VIEW_ROWS, 1);
        AWTO_PSTG(AWTO_PSTG_CON_OPEN);
        s_ucConFirst = 0;
        AwtoConTitleBar();
        AWTO_PSTG(AWTO_PSTG_CON_TITLE);
        if(ucOn == AWTO_CON_GPIO)
        {
            AwtoOsdGpioLines();
            g_stAwtoKey.ucDrawn = 0;
            AwtoOsdKeyLines();
            s_ucDbgAll = 1;
            AwtoOsdDebugLines(); AwtoOsdWdtLines();     // #131 watchdog panel
        }
        AwtoConLogInit();
        AWTO_PSTG(AWTO_PSTG_CON_LOG);
        s_ucConRedraw = 0;                      // after the backfill: AwtoConLogInit caps a map-full redraw
        UserCommonInterfacePanelPowerTick();
        AWTO_PSTG(AWTO_PSTG_CON_PNL);
        AwtoTextShow();
        osd_tc_b_keep(0);
        AWTO_PSTG(AWTO_PSTG_CON_SHOW);
    }
    else
    {
        d_s_ucConOpen = 0;
        s_ucConRedraw = 0;
        AwtoGpioConSet(0);
        AwtoKeyConSet(0);
        osd_tc_close();
    }
}

// Boot / wake open, one bounded step per main-loop pass (#311): the synchronous open is ~270 ms in one pass and held INITIAL -> SEARCH.
// Main page only. AwtoDiagConsole / AwtoConStepAbort cancel it; nothing is shown before the last step.
__xdata BYTE g_ucAwtoConStep;                   // 0 idle, else the next step (1 .. AWTO_CON_STEPS)
#ifndef AWTO_CON_INIT_STEPS
#define AWTO_CON_INIT_STEPS 0                   // steps run inside AwtoBootConsole (#311: 4 = console done ~0.6 s but ACTIVE +200 ms); 0 = one step per pass
#endif
static __xdata WORD s_usConStepMs;              // AwtoMs() at the start, for the 'console open done' line
static __xdata BYTE s_ucCardPend;               // a card asked while the stepped open runs: message + 1, shown when it is done (#357)
#define AWTO_CON_STEP_BEGIN()   { isr_g_stAwtoDiag.ucHold |= AWTO_HOLD_POPUP; s_usConStepMs = (WORD)AwtoMs(); g_ucAwtoConStep = 1; }   // from now nothing disables the OSD under the open

void AwtoConStepRun(void)
{
    BYTE ucS = g_ucAwtoConStep;

    if((ucS > 3) && ((g_ucOsdWidth != AWTO_CON_COLS) || (g_ucOsdHeight != AWTO_CON_ROWS + 1)))
    {
        ucS = 1;                                // another screen replaced the map: start over
    }
    g_ucAwtoConStep = ucS + 1;
    if(ucS == 1)
    {
        menu_close();
        AwtoSaverTaken();                       // the hold blocks OsdDispDisableOsd: the console ends a boot splash itself (its stop closed the OSD at ACTIVE, #357)
        OsdDispDisableOsd();
        AWTO_PSTG(AWTO_PSTG_CON_OFF);
    }
    else if(ucS == 2)
    {
        AwtoTextOpenInit(AWTO_CON_COLS);
        g_ucAwtoMapBAsk = 1;
        osd_tc_open_part(0, AWTO_CON_COLS, AWTO_CON_ROWS + 1, AwtoDiagFont(AWTO_CON_FONT));
    }
    else if(ucS == 3)
    {
        osd_tc_open_part(1, 0, 0, 0);
        AwtoTextDiagPal();
    }
    else if(ucS == 4)
    {
        osd_tc_open_part(2, 0, 0, AwtoDiagFont(AWTO_CON_FONT));
        osd_tc_viewport(AWTO_VIEW_ROWS + 1);
        AWTO_PSTG(AWTO_PSTG_CON_VIEW);
    }
    else if(ucS == 5)
    {
        AwtoTextWinFrame(AWTO_CON_COLS, AWTO_VIEW_ROWS + 1);
    }
    else if(ucS == 6)
    {
        AwtoTextWinSurf(AWTO_CON_COLS, AWTO_VIEW_ROWS + 1);
    }
    else if(ucS == 7)
    {
        AwtoTextWinTitle(AWTO_CON_COLS);
    }
    else if(ucS == 8)
    {
        AwtoTextWinPlace();
    }
    else if(ucS == 9)
    {
        d_s_ucConOpen = AWTO_CON_MAIN;
        AwtoGpioConSet(AWTO_CON_MAIN);
        AwtoKeyConSet(0);
        s_ucConFirst = 0;
        AwtoConTitleBar();
        AwtoConLogInit();                       // the ring backfills; lines after this are drawn by AwtoConLogSync
        s_ucConRedraw = 0;
        AWTO_PSTG(AWTO_PSTG_CON_LOG);
    }
    else
    {
        AwtoTextShow();
        osd_tc_b_keep(0);                       // a kept map B card on again (#357)
        g_ucAwtoConStep = 0;
        AwtoSyncPush(AWTO_SYNC_EV_CONSOLE, 1, (WORD)AwtoMs() - s_usConStepMs);
        AWTO_PSTG(AWTO_PSTG_CON_SHOW);
        if(s_ucCardPend != 0)                   // a card asked meanwhile: now, in map B (its on-screen time starts now)
        {
            OsdDispOsdMessage((EnumOSDDispMsg)(s_ucCardPend - 1));
            s_ucCardPend = 0;
        }
    }
}

// Limit probe / generic console (test cmd 0x45 open, 0x46 close, 0x80 + n lines, 0xC0 + n columns = 4 * n, 0x47 / 0x48 hardware scroll
// step / reset): cols x lines numbered rows in the font chosen with cmd 0x60 + font. Rows go straight to the cell map (osd_tc_cells).
static __xdata BYTE s_ucAwtoProbeOpen;
static __xdata BYTE s_ucAwtoScroll;
static __xdata BYTE s_ucAwtoConCols;
static __xdata BYTE s_ucAwtoConRows;

static void AwtoConRow(BYTE ucR, BYTE ucCols, BYTE ucStyle)
{
    BYTE ucC, ucI;

    for(ucC = 0; ucC < ucCols; ucC++)
    {
        if(ucC == 0) ucI = ' ';
        else if(ucC == 1) ucI = '0' + (ucR / 10) % 10;
        else if(ucC == 2) ucI = '0' + ucR % 10;
        else if(ucC == 3) ucI = ' ';
        else
        {
            ucI = (ucR + ucC) % 36;
            ucI = (ucI < 10) ? ('0' + ucI) : ('A' + ucI - 10);
        }
        s_pcAwtoRow[ucC] = osd_font_glyph(ucI);
    }
    osd_tc_cells(ucR, 0, (BYTE __xdata *)s_pcAwtoRow, ucCols, ucStyle);
}

void AwtoProbeSet(BYTE ucLines)
{
    BYTE ucR;
    BYTE ucCols = (g_ucAwtoProbeCols != 0) ? g_ucAwtoProbeCols : 36;

    if(ucCols > AWTO_T_MAXCOLS) ucCols = AWTO_T_MAXCOLS;

    if(ucLines == 0)
    {
        if(s_ucAwtoProbeOpen != 0)
        {
            s_ucAwtoProbeOpen = 0;
            isr_g_stAwtoDiag.ucHold &= ~AWTO_HOLD_POPUP;
            osd_tc_close();
        }
        return;
    }
    menu_close();
    AwtoKeyTestSet(0);
    AwtoGpioTestSet(0);
    OsdDispDisableOsd();
    s_ucAwtoProbeOpen = 1;
    s_ucAwtoScroll = 0;
    s_ucAwtoConCols = ucCols;
    s_ucAwtoConRows = ucLines + 1;
    isr_g_stAwtoDiag.ucHold |= AWTO_HOLD_POPUP;
    AwtoTextOpen(ucCols, ucLines, 0, 1);
    for(ucR = 0; ucR < ucLines; ucR++)
    {
        AwtoConRow(ucR, ucCols, (ucR == 0) ? AWTO_T_STYLE_ONACC : AWTO_T_STYLE_TEXT);
    }
    AwtoTextShow();
}

// Hardware roll-up experiment (regdb 0x3A18 bit7 special enable, bit6 = 0 roll-up; 0x3A19 row base 0, 0x3A1B/0x3A1C font select base 0):
// start the displayed map one row further down per step.
void AwtoProbeScroll(BYTE ucReset)
{
    if(s_ucAwtoProbeOpen == 0) return;
    s_ucAwtoScroll = (ucReset != 0) ? 0 : (s_ucAwtoScroll + 1);
    AwtoOsdRoll(1);
    ScalerSetByte(AWTO_R_FRAME_CTRL_19, s_ucAwtoScroll);
    ScalerSetBit(AWTO_R_FRAME_CTRL_1B, (BYTE)~AWTO_F_FRAME_CTRL_1B_FS_BASE0, (BYTE)(((g_usFontSelectStart + (WORD)s_ucAwtoScroll * s_ucAwtoConCols) >> 8) << 4));
    ScalerSetByte(AWTO_R_FRAME_CTRL_1C, (BYTE)(g_usFontSelectStart + (WORD)s_ucAwtoScroll * s_ucAwtoConCols));
}
#else
void AwtoOsdOfsInit(void)
{
    isr_g_stAwtoDiag.ucOsdOfsState = offsetof(StructOsdInfo, usOsdState);
    isr_g_stAwtoDiag.ucOsdOfsEvent = offsetof(StructOsdInfo, ucOsdEventMsg);
    isr_g_stAwtoDiag.ucOsdOfsKey = offsetof(StructOsdInfo, ucOsdKeyMessage);
}

void AwtoOsdDebugLines(void)
{
}

void AwtoDiagConsole(BYTE ucOn)
{
    (void)ucOn;
}

void AwtoProbeSet(BYTE ucLines)
{
    (void)ucLines;
}

void AwtoProbeScroll(BYTE ucReset)
{
    (void)ucReset;
}
#endif

//---- user-facing screens: SDK timers and OSD states drive them as before; only the drawing is ours ----
// - Message cards (#124): OsdDispOsdMessage (the SDK body is removed by keil2sdcc), incl. the ACTIVE input-info card.
// - Source selector (#134): one row per board port + Auto. Backlight bar (#132): UP / DOWN with a picture.
#if(!defined(_AWTO_NEW_SETTINGS))
#error "console.c draws on the awto text layer (_AWTO_NEW_SETTINGS)"
#endif

// Board ports from the PCB config (type = port << 4 | kind). ui_port_state (fw/settings/settings_glue.c) knows D1..D3 only.
#if((_D0_INPUT_PORT_TYPE != _D0_NO_PORT) || (_D4_INPUT_PORT_TYPE != _D4_NO_PORT) || (_D5_INPUT_PORT_TYPE != _D5_NO_PORT) || (_D6_INPUT_PORT_TYPE != _D6_NO_PORT))
#error "source selector: ui_port_state covers D1..D3 only"
#endif
#if((_D1_INPUT_PORT_TYPE == _D1_NO_PORT) || (_D2_INPUT_PORT_TYPE == _D2_NO_PORT) || (_D3_INPUT_PORT_TYPE == _D3_NO_PORT))
#error "source selector: rows are D2 D3 D1 (AWTO_SRC_ROW_OF)"
#endif
extern BYTE ui_port_state(BYTE ucI);
// Selector rows: Auto, HDMI-1 (D2), HDMI-2 (D3), DP-1 (D1): the old SDK order (Dan 2026-12-08, #137 q1)
static const __code BYTE tAwtoSrcType[] = {_D2_INPUT_PORT_TYPE, _D3_INPUT_PORT_TYPE, _D1_INPUT_PORT_TYPE};
#define AWTO_SRC_PORTS      ((BYTE)sizeof(tAwtoSrcType))
#define AWTO_SRC_ROW_OF(k)  (((k) == 0) ? AWTO_SRC_PORTS : (k))   // port index k (0 = D1) -> selector row, as tAwtoSrcType
#define AWTO_CARD_COLS      28                  // text cells per card row
#define AWTO_CARD_ROW0      2                   // first body row: title, one blank row, then the body
#define AWTO_SRC_STATE_COL  15                  // selector: port state column
#define AWTO_SRC_ROW0       AWTO_CARD_ROW0
#define AWTO_INFO_VAL_COL   13                  // info card: value column
#define AWTO_INFO_MARK      '>'                 // port row cell 1: the input on screen (Dan 2026-12-09, #357)
#define AWTO_INFO_ICON_COL  2                   // port row: icon cells 2..3; the input on screen in text ink, the others dim
#define AWTO_INFO_NAME_COL  4                   // port row: name column, right after the icon (its tile has a 1..3 px right margin)
#define AWTO_INFO_NAME_W    19                  // widest port name: "DisplayPort 1 (DP1)" (AwtoPortNameFull)
#define AWTO_INFO_PST_COL   (AWTO_INFO_NAME_COL + AWTO_INFO_NAME_W + 1)     // port row: state column, one blank after the name
#define AWTO_INFO_PST_W     9                   // widest port state: "no signal"
#define AWTO_INFO_COLS      (AWTO_INFO_PST_COL + AWTO_INFO_PST_W + 1)       // + the frame cell (scripts/osd_fit.py checks every row)
#define AWTO_INFO_ROWS_ACT  9                   // info card, ACTIVE: input, resolution, refresh, pixel clock, colour, link, found by, sync time, firmware
#define AWTO_INFO_ROWS_IDLE 3                   // not ACTIVE: input, status, firmware
#define AWTO_INFO_ROWS_PORTS 3                 // + one row per board port, the input on screen marked (Dan 2026-12-09, #357)
#define AWTO_MSG_ROWS       (AWTO_CARD_ROW0 + 3)                    // message card: message, second line, pad row
static_assert((AWTO_INFO_COLS <= AWTO_MAPB_COLS) && (AWTO_CARD_COLS <= AWTO_MAPB_COLS));      // every map B card fits its room (#357)
static_assert(AWTO_INFO_ROWS_PORTS == AWTO_SRC_PORTS);
static_assert((AWTO_CARD_ROW0 + AWTO_INFO_ROWS_ACT + AWTO_INFO_ROWS_PORTS + 1 <= AWTO_MAPB_ROWS) && (AWTO_MSG_ROWS <= AWTO_MAPB_ROWS));
#define AWTO_WIN_FRAME      0                   // window ids as the awto menu (awto-rtdfw ui.c)
#define AWTO_WIN_INSET      1
#define AWTO_WIN_TITLE      2
#define AWTO_WIN_HL         5
#define AWTO_T_STYLE_DIM    1
#define AWTO_BAR_SURFACE    0                   // osd_tc_bar colours = awto-rtdfw osd.h AWTO_BAR_SURFACE / AWTO_BAR_ACCENT
#define AWTO_BAR_ACCENT     1

// Fixed texts: one table, read only by AwtoCardTxt (a constant read through a pointer sits in its reader's bank, awto-sdcc#39).
#define AWTO_CT_INPUT       0
#define AWTO_CT_AUTO        1
#define AWTO_CT_DP          2
#define AWTO_CT_HDMI        3
#define AWTO_CT_PORT        4
#define AWTO_CT_STATE       5                   // + ui_port_state: no cable, no signal, ready, ACTIVE
#define AWTO_UPS_DISABLED   4                   // ui_port_state: off by setting (awto-rtdfw ui.h UPS_DISABLED)
#define AWTO_CT_AWTO        9
#define AWTO_CT_NOSIGNAL    10
#define AWTO_CT_NOCABLE     11
#define AWTO_CT_NOSUPPORT   12
#define AWTO_CT_AUTOADJ     13
#define AWTO_CT_AUTOCOL     14
#define AWTO_CT_DDCCI       15
#define AWTO_CT_PSAVE       16
#define AWTO_CT_PANEL       17
#define AWTO_CT_ON          18                  // + 1 = Off
#define AWTO_CT_INFO        20
#define AWTO_CT_RES         21
#define AWTO_CT_REFRESH     22
#define AWTO_CT_FREE23      23                  // empty slot (was H frequency, Dan 2026-12-09)
#define AWTO_CT_PCLK        24
#define AWTO_CT_FREE25      25                  // empty slot (was HDCP, Dan 2026-12-09)
#define AWTO_CT_LINK        26                  // every input: DP lanes + rate, HDMI version / TMDS ratio / scrambling
#define AWTO_CT_FREE27      27                  // empty slot: text ids are logged (ED lines), later ids keep their numbers
#define AWTO_CT_STATUS      28
#define AWTO_CT_HZ          29                  // + 2 MHz (+ 1 kHz, 32 off, 33 sink, 34 repeater: empty slots since 2026-12-09)
#define AWTO_CT_LANES       35
#define AWTO_CT_RBR         36                  // + 1 HBR, + 2 HBR2
#define AWTO_CT_STAGE       39                  // + AWTO_SYNC_ST_* (#139)
#define AWTO_CT_HBR3        53
#define AWTO_CT_SYNCLOG     54
#define AWTO_CT_NOLINK      55
#define AWTO_CT_TMDS        56
#define AWTO_CT_SAVING      57
#define AWTO_CT_BACKLIGHT   58
#define AWTO_CT_DISABLED    59                  // selector state of a port off by setting (#81; ui_port_state 4)
#define AWTO_CT_RESET       60                  // key-hold reset card (#132 item 7): title, then "in " N " s"
#define AWTO_CT_IN          61                  // + 1 = " s"
#define AWTO_CT_FOUND       63                  // info card "Found by" row
#define AWTO_CT_WHY         (AWTO_CT_FOUND + 1) // + AWTO_SEL_WHY_*
#define AWTO_CT_TRAINED     (AWTO_CT_WHY + AWTO_SEL_WHYS)   // selector, idle DP: DPCD 100h / 101h of the last training (#141 q8)
#define AWTO_CT_COND        (AWTO_CT_TRAINED + 1)
#if(_FREEZE_SUPPORT == _ON)
#define AWTO_CT_FREEZE_OFF  AWTO_CT_COND        // _OSD_DISP_DISABLE_FREEZE_MSG: the picture was released from freeze
#define AWTO_CT_NO_MULTISTREAM    (AWTO_CT_COND + 1)
#else
#define AWTO_CT_NO_MULTISTREAM    AWTO_CT_COND        // _OSD_DISP_MST_WARNING_MSG
#endif
#if((_FREEZE_SUPPORT == _ON) && (_DP_MST_SUPPORT == _ON))     // both first: scripts/osd_fit.py reads the first #define (all #if texts counted)
#define AWTO_CT_COND_N      2
#elif((_FREEZE_SUPPORT == _ON) || (_DP_MST_SUPPORT == _ON))
#define AWTO_CT_COND_N      1
#else
#define AWTO_CT_COND_N      0
#endif
#define AWTO_CT_COLOUR      (AWTO_CT_COND + AWTO_CT_COND_N)     // info card rows added 2026-12-09 (#357), after every earlier id
#define AWTO_CT_SYNCT       (AWTO_CT_COLOUR + 1)
#define AWTO_CT_FW          (AWTO_CT_COLOUR + 2)
#define AWTO_CT_CSPACE      (AWTO_CT_COLOUR + 3)                // + EnumColorSpace (Global.h): RGB, YCbCr 4:2:2 / 4:4:4 / 4:2:0, YPbPr, Y only, RAW
#define AWTO_CT_CSPACES     7
#define AWTO_CT_DPFULL      (AWTO_CT_CSPACE + AWTO_CT_CSPACES)  // info card port names (#357 2026-12-09): "DisplayPort ", + 1 "DP"
#define AWTO_CT_HDMIFULL    (AWTO_CT_DPFULL + 2)                // "HDMI ", + 1 "HDMI"
static const __code char tAwtoCardS[] =
    "Input\0Auto select\0DP-1\0HDMI-\0Input D\0no cable\0no signal\0ready\0ACTIVE\0"
    "AWTO\0No signal\0No cable\0Not supported\0Auto adjust\0Auto colour\0DDC/CI on \0Power saving\0Panel uniformity\0On\0Off\0"
    "Information\0Resolution\0Refresh\0\0Pixel clock\0\0Link\0\0Status\0"
    " Hz\0\0 MHz\0\0\0\0 lanes \0RBR\0HBR\0HBR2\0"
    "idle\0search\0scan\0stable\0measure\0timing ok\0display set\0active\0no signal\0no support\0sleep\0off\0fast path\0init\0"
    "HBR3\0Sync log\0no link\0TMDS \0Saving to memory\0Backlight\0disabled\0RESET TO DEFAULTS\0in \0 s\0"
    "Found by\0Fixed, stored\0Auto, previous\0Auto, other\0Other scan\0Input selector\0KVM / menu\0Fast switch\0Fast wake\0"
    "last trained\0"
#if(_FREEZE_SUPPORT == _ON)
    "Freeze off\0"
#endif
#if(_DP_MST_SUPPORT == _ON)
    "MST not supported\0"
#endif
    "Colour\0Sync time\0Firmware\0RGB\0YCbCr 4:2:2\0YCbCr 4:4:4\0YCbCr 4:2:0\0YPbPr\0Y only\0RAW\0"
    "DisplayPort \0DP\0HDMI \0HDMI\0"
    ;

static void AwtoCardTxt(BYTE ucI)               // appends text ucI to the composed row (AwtoPut*)
{
    const __code char *pc = tAwtoCardS;

    while(ucI != 0)
    {
        if(*pc++ == 0)
        {
            ucI--;
        }
    }
    while(*pc != 0)
    {
        AwtoPutChar(*pc++);
    }
}

// Card frame in the awto menu look (blue frame + title bar on white, the menu font), top right, title drawn; the OSD stays off.
static __xdata WORD s_usCardOpenMs;            // (WORD)AwtoMs() at the last card open: the timeout close line's on-screen ms
__xdata BYTE g_ucAwtoCardUp;                    // a card is on screen (cleared by OsdDispDisableOsd)

// Map B (#357): with the console open a message card goes to font B beside it (console font + palette, opaque cells); the selector
// (AWTO_CT_INPUT) is a menu and keeps the A path. s_bCardB: set by the caller, ends at AwtoCardShow.
static __xdata _Bool s_bCardB;
static __xdata WORD s_usCardBLimMs;           // map B card on-screen ms (0 = until replaced): the console's hold cancels the SDK OSD_DISABLE timer

static bit AwtoCardOnCon(void)                  // the console keeps the screen and its map has the map B room
{
    return (d_s_ucConOpen != 0) && (AwtoConLost() == 0) && (g_ucAwtoMapBHas != 0);
}

static void AwtoCardOpenW(BYTE ucCols, BYTE ucLines, BYTE ucTitle)
{
    WORD usW, usH;

    s_usCardOpenMs = (WORD)AwtoMs();
    s_ucAwtoCut = 0;
    s_ucFitMode = AWTO_FIT_FRAME;

    if(s_bCardB != 0)
    {
        osd_tc_b_open(ucCols, ucLines);
        osd_tc_place_top_right(AWTO_POPUP_MARGIN_X_PX, AWTO_POPUP_MARGIN_Y_PX, GET_OSD_DOUBLE_SIZE());
    }
    else
    {
        g_ucAwtoCardUp = 1;
        osd_tc_open(ucCols, ucLines, ui_font_selected());
        usW = (WORD)ucCols * osd_cw;
        usH = (WORD)ucLines * osd_rh;
        osd_tc_bar(AWTO_WIN_FRAME, 0, 0, usW - 1, usH - 1, 1);
        osd_tc_bar(AWTO_WIN_INSET, 2, 2, usW - 3, usH - 3, 0);
        osd_tc_bar(AWTO_WIN_TITLE, 2, 2, usW - 3, osd_rh - 1, 1);
        osd_tc_place_top_right(AWTO_POPUP_MARGIN_X_PX, AWTO_POPUP_MARGIN_Y_PX, GET_OSD_NVRAM_DOUBLE_SIZE());
    }
    s_ucPanelRow = 0;
    s_ucPanelCol = 0;
    s_ucAwtoCols = ucCols;
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
    AwtoCardTxt(ucTitle);
    AwtoTextLine(0, AWTO_T_STYLE_ONACC);
    if(ucTitle != AWTO_CT_AWTO)
    {
        AwtoSyncPush(AWTO_SYNC_EV_CARD, ucTitle, 0);     // #266: one line per open; the AWTO card logs its message text id
    }
}

static void AwtoCardOpen(BYTE ucLines, BYTE ucTitle)
{
    AwtoCardOpenW(AWTO_CARD_COLS, ucLines, ucTitle);
}

// OSD_DISABLE timer, no menu open: a card's on-screen time ran out (#266: one line per close), then the OSD goes
void AwtoCardTimeout(void)
{
    if(g_ucAwtoMapB != 0)
    {
        if((isr_g_stAwtoDiag.ucHold & AWTO_HOLD_INFO) == 0)
        {
            osd_tc_b_off(AWTO_CARD_MAPB_TIMEOUT);   // the map B card goes, the console stays (#357)
        }
        return;
    }
    if((GET_OSD_STATE() == _MENU_NONE) && (g_ucAwtoCardUp != 0) && (AwtoHoldBlocksDisable() == _FALSE))
    {
        AwtoSyncPush(AWTO_SYNC_EV_CARD, AWTO_CARD_CLOSE_TIMEOUT, (WORD)((WORD)AwtoMs() - s_usCardOpenMs));
    }
    OsdDispDisableOsd();
}

// Held info card (#28, test cmd 0x72) released by a front key or 0x27: the card goes (map B: the console stays)
void AwtoInfoRelease(void)
{
    isr_g_stAwtoDiag.ucHold &= ~AWTO_HOLD_INFO;
    if(g_ucAwtoMapB != 0)
    {
        osd_tc_b_off(AWTO_CARD_MAPB_GONE);
        return;
    }
    OsdDispDisableOsd();                        // still blocked if another hold is set
}

static void AwtoCardShow(void)
{
    if(s_bCardB != 0)
    {
        s_bCardB = 0;
        osd_tc_b_show();                        // font B on; the console's OSD is not disabled / enabled
        AwtoSyncPush(AWTO_SYNC_EV_CARD, AWTO_CARD_MAPB_OPEN, 0);
        return;
    }
    OsdFuncEnableOsd();                         // not osd_tc_show: that would flag the awto menu as open; no DEN_STOP: appearing mid-frame is one part frame (#436)
}

static void AwtoCardCentre(BYTE ucLine, BYTE ucStyle)   // the composed text, centred on the row
{
    BYTE ucN = d_s_ucAwtoLen - 1;
    BYTE ucShift = (ucN < AWTO_CARD_COLS - 1) ? ((AWTO_CARD_COLS - ucN) / 2 - 1) : 0;
    BYTE ucI;

    for(ucI = ucN; ucI != 0; ucI--)
    {
        s_pcAwtoRow[ucI + ucShift] = s_pcAwtoRow[ucI];
    }
    for(ucI = 1; ucI <= ucShift; ucI++)
    {
        s_pcAwtoRow[ucI] = ' ';
    }
    d_s_ucAwtoLen = ucN + 1 + ucShift;
    AwtoTextLine(ucLine, ucStyle);
}

//---- source selector (#134) ----
static BYTE AwtoSrcPort(BYTE ucI)               // selector row 1..n -> input port
{
    return tAwtoSrcType[ucI - 1] >> 4;
}

static BYTE AwtoSrcItem(BYTE ucPort)            // input port -> OSD input item (_OSD_INPUT_D*)
{
    return ucPort - _D0_INPUT_PORT + _OSD_INPUT_D0;
}

static BYTE AwtoSrcItemPort(BYTE ucItem)        // OSD input item -> port byte of the ring line (0xFF = Auto)
{
    return (ucItem == _OSD_INPUT_AUTO) ? 0xFF : (ucItem - _OSD_INPUT_D0 + _D0_INPUT_PORT);
}

static void AwtoSrcRing(BYTE ucEv, BYTE ucItem)  // one ring line per selector outcome (#132): AWTO_SEL_EV_*
{
    AwtoSyncPush(AWTO_SYNC_EV_SEL, ucEv, AwtoSrcItemPort(ucItem));
}

static BYTE AwtoSrcSel(void)                    // OSD input item -> selector row (0 = Auto)
{
    BYTE ucI;

    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if(AwtoSrcItem(AwtoSrcPort(ucI)) == GET_OSD_INPUT_PORT_OSD_ITEM())
        {
            return ucI;
        }
    }
    return 0;
}

static void AwtoPortName(BYTE ucPort)          // "DP-1", "HDMI-n" (n-th HDMI port of the board), else "Input Dn" (Dan, 2026-11-12)
{
    BYTE ucI, ucHdmi = 0;

    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if((tAwtoSrcType[ucI - 1] & 0x0F) == _PORT_HDMI)
        {
            ucHdmi++;
        }
        if(AwtoSrcPort(ucI) == ucPort)
        {
            if((tAwtoSrcType[ucI - 1] & 0x0F) == _PORT_DP)
            {
                AwtoCardTxt(AWTO_CT_DP);
                return;
            }
            if((tAwtoSrcType[ucI - 1] & 0x0F) == _PORT_HDMI)
            {
                AwtoCardTxt(AWTO_CT_HDMI);
                AwtoPutNum(ucHdmi, 1);
                return;
            }
            break;
        }
    }
    AwtoCardTxt(AWTO_CT_PORT);
    AwtoPutNum(ucPort - _D0_INPUT_PORT, 1);
}

// Info card (Dan 2026-12-09, #357): "DisplayPort n (DPn)", "HDMI n (HDMIn)" (n-th of its type on the board), else "Input Dn"
static void AwtoPortNameFull(BYTE ucPort)
{
    BYTE ucI, ucT, ucN, ucDp = 0, ucHdmi = 0;

    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        ucT = tAwtoSrcType[ucI - 1] & 0x0F;
        ucDp += (ucT == _PORT_DP) ? 1 : 0;
        ucHdmi += (ucT == _PORT_HDMI) ? 1 : 0;
        if((AwtoSrcPort(ucI) == ucPort) && ((ucT == _PORT_DP) || (ucT == _PORT_HDMI)))
        {
            ucN = (ucT == _PORT_DP) ? ucDp : ucHdmi;
            AwtoCardTxt((ucT == _PORT_DP) ? AWTO_CT_DPFULL : AWTO_CT_HDMIFULL);
            AwtoPutNum(ucN, 1);
            AwtoPutStr(" (");
            AwtoCardTxt((ucT == _PORT_DP) ? AWTO_CT_DPFULL + 1 : AWTO_CT_HDMIFULL + 1);
            AwtoPutNum(ucN, 1);
            AwtoPutChar(')');
            return;
        }
    }
    AwtoPortName(ucPort);
}

static bit AwtoPortIsDp(BYTE ucPort)
{
    BYTE ucI;

    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if(AwtoSrcPort(ucI) == ucPort)
        {
            return ((tAwtoSrcType[ucI - 1] & 0x0F) == _PORT_DP);
        }
    }
    return 0;
}

static void AwtoSrcSet(BYTE ucI)
{
    SET_OSD_INPUT_PORT_OSD_ITEM((ucI == 0) ? _OSD_INPUT_AUTO : AwtoSrcItem(AwtoSrcPort(ucI)));
}

//---- #139 per-port live status + sync log pane ----
// Layout (AWTO_SRC_COLS wide): Auto; per port 3 lines: name + state, signals (fw/awto/portsig.tsv), stage + rate; the log.
#define AWTO_SRC_COLS       46
#define AWTO_SRC_STAGE_COL  3                   // line 3: sync stage
#define AWTO_SRC_RATE_COL   15                  // line 3: rate (timing / TMDS clock / DP link)
#define AWTO_SRC_RATE_W     (AWTO_SRC_COLS - AWTO_SRC_RATE_COL - 1)
#define AWTO_SRC_LOGN       8                   // log pane lines
#define AWTO_SRC_PROW(i)    (AWTO_SRC_ROW0 + 1 + ((i) - 1) * 3)   // port item i (1..n): first line
#define AWTO_SRC_LOGHDR     (AWTO_SRC_PROW(AWTO_SRC_PORTS) + 4)
#define AWTO_SRC_LINES      (AWTO_SRC_LOGHDR + 1 + AWTO_SRC_LOGN + 1)     // + pad row (the frame covers the last 2 px)
#define AWTO_PS_SRC_IN      0
#define AWTO_PS_SRC_CNT     1
#define AWTO_PS_SRC_XREG    2
#define AWTO_PS_SRC_CABLE   3
#define AWTO_PS_SRC_DDC     4
#define AWTO_PS_SRC_TMDS    5

// GENERATED-BEGIN awto_port_sigs
#define AWTO_PS_N 16
static const __code BYTE tAwtoPsPort[16] = {
    0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2};
static const __code BYTE tAwtoPsSrc[16] = {
    3, 0, 0, 0, 1, 4, 3, 0, 0, 5, 4, 3, 0, 0, 5, 4};
static const __code WORD tAwtoPsA[16] = {0x0000, 0x0019, 0x001D, 0x001E, 0x0000, 0x0000, 0x0000, 0x001B, 0x0018, 0x0071, 0x0000, 0x0000, 0x001A, 0x0017, 0x0072, 0x0000};
static const __code BYTE tAwtoPsB[16] = {
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00};
static const __code BYTE tAwtoPsCol[16] = {
    6, 11, 16, 21, 27, 36, 6, 13, 18, 24, 29, 6, 13, 18, 24, 29};
static const __code BYTE tAwtoPsLblCol[16] = {
    3, 8, 13, 18, 23, 33, 3, 8, 15, 20, 26, 3, 8, 15, 20, 26};
static const __code char tAwtoPsLblS[] = "cbl\0" "hpd\0" "p15\0" "p16\0" "p17\0" "ddc\0" "cbl\0" "cable\0" "hpd\0" "tmds\0" "ddc\0" "cbl\0" "cable\0" "hpd\0" "tmds\0" "ddc\0" "";
static const __code BYTE tAwtoPsLblOff[16] = {
    0, 4, 8, 12, 16, 20, 24, 28, 34, 38, 43, 47, 51, 57, 61, 66};
static void AwtoPsLbl(BYTE ucRow)                  // signal label (one table + its reader, awto-sdcc#39)
{
    const __code char *pc = &tAwtoPsLblS[tAwtoPsLblOff[ucRow]];

    while(*pc != 0)
    {
        AwtoPutChar(*pc++);
    }
}
// GENERATED-END awto_port_sigs

// GENERATED-BEGIN awto_sync_text
#pragma place group(console_11)                  // text tables + reader: one bank, off the full bank 8 (movc reads the running bank)
static const __code BYTE tAwtoSyncFmt[633] = {
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0B, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0B,
    0x0C, 0x0B, 0x0C, 0x0C, 0x00, 0x0C, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0B, 0x0B, 0x00, 0x0C, 0x0C, 0x00, 0x0A, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x0C, 0x0B, 0x10, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B, 0x00, 0x16, 0x16, 0x16, 0x16, 0x16, 0x16, 0x16,
    0x16, 0x0C, 0x0C, 0x8D, 0x0E, 0x0C, 0x0C, 0x0F, 0x00, 0x01, 0x01, 0x01, 0x01, 0x14, 0x14, 0x14,
    0x14, 0x14, 0x14, 0x14, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B, 0x13, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B,
    0x0B, 0x00, 0x00, 0x0B, 0x0B, 0x13, 0x0B, 0x0B, 0x0B, 0x13, 0x13, 0x0B, 0x0B, 0x0B, 0x0B, 0x0B,
    0x09, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x11, 0x12, 0x15, 0x15,
    0x15, 0x15, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x09, 0x00, 0x80, 0x80, 0x80, 0x83, 0x87,
    0x88, 0x80, 0x82, 0x85, 0x86, 0x0B, 0x0D, 0x00, 0x80, 0x80, 0x80, 0x23, 0x0C, 0x24, 0x23, 0x01,
    0x01, 0x01, 0x01, 0x01, 0x0C, 0x00, 0x17, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D,
    0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0D, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x00, 0x00, 0x00, 0x00,
    0x0C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x80, 0x80, 0x83, 0x80, 0x80, 0x80, 0x8B, 0x01, 0x01,
    0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x0D, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x01, 0x01,
    0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x0D, 0x0C, 0x0C, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C,
    0x0C, 0x24, 0x24, 0x0C, 0x0C, 0x24, 0x0C, 0x0D, 0x26, 0x26, 0x26, 0x13, 0x26, 0x26, 0x26, 0x0D,
    0x0D, 0x0D, 0x0C, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x00, 0x00, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x00, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x02, 0x02, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x01, 0x01, 0x01, 0x1B,
    0x1B, 0x1B, 0x1B, 0x1B, 0x1B, 0x0B, 0x0B, 0x0B, 0x0B, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A,
    0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A,
    0x1A, 0x1A, 0x1A, 0x00, 0x21, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0C, 0x09, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x0C,
    0x0C, 0x0C, 0x09, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x02, 0x02, 0x02, 0x02, 0x02, 0x02,
    0x02, 0x02, 0x02, 0x1D, 0x1D, 0x1D, 0x13, 0x13, 0x1C, 0x1C, 0x1C, 0x1C, 0x1A, 0x13, 0x25, 0x13,
    0x8B, 0x8B, 0x0D, 0x0C, 0x0D, 0x24, 0x22, 0x22, 0x0D, 0x24, 0x0C, 0x1F, 0x20, 0x1A, 0x1A, 0x1A,
    0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x1A,
    0x1A, 0x1A, 0x1A, 0x1A, 0x1A, 0x0C, 0x0C, 0x0C, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C, 0x0B, 0x00, 0x0B, 0x0B, 0x0C, 0x19, 0x1E, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
#pragma place group(console_11)
static const __code char tAwtoSyncTxtS[] = "flash frame check:header read, \x01" " sector(s) listed\0" "flash frame check:\x01" " page record(s) passed CRC32\0" "flash frame check:\x01" " record(s) read from a later copy or after a re-read\0" "flash frame check:\x01" " record(s) lost in every copy\0" "flash frame check:\x01" " sector(s) match the header CRC32\0" "flash frame check:\x01" " sector(s) differ from the header CRC32\0" "flash frame check took \x01" "\0" "flash frame check refused (1 not frozen, 2 header, 6 no ladder, 11 not one sector, 14 watchdog, 16 writer copy stale, 17 ladder not on 16k+8: wrong range / dither, 18 no flash frame after the arm):\x01" "\0" "flash frame check:\x01" " MCU_DC read(s) repeated after a timeout\0" "flash frame write REFUSED by the address guard: sector index \x01" "\0" "flash frame write:scratch sector erased (held \x01" " non-blank bytes)\0" "flash frame write:\x01" " page(s) programmed\0" "flash frame write:\x01" " page(s) read back different\0" "flash frame write:read-back CRC32 ok, status register \x01" " (0 = block protect off)\0" "flash frame write:read-back CRC32 DIFFERS, status register \x01" "\0" "flash frame write phase took \x01" "\0" "flash frame write stopped (7 guard, 8 lost, 9 erase, 10 verify, 12 status register, 13 time, 15 chip, 16 writer copy stale):\x01" "\0" "flash frame write:erase still busy (WIP) after \x01" "\0" "flash mode:ignored key \x01" " (front key id)\0" "flash mode:power / mode target \x01" " held until the write ends (power << 4 | mode reset)\0" "flash mode on:requests, keys, source / mode changes ignored; power LED toggles per page\0" "flash mode off:\x01" " event(s) ignored\0" "flash mode:power LED on (write ok)\0" "flash mode:power LED slow blink (write error)\0" "flash mode:power LED back to the system state\0" "flash frame write refused:the watchdog counts flash halts (FFEA sf_hlt_wdt_en off)\0" "flash mode:ignored port change \x01" " (port x 256 + cable 1, clock 2, link 4, DDC 8, AUX 16)\0" "flash frame writer copies:\x01" " (bit 0 = A bank 14 ok, bit 1 = B bank 13 ok)\0" "flash frame write before this reset:copy \x01" " (0 A, 1 B) ok\0" "flash frame write before this reset:\x01" " sector(s) written + verified\0" "flash frame write before this reset FAILED (copy << 8 | why):\x01" "\0" "flash frame write:\x01" " sector(s) erased\0" "flash frame armed:run \x01" " (0 image A, 1 image B, 2 scratch A, 3 scratch B, 4 scratch SDK; +128 verify)\0" "flash frame armed:flash-frame mode up after \x01" "\0" "flash frame armed:frame seen in DDR and frozen after \x01" "\0" "flash frame armed:capture back to the SDK memory mode\0" "flash frame write before this reset:run record unreadable (magic \x01" ", check byte wrong), cleared\0" "flash frame armed:no frame ladder at DDR line 0 in time, last probe why \x01" " (6 none, 17 ladder in the wrong range: limited-range / YCbCr host output)\0" "boot:cold power-up (RAM canary gone)\0" "boot:watchdog bite, \x01" "\0" "boot:warm reset (RAM canary kept), no capture (host ISP 0xEE, or a hardware watchdog reset with interrupts off)\0" "boot:watchdog probe reset (test cmd 0x49 / 0x4F)\0" "boot:hardware watchdog reset, no capture (an early warning IRQ came)\0" "boot:main() entered\0" "boot:GPIO set up\0" "boot:MCU set up (M2PLL clock, flash clock, code banks, Timer2 tick)\0" "boot:pin functions set\0" "boot:first main-loop pass\0" "MCU init:crystal clock, watchdog N = \x01" "\0" "Timer2 1ms tick running, \x01" " after the reset\0" "watchdog run-time:\x01" "\0" "NVRAM save start (since the last poke \x01" ")\0" "NVRAM save end (since the last poke \x01" ")\0" "flash erase start (since the last poke \x01" ")\0" "flash erase done (since the last poke \x01" ")\0" "NVRAM page move (since the last poke \x01" ")\0" "NVRAM write outside the gate:a second BriCon / ColorProc item while one waits, written at once by the SDK save\0" "NVRAM flush (gate open): \x01" "\0" "NVRAM write forced at max wait (60s): \x01" "\0" "NVRAM flush (power off / saving entry): \x01" "\0" "NVRAM flush (menu / selector close): \x01" "\0" "NVRAM flush (test cmd 0x3D): \x01" "\0" "NVRAM write outside the gate: \x01" "\0" "NVRAM flush (DDC/CI save settings): \x01" "\0" "NVRAM flush (prepare for flash): \x01" "\0" "flash:type \x01" " found by the SDK (tFlashInformation index:24 = MX25L8006E, 254 = none)\0" "(the 2 lines above repeated \x01" " more times)\0" "wake by the SDK source detect, not our poll (poll state \x01" ")\0" "host time \x01" "\0" "(fw +\x01" " ms, first host sync since boot)\0" "(fw +\x01" " ms, host sync after a drift)\0" "drift \x01" " (host - fw clock)\0" "power on\0" "switch to \x01" "\0" "wake on \x01" "\0" "power key on, \x01" "\0" "picture lost on \x01" "\0" "panel on by \x01" " (accepted)\0" "panel off by \x01" " (accepted)\0" "backlight on by \x01" " (accepted)\0" "backlight off by \x01" " (accepted)\0" "panel on by \x01" " (deferred:power off / saving takes the panel down)\0" "backlight on by \x01" " (deferred:power off / saving takes the panel down)\0" "backlight off by \x01" " (deferred:power off / saving takes the panel down)\0" "panel:in OFF for \x01" "->VDD:VDD on, T1 starts\0" "panel:in VDD for \x01" "->HPD:T1 done, power on, eDP-1 PHY on\0" "panel:in VDD for \x01" "->T6:off before the PHY, VDD off\0" "panel:in HPD for \x01" "->LINK:eDP-1 HPD high, link training\0" "panel:in HPD for \x01" "->T6:off, PHY and VDD off\0" "panel:in LINK for \x01" "->VIDEO:eDP-1 link trained in \x01" ", stream on\0" "panel:in VIDEO for \x01" "->T4:off, backlight dark:T4 counts from the backlight pin off\0" "panel:in T4 for \x01" "->VIDEO:on again, stream still on\0" "panel:in T4 for \x01" "->T5:T4 done, stream idle\0" "panel:in T5 for \x01" "->VIDEO:on again, stream on\0" "panel:in T5 for \x01" "->T6:T5 done, link and VDD off\0" "panel:in T6 for \x01" "->OFF:T6 done, VDD may come on again\0" "panel:in VIDEO for \x01" "->T5:off, backlight never on:no T4, stream idle\0" "panel:backlight on at once (Dan:no T3 wait):pin on\0" "panel:backlight on at once at boot, PWM full (Dan:as early as possible)\0" "panel:backlight PWM:user brightness, settings loaded \x01" " after the boot full duty\0" "panel:backlight pin on, \x01" " after wanted (menu:backlight on delay)\0" "panel:backlight on, \x01" " after MCU boot, \x01" " after its reference (power-up, or the test record's)\0" "panel:test knob backlight on delay \x01" ", counts from video ready (ACTIVE)\0" "panel:test knob backlight on delay \x01" ", counts from stream on (eDP trained)\0" "panel:test knob backlight on delay \x01" ", counts from power-up (panel-up)\0" "panel:backlight on at stream on, \x01" " after power-up (min delay \x01" ")\0" "panel:backlight on at the min delay, \x01" " after power-up (min delay \x01" "; stream was on before)\0" "panel:test knob: no reference event in \x01" ", backlight on anyway\0" "panel:backlight PWM duty set, \x01" " after the pin\0" "panel:backlight off wanted \x01" " after the pin, PWM dark\0" "panel:backlight off wanted, PWM dark (\x01" " lit)\0" "panel:backlight pin off, \x01" " after PWM dark\0" "panel:state change \x01" " (not a listed transition)\0" "panel:no eDP-1 HPD within T2, link training anyway\0" "eDP-1:link training FAIL\0" "panel VDD pin off, written outside the panel machine\0" "panel VDD pin on, written outside the panel machine\0" "panel VDD pin off again (already off), written outside the panel machine\0" "panel VDD pin on again (already on), written outside the panel machine\0" "backlight pin off, written outside the panel machine\0" "backlight pin on, written outside the panel machine\0" "backlight pin off again (already off), written outside the panel machine\0" "backlight pin on again (already on), written outside the panel machine\0" "backlight PWM written outside the panel machine\0" "system:\x01" "\0" "system:\x01" "\0" "LED:off (\x01" ")\0" "LED:on (\x01" ")\0" "LED:breathing (\x01" ")\0" "LED:off, flash in progress (\x01" ")\0" "judge:source unstable\0" "judge:timing change\0" "judge:interlace change\0" "judge:memory / timing gen\0" "fast path refused:no cache\0" "fast path refused:receiver unstable\0" "fast path:SDK reset meanwhile\0" "fast path refused:timing field \x01" "\0" "hold:SDK reset\0" "HPD pulse (TMDS recover)\0" "HPD high again after 110ms (TMDS recover)\0" "TMDS predetect on (clock not measured yet)\0" "TMDS clock \x01" " measured\0" "DP link \x01" " detected\0" "scan done:\x01" "\0" "signal lost\0" "timing \x01" "\0" "refresh \x01" "\0" "pixel clock \x01" "\0" "console open done after \x01" " (10 passes)\0" "boot after a flash:device manifest image id \x01" " is new; console held 30s after the picture\0" "console opened (sync log)\0" "cable plugged in:wake\0" "EDID read while asleep:wake\0" "EDID read\0" "HPD: \x01" "\0" "EDID channels on:HPD pin mask \x01" " (bit0 = D1)\0" "EDID load: took \x01" " (HPD mask \x01" ")\0" "cable pin: \x01" "\0" "\x01" " TMDS clock lost\0" "\x01" " TMDS clock stable\0" "\x01" " DP link down\0" "\x01" " DP link trained\0" "\x01" " DP AUX seen\0" "OSD SRAM probe done:\x01" " addresses written and read back from M1 / M2 on the MCU, results in g_stAwtoOsdProbe\0" "OSD SRAM probe refused:the OSD is on\0" "health: \x01" "\0" "TMDS PHY probe D2:set-up us << 16 | pixel clock 0.1 MHz = \x01" "\0" "TMDS PHY probe D2:adp_en x3 us << 16 | ckrdy us (FLD wait, FFFF = never) = \x01" "\0" "TMDS PHY probe D2:CMU-wait ckrdy us << 16 | path << 8 | adp end << 4 | ckrdy end << 2 | skip << 1 | CDR ok = \x01" "\0" "TMDS PHY probe D2:EXINT0 served << 24 | AUX served << 16 | requests pending at window open << 8 | knob = \x01" "\0" "TMDS PHY probe D2:unstable hit << 24 | AUX IRQ pending at window open << 16 | AUX IRQ seen at EXINT0 entry = \x01" "\0" "TMDS PHY probe D2:band fine-tune poll iterations per loop (61 = timed out) = \x01" "\0" "TMDS PHY probe D2:checkpoints us = \x01" "\0" "TMDS PHY probe D2:checkpoints us = \x01" "\0" "TMDS PHY probe D2:checkpoints us = \x01" "\0" "TMDS PHY probe D3:set-up us << 16 | pixel clock 0.1 MHz = \x01" "\0" "TMDS PHY probe D3:adp_en x3 us << 16 | ckrdy us (FLD wait, FFFF = never) = \x01" "\0" "TMDS PHY probe D3:CMU-wait ckrdy us << 16 | path << 8 | adp end << 4 | ckrdy end << 2 | skip << 1 | CDR ok = \x01" "\0" "TMDS PHY probe D3:EXINT0 served << 24 | AUX served << 16 | requests pending at window open << 8 | knob = \x01" "\0" "TMDS PHY probe D3:unstable hit << 24 | AUX IRQ pending at window open << 16 | AUX IRQ seen at EXINT0 entry = \x01" "\0" "TMDS PHY probe D3:band fine-tune poll iterations per loop (61 = timed out) = \x01" "\0" "TMDS PHY probe D3:checkpoints us = \x01" "\0" "TMDS PHY probe D3:checkpoints us = \x01" "\0" "TMDS PHY probe D3:checkpoints us = \x01" "\0" "OSD demo #215 window \x01" ":x0 = x1 (vertical, zero width) at x 100, y 40..140\0" "OSD demo gradient window \x01" ":horizontal, no R / G / B enabled (flat)\0" "OSD demo gradient window \x01" ":vertical, G up, step 4, level 5\0" "OSD demo gradient window \x01" ":vertical, G + B, step 4, level 6\0" "OSD demo grid window \x01" ":width 0, colour 4, horizontal + vertical, pitch 10000\0" "OSD demo grid window \x01" ":width 1, colour 5, vertical only\0" "OSD demo grid window \x01" ":width 2, colour 6, horizontal only\0" "OSD demo button window \x01" ":shadow type 1, width 7\0" "OSD demo button window \x01" ":shadow type 2, width 6\0" "OSD demo button window \x01" ":shadow type 3, width 5\0" "OSD demo button window \x01" ":shadow type 4, width 4\0" "OSD demo button window \x01" ":3D button 1, width 3\0" "OSD demo button window \x01" ":3D button 2, width 2\0" "OSD demo button window \x01" ":reserved type, width 1\0" "OSD demo button window \x01" ":border type, width 0\0" "OSD demo gradient window \x01" ":R + G, plain\0" "OSD demo gradient window \x01" ":R + G, saturated colour mode\0" "OSD demo gradient window \x01" ":R + G, reversed colour mode\0" "OSD demo overlap windows \x01" ":4, 5, 6 drawn in that order, overlapping\0" "Realtek QC OSD pattern on:digits, 2-bit skull x 4 (map A), 4-bit skull x 5 (map B)\0" "Realtek QC OSD pattern off\0" "Realtek QC D-domain pattern generator on (12-bit ramp, #228)\0" "Realtek QC D-domain pattern generator off\0" "Flash screen / boot splash:run << 4 | why = \x01" ", 0 = ended\0" "Sound:calibration tone, S code 32\0" "Sound stopped\0" "Sound track done\0" "alert tone (1 s, HDMI audio test generator)\0" "OSD demo closed\0" "AUX command from source:wake\0" "DPCD 600h = D0 (source powers the link):wake\0" "cable unplugged:wake\0" "wake by TMDS clock, about \x01" "\0" "DDC activity in power saving:no wake (SDK DDC handshake gated, counted)\0" "DP AUX activity in power saving:no wake (SDK AUX toggle gated, counted)\0" "AUX command from source in power saving:no wake (wake:DPCD 600h = D0 or link training)\0" "TMDS clock burst \x01" " in power saving:shorter than the hold, no wake\0" "refused:no cable on \x01" "\0" "no cable on \x01" ", no signal, another port cabled:auto search\0" "input selector opened (SOURCE key) on \x01" "\0" "input selector opened (no-signal / wake card) on \x01" "\0" "input selector:\x01" " kept (no key for 2s, the input it opened on), closed\0" "input selector:\x01" " kept (AUTO on the input it opened on), closed\0" "input selector cancelled (MENU):\x01" " kept\0" "input selector:\x01" " taken, no cable: no-signal card, dead-port auto search held off\0" "input selector:item \x01" " is no port of this board; stays open\0" "input selector closed by a mode reset (SDK OSD reset):\x01" " kept\0" "console (opened by itself) closed by SOURCE:input selector next\0" "console (opened by itself) closed by a key\0" "console (opened by itself) closed 3s after the picture came\0" "console (opened by itself) closed 30s after the picture came (boot after a flash)\0" "\x01" " disabled by setting (stored):HPD low, EDID off, receiver off, not searched\0" "\x01" " disabled by setting:HPD low, EDID off, receiver off, not searched\0" "\x01" " enabled by setting:HPD up, EDID on, receiver on, searched\0" "\x01" " enabled by the input selector:HPD up, EDID on, receiver on\0" "\x01" " enabled by input select (VCP 0x60 / menu / test cmd):HPD up, EDID on, receiver on\0" "disable \x01" " refused:the input on screen\0" "disable \x01" " refused:the last enabled input\0" "wake on \x01" " suppressed:input disabled (once per trigger per sleep)\0" "disable \x01" " requested:already disabled\0" "enable \x01" " requested:already enabled\0" "fixed search on disabled \x01" ":auto search\0" "audio on:amp P7.4 = 1, then AMP_MUTE P7.3 = 0\0" "audio off:AMP_MUTE P7.3 = 1, then amp P7.4 = 0\0" "audio tone:DVC ramp to 0 not done in time (gain read \x01" "), gate closed anyway\0" "audio tone:DVC ramp to 0 took \x01" " us (first ramp this boot)\0" "unmute while audio test step \x01" " is held:P7.4 / AMP_MUTE P7.3 as that step sets them\0" "audio test 1/6:aout, P7.4 on, P7.3 low, -6dB\0" "audio test 2/6:aout, P7.4 OFF, P7.3 low, -6dB\0" "audio test 3/6:aout, P7.4 on, P7.3 low, -16.5dB (Dahua default)\0" "audio test 4/6:aout, P7.4 on, P7.3 low, -3dB\0" "audio test 5/6:aout, P7.4 on, P7.3 low, 0dB\0" "audio test 6/6:aout, P7.4 on, P7.3 HIGH (AMP_MUTE check), -6dB\0" "audio test \x01" "/6 end, back to default:aout, P7.4 on, P7.3 low, your volume\0" "audio test (no step):\x01" " Hz\0" "audio test 1:\x01" " Hz\0" "audio test 2:\x01" " Hz\0" "audio test 3:\x01" " Hz\0" "audio test 4:\x01" " Hz\0" "audio test 5:\x01" " Hz\0" "audio test 6:\x01" " Hz\0" "key click:tone played\0" "key click skipped:another sound\0" "M-domain set-up:start\0" "M-domain set-up:config done, waiting for IVS\0" "M-domain set-up:memory check (WD ctrl0 x 256 + status0 = \x01" ")\0" "M-domain set-up:memory + timing gen check OK (WD ctrl0 x 256 + status0 = \x01" ")\0" "DCLK fine tune:final offset \x01" "\0" "DCLK fine tune (frame buffer):measured \x01" " after picture on, offset \x01" "\0" "check \x01" " later:last line \x01" "\0" "buffer status \x01" " (WD ctrl0 x 256 + status0)\0" "DCLK fine tune (frame buffer):same timing as the last trim, offset \x01" " reused, no measure\0" "check \x01" " later:last line \x01" "\0" "buffer status \x01" " (WD ctrl0 x 256 + status0)\0" "M-domain set-up:memory check again 1 frame later, the first frame flagged \x01" " (P0_0C << 8 | P0_02)\0" "M-domain set-up ms:settings/IHV/format \x01" "\0" "mem init/region wait/FIFO \x01" "\0" "FRC/fine tune/spread \x01" "\0" "double buffer:I-domain \x01" ", D-domain \x01" " later\0" "FRC control ms:IVS-DVS delay/rate compare/capture \x01" "\0" "display/IVS wait/DEN start wait \x01" "\0" "IVS wait/IEN wait/buffer DVS wait \x01" "\0" "M-domain set-up FAILED:memory check (P0_0C << 8 | P0_02 = \x01" ")\0" "M-domain set-up FAILED:input active region changed (P0_0C << 8 | P0_02 = \x01" ")\0" "M-domain set-up FAILED:display timing gen check (P0_0C << 8 | P0_02 = \x01" ")\0" "M-domain set-up:step lines stop after \x01" " this boot\0" "M-domain set-up:the first set-up did not finish; later passes not logged\0" "frame buffer forced (test cmd 0x0C):display setting re-run\0" "memory mode back to the SDK choice (test cmd 0x0D):display setting re-run\0" "frame buffer requested:already forced\0" "SDK memory choice requested:already\0" "memory force \x01" " stored (not ACTIVE):next display setting\0" "frame buffer refused:FRC not built (_AWTO_FRC off)\0" "flash-frame mode (test cmd 0x19):frame buffer forced, rotation off, display setting re-run\0" "flash freeze:M1 + M2 capture frozen after one frame start, same frame (try \x01" ")\0" "flash freeze FAILED:a frame start fell between the M1 and M2 writes on all \x01" " tries, capture left live\0" "flash freeze refused:not in frame-buffer mode (memory select \x01" ")\0" "flash freeze:no input frame start (IVS wait timed out, try \x01" "), nothing frozen\0" "flash freeze:cap_frz_on M1 + 2 x M2 = \x01" " (3 = both held)\0" "capture unfrozen on M1 + M2 together (test cmd 0x0D)\0" "flash freeze:held on both chips after \x01" " frame start(s) (5 = not within 4)\0" "memory select:frame-sync line buffer (force \x01" ")\0" "memory select:frame-sync frame buffer (force \x01" ")\0" "memory select:free-run frame buffer (force \x01" ")\0" "memory select:M/N frame-sync frame buffer (force \x01" ")\0" "memory select:free run, no input (force \x01" ")\0" "memory re-init:\x01" " frame-buffer M-domain set-ups failed; DDR power cycled (PLLs, DC SYS / PHY, DRAM init), retrying\0" "memory re-init:display setting passed after it (set-up try \x01" ")\0" "memory kept on (DDR2 PLL, MPLL, crystal; MCU stays on M2PLL):power action \x01" "\0" "memory kept:DC set-up intact (DC_PHY_TMCTRL3 tmfaw A x B = \x01" ", decimal), no re-init\0" "memory kept:DC set-up reset at the wake (DC_PHY_TMCTRL3 tmfaw A x B = \x01" ", decimal), full init\0" "picture normal:display re-set\0" "picture mirrored left-right:display re-set\0" "picture mirrored top-bottom:display re-set\0" "picture rotated 180:display re-set\0" "picture normal:stored, applies at the next display setting\0" "picture mirrored left-right:stored, applies at the next display setting\0" "picture mirrored top-bottom:stored, applies at the next display setting\0" "picture rotated 180:stored, applies at the next display setting\0" "picture normal:not built (no _AWTO_ROTATION):stored only\0" "picture mirrored left-right:not built (no _AWTO_ROTATION):stored only\0" "picture mirrored top-bottom:not built (no _AWTO_ROTATION):stored only\0" "picture rotated 180:not built (no _AWTO_ROTATION):stored only\0" "OSD rotated 180 with the picture\0" "OSD upright\0" "wake suppressed (EDID read, once per sleep):\x01" "\0" "wake suppressed (AUX command, once per sleep):\x01" "\0" "wake suppressed (DPCD 600h, once per sleep):\x01" "\0" "wake suppressed (cable unplug, once per sleep):\x01" "\0" "wake suppressed (TMDS clock, once per sleep):\x01" "\0" "input taken:\x01" " (fixed port, the stored setting)\0" "input taken:\x01" " (auto search, the last used port answered)\0" "input taken:\x01" " (auto search, not the last used port)\0" "input taken:\x01" " (other scan type)\0" "input taken:\x01" " (fixed port, chosen in the input selector)\0" "input taken:\x01" " (fixed port, input select: VCP 0x60 / menu / test cmd)\0" "stage:measure took \x01" "\0" "stage:display setting took \x01" " (M-domain, DCLK, scaling)\0" "stage:colour set-up took \x01" "\0" "stage:first-active work took \x01" "\0" "scan ok:\x01" "\0" "scan:tried the remembered mode 1:40 first (\x01" ")\0" "scan:tried 1:40 first, from NVRAM (\x01" ")\0" "scan wait:HPD event running (\x01" ")\0" "scan wait:PHY not set, freq detect not stable yet (\x01" ")\0" "scan fail:CDR not locked at 1:10, retry 1:40 (\x01" ")\0" "scan fail:DFE not ready at 1:10, retry 1:40 (\x01" ")\0" "scan fail:no video at 1:10, retry 1:40 (\x01" ")\0" "scan fail:CDR not locked at 1:40, retry 1:10 (\x01" ")\0" "scan fail:DFE not ready at 1:40, retry 1:10 (\x01" ")\0" "scan fail:no video at 1:40, retry 1:10 (\x01" ")\0" "scan fail:no RGBHV video (\x01" ")\0" "scan fail:DE only video (\x01" ")\0" "scan fail:deep colour PLL not locked (\x01" ")\0" "scan fail:timing measure failed (\x01" ")\0" "scan wait:DP link not trained (\x01" ")\0" "scan fail:DP HDCP check (\x01" ")\0" "scan fail:DP no video stream (\x01" ")\0" "scan fail:DP MSA check (\x01" ")\0" "scan fail:DP video info (\x01" ")\0" "scan fail:DP display format (\x01" ")\0" "scan fail:DP stream clock (\x01" ")\0" "scan fail:DP FIFO delay (\x01" ")\0" "scan wait expired:DP frame measure not done in 2 frames x 1.25 (\x01" ")\0" "scan wait expired:DP 2nd vertical BS after the display format start not seen in 2 frames x 1.25, went on (\x01" ")\0" "scan restart:DP scan not stepped (\x01" ")\0" "scan lines stop for this episode\0" "search \x01" "\0" "format:DVI, RGB, \x01" " bit\0" "format:HDMI 1.4 (1:10), RGB, \x01" " bit\0" "format:HDMI 1.4 (1:10), YCbCr 4:2:2, \x01" " bit\0" "format:HDMI 1.4 (1:10), YCbCr 4:4:4, \x01" " bit\0" "format:HDMI 1.4 (1:10), YCbCr 4:2:0, \x01" " bit\0" "format:HDMI 2.0 (1:40), RGB, \x01" " bit\0" "format:HDMI 2.0 (1:40), YCbCr 4:2:2, \x01" " bit\0" "format:HDMI 2.0 (1:40), YCbCr 4:4:4, \x01" " bit\0" "format:HDMI 2.0 (1:40), YCbCr 4:2:0, \x01" " bit\0" "format:DP, RGB, \x01" " bit\0" "format:DP, YCbCr 4:2:2, \x01" " bit\0" "format:DP, YCbCr 4:4:4, \x01" " bit\0" "format:DP, YCbCr 4:2:0, \x01" " bit\0" "format:other link or colour space, code \x01" "\0" "frame buffers:SDK 1 (default); register says \x01" "\0" "frame buffers:SDK 2 (rotation, input faster, IVTotal period over DDEN); register says \x01" "\0" "frame buffers:SDK 3 (rotation, input faster, IVTotal period within DDEN); register says \x01" "\0" "frame buffers:SDK 2 (rotation, input not faster); register says \x01" "\0" "frame buffers:SDK 2 (not frame sync, FRC check); register says \x01" "\0" "frame buffers:MISMATCH SDK 1 (default); register says \x01" "\0" "frame buffers:MISMATCH SDK 2 (rotation, input faster, IVTotal period over DDEN); register says \x01" "\0" "frame buffers:MISMATCH SDK 3 (rotation, input faster, IVTotal period within DDEN); register says \x01" "\0" "frame buffers:MISMATCH SDK 2 (rotation, input not faster); register says \x01" "\0" "frame buffers:MISMATCH SDK 2 (not frame sync, FRC check); register says \x01" "\0" "memory:line buffer mode, frame sync, \x01" " bit per pixel\0" "memory:work mode (FRC), frame sync frame buffer, \x01" " bit per pixel\0" "memory:work mode (FRC), free run frame buffer, \x01" " bit per pixel\0" "memory:work mode (FRC), M/N frame sync frame buffer, \x01" " bit per pixel\0" "memory:work mode (FRC), free run, no input, \x01" " bit per pixel\0" "memory:select / config code \x01" "\0" "display frame rate:1 IVF, display = input rate, \x01" "\0" "display frame rate:2 IVF, display = 2x input, \x01" "\0" "display frame rate:3 IVF, display = 3x input, \x01" "\0" "display frame rate:free run, panel typical, \x01" "\0" "display frame rate:2.5 IVF, \x01" "\0" "display frame rate:5/4 IVF, \x01" "\0" "display frame rate:6/5 IVF, \x01" "\0" "scaling:H none, V none, display \x01" "\0" "scaling:H none, V up, display \x01" "\0" "scaling:H none, V down, display \x01" "\0" "scaling:H up, V none, display \x01" "\0" "scaling:H up, V up, display \x01" "\0" "scaling:H up, V down, display \x01" "\0" "scaling:H down, V none, display \x01" "\0" "scaling:H down, V up, display \x01" "\0" "scaling:H down, V down, display \x01" "\0" "FRC width:\x01" " (not limited)\0" "FRC width:\x01" " (limited by DDR bandwidth)\0" "FRC width:\x01" " (limited by DDR space)\0" "slow delay:took \x01" ", asked \x01" "\0" "EXPIRED delay:took \x01" ", asked \x01" "\0" "slow poll of register (hex) + took:\x01" "\0" "EXPIRED poll of register (hex) + took:\x01" "\0" "slow wait for event (hex) + took:\x01" "\0" "EXPIRED wait for event (hex) + took:\x01" "\0" "DP link trained:\x01" " after the loop first saw it training\0" "INITIAL:first exit check at \x01" ", longest gap between checks \x01" "\0" "INITIAL:SDK flags set until:\x01" "\0" "ACTIVE wait:timer \x01" ", panel ready \x01" "\0" "search dwell re-armed, \x01" " after reaching\0" "HPD pulse (SDK long HPD, source re-reads EDID): high again in \x01" "\0" "fast wake failed, status+reason+try \x01" "\0" "fast wake hold start, tries \x01" "\0" "key down at boot, ignored until released:mask \x01" "\0" "flash mode:test cmd stage longest pass \x01" ", \x01" " pass(es) over 20 ms (one line per run, #416)\0" "\x01" "\0" "\x01" "\0" "MCU_DC port A: reserved command cleared (CMD << 8 | LEN = \x01" "), port free again\0" "note text not stored: MCU_DC port A busy for \x01" " (limit \x01" " ms)\0" "log overflow: \x01" " lines lost (DDR busy; 255 = 255 or more)\0" "sync DONE \x01" "\0" "sync link \x01" "\0" "sync FAILED:nothing detected on the input, no clock or link (\x01" ")\0" "sync FAILED:HPD event was still running (\x01" ")\0" "sync FAILED:PHY never set, freq detect never stable (\x01" ")\0" "sync FAILED:CDR not locked at 1:10, retry 1:40 not done (\x01" ")\0" "sync FAILED:DFE not ready at 1:10, retry 1:40 not done (\x01" ")\0" "sync FAILED:no video at 1:10, retry 1:40 not done (\x01" ")\0" "sync FAILED:CDR not locked at 1:40, retry 1:10 not done (\x01" ")\0" "sync FAILED:DFE not ready at 1:40, retry 1:10 not done (\x01" ")\0" "sync FAILED:no video at 1:40, retry 1:10 not done (\x01" ")\0" "sync FAILED:no RGBHV video (\x01" ")\0" "sync FAILED:DE only video (\x01" ")\0" "sync FAILED:deep colour PLL not locked (\x01" ")\0" "sync FAILED:timing measure failed (\x01" ")\0" "sync FAILED:DP link not trained (\x01" ")\0" "sync FAILED:DP HDCP check (\x01" ")\0" "sync FAILED:DP no video stream (\x01" ")\0" "sync FAILED:DP MSA check (\x01" ")\0" "sync FAILED:DP video info (\x01" ")\0" "sync FAILED:DP display format (\x01" ")\0" "sync FAILED:DP stream clock (\x01" ")\0" "sync FAILED:DP FIFO delay (\x01" ")\0" "sync FAILED:timing not supported (\x01" ")\0" "sync FAILED:signal lost, the picture was up; time = since ACTIVE (\x01" ")\0" "sync FAILED:last scan outcome not listed, see the scan lines above (\x01" ")\0" "line \x01" " test 1234567890\0" "line \x01" " test 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890\0" "line \x01" " test 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890 1234567890\0" "CEC \x01" "\0" "pop-up opened: input selector card\0" "pop-up opened: information card\0" "pop-up opened: backlight card\0" "pop-up opened: reset to defaults (key held) card\0" "pop-up opened: no signal card\0" "pop-up opened: no cable card\0" "pop-up opened: no support card\0" "pop-up opened: auto adjust card\0" "pop-up opened: auto colour card\0" "pop-up opened: DDC/CI port switch card\0" "pop-up opened: power saving card\0" "pop-up opened: panel uniformity card\0" "pop-up opened: saving to memory card\0" "pop-up suppressed: the input selector is open and keeps the screen (message \x01" ")\0" "pop-up suppressed: the console is open and keeps the screen (message \x01" ")\0" "pop-up closed: its on-screen time ran out, up \x01" "\0" "pop-up in its own OSD map (font B, delay set 2) beside the console; the console stays open\0" "pop-up closed (font B): its on-screen time ran out, up \x01" "; the console stays open\0" "pop-up closed (font B): the console closed or another screen opened, up \x01" "\0" "OSD text row cut: \x01" " cell(s) over its box (the last cell is the frame)\0" "\x01" "\0" "micro-delay over its limit (>= 22 ticks): call at \x01" "\0" "AC ON\0" "OFF\0" "INITIAL\0" "SEARCH\0" "DISPLAY SETTING\0" "ACTIVE\0" "FAST SWITCH\0" "HOLD L1\0" "NO SUPPORT\0" "NO SIGNAL\0" "POWER SAVING\0" "WAKE SEARCH\0" "POWER DOWN\0" "RESET\0" "POWER key\0" "front key in power saving\0" "test cmd 0x3E (POWER key)\0" "DDC/CI VCP D6 power mode\0" "input select (KVM / VCP 0x60 / menu / test cmd)\0" "input selector\0" "dead port:auto search\0" "our wake poll\0" "SDK power-saving source detect\0" "SDK cable reset (search port cable changed)\0" "no-signal cards:power-saving timer\0" "settings (aspect / overscan / DP version)\0" "SDK OSD (user adjust)\0" "hold L2 released:no-signal path (power-saving timers)\0" "hold:signal back, fast wake\0" "fast path taken (cached input)\0" "fast path:picture up\0" "fast path timeout:full path\0" "fast wake timeout:back to the hold\0" "judge timer:timing not confirmed (no signal)\0" "judge timer:no support\0" "NVRAM power status at boot\0" "SDK\0" "wake search found no source\0" "target written without a request\0" "hold:fast wakes used up\0" "hold:auto search, other cable\0" "INITIAL done\0" "timing confirmed, supported\0" "search done, no source\0" "display set, panel video ready\0" "judge:source unstable\0" "judge:timing change\0" "judge:interlace change\0" "judge:memory / timing gen\0" "judge:eDP unstable\0" "signal lost:L1 hold (backlight off, set-up kept)\0" "panel down (T4 / T5 done)\0" "power off / saving called off\0" "system machine started\0" "AUTO key:auto source select\0" "UP+DOWN in power saving:wake into the console\0" "input selector:no key for 2s (idle commit)\0" "input selector closed by a mode reset:its highlighted input\0" "test cmd 0x0C / 0x0D (memory mode)\0" "power off\0" "power on\0" "power saving\0" "reset to search\0" "display setting again\0" "display setting again (no forced background)\0" "no support\0" "no signal\0" "power-saving reset\0" "power-off reset\0" "factory mode\0" "fast switch\0" "back to the hold\0" "fast path done\0" "accepted\0" "already\0" "replaces a pending request\0" "refused in this state\0" "kept until the state allows it\0" "dropped:the no-signal search found a timing first\0" "IGNORED:power saving is off in the settings (L3 deep sleep), the monitor stays on\0" "IGNORED:flash mode (the firmware writes its own flash)\0" "->\0" " (\0" " ms):\0" " by \0" "; \0" "in \0" " for \0" "ms->\0" ":\0" "reached \0" "left \0" ": predetect on, \0" ": predetect off, \0" "cable detected\0" "no cable\0" " after \0" "ms: \0" "port disabled, skipped\0" "predetect seen, \0" "no signal, \0" " edges\0" ", dwell re-armed\0" "monitor off, inputs not searched\0" "monitor off, inputs not searched\0" "scaler input side reset for a new search\0" "searching for inputs\0" "scaler timing set\0" "picture on screen\0" "timing outside what scaler / panel accept\0" "search found no source\0" "no signal, low power, waiting for a wake\0" "boot (cold power-up:panel early)\0" "boot (warm reset:VDD kept on)\0" "power switch OFF->NORMAL\0" "power switch POWER SAVING->NORMAL (wake)\0" "our wake poll (console + backlight)\0" "power off / saving:panel down first\0" "power off / saving called off:previous level\0" "display setting / ACTIVE gate:video wanted\0" "display setting:backlight action off\0" "display setting:DCLK change\0" "SDK OSD reset\0" "first ACTIVE pass\0" "L1 hold:signal lost\0" "hold:signal back, fast wake\0" "input selector opened\0" "SDK OSD:no-signal card\0" "SDK OSD:no-cable card\0" "SDK OSD:no-support card\0" "SDK OSD:source menu\0" "SDK OSD:power-saving card\0" "SDK OSD:DP info\0" "FreeSync OD measure\0" "SDK power switch:AC ON->OFF\0" "SDK power switch:NORMAL->OFF\0" "SDK power switch:NORMAL->POWER SAVING\0" "UP+DOWN wake (console + backlight)\0" "";
#pragma place group(console_11)
static const __code WORD tAwtoSyncTxtOff[633] = {0, 50, 98, 170, 219, 272, 331, 356, 555, 615, 678, 743, 782, 830, 910, 971, 1002, 1128, 1177, 1217, 1302, 1390, 1424, 1459, 1505, 1551, 1634, 1722, 1795, 1852, 1919, 1982, 2019, 2120, 2166, 2221, 2275, 2370, 2518, 2555, 2577, 2689, 2738, 2807, 2827, 2844, 2912, 2935, 2961, 3000, 3043, 3063, 3104, 3143, 3185, 3226, 3266, 3377, 3404, 3444, 3486, 3525, 3556, 3588, 3626, 3661, 3745, 3787, 3846, 3858, 3897, 3933, 3959, 3968, 3980, 3990, 4006, 4024, 4049, 4075, 4104, 4134, 4199, 4268, 4338, 4380, 4436, 4487, 4542, 4586, 4648, 4730, 4781, 4824, 4869, 4917, 4971, 5039, 5090, 5162, 5242, 5307, 5400, 5471, 5545, 5615, 5679, 5769, 5831, 5877, 5930, 5975, 6017, 6064, 6115, 6140, 6193, 6245, 6318, 6389, 6442, 6494, 6567, 6638, 6686, 6695, 6704, 6716, 6727, 6745, 6776, 6798, 6818, 6841, 6867, 6894, 6930, 6960, 6993, 7008, 7033, 7075, 7118, 7140, 7159, 7171, 7183, 7192, 7202, 7216, 7254, 7343, 7369, 7391, 7419, 7429, 7436, 7480, 7511, 7524, 7542, 7562, 7577, 7595, 7609, 7716, 7753, 7763, 7823, 7900, 8011, 8118, 8229, 8308, 8345, 8382, 8419, 8479, 8556, 8667, 8774, 8885, 8964, 9001, 9038, 9075, 9149, 9216, 9275, 9335, 9412, 9468, 9526, 9574, 9622, 9670, 9718, 9764, 9810, 9858, 9904, 9944, 10000, 10055, 10123, 10206, 10233, 10294, 10336, 10393, 10427, 10441, 10458, 10502, 10518, 10547, 10592, 10613, 10641, 10713, 10785, 10872, 10938, 10960, 11018, 11058, 11109, 11179, 11242, 11281, 11362, 11421, 11482, 11546, 11589, 11649, 11731, 11808, 11876, 11936, 11997, 12081, 12119, 12160, 12225, 12262, 12297, 12336, 12382, 12429, 12505, 12563, 12646, 12691, 12737, 12801, 12846, 12890, 12953, 13026, 13052, 13070, 13088, 13106, 13124, 13142, 13160, 13182, 13214, 13236, 13281, 13341, 13417, 13447, 13515, 13541, 13584, 13672, 13698, 13741, 13838, 13879, 13907, 13930, 13973, 14025, 14059, 14095, 14156, 14232, 14305, 14355, 14428, 14487, 14561, 14599, 14635, 14691, 14742, 14833, 14911, 15013, 15077, 15155, 15211, 15264, 15338, 15385, 15433, 15479, 15531, 15574, 15688, 15750, 15826, 15909, 16002, 16032, 16075, 16118, 16153, 16212, 16284, 16356, 16420, 16477, 16547, 16617, 16679, 16712, 16724, 16770, 16818, 16864, 16913, 16960, 17007, 17064, 17116, 17148, 17205, 17274, 17295, 17350, 17377, 17408, 17418, 17464, 17502, 17534, 17588, 17637, 17685, 17728, 17777, 17825, 17868, 17897, 17925, 17966, 18002, 18036, 18064, 18097, 18124, 18152, 18184, 18214, 18242, 18309, 18418, 18455, 18488, 18497, 18520, 18555, 18598, 18641, 18684, 18719, 18762, 18805, 18848, 18870, 18900, 18930, 18960, 19002, 19049, 19137, 19227, 19293, 19358, 19414, 19511, 19610, 19685, 19759, 19812, 19877, 19940, 20009, 20069, 20099, 20149, 20197, 20245, 20291, 20321, 20351, 20381, 20415, 20447, 20481, 20513, 20543, 20575, 20609, 20641, 20675, 20701, 20740, 20775, 20802, 20832, 20869, 20909, 20944, 20982, 21037, 21097, 21127, 21162, 21202, 21266, 21304, 21334, 21382, 21471, 21473, 21475, 21553, 21613, 21670, 21682, 21694, 21758, 21802, 21858, 21918, 21977, 22031, 22091, 22150, 22204, 22235, 22265, 22308, 22346, 22382, 22412, 22447, 22476, 22506, 22540, 22572, 22602, 22639, 22708, 22779, 22802, 22891, 23035, 23041, 23076, 23108, 23138, 23187, 23217, 23246, 23277, 23309, 23341, 23380, 23413, 23450, 23487, 23566, 23638, 23686, 23777, 23858, 23932, 24002, 24004, 24056, 24062, 24066, 24074, 24081, 24097, 24104, 24116, 24124, 24135, 24145, 24158, 24170, 24181, 24187, 24197, 24223, 24249, 24274, 24322, 24337, 24359, 24373, 24404, 24448, 24483, 24525, 24547, 24601, 24629, 24660, 24681, 24709, 24744, 24789, 24812, 24839, 24843, 24871, 24904, 24928, 24958, 24971, 24999, 25022, 25053, 25075, 25095, 25118, 25144, 25163, 25212, 25238, 25268, 25291, 25319, 25365, 25408, 25468, 25503, 25513, 25522, 25535, 25551, 25573, 25618, 25629, 25639, 25658, 25674, 25687, 25699, 25716, 25731, 25740, 25748, 25775, 25797, 25828, 25878, 25960, 26015, 26018, 26021, 26027, 26032, 26035, 26039, 26045, 26050, 26052, 26061, 26067, 26084, 26102, 26117, 26126, 26134, 26139, 26162, 26179, 26191, 26198, 26215, 26248, 26281, 26322, 26343, 26361, 26379, 26421, 26444, 26485, 26518, 26548, 26573, 26614, 26650, 26686, 26731, 26774, 26811, 26839, 26853, 26871, 26891, 26919, 26941, 26964, 26986, 27010, 27030, 27056, 27072, 27092, 27120, 27149, 27187};
#pragma place group(console_11)
static BYTE AwtoSyncTxt(WORD usRow, BYTE ucPart)   // text after ucPart (0..2) value marks, 0xFF = none; returns the fmt
{                                                  // usRow: logged row, or AWTO_SYNC_NAME_ROW0 + name row
    const __code char *pc = &tAwtoSyncTxtS[tAwtoSyncTxtOff[usRow]];

    if(ucPart == 0xFF)
    {
        return tAwtoSyncFmt[usRow];
    }
    if(ucPart != 0)                             // at most two marks (ms2); ucPart is not written (no XDATA copy)
    {
        while((*pc != 0) && (*pc != 1))
        {
            pc++;
        }
        if(*pc == 0)
        {
            return tAwtoSyncFmt[usRow];
        }
        pc++;
        if(ucPart == 2)
        {
            while((*pc != 0) && (*pc != 1))
            {
                pc++;
            }
            if(*pc == 0)
            {
                return tAwtoSyncFmt[usRow];
            }
            pc++;
        }
    }
    while((*pc != 0) && (*pc != 1))             // AwtoPutChar inlined: no call, so the packer keeps the table in this bank
    {
        if(s_bAwtoSkip != 0)
        {
            if(--s_ucLogI == 0)                 // second pass of a wrapped console line: dropped
            {
                s_bAwtoSkip = 0;
            }
        }
        else if(d_s_ucAwtoLen < s_ucAwtoCols)
        {
            s_pcAwtoRow[d_s_ucAwtoLen++] = *pc;
        }
        else if(s_bAwtoWrap != 0)
        {
            s_bAwtoOver = 1;                    // main-page log: the line takes two rows (AwtoConWrapLine)
        }
        pc++;
    }
    return tAwtoSyncFmt[usRow];
}
#pragma place group(sync_11)
static const __code BYTE tAwtoSyncCls[495] = {
    AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT,
    AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT,
    AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_BOOT,
    AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_BOOT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_ALERT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_WARN, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_TIMING,
    AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_WARN, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TIMING, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT,
    AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT,
    AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_ALERT, AWTO_T_STYLE_TEXT, AWTO_T_STYLE_WARN};
#pragma place group(sync_11)
static BYTE AwtoSyncClsOf(WORD usRow)             // console text style of a logged row (colour class, sync_classes.tsv)
{
    return tAwtoSyncCls[usRow];
}
#define AWTO_SYNC_NAME_FIRST 0x15
#define AWTO_SYNC_NAME_ROW0 495                 // text row of name row 0 (= the logged rows)
#define AWTO_SYNC_NAME_IDS 7
#define AWTO_SYNC_NAME_ARGS 64
static const __code BYTE tAwtoSyncNameRow[448] = {
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 55, 56, 57, 58,
    59, 42, 43, 0, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 60, 61, 62, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 63, 64, 65, 66, 67, 68, 69, 70, 0, 0, 0, 0, 0, 0, 0,
    71, 72, 73, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    74, 75, 76, 77, 78, 79, 80, 81, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    82, 0, 83, 84, 85, 86, 87, 88, 89, 90, 0, 0, 0, 0, 0, 0, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    104, 105, 106, 107, 108, 109, 0, 0, 110, 111, 112, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128, 129, 130, 131, 132, 133, 134, 135, 136, 137, 138, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
// GENERATED-END awto_sync_text

static __xdata BYTE s_pucSrcSt[3];              // last drawn: port state, sync stage, rate checksum
static __xdata BYTE s_pucSrcStage[3];
static __xdata WORD s_pusSrcRate[3];             // rate change key (AwtoSrcRateKey)
static __xdata BYTE s_pucSrcSig[AWTO_PS_N];     // last drawn value per signal row
static __xdata BYTE s_pucSrcCnt[(AWTO_PS_CNT_N != 0) ? AWTO_PS_CNT_N : 1];   // edge counter at the last poll
static __xdata WORD s_usSrcPoll;
static __xdata BYTE s_ucSrcLogSeq;              // ring seq the log pane shows up to

static void AwtoPutTenths(DWORD ulV)
{
    AwtoPutNum(ulV / 10, 1);
    AwtoPutChar('.');
    AwtoPutNum(ulV % 10, 1);
}

static void AwtoPutDpRate(BYTE ucRate, BYTE ucLanes)
{
    if(ucRate == _DP_LINK_RBR) AwtoCardTxt(AWTO_CT_RBR);
    else if(ucRate == _DP_LINK_HBR) AwtoCardTxt(AWTO_CT_RBR + 1);
    else if(ucRate == _DP_LINK_HBR2) AwtoCardTxt(AWTO_CT_RBR + 2);
    else if(ucRate == _DP_LINK_HBR3) AwtoCardTxt(AWTO_CT_HBR3);
    else AwtoPutHex2(ucRate);
    AwtoPutStr(" x");
    AwtoPutNum(ucLanes, 1);
}

// #157 unix s + UTC offset (15 min) -> "2026-11-12T08:45:10+11:00" (days -> civil date: H. Hinnant's civil_from_days).
// No parameters or locals in DATA: it sits on the deepest overlay path (flash save -> sync push -> console line).
static __xdata DWORD s_ulAwtoD;                 // days, then day of the era, then day of the year
static __xdata WORD s_usAwtoIsoY;
static __xdata BYTE s_ucAwtoIsoMp;              // March-based month 0..11
static __xdata signed char s_cAwtoIsoOfs;       // input: UTC offset, 15 min units

static void AwtoPutIso(void)                    // input s_ulAwtoT = unix s, s_cAwtoIsoOfs
{
    s_ulAwtoT += (long)s_cAwtoIsoOfs * 900;     // local s
    s_ulAwtoD = s_ulAwtoT / 86400 + 719468;     // days since 0000-03-01
    s_usAwtoIsoY = (WORD)(s_ulAwtoD / 146097) * 400;
    s_ulAwtoD %= 146097;
    s_usAwtoIsoY += (WORD)((s_ulAwtoD - s_ulAwtoD / 1460 + s_ulAwtoD / 36524 - s_ulAwtoD / 146096) / 365);
    s_ulAwtoD -= 365UL * (s_usAwtoIsoY % 400) + (s_usAwtoIsoY % 400) / 4 - (s_usAwtoIsoY % 400) / 100;
    s_ucAwtoIsoMp = (BYTE)((5 * (WORD)s_ulAwtoD + 2) / 153);
    AwtoPutNum(s_usAwtoIsoY + ((s_ucAwtoIsoMp >= 10) ? 1 : 0), 4);
    AwtoPutChar('-');
    AwtoPutNum((s_ucAwtoIsoMp < 10) ? (s_ucAwtoIsoMp + 3) : (s_ucAwtoIsoMp - 9), 2);
    AwtoPutChar('-');
    AwtoPutNum((WORD)s_ulAwtoD - (153 * (WORD)s_ucAwtoIsoMp + 2) / 5 + 1, 2);
    AwtoPutChar('T');
    s_ulAwtoT %= 86400;
    AwtoPutClock();
    AwtoPutChar((s_cAwtoIsoOfs < 0) ? '-' : '+');
    s_ucAwtoIsoMp = (s_cAwtoIsoOfs < 0) ? (BYTE)(0 - s_cAwtoIsoOfs) : (BYTE)s_cAwtoIsoOfs;
    AwtoPutNum(s_ucAwtoIsoMp / 4, 2);
    AwtoPutChar(':');
    AwtoPutNum((s_ucAwtoIsoMp % 4) * 15, 2);
}

// #162 step 3: a name from a sync.tsv table row (id 15..18): the row text, or the code in hex when there is no row
static void AwtoSyncName(BYTE ucId, BYTE ucArg)    // no locals: XDATA is full (#162 step 3)
{
    if(((BYTE)(ucId - AWTO_SYNC_NAME_FIRST) < AWTO_SYNC_NAME_IDS) && (ucArg < AWTO_SYNC_NAME_ARGS) &&
       (tAwtoSyncNameRow[(WORD)(ucId - AWTO_SYNC_NAME_FIRST) * AWTO_SYNC_NAME_ARGS + ucArg] != 0))
    {
        AwtoSyncTxt(AWTO_SYNC_NAME_ROW0 - 1 + tAwtoSyncNameRow[(WORD)(ucId - AWTO_SYNC_NAME_FIRST) * AWTO_SYNC_NAME_ARGS + ucArg], 0);
        return;
    }
    AwtoPutHex2(ucArg);
}

// One sync-ring entry as a log line: " +  12 ms:D2 timing 3840x2160" (texts and formats: fw/awto/sync.tsv).
static __xdata DWORD s_ulAwtoLnV;               // #157: value + time in XDATA (DATA overlay path depth, see AwtoPutIso)
static __xdata WORD s_usAwtoLnMs;

static void AwtoPutNvFlush(void);              // #151 fmt nvw: NVRAM flush section (last in this file)
static void AwtoPutPass(BYTE ucId, BYTE ucArg);  // fmt pass: main-loop stage timing (#311)
static void AwtoPutVisit(BYTE ucArg);          // fmt visit: search reached / left a port (docs/sync-log-design.md)
static void AwtoPutPins(BYTE ucCh, BYTE ucLv);  // fmt pins: the ports that changed, each with its level (#359)
static void AwtoPutIniFlg(BYTE ucSeen);         // fmt iniflg: INITIAL SDK flags with their last ms (#359)
static void AwtoPutPart(BYTE ucMs);             // fmt ms3: one part's ms (#216)
static void AwtoPutSdone(BYTE ucArg);           // fmts sdone / slink (docs/sync-log-design.md; last in this file)
static void AwtoPutSlink(BYTE ucArg);
static void AwtoPutCec(void);                  // fmt cec (docs/cec.md): CEC frame / result line (last in this file)
static void AwtoPutMon(BYTE ucArg);            // fmt mon: health monitor rows (last in this file)
#define ulV s_ulAwtoLnV
#define usMs s_usAwtoLnMs
// Main console time columns (Dan 2026-11-27): real time (AwtoPutReal) + ms since the ring line above (AwtoPutDelta), from 32-bit fw ms.
// An episode start is a red row counting from its zero; monitor / memory groups of one pass share a row (docs/sync-log-design.md).
// Statics in XDATA: this sits on the deepest DATA overlay path (see AwtoPutIso).
#if(_AWTO_DRAM_LOG == _ON)
#define AWTO_LN_MS(p)       ((((DWORD)(((WORD)(p)[8] << 8) | (p)[9])) << 16) | (((WORD)(p)[2] << 8) | (p)[3]))   // fw ms, 32 bit (tail / DDR copy)
#else
#define AWTO_LN_MS(p)       ((DWORD)(((WORD)(p)[2] << 8) | (p)[3]))     // 16 bit: a gap of 65.5 s or more wraps
#endif
#define AWTO_LN_MS16(p)     ((((WORD)(p)[2]) << 8) | (p)[3])
#define AWTO_LN_S_PER_DAY   86400L              // host clock: seconds of the day
#define AWTO_LN_OFS_S       900L                // host UTC offset unit (15 min)
#define AWTO_LN_UP_H_W      100UL               // uptime hours from here: "hhhh:mm:ss.t" (12 cells, a 32-bit ms count is 1193 h)
// Joined rows: the next line shares the row when the pair is listed and came within AWTO_LN_JOIN_MS: pushes of one call, a console
// line drawn per push between them (2 ms seen, sim boot, awto-ddc#354) x1.25. The live draw skips one call for the rest (AwtoConLogSync).
#define AWTO_LN_JOIN_MS     3
#define AWTO_LN_MON(a, x)   (((a) == AWTO_SYNC_EV_MON) && ((x) != AWTO_MON_EV_ADC))   // heartbeat rows, cache rate included (#422); ADC move: own row
#define AWTO_LN_PAIR(a, x, b, y)    ((AWTO_LN_MON(a, x) && AWTO_LN_MON(b, y)) || (((a) == AWTO_SYNC_EV_FBUF) && ((b) == AWTO_SYNC_EV_MCFG)) || \
                                     (((a) == AWTO_SYNC_EV_DVF) && ((b) == AWTO_SYNC_EV_SCALE)) || (((a) == AWTO_SYNC_EV_SCALE) && ((b) == AWTO_SYNC_EV_LIMIT)) || \
                                     (((a) == AWTO_SYNC_EV_VFREQ) && ((b) == AWTO_SYNC_EV_PCLK)) || (AWTO_LN_PART(a, x) && ((b) == AWTO_SYNC_EV_MSTEP) && ((y) == (x) + 3)))
// #216 AwtoMparts rows: M-domain E2 40 -> 43 -> 46 -> 49, FRC control E2 4B -> 4E -> 51; fine tune E2 24 / 2C -> +3 -> +6
#define AWTO_LN_PART(a, x)  (((a) == AWTO_SYNC_EV_MSTEP) && (((x) == AWTO_MSUB_SETTINGS) || ((x) == AWTO_MSUB_MEMINIT) || ((x) == AWTO_MSUB_FRC) || \
                             ((x) == AWTO_MSUB_FRC_IVS2DVS) || ((x) == AWTO_MSUB_FRC_DISPLAY) || ((x) == AWTO_TRIM_EV_MEAS) || \
                             ((x) == AWTO_TRIM_EV_MEAS + 3) || ((x) == AWTO_TRIM_EV_REUSE) || ((x) == AWTO_TRIM_EV_REUSE + 3)))
#define AWTO_LN_LEADS(a, x) (AWTO_LN_MON(a, x) || ((a) == AWTO_SYNC_EV_FBUF) || ((a) == AWTO_SYNC_EV_DVF) || ((a) == AWTO_SYNC_EV_SCALE) || \
                             ((a) == AWTO_SYNC_EV_VFREQ) || AWTO_LN_PART(a, x))
#define AWTO_LN_PER_S       1000UL              // ms per s
#define AWTO_LN_PER_H       3600000UL           // ms per h
#define AWTO_LN_MILLI_MAX   999UL               // "+999 ms", then "+xx.x s" up to AWTO_LN_TENTHS_MAX
#define AWTO_LN_TENTHS_MAX  99999UL             // "+99.9 s", then "+xxxx s" up to AWTO_LN_S_MAX
#define AWTO_LN_S_MAX       9999999UL           // "+9999 s", then hours "+xxxx h" (a 32-bit ms count is 1193 h)
#define AWTO_LN_W16         0x10000L            // 16-bit ring time wrap
#define AWTO_LN_BACK_MS     256                 // a step back of less (Timer2 re-base) is negative, as sync_log.step()
#define AWTO_T_STYLE_EPOCH  AWTO_T_STYLE_ALERT  // red: an episode start row (Dan 2026-11-27)
static __xdata DWORD s_ulLnPrev;                // fw ms of the ring line above the one composed
static __xdata long s_lLnD;                     // the delta printed
static __xdata DWORD s_ulLnU;                   // AwtoPutDelta / AwtoPutPad scratch
static __xdata DWORD s_ulLnT;
static __xdata BYTE s_ucLnW;
static __xdata BYTE s_ucLnTenth;
static __xdata BYTE s_ucLnPrevOk;               // 0 = no line above in the ring: blank column
static __xdata BYTE s_ucLnStart;                // 1 = the line is an episode start (red row)
static __xdata BYTE s_ucLnCur;                  // ring seq of the line composed (AwtoPutCec)
static __xdata BYTE s_ucLnWide = 1;             // 0 only while the selector's narrow log pane composes (AwtoSrcLog)
// usMs of a line (sync DONE's ACTIVE ms, the selector pane column): ms since its episode start. Older episodes: base = the BEGIN
// drawn last (power-on: 0), else the first line drawn.
static __xdata WORD s_usConT0;
static __xdata BYTE s_ucConT0Ok;

static void AwtoPutPad(void)                    // s_ulLnU right aligned in s_ucLnW cells
{
    for(s_ulLnT = s_ulLnU / 10; s_ulLnT != 0; s_ulLnT /= 10)
    {
        s_ucLnW--;
    }
    for(; s_ucLnW > 1; s_ucLnW--)
    {
        AwtoPutChar(' ');
    }
    AwtoPutNum(s_ulLnU, 1);
}

static void AwtoPutDelta(void)                  // s_lLnD -> 7 cells: "+xxx ms" / "+xx.x s" / "+xxxx s" / "+xxxx h"; '-' = a step back
{
    AwtoPutChar((s_lLnD < 0) ? '-' : '+');
    s_ulLnU = (s_lLnD < 0) ? (DWORD)(0 - s_lLnD) : (DWORD)s_lLnD;
    if(s_ulLnU <= AWTO_LN_MILLI_MAX)
    {
        s_ucLnW = 3;
        AwtoPutPad();
        AwtoPutStr(" ms");
        return;
    }
    if(s_ulLnU <= AWTO_LN_TENTHS_MAX)
    {
        s_ucLnTenth = (BYTE)((s_ulLnU / (AWTO_LN_PER_S / 10)) % 10);
        s_ulLnU /= AWTO_LN_PER_S;
        s_ucLnW = 2;
        AwtoPutPad();
        AwtoPutChar('.');
        AwtoPutChar('0' + s_ucLnTenth);
    }
    else
    {
        s_ulLnU = (s_ulLnU <= AWTO_LN_S_MAX) ? (s_ulLnU / AWTO_LN_PER_S) : (s_ulLnU / AWTO_LN_PER_H);
        s_ucLnW = 4;
        AwtoPutPad();
    }
    AwtoPutStr((s_lLnD > (long)AWTO_LN_S_MAX) || (s_lLnD < -(long)AWTO_LN_S_MAX) ? " h" : " s");
}

#if(_AWTO_DRAM_LOG == _ON)
static __xdata DWORD s_ulLnMs;                  // fw ms of the line composed
static __xdata long s_lLnW;                     // AwtoPutReal scratch (s_lLnD holds the delta by then)
static __xdata long s_lLnS;
static __xdata BYTE s_ucLnBoot;                 // 1 = the line is of this boot (g_ulAwtoBootAbs): the host sync applies
#endif
static __xdata BYTE s_ucLnJoinOk;               // 1 while AwtoConLogSync draws: listed pairs share a row (AWTO_LN_PAIR)
static __xdata BYTE s_ucLnJoinN;                // lines AwtoSyncLine joined to the row after the first
static __xdata BYTE s_ucLnJ;                    // seq of the last line on the row
static BYTE __xdata *__xdata s_pucLnW;          // AwtoConLogSync: entry of the row's last line (the wait for the rest of a group)
static __xdata BYTE s_ucLnWaitSeq;              // newest line the live draw waited on once (no time wait: no pacing change)
static __xdata WORD s_usLnHid;                  // console backfill: lines between the episode start row drawn first and the backfill
static __xdata BYTE s_ucLnLaps;                 // its AwtoSyncAt laps (g_ucAwtoAtLaps while that row draws)
static __xdata BYTE s_ucLnJumpSeq;              // the backfill's first line (after that start row)

static void AwtoPutReal(void)                   // 13 cells: ' ' + host clock "HH:MM:SS.mmm", or 'u' + uptime of the line's boot
{
#if(_AWTO_DRAM_LOG == _ON)
    if((s_ucLnBoot != 0) && (g_stAwtoHt.ucSyncs != 0))
    {
        AwtoPutChar(' ');
        s_lLnW = (long)(s_ulLnMs - g_stAwtoHt.ulFwMs) + (long)g_stAwtoHt.usFrac;     // ms after the sync's host second
        s_lLnS = s_lLnW / (long)AWTO_LN_PER_S;
        s_lLnW %= (long)AWTO_LN_PER_S;
        if(s_lLnW < 0)
        {
            s_lLnW += AWTO_LN_PER_S;
            s_lLnS--;
        }
        s_lLnS = (s_lLnS + (long)g_stAwtoHt.ulEpoch + (long)g_stAwtoHt.cOfs * AWTO_LN_OFS_S) % AWTO_LN_S_PER_DAY;
        s_ulAwtoT = (s_lLnS < 0) ? (DWORD)(s_lLnS + AWTO_LN_S_PER_DAY) : (DWORD)s_lLnS;
        AwtoPutClock();
        AwtoPutChar('.');
        AwtoPutNum((WORD)s_lLnW, 3);
        return;
    }
    AwtoPutChar('u');
    if(s_ucLnBoot != 0)
    {
        s_ulLnMs += g_usAwtoBootBase;           // uptime = since the MCU reset (fw ms count from the Timer2 start)
    }
    if((long)s_ulLnMs < 0)
    {
        AwtoPutStr("-0:00:00.");                // another boot's line made before its Timer2 start: its base is not kept
        AwtoPutNum((WORD)(0 - s_ulLnMs), 3);
        return;
    }
    s_ulAwtoT = s_ulLnMs / AWTO_LN_PER_S;
    if((s_ulAwtoT / (AWTO_LN_PER_H / AWTO_LN_PER_S)) < AWTO_LN_UP_H_W)
    {
        AwtoPutClock();
        AwtoPutChar('.');
        AwtoPutNum((WORD)(s_ulLnMs % AWTO_LN_PER_S), 3);
        return;
    }
    AwtoPutNum(s_ulAwtoT / (AWTO_LN_PER_H / AWTO_LN_PER_S), 4);
    AwtoPutChar(':');
    AwtoPutNum((s_ulAwtoT / 60) % 60, 2);
    AwtoPutChar(':');
    AwtoPutNum(s_ulAwtoT % 60, 2);
    AwtoPutChar('.');
    AwtoPutNum((BYTE)((s_ulLnMs / (AWTO_LN_PER_S / 10)) % 10), 1);
#else
    AwtoPutStr("             ");                // 16-bit ring times: no full time (docs/sync-log-design.md)
#endif
}

static void AwtoLnDelta(BYTE ucSeq)             // s_lLnD / s_ucLnStart / s_ucLnPrevOk (+ s_ulLnMs / s_ucLnBoot) of ring line ucSeq (wide console)
{
    BYTE __xdata *puc;

    s_ucLnPrevOk = 0;
    if(AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, AWTO_SYNC_BACK(ucSeq, 1)) <= AWTO_SYNC_N)
    {
        puc = AwtoSyncAt(AWTO_SYNC_BACK(ucSeq, 1));    // the line above first: the 2-entry DDR cache keeps it for the next line
        s_ulLnPrev = AWTO_LN_MS(puc);
        s_ucLnPrevOk = (puc[0] != 0);
    }
    puc = AwtoSyncAt(ucSeq);
#if(_AWTO_DRAM_LOG == _ON)
    s_ulLnMs = AWTO_LN_MS(puc);
    s_ucLnBoot = ((g_stAwtoSync.ulWr + g_stAwtoSync.ucPend - AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, ucSeq) - (DWORD)g_ucAwtoAtLaps * AWTO_SYNC_WRAP) >= g_ulAwtoBootAbs);
#endif
    s_ucLnStart = (puc[0] == AWTO_SYNC_EV_BOOT) ||
                  ((puc[0] == AWTO_SYNC_EV_BEGIN) && (puc[1] != AWTO_SYNC_K_POWER_ON) && (puc[4] != AWTO_SYNC_BEGIN_IN));
    if(s_ucLnStart != 0)
    {
#if(_AWTO_DRAM_LOG == _ON)
        s_lLnD = (puc[0] == AWTO_SYNC_EV_BOOT) ? ((long)AWTO_LN_MS(puc) + ((s_ucLnBoot != 0) ? g_usAwtoBootBase : 0)) : 0;    // boot: since the MCU reset
#else
        s_lLnD = (puc[0] == AWTO_SYNC_EV_BOOT) ? ((long)(short)AWTO_LN_MS(puc) + g_usAwtoBootBase) : 0;      // boot: since the MCU reset (fw ms + base)
#endif
        s_ucLnPrevOk = 1;
        return;
    }
#if(_AWTO_DRAM_LOG == _ON)
    s_lLnD = (long)(AWTO_LN_MS(puc) - s_ulLnPrev);
#else
    s_lLnD = (long)(WORD)(AWTO_LN_MS(puc) - s_ulLnPrev);
    if(s_lLnD >= (AWTO_LN_W16 - AWTO_LN_BACK_MS))
    {
        s_lLnD -= AWTO_LN_W16;
    }
#endif
}

// 1 = ring line ucSeq + 1 joins the row of ucSeq (puc = its entry, read before): drawn by AwtoConLogSync, made, a listed pair, same call
static BYTE AwtoLnJoins(BYTE __xdata *puc, BYTE ucSeq)
{
    BYTE __xdata *pucN;

    if((s_ucLnJoinOk == 0) || (s_ucLnWide == 0) || (AWTO_SYNC_NEXT(ucSeq) == g_stAwtoSync.ucSeq) || (AWTO_LN_LEADS(puc[0], puc[1]) == 0))
    {
        return 0;
    }
    s_ulLnT = ((DWORD)puc[0] << 24) | ((DWORD)puc[1] << 16) | AWTO_LN_MS16(puc);     // puc may be the DDR cache slot the next read reuses
    pucN = AwtoSyncAt(AWTO_SYNC_NEXT(ucSeq));
    return AWTO_LN_PAIR((BYTE)(s_ulLnT >> 24), (BYTE)(s_ulLnT >> 16), pucN[0], pucN[1]) && ((WORD)(AWTO_LN_MS16(pucN) - (WORD)s_ulLnT) <= AWTO_LN_JOIN_MS);
}


static __xdata BYTE s_ucNoteI;                  // AwtoPutNote loop index (XDATA: the DATA overlay path is full)

static __xdata BYTE s_ucNoteP;                  // AwtoPutNote: byte position in the DDR line

static void AwtoPutNote(BYTE ucLen, WORD usN)    // #273 fmt note: the slot's text; a newer note took the slot: the DDR line of this note (fw/log/hostnote.c)
{
    if((((WORD)g_aucAwtoNote[AWTO_NOTE_TAG] << 8) | g_aucAwtoNote[AWTO_NOTE_TAG + 1]) == usN)
    {
        for(s_ucNoteI = 0; s_ucNoteI < ucLen; s_ucNoteI++)
        {
            AwtoPutChar(((g_aucAwtoNote[AWTO_NOTE_TXT + s_ucNoteI] >= ' ') && (g_aucAwtoNote[AWTO_NOTE_TXT + s_ucNoteI] <= '~')) ?
                        g_aucAwtoNote[AWTO_NOTE_TXT + s_ucNoteI] : '?');
        }
        return;
    }
    if((AwtoDdrNoteRead(usN, 0) == 0) || ((((WORD)AWTO_DDRN_BYTE(AWTO_NOTE_TAG) << 8) | AWTO_DDRN_BYTE(AWTO_NOTE_TAG + 1)) != usN))
    {
        AwtoPutStr("text overwritten");
        return;
    }
    for(s_ucNoteI = 0; s_ucNoteI < ucLen; s_ucNoteI++)
    {
        s_ucNoteP = AWTO_NOTE_TXT + s_ucNoteI;
        if(((s_ucNoteP % AWTO_DDRN_BURST_BYTES) == 0) && (AwtoDdrNoteRead(usN, s_ucNoteP / AWTO_DDRN_BURST_BYTES) == 0))
        {
            AwtoPutChar('?');
            return;
        }
        AwtoPutChar(((AWTO_DDRN_BYTE(s_ucNoteP % AWTO_DDRN_BURST_BYTES) >= ' ') && (AWTO_DDRN_BYTE(s_ucNoteP % AWTO_DDRN_BURST_BYTES) <= '~')) ?
                    AWTO_DDRN_BYTE(s_ucNoteP % AWTO_DDRN_BURST_BYTES) : '?');
    }
}

static void AwtoSyncLine(BYTE ucSeq)
{
    BYTE __xdata *puc;
    WORD usRow;
    BYTE ucFmt;

    s_ucLnCur = ucSeq;
    s_ucLnStart = 0;
    if(s_ucLnWide != 0)
    {
        AwtoLnDelta(ucSeq);                     // before puc: it reads the line above through the same DDR cache
    }
    puc = AwtoSyncAt(ucSeq);
    usRow = AwtoSyncRow(puc[0], puc[1]);
    ulV = ((DWORD)puc[4] << 24) | ((DWORD)puc[5] << 16) | ((WORD)puc[6] << 8) | puc[7];
    usMs = (((WORD)puc[2] << 8) | puc[3]);
    if(AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, ucSeq) > AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, g_stAwtoSync.ucEpSeq))
    {
        if((puc[0] == AWTO_SYNC_EV_BEGIN) || (s_ucConT0Ok == 0))
        {
            s_usConT0 = ((puc[0] == AWTO_SYNC_EV_BEGIN) && (puc[1] == AWTO_SYNC_K_POWER_ON)) ? 0 : usMs;
            s_ucConT0Ok = 1;
        }
        usMs -= s_usConT0;
    }
    else
    {
        usMs -= (((WORD)g_stAwtoSync.ucT0Hi << 8) | g_stAwtoSync.ucT0Lo);
    }
    if(s_ucLnWide != 0)
    {
        AwtoPutReal();
        AwtoPutChar(' ');
        if(s_ucLnPrevOk != 0)
        {
            AwtoPutDelta();
        }
        else
        {
            AwtoPutStr("       ");              // no line above in the ring
        }
        AwtoPutChar(':');
        if(s_ucLnStart != 0)
        {
            AwtoPutStr("-- ");
        }
    }
    else
    {
        for(ucFmt = (usMs < 10) ? 4 : (usMs < 100) ? 3 : (usMs < 1000) ? 2 : (usMs < 10000) ? 1 : 0; ucFmt != 0; ucFmt--)
        {
            AwtoPutChar(' ');                   // selector pane: ms since the episode start, left pad to 5 digits (Dan)
        }
        AwtoPutNum(usMs, 1);
        AwtoPutChar(':');
    }
    s_ucLnJoinN = 0;
    s_ucLnJ = ucSeq;
    if(usRow != 0)
    {
        s_ucLnStyle = (s_ucLnStart != 0) ? AWTO_T_STYLE_EPOCH : AwtoSyncClsOf(usRow - 1);
    }
AwtoLnPart:                                     // a joined line goes on here after " | " (AwtoLnJoins)
    if(usRow == 0)
    {
        AwtoPutStr("event ");
        AwtoPutHex2(puc[0]);
        AwtoPutChar(' ');
        AwtoPutHex2(puc[1]);
        goto AwtoLnNext;
    }
    if((s_ucLnJoinN != 0) && (puc[0] == AWTO_SYNC_EV_MON))
    {
        AwtoPutMon(puc[1]);                     // a joined monitor line: its values only (no second "monitor: ")
        goto AwtoLnNext;
    }
    ucFmt = AwtoSyncTxt(usRow - 1, 0xFF);        // 0xFF = nothing printed, the fmt only
    if((ucFmt & 0x80) != 0)
    {
        AwtoPortName(puc[1]);
        AwtoPutChar(' ');
    }
    AwtoSyncTxt(usRow - 1, 0);
    switch(ucFmt & 0x7F)
    {
        case 1:                                 // vport
            if(puc[7] == 0xFF) AwtoPutStr("auto");
            else { AwtoPortName(puc[7]); }
            break;
        case 2: AwtoPutNum(ulV >> 16, 1); AwtoPutChar('x'); AwtoPutNum(ulV & 0xFFFF, 1); break;    // res
        case 3: AwtoPutTenths(ulV); AwtoPutStr("MHz"); break;                            // mhz1
        case 4: AwtoPutTenths(ulV); AwtoPutStr("Hz"); break;                                // hz1
        case 5: AwtoPutMilli(ulV); AwtoPutStr("Hz"); break;                                 // hz3
        case 6: AwtoPutMilli(ulV); AwtoPutStr("MHz"); break;                             // mhz3
        case 7: AwtoPutDpRate(puc[6], puc[7]); break;                                              // dp
        case 8:                                                                                    // src
            if(ulV == _SOURCE_HDMI) AwtoPutStr("HDMI");
            else if(ulV == _SOURCE_DP) AwtoPutStr("DP");
            else if(ulV == _SOURCE_DVI) AwtoPutStr("DVI");
            else AwtoPutNum(ulV, 1);
            break;
        case 9: AwtoPutHex2(puc[1]); break;                                                        // harg
        case 10:                                                                                   // pc (#29)
            AwtoPutStr(((puc[4] & 0x80) != 0) ? "STALL TEST, PC " : "STALL, PC ");
            if(puc[6] >= 0x50) AwtoPutHex2(puc[5]); else AwtoPutChar('C');
            AwtoPutChar(':');
            AwtoPutHex2(puc[6]);
            AwtoPutHex2(puc[7]);
            break;
        case 11: AwtoPutNum(ulV, 1); AwtoPutStr("ms"); break;                                     // ms (#150)
        case 12: AwtoPutNum(ulV, 1); break;                                                        // n (#150)
        case 13: AwtoPutHex2(puc[5]); AwtoPutHex2(puc[6]); AwtoPutHex2(puc[7]); break;             // x (#150)
        case 14: s_ulAwtoT = ulV; s_cAwtoIsoOfs = (signed char)puc[1]; AwtoPutIso(); break;                                     // htime (#157)
        case 15:                                                                                   // sms (#157)
            AwtoPutChar(((long)ulV < 0) ? '-' : '+');
            AwtoPutNum(((long)ulV < 0) ? (0 - ulV) : ulV, 1);
            AwtoPutStr("ms");
            break;
        case 16:                                                                                   // wdt: warning ms << 16 | reset ms
            AwtoPutStr("warning "); AwtoPutNum(ulV >> 16, 1); AwtoPutStr("ms, reset "); AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr("ms");
            break;
        case 17:                                                                                   // sys: in old for N ms -> new: why
            AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 6); AwtoSyncName(AWTO_SYNC_EV_SYS_STATE, puc[1] >> 4);
            AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 7); AwtoPutNum(ulV & AWTO_SYS_MS_MAX, 1); AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 8);
            AwtoSyncName(AWTO_SYNC_EV_SYS_STATE, puc[1] & 0x0F); AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 9);
            AwtoSyncName(AWTO_SYNC_EV_SYS_WHY, puc[4] & AWTO_SYS_WHY_CODE);
            if((puc[4] & AWTO_SYS_WHY_MODE) != 0)                                                  // #162 s3b: the SDK mode changed
            {
                AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 5); AwtoSyncName(AWTO_SYNC_EV_SYS_MODE, puc[1] & 0x0F);
            }
            break;
        case 18:                                                                                   // sysreq: request by who (outcome)
            AwtoSyncName(AWTO_SYNC_EV_SYS_REQNAME, puc[1]); AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 4);
            AwtoSyncName(AWTO_SYNC_EV_SYS_WHY, puc[6]); AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 2);
            AwtoSyncName(AWTO_SYNC_EV_SYS_OUTCOME, puc[7]); AwtoPutChar(')');
            break;
        case 19:                                                                                   // ms2: low word ms % ... high word ms % (#162 s3b)
            AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr("ms"); AwtoSyncTxt(usRow - 1, 1);
            AwtoPutNum(ulV >> 16, 1); AwtoPutStr("ms"); AwtoSyncTxt(usRow - 1, 2);
            goto AwtoLnNext;                        // its own tail: no fmt kept over the calls (DATA overlay path, #162 s3b)
        case 36:                                                                                   // msn: low word ms % ... high word number % (#359)
            AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr("ms"); AwtoSyncTxt(usRow - 1, 1);
            AwtoPutNum(ulV >> 16, 1); AwtoSyncTxt(usRow - 1, 2);
            goto AwtoLnNext;
        case 20: AwtoSyncName(AWTO_SYNC_EV_PNL_BY, puc[7]); break;                                 // pby: panel requester (#162 s3b)
        case 21: AwtoSyncName(AWTO_SYNC_EV_SYS_STATE, puc[7]); break;                              // sname: system state (#95 LED)
        case 22: AwtoPutNvFlush(); break;                                                          // nvw: NVRAM flush result (#151)
        case 26: AwtoPortName(puc[5]); AwtoPutChar(','); AwtoPutChar(' '); AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr("ms"); break;     // pms
        case 27: AwtoPortName(puc[6]); AwtoPutChar(' '); if(puc[7] == _SOURCE_HDMI) AwtoPutStr("HDMI");
                 else if(puc[7] == _SOURCE_DP) AwtoPutStr("DP"); else if(puc[7] == _SOURCE_DVI) AwtoPutStr("DVI"); else AwtoPutNum(puc[7], 1); break;   // psrc
        case 28: AwtoPutHex2(puc[4]); AwtoPutHex2(puc[5]); AwtoPutChar(' '); AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr("ms"); break;       // rms
        case 29: AwtoPutNum(ulV >> 16, 1); AwtoPutStr(" of "); AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr(" px"); break;                    // lim
        case 30:                                                                                   // dly (fw/timer/delay.c)
            AwtoPutHex2(puc[1] & 0x0F); AwtoPutChar(':'); AwtoPutHex2(puc[4]); AwtoPutHex2(puc[5]);
            AwtoPutStr(" took "); AwtoPutNum(ulV & 0xFFFF, 1); AwtoPutStr(" us");
            if((puc[1] >> 4) != 0) { AwtoPutStr(" +"); AwtoPutNum(puc[1] >> 4, 1); AwtoPutStr(" more"); }
            break;
        case 25: AwtoPutNote(puc[1], ((WORD)puc[6] << 8) | puc[7]); break;                                               // note (#273)
        case 24: AwtoPutCec(); break;                                                              // cec: CEC frame / result (docs/cec.md)
        case 23: AwtoPutMon(puc[1]); break;                                                        // mon: health monitor row (fw/diag/monitor.c)
        case 31: AwtoPutSdone(puc[1]); break;                                                      // sdone: sync DONE
        case 32: AwtoPutSlink(puc[1]); break;                                                      // slink: link health after ACTIVE
        case 33: AwtoPutVisit(puc[1]); break;                                                      // visit: search reached / left a port
        case 34: AwtoPutPass(puc[0], puc[1]); break;                                               // pass: main-loop stage timing (#311)
        case 35: AwtoPutPins(puc[6], puc[7]); break;                                               // pins: HPD / cable levels of one poll (#359)
        case 37: AwtoPutIniFlg(puc[1]); break;                                                     // iniflg: INITIAL SDK flags (#359)
        case 38:                                                                                   // ms3: three parts' ms from bit 23, 255 = "255+" (#216)
            AwtoPutPart(puc[5]); AwtoPutChar('/'); AwtoPutPart(puc[6]); AwtoPutChar('/'); AwtoPutPart(puc[7]);
            break;
        default: break;
    }
    AwtoSyncTxt(usRow - 1, 1);
AwtoLnNext:
    if(AwtoLnJoins(puc, s_ucLnJ) != 0)
    {
        AwtoPutStr(AWTO_LN_MON(puc[0], puc[1]) ? ", " : " | ");     // heartbeat fields read as one sentence (#416)
        s_ucLnJ = AWTO_SYNC_NEXT(s_ucLnJ);
        s_ucLnJoinN++;
        puc = AwtoSyncAt(s_ucLnJ);
        usRow = AwtoSyncRow(puc[0], puc[1]);
        ulV = ((DWORD)puc[4] << 24) | ((DWORD)puc[5] << 16) | ((WORD)puc[6] << 8) | puc[7];
        goto AwtoLnPart;
    }
    if(s_ucLnStart != 0)
    {
        AwtoPutStr(" started");                 // Dan 2026-11-27: the red row names the start (#358)
        if(s_usLnHid != 0)
        {
            AwtoPutStr(" (");
            AwtoPutNum(s_usLnHid, 1);
            AwtoPutStr(" lines not shown)");         // the episode's start row stays first; the lines are in the DDR (synclog --dram)
        }
        AwtoPutChar(' ');
        while(d_s_ucAwtoLen < s_ucAwtoCols)
        {
            AwtoPutChar('-');                   // the red rule to the row end (ASCII font: no box-drawing glyph)
        }
    }
}
#undef ulV
#undef usMs

static BYTE AwtoSrcStyle(BYTE ucI)
{
    return (ucI == AwtoSrcSel()) ? AWTO_T_STYLE_ONACC : AWTO_T_STYLE_TEXT;
}

static BYTE AwtoPsValue(BYTE ucR, WORD usDt)    // current value of signal row ucR; usDt = ms since the last poll (cnt rows)
{
    BYTE ucPort = _D1_INPUT_PORT + tAwtoPsPort[ucR];
    WORD usA = tAwtoPsA[ucR];
    BYTE ucV;

    switch(tAwtoPsSrc[ucR])
    {
        case AWTO_PS_SRC_IN:
            ucV = g_stAwtoGpio.ucIn[usA];
            return (tAwtoPsB[ucR] != 0) ? (ucV == 0) : (ucV != 0);
        case AWTO_PS_SRC_CNT:
            ucV = g_pucAwtoInCnt[usA] - s_pucSrcCnt[usA];
            s_pucSrcCnt[usA] = g_pucAwtoInCnt[usA];
            return (usDt == 0) ? 0 : (BYTE)(((DWORD)ucV * 1000 + usDt / 2) / usDt);
        case AWTO_PS_SRC_XREG:
            return ((ScalerGetByte(usA) & tAwtoPsB[ucR]) != 0);
        case AWTO_PS_SRC_CABLE:
            return SysSourceGetCableDetect(ucPort);
        case AWTO_PS_SRC_DDC:
            return AwtoDdcLive(tAwtoPsPort[ucR]);
        default:
            return (AwtoTmdsIdleKhz((BYTE)usA) != 0);
    }
}

static void AwtoPsField(BYTE ucR, BYTE ucV, BYTE ucStyle)    // value of signal row ucR at its column
{
    AwtoFieldBegin();
    if(tAwtoPsSrc[ucR] == AWTO_PS_SRC_CNT)
    {
        AwtoPutNum(ucV, 1);
        AwtoPutStr("/s");
        AwtoPutCol(5);
    }
    else
    {
        AwtoPutChar((ucV != 0) ? '+' : '-');
    }
    AwtoFieldEnd(AWTO_SRC_PROW(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR])) + 1, tAwtoPsCol[ucR], ucStyle);
}

// Rate of a port: the active port's timing, the measured timing while syncing, else what its receiver has without a switch.
static void AwtoSrcRate(BYTE ucPort)
{
    DWORD ulK;

    if((ucPort == SysSourceGetInputPort()) && (SysModeGetModeState() == _MODE_STATUS_ACTIVE))
    {
        AwtoPutNum(GET_INPUT_TIMING_HWIDTH(), 1);
        AwtoPutChar('x');
        AwtoPutNum(GET_INPUT_TIMING_VHEIGHT(), 1);
        AwtoPutChar(' ');
        if(g_stAwtoFreq.ucValid != 0)
        {
            AwtoPutMilli(g_stAwtoFreq.ulVFreqmHz);
            AwtoPutStr("Hz ");
            AwtoPutMilli(g_stAwtoFreq.ulPclkHz / 1000);
            AwtoPutStr("MHz");
            return;
        }
        AwtoPutTenths(GET_INPUT_TIMING_VFREQ());
        AwtoPutStr("Hz ");
        AwtoPutTenths(ScalerSyncGetInputPixelClk());
        AwtoPutStr("MHz");
        return;
    }
#if(_DP_SUPPORT == _ON)
    if(AwtoPortIsDp(ucPort) != 0)
    {
        ulK = ScalerDpGetLaneCount(ucPort);
        if((ulK == 0) || (SysSourceGetCableDetect(ucPort) == _FALSE))
        {
            AwtoCardTxt(AWTO_CT_NOLINK);
            return;
        }
        AwtoCardTxt(AWTO_CT_TRAINED);
        AwtoPutChar(' ');
        AwtoPutDpRate(ScalerDpGetLinkRate(ucPort), (BYTE)ulK);       // DPCD 100h / 101h: the last training, not live lock
        return;
    }
#endif
    ulK = AwtoTmdsIdleKhz((ucPort == _D2_INPUT_PORT) ? 0x71 : 0x72);
    if(ulK == 0)
    {
        AwtoPutChar('-');
        return;
    }
    AwtoCardTxt(AWTO_CT_TMDS);
    AwtoPutTenths((ulK + 50) / 100);
    AwtoCardTxt(AWTO_CT_HZ + 2);
}

static WORD AwtoSrcRateKey(BYTE ucPort)         // cheap change key of what AwtoSrcRate prints (no text, no division)
{
    if((ucPort == SysSourceGetInputPort()) && (SysModeGetModeState() == _MODE_STATUS_ACTIVE))
    {
        if(g_stAwtoFreq.ucValid != 0)
        {
            return 0x8000 ^ GET_INPUT_TIMING_HWIDTH() ^ (GET_INPUT_TIMING_VHEIGHT() << 4) ^ (WORD)g_stAwtoFreq.ulVFreqmHz ^
                   (WORD)(g_stAwtoFreq.ulPclkHz >> 10);
        }
        return 0x8001 ^ GET_INPUT_TIMING_HWIDTH() ^ (GET_INPUT_TIMING_VHEIGHT() << 4) ^ GET_INPUT_TIMING_VFREQ();
    }
#if(_DP_SUPPORT == _ON)
    if(AwtoPortIsDp(ucPort) != 0)
    {
        return 0x4000 | ((WORD)SysSourceGetCableDetect(ucPort) << 13) | ((WORD)ScalerDpGetLaneCount(ucPort) << 8) |
               ScalerDpGetLinkRate(ucPort);
    }
#endif
    return (WORD)(AwtoTmdsIdleKhz((ucPort == _D2_INPUT_PORT) ? 0x71 : 0x72) >> 6);    // 64 kHz steps: count noise is no change
}

// Port item i: state, stage, rate fields; bAll = draw even if unchanged (full draw).
static void AwtoSrcPortFields(BYTE ucI, bit bAll)
{
    BYTE ucPort = AwtoSrcPort(ucI);
    BYTE ucK = ucPort - _D1_INPUT_PORT;
    BYTE ucStyle = AwtoSrcStyle(ucI);
    BYTE ucV;
    WORD usKey;

    ucV = ui_port_state(ucK);
    if((bAll != 0) || (ucV != s_pucSrcSt[ucK]))
    {
        s_pucSrcSt[ucK] = ucV;
        AwtoFieldBegin();
        AwtoCardTxt((ucV == AWTO_UPS_DISABLED) ? AWTO_CT_DISABLED : (AWTO_CT_STATE + ucV));
        AwtoPutCol(10);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI), AWTO_SRC_STATE_COL, (ucStyle == AWTO_T_STYLE_ONACC) ? ucStyle : ((ucV == 3) ? AWTO_T_STYLE_TEXT : AWTO_T_STYLE_DIM));
    }
    ucV = AwtoSyncStage(ucPort);
    if((bAll != 0) || (ucV != s_pucSrcStage[ucK]))
    {
        s_pucSrcStage[ucK] = ucV;
        AwtoFieldBegin();
        AwtoCardTxt(AWTO_CT_STAGE + ucV);
        AwtoPutCol(AWTO_SRC_RATE_COL - AWTO_SRC_STAGE_COL);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI) + 2, AWTO_SRC_STAGE_COL, ucStyle);
    }
    usKey = AwtoSrcRateKey(ucPort);
    if((bAll != 0) || (usKey != s_pusSrcRate[ucK]))
    {
        s_pusSrcRate[ucK] = usKey;
        AwtoFieldBegin();
        AwtoSrcRate(ucPort);
        AwtoPutCol(AWTO_SRC_RATE_W);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI) + 2, AWTO_SRC_RATE_COL, ucStyle);
    }
}

static void AwtoSrcSigs(bit bAll, WORD usDt)
{
    BYTE ucR, ucV;

    for(ucR = 0; ucR < AWTO_PS_N; ucR++)
    {
        ucV = AwtoPsValue(ucR, usDt);
        if((bAll != 0) || (ucV != s_pucSrcSig[ucR]))
        {
            s_pucSrcSig[ucR] = ucV;
            AwtoPsField(ucR, ucV, AwtoSrcStyle(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR])));
        }
    }
}

static void AwtoSrcLog(void)                    // the last AWTO_SRC_LOGN lines of the current episode
{
    BYTE ucSeq = g_stAwtoSync.ucSeq;
    BYTE ucN = AWTO_SYNC_BACK(ucSeq, g_stAwtoSync.ucEpSeq);
    BYTE ucL;

    s_ucSrcLogSeq = ucSeq;
    if(ucN > AWTO_SRC_LOGN)
    {
        ucN = AWTO_SRC_LOGN;
    }
    s_ucLnWide = 0;                             // the 46-cell pane keeps "nnnnn:"
    s_ucFitMode = AWTO_FIT_OFF;                 // log lines are clipped to the pane by design
    for(ucL = 0; ucL < AWTO_SRC_LOGN; ucL++)
    {
        if(ucL < ucN)
        {
            AwtoSyncLine(AWTO_SYNC_BACK(ucSeq, ucN - ucL));
        }
        AwtoTextLine(AWTO_SRC_LOGHDR + 1 + ucL, AWTO_T_STYLE_DIM);
    }
    s_ucFitMode = AWTO_FIT_FRAME;
    s_ucLnWide = 1;
}

// Port item i: its input icon (16 px DP / HDMI, #265 m99) in cells ucCol, ucCol + 1 of row ucRow; 8 px fonts only (else the cells stay blank)
#define AWTO_SRC_ICON_GAP   "   "               // cells 1..3 before the port name: icon + a space
static void AwtoPortIcon(BYTE ucI, BYTE ucRow, BYTE ucCol, BYTE ucStyle)
{
    BYTE ucIcon = ((tAwtoSrcType[ucI - 1] & 0x0F) == _PORT_DP) ? AWTO_ICON_DP : AWTO_ICON_HDMI;

    if(osd_icons_load() == 0)
    {
        return;
    }
    s_pcAwtoRow[1] = osd_icon_tile(ucIcon, AWTO_ICON_SMALL);      // after AwtoTextLine: cell 0 stays ' ' for the next row
    s_pcAwtoRow[2] = osd_icon_tile(ucIcon, AWTO_ICON_SMALL + 1);
    osd_tc_cells(s_ucPanelRow + ucRow, s_ucPanelCol + ucCol, (BYTE __xdata *)&s_pcAwtoRow[1], 2, ucStyle);
}

static void AwtoSourceRows(void)                // Auto, then each port with its state, signals, stage and rate; the log
{
    BYTE ucSel = AwtoSrcSel();
    BYTE ucI, ucR;

    ucR = (ucSel == 0) ? AWTO_SRC_ROW0 : AWTO_SRC_PROW(ucSel);
    osd_tc_bar(AWTO_WIN_HL, 2, (WORD)ucR * osd_rh, (WORD)AWTO_SRC_COLS * osd_cw - 3,
               (WORD)(ucR + ((ucSel == 0) ? 1 : 3)) * osd_rh - 1, 1);
    for(ucI = 0; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if(ucI == 0)
        {
            AwtoCardTxt(AWTO_CT_AUTO);
            AwtoTextLine(AWTO_SRC_ROW0, AwtoSrcStyle(0));
            continue;
        }
        AwtoPutStr(AWTO_SRC_ICON_GAP);
        AwtoPortName(AwtoSrcPort(ucI));
        AwtoTextLine(AWTO_SRC_PROW(ucI), AwtoSrcStyle(ucI));
        AwtoPortIcon(ucI, AWTO_SRC_PROW(ucI), 1, AwtoSrcStyle(ucI));
        for(ucR = 0; ucR < AWTO_PS_N; ucR++)          // signal labels; values follow
        {
            if(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR]) == ucI)
            {
                AwtoPutCol(tAwtoPsLblCol[ucR]);
                AwtoPsLbl(ucR);
            }
        }
        AwtoTextLine(AWTO_SRC_PROW(ucI) + 1, AwtoSrcStyle(ucI));
        AwtoTextLine(AWTO_SRC_PROW(ucI) + 2, AwtoSrcStyle(ucI));
        AwtoSrcPortFields(ucI, 1);
    }
    AwtoSrcSigs(1, 0);
    AwtoCardTxt(AWTO_CT_SYNCLOG);
    AwtoTextLine(AWTO_SRC_LOGHDR, AWTO_T_STYLE_TEXT);
    AwtoSrcLog();
    s_usSrcPoll = ((WORD)AwtoMs());
}

static bit AwtoSourceNoPicture(void)            // power saving / no signal / no support: the SDK hands back to its pop-up timers
{
    BYTE ucMode = SysModeGetModeState();

    return ((ucMode == _MODE_STATUS_POWER_SAVING) || (ucMode == _MODE_STATUS_NOSIGNAL) || (ucMode == _MODE_STATUS_NOSUPPORT));
}

// #139 the selector stays open until a choice or a cancel. With no picture the monitor must still sleep: after
// AWTO_SRC_SLEEP_SEC without a key, the SDK power-saving card (2 s) and power saving. With a picture: no timer.
static void AwtoSrcSleepArm(void)
{
    if(AwtoSourceNoPicture() == _TRUE)
    {
        ScalerTimerReactiveTimerEvent(SEC(AWTO_SRC_SLEEP_SEC), _USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
    else
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
}

// The one way in (SOURCE, OSD event 7 = no signal / wake): preset to the current input (Auto while auto-scanning).
// Opening alone arms no idle commit: the selector stays (#139) until a step key starts the AWTO_SRC_IDLE_COMMIT_MS wait.
void AwtoSourceOpen(BYTE ucWhy)
{
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
    if(SysSourceGetScanType() == _SOURCE_SWITCH_AUTO_IN_GROUP)
    {
        SET_OSD_INPUT_PORT_OSD_ITEM(_OSD_INPUT_AUTO);
    }
    else
    {
        SET_OSD_INPUT_PORT_OSD_ITEM(AwtoSrcItem(SysSourceGetInputPort()));
    }
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_GO_TO_POWER_SAVING);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_CABLE);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_SIGNAL);
    AwtoSrcSleepArm();
    SET_OSD_STATE(_MENU_HOTKEY_SOURCE);
    OsdFuncSetOsdItemFlag();
    d_g_usBackupValue = GET_OSD_INPUT_PORT_OSD_ITEM();
    AwtoSrcRing(ucWhy, d_g_usBackupValue);
    AwtoCardOpenW(AWTO_SRC_COLS, AWTO_SRC_LINES, AWTO_CT_INPUT);
    AwtoSourceRows();
    AwtoCardShow();
    UserCommonInterfacePanelPowerAction(AWTO_PNL_REQ(_BACKLIGHT_ON, AWTO_PNL_BY_SELECTOR));
}

static void AwtoSourceStep(bit bBack)
{
    BYTE ucSel = AwtoSrcSel();

    if(bBack != 0)
    {
        ucSel = (ucSel == 0) ? AWTO_SRC_PORTS : (ucSel - 1);
    }
    else
    {
        ucSel = (ucSel == AWTO_SRC_PORTS) ? 0 : (ucSel + 1);
    }
    AwtoSrcSet(ucSel);
}

static void AwtoSourceClose(void)
{
    if(AwtoSourceNoPicture() == _TRUE)
    {
        ScalerTimerReactiveTimerEvent(SEC(0), _USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
    else
    {
        OsdDispDisableOsd();
    }
}

// Auto source select (#132): the selector's Auto row and the AUTO key with nothing open. The SDK auto search takes the first input
// with a signal; the scan type is stored at the gate ("Saving to memory"). ucWho = AWTO_SYS_BY_* of the request line.
void AwtoSourceAuto(BYTE ucWho)
{
    SET_OSD_INPUT_PORT_OSD_ITEM(_OSD_INPUT_AUTO);
    AwtoNoCableHold(0);
    AwtoSyncBegin(AWTO_SYNC_K_SWITCH, 0xFF);
    SysSourceSetScanType(_SOURCE_SWITCH_AUTO_IN_GROUP);
    SysMachineRequest(AWTO_SYS_REQ_MODE | _MODE_ACTION_RESET_TO_SEARCH, ucWho);
    UserCommonNVRamSetSystemData(_SOURCE_SCAN_TYPE, SysSourceGetScanType());
    AwtoNvCommitSel();                          // #151: the chosen input is stored at the gate ("Saving to memory")
}

// Take the highlighted item: AUTO key (AWTO_SYS_BY_SELECTOR) or the idle commit (AWTO_SYS_BY_SELECTOR_IDLE).
static void AwtoSourceTake(BYTE ucWho)
{
    BYTE ucItem = GET_OSD_INPUT_PORT_OSD_ITEM();
    BYTE ucPort;

    if(d_g_usBackupValue == ucItem)
    {
        AwtoSrcRing((ucWho == AWTO_SYS_BY_SELECTOR_IDLE) ? AWTO_SEL_EV_KEPT_IDLE : AWTO_SEL_EV_KEPT_AUTO, ucItem);
        AwtoSourceClose();
    }
    else if(ucItem == _OSD_INPUT_AUTO)
    {
        AwtoSourceAuto(ucWho);
    }
    else
    {
        ucPort = (ucItem >= _OSD_INPUT_D0) ? (ucItem - _OSD_INPUT_D0 + _D0_INPUT_PORT) : _NO_INPUT_PORT;
        if(ucPort == _NO_INPUT_PORT)
        {
            AwtoSyncPush(AWTO_SYNC_EV_SEL, AWTO_SEL_EV_NOPORT, ucItem);    // not a port of this board: the selector stays up
            return;
        }
        if(AwtoPortCable(ucPort) == _FALSE)
        {
            AwtoSwEvent(AWTO_SW_EV_DEADPORT, 4);    // no cable on the chosen port: taken anyway (Dan 2026-11-19), auto search held off
            AwtoSrcRing(AWTO_SEL_EV_NOCABLE, ucItem);
            AwtoNoCableHold(ucPort);
        }
        else
        {
            AwtoNoCableHold(0);
        }
        AWTO_DDC_SELECT(ucPort);
        AwtoPortSelect(ucPort, AWTO_PORT_WHY_SELECTOR);     // #81: a disabled port is enabled (stored), then the switch
        SET_FORCE_POW_SAV_STATUS(_FALSE);
        SysSourceSwitchInputPort(ucPort);
        SysSourceSetScanType(_SOURCE_SWITCH_FIXED_PORT);
        g_ucAwtoSelAsk = AWTO_SEL_WHY_SELECTOR;
        SysMachineRequest(AWTO_SYS_REQ_MODE | _MODE_ACTION_RESET_TO_SEARCH, ucWho);
        UserCommonNVRamSetSystemData(_SEARCH_PORT, SysSourceGetInputPort());
        UserCommonNVRamSetSystemData(_SOURCE_SCAN_TYPE, SysSourceGetScanType());
        AwtoNvCommitSel();                      // #151: the chosen input is stored at the gate ("Saving to memory")
    }
    SET_OSD_STATE(_MENU_NONE);
}

void AwtoSourceIdle(void)                       // OSD_DISABLE timer, selector open: no key for AWTO_SRC_IDLE_COMMIT_MS
{
    AwtoSourceTake(AWTO_SYS_BY_SELECTOR_IDLE);
}

// SDK OSD reset (mode reset, signal back in no signal) with the selector open: a highlighted other input is taken (the
// user's choice, never dropped silently, #132); else one line says what closed it. OsdDispDisableOsd follows in the caller.
void AwtoSourceReset(void)
{
    BYTE ucItem = GET_OSD_INPUT_PORT_OSD_ITEM();

    if(GET_OSD_STATE() != _MENU_HOTKEY_SOURCE)
    {
        return;
    }
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
    if(ucItem != d_g_usBackupValue)
    {
        AwtoSourceTake(AWTO_SYS_BY_SELECTOR_RESET);
        if(GET_OSD_STATE() != _MENU_HOTKEY_SOURCE)
        {
            return;                             // taken: switch + request lines
        }
    }
    AwtoSrcRing(AWTO_SEL_EV_RESET, ucItem);     // nothing to take, or the take refused (its line came first)
}

// Selector open (_MENU_HOTKEY_SOURCE), key from the key router (#129). Roles as before #132: AUTO takes, MENU cancels.
// SOURCE / UP step forward, DOWN back (wrap); every step restarts the idle commit.
void AwtoSourceKey(BYTE ucKey)
{
    if((ucKey == _RIGHT_KEY_MESSAGE) || (ucKey == _LEFT_KEY_MESSAGE) || (ucKey == AWTO_KEY_MSG_SOURCE))
    {
        AwtoSourceStep(ucKey == _LEFT_KEY_MESSAGE);
        AwtoSourceRows();
        AwtoSrcSleepArm();                      // #151: a step is never stored
        ScalerTimerReactiveTimerEvent(AWTO_SRC_IDLE_COMMIT_MS, _USER_TIMER_EVENT_OSD_DISABLE);
    }
    else if(ucKey == _EXIT_KEY_MESSAGE)        // MENU: cancel, the choice goes back
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
        if(d_g_usBackupValue != GET_OSD_INPUT_PORT_OSD_ITEM())
        {
            SET_OSD_INPUT_PORT_OSD_ITEM(d_g_usBackupValue);
        }
        AwtoSrcRing(AWTO_SEL_EV_CANCEL, d_g_usBackupValue);
        AwtoSourceClose();
    }
    else if(ucKey == _MENU_KEY_MESSAGE)        // AUTO: take the choice now
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
        AwtoSourceTake(AWTO_SYS_BY_SELECTOR);
    }
}

//---- backlight bar (#132): UP / DOWN with a picture and nothing open. One card row: bar (OSD windows) + value. ----
extern void osd_tc_bar_off(BYTE ucWin);
#define AWTO_BL_ROW         AWTO_CARD_ROW0
#define AWTO_BL_BAR_COL     1                   // bar: cells 1..AWTO_BL_VAL_COL - 2, value right of it
#define AWTO_BL_VAL_COL     23
#define AWTO_BL_VAL_W       4                   // "100%"
#define AWTO_BL_MAX         100                 // registry brightness max (percent)
#define AWTO_WIN_BL_EDGE    3                   // bar outline (accent), inside (surface), fill (accent): above the card windows 0..2
#define AWTO_WIN_BL_IN      4
#define AWTO_WIN_BL_FILL    5
#define AWTO_BL_X0          ((WORD)AWTO_BL_BAR_COL * osd_cw)
#define AWTO_BL_X1          ((WORD)(AWTO_BL_VAL_COL - 1) * osd_cw - 1)
#define AWTO_BL_Y0          ((WORD)AWTO_BL_ROW * osd_rh + 3)
#define AWTO_BL_Y1          ((WORD)(AWTO_BL_ROW + 1) * osd_rh - 4)
#define AWTO_BL_INSET       3                   // fill inset from the outline, px (1 px edge, 2 px surface gap)

static void AwtoBlDraw(void)                    // fill width and value text of the stored backlight
{
    BYTE ucV = (BYTE)AWTO_SET(BRIGHTNESS);
    WORD usW = (AWTO_BL_X1 - AWTO_BL_X0 - 2 * AWTO_BL_INSET) * ucV / AWTO_BL_MAX;

    if(usW == 0)
    {
        osd_tc_bar_off(AWTO_WIN_BL_FILL);
    }
    else
    {
        osd_tc_bar(AWTO_WIN_BL_FILL, AWTO_BL_X0 + AWTO_BL_INSET, AWTO_BL_Y0 + AWTO_BL_INSET, AWTO_BL_X0 + AWTO_BL_INSET + usW - 1,
                   AWTO_BL_Y1 - AWTO_BL_INSET, AWTO_BAR_ACCENT);
    }
    AwtoFieldBegin();
    AwtoPutNum(ucV, 1);
    AwtoPutChar('%');
    AwtoPutCol(AWTO_BL_VAL_W);
    AwtoFieldEnd(AWTO_BL_ROW, AWTO_BL_VAL_COL, AWTO_T_STYLE_TEXT);
}

void AwtoBlKey(BYTE ucKey)                      // UP = brighter, DOWN = darker; the first press opens the bar
{
    extern unsigned char set_put(unsigned char ucId, int iV, unsigned char ucNow);

    if(GET_OSD_STATE() != _MENU_HOTKEY_BACKLIGHT)
    {
        AwtoCardOpen(AWTO_CARD_ROW0 + 2, AWTO_CT_BACKLIGHT);
        osd_tc_bar(AWTO_WIN_BL_EDGE, AWTO_BL_X0, AWTO_BL_Y0, AWTO_BL_X1, AWTO_BL_Y1, AWTO_BAR_ACCENT);
        osd_tc_bar(AWTO_WIN_BL_IN, AWTO_BL_X0 + 1, AWTO_BL_Y0 + 1, AWTO_BL_X1 - 1, AWTO_BL_Y1 - 1, AWTO_BAR_SURFACE);
        AwtoTextLine(AWTO_BL_ROW, AWTO_T_STYLE_TEXT);
        SET_OSD_STATE(_MENU_HOTKEY_BACKLIGHT);
    }
    set_put(AWTO_SET_BRIGHTNESS, AWTO_SET(BRIGHTNESS) + ((ucKey == _RIGHT_KEY_MESSAGE) ? AWTO_BL_KEY_STEP : -AWTO_BL_KEY_STEP), 1);
    AwtoBlDraw();
    AwtoCardShow();
}

void AwtoResetCard(BYTE ucSec)                  // #132 item 7: a key held AWTO_KEY_RESET_WARN_MS; ucSec = seconds left
{
    OsdDispDisableOsd();
    AwtoCardOpen(AWTO_CARD_ROW0 + 2, AWTO_CT_RESET);
    AwtoCardTxt(AWTO_CT_IN);
    AwtoPutNum(ucSec, 1);
    AwtoCardTxt(AWTO_CT_IN + 1);
    AwtoCardCentre(AWTO_CARD_ROW0, AWTO_T_STYLE_TEXT);
    AwtoCardShow();
    SET_OSD_STATE(_MENU_NONE);
}

void AwtoBlClose(void)                          // another key: the bar goes first (OsdDispDisableOsd commits the value)
{
    OsdDispDisableOsd();
}

// #139 console auto-open: once per episode, when the screen is ours to take (no menu / selector / logo / hold) and the
// episode has settled (ACTIVE / no signal / no support / power saving): opening it never delays the sync. Setting: registry
// console_mode (id 110: Off / Until signal / Always, #218); g_ucAwtoSyncCon = 0 also stops it (test harness, fw_sim osd_render.Session).
__xdata BYTE g_ucAwtoSyncCon = 1;
__xdata BYTE g_ucAwtoConAuto;                   // the console open now opened itself (not UP+DOWN / test cmd): SOURCE passes (#132)

BYTE AwtoConMode(void)                          // after a flash Off acts as Until signal: the log shows AWTO_CON_FLASH_HOLD_MS (Dan 2026-12-09)
{
    BYTE ucM = AWTO_SET(CONSOLE_MODE);

    return ((g_ucAwtoPostFlash != 0) && (ucM == AWTO_CON_MODE_OFF)) ? AWTO_CON_MODE_UNTIL : ucM;
}

static void AwtoSyncConPoll(void)
{
    if(g_stAwtoSync.ucOpenReq == 0)
    {
        return;
    }
    if(g_stAwtoSync.ucOpenReq == AWTO_SYNC_OPEN_KEY)    // #132 UP+DOWN wake: waits through the wake, only POWER off drops it
    {
        if(SysPowerGetPowerStatus() == _POWER_STATUS_OFF)
        {
            g_stAwtoSync.ucOpenReq = 0;
            return;
        }
    }
    else if((g_ucAwtoSyncCon == 0) || (AwtoConMode() == AWTO_CON_MODE_OFF) || (GET_OSD_STATE() == _MENU_HOTKEY_SOURCE) ||
            (SysPowerGetPowerStatus() == _POWER_STATUS_OFF) || (SysPowerGetPowerStatus() == _POWER_STATUS_SAVING))
    {
        g_stAwtoSync.ucOpenReq = 0;             // off, the selector's log pane shows it, or no screen
        return;
    }
    if(g_stAwtoSync.ucDone == 0)
    {
        return;                                 // every episode ends in one of the settled modes (search time-outs)
    }
    if((d_s_ucConOpen != 0) && (AwtoConLost() == 0))
    {
        BYTE ucP = d_s_ucConOpen;                 // open since power-on: display setting's panel cycle blanks the OSD;

        g_stAwtoSync.ucOpenReq = 0;             // redraw it as UP+DOWN opens it (re-applying the scroll alone stayed blank)
        d_s_ucConOpen = 0;
        if(ucP == AWTO_CON_MAIN)
        {
            osd_tc_b_keep(g_ucAwtoMapB);        // the map B card stays through this redraw (#357); the last step ends the keep
            AWTO_CON_STEP_BEGIN();              // stepped as at power-on (#311)
        }
        else
        {
            AwtoDiagConsole(ucP);
        }
        return;
    }
    if((SysPowerGetPowerStatus() != _POWER_STATUS_NORMAL) || (GET_OSD_STATE() != _MENU_NONE) || (g_ucAwtoMenuOn != 0) || AWTO_KEY_TEST_ON() ||
       (isr_g_stAwtoDiag.ucHold != 0))
    {
        return;
    }
    g_ucAwtoConAuto = (g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY);
    g_stAwtoSync.ucOpenReq = 0;
    AwtoSyncPush(AWTO_SYNC_EV_CONSOLE, 0, 0);
    AwtoDiagConsole(1);                         // its log backfills the episode (AwtoConLogInit)
}

#if(_AWTO_BOOT_PANEL_EARLY == _ON)
// #144 power-on, mode INITIAL (RTD2014Osd.c, before the panel comes on), and a source-event wake (fw/log/sync.c): the
// console with the live log, no logo.
// The auto-open request stays: at the settled mode AwtoSyncConPoll reopens it if display setting took the OSD.
void AwtoBootConsole(void)
{
    if((g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY) && ((g_ucAwtoSyncCon == 0) || (AwtoConMode() == AWTO_CON_MODE_OFF)))
    {
        return;
    }
    if((g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY) && (AwtoConMode() == AWTO_CON_MODE_UNTIL))
    {
        return;                                 // #216: not before the picture (its draw holds the input search 343 ms); the settled-episode open draws it from the ring
    }
    ScalerDDomainBackgroundEnable(_ENABLE);    // black frame under the OSD: also the short T3 (own pattern) at panel on
    AwtoSyncPush(AWTO_SYNC_EV_CONSOLE, 0, 0);
    d_s_ucConOpen = 0;                            // wake: power saving lost the OSD of a console left open; draw it anew
    AWTO_CON_STEP_BEGIN();
    while(g_ucAwtoConStep <= AWTO_CON_INIT_STEPS)      // menu close .. font: each step < 10 ms, run in this INITIAL pass; windows follow, one per pass
    {
        AwtoConStepRun();
    }
    g_ucAwtoConAuto = (g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY);
}
#endif

// console_mode Until signal: the console that opened itself closes AWTO_CON_HOLD_MS after the picture came (mode ACTIVE), on the
// boot after a flash AWTO_CON_FLASH_HOLD_MS; any other mode state (no signal, no support, search) keeps it open and restarts the hold.
static __xdata DWORD s_ulConActive;
static __xdata BYTE s_ucConHold;
static void AwtoConAutoClose(void)
{
    if((d_s_ucConOpen != AWTO_CON_MAIN) || (g_ucAwtoConAuto == 0) || (AwtoConMode() != AWTO_CON_MODE_UNTIL) ||
       (SysModeGetModeState() != _MODE_STATUS_ACTIVE))
    {
        s_ucConHold = 0;
        return;
    }
    if(s_ucConHold == 0)
    {
        s_ucConHold = 1;
        s_ulConActive = AwtoMs();
    }
    else if((AwtoMs() - s_ulConActive) >= ((g_ucAwtoPostFlash != 0) ? AWTO_CON_FLASH_HOLD_MS : AWTO_CON_HOLD_MS))
    {
        s_ucConHold = 0;
        AwtoSyncPush(AWTO_SYNC_EV_SEL, (g_ucAwtoPostFlash != 0) ? AWTO_SEL_EV_CON_FLASH : AWTO_SEL_EV_CON_DONE, 0xFF);
        g_ucAwtoPostFlash = 0;
        AwtoDiagConsole(0);
        g_ucAwtoConAuto = 0;
    }
}

// Every main-loop pass (AwtoGpioPoll): console log lines, auto-open, selector fields every AWTO_SRC_POLL_MS.
static __xdata BYTE s_ucPfChecked;             // AwtoPostFlashCheck done this boot (first pass)

void AwtoOsdSyncPoll(void)
{
    WORD usDt;                                  // ms since the last selector poll (XDATA local: one WORD, #157 merge)
    BYTE ucI;

    if(s_ucPfChecked == 0)
    {
        s_ucPfChecked = 1;
        AwtoPostFlashCheck();                   // before the episode settles: the auto-open reads g_ucAwtoPostFlash
    }

    if(g_ucAwtoConStep != 0)
    {
        AwtoConStepRun();                       // boot / wake open: one step this pass, nothing else touches the OSD meanwhile
        if(g_ucAwtoConStep != 0)
        {
            return;
        }
    }
    if(d_s_ucConOpen != 0)
    {
        if(s_ucConRedraw != 0)                  // terminal reached the roll-up limit: one full redraw, then it rolls again
        {
            d_s_ucConOpen = 0;
            AwtoDiagConsole(AWTO_CON_MAIN);
        }
        AwtoConLogSync();
        AwtoConTitlePoll();                     // #157 live title fields
    }
    if((g_ucAwtoMapB != 0) && (s_usCardBLimMs != 0) && ((isr_g_stAwtoDiag.ucHold & AWTO_HOLD_INFO) == 0) &&
       ((WORD)((WORD)AwtoMs() - s_usCardOpenMs) >= s_usCardBLimMs))
    {
        s_usCardBLimMs = 0;
        osd_tc_b_off(AWTO_CARD_MAPB_TIMEOUT);   // #357: the card's own time ran out; the console stays
    }
    if(s_ucFitCut != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_CARD, AWTO_CARD_ROW_CUT, (WORD)s_ucFitCut);
        s_ucFitCut = 0;
    }
    AwtoSyncConPoll();
    AwtoConAutoClose();
    if((GET_OSD_STATE() != _MENU_HOTKEY_SOURCE) || (g_ucOsdWidth != AWTO_SRC_COLS))
    {
        return;
    }
    usDt = ((WORD)AwtoMs()) - s_usSrcPoll;
    if(usDt < AWTO_SRC_POLL_MS)
    {
        return;
    }
    s_usSrcPoll += usDt;
    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        AwtoSrcPortFields(ucI, 0);
    }
    AwtoSrcSigs(0, usDt);
    if(s_ucSrcLogSeq != g_stAwtoSync.ucSeq)
    {
        AwtoSrcLog();
    }
}

//---- message cards (#124) ----
static void AwtoInfoLabel(BYTE ucT)
{
    AwtoCardTxt(ucT);
    AwtoPutCol(AWTO_INFO_VAL_COL);
}

static void AwtoInfoTenths(WORD usV)            // SDK 0.1-unit value (no exact measurement yet), as the awto menu shows it
{
    AwtoPutNum(usV / 10, 1);
    AwtoPutChar('.');
    AwtoPutNum(usV % 10, 1);
}

// Input information (DOWN, mode ACTIVE; Dan 2026-12-09, #357): timing, colour, link, how and how fast it was found, the build,
// then every board port with its state, the input on screen marked. Exact frequencies from awto_freq (#34) when measured.
static void AwtoInfoLink(BYTE ucPort)           // DP: lanes + rate; HDMI: version, TMDS ratio, scrambling; DVI
{
    BYTE ucV = AwtoSdKind(ucPort);
    _Bool bScr = 0;

#if(_DP_SUPPORT == _ON)
    if(ucV == AWTO_SD_KIND_DP)
    {
        AwtoPutNum(ScalerDpGetLaneCount(ucPort), 1);
        AwtoCardTxt(AWTO_CT_LANES);
        ucV = ScalerDpGetLinkRate(ucPort);
        if(ucV == _DP_LINK_RBR) AwtoCardTxt(AWTO_CT_RBR);
        else if(ucV == _DP_LINK_HBR) AwtoCardTxt(AWTO_CT_RBR + 1);
        else if(ucV == _DP_LINK_HBR2) AwtoCardTxt(AWTO_CT_RBR + 2);
        else if(ucV == _DP_LINK_HBR3) AwtoCardTxt(AWTO_CT_HBR3);
        else AwtoPutHex2(ucV);
        return;
    }
#endif
    if(ucV == 0)
    {
        AwtoPutStr("DVI");
        return;
    }
    if(ucPort == _D2_INPUT_PORT)
    {
        bScr = (ScalerGetBit(AWTO_R_P71_HDMI_CTRL_01, AWTO_F_P71_HDMI_CTRL_01_SCRAM_DET) != 0);
    }
    else if(ucPort == _D3_INPUT_PORT)
    {
        bScr = (ScalerGetBit(AWTO_R_P72_HDMI_CTRL_01, AWTO_F_P72_HDMI_CTRL_01_SCRAM_DET) != 0);
    }
    AwtoPutStr(((ucV == 2) || (bScr != 0)) ? "2.0" : "1.4");     // scrambling = HDMI 2.0 (SCDC), also below 340 MHz at 1:10
    AwtoPutStr((ucV == 2) ? " 1:40" : " 1:10");
    if(bScr != 0)
    {
        AwtoPutStr(" scrambled");
    }
}

static void AwtoInfoCard(void)
{
    BYTE ucPort = SysSourceGetInputPort();
    BYTE ucRow = AWTO_CARD_ROW0;
    BYTE ucI, ucP, ucV;
    _Bool bActive = (SysModeGetModeState() == _MODE_STATUS_ACTIVE);

    AwtoCardOpenW(AWTO_INFO_COLS, AWTO_CARD_ROW0 + (bActive ? AWTO_INFO_ROWS_ACT : AWTO_INFO_ROWS_IDLE) + AWTO_INFO_ROWS_PORTS + 1, AWTO_CT_INFO);
    AwtoInfoLabel(AWTO_CT_INPUT);
    AwtoPortNameFull(ucPort);
    AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
    if(bActive == 0)
    {
        AwtoInfoLabel(AWTO_CT_STATUS);
        AwtoCardTxt(AWTO_CT_STATE + ui_port_state(ucPort - _D1_INPUT_PORT));
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
    }
    else
    {
        AwtoInfoLabel(AWTO_CT_RES);
        AwtoPutNum(GET_INPUT_TIMING_HWIDTH(), 1);
        AwtoPutChar('x');
        AwtoPutNum(GET_INPUT_TIMING_VHEIGHT(), 1);
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_REFRESH);
        if(g_stAwtoFreq.ucValid != 0)
        {
            AwtoPutMilli(g_stAwtoFreq.ulVFreqmHz);
        }
        else
        {
            AwtoInfoTenths(GET_INPUT_TIMING_VFREQ());
        }
        AwtoCardTxt(AWTO_CT_HZ);
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_PCLK);
        if(g_stAwtoFreq.ucValid != 0)
        {
            AwtoPutMilli(g_stAwtoFreq.ulPclkHz / 1000);
        }
        else
        {
            AwtoInfoTenths(ScalerSyncGetInputPixelClk());
        }
        AwtoCardTxt(AWTO_CT_HZ + 2);
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_COLOUR);              // as the format line (AwtoSyncFormat): space, bits per component
        ucV = GET_COLOR_SPACE();
        if(ucV < AWTO_CT_CSPACES)
        {
            AwtoCardTxt(AWTO_CT_CSPACE + ucV);
        }
        else
        {
            AwtoPutHex2(ucV);
        }
        AwtoPutChar(' ');
        AwtoPutNum(GET_COLOR_DEPTH(), 1);
        AwtoPutStr(" bit");
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_LINK);
        AwtoInfoLink(ucPort);
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_FOUND);
        AwtoCardTxt(AWTO_CT_WHY + g_ucAwtoSelWhy);
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
        AwtoInfoLabel(AWTO_CT_SYNCT);               // the sync DONE line's ACTIVE ms (fw/log/sync.c)
        if(g_usAwtoSyncMs == AWTO_SYNC_MS_NONE)
        {
            AwtoPutChar('-');
        }
        else
        {
            AwtoPutNum(g_usAwtoSyncMs, 1);
            AwtoPutStr(" ms");
        }
        AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
    }
    AwtoInfoLabel(AWTO_CT_FW);
    AwtoPutStr(AWTO_FW_TAG);
    AwtoTextLine(ucRow++, AWTO_T_STYLE_TEXT);
    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)  // selector order
    {
        ucP = AwtoSrcPort(ucI);
        if(ucP == ucPort)
        {
            AwtoPutChar(AWTO_INFO_MARK);
        }
        AwtoPutCol(AWTO_INFO_NAME_COL);
        AwtoPortNameFull(ucP);
        AwtoPutCol(AWTO_INFO_PST_COL);
        ucV = ui_port_state(ucP - _D1_INPUT_PORT);
        AwtoCardTxt((ucV == AWTO_UPS_DISABLED) ? AWTO_CT_DISABLED : (AWTO_CT_STATE + ucV));
        ucV = (ucP == ucPort) ? AWTO_T_STYLE_TEXT : AWTO_T_STYLE_DIM;
        AwtoTextLine(ucRow, ucV);
        AwtoPortIcon(ucI, ucRow++, AWTO_INFO_ICON_COL, ucV);
    }
    AwtoCardShow();
}

#ifdef _AWTO_NEW_SETTINGS
// #151 "Saving to memory": up while the flush gate writes after a menu / selector close; off after AWTO_SAVE_CARD_MS
void AwtoSaveCard(void)
{
    s_bCardB = AwtoCardOnCon();
    s_usCardBLimMs = AWTO_SAVE_CARD_MS;
    AwtoCardOpen(AWTO_CARD_ROW0 + 2, AWTO_CT_AWTO);
    AwtoSyncPush(AWTO_SYNC_EV_CARD, AWTO_CT_SAVING, 0);
    AwtoCardTxt(AWTO_CT_SAVING);
    AwtoCardCentre(AWTO_CARD_ROW0, AWTO_T_STYLE_TEXT);
    AwtoCardShow();
    ScalerTimerReactiveTimerEvent(AWTO_SAVE_CARD_MS, _USER_TIMER_EVENT_OSD_DISABLE);
}
#endif

// Every SDK message card: our text card. Fail-safe = No Support (one warning card); switch DDC/CI port names the input (#114).
void OsdDispOsdMessage(EnumOSDDispMsg enumMessage)  // replaces the SDK body (keil2sdcc _K124)
{
    BYTE ucT;

    if((GET_OSD_STATE() == _MENU_HOTKEY_SOURCE) && ((enumMessage == _OSD_DISP_NOSIGNAL_MSG) || (enumMessage == _OSD_DISP_NOCABLE_MSG) ||
                                                   (enumMessage == _OSD_DISP_NOSUPPORT_MSG)))     // no support: #141 q3 (Dan 2026-12-08)
    {
        AwtoSrcSleepArm();                      // #139: the open selector stays (its rows show the state); the SDK's 3 s is not restarted
        AwtoSyncPush(AWTO_SYNC_EV_CARD, 0x80 | AWTO_CARD_SUP_SEL, enumMessage);
        return;
    }
    if(g_ucAwtoConStep != 0)
    {
        s_ucCardPend = enumMessage + 1;         // the console is half open: the card follows it (AwtoConStepRun), in map B
        return;
    }
    s_bCardB = AwtoCardOnCon();                 // #357: beside the open console, in its own map (Dan 2026-11-27)
    s_usCardBLimMs = (enumMessage == _OSD_DISP_INPUT_SIGNAL_MSG) ? SEC(_AWTO_INFO_POPUP_SEC) : 0;     // as the SDK's timers for these cards
    if((s_bCardB == 0) && (enumMessage == _OSD_DISP_INPUT_SIGNAL_MSG) && (d_s_ucConOpen != 0) && (AwtoConLost() == 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_CARD, 0x80 | AWTO_CARD_SUP_CON, enumMessage);
        return;                                 // #144: a console map without the map B room keeps the screen
    }
    if(s_bCardB == 0)
    {
        OsdDispDisableOsd();
    }
    if(enumMessage == _OSD_DISP_INPUT_SIGNAL_MSG)
    {
        AwtoInfoCard();
        return;
    }
    switch(enumMessage)
    {
        case _OSD_DISP_NOSIGNAL_MSG:            ucT = AWTO_CT_NOSIGNAL; break;
        case _OSD_DISP_NOCABLE_MSG:             ucT = AWTO_CT_NOCABLE; break;
        case _OSD_DISP_AUTO_CONFIG_MSG:         ucT = AWTO_CT_AUTOADJ; break;
        case _OSD_DISP_AUTO_COLOR_MSG:          ucT = AWTO_CT_AUTOCOL; break;
        case _OSD_DISP_SWITCH_DDCCI_PORT_MSG:   ucT = AWTO_CT_DDCCI; break;
        case _OSD_DISP_POWER_SAVING_MSG:        ucT = AWTO_CT_PSAVE; break;
        case _OSD_DISP_PANEL_UNIFORMITY_ONOFF_MSG: ucT = AWTO_CT_PANEL; break;
#if(_FREEZE_SUPPORT == _ON)
        case _OSD_DISP_DISABLE_FREEZE_MSG:      ucT = AWTO_CT_FREEZE_OFF; break;
#endif
#if(_DP_MST_SUPPORT == _ON)
        case _OSD_DISP_MST_WARNING_MSG:         ucT = AWTO_CT_NO_MULTISTREAM; break;
#endif
        default:                                ucT = AWTO_CT_NOSUPPORT; break;     // no support, fail-safe
    }
    AwtoCardOpen(AWTO_MSG_ROWS, AWTO_CT_AWTO);
    AwtoSyncPush(AWTO_SYNC_EV_CARD, ucT, 0);
    AwtoCardTxt(ucT);
    if(ucT == AWTO_CT_DDCCI)
    {
        AwtoPortName(SysSourceGetInputPort());
    }
    AwtoCardCentre(AWTO_CARD_ROW0, AWTO_T_STYLE_TEXT);
    if(ucT == AWTO_CT_PANEL)
    {
        AwtoCardTxt(AWTO_CT_ON + ((GET_OSD_PANEL_UNIFORMITY() == _ON) ? 0 : 1));
        AwtoCardCentre(AWTO_CARD_ROW0 + 1, AWTO_T_STYLE_TEXT);
    }
    else if((ucT == AWTO_CT_NOSIGNAL) || (ucT == AWTO_CT_NOCABLE) || (ucT == AWTO_CT_NOSUPPORT))
    {
        AwtoPortName(SysSourceGetInputPort());
        AwtoCardCentre(AWTO_CARD_ROW0 + 1, AWTO_T_STYLE_DIM);
    }
    AwtoCardShow();
}

//---- #39 key test screen: rows of the debug pop-up; redrawn by AwtoKeyScan every AWTO_KEY_REFRESH_MS while open ----
#ifdef _AWTO_NEW_SETTINGS
static void AwtoPutKeys(BYTE ucMask)            // front keys left to right, space separated
{
    if(ucMask == 0)
    {
        AwtoPutStr("NONE");
        return;
    }
    if((ucMask & AWTO_KM_SOURCE) != 0)
    {
        AwtoPutStr("SOURCE ");
    }
    if((ucMask & AWTO_KM_MENU) != 0)
    {
        AwtoPutStr("MENU ");
    }
    if((ucMask & AWTO_KM_DOWN) != 0)
    {
        AwtoPutStr("DOWN ");
    }
    if((ucMask & AWTO_KM_UP) != 0)
    {
        AwtoPutStr("UP ");
    }
    if((ucMask & AWTO_KM_AUTO) != 0)
    {
        AwtoPutStr("AUTO ");
    }
    if((ucMask & AWTO_KM_POWER) != 0)
    {
        AwtoPutStr("POWER");
    }
}

static void AwtoPutKeyMsg(BYTE ucMsg)            // one call per literal: a ?: chain of string literals printed garbage (keys2 render)
{
    if(ucMsg == _EXIT_KEY_MESSAGE)
    {
        AwtoPutStr("MENU");
    }
    else if(ucMsg == _RIGHT_KEY_MESSAGE)
    {
        AwtoPutStr("UP");
    }
    else if(ucMsg == _LEFT_KEY_MESSAGE)
    {
        AwtoPutStr("DOWN");
    }
    else if(ucMsg == _MENU_KEY_MESSAGE)
    {
        AwtoPutStr("AUTO");
    }
    else if(ucMsg == AWTO_KEY_MSG_SOURCE)
    {
        AwtoPutStr("SOURCE");
    }
    else
    {
        AwtoPutStr("NONE");
    }
}

static void AwtoPutAdc(BYTE ucCh, BYTE ucRaw)   // "A0 7C 15 0.484FS": raw hex, 5-bit code, fraction of full scale (reference not in the regdb)
{
    AwtoPutChar('A');
    AwtoPutNum(ucCh, 1);
    AwtoPutStr(" ");
    AwtoPutHex2(ucRaw);
    AwtoPutStr(" ");
    AwtoPutNum(ucRaw >> 3, 2);
    AwtoPutStr(" ");
    AwtoPutMilli((WORD)ucRaw * 125 / 32);       // R / 256 in thousandths
    AwtoPutStr("FS");
}

static BYTE AwtoKeyLetter(BYTE ucI)             // press log entry -> S M D U A P (lower case = injected), '-' = combo, ' ' = empty
{
    BYTE ucMask = g_stAwtoKey.pstLog[ucI].ucMask;
    BYTE ucMsg = g_stAwtoKey.pstLog[ucI].ucMsg;
    BYTE ucL = ' ';

    if(ucMask == 0)
    {
        ucL = (ucMsg == _EXIT_KEY_MESSAGE) ? 'M' : (ucMsg == _RIGHT_KEY_MESSAGE) ? 'U' : (ucMsg == _LEFT_KEY_MESSAGE) ? 'D' :
              (ucMsg == _MENU_KEY_MESSAGE) ? 'A' : (ucMsg == AWTO_KEY_MSG_SOURCE) ? 'S' : ' ';
    }
    else
    {
        ucL = (ucMask == AWTO_KM_SOURCE) ? 'S' : (ucMask == AWTO_KM_MENU) ? 'M' : (ucMask == AWTO_KM_DOWN) ? 'D' :
              (ucMask == AWTO_KM_UP) ? 'U' : (ucMask == AWTO_KM_AUTO) ? 'A' : (ucMask == AWTO_KM_POWER) ? 'P' : '-';
    }
    if(((g_stAwtoKey.pstLog[ucI].ucFlags & AWTO_KEY_F_INJ) != 0) && (ucL >= 'A') && (ucL <= 'Z'))
    {
        ucL += 'a' - 'A';
    }
    return ucL;
}

void AwtoOsdKeyLines(void)
{
    BYTE ucK;

    _Bool bFirst = (g_stAwtoKey.ucDrawn == 0);

    g_stAwtoKey.ucDrawn = 1;
    g_stAwtoKey.ucRedraws++;
    if(AwtoConLost() != 0) return;
    AwtoPanel(1);
    if(bFirst != 0)
    {
        AwtoPutCol(1);
        AwtoPutStr("KEY TEST");
        AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
    }

    AwtoPutAdc(0, g_stAwtoKey.ucA0);
    AwtoShowLine(_OSD_MESSAGE_ROW_START, _PFONT_PAGE_0);
    AwtoPutAdc(1, g_stAwtoKey.ucA1);
    AwtoPutStr(" P30 ");                         // the POWER pin: 1 idle, 0 = pressed
    AwtoPutNum(g_stAwtoKey.ucP30 & AWTO_KEY_F_P30, 1);
    AwtoShowLine(_OSD_MESSAGE_ROW_START + 1, _PFONT_PAGE_1);

    AwtoPutStr("KEY ");
    AwtoPutKeys(g_stAwtoKey.ucMask);
    AwtoShowLine(_OSD_MESSAGE_ROW_START + 2, _PFONT_PAGE_2);

    AwtoPutStr("MSG ");
    AwtoPutKeyMsg(g_stAwtoKey.ucMsg);
    AwtoPutStr(" R");
    AwtoPutNum(g_stAwtoKey.ucFlags & 0x01, 1);
    AwtoPutNum((g_stAwtoKey.ucFlags >> 1) & 0x01, 1);
    AwtoPutStr(" H");
    AwtoPutNum((g_stAwtoKey.ucFlags >> 2) & 0x01, 1);
    if((g_stAwtoKey.ucFlags & AWTO_KEY_F_INJ) != 0)
    {
        AwtoPutStr(" INJ");
    }
    AwtoShowLine(_OSD_MESSAGE_ROW_START + 3, _PFONT_PAGE_0);

    AwtoPutStr("LAST");
    for(ucK = AWTO_KEY_LAST_N; ucK != 0; ucK--)      // oldest left, newest right
    {
        AwtoPutStr(" ");
        AwtoPutChar(AwtoKeyLetter((g_stAwtoKey.ucCount - ucK) & (AWTO_KEY_LOG_N - 1)));
    }
    AwtoShowLine(_OSD_MESSAGE_ROW_START + 4, _PFONT_PAGE_1);

    AwtoPutStr("N ");
    AwtoPutNum(g_stAwtoKey.ucCount, 1);
    AwtoPutStr(" CLOSE UP DOWN");
    AwtoShowLine(_OSD_MESSAGE_ROW_START + 5, _PFONT_PAGE_2);
}
#else
void AwtoOsdKeyLines(void)
{
}
#endif

//---- GPIO table ----
// Diagnostic input table on the console (panel 0): one row per input in fw/awto/inputs.tsv, drawn with the Spleen text layer.
// The whole row is drawn once (console open); after that only the changed field of a changed input is written, at its exact column.
#ifdef _AWTO_NEW_SETTINGS
#define AWTO_G_ROWS         AWTO_IN_ROWS
#define AWTO_G_LINES        (AWTO_G_ROWS + 3)           // title, header, rows, footer: 42 lines in the 5x8 font
#define AWTO_G_L_FIRST      2
#define AWTO_TCOL_NAME      1
#define AWTO_TCOL_PIN       8
#define AWTO_TCOL_STATE     12
#define AWTO_TCOL_RAW       15
#define AWTO_TCOL_VALUE     20
#define AWTO_TCOL_DESC      28

// GENERATED-BEGIN awto_inputs
// kind 0 bit, 1 analog (deadband), 2 byte; src: see awto_gpio.inc AwtoInRead; flags bit0 = screen row, bit1 = logged in the ring
static const __code BYTE tAwtoInKindS[AWTO_IN_N] = {
    0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0,
    2, 2, 2, 2, 2, 2, 2, 2, 2, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0};
static const __code BYTE tAwtoInPinS[AWTO_IN_N] = {
    65, 66, 67, 68, 69, 70, 74, 75, 94, 95, 96, 71,
    55, 56, 57, 58, 59, 60, 61, 62, 63, 194, 113, 1,
    14, 97, 198, 204, 206, 207, 208, 196, 159, 161, 184, 185,
    201, 202, 190, 0, 0, 0, 0, 0};
static const __code BYTE tAwtoInFlagsS[AWTO_IN_N] = {
    3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3,
    1, 1, 1, 1, 1, 1, 1, 1, 1, 3, 3, 3,
    3, 3, 3, 3, 1, 1, 1, 3, 3, 3, 3, 3,
    3, 3, 3, 2, 2, 2, 2, 2};

static void AwtoInName(BYTE ucI)
{
    switch(ucI)
    {
        case 0:
        case 1:
        case 2:
        case 3:
        case 4:
        case 5:
        case 6:
        case 7:
            AwtoPutStr("GPIO"); break;
        case 8:
            AwtoPutStr("ADC0"); break;
        case 9:
            AwtoPutStr("ADC1"); break;
        case 10:
            AwtoPutStr("ADC2"); break;
        case 11:
            AwtoPutStr("POWER"); break;
        case 12:
            AwtoPutStr("AVS"); break;
        case 13:
            AwtoPutStr("AHS"); break;
        case 14:
            AwtoPutStr("BM"); break;
        case 15:
            AwtoPutStr("BP"); break;
        case 16:
            AwtoPutStr("GM"); break;
        case 17:
            AwtoPutStr("GP"); break;
        case 18:
            AwtoPutStr("SOG"); break;
        case 19:
            AwtoPutStr("RM"); break;
        case 20:
            AwtoPutStr("RP"); break;
        case 21:
            AwtoPutStr("IR"); break;
        case 22:
            AwtoPutStr("HPSEL"); break;
        case 23:
            AwtoPutStr("H2HPD"); break;
        case 24:
            AwtoPutStr("H1HPD"); break;
        case 25:
            AwtoPutStr("DPHPD"); break;
        case 26:
            AwtoPutStr("H2CBL"); break;
        case 27:
            AwtoPutStr("H1CBL"); break;
        case 28:
            AwtoPutStr("DPS17"); break;
        case 29:
            AwtoPutStr("DPS15"); break;
        case 30:
            AwtoPutStr("DPS16"); break;
        case 31:
            AwtoPutStr("BLEN"); break;
        case 32:
            AwtoPutStr("PNLPW"); break;
        case 33:
            AwtoPutStr("MUTE"); break;
        case 34:
            AwtoPutStr("PWR1"); break;
        case 35:
            AwtoPutStr("PWR2"); break;
        case 36:
            AwtoPutStr("PWR3"); break;
        case 37:
            AwtoPutStr("PWR4"); break;
        case 38:
            AwtoPutStr("FLWP"); break;
        case 39:
            AwtoPutStr("SOURCE"); break;
        case 40:
            AwtoPutStr("MENU"); break;
        case 41:
            AwtoPutStr("DOWN"); break;
        case 42:
            AwtoPutStr("UP"); break;
        case 43:
            AwtoPutStr("AUTO"); break;
        default: break;
    }
}

static void AwtoInText(BYTE ucI)
{
    switch(ucI)
    {
        case 0:
        case 1:
        case 2:
        case 3:
        case 4:
        case 5:
        case 6:
        case 7:
        case 11:
            AwtoPutStr("DIGITAL"); break;
        case 8:
        case 9:
        case 10:
            AwtoPutStr("VOLT"); break;
        case 12:
        case 13:
        case 18:
            AwtoPutStr("SYNC"); break;
        case 14:
        case 15:
        case 16:
        case 17:
        case 19:
        case 20:
            AwtoPutStr("CMP"); break;
        case 21:
        case 22:
        case 23:
        case 24:
        case 25:
        case 26:
        case 27:
        case 28:
        case 29:
        case 30:
            AwtoPutStr("IN"); break;
        case 31:
        case 32:
        case 33:
        case 34:
        case 35:
        case 36:
        case 37:
        case 38:
            AwtoPutStr("OUT"); break;
        default: break;
    }
}

#define AWTO_TXT_DESCHDR       44
#define AWTO_TXT_LOGHDR        45
#define AWTO_TXT_MS            46
#define AWTO_TXT_MARK          47
static const __code char tAwtoTxtS[] = "spare pad, high-Z input\0key ladder A0: MENU UP AUTO\0key ladder A1: SOURCE DOWN\0spare ADC, 3.3 V full scale\0front POWER key, 1 = pressed\0analog VGA vertical sync\0analog VGA horizontal sync\0VGA blue- compare flag\0VGA blue+ compare flag\0VGA green- compare flag\0VGA green+ compare flag\0VGA sync on green\0VGA red- compare flag\0VGA red+ compare flag\0IR receiver, idle high\0speaker / headphone select\0HDMI-2 hot-plug output\0HDMI-1 hot-plug output\0DisplayPort hot-plug output\0HDMI-2 cable detect, 0 = cable\0HDMI-1 cable detect, 0 = cable\0DP connector pin 17 (AUX-)\0DP connector pin 15 (AUX+)\0DP connector pin 16 (GND)\0backlight enable, 0 = on\0panel power enable, 1 = on\0speaker amp, 1 = enabled\0power-state output P8.4\0power-state output P8.5\0power-state open drain P9.7\0power-state open drain PA.0\0SPI flash write protect\0\0DESCRIPTION\0EVENT LOG\0 MS  \0-----\0";
static const __code WORD tAwtoTxtOffS[48] = {0, 0, 0, 0, 0, 0, 0, 0, 24, 52, 79, 107, 136, 161, 188, 211, 234, 258, 282, 300, 322, 344, 367, 394, 417, 440, 468, 499, 530, 557, 584, 610, 635, 662, 687, 711, 735, 763, 791, 815, 815, 815, 815, 815, 816, 828, 838, 844};
static void AwtoTxt(BYTE ucI)                  // input description (0..AWTO_IN_N-1) or AWTO_TXT_*
{
    const __code char *pc = &tAwtoTxtS[tAwtoTxtOffS[ucI]];

    while(*pc != 0)
    {
        AwtoPutChar(*pc);
        pc++;
    }
}
// GENERATED-END awto_inputs

static BYTE AwtoInStyle(BYTE ucI)               // red = not in the I2C ring (inputs.tsv log = n)
{
    return ((tAwtoInFlagsS[ucI] & 2) != 0) ? AWTO_T_STYLE_TEXT : AWTO_T_STYLE_ALERT;
}

static void AwtoInRowFull(BYTE ucI)
{
    BYTE ucV = g_stAwtoGpio.ucIn[ucI];
    BYTE ucK = tAwtoInKindS[ucI];

    AwtoPutCol(AWTO_TCOL_NAME); AwtoInName(ucI);
    AwtoPutCol(AWTO_TCOL_PIN); AwtoPutNum(tAwtoInPinS[ucI], 1);
    AwtoPutCol(AWTO_TCOL_STATE);
    if(ucK == 0) AwtoPutNum(ucV, 1); else AwtoPutChar('-');
    AwtoPutCol(AWTO_TCOL_RAW);
    if(ucK == 1) AwtoPutNum(ucV, 3); else if(ucK == 2) AwtoPutHex2(ucV); else AwtoPutChar('-');
    AwtoPutCol(AWTO_TCOL_VALUE);
    if(ucK == 1) AwtoPutVolt(ucV); else AwtoInText(ucI);
    AwtoPutCol(AWTO_TCOL_DESC); AwtoTxt(ucI);
    AwtoTextLine(AWTO_G_L_FIRST + ucI, AwtoInStyle(ucI));
}

static void AwtoInRowField(BYTE ucI)
{
    BYTE ucV = g_stAwtoGpio.ucIn[ucI];
    BYTE ucK = tAwtoInKindS[ucI];

    AwtoFieldBegin();
    if(ucK == 0)
    {
        AwtoPutNum(ucV, 1);
        AwtoFieldEnd(AWTO_G_L_FIRST + ucI, AWTO_TCOL_STATE, AwtoInStyle(ucI));
    }
    else if(ucK == 1)
    {
        AwtoPutNum(ucV, 3);
        AwtoFieldEnd(AWTO_G_L_FIRST + ucI, AWTO_TCOL_RAW, AwtoInStyle(ucI));
        AwtoFieldBegin();
        AwtoPutVolt(ucV);
        AwtoFieldEnd(AWTO_G_L_FIRST + ucI, AWTO_TCOL_VALUE, AwtoInStyle(ucI));
    }
    else
    {
        AwtoPutHex2(ucV);
        AwtoFieldEnd(AWTO_G_L_FIRST + ucI, AWTO_TCOL_RAW, AwtoInStyle(ucI));
    }
}

static void AwtoTableStatic(void)
{
    AwtoPutCol(1); AwtoPutStr("GPIO INPUT DIAGNOSTICS");
    AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
    AwtoPutCol(AWTO_TCOL_NAME); AwtoPutStr("INPUT");
    AwtoPutCol(AWTO_TCOL_PIN); AwtoPutStr("PIN");
    AwtoPutCol(AWTO_TCOL_STATE); AwtoPutStr("S");
    AwtoPutCol(AWTO_TCOL_RAW); AwtoPutStr("RAW");
    AwtoPutCol(AWTO_TCOL_VALUE); AwtoPutStr("VALUE");
    AwtoPutCol(AWTO_TCOL_DESC); AwtoTxt(AWTO_TXT_DESCHDR);
    AwtoTextLine(1, AWTO_T_STYLE_ACCENT);
    AwtoPutCol(1); AwtoPutStr("I2C 44 CLOSE");
    AwtoTextLine(AWTO_G_L_FIRST + AWTO_G_ROWS, AWTO_T_STYLE_ACCENT);
    AwtoPutCol(1); AwtoPutStr("RED = NOT IN THE I2C CHANGE LOG");
    AwtoTextLine(AWTO_G_L_FIRST + AWTO_G_ROWS + 1, AWTO_T_STYLE_ALERT);
}

void AwtoOsdGpioLines(void)
{
    _Bool bAll = (g_stAwtoGpio.ucDrawn == 0);
    BYTE ucI;

    if((d_s_ucConOpen != AWTO_CON_GPIO) || (AwtoConLost() != 0)) return;
    AwtoPanel(0);
    if(bAll != 0)
    {
        AwtoTableStatic();
    }
    for(ucI = 0; ucI < AWTO_G_ROWS; ucI++)
    {
        if(bAll != 0)
        {
            AwtoInRowFull(ucI);
        }
        else if((g_stAwtoGpio.ucDirty[ucI >> 3] & ((BYTE)1 << (ucI & 7))) != 0)
        {
            AwtoInRowField(ucI);
        }
    }
    for(ucI = 0; ucI < (AWTO_IN_N + 7) / 8; ucI++)
    {
        g_stAwtoGpio.ucDirty[ucI] = 0;
    }
    g_stAwtoGpio.ucAny = 0;
    g_stAwtoGpio.ucDrawn = 1;
    g_stAwtoGpio.ucRedraws++;
}

// Log pane (#144, #157): main page = sync / power lines, full width; GPIO page = input changes only (right of the table).
// One line per entry, newest above the "-----" marker.
static __xdata BYTE s_ucLogHead;
static __xdata BYTE s_ucLogFull;                // 0 = first lap: rows below the head are blank, so lines are drawn unpadded

static __xdata BYTE s_ucConSyncSeq;             // #139: sync ring seq the log has shown up to

void AwtoConLogInit(void)
{
    s_ucLogHead = 0;
    s_ucLogFull = 0;
    s_ucPanelCol = AWTO_LOG_COL;
    s_ucAwtoCols = AWTO_LOG_W;
    s_ucPanelRow = AWTO_LOG_HDR;
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
    if(d_s_ucConOpen == AWTO_CON_GPIO)
    {
        AwtoPutStr("INPUT CHANGES (NOT IN THE EVENT LOG)");
        AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
#define AWTO_LOG_IN         g_stAwtoGpio.pstLog[s_ucLogI & (AWTO_GPIO_LOG_N - 1)]
        for(s_ucLogI = g_stAwtoGpio.ucSeq - AWTO_GPIO_LOG_N; s_ucLogI != g_stAwtoGpio.ucSeq; s_ucLogI++)
        {
            if(AWTO_LOG_IN.ucSeq == s_ucLogI)       // an entry of this ring lap (zeroed slots carry another seq)
            {
                AwtoConLogEvent(AWTO_LOG_IN.ucId, AWTO_LOG_IN.ucVal, ((WORD)AWTO_LOG_IN.ucTickHi << 8) | AWTO_LOG_IN.ucTickLo);
            }
        }
#undef AWTO_LOG_IN
        return;
    }
    AwtoTxt(AWTO_TXT_LOGHDR);
    AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
    // The console is a view of the current episode (Dan 2026-11-27, #358): its start row first, then its lines; an episode longer than
    // the view: the start row, "(N lines not shown)", the newest lines (view rows on an open, half the map on a redraw: 2 rows each).
    s_ucConSyncSeq = AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, (s_ucConRedraw != 0) ? AWTO_LOG_REDRAW_N : AWTO_LOG_FILL_N);
#if(_AWTO_DRAM_LOG == _ON)
    s_ulLnT = g_stAwtoSync.ulWr + g_stAwtoSync.ucPend - g_ulAwtoEpAbs;     // lines back to the episode's start row (1 = the newest line)
    s_ucLnW = (s_ucConRedraw != 0) ? AWTO_LOG_REDRAW_N : AWTO_LOG_VIEW_N;   // lines that fit with the start row
    if((s_ulLnT != 0) && (s_ulLnT <= s_ucLnW + 1))
    {
        s_ucConSyncSeq = AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, (BYTE)s_ulLnT);     // the whole episode: no older episode above its start row
    }
    else if((s_ulLnT != 0) && (s_ulLnT <= AWTO_DLOG_SLOTS))
    {
        s_ucConSyncSeq = AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, s_ucLnW - 1);
        s_usLnHid = (WORD)(s_ulLnT - s_ucLnW);                                 // between the start row and the backfill: "(N lines not shown)"
        s_ucLnJumpSeq = s_ucConSyncSeq;
        s_ucLnLaps = (BYTE)(s_ulLnT / AWTO_SYNC_WRAP);                         // past a seq wrap: AwtoSyncAt reads it by laps (from the DDR)
        s_ucConSyncSeq = AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, (BYTE)(s_ulLnT % AWTO_SYNC_WRAP));
    }
#endif
    s_ucConT0Ok = 0;
    AwtoConLogSync();
}

static void AwtoConLogStart(void)               // next log row: compose with AwtoPut*, then AwtoConLogEnd
{
    s_ucPanelCol = AWTO_LOG_COL;
    s_ucAwtoCols = AWTO_LOG_W;
    s_ucPanelRow = AWTO_LOG_ROW0 + s_ucLogHead;
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
    s_ucLnStyle = AWTO_T_STYLE_TEXT;
    s_bAwtoWrap = (d_s_ucConOpen == AWTO_CON_MAIN);
    s_ucFitMode = AWTO_FIT_OFF;                 // main page wraps; the GPIO page log pane clips (open question, see the OSD fit issue)
    s_bAwtoOver = 0;
}

// #416: the flash-in-video writer copy writes "flash write: sector k / n" into the next main-page log row while EA = 0 (no console
// code runs then): its OSD address, cell bytes and glyphs are latched here, before the write phase. Console closed / row off view: off.
extern WORD osd_tc_cells_at(BYTE ucRow, BYTE ucCell, BYTE ucN, BYTE ucStyle, BYTE __xdata *pucOut);
static const __code char tAwtoVfPgText[] = VFW_PG_TEXT;
static const __code char tAwtoVfPgDig[] = "0123456789/ ";
void AwtoConVfRow(void)
{
    BYTE ucI;
    BYTE ucRow = AWTO_LOG_ROW0 + s_ucLogHead;
    __xdata BYTE *pucB = g_stAwtoVfw.aucPgBuf;
    BYTE ucNext = 1;

    g_stAwtoVfw.ucPgOn = 0;
    if(d_s_ucConOpen != AWTO_CON_MAIN)
    {
        return;
    }
    if((ucRow >= s_ucConFirst + AWTO_VIEW_ROWS) || (ucRow >= AWTO_CON_ROWS))  // next row off view / past the map: the last row in view instead
    {
        ucRow = ((s_ucConFirst + AWTO_VIEW_ROWS) < AWTO_CON_ROWS) ? (s_ucConFirst + AWTO_VIEW_ROWS - 1) : (AWTO_CON_ROWS - 1);
        ucNext = 0;
    }
    g_stAwtoVfw.usPgAddr = osd_tc_cells_at(ucRow, AWTO_LOG_COL, VFW_PG_N, AWTO_T_STYLE_TEXT, pucB);
    g_stAwtoVfw.ucPgB0 = pucB[0];
    g_stAwtoVfw.ucPgB2 = pucB[1];
    g_stAwtoVfw.ucPgRot = pucB[2];
    for(ucI = 0; ucI < VFW_PG_PRE; ucI++)
    {
        g_stAwtoVfw.aucPgPre[ucI] = osd_font_glyph(tAwtoVfPgText[ucI]);
    }
    for(ucI = 0; ucI < VFW_PG_DIG; ucI++)
    {
        g_stAwtoVfw.aucPgDig[ucI] = osd_font_glyph(tAwtoVfPgDig[ucI]);
    }
    s_ucLogHead += ucNext;                      // the row is the writer's now: the next log line goes below it
    g_stAwtoVfw.ucPgOn = 1;
}

// Main page: 1 = the next log row is in view (rolled up one row if it was below); 0 = map end, full redraw requested.
static bit AwtoConLogRoom(void)
{
    if((d_s_ucConOpen != AWTO_CON_MAIN) || (AWTO_LOG_ROW0 + s_ucLogHead < s_ucConFirst + AWTO_VIEW_ROWS))
    {
        return 1;
    }
    if((AWTO_LOG_ROW0 + s_ucLogHead < AWTO_CON_ROWS) && (osd_tc_scroll(s_ucConFirst + 1) != s_ucConFirst))
    {
        s_ucConFirst++;
        AwtoConTitleBar();                      // title over the new top row (its log line scrolls off)
        return 1;
    }
    s_ucConRedraw = 1;                          // roll-up limit (map rows, 12-bit base): redraw from the ring
    return 0;
}

// Main-page log line wider than a row (s_bAwtoOver): the row is drawn up to its last space, the line composed again with that
// part dropped and the rest continued on the next row at the text column. Two rows at most (gen_awto_sync.py checks the
// texts). No locals: under AwtoConLogSync (deep DATA path), the second AwtoSyncLine is one level down only.
static void AwtoConWrapLine(void)
{
    s_bAwtoWrap = 0;
    s_bAwtoOver = 0;
    if(AWTO_LOG_ROW0 + s_ucLogHead + 1 >= s_ucConFirst + AWTO_VIEW_ROWS)
    {
        if((AWTO_LOG_ROW0 + s_ucLogHead + 1 >= AWTO_CON_ROWS) || (osd_tc_scroll(s_ucConFirst + 1) == s_ucConFirst))
        {
            s_ucConRedraw = 1;                  // map end: the row is clipped until the redraw (next pass) shows the line
            return;
        }
        s_ucConFirst++;                         // title bar redrawn by AwtoConLogEnd (the row buffer is in use here)
    }
    // s_ucLogI = characters to drop on the second pass (free: tail lines never wrap); the break itself: fw/osd/conwrap.c
    AwtoTextAt(s_ucPanelRow, s_ucPanelCol, s_pcAwtoRow, AwtoConWrapBreak(s_pcAwtoRow, d_s_ucAwtoLen, AWTO_LOG_TXT0, &s_ucLogI), s_ucLnStyle);
    for(d_s_ucAwtoLen = 0; d_s_ucAwtoLen < AWTO_LOG_TXT0; d_s_ucAwtoLen++)
    {
        s_pcAwtoRow[d_s_ucAwtoLen] = ' ';
    }
    s_ucPanelRow++;
    s_bAwtoSkip = 1;
    AwtoSyncLine(s_ucConSyncSeq);
    s_bAwtoSkip = 0;
    s_bAwtoOver = 1;                            // AwtoConLogSync: one wrapped line per call (each costs two compositions)
}

static void AwtoConLogEnd(void)
{
    if(d_s_ucConOpen == AWTO_CON_MAIN)            // terminal: rows only go down; a long line takes two (AwtoConWrapLine)
    {
        s_bAwtoWrap = 0;
        AwtoTextLine(0, s_ucLnStyle);
        if(s_ucPanelRow != AWTO_LOG_ROW0 + s_ucLogHead)
        {
            s_ucLogHead++;
            if(s_ucPanelRow + 1 == s_ucConFirst + AWTO_VIEW_ROWS)
            {
                AwtoConTitleBar();              // AwtoConWrapLine may have rolled the map up under the title
            }
        }
        s_ucLogHead++;
        return;
    }
    if((s_ucLogFull == 0) && (d_s_ucAwtoLen < s_ucAwtoCols))
    {
        s_ucAwtoCols = (d_s_ucAwtoLen > 6) ? d_s_ucAwtoLen : 6;     // over a marker (6 cells) or a blank row
    }
    AwtoTextLine(0, AWTO_T_STYLE_TEXT);
    s_ucLogHead = (s_ucLogHead + 1 >= AWTO_LOG_LINES) ? 0 : (s_ucLogHead + 1);
    if(s_ucLogHead == 0)
    {
        s_ucLogFull = 1;
    }
    s_ucAwtoCols = (s_ucLogFull != 0) ? AWTO_LOG_W : 6;
    s_ucPanelRow = AWTO_LOG_ROW0 + s_ucLogHead;      // marker on the next row: also blanks the oldest line (after a wrap)
    s_pcAwtoRow[0] = ' ';
    d_s_ucAwtoLen = 1;
    AwtoTxt(AWTO_TXT_MARK);
    AwtoTextLine(0, AWTO_T_STYLE_ACCENT);
}

void AwtoConLogEvent(BYTE ucId, BYTE ucVal, WORD usTick)    // GPIO page only: input changes never go into the event log
{
    if((d_s_ucConOpen != AWTO_CON_GPIO) || (AwtoConLost() != 0))
    {
        return;
    }
    AwtoConLogStart();
    AwtoPutNum(usTick, 5); AwtoTxt(AWTO_TXT_MS); AwtoInName(ucId); AwtoPutChar(' '); AwtoPutChar(' '); AwtoPutNum(ucVal, 1);
    AwtoConLogEnd();
}

// #157 "host time <ISO>" + its "(fw +N ms, ...)" entry on one row: the fw entry's text without its time column.
// XDATA, no locals: AwtoConLogSync sits on the deepest DATA overlay path (see AwtoPutIso).
static void AwtoConLogTail(void)
{
    s_bAwtoWrap = 0;                            // fits one row (gen_awto_sync.py): cells are moved below, no wrap
    s_ucLogI = d_s_ucAwtoLen;
    AwtoSyncLine(s_ucConSyncSeq);
    s_pcAwtoRow[s_ucLogI] = ' ';
    for(s_ucLogI += AWTO_LOG_TIME_W; s_ucLogI < d_s_ucAwtoLen; s_ucLogI++)    // drop the AwtoSyncLine time column
    {
        s_pcAwtoRow[s_ucLogI - (AWTO_LOG_TIME_W - 1)] = s_pcAwtoRow[s_ucLogI];
    }
    d_s_ucAwtoLen = s_ucLogI - (AWTO_LOG_TIME_W - 1);     // max(len, start + time column) - (time column - 1)
    s_ucConSyncSeq = AWTO_SYNC_NEXT(s_ucConSyncSeq);
}

#define AWTO_LOG_EV(s)      (AwtoSyncAt(s)[0])
void AwtoConLogSync(void)                       // #139: new sync ring lines, one log row each (same decoder as the selector)
{
    if((AWTO_CON_LIVE() == _FALSE) || (g_ucAwtoMapBTo != 0))
    {
        return;                                 // #162 s3: a fast switch's frame checks first; a map B card draw (#357): the OSD poll draws the lines after
    }
    while((s_ucConSyncSeq != g_stAwtoSync.ucSeq) && (AWTO_LOG_EV(s_ucConSyncSeq) == 0))
    {
        s_ucConSyncSeq = AWTO_SYNC_NEXT(s_ucConSyncSeq);    // slots a young ring never wrote
    }
    if(s_ucConSyncSeq != g_stAwtoSync.ucSeq)    // one line per main-loop pass (Dan): the backlog of an open catches up over the next passes, no 100+ ms draw
    {
        if((d_s_ucConOpen != AWTO_CON_MAIN) || (AwtoConLost() != 0))
        {
            return;
        }
        if((AWTO_LOG_EV(s_ucConSyncSeq) == AWTO_SYNC_EV_HOST) && (AWTO_SYNC_NEXT(s_ucConSyncSeq) == g_stAwtoSync.ucSeq))
        {
            return;                             // its fw line is pushed next (AwtoHtSync): both on one row then
        }
        if(AwtoConLogRoom() == 0)
        {
            return;                             // the redraw backfills it
        }
        g_ucAwtoAtLaps = (s_usLnHid != 0) ? s_ucLnLaps : 0;     // the start row drawn first may be past a seq wrap
        s_ucLnJoinOk = 1;
        for(s_ucLnJ = s_ucConSyncSeq; AwtoLnJoins(AwtoSyncAt(s_ucLnJ), s_ucLnJ) != 0; s_ucLnJ = AWTO_SYNC_NEXT(s_ucLnJ))
        {
        }
        s_pucLnW = AwtoSyncAt(s_ucLnJ);         // once: the macro below reads it twice
        if((AWTO_SYNC_NEXT(s_ucLnJ) == g_stAwtoSync.ucSeq) && (AWTO_LN_LEADS(s_pucLnW[0], s_pucLnW[1]) != 0) && (s_ucLnJ != s_ucLnWaitSeq))
        {
            s_ucLnWaitSeq = s_ucLnJ;            // the rest of its group comes in this call: drawn at the next call (push or OSD poll), one row
            s_ucLnJoinOk = 0;
            g_ucAwtoAtLaps = 0;
            return;
        }
        AWTO_WDT_FEED(AWTO_WDT_S_CONLINE);      // bounded: <= AWTO_SYNC_N lines (a map-full redraw backfills AWTO_LOG_REDRAW_N in one pass)
        AwtoConLogStart();
        AwtoSyncLine(s_ucConSyncSeq);
        if(s_bAwtoOver != 0)
        {
            AwtoConWrapLine();
        }
        s_ucLnJoinOk = 0;
        s_ucConSyncSeq = (s_usLnHid != 0) ? s_ucLnJumpSeq : AWTO_SYNC_NEXT(s_ucLnJ);    // past the joined lines / from the start row to the backfill
        s_usLnHid = 0;
        g_ucAwtoAtLaps = 0;
        if((s_ucConSyncSeq != g_stAwtoSync.ucSeq) && (AWTO_LOG_EV(s_ucConSyncSeq) == AWTO_SYNC_EV_HOSTFW) &&
           (AWTO_LOG_EV(AWTO_SYNC_BACK(s_ucConSyncSeq, 1)) == AWTO_SYNC_EV_HOST))
        {
            AwtoConLogTail();
        }
        AwtoConLogEnd();
        s_bAwtoOver = 0;
    }
}

unsigned char AwtoConBusy(void)                 // loop pacing: the open log has lines it can draw now (one per pass); an idle open console sleeps
{
    return (d_s_ucConOpen == AWTO_CON_MAIN) && (s_ucConSyncSeq != g_stAwtoSync.ucSeq) && (AWTO_CON_LIVE() != _FALSE) && (AwtoConLost() == 0) && (AwtoConLogRoom() != 0);
}
#else
unsigned char AwtoConBusy(void)
{
    return 0;
}
void AwtoOsdGpioLines(void)
{
}

void AwtoConLogInit(void)
{
}

void AwtoConLogEvent(BYTE ucId, BYTE ucVal, WORD usTick)
{
    (void)ucId; (void)ucVal; (void)usTick;
}

void AwtoConLogSync(void)
{
}
#endif

//---- watchdog panel of the diagnostic console (#131): last bite from isr_g_stAwtoWdt ----
#if((_AWTO_WDT == _ON) && (defined(_AWTO_NEW_SETTINGS)))
#define AWTO_WDT_POP_COL    79                  // #144: right of the debug panel, below the console view
#define AWTO_WDT_POP_ROW    50
#define AWTO_WDT_POP_W      51                  // widest row "THIS BOOT HW WDT MAX PASS 8160 POKE 1167MS AT 255" + leading space (fw/osd/osd_fit.tsv)

static void AwtoWdtPutWord(BYTE ucHi, BYTE ucLo)
{
    AwtoPutHex2(ucHi);
    AwtoPutHex2(ucLo);
}

void AwtoOsdWdtLines(void)
{
    BYTE ucOk = AwtoWdtValid();
    BYTE ucC = isr_g_stAwtoWdt.ucCause;

    s_ucPanelCol = AWTO_WDT_POP_COL;
    s_ucPanelRow = AWTO_WDT_POP_ROW;
    s_ucAwtoCols = AWTO_WDT_POP_W;
    d_s_ucAwtoLen = 1;
    AwtoPutStr("WATCHDOG");
    if(ucOk != 0)
    {
        AwtoPutStr("  BITES ");
        AwtoPutNum(isr_g_stAwtoWdt.ucBites, 1);
        AwtoPutStr(" WARM ");
        AwtoPutNum(isr_g_stAwtoWdt.ucWarm, 1);
    }
    AwtoTextLine(0, ((isr_g_stAwtoWdt.ucBoot & AWTO_WDT_B_NEW) != 0) ? AWTO_T_STYLE_ALERT : AWTO_T_STYLE_ACCENT);
    isr_g_stAwtoWdt.ucBoot &= ~AWTO_WDT_B_NEW;      // shown
    if((ucOk == 0) || (isr_g_stAwtoWdt.ucBites == 0))
    {
        AwtoPutStr("NO BITE RECORDED");
        AwtoTextLine(1, AWTO_T_STYLE_TEXT);
    }
    else
    {
        AwtoPutStr(((ucC & 0x3F) == AWTO_WDT_C_STALL) ? "STALL" : "?");
        AwtoPutStr(((ucC & AWTO_WDT_C_TMODE) != 0) ? " TMODE" : "");
        AwtoPutStr(((ucC & AWTO_WDT_C_TEST) != 0) ? " TEST" : "");
        AwtoPutStr("  PASS AGE ");
        AwtoPutNum(((WORD)isr_g_stAwtoWdt.ucPassAgeHi << 8) | isr_g_stAwtoWdt.ucPassAgeLo, 1);
        AwtoPutStr("MS");
        AwtoTextLine(1, AWTO_T_STYLE_TEXT);
        AwtoPutStr("PC ");
        if(isr_g_stAwtoWdt.ucPcHi >= 0x50)
        {
            AwtoPutHex2(isr_g_stAwtoWdt.ucBank);
        }
        else
        {
            AwtoPutStr("C");
        }
        AwtoPutChar(':');
        AwtoWdtPutWord(isr_g_stAwtoWdt.ucPcHi, isr_g_stAwtoWdt.ucPcLo);
        AwtoPutStr(" TOP ");
        AwtoWdtPutWord(isr_g_stAwtoWdt.ucRetHi, isr_g_stAwtoWdt.ucRetLo);
        AwtoPutStr(" SP ");
        AwtoPutHex2(isr_g_stAwtoWdt.ucSp);
        AwtoTextLine(2, AWTO_T_STYLE_TEXT);
        AwtoPutStr("A ");
        AwtoPutHex2(isr_g_stAwtoWdt.ucAcc);
        AwtoPutStr(" B ");
        AwtoPutHex2(isr_g_stAwtoWdt.ucB);
        AwtoPutStr(" PSW ");
        AwtoPutHex2(isr_g_stAwtoWdt.ucPsw);
        AwtoPutStr(" DPTR ");
        AwtoWdtPutWord(isr_g_stAwtoWdt.ucDph, isr_g_stAwtoWdt.ucDpl);
        AwtoTextLine(3, AWTO_T_STYLE_TEXT);
        AwtoPutStr("HB ");
        AwtoPutNum(((WORD)isr_g_stAwtoWdt.ucHbHi << 8) | isr_g_stAwtoWdt.ucHbLo, 1);
        AwtoPutStr(" UP ");
        AwtoPutNum(((WORD)isr_g_stAwtoWdt.ucUpHi << 8) | isr_g_stAwtoWdt.ucUpLo, 1);
        AwtoPutStr("MS ST ");
        AwtoPutNum(isr_g_stAwtoWdt.ucStage, 1);
        AwtoPutStr(" MODE ");
        AwtoPutNum(isr_g_stAwtoWdt.ucMode, 1);
        AwtoTextLine(4, AWTO_T_STYLE_TEXT);
    }
    AwtoPutStr("THIS BOOT ");
    AwtoPutStr(((isr_g_stAwtoWdt.ucBoot & AWTO_WDT_B_COLD) != 0) ? "COLD" : ((isr_g_stAwtoWdt.ucBoot & AWTO_WDT_B_AFTER) != 0) ? "BITE" :
               ((isr_g_stAwtoWdt.ucBoot & AWTO_WDT_B_HWWDT) != 0) ? "HW WDT" : "WARM");
    AwtoPutStr(" MAX PASS ");                   // x32 ms; poke gap x32 CNT3 = 4.58 ms (RL6449_Project.h)
    AwtoPutNum((WORD)isr_g_stAwtoWdt.ucMaxPass << 5, 1);
    AwtoPutStr(" POKE ");
    AwtoPutNum(((WORD)isr_g_stAwtoWdt.ucMaxPoke * 293) >> 6, 1);
    AwtoPutStr("MS AT ");
    AwtoPutNum(g_ucAwtoPokeSite, 1);            // AWTO_WDT_S_* (#150)
    AwtoTextLine(5, AWTO_T_STYLE_TEXT);
    AwtoPutStr("PROBE ");
    AwtoPutHex2(isr_g_stAwtoWdt.ucProbe);           // AWTO_WDT_P_*: 01 timer 02 armed 04 IRQ 08 reset 10 no reset
    AwtoTextLine(6, AWTO_T_STYLE_TEXT);
}
#elif(_AWTO_WDT == _ON)
void AwtoOsdWdtLines(void)
{
}
#endif

//---- #151 fmt nvw: the NVRAM flush result line (AwtoSyncLine case 22) ----
// Fields: RL6449_Project.h AWTO_NV_LOG_*; host copy: scripts/sync_log.py nv_flush. No locals (DATA path).
static __xdata WORD s_usAwtoNvF, s_usAwtoNvM;
static __xdata BYTE s_ucAwtoNvG;

static void AwtoPutNvF(void)                    // field s_usAwtoNvF; "+" when saturated (at s_usAwtoNvM)
{
    AwtoPutNum(s_usAwtoNvF, 1);
    if(s_usAwtoNvF >= s_usAwtoNvM)
    {
        AwtoPutChar('+');
    }
}

static void AwtoPutNvG(BYTE ucBit, const char *pcName)
{
    if(((BYTE)(s_ulAwtoLnV >> 27) & ucBit) != 0)
    {
        AwtoPutStr((s_ucAwtoNvG != 0) ? ", " : " (");
        AwtoPutStr(pcName);
        s_ucAwtoNvG = 1;
    }
}

static void AwtoPutNvFlush(void)
{
    s_usAwtoNvF = (WORD)s_ulAwtoLnV & AWTO_NV_LOG_MS_MAX;
    s_usAwtoNvM = AWTO_NV_LOG_MS_MAX;
    if((s_ulAwtoLnV >> 19) == 0)                // no item, program or erase
    {
        AwtoPutStr("nothing changed, no flash write (");
        AwtoPutNvF();
        AwtoPutStr("ms)");
        return;
    }
    AwtoPutStr("wrote ");
    s_usAwtoNvF = (WORD)(s_ulAwtoLnV >> 9) & AWTO_NV_LOG_B_MAX;
    s_usAwtoNvM = AWTO_NV_LOG_B_MAX;
    AwtoPutNvF();
    AwtoPutStr("B");
    s_ucAwtoNvG = 0;
    AwtoPutNvG(AWTO_NV_LOG_G_SYS, "system data");
    AwtoPutNvG(AWTO_NV_LOG_G_OSD, "OSD data");
    AwtoPutNvG(AWTO_NV_LOG_G_COLOUR, "colour");
    AwtoPutNvG(AWTO_NV_LOG_G_PANEL, "panel time");
    AwtoPutNvG(AWTO_NV_LOG_G_AUX, "awto settings");
    AwtoPutStr((s_ucAwtoNvG != 0) ? ") in " : " in ");
    s_usAwtoNvF = (WORD)(s_ulAwtoLnV >> 19) & AWTO_NV_LOG_PR_MAX;
    s_usAwtoNvM = AWTO_NV_LOG_PR_MAX;
    AwtoPutNvF();
    AwtoPutStr((s_usAwtoNvF == 1) ? " program, " : " programs, ");
    s_usAwtoNvF = (WORD)(s_ulAwtoLnV >> 25) & AWTO_NV_LOG_ER_MAX;
    s_usAwtoNvM = AWTO_NV_LOG_ER_MAX;
    AwtoPutNvF();
    AwtoPutStr((s_usAwtoNvF == 1) ? " erase, " : " erases, ");
    s_usAwtoNvF = (WORD)s_ulAwtoLnV & AWTO_NV_LOG_MS_MAX;
    s_usAwtoNvM = AWTO_NV_LOG_MS_MAX;
    AwtoPutNvF();
    AwtoPutStr("ms");
}

// fmt cec: arg = flags | len << 3 | kind, value = header << 24 | opcode << 16 | operand 1 << 8 | operand 2 (AWTO_CEC_*). Names: fw/cec/opcodes.tsv.
static const __code BYTE tAwtoCecOp[] = {0x00, 0x04, 0x0D, 0x36, 0x44, 0x45, 0x46, 0x47, 0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86,
                                         0x87, 0x8C, 0x8F, 0x90, 0x9D, 0x9E, 0x9F, 0xFF};
static const __code char tAwtoCecNameS[] =
    "Feature Abort\0Image View On\0Text View On\0Standby\0User Control Pressed\0User Control Released\0Give OSD Name\0Set OSD Name\0"
    "Routing Change\0Routing Information\0Active Source\0Give Physical Address\0Report Physical Address\0Request Active Source\0"
    "Set Stream Path\0Device Vendor ID\0Give Device Vendor ID\0Give Device Power Status\0Report Power Status\0Inactive Source\0"
    "CEC Version\0Get CEC Version\0Abort\0"
    "acked\0line error\0no ack (header)\0no ack (data)\0hook:Standby\0hook:wake\0hook:Active Source\0hook:User Control\0"
    "dropped, the last reply is not sent\0";

static void AwtoPutCecTxt(BYTE ucI)             // string ucI of tAwtoCecNameS
{
    const __code char *pc = tAwtoCecNameS;

    while(ucI != 0)
    {
        if(*pc++ == 0)
        {
            ucI--;
        }
    }
    AwtoPutStr(pc);
}

static void AwtoPutCecNib(BYTE ucN)
{
    AwtoPutChar("0123456789ABCDEF?"[ucN]);
}

static void AwtoPutCec(void)
{
    BYTE __xdata *puc = AwtoSyncAt(s_ucLnCur);
    BYTE ucKind = puc[1] & AWTO_CEC_K_MASK;
    BYTE ucLen = (puc[1] >> AWTO_CEC_LEN_SHIFT) & 0x0F;
    BYTE ucI;

    if(ucKind == AWTO_CEC_K_TXRES)
    {
        AwtoPutStr("tx result:");
        AwtoPutCecTxt((puc[7] <= _CEC_TX_DB_NACK_EVENT) && (puc[7] != 0) ? 22 + puc[7] : 22 + _CEC_TX_LINE_ERROR_EVENT);
    }
    else if(ucKind == AWTO_CEC_K_STATE)
    {
        AwtoPutStr((puc[7] != 0) ? "block on" : "block off");
    }
    else if(ucKind == AWTO_CEC_K_DROP)
    {
        AwtoPutStr("rx reply ");
        AwtoPutCecTxt(31);
    }
    else if(ucKind == AWTO_CEC_K_HOOK)
    {
        AwtoPutCecTxt(26 + puc[7]);
        AwtoPutStr(" (no action)");
    }
    else
    {
        AwtoPutStr((ucKind == AWTO_CEC_K_RX) ? "rx " : "tx ");
        AwtoPutCecNib(puc[4] >> 4);
        AwtoPutChar('>');
        AwtoPutCecNib(((puc[1] & AWTO_CEC_F_DEST_UNKNOWN) != 0) ? 16 : (puc[4] & 0x0F));
        AwtoPutChar(' ');
        if(ucLen == 0)
        {
            AwtoPutStr("poll");
            return;
        }
        for(ucI = 0; (ucI < sizeof(tAwtoCecOp)) && (tAwtoCecOp[ucI] != puc[5]); ucI++)
        {
        }
        if(ucI < sizeof(tAwtoCecOp))
        {
            AwtoPutCecTxt(ucI);
        }
        else
        {
            AwtoPutStr("op ");
            AwtoPutHex2(puc[5]);
        }
        for(ucI = 1; (ucI < ucLen) && (ucI < 3); ucI++)
        {
            AwtoPutChar(' ');
            AwtoPutHex2(puc[5 + ucI]);
        }
        if(ucLen > 3)
        {
            AwtoPutChar('+');
        }
    }
}

static void AwtoPutMon(BYTE ucArg)              // fmt mon (fw/diag/monitor.c; host copy scripts/sync_log.py mon_text): short, a group shares one row
{
    if(ucArg == AWTO_MON_EV_ADC)                // a channel moved: channel << 16 | old << 8 | new
    {
        AwtoPutStr("ADC A"); AwtoPutNum((BYTE)(s_ulAwtoLnV >> 16), 1);
        AwtoPutStr(((BYTE)(s_ulAwtoLnV >> 16) < 2) ? " key ladder " : ((BYTE)(s_ulAwtoLnV >> 16) == 2) ? " pin 96 (unused) " : " DP HPD out (pin 97) ");
        AwtoPutHex2((BYTE)(s_ulAwtoLnV >> 8)); AwtoPutStr(" -> "); AwtoPutHex2((BYTE)s_ulAwtoLnV);
    }
    else if(ucArg == AWTO_MON_EV_TRIM)
    {
        AwtoPutStr("IOSC trim "); AwtoPutNum(s_ulAwtoLnV, 1);
    }
    else if(ucArg == AWTO_MON_EV_LOOP)
    {
        AwtoPutStr("loop "); AwtoPutNum(s_ulAwtoLnV >> 16, 1);
        AwtoPutStr("/s, longest watchdog gap "); AwtoPutTenths(s_ulAwtoLnV & 0xFFFF); AwtoPutStr(" ms");
    }
    else if(ucArg == AWTO_MON_EV_CACHE)
    {
        AwtoPutStr("cache miss "); AwtoPutTenths(s_ulAwtoLnV & 0xFFFF);
        AwtoPutStr(" % of "); AwtoPutNum(s_ulAwtoLnV >> 16, 1); AwtoPutStr(" k reads/s");
    }
    else if(ucArg == AWTO_MON_EV_HEAD)
    {
        AwtoPutStr("CPU busy "); AwtoPutNum(s_ulAwtoLnV >> 24, 1);
        AwtoPutStr(" %, worst pass "); AwtoPutMilli(((s_ulAwtoLnV >> 12) & 0xFFF) * 1000 / 16);
        AwtoPutStr(" ms, headroom "); AwtoPutNum(s_ulAwtoLnV & 0xFFF, 1); AwtoPutStr("/s");
    }
    else
    {
        AwtoPutStr("up ");
        s_ulLnU = s_ulAwtoLnV >> 8;             // seconds: "3 h 5 min 12 s" (leading zero units left out)
        if(s_ulLnU >= 3600)
        {
            AwtoPutNum(s_ulLnU / 3600, 1); AwtoPutStr(" h ");
        }
        if(s_ulLnU >= 60)
        {
            AwtoPutNum((s_ulLnU / 60) % 60, 1); AwtoPutStr(" min ");
        }
        AwtoPutNum(s_ulLnU % 60, 1);
        AwtoPutStr(" s, stack "); AwtoPutHex2((BYTE)s_ulAwtoLnV);
    }
}

//---- fmts sdone / slink: sync DONE and link health lines (arg / value layout: RL6449_Project.h AWTO_SYNC_EV_SDONE / SLINK) ----
// Host copy: scripts/sync_log.py sync_done / sync_link. No locals (DATA path): statics.
static __xdata BYTE s_ucSdK, s_ucSdI, s_ucSdN;

static void AwtoPutT12(WORD usT)                // 12-bit stamp: "-" = not seen, "N+ms" = saturated
{
    if(usT == 0xFFF)
    {
        AwtoPutChar('-');
        return;
    }
    AwtoPutChar('+');
    AwtoPutNum(usT, 1);
    if(usT == 0xFFE)
    {
        AwtoPutChar('+');
    }
    AwtoPutStr("ms");
}

static void AwtoPutSat(BYTE ucN, BYTE ucMax)
{
    AwtoPutNum(ucN, 1);
    if(ucN >= ucMax)
    {
        AwtoPutChar('+');
    }
}

static void AwtoPutSdHead(BYTE ucArg)           // "D2 HDMI 2.0 (1:40)"
{
    s_ucSdK = (ucArg >> 2) & 3;
    AwtoPortName(_D1_INPUT_PORT + (ucArg & 3));
    AwtoPutChar(' ');
    AwtoPutStr((s_ucSdK == 0) ? "DVI" : (s_ucSdK == 1) ? "HDMI 1.4 (1:10)" : (s_ucSdK == 2) ? "HDMI 2.0 (1:40)" : "DP");
}

static void AwtoPutSdone(BYTE ucArg)
{
    AwtoPutSdHead(ucArg);
    AwtoPutStr(", ");
    if((ucArg & 0x30) == 0)
    {
        AwtoPutStr("first try");
    }
    else
    {
        AwtoPutStr("after ");
        AwtoPutSat((ucArg >> 4) & 3, 3);
        AwtoPutStr(((ucArg & 0x30) == 0x10) ? " retry" : " retries");
    }
    AwtoPutStr((s_ucSdK == 3) ? ": link trained " : ": PHY ");
    if((BYTE)s_ulAwtoLnV == 0xFF)
    {
        AwtoPutChar('-');
    }
    else
    {
        AwtoPutNum((BYTE)s_ulAwtoLnV, 1);
        AwtoPutStr("ms");
    }
    AwtoPutStr(" (");
    AwtoPutSat(ucArg >> 6, 3);
    AwtoPutStr((s_ucSdK == 3) ? " training" : " set-up");
    if((ucArg >> 6) != 1)
    {
        AwtoPutChar('s');
    }
    AwtoPutStr("), scan ok ");
    AwtoPutT12(s_ulAwtoLnV >> 20);
    AwtoPutStr(", timing ");
    AwtoPutT12((s_ulAwtoLnV >> 8) & 0xFFF);
    AwtoPutStr(", ACTIVE ");
    AwtoPutNum(s_usAwtoLnMs, 1);
    AwtoPutStr("ms");
}

// fmt pass (#311): 96 "slow pass stage <stage> took Nms in <state> (#C)", 97 "boot passes:<state> longest Nms in stage <stage>"; value = state << 24 | count << 16 | ms.
// Words and stage names: one table (RL6449_Project.h AWTO_PSTG_NAMES) with its reader in bank 6: bank 11 (sync text) and the common bank are full.
#pragma place bank(6)
static const __code char tAwtoPassName[] = AWTO_PSTG_NAMES;
#pragma place bank(6)
static void AwtoPutPassName(BYTE ucK)
{
    const __code char *pc = tAwtoPassName;

    while(ucK != 0)
    {
        if(*pc++ == 0)
        {
            ucK--;
        }
    }
    while(*pc != 0)
    {
        AwtoPutChar(*pc++);
    }
}

static void AwtoPutPass(BYTE ucId, BYTE ucArg)
{
    BYTE ucSlow = (ucId == AWTO_SYNC_EV_PASSSLOW);

    if(ucSlow)
    {
        AwtoPutPassName(AWTO_PSTG_WORD0);
        AwtoPutPassName(ucArg);
        AwtoPutPassName(AWTO_PSTG_WORD0 + 1);
    }
    else
    {
        AwtoPutPassName(AWTO_PSTG_WORD0 + 5);
        AwtoSyncName(AWTO_SYNC_EV_SYS_STATE, (BYTE)(s_ulAwtoLnV >> 24));
        AwtoPutPassName(AWTO_PSTG_WORD0 + 4);
    }
    AwtoPutNum(s_ulAwtoLnV & 0xFFFF, 1);
    AwtoPutPassName(AWTO_PSTG_WORD0 + 2);
    if(ucSlow)
    {
        AwtoSyncName(AWTO_SYNC_EV_SYS_STATE, (BYTE)(s_ulAwtoLnV >> 24));
        AwtoPutPassName(AWTO_PSTG_WORD0 + 3);
        AwtoPutNum((BYTE)(s_ulAwtoLnV >> 16), 1);
        AwtoPutChar(')');
    }
    else
    {
        AwtoPutPassName(AWTO_PSTG_WORD0 + 6);
        AwtoPutPassName(ucArg);
    }
}

static void AwtoPutIniFlg(BYTE ucSeen)          // host copy: sync_log INI_FLAGS
{
    static const char __code *const __code tName[4] = {" source ", " mode ", " OSD ", " other "};
    BYTE ucK;

    for(ucK = 0; ucK < 4; ucK++)
    {
        if((ucSeen & ((BYTE)1 << ucK)) != 0)
        {
            AwtoPutStr(tName[ucK]);
            AwtoPutNum((WORD)((BYTE)(s_ulAwtoLnV >> (24 - 8 * ucK))) << 2, 1);
            AwtoPutStr("ms");
            ucSeen &= ~((BYTE)1 << ucK);
            if(ucSeen != 0)
            {
                AwtoPutChar(',');
            }
        }
    }
}

static void AwtoPutPart(BYTE ucMs)              // host copy: sync_log value() ms3
{
    AwtoPutNum(ucMs, 1);
    if(ucMs == 0xFF)
    {
        AwtoPutChar('+');
    }
}

static void AwtoPutPins(BYTE ucCh, BYTE ucLv)
{
    BYTE ucI;

    for(ucI = 0; ucI < 3; ucI++)
    {
        if((ucCh & ((BYTE)1 << ucI)) != 0)
        {
            AwtoPortName(_D1_INPUT_PORT + ucI);
            AwtoPutStr(((ucLv & ((BYTE)1 << ucI)) != 0) ? " high" : " low");
            ucCh &= ~((BYTE)1 << ucI);
            if(ucCh != 0)
            {
                AwtoPutStr(", ");
            }
        }
    }
}

#define AWTO_VS(k) AwtoSyncName(AWTO_SYNC_EV_SYS_SEP, 0x10 + (k))      // visit words: separator table 19 args 10..1C (sync.tsv)
static void AwtoPutVisit(BYTE ucArg)
{
    AWTO_VS((ucArg & AWTO_VISIT_REACHED) ? 0 : 1);
    AwtoPortName((BYTE)(s_ulAwtoLnV >> 16));
    if((ucArg & AWTO_VISIT_REACHED) != 0)
    {
        AWTO_VS((ucArg & 1) ? 2 : 3);
        AWTO_VS((ucArg & 2) ? 4 : 5);
        return;
    }
    AWTO_VS(6);
    AwtoPutNum(s_ulAwtoLnV & 0xFFFF, 1);
    AWTO_VS(7);
    if((ucArg & AWTO_VISIT_SKIP) != 0)
    {
        AWTO_VS(8);
    }
    else
    {
        AWTO_VS((ucArg & AWTO_VISIT_SEEN) ? 9 : 10);
        AwtoPutSat((BYTE)(s_ulAwtoLnV >> 24), 255);
        AWTO_VS(11);
    }
    if((ucArg & AWTO_VISIT_DWELL) != 0)
    {
        AWTO_VS(12);
    }
}

static void AwtoPutSlink(BYTE ucArg)
{
    AwtoPutSdHead(ucArg);
    s_ucSdN = (ucArg >> 4) & 7;
    if((ucArg & 0x80) != 0)
    {
        AwtoPutStr(": no link health on this input, ");
    }
    else if(s_ucSdK == 3)
    {
        AwtoPutChar(' ');
        AwtoPutDpRate((BYTE)(s_ulAwtoLnV >> 16), s_ucSdN);
        AwtoPutStr(": lanes ");
        for(s_ucSdK = 0; s_ucSdK < 3; s_ucSdK++)       // CR, EQ, symbol lock: DPCD 202h (lanes 0 / 1) and 203h (lanes 2 / 3), bit k of each lane's nibble
        {
            AwtoPutStr((s_ucSdK == 0) ? "CR " : (s_ucSdK == 1) ? ", EQ " : ", symbol lock ");
            ucArg = 0;
            for(s_ucSdI = 0; s_ucSdI < s_ucSdN; s_ucSdI++)
            {
                ucArg += (((BYTE)(s_ulAwtoLnV >> ((s_ucSdI < 2) ? 8 : 0)) >> (4 * (s_ucSdI & 1))) >> s_ucSdK) & 1;
            }
            AwtoPutNum(ucArg, 1);
            AwtoPutChar('/');
            AwtoPutNum(s_ucSdN, 1);
        }
        AwtoPutStr(", ");
    }
    else
    {
        AwtoPutStr(((s_ucSdN & 4) != 0) ? ": scrambled data seen" : ": no scrambled data");
        AwtoPutStr(", SCDC 20h as the source left it: ratio bit ");
        AwtoPutNum((s_ucSdN >> 1) & 1, 1);
        AwtoPutStr(" scrambling bit ");
        AwtoPutNum(s_ucSdN & 1, 1);
        AwtoPutStr(", errors ");
        AwtoPutSat((BYTE)(s_ulAwtoLnV >> 16), 255);
        AwtoPutChar('/');
        AwtoPutSat((BYTE)(s_ulAwtoLnV >> 8), 255);
        AwtoPutChar('/');
        AwtoPutSat((BYTE)s_ulAwtoLnV, 255);
        AwtoPutStr(", ");
    }
    AwtoPutNum(s_ulAwtoLnV >> 24, 1);
    AwtoPutStr("ms after ACTIVE");
}

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
