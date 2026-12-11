#include "ScalerFunctionInclude.h"

// Exact input frequencies (#34, #26). Layout: RL6449_Project.h StAwtoFreq.
// Called after each M-domain count (line-buffer fine-tune / frame-buffer path); host twin: scripts/rtd_proto.py exact_timing.
__xdata StAwtoFreq g_stAwtoFreq;
__xdata BYTE g_ucAwtoFreqArm;                   // #460: 1 = our input region count runs in P30_40 (AwtoFreqPoll)
__xdata WORD g_usAwtoFreqLast;                  // usT2Isr at the last AwtoFreqPoll
__xdata DWORD g_ulAwtoFreqNow;                  // the last count AwtoFreqPoll read (debug link), 0 = none

static void AwtoFreqCalc(void)                  // g_stAwtoFreq.ulCount set: the rest from it
{
    DWORD ulPix;
    DWORD ulMeas = AWTO_XTAL_HZ;
    BYTE ucDiv;

    g_stAwtoFreq.ucValid = 0;
    g_stAwtoFreq.usIHTotal = g_stMDomainInputData.usHTotal;
    g_stAwtoFreq.usIVTotal = g_stMDomainInputData.usVTotal;
    g_stAwtoFreq.usIHWidth = g_stMDomainInputData.usHWidth;
    g_stAwtoFreq.usIVHeight = g_stMDomainInputData.usVHeight;
    g_stAwtoFreq.ucExtraLines = 0;
    if(ScalerGetBit(P0_23_SCALE_DOWN_CTRL_M1, _BIT0) == _BIT0)      // as ScalerDPLLFineTuneFrameSyncLineBuffer
    {
        g_stAwtoFreq.ucExtraLines = 1;
#if(_FORMAT_CONVERSION_SUPPORT == _ON)
        if(ScalerFmtCnvFtoPGetStatus() == _TRUE)
        {
            g_stAwtoFreq.ucExtraLines = 2;
        }
#endif
    }
    if((GET_M2PLL_POWER_STATUS() == _TRUE) && (_MEASURE_USE_M2PLL_CLK == _TRUE))      // _MEASURE_CLK, in Hz
    {
        ucDiv = _MEASURE_CLK_DIV;
        if(ucDiv == 0)
        {
            return;
        }
        ulMeas = AWTO_XTAL_HZ / (_M2PLL_PLL_N * _M2PLL_PLL_O) * _M2PLL_PLL_M / ucDiv;
    }
    g_stAwtoFreq.ulMeasHz = ulMeas;
    if((g_stAwtoFreq.ulCount == 0) || (g_stAwtoFreq.usIHTotal == 0) || (g_stAwtoFreq.usIVTotal == 0) || (g_stAwtoFreq.usIVHeight == 0))
    {
        return;
    }
    ulPix = (DWORD)g_stAwtoFreq.usIHTotal * (g_stAwtoFreq.usIVHeight - 1 + g_stAwtoFreq.ucExtraLines) + g_stAwtoFreq.usIHWidth;
    g_stAwtoFreq.ulPclkHz = GET_DWORD_MUL_DIV(ulMeas, ulPix, g_stAwtoFreq.ulCount);
    g_stAwtoFreq.ulHFreqHz = (g_stAwtoFreq.ulPclkHz + (g_stAwtoFreq.usIHTotal >> 1)) / g_stAwtoFreq.usIHTotal;
    g_stAwtoFreq.ulVFreqmHz = GET_DWORD_MUL_DIV(g_stAwtoFreq.ulPclkHz, 1000, (DWORD)g_stAwtoFreq.usIHTotal * g_stAwtoFreq.usIVTotal);
    g_stAwtoFreq.ucValid = 1;
}

void AwtoFreqUpdate(void)
{
    g_stAwtoFreq.ulCount = g_ulInputActiveRegionBackUp;
    AwtoFreqCalc();
}

// #460: a seamless rate change keeps the totals and stays ACTIVE (no set-up): count the input active region again,
// non-blocking (start here, pop on the next poll), and on a move past one DCLK offset step: new values, log, DCLK re-trim.
// P30_40 is shared: the SDK uses it only inside a set-up / measure call, so between passes it is idle (start bit 0) or ours.
void AwtoFreqPoll(BYTE ucActive)                // ucActive = mode state ACTIVE
{
    BYTE ucCtrl;
    DWORD ulOld;

    g_usAwtoFreqLast = isr_g_stAwtoDiag.usT2Isr;
    ucCtrl = ScalerGetByte(P30_40_I_ACT_MEAS_CTRL);
    if((ucCtrl & AWTO_FREQ_CTRL_MASK) != AWTO_FREQ_CTRL_OURS)
    {
        g_ucAwtoFreqArm = 0;                    // idle, or not our count (a set-up also clears the flag: AwtoFreqInvalidate)
    }
    if((ucActive == 0) || (g_stAwtoFreq.ucValid == 0))
    {
        if(g_ucAwtoFreqArm != 0)
        {
            ScalerSetBit(P30_40_I_ACT_MEAS_CTRL, ~_BIT0, 0x00);     // left ACTIVE: stop ours
            g_ucAwtoFreqArm = 0;
        }
        return;
    }
    if(g_ucAwtoFreqArm != 0)
    {
        g_ucAwtoFreqArm = 0;
        g_ulAwtoFreqNow = ScalerMeasureGetInputRegionCountResult(_NOT_WAIT);
        if(ScalerGetBit(P30_41_I_ACT_MEAS_ERROR_FLG, (_BIT7 | _BIT6)) != 0x00)
        {
            g_ulAwtoFreqNow = 0;                // time-out / overflow: no count this time
        }
        ulOld = g_stAwtoFreq.ulCount;
        if((g_ulAwtoFreqNow != 0) && (ABSDWORD(g_ulAwtoFreqNow, ulOld) > (ulOld >> AWTO_FREQ_MOVE_SHIFT)))
        {
            ulOld = g_stAwtoFreq.ulVFreqmHz;
            g_stAwtoFreq.ulCount = g_ulAwtoFreqNow;
            AwtoFreqCalc();
            AwtoSyncFreqMove(ulOld);
#if(_FRC_SUPPORT == _ON)
            AwtoTrimRearm();
#endif
        }
    }
    else if((ucCtrl & _BIT0) != 0x00)
    {
        return;                                 // a count that is not ours runs: leave it
    }
    ScalerMeasureSetInputRegionCount(_ACTIVE_REGION_TYPE);
    g_ucAwtoFreqArm = 1;
}
