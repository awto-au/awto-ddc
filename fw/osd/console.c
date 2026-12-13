#include "UserCommonInclude.h"
#include <stddef.h>
#include "ScalerCommonFunctionInclude.h"                       // M2PLL / MCU clock registers (title clocks)
#include "console.h"

// diagnostic console: window + map set-up, stepped open, title bar, limit probe, auto open / close, the per-pass OSD poll
#if(_OSD_TYPE == _REALTEK_2014_OSD)
__xdata BYTE g_ucAwtoProbeCols;                  // limit probe columns = 4 * (test cmd 0xC0 + n); 0 = 36
__xdata BYTE g_ucAwtoProbeLines;                 // limit probe line count (test cmd 0x80 + n); 0 = 24
__xdata BYTE g_ucAwtoDiagFont;                  // 0 = default (console Spleen 8x16, probe 5x8); else 1 + osd_font_load index (cmd 0x60 + n)
#define AwtoDiagFont(d)     ((g_ucAwtoDiagFont != 0) ? (g_ucAwtoDiagFont - 1) : (d))
__xdata BYTE g_ucAwtoDiagSmall;                  // 0 = diagnostic screens at 2x size (default), 1 = 1x (test cmd 0x4B / 0x4A)
__data BYTE d_s_ucConOpen;                // 0 closed, else the page: AWTO_CON_MAIN / AWTO_CON_GPIO

// The console owns the OSD only while its map is the one in place. A mode reset or an SDK pop-up replaces the map: then drawing
// (field writes at console positions) would corrupt that screen, so the console lets go (no OSD change) and returns 1.
bit AwtoConLost(void)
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

__xdata BYTE s_ucConFirst;               // first map row shown (hardware roll-up)
__xdata BYTE s_ucConRedraw;              // main page: map full, AwtoOsdSyncPoll redraws (next main-loop pass)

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
    AwtoRowStart();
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
    ScalerOsdSetColorPalette(AWTO_PAL_DIAG_LOG, AWTO_RGB_LIGHT_GREY);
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
    osd_tc_open(ucCols, ucLines, AwtoDiagFont((ucView != 0) ? AWTO_CON_FONT : AWTO_CON_PROBE_FONT));     // console / probe font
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
    AwtoOsdShow();                     // not osd_tc_show: that would flag the settings menu as open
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
    AwtoPutRes();
    AwtoPutChar(' ');
    AwtoPutVHz();
    AwtoPutStr("Hz");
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
    AwtoRowStart();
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

// Title serial: the EDID of the port in use, descriptor tag 0xFF (up to 13 characters, 0x0A ends it); '-' if none.
// XDATA, no locals: AwtoConTitleBar also runs under AwtoConLogSync (deep DATA path); inline (no new stub in full common).
static __xdata BYTE s_ucAwtoSnI, s_ucAwtoSnJ;
static BYTE __xdata *__xdata s_pucAwtoSn;

void AwtoConTitleBar(void)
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
    if(g_ucAwtoMixedBank != 0)                  // red row under the title, kept there as the map rolls (#437)
    {
        s_ucAwtoCols = AWTO_T_MAXCOLS;
        s_ucPanelCol = 0;
        s_ucPanelRow = s_ucConFirst + 1;
        AwtoPutStr("MIXED image: bank ");
        AwtoPutNum(g_ucAwtoMixedBank, 1);
        AwtoPutStr(" from another build - finish the install");
        AwtoTextLine(0, AWTO_T_STYLE_ALERT);
    }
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
static __xdata BYTE s_ucConMapMore;             // the map's blank cells are still being written (step 3 repeats)
static_assert(AWTO_CON_STEPS == 10 + (AWTO_CON_COLS * (AWTO_CON_ROWS + 1) + AWTO_MAP_CHUNK - 1) / AWTO_MAP_CHUNK, "AWTO_CON_STEPS = 10 steps + the map cell chunks");
static __xdata WORD s_usConStepMs;              // AwtoMs() at the start, for the 'console open done' line
__xdata BYTE s_ucCardPend;               // a card asked while the stepped open runs: message + 1, shown when it is done (#357)
#define AWTO_CON_STEP_BEGIN()   { isr_g_stAwtoDiag.ucHold |= AWTO_HOLD_POPUP; s_usConStepMs = (WORD)AwtoMs(); g_ucAwtoConStep = 1; }   // from now nothing disables the OSD under the open

void AwtoConStepRun(void)
{
    BYTE ucS = g_ucAwtoConStep;

    if((ucS > 3) && ((g_ucOsdWidth != AWTO_CON_COLS) || (g_ucOsdHeight != AWTO_CON_ROWS + 1)))
    {
        ucS = 1;                                // another screen replaced the map: start over
    }
    g_ucAwtoConStep = ucS + 1;
    if((ucS == 3) && (s_ucConMapMore != 0))
    {
        s_ucConMapMore = osd_tc_map_cells();    // the map's blank cells, a chunk per pass (#463)
        g_ucAwtoConStep = 3;
        return;
    }
    if(ucS == 1)
    {
        s_ucConMapMore = 0;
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
        s_ucConMapMore = 1;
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
// #139 console auto-open: once per episode, when the screen is ours to take (no menu / selector / logo / hold) and the
// episode has settled (ACTIVE / no signal / no support / power saving): opening it never delays the sync. Setting: registry
// console_mode (id 110: Off / Until signal / Always / After sync, #218, #464); g_ucAwtoSyncCon = 0 also stops it (test harness, fw_sim osd_render.Session).
__xdata BYTE g_ucAwtoSyncCon = 1;
__xdata BYTE g_ucAwtoConAuto;                   // the console open now opened itself (not UP+DOWN / test cmd): SOURCE passes (#132)

BYTE AwtoConMode(void)                          // after a flash Off acts as Until signal: the log shows AWTO_CON_FLASH_HOLD_MS (Dan 2026-12-09)
{
    BYTE ucM = AWTO_SET(CONSOLE_MODE);

    if(g_ucAwtoMixedBank != 0)
    {
        return AWTO_CON_MODE_ALWAYS;            // unfinished video install: held open with its red row until the install ends (#437)
    }
    return ((g_ucAwtoPostFlash != 0) && (ucM == AWTO_CON_MODE_OFF)) ? AWTO_CON_MODE_UNTIL : ucM;
}

void AwtoSyncConPoll(void)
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
    if((g_stAwtoSync.ucDone == 0) && (g_stAwtoSync.ucKind != AWTO_SYNC_K_LOST))
    {
        return;                                 // every episode ends in one of the settled modes (search time-outs); lost picture: at once (#489)
    }
    if(g_ucAwtoInfoStep != 0)
    {
        return;                                 // the info card is being drawn: the open would disable it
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
    AwtoLap(AWTO_PH_OSD, 3);
    AwtoPhasePush(AWTO_PH_OSD);
    AwtoSyncPush(AWTO_SYNC_EV_CONSOLE, 0, 0);
    osd_tc_b_keep(g_ucAwtoMapB);                // a map B card stays through the open (#357); the last step ends the keep
    AWTO_CON_STEP_BEGIN();                      // stepped as at power-on, one bounded pass per step (#463); the log backfills the episode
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
    if((g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY) && ((AwtoConMode() == AWTO_CON_MODE_UNTIL) || (AwtoConMode() == AWTO_CON_MODE_AFTER)))
    {
        return;                                 // #216 / #464: not before the picture (its draw holds the input search); the settled-episode open draws it from the ring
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

// console_mode Until signal / After sync: the console that opened itself closes AWTO_CON_HOLD_MS / AWTO_CON_AFTER_HOLD_MS after the picture
// came (mode ACTIVE), on the boot after a flash AWTO_CON_FLASH_HOLD_MS; any other mode state keeps it open and restarts the hold.
static __xdata DWORD s_ulConActive;
static __xdata BYTE s_ucConHold;
static void AwtoConAutoClose(void)
{
    if((d_s_ucConOpen != AWTO_CON_MAIN) || (g_ucAwtoConAuto == 0) || ((AwtoConMode() != AWTO_CON_MODE_UNTIL) && (AwtoConMode() != AWTO_CON_MODE_AFTER)) ||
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
    else if((AwtoMs() - s_ulConActive) >= ((g_ucAwtoPostFlash != 0) ? AWTO_CON_FLASH_HOLD_MS :
                                           (AwtoConMode() == AWTO_CON_MODE_AFTER) ? AWTO_CON_AFTER_HOLD_MS : AWTO_CON_HOLD_MS))
    {
        s_ucConHold = 0;
        AwtoSyncPush(AWTO_SYNC_EV_SEL, (g_ucAwtoPostFlash != 0) ? AWTO_SEL_EV_CON_FLASH :
                     (AwtoConMode() == AWTO_CON_MODE_AFTER) ? AWTO_SEL_EV_CON_AFTER : AWTO_SEL_EV_CON_DONE, 0xFF);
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
    if(g_ucAwtoInfoStep != 0)
    {
        AwtoInfoCardStep();                     // info card: one item this pass (#463); the console draw is paused while map B is drawn
        return;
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

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
