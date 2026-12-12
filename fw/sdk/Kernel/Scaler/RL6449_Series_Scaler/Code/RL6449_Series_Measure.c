/********************************************************************************/
/*   The  Software  is  proprietary,  confidential,  and  valuable to Realtek   */
/*   Semiconductor  Corporation  ("Realtek").  All  rights, including but not   */
/*   limited  to  copyrights,  patents,  trademarks, trade secrets, mask work   */
/*   rights, and other similar rights and interests, are reserved to Realtek.   */
/*   Without  prior  written  consent  from  Realtek,  copying, reproduction,   */
/*   modification,  distribution,  or  otherwise  is strictly prohibited. The   */
/*   Software  shall  be  kept  strictly  in  confidence,  and  shall  not be   */
/*   disclosed to or otherwise accessed by any third party.                     */
/*   c<2003> - <2012>                                                           */
/*   The Software is provided "AS IS" without any warranty of any kind,         */
/*   express, implied, statutory or otherwise.                                  */
/********************************************************************************/

//----------------------------------------------------------------------------------------------------
// ID Code      : RL6449_Series_Measure.c No.0000
// Update Note  :
//----------------------------------------------------------------------------------------------------

#include "ScalerFunctionInclude.h"

//****************************************************************************
// DEFINITIONS / MACROS
//****************************************************************************

//****************************************************************************
// STRUCT / TYPE / ENUM DEFINITTIONS
//****************************************************************************

//****************************************************************************
// CODE TABLES
//****************************************************************************

//****************************************************************************
// VARIABLE DECLARATIONS
//****************************************************************************

//****************************************************************************
// FUNCTION DECLARATIONS
//****************************************************************************
void ScalerMeasureInterfaceInitial(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort *penumSourceSearchPort);
bit ScalerMeasureGetOfflineMeasureResult(StructMeasureSyncData *pstMeasureSyncHV, EnumSourceSearchPort enumSourceSearchPort);
void ScalerMeasureSetOfflineMeasure(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourcePort);

#if(_DIGITAL_PORT_SUPPORT == _ON)
bit ScalerMeasureFinalSetting(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort);
void ScalerMeasureAutoFuncVBoundInitial(WORD usVBoundStart, WORD usVBoundEnd);
bit ScalerMeasureGetAutoResult(StructAutoActiveData *pstActiveRegion, bit bWait);
bit ScalerMeasureInputInfo(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort);
void ScalerMeasureSetAuto(EnumMeasureFieldSelect enumFieldSelect);
#endif

void ScalerMeasureUpdateInputTimingPolarity(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort, StructMeasureSyncData *pstMeasureSyncHV);

#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))
WORD ScalerMeasureGetTmdsPageOffset(EnumSourceSearchPort enumSourceSearchPort);
bit ScalerMeasureCheckInterlaceVst(WORD usVstart, WORD usVend);
void ScalerMeasureCheckFirstLineShift(EnumSourceSearchPort enumSourceSearchPort, WORD usFrameHwidth);
#endif

void ScalerMeasureInterlaceInitial(BYTE ucSourceType, EnumSourceSearchPort enumSourceSearchPort);
bit ScalerMeasureInterlaceCheck(BYTE ucSourceType, EnumSourceSearchPort enumSourceSearchPort);

bit ScalerMeasureCheckVsBypass(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort);

//****************************************************************************
// FUNCTION DEFINITIONS
//****************************************************************************
//--------------------------------------------------
// Description  : Initial measure interface
// Input Value  : enumSourceType: source type
//              : enumSourceSearchPort: port type
// Output Value : None
//--------------------------------------------------
void ScalerMeasureInterfaceInitial(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort *penumSourceSearchPort)
{
    enumSourceType = enumSourceType;

    switch(*penumSourceSearchPort)
    {
#if(_VGA_SUPPORT == _ON)
        case _A0_INPUT_PORT:

            // Special case for small DVS width
            if(ScalerGetDataPortBit(P0_5C_SYNC_PROC_PORT_ADDR, _P0_5D_PT_05_CLAMP_CTRL1, (_BIT7 | _BIT6)) == (_BIT7 | _BIT6))
            {
                if(ScalerSyncProcGetDeVsyncWidth() >= 4)
                {
                    ScalerSetDataPortBit(P0_5C_SYNC_PROC_PORT_ADDR, _P0_5D_PT_05_CLAMP_CTRL1, ~(_BIT7 | _BIT6), 0x00);
                }
            }

            // Hsync Measure Source from SeHS or DeHS by CR49[6]
            ScalerSetBit(P0_49_SYNC_CTRL, ~_BIT2, _BIT2);

            break;
#endif


#if(_D0_INPUT_PORT_TYPE != _D0_NO_PORT)
        case _D0_INPUT_PORT:

            break;
#endif // End of #if(_D0_INPUT_PORT_TYPE != _D0_NO_PORT)


#if(_D1_INPUT_PORT_TYPE != _D1_NO_PORT)
        case _D1_INPUT_PORT:

            break;
#endif // End of #if(_D1_INPUT_PORT_TYPE != _D1_NO_PORT)


#if(_D2_INPUT_PORT_TYPE != _D2_NO_PORT)
        case _D2_INPUT_PORT:

#if(_D2_TMDS_SUPPORT == _ON)

            // Reset TMDS HS/VS polarity
            ScalerSetBit(P71_AF_TMDS_WDC, ~(_BIT3 | _BIT2), 0x00);

#endif // End of #if(_D2_TMDS_SUPPORT == _ON)

            break;
#endif // End of #if(_D2_INPUT_PORT_TYPE != _D2_NO_PORT)


#if(_D3_INPUT_PORT_TYPE != _D3_NO_PORT)
        case _D3_INPUT_PORT:

#if(_D3_TMDS_SUPPORT == _ON)

            // Reset TMDS HS/VS polarity
            ScalerSetBit(P72_AF_TMDS_WDC, ~(_BIT3 | _BIT2), 0x00);

#endif // End of #if(_D3_TMDS_SUPPORT == _ON)

            break;
#endif // End of #if(_D3_INPUT_PORT_TYPE != _D3_NO_PORT)

        default:
            break;
    }
}

//--------------------------------------------------
// Description  : Pop Up Sync Processor Measure Result
// Input Value  : stMeasureSyncHV --> measure result
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
bit ScalerMeasureGetOfflineMeasureResult(StructMeasureSyncData *pstMeasureSyncHV, EnumSourceSearchPort enumSourceSearchPort)
{
    enumSourceSearchPort = enumSourceSearchPort;

    if(ScalerTimerPollingFlagProc(_MEASURE_TIMEOUT, P30_02_MEAS_CTL1, _BIT7, 0x00) == _FALSE)
    {
        return _FALSE;
    }

#if(_FREESYNC_SUPPORT == _ON)
    if(GET_FREESYNC_ENABLED() == _TRUE)
    {
        // Check measure result status
        if(ScalerGetBit(P30_03_MEAS_ERROR_FLG0, (_BIT7 | _BIT6 | _BIT4)) != 0x00)
        {
            return _FALSE;
        }
    }
    else
#endif
    {
        // Check measure result status
        if(ScalerGetBit(P30_03_MEAS_ERROR_FLG0, (_BIT7 | _BIT6 | _BIT5 | _BIT4)) != 0x00)
        {
            return _FALSE;
        }
    }

    // Pop up measurement result
    ScalerSetBit(P30_02_MEAS_CTL1, ~_BIT6, _BIT6);

    // Polarity
    pstMeasureSyncHV->b1HSP = (bit)ScalerGetBit(P30_04_MEAS_ERROR_FLG1, _BIT6);
    pstMeasureSyncHV->b1VSP = (bit)ScalerGetBit(P30_04_MEAS_ERROR_FLG1, _BIT7);

#if(_DP_FREESYNC_SUPPORT == _ON)
    // DP Freesync case, HSync Period, HSync Pulse Width and VSync Period use DP measure
    if(GET_DP_FREESYNC_ENABLED() == _TRUE)
    {
        // HSync Period
        pstMeasureSyncHV->usHSPeriod = ((DWORD)ScalerFreeSyncDpGetHSPeriod(enumSourceSearchPort) * _MEASURE_CLK / 1000000);

        // HSync Pulse Width
        pstMeasureSyncHV->usHSWidth = ScalerFreeSyncDpGetHSW(enumSourceSearchPort);

        // VSync Period
        pstMeasureSyncHV->usVSPeriod = ScalerFreeSyncDpGetVSPeriod(enumSourceSearchPort);
    }
    else
#endif
    {
        // HSync Period
        pstMeasureSyncHV->usHSPeriod = ((((WORD)ScalerGetByte(P30_05_MEAS_HS_PERIOD_A_M) & 0x1F) << 8) | (ScalerGetByte(P30_06_MEAS_HS_PERIOD_A_L))) + 1;

        // HSync Pulse Width
        pstMeasureSyncHV->usHSWidth = ((((WORD)ScalerGetByte(P30_0A_MEAS_HS_PULSE_A_M) & 0x1F) << 8) | (ScalerGetByte(P30_0B_MEAS_HS_PULSE_A_L))) + 1;

        // VSync Period
        pstMeasureSyncHV->usVSPeriod = ((((WORD)ScalerGetByte(P30_08_MEAS_VS_PERIOD_A_M) & 0x3F) << 8) | (ScalerGetByte(P30_09_MEAS_VS_PERIOD_A_L))) + 1;
    }

    // VSync Pulse Width
    pstMeasureSyncHV->usVSWidth = ((((WORD)ScalerGetByte(P30_0C_MEAS_VS_PULSE_A_M) & 0x3F) << 8) | (ScalerGetByte(P30_0D_MEAS_VS_PULSE_A_L))) + 1;

    // H total
    pstMeasureSyncHV->usHTotal = ((((WORD)ScalerGetByte(P30_0E_MEAS_HS_PERIOD_D_M) & 0x1F) << 8) | (ScalerGetByte(P30_0F_MEAS_HS_PERIOD_D_L))) + 1;

    // V Height
    pstMeasureSyncHV->usVHeight = ((((WORD)ScalerGetByte(P30_11_MEAS_VS_PERIOD_D_M) & 0x3F) << 8) | (ScalerGetByte(P30_12_MEAS_VS_PERIOD_D_L))) + 1;

    // H Width
    pstMeasureSyncHV->usHWidth = ((((WORD)ScalerGetByte(P30_13_MEAS_HS_PULSE_D_M) & 0x1F) << 8) | (ScalerGetByte(P30_14_MEAS_HS_PULSE_D_L))) + 1;

    // Resume original clock when clock divider enabled
    if(ScalerGetBit(P30_00_SYNC_SELECT, _BIT7) == _BIT7)
    {
        pstMeasureSyncHV->usHTotal = (pstMeasureSyncHV->usHTotal << 1);
        pstMeasureSyncHV->usHWidth = (pstMeasureSyncHV->usHWidth << 1);
    }

    return _TRUE;
}
//--------------------------------------------------
// Description  : Set for Sync Processor Measure Input HV
// Input Value  : enumMeasureType --> Measure type
// Output Value : None
//--------------------------------------------------
void ScalerMeasureSetOfflineMeasure(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourcePort)
{
    enumSourceType = enumSourceType;

    // Reset off-line measure clock divider
    ScalerSetBit(P30_00_SYNC_SELECT, ~_BIT7, 0x00);

    // Power up off-line measure; Measure Time Clock = 16384 Xtal; VS Measure Invert Disable; Disable HS/DEN swap
    ScalerSetBit(P30_01_MEAS_CTL0, ~(_BIT7 | _BIT6 | _BIT4 | _BIT3 | _BIT0), (_BIT7 | _BIT6));

    // Disable off-line measure
    ScalerSetBit(P30_02_MEAS_CTL1, ~(_BIT5 | _BIT0), 0x00);

    if(enumSourcePort == _A0_INPUT_PORT)
    {
        // Set off line measure source; Disable clock divider
        ScalerSetBit(P30_00_SYNC_SELECT, ~(_BIT7 | _BIT3 | _BIT2 | _BIT1 | _BIT0), (_BIT3 | _BIT1 | _BIT0));
    }
    else
    {
        switch(enumSourcePort)
        {
#if(_D0_INPUT_PORT_TYPE != _D0_NO_PORT)

            case _D0_INPUT_PORT:
                ScalerSetBit(P30_00_SYNC_SELECT, ~(_BIT3 | _BIT2 | _BIT1 | _BIT0), 0x00);

                break;

#endif // End of #if(_D0_INPUT_PORT_TYPE != _D0_NO_PORT)

#if(_D1_INPUT_PORT_TYPE != _D1_NO_PORT)

            case _D1_INPUT_PORT:
                ScalerSetBit(P30_00_SYNC_SELECT, ~(_BIT3 | _BIT2 | _BIT1 | _BIT0), _BIT0);

                break;

#endif // End of #if(_D1_INPUT_PORT_TYPE != _D1_NO_PORT)

#if(_D2_INPUT_PORT_TYPE != _D2_NO_PORT)

            case _D2_INPUT_PORT:
                ScalerSetBit(P30_00_SYNC_SELECT, ~(_BIT3 | _BIT2 | _BIT1 | _BIT0), _BIT1);
                ScalerSetBit(P31_31_YUV420_TO_422_CTL, ~_BIT1, 0x00);

                break;

#endif // End of #if(_D2_INPUT_PORT_TYPE != _D2_NO_PORT)

#if(_D3_INPUT_PORT_TYPE != _D3_NO_PORT)

            case _D3_INPUT_PORT:
                ScalerSetBit(P30_00_SYNC_SELECT, ~(_BIT3 | _BIT2 | _BIT1 | _BIT0), (_BIT1 | _BIT0));
                ScalerSetBit(P31_31_YUV420_TO_422_CTL, ~_BIT1, _BIT1);

                break;

#endif

            default:

                break;
        }

        // Set input clock divider if clock > limit
        if(GET_INPUT_PIXEL_CLK() > _DATA_PATH_SPEED_LIMIT)
        {
            ScalerSetBit(P30_00_SYNC_SELECT, ~_BIT7, _BIT7);
        }
    }

    // Measure reset: wait only while a measurement is still running (meas_one_frame_finished, bound = the SDK's fixed delay, #436)
    ScalerTimerPollingFlagProc(_MEASURE_RESET_TIME, P30_02_MEAS_CTL1, _BIT7, 0x00);

    // Enable off-line measure
    ScalerSetBit(P30_02_MEAS_CTL1, ~(_BIT5 | _BIT0), (_BIT5 | _BIT0));
}

#if(_DIGITAL_PORT_SUPPORT == _ON)
//--------------------------------------------------
// Description  : Initial measure block
// Input Value  : enumSourceType: source type
//              : enumSourceSearchPort: port type
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
bit ScalerMeasureFinalSetting(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
    enumSourceType = enumSourceType;
    enumSourceSearchPort = enumSourceSearchPort;

    // Check timing validity
    if((GET_INPUT_TIMING_HWIDTH() >= GET_INPUT_TIMING_HTOTAL()) ||
       (GET_INPUT_TIMING_VHEIGHT() >= GET_INPUT_TIMING_VTOTAL()))
    {
        return _FALSE;
    }

#if((_MEASURE_ADJUSTED_IHF_SUPPORT == _ON) || (_MEASURE_ADJUSTED_IVF_SUPPORT == _ON))
    // Update active region count
    ScalerMeasureUpdateActiveRegion();
#endif

    return _TRUE;
}
//--------------------------------------------------
// Description  : Initial V Boundary for Auto Function Measure
// Input Value  : V Boundary Start/End
// Output Value : None
//--------------------------------------------------
void ScalerMeasureAutoFuncVBoundInitial(WORD usVBoundStart, WORD usVBoundEnd)
{
    // Set V boundary
    ScalerSetBit(P0_7C_AUTO_DUMMY, ~(_BIT3 | _BIT2), (((HIBYTE(usVBoundStart) & 0x10) >> 1) | ((HIBYTE(usVBoundEnd) & 0x10) >> 2)));
    ScalerSetByte(P0_73_V_BOUNDARY_H, (((HIBYTE(usVBoundStart) & 0x0F) << 4) | (HIBYTE(usVBoundEnd) & 0x0F)));
    ScalerSetByte(P0_74_V_BOUNDARY_STA_L, LOBYTE(usVBoundStart));
    ScalerSetByte(P0_75_V_BOUNDARY_END_L, LOBYTE(usVBoundEnd));
}

//--------------------------------------------------
// Description  : Pop Up Auto-Function Result
// Input Value  : stActiveRegion --> measure result
//                bWait --> wait auto-function stop or not
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
bit ScalerMeasureGetAutoResult(StructAutoActiveData *pstActiveRegion, bit bWait)
{
    if((bWait == _WAIT) || (ScalerGetBit(P0_7D_AUTO_ADJ_CTRL1, _BIT6) == 0x00))
    {
        if(ScalerMeasureAutoFuncWaitFinish() == _FALSE)
        {
            return _FALSE;
        }
    }

    pstActiveRegion->usVActiveStart = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT1)) << 11) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0xF0) << 4) | ScalerGetByte(P0_7F_VER_START_L));
    pstActiveRegion->usVActiveEnd = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT0)) << 12) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0x0F) << 8) | ScalerGetByte(P0_80_VER_END_L));
    pstActiveRegion->usHActiveStart = ((((WORD)ScalerGetBit(P0_78_BLU_NOISE_MARGIN, _BIT1)) << 11) | ((WORD)(ScalerGetByte(P0_81_H_START_END_H) & 0xF0) << 4) | ScalerGetByte(P0_82_H_START_L)) + 1;
    pstActiveRegion->usHActiveEnd = ((((WORD)ScalerGetBit(P0_78_BLU_NOISE_MARGIN, _BIT0)) << 12) | ((WORD)(ScalerGetByte(P0_81_H_START_END_H) & 0x0F) << 8) | ScalerGetByte(P0_83_H_END_L)) + 1;

    // Check auto-function measure result
    if(((pstActiveRegion->usVActiveStart == 0x00) &&
        (pstActiveRegion->usVActiveEnd == 0x00)) ||
       (pstActiveRegion->usHActiveStart == 0x00) ||
       (pstActiveRegion->usHActiveEnd == 0x00))
    {
        // No IDEN found.
        return _FALSE;
    }

    return _TRUE;
}
static __xdata BYTE s_ucAwtoSyncInv;             // #436: sync inversion the auto-function ran with
static __xdata StructAutoActiveData s_stAwtoAuto; // #436: first auto-function result, the re-check must match it

#define AWTO_FC_EO_LINES            2   // F-to-P (E/O line) mode: 2 input lines -> 1 line of twice the width

// #436: ScalerMeasureInputInfo's set-up + measure window armed early, in the DP Rx1 scan's FIFO wait (ScalerMeasureAwtoPreArm)
static __xdata BYTE s_ucAwtoPrePort;              // port armed + 1; 0 = none
static __xdata BYTE s_ucAwtoPreType;
static __xdata BYTE s_ucAwtoPreDone;              // the scan found the source (ScalerMeasureAwtoPreReady)
static __xdata WORD s_usAwtoPreT0;                // AwtoMs at the scan's end
static __xdata WORD s_usAwtoPreMs;                // age limit from there
__xdata BYTE g_ucAwtoMeasPre;                     // last InputInfo: AWTO_MEAS_PRE_* (read over the debug link)

static BYTE ScalerMeasureSyncInv(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort);

//--------------------------------------------------
// Description  : #436 InputInfo steps 0 and 1 (set-up, off-line measure, interlace flags, auto-function) armed now; the
//                measure taken within the age limit after ScalerMeasureAwtoPreReady reads them without its 2-IVS window
// Input Value  : enumSourceType, enumSourceSearchPort
// Output Value : None
//--------------------------------------------------
void ScalerMeasureAwtoPreArm(BYTE ucSourceType, BYTE ucPort)
{
    EnumSourceTypeDef enumSourceType = (EnumSourceTypeDef)ucSourceType;
    EnumSourceSearchPort enumSourceSearchPort = (EnumSourceSearchPort)ucPort;

    ScalerMeasureInterfaceInitial(enumSourceType, &enumSourceSearchPort);
    ScalerMeasureInitialSetting(enumSourceType, enumSourceSearchPort);
    ScalerMeasureInterlaceInitial(enumSourceType, enumSourceSearchPort);
    ScalerMeasureSetAuto(_NORMAL_MEASURE);
    s_ucAwtoSyncInv = ScalerMeasureSyncInv(enumSourceType, enumSourceSearchPort);

    s_ucAwtoPreType = enumSourceType;
    s_ucAwtoPrePort = enumSourceSearchPort + 1;
    s_ucAwtoPreDone = _FALSE;
}

void ScalerMeasureAwtoPreDrop(void)
{
    s_ucAwtoPrePort = 0;
}

void ScalerMeasureAwtoPreReady(WORD usAgeMs)        // the scan found the source: the armed set-up stands for usAgeMs
{
    s_usAwtoPreT0 = (WORD)AwtoMs();
    s_usAwtoPreMs = usAgeMs;
    s_ucAwtoPreDone = _TRUE;
}

//--------------------------------------------------
// Description  : Take the early-armed set-up for this measure (always consumed)
// Input Value  : enumSourceType, enumSourceSearchPort
// Output Value : _TRUE = armed for this source, found, within the age limit, auto-function finished (now_af = 0)
//--------------------------------------------------
static bit ScalerMeasureAwtoPreTake(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
    BYTE ucPort = s_ucAwtoPrePort;

    s_ucAwtoPrePort = 0;
    if(ucPort == 0)
    {
        g_ucAwtoMeasPre = AWTO_MEAS_PRE_NONE;
        return _FALSE;
    }
    if((ucPort != (BYTE)(enumSourceSearchPort + 1)) || (s_ucAwtoPreType != (BYTE)enumSourceType) || (s_ucAwtoPreDone == _FALSE) ||
       ((WORD)((WORD)AwtoMs() - s_usAwtoPreT0) > s_usAwtoPreMs))
    {
        g_ucAwtoMeasPre = AWTO_MEAS_PRE_STALE;
        return _FALSE;
    }
    g_ucAwtoMeasPre = AWTO_MEAS_PRE_USED;
    if(ScalerGetBit(P0_7D_AUTO_ADJ_CTRL1, _BIT0) != 0x00)
    {
        // armed >= the FIFO's 2 frames ago; the auto-function may need its 3rd IVS (SDK ScalerMeasureAutoFuncWaitFinish: 1 + 2)
        g_ucAwtoMeasPre = AWTO_MEAS_PRE_WAITED;
        if(ScalerTimerPollingFlagProc(AWTO_DP_ONE_FRAME() * 5 / 4, P0_7D_AUTO_ADJ_CTRL1, _BIT0, 0x00) == _FALSE)
        {
            g_ucAwtoMeasPre = AWTO_MEAS_PRE_BUSY;
            return _FALSE;
        }
    }
    return _TRUE;
}

//--------------------------------------------------
// Description  : Auto-function result consistent with the saved first one (#436). F-to-P on (regdb 0x3106 b7, turned on
//                by FmtCnvFinalSetting after the first run): same H start, width x2, height / 2 (V start moves with the
//                VS delay, not compared); off: all four equal
// Input Value  : None
// Output Value : _TRUE = consistent
//--------------------------------------------------
static bit ScalerMeasureAutoSame(void)
{
    WORD usW0 = s_stAwtoAuto.usHActiveEnd - s_stAwtoAuto.usHActiveStart + 1;
    WORD usH0 = s_stAwtoAuto.usVActiveEnd - s_stAwtoAuto.usVActiveStart + 1;
    WORD usW1 = g_stActiveRegion.usHActiveEnd - g_stActiveRegion.usHActiveStart + 1;
    WORD usH1 = g_stActiveRegion.usVActiveEnd - g_stActiveRegion.usVActiveStart + 1;

    if(g_stActiveRegion.usHActiveStart != s_stAwtoAuto.usHActiveStart)
    {
        return _FALSE;
    }
    if(ScalerGetBit(P31_06_FC_EO_LINE_CTRL, _BIT7) == _BIT7)
    {
        return ((usW1 == (usW0 * AWTO_FC_EO_LINES)) && ((usH1 * AWTO_FC_EO_LINES) == usH0));
    }
    return ((usW1 == usW0) && (g_stActiveRegion.usVActiveStart == s_stAwtoAuto.usVActiveStart) && (usH1 == usH0));
}

//--------------------------------------------------
// Description  : Sync inversion seen by the auto-function: VGIP HS / VS invert (P0_11) and, TMDS, the MAC invert (P71_AF)
// Input Value  : enumSourceType, enumSourceSearchPort
// Output Value : invert bits, compared before / after the polarity update (#436)
//--------------------------------------------------
static BYTE ScalerMeasureSyncInv(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
    BYTE ucInv = ScalerGetBit(P0_11_M1_VGIP_SIGINV, (_BIT3 | _BIT2));

    enumSourceType = enumSourceType;
    enumSourceSearchPort = enumSourceSearchPort;
#if((_HDMI_SUPPORT == _ON) || (_DVI_SUPPORT == _ON))
    if((enumSourceType == _SOURCE_HDMI) || (enumSourceType == _SOURCE_DVI))
    {
        ucInv |= (ScalerGetBitVar((ScalerMeasureGetTmdsPageOffset(enumSourceSearchPort) + P71_AF_TMDS_WDC), (_BIT3 | _BIT2)) << 2);
    }
#endif
    return ucInv;
}

//--------------------------------------------------
// Description  : Measure Input Timing
// Input Value  : ucSourceType --> Input source type
// Output Value : _TURE => All Required Timing Info is done
//--------------------------------------------------
bit ScalerMeasureInputInfo(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
#if(_AIO_MODERN_STANDBY_SUPPORT == _ON)
    StructAutoActiveData stBackupActiveRegion;
    StructMeasureSyncData stBackupMeasureSyncHV;
    StructTimingInfo stBackupInputTimingData;

    stBackupActiveRegion = g_stActiveRegion;
    stBackupMeasureSyncHV = g_stMeasureSyncHV;
    stBackupInputTimingData = g_stInputTimingData;
#endif

    // awto #436: steps 0 and 1 armed in the DP scan's FIFO wait and finished: no set-up, no window
    bit bAwtoPre = ScalerMeasureAwtoPreTake(enumSourceType, enumSourceSearchPort);

    //===========================================================================================
    // 0. Initialization
    //===========================================================================================

    if(bAwtoPre == _FALSE)
    {
        // Initial the inteface to be measured
        ScalerMeasureInterfaceInitial(enumSourceType, &enumSourceSearchPort);

        // Initial measure & auto-function
        ScalerMeasureInitialSetting(enumSourceType, enumSourceSearchPort);

        // Initial Interlace Check Block
        ScalerMeasureInterlaceInitial(enumSourceType, enumSourceSearchPort);
    }

#if(_URGENT_EVENT_CHECK_MODE == _ON)
    if((ScalerSyncCheckUrgentEvent() == _TRUE))
    {
        return _FALSE;
    }
#endif

#if(_AIO_MODERN_STANDBY_SUPPORT == _ON)
    if(GET_AIO_MODERN_STANDBY_MODE() == _TRUE)
    {
        g_stActiveRegion = g_stSingleActiveRegion;
        g_stMeasureSyncHV = g_stSingleMeasureSyncHV;
        g_stInputTimingData = g_stSingleInputTimingData;
    }
    else
#endif
    {
        //===========================================================================================
        // 1. Start measure block & pop-out result
        //===========================================================================================

        // awto #436: off-line measure (armed in ScalerMeasureInitialSetting), auto-function and the interlace toggle flags
        // (cleared in ScalerMeasureInterlaceInitial) share one window: 2 raw IVS, then all three are read
        if(bAwtoPre == _FALSE)
        {
            ScalerMeasureSetAuto(_NORMAL_MEASURE);
            s_ucAwtoSyncInv = ScalerMeasureSyncInv(enumSourceType, enumSourceSearchPort);

            if((ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
               (ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE))
            {
                DebugMessageMeasure("Digital off-line measure fail", 0x00);
                return _FALSE;
            }
        }

        if(ScalerMeasureGetOfflineMeasureResult(&g_stMeasureSyncHV, enumSourceSearchPort) == _FALSE)
        {
            DebugMessageMeasure("Digital off-line measure fail", 0x00);
            return _FALSE;
        }

        //===========================================================================================
        // 2. Check VGIP HS/VS polarity
        //===========================================================================================

        // Update input timing polarity
        ScalerMeasureUpdateInputTimingPolarity(enumSourceType, enumSourceSearchPort, &g_stMeasureSyncHV);

        // Modify VGIP sync polarity
        ScalerVgipModifyPolarity(enumSourceType);

        // Update input timing __data from variable "g_stMeasureSyncHV"
        ScalerMeasureUpdateInputTimingData(&g_stMeasureSyncHV, &g_stActiveRegion);

        //===========================================================================================
        // 3. Start auto-function
        //===========================================================================================

        // Ran in the window above; again (2 latched IVS) only if the measured polarity changed the sync inversion it saw
        if(ScalerMeasureSyncInv(enumSourceType, enumSourceSearchPort) != s_ucAwtoSyncInv)
        {
            ScalerMeasureSetAuto(_NORMAL_MEASURE);

            if((ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
               (ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE))
            {
                DebugMessageMeasure("Digital auto-function fail", 0x00);
                return _FALSE;
            }
        }

#if(_URGENT_EVENT_CHECK_MODE == _ON)
        if((ScalerSyncCheckUrgentEvent() == _TRUE))
        {
            return _FALSE;
        }
#endif

        if(ScalerMeasureGetAutoResult(&g_stActiveRegion, _NOT_WAIT) == _FALSE)
        {
            DebugMessageMeasure("Digital auto-function fail", 0x00);
            return _FALSE;
        }
        s_stAwtoAuto = g_stActiveRegion;

#if(_URGENT_EVENT_CHECK_MODE == _ON)
        if((ScalerSyncCheckUrgentEvent() == _TRUE))
        {
            return _FALSE;
        }
#endif

        // Update input timing __data
        ScalerMeasureUpdateInputTimingData(&g_stMeasureSyncHV, &g_stActiveRegion);

        //===========================================================================================
        // 4. Detect interlace format
        //===========================================================================================

        // Check interlace by flag
        if(ScalerMeasureInterlaceCheck(enumSourceType, enumSourceSearchPort) == _TRUE)
        {
            DebugMessageMeasure("Interlace: detect by flag", 0x00);
            g_stInputTimingData.b1Interlace = _TRUE;

#if(_DISPLAY_ROTATION_SUPPORT == _ON)
            // Update video field
            if(ScalerGetBit(P0_32_SCALE_CONTROL_REG, _BIT6) == _BIT6)
            {
                g_stInputTimingData.b1VideoField = _TRUE;
            }
#endif
        }

        // Update input timing __data
        ScalerMeasureUpdateInputTimingData(&g_stMeasureSyncHV, &g_stActiveRegion);

        //===========================================================================================
        // 5. Double-check current timing
        //===========================================================================================
        // Check digital measure result
        if(abs(GET_SYNC_V_HEIGHT() - GET_INPUT_TIMING_VHEIGHT()) > 2)
        {
            DebugMessageMeasure("Digital check V height fail", 0x00);
            return _FALSE;
        }

        if(abs(GET_SYNC_H_WIDTH() - GET_INPUT_TIMING_HWIDTH()) > 2)
        {
#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))
            if((enumSourceType == _SOURCE_DVI) || (enumSourceType == _SOURCE_HDMI))
            {
                // Check first line width for DVI/HDMI
                ScalerMeasureCheckFirstLineShift(enumSourceSearchPort, GET_SYNC_H_WIDTH());
            }
#endif

            DebugMessageMeasure("Digital check H width fail", 0x00);
            return _FALSE;
        }

        //===========================================================================================
        // 6. Measure final settings
        //===========================================================================================

#if(_HDMI_2_0_SUPPORT == _ON)
        // Check color space for 420
        ScalerFmtCnv420To422FinalSetting();
#endif

#if(_URGENT_EVENT_CHECK_MODE == _ON)
        if((ScalerSyncCheckUrgentEvent() == _TRUE))
        {
            return _FALSE;
        }
#endif

#if(_AIO_MODERN_STANDBY_SUPPORT == _ON)
        g_stSingleActiveRegion = g_stActiveRegion;
        g_stSingleMeasureSyncHV = g_stMeasureSyncHV;
        g_stSingleInputTimingData = g_stInputTimingData;
#endif
    }

    // Decide I-domain path setting in format conversion
    if(ScalerFmtCnvGetHalfDataPathEvenOddModeStatus() == _FALSE)
    {
        // awto #436: the auto-function re-check runs in the F-to-P settle window (2 IVS) of ScalerFmtCnvFinalSetting
        ScalerMeasureSetAuto(_NORMAL_MEASURE);

        // Final format conversion setting
        ScalerFmtCnvFinalSetting();

        // Check VS bypass
        if(ScalerMeasureCheckVsBypass(enumSourceType, enumSourceSearchPort) == _TRUE)
        {
            ScalerVgipVsBypassEnable(_ENABLE);
        }
    }

#if(_AIO_MODERN_STANDBY_SUPPORT == _ON)
    if(GET_AIO_MODERN_STANDBY_MODE() == _TRUE)
    {
        g_stActiveRegion = stBackupActiveRegion;
        g_stMeasureSyncHV = stBackupMeasureSyncHV;
        g_stInputTimingData = stBackupInputTimingData;
    }
    else
#endif
    {
        // Double-check auto-function: the F-to-P window's result stands if it matches the first one, else a clean
        // 2-IVS run (a frame measured while F-to-P switched may differ, #436)
        if((ScalerFmtCnvGetHalfDataPathEvenOddModeStatus() != _FALSE) ||
           (ScalerMeasureGetAutoResult(&g_stActiveRegion, _NOT_WAIT) == _FALSE) ||
           (ScalerMeasureAutoSame() == _FALSE))
        {
            ScalerMeasureSetAuto(_NORMAL_MEASURE);

            if((ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
               (ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
               (ScalerMeasureGetAutoResult(&g_stActiveRegion, _NOT_WAIT) == _FALSE))
            {
                DebugMessageMeasure("Digital format conversion fail", 0x00);
                return _FALSE;
            }
        }
    }

    // Set format conversion background color
    ScalerFmtCnvSetBackgroundColor();

    // Update input timing __data
    ScalerMeasureUpdateInputTimingData(&g_stMeasureSyncHV, &g_stActiveRegion);

    // Perform measure final setting
    if(ScalerMeasureFinalSetting(enumSourceType, enumSourceSearchPort) == _FALSE)
    {
        DebugMessageMeasure("Final setting in measure fail", 0x00);
        return _FALSE;
    }

    return _TRUE;
}
//--------------------------------------------------
// Description  : Initialization for Picture Position <easure by Auto Function Measure
// Input Value  : EnumMeasureFieldSelect --> Measure for Even or Odd Field
// Output Value : None
//--------------------------------------------------
void ScalerMeasureSetAuto(EnumMeasureFieldSelect enumFieldSelect)
{
    // Disable auto-function
    ScalerSetBit(P0_7D_AUTO_ADJ_CTRL1, ~_BIT0, 0x00);

    // Set auto VS delay to 0
    ScalerSetBit(P0_1E_M1_VGIP_HV_DELAY, ~(_BIT5 | _BIT4), 0x00);

    if(enumFieldSelect == _EVEN_FIELD_MEASURE)
    {
        // Field Select to Even, Disable LPF, Disable Accelecration Mode, Vertical Boundary Search 1 pixel, Select B channel
        ScalerSetByte(P0_7A_AUTO_ADJ_CTRL0, 0x80);
    }
    else if(enumFieldSelect == _ODD_FIELD_MEASURE)
    {
        // Field Select to Odd, Disable LPF, Disable Accelecration Mode, Vertical Boundary Search 1 pixel, Select B channel
        ScalerSetByte(P0_7A_AUTO_ADJ_CTRL0, 0xC0);
    }
    else
    {
        // Disable Field Select, Disable LPF, Disable Accelecration Mode, Vertical Boundary Search 1 pixel, Select B channel
        ScalerSetByte(P0_7A_AUTO_ADJ_CTRL0, 0x00);
    }

    // Set HW auto-phase: step = 31
    ScalerSetByte(P0_7B_HW_AUTO_PHASE_CTRL0, 0xF8);

    // Set H boundary
    ScalerMeasureAutoFuncHBoundInitial(0x0002, 0x1FFF);

    // Set V Boundary
    ScalerMeasureAutoFuncVBoundInitial(0x0000, 0x1FFF);

    // Digital Measure Mode, Select Auto Balance, Start Auto Function Measure; Start auto-function measure
    ScalerSetBit(P0_7D_AUTO_ADJ_CTRL1, ~(_BIT7 | _BIT6 | _BIT1 | _BIT0), (_BIT7 | _BIT6 | _BIT0));
}

#endif // End of #if(_DIGITAL_PORT_SUPPORT == _ON)

//--------------------------------------------------
// Description  : Update timing info HS/VS polarity
// Input Value  : ucSourceType --> source type
//                stMeasureSyncHV --> measured timing data
// Output Value : None
//--------------------------------------------------
void ScalerMeasureUpdateInputTimingPolarity(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort, StructMeasureSyncData *pstMeasureSyncHV)
{
    WORD usHdmiPage = 0x0000;
    enumSourceSearchPort = enumSourceSearchPort;
    pstMeasureSyncHV = pstMeasureSyncHV;

    switch(enumSourceType)
    {
#if(_VGA_SUPPORT == _ON)
        case _SOURCE_VGA:

            // Get Raw HSync Polarity by SyncProcessor Auto Run
            if(ScalerGetBit(P0_47_SYNC_SELECT, _BIT6) == _BIT6)
            {
                g_stInputTimingData.b1HSP = (bit)(pstMeasureSyncHV->b1HSP ^
                                                  (((bit)ScalerGetBit(P0_48_SYNC_INVERT, _BIT3) ? _BIT0 : 0x00) ^
                                                   ((bit)ScalerGetBit(P0_50_STABLE_PERIOD_H, _BIT6) ? _BIT0 : 0x00)));
            }
            else
            {
                g_stInputTimingData.b1HSP = (bit)(pstMeasureSyncHV->b1HSP ^ (((bit)ScalerGetBit(P0_48_SYNC_INVERT, _BIT3) ? _BIT0 : 0x00)));
            }

            g_stInputTimingData.b1VSP = (pstMeasureSyncHV->b1VSP ^ (bit)ScalerGetBit(P30_01_MEAS_CTL0, _BIT3));

            break;
#endif

#if(_DP_SUPPORT == _ON)
        case _SOURCE_DP:

            switch(enumSourceSearchPort)
            {
#if(_D0_DP_EXIST == _ON)
                case _D0_INPUT_PORT:

                    // Pop out DP polarity
                    ScalerSetBit(PB6_00_MN_STRM_ATTR_CTRL, ~(_BIT7 | _BIT6 | _BIT5), (_BIT7 | _BIT6 | _BIT5));
                    g_stInputTimingData.b1HSP = (bit)(ScalerGetBit(PB6_0E_MSA_HSW_0, _BIT7) == 0x00);
                    g_stInputTimingData.b1VSP = (bit)(ScalerGetBit(PB6_18_MSA_VSW_0, _BIT7) == 0x00);

                    break;
#endif

#if(_D1_DP_EXIST == _ON)
                case _D1_INPUT_PORT:

                    // Pop out DP polarity
                    ScalerSetBit(PB9_00_MN_STRM_ATTR_CTRL, ~(_BIT7 | _BIT6 | _BIT5), (_BIT7 | _BIT6 | _BIT5));
                    g_stInputTimingData.b1HSP = (bit)(ScalerGetBit(PB9_0E_MSA_HSW_0, _BIT7) == 0x00);
                    g_stInputTimingData.b1VSP = (bit)(ScalerGetBit(PB9_18_MSA_VSW_0, _BIT7) == 0x00);

                    break;
#endif

                default:

                    break;
            }

            break;
#endif

#if((_HDMI_SUPPORT == _ON) || (_DVI_SUPPORT == _ON))
        case _SOURCE_HDMI:
        case _SOURCE_DVI:

            usHdmiPage = ScalerMeasureGetTmdsPageOffset(enumSourceSearchPort);

            if(ScalerGetBitVar((usHdmiPage + P71_A7_TMDS_PWDCTL), _BIT7) == _BIT7)
            {
                if(ScalerGetBitVar((usHdmiPage + P71_A4_TMDS_CTRL), (_BIT4 | _BIT3)) == (_BIT4 | _BIT3))
                {
                    // Read HS/VS polarity from MAC
                    g_stInputTimingData.b1HSP = (ScalerGetBitVar((usHdmiPage + P71_C0_HDCP_CR), _BIT6) == 0x00);
                    g_stInputTimingData.b1VSP = (ScalerGetBitVar((usHdmiPage + P71_C0_HDCP_CR), _BIT5) == 0x00);
                }
                else
                {
                    // Positive HS/VS under DE-only mode
                    g_stInputTimingData.b1HSP = _TRUE;
                    g_stInputTimingData.b1VSP = _TRUE;
                }
            }
            else
            {
                g_stInputTimingData.b1HSP = pstMeasureSyncHV->b1HSP;
                g_stInputTimingData.b1VSP = pstMeasureSyncHV->b1VSP;
            }

            if(pstMeasureSyncHV->b1VSP == _FALSE)
            {
                // Set HDMI VS intert
                ScalerSetBit((usHdmiPage + P71_AF_TMDS_WDC), ~_BIT3, _BIT3);
                pstMeasureSyncHV->b1VSP = _TRUE;
            }

            if(pstMeasureSyncHV->b1HSP == _FALSE)
            {
                // Set HDMI HS intert
                ScalerSetBit((usHdmiPage + P71_AF_TMDS_WDC), ~_BIT2, _BIT2);
                pstMeasureSyncHV->b1HSP = _TRUE;
            }

            break;
#endif
        default:

            break;
    }
}

#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))
//--------------------------------------------------
// Description  : Return HDMI/DVI port page offset
// Input Value  : enumSourceSearchPort
// Output Value : HDMI page offset by port
//--------------------------------------------------
WORD ScalerMeasureGetTmdsPageOffset(EnumSourceSearchPort enumSourceSearchPort)
{
    WORD usHdmiPage = 0x0000;

    switch(enumSourceSearchPort)
    {
#if(_D2_TMDS_SUPPORT == _ON)
        case _D2_INPUT_PORT:
            break;
#endif

#if(_D3_TMDS_SUPPORT == _ON)
        case _D3_INPUT_PORT:
            usHdmiPage = 0x7200 - 0x7100;
            break;
#endif

        default:
            break;
    }

    return usHdmiPage;
}

//--------------------------------------------------
// Description  : Check V start position for interlaced format
// Input Value  : usVstart --> alternative V start
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
bit ScalerMeasureCheckInterlaceVst(WORD usVstart, WORD usVend)
{
    if(usVstart == g_stActiveRegion.usVActiveStart)
    {
        // For 1035i
        if((usVend - usVstart) == (g_stActiveRegion.usVActiveEnd - g_stActiveRegion.usVActiveStart))
        {
            // Toggle Video Compensation field
            ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, (~(ScalerGetByte(P0_32_SCALE_CONTROL_REG)) & _BIT6));
        }
        else if((usVend - usVstart) < 250)
        {
            // For 487i
            ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, (~(ScalerGetByte(P0_32_SCALE_CONTROL_REG)) & _BIT6));
        }
    }
    else if(abs(usVstart - g_stActiveRegion.usVActiveStart) == 0x01)
    {
        StructAutoActiveData stAutoActiveData;
        memset(&stAutoActiveData, 0, sizeof(StructAutoActiveData));

        // Store the smaller Vstart
        if(usVstart < g_stActiveRegion.usVActiveStart)
        {
            --g_stActiveRegion.usVActiveStart;
            --g_stActiveRegion.usVActiveEnd;
        }

        // Enable ODD delay one line
        ScalerSetBit(P0_13_M1_VGIP_ODD_CTRL, ~(_BIT7 | _BIT6), _BIT6);
        ScalerSetBit(P40_13_M2_VGIP_ODD_CTRL, ~(_BIT7 | _BIT6), _BIT6);

        // Toggle Video Compensation field
        ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, (~(ScalerGetByte(P0_32_SCALE_CONTROL_REG)) & _BIT6));

        if((ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
           (ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE) ||
           (ScalerTimerWaitForEvent(_EVENT_IVS) == _FALSE))
        {
            return _FALSE;
        }

        // Pop up auto-function result
        if(ScalerMeasureGetAutoResult(&stAutoActiveData, _NOT_WAIT) == _FALSE)
        {
            return _FALSE;
        }

        // Double-check delay-one-line field polarity
        if(stAutoActiveData.usVActiveStart != g_stActiveRegion.usVActiveStart)
        {
            // Toggle delay-one-line field
            ScalerSetBit(P0_13_M1_VGIP_ODD_CTRL, ~_BIT7, (~(ScalerGetByte(P0_13_M1_VGIP_ODD_CTRL)) & _BIT7));
            ScalerSetBit(P40_13_M2_VGIP_ODD_CTRL, ~_BIT7, (~(ScalerGetByte(P40_13_M2_VGIP_ODD_CTRL)) & _BIT7));
        }
    }

    return _TRUE;
}

//--------------------------------------------------
// Description  : Measure H width for the first line
// Input Value  : usFrameHwidth: H width from measure block
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
void ScalerMeasureCheckFirstLineShift(EnumSourceSearchPort enumSourceSearchPort, WORD usFrameHwidth)
{
    WORD usHdmiPage = ScalerMeasureGetTmdsPageOffset(enumSourceSearchPort);

    // Check under DE-only mode with raw HS/VS
    if((ScalerGetBitVar((usHdmiPage + P71_A7_TMDS_PWDCTL), _BIT7) == _BIT7) &&
       (ScalerGetBitVar((usHdmiPage + P71_A4_TMDS_CTRL), (_BIT4 | _BIT3)) == (_BIT4 | _BIT3)))
    {
        // Stop auto-function
        ScalerSetBit(P0_7D_AUTO_ADJ_CTRL1, ~_BIT0, _BIT0);

        // Set measure boundary to first line
        ScalerMeasureAutoFuncHBoundInitial(0x0002, 0x1FFF);
        ScalerMeasureAutoFuncVBoundInitial((GET_ACTIVE_V_START() + 1), GET_INPUT_TIMING_VTOTAL());

        // Start auto-function measure
        ScalerSetBit(P0_7D_AUTO_ADJ_CTRL1, ~_BIT0, _BIT0);

        if((ScalerTimerWaitForEvent(_EVENT_IVS) == _FAIL) ||
           (ScalerTimerWaitForEvent(_EVENT_IVS) == _FAIL))
        {
            return;
        }

        // Calculate first H width
        PDATA_WORD(0) = ((((WORD)ScalerGetBit(P0_81_H_START_END_H, 0xF0)) << 4) | ScalerGetByte(P0_82_H_START_L)); // H st
        PDATA_WORD(1) = ((((WORD)ScalerGetBit(P0_81_H_START_END_H, 0x0F)) << 8) | ScalerGetByte(P0_83_H_END_L)); // H end
        PDATA_WORD(2) = (PDATA_WORD(1) - PDATA_WORD(0) + 1); // H width

        if(abs(PDATA_WORD(2) - usFrameHwidth) <= 1)
        {
            // First line shift detected; Disable DE-only mode
            ScalerSetBit((usHdmiPage + P71_A7_TMDS_PWDCTL), ~_BIT7, 0x00);
        }
    }
}
#endif // End of #if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))

//--------------------------------------------------
// Description  : Initial Interlace Detection Method
// Input Value  : Source Type
// Output Value : None
//--------------------------------------------------
void ScalerMeasureInterlaceInitial(BYTE ucSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
    enumSourceSearchPort = enumSourceSearchPort;

    // Disable IVS Delay one line; Default field source from interface
    ScalerSetBit(P0_13_M1_VGIP_ODD_CTRL, ~(_BIT7 | _BIT6 | _BIT0), 0x00);
    ScalerSetBit(P40_13_M2_VGIP_ODD_CTRL, ~(_BIT7 | _BIT6 | _BIT0), 0x00);

    // Clear VGIP Interlace Toggle Flag
    ScalerSetBit(P0_1A_M1_IPV_ACT_LEN_H, ~_BIT5, _BIT5);

    switch(ucSourceType)
    {
#if(_VGA_SUPPORT == _ON)
        case _SOURCE_VGA:

            // Clear Interlace toggle flag
            ScalerSetBit(P0_4A_STABLE_HIGH_PERIOD_H, ~(_BIT6 | _BIT4), (_BIT6 | _BIT4));

            break;
#endif

#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))

        case _SOURCE_DVI:
        case _SOURCE_HDMI:

            switch(enumSourceSearchPort)
            {
#if(_D2_TMDS_SUPPORT == _ON)
                case _D2_INPUT_PORT:
                    // Clear Interlace toggle and error flag
                    ScalerSetDataPortBit(P71_C9_HDMI_AP, _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, ~(_BIT6 | _BIT5), (_BIT6 | _BIT5));

                    // Disable IHV delay control; inverted odd signal; odd from IHV delay
                    ScalerSetBit(P71_70_IVHS_CTRL_0, ~(_BIT7 | _BIT2), _BIT2);
                    ScalerSetBit(P71_72_IVHS_CTRL_2, ~(_BIT7 | _BIT6), (_BIT7 | _BIT6));
                    break;
#endif

#if(_D3_TMDS_SUPPORT == _ON)
                case _D3_INPUT_PORT:
                    // Clear Interlace toggle and error flag
                    ScalerSetDataPortBit(P72_C9_HDMI_AP, _P72_CA_PT_50_PORT_PAGE72_HDMI_VCR, ~(_BIT6 | _BIT5), (_BIT6 | _BIT5));

                    // Disable IHV delay control; inverted odd signal; odd from IHV delay
                    ScalerSetBit(P72_70_IVHS_CTRL_0, ~(_BIT7 | _BIT2), _BIT2);
                    ScalerSetBit(P72_72_IVHS_CTRL_2, ~(_BIT7 | _BIT6), (_BIT7 | _BIT6));
                    break;
#endif

#if(_D4_TMDS_SUPPORT == _ON)
                case _D4_INPUT_PORT:
                    // Clear Interlace toggle and error flag
                    ScalerSetDataPortBit(P73_C9_HDMI_AP, _P73_CA_PT_50_PORT_PAGE73_HDMI_VCR, ~(_BIT6 | _BIT5), (_BIT6 | _BIT5));

                    // Disable IHV delay control; inverted odd signal; odd from IHV delay
                    ScalerSetBit(P73_70_IVHS_CTRL_0, ~(_BIT7 | _BIT2), _BIT2);
                    ScalerSetBit(P73_72_IVHS_CTRL_2, ~(_BIT7 | _BIT6), (_BIT7 | _BIT6));
                    break;
#endif

#if(_D5_TMDS_SUPPORT == _ON)
                case _D5_INPUT_PORT:
                    // Clear Interlace toggle and error flag
                    ScalerSetDataPortBit(P74_C9_HDMI_AP, _P74_CA_PT_50_PORT_PAGE74_HDMI_VCR, ~(_BIT6 | _BIT5), (_BIT6 | _BIT5));

                    // Disable IHV delay control; inverted odd signal; odd from IHV delay
                    ScalerSetBit(P74_70_IVHS_CTRL_0, ~(_BIT7 | _BIT2), _BIT2);
                    ScalerSetBit(P74_72_IVHS_CTRL_2, ~(_BIT7 | _BIT6), (_BIT7 | _BIT6));
                    break;
#endif

                default:

                    break;
            }

            break;
#endif

#if(_DP_SUPPORT == _ON)
        case _SOURCE_DP:

            break;
#endif

        default:
            break;
    }
}

//--------------------------------------------------
// Description  : Check Interlace
// Input Value  : Source Type
// Output Value : TRUE => Interlaced Detected
//--------------------------------------------------
bit ScalerMeasureInterlaceCheck(BYTE ucSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))
    WORD usHdmiPage = 0x0000;
    WORD usVstart = 0x0000;
    WORD usVend = 0x0000;
#endif

    enumSourceSearchPort = enumSourceSearchPort;

    switch(ucSourceType)
    {
#if(_VGA_SUPPORT == _ON)
        case _SOURCE_VGA:

            if(ScalerMeasureVgaInterlaceCheck(enumSourceSearchPort) == _TRUE)
            {
                return _TRUE;
            }

            break;
#endif

#if((_DVI_SUPPORT == _ON) || (_HDMI_SUPPORT == _ON))

        case _SOURCE_DVI:
        case _SOURCE_HDMI:

#if(_D4_INPUT_PORT_TYPE == _D4_DUAL_DVI_PORT)
            if(enumSourceSearchPort == _D4_INPUT_PORT)
            {
                if(ScalerDualLinkDVIRx4GetDualDVIMode() == _FALSE)
                {
                    enumSourceSearchPort = _D5_INPUT_PORT;
                }
            }
#endif

            usHdmiPage = ScalerMeasureGetTmdsPageOffset(enumSourceSearchPort);

            // awto #436: the toggle flags are sticky, cleared >= 2 IVS ago (ScalerMeasureInterlaceInitial before the measure
            // window, or the end of the last check): none set = progressive, no frame wait; a set flag is re-checked below
#if(_DVI_DE_ONLY_SUPPORT == _ON)
            if(((ScalerGetBitVar((usHdmiPage + P71_A4_TMDS_CTRL), (_BIT4 | _BIT3)) != (_BIT4 | _BIT3)) &&
                (ScalerGetBitVar((usHdmiPage + P71_72_IVHS_CTRL_2), _BIT6) == 0x00)) ||
               ((ScalerGetBitVar((usHdmiPage + P71_A4_TMDS_CTRL), (_BIT4 | _BIT3)) == (_BIT4 | _BIT3)) &&
                (ScalerGetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, _BIT6) == 0x00)))
#else
            if(ScalerGetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, _BIT6) == 0x00)
#endif
            {
                return _FALSE;
            }

            // Clear VGIP Interlace Toggle Flag
            ScalerSetBit((usHdmiPage + P71_72_IVHS_CTRL_2), ~_BIT6, _BIT6);

            // Clear Interlace toggle flag
            ScalerSetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, ~_BIT6, _BIT6);

            // Delay until field stable
            if(GET_INPUT_TIMING_DOUBLE_CHECK() == _FALSE)
            {
                ScalerTimerWaitForEvent(_EVENT_IVS);
                g_stActiveRegion.usVActiveStart = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT1)) << 11) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0xF0) << 4) | ScalerGetByte(P0_7F_VER_START_L));
                g_stActiveRegion.usVActiveEnd = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT0)) << 12) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0x0F) << 8) | ScalerGetByte(P0_80_VER_END_L));

                // Get another V start
                ScalerTimerWaitForEvent(_EVENT_IVS);
                usVstart = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT1)) << 11) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0xF0) << 4) | ScalerGetByte(P0_7F_VER_START_L));
                usVend = ((((WORD)ScalerGetBit(P0_7C_AUTO_DUMMY, _BIT0)) << 12) | ((WORD)(ScalerGetByte(P0_7E_VER_START_END_H) & 0x0F) << 8) | ScalerGetByte(P0_80_VER_END_L));
            }
            else
            {
                ScalerTimerWaitForEvent(_EVENT_IVS);
                ScalerTimerWaitForEvent(_EVENT_IVS);
            }

#if(_DVI_DE_ONLY_SUPPORT == _ON)
            if(ScalerGetBitVar((usHdmiPage + P71_A4_TMDS_CTRL), (_BIT4 | _BIT3)) != (_BIT4 | _BIT3))
            {
                // Detect by Vtotal
                if(ScalerGetBitVar((usHdmiPage + P71_72_IVHS_CTRL_2), _BIT6) == _BIT6)
                {
                    if(GET_INPUT_TIMING_DOUBLE_CHECK() == _FALSE)
                    {
                        // Interlace field signal from IHV delay; Odd inverted
                        ScalerSetBit((usHdmiPage + P71_70_IVHS_CTRL_0), ~(_BIT7 | _BIT2), (_BIT7 | _BIT2));
                        ScalerSetBit((usHdmiPage + P71_72_IVHS_CTRL_2), ~_BIT7, _BIT7);

                        // Set Video Compensation to ODD Field
                        ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, 0x00);

                        // Wait until TMDS IHV delay change
                        ScalerTimerWaitForEvent(_EVENT_IVS);

                        // Check delay one line (with one-mimus Vstart after IHV delay enabled)
                        g_stActiveRegion.usVActiveStart -= 1;
                        g_stActiveRegion.usVActiveEnd -= 1;
                        usVstart -= 1;
                        usVend -= 1;

                        ScalerMeasureCheckInterlaceVst(usVstart, usVend);
                    }

                    // Clear VGIP Interlace Toggle Flag
                    ScalerSetBit((usHdmiPage + P71_72_IVHS_CTRL_2), ~_BIT6, _BIT6);

                    return _TRUE;
                }
            }
            else
#endif
            {
                // Detect by VS Position
                if(ScalerGetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, _BIT6) == _BIT6)
                {
                    if(ScalerGetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, _BIT5) == 0x00)
                    {
                        if(GET_INPUT_TIMING_DOUBLE_CHECK() == _FALSE)
                        {
                            // Interlace field signal from interface
                            ScalerSetBit((usHdmiPage + P71_72_IVHS_CTRL_2), ~_BIT7, 0x00);

                            // Set Video Compensation to EVEN Field
                            ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, _BIT6);

                            // Check delay one line
                            ScalerMeasureCheckInterlaceVst(usVstart, usVend);
                        }

                        // Clear Interlace toggle flag
                        ScalerSetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, ~_BIT6, _BIT6);
                        return _TRUE;
                    }
                }
            }

            // Clear VGIP Interlace Toggle Flag
            ScalerSetBit((usHdmiPage + P71_72_IVHS_CTRL_2), ~_BIT6, _BIT6);

            // Clear Interlace toggle and error flag
            ScalerSetDataPortBit((usHdmiPage + P71_C9_HDMI_AP), _P71_CA_PT_50_PORT_PAGE71_HDMI_VCR, ~(_BIT6 | _BIT5), (_BIT6 | _BIT5));

            break;
#endif

#if(_DP_SUPPORT == _ON)

        case _SOURCE_DP:

            if(((enumSourceSearchPort == _D0_INPUT_PORT) && (ScalerGetBit(PB5_57_INTERLACE_MODE_CONFIG, (_BIT7 | _BIT6)) == _BIT7)) ||
               ((enumSourceSearchPort == _D1_INPUT_PORT) && (ScalerGetBit(PB8_57_INTERLACE_MODE_CONFIG, (_BIT7 | _BIT6)) == _BIT7)))
            {
                if(GET_INPUT_TIMING_DOUBLE_CHECK() == _FALSE)
                {
                    // Interlace field signal from interface
                    ScalerSetBit(P0_13_M1_VGIP_ODD_CTRL, ~_BIT0, 0x00);
                    ScalerSetBit(P40_13_M2_VGIP_ODD_CTRL, ~_BIT0, 0x00);

                    // Set Video Compensation to EVEN Field
                    ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, _BIT6);
                }

                return _TRUE;
            }

            if(((enumSourceSearchPort == _D0_INPUT_PORT) && (ScalerGetBit(PB5_57_INTERLACE_MODE_CONFIG, (_BIT7 | _BIT6)) == (_BIT7 | _BIT6))) ||
               ((enumSourceSearchPort == _D1_INPUT_PORT) && (ScalerGetBit(PB8_57_INTERLACE_MODE_CONFIG, (_BIT7 | _BIT6)) == (_BIT7 | _BIT6))))
            {
                if(ScalerGetBit(P0_1A_M1_IPV_ACT_LEN_H, _BIT5) == _BIT5)
                {
                    if(GET_INPUT_TIMING_DOUBLE_CHECK() == _FALSE)
                    {
                        // Select Filed Signal from VGIP
                        ScalerSetBit(P0_13_M1_VGIP_ODD_CTRL, ~_BIT0, _BIT0);
                        ScalerSetBit(P40_13_M2_VGIP_ODD_CTRL, ~_BIT0, _BIT0);

                        // Set Video Compensation to ODD Field
                        ScalerSetBit(P0_32_SCALE_CONTROL_REG, ~_BIT6, 0x00);
                    }

                    // Clear VGIP Interlace Toggle Flag
                    ScalerSetBit(P0_1A_M1_IPV_ACT_LEN_H, ~_BIT5, _BIT5);

                    return _TRUE;
                }
            }

            if(((enumSourceSearchPort == _D0_INPUT_PORT) && (ScalerGetBit(PB6_01_DP_VBID, _BIT2) == _BIT2)) ||
               ((enumSourceSearchPort == _D1_INPUT_PORT) && (ScalerGetBit(PB9_01_DP_VBID, _BIT2) == _BIT2)))
            {
                g_stInputTimingData.b1DpInterlaceVBID = _TRUE;
            }

            // Clear VGIP Interlace Toggle Flag
            ScalerSetBit(P0_1A_M1_IPV_ACT_LEN_H, ~_BIT5, _BIT5);

            break;
#endif
        default:
            break;
    }

    return _FALSE;
}

//--------------------------------------------------
// Description  : Check VGIP VS bypass
// Input Value  : enumSourceType -> source type
//                enumSourceSearchPort -> port type
// Output Value : _TRUE or _FALSE
//--------------------------------------------------
bit ScalerMeasureCheckVsBypass(EnumSourceTypeDef enumSourceType, EnumSourceSearchPort enumSourceSearchPort)
{
    switch(enumSourceType)
    {
        case _SOURCE_DP:

            switch(enumSourceSearchPort)
            {
#if(_D0_DP_EXIST == _ON)
                case _D0_INPUT_PORT:

                    return ScalerDpRx0CheckVgipVsBypass();
#endif


#if(_D1_DP_EXIST == _ON)
                case _D1_INPUT_PORT:

                    return ScalerDpRx1CheckVgipVsBypass();
#endif

                default:

                    break;
            }

            break;

        default:

            break;
    }

    return _FALSE;
}

