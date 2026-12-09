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
// ID Code      : RL6449_Series_MDomain.c No.0000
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
void ScalerMDomainControlDBApply(void);
bit ScalerMDomainMemoryCheck(void);
void ScalerMDomainDisplayTimingGenDBApply(EnumDBApply enumDBApply);
void ScalerMDomainDisplayTimingGenDBWait(void);

//****************************************************************************
// FUNCTION DEFINITIONS
//****************************************************************************
// awto #216: I + D double buffer apply in ONE wait, each domain timed (AWTO_MSUB_DB_I / _DB_D). IMD DB on: imd_db_ready (I_DB_CTRL
// 0x31C0[6]), I at IVS then D at DVS. IMD DB off (display setting re-runs): VGIP DB (IVS) and display timing gen DB (DVS) armed
// together, each latches at its own edge (regdb P0_10[5], P0_2F[6]); the SDK armed them one after the other, a wait each.
// Timeouts: the SDK's own _DOUBLE_BUFFER_WAIT_TIME per apply; on expiry that DB goes off, as the SDK does.
static __xdata BYTE s_ucAwtoDbBoth;             // 1 = AwtoDBApply applied the D domain too
static void AwtoDBApply(BYTE ucBoth)
{
    s_ucAwtoDbBoth = 1;
    if(ScalerGlobalGetDBStatus() == _ENABLE)
    {
        ScalerSetByte(P31_C2_IMD_DB_STATUS, (_BIT1 | _BIT0));
        ScalerGlobalIDDomainDBApply(_DB_APPLY_NO_POLLING);
        if(ScalerGlobalGetDBStatus() == _DISABLE)
        {
            s_ucAwtoDbBoth = 0;                 // I or D domain not running: the SDK turned the IMD DB off
            return;
        }
        ScalerTimerPollingFlagProc(_DOUBLE_BUFFER_WAIT_TIME, P31_C2_IMD_DB_STATUS, _BIT1, _TRUE);
        AwtoMsub(AWTO_MSUB_DB_I);
        if(ScalerTimerPollingFlagProc(_DOUBLE_BUFFER_WAIT_TIME, P31_C0_I_DB_CTRL, _BIT6, 0) == _FALSE)
        {
            ScalerSetBit(P31_C0_I_DB_CTRL, ~_BIT7, 0x00);
        }
        AwtoMsub(AWTO_MSUB_DB_D);
        return;
    }
    if(ucBoth == 0)
    {
        s_ucAwtoDbBoth = 0;                     // free-run switch: the SDK's waits sit between the I and the D apply
        ScalerGlobalIDomainDBApply(_DB_APPLY_POLLING);
        AwtoMsub(AWTO_MSUB_DB_I);
        return;
    }
    ScalerVgipVgipDoubleBufferApply(_DB_APPLY_NO_POLLING);
    ScalerMDomainDisplayTimingGenDBApply(_DB_APPLY_NO_POLLING);
    ScalerVgipVgipDoubleBufferWait();           // #436 wait helpers: none armed returns at once
    AwtoMsub(AWTO_MSUB_DB_I);
    ScalerMDomainDisplayTimingGenDBWait();
    AwtoMsub(AWTO_MSUB_DB_D);
}

//--------------------------------------------------
// Description  : Special Double Buffer Apply Procedure for FS
// Input Value  : None
// Output Value : None
// Note : Only for Frame Sync case
//--------------------------------------------------
void ScalerMDomainControlDBApply(void)
{
    bit bFreeRunEn = _FALSE;

    // Enable double buffer
    if((GET_MEMORY_SELECT() == _FRAME_SYNC_LINE_BUFFER) || (GET_MEMORY_SELECT() == _FRAME_SYNC_MEMORY) || (GET_MEMORY_SELECT() == _MN_FRAME_SYNC_MEMORY))
    {
        if(ScalerGetBit(P0_10_M1_VGIP_CTRL, _BIT1) == _BIT1)
        {
            // Avoid (Current_IVStart + IVHeight) > IVToal + New_IVSDelay in digital capture
            PDATA_WORD(0) = (g_stInputTimingData.usVStart + ScalerVgipGetCaptureVStartPosition() + g_stMDomainInputData.usVHeight);
        }
        else
        {
            // Avoid (Current_IVSDelay + IVStart + IVHeight) > IVToal + New_IVSDelay in analog capture
            PDATA_WORD(0) = (ScalerVgipGetCaptureVDelay() + ScalerVgipGetCaptureVStartPosition() + g_stMDomainInputData.usVHeight);
        }

        bFreeRunEn = (PDATA_WORD(0) > g_stMDomainInputData.usVTotal) ? (_TRUE) : (_FALSE);


        if(bFreeRunEn == _TRUE)
        {
            ScalerTimerWaitForEvent(_EVENT_DEN_START);

            // Set Free run
            ScalerSetBit(P0_28_VIDEO_DISPLAY_CONTROL_REG, ~_BIT3, 0x00);

            ScalerSetDataPortBit(P0_2A_DISPLAY_FORMAT_ADDR_PORT, _P0_2B_PT_25_MN_FRAME_RATE_EN, ~_BIT7, 0x00);
        }

        AwtoDBApply((bFreeRunEn == _TRUE) ? 0 : 1);

        if(bFreeRunEn == _TRUE)
        {
            switch(GET_MEMORY_DVF_SELECT())
            {
                case _1_IVF:
                    ScalerTimerWaitForEvent(_EVENT_IVS);
                    ScalerTimerWaitForEvent(_EVENT_DEN_STOP);

                    // Set Frame sync
                    ScalerSetBit(P0_28_VIDEO_DISPLAY_CONTROL_REG, ~_BIT3, _BIT3);
                    break;

                case _2_IVF:
                case _3_IVF:
                    ScalerGetDataPortByte(P0_2A_DISPLAY_FORMAT_ADDR_PORT, _P0_2B_PT_27_N_FOR_MN_FRAME_RATE, 1, &pData[15], _NON_AUTOINC);

                    ScalerTimerWaitForEvent(_EVENT_IEN_STOP);
                    ScalerTimerWaitForEvent(_EVENT_IVS);

                    while(pData[15] > 0)
                    {
                        pData[15] --;
                        ScalerTimerWaitForEvent(_EVENT_DEN_START);
                    }
                    ScalerTimerWaitForEvent(_EVENT_DEN_STOP);

                    ScalerSetBit(P0_28_VIDEO_DISPLAY_CONTROL_REG, ~_BIT3, _BIT3);
                    ScalerSetDataPortBit(P0_2A_DISPLAY_FORMAT_ADDR_PORT, _P0_2B_PT_25_MN_FRAME_RATE_EN, ~_BIT7, _BIT7);
                    break;

                case _2_5_IVF:
                    // Measure DVtotal in current mode
                    ScalerSetBit(P0_43_FS_DELAY_FINE_TUNE, ~_BIT5, _BIT5);
                    ScalerSetBit(P0_44_LAST_LINE_H, ~_BIT7, _BIT7);

                    // Get N frame
                    ScalerGetDataPortByte(P0_2A_DISPLAY_FORMAT_ADDR_PORT, _P0_2B_PT_27_N_FOR_MN_FRAME_RATE, 1, &pData[15], _NON_AUTOINC);

                    // Get free run DVtotal
                    PDATA_WORD(6) = GET_FREE_RUN_DVTOTAL();

                    ScalerTimerWaitForEvent(_EVENT_IEN_STOP);
                    ScalerTimerWaitForEvent(_EVENT_IVS);

                    GET_DVTOTAL_LASTLINE(PDATA_WORD(0));

                    if(PDATA_WORD(0) < (PDATA_WORD(6) * 7 / 10))
                    {
                        while(pData[15] > 0)
                        {
                            pData[15] --;
                            ScalerTimerWaitForEvent(_EVENT_DEN_START);
                        }
                    }
                    else
                    {
                        ScalerTimerWaitForEvent(_EVENT_DEN_START);
                    }

                    ScalerTimerWaitForEvent(_EVENT_DEN_STOP);

                    ScalerSetBit(P0_28_VIDEO_DISPLAY_CONTROL_REG, ~_BIT3, _BIT3);
                    ScalerSetDataPortBit(P0_2A_DISPLAY_FORMAT_ADDR_PORT, _P0_2B_PT_25_MN_FRAME_RATE_EN, ~_BIT7, _BIT7);
                    ScalerSetBit(P0_43_FS_DELAY_FINE_TUNE, ~_BIT5, 0x00);
                    break;

                default:
                    break;
            }
        }
    }
    else
    {
        AwtoDBApply(1);
    }

    if(s_ucAwtoDbBoth == 0)                     // awto #216: the D domain once, never after a combined apply (AwtoDBApply)
    {
        ScalerGlobalDDomainDBApply(_DB_APPLY_POLLING);
        AwtoMsub(AWTO_MSUB_DB_D);
    }

#if(_LOCAL_DIMMING_SUPPORT == _ON)
    ScalerColorDDomainDBApply(_DB_APPLY_POLLING);
#endif
}

//--------------------------------------------------
// Description  : Check memory
// Input Value  : None
// Output Value : Memory check pass or fail
//--------------------------------------------------
bit ScalerMDomainMemoryCheck(void)
{
    if((GET_V_SCALE_DOWN() == _TRUE) && (GET_MDOMAIN_OUTPUT_HTOTAL() > (GET_MDOMAIN_OUTPUT_HWIDTH() << 1)))
    {
#if(_FRC_SUPPORT == _ON)
        // Iclk > 600M && frame buffer, ignore overflow
        if(ScalerGetBit(P0_0D_WATCH_DOG_CTRL1, _BIT7) == 0x00)
        {
            // Check Input HVsync error flag, Display Vsync timeout flag
            if((ScalerGetBit(P0_02_STATUS0, (_BIT6 | _BIT5)) != 0x00) ||
               (ScalerGetBit(P0_0C_WATCH_DOG_CTRL0, _BIT0) != 0x00))
            {
                return _FALSE;
            }
        }
        else
#endif
        {
            // Check fifo overflow and Input HVsync error flag, Display Vsync timeout flag
            if((ScalerGetBit(P0_02_STATUS0, (_BIT6 | _BIT5 | _BIT1)) != 0x00) ||
               (ScalerGetBit(P0_0C_WATCH_DOG_CTRL0, _BIT0) != 0x00))
            {
                return _FALSE;
            }
        }
    }
    else
    {
#if(_FRC_SUPPORT == _ON)
        // Iclk > 600M && frame buffer, ignore overflow
        if(GET_IGNORE_OVERFLOW_FLAG() == _TRUE)
        {
            // Check fifo underflow and Input HVsync error flag, Display Vsync timeout flag
            if((ScalerGetBit(P0_02_STATUS0, (_BIT6 | _BIT5 | _BIT0)) != 0x00) ||
               (ScalerGetBit(P0_0C_WATCH_DOG_CTRL0, _BIT0) != 0x00))
            {
                return _FALSE;
            }
        }
        else
#endif
        {
            // Check fifo underflow & overflow and Input HVsync error flag, Display Vsync timeout flag
            if((ScalerGetBit(P0_02_STATUS0, (_BIT6 | _BIT5 | _BIT1 | _BIT0)) != 0x00) ||
               (ScalerGetBit(P0_0C_WATCH_DOG_CTRL0, _BIT0) != 0x00))
            {
                return _FALSE;
            }
        }
    }

    return _TRUE;
}

//--------------------------------------------------
// Description  : Apply Display Timing Gen Double Buffer
// Input Value  : None
// Output Value : None
//--------------------------------------------------
void ScalerMDomainDisplayTimingGenDBApply(EnumDBApply enumDBApply)
{
    if(enumDBApply != _DB_APPLY_NONE)
    {
        // Check if Display Timing Gen DB is enabled
        if(ScalerGetBit(P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, _BIT7) == 0x00)
        {
            return;
        }

        // Check D domain status
        if((ScalerGetBit(P0_28_VIDEO_DISPLAY_CONTROL_REG, _BIT0) == 0x00) ||
           (GET_DPLL_POWER_STATUS() == _FALSE))
        {
            // Disable Double Buffer
            ScalerSetBit(P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, ~_BIT7, 0x00);
            return;
        }

        // Apply Display Timing Gen Double Buffer
        ScalerSetBit(P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, ~_BIT6, _BIT6);

        if(enumDBApply == _DB_APPLY_POLLING)
        {
            ScalerMDomainDisplayTimingGenDBWait();
        }
    }
}

//--------------------------------------------------
// Description  : Wait for an armed display timing gen double buffer apply (at DVS); none armed returns at once (#436)
// Input Value  : None
// Output Value : None
//--------------------------------------------------
void ScalerMDomainDisplayTimingGenDBWait(void)
{
    // Wait Display Timing Gen double buffer; DB off = nothing armed (the apply returns before arming)
    if((ScalerGetBit(P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, _BIT7) != 0x00) &&
       (ScalerTimerPollingFlagProc(_DOUBLE_BUFFER_WAIT_TIME, P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, _BIT6, 0) == _FALSE))
    {
        // Disable Double Buffer
        ScalerSetBit(P0_2F_DISPLAY_FORMAT_DOUBLE_BUFFER, ~_BIT7, 0x00);
    }
}

