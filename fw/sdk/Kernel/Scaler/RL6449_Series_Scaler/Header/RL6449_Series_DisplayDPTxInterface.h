/********************************************************************************/
/*   The  Software  is  proprietary,  confidential,  and  valuable to Realtek   */
/*   Semiconductor  Corporation  ("Realtek").  All  rights, including but not   */
/*   limited  to  copyrights,  patents,  trademarks, trade secrets, mask work   */
/*   rights, and other similar rights and interests, are reserved to Realtek.   */
/*   Without  prior  written  consent  from  Realtek,  copying, reproduction,   */
/*   modification,  distribution,  or  otherwise  is strictly prohibited. The   */
/*   Software  shall  be  kept  strictly  in  confidence,  and  shall  not be   */
/*   disclosed to or otherwise accessed by any third party.                     */
/*   c<2003> - <2011>                                                           */
/*   The Software is provided "AS IS" without any warranty of any kind,         */
/*   express, implied, statutory or otherwise.                                  */
/********************************************************************************/

//----------------------------------------------------------------------------------------------------
// ID Code      : RL6449_Series_DisplayDPTxInterface.h No.0000
// Update Note  :
//----------------------------------------------------------------------------------------------------

#if(_PANEL_STYLE == _PANEL_DPTX)

//****************************************************************************
// INTERFACE DEFINITIONS / MACROS
//****************************************************************************
#define _DPTX_PHY_INIT_MS                           10      // PHY initial -> link training: SDK value, no datasheet (#477: waited in the HPD state)

//****************************************************************************
// INTERFACE VARIABLE DECLARATIONS
//****************************************************************************

//****************************************************************************
// INTERFACE FUNCTIONS
//****************************************************************************
extern bit ScalerDisplayDPTxHotPlugHigh(void);
extern bit ScalerDisplayDPTxLinkSequence(void);
extern void ScalerDisplayDPTxStreamHanlder(bit bOutput);

#if(_PANEL_DPTX_FORCE_OUTPUT_SUPPORT == _ON)
extern void ScalerDisplayDPTxLinkSignalForceOutput(void);
#endif

extern void ScalerDisplayDPTxPowerSequenceProc(bit bLevel);
extern void ScalerDisplayDPTxPhyInitial(void);
extern void ScalerDisplayDPTxSSCSet(bit bSscEn);
#endif // End of #if(_PANEL_STYLE == _PANEL_DPTX)
