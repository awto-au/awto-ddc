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

void AwtoInfoCard(void)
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

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
