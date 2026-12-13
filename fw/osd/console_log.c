#include "UserCommonInclude.h"
#include "video_flash.h"                                       // AwtoConVfRow: the writer copy's progress row (#416)
#include "console.h"

// console log pane: one sync-ring line per row (time columns, joins, wrap), backfill, terminal roll-up
#if(_OSD_TYPE == _REALTEK_2014_OSD)
// One sync-ring entry as a log line: " +  12 ms:D2 timing 3840x2160" (texts and formats: fw/awto/sync.tsv).
__xdata DWORD s_ulAwtoLnV;               // #157: value + time in XDATA (DATA overlay path depth, see AwtoPutIso)
__xdata WORD s_usAwtoLnMs;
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
#define AWTO_LN_PAIR(a, x, b, y)    ((AWTO_LN_MON(a, x) && AWTO_LN_MON(b, y)) || ((a) == AWTO_SYNC_EV_PHASE) || (((a) == AWTO_SYNC_EV_FBUF) && ((b) == AWTO_SYNC_EV_MCFG)) || \
                                     (((a) == AWTO_SYNC_EV_DVF) && ((b) == AWTO_SYNC_EV_SCALE)) || (((a) == AWTO_SYNC_EV_SCALE) && ((b) == AWTO_SYNC_EV_LIMIT)) || \
                                     (((a) == AWTO_SYNC_EV_VFREQ) && ((b) == AWTO_SYNC_EV_PCLK)) || (((a) == AWTO_SYNC_EV_VMOVE) && ((b) == AWTO_SYNC_EV_VFREQ)) || (AWTO_LN_PART(a, x) && ((b) == AWTO_SYNC_EV_MSTEP) && ((y) == (x) + 3)))
// #216 AwtoMparts rows: M-domain E2 40 -> 43 -> 46 -> 49, FRC control E2 4B -> 4E -> 51; fine tune E2 24 / 2C -> +3 -> +6
#define AWTO_LN_PART(a, x)  (((a) == AWTO_SYNC_EV_MSTEP) && (((x) == AWTO_MSUB_SETTINGS) || ((x) == AWTO_MSUB_MEMINIT) || ((x) == AWTO_MSUB_FRC) || \
                             ((x) == AWTO_MSUB_FRC_IVS2DVS) || ((x) == AWTO_MSUB_FRC_DISPLAY) || ((x) == AWTO_TRIM_EV_MEAS) || \
                             ((x) == AWTO_TRIM_EV_MEAS + 3) || ((x) == AWTO_TRIM_EV_REUSE) || ((x) == AWTO_TRIM_EV_REUSE + 3)))
#define AWTO_LN_LEADS(a, x) (AWTO_LN_MON(a, x) || ((a) == AWTO_SYNC_EV_PHASE) || ((a) == AWTO_SYNC_EV_FBUF) || ((a) == AWTO_SYNC_EV_DVF) || ((a) == AWTO_SYNC_EV_SCALE) || \
                             ((a) == AWTO_SYNC_EV_VFREQ) || ((a) == AWTO_SYNC_EV_VMOVE) || AWTO_LN_PART(a, x))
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
__xdata DWORD s_ulLnU;                   // AwtoPutDelta / AwtoPutPad scratch
static __xdata DWORD s_ulLnT;
static __xdata BYTE s_ucLnW;
static __xdata BYTE s_ucLnTenth;
static __xdata BYTE s_ucLnPrevOk;               // 0 = no line above in the ring: blank column
static __xdata BYTE s_ucLnStart;                // 1 = the line is an episode start (red row)
__xdata BYTE s_ucLnCur;                  // ring seq of the line composed (AwtoPutCec)
__xdata BYTE s_ucLnWide = 1;             // 0 only while the selector's narrow log pane composes (AwtoSrcLog)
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
static __xdata BYTE s_ucConWrapI;               // != 0: a wrapped line's second row is due, its first row's characters (#463)
static __xdata BYTE s_ucConWrapJ;               // its last joined line (s_ucLnJ of the first row)
#define AWTO_CON_CELLS_PASS AWTO_T_MAXCOLS      // console cells per main-loop pass (#463): one row or one roll + title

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
        s_lLnD = (puc[0] == AWTO_SYNC_EV_BOOT) ? (long)AWTO_LN_MS(puc) : 0;    // boot: since the MCU reset
#else
        s_lLnD = (puc[0] == AWTO_SYNC_EV_BOOT) ? (long)AWTO_LN_MS(puc) : 0;      // boot: since the MCU reset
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

    if((s_ucLnJoinOk == 0) || (s_ucLnWide == 0) || (AWTO_SYNC_NEXT(ucSeq) == g_stAwtoSync.ucSeq) || (AWTO_LN_LEADS(puc[0], puc[1]) == 0) ||
       ((s_ucConWrapI != 0) && (ucSeq == s_ucConWrapJ)))   // a wrapped line's second row: the joins of its first row, no newer line
    {
        return 0;
    }
    s_ulLnT = ((DWORD)puc[0] << 24) | ((DWORD)puc[1] << 16) | AWTO_LN_MS16(puc);     // puc may be the DDR cache slot the next read reuses
    pucN = AwtoSyncAt(AWTO_SYNC_NEXT(ucSeq));
    return AWTO_LN_PAIR((BYTE)(s_ulLnT >> 24), (BYTE)(s_ulLnT >> 16), pucN[0], pucN[1]) && ((WORD)(AWTO_LN_MS16(pucN) - (WORD)s_ulLnT) <= AWTO_LN_JOIN_MS);
}

void AwtoSyncLine(BYTE ucSeq)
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
        case 40: AwtoPutDplt(puc[1]); break;                                                       // dplt: DP training attempt (#506)
        case 33: AwtoPutVisit(puc[1]); break;                                                      // visit: search reached / left a port
        case 34: AwtoPutPass(puc[0], puc[1]); break;                                               // pass: main-loop stage timing (#311)
        case 35: AwtoPutPins(puc[6], puc[7]); break;                                               // pins: HPD / cable levels of one poll (#359)
        case 37: AwtoPutHex2(puc[4]); AwtoPutHex2(puc[5]); AwtoPutHex2(puc[6]); AwtoPutHex2(puc[7]); break;    // id: 32-bit image id, 8 hex digits (#497)
        case 38:                                                                                   // ms3: three parts' ms from bit 23, 255 = "255+" (#216)
            AwtoPutPart(puc[5]); AwtoPutChar('/'); AwtoPutPart(puc[6]); AwtoPutChar('/'); AwtoPutPart(puc[7]);
            break;
        case 39:                                                                                   // ms4: four parts' ms, part 0 in bits 31..24 (#497)
            AwtoPutPart(puc[4]); AwtoPutChar('/'); AwtoPutPart(puc[5]); AwtoPutChar('/'); AwtoPutPart(puc[6]); AwtoPutChar('/'); AwtoPutPart(puc[7]);
            break;
        default: break;
    }
    AwtoSyncTxt(usRow - 1, 1);
AwtoLnNext:
    if(AwtoLnJoins(puc, s_ucLnJ) != 0)
    {
        AwtoPutStr(AWTO_LN_MON(puc[0], puc[1]) ? ", " : " | ");     // heartbeat fields read as one sentence (#416)
        s_ucLnJ = AWTO_SYNC_NEXT(s_ucLnJ);
        s_ucLnCur = s_ucLnJ;                    // AwtoPutCec reads the joined line's entry, not the row's first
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

// Log pane (#144, #157): main page = sync / power lines, full width; GPIO page = input changes only (right of the table).
// One line per entry, newest above the "-----" marker.
static __xdata BYTE s_ucLogHead;
static __xdata BYTE s_ucLogFull;                // 0 = first lap: rows below the head are blank, so lines are drawn unpadded

static __xdata BYTE s_ucConSyncSeq;             // #139: sync ring seq the log has shown up to

// #463 per-pass cell budget: a step (map roll + title, one log row) draws only if its cells fit what this pass has left;
// the first step of a pass always draws. Pass = the diag heartbeat (one count per main-loop pass).
static __xdata BYTE s_ucConPass;                // heartbeat low byte the budget belongs to
static __xdata BYTE s_ucConCells;               // cells left this pass

static bit AwtoConSpend(BYTE ucN)               // 1 = ucN cells taken from this pass's budget; 0 = next pass
{
    if(s_ucConPass != (BYTE)isr_g_stAwtoDiag.usHeartbeat)
    {
        s_ucConPass = (BYTE)isr_g_stAwtoDiag.usHeartbeat;
        s_ucConCells = AWTO_CON_CELLS_PASS;
    }
    else if(ucN > s_ucConCells)
    {
        return 0;
    }
    s_ucConCells = (ucN >= s_ucConCells) ? 0 : (BYTE)(s_ucConCells - ucN);
    return 1;
}

void AwtoConLogInit(void)
{
    s_ucConWrapI = 0;
    s_ucLogHead = 0;
    s_ucLogFull = 0;
    s_ucPanelCol = AWTO_LOG_COL;
    s_ucAwtoCols = AWTO_LOG_W;
    s_ucPanelRow = AWTO_LOG_HDR;
    AwtoRowStart();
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
    AwtoConSpend(AWTO_CON_CELLS_PASS);          // the open drew the title + header: the backfill starts next pass
}

static void AwtoConLogStart(void)               // next log row: compose with AwtoPut*, then AwtoConLogEnd
{
    s_ucPanelCol = AWTO_LOG_COL;
    s_ucAwtoCols = AWTO_LOG_W;
    s_ucPanelRow = AWTO_LOG_ROW0 + s_ucLogHead;
    AwtoRowStart();
    s_ucLnStyle = AWTO_T_STYLE_LOG;              // class normal: a row with no class row (#465)
    s_bAwtoWrap = (d_s_ucConOpen == AWTO_CON_MAIN);
    s_ucFitMode = AWTO_FIT_OFF;                 // main page wraps; the GPIO page log pane clips (open question, see the OSD fit issue)
    s_bAwtoOver = 0;
}

// #416: the flash-in-video writer copy writes "flash write: sector k / n" into the next main-page log row while EA = 0 (no console
// code runs then): its OSD address, cell bytes and glyphs are latched here, before the write phase. Console closed / row off view: off.
extern WORD osd_tc_cells_at(BYTE ucRow, BYTE ucCell, BYTE ucN, BYTE ucStyle, BYTE __xdata *pucOut);
static void AwtoConLogPast(void);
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
    if(s_ucConWrapI != 0)                       // a wrapped line's second row not drawn yet: its row is the writer's
    {
        s_ucLnJ = s_ucConWrapJ;
        AwtoConLogPast();
        s_ucConWrapI = 0;
        s_ucLogHead++;
        ucRow++;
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

// Main page: 1 = log row s_ucLogHead + ucDown is in view (rolled up one row if it was below); 0 = not this pass (budget) or
// map end (s_ucConRedraw: full redraw requested).
static bit AwtoConLogRoom(BYTE ucDown)
{
    if((d_s_ucConOpen != AWTO_CON_MAIN) || (AWTO_LOG_ROW0 + s_ucLogHead + ucDown < s_ucConFirst + AWTO_VIEW_ROWS))
    {
        return 1;
    }
    if(AWTO_LOG_ROW0 + s_ucLogHead + ucDown < AWTO_CON_ROWS)
    {
        if(AwtoConSpend(AWTO_T_MAXCOLS) == 0)
        {
            return 0;
        }
        if(osd_tc_scroll(s_ucConFirst + 1) != s_ucConFirst)
        {
            s_ucConFirst++;
            AwtoConTitleBar();                  // title over the new top row (its log line scrolls off)
            return 1;
        }
    }
    s_ucConRedraw = 1;                          // roll-up limit (map rows, 12-bit base): redraw from the ring
    return 0;
}

// Main-page log line wider than a row (s_bAwtoOver): the row is drawn up to its last space (fw/osd/conwrap.c); a later pass
// (#463 budget) composes the line again with s_ucConWrapI characters dropped, the rest on the next row at the text column
// (AwtoConWrapRest). Two rows at most (gen_awto_sync.py checks the texts).
static void AwtoConWrapLine(void)
{
    s_bAwtoWrap = 0;
    s_bAwtoOver = 0;
    AwtoTextAt(s_ucPanelRow, s_ucPanelCol, s_pcAwtoRow, AwtoConWrapBreak(s_pcAwtoRow, d_s_ucAwtoLen, AWTO_LOG_TXT0, &s_ucConWrapI), s_ucLnStyle);
    s_ucConWrapJ = s_ucLnJ;
    s_ucLnJoinOk = 0;
    g_ucAwtoAtLaps = 0;
    AwtoRowStart();
}

static void AwtoConLogEnd(void)
{
    if(d_s_ucConOpen == AWTO_CON_MAIN)            // terminal: rows only go down; a long line takes two (AwtoConWrapLine)
    {
        s_bAwtoWrap = 0;
        AwtoTextLine(0, s_ucLnStyle);
        if(s_ucPanelRow != AWTO_LOG_ROW0 + s_ucLogHead)
        {
            s_ucLogHead++;                      // a wrapped line's second row (AwtoConWrapRest)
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
    AwtoRowStart();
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
static void AwtoConLogPast(void)                // the ring past the row's line (+ its joined lines) / from the start row to the backfill
{
    s_ucLnJoinOk = 0;
    s_ucConSyncSeq = (s_usLnHid != 0) ? s_ucLnJumpSeq : AWTO_SYNC_NEXT(s_ucLnJ);
    s_usLnHid = 0;
    g_ucAwtoAtLaps = 0;
}

static void AwtoConLogNext(void)                // after a row's compose: past its lines, the host-time tail, draw
{
    AwtoConLogPast();
    if((s_ucConSyncSeq != g_stAwtoSync.ucSeq) && (AWTO_LOG_EV(s_ucConSyncSeq) == AWTO_SYNC_EV_HOSTFW) &&
       (AWTO_LOG_EV(AWTO_SYNC_BACK(s_ucConSyncSeq, 1)) == AWTO_SYNC_EV_HOST))
    {
        AwtoConLogTail();
    }
    AwtoConLogEnd();
    s_bAwtoOver = 0;
}

// Second row of a wrapped line (AwtoConWrapLine), a later pass: the line composed again, its first row's characters dropped.
// No locals: under AwtoConLogSync (deep DATA path).
static void AwtoConWrapRest(void)
{
    if(AwtoConLogRoom(1) == 0)
    {
        if(s_ucConRedraw != 0)                  // map end: the redraw shows the line
        {
            s_ucLnJ = s_ucConWrapJ;
            AwtoConLogPast();
            s_ucConWrapI = 0;
            s_ucLogHead++;
        }
        return;
    }
    if(AwtoConSpend(AWTO_LOG_W_MAIN) == 0)
    {
        return;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_CONLINE);
    AwtoConLogStart();
    s_bAwtoWrap = 0;
    s_ucPanelRow++;
    AwtoPutCol(AWTO_LOG_TXT0);
    g_ucAwtoAtLaps = (s_usLnHid != 0) ? s_ucLnLaps : 0;
    s_ucLnJoinOk = 1;
    s_ucLogI = s_ucConWrapI;
    s_bAwtoSkip = 1;
    AwtoSyncLine(s_ucConSyncSeq);
    s_bAwtoSkip = 0;
    s_ucConWrapI = 0;                           // after the compose: AwtoLnJoins stops at s_ucConWrapJ while it is set
    AwtoConLogNext();
}

void AwtoConLogSync(void)                       // #139: new sync ring lines, one log row each (same decoder as the selector)
{
    if((AWTO_CON_LIVE() == _FALSE) || (g_ucAwtoMapBTo != 0))
    {
        return;                                 // #162 s3: a fast switch's frame checks first; a map B card draw (#357): the OSD poll draws the lines after
    }
    if(s_ucConWrapI != 0)
    {
        if((d_s_ucConOpen == AWTO_CON_MAIN) && (AwtoConLost() == 0))
        {
            AwtoConWrapRest();
        }
        return;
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
        if(AwtoConLogRoom(0) == 0)
        {
            return;                             // next pass (budget) / the redraw backfills it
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
        if(AwtoConSpend(AWTO_LOG_W_MAIN) == 0)
        {
            s_ucLnJoinOk = 0;
            g_ucAwtoAtLaps = 0;
            return;                             // the map roll took this pass's budget
        }
        AWTO_WDT_FEED(AWTO_WDT_S_CONLINE);      // bounded: one row per call
        AwtoConLogStart();
        AwtoSyncLine(s_ucConSyncSeq);
        if(s_bAwtoOver != 0)
        {
            AwtoConWrapLine();                  // first row now, the rest on a later pass
            return;
        }
        AwtoConLogNext();
    }
}

unsigned char AwtoConBusy(void)                 // loop pacing: the open log has rows it can draw (one step per pass); an idle open console sleeps
{
    return (d_s_ucConOpen == AWTO_CON_MAIN) && ((s_ucConSyncSeq != g_stAwtoSync.ucSeq) || (s_ucConWrapI != 0)) && (AWTO_CON_LIVE() != _FALSE) &&
           (AwtoConLost() == 0) && (((s_ucConPass == (BYTE)isr_g_stAwtoDiag.usHeartbeat) && (s_ucConCells < AWTO_LOG_W_MAIN)) ||
           (AwtoConLogRoom(s_ucConWrapI != 0) != 0));
}

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
