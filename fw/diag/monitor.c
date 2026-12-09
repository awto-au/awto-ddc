#include "UserCommonInclude.h"

#if(_AWTO_WDT == _ON)

// Health monitor (docs/monitoring.md): every AWTO_MON_MS (called from AwtoDiagMainPass) the slow values go into g_stAwtoMon and,
// as decoded sync rows, a changed one at once and all of them every AWTO_MON_BEAT_K samples. Read-only except FDB3 (cache meter reset + run, every 1 s).
// Registry row monitor off = nothing sampled.
__xdata StAwtoMon g_stAwtoMon;
static __xdata BYTE s_ucMonBeat;                // samples since the last heartbeat (0 = this one is a heartbeat)
static __xdata BYTE s_pucMonAdc[4];             // last logged
static __xdata BYTE s_ucMonAdcOk;               // 0 = no reference level yet (boot, monitor switched on)
static __xdata WORD s_usMonTrim;
static __xdata BYTE s_ucMonPoke;
static __xdata BYTE s_ucMonGap;                // longest gap logged, 1 ms (saturates at 255)
static __xdata BYTE s_ucMonStack;

static BYTE AwtoMonMoved(BYTE ucA, BYTE ucB, BYTE ucStep)
{
    return (((ucA > ucB) ? (ucA - ucB) : (ucB - ucA)) >= ucStep) ? 1 : 0;
}

// #422 cache meter (FDB3..FDC6, regdb Cache Controller): FDB9..FDBC program reads, FDBD..FDC0 misses, 32 bit. The counters stop at
// 2^32 (~7 min of reads at 4K60; [hw, inferred] #422), no wrap: reset + restarted after every 1 s sample = one second's counts.
static __xdata BYTE s_ucMonCacheOk;             // 0 = this second's counts are not one whole second (boot, monitor switched on)
static __xdata DWORD s_ulMonCacheV;             // last second's row value (k reads/s << 16 | misses per 1000 reads)
static __xdata WORD s_usMonCachePm;             // miss rate of the last row written
static __xdata BYTE s_ucMonCacheNew;            // a moved row went out this second: the heartbeat in the same pass skips its own

void AwtoMonCacheOn(void)                       // boot (AwtoDiagInit) + every sample: counts to 0, then run (trg_type 0 = run while pm_mtr_en = 1)
{
    AWTO_XFR(AWTO_R_PERFORMANCE_METER_CONTROL) = AWTO_F_PERFORMANCE_METER_CONTROL_PM_RST;
    AWTO_XFR(AWTO_R_PERFORMANCE_METER_CONTROL) = AWTO_F_PERFORMANCE_METER_CONTROL_PM_MTR_EN;
}

static DWORD AwtoMonCnt(WORD usReg)             // 32-bit counter, high byte first; read again if the high byte moved under the read
{
    BYTE ucH;
    DWORD ulV;

    do
    {
        ucH = AWTO_XFR(usReg);
        ulV = ((DWORD)ucH << 24) | ((DWORD)AWTO_XFR(usReg + 1) << 16) | ((WORD)AWTO_XFR(usReg + 2) << 8) | AWTO_XFR(usReg + 3);
    }
    while(ucH != AWTO_XFR(usReg));
    return ulV;
}

// Every 1 s (AwtoDiagMainPass): the last second's miss rate; an EA 06 row in the heartbeat (AwtoMonSample) and when it moved by more than
// AWTO_MON_CACHE_STEP since the last row (Dan 2026-12-09: 1 row/s filled the DRAM log in ~9 h).
void AwtoMonCache(void)
{
    DWORD ulDr;
    DWORD ulMiss;
    DWORD ulPm;

    if(AWTO_SET(MONITOR) == 0)
    {
        s_ucMonCacheOk = 0;
        return;
    }
    ulDr = AwtoMonCnt(AWTO_R_PERFORMANCE_METER_REF_COUNT_H);
    ulMiss = AwtoMonCnt(AWTO_R_PERFORMANCE_METER_MISS_COUNT_H);
    AwtoMonCacheOn();                           // next second from 0 (also restarts a meter a clock-sweep check stopped)
    ulPm = (ulDr >= 1000) ? (ulMiss / (ulDr / 1000)) : 0;
    if((s_ucMonCacheOk == 0) || ((SysPowerGetPowerStatus() == _POWER_STATUS_SAVING) && (g_stAwtoGpio.ucOpen != 0)))
    {
        s_ucMonCacheOk = 1;                     // first sample: counts since boot / an unknown start, no row
        return;
    }
    ulDr /= 1000;
    ulPm = (ulPm > 0xFFFF) ? 0xFFFFUL : ulPm;
    s_ulMonCacheV = (((ulDr > 0xFFFF) ? 0xFFFFUL : ulDr) << 16) | ulPm;
    s_ucMonCacheNew = 0;
    if(s_ucMonCacheOk == 1)
    {
        s_ucMonCacheOk = 2;                     // second sample: the first rate, logged with the next heartbeat
        s_usMonCachePm = (WORD)ulPm;
        return;
    }
    if((((WORD)ulPm > s_usMonCachePm) ? ((WORD)ulPm - s_usMonCachePm) : (s_usMonCachePm - (WORD)ulPm)) > AWTO_MON_CACHE_STEP)
    {
        s_usMonCachePm = (WORD)ulPm;
        s_ucMonCacheNew = 1;
        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_CACHE, s_ulMonCacheV);
    }
}

void AwtoMonSample(void)
{
    BYTE ucI;
    BYTE ucBeat;
    WORD usTrim;
    WORD usLoop;
    WORD usGap = 0;
    DWORD ulUp;
    BYTE ucLog;

    if(g_stAwtoMon.ucMagic0 != 'M')
    {
        for(ucI = 0; ucI < sizeof(StAwtoMon); ucI++)
        {
            ((BYTE __xdata *)&g_stAwtoMon)[ucI] = 0;
        }
        g_stAwtoMon.ucMagic0 = 'M';
        g_stAwtoMon.ucMagic1 = 'N';
        g_stAwtoMon.ucVersion = 3;
    }
    g_stAwtoMon.ucOn = (AWTO_SET(MONITOR) != 0) ? 1 : 0;
    if(g_stAwtoMon.ucOn == 0)
    {
        s_ucMonBeat = 0;                        // switched on again: the first sample is a heartbeat
        s_ucMonAdcOk = 0;
        return;
    }
    g_stAwtoMon.pucAdc[0] = PCB_ADKEY1();
    g_stAwtoMon.pucAdc[1] = PCB_ADKEY2();
    g_stAwtoMon.pucAdc[2] = MCU_FF0B_ADC_A2_CONVERT_RESULT;
    g_stAwtoMon.pucAdc[3] = MCU_FF0C_ADC_A3_CONVERT_RESULT;
    usTrim = ((WORD)(ScalerGetByte(AWTO_R_EMB_BGRES) & AWTO_F_EMB_BGRES_TRIM_CNT_H) << 4) | ScalerGetByte(AWTO_R_OSC_TRIM_CNT);
    g_stAwtoMon.ucTrimHi = (BYTE)(usTrim >> 8);
    g_stAwtoMon.ucTrimLo = (BYTE)usTrim;
    usLoop = isr_g_stAwtoDiag.usLoopRate;
    g_stAwtoMon.ucLoopHi = (BYTE)(usLoop >> 8);
    g_stAwtoMon.ucLoopLo = (BYTE)usLoop;
    g_stAwtoMon.ucMaxPoke = isr_g_stAwtoWdt.ucMaxPoke;
    g_stAwtoMon.ucPokeSite = g_ucAwtoPokeSite;
    for(ucI = 0; ucI < AWTO_STALL_N; ucI++)
    {
        WORD usG = (WORD)(((DWORD)g_stAwtoStall.usGap[ucI] * AWTO_STALL_UNIT_NS) / 100000UL);

        usGap = (usG > usGap) ? usG : usGap;
    }
    g_stAwtoMon.ucStack = g_ucAwtoStackHigh;
    g_stAwtoMon.ucBoot = AwtoBootReason();
    ulUp = AwtoMs() / 1000;
    g_stAwtoMon.pucUp[0] = (BYTE)(ulUp >> 16);
    g_stAwtoMon.pucUp[1] = (BYTE)(ulUp >> 8);
    g_stAwtoMon.pucUp[2] = (BYTE)ulUp;
    g_stAwtoMon.ucBeat++;
    ucBeat = (s_ucMonBeat == 0) ? 1 : 0;
    s_ucMonBeat = (s_ucMonBeat + 1 >= AWTO_MON_BEAT_K) ? 0 : s_ucMonBeat + 1;
    if((SysPowerGetPowerStatus() == _POWER_STATUS_SAVING) && (g_stAwtoGpio.ucOpen != 0))
    {
        return;                                 // a sync row redraws the open console: no OSD drawing in power saving
    }
    ucLog = 0;
    for(ucI = 0; ucI < 4; ucI++)                // ADC: a row per channel that moved, never in the heartbeat (Dan 2026-11-27)
    {
        if(s_ucMonAdcOk == 0)
        {
            s_pucMonAdc[ucI] = g_stAwtoMon.pucAdc[ucI];     // first sample: the reference level, no row
        }
        else if(AwtoMonMoved(g_stAwtoMon.pucAdc[ucI], s_pucMonAdc[ucI], AWTO_MON_ADC_STEP) != 0)
        {
            AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_ADC, ((DWORD)ucI << 16) | ((WORD)s_pucMonAdc[ucI] << 8) | g_stAwtoMon.pucAdc[ucI]);
            s_pucMonAdc[ucI] = g_stAwtoMon.pucAdc[ucI];
            ucLog++;
        }
    }
    s_ucMonAdcOk = 1;
    if((ucBeat != 0) || (g_stAwtoMon.ucMaxPoke != s_ucMonPoke) || ((usGap / AWTO_MON_GAP_STEP) >= (WORD)s_ucMonGap + 1))
    {
        s_ucMonPoke = g_stAwtoMon.ucMaxPoke;
        s_ucMonGap = ((usGap / AWTO_MON_GAP_STEP) > 255) ? 255 : (BYTE)(usGap / AWTO_MON_GAP_STEP);
        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_LOOP, ((DWORD)usLoop << 16) | usGap);
        ucLog++;
    }
#if(AWTO_LOOP_PACING > 0)
    if(ucBeat != 0)
    {
        WORD usW = (g_stAwtoHead.usWorstQ4 > 0xFFF) ? 0xFFF : g_stAwtoHead.usWorstQ4;
        WORD usP = (g_stAwtoHead.usPasses > 0xFFF) ? 0xFFF : g_stAwtoHead.usPasses;

        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_HEAD, ((DWORD)((1005 - g_stAwtoHead.usSleepPm) / 10) << 24) | ((DWORD)usW << 12) | usP);
        ucLog++;
    }
#endif
    if((ucBeat != 0) && (s_ucMonCacheOk == 2) && (s_ucMonCacheNew == 0))     // #422: the cache miss rate rides the heartbeat
    {
        s_usMonCachePm = (WORD)s_ulMonCacheV;
        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_CACHE, s_ulMonCacheV);
        ucLog++;
    }
    if((ucBeat != 0) || (g_stAwtoMon.ucStack != s_ucMonStack))
    {
        s_ucMonStack = g_stAwtoMon.ucStack;
        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_UP, (ulUp << 8) | g_stAwtoMon.ucStack);
        ucLog++;
    }
    // IOSC trim last: the heartbeat reads loop, busy, uptime, then trim (#416, gen_awto_sync.py MON_BEAT)
    if((ucBeat != 0) || ((usTrim > s_usMonTrim) ? ((usTrim - s_usMonTrim) >= AWTO_MON_TRIM_STEP) : ((s_usMonTrim - usTrim) >= AWTO_MON_TRIM_STEP)))
    {
        s_usMonTrim = usTrim;
        AwtoSyncPush(AWTO_SYNC_EV_MON, AWTO_MON_EV_TRIM, usTrim);
        ucLog++;
    }
    AWTO_MON_FLASH_CHECK(ucBeat);
    g_stAwtoMon.ucRows = (g_stAwtoMon.ucRows > 255 - ucLog) ? 255 : g_stAwtoMon.ucRows + ucLog;
}
#endif
