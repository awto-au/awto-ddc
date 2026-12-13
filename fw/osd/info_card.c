#include "UserCommonInclude.h"
#include "ScalerCommonFunctionInclude.h"                       // GET_COLOR_SPACE / GET_COLOR_DEPTH
#include "console.h"

// input information card (DOWN, #357)
#if(_OSD_TYPE == _REALTEK_2014_OSD)
//---- message cards (#124) ----
static void AwtoInfoLabel(BYTE ucT)
{
    AwtoCardTxt(ucT);
    AwtoPutCol(AWTO_INFO_VAL_COL);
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
        AwtoPutDpRateName(ScalerDpGetLinkRate(ucPort));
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

// Drawn one item per main-loop pass (AwtoOsdSyncPoll, #463): step 1 opens the card + title, then one row per step, the last shows it.
__xdata BYTE g_ucAwtoInfoStep;                  // 0 idle, else the next step
static __xdata BYTE s_ucInfoAct;                // ACTIVE when the draw began (idle card: status row, no timing rows)
static __xdata BYTE s_ucInfoPort;

static void AwtoInfoRow(BYTE ucR)               // card row ucR (0 = input), text of that row
{
    BYTE ucV, ucP, ucI;
    BYTE ucRow = AWTO_CARD_ROW0 + ucR;
    BYTE ucFw = s_ucInfoAct ? (AWTO_INFO_ROWS_ACT - 1) : (AWTO_INFO_ROWS_IDLE - 1);

    if(ucR == 0)
    {
        AwtoInfoLabel(AWTO_CT_INPUT);
        AwtoPortNameFull(s_ucInfoPort);
    }
    else if(ucR == ucFw)
    {
        AwtoInfoLabel(AWTO_CT_FW);
        AwtoPutStr(AWTO_FW_TAG);
    }
    else if(ucR > ucFw)                         // board ports, selector order
    {
        ucI = ucR - ucFw;
        ucP = AwtoSrcPort(ucI);
        if(ucP == s_ucInfoPort)
        {
            AwtoPutChar(AWTO_INFO_MARK);
        }
        AwtoPutCol(AWTO_INFO_NAME_COL);
        AwtoPortNameFull(ucP);
        AwtoPutCol(AWTO_INFO_PST_COL);
        ucV = ui_port_state(ucP - _D1_INPUT_PORT);
        AwtoCardTxt((ucV == AWTO_UPS_DISABLED) ? AWTO_CT_DISABLED : (AWTO_CT_STATE + ucV));
        ucV = (ucP == s_ucInfoPort) ? AWTO_T_STYLE_TEXT : AWTO_T_STYLE_DIM;
        AwtoTextLine(ucRow, ucV);
        AwtoPortIcon(ucI, ucRow, AWTO_INFO_ICON_COL, ucV);
        return;
    }
    else if(s_ucInfoAct == 0)
    {
        AwtoInfoLabel(AWTO_CT_STATUS);
        AwtoCardTxt(AWTO_CT_STATE + ui_port_state(s_ucInfoPort - _D1_INPUT_PORT));
    }
    else if(ucR == 1)
    {
        AwtoInfoLabel(AWTO_CT_RES);
        AwtoPutRes();
    }
    else if(ucR == 2)
    {
        AwtoInfoLabel(AWTO_CT_REFRESH);
        AwtoPutVHz();
        AwtoCardTxt(AWTO_CT_HZ);
    }
    else if(ucR == 3)
    {
        AwtoInfoLabel(AWTO_CT_PCLK);
        AwtoPutPclkMHz();
        AwtoCardTxt(AWTO_CT_HZ + 2);
    }
    else if(ucR == 4)
    {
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
    }
    else if(ucR == 5)
    {
        AwtoInfoLabel(AWTO_CT_LINK);
        AwtoInfoLink(s_ucInfoPort);
    }
    else if(ucR == 6)
    {
        AwtoInfoLabel(AWTO_CT_FOUND);
        AwtoCardTxt(AWTO_CT_WHY + g_ucAwtoSelWhy);
    }
    else
    {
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
    }
    AwtoTextLine(ucRow, AWTO_T_STYLE_TEXT);
}

void AwtoInfoCard(void)                         // the draw starts on the next pass
{
    s_ucInfoPort = SysSourceGetInputPort();
    s_ucInfoAct = (SysModeGetModeState() == _MODE_STATUS_ACTIVE);
    g_ucAwtoInfoStep = 1;
}

void AwtoInfoCardStep(void)
{
    BYTE ucS = g_ucAwtoInfoStep;
    BYTE ucRows = (s_ucInfoAct ? AWTO_INFO_ROWS_ACT : AWTO_INFO_ROWS_IDLE) + AWTO_INFO_ROWS_PORTS;

    if((ucS > 1) && ((GET_OSD_STATE() != _MENU_NONE) || ((g_ucAwtoCardUp == 0) && (g_ucAwtoMapBTo == 0))))
    {
        g_ucAwtoInfoStep = 0;                   // something took the screen (menu, another card, OSD disabled): this card is gone
        return;
    }
    g_ucAwtoInfoStep = ucS + 1;
    s_ucPanelRow = 0;                           // the composer's globals are shared with the console draw between the passes
    s_ucPanelCol = 0;
    s_ucAwtoCols = AWTO_INFO_COLS;
    s_ucFitMode = AWTO_FIT_FRAME;
    if(ucS == 1)
    {
        AwtoCardOpenW(AWTO_INFO_COLS, AWTO_CARD_ROW0 + ucRows + 1, AWTO_CT_INFO);
    }
    else if(ucS <= ucRows + 1)
    {
        AwtoInfoRow(ucS - 2);
    }
    else
    {
        g_ucAwtoInfoStep = 0;
        AwtoCardShow();
        if(g_ucAwtoCardUp != 0)
        {
            ScalerTimerActiveTimerEvent(SEC(_AWTO_INFO_POPUP_SEC), _USER_TIMER_EVENT_OSD_DISABLE);   // the map open cancelled the caller's timer; on-screen time counts from now
        }
    }
}

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
