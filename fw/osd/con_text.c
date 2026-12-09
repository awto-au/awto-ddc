#include "UserCommonInclude.h"
#include "console.h"

// row composer: AwtoPut* into s_pcAwtoRow, text / field writes, fixed card texts, board port names
#if(_OSD_TYPE == _REALTEK_2014_OSD)
//---- debug pop-up + shared text helpers ----
// Shared text layer for every awto diagnostic screen (debug lines, key test, GPIO inputs): ASCII rows composed in s_pcAwtoRow,
// drawn with the menu's Spleen cells (ui_text); the SDK proportional font is not used here.
__xdata char s_pcAwtoRow[AWTO_T_MAXCOLS];  // #157: glyphs converted in place (no tile copy)
__xdata BYTE s_ucAwtoCut;                // characters dropped past the box since the row began (OSD fit guard)
__xdata BYTE s_ucFitMode;                // AWTO_FIT_*: what counts as cut for the box being drawn
BYTE __data d_s_ucAwtoLen;
BYTE s_ucAwtoCols;
__xdata _Bool s_bAwtoWrap;                         // main-page log line: a full row sets s_bAwtoOver (AwtoConWrapLine draws two rows)
__xdata _Bool s_bAwtoOver;
__xdata _Bool s_bAwtoSkip;                         // second pass of a wrapped line: the first s_ucLogI characters are dropped
__xdata BYTE s_ucLnStyle;                // main-page log row: text style of its colour class (AwtoSyncLine sets it)
__xdata BYTE s_ucLogI;                   // GPIO page backfill: change-ring seq; host-time row: shift index; wrap: skip count

BYTE s_ucPanelCol;
BYTE s_ucPanelRow;
void AwtoPutChar(char c)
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

void AwtoPutCol(BYTE ucCol)
{
    while(d_s_ucAwtoLen < ucCol)
    {
        AwtoPutChar(' ');
    }
}

void AwtoPutStr(const char *s)
{
    while(*s != 0)
    {
        AwtoPutChar(*s++);
    }
}

// Digits low first into the row, then reversed in place: no digit buffer (10 B XDATA), no extra local (deep DATA path).
void AwtoPutNumL(unsigned long ulV, BYTE ucMin)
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

void AwtoPutNumW(WORD usV, BYTE ucMin)         // value <= 16 bit: both arguments in registers
{
    AwtoPutNumL(usV, ucMin);
}

void AwtoPutHex2(BYTE ucV)
{
    AwtoPutChar("0123456789ABCDEF"[ucV >> 4]);
    AwtoPutChar("0123456789ABCDEF"[ucV & 15]);
}

// ulV in thousandths -> "int.ddd" (#34: every frequency with 3 decimals)
void AwtoPutMilli(unsigned long ulV)
{
    AwtoPutNum(ulV / 1000, 1);
    AwtoPutChar('.');
    AwtoPutNum(ulV % 1000, 3);
}

void AwtoPutVolt(BYTE ucRaw)                 // 8 bit ADC code on a 3.3 V reference
{
    AwtoPutMilli(((unsigned long)ucRaw * 3300 + 127) / 255);
    AwtoPutChar('V');
}

// Generic text write: ucN characters of pc at map row ucRow, column ucCol. pc is overwritten with the glyph ids.
void AwtoTextAt(BYTE ucRow, BYTE ucCol, char __xdata *pc, BYTE ucN, BYTE ucStyle)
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
__xdata BYTE s_ucFitCut;                 // cells over of a cut row not logged yet (0 = none)

static void AwtoFitCheck(void)
{
    if((s_ucFitMode != AWTO_FIT_OFF) && ((s_ucAwtoCut != 0) || ((s_ucFitMode == AWTO_FIT_FRAME) && (s_ucFitEnd >= s_ucAwtoCols))))
    {
        s_ucFitCut = s_ucAwtoCut + 1;
    }
    s_ucAwtoCut = 0;
}

void AwtoTextLine(BYTE ucLine, BYTE ucStyle)
{
    s_ucFitEnd = d_s_ucAwtoLen;
    while((s_ucFitEnd > 1) && (s_pcAwtoRow[s_ucFitEnd - 1] == ' '))
    {
        s_ucFitEnd--;                           // trailing blanks are no text
    }
    AwtoFitCheck();
    AwtoPutCol(s_ucAwtoCols);
    AwtoTextAt(s_ucPanelRow + ucLine, s_ucPanelCol, s_pcAwtoRow, s_ucAwtoCols, ucStyle);
    AwtoRowStart();
}

// Field update: text composed with AwtoPut* since AwtoFieldBegin is written at exactly row ucRow, column ucCol (nothing else touched).
void AwtoFieldBegin(void)
{
    d_s_ucAwtoLen = 0;
    s_ucAwtoCut = 0;
}

void AwtoFieldEnd(BYTE ucRow, BYTE ucCol, BYTE ucStyle)
{
    s_ucFitEnd = ucCol + d_s_ucAwtoLen;
    AwtoFitCheck();
    AwtoTextAt(s_ucPanelRow + ucRow, s_ucPanelCol + ucCol, s_pcAwtoRow, d_s_ucAwtoLen, ucStyle);
    AwtoRowStart();
}

// Rotate-xor hash of s_pcAwtoRow[ucFrom..ucTo): "did this text change" without a copy of it (XDATA).
BYTE AwtoRowHash(BYTE ucFrom, BYTE ucTo)
{
    BYTE ucH = ucTo - ucFrom;

    while(ucFrom < ucTo)
    {
        ucH = (BYTE)((ucH << 3) | (ucH >> 5)) ^ (BYTE)s_pcAwtoRow[ucFrom++];
    }
    return ucH;
}

// Time formatters keep their values in XDATA: they sit on the deepest DATA overlay path (flash save -> sync line).
__xdata DWORD s_ulAwtoT;                 // AwtoPutClock input: seconds of the day

void AwtoPutClock(void)                  // s_ulAwtoT -> hh:mm:ss
{
    AwtoPutNum(s_ulAwtoT / 3600, 2);
    AwtoPutChar(':');
    AwtoPutNum((s_ulAwtoT / 60) % 60, 2);
    AwtoPutChar(':');
    AwtoPutNum(s_ulAwtoT % 60, 2);
}

// Board ports from the PCB config (type = port << 4 | kind). ui_port_state (fw/settings/settings_glue.c) knows D1..D3 only.
#if((_D0_INPUT_PORT_TYPE != _D0_NO_PORT) || (_D4_INPUT_PORT_TYPE != _D4_NO_PORT) || (_D5_INPUT_PORT_TYPE != _D5_NO_PORT) || (_D6_INPUT_PORT_TYPE != _D6_NO_PORT))
#error "source selector: ui_port_state covers D1..D3 only"
#endif
#if((_D1_INPUT_PORT_TYPE == _D1_NO_PORT) || (_D2_INPUT_PORT_TYPE == _D2_NO_PORT) || (_D3_INPUT_PORT_TYPE == _D3_NO_PORT))
#error "source selector: rows are D2 D3 D1 (AWTO_SRC_ROW_OF)"
#endif
const __code BYTE tAwtoSrcType[] = {_D2_INPUT_PORT_TYPE, _D3_INPUT_PORT_TYPE, _D1_INPUT_PORT_TYPE};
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
// GENERATED-BEGIN awto_card_off
// Generated by scripts/gen_awto_sync.py from tAwtoCardS: do not edit, rerun the script.
#if(_FREEZE_SUPPORT == _ON)
#define AWTO_CTO_C0         11
#else
#define AWTO_CTO_C0         0
#endif
#define AWTO_CTO_S1         (AWTO_CTO_C0)
#if(_DP_MST_SUPPORT == _ON)
#define AWTO_CTO_C1         18
#else
#define AWTO_CTO_C1         0
#endif
#define AWTO_CTO_S2         (AWTO_CTO_C0 + AWTO_CTO_C1)
static const __code WORD tAwtoCardOff[] = {
    0, 6, 18, 23, 29, 37, 46, 56, 62, 69,
    74, 84, 93, 107, 119, 131, 142, 155, 172, 175,
    179, 191, 202, 210, 211, 223, 224, 229, 230, 237,
    241, 242, 247, 248, 249, 250, 258, 262, 266, 271,
    276, 283, 288, 295, 303, 313, 325, 332, 342, 353,
    359, 363, 373, 378, 383, 392, 400, 406, 423, 433,
    442, 460, 464, 467, 476, 490, 505, 517, 528, 543,
    554, 566, 576,
#if(_FREEZE_SUPPORT == _ON)
    589,
#endif
#if(_DP_MST_SUPPORT == _ON)
    589 + AWTO_CTO_S1,
#endif
    589 + AWTO_CTO_S2, 596 + AWTO_CTO_S2, 606 + AWTO_CTO_S2, 615 + AWTO_CTO_S2, 619 + AWTO_CTO_S2, 631 + AWTO_CTO_S2, 643 + AWTO_CTO_S2, 655 + AWTO_CTO_S2, 661 + AWTO_CTO_S2, 668 + AWTO_CTO_S2,
    672 + AWTO_CTO_S2, 685 + AWTO_CTO_S2, 688 + AWTO_CTO_S2, 694 + AWTO_CTO_S2,
};
static_assert(sizeof(tAwtoCardS) == 700 + AWTO_CTO_S2);      // the table above matches the texts
// GENERATED-END awto_card_off

// Appends text ucI to the composed row; ucN != 0: then "<n> (" text ucI + 1 "<n>)" (port name pair: one table walk)
void AwtoCardTxtN(BYTE ucI, BYTE ucN)
{
    const __code char *pc = tAwtoCardS + tAwtoCardOff[ucI];

    ucI = 0;                                    // now: 1 = second text of the pair
    for(;;)
    {
        while(*pc != 0)
        {
            AwtoPutChar(*pc++);
        }
        if(ucN == 0)
        {
            return;
        }
        AwtoPutNum(ucN, 1);
        if(ucI != 0)
        {
            AwtoPutChar(')');
            return;
        }
        AwtoPutStr(" (");
        ucI = 1;
        pc++;
    }
}

//---- source selector (#134) ----
BYTE AwtoSrcPort(BYTE ucI)               // selector row 1..n -> input port
{
    return tAwtoSrcType[ucI - 1] >> 4;
}

void AwtoPortName(BYTE ucPort)          // "DP-1", "HDMI-n" (n-th HDMI port of the board), else "Input Dn" (Dan, 2026-11-12)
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
void AwtoPortNameFull(BYTE ucPort)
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
            AwtoCardTxtN((ucT == _PORT_DP) ? AWTO_CT_DPFULL : AWTO_CT_HDMIFULL, ucN);
            return;
        }
    }
    AwtoPortName(ucPort);
}

bit AwtoPortIsDp(BYTE ucPort)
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

void AwtoPutTenthsW(WORD usV)                   // 0.1-unit value -> "59.9" (AwtoPutTenths picks W / L by type)
{
    AwtoPutNum(usV / 10, 1);
    AwtoPutChar('.');
    AwtoPutNum(usV % 10, 1);
}

void AwtoPutTenthsL(DWORD ulV)
{
    AwtoPutNum(ulV / 10, 1);
    AwtoPutChar('.');
    AwtoPutNum(ulV % 10, 1);
}

void AwtoPutRes(void)                           // the active input: "3840x2160"
{
    AwtoPutNum(GET_INPUT_TIMING_HWIDTH(), 1);
    AwtoPutChar('x');
    AwtoPutNum(GET_INPUT_TIMING_VHEIGHT(), 1);
}

void AwtoPutVHz(void)                           // refresh, no unit: exact mHz when counted (awto_freq, #34), else the SDK 0.1 Hz value
{
    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutMilli(g_stAwtoFreq.ulVFreqmHz);
    }
    else
    {
        AwtoPutTenthsW(GET_INPUT_TIMING_VFREQ());
    }
}

void AwtoPutPclkMHz(void)                       // pixel clock, no unit: exact kHz when counted, else the SDK 0.1 MHz value
{
    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoPutMilli(g_stAwtoFreq.ulPclkHz / 1000);
    }
    else
    {
        AwtoPutTenthsW(ScalerSyncGetInputPixelClk());
    }
}

void AwtoPutDpRateName(BYTE ucRate)             // "RBR" / "HBR" / "HBR2" / "HBR3", else the DPCD byte in hex
{
    if(ucRate == _DP_LINK_RBR) AwtoCardTxt(AWTO_CT_RBR);
    else if(ucRate == _DP_LINK_HBR) AwtoCardTxt(AWTO_CT_RBR + 1);
    else if(ucRate == _DP_LINK_HBR2) AwtoCardTxt(AWTO_CT_RBR + 2);
    else if(ucRate == _DP_LINK_HBR3) AwtoCardTxt(AWTO_CT_HBR3);
    else AwtoPutHex2(ucRate);
}

void AwtoPutDpRate(BYTE ucRate, BYTE ucLanes)
{
    AwtoPutDpRateName(ucRate);
    AwtoPutStr(" x");
    AwtoPutNum(ucLanes, 1);
}

// #157 unix s + UTC offset (15 min) -> "2026-11-12T08:45:10+11:00" (days -> civil date: H. Hinnant's civil_from_days).
// Port item i: its input icon (16 px DP / HDMI, #265 m99) in cells ucCol, ucCol + 1 of row ucRow; 8 px fonts only (else the cells stay blank)
void AwtoPortIcon(BYTE ucI, BYTE ucRow, BYTE ucCol, BYTE ucStyle)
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

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
