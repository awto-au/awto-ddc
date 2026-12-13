#include "UserCommonInclude.h"
#include "console.h"

// sync-line value formats (fmt column of fw/awto/sync.tsv): ISO time, NVRAM flush, CEC, monitor, sync done / link, pass, pins, visit, note
#if(_OSD_TYPE == _REALTEK_2014_OSD)
// No parameters or locals in DATA: it sits on the deepest overlay path (flash save -> sync push -> console line).
static __xdata DWORD s_ulAwtoD;                 // days, then day of the era, then day of the year
static __xdata WORD s_usAwtoIsoY;
static __xdata BYTE s_ucAwtoIsoMp;              // March-based month 0..11
__xdata signed char s_cAwtoIsoOfs;       // input: UTC offset, 15 min units

void AwtoPutIso(void)                    // input s_ulAwtoT = unix s, s_cAwtoIsoOfs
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


static __xdata BYTE s_ucNoteI;                  // AwtoPutNote loop index (XDATA: the DATA overlay path is full)

static __xdata BYTE s_ucNoteP;                  // AwtoPutNote: byte position in the DDR line

void AwtoPutNote(BYTE ucLen, WORD usN)    // #273 fmt note: the slot's text; a newer note took the slot: the DDR line of this note (fw/log/hostnote.c)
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

void AwtoPutNvFlush(void)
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

void AwtoPutCec(void)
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

void AwtoPutMon(BYTE ucArg)              // fmt mon (fw/diag/monitor.c; host copy scripts/sync_log.py mon_text): short, a group shares one row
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
        AwtoPutStr("/s, longest watchdog gap "); AwtoPutTenths((WORD)s_ulAwtoLnV); AwtoPutStr(" ms");
    }
    else if(ucArg == AWTO_MON_EV_CACHE)
    {
        AwtoPutStr("cache miss "); AwtoPutTenths((WORD)s_ulAwtoLnV);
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

void AwtoPutSdone(BYTE ucArg)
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

void AwtoPutPass(BYTE ucId, BYTE ucArg)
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

void AwtoPutPart(BYTE ucMs)              // host copy: sync_log value() ms3
{
    AwtoPutNum(ucMs, 1);
    if(ucMs == 0xFF)
    {
        AwtoPutChar('+');
    }
}

void AwtoPutPins(BYTE ucCh, BYTE ucLv)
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
void AwtoPutVisit(BYTE ucArg)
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

static __xdata BYTE s_ucDpT;                    // dplt: attempts (3 = 3+), then the result code

void AwtoPutDplt(BYTE ucArg)                    // fmt dplt (#506): DP training attempt; host copy scripts/sync_log.py sync_dplt
{
    s_ucSdN = ucArg & 7;
    s_ucDpT = ucArg >> 6;
    AwtoPutDpRate((BYTE)(s_ulAwtoLnV >> 24), s_ucSdN);
    ucArg = (ucArg >> 3) & 7;
    AwtoPutStr((ucArg == 0) ? " trained" : (ucArg == 1) ? " failed at CR" : (ucArg == 2) ? " failed at EQ" : (ucArg == 3) ? " stopped in CR" : " stopped in EQ");
    AwtoPutStr(", lanes");
    for(s_ucSdK = 0; s_ucSdK < 3; s_ucSdK++)       // DPCD 202h (lanes 0 / 1) and 203h (lanes 2 / 3), bit k of each lane's nibble
    {
        AwtoPutStr((s_ucSdK == 0) ? " CR " : (s_ucSdK == 1) ? " EQ " : " lock ");
        ucArg = 0;
        for(s_ucSdI = 0; s_ucSdI < s_ucSdN; s_ucSdI++)
        {
            ucArg += (((BYTE)(s_ulAwtoLnV >> ((s_ucSdI < 2) ? 16 : 8)) >> (4 * (s_ucSdI & 1))) >> s_ucSdK) & 1;
        }
        AwtoPutNum(ucArg, 1);
        AwtoPutChar('/');
        AwtoPutNum(s_ucSdN, 1);
    }
    AwtoPutStr(((BYTE)s_ulAwtoLnV & 1) ? ", aligned, " : ", not aligned, ");
    AwtoPutSat(s_ucDpT, 3);
    AwtoPutStr((s_ucDpT == 1) ? " try" : " tries");
}

void AwtoPutSlink(BYTE ucArg)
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
