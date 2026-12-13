#include "SysInclude.h"

// #139 sync / power-on log: a small I2C-readable ring of stage events (RL6449_Project.h StAwtoSync), one episode per
// power-on / input switch / wake. Texts: fw/awto/sync.tsv (scripts/gen_awto_sync.py); host decoder: scripts/sync_log.py.
// Also the port getters the selector rows read (stage, DDC activity, idle TMDS clock).
extern volatile WORD isr_g_usTmdsOffLineMeasureClk [[awto::isr_shared("main writes it with EX0 masked (TMDS Rx2/Rx3 PhySetDeferred); EXINT0 only reads")]];              // ScalerCommonSync.c: SDK TMDS clock at freq-stable, 0.1 MHz
__xdata __at(AWTO_SYNC_ADDR) StAwtoSync g_stAwtoSync;
static __xdata BYTE s_pucAwtoSyncDet[3];          // D1..D3: last predetect (bit0) | source type << 1 seen by the port detect
__xdata BYTE g_ucAwtoScanStage;                     // input-sync timeline: step a scan stopped at (AWTO_SCAN_STAGE sites in the SDK)
__xdata WORD g_usAwtoScanT0;
__xdata BYTE g_ucAwtoFbRule;                        // ScalerScalingUpdateFIFOScalingSize: which frame buffer rule fired
__xdata WORD g_usAwtoHsdBw;                         // FRC width limits (pixels) from DDR bandwidth / space, 0xFFFF = not limited
__xdata WORD g_usAwtoHsdSp;
static __xdata WORD s_usAwtoDpLtT0;                 // DP: AwtoMs low word when the main loop first saw link training under way (0 = not)
static __xdata BYTE s_pucAwtoScanWhy[3];            // D1..D3: last scan line written (repeats are not logged)
static __xdata BYTE s_ucAwtoScanN;                  // scan / visit / slow-wait lines this episode (caps AWTO_SCAN_LOG_MAX / AWTO_WAIT_SYNC_MAX)
static __xdata BYTE s_ucAwtoVisitN;
static __xdata BYTE s_ucAwtoWaitN;
static __xdata WORD s_usAwtoVisitT0;
static __xdata WORD s_usAwtoStageT0;
static bit d_s_bAwtoStageOn;
static __xdata BYTE s_pucAwtoDdcAge[3];           // D1..D3: DDC polls left in which the port counts as live
extern bit SysSourceGetCableDetect(BYTE ucInputPort);           // SysInterface.h (not in this translation unit)
static __xdata BYTE s_ucVisitPort;                 // port the search is on (0 = reached line not written yet), reset per visit / episode
static __xdata BYTE s_ucVisitFlags;                // AWTO_VISIT_SEEN / DWELL
static __xdata BYTE s_ucVisitFlap;                 // predetect edges this visit (counted here: the repeated C1 / C4 lines collapse in the ring)

// GENERATED-BEGIN awto_sync_rows
#define AWTO_SYNC_ROWS 506
#pragma place group(sync_11)
static const __code BYTE tAwtoSyncRowId[506] = {
    0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA,
    0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA,
    0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xBA, 0xD0, 0xD0, 0xD0, 0xD0, 0xD0, 0xD1,
    0xD1, 0xD2, 0xD2, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4, 0xD4,
    0xD4, 0xD4, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD8, 0xD9, 0xC0, 0xC0, 0xC0, 0xC0, 0xC0, 0x10, 0x10,
    0x10, 0x10, 0x10, 0x10, 0x10, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11,
    0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11,
    0x11, 0x11, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x12, 0x13, 0x14,
    0x1C, 0x1C, 0x1C, 0x1C, 0x90, 0x90, 0x90, 0x90, 0xA0, 0xA0, 0xA0, 0xA0, 0xA8, 0xB0, 0xB1, 0xC1,
    0xC6, 0xC2, 0xC4, 0xC5, 0xC7, 0xC8, 0xC9, 0xC3, 0xC3, 0xC3, 0xC3, 0xC3, 0xC3, 0xCA, 0xCA, 0xCA,
    0xCB, 0xCC, 0xE7, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xFA, 0xAA, 0xE8, 0xE8, 0xEA,
    0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC, 0xEC,
    0xEC, 0xEC, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9,
    0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xE9, 0xCD,
    0xCE, 0xD3, 0xDC, 0xDD, 0xDA, 0xDB, 0xDE, 0xDF, 0xDF, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0,
    0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE0, 0xE1, 0xE1, 0xE1, 0xE1, 0xE1, 0xE1, 0xE1,
    0xE1, 0xE1, 0xE1, 0xE1, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5,
    0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE5, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2,
    0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2, 0xE2,
    0xE2, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3,
    0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE3, 0xE4, 0xE4, 0xE4, 0xE4, 0xE4, 0xE4, 0xE4,
    0xE4, 0xE4, 0xE4, 0xE4, 0xE4, 0xE4, 0xE4, 0xCF, 0xCF, 0xCF, 0xCF, 0xCF, 0xF0, 0xF0, 0xF0, 0xF0,
    0xF0, 0xF0, 0xF1, 0xF1, 0xF1, 0xF1, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2,
    0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2, 0xF2,
    0xF2, 0xF3, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4, 0xF4,
    0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF5, 0xF6, 0xF6, 0xF6, 0xF6, 0xF6, 0xF6,
    0xF7, 0xF7, 0xF7, 0xF7, 0xF7, 0xF7, 0xF7, 0xF8, 0xF8, 0xF8, 0xF8, 0xF8, 0xF8, 0xF8, 0xF8, 0xF8,
    0xF9, 0xF9, 0xF9, 0xFB, 0xFB, 0xFB, 0xFB, 0xFB, 0xFB, 0xFC, 0x94, 0x94, 0x95, 0x9A, 0x99, 0x99,
    0x9B, 0x96, 0x96, 0x98, 0x98, 0x98, 0xEF, 0xFF, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE,
    0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE, 0xFE,
    0xE6, 0xE6, 0xE6, 0xEB, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED,
    0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xED, 0xEE, 0xFD};
#pragma place group(sync_11)
static const __code BYTE tAwtoSyncRowArg[506] = {
    0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10,
    0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C, 0x1D, 0x1E, 0x1F, 0x20,
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x01, 0x02, 0x03, 0x04, 0x05, 0x01,
    0x06, 0x01, 0x03, 0x01, 0x02, 0x03, 0x04, 0x05, 0x16, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37,
    0x38, 0x39, 0x0C, 0xFF, 0xFF, 0xFF, 0x01, 0x02, 0xFF, 0x01, 0x02, 0x03, 0x04, 0x05, 0x04, 0x06,
    0x08, 0x0A, 0x0C, 0x0E, 0x0F, 0x01, 0x12, 0x1B, 0x23, 0x2B, 0x34, 0x49, 0x94, 0x9A, 0xA4, 0xAB,
    0xB0, 0x4A, 0xC1, 0xC2, 0xCA, 0xD1, 0xE1, 0xE2, 0xE4, 0xE5, 0xE6, 0xE7, 0xE3, 0xC6, 0xC7, 0xCB,
    0xCC, 0xFF, 0x00, 0x01, 0x05, 0x02, 0x12, 0x22, 0x32, 0x03, 0x13, 0x23, 0x33, 0x04, 0xFF, 0xFF,
    0x00, 0x01, 0x02, 0x03, 0x14, 0x15, 0x16, 0x17, 0x01, 0x03, 0x04, 0xFF, 0x10, 0xFF, 0xFF, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x01, 0x02, 0xFF,
    0xFF, 0xFF, 0xFF, 0x05, 0x03, 0x10, 0x12, 0x13, 0x14, 0x19, 0x21, 0x22, 0xFF, 0x01, 0x03, 0xFF,
    0x02, 0x12, 0x22, 0x82, 0x92, 0x42, 0x52, 0x62, 0x72, 0x03, 0x13, 0x23, 0x83, 0x93, 0x43, 0x53,
    0x63, 0x73, 0x01, 0x11, 0x15, 0x16, 0x20, 0x21, 0x22, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36,
    0x37, 0x41, 0x42, 0x43, 0x44, 0x50, 0x51, 0x60, 0x61, 0x79, 0x83, 0x84, 0x85, 0x87, 0xFF, 0xFF,
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x01, 0x02, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x08,
    0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
    0x08, 0x09, 0x0A, 0x0B, 0x01, 0x02, 0x07, 0x08, 0x04, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x30,
    0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x50, 0x51, 0x01, 0x09, 0x0B, 0x0D, 0x20, 0x24, 0x27,
    0x2A, 0x2C, 0x2F, 0x32, 0x3C, 0x40, 0x43, 0x46, 0x49, 0x4B, 0x4E, 0x51, 0x21, 0x22, 0x23, 0xFF,
    0xFE, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x10,
    0x11, 0x12, 0x13, 0x14, 0x20, 0x21, 0x22, 0x23, 0x24, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06,
    0x07, 0x0C, 0x0D, 0x0E, 0x0F, 0x20, 0x21, 0x02, 0x03, 0x04, 0x05, 0x06, 0x00, 0x01, 0x02, 0x03,
    0x04, 0x05, 0x01, 0x02, 0x03, 0x04, 0x01, 0x02, 0x03, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16,
    0x17, 0x20, 0x21, 0x22, 0x24, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x3A, 0x3B, 0x3C,
    0xFF, 0xFF, 0x00, 0x08, 0x09, 0x0A, 0x0B, 0x10, 0x11, 0x12, 0x13, 0x18, 0x19, 0x1A, 0x1B, 0xFF,
    0x00, 0x01, 0x02, 0x03, 0x04, 0x10, 0x11, 0x12, 0x13, 0x14, 0x00, 0x11, 0x12, 0x13, 0x14, 0xFF,
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08,
    0x00, 0x01, 0x02, 0x00, 0x10, 0x01, 0x11, 0x02, 0x12, 0x01, 0x10, 0x11, 0xFF, 0xFF, 0x01, 0x02,
    0x01, 0x45, 0xFF, 0x01, 0x02, 0xFF, 0xFF, 0xFF, 0x00, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16,
    0x17, 0x20, 0x21, 0x22, 0x24, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x40, 0x41, 0xFF,
    0x01, 0x02, 0x03, 0xFF, 0x00, 0x14, 0x3A, 0x3C, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10, 0x11,
    0x39, 0x81, 0x82, 0x7F, 0x7D, 0x7C, 0x7B, 0x7E, 0xFF, 0xFF};
#pragma place group(sync_11)
static const __code WORD tAwtoSyncIdRow[256] = {
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    79, 86, 115, 127, 128, 0, 0, 0, 0, 0, 0, 0, 129, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
    133, 0, 0, 0, 443, 445, 450, 0, 452, 447, 446, 449, 0, 0, 0, 0,
    137, 0, 0, 0, 0, 0, 0, 0, 141, 0, 173, 0, 0, 0, 0, 0,
    142, 143, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0,
    74, 144, 146, 152, 147, 148, 145, 149, 150, 151, 158, 161, 162, 224, 225, 344,
    43, 48, 50, 226, 52, 68, 69, 70, 71, 73, 229, 230, 227, 228, 231, 232,
    234, 250, 282, 306, 330, 261, 481, 163, 174, 195, 176, 484, 177, 485, 505, 455,
    349, 355, 359, 386, 387, 401, 411, 417, 424, 433, 164, 436, 442, 506, 457, 456};
#pragma place group(sync_11)
WORD AwtoSyncRow(BYTE ucId, BYTE ucArg)           // row + 1 of the first match (arg 0xFF = any), 0 = not logged
{
    WORD usI = tAwtoSyncIdRow[ucId];

    if(usI == 0)
    {
        return 0;
    }
    for(usI--; (usI < AWTO_SYNC_ROWS) && (tAwtoSyncRowId[usI] == ucId); usI++)
    {
        if((tAwtoSyncRowArg[usI] == 0xFF) || (tAwtoSyncRowArg[usI] == ucArg))
        {
            return usI + 1;
        }
    }
    return 0;
}
// GENERATED-END awto_sync_rows

// One clock, ms since the MCU reset: before Timer2 runs the WDT counter (cleared by the first instruction, crt_rtd_startup;
// 143 us per CNT3 count, crystal), carried over the ScalerMcuInitial clear (AwtoSyncMark); the Timer2 start sets usT2Isr to it.
static __xdata WORD s_usAwtoBootMs;                 // WDT ms at the ScalerMcuInitial clear
__xdata WORD g_usAwtoT2Base;                        // 0xFFFF = Timer2 not started, else 0

static WORD AwtoSyncWdtMs(void)                     // ms on the WDT counter since its last clear (+ the carried part)
{
    WORD usC3;

    MCU_FFEB_WDT_TEST = (MCU_FFEB_WDT_TEST & ~_BIT7) | _BIT3;     // latch, no clear
    usC3 = (((WORD)(AWTO_XFR(AWTO_R_WATCHDOG_CNT3_VALUE) & AWTO_F_WATCHDOG_CNT3_VALUE_WDT_CNT3_H_VALUE)) << 5) | (AWTO_XFR(AWTO_R_WATCHDOG_CNT23_VALUE) >> 3);
    return s_usAwtoBootMs + (WORD)(((DWORD)usC3 * 9375) >> 16) + (WORD)(AWTO_XFR(AWTO_R_WATCHDOG_CNT1_VALUE) & AWTO_F_WATCHDOG_CNT1_VALUE_WDT_CNT1_VALUE) * 586;
}

#if(_AWTO_FLASH_ALL == _ON)
extern BYTE g_ucFlashType;                          // ScalerCommonNVRam.c: the SDK detects it at its first flash write
static __xdata BYTE s_ucAwtoFlashLogged = 0xFF;     // type last logged (0xFF: none yet; no table entry has it)
#endif

void AwtoNvEv(BYTE ucStep)                          // #150 NVRAM save step; value = WDT ms since the last poke (crystal: counts a halt)
{
    WORD usC3;

#ifdef _AWTO_NEW_SETTINGS
    if(ucStep == 3)                                 // #151 counter: a sector erase (programs: AwtoWdtLibPoke)
    {
        AWTO_NV_OP();
        g_stAwtoNv.usErase++;
    }
#endif
    if(isr_g_stAwtoDiag.ucStage < 8)
    {
        return;                                     // boot-time flash ops would push the boot lines out of the 32-line ring
    }
#if(_AWTO_FLASH_ALL == _ON)
    if(g_ucFlashType != s_ucAwtoFlashLogged)        // first NVRAM step after the SDK's detection: the type it found, once
    {
        s_ucAwtoFlashLogged = g_ucFlashType;
        AwtoSyncPush(AWTO_SYNC_EV_NV, AWTO_NV_LOG_FLASH_TYPE, g_ucFlashType);
    }
#endif
    MCU_FFEB_WDT_TEST = (MCU_FFEB_WDT_TEST & ~_BIT7) | _BIT3;     // latch, no clear
    usC3 = (((WORD)(AWTO_XFR(AWTO_R_WATCHDOG_CNT3_VALUE) & AWTO_F_WATCHDOG_CNT3_VALUE_WDT_CNT3_H_VALUE)) << 5) | (AWTO_XFR(AWTO_R_WATCHDOG_CNT23_VALUE) >> 3);
    AwtoSyncPush(AWTO_SYNC_EV_NV, ucStep, (WORD)(((DWORD)usC3 * 9375) >> 16) + (WORD)(AWTO_XFR(AWTO_R_WATCHDOG_CNT1_VALUE) & AWTO_F_WATCHDOG_CNT1_VALUE_WDT_CNT1_VALUE) * 586);
}

void AwtoSyncMark(void)                             // ScalerMcuInitial, just before it clears the WDT
{
    WORD usNow = AwtoSyncWdtMs();

    AwtoSyncPush(AWTO_SYNC_EV_INIT, 1, ((DWORD)(AWTO_WDT_N_BOOT_FIELD + 1) << 16) | usNow);     // msn: Timer2 start ms, watchdog N (#497)
    s_usAwtoBootMs = usNow;                         // carried over the clear that follows
}

void AwtoSyncT2Start(void)                          // every Timer2 reload (AwtoT0EvClock); the first starts the tick
{
    WORD usBase;

    if(g_usAwtoT2Base != 0xFFFF)
    {
        return;
    }
    __critical
    {
        usBase = AwtoSyncWdtMs();
        isr_g_stAwtoDiag.usT2Isr = usBase;          // the tick goes on from the reset time: no second base
    }
    g_usAwtoT2Base = 0;
}

#if(_AWTO_DRAM_LOG == _ON)
__xdata DWORD g_ulAwtoBootAbs;                      // absolute index of this boot's boot line: older lines are another boot's (console real time)
__xdata DWORD g_ulAwtoEpAbs;                        // absolute index of the current episode's start row (boot line / start BEGIN)
#endif
__xdata StAwtoSyncEv g_stAwtoSyncPin;               // #150: copy of this boot's reason line (the ring may lose it)

// Entry n lines back = this event (time aside). A macro: no function, no common-bank stub (the common bank is full, #311).
#define AWTO_SYNC_SAME(n, id, arg, val)   ((AWTO_SYNC_ENT(n)[0] == (id)) && (AWTO_SYNC_ENT(n)[1] == (arg)) && (AWTO_SYNC_ENT(n)[4] == (BYTE)((val) >> 24)) && \
                                           (AWTO_SYNC_ENT(n)[5] == (BYTE)((val) >> 16)) && (AWTO_SYNC_ENT(n)[6] == (BYTE)((val) >> 8)) && (AWTO_SYNC_ENT(n)[7] == (BYTE)(val)))

// The ring write: no live console draw, no DDR write, no repeat collapse (AwtoWaitLog runs inside the deepest DATA path; the console and the pass drain catch up next pass).
// DRAM log: the tail full of lines the DDR has not taken = dropped, counted in ucLost.
BYTE AwtoSyncPushQuiet(BYTE ucId, BYTE ucArg, DWORD ulVal)    // 1 = written
{
    BYTE ucN = g_stAwtoSync.ucSeq;
#if(_AWTO_DRAM_LOG == _ON)
    DWORD ulNow = AwtoMs();
    BYTE __xdata *puc;

    if(g_stAwtoSync.ucPend >= AWTO_SYNC_TAIL)
    {
        if(g_stAwtoSync.ucLost != 0xFF)
        {
            g_stAwtoSync.ucLost++;
        }
        return 0;
    }
    puc = (BYTE __xdata *)&g_stAwtoSync.stTl[g_stAwtoSync.ucHead & (AWTO_SYNC_TAIL - 1)];
    puc[8] = (BYTE)(ulNow >> 24);
    puc[9] = (BYTE)(ulNow >> 16);
    g_stAwtoSync.ucHead++;
    g_stAwtoSync.ucPend++;
#else
    BYTE __xdata *puc = (BYTE __xdata *)&g_stAwtoSync.stEv[AWTO_SYNC_IDX(ucN)];
    WORD ulNow = (WORD)AwtoMs();
#endif
    puc[0] = ucId;
    puc[1] = ucArg;
    puc[2] = (BYTE)(ulNow >> 8);
    puc[3] = (BYTE)ulNow;
    puc[4] = (BYTE)(ulVal >> 24);
    puc[5] = (BYTE)(ulVal >> 16);
    puc[6] = (BYTE)(ulVal >> 8);
    puc[7] = (BYTE)ulVal;
    g_stAwtoSync.ucSeq = AWTO_SYNC_NEXT(ucN);
    return 1;
}


// One line with the live console draw (#144: the line shows now, also inside a blocking SDK step, panel on). Macro: see AWTO_SYNC_SAME.
#if(_AWTO_DRAM_LOG == _ON)
#define AWTO_SYNC_RESERVE                     4       // tail entries kept free for the deep path (AwtoWaitLog cannot flush)
#define AWTO_SYNC_FULL_FLUSH()                { if(g_stAwtoSync.ucPend >= AWTO_SYNC_TAIL - AWTO_SYNC_RESERVE) { AwtoDlFlush(AWTO_SYNC_RESERVE | 0x80); } }   // tail nearly full, main context: the oldest lines to the DDR now (also before Timer2)
#else
#define AWTO_SYNC_FULL_FLUSH()
#endif
// Same without the console draw (shallow callers only: the deep WaitLog path cannot flush, it counts a full tail as lost).
#define AWTO_SYNC_QUIET(id, arg, val)         { AWTO_SYNC_FULL_FLUSH(); AwtoSyncPushQuiet((id), (arg), (val)); }
#define AWTO_SYNC_PUT(id, arg, val)           { AWTO_SYNC_FULL_FLUSH(); if((AwtoSyncPushQuiet((id), (arg), (val)) != 0) && (g_stAwtoGpio.ucOpen != 0)) { AwtoConLogSync(); } }

// Repeats collapse (#150): the last line again is dropped (probes in retry loops); a pair repeating (A B A B, e.g. an idle
// port's predetect flapping in NO SIGNAL) is counted in ucSpare and written once as "the 2 lines above x N".
// #165 the first M-domain set-up of a boot, step by step (was the _AWTO_MEAS4K event table): AWTO_MSTEP call sites
__xdata BYTE g_ucAwtoMstepN;
__xdata BYTE g_ucAwtoMemForce;                   // test cmds 0x0C / 0x0D (#165 step 2)
__xdata BYTE g_ucAwtoMemSetN;                    // M-domain memory selects since boot (wraps)
static __xdata WORD s_usAwtoMstepT;                 // (WORD)AwtoMs() at the last step call: AwtoMsub's ms

void AwtoMstep(BYTE ucId, BYTE ucArg, WORD usVal)
{
    s_usAwtoMstepT = (WORD)AwtoMs();
    if(g_ucAwtoMstepN >= AWTO_MSTEP_MAX)
    {
        return;                                     // first set-up logged (or the cap line written)
    }
    g_ucAwtoMstepN++;
    if((g_ucAwtoMstepN == AWTO_MSTEP_MAX) && (ucId != AWTO_MSTEP_LAST))
    {
        AwtoSyncPush(AWTO_SYNC_EV_MSTEP, 0xFF, AWTO_MSTEP_MAX);
        AwtoSyncPush(AWTO_SYNC_EV_MSTEP, 0xFE, 0);              // its second line (Dan: two lines, not one wrapped)
        return;
    }
    AwtoSyncPush(AWTO_SYNC_EV_MSTEP, ucId, ((DWORD)ucArg << 16) | usVal);
    if(ucId == AWTO_MSTEP_LAST)
    {
        g_ucAwtoMstepN = AWTO_MSTEP_MAX;
    }
}

static __xdata BYTE s_aucAwtoPart[AWTO_MSUB_N];     // #216 part ms (255 = 255 or more), logged by AwtoMparts

void AwtoMsub(BYTE ucId)                            // #216 part ended: ms since the previous step / part call, no line here
{
    WORD usT = (WORD)AwtoMs();
    WORD usD = usT - s_usAwtoMstepT;

    s_usAwtoMstepT = usT;
    s_aucAwtoPart[ucId - AWTO_MSUB_SETTINGS] = (usD > 0xFF) ? 0xFF : (BYTE)usD;
}

static DWORD AwtoPart3(BYTE ucId)                   // fmt ms3: three parts from bit 23
{
    BYTE __xdata *puc = &s_aucAwtoPart[ucId - AWTO_MSUB_SETTINGS];

    return ((DWORD)puc[0] << 16) | ((WORD)puc[1] << 8) | puc[2];
}

// #216 one console row per step (joined lines, AWTO_LN_PAIR): M-domain parts, double buffer I / D, FRC control parts.
// Pushed after the step, one console draw; a group whose parts are all 0 is not pushed (#497). Same cap as the step lines.
void AwtoMparts(void)
{
    BYTE ucK;
    DWORD ulDb = ((DWORD)s_aucAwtoPart[AWTO_MSUB_DB_D - AWTO_MSUB_SETTINGS] << 16) | s_aucAwtoPart[AWTO_MSUB_DB_I - AWTO_MSUB_SETTINGS];
    BYTE ucM = ((AwtoPart3(AWTO_MSUB_SETTINGS) | AwtoPart3(AWTO_MSUB_MEMINIT) | AwtoPart3(AWTO_MSUB_FRC) | ulDb) != 0);
    BYTE ucF = ((AwtoPart3(AWTO_MSUB_FRC_IVS2DVS) | AwtoPart3(AWTO_MSUB_FRC_DISPLAY) | AwtoPart3(AWTO_MSUB_FRC_IVS2)) != 0);

    if((g_ucAwtoMstepN < AWTO_MSTEP_MAX - 1) && ((ucM | ucF) != 0))
    {
        g_ucAwtoMstepN++;
        if(ucM != 0)
        {
            AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_SETTINGS, AwtoPart3(AWTO_MSUB_SETTINGS));
            AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_MEMINIT, AwtoPart3(AWTO_MSUB_MEMINIT));
            AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_FRC, AwtoPart3(AWTO_MSUB_FRC));
            if(ucF != 0)
            {
                AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_DB_I, ulDb);
            }
            else
            {
                AWTO_SYNC_PUT(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_DB_I, ulDb);
            }
        }
        if(ucF != 0)
        {
            AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_FRC_IVS2DVS, AwtoPart3(AWTO_MSUB_FRC_IVS2DVS));
            AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_FRC_DISPLAY, AwtoPart3(AWTO_MSUB_FRC_DISPLAY));
            AWTO_SYNC_PUT(AWTO_SYNC_EV_MSTEP, AWTO_MSUB_FRC_IVS2, AwtoPart3(AWTO_MSUB_FRC_IVS2));
        }
    }
    for(ucK = 0; ucK < AWTO_MSUB_N; ucK++)
    {
        s_aucAwtoPart[ucK] = 0;
    }
}

// #216 background DCLK fine tune result (ScalerPLL.c AwtoTrimTask): one row, AwtoTrimCheckLog right after; no step cap (one per set-up)
static BYTE AwtoTrimArg(BYTE ucHow)
{
    return (ucHow == AWTO_TRIM_HOW_REUSE) ? AWTO_TRIM_EV_REUSE : AWTO_TRIM_EV_MEAS;
}

void AwtoTrimLog(BYTE ucHow, WORD usMs, WORD usOfs)
{
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, AwtoTrimArg(ucHow), (ucHow == 0) ? (((DWORD)usOfs << 16) | usMs) : usOfs);
}

void AwtoTrimCheckLog(BYTE ucHow, WORD usMs, WORD usLast, WORD usStat)
{
    BYTE ucArg = AwtoTrimArg(ucHow);

    AWTO_SYNC_QUIET(AWTO_SYNC_EV_MSTEP, ucArg + 3, ((DWORD)usLast << 16) | usMs);
    AWTO_SYNC_PUT(AWTO_SYNC_EV_MSTEP, ucArg + 6, usStat);
}

void AwtoSyncPushW(BYTE ucId, BYTE ucArg, WORD usVal)
{
    AwtoSyncPushL(ucId, ucArg, usVal);
}

void AwtoSyncPushL(BYTE ucId, BYTE ucArg, DWORD ulVal)
{
    BYTE ucK = AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, g_stAwtoSync.ucEpSeq);      // lines in this episode
    BYTE ucR;

    if((ucK >= 1) && (AWTO_SYNC_SAME(1, ucId, ucArg, ulVal)))
    {
        return;
    }
    if(ucK >= 3)
    {
        BYTE __xdata *puc1 = AWTO_SYNC_ENT(1);
        DWORD ulV1 = ((DWORD)puc1[4] << 24) | ((DWORD)puc1[5] << 16) | ((WORD)puc1[6] << 8) | puc1[7];

        if(AWTO_SYNC_SAME(2, ucId, ucArg, ulVal) && AWTO_SYNC_SAME(3, puc1[0], puc1[1], ulV1))
        {
            if(g_stAwtoSync.ucSpare != 0xFF)
            {
                g_stAwtoSync.ucSpare++;
            }
            return;
        }
    }
#if(_AWTO_DRAM_LOG == _ON)
    if(g_stAwtoSync.ucLost != 0)
    {
        ucR = g_stAwtoSync.ucLost;

        g_stAwtoSync.ucLost = 0;
        AWTO_SYNC_FULL_FLUSH();
        if(AwtoSyncPushQuiet(AWTO_SYNC_EV_LOGLOST, 0, ucR) == 0)
        {
            g_stAwtoSync.ucLost = ucR;              // #392 tail still full: keep the count (its own failed push is not a line), this line adds 1 below
        }
    }
#endif
    if(g_stAwtoSync.ucSpare != 0)
    {
        ucR = g_stAwtoSync.ucSpare;

        g_stAwtoSync.ucSpare = 0;
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_REPEAT, 0, ucR);
    }
    AWTO_SYNC_PUT(ucId, ucArg, ulVal);              // one console draw per push (one line per call, the OSD poll catches up)
    if(ucId == AWTO_SYNC_EV_BOOT)
    {
        BYTE ucP;

        for(ucP = 0; ucP < sizeof(StAwtoSyncEv); ucP++)
        {
            ((BYTE __xdata *)&g_stAwtoSyncPin)[ucP] = AWTO_SYNC_ENT(1)[ucP];
        }
    }
}

// One time base for all our code: usT2Isr (Timer2 ISR) = low word, g_stAwtoHt.usUpHi = high word, bumped by AwtoMs on a usT2Isr wrap (main only, called at least every 65 s).
// Before Timer2 runs it is the WDT-counter time (ring lines are re-based at the Timer2 start). SDK event table (d_isr_g_usTimerCounter) is separate.
__xdata StAwtoHt g_stAwtoHt;
__xdata WORD g_usAwtoLoSeen;

unsigned long AwtoMs(void)
{
    bit bEa;
    WORD usHi;
    WORD usLo;

    if(g_usAwtoT2Base == 0xFFFF)
    {
        return AwtoSyncWdtMs();
    }
    bEa = EA;
    EA = 0;
    usLo = isr_g_stAwtoDiag.usT2Isr;
    EA = bEa;
    if(usLo < g_usAwtoLoSeen)
    {
        g_stAwtoHt.usUpHi++;
    }
    g_usAwtoLoSeen = usLo;
    usHi = g_stAwtoHt.usUpHi;
    return ((DWORD)usHi << 16) | usLo;
}

__xdata StAwtoWait g_stAwtoWait;

void AwtoWaitLog(unsigned char ucKind, unsigned int usArg, unsigned int usT0, unsigned int usPc)      // #216: one entry per blocking wait, written when it ends
{
    unsigned int usNow = (WORD)AwtoMs();
    unsigned int usDur = usNow - usT0;
    unsigned char ucI = g_stAwtoWait.ucTotal % AWTO_WAIT_N;

    if(SP > g_stAwtoWait.ucSpMax)
    {
        g_stAwtoWait.ucSpMax = SP;
    }

    if((usDur < 2) && ((ucKind & AWTO_WAIT_TIMEOUT) == 0))
    {
        g_stAwtoWait.ucQuick++;                 // under 2 ms (a 1 ms measure poll every ~100 ms floods the ring): counted, not logged
        return;
    }
    if(((usDur >= AWTO_WAIT_SYNC_MS) || ((ucKind & AWTO_WAIT_TIMEOUT) != 0)) && (s_ucAwtoWaitN < AWTO_WAIT_SYNC_MAX))
    {
        s_ucAwtoWaitN++;
        AwtoSyncPushQuiet(AWTO_SYNC_EV_WAITSLOW, (ucKind & 3) | (((ucKind & AWTO_WAIT_TIMEOUT) != 0) ? 0x10 : 0), ((DWORD)usArg << 16) | usDur);
    }
    g_stAwtoWait.stEv[ucI].usMs = usNow;
    g_stAwtoWait.stEv[ucI].ucKind = ucKind;
    g_stAwtoWait.stEv[ucI].usArg = usArg;
    g_stAwtoWait.stEv[ucI].usPc = usPc;
    g_stAwtoWait.stEv[ucI].ucDur = (usDur > 255) ? 255 : (unsigned char)usDur;
    g_stAwtoWait.ucTotal = (g_stAwtoWait.ucTotal + 1 == 2 * AWTO_WAIT_N) ? AWTO_WAIT_N : g_stAwtoWait.ucTotal + 1;   // >= N = ring full, index stays total % N
}

// #157 DDC/CI host time (fw/ddcci/ddcci.c): RAM only. Ring lines at the first sync of this boot and on a drift over AWTO_HT_DRIFT_MS.
void AwtoHtSync(BYTE *puc)                          // unix s BE x4, ms BE x2, UTC offset (15 min, signed)
{
    DWORD ulNow = AwtoMs();
    DWORD ulE = ((DWORD)puc[0] << 24) | ((DWORD)puc[1] << 16) | ((DWORD)puc[2] << 8) | puc[3];
    WORD usF = ((WORD)puc[4] << 8) | puc[5];
    long lS;
    long lD = 0;
    BYTE ucWhy = 1;

    if(usF > 999)
    {
        return;                                     // not a ms field: not ours
    }
    if(g_stAwtoHt.ucSyncs != 0)
    {
        lS = (long)(ulE - g_stAwtoHt.ulEpoch);
        lD = ((lS > AWTO_HT_GAP_S) || (lS < -AWTO_HT_GAP_S)) ? 0x7FFFFFFFL :
             (lS * 1000 + (long)usF - (long)g_stAwtoHt.usFrac - (long)(ulNow - g_stAwtoHt.ulFwMs));
        ucWhy = ((lD > AWTO_HT_DRIFT_MS) || (lD < -AWTO_HT_DRIFT_MS)) ? 2 : 0;
        if(g_stAwtoHt.ucSyncs != 0xFF)
        {
            g_stAwtoHt.ucSyncs++;
        }
    }
    else
    {
        g_stAwtoHt.ucSyncs = 1;
    }
    g_stAwtoHt.ulEpoch = ulE;
    g_stAwtoHt.usFrac = usF;
    g_stAwtoHt.cOfs = (signed char)puc[6];
    g_stAwtoHt.ulFwMs = ulNow;
    g_stAwtoHt.iDrift = (lD > 32767) ? 32767 : ((lD < -32767) ? -32767 : (int)lD);
    if(ucWhy != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_HOST, puc[6], ulE);
        AwtoSyncPush(AWTO_SYNC_EV_HOSTFW, ucWhy, ulNow);
        if(ucWhy == 2)
        {
            AwtoSyncPush(AWTO_SYNC_EV_DRIFT, 0, (DWORD)lD);
        }
    }
}

// Sync DONE / FAILED / link health (docs/sync-log-design.md): scan ok / timing stamps in ms since the search reached the port, FAILED / ACTIVE since the episode start; 0xFFFF = not seen.
#define AWTO_SD_SCRAMBLED               0x04    // LINK flags bit 2 (bits 1:0 are the SCDC 20h bits as read)
#define AWTO_SD_NONE                    0xFFFF
#define AWTO_SD_F_DONE                  0x01    // g_ucAwtoSdFlags: DONE written since the last ACTIVE
#define AWTO_SD_F_FAIL                  0x02    // FAILED written since the last DONE / episode start
#define AWTO_SD_F_PHY                   0x04    // a PHY set-up span is open
#define AWTO_SD_ARG_PORT                0x03    // DONE / LINK arg: port index
#define AWTO_SD_ARG_KIND                2       // shift
#define AWTO_SD_ARG_RETRY               4       // DONE shift
#define AWTO_SD_ARG_N                   6       // DONE shift
#define AWTO_SD_ARG_FLAGS               4       // LINK shift: HDMI bit 0 scrambling on, 1 ratio 1:40 (SCDC 20h), 2 scrambled data seen; DP lane count
#define AWTO_SD_ARG_NA                  0x80    // LINK: no link health on this input
#define AWTO_SD_CED_MSB                 0x7F    // regdb HDMI_CTRL_0C / 0E / 10 err_cnt_chN [6:0]; bit 7 of 0C is the popup
#define AWTO_SD_T12_MAX                 0xFFE   // 12-bit stamp field, 0xFFF = not seen
extern BYTE ScalerDpRx1GetDpcdInfo(BYTE ucH, BYTE ucM, BYTE ucL);
extern BYTE ScalerGetDataPortBit(WORD usAddr, BYTE ucValue, BYTE ucAnd);
__xdata BYTE g_ucAwtoSdFlags;
__xdata WORD g_usAwtoSyncMs = AWTO_SYNC_MS_NONE;
volatile __xdata BYTE isr_g_ucAwtoDpLtN;        // DP_INT.c: training pattern 1 starts since the episode / visit start
static __xdata WORD s_usSdScan, s_usSdTiming, s_usSdPhy0, s_usSdAct;
static __xdata BYTE s_ucSdPhyMs, s_ucSdPhyN, s_ucSdRetry, s_ucSdLast;

static WORD AwtoSdRel(void)                         // ms since the episode start
{
    return (WORD)AwtoMs() - (((WORD)g_stAwtoSync.ucT0Hi << 8) | g_stAwtoSync.ucT0Lo);
}

static void AwtoSdClear(void)                       // search left a port: the next sync starts clean (flags kept: FAILED stays once per episode)
{
    s_usSdScan = AWTO_SD_NONE;
    s_usSdTiming = AWTO_SD_NONE;
    s_ucSdPhyMs = 0xFF;
    s_ucSdPhyN = 0;
    s_ucSdRetry = 0;
    s_ucSdLast = 0;
}

static void AwtoSdReset(void)                       // new episode, or the picture was lost
{
    AwtoSdClear();
    g_usAwtoSyncMs = AWTO_SYNC_MS_NONE;
    isr_g_ucAwtoDpLtN = 0;                          // trainings happen before the visit lines: only a new episode clears them
    g_ucAwtoSdFlags = 0;
}

void AwtoSdPhy(BYTE ucEnd)                          // ScalerTMDSPhySetDeferred: 0 = a pending set-up is about to run, 1 = the call returned
{
    WORD usD;

    if(ucEnd == 0)
    {
        s_usSdPhy0 = (WORD)AwtoMs();
        g_ucAwtoSdFlags |= AWTO_SD_F_PHY;
        return;
    }
    if((g_ucAwtoSdFlags & AWTO_SD_F_PHY) == 0)
    {
        return;
    }
    g_ucAwtoSdFlags &= ~AWTO_SD_F_PHY;
    usD = (WORD)AwtoMs() - s_usSdPhy0;
    s_ucSdPhyMs = (usD > 254) ? 254 : (BYTE)usD;
    s_ucSdPhyN += (s_ucSdPhyN < 3) ? 1 : 0;
}

BYTE AwtoSdKind(BYTE ucPort)                        // 0 DVI, 1 HDMI 1.4 (TMDS 1:10), 2 HDMI 2.0 (1:40), 3 DP (also the info card)
{
    BYTE ucKind = 0;

    if(SysSourceGetSourceType() == _SOURCE_DP)
    {
        ucKind = AWTO_SD_KIND_DP;
    }
    else if(SysSourceGetSourceType() == _SOURCE_HDMI)
    {
        ucKind = 1;
#if(_D2_HDMI_2_0_SUPPORT == _ON)
        if((ucPort == _D2_INPUT_PORT) && (AwtoTmdsRx2Hs() != 0))
        {
            ucKind = 2;
        }
#endif
#if(_D3_HDMI_2_0_SUPPORT == _ON)
        if((ucPort == _D3_INPUT_PORT) && (AwtoTmdsRx3Hs() != 0))
        {
            ucKind = 2;
        }
#endif
    }
    return ucKind;
}

static DWORD AwtoSd12(WORD usT)                     // 12-bit stamp field
{
    return (usT == AWTO_SD_NONE) ? 0xFFF : ((usT > AWTO_SD_T12_MAX) ? AWTO_SD_T12_MAX : usT);
}

static void AwtoSdArmHealth(void)
{
    s_usSdAct = (WORD)AwtoMs();
    g_ucAwtoSdFlags |= AWTO_SD_F_HEALTH;
}

// Mode ACTIVE: the DONE line (once until the picture is lost); NO SIGNAL / NO SUPPORT: FAILED (once per episode, LOST once after a DONE:
// at NO SIGNAL, or at the K_LOST episode start, AwtoSyncBegin).
static void AwtoSdMode(BYTE ucMode)
{
    BYTE ucPort = SysSourceGetInputPort();
    BYTE ucKind = AwtoSdKind(ucPort);
    BYTE ucN;

    if(ucMode == _MODE_STATUS_ACTIVE)
    {
        if((g_ucAwtoSdFlags & AWTO_SD_F_DONE) != 0)
        {
            return;
        }
        ucN = (ucKind == AWTO_SD_KIND_DP) ? isr_g_ucAwtoDpLtN : s_ucSdPhyN;
        g_usAwtoSyncMs = AwtoSdRel();               // the DONE line's ACTIVE ms: the info card's time to sync
        AwtoSyncPush(AWTO_SYNC_EV_SDONE, (ucPort - _D1_INPUT_PORT) | (ucKind << AWTO_SD_ARG_KIND) | (((s_ucSdRetry > 3) ? 3 : s_ucSdRetry) << AWTO_SD_ARG_RETRY) |
                     (((ucN > 3) ? 3 : ucN) << AWTO_SD_ARG_N), (AwtoSd12(s_usSdScan) << 20) | (AwtoSd12(s_usSdTiming) << 8) | s_ucSdPhyMs);
        g_ucAwtoSdFlags = (g_ucAwtoSdFlags & ~AWTO_SD_F_FAIL) | AWTO_SD_F_DONE;
        AwtoLapStart(AWTO_PH_OSD);
        AwtoSdArmHealth();
        return;
    }
    if((g_ucAwtoSdFlags & AWTO_SD_F_DONE) != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_SFAIL, AWTO_SD_WHY_LOST, ((DWORD)ucPort << 16) | (WORD)((WORD)AwtoMs() - s_usSdAct));
        AwtoSdReset();                              // the next ACTIVE is a new DONE with fresh stamps
        return;
    }
    if((g_ucAwtoSdFlags & AWTO_SD_F_FAIL) == 0)
    {
        g_ucAwtoSdFlags |= AWTO_SD_F_FAIL;
        AwtoSyncPush(AWTO_SYNC_EV_SFAIL, (ucMode == _MODE_STATUS_NOSUPPORT) ? AWTO_SD_WHY_NOSUPPORT : s_ucSdLast, ((DWORD)ucPort << 16) | AwtoSdRel());
    }
}

// AWTO_SD_HEALTH_MS after ACTIVE (AwtoSwPoll, every pass while a check is pending): SCDC ratio / scrambling + the character error counters (HDMI)
// or the lane status the sink holds (DP). Registers: regdb HDMI_CTRL_0B..11 (CED), SCDC 20h / 21h; DPCD 100h / 101h / 202h / 203h.
static const __code WORD tAwtoSdCed[2][6] = {       // per port D2 / D3: ch0 / 1 / 2 counter MSB, LSB
    {AWTO_R_P71_HDMI_CTRL_0C, AWTO_R_P71_HDMI_CTRL_0D, AWTO_R_P71_HDMI_CTRL_0E, AWTO_R_P71_HDMI_CTRL_0F, AWTO_R_P71_HDMI_CTRL_10, AWTO_R_P71_HDMI_CTRL_11},
    {AWTO_R_P72_HDMI_CTRL_0C, AWTO_R_P72_HDMI_CTRL_0D, AWTO_R_P72_HDMI_CTRL_0E, AWTO_R_P72_HDMI_CTRL_0F, AWTO_R_P72_HDMI_CTRL_10, AWTO_R_P72_HDMI_CTRL_11}};

void AwtoSdTick(void)
{
    BYTE ucPort;
    BYTE ucArg;
    BYTE ucKind;
    WORD usAge = (WORD)AwtoMs() - s_usSdAct;
    DWORD ulV;
    BYTE ucI;
    bit bEx0;

    if(GET_MODE_STATE() != _MODE_STATUS_ACTIVE)
    {
        g_ucAwtoSdFlags &= ~AWTO_SD_F_HEALTH;       // the picture went; its FAILED line states it
        return;
    }
    if(usAge < AWTO_SD_HEALTH_MS)
    {
        return;
    }
    g_ucAwtoSdFlags &= ~AWTO_SD_F_HEALTH;
    ucPort = SysSourceGetInputPort();
    ucKind = AwtoSdKind(ucPort);
    ucArg = (ucPort - _D1_INPUT_PORT) | (ucKind << AWTO_SD_ARG_KIND);
    ulV = ((usAge > 255) ? 255 : usAge);
    ulV <<= 24;
#if(_DP_SUPPORT == _ON)
    if(ucKind == AWTO_SD_KIND_DP)
    {
        ucArg |= (BYTE)(ScalerDpGetLaneCount(ucPort) << AWTO_SD_ARG_FLAGS);
        ulV |= ((DWORD)ScalerDpGetLinkRate(ucPort) << 16) | ((WORD)ScalerDpRx1GetDpcdInfo(0x00, 0x02, 0x02) << 8) | ScalerDpRx1GetDpcdInfo(0x00, 0x02, 0x03);
        AwtoSyncPush(AWTO_SYNC_EV_SLINK, ucArg, ulV);
        return;
    }
#endif
    if((ucKind == 0) || ((ucPort != _D2_INPUT_PORT) && (ucPort != _D3_INPUT_PORT)))
    {
        AwtoSyncPush(AWTO_SYNC_EV_SLINK, ucArg | AWTO_SD_ARG_NA, ulV);      // DVI or a port without SCDC / CED: said, not skipped
        return;
    }
    bEx0 = EX0;
    EX0 = 0;                                        // the TMDS ISR uses the same SCDC / CED ports
    if(ucPort == _D2_INPUT_PORT)
    {
        ucArg |= ((ScalerGetDataPortBit(AWTO_R_P71_HDMI_CTRL_39, AWTO_I_PORT_PAGE71_HDMI_SCDC_20, (AWTO_F_PORT_PAGE71_HDMI_SCDC_20_TMDS_CLK_RATIO | AWTO_F_PORT_PAGE71_HDMI_SCDC_20_SCRAM_EN)) << AWTO_SD_ARG_FLAGS) |
                  ((ScalerGetBit(AWTO_R_P71_HDMI_CTRL_01, AWTO_F_P71_HDMI_CTRL_01_SCRAM_DET) != 0) ? (AWTO_SD_SCRAMBLED << AWTO_SD_ARG_FLAGS) : 0));
        ScalerSetBit(AWTO_R_P71_HDMI_CTRL_0C, (BYTE)~AWTO_F_P71_HDMI_CTRL_0C_ERR_POPUP, AWTO_F_P71_HDMI_CTRL_0C_ERR_POPUP);
    }
    else
    {
        ucArg |= ((ScalerGetDataPortBit(AWTO_R_P72_HDMI_CTRL_39, AWTO_I_PORT_PAGE72_HDMI_SCDC_20, (AWTO_F_PORT_PAGE72_HDMI_SCDC_20_TMDS_CLK_RATIO | AWTO_F_PORT_PAGE72_HDMI_SCDC_20_SCRAM_EN)) << AWTO_SD_ARG_FLAGS) |
                  ((ScalerGetBit(AWTO_R_P72_HDMI_CTRL_01, AWTO_F_P72_HDMI_CTRL_01_SCRAM_DET) != 0) ? (AWTO_SD_SCRAMBLED << AWTO_SD_ARG_FLAGS) : 0));
        ScalerSetBit(AWTO_R_P72_HDMI_CTRL_0C, (BYTE)~AWTO_F_P72_HDMI_CTRL_0C_ERR_POPUP, AWTO_F_P72_HDMI_CTRL_0C_ERR_POPUP);
    }
    for(ucI = 0; ucI < 3; ucI++)
    {
        WORD usN = ((WORD)(ScalerGetByte(tAwtoSdCed[ucPort - _D2_INPUT_PORT][2 * ucI]) & AWTO_SD_CED_MSB) << 8) | ScalerGetByte(tAwtoSdCed[ucPort - _D2_INPUT_PORT][2 * ucI + 1]);

        ulV |= (DWORD)((usN > 255) ? 255 : usN) << (16 - 8 * ucI);
    }
    EX0 = bEx0;
    AwtoSyncPush(AWTO_SYNC_EV_SLINK, ucArg, ulV);
}

// New episode: time base, per-port detect state, console request. Inside an unsettled episode, a switch (not after a switch), a lost
// picture, or a hold's fast wake after a lost picture is one more line of it, flagged AWTO_SYNC_BEGIN_IN.
// K_LOST (picture lost): console open at once (#489); after a DONE its FAILED:signal lost line comes at once and the next ACTIVE writes a new DONE.
void AwtoSyncBegin(BYTE ucKind, BYTE ucPort)
{
    BYTE ucI;
    WORD usNow;

    if((((ucKind == AWTO_SYNC_K_SWITCH) && (g_stAwtoSync.ucKind != AWTO_SYNC_K_SWITCH)) || (ucKind == AWTO_SYNC_K_LOST) ||
        ((ucKind == AWTO_SYNC_K_WAKE) && (g_stAwtoSync.ucKind == AWTO_SYNC_K_LOST))) &&
       (g_stAwtoSync.ucKind != 0) && (g_stAwtoSync.ucDone == 0))     // #358: one red row per start: a judge reset / the hold's fast wakes are its lines
    {
        AwtoSyncPush(AWTO_SYNC_EV_BEGIN, ucKind, ((DWORD)AWTO_SYNC_BEGIN_IN << 24) | ((AwtoMs() >> 16) << 8) | ucPort);
        return;
    }
    if((AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, g_stAwtoSync.ucEpSeq) == 1) && (g_stAwtoSync.ucKind == ucKind) && (g_stAwtoSync.ucPort == ucPort))
    {
        return;                                     // the same start again (DDC/CI select, then SysSourceSwitchInputPort)
    }
    g_stAwtoSync.ucEpSeq = g_stAwtoSync.ucSeq;
    usNow = (WORD)AwtoMs();
    g_stAwtoSync.ucT0Hi = (BYTE)(usNow >> 8);
    g_stAwtoSync.ucT0Lo = (BYTE)usNow;
    g_stAwtoSync.ucKind = ucKind;
    g_stAwtoSync.ucPort = ucPort;
    g_stAwtoSync.ucDone = 0;
    if(g_stAwtoSync.ucOpenReq != AWTO_SYNC_OPEN_KEY)
    {
        g_stAwtoSync.ucOpenReq = 1;
    }
    for(ucI = 0; ucI < 3; ucI++)
    {
        s_pucAwtoSyncDet[ucI] = _SOURCE_NONE << 1;
        s_pucAwtoScanWhy[ucI] = 0;
    }
    s_ucAwtoScanN = 0;
    s_ucAwtoVisitN = 0;
    s_ucAwtoWaitN = 0;
    s_usAwtoVisitT0 = usNow;
    s_ucVisitPort = 0;
    s_ucVisitFlags = 0;
    s_ucVisitFlap = 0;
    if(ucKind != AWTO_SYNC_K_LOST)              // a lost picture keeps the DONE flag: its FAILED:signal lost line follows the BEGIN
    {
        AwtoSdReset();
    }
    if(ucKind == AWTO_SYNC_K_POWER_ON)
    {
#if(_AWTO_DRAM_LOG == _ON)
        g_ulAwtoBootAbs = g_stAwtoSync.ulWr + g_stAwtoSync.ucPend;      // absolute index of this boot line (AwtoDlInit moves it with the ring)
        g_ulAwtoEpAbs = g_ulAwtoBootAbs;                                // the power-on episode's start row = the boot line
#endif
        AwtoSyncPush(AWTO_SYNC_EV_BOOT, AwtoBootReason(), AwtoBootValue());     // first line: why it is running (#29)
        AwtoSyncPush(AWTO_SYNC_EV_STAGE, 1, 0);
    }
#if(_AWTO_DRAM_LOG == _ON)
    if(ucKind != AWTO_SYNC_K_POWER_ON)
    {
        g_ulAwtoEpAbs = g_stAwtoSync.ulWr + g_stAwtoSync.ucPend;        // this BEGIN is the episode's start row (console: never lost at the top)
    }
#endif
    AwtoSyncPush(AWTO_SYNC_EV_BEGIN, ucKind, ((AwtoMs() >> 16) << 8) | ucPort);   // #157 anchor: fw ms bits 31..16 above the port
    if((ucKind == AWTO_SYNC_K_LOST) && ((g_ucAwtoSdFlags & AWTO_SD_F_DONE) != 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_SFAIL, AWTO_SD_WHY_LOST, ((DWORD)ucPort << 16) | (WORD)((WORD)AwtoMs() - s_usSdAct));
        AwtoSdReset();                              // #358: a resync to ACTIVE without NO SIGNAL writes its own DONE
    }
}

void AwtoSyncSettle(void)                           // fast wake / switch done: ACTIVE with no mode change, so no mode event ends the episode (#313)
{
    g_stAwtoSync.ucDone = 1;                        // else ucOpenReq stays set: busy hook on (no pacing), no console open
    AwtoSdMode(_MODE_STATUS_ACTIVE);                // its sync DONE line (once: a DONE since the last reset returns at once, #358)
}

static __xdata BYTE s_ucAwtoSyncRan;                // 0 until this boot's first AwtoSyncInit (the main loop may re-enter it)

void AwtoSyncInit(void)                             // boot (before SysMainSystemInitial): the power-on episode
{
    BYTE __xdata *puc = (BYTE __xdata *)&g_stAwtoSync;
    WORD usI;
    BYTE ucFirst = (s_ucAwtoSyncRan == 0);
    BYTE ucNew = 0;

#if(_AWTO_DRAM_LOG == _ON)
#define AWTO_SYNC_VER 4
#else
#define AWTO_SYNC_VER 3
#endif
    if(((s_ucAwtoSyncRan == 0) && (AwtoBootReason() == AWTO_BOOT_COLD)) || (g_stAwtoSync.ucMagic0 != 'S') || (g_stAwtoSync.ucMagic1 != 'Y') || (g_stAwtoSync.ucVersion != AWTO_SYNC_VER) ||
       (g_stAwtoSync.ucN != AWTO_SYNC_N) || (g_stAwtoSync.ucWrap != AWTO_SYNC_WRAP) || (g_stAwtoSync.ucSeq >= AWTO_SYNC_WRAP) || (g_stAwtoSync.ucEpSeq >= AWTO_SYNC_WRAP))
    {
        for(usI = 0; usI < sizeof(StAwtoSync); usI++)
        {
            puc[usI] = 0;                           // cold power-up (RAM not ours) or a ring that fails its header: an empty ring
        }
        ucNew = 1;
    }
    g_stAwtoSync.ucMagic0 = 'S';
    g_stAwtoSync.ucMagic1 = 'Y';
    g_stAwtoSync.ucVersion = AWTO_SYNC_VER;
    g_stAwtoSync.ucN = AWTO_SYNC_N;
    g_stAwtoSync.ucWrap = AWTO_SYNC_WRAP;
    g_stAwtoSync.ucKind = 0;
    g_stAwtoSync.ucSpare = 0;
    g_stAwtoSync.ucOpenReq = 0;
    s_ucAwtoSyncRan = 1;
#if(_AWTO_DRAM_LOG == _ON)
    if(ucFirst != 0)
    {
        g_stAwtoSync.ucOld = g_stAwtoSync.ucPend;   // lines the previous boot left pending: written with its boot number, not re-based (the DDR work starts at the first main-loop drain)
    }
#endif
#if(_AWTO_DRAM_LOG != _ON)                          // the DRAM log keeps the note number in its DDR header (AwtoDlInit)
    for(usI = 1; usI <= AWTO_SYNC_N; usI++)         // a kept ring: the note numbers go on (the DDR lines are keyed by them)
    {
        puc = AwtoSyncAt(AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, usI));
        if(puc[0] == AWTO_SYNC_EV_NOTE)
        {
            g_usAwtoNoteN = ((WORD)puc[6] << 8) | puc[7];
            break;
        }
    }
#endif
    g_ucAwtoSyncPwr = _POWER_STATUS_AC_ON;
    g_usAwtoT2Base = 0xFFFF;
    AwtoSyncBegin(AWTO_SYNC_K_POWER_ON, 0xFF);
    g_stAwtoSync.ucT0Hi = 0;                        // power-on episode: its times count from the reset
    g_stAwtoSync.ucT0Lo = 0;
    s_usAwtoVisitT0 = 0;
}

// Switch-log events (fw/log/swlog.c AwtoSwEvent) that have a sync.tsv row go into the ring too.
void AwtoSyncSw(BYTE ucId, BYTE ucArg)
{
    if((ucId == AWTO_SW_EV_MODE) && ((ucArg == _MODE_STATUS_ACTIVE) || (ucArg == _MODE_STATUS_NOSIGNAL) ||
       (ucArg == _MODE_STATUS_NOSUPPORT) || (ucArg == _MODE_STATUS_POWER_SAVING)))
    {
        g_stAwtoSync.ucDone = 1;
        if(ucArg != _MODE_STATUS_POWER_SAVING)
        {
            AwtoSdMode(ucArg);
        }
#if(_AWTO_PS_WAKE == _ON)
        if(ucArg == _MODE_STATUS_ACTIVE)
        {
            AwtoPsWakeReset();
        }
#endif
    }
    if(AwtoSyncRow(ucId, ucArg) != 0)
    {
        AwtoSyncPush(ucId, ucArg, 0);
    }
}

#if(_AWTO_PS_WAKE == _ON)
static BYTE AwtoPsTmdsStable(BYTE ucPage);
static WORD AwtoPsTmdsClk(WORD usBase);
#endif
static __xdata BYTE s_ucTmdsPend;                   // bit i: HDMI port Di+1 predetect logged, clock not yet measured stable

// End of SysSourceDetectPort (one search index per call): predetect / scan result changes of a board port.
void AwtoSyncDetect(BYTE ucPort, BYTE ucKind, BYTE ucPre, BYTE ucType)
{
    BYTE ucI = ucPort - _D1_INPUT_PORT;
    BYTE ucNew = (ucPre & 1) | (ucType << 1);
    BYTE ucOld;

    if(ucI > 2)
    {
        return;
    }
    ucOld = s_pucAwtoSyncDet[ucI];
    if((s_ucVisitPort != ucPort) && (s_ucAwtoVisitN < AWTO_SCAN_LOG_MAX))
    {
        s_ucVisitPort = ucPort;
        s_usAwtoVisitT0 = (WORD)AwtoMs();           // the visit's ms count from its reached line
        s_ucAwtoVisitN++;
        s_ucVisitFlags |= ((ucPre & 1) != 0) ? AWTO_VISIT_SEEN : 0;
        AwtoSyncPush(AWTO_SYNC_EV_VISIT, AWTO_VISIT_REACHED | (ucPre & 1) | ((SysSourceGetCableDetect(ucPort) != 0) ? 2 : 0), (DWORD)ucPort << 16);
    }
#if(_DP_SUPPORT == _ON)
    if((ucKind == _PORT_DP) && (s_usAwtoDpLtT0 == 0) && ((ucPre & 1) == 0) && (AwtoDpRx1LtBusy() != 0))
    {
        s_usAwtoDpLtT0 = (WORD)AwtoMs() | 1;
    }
#endif
#if(_AWTO_PS_WAKE == _ON)
    if(((s_ucTmdsPend & ((BYTE)1 << ucI)) != 0) && (AwtoPsTmdsStable(0x70 + ucI) != 0))
    {
        s_ucTmdsPend &= ~((BYTE)1 << ucI);
        AwtoSyncPush(AWTO_SYNC_EV_TMDS_CLK, ucPort, AwtoPsTmdsClk((WORD)(0x70 + ucI) << 8));
    }
#endif
    if(ucNew == ucOld)
    {
        return;
    }
    s_pucAwtoSyncDet[ucI] = ucNew;
    if(((ucNew ^ ucOld) & 1) != 0)
    {
        s_ucVisitFlap += (s_ucVisitFlap < 255) ? 1 : 0;
        s_ucVisitFlags |= AWTO_VISIT_SEEN;
    }
    if(((ucNew & 1) != 0) && ((ucOld & 1) == 0))
    {
#if(_DP_SUPPORT == _ON)
        if(ucKind == _PORT_DP)
        {
            AwtoSyncPush(AWTO_SYNC_EV_DP, ucPort, ((DWORD)ScalerDpGetLinkRate(ucPort) << 8) | ScalerDpGetLaneCount(ucPort));
            AwtoSyncPush(AWTO_SYNC_EV_DPLT, 1, ((DWORD)ucPort << 16) | ((s_usAwtoDpLtT0 == 0) ? 0 : (WORD)((WORD)AwtoMs() - s_usAwtoDpLtT0)));   // 0: training finished before the loop saw it
            s_ucSdPhyMs = (s_usAwtoDpLtT0 == 0) ? 0 : (((WORD)AwtoMs() - s_usAwtoDpLtT0) > 254) ? 254 : (BYTE)((WORD)AwtoMs() - s_usAwtoDpLtT0);
            s_usAwtoDpLtT0 = 0;
        }
        else
#endif
        {
            AwtoSyncPush(AWTO_SYNC_EV_TMDS, ucPort, 0);
            s_ucTmdsPend |= (BYTE)1 << ucI;
        }
    }
    else if(((ucNew & 1) == 0) && ((ucOld & 1) != 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_LOST, ucPort, 0);
        s_pucAwtoScanWhy[ucI] = 0;
        s_ucTmdsPend &= ~((BYTE)1 << ucI);
    }
}

void AwtoSyncScan(BYTE ucPort, BYTE ucType)         // SysSourceDetectPort: a predetected port was scanned; one line per change of the outcome
{
    BYTE ucI = ucPort - _D1_INPUT_PORT;
    BYTE ucWhy = (ucType != _SOURCE_NONE) ? AWTO_SCAN_OK : g_ucAwtoScanStage;

    if(ucWhy == AWTO_SCAN_OK)
    {
        s_usSdScan = (s_usSdScan == AWTO_SD_NONE) ? AwtoSdRel() : s_usSdScan;
    }
    else if(ucWhy != 0)
    {
        s_ucSdLast = ucWhy;
        s_ucSdRetry += ((ucWhy >= AWTO_SCAN_TMDS_LOCK) && (ucWhy != AWTO_SCAN_DP_LT) && (s_ucSdRetry < 255)) ? 1 : 0;    // a failed scan attempt (waits 10 / 11 / 30 are not)
    }

#if(_AWTO_TMDS_MODE_MEM == _ON)
    BYTE ucMem = (ucPort == _D2_INPUT_PORT) ? AWTO_TMDS_MEM_D2 : ((ucPort == _D3_INPUT_PORT) ? AWTO_TMDS_MEM_D3 : 0);

    if(((isr_g_ucAwtoTmdsMem & (ucMem << 4)) != 0) && (s_ucAwtoScanN < AWTO_SCAN_LOG_MAX))     // the PHY set-up took 1:40 from the memory
    {
        isr_g_ucAwtoTmdsMem &= ~(ucMem << 4);
        s_ucAwtoScanN++;
        AwtoSyncPush(AWTO_SYNC_EV_SCANW, ((isr_g_ucAwtoTmdsMem & (ucMem << AWTO_TMDS_MEM_NV_SHIFT)) != 0) ? AWTO_SCAN_MEM_NV : AWTO_SCAN_MEM, ((DWORD)ucPort << 16) | (WORD)((WORD)AwtoMs() - g_usAwtoScanT0));
    }
#endif
    if((ucI > 2) || (s_pucAwtoScanWhy[ucI] == ucWhy))
    {
        return;
    }
    s_pucAwtoScanWhy[ucI] = ucWhy;
    if(s_ucAwtoScanN >= AWTO_SCAN_LOG_MAX)
    {
        if(s_ucAwtoScanN == AWTO_SCAN_LOG_MAX)
        {
            s_ucAwtoScanN++;
            AwtoSyncPush(AWTO_SYNC_EV_SCANW, 0xFF, 0);
        }
        return;
    }
    s_ucAwtoScanN++;
    AwtoSyncPush(AWTO_SYNC_EV_SCANW, ucWhy, ((DWORD)ucPort << 16) | (WORD)((WORD)AwtoMs() - g_usAwtoScanT0));
}

void AwtoSyncVisit(BYTE ucOldPort)                  // SysSourceHandler: the search moved on from ucOldPort
{
    WORD usNow = (WORD)AwtoMs();

    AwtoSdClear();

    if(s_ucVisitPort == ucOldPort)                  // its reached line was written (the visit cap counts reached lines)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VISIT, s_ucVisitFlags | (AWTO_PORT_OFF(ucOldPort) ? AWTO_VISIT_SKIP : 0), ((DWORD)s_ucVisitFlap << 24) | ((DWORD)ucOldPort << 16) | (WORD)(usNow - s_usAwtoVisitT0));
    }
    s_ucVisitPort = 0;
    s_ucVisitFlags = 0;
    s_ucVisitFlap = 0;
    s_usAwtoVisitT0 = usNow;
}

void AwtoSyncDwell(void)                            // SysSourceJudge: predetect on a searched port cancelled the dwell and re-armed the SDK reactive time
{
    s_ucVisitFlags |= AWTO_VISIT_DWELL;
    if(s_ucVisitPort != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_DWELL, s_ucVisitPort, (WORD)((WORD)AwtoMs() - s_usAwtoVisitT0));
    }
}

// #311 main-loop stage timing (AWTO_PS in SysMain.c): a segment >= AWTO_PSTG_NOTE_MS ends at stage ucId. Longest pass per state is kept in
// 4 ms units; a segment >= AWTO_PSTG_SLOW_MS writes a line (count in the value: never collapses). 
__xdata WORD g_usAwtoPsLast;
__xdata WORD g_usAwtoPsT0;
static __xdata BYTE s_ucPsSlowN;                    // slow-stage lines this boot 
extern __xdata WORD g_usAwtoPsFmN;                 // #416 flash mode: slow test-cmd segments held back (defined in fw/diag/diag.c: its slot has room)
extern __xdata WORD g_usAwtoPsFmMax;

// #416 flash mode: a slow test-cmd segment is counted, not logged (the frame check runs ~30 ms per pass); any other call after
// flash mode: the count as one line. 1 = counted. Own fn (one byte arg): AwtoPassSlow keeps its slot, its common stub stays.
static BYTE AwtoPassFm(BYTE ucId)
{
    WORD usD;

    AWTO_PSTG_NOW(usD);
    usD -= g_usAwtoPsLast;
    if((ucId == AWTO_PSTG_TESTCMD) && (g_ucAwtoFlashMode != 0))
    {
        g_usAwtoPsFmN++;
        g_usAwtoPsFmMax = (usD > g_usAwtoPsFmMax) ? usD : g_usAwtoPsFmMax;
        return 1;
    }
    if((g_usAwtoPsFmN != 0) && (g_ucAwtoFlashMode == 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_PASSSLOW, AWTO_PSTG_FM_ARG, ((DWORD)g_usAwtoPsFmN << 16) | g_usAwtoPsFmMax);
        g_usAwtoPsFmN = 0;
        g_usAwtoPsFmMax = 0;
    }
    return 0;
}

void AwtoPassStamp(BYTE ucId)                       // after a main-loop stage; in common (fw_build --pin-common)
{
    WORD usNow;

    AWTO_PSTG_NOW(usNow);
    if((WORD)(usNow - g_usAwtoPsLast) >= AWTO_PSTG_NOTE_MS)
    {
        AwtoPassSlow(ucId);
        return;
    }
    g_usAwtoPsLast = usNow;
}

void AwtoPassSlow(BYTE ucId)
{
    WORD usNow;
    WORD usD;

    AWTO_PSTG_NOW(usNow);
    usD = usNow - g_usAwtoPsLast;
    if((usD >= AWTO_PSTG_SLOW_MS) && (AwtoPassFm(ucId) == 0))
    {
        if((s_ucPsSlowN & 0x7F) != 0x7F)
        {
            s_ucPsSlowN++;
        }
        AwtoSyncPush(AWTO_SYNC_EV_PASSSLOW, ucId, ((DWORD)AwtoSysStateNow() << 24) | ((DWORD)(s_ucPsSlowN & 0x7F) << 16) | usD);
        AWTO_PSTG_NOW(usNow);                         // the line's own cost is not the next stage's
    }
    g_usAwtoPsLast = usNow;
}

void AwtoPassEnd(void)                              // pass >= AWTO_PSTG_NOTE_MS
{
    (void)AwtoPassFm(0);                            // flash mode over: its summary line (the next pass >= AWTO_PSTG_NOTE_MS)
}

void AwtoStageMs(BYTE ucStg)                        // SysMachineWork probes: 0 = a stage starts (once, the SDK retries the call); else it took ms
{
    WORD usNow = (WORD)AwtoMs();

    if(ucStg == 0)
    {
        if(d_s_bAwtoStageOn == 0)
        {
            d_s_bAwtoStageOn = 1;
            s_usAwtoStageT0 = usNow;
        }
        return;
    }
    if(((ucStg != AWTO_STG_COLOUR) && (ucStg != AWTO_STG_ACTIVE)) || ((WORD)(usNow - s_usAwtoStageT0) != 0))     // 0 ms: no line (#497)
    {
        AwtoSyncPush(AWTO_SYNC_EV_STAGE_MS, ucStg, (WORD)(usNow - s_usAwtoStageT0));
    }
    s_usAwtoStageT0 = usNow;                        // display setting ends where the colour proc starts
    d_s_bAwtoStageOn = (ucStg == AWTO_STG_DISPLAY);
}

void AwtoSyncTiming(void)                           // SysModeHandler: timing confirmed (measure done)
{
    BYTE ucPort = SysSourceGetInputPort();

    AwtoSyncPush(AWTO_SYNC_EV_TIMING, ucPort, ((DWORD)GET_INPUT_TIMING_HWIDTH() << 16) | GET_INPUT_TIMING_VHEIGHT());
    s_usSdTiming = (s_usSdTiming == AWTO_SD_NONE) ? AwtoSdRel() : s_usSdTiming;
    AwtoSyncFormat(AwtoSdKind(ucPort));
}

#define AWTO_LAP_PARTS 4
static __xdata WORD s_ausAwtoLapT[AWTO_PH_N];                      // AwtoMs low word at the phase's last lap
static __xdata BYTE s_aucAwtoLap[AWTO_PH_N][AWTO_LAP_PARTS];        // part ms, 255 = 255 or more
static __xdata BYTE s_ucAwtoPhaseDone;                              // bit n: phase n pushed

void AwtoLapStart(BYTE ucPh)                        // a phase begins: its first lap counts from here
{
    s_ausAwtoLapT[ucPh] = (WORD)AwtoMs();
}

void AwtoLap(BYTE ucPh, BYTE ucPart)                // part ended: ms since the phase's previous lap
{
    WORD usT = (WORD)AwtoMs();
    WORD usD = usT - s_ausAwtoLapT[ucPh];

    s_ausAwtoLapT[ucPh] = usT;
    if((s_ucAwtoPhaseDone & (1 << ucPh)) == 0)
    {
        s_aucAwtoLap[ucPh][ucPart] = (usD > 0xFF) ? 0xFF : (BYTE)usD;
    }
}

void AwtoPhasePush(BYTE ucPh)                       // one quiet line (joins the line pushed next), once per boot
{
    BYTE __xdata *puc = s_aucAwtoLap[ucPh];

    if((s_ucAwtoPhaseDone & (1 << ucPh)) == 0)
    {
        s_ucAwtoPhaseDone |= (1 << ucPh);
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_PHASE, ucPh, ((DWORD)puc[0] << 24) | ((DWORD)puc[1] << 16) | ((WORD)puc[2] << 8) | puc[3]);
    }
}

void AwtoDpScanLog(BYTE __xdata *pucSub)            // #499 the DP scan's per-state ms + checks: two quiet lines, one joined row
{
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_PHASE, AWTO_PH_SCAN_A, ((DWORD)pucSub[0] << 24) | ((DWORD)pucSub[1] << 16) | ((WORD)pucSub[2] << 8) | pucSub[3]);
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_PHASE, AWTO_PH_SCAN_B, ((DWORD)pucSub[4] << 24) | ((DWORD)pucSub[5] << 16) | ((WORD)pucSub[6] << 8) | pucSub[7]);
}

typedef struct { DWORD ulVal; BYTE ucArg; } StructAwtoOnce;
static __xdata StructAwtoOnce s_astAwtoOnce[AWTO_ONCE_N];   // last (arg, value) logged per once-per-boot event
static __xdata BYTE s_ucAwtoOnceSeen;                       // bit n: slot n logged this boot

void AwtoSyncPushOnce(BYTE ucSlot, BYTE ucId, BYTE ucArg, DWORD ulVal)  // #497: once per boot, again only when arg / value changes
{
    if(((s_ucAwtoOnceSeen & (1 << ucSlot)) != 0) && (s_astAwtoOnce[ucSlot].ucArg == ucArg) && (s_astAwtoOnce[ucSlot].ulVal == ulVal))
    {
        return;
    }
    s_ucAwtoOnceSeen |= (1 << ucSlot);
    s_astAwtoOnce[ucSlot].ucArg = ucArg;
    s_astAwtoOnce[ucSlot].ulVal = ulVal;
    AwtoSyncPushL(ucId, ucArg, ulVal);
}

void AwtoSyncFreq(void)                             // SysModeHandler: display setting done; exact values (#34) when counted
{
    BYTE ucPort = SysSourceGetInputPort();

    if(g_stAwtoFreq.ucValid != 0)
    {
        AwtoSyncPushOnce(AWTO_ONCE_VFREQ, AWTO_SYNC_EV_VFREQ, ucPort, g_stAwtoFreq.ulVFreqmHz);
        AwtoSyncPushOnce(AWTO_ONCE_PCLK, AWTO_SYNC_EV_PCLK, ucPort, g_stAwtoFreq.ulPclkHz / 1000);
    }
}

void AwtoSyncFreqMove(DWORD ulOldmHz)               // #460 AwtoFreqPoll: the rate moved in ACTIVE; one row: old, new, pixel clock
{
    AwtoSyncPush(AWTO_SYNC_EV_VMOVE, SysSourceGetInputPort(), ulOldmHz);
    AwtoSyncFreq();
}

__xdata BYTE g_ucAwtoSyncPwr;                       // power status the log last saw (AWTO_SYNC_POLL compares per pass)

#if(_AWTO_PS_WAKE == _ON)
// #144 wake from power saving on a source event, any port, every main-loop pass (the SDK predetects one search port per
// pass with a 2-3 s dwell). Edge / event based; each trigger wakes once per port per sleep episode (until a picture), a cable
// plug-in every time (#145 q8). A source that polls DDC / AUX while off wakes the monitor once, then is logged as suppressed.
__xdata BYTE g_ucAwtoPsWakeCon;                       // 1 = our trigger woke it: console + panel at power NORMAL
static __xdata BYTE s_ucWakeCable;                  // bit i = port D1 + i cable at the last poll
static __xdata BYTE s_ucWakeDpcd;                   // DPCD 600h at the last poll (1 = D0, 2 = D3)
static __xdata BYTE s_pucWakeUsed[AWTO_WAKE_T_N];   // per trigger: bit i = port D1 + i woke the monitor this sleep episode
static __xdata BYTE s_pucWakeSaid[AWTO_WAKE_T_N];   // per trigger: suppression already logged since the sleep began
static const __code WORD tAwtoWakeDdc[3] = {AWTO_DDC_IRQ_D1, AWTO_DDC_IRQ_D2, AWTO_DDC_IRQ_D3};

static BYTE AwtoPsWakeCables(void)
{
    BYTE ucI, ucB = 0;

    for(ucI = 0; ucI < 3; ucI++)
    {
        if(SysSourceGetCableDetect(_D1_INPUT_PORT + ucI) == _TRUE)   // SDK debounced cable status, as the selector shows it
        {
            ucB |= (BYTE)1 << ucI;
        }
    }
    return ucB;
}

static const __code WORD tAwtoWakeAux[2] = {AWTO_R_PB7_AUX_IRQ_STATUS, AWTO_R_PBA_AUX_IRQ_STATUS};

static BYTE AwtoPsWakeAux(void)                       // DP AUX command received (aux_rx_int, W1C); Rx0 B7 / Rx1 BA: both watched
{
    BYTE ucI, ucHit = 0;

    for(ucI = 0; ucI < 2; ucI++)
    {
        if(ScalerGetBit(tAwtoWakeAux[ucI], _BIT0) != 0)
        {
            ucHit = 1;                              // clear only a seen flag: a command between read and clear stays
            ScalerSetBit(tAwtoWakeAux[ucI], (_BIT5 | _BIT3 | _BIT2), _BIT0);    // enables kept, other W1C flags untouched
        }
    }
    return ucHit;
}

__xdata WORD g_usAwtoPsPolls;                       // #150: wake polls since power saving began (test readout)
__xdata WORD g_usAwtoPsGap;                         // longest ms between two wake polls this episode (test readout)
static __xdata WORD s_usWakeAt;                     // usT2Isr of the last wake poll
static __xdata BYTE s_ucWakeArmed;                  // 1 = AwtoPsWakeArm ran: the freq detectors are ours
static __xdata BYTE s_ucWakePort;                   // port of the accepted wake trigger, 0 = none (the wake search tries it first, #510)

unsigned char AwtoPsWakePortTake(void)
{
    BYTE ucP = s_ucWakePort;

    s_ucWakePort = 0;
    return ucP;
}

// HDMI freq detector, SDK sequence of ScalerTMDSRx2TMDSPSPreDetect (regdb HDMI_FREQDET_CTRL / ERROR_TH, P71 = D2, P72 = D3):
// start E6[7] on the TMDS clock (E6[5:4] 0), W1C stable EF[6] and unstable E6[2]. Read back >= AWTO_PS_POLL_MS later.
static void AwtoPsTmdsStart(WORD usBase)
{
    ScalerSetBit(usBase | 0xE6, ~(_BIT7 | _BIT5 | _BIT4), 0x00);
    ScalerSetBit(usBase | 0xE6, ~_BIT7, _BIT7);
    ScalerSetBit(usBase | 0xEF, ~_BIT6, _BIT6);
    ScalerSetBit(usBase | 0xE6, ~_BIT2, _BIT2);
}

// The SDK's freq-detect criterion: started, first result done, no unstable since the start, stable at least once.
static BYTE AwtoPsTmdsStable(BYTE ucPage)
{
    WORD usBase = (WORD)ucPage << 8;

    return ((ScalerGetBit(usBase | 0xE6, (_BIT7 | _BIT6 | _BIT2)) == (_BIT7 | _BIT6)) &&
            (ScalerGetBit(usBase | 0xEF, _BIT6) == _BIT6)) ? 1 : 0;
}

// Power-saving wake criterion: our detector armed, cable required.
BYTE AwtoPsTmdsLive(BYTE ucPage)
{
    if((s_ucWakeArmed == 0) || (SysSourceGetCableDetect((ucPage == 0x71) ? _D2_INPUT_PORT : _D3_INPUT_PORT) != _TRUE))
    {
        return 0;
    }
    return AwtoPsTmdsStable(ucPage);
}

#if(_AWTO_DDR_KEEP == _ON)
#define AWTO_PS_TMDS_REF_KHZ                            ScalerTMDSRxPsRefKhz()  // #365 no clock switch at power saving: the GDI clock
#else
#define AWTO_PS_TMDS_REF_KHZ                            AWTO_IOSC_KHZ
#endif
static WORD AwtoPsTmdsClk(WORD usBase)              // 0.1 MHz: count x (E7[6] ? 2 : 1) x ref / (1000 << F6[1:0]) ref cycles
{
    WORD usCount;
    bit bEx0 = EX0;

    EX0 = 0;                                        // the TMDS ISR pops this detector too
    ScalerSetBit(usBase | 0xEC, ~_BIT7, _BIT7);
    usCount = ((WORD)ScalerGetByte(usBase | 0xED) << 8) | ScalerGetByte(usBase | 0xEE);
    EX0 = bEx0;
    return (WORD)((DWORD)usCount * ((ScalerGetBit(usBase | 0xE7, _BIT6) != 0) ? 2 : 1) * (AWTO_PS_TMDS_REF_KHZ / 100) /
                  ((WORD)1000 << (ScalerGetByte(usBase | 0xF6) & 0x03)));
}

// #150: state of our wake poll when the SDK woke the monitor itself: cable bits 2:0 (D1..D3 now), EDID latches 5:3, AUX 6,
// DPCD 600h = D0 7, polls since power saving 23:8, TMDS live D2 24 / D3 25
static DWORD AwtoPsWakeState(void)
{
    BYTE ucI, ucB = AwtoPsWakeCables();
    DWORD ulT = ((DWORD)AwtoPsTmdsLive(0x71) << 24) | ((DWORD)AwtoPsTmdsLive(0x72) << 25);

    for(ucI = 0; ucI < 3; ucI++)
    {
        if((AWTO_XB(tAwtoWakeDdc[ucI]) & _BIT0) != 0)
        {
            ucB |= (BYTE)8 << ucI;
        }
    }
    if((ScalerGetBit(AWTO_R_PB7_AUX_IRQ_STATUS, AWTO_F_PB7_AUX_IRQ_STATUS_AUX_RX_INT) != 0) || (ScalerGetBit(AWTO_R_PBA_AUX_IRQ_STATUS, AWTO_F_PBA_AUX_IRQ_STATUS_AUX_RX_INT) != 0))
    {
        ucB |= _BIT6;
    }
    if(ScalerDpRx1GetDpcdInfo(0x00, 0x06, 0x00) == 0x01)
    {
        ucB |= _BIT7;
    }
    return ulT | ((DWORD)g_usAwtoPsPolls << 8) | ucB;
}

bit AwtoPsWakeFire(BYTE ucT, BYTE ucI, WORD usVal);
__xdata DWORD g_ulAwtoPsMs;                         // #144 ms in power status SAVING this episode (sum of poll gaps; test readout)
__xdata BYTE g_ucAwtoPsWakes;                       // wakes from SAVING since boot, any path (test readout)
__xdata WORD g_usAwtoPsTmdsLive;                    // polls with a TMDS clock live this episode, D2 + D3 (test readout)
__xdata WORD g_usAwtoPsTmdsRun;                     // longest TMDS live run this episode, ms (test readout)
__xdata WORD g_usAwtoPsDdc;                         // SDK DDC handshakes (SCL toggle) seen in SAVING since boot, gated (test readout)
__xdata WORD g_usAwtoPsAux;                         // SDK DP AUX toggles seen in SAVING since boot, gated (test readout)
static __xdata WORD s_pusTmdsFirst[2];              // D2 / D3: AwtoMs of the first live poll of the current run
static __xdata WORD s_pusTmdsLast[2];               // D2 / D3: last live poll
static __xdata BYTE s_ucTmdsRun;                    // bit i - 1: a run is open on port D1 + i
static __xdata BYTE s_ucPsSaid;                     // lines logged this sleep: bit 0 AUX cmd, bit i burst (D1 + i), bit 4 + i DDC, bit 7 SDK AUX

// SDK TMDS PS predetect (keil2sdcc sub): a DDC handshake (any SCL toggle on the port's DDC, e.g. a DDC/CI or 0x35 access)
// is counted, never a wake; an EDID read still wakes through AWTO_WAKE_T_EDID. Line once per sleep.
void AwtoPsDdcSeen(BYTE ucPort)
{
    BYTE ucBit = (BYTE)0x10 << (ucPort - _D1_INPUT_PORT);

    if(g_usAwtoPsDdc != 0xFFFF)
    {
        g_usAwtoPsDdc++;
    }
    if((s_ucPsSaid & ucBit) == 0)
    {
        s_ucPsSaid |= ucBit;
        AwtoSyncPush(AWTO_SYNC_EV_PS_DDC, ucPort, 0);
    }
}

#if(_AWTO_PS_AUX_WAKE == _OFF)
__xdata BYTE g_ucAwtoPsAuxWakeOff;                  // marker in the map (D:) for wake_sim: no AUX-command wake
#endif
void AwtoPsAuxSeen(BYTE ucPort)                     // SDK DP PS predetect: AUX toggle counted, no wake; line once per sleep
{
    if(g_usAwtoPsAux != 0xFFFF)
    {
        g_usAwtoPsAux++;
    }
    if((s_ucPsSaid & _BIT7) == 0)
    {
        s_ucPsSaid |= _BIT7;
        AwtoSyncPush(AWTO_SYNC_EV_PS_AUX, ucPort, 0);
    }
}

// TMDS wake: live at every restarted measurement for AWTO_PS_TMDS_HOLD_MS, no gap > AWTO_PS_TMDS_GAP_MS; 1 = woke
static BYTE AwtoPsTmdsHold(BYTE ucI, WORD usNow)
{
    BYTE ucB = (BYTE)1 << (ucI - 1);
    WORD usBase = (WORD)(0x70 + ucI) << 8;
    WORD usRun;

    if(AwtoPsTmdsLive(0x70 + ucI) != 0)
    {
        if(g_usAwtoPsTmdsLive != 0xFFFF)
        {
            g_usAwtoPsTmdsLive++;
        }
        if((s_ucTmdsRun & ucB) == 0)
        {
            s_ucTmdsRun |= ucB;
            s_pusTmdsFirst[ucI - 1] = usNow;
        }
        s_pusTmdsLast[ucI - 1] = usNow;
        usRun = usNow - s_pusTmdsFirst[ucI - 1];
        if(usRun > g_usAwtoPsTmdsRun)
        {
            g_usAwtoPsTmdsRun = usRun;
        }
        if(usRun >= AWTO_PS_TMDS_HOLD_MS)
        {
            s_ucTmdsRun &= ~ucB;
            return (AwtoPsWakeFire(AWTO_WAKE_T_TMDS, ucI, AwtoPsTmdsClk(usBase)) != 0) ? 1 : 0;
        }
        AwtoPsTmdsStart(usBase);                    // measure again: the next poll sees only a clock that is still there
        return 0;
    }
    if(((s_ucTmdsRun & ucB) != 0) && ((WORD)(usNow - s_pusTmdsLast[ucI - 1]) > AWTO_PS_TMDS_GAP_MS))
    {
        s_ucTmdsRun &= ~ucB;                        // the clock went away before the hold: a burst, no wake
        if((s_ucPsSaid & ((BYTE)1 << ucI)) == 0)
        {
            s_ucPsSaid |= (BYTE)1 << ucI;
            AwtoSyncPush(AWTO_SYNC_EV_PS_BURST, _D1_INPUT_PORT + ucI, s_pusTmdsLast[ucI - 1] - s_pusTmdsFirst[ucI - 1]);
        }
    }
    if(((s_ucWakeCable & ((BYTE)1 << ucI)) != 0) && ((s_ucTmdsRun & ucB) == 0) &&
       (ScalerGetBit(usBase | 0xE6, (_BIT7 | _BIT2)) != _BIT7))
    {
        AwtoPsTmdsStart(usBase);                    // stopped, or unstable since the start (no clock): measure again
    }
    return 0;
}

void AwtoPsWakeArm(void)                              // power saving entered: baselines, latches cleared
{
    BYTE ucI;

    g_usAwtoPsPolls = 0;
    g_usAwtoPsGap = 0;
    g_ulAwtoPsMs = 0;
    g_usAwtoPsTmdsLive = 0;
    g_usAwtoPsTmdsRun = 0;
    s_ucTmdsRun = 0;
    s_ucPsSaid = 0;
    s_ucWakePort = 0;
    s_usWakeAt = (WORD)AwtoMs();
    AwtoPsTmdsStart(0x7100);                        // pre-PS stable latches must not count (SDK PS bounds are set by now)
    AwtoPsTmdsStart(0x7200);
    s_ucWakeArmed = 1;
    s_ucWakeCable = AwtoPsWakeCables();
    s_ucWakeDpcd = ScalerDpRx1GetDpcdInfo(0x00, 0x06, 0x00);
    for(ucI = 0; ucI < 3; ucI++)
    {
        AWTO_XB(tAwtoWakeDdc[ucI]) = (AWTO_XB(tAwtoWakeDdc[ucI]) & ~(_BIT2 | _BIT0)) | _BIT0;  // EDID-read latch only
    }
    AwtoPsWakeAux();
    for(ucI = 0; ucI < AWTO_WAKE_T_N; ucI++)
    {
        s_pucWakeSaid[ucI] = 0;
    }
}

void AwtoPsWakeReset(void)                            // a picture: every trigger may wake again
{
    BYTE ucI;

    for(ucI = 0; ucI < AWTO_WAKE_T_N; ucI++)
    {
        s_pucWakeUsed[ucI] = 0;
    }
}

bit AwtoPsWakeFire(BYTE ucT, BYTE ucI, WORD usVal)   // trigger AWTO_WAKE_T_*, port index, line value; 1 = woke
{
    BYTE ucBit = (BYTE)1 << ucI;
    BYTE ucId = (ucT == AWTO_WAKE_T_UNPLUG) ? AWTO_SYNC_EV_UNPLUG : ((ucT == AWTO_WAKE_T_TMDS) ? AWTO_SYNC_EV_WAKE_TMDS : (AWTO_SYNC_EV_WAKE + ucT));

    if(AWTO_PORT_OFF(_D1_INPUT_PORT + ucI))     // #81: a disabled port never wakes the monitor (one line per trigger per sleep)
    {
        if((s_pucWakeSaid[ucT] & ucBit) == 0)
        {
            s_pucWakeSaid[ucT] |= ucBit;
            AwtoSyncPush(AWTO_SYNC_EV_PORT, AWTO_PORT_WHY_WAKE, _D1_INPUT_PORT + ucI);
        }
        return 0;
    }

    // TMDS: the hold is the gate; cable plug-in: every plug-in wakes (Dan 2026-12-08, #145 q8), an edge is needed anyway
    if(((s_pucWakeUsed[ucT] & ucBit) != 0) && (ucT != AWTO_WAKE_T_TMDS) && (ucT != AWTO_WAKE_T_CABLE))
    {
        if((s_pucWakeSaid[ucT] & ucBit) == 0)
        {
            s_pucWakeSaid[ucT] |= ucBit;
            AwtoSyncPush(AWTO_SYNC_EV_WAKE_OFF, ucT + 1, _D1_INPUT_PORT + ucI);
        }
        return 0;
    }
    s_pucWakeUsed[ucT] |= ucBit;
    AwtoSyncBegin(AWTO_SYNC_K_WAKE, _D1_INPUT_PORT + ucI);
    AwtoSyncPush(ucId, _D1_INPUT_PORT + ucI, usVal);
    g_ucAwtoPsWakeCon = 1;
    s_ucWakeArmed = 0;
    s_ucWakePort = _D1_INPUT_PORT + ucI;
    SysMachineRequest(_POWER_STATUS_NORMAL, AWTO_SYS_BY_WAKEPOLL);
    return 1;
}

void AwtoPsPollSite(void)                           // AWTO_PS_POLL_SITE: armed (AwtoSyncPoll saw SAVING) and still SAVING
{
    if((g_ucAwtoSyncPwr == _POWER_STATUS_SAVING) && (GET_POWER_STATUS() == _POWER_STATUS_SAVING))
    {
        AwtoPsWakePoll();
    }
}

void AwtoPsWakePoll(void)                           // AWTO_SYNC_POLL + AWTO_PS_POLL_SITE (between handlers); works every AWTO_PS_POLL_MS
{
    BYTE ucI, ucNow, ucR, ucU;
    WORD usNow = (WORD)AwtoMs();
    WORD usGap = usNow - s_usWakeAt;

    if((g_ucAwtoPsWakeCon != 0) || (usGap < AWTO_PS_POLL_MS))
    {
        return;                                     // woken (the SDK powers up on its next pass), or not due
    }
    s_usWakeAt = usNow;
    g_ulAwtoPsMs += usGap;
    if((g_usAwtoPsPolls != 0) && (usGap > g_usAwtoPsGap))    // poll to poll: the arm -> first poll pass is PS entry work
    {
        g_usAwtoPsGap = usGap;
    }
    if(g_usAwtoPsPolls != 0xFFFF)
    {
        g_usAwtoPsPolls++;
    }
    ucNow = AwtoPsWakeCables();
    ucR = ucNow & ~s_ucWakeCable;                   // plug edges (not connected -> connected)
    ucU = s_ucWakeCable & ~ucNow;                   // unplug edges: a trigger of their own (once per port per episode)
    s_ucWakeCable = ucNow;
    for(ucI = 0; ucI < 3; ucI++)
    {
        if(((ucR & ((BYTE)1 << ucI)) != 0) && (AwtoPsWakeFire(AWTO_WAKE_T_CABLE, ucI, 0) != 0))
        {
            return;
        }
        if(((ucU & ((BYTE)1 << ucI)) != 0) && (AwtoPsWakeFire(AWTO_WAKE_T_UNPLUG, ucI, 0) != 0))
        {
            return;
        }
        ucNow = AWTO_XB(tAwtoWakeDdc[ucI]);
        if((ucNow & _BIT0) != 0)
        {
            AWTO_XB(tAwtoWakeDdc[ucI]) = (ucNow & ~(_BIT2 | _BIT0)) | _BIT0;
            if(AwtoPsWakeFire(AWTO_WAKE_T_EDID, ucI, 0) != 0)
            {
                return;
            }
        }
    }
    for(ucI = 1; ucI < 3; ucI++)                    // TMDS clock, HDMI D2 (P71) / D3 (P72): wakes only when held AWTO_PS_TMDS_HOLD_MS
    {
        if(AwtoPsTmdsHold(ucI, usNow) != 0)
        {
            return;
        }
    }
#if(_AWTO_PS_AUX_WAKE == _ON)
    if((AwtoPsWakeAux() != 0) && (AwtoPsWakeFire(AWTO_WAKE_T_AUX, 0, 0) != 0))          // index 0 = D1, the DP port
    {
        return;
    }
#else
    if((AwtoPsWakeAux() != 0) && ((s_ucPsSaid & _BIT0) == 0))    // logged once per sleep; DPCD 600h = D0 still wakes
    {
        s_ucPsSaid |= _BIT0;
        AwtoSyncPush(AWTO_SYNC_EV_PS_AUXCMD, _D1_INPUT_PORT, 0);
    }
#endif
    ucNow = ScalerDpRx1GetDpcdInfo(0x00, 0x06, 0x00);
    ucR = s_ucWakeDpcd;
    s_ucWakeDpcd = ucNow;
    if(((ucNow & 0x07) == 0x01) && ((ucR & 0x07) != 0x01))
    {
        AwtoPsWakeFire(AWTO_WAKE_T_DPCD, 0, 0);
    }
}
#endif

#if(_AWTO_PS_WAKE == _ON)
static BYTE AwtoHpdPins(void)                       // bit n = HPD pin of D(n+1) high
{
    return (PCB_D1_HOTPLUG_DETECT() ? 1 : 0) | (PCB_D2_HOTPLUG_DETECT() ? 2 : 0) | (PCB_D3_HOTPLUG_DETECT() ? 4 : 0);
}

// #323 per-port status word (AWTO_PST_*): D1 DP, D2 / D3 HDMI. Written here only; EXINT0 adds the clock event counter.
__xdata BYTE g_pucAwtoPortSt[3];
volatile __xdata BYTE isr_g_pucAwtoClkEv[2] [[awto::isr_shared("EXINT0 counts clock-stable events, main reads the count")]];
static __xdata BYTE s_pucClkEv[2];                  // counter value at the last poll
static const __code BYTE tAwtoPstId[3] = {AWTO_PST_LINK, AWTO_PST_CLK, AWTO_PST_CLK};

static BYTE AwtoPortMonCable(BYTE ucI)              // pin level as the SDK reads it (SysSourceCableDetection), not debounced
{
    return (ucI == 0) ? !PCB_D1_PIN() : ((ucI == 1) ? !PCB_D2_PIN() : !PCB_D3_PIN());
}

static BYTE AwtoPortMonClock(BYTE ucI, BYTE ucOld)  // ucI 1 / 2: detector result, or an EXINT0 stable event since the last poll
{
    BYTE ucCtl = ScalerGetByte((WORD)(0x70 + ucI) << 8 | 0xE6);
    BYTE ucEv = isr_g_pucAwtoClkEv[ucI - 1];
    BYTE ucHit = (ucEv != s_pucClkEv[ucI - 1]) ? 1 : 0;

    s_pucClkEv[ucI - 1] = ucEv;
    if((ucCtl & (_BIT5 | _BIT4)) != 0)
    {
        return (ucHit != 0) ? 1 : ucOld;            // EXINT0 is measuring a data lane: no verdict
    }
    return (((ucCtl & (_BIT7 | _BIT6 | _BIT3 | _BIT2)) == (_BIT7 | _BIT6)) || (ucHit != 0)) ? 1 : 0;
}

BYTE AwtoPortClass(BYTE ucPort)                     // #324: 0 dead, 1 cabled but silent, 2 live; cable = pin or SDK status, so a stale word never calls a cabled port dead
{
    BYTE ucI = ucPort - _D1_INPUT_PORT;

    if(ucI > 2)
    {
        return 2;
    }
    if((g_pucAwtoPortSt[ucI] & (AWTO_PST_CLK | AWTO_PST_LINK | AWTO_PST_DDC | AWTO_PST_AUX)) != 0)
    {
        return 2;
    }
    return ((AwtoPortMonCable(ucI) != 0) || (SysSourceGetCableDetect(ucPort) != 0)) ? 1 : 0;
}

BYTE AwtoPortSearchSkip(BYTE ucPort)                // SysSourceHandler gate: auto search only, a fixed port is searched as asked
{
    BYTE ucP;

    if((GET_SOURCE_SCAN_TYPE() == _SOURCE_SWITCH_FIXED_PORT) || (AwtoPortClass(ucPort) != 0))
    {
        return 0;
    }
    for(ucP = _D1_INPUT_PORT; ucP <= _D3_INPUT_PORT; ucP++)
    {
        if((ucP != ucPort) && !AWTO_PORT_OFF(ucP) && (AwtoPortClass(ucP) != 0))
        {
            return 1;
        }
    }
    return 0;                                       // nothing else is alive: the full pass, every port searched
}

void AwtoPortMonDdc(BYTE ucI)                       // AwtoEdidPoll: the source read the EDID of port D1 + ucI (E7 is its line)
{
    g_pucAwtoPortSt[ucI] |= AWTO_PST_DDC;
}

// #506 D1 DP link-down streak and training record (EXINT0 writes isr_g_pucAwtoDpLt; docs/sync-log-design.md)
volatile __xdata BYTE isr_g_pucAwtoDpLt[AWTO_DPLT_N];
static __xdata BYTE s_ucDownN;                      // link-downs after the streak's first line
static __xdata WORD s_usDownT0, s_usDownT;          // AwtoMs low word: first and last down of the streak
static __xdata BYTE s_ucLtSeq, s_ucLtAtt, s_ucLtCap;     // record values already logged
static __xdata BYTE s_ucLtPoll, s_ucCapSeen;        // record values the last poll saw (idle timers restart on a change)
static __xdata WORD s_usLtT, s_usCapT;              // AwtoMs low word of the last record step / cap read change

static void AwtoDpDownFlush(void)                   // the streak ended: "N more" in one line
{
    if(s_ucDownN != 0)
    {
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_DPLT_LINE_DOWN, ((DWORD)s_ucDownN << 16) | (WORD)(s_usDownT - s_usDownT0));
        s_ucDownN = 0;
    }
}

static void AwtoDpDown(void)                        // D1 link went down: the first of a streak is a line, the repeats are counted
{
    WORD usNow = (WORD)AwtoMs();

    if((s_usDownT0 != 0) && ((WORD)(usNow - s_usDownT) <= AWTO_DP_DOWN_GAP_MS))
    {
        s_ucDownN += (s_ucDownN != 0xFF) ? 1 : 0;
        s_usDownT = usNow;
        return;
    }
    AwtoDpDownFlush();
    s_usDownT0 = s_usDownT = usNow | 1;
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_PST_LINE + (1 << 2) + 0, _D1_INPUT_PORT);
}

static void AwtoDpLtPoll(void)                      // once per awake pass: the training record and cap reads as lines when the source is done or quiet
{
    BYTE ucSeq = isr_g_pucAwtoDpLt[AWTO_DPLT_SEQ];
    BYTE ucR, ucA, ucCap = isr_g_pucAwtoDpLt[AWTO_DPLT_CAP];
    WORD usNow = (WORD)AwtoMs();

    if((s_ucDownN != 0) && ((WORD)(usNow - s_usDownT) > AWTO_DP_DOWN_GAP_MS))
    {
        AwtoDpDownFlush();
    }
    if(ucCap != s_ucCapSeen)                        // cap reads come in bursts: one line when they stop
    {
        s_ucCapSeen = ucCap;
        s_usCapT = usNow;
    }
    else if((ucCap != s_ucLtCap) && ((WORD)(usNow - s_usCapT) > AWTO_DPLT_IDLE_MS))
    {
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_DPLT_LINE_CAP, (BYTE)(ucCap - s_ucLtCap));
        s_ucLtCap = ucCap;
    }
    if(ucSeq != s_ucLtPoll)
    {
        s_ucLtPoll = ucSeq;
        s_usLtT = usNow;
    }
    if((ucSeq == s_ucLtSeq) || ((isr_g_pucAwtoDpLt[AWTO_DPLT_DONE] == 0) && ((WORD)(usNow - s_usLtT) <= AWTO_DPLT_IDLE_MS)))
    {
        return;                                     // nothing new, or an attempt still running
    }
    s_ucLtSeq = ucSeq;
    ucA = isr_g_pucAwtoDpLt[AWTO_DPLT_ATT] - s_ucLtAtt;
    s_ucLtAtt = isr_g_pucAwtoDpLt[AWTO_DPLT_ATT];
    ucR = (isr_g_pucAwtoDpLt[AWTO_DPLT_MAXPAT] >= AWTO_DPLT_PAT_EQ) ? 1 : 0;       // EQ phase reached
    if(isr_g_pucAwtoDpLt[AWTO_DPLT_DONE] == 0)
    {
        ucR = ucR ? AWTO_DPLT_R_EQ_STOP : AWTO_DPLT_R_CR_STOP;
    }
    else if(isr_g_pucAwtoDpLt[AWTO_DPLT_PASS] != 0)
    {
        ucR = AWTO_DPLT_R_OK;
    }
    else
    {
        ucR = ucR ? AWTO_DPLT_R_EQ_FAIL : AWTO_DPLT_R_CR_FAIL;
    }
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_DPTRAIN, (isr_g_pucAwtoDpLt[AWTO_DPLT_LANES] & 7) | (ucR << 3) | (((ucA > 3) ? 3 : ucA) << 6),
                    ((DWORD)isr_g_pucAwtoDpLt[AWTO_DPLT_RATE] << 24) | ((DWORD)isr_g_pucAwtoDpLt[AWTO_DPLT_S202] << 16) |
                    ((WORD)isr_g_pucAwtoDpLt[AWTO_DPLT_S203] << 8) | isr_g_pucAwtoDpLt[AWTO_DPLT_S204]);
}

static void AwtoPortMonPoll(void)                   // once per awake pass: cheap register reads, a line per changed bit
{
    BYTE ucI, ucOld, ucNew, ucCh, ucB, ucM;
    WORD usCab = 0;                                 // cable pins changed << 8 | levels: one line per poll (#359)

    for(ucI = 0; ucI < 3; ucI++)
    {
        ucOld = g_pucAwtoPortSt[ucI];
        ucNew = ucOld | AWTO_PST_VALID;
        if(AwtoPortMonCable(ucI) == 0)
        {
            ucNew &= ~(AWTO_PST_CABLE | AWTO_PST_DDC | AWTO_PST_AUX);      // the sticky bits belong to the cable
        }
        else
        {
            ucNew |= AWTO_PST_CABLE;
        }
        if(ucI == 0)
        {
            ucNew = (AwtoDpRx1Trained() != 0) ? (ucNew | AWTO_PST_LINK) : (ucNew & ~AWTO_PST_LINK);
            if(AwtoDpRx1LtBusy() != 0)
            {
                ucNew |= AWTO_PST_AUX;                  // training traffic seen: ISR-set RAM status, no DP register access from main
            }
        }
        else
        {
            ucNew = (AwtoPortMonClock(ucI, ucOld & AWTO_PST_CLK) != 0) ? (ucNew | AWTO_PST_CLK) : (ucNew & ~AWTO_PST_CLK);
        }
        if((SysSourceGetInputPort() == (_D1_INPUT_PORT + ucI)) && ((GET_MODE_STATE() == _MODE_STATUS_ACTIVE) || (GET_MODE_STATE() == _MODE_STATUS_DISPLAY_SETTING)))
        {
            ucNew |= AWTO_PST_CABLE | tAwtoPstId[ucI];       // a picture on this port: cable and clock / link by definition
        }
        g_pucAwtoPortSt[ucI] = ucNew;
        ucCh = ucOld ^ ucNew;
        if((ucCh & AWTO_PST_CABLE) != 0)
        {
            usCab |= ((WORD)1 << (8 + ucI)) | (((ucNew & AWTO_PST_CABLE) != 0) ? ((BYTE)1 << ucI) : 0);
            ucCh &= ~AWTO_PST_CABLE;
        }
        for(ucB = 1; ucB < 5; ucB++)
        {
            ucM = (BYTE)1 << ucB;
            if(((ucCh & ucM) != 0) && (ucM != AWTO_PST_DDC) && !((ucM == AWTO_PST_AUX) && ((ucNew & ucM) == 0)) &&
               !((ucM == AWTO_PST_LINK) && ((ucNew & ucM) != 0)))    // DDC: the E7 line; AUX clears with the cable; link up: the FC line (#497)
            {
                if((ucI == 0) && (ucM == AWTO_PST_LINK))
                {
                    AwtoDpDown();                   // #506: the only LINK change logged here is down; repeats are counted
                }
                else
                {
                    AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_PST_LINE + (ucB << 1) + (((ucNew & ucM) != 0) ? 1 : 0), _D1_INPUT_PORT + ucI);
                }
            }
        }
    }
    AwtoDpLtPoll();
    if(usCab != 0)
    {
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_PST_LINE, usCab);       // fmt pins: "cable pin: D1 high, D2 high"
    }
}

static __xdata BYTE s_ucEdidT0, s_ucEdidHpd;       // AwtoMs low byte (the load is a few ms) and the HPD pins at the load start

void AwtoSyncEdidLoad(BYTE ucEnd)                   // SysPowerInitial around the EDID SRAM write (#289: load vs HPD); one line at the end (#359)
{
    if(ucEnd == 0)
    {
        s_ucEdidT0 = (BYTE)AwtoMs();
        s_ucEdidHpd = AwtoHpdPins();
        return;
    }
    AwtoPhasePush(AWTO_PH_PRELUDE);
    AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, 3, ((DWORD)s_ucEdidHpd << 16) | (BYTE)((BYTE)AwtoMs() - s_ucEdidT0));
}

void AwtoEdidPoll(void)                             // awake: every EDID read by a source is a log line (power saving: the wake lines)
{
    static __xdata BYTE s_ucSeen;                   // bit n = port n's read flag was already logged and has not read 0 since
    static __xdata BYTE s_ucHpd;                    // HPD pins as last logged; bit 3 = first poll done (it logs all three levels)
    BYTE ucI, ucV, ucH;

    ucH = AwtoHpdPins();
    ucV = ((s_ucHpd & 8) == 0) ? 7 : ((ucH ^ s_ucHpd) & 7);
    s_ucHpd = ucH | 8;
    if(ucV != 0)
    {
        AWTO_SYNC_QUIET(AWTO_SYNC_EV_HPD, AWTO_HPD_LINE, ((WORD)ucV << 8) | ucH);      // one line per poll (#359); no live draw: its ms would delay the boot
    }
    if(g_ucAwtoSyncPwr == _POWER_STATUS_SAVING)
    {
        return;                                     // HPD edges are logged in power saving too; the EDID reads there are the wake lines
    }
    for(ucI = 0; ucI < 3; ucI++)
    {
        ucV = AWTO_XB(tAwtoWakeDdc[ucI]);
        if((ucV & _BIT0) == 0)
        {
            s_ucSeen &= ~((BYTE)1 << ucI);
        }
        else if((s_ucSeen & ((BYTE)1 << ucI)) == 0)
        {
            s_ucSeen |= (BYTE)1 << ucI;
            AWTO_XB(tAwtoWakeDdc[ucI]) = (ucV & ~(_BIT2 | _BIT0)) | _BIT0;      // W1C the read flag only
            AwtoSyncPush(AWTO_SYNC_EV_EDID, _D1_INPUT_PORT + ucI, 0);
            AwtoPortMonDdc(ucI);
        }
    }
    AwtoPortMonPoll();
}
#endif

void AwtoSyncPoll(void)                             // power status changed (AWTO_SYNC_POLL in AwtoSwPoll)
{
    BYTE ucP = GET_POWER_STATUS();

#if(_AWTO_PS_WAKE == _ON)
    if((ucP == _POWER_STATUS_NORMAL) && (g_ucAwtoSyncPwr == _POWER_STATUS_SAVING))
    {
        g_ucAwtoPsWakes++;
    }
    if((ucP == _POWER_STATUS_NORMAL) && (g_ucAwtoPsWakeCon != 0))
    {
        g_ucAwtoPsWakeCon = 0;                        // episode begun by AwtoPsWakeFire: console + backlight (as at power-on)
        AwtoBootConsole();
        UserCommonInterfacePanelPowerAction(AWTO_PNL_REQ(_BACKLIGHT_ON, AWTO_PNL_BY_WAKE_POLL));     // the panel machine runs T1 .. T3 meanwhile
    }
    else
#endif
    if((ucP == _POWER_STATUS_NORMAL) && (g_ucAwtoSyncPwr == _POWER_STATUS_SAVING))
    {
        AwtoSyncBegin(AWTO_SYNC_K_WAKE, SysSourceGetInputPort());
#if(_AWTO_PS_WAKE == _ON)
        AwtoSyncPush(AWTO_SYNC_EV_SDKWAKE, SysSourceGetInputPort(), AwtoPsWakeState());   // not our poll: the SDK's detect
#endif
        if(g_stAwtoSync.ucOpenReq == AWTO_SYNC_OPEN_KEY)
        {
            AwtoBootConsole();                          // #132 UP+DOWN wake: the console at power NORMAL, as a source-event wake
            UserCommonInterfacePanelPowerAction(AWTO_PNL_REQ(_BACKLIGHT_ON, AWTO_PNL_BY_KEY_CONSOLE));
        }
    }
    else if((ucP == _POWER_STATUS_OFF) || (ucP == _POWER_STATUS_SAVING))
    {
        g_stAwtoSync.ucOpenReq = 0;                 // #162 s3b: no 'power off / saving' line, the system transition states it
        AwtoConStepAbort();
#if(_AWTO_PS_WAKE == _ON)
        if(ucP == _POWER_STATUS_SAVING)
        {
            AwtoPsWakeArm();
        }
#endif
    }
#if(_AWTO_PS_WAKE == _ON)
    if(ucP != _POWER_STATUS_SAVING)
    {
        s_ucWakeArmed = 0;                          // the SDK owns the freq detectors until power saving is armed again
    }
#endif
    g_ucAwtoSyncPwr = ucP;
}

// Selector row getters (#139 task 2) ----
// Sync stage of a port: AWTO_SYNC_ST_*. Only the port the SDK works on has one; the others are idle.
BYTE AwtoSyncStage(BYTE ucPort)
{
    BYTE ucIdx;

    if(ucPort != SysSourceGetInputPort())
    {
        return AWTO_SYNC_ST_IDLE;
    }
#if(_AWTO_FAST_SWITCH == _ON)
    if(g_ucAwtoFastPending == ucPort)
    {
        return AWTO_SYNC_ST_FAST;
    }
#endif
    switch(GET_MODE_STATE())
    {
        case _MODE_STATUS_ACTIVE:           return AWTO_SYNC_ST_ACTIVE;
        case _MODE_STATUS_DISPLAY_SETTING:  return AWTO_SYNC_ST_DISPLAY;
        case _MODE_STATUS_NOSUPPORT:        return AWTO_SYNC_ST_NOSUPPORT;
        case _MODE_STATUS_POWER_SAVING:     return AWTO_SYNC_ST_SLEEP;
        case _MODE_STATUS_POWER_OFF:        return AWTO_SYNC_ST_OFF;
        case _MODE_STATUS_SEARCH:
        case _MODE_STATUS_NOSIGNAL:
            break;
        default:                            return AWTO_SYNC_ST_INIT;
    }
    ucIdx = SysSourceConvertSearchPort(ucPort);
    if(GET_SOURCE_JUDGE(ucIdx) == _TRUE)
    {
        return (GET_MODE_TIMING_CONFIRM() == _TRUE) ? AWTO_SYNC_ST_TIMING : AWTO_SYNC_ST_MEASURE;
    }
    if(GET_SOURCE_TYPE(ucIdx) != _SOURCE_NONE)
    {
        return AWTO_SYNC_ST_STABLE;
    }
    if(GET_SOURCE_PREDETECT(ucIdx) == _TRUE)
    {
        return AWTO_SYNC_ST_SCAN;
    }
    return (GET_MODE_STATE() == _MODE_STATUS_NOSIGNAL) ? AWTO_SYNC_ST_NOSIGNAL : AWTO_SYNC_ST_SEARCH;
}

// DDC activity per port: DDCn_EDID_IRQ bit2 SCL toggle / bit0 EDID read since clear (regdb FFE5 / FE69 / FE72, write 1 =
// clear). Bit2 is cleared only while its IRQ (bit3) is off: with it on, the SDK's EXINT1 DDC wake detect owns the flag.
static const __code WORD tAwtoDdcReg[3] = {AWTO_DDC_IRQ_D1, AWTO_DDC_IRQ_D2, AWTO_DDC_IRQ_D3};
BYTE AwtoDdcLive(BYTE ucI)                          // ucI = port - D1; called every AWTO_SRC_POLL_MS: 1 = traffic seen lately
{
    BYTE ucR = AWTO_XB(tAwtoDdcReg[ucI]);
    BYTE ucClr = ucR & _BIT0;

    if((ucR & _BIT3) == 0)
    {
        ucClr |= ucR & _BIT2;
    }
    if((ucR & (_BIT2 | _BIT0)) != 0)
    {
        s_pucAwtoDdcAge[ucI] = AWTO_SRC_DDC_POLLS;
        if(ucClr != 0)
        {
            AWTO_XB(tAwtoDdcReg[ucI]) = (ucR & ~(_BIT2 | _BIT0)) | ucClr;
        }
    }
    else if(s_pucAwtoDdcAge[ucI] != 0)
    {
        s_pucAwtoDdcAge[ucI]--;
    }
    return (s_pucAwtoDdcAge[ucI] != 0) ? 1 : 0;
}

// Idle HDMI port: TMDS clock from its free-running frequency detector, no switch (HDMI_FREQDET_*, P71 = Rx2 / D2, P72 = Rx3 /
// D3). kHz = count x (E7[6] ? 2 : 1) x crystal / reference cycles (F6[1:0]: 1000 << n), crystal reference (E6[3] = 0).
// 0 = no result (detector not started E6[7], no first result E6[6], or a TMDS reference E6[3]). Result popped by EC[7].
DWORD AwtoTmdsIdleKhz(BYTE ucPage)                  // ucPage = 0x71 / 0x72
{
    WORD usBase = (WORD)ucPage << 8;
    BYTE ucCtl = ScalerGetByte(usBase | 0xE6);
    WORD usCount;
    bit bEx0 = EX0;

    if((ucCtl & (_BIT7 | _BIT6 | _BIT3 | _BIT5 | _BIT4)) != (_BIT7 | _BIT6))
    {
        return 0;                                   // E6[5:4] != 0: the TMDS ISR is measuring a data lane right now
    }
    EX0 = 0;                                        // the TMDS ISR pops / re-programs this detector too
    ScalerSetBit(usBase | 0xEC, ~_BIT7, _BIT7);
    usCount = ((WORD)ScalerGetByte(usBase | 0xED) << 8) | ScalerGetByte(usBase | 0xEE);
    EX0 = bEx0;
    return (DWORD)usCount * ((ScalerGetBit(usBase | 0xE7, _BIT6) != 0) ? 2 : 1) * (AWTO_XTAL_HZ / 1000) /
           ((WORD)1000 << (ScalerGetByte(usBase | 0xF6) & 0x03));
}
