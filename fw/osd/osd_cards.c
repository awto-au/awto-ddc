#include "UserCommonInclude.h"
#include "console.h"

// message cards (#124): card frame, map B beside the console (#357), SDK message cards, backlight bar, reset / save cards
#if(_OSD_TYPE == _REALTEK_2014_OSD)
// Card frame in the awto menu look (blue frame + title bar on white, the menu font), top right, title drawn; the OSD stays off.
__xdata WORD s_usCardOpenMs;            // (WORD)AwtoMs() at the last card open: the timeout close line's on-screen ms
__xdata BYTE g_ucAwtoCardUp;                    // a card is on screen (cleared by OsdDispDisableOsd)

// Map B (#357): with the console open a message card goes to font B beside it (console font + palette, opaque cells); the selector
// (AWTO_CT_INPUT) is a menu and keeps the A path. s_bCardB: set by the caller, ends at AwtoCardShow.
static __xdata _Bool s_bCardB;
__xdata WORD s_usCardBLimMs;           // map B card on-screen ms (0 = until replaced): the console's hold cancels the SDK OSD_DISABLE timer

static bit AwtoCardOnCon(void)                  // the console keeps the screen and its map has the map B room
{
    return (d_s_ucConOpen != 0) && (AwtoConLost() == 0) && (g_ucAwtoMapBHas != 0);
}

void AwtoCardOpenW(BYTE ucCols, BYTE ucLines, BYTE ucTitle)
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
        osd_tc_open(ucCols, ucLines, AWTO_TEXT_FONT);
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
    AwtoRowStart();
    AwtoCardTxt(ucTitle);
    AwtoTextLine(0, AWTO_T_STYLE_ONACC);
    if(ucTitle != AWTO_CT_AWTO)
    {
        AwtoSyncPush(AWTO_SYNC_EV_CARD, ucTitle, 0);     // #266: one line per open; the AWTO card logs its message text id
    }
    AwtoLap(AWTO_PH_OSD, 2);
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

void AwtoCardShow(void)
{
    s_usCardOpenMs = (WORD)AwtoMs();            // on-screen time counts from here (a stepped card opens passes earlier)
    if(s_bCardB != 0)
    {
        s_bCardB = 0;
        osd_tc_b_show();                        // font B on; the console's OSD is not disabled / enabled
        AwtoSyncPush(AWTO_SYNC_EV_CARD, AWTO_CARD_MAPB_OPEN, 0);
        return;
    }
    AwtoOsdShow();                              // not osd_tc_show: that would flag the awto menu as open; no DEN_STOP: appearing mid-frame is one part frame (#436)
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
    g_ucAwtoInfoStep = 0;                       // a card half drawn is replaced
    AwtoOsdEnsure();                            // #479: first OSD use since power-on / wake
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

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
