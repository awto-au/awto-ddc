#include "UserCommonInclude.h"
#include "console.h"

// source selector (#134, #139): rows, live port fields, signal values, log pane, keys
#if(_OSD_TYPE == _REALTEK_2014_OSD)
static BYTE AwtoSrcItem(BYTE ucPort)            // input port -> OSD input item (_OSD_INPUT_D*)
{
    return ucPort - _D0_INPUT_PORT + _OSD_INPUT_D0;
}

static BYTE AwtoSrcItemPort(BYTE ucItem)        // OSD input item -> port byte of the ring line (0xFF = Auto)
{
    return (ucItem == _OSD_INPUT_AUTO) ? 0xFF : (ucItem - _OSD_INPUT_D0 + _D0_INPUT_PORT);
}

static void AwtoSrcRing(BYTE ucEv, BYTE ucItem)  // one ring line per selector outcome (#132): AWTO_SEL_EV_*
{
    AwtoSyncPush(AWTO_SYNC_EV_SEL, ucEv, AwtoSrcItemPort(ucItem));
}

static BYTE AwtoSrcSel(void)                    // OSD input item -> selector row (0 = Auto)
{
    BYTE ucI;

    for(ucI = 1; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if(AwtoSrcItem(AwtoSrcPort(ucI)) == GET_OSD_INPUT_PORT_OSD_ITEM())
        {
            return ucI;
        }
    }
    return 0;
}

static void AwtoSrcSet(BYTE ucI)
{
    SET_OSD_INPUT_PORT_OSD_ITEM((ucI == 0) ? _OSD_INPUT_AUTO : AwtoSrcItem(AwtoSrcPort(ucI)));
}

static __xdata BYTE s_pucSrcSt[3];              // last drawn: port state, sync stage, rate checksum
static __xdata BYTE s_pucSrcStage[3];
static __xdata WORD s_pusSrcRate[3];             // rate change key (AwtoSrcRateKey)
static __xdata BYTE s_pucSrcSig[AWTO_PS_N];     // last drawn value per signal row
static __xdata BYTE s_pucSrcCnt[(AWTO_PS_CNT_N != 0) ? AWTO_PS_CNT_N : 1];   // edge counter at the last poll
__xdata WORD s_usSrcPoll;
__xdata BYTE s_ucSrcLogSeq;              // ring seq the log pane shows up to

static BYTE AwtoSrcStyle(BYTE ucI)
{
    return (ucI == AwtoSrcSel()) ? AWTO_T_STYLE_ONACC : AWTO_T_STYLE_TEXT;
}

static BYTE AwtoPsValue(BYTE ucR, WORD usDt)    // current value of signal row ucR; usDt = ms since the last poll (cnt rows)
{
    BYTE ucPort = _D1_INPUT_PORT + tAwtoPsPort[ucR];
    WORD usA = tAwtoPsA[ucR];
    BYTE ucV;

    switch(tAwtoPsSrc[ucR])
    {
        case AWTO_PS_SRC_IN:
            ucV = g_stAwtoGpio.ucIn[usA];
            return (tAwtoPsB[ucR] != 0) ? (ucV == 0) : (ucV != 0);
        case AWTO_PS_SRC_CNT:
            ucV = g_pucAwtoInCnt[usA] - s_pucSrcCnt[usA];
            s_pucSrcCnt[usA] = g_pucAwtoInCnt[usA];
            return (usDt == 0) ? 0 : (BYTE)(((DWORD)ucV * 1000 + usDt / 2) / usDt);
        case AWTO_PS_SRC_XREG:
            return ((ScalerGetByte(usA) & tAwtoPsB[ucR]) != 0);
        case AWTO_PS_SRC_CABLE:
            return SysSourceGetCableDetect(ucPort);
        case AWTO_PS_SRC_DDC:
            return AwtoDdcLive(tAwtoPsPort[ucR]);
        default:
            return (AwtoTmdsIdleKhz((BYTE)usA) != 0);
    }
}

static void AwtoPsField(BYTE ucR, BYTE ucV, BYTE ucStyle)    // value of signal row ucR at its column
{
    AwtoFieldBegin();
    if(tAwtoPsSrc[ucR] == AWTO_PS_SRC_CNT)
    {
        AwtoPutNum(ucV, 1);
        AwtoPutStr("/s");
        AwtoPutCol(5);
    }
    else
    {
        AwtoPutChar((ucV != 0) ? '+' : '-');
    }
    AwtoFieldEnd(AWTO_SRC_PROW(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR])) + 1, tAwtoPsCol[ucR], ucStyle);
}

// Rate of a port: the active port's timing, the measured timing while syncing, else what its receiver has without a switch.
static void AwtoSrcRate(BYTE ucPort)
{
    DWORD ulK;

    if((ucPort == SysSourceGetInputPort()) && (SysModeGetModeState() == _MODE_STATUS_ACTIVE))
    {
        AwtoPutRes();
        AwtoPutChar(' ');
        AwtoPutVHz();
        AwtoPutStr("Hz ");
        AwtoPutPclkMHz();
        AwtoPutStr("MHz");
        return;
    }
#if(_DP_SUPPORT == _ON)
    if(AwtoPortIsDp(ucPort) != 0)
    {
        ulK = ScalerDpGetLaneCount(ucPort);
        if((ulK == 0) || (SysSourceGetCableDetect(ucPort) == _FALSE))
        {
            AwtoCardTxt(AWTO_CT_NOLINK);
            return;
        }
        AwtoCardTxt(AWTO_CT_TRAINED);
        AwtoPutChar(' ');
        AwtoPutDpRate(ScalerDpGetLinkRate(ucPort), (BYTE)ulK);       // DPCD 100h / 101h: the last training, not live lock
        return;
    }
#endif
    ulK = AwtoTmdsIdleKhz((ucPort == _D2_INPUT_PORT) ? 0x71 : 0x72);
    if(ulK == 0)
    {
        AwtoPutChar('-');
        return;
    }
    AwtoCardTxt(AWTO_CT_TMDS);
    AwtoPutTenths((ulK + 50) / 100);
    AwtoCardTxt(AWTO_CT_HZ + 2);
}

static WORD AwtoSrcRateKey(BYTE ucPort)         // cheap change key of what AwtoSrcRate prints (no text, no division)
{
    if((ucPort == SysSourceGetInputPort()) && (SysModeGetModeState() == _MODE_STATUS_ACTIVE))
    {
        if(g_stAwtoFreq.ucValid != 0)
        {
            return 0x8000 ^ GET_INPUT_TIMING_HWIDTH() ^ (GET_INPUT_TIMING_VHEIGHT() << 4) ^ (WORD)g_stAwtoFreq.ulVFreqmHz ^
                   (WORD)(g_stAwtoFreq.ulPclkHz >> 10);
        }
        return 0x8001 ^ GET_INPUT_TIMING_HWIDTH() ^ (GET_INPUT_TIMING_VHEIGHT() << 4) ^ GET_INPUT_TIMING_VFREQ();
    }
#if(_DP_SUPPORT == _ON)
    if(AwtoPortIsDp(ucPort) != 0)
    {
        return 0x4000 | ((WORD)SysSourceGetCableDetect(ucPort) << 13) | ((WORD)ScalerDpGetLaneCount(ucPort) << 8) |
               ScalerDpGetLinkRate(ucPort);
    }
#endif
    return (WORD)(AwtoTmdsIdleKhz((ucPort == _D2_INPUT_PORT) ? 0x71 : 0x72) >> 6);    // 64 kHz steps: count noise is no change
}

// Port item i: state, stage, rate fields; bAll = draw even if unchanged (full draw).
void AwtoSrcPortFields(BYTE ucI, bit bAll)
{
    BYTE ucPort = AwtoSrcPort(ucI);
    BYTE ucK = ucPort - _D1_INPUT_PORT;
    BYTE ucStyle = AwtoSrcStyle(ucI);
    BYTE ucV;
    WORD usKey;

    ucV = ui_port_state(ucK);
    if((bAll != 0) || (ucV != s_pucSrcSt[ucK]))
    {
        s_pucSrcSt[ucK] = ucV;
        AwtoFieldBegin();
        AwtoCardTxt((ucV == AWTO_UPS_DISABLED) ? AWTO_CT_DISABLED : (AWTO_CT_STATE + ucV));
        AwtoPutCol(10);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI), AWTO_SRC_STATE_COL, (ucStyle == AWTO_T_STYLE_ONACC) ? ucStyle : ((ucV == 3) ? AWTO_T_STYLE_TEXT : AWTO_T_STYLE_DIM));
    }
    ucV = AwtoSyncStage(ucPort);
    if((bAll != 0) || (ucV != s_pucSrcStage[ucK]))
    {
        s_pucSrcStage[ucK] = ucV;
        AwtoFieldBegin();
        AwtoCardTxt(AWTO_CT_STAGE + ucV);
        AwtoPutCol(AWTO_SRC_RATE_COL - AWTO_SRC_STAGE_COL);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI) + 2, AWTO_SRC_STAGE_COL, ucStyle);
    }
    usKey = AwtoSrcRateKey(ucPort);
    if((bAll != 0) || (usKey != s_pusSrcRate[ucK]))
    {
        s_pusSrcRate[ucK] = usKey;
        AwtoFieldBegin();
        AwtoSrcRate(ucPort);
        AwtoPutCol(AWTO_SRC_RATE_W);
        AwtoFieldEnd(AWTO_SRC_PROW(ucI) + 2, AWTO_SRC_RATE_COL, ucStyle);
    }
}

void AwtoSrcSigs(bit bAll, WORD usDt)
{
    BYTE ucR, ucV;

    for(ucR = 0; ucR < AWTO_PS_N; ucR++)
    {
        ucV = AwtoPsValue(ucR, usDt);
        if((bAll != 0) || (ucV != s_pucSrcSig[ucR]))
        {
            s_pucSrcSig[ucR] = ucV;
            AwtoPsField(ucR, ucV, AwtoSrcStyle(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR])));
        }
    }
}

void AwtoSrcLog(void)                    // the last AWTO_SRC_LOGN lines of the current episode
{
    BYTE ucSeq = g_stAwtoSync.ucSeq;
    BYTE ucN = AWTO_SYNC_BACK(ucSeq, g_stAwtoSync.ucEpSeq);
    BYTE ucL;

    s_ucSrcLogSeq = ucSeq;
    if(ucN > AWTO_SRC_LOGN)
    {
        ucN = AWTO_SRC_LOGN;
    }
    s_ucLnWide = 0;                             // the 46-cell pane keeps "nnnnn:"
    s_ucFitMode = AWTO_FIT_OFF;                 // log lines are clipped to the pane by design
    for(ucL = 0; ucL < AWTO_SRC_LOGN; ucL++)
    {
        if(ucL < ucN)
        {
            AwtoSyncLine(AWTO_SYNC_BACK(ucSeq, ucN - ucL));
        }
        AwtoTextLine(AWTO_SRC_LOGHDR + 1 + ucL, AWTO_T_STYLE_DIM);
    }
    s_ucFitMode = AWTO_FIT_FRAME;
    s_ucLnWide = 1;
}

static void AwtoSourceRows(void)                // Auto, then each port with its state, signals, stage and rate; the log
{
    BYTE ucSel = AwtoSrcSel();
    BYTE ucI, ucR;

    ucR = (ucSel == 0) ? AWTO_SRC_ROW0 : AWTO_SRC_PROW(ucSel);
    osd_tc_bar(AWTO_WIN_HL, 2, (WORD)ucR * osd_rh, (WORD)AWTO_SRC_COLS * osd_cw - 3,
               (WORD)(ucR + ((ucSel == 0) ? 1 : 3)) * osd_rh - 1, 1);
    for(ucI = 0; ucI <= AWTO_SRC_PORTS; ucI++)
    {
        if(ucI == 0)
        {
            AwtoCardTxt(AWTO_CT_AUTO);
            AwtoTextLine(AWTO_SRC_ROW0, AwtoSrcStyle(0));
            continue;
        }
        AwtoPutStr(AWTO_SRC_ICON_GAP);
        AwtoPortName(AwtoSrcPort(ucI));
        AwtoTextLine(AWTO_SRC_PROW(ucI), AwtoSrcStyle(ucI));
        AwtoPortIcon(ucI, AWTO_SRC_PROW(ucI), 1, AwtoSrcStyle(ucI));
        for(ucR = 0; ucR < AWTO_PS_N; ucR++)          // signal labels; values follow
        {
            if(AWTO_SRC_ROW_OF(tAwtoPsPort[ucR]) == ucI)
            {
                AwtoPutCol(tAwtoPsLblCol[ucR]);
                AwtoPsLbl(ucR);
            }
        }
        AwtoTextLine(AWTO_SRC_PROW(ucI) + 1, AwtoSrcStyle(ucI));
        AwtoTextLine(AWTO_SRC_PROW(ucI) + 2, AwtoSrcStyle(ucI));
        AwtoSrcPortFields(ucI, 1);
    }
    AwtoSrcSigs(1, 0);
    AwtoCardTxt(AWTO_CT_SYNCLOG);
    AwtoTextLine(AWTO_SRC_LOGHDR, AWTO_T_STYLE_TEXT);
    AwtoSrcLog();
    s_usSrcPoll = ((WORD)AwtoMs());
}

static bit AwtoSourceNoPicture(void)            // power saving / no signal / no support: the SDK hands back to its pop-up timers
{
    BYTE ucMode = SysModeGetModeState();

    return ((ucMode == _MODE_STATUS_POWER_SAVING) || (ucMode == _MODE_STATUS_NOSIGNAL) || (ucMode == _MODE_STATUS_NOSUPPORT));
}

// #139 the selector stays open until a choice or a cancel. With no picture the monitor must still sleep: after
// AWTO_SRC_SLEEP_SEC without a key, the SDK power-saving card (2 s) and power saving. With a picture or in NO SIGNAL
// (the no input hold times it, #489): no timer.
void AwtoSrcSleepArm(void)
{
    if((AwtoSourceNoPicture() == _TRUE) && (SysModeGetModeState() != _MODE_STATUS_NOSIGNAL))
    {
        ScalerTimerReactiveTimerEvent(SEC(AWTO_SRC_SLEEP_SEC), _USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
    else
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
}

// #489 no input hold: the one no-signal power-saving timing (SDK card chain and AWTO_SRC_SLEEP_SEC do not run in NO SIGNAL).
// Starts at a lost picture (SEARCH) or at NO SIGNAL; runs on through SEARCH <-> NO SIGNAL; any other mode ends it.
static __xdata DWORD s_ulNoInT0;                // AwtoMs at the start / last restart
static __xdata BYTE s_ucNoInOn;                 // 0 idle, 1 running, 2 ran out (no restart until a picture / power saving)
static __xdata BYTE s_ucNoInKeys;               // g_stAwtoKey.ucCount at the last check: a key press restarts the hold

unsigned char AwtoNoInStart(void)
{
    if(s_ucNoInOn != 0)
    {
        return 0;
    }
    AwtoSyncPush(AWTO_SYNC_EV_SEL, AWTO_SEL_EV_NOIN_HOLD, g_ucAwtoNoInMin);
    s_ulNoInT0 = AwtoMs();
    s_ucNoInKeys = g_stAwtoKey.ucCount;
    s_ucNoInOn = 1;
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);  // a selector sleep armed before NO SIGNAL
    AwtoNoInPoll();                             // 0 min: power saving now
    return 1;
}

void AwtoNoInLost(void)                         // lost picture: no wait for the search to settle (Dan 2026-12-12)
{
    if((AwtoNoInStart() == 0) || (s_ucNoInOn != 1))
    {
        return;                                 // running already, or 0 min: power saving asked
    }
    AwtoSyncConPoll();                          // console first: the card then goes beside it (map B)
    SET_OSD_EVENT_MESSAGE((SysSourceGetCableDetect(UserCommonNVRamGetSystemData(_SEARCH_PORT)) == _TRUE) ?
                          _OSDEVENT_SHOW_NOSIGNAL_MSG : _OSDEVENT_SHOW_NOCABLE_MSG);
}

void AwtoNoInPoll(void)
{
    BYTE ucMode = SysModeGetModeState();

    if((ucMode != _MODE_STATUS_SEARCH) && (ucMode != _MODE_STATUS_NOSIGNAL))
    {
        s_ucNoInOn = 0;                         // a picture, no support or power saving: the next loss starts afresh
        return;
    }
    if(s_ucNoInOn != 1)
    {
        return;
    }
    if((s_ucNoInKeys != g_stAwtoKey.ucCount) || (g_ucAwtoMenuOn != 0) || (g_stAwtoKey.ucOpen != 0))
    {
        s_ucNoInKeys = g_stAwtoKey.ucCount;     // a key, our menu or the key test screen (they held the SDK timers off): restart
        s_ulNoInT0 = AwtoMs();
        return;
    }
    if((AwtoMs() - s_ulNoInT0) < ((DWORD)g_ucAwtoNoInMin * AWTO_NOIN_MS_PER_MIN))
    {
        return;
    }
    s_ucNoInOn = 2;
    AwtoSyncPush(AWTO_SYNC_EV_SEL, AWTO_SEL_EV_NOIN_END, g_ucAwtoNoInMin);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_SIGNAL);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_CABLE);
    if(g_ucAwtoSleepOk == 0)
    {
        SysMachineRequest(_POWER_STATUS_SAVING, AWTO_SYS_BY_OSD_PS);    // pwr_l3_en off: logged as ignored, the screen stays
        return;
    }
    SET_OSD_EVENT_MESSAGE(_OSDEVENT_GO_TO_POWER_SAVING_EVENT_MSG);       // the SDK chain's last step: OSD off, power saving
}

// The one way in (SOURCE, OSD event 7 = no signal / wake): preset to the current input (Auto while auto-scanning).
// Opening alone arms no idle commit: the selector stays (#139) until a step key starts the AWTO_SRC_IDLE_COMMIT_MS wait.
void AwtoSourceOpen(BYTE ucWhy)
{
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
    if(SysSourceGetScanType() == _SOURCE_SWITCH_AUTO_IN_GROUP)
    {
        SET_OSD_INPUT_PORT_OSD_ITEM(_OSD_INPUT_AUTO);
    }
    else
    {
        SET_OSD_INPUT_PORT_OSD_ITEM(AwtoSrcItem(SysSourceGetInputPort()));
    }
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_GO_TO_POWER_SAVING);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_CABLE);
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_SHOW_NO_SIGNAL);
    AwtoSrcSleepArm();
    SET_OSD_STATE(_MENU_HOTKEY_SOURCE);
    OsdFuncSetOsdItemFlag();
    d_g_usBackupValue = GET_OSD_INPUT_PORT_OSD_ITEM();
    AwtoSrcRing(ucWhy, d_g_usBackupValue);
    AwtoCardOpenW(AWTO_SRC_COLS, AWTO_SRC_LINES, AWTO_CT_INPUT);
    AwtoSourceRows();
    AwtoCardShow();
    UserCommonInterfacePanelPowerAction(AWTO_PNL_REQ(_BACKLIGHT_ON, AWTO_PNL_BY_SELECTOR));
}

static void AwtoSourceStep(bit bBack)
{
    BYTE ucSel = AwtoSrcSel();

    if(bBack != 0)
    {
        ucSel = (ucSel == 0) ? AWTO_SRC_PORTS : (ucSel - 1);
    }
    else
    {
        ucSel = (ucSel == AWTO_SRC_PORTS) ? 0 : (ucSel + 1);
    }
    AwtoSrcSet(ucSel);
}

static void AwtoSourceClose(void)
{
    if(SysModeGetModeState() == _MODE_STATUS_NOSIGNAL)
    {
        SET_OSD_EVENT_MESSAGE(_OSDEVENT_SHOW_NOSIGNAL_MSG);     // #489: back to the no-signal card, the no input hold runs on
    }
    else if(AwtoSourceNoPicture() == _TRUE)
    {
        ScalerTimerReactiveTimerEvent(SEC(0), _USER_TIMER_EVENT_OSD_SHOW_POWER_SAVING);
    }
    else
    {
        OsdDispDisableOsd();
    }
}

// Auto source select (#132): the selector's Auto row and the AUTO key with nothing open. The SDK auto search takes the first input
// with a signal; the scan type is stored at the gate ("Saving to memory"). ucWho = AWTO_SYS_BY_* of the request line.
void AwtoSourceAuto(BYTE ucWho)
{
    SET_OSD_INPUT_PORT_OSD_ITEM(_OSD_INPUT_AUTO);
    AwtoNoCableHold(0);
    AwtoSyncBegin(AWTO_SYNC_K_SWITCH, 0xFF);
    SysSourceSetScanType(_SOURCE_SWITCH_AUTO_IN_GROUP);
    SysMachineRequest(AWTO_SYS_REQ_MODE | _MODE_ACTION_RESET_TO_SEARCH, ucWho);
    UserCommonNVRamSetSystemData(_SOURCE_SCAN_TYPE, SysSourceGetScanType());
    AwtoNvCommitSel();                          // #151: the chosen input is stored at the gate ("Saving to memory")
}

// Take the highlighted item: AUTO key (AWTO_SYS_BY_SELECTOR) or the idle commit (AWTO_SYS_BY_SELECTOR_IDLE).
static void AwtoSourceTake(BYTE ucWho)
{
    BYTE ucItem = GET_OSD_INPUT_PORT_OSD_ITEM();
    BYTE ucPort;

    if(d_g_usBackupValue == ucItem)
    {
        AwtoSrcRing((ucWho == AWTO_SYS_BY_SELECTOR_IDLE) ? AWTO_SEL_EV_KEPT_IDLE : AWTO_SEL_EV_KEPT_AUTO, ucItem);
        AwtoSourceClose();
    }
    else if(ucItem == _OSD_INPUT_AUTO)
    {
        AwtoSourceAuto(ucWho);
    }
    else
    {
        ucPort = (ucItem >= _OSD_INPUT_D0) ? (ucItem - _OSD_INPUT_D0 + _D0_INPUT_PORT) : _NO_INPUT_PORT;
        if(ucPort == _NO_INPUT_PORT)
        {
            AwtoSyncPush(AWTO_SYNC_EV_SEL, AWTO_SEL_EV_NOPORT, ucItem);    // not a port of this board: the selector stays up
            return;
        }
        if(AwtoPortCable(ucPort) == _FALSE)
        {
            AwtoSwEvent(AWTO_SW_EV_DEADPORT, 4);    // no cable on the chosen port: taken anyway (Dan 2026-11-19), auto search held off
            AwtoSrcRing(AWTO_SEL_EV_NOCABLE, ucItem);
            AwtoNoCableHold(ucPort);
        }
        else
        {
            AwtoNoCableHold(0);
        }
        AWTO_DDC_SELECT(ucPort);
        AwtoPortSelect(ucPort, AWTO_PORT_WHY_SELECTOR);     // #81: a disabled port is enabled (stored), then the switch
        SET_FORCE_POW_SAV_STATUS(_FALSE);
        SysSourceSwitchInputPort(ucPort);
        SysSourceSetScanType(_SOURCE_SWITCH_FIXED_PORT);
        g_ucAwtoSelAsk = AWTO_SEL_WHY_SELECTOR;
        SysMachineRequest(AWTO_SYS_REQ_MODE | _MODE_ACTION_RESET_TO_SEARCH, ucWho);
        UserCommonNVRamSetSystemData(_SEARCH_PORT, SysSourceGetInputPort());
        UserCommonNVRamSetSystemData(_SOURCE_SCAN_TYPE, SysSourceGetScanType());
        AwtoNvCommitSel();                      // #151: the chosen input is stored at the gate ("Saving to memory")
    }
    SET_OSD_STATE(_MENU_NONE);
}

void AwtoSourceIdle(void)                       // OSD_DISABLE timer, selector open: no key for AWTO_SRC_IDLE_COMMIT_MS
{
    AwtoSourceTake(AWTO_SYS_BY_SELECTOR_IDLE);
}

// SDK OSD reset (mode reset, signal back in no signal) with the selector open: a highlighted other input is taken (the
// user's choice, never dropped silently, #132); else one line says what closed it. OsdDispDisableOsd follows in the caller.
void AwtoSourceReset(void)
{
    BYTE ucItem = GET_OSD_INPUT_PORT_OSD_ITEM();

    if(GET_OSD_STATE() != _MENU_HOTKEY_SOURCE)
    {
        return;
    }
    ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
    if(ucItem != d_g_usBackupValue)
    {
        AwtoSourceTake(AWTO_SYS_BY_SELECTOR_RESET);
        if(GET_OSD_STATE() != _MENU_HOTKEY_SOURCE)
        {
            return;                             // taken: switch + request lines
        }
    }
    AwtoSrcRing(AWTO_SEL_EV_RESET, ucItem);     // nothing to take, or the take refused (its line came first)
}

// Selector open (_MENU_HOTKEY_SOURCE), key from the key router (#129). Roles as before #132: AUTO takes, MENU cancels.
// SOURCE / UP step forward, DOWN back (wrap); every step restarts the idle commit.
void AwtoSourceKey(BYTE ucKey)
{
    if((ucKey == _RIGHT_KEY_MESSAGE) || (ucKey == _LEFT_KEY_MESSAGE) || (ucKey == AWTO_KEY_MSG_SOURCE))
    {
        AwtoSourceStep(ucKey == _LEFT_KEY_MESSAGE);
        AwtoSourceRows();
        AwtoSrcSleepArm();                      // #151: a step is never stored
        ScalerTimerReactiveTimerEvent(AWTO_SRC_IDLE_COMMIT_MS, _USER_TIMER_EVENT_OSD_DISABLE);
    }
    else if(ucKey == _EXIT_KEY_MESSAGE)        // MENU: cancel, the choice goes back
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
        if(d_g_usBackupValue != GET_OSD_INPUT_PORT_OSD_ITEM())
        {
            SET_OSD_INPUT_PORT_OSD_ITEM(d_g_usBackupValue);
        }
        AwtoSrcRing(AWTO_SEL_EV_CANCEL, d_g_usBackupValue);
        AwtoSourceClose();
    }
    else if(ucKey == _MENU_KEY_MESSAGE)        // AUTO: take the choice now
    {
        ScalerTimerCancelTimerEvent(_USER_TIMER_EVENT_OSD_DISABLE);
        AwtoSourceTake(AWTO_SYS_BY_SELECTOR);
    }
}

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
