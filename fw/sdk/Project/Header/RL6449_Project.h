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
// ID Code      : RL6449_Project.h No.0000
// Update Note  :
//----------------------------------------------------------------------------------------------------

#if(_PROJECT == _RL6449_PROJECT)

#include "AwtoRegs.h"                                         // generated register / field names (scripts/gen_regnames.py)

// IIC engine status: sub-address or data-in event pending = DDC/CI traffic to service (same layout for IIC_1..3)
#define AWTO_IIC_ATTN                                           (AWTO_F_IIC_1_STATUS_IIC_1_SUB_I | AWTO_F_IIC_1_STATUS_IIC_1_D_IN_I)
#define AWTO_DDCCI_WR_ADDR                                      0x6E    // DDC/CI slave 0x37 as the 8-bit write address
// DDC/CI compatibility (awto-ddc#388, #385). Dahua-original + stock Realtek SDK: 0x60 single low byte, no PIP; no write pacing (RE: re/jxc-4k/ghidra_names_bank5.tsv:20, fw/sdk caps RL6449_Project.h:2208).
#define AWTO_DDCCI_INPUT_SUB                                    0x00    // VCP 0x60 high byte = PIP sub-input; 0 = no PIP window (we have none). TPV/SmartControl reads the low byte either way (docs/ddcci.md).
#define AWTO_DDCCI_WR_PACE_MS                                   110     // #388 drop set-VCP writes < this apart: TPV SmartControl/G-Menu paces to 110-120 ms (prior work, smartcontrol-wine.md:162). Compat pace, NOT a hw limit.
// #385 FE E1 firmware-version reply (SmartControl GetDisplayFWVersion): ASCII build tag from offset 4. SmartControl declares
// 32 bytes, but our reply is capped to the 16-byte DDC engine buffer (AWTO_DDC_CAP_CHUNK ASCII bytes), so a long tag truncates.
#define AWTO_DDCCI_FW_STR_OP                                    0xE1    // opcode byte of the FE E1 firmware-string vendor frame (01 FE E1 E6 06 00)
#define AWTO_SCA_WR_INTRVL_SEL_MASK                             0x0F    // FFF1[3:0] mcu_wr_sca_intrvl_sel (regdb SCA_WR_INTRVL)
#ifndef AWTO_SCA_WR_INTRVL_SEL
#define AWTO_SCA_WR_INTRVL_SEL                                  12      // hardware write pace, same sel at every AWTO_CLOCK_MHZ; eDP FAIL line + OSD port spacing (docs/osd-port-loss.md)
#endif
//--------------------------------------------------
// OSD palette: indices (1-based, ScalerOsdSetColorPalette) and RGB triples (R, G, B)
//--------------------------------------------------
#define AWTO_PAL_N                                              12
#define AWTO_PAL_FIRST                                          1
#define AWTO_PAL_ACCENT                                         1       // Realtek 2014 blue
#define AWTO_PAL_GREY                                           2
#define AWTO_PAL_SURFACE                                        3       // white
#define AWTO_PAL_ALERT                                          4       // diagnostic console only
#define AWTO_PAL_DIAG_TEXT                                      1       // diagnostic look re-uses indices 1..4
#define AWTO_PAL_DIAG_DIM                                       2
#define AWTO_PAL_DIAG_BG                                        3
#define AWTO_PAL_DIAG_ALERT                                     4
#define AWTO_PAL_DIAG_LOG                                       6       // log class normal (#465): tAwtoPal blue pale, unused while the console is up (any screen's open reloads it)
#define AWTO_PAL_DIAG_WARN                                      13      // sync log classes (console only): 1-bit glyph fg is a 4 bit index, 0..15
#define AWTO_PAL_DIAG_TIMING                                    14
#define AWTO_PAL_DIAG_BOOT                                      15
#define AWTO_RGB_REALTEK_BLUE                                   0, 68, 166
#define AWTO_RGB_GREY_AA                                        170, 170, 170
#define AWTO_RGB_WHITE                                          255, 255, 255
#define AWTO_RGB_GREY_49                                        73, 73, 73
#define AWTO_RGB_GREY_6E                                        110, 110, 110
#define AWTO_RGB_BLUE_PALE                                      170, 193, 225
#define AWTO_RGB_BLUE_DEEP                                      0, 45, 111
#define AWTO_RGB_GREY_55                                        85, 85, 85
#define AWTO_RGB_GREY_25                                        37, 37, 37
#define AWTO_RGB_BLUE_STEEL                                     85, 130, 196
#define AWTO_RGB_BLUE_NAVY                                      0, 23, 55
#define AWTO_RGB_BLACK                                          0, 0, 0
#define AWTO_RGB_PHOSPHOR_GREEN                                 0, 255, 65
#define AWTO_RGB_PHOSPHOR_DIM                                   0, 140, 40
#define AWTO_RGB_ALERT_RED                                      255, 50, 50
#define AWTO_RGB_WARN_YELLOW                                    255, 210, 0
#define AWTO_RGB_TIMING_CYAN                                    0, 220, 255
#define AWTO_RGB_LIGHT_GREY                                     211, 211, 211   // CSS lightgray

//--------------------------------------------------
// awto power LED: ONE LED on bLED_ON (P3.5) (Dan 2026-12-02, awto-ddc#95); P3.6 role unknown, held low.
// One owner: the system machine (SysJudge.c SysMachineLed) per state; line "LED: <mode> (<state>)" per change (sync.tsv 1C).
//--------------------------------------------------
#define AWTO_LED_OFF                                            0       // also the sync.tsv 1C arg
#define AWTO_LED_ON                                             1
#define AWTO_LED_BREATHE                                        2
#define AWTO_LED_FLASH                                          3       // flash: ISR breathing off; video flash drives the pin (#403), prepare 0x71 = off, held through ISP (#404)
extern void SysMachineLedNow(void);             // the current state's LED again (flash mode exit)
#define AWTO_LED_PIN(on)                                        { isr_g_ucAwtoLedMode = AWTO_LED_FLASH; bLED_ON = ((on) != 0); }   // flash mode only: video_flash.c / vf_engine.inc (writer copy: no call into a bank that may be mid-rewrite)
#define AWTO_SW_EV_LED                                          0x1C    // LED change: arg AWTO_LED_*, ring value = system state (AWTO_SYS_*)
extern volatile __xdata unsigned char isr_g_ucAwtoLedMode;
extern volatile __xdata unsigned char isr_g_ucAwtoLedPhase;
extern volatile __xdata unsigned char isr_g_ucAwtoLedLevel;
extern volatile __xdata unsigned char isr_g_ucAwtoLedTick;
extern volatile __xdata unsigned char isr_g_ucAwtoLedUp;
extern volatile __xdata unsigned char g_ucAwtoLedPins;  // P3 pin levels (MCU_FFE3, bus value) once per main-loop pass: debug-readable
extern void AwtoLedSet(unsigned char ucMode, unsigned char ucState);    // SysMachineLed only
extern void SysMachineLedBoot(void);
extern void SysMachineLedFlash(void);                         // AWTO_LED_FLASH until the next boot (AwtoNvFlashPrep only)
// Timer2 ticks each millisecond.  The accumulator produces 1 kHz pulse-density PWM;
// brightness moves one step every 16 ms for an approximately 8.2 s breathe cycle.
// Software on purpose: pin 91 has no PWM pin-share option (regdb PIN_SHARE_CTRL35__ADION.p3d5; awto-ddc#265).
#define AWTO_LED_T2ISR()                                        do { \
                                                                    if(isr_g_ucAwtoLedMode == AWTO_LED_BREATHE) { \
                                                                        isr_g_ucAwtoLedPhase += isr_g_ucAwtoLedLevel; \
                                                                        bLED_ON = (isr_g_ucAwtoLedPhase < isr_g_ucAwtoLedLevel); \
                                                                        if(++isr_g_ucAwtoLedTick >= 16) { \
                                                                            isr_g_ucAwtoLedTick = 0; \
                                                                            if(isr_g_ucAwtoLedUp != 0) { \
                                                                                if(isr_g_ucAwtoLedLevel >= 254) { isr_g_ucAwtoLedLevel = 255; isr_g_ucAwtoLedUp = 0; } \
                                                                                else { ++isr_g_ucAwtoLedLevel; } \
                                                                            } else { \
                                                                                if(isr_g_ucAwtoLedLevel <= 1) { isr_g_ucAwtoLedLevel = 0; isr_g_ucAwtoLedUp = 1; } \
                                                                                else { --isr_g_ucAwtoLedLevel; } \
                                                                            } \
                                                                        } \
                                                                    } \
                                                                } while(0)

//--------------------------------------------------
// awto switches for SDK __code compiled out by scripts/keil2sdcc.py WRAPS (#8)
//--------------------------------------------------
#ifdef _AWTO_NEW_SETTINGS                                       // #67 settings registry (awto-rtdfw): ids + reader
#include "AwtoSetIds.h"
extern int set_get(unsigned char ucId);
#define AWTO_SET(n)                                             set_get(AWTO_SET_##n)
extern void AwtoSetInit(void);                                  // hooks: fw/settings/settings_glue.c
extern void AwtoSetLoop(void);
extern __xdata unsigned char g_ucAwtoMenuOn;                    // our menu on screen: service every pass
extern void menu_close(void);                                   // awto-rtdfw menu.c: closes it (saves an edit in progress)
extern __xdata unsigned int g_usAwtoSetLast;
#define AWTO_SET_LOOP_MS                                        20      // settings / mailbox service period (derived: below key-repeat 0.5 s and host polling)
#define AWTO_SET_LOOP()                                         { if((g_ucAwtoMenuOn != 0) || ((unsigned int)(isr_g_stAwtoDiag.usT2Isr - g_usAwtoSetLast) >= AWTO_SET_LOOP_MS)) { AwtoSetLoop(); } }
extern unsigned int AwtoAudioGain(unsigned char ucV);          // volume % -> DVC gain (fw/settings/settings_glue.c)
#define AWTO_AUDIO_HOLD()                                       ((SysModeGetModeState() != _MODE_STATUS_ACTIVE) && (SysModeGetModeState() != _MODE_STATUS_DISPLAY_SETTING))
extern void AwtoMenuForget(void);
// #151 one store: the SDK EEPROM emulation. SDK saves are deferred (item dirty) and written by the flush gate (fw/nvram/nv_gate.c)
typedef struct
{
    unsigned char ucMagic;                                      // 'N' once AwtoSetInit ran
    unsigned char ucMask;                                       // dirty items (AWTO_NV_*)
    unsigned char ucWhy;                                        // last flush: AWTO_NV_WHY_*
    unsigned char ucInDdc;                                      // flash ops seen inside a DDC/CI handler (must stay 0)
    unsigned int usDefer;                                       // SDK item saves deferred
    unsigned int usFlush;                                       // flushes
    unsigned int usItemWr;                                      // items programmed (after the SDK's unchanged check)
    unsigned int usOps;                                         // flash halt ops: page programs + sector erases
    unsigned int usStable;                                      // gate inputs at the last service: stable ms, DDC/CI idle ms
    unsigned int usDdcIdle;
    unsigned int usErase;                                       // sector erases (of usOps)
    unsigned int usBytes;                                       // bytes programmed (UserCommonFlashWrite lengths)
} StAwtoNv;
extern __xdata StAwtoNv g_stAwtoNv;
extern __xdata unsigned char g_ucAwtoNvDdc;                     // a DDC/CI request since the last service
extern __xdata unsigned char g_ucAwtoNvInDdc;                   // inside the DDC/CI handler now
extern __xdata unsigned char g_ucAwtoNvSwitch;                  // an input switch since the last service
extern void AwtoNvLoad(void);                                   // AwtoSetInit: aux rows, stored input
extern unsigned char AwtoNvPendingColor(unsigned char ucType); // pending User gains take precedence over flash
extern void AwtoNvService(void);                                // AwtoSetLoop: the flush gate
extern void AwtoNvFlush(void);                                  // power-off / saving entry: write all dirty items now
extern void AwtoNvFlashPrep(void);                              // test cmd AWTO_TC_FLASH_PREP: save all now, LED 'flash in progress', g_ucAwtoFlashPrep++
extern void AwtoNvResetFlush(void);                             // test cmd 0x4C / 0x4E: dirty items now (none = no write), then the hang (#486)
extern __xdata unsigned char g_ucAwtoFlashPrep;                 // prepare-for-flash runs completed (the host waits for a change)
extern void AwtoNvCommitSel(void);                              // source selector choice: input saved at the gate, card
#define AWTO_NV_SYS                                             0x01
#define AWTO_NV_OSD                                             0x02
#define AWTO_NV_BRI                                             0x04
#define AWTO_NV_CT                                              0x08
#define AWTO_NV_SIX                                             0x10
#define AWTO_NV_PANEL                                           0x20    // pending only: written at power off / saving entry (#151 I)
#define AWTO_NV_AUX                                             0x40
#define AWTO_NV_DCAL                                            0x80    // delay calibration result of this image (#243)
#define AWTO_SAVE_CARD_MS                                       1000    // "Saving to memory" readable once (derived: one glance)
#define AWTO_NV_ITEM_WR()                                       { g_stAwtoNv.usItemWr++; AWTO_NV_IN_DDC(); }
#define AWTO_NV_OP()                                            { g_stAwtoNv.usOps++; AWTO_NV_IN_DDC(); }
#define AWTO_NV_BYTES(n)                                        { g_stAwtoNv.usBytes += (n); }
#define AWTO_NV_IN_DDC()                                        { if(g_ucAwtoNvInDdc != 0) { g_stAwtoNv.ucInDdc++; } }   // must stay 0
#define AWTO_NV_AUX_ID                                          0x40    // SDK item ids of the aux block (registry rows without an SDK field)
#define AWTO_NV_AUX_ITEMS                                       ((AWTO_SET_AUX_MAX + 13) / 14)
#define AWTO_NV_DCAL_ID                                         (AWTO_NV_AUX_ID + AWTO_NV_AUX_ITEMS)    // SDK item: image id 4 B + 5 cal words (#243)
#define AWTO_NV_DCAL_LEN                                        14
#define AWTO_NV_DCAL_ID_LEN                                     4
// Gate (Dan 2026-11-20, #151): a flash op halts the CPU 80-600 ms (no DDC/CI, AUX, TMDS ISR, tick), so a deferred write waits for quiet
// Waits for: no DDC/CI request, no input switch, no link training / sync, no power transition (host DDC/CI polling windows, source link events)
#define AWTO_NV_STABLE_MS                                       10000   // ACTIVE and unchanged this long (Dan); expiry: gate input satisfied
#define AWTO_NV_DDC_IDLE_MS                                     10000   // since the last DDC/CI request (Dan); expiry: gate input satisfied
#define AWTO_NV_FORCE_MS                                        60000   // first dirty -> written at the latest (Dan); expiry: forced write, sync row D4 12
#define AWTO_NV_FORCE_STABLE_MS                                 3000    // forced write still needs ACTIVE this long (past link training / sync; the pre-#151 stable window)
#define AWTO_NV_SAVE_MS                                         2000    // after the last change: one write per slider drag (derived)
#define AWTO_NV_EL_MAX_MS                                       100     // gate ages per service call at most this (5 x AWTO_SET_LOOP_MS)
#define AWTO_NV_WHY_GATE                                        1
#define AWTO_NV_WHY_FORCED                                      2
#define AWTO_NV_WHY_POWER                                       3
#define AWTO_NV_WHY_CLOSE                                       4
#define AWTO_NV_WHY_TEST                                        5
#define AWTO_NV_WHY_SNAP                                        6       // a second BriCon / ColorProc item while one waited
#define AWTO_NV_WHY_DDC                                         7       // DDC/CI save current settings (MCCS 0x0C, VCP 0xE3 = 2)
#define AWTO_NV_WHY_FLASH                                       8       // prepare for flash (AWTO_TC_FLASH_PREP): every dirty item and panel time (#404)
#define AWTO_NV_WHY_RESET                                       9       // test cmd 0x4C / 0x4E reset: dirty items before the hang (#486)
// Flush result line (AWTO_SYNC_EV_NV, arg AWTO_NV_LOG_ARG(why), fmt nvw): value = deltas across the flush, saturating
// [31:27] items written by group (AWTO_NV_LOG_G_*) | [26:25] erases | [24:19] programs | [18:9] bytes | [8:0] ms (AwtoMs tick)
#define AWTO_NV_LOG_ARG(why)                                    (0x10 + (why))
#define AWTO_NV_LOG_FLUSH(why)                                  (0x30 + (why))  // flush line: why + result (fmt nvw), one line (#359)
#define AWTO_NV_LOG_G_SYS                                       0x01    // SDK system data
#define AWTO_NV_LOG_G_OSD                                       0x02    // SDK OSD user data (2 items)
#define AWTO_NV_LOG_G_COLOUR                                    0x04    // SDK BriCon / ColorProc / SixColor items
#define AWTO_NV_LOG_G_PANEL                                     0x08    // SDK panel used time
#define AWTO_NV_LOG_G_AUX                                       0x10    // awto aux block (items AWTO_NV_AUX_ID..) + delay cal item (#243: [31:27] full)
#define AWTO_NV_LOG_ER_MAX                                      3
#define AWTO_NV_LOG_PR_MAX                                      63
#define AWTO_NV_LOG_B_MAX                                       1023
#define AWTO_NV_LOG_MS_MAX                                      511
extern void menu_key(unsigned char ucKey);                      // awto-rtdfw menu.h: key numbers = SDK key messages 0..3
extern void menu_open(void);
extern unsigned char menu_active(void);
extern __xdata unsigned char g_ucAwtoKeyHold;
extern unsigned char AwtoKeyHold(void);
#define AWTO_KEY_HOLD()                                         ((g_ucAwtoKeyHold != 0) ? AwtoKeyHold() : 0)
#endif
// #65 step 1 drops: _OFF = SDK __code compiled out (scripts/keil2sdcc_drops.py)
#define _AWTO_FACTORY                                           _ON     // RTD factory menu (RTDFactoryMode/Function); Dan: kept (needed), port to open __code later
#define _AWTO_GAMMA_ALL                                         _ON     // _OFF = 1.8/2.0/2.4 OSD gamma options alias the 2.2 LUT; Dan: all kept
#ifndef _AWTO_TMDS_MEASURE_ACCEPT                                // build -D overrides (A/B)
#define _AWTO_TMDS_MEASURE_ACCEPT                               _OFF    // _ON = HDMI search accepts a port only once its timing measures (A/B for the predetect flaps, #162)
#endif
#define _AWTO_DP_PHYCTS                                         _ON     // DP PHY compliance (CTS) process; Dan: kept
// _AWTO_FLASH_ALL: RL6449_Gen_Option.h (the Lib flash code sees it there too)
// Boot-stage + timing diag block (#23): 48 B at 0xF6D0, outside the linker's XDATA range (fw_build.py XRAM end).
// Layout (SDCC little-endian: low byte first): docs/diag-block.md, scripts/rtd_diag.py. Read over debug slave 0x35.
// Delay measurement (health check of the compile-time loop counts, docs/delay-audit.md)
// u16 fields of the diag block: 10 ms = 292 k counts and 550 ms = 16.1 M counts at 29233 counts / ms (350.8 MHz) must fit 65535;
// scripts/rtd_diag.py XMS_SHIFT / T3_SHIFT carry the same values
#define AWTO_DIAG_XMS_SHIFT                         4
#define AWTO_DIAG_T3_SHIFT                          10
typedef struct
{
    unsigned char ucMagic0;                     // 'A'
    unsigned char ucMagic1;                     // 'D'
    unsigned char ucVersion;                    // 1; 2 = debug slave block read 0x3C (#38)
    unsigned char ucStage;                      // last stage reached (1..8, monotonic)
    unsigned int usStageMs[8];                  // d_isr_g_usTimerCounter (1 ms) at first entry of stage n
    unsigned int usHeartbeat;                   // main-loop passes
    unsigned int usT2Isr;                       // Timer2 ISR entries
    unsigned int usEx1Isr;                      // EXINT1 (DDC-CI/debug) ISR entries
    unsigned char ucDelay5usN;                  // d_g_ucDelay5usN_Base seen by the self-test
    unsigned int usDelayXms10;                  // 10 ticks of ScalerTimerDelayXms, Timer2 counts >> AWTO_DIAG_XMS_SHIFT
    unsigned int usDelay5us10;                  // 10 x ScalerDelay5us(), raw Timer2 counts, EA off
    unsigned char ucRcap2h;                     // RCAP2H at the test: tells XTAL from M2PLL reload
    unsigned int usDelayXus100;                 // DELAY_XUS(100), raw Timer2 counts, EA off
    unsigned int usDelayXusIsr100;              // DELAY_XUS_EXINT(100), raw counts
    unsigned int usDelay5usIsr10;               // 10 x DELAY_5US_EXINT(), raw counts
    unsigned int usT3Wait64;                    // whole panel T3 wait (test included), Timer2 counts >> AWTO_DIAG_T3_SHIFT
    unsigned char ucTestCmd;                    // OSD test command, written over I2C, applied + cleared in main loop (#33)
    unsigned char ucDelayOvh;                   // empty snapshot pair of the delay cal, raw Timer2 counts (255 = more): masked-section lengths (#309)
    unsigned int usLoopRate;                    // main-loop passes in the last ~1 s (#34)
    unsigned char ucOsdOfsState;                // offsetof(StructOsdInfo, usOsdState): g_stOsdInfo layout moves with _DP_DEBUG_MSG (#37)
    unsigned char ucOsdOfsEvent;                // offsetof(StructOsdInfo, ucOsdEventMsg)
    unsigned char ucOsdOfsKey;                  // offsetof(StructOsdInfo, ucOsdKeyMessage)
    unsigned char ucHold;                       // #28 held test visuals: bit1 debug pop-up / console (0x26), bit0 info card (0x72); 0x27 clears
} StAwtoDiag;
typedef char AwtoDiagSizeCheck[(sizeof(StAwtoDiag) == 48) ? 1 : -1];
#ifdef _AWTO_DIAG_DEFINER
volatile __xdata __at(0xF6D0) StAwtoDiag isr_g_stAwtoDiag;
#else
extern volatile __xdata __at(0xF6D0) StAwtoDiag isr_g_stAwtoDiag;
#endif
// Watchdog + crash canary (#131, #138, docs/watchdog.md): 32 B at 0xF6B0, outside the linker XDATA range (fw_build.py XRAM end),
// so neither the crt nor AwtoDiagInit clears it. Bytes only: same layout in LE and BE images (host: scripts/rtd_crash.py).
#define _AWTO_WDT                                               _ON
typedef struct
{
    unsigned char ucMagic0;                     // 'W'; host clear = write 0 here
    unsigned char ucMagic1;                     // 'D'
    unsigned char ucVersion;                    // 2 (#138: hardware watchdog only)
    unsigned char ucCause;                      // AWTO_WDT_C_* of the last bite
    unsigned char ucBites;                      // watchdog warnings captured since the record was cleared (stops at 255)
    unsigned char ucWarm;                       // other warm resets (no capture: hardware reset, ISP 0xEE), stops at 255
    unsigned char ucPcHi;                       // interrupted PC = return address stacked by the WDT warning interrupt
    unsigned char ucPcLo;
    unsigned char ucBank;                       // __bs_cur at the interrupt: __code bank of a PC >= 0x5000
    unsigned char ucSp;                         // SP before the interrupt
    unsigned char ucPsw;
    unsigned char ucAcc;
    unsigned char ucB;
    unsigned char ucDph;
    unsigned char ucDpl;
    unsigned char ucRetHi;                      // top word of the interrupted stack (a caller's return address, if any)
    unsigned char ucRetLo;
    unsigned char ucStage;                      // isr_g_stAwtoDiag.ucStage
    unsigned char ucMode;                       // mode state (_MODE_STATUS_*)
    unsigned char ucHbHi;                       // isr_g_stAwtoDiag.usHeartbeat
    unsigned char ucHbLo;
    unsigned char ucUpHi;                       // d_isr_g_usTimerCounter, ms (wraps at 65.5 s)
    unsigned char ucUpLo;
    unsigned char ucPassAgeHi;                  // ms since the last main-loop pass, at the warning (wraps at 65.5 s)
    unsigned char ucPassAgeLo;
    unsigned char ucCheck;                      // AWTO_WDT_SEED ^ bytes 0..24: record valid
    unsigned char ucBoot;                       // live from here (not in ucCheck): AWTO_WDT_B_*
    unsigned char ucPassHi;                     // d_isr_g_usTimerCounter at the last main-loop pass
    unsigned char ucPassLo;
    unsigned char ucMaxPass;                    // longest main-loop pass this boot, x32 ms (255 = 8.1 s or more)
    unsigned char ucMaxPoke;                    // longest gap between watchdog pokes this boot, x32 CNT3 = 4.58 ms (255: >= 586 ms)
    unsigned char ucProbe;                      // AWTO_WDT_P_*: test cmd 0x49 / 0x4F result (kept over resets)
} StAwtoWdt;
typedef char AwtoWdtSizeCheck[(sizeof(StAwtoWdt) == 32) ? 1 : -1];
#ifdef _AWTO_DIAG_DEFINER
volatile __xdata __at(0xF6B0) StAwtoWdt isr_g_stAwtoWdt;
#else
extern volatile __xdata __at(0xF6B0) StAwtoWdt isr_g_stAwtoWdt;
#endif
// Reset-vector snapshot (#29 / #138): crt_rtd_startup copies these before any init, 20 B no-init at 0xF69C (rtd_crash.py --snap).
// 'R' 'S', SFRs EICON PCON EXIF CKCON IE EIE IP EIP, XFRs FFEA FFEB FFAA FFAB FFAC FFAD FFE0 FFED FFEE, P0_01. Reset-cause search.
#ifdef _AWTO_DIAG_DEFINER
volatile __xdata __at(0xF69C) unsigned char g_stAwtoSnap[20];
#else
extern volatile __xdata __at(0xF69C) unsigned char g_stAwtoSnap[20];
#endif
// TEST knob "backlight on delay" (docs/bl-delay-sweep.md): 5 B no-init XDATA at 0xF697, kept over a warm reset, RAM only (never NVRAM).
// Valid = magic + check + ref < 3; else off (default behaviour). Host writes it over debug slave 0x35 (scripts/bl_sweep.py).
#define AWTO_BLK_ADDR                                           0xF697
#define AWTO_BLK_MAGIC                                          0x4C
#define AWTO_BLK_SEED                                           0xB5    // check byte = seed ^ magic ^ ms lo ^ ms hi ^ ref
#define AWTO_BLK_MAX_MS                                         2000    // larger = invalid (garbage in cold RAM)
#define AWTO_BLK_REF_ACTIVE                                     0       // delay counts from ACTIVE (display set, panel video ready)
#define AWTO_BLK_REF_STREAM                                     1       // ... from the eDP stream on (link trained, VIDEO state)
#define AWTO_BLK_REF_POWERUP                                    2       // ... from the panel-up (boot / wake: backlight "wanted")
#define AWTO_BLK_REF_N                                          3
#define AWTO_BLK_REF_MAX_MS                                     5000    // no reference event within this from wanted: pin on anyway (E3 row)
#ifdef _AWTO_DIAG_DEFINER
volatile __xdata __at(0xF697) unsigned char g_aucAwtoBlKnob[5];     // magic, ms lo, ms hi, ref, check
#else
extern volatile __xdata __at(0xF697) unsigned char g_aucAwtoBlKnob[5];
#endif
#define AWTO_WDT_REC_N                                          25      // bytes under ucCheck
#define AWTO_WDT_SEED                                           0xA5
#define AWTO_WDT_C_STALL                                        1       // pokes stopped: no main-loop pass and no bounded loop
#define AWTO_WDT_C_TMODE                                        0x40    // or-ed: built with AWTO_WDT_MODE = AWTO_WDT_TIMER_IRQ
#define AWTO_WDT_C_TEST                                         0x80    // or-ed: hang requested by test cmd 0x4C..0x4E
#define AWTO_WDT_B_BITE                                         0x02    // set by the bite, read by the next boot
#define AWTO_WDT_B_TEST                                         0x04    // test hang armed
#define AWTO_WDT_B_NEW                                          0x08    // record from a bite not yet shown on the console
#define AWTO_WDT_B_WARM                                         0x10    // this boot: warm reset without a capture
#define AWTO_WDT_B_COLD                                         0x20    // this boot: RAM canary gone (power-up / brown-out)
// Boot RAM canary (#138 q9): the diag block header ('A' 'D' 1|2) every boot writes and no reset clears (outside the crt clear)
#define AWTO_BOOT_CANARY()                                      ((isr_g_stAwtoDiag.ucMagic0 == 'A') && (isr_g_stAwtoDiag.ucMagic1 == 'D') && \
                                                                 ((isr_g_stAwtoDiag.ucVersion == 1) || (isr_g_stAwtoDiag.ucVersion == 2)))
#define AWTO_WDT_B_AFTER                                        0x40    // this boot follows a captured bite
#define AWTO_WDT_B_PROBE                                        0x80    // this boot follows a probe reset (test cmd 0x49 / 0x4F)
#define AWTO_WDT_B_HWWDT                                        0x01    // this boot: warm, AWTO_WDT_P_EARLY was set (was LVR: P0_01[6] reads 0
                                                                        // after every reset, #131 unit 2; raw value in the snapshot)
// Boot reason (#29): AwtoBootReason, the first sync-log line. Canary only: no reset-cause flag in DW8051 or RL6449 (docs/watchdog.md)
#define AWTO_BOOT_COLD                                          1
#define AWTO_BOOT_BITE                                          2       // value: cause << 24 | bank << 16 | PC
#define AWTO_BOOT_WARM                                          3       // no capture, no evidence: host ISP 0xEE, or a WDT reset with interrupts dead
#define AWTO_BOOT_PROBE                                         4
#define AWTO_BOOT_HWWDT                                         5       // no capture, but an early threshold IRQ came: hardware watchdog
#define AWTO_WDT_P_TIMER                                        0x01    // probe in timer mode (0x4F); else normal mode (0x49)
#define AWTO_WDT_P_ARMED                                        0x02    // probe running (a reset while set = the probe's reset)
#define AWTO_WDT_P_IRQ                                          0x04    // the threshold IRQ came (no pokes, CNT3 = AWTO_WDT_PROBE_THR)
#define AWTO_WDT_P_RESET                                        0x08    // the chip reset (CNT1 = 1) during the probe
#define AWTO_WDT_P_NORESET                                      0x10    // no reset within AWTO_WDT_PROBE_MS
#define AWTO_WDT_P_WDTI                                         0x20    // DW8051 EICON[3] WDTI set: Realtek's WDT also drives the core wdti
#define AWTO_WDT_P_EARLY                                        0x40    // a threshold IRQ before the warning since the last main pass (pokes
                                                                        // stopped > 439 ms); kept over the reset: hardware-WDT evidence
// Main-loop pacing (docs/main-loop-pacing.md): 0 = free-running loop. N > 0 (default 4): after a pass, idle (PCON.IDL) until the first of:
// N ms since the previous pass, a wake bit (EXINT0 / EXINT1 / Timer0 ISR, software), the earliest timer-event deadline, the next key
// sample, the next settings-loop service. AwtoLoopBusy() != 0 (saver, OSD / console drawing, key down, DDC/CI deferred, mode / power steps): no sleep.
// Idle wakes on every IRQ (Timer2 1 ms at most): a wake bit set between the check and the IDL write waits for that tick (<= 1 ms).
#ifndef AWTO_LOOP_PACING
#define AWTO_LOOP_PACING                                        4
#endif
#if(AWTO_LOOP_PACING > 0)
extern volatile bit d_isr_g_bWkEx0;
extern volatile bit d_isr_g_bWkEx1;
extern volatile bit d_isr_g_bWkT0;
extern volatile bit d_g_bWkSw;
// last 1 s window: passes, sleep per mille, worst busy pass in 1/16 ms, passes without sleep (busy hook) per mille, IDL exits, passes ended by a wake bit
typedef struct { unsigned int usPasses; unsigned int usSleepPm; unsigned int usWorstQ4; unsigned int usHoldPm; unsigned int usIdles; unsigned int usWkIsr; } StAwtoHead;
extern __xdata StAwtoHead g_stAwtoHead;
extern void AwtoLoopPace(void);
extern unsigned char AwtoLoopBusy(void);
extern unsigned char AwtoConBusy(void);
extern unsigned int SysTimerNextEventMs(void);
extern unsigned int AwtoKeyDueMs(void);
#define AWTO_LOOP_PACE()                                        AwtoLoopPace()
#define AWTO_ISR_WAKE(src)                                      (d_isr_g_bWk##src = 1)
#define AWTO_WAKE_SW()                                          (d_g_bWkSw = 1)
#else
#define AWTO_LOOP_PACE()
#define AWTO_ISR_WAKE(src)
#define AWTO_WAKE_SW()
#endif
// One hardware watchdog (#138). Counters: CNT2 / 2048 XTAL -> CNT3 (143.0 us, wraps 585.9 ms) -> CNT1 (wraps).
// Poke = FFEA[6] clr_wdt: every main-loop pass and inside bounded loops only (rule: no unbounded loop around a poking wait).
// Warning = threshold IRQ at CNT1 = N - 1, CNT3 = THR (earlier matches return): capture, then sof_rst. Reset = CNT1 = N.
#define AWTO_WDT_NORMAL_IRQ                                     1       // normal mode: unit 2 (2026-11-11, probe 0x49): NO threshold IRQ
#define AWTO_WDT_TIMER_IRQ                                      2       // timer mode: unit 2 (probe 0x4F): IRQ fires, CNT1 overflow resets
#ifndef AWTO_WDT_MODE
#define AWTO_WDT_MODE                                           AWTO_WDT_TIMER_IRQ
#endif
// #150: FFEA[5] sf_hlt_wdt_en stops the counter while the MCU is halted on an SPI-flash common instruction (erase, program,
// WRSR: up to 200 ms each, no __code runs, no pokes). 0 = off (diagnostic build: AWTO_NV_EV then measures the halts)
#ifndef AWTO_WDT_HALT_FLASH
#define AWTO_WDT_HALT_FLASH                                     1
#endif
// Warning = 1.25 x the worst poke gap measured on unit 3 (#138 q2, Dan 2026-12-08; docs/watchdog.md), reset at N = 1
#ifndef AWTO_WDT_N
#define AWTO_WDT_N                                              1       // reset at 585.9 ms without a poke
#endif
#ifndef AWTO_WDT_THR
#define AWTO_WDT_THR                                            0x138   // warning at 312 x 0.143 = 44.6 ms
#endif
#define AWTO_WDT_CNT3_XTAL                                      2048    // crystal clocks per CNT3 count (CNT2 / 2048 = 143 us)
#define AWTO_WDT_CNT3_WRAP                                      4096    // CNT3 is 12 bit
#define AWTO_WDT_WARN_MS                                        (((unsigned long)AWTO_WDT_THR * AWTO_WDT_CNT3_XTAL + _EXT_XTAL / 2) / _EXT_XTAL)
#define AWTO_WDT_RESET_MS                                       (((unsigned long)AWTO_WDT_N * AWTO_WDT_CNT3_WRAP * AWTO_WDT_CNT3_XTAL + _EXT_XTAL / 2) / _EXT_XTAL)
#define AWTO_WDT_N_BOOT_FIELD                                   (_BIT2 | _BIT1 | _BIT0)   // CNT1 N field at ScalerMcuInitial: N = 8 until ScalerTimerWDInitial
#define AWTO_WDT_PROBE_THR                                      0x100   // probe: IRQ expected 36.6 ms after the clear, reset at 585.9 ms (N = 1)
#define AWTO_WDT_PROBE_MS                                       1500    // probe: reset expected by 586 ms; N + 1 wraps (1172) x 1.25 -> 1.5 s
#define AWTO_WDT_FRAME                                          16      // WDT / Timer2 ISR: 2 B PC + 14 pushes (crash_sim_test checks)
#define AWTO_XFR(a)                                             (*(volatile __xdata unsigned char *)(a))
// SPI flash read tune FF6C[5:2] (AWTO_FLASH_* in Project_Option.h); FFE9 F2 divider (flash second stage)
#define AWTO_FLASH_DLY_LSB                                      (AWTO_F_READ_INSTRUCTION_SI_DLY_SEL & -AWTO_F_READ_INSTRUCTION_SI_DLY_SEL)
#define AWTO_FLASH_TUNE_MASK                                    (AWTO_F_READ_INSTRUCTION_LATCH_SO_RISE | AWTO_F_READ_INSTRUCTION_DRIVE_SI_FALL | AWTO_F_READ_INSTRUCTION_SI_DLY_SEL)
#define AWTO_FLASH_TUNE(rise, drive, dly)                       ((((rise) != 0) ? AWTO_F_READ_INSTRUCTION_LATCH_SO_RISE : 0) | (((drive) != 0) ? AWTO_F_READ_INSTRUCTION_DRIVE_SI_FALL : 0) | ((dly) * AWTO_FLASH_DLY_LSB))
#define AWTO_FLASH_TUNE_FAST                                    AWTO_FLASH_TUNE(AWTO_FLASH_LATCH_RISE, AWTO_FLASH_DRIVE, AWTO_FLASH_DELAY)
#define AWTO_FLASH_TUNE_SLOW                                    AWTO_FLASH_TUNE(AWTO_FLASH_SLOW_LATCH_RISE, AWTO_FLASH_SLOW_DRIVE, AWTO_FLASH_SLOW_DELAY)
// FF6C written with the slow MOVX cycle (SDK flash-register rule, harmless at stock clocks)
#define AWTO_FLASH_TUNE_SET(v)                                  do { CKCON = ((CKCON & ~(_BIT2 | _BIT1 | _BIT0)) | _CKCON_MOVX_9_CYCLE); \
                                                                     MCU_FF6C_READ_INSTRUCTION = ((MCU_FF6C_READ_INSTRUCTION & ~AWTO_FLASH_TUNE_MASK) | (v)); \
                                                                     CKCON = ((CKCON & ~(_BIT2 | _BIT1 | _BIT0)) | _CKCON_MOVX_DEFAULT_CYCLE); } while(0)
extern void AwtoFlashWrBegin(void);
extern void AwtoFlashWrEnd(void);
extern void AwtoFlashWindowCheck(void);
extern void AwtoFlashWren(unsigned char ucBank, unsigned char ucPage);   // ScalerCommonNVRam.c: SDK WREN / WRDis, no WRSR on MX25L8006E
extern void AwtoFlashWrDis(void);
extern void AwtoFlashOpenBoot(void);
#define AWTO_FLASH_SR_PROT                                      0x9C    // MX25L8006E SRWD | BP2..0: kept 0 (block protect off, Dan 2026-12-02)
#if(_AWTO_WDT == _ON)
extern volatile __data unsigned char d_isr_bs_cur;           // fw/sdcc/bank.asm bank shadow
extern void AwtoWdtInit(void);
extern unsigned char AwtoBootReason(void);
extern unsigned long AwtoBootValue(void);
extern void AwtoWdtIrq(unsigned char ucSp, unsigned char ucBank);
extern void AwtoWdtHang(unsigned char ucHow);
extern void AwtoWdtProbe(unsigned char ucTimer);
extern bit AwtoWdtValid(void);
extern void AwtoOsdWdtLines(void);
extern void ScalerTimerWDInitial(void);
#define AWTO_WDT_IRQ()                                          AwtoWdtIrq(SP, d_isr_bs_cur)
// clr_wdt latches the old counters: FFAC = CNT3[11:5], FFAD = CNT1 -> the gap this poke ended, for ucMaxPoke + the site (#150)
#define AWTO_WDT_POKE(site)                                     AwtoWdtPoke(site)
// Stall classes (#281): longest poke gap per class, by the site that ended it, from the counters the poke latches (CNT3 / CNT2, xtal clock):
// gap = (FFAC << 9 | FFAB << 1 | FFAA >> 7) x 8.94 us (128 xtal clocks), 16 bit = up to 586 ms. Host: scripts/mon_decode.py, health `monitor` row.
#define AWTO_STALL_MAIN                                         0       // ended by the main-loop pass poke
#define AWTO_STALL_WAIT                                         1       // ScalerTimerDelayXms / polling / event wait / message wait
#define AWTO_STALL_FLASH                                        2       // flash write-enable .. sector write (flash halts the MCU during erase / program)
#define AWTO_STALL_OTHER                                        3       // OSD string, console line, stack check, ...
#define AWTO_STALL_N                                            4
#define AWTO_STALL_UNIT_NS                                      8938    // 128 / 14.318 MHz
typedef struct
{
    unsigned int usGap[AWTO_STALL_N];           // longest gap this boot, x 8.94 us
    unsigned char ucSite[AWTO_STALL_N];         // AWTO_WDT_S_* that ended it
} StAwtoStall;
extern volatile __xdata StAwtoStall g_stAwtoStall;
extern void AwtoWdtPoke(unsigned char ucSite);
// poke sites (g_ucAwtoPokeSite: which one ended the longest gap; rtd_crash.py SITES)
#define AWTO_WDT_S_PASS                                         1       // main-loop pass
#define AWTO_WDT_S_DELAY                                        2       // ScalerTimerDelayXms
#define AWTO_WDT_S_POLL                                         3       // ScalerTimerPollingFlagProc
#define AWTO_WDT_S_EVENT                                        4       // ScalerTimerWaitForEvent
#define AWTO_WDT_S_MSG                                          5       // AwtoMsgWait
#define AWTO_WDT_S_WREN                                         6       // ScalerFlashWREN
#define AWTO_WDT_S_WRDIS                                        7       // ScalerFlashWRDis
#define AWTO_WDT_S_WRPROT                                       8       // ScalerFlashWRProtect
#define AWTO_WDT_S_FREAD                                        9       // ScalerFlashRead
#define AWTO_WDT_S_FWRITE                                       10      // ScalerFlashWrite sector part
#define AWTO_WDT_S_OSDSTR                                       11      // OsdPropPutString character
#define AWTO_WDT_S_APP                                          12      // extra app work loop (fw/apps, AwtoAppFeed; docs/extra-apps.md)
#define AWTO_WDT_S_VFENGINE                                     13      // video-flash writer copy (fw/test/vf_engine.inc, EA = 0): per burst / page / erase, and its halt after a failed image write
#define AWTO_WDT_S_CONLINE                                      14      // AwtoConLogSync console log line (#165)
#define AWTO_WDT_S_STACK                                        15      // halted after a stack canary hit (AwtoStackCheck)
// Stack canary (#203): free stack (SP at main entry .. 0xFF) painted at boot; the main loop advances a high-water mark over
// overwritten bytes; reaching the guard zone (last 16 B: a push past 0xFF wraps into register bank 0) is fatal.
#define AWTO_STACK_TOP                                          0xFF
#define AWTO_STACK_GUARD                                        0xF0
#define AWTO_STACK_PAINT                                        0x5C
#define AWTO_TC_STACK_DEEP                                      0x3F    // test cmd: recurse into the guard zone
extern volatile __xdata unsigned char g_ucAwtoStackHigh;      // highest stack byte written since boot (IRAM address)
extern volatile __xdata unsigned char g_ucAwtoStackFatal;     // 1 = canary hit, main halted on the fatal screen
void AwtoStackFatal(unsigned char ucHigh);
extern void AwtoStackPaint(void);
extern void AwtoStackCheck(void);
extern volatile __xdata unsigned char g_ucAwtoPokeSite;
extern volatile __xdata unsigned char g_ucAwtoPokeFrom;    // site of the poke that started that gap (#150)
extern volatile __xdata unsigned char g_ucAwtoPokeLast;    // site of the last poke
#define AWTO_WDT_PASS_AT()                                      ((((unsigned int)isr_g_stAwtoWdt.ucPassHi) << 8) | isr_g_stAwtoWdt.ucPassLo)
// ScalerTimerCheckTimerEvent rebases d_isr_g_usTimerCounter to 0 at usAt: move the pass anchor by the same step (#138: a rebase
// from above 32.8 s read as a ~17 s pass). Wraps below 0 on purpose: usNow - anchor stays the true gap.
#define AWTO_WDT_REBASE(usAt)                                   do { unsigned int usA_ = AWTO_WDT_PASS_AT() - (usAt); \
                                                                     isr_g_stAwtoWdt.ucPassHi = (unsigned char)(usA_ >> 8); isr_g_stAwtoWdt.ucPassLo = (unsigned char)usA_; } while(0)
#define AWTO_WDT_FEED(site)                                     AWTO_WDT_POKE(site) // inside a bounded loop (docs/watchdog.md table)
#define AWTO_WDT_PASS(usNow)                                    do { unsigned int usG_ = (usNow) - AWTO_WDT_PASS_AT(); \
                                                                     usG_ = (usG_ >= 0x8000) ? 0 : (((usG_ >> 5) > 0xFF) ? 0xFF : (usG_ >> 5)); \
                                                                     if((unsigned char)usG_ > isr_g_stAwtoWdt.ucMaxPass) { isr_g_stAwtoWdt.ucMaxPass = (unsigned char)usG_; } \
                                                                     isr_g_stAwtoWdt.ucPassHi = (unsigned char)((usNow) >> 8); isr_g_stAwtoWdt.ucPassLo = (unsigned char)(usNow); \
                                                                     isr_g_stAwtoWdt.ucProbe &= ~AWTO_WDT_P_EARLY; AWTO_WDT_POKE(AWTO_WDT_S_PASS); } while(0)
// After a bite the console opens by itself once the screen has been settled this long: the SDK's mode pop-up is drawn within
// one main-loop pass of the mode change (sim max pass < 4 checks = 800 ms) x 1.25; expiry = open the console (AwtoWdtShow)
#define AWTO_WDT_SHOW_MS                                        1000
extern void AwtoWdtShow(void);
#define AWTO_WDT_SHOW()                                         do { if((isr_g_stAwtoWdt.ucBoot & AWTO_WDT_B_NEW) != 0) { AwtoWdtShow(); } } while(0)
#else
#define AWTO_WDT_IRQ()
#define AWTO_WDT_POKE(site)
#define AWTO_WDT_FEED(site)
#define AWTO_WDT_PASS(usNow)
#define AWTO_WDT_REBASE(usAt)
#define AWTO_WDT_SHOW()
#define AwtoOsdWdtLines()
#endif
// Interrupt priority (IP), named policy values, docs/watchdog.md "IP in the power-saving window": bit 7 = WD warning (high), bit 5 = Timer2, bit 0 = EXINT0.
#define AWTO_IP_NORMAL                                          0xA0    // WD warning + Timer2 high, EXINT0 low
#define AWTO_IP_PS_WINDOW                                       0x81    // WD warning + EXINT0 high, Timer2 low (DP AUX handling in power saving)
// #138: WD-timer protocol events on Timer0 (fw/timer/t0ev.c)
extern void AwtoT0EvIsr(void);
extern void AwtoT0EvClock(void);
#ifdef _AWTO_T0EV_TEST          // sim / bench image (-D _AWTO_T0EV_TEST, wdt_test t0_* / prio_*): test cmds 0x24..0x2F, 0x5A..0x5F and the EXINT0 hook
extern void AwtoT0EvTest(unsigned char ucHow);
extern void AwtoT0EvTestIsr(void);
extern volatile __xdata unsigned char isr_g_ucAwtoT0Test;
#define AWTO_T0EV_EXINT0()                                      do { if(isr_g_ucAwtoT0Test != 0) { AwtoT0EvTestIsr(); } } while(0)
#else
#define AWTO_T0EV_EXINT0()
#endif
#ifdef _AWTO_OSD_HWTEST
#define AWTO_MSG_RING                                           32      // test image: 48 B less XDATA for its test ops (#268)
#else
#define AWTO_MSG_RING                                           40      // on-screen message log entries (#56)
#endif
typedef struct
{
    unsigned int usId;
    unsigned long ulValue;
} StAwtoMsg;
extern __xdata StAwtoMsg g_pstAwtoMsgRing[AWTO_MSG_RING];
extern __xdata unsigned char g_ucAwtoMsgHead;
extern __xdata unsigned int g_usAwtoMsgSeq;
extern __xdata unsigned char g_ucAwtoMsgLog;
extern __xdata unsigned char g_ucAwtoMsgOn;     // #74 runtime switch, 0 = off (default): AwtoMsgV returns at once; NVRAM b1AwtoMsgOn
extern unsigned char AwtoMsgWait(void);
extern void AwtoMsgLoad(void);
extern void AwtoDiagInit(void);
extern void AwtoDiagStage(unsigned char ucStage);
extern void AwtoDiagMainPass(void);
extern void AwtoDiagTestCmd(void);                     // fw/test/testcmd.c
#define AWTO_HOLD_POPUP                                         0x02    // isr_g_stAwtoDiag.ucHold: debug pop-up held (#28)
#define AWTO_HOLD_INFO                                          0x01    // isr_g_stAwtoDiag.ucHold: info card held (#28, test cmd 0x72); a front key or 0x27 closes it
#define AWTO_TC_INFO_HOLD                                       0x72    // test cmd: the info card, held: its timeout does not close it (Dan 2026-12-09, #357)
extern void AwtoInfoRelease(void);
extern bit AwtoHoldBlocksDisable(void);
extern void AwtoOsdDebugLines(void);
extern void AwtoOsdOfsInit(void);
#define AWTO_FW_TAG                                             "@FW_TAG@"      // build tag: msg_tokenise substitutes it in fw/sdk only (console title)
#define AWTO_FW_TAG_HI                                          @FW_TAG_HI@     // first 6 hex digits of the commit in the tag: 12 bit halves (info_tag_hi / _lo rows), 0 = no hash in the tag
#define AWTO_FW_TAG_LO                                          @FW_TAG_LO@
#define AWTO_CLK_CPU                                            0               // AwtoClkMhz10 (osd/console.c) selectors: info_cpu / info_pll / info_spi
#define AWTO_CLK_PLL                                            1
#define AWTO_CLK_SPI                                            2
extern unsigned char __code tFONT1_ICON_INFORMATION[];          // awto mark main-menu icon: fw/osd/mark_icon.c (osd_icon_encode.py)
// #39 key test screen + press log (fw/keys/keytest.c, fw/osd/con_panels.c): read over debug slave 0x35 at map symbol _g_stAwtoKey
// (host: scripts/rtd_keywatch.py --log). Bytes only, so the layout is the same in LE and BE images.
#define AWTO_KEY_LOG_N                                          16      // press-log entries (ring, newest at index (ucCount - 1) % 16)
#define AWTO_KEY_REFRESH_MS                                     80      // screen redraw period: 100 ms (10 Hz floor) / 1.25
#define AWTO_KEY_RETRY_MS                                       250     // open but never drawn: draw again after this (one draw ~175 ms in the sim)
#define AWTO_KM_POWER                                           0x01    // = SDK masks of RTD2014Key.c (checked there); the Key.c names are not visible in OsdDisplay.c
#define AWTO_KM_MENU                                            0x10    // physical MENU = _EXIT_KEY_MASK (roles swapped, PCB_KEY_STATE)
#define AWTO_KM_UP                                              0x04    // _RIGHT_KEY_MASK
#define AWTO_KM_DOWN                                            0x08    // _LEFT_KEY_MASK
#define AWTO_KM_AUTO                                            0x02    // physical AUTO = _MENU_KEY_MASK
#define AWTO_KM_SOURCE                                          0x20    // _KEY5_MASK
#define AWTO_KEY_LAST_N                                         8       // keys in the screen's LAST row
#define AWTO_KEY_MSG_NONE                                       0xFF    // log entry: no key message came with the press (combo, POWER)
#define AWTO_KEY_MSG_SOURCE                                     4       // our SOURCE message (SDK messages 0..3 = menu role = AUTO key, RIGHT = UP, LEFT = DOWN, exit role = MENU key)
#define AWTO_KEY_F_INJ                                          0x80    // flags: injected (I2C test cmd, key_inject, key_hold)
#define AWTO_KEY_F_P30                                          0x01    // flags: P3.0 level (live and log entries)
typedef struct                                  // 8 B
{
    unsigned char ucSeq;                        // = ucCount at the time
    unsigned char ucTickHi;                     // isr_g_stAwtoDiag.usT2Isr (1 ms), high byte first
    unsigned char ucTickLo;
    unsigned char ucA0;                         // raw ADC_A0 (0xFF09)
    unsigned char ucA1;                         // raw ADC_A1 (0xFF0A)
    unsigned char ucFlags;                      // bit0 = P3.0 level, bit7 = AWTO_KEY_F_INJ
    unsigned char ucMask;                       // SDK key mask (0 = injected message only)
    unsigned char ucMsg;                        // key message 0..4 or AWTO_KEY_MSG_NONE
} StAwtoKeyEntry;
typedef struct
{
    unsigned char ucMagic0;                     // 'K'
    unsigned char ucMagic1;                     // 'Y'
    unsigned char ucVersion;                    // 1
    unsigned char ucOpen;                       // test screen open
    unsigned char ucDrawn;                      // screen has been drawn (redraw allowed)
    unsigned char ucCount;                      // presses logged, wraps at 256; also the next seq
    unsigned char ucA0;
    unsigned char ucA1;
    unsigned char ucP30;
    unsigned char ucMask;
    unsigned char ucMsg;                        // last key message (0..4) or AWTO_KEY_MSG_NONE
    unsigned char ucFlags;                      // bit0 repeating, bit1 combo latch, bit7 key_hold mask on (live; #129)
    unsigned char ucRedraws;                    // screen redraws (wraps): keys_sim checks an idle open screen does not redraw
    unsigned char ucReserved[3];
    StAwtoKeyEntry pstLog[AWTO_KEY_LOG_N];
} StAwtoKey;
extern __xdata StAwtoKey g_stAwtoKey;
// #129 keys (fw/keys/keys.c): input monitor values -> AwtoKeyPoll (debounce, combos, repeat) -> AwtoKeyRoute (one dispatcher)
#define AWTO_KEY_SAMPLE_MS                                      10      // debounce: a change counts after two equal samples this far apart (SDK key scan: SEC(0.01))
// Paced loop: pass count N = floor(AWTO_KEY_SAMPLE_MS / AWTO_LOOP_PACING) (4 ms -> 2, 8 ms -> 1): the pass count only skips cheap, the tick compare decides.
// Floor, not round: the sleep also wakes at the key sample due time, so at least N passes always fit in a sample period; free-run (0): tick compare only.
#if(AWTO_LOOP_PACING > 0)
#define AWTO_KEY_PASS_N                                         (AWTO_KEY_SAMPLE_MS / AWTO_LOOP_PACING)
#else
#define AWTO_KEY_PASS_N                                         1
#endif
#define AWTO_KEY_COMBO_MS                                       80      // UP / DOWN wait this long for a combo partner (UP+DOWN) before PRESS (two-finger press skew; longer feels slow)
#define AWTO_KEY_REPEAT_MS                                      500     // first REPEAT of a held key (SDK: SEC(0.5))
#define AWTO_KEY_RESET_MS                                       10000   // any front key held: reset all settings to defaults (Dan 2026-11-18, #132 item 7)
#define AWTO_KEY_RESET_WARN_MS                                  8000    // card + countdown from here: 2 s to read it and release (reaction ~1 s x 2)
#define AWTO_KEY_RESET_STEP_MS                                  1000    // countdown step
#define AWTO_SYNC_EV_KEYBOOT                                    0x9B    // #421 arg 1: a front key down at the first sample after boot, latched until released (value = key mask)
#define AWTO_KEY_RATE_MS                                        100     // then one REPEAT per this: 10 steps / s, a 0..100 slider in 10 s; the SDK repeated every main pass
#define AWTO_KEY_Q_N                                            4       // injected keys waiting for the next AwtoKeyPoll (one per host write; power of 2)
extern void AwtoKeyPoll(void);
extern void AwtoKeyInject(unsigned char ucMsg);
extern void AwtoSourceKey(unsigned char ucKey);
extern void AwtoKeyTestSet(unsigned char ucOn);
extern void AwtoKeyOsdReset(void);
extern void AwtoOsdKeyLines(void);
#define AWTO_KEY_TEST_ON()                                      ((g_stAwtoKey.ucOpen != 0) || (g_stAwtoGpio.ucOpen != 0))
#define AWTO_KEY_OSD_RESET()                                    AwtoKeyOsdReset()

// Realtek SDK demo menu (awto-ddc#120): built out; its OSD state table went with the SDK key path (#129).
#if(defined(_AWTO_REALTEK_MENU) && (_AWTO_REALTEK_MENU == _ON))
#error "_AWTO_REALTEK_MENU: the OperationTable dispatch is gone (#129)"
#endif
#define AWTO_REALTEK_MENU_OPEN()                                SET_OSD_STATE(_MENU_NONE)
#define AWTO_REALTEK_KEYINFO(k, s)
// Input monitor (fw/awto/inputs.tsv -> scripts/gen_awto_inputs.py): one poller keeps the value of every input; a change updates the transition ring
// (debug I2C slave 0x35, map symbol _g_stAwtoGpio, layout in scripts/gpio_diag.py) and marks that input for the console, which writes only that field.
// GENERATED-BEGIN awto_inputs
#define AWTO_IN_N                                               44      // inputs in fw/awto/inputs.tsv; also the transition ring id range
#define AWTO_IN_ROWS                                            39      // inputs shown on the diagnostic console (the first AWTO_IN_ROWS)
#define AWTO_IN_FAST_N                                          9      // rows read every pass (inputs.tsv rate = pass)
#define AWTO_IN_ADC0                                            8
#define AWTO_IN_ADC1                                            9
#define AWTO_IN_SOURCE                                          39
#define AWTO_IN_MENU                                            40
#define AWTO_IN_DOWN                                            41
#define AWTO_IN_UP                                              42
#define AWTO_IN_AUTO                                            43
#define AWTO_IN_POWER                                           11
#define AWTO_TXT_DESCHDR                                        44      // AwtoTxt (fw/osd/gpio_txt.c): DESCRIPTION
#define AWTO_TXT_LOGHDR                                         45      // AwtoTxt (fw/osd/gpio_txt.c): EVENT LOG
#define AWTO_TXT_MS                                             46      // AwtoTxt (fw/osd/gpio_txt.c): MS
#define AWTO_TXT_MARK                                           47      // AwtoTxt (fw/osd/gpio_txt.c): -----
// GENERATED-END awto_inputs
#define AWTO_GPIO_LOG_N                                         32
#define AWTO_GPIO_REFRESH_MS                                    20
#define AWTO_IN_SLOW_MS                                         AWTO_GPIO_REFRESH_MS   // slow rows (inputs.tsv rate): the console redraws at this rate, so a faster scan is never shown; docs/input-scan-rates.md
#define AWTO_ADC_DEADBAND                                       2       // analog inputs: a change smaller than this is noise, not logged
typedef struct                                  // 5 B, byte-only so LE/BE layout is identical
{
    unsigned char ucSeq;
    unsigned char ucTickHi;
    unsigned char ucTickLo;
    unsigned char ucId;                         // input index in inputs.tsv
    unsigned char ucVal;                        // new value (0/1 for bits)
} StAwtoInEntry;
typedef struct
{
    unsigned char ucMagic0;                     // 'G'
    unsigned char ucMagic1;                     // 'P'
    unsigned char ucVersion;                    // 4: value table + 5 B ring
    unsigned char ucOpen;                       // console page (0 closed, AWTO_CON_*); VGA front end on for AWTO_CON_GPIO
    unsigned char ucDrawn;
    unsigned char ucSeq;                        // next transition sequence; ring index = seq & 31
    unsigned char ucRedraws;
    unsigned char ucN;                          // AWTO_IN_N
    unsigned char ucAny;                        // some input changed since the console drew
    unsigned char ucDirty[(AWTO_IN_N + 7) / 8]; // inputs changed since drawn
    unsigned char ucPad[16 - 9 - (AWTO_IN_N + 7) / 8];
    unsigned char ucIn[AWTO_IN_N];              // current value of every input
    StAwtoInEntry pstLog[AWTO_GPIO_LOG_N];
} StAwtoGpio;
extern __xdata StAwtoGpio g_stAwtoGpio;
extern void AwtoGpioPoll(void);                         // fw/input/inputs.c
extern unsigned char AwtoKeyMaskNow(void);              // front keys as AWTO_KM_* bits (the key reader's one source)
extern void AwtoGpioTestSet(unsigned char ucOn);
extern void AwtoOsdGpioLines(void);
extern __xdata unsigned char g_ucAwtoDiagFont;
extern __xdata unsigned char g_ucAwtoDiagSmall;
extern __xdata unsigned char g_ucAwtoProbeLines;
extern __xdata unsigned char g_ucAwtoProbeCols;
extern void AwtoProbeScroll(unsigned char ucReset);
extern void AwtoProbeSet(unsigned char ucLines);
extern void AwtoDiagConsole(unsigned char ucOn);
#define AWTO_CON_MAIN                                           1       // AwtoDiagConsole page: event log (2 = toggle main)
#define AWTO_CON_GPIO                                           3       // AwtoDiagConsole page: GPIO input table + its changes
extern void AwtoConScroll(signed char cD);
extern void AwtoConLogInit(void);
extern void AwtoConLogEvent(unsigned char ucId, unsigned char ucVal, unsigned int usTick);
extern void AwtoGpioConSet(unsigned char ucOn);
extern void AwtoKeyConSet(unsigned char ucOn);
#define AWTO_GPIO_TEST_ON()                                     (g_stAwtoGpio.ucOpen != 0)
extern void AwtoDiagT3Mark(unsigned char ucEnd);
extern unsigned char AwtoManId(unsigned char *pucId);         // committed device manifest image id (4 B); 0 = none (wdt.c, #243)
extern unsigned char AwtoNvDcalLoad(unsigned char __xdata *pucBuf);    // stored delay cal item into pucBuf; 0 = none (#243)
extern void AwtoNvDcalStore(unsigned char __xdata *pucBuf);   // the flush gate writes it at a quiet moment (#243)
#define AWTO_DIAG_T2ISR()                                       do { isr_g_stAwtoDiag.usT2Isr++; AWTO_LED_T2ISR(); } while(0)
#define AWTO_DIAG_EX1ISR()                                      (isr_g_stAwtoDiag.usEx1Isr++)
// Debug slave 0x35 answers 0x3A / 0x3C in the EXINT1 ISR (#38, docs/diag-block.md); diag version 2 = this is on.
#define _AWTO_DBGISR                                            _ON
#define _AWTO_DBGISR_BLK_MAX                                    24      // max bytes per 0x3C read: IIC __data FIFO fill, as the SDK 0xBB reply
extern bit AwtoDbgIsrCmd_EXINT1(void);                          // fw/diag/dbgisr.c: debug-slave commands answered in the EXINT1 ISR
extern volatile unsigned char isr_g_pucDdcciData[];                      // ScalerCommonDebug.c (no SDK header declares them)
extern volatile unsigned char isr_g_ucDdcciCommandNumber;
// Debug slave 0x35 on the DDC of the active port, not fixed _PCB_DEBUG_DDC (#28): D1 -> DDC1 (DP AUX), D2 -> DDC2, D3 -> DDC3.
// SCL hold/release of the debug protocol follow FF22 (fw/diag/dbgport.c).
#ifndef _AWTO_DBG_FOLLOW
#define _AWTO_DBG_FOLLOW                                        _ON
#endif
#if(_AWTO_DBG_FOLLOW == _ON)
#define AWTO_DBG_SCL(op)                                        do { BYTE ucAwtoCh = MCU_FF22_IIC_CH_SEL & 0x07; \
    if(ucAwtoCh == 0x03) { MCU_FE66_DDC2_DDC_CONTROL_2 op; } else if(ucAwtoCh == 0x04) { MCU_FE6F_DDC3_DDC_CONTROL_2 op; } \
    else if(ucAwtoCh == 0x02) { MCU_FF2E_DDC1_DDC_CONTROL_2 op; } else if(ucAwtoCh == 0x01) { MCU_FF20_DDC0_DDC_CONTROL_2 op; } } while(0)
extern void AwtoDbgSelectChannel(unsigned char ucInputPort);   // ScalerMcuDdcciSwitchPort's debug branch
// DDC/CI (0x37) and debug (0x35) move to the selected port's DDC at the select, not only at ACTIVE (a port with no signal).
#define AWTO_DDC_SELECT(port)                                   AwtoDbgSelectChannel(port)
#else
#define AWTO_DDC_SELECT(port)
#endif
// M-domain set-up phases of the first set-up per boot (start, IVS wait 1, DCLK final offset, memory check, check OK): one sync log
// line each (AWTO_SYNC_EV_MSTEP, value = arg << 16 | val), every build; the other steps only in the ring below (#165).
// -D_AWTO_MEAS4K=_ON adds the 4K60 measurement ring (awto-ddc#26): Timer2 ISR samples scaler regs every AWTO_MEAS_PERIOD_MS from the
// first M-domain setup, layout in scripts/meas4k_dump.py; re-arm: write state byte (g_stAwtoMeas+3) = 0 over the debug slave, change mode.
#ifndef _AWTO_MEAS4K
#define _AWTO_MEAS4K                                            _OFF    // opt-in (Dan 2026-11-12, #165): 974 B XDATA
#endif
#define AWTO_MEAS_RD(a)                                         (*((volatile __xdata unsigned char *)(a)))
#define AWTO_MEAS_P0_02_0C()                                    (((unsigned int)AWTO_MEAS_RD(AWTO_R_WATCH_DOG_CTRL0) << 8) | AWTO_MEAS_RD(AWTO_R_STATUS0))
#define AWTO_MSTEP_LAST                                         13      // step id of the last line of a set-up (memory + timing gen check OK)
#define AWTO_MSTEP_MAX                                          30      // first frame-buffer set-up 24 lines x1.25: a set-up that never reaches LAST stops here, said in the log
#define AWTO_MSTEP_FAIL_MEM                                     0x21    // #353 every failed set-up, its final check: memory check (status P0_0C << 8 | P0_02)
#define AWTO_MSTEP_FAIL_REGION                                  0x22    // input active region changed
#define AWTO_MSTEP_FAIL_TGEN                                    0x23    // display timing gen check
#define AWTO_MSTEP(id, arg, val)                                { AwtoMstep((id), (arg), (val)); AwtoMeasEvent((id), (arg), (val)); }
extern void AwtoMstep(unsigned char ucId, unsigned char ucArg, unsigned int usVal);
extern void AwtoMsub(unsigned char ucId);
extern void AwtoMparts(void);
// #216 frame-buffer DCLK fine tune after the picture is on (ScalerPLL.c AwtoTrimTask): states, log lines (E2 24 .. 3A)
extern void AwtoTrimArm(void);
extern void AwtoTrimStop(void);
extern void AwtoTrimRearm(void);
extern void AwtoTrimTask(unsigned char ucActive);
extern void AwtoTrimLog(unsigned char ucHow, unsigned int usMs, unsigned int usOfs);
extern void AwtoTrimCheckLog(unsigned char ucHow, unsigned int usMs, unsigned int usLast, unsigned int usStat);
#define AWTO_TRIM_IDLE                                          0
#define AWTO_TRIM_ARMED                                         1       // waiting for ACTIVE
#define AWTO_TRIM_DVS                                           2       // 2..3: DVS events since ACTIVE
#define AWTO_TRIM_DVS_N                                         2       // the SDK fine tune's own 2 DVS waits before its measure
#define AWTO_TRIM_CHECK                                         4       // 4..5: DVS events since the trim
#define AWTO_TRIM_CHECK_DVS                                     2       // a frame fully on the trimmed clock, latched (same 2 as the measure)
#define AWTO_TRIM_RUN                                           0xFF    // the task runs the fine tune: its DVS waits already counted
#define AWTO_TRIM_KEY_N                                         6
#define AWTO_TRIM_OFS_MSB                                       0x1F    // P1_C4 offset bits 11:8 + bit 4 (direction): both in the key
#define AWTO_TRIM_OFS_VAL                                       0x0FFF  // the offset ScalerPLLSetDPLLOffset writes
#define AWTO_TRIM_EV_MEAS                                       0x24    // E2 args: measured (msn) -> check 27 (msn) -> status 2A (n), one row
#define AWTO_TRIM_EV_REUSE                                      0x2C    // stored offset reused (n) -> check 2F -> status 32
#define AWTO_MSTEP_MEM_AGAIN                                    0x3C    // memory check failed on the first frame: once more, 1 frame later (x)
#define AWTO_TRIM_HOW_REUSE                                     1       // AwtoTrimLog ucHow: 0 = measured after picture on
// #216 part ids (AwtoMsub): ms of the part that just ended, kept in XDATA; AwtoMparts logs them as one joined row per step
#define AWTO_MSUB_SETTINGS                                      0x40    // M-domain parts: E2 40 / 43 / 46 lines, 3 parts each
#define AWTO_MSUB_IHV                                           0x41
#define AWTO_MSUB_FORMAT                                        0x42
#define AWTO_MSUB_MEMINIT                                       0x43
#define AWTO_MSUB_REGION                                        0x44
#define AWTO_MSUB_FIFO                                          0x45
#define AWTO_MSUB_FRC                                           0x46
#define AWTO_MSUB_FINETUNE                                      0x47
#define AWTO_MSUB_SSC                                           0x48
#define AWTO_MSUB_DB_I                                          0x49    // double buffer apply: I-domain applied (E2 49 line: I + D, ms2)
#define AWTO_MSUB_DB_D                                          0x4A    // D-domain applied, ms after the I-domain
#define AWTO_MSUB_FRC_IVS2DVS                                   0x4B    // ScalerFRCControl parts: E2 4B / 4E / 51 lines, inside AWTO_MSUB_FRC (its rest)
#define AWTO_MSUB_FRC_IHFDHF                                    0x4C
#define AWTO_MSUB_FRC_CAPTURE                                   0x4D
#define AWTO_MSUB_FRC_DISPLAY                                   0x4E
#define AWTO_MSUB_FRC_IVS1                                      0x4F
#define AWTO_MSUB_FRC_DEN                                       0x50
#define AWTO_MSUB_FRC_IVS2                                      0x51
#define AWTO_MSUB_FRC_IEN                                       0x52
#define AWTO_MSUB_FRC_BUFDVS                                    0x53
#define AWTO_MSUB_N                                             20      // 0x40..0x53
extern __xdata unsigned char g_ucAwtoMstepN;   // step lines logged this boot; AWTO_MSTEP_MAX = done (write 0 over the debug slave to log the next set-up)
#if(_AWTO_MEAS4K == _ON)
#define AWTO_MEAS_PERIOD_MS                                     25
#define AWTO_MEAS_WINDOW_MS                                     1000
#define AWTO_MEAS_SAMPLES                                       42      // 1000 / 25 + 1 + 1 spare
#define AWTO_MEAS_EVENTS                                        40
typedef struct
{
    unsigned int usMs;
    unsigned char ucMode;
    unsigned char ucP0_02, ucP0_0C, ucP5_B0, ucP45_B0, ucP5_2B, ucP45_2B;
    unsigned char ucP0_3D, ucP0_3E, ucP0_40, ucP0_41, ucP0_45, ucP1_C4, ucP1_C5, ucP0_28;
} StAwtoMeasRec;                                // 17 B
typedef struct
{
    unsigned int usMs;
    unsigned char ucId;
    unsigned char ucArg;
    unsigned int usVal;
} StAwtoMeasEv;                                 // 6 B
typedef struct
{
    unsigned char ucMagic0;                     // 'M'
    unsigned char ucMagic1;                     // 'K'
    unsigned char ucVersion;                    // 1
    unsigned char ucState;                      // 0 idle (armable), 1 sampling, 2 done
    unsigned char ucArms;
    unsigned char ucNSamp;
    unsigned char ucNEv;
    unsigned char ucSampMax;                    // AWTO_MEAS_SAMPLES: the event table starts after this many samples
    unsigned int usStartMs;
    unsigned int usNextMs;
    unsigned int usEndMs;
    __xdata StAwtoMeasRec *pSampWr;
    StAwtoMeasRec stSamp[AWTO_MEAS_SAMPLES];
    StAwtoMeasEv stEv[AWTO_MEAS_EVENTS];
} StAwtoMeas;
extern __xdata StAwtoMeas g_stAwtoMeas;
extern void AwtoMeasInit(void);
extern void AwtoMeasEvent(unsigned char ucId, unsigned char ucArg, unsigned int usVal);
extern void AwtoMeasT2Sample(void);
#define AWTO_MEAS_T2ISR()                                       do { if(g_stAwtoMeas.ucState == 1) { AwtoMeasT2Sample(); } } while(0)
#else
#define AwtoMeasInit()
#define AwtoMeasEvent(a, b, c)
#define AWTO_MEAS_T2ISR()
#endif
// Exact input frequencies (#34, #26) from the input active-region count the M-domain set-up took (fw/meas/freq.c);
// pop-ups show 3 decimals from these. The SDK's own 0.1 Hz / 0.1 kHz values and decisions are untouched.
#define AWTO_XTAL_HZ                                            14318180UL      // board crystal, 4x NTSC colour burst; SDK _XTAL14318K = 14318 kHz
typedef struct
{
    unsigned long ulCount;                      // g_ulInputActiveRegionBackUp: measure clocks, first to last active pixel
    unsigned long ulMeasHz;                     // measure clock: crystal or M2PLL / P40_07 divider
    unsigned long ulPclkHz;                     // ulMeasHz * (IHtotal * (IVheight - 1 + extra) + IHwidth) / ulCount
    unsigned long ulHFreqHz;                    // ulPclkHz / IHtotal
    unsigned long ulVFreqmHz;                   // ulPclkHz * 1000 / (IHtotal * IVtotal)
    unsigned int usIHTotal;
    unsigned int usIVTotal;
    unsigned int usIHWidth;
    unsigned int usIVHeight;
    unsigned char ucExtraLines;                 // count spans extra lines with V scale-down (SDK fine-tune: 1, F-to-P 2)
    unsigned char ucValid;                      // 1 = fields above are from the current count
} StAwtoFreq;                                   // 30 B, big-endian in -be images
extern __xdata StAwtoFreq g_stAwtoFreq;
extern void AwtoFreqUpdate(void);
extern __xdata unsigned char g_ucAwtoFreqArm;
#define AwtoFreqInvalidate()                                    do { g_stAwtoFreq.ucValid = 0; g_ucAwtoFreqArm = 0; } while(0)
// #460 input rate re-count in ACTIVE (seamless 60.000 <-> 59.940): fw/meas/freq.c AwtoFreqPoll
extern __xdata unsigned int g_usAwtoFreqLast;
extern __xdata unsigned long g_ulAwtoFreqNow;
extern void AwtoFreqPoll(unsigned char ucActive);
#define AWTO_FREQ_POLL_MS                                       1000    // start -> pop spacing: >= 2 input frames at any rate (SDK _WAIT = 2 IVS); info card refresh
#define AWTO_FREQ_POLL(active)                                  { if((unsigned int)(isr_g_stAwtoDiag.usT2Isr - g_usAwtoFreqLast) >= AWTO_FREQ_POLL_MS) { AwtoFreqPoll(active); } }
#define AWTO_FREQ_MOVE_SHIFT                                    15      // one DCLK fine tune offset step = 2^-15 of the clock (ScalerPLLGetNewCount): smaller = no re-trim
#define AWTO_FREQ_CTRL_MASK                                     (_BIT7 | _BIT6 | _BIT5 | _BIT4 | _BIT3 | _BIT0)   // P30_40 source select, mode, start
#define AWTO_FREQ_CTRL_OURS                                     (_ACTIVE_REGION_TYPE | _BIT0)    // M1, active region, started
// Debug port: DDC on the active port speaks the Realtek debug protocol (slave 0x35) instead of DDC/CI (0x37),
// so RTDCustomerTool / our CLI get live register access (#13). DDC/CI (ddcutil) is off while this is _ON.
#define _AWTO_DEBUG_PORT                                        _ON
// #60 KVM: DDC/CI 0x37 on the spare IIC engines, polled (fw/ddcci/ddcci.c); 0 = off, 1 = IIC_1 following the active
// port, 3 = IIC_1..3 fixed on DDC1/2/3 (every host can switch). The main engine then never enters DDC/CI mode (both would ACK 0x6E)
#ifndef _AWTO_DDCCI_PARK
#define _AWTO_DDCCI_PARK                                        0       // bisect (kvm1 dead on unit 3): 1 = IIC_1 polled but parked on channel 7 (no DDC)
#endif
#ifndef _AWTO_DDCCI_FIXCH
#define _AWTO_DDCCI_FIXCH                                       0       // bisect: IIC_1 fixed on this DDC channel (2 = DDC1 / D1 DP AUX), no follow
#endif
#ifndef _AWTO_DDCCI_NOPOLL
#define _AWTO_DDCCI_NOPOLL                                      0
#endif
#ifndef _AWTO_DDCCI_ENGINES
#define _AWTO_DDCCI_ENGINES                                     1       // RL6449 has one working spare IIC engine; IIC_2/3 register aliases do not answer on hardware
#endif
#define AWTO_XB(a)                                              (*(volatile __xdata unsigned char *)(a))
extern void AwtoInputSelect(unsigned char ucPort, unsigned char ucWhy);
// awto: dead-port guard hook, called from SysMainPass (#84); fw/ddcci/ddcci.c. Switch-log arg 1 = port with no cable refused (VCP 0x60, menu row, selector),
// 3 = fixed port without cable in NOSIGNAL / PS while another port is cabled -> auto search, normal, SEARCH
#define AWTO_SW_EV_DEADPORT                                     0xB8
extern unsigned char AwtoPortCable(unsigned char ucPort);
// #81 per-port settings block (fw/input/ports.c): one bit per port per field, bit n = Dn (AWTO_PORT_BIT). Field today: enable.
// Disabled port: HPD held low (PCB_Dn_HOTPLUG), EDID channel off (ScalerMcuDdcRamEnable), receiver off (ScalerGDIPhyPowerProc),
// skipped by the search / AUTO (SysSourceHandler, SysSourceSwitchPort), the fast-switch cache and the wake poll.
extern volatile __xdata unsigned char isr_g_ucAwtoPortOff;
#define AWTO_PORT_BIT(port)                                     ((unsigned char)(1 << ((port) - _D0_INPUT_PORT)))
#define AWTO_PORT_OFF(port)                                     ((isr_g_ucAwtoPortOff & AWTO_PORT_BIT(port)) != 0)
#define AWTO_PORT_HPD(n, x)                                     ((x) & (~isr_g_ucAwtoPortOff >> (n)) & 1)   // PCB_Dn_HOTPLUG (x = 0 / 1): high only when on; no branch
#define AWTO_PORT_RX_ACTION(port, a)                            ((AWTO_PORT_OFF(port) && ((a) != _POWER_ACTION_NORMAL_TO_OFF) && ((a) != _POWER_ACTION_AC_ON_TO_OFF) && \
                                                                  ((a) != _POWER_ACTION_PS_TO_OFF)) ? _POWER_ACTION_SWITCH_INTERFACE_TO_OFF : (a))
#define AWTO_PORT_WHY_BOOT                                      0x01    // sync.tsv E1 rows: why a port changed (arg)
#define AWTO_PORT_WHY_OFF                                       0x02
#define AWTO_PORT_WHY_ON                                        0x03
#define AWTO_PORT_WHY_SELECTOR                                  0x04
#define AWTO_PORT_WHY_SELECT                                    0x05
#define AWTO_PORT_WHY_ON_SCREEN                                 0x06    // refusals
#define AWTO_PORT_WHY_LAST                                      0x07
#define AWTO_PORT_WHY_WAKE                                      0x08    // wake trigger on a disabled port (once per sleep)
#define AWTO_PORT_WHY_ALREADY_OFF                               0x09
#define AWTO_PORT_WHY_ALREADY_ON                                0x0A
#define AWTO_PORT_WHY_FIXED                                     0x0B    // fixed search on a disabled port -> auto
#define AWTO_SYNC_EV_PORT                                       0xE1    // #81 port settings line: arg = AWTO_PORT_WHY_*, value = port
extern void AwtoPortSelect(unsigned char ucPort, unsigned char ucWhy);   // a selection enables a disabled port first
extern void AwtoPortSkipSearch(void);
extern void AwtoPortBoot(void);                                 // AwtoSetInit: stored enables -> mask, boot lines

extern void AwtoDeadPortPoll(void);
extern void AwtoNoCableHold(unsigned char ucPort);               // selector take of a cable-less port: dead-port auto search held off
// Waits for: the user to cable the port just chosen (no-signal card up meanwhile). 30 s = a plug-in plus card read, a human-time
// choice (Dan to tune), not a measured value. Expiry: AwtoDeadPortPoll's auto search back to a cabled port, as before.
#define AWTO_SRC_NOCABLE_HOLD_MS                                30000
#define AWTO_DEAD_PORT_POLL()                                   { if((GET_SOURCE_SCAN_TYPE() == _SOURCE_SWITCH_FIXED_PORT) && \
                                                                     (GET_MODE_STATE() >= _MODE_STATUS_NOSIGNAL)) { AwtoDeadPortPoll(); } }   // NOSIGNAL / PS / OFF
extern void AwtoSourceOpen(unsigned char ucWhy);                // ucWhy = AWTO_SEL_EV_OPEN_KEY / _OPEN_CARD (its ring line)
// #139 selector, no picture: waits for a key, 60 s (Dan 2026-11-08), x1; expiry = SDK power-saving card, sleep.
// Not in NO SIGNAL: there the no input hold is the one timing (#489)
#define AWTO_SRC_SLEEP_SEC                                      60
// #489 no input hold (Dan 2026-12-12): picture lost or search settled in NO SIGNAL -> backlight on, console + no-signal card,
// the search runs on; g_ucAwtoNoInMin (registry 137 no_input_min) minutes later power saving; 0 = at once. A key / our menu restarts it.
#define AWTO_NOIN_MS_PER_MIN                                    60000UL     // minutes -> AwtoMs ms
extern __xdata unsigned char g_ucAwtoNoInMin;                   // no_input_min, set_ap_power
extern unsigned char AwtoNoInStart(void);                       // NO SIGNAL entered: 1 = started now, 0 = runs since the loss / ran out
extern void AwtoNoInLost(void);                                 // SEARCH entered after a lost picture: hold, console, card at once
extern void AwtoNoInPoll(void);                                 // every OSD pass; stops outside SEARCH / NO SIGNAL
extern void AwtoSyncConPoll(void);                              // console auto-open (fw/osd/console.c)
#define AWTO_SRC_IDLE_COMMIT_MS                                 2000    // selector: highlighted input taken after this long with no key (Dan, 2026-11-12, #132)
extern void AwtoSourceAuto(unsigned char ucWho);                // auto source select: the selector's Auto row, the AUTO key (#132)
extern void AwtoSourceIdle(void);                               // OSD_DISABLE timer with the selector open: idle commit
extern void AwtoSourceReset(void);                              // SDK OSD reset (UserInterfaceAdjustOsdResetProc): the open selector's choice
#define AWTO_BL_KEY_STEP                                        1       // UP / DOWN backlight change per press / repeat, % (= registry brightness step)
#define AWTO_POPUP_MARGIN_MM                                    10      // small cards: top right corner, this far from the top and right panel edges (Dan 2026-11-19)
#define AWTO_PANEL_IMAGE_W_MM                                   621     // EDID image size of the panel (docs/edid-fix.md, scripts/make_edid.py)
#define AWTO_PANEL_IMAGE_H_MM                                   341
#define AWTO_POPUP_MARGIN_X_PX                                  ((unsigned int)((AWTO_POPUP_MARGIN_MM * (unsigned long)_PANEL_DH_WIDTH) / AWTO_PANEL_IMAGE_W_MM))
#define AWTO_POPUP_MARGIN_Y_PX                                  ((unsigned int)((AWTO_POPUP_MARGIN_MM * (unsigned long)_PANEL_DV_HEIGHT) / AWTO_PANEL_IMAGE_H_MM))
extern void osd_tc_place_top_right(unsigned int usRight, unsigned int usTop, unsigned char ucBig);
extern void AwtoResetCard(unsigned char ucSec);                   // key-hold reset warning card (#132 item 7)
extern void AwtoBlKey(unsigned char ucKey);                     // backlight bar (#132): open on UP / DOWN, step
extern void AwtoBlClose(void);                                  // close it; the value is stored at the NVRAM gate
extern void set_nv_commit(unsigned char ucShow);
extern unsigned char AwtoSwCacheValid(unsigned char ucPort);
// #79 runtime swap: DDC/CI (IIC_1) owns the active port's DDC; VCP E3 = A5 NN (test cmd 0x3C) moves the
// debug slave 0x35 there for NN minutes (FF = until told back); test cmd 0x3B = back to DDC/CI now. Parked engine: DDC0.
#if(((_AWTO_DDCCI_ENGINES == 1) || (_AWTO_DDCCI_ENGINES == 3)) && (_AWTO_DDCCI_PARK == 0) && (_AWTO_DDCCI_FIXCH == 0) && (_AWTO_DDCCI_NOPOLL == 0) && (_AWTO_DBG_FOLLOW == _ON))
#define _AWTO_DBG_SWAP                                          _ON
#else
#define _AWTO_DBG_SWAP                                          _OFF
#endif
#define AWTO_DBG_PARK_CH                                        0x01    // DDC0: no D0 port here (7 = reserved: 0x35 then ACKed on DDC2, dead)
#define AWTO_DBG_LINK_VCP                                       0xE3    // not a registry code (0xE8 is, #67)
#define AWTO_DBG_LINK_MAGIC                                     0xA5
#if(_AWTO_DBG_SWAP == _ON)
extern __xdata unsigned char g_ucAwtoDbgLink;
extern __xdata unsigned int g_usAwtoDbgLinkSec;
extern __xdata unsigned char g_ucAwtoDdcciCh;
extern void AwtoDbgLinkSet(unsigned char ucMin);
extern void AwtoDbgLinkStart(unsigned char ucMin);
extern void AwtoDbgLinkPoll(void);
#if(_AWTO_DDCCI_ENGINES == 3)
extern void AwtoDdcciDebugLink(unsigned char ucPort, unsigned char ucOn);
#endif
#define AWTO_DBG_LINK_POLL()                                    { if(g_ucAwtoDbgLink != 0) { AwtoDbgLinkPoll(); } }
#else
#define AWTO_DBG_LINK_POLL()
#endif
#if(_AWTO_DDCCI_ENGINES != 0)
extern void AwtoDdcciPoll(void);
extern __xdata unsigned char g_ucAwtoDdcDef;
extern void AwtoWaitPump(void);       // #216: Get-VCP / capabilities answered inside a blocking wait (fw/ddcci/ddcci.c)
#define AWTO_PUMP_SP_MAX                                        0xB0    // pump runs only with SP at or below; its Get path peaked 0xED from 0xBE (47 B), so 0xB0 stays under the 0xDB the rest of the firmware reaches (waits seen up to 0xA5)
extern volatile unsigned char isr_g_ucTMDSRxPhyPend[2];
extern void ScalerTMDSPhySetDeferred(void);
#define AWTO_TMDS_PHY_PUMP()                                    { if(((isr_g_ucTMDSRxPhyPend[0] | isr_g_ucTMDSRxPhyPend[1]) != 0) && (SP <= AWTO_PUMP_SP_MAX)) { ScalerTMDSPhySetDeferred(); } }
#ifndef AWTO_TMDS_PHY_PROBE
#define AWTO_TMDS_PHY_PROBE                                     0       // 1 = test image: per-lock PHY set-up timing to the sync ring (fw/diag/phyprobe.c)
#endif
#if(AWTO_TMDS_PHY_PROBE != 0)
#define AWTO_SYNC_EV_PHYT                                       0xEC    // test only: PHY set-up timing, arg = kind << 4 | port (sync.tsv)
extern __xdata unsigned char g_ucPhyProbeSkip;
extern void AwtoPhyProbeStart(unsigned char ucPort, unsigned char ucPath);
extern void AwtoPhyProbeWait(unsigned char ucKind);
extern bit AwtoPhyProbePlain(void);
extern void AwtoPhyProbeMark(void);
extern void AwtoPhyProbeStamp(unsigned char ucN);
#define AWTO_PHY_STAMP(n)                                       AwtoPhyProbeStamp(n)
extern void AwtoPhyProbeFld(unsigned char ucLoop, unsigned char ucCount);
#define AWTO_PHY_FLD(loop, cnt)                                 AwtoPhyProbeFld((loop), (cnt))
extern void AwtoPhyProbeEnd(unsigned char ucCdrOk);
#define AWTO_PHY_START(port, path)                              AwtoPhyProbeStart((port), (path))
#define AWTO_PHY_MARK()                                         AwtoPhyProbeMark()
#define AWTO_PHY_END(cdr)                                       AwtoPhyProbeEnd(cdr)
#define AWTO_PHY_FLD_WAIT(us)                                   { if(AwtoPhyProbePlain()) { DELAY_XUS_EXINT(us); } else { AwtoPhyProbeWait(0); } }
#define AWTO_PHY_CMU_WAIT(us)                                   { if(AwtoPhyProbePlain()) { DELAY_XUS_EXINT(us); } else { AwtoPhyProbeWait(1); } }
#else
#define AWTO_PHY_START(port, path)
#define AWTO_PHY_MARK()
#define AWTO_PHY_FLD(loop, cnt)
#define AWTO_PHY_STAMP(n)
#define AWTO_PHY_END(cdr)
#define AWTO_PHY_FLD_WAIT(us)                                   DELAY_XUS_EXINT(us)
#define AWTO_PHY_CMU_WAIT(us)                                   DELAY_XUS_EXINT(us)
#endif
#if(_AWTO_DDCCI_NOPOLL == 1)
#define AWTO_DDCCI_POLL()                                       // bisect: engine __code linked, never called
#define AWTO_WAIT_PUMP()
#define AWTO_DDCCI_FOLLOW(ch)
#elif(_AWTO_DDCCI_ENGINES == 3)
#define AWTO_DDCCI_POLL()                                       { if((AWTO_XB(AWTO_R_IIC_1_SET_SLAVE) != AWTO_DDCCI_WR_ADDR) || (g_ucAwtoDdcDef != 0) || ((AWTO_XB(AWTO_R_IIC_1_STATUS) | AWTO_XB(AWTO_R_IIC_2_STATUS) | AWTO_XB(AWTO_R_IIC_3_STATUS)) & AWTO_IIC_ATTN)) { AwtoDdcciPoll(); } AWTO_DBG_LINK_POLL(); }
#define AWTO_WAIT_PUMP()                                        { if(((AWTO_XB(AWTO_R_IIC_1_STATUS) | AWTO_XB(AWTO_R_IIC_2_STATUS) | AWTO_XB(AWTO_R_IIC_3_STATUS)) & AWTO_IIC_ATTN) != 0) { AwtoWaitPump(); } }
#define AWTO_DDCCI_FOLLOW(ch)
#else
#define AWTO_DDCCI_POLL()                                       { if((AWTO_XB(AWTO_R_IIC_1_SET_SLAVE) != AWTO_DDCCI_WR_ADDR) || (g_ucAwtoDdcDef != 0) || (AWTO_XB(AWTO_R_IIC_1_STATUS) & AWTO_IIC_ATTN)) { AwtoDdcciPoll(); } AWTO_DBG_LINK_POLL(); }
#define AWTO_WAIT_PUMP()                                        { if((AWTO_XB(AWTO_R_IIC_1_STATUS) & AWTO_IIC_ATTN) != 0) { AwtoWaitPump(); } }
#if((_AWTO_DDCCI_PARK == 1) || (_AWTO_DDCCI_FIXCH != 0))
#define AWTO_DDCCI_FOLLOW(ch)
#else
#define AWTO_DDCCI_FOLLOW(ch)                                   { AWTO_XB(AWTO_R_IIC_1_CH_SEL) = (AWTO_XB(AWTO_R_IIC_1_CH_SEL) & ~AWTO_F_IIC_1_CH_SEL_IIC_1_CH_SEL) | (ch); }
#endif
#endif
#else
#define AWTO_DDCCI_POLL()
#define AWTO_WAIT_PUMP()
#define AWTO_DDCCI_FOLLOW(ch)
#endif
#if((_AWTO_DEBUG_PORT == _ON) || (_AWTO_DDCCI_ENGINES != 0))
#define GET_OSD_DDCCI_STATUS()                                  (_OFF)
#endif
#if(defined(_AWTO_NEW_SETTINGS) && (_AWTO_DDCCI_ENGINES != 0))   // #67 DDC/CI row: the spare-engine 0x37 path on/off, fixed at boot
extern __xdata unsigned char g_ucAwtoDdcciOn;
#define AWTO_DDCCI_POLL_ON()                                    (g_ucAwtoDdcciOn != 0)
#else
#define AWTO_DDCCI_POLL_ON()                                    (1)
#endif
// #80 IP over DDC (fw/net/net.c, docs/ip-over-ddc.md): byte rings fed by DDC/CI op 0xD0 (Transport A, polled engine)
// and debug cmd 0x3D (Transport B, EXINT1 ISR); SLIP-framed Ethernet; ARP, ICMP echo, UDP echo + service. Work only when a
// transport raised g_ucAwtoNetRun (a host exchange): an idle link costs one XDATA byte test per pass.
#ifndef _AWTO_NET
#define _AWTO_NET                                               _OFF    // opt-in -D_AWTO_NET=_ON (Dan 2026-11-12, #165): 706 B XDATA, 4.8 KB code
#endif
#if(_AWTO_NET == _ON)
#define AWTO_NET_RING                                           128     // bytes per direction; divides 256 (BYTE indices wrap)
#define AWTO_NET_MASK                                           (AWTO_NET_RING - 1)
#define AWTO_NET_BUF                                            300     // one Ethernet frame (IP MTU 286), RX decode + TX encode
#define AWTO_NET_B_MAX                                          20      // 0x3D reply data: 4 hdr + 20 + chk = 25 FIFO bytes (as 0x3C)
#define AWTO_NET_A_MAX                                          9       // D1 reply data: 16-byte engine buffer - 6E len D1 seq flags free chk
#define AWTO_NET_A_IN                                           10      // D0 request data: len + D0 seq ctl ack + 10 + chk = 16
#define AWTO_NET_F_ACC                                          0x01    // reply flags: request __data taken
#define AWTO_NET_F_FULL                                         0x02    // not taken, RX ring full: resend with a new seq
#define AWTO_NET_F_BAD                                          0x04    // request checksum bad (B): nothing applied
#define AWTO_NET_F_RESET                                        0x08    // reset pending: no __data taken, none sent
#define AWTO_NET_F_ECHO                                         0x10    // raw loopback mode (ctl bit0)
#define AWTO_NET_F_MORE                                         0x20    // TX bytes beyond this reply
#define AWTO_NET_F_UP                                           0x80    // always set: a net firmware answered
#define AWTO_NET_CTL_ECHO                                       0x01
#define AWTO_NET_CTL_RESET                                      0x80
typedef struct
{
    unsigned char ucRxHead;                     // host -> fw ring: written by the transport (ISR for B)
    unsigned char ucRxTail;                     // read by AwtoNetPoll
    unsigned char ucTxHead;                     // fw -> host ring: written by AwtoNetPoll
    unsigned char ucTxTail;                     // advanced by the transport on the host's ack
    unsigned char ucBSeq;                       // 0x3D: last host seq (a repeat = retry: nothing re-applied)
    unsigned char ucBFlags;                     // its ACC / FULL result
    unsigned char ucASeq;                       // DDC/CI 0xD0: same
    unsigned char ucAFlags;
    unsigned char ucCtl;                        // host ctl of the last new exchange (bit0 echo)
    unsigned char ucReset;                      // 1 = AwtoNetPoll empties rings + frame state (transports pause)
    unsigned char pucRx[AWTO_NET_RING];
    unsigned char pucTx[AWTO_NET_RING];
} StAwtoNetLink;
extern __xdata StAwtoNetLink g_stAwtoNet;
extern __xdata unsigned char g_ucAwtoNetRun;
extern void AwtoNetPoll(void);
extern unsigned char AwtoNetXchgA(unsigned char *pucQ, unsigned char ucN, unsigned char *pucR);
#define AWTO_NET_POLL()                                         { if(g_ucAwtoNetRun != 0) { AwtoNetPoll(); } }
#else
#define AWTO_NET_POLL()
#endif
// #60 input-switch timeline (fw/log/swlog.c): mode-state changes, panel power actions, T3 wait in ms; HPD-low counters.
#define AWTO_SW_EVENTS                                          64      // #78: a wake logs ~45; repeats of the last event are dropped
#define AWTO_SW_EV_MODE                                         0x01    // arg = new isr_g_stModeInfo mode state
#define AWTO_SW_EV_POWER                                        0x10    // arg = UserCommonInterfacePanelPowerAction event
#define AWTO_SW_EV_T3                                           0x20    // arg 0 = T3 wait start, 1 = end
#define AWTO_SW_EV_CMD                                          0x40    // arg = switch command (test cmd 0x30..0x33)
#define AWTO_SW_EV_HOLD_BLOCK                                   0x50    // OsdDispDisableOsd blocked by a hold (#28); arg = mode state
#define AWTO_SW_EV_PANEL                                        0x11    // #162 panel machine: arg = old state << 4 | new state; ring value = ms in the old state
#define AWTO_SW_EV_PANEL_X                                      0x12    // #162 arg AWTO_PNL_X_*: HPD timeout, link fail, a pin / PWM write outside the machine
#define AWTO_SW_EV_BLANK                                        0x80    // backlight kept on, picture blanked instead (#60 step 2); arg = site
#ifndef _AWTO_LOOP_PROF
#define _AWTO_LOOP_PROF                                         _OFF    // -D_AWTO_LOOP_PROF=_ON: per-handler main-loop cost (fw/diag/loopprof.c)
#endif
#define AWTO_LP_SLOTS                                           13
typedef struct
{
    unsigned char ucReset;                      // host writes 1: zeroed at the next pass start
    unsigned int usPer;                         // Timer2 counts per 1 ms tick
    unsigned long ulPasses;
    unsigned long pulT2[AWTO_LP_SLOTS];         // Timer2 counts per segment (scripts/loop_prof.py SLOTS)
    unsigned char ucPsOnly;                     // host writes 1: count only passes in power status SAVING (#144)
} StAwtoLoopProf;
#if(_AWTO_LOOP_PROF == _ON)
extern void AwtoLpMark(unsigned char ucK);
#define AWTO_LP(k)                                              AwtoLpMark(k)
#else
#define AWTO_LP(k)
#endif
#ifndef _AWTO_DP_FRAME_WAIT
#define _AWTO_DP_FRAME_WAIT                                     _ON     // #60: DP Rx1 two-frame waits from the measured frame (fw/dp/dpframe.c)
#endif
#if(_AWTO_DP_FRAME_WAIT == _ON)
extern void AwtoDpFrameSet(unsigned long ulVBs2BsCount);
extern unsigned int AwtoDpTwoFramesMs(void);
extern unsigned int AwtoDpOneFrameMs(void);
extern void AwtoDpFrameClear(void);
extern unsigned char AwtoDpFrameKnown(void);
#define AWTO_DP_FRAME_KNOWN()                                   AwtoDpFrameKnown()
#define AWTO_DP_TWO_FRAMES()                                    AwtoDpTwoFramesMs()
#define AWTO_DP_ONE_FRAME()                                     AwtoDpOneFrameMs()
#define AWTO_DP_FRAME_SET(n)                                    AwtoDpFrameSet(n)
#define AWTO_DP_FRAME_CLEAR()                                   AwtoDpFrameClear()
#else
#define AWTO_DP_TWO_FRAMES()                                    _DP_TWO_FRAME_TIME_MAX
#define AWTO_DP_ONE_FRAME()                                     _DP_ONE_FRAME_TIME_MAX
#define AWTO_DP_FRAME_SET(n)
#define AWTO_DP_FRAME_CLEAR()
#define AWTO_DP_FRAME_KNOWN()                                   1
#endif
// #438 DP Rx1 scan = state machine, one step per main-loop pass (ScalerDPRx1_SeptPhy.c). One MN_MEAS window (frames N, N + 1)
// feeds display format, interlace check and stream clock (one block, B858..B85C, regdb).
typedef struct
{
    unsigned long ulN;                          // V BS-to-BS of frame N, crystal clocks (21 bits)
    unsigned long ulN1;                         // frame N + 1
    unsigned long ulPCode;                      // stream clock tracking: final P code (part A -> part B)
    unsigned int usHln;                         // H BS-to-BS, 1/2 link clocks (frame N + 1)
    unsigned char ucVbidN;                      // VB-ID 2 ms after frame N / at frame N + 1
    unsigned char ucVbidN1;
} StAwtoDpMeas;
extern __xdata StAwtoDpMeas g_stAwtoDpMeas;
extern unsigned char AwtoDpScanBusy(void);
extern void AwtoDpScanSettle(void);
#define AWTO_DPS_LOG_MEAS                                       0x3A    // sync F2 rows: MN_MEAS not done (expired)
#define AWTO_DPS_LOG_VBLK                                       0x3B    // frame edge after the display format start not seen (expired, scan goes on)
#define AWTO_DPS_LOG_STALE                                      0x3C    // scan not stepped: restarted
#ifndef _AWTO_TMDS_MODE_MEM
#define _AWTO_TMDS_MODE_MEM                                     _ON     // #78: per port RAM bit "worked at 1:40 last": the PHY set-up tries it first (RL6449_Series_TMDSRx2/3.c)
#endif
#define AWTO_TMDS_MEM_D2                                        _BIT0   // isr_g_ucAwtoTmdsMem bit n = port worked at 1:40; bit n + 4 = this try came from the memory (logged by AwtoSyncScan)
#define AWTO_TMDS_MEM_D3                                        _BIT1
#define AWTO_TMDS_MEM_NV_SHIFT                                  2       // bit n + 2 = the bit came from the NVRAM at boot, not yet confirmed by a scan
#if(_AWTO_TMDS_MODE_MEM == _ON)
extern volatile __xdata BYTE isr_g_ucAwtoTmdsMem;
#define AWTO_TMDS_MEM_USE(b)                                    (((isr_g_ucAwtoTmdsMem & (b)) != 0) ? ((isr_g_ucAwtoTmdsMem |= ((b) << 4)), _TRUE) : _FALSE)
#define AWTO_TMDS_MEM_CLR(b)                                    (isr_g_ucAwtoTmdsMem &= ~((b) | ((b) << AWTO_TMDS_MEM_NV_SHIFT)))
#define AWTO_TMDS_MEM_NOTE(b, r, hs)                            { if((r) != _SOURCE_NONE) { AwtoTmdsMemNote((b), ((hs) != 0) ? _TRUE : _FALSE); } }   // AwtoTmdsMemNote: RL6449_Series_TMDS.c
#else
#define AWTO_TMDS_MEM_USE(b)                                    _FALSE
#define AWTO_TMDS_MEM_CLR(b)
#define AWTO_TMDS_MEM_NOTE(b, r, hs)
#endif
#ifndef _AWTO_LOOP_SPLIT
#define _AWTO_LOOP_SPLIT                                        _ON     // #75: slow checks every AWTO_SLOW_MS, not every pass (fw/diag/loopsplit.c)
#endif
#define AWTO_SLOW_MS                                            10      // detection latency <= 10 ms + 1 pass (limit 50 ms, #75)
#define AWTO_SLOW_JUDGE                                         0       // SysJudgeCheckStatus (48.6 % of an ACTIVE pass, #75)
#define AWTO_SLOW_CABLE                                         1       // SysSourceCableDetection
#define AWTO_SLOW_SLOTS                                         2
typedef struct
{
    unsigned int usFastRate;                    // main-loop passes in the last ~1 s (= isr_g_stAwtoDiag.usLoopRate)
    unsigned int usSlowRate;                    // AWTO_SLOW_JUDGE runs in the last ~1 s (~1000 / AWTO_SLOW_MS)
    unsigned int usSlowRuns;                    // AWTO_SLOW_JUDGE runs, free-running
    unsigned int usMaxGapMs;                    // longest gap between two AWTO_SLOW_JUDGE runs in the last ~1 s
} StAwtoLoop;
#if(_AWTO_LOOP_SPLIT == _ON)
extern __xdata StAwtoLoop g_stAwtoLoop;
extern bit AwtoSlowDue(unsigned char ucSlot);
#define AWTO_SLOW_DUE(k)                                        AwtoSlowDue(k)
#else
#define AWTO_SLOW_DUE(k)                                        _TRUE
#endif
#ifndef _AWTO_SPLIT_CABLE
#define _AWTO_SPLIT_CABLE                                       _OFF    // _ON: cable detection on the slow path too: +6 % loop, but ACTIVE ~50 ms later at cold boot (#75)
#endif
#if(_AWTO_SPLIT_CABLE == _ON)
#define AWTO_SLOW_DUE_CABLE()                                   AWTO_SLOW_DUE(AWTO_SLOW_CABLE)
#else
#define AWTO_SLOW_DUE_CABLE()                                   _TRUE
#endif
#ifndef _AWTO_SPLIT_JUDGE
#define _AWTO_SPLIT_JUDGE                                       _ON     // SysJudgeCheckStatus on the slow path (#75)
#endif
#if(_AWTO_SPLIT_JUDGE == _ON)
#define AWTO_SLOW_DUE_JUDGE()                                   AWTO_SLOW_DUE(AWTO_SLOW_JUDGE)
#else
#define AWTO_SLOW_DUE_JUDGE()                                   _TRUE
#endif
#ifndef _AWTO_SW_MARKS
#define _AWTO_SW_MARKS                                          _OFF    // -D_AWTO_SW_MARKS=_ON: log main-loop segments >= AWTO_SW_SLOW_MS (#60)
#endif
#define AWTO_SW_SLOW_MS                                         20      // 7x a 4K60 pass (2.7 ms): only real stalls get logged
#define AWTO_SW_EV_SLOW                                         0x91    // arg = mark k: the __code before mark k took >= AWTO_SW_SLOW_MS
#define AWTO_SW_EV_RESET_AT                                     0x92    // arg = mark k: a mode reset target was set in the __code before mark k
#if(_AWTO_SW_MARKS == _ON)
extern void AwtoSwMark(unsigned char ucK);
#define AWTO_SW_MARK(k)                                         AwtoSwMark(k)
#define AWTO_SW_POLL_MARKS()                                    AwtoSwPoll()   // mode change logged right after judge / mode handler
#else
#define AWTO_SW_MARK(k)
#define AWTO_SW_POLL_MARKS()
#endif
#define AWTO_SW_EV_PROBE                                      0x90    // switch-path probe (#60); arg = site, names in scripts/sw_timeline.py
typedef struct
{
    unsigned char ucId;
    unsigned char ucArg;
    unsigned int usMs;
} StAwtoSwEv;
typedef struct
{
    unsigned char ucMagic;                      // 'S'
    unsigned char ucSeq;                        // +1 per arm
    unsigned char ucPort;                       // armed for this port (_Dn_INPUT_PORT)
    unsigned char ucN;                          // events recorded since the arm (max AWTO_SW_EVENTS)
    unsigned int usT0;                          // d_isr_g_usTimerCounter at the arm
    unsigned char ucLastMode;
    volatile unsigned char ucHpdLow[4];                  // HPD-low writes per port D0..D3 since boot (wraps)
    unsigned char ucHoldBlocks;                 // SDK OSD paths stopped by a held visual (#28), wraps
    StAwtoSwEv stEv[AWTO_SW_EVENTS];
} StAwtoSw;
extern volatile __xdata StAwtoSw isr_g_stAwtoSw [[awto::isr_shared("main and ISRs append to the event log; the T2 ISR only reads the counters")]];
extern void AwtoSwEvent(unsigned char ucId, unsigned char ucArg);
extern void AwtoSwArm(unsigned char ucPort);
extern void AwtoSwPoll(void);
#ifndef _AWTO_PANEL_LOG
#define _AWTO_PANEL_LOG                                         _ON     // every panel / backlight call with its outcome, real pin changes (#144)
#endif
#if(_AWTO_PANEL_LOG == _ON)
extern void AwtoPanelPinLog(unsigned char ucWhat);       // bit 1 = backlight pin (else VDD), bit 0 = the level written
#else
#define AwtoPanelPinLog(w)
#endif
extern void AwtoSwRec(unsigned char ucId, unsigned char ucArg);
// #162 panel machine line (UserCommonInterface.c): ring line + switch log. Transition (11): value = ms in the old state;
// request (10): who. No function of its own: its params would cost XDATA / DATA overlay (both full, #162 s3b).
#define AWTO_PNL_LOG(id, arg, val)                              { AwtoSyncPush((id), (arg), (val)); AwtoSwRec((id), (arg)); }
extern void AwtoSysLog(unsigned char ucArg, unsigned char ucWhy, unsigned long ulMs);
extern void AwtoSwMode(unsigned char ucMode);
// #216 blocking-wait log: every ScalerTimerDelayXms / PollingFlagProc / WaitForEvent call, newest last, wraps. Host: scripts/wait_log.py.
#ifdef _AWTO_OSD_HWTEST
#define AWTO_WAIT_N                                             32      // test image: 256 B less XDATA for its test ops (#340); wait_log.py --n 32
#else
#define AWTO_WAIT_N                                             64      // newest waits kept (XDATA is scarce, #233); ucTotal counts all
#endif
#define AWTO_WAIT_DELAY                                         0       // arg = ms asked
#define AWTO_WAIT_POLL                                          1       // arg = register polled
#define AWTO_WAIT_EVENT                                         2       // arg = event type
#define AWTO_WAIT_TIMEOUT                                       0x80    // kind bit: poll / event expired
#define AWTO_WAIT_BANK_SHIFT                                    3       // kind bits 6:3 = bank of the caller (0xFFFF pc < common_end: common)
typedef struct
{
    unsigned int usMs;                          // fw ms (AwtoMs low word) when the wait ended
    unsigned char ucKind;                       // AWTO_WAIT_* | AWTO_WAIT_TIMEOUT
    unsigned int usArg;
    unsigned char ucDur;                        // ms waited, saturates at 255
    unsigned int usPc;                          // return address of the wait call (caller; with the bank, a map lookup)
} StAwtoWaitEv;
typedef struct
{
    unsigned char ucTotal;                      // logged waits (>= 1 ms or expired) up to AWTO_WAIT_N, then N..2N-1; entry (total - 1) % AWTO_WAIT_N is the newest
    unsigned char ucQuick;                      // waits that ended inside the same ms: counted only, wraps
    unsigned char ucSpMax;                      // highest SP seen inside AwtoWaitLog (called from a wait function): stack depth at a wait
    StAwtoWaitEv stEv[AWTO_WAIT_N];
} StAwtoWait;
extern __xdata StAwtoWait g_stAwtoWait;
extern void AwtoWaitLog(unsigned char ucKind, unsigned int usArg, unsigned int usT0, unsigned int usPc);   // usT0 = AwtoMs low word at the wait's start
// First statement of a wait function placed in common (called without a bank stub, nothing pushed yet): the caller's return
// address from the 8051 stack and the bank it runs in.
#define AWTO_WAIT_CALLER(pc, bk)                                { __idata unsigned char *p_ = (__idata unsigned char *)SP; \
                                                                  (pc) = ((unsigned int)p_[0] << 8) | p_[-1]; (bk) = d_isr_bs_cur; }
#define AWTO_BPROF(k)                                           AwtoSwEvent(AWTO_SW_EV_PROBE, (k))   // #144 boot profile sites
#define AWTO_SW_HPD(port, x)                                    (isr_g_stAwtoSw.ucHpdLow[port] += ((x) == 0))   // counter only (ISRs too); no branch (constant x)
// #139 sync / power-on log (fw/log/sync.c): ring of stage events per episode (power on, switch, wake), on the console /
// selector and over I2C at map symbol _g_stAwtoSync (host: scripts/sync_log.py, rtd_diag.py --sync). Bytes only (LE = BE layout).
// GENERATED-BEGIN awto_port_cnt
#define AWTO_PS_N                                               16       // selector signal rows (fw/awto/portsig.tsv)
#define AWTO_PS_CNT_N                                           1       // inputs whose rising edges are counted (fw/awto/portsig.tsv cnt rows)
#define AWTO_PS_COUNT(i, v)                                     { if((v) != 0) { if(i == 28) { g_pucAwtoInCnt[0]++; } } }
// GENERATED-END awto_port_cnt
extern __xdata unsigned char g_pucAwtoInCnt[];   // fw/input/inputs.c: rising edges per counted input (wraps), read by the selector
#define AWTO_SYNC_N                                             88      // a boot episode is ~80 lines with the gap lines (#284); divides WRAP (#233)
#define AWTO_SYNC_WRAP                                          176     // seq counts 0..175 (a multiple of AWTO_SYNC_N): entry = seq % N
#define AWTO_SYNC_IDX(s)                                        ((unsigned char)((s) % AWTO_SYNC_N))
#define AWTO_SYNC_NEXT(s)                                       ((unsigned char)((((s) + 1) >= AWTO_SYNC_WRAP) ? 0 : ((s) + 1)))
#define AWTO_SYNC_BACK(s, n)                                    ((unsigned char)(((s) >= (n)) ? ((s) - (n)) : ((s) + AWTO_SYNC_WRAP - (n))))
typedef struct                                  // 8 B
{
    unsigned char ucId;                         // AWTO_SW_EV_* (mirrored) or AWTO_SYNC_EV_*
    unsigned char ucArg;                        // port byte for port events
    unsigned char ucMsHi;                       // isr_g_stAwtoDiag.usT2Isr (1 ms) at the event
    unsigned char ucMsLo;
    unsigned char pucVal[4];                    // value, high byte first (fw/awto/sync.tsv fmt)
} StAwtoSyncEv;
#ifndef _AWTO_DRAM_LOG
#define _AWTO_DRAM_LOG                                          _ON     // ON (default): the ring's history lives in the DDR (docs/dram-log-design.md), XDATA keeps a tail
#endif
#define AWTO_SYNC_TAIL                                          32      // DRAM log: XDATA entries (power of 2): collapse look-back, console cache, lines waiting for the DDR
typedef struct                                  // 10 B
{
    StAwtoSyncEv stEv;                          // the 8 B ring entry (ms = low 16 bits)
    unsigned char ucMs3;                        // ms bits 31..24
    unsigned char ucMs2;                        // ms bits 23..16
} StAwtoSyncTl;
typedef struct
{
    unsigned char ucMagic0;                     // 'S'
    unsigned char ucMagic1;                     // 'Y'
    unsigned char ucVersion;                    // 3: ucN / ucWrap in the header; 4: DRAM log (tail in XDATA, history in the DDR)
    unsigned char ucSeq;                        // next event's seq, 0..AWTO_SYNC_WRAP-1; entry = stEv[seq % AWTO_SYNC_N]
    unsigned char ucEpSeq;                      // seq of the current episode's first event
    unsigned char ucKind;                       // AWTO_SYNC_K_* of the current episode
    unsigned char ucPort;                       // its port (0xFF = auto / unknown)
    unsigned char ucT0Hi;                       // usT2Isr at its start
    unsigned char ucT0Lo;
    unsigned char ucDone;                       // mode reached ACTIVE / NOSIGNAL / NOSUPPORT / POWER SAVING since the start
    unsigned char ucOpenReq;                    // console auto-open pending (fw/osd/console.c AwtoSyncConPoll); AWTO_SYNC_OPEN_KEY = by UP+DOWN
    unsigned char ucSpare;                      // #150: repeats of the last line pair not yet written (AwtoSyncPush)
    unsigned char ucN;                          // AWTO_SYNC_N: entries the ring shows (hosts size the read from this)
    unsigned char ucWrap;                       // AWTO_SYNC_WRAP
#if(_AWTO_DRAM_LOG == _ON)
    unsigned char ucGen;                        // DDR ring generation: entries of another generation are not ours (a cold power-up bumps it)
    unsigned char ucBoot;                       // boots since the DDR ring was made (wraps)
    unsigned char ucPend;                       // tail entries not yet in the DDR
    unsigned char ucLost;                       // lines dropped (tail full of pending lines in a path that cannot flush), 255 max
    unsigned char ucHead;                       // tail slot of the next line (stTl[ucHead % AWTO_SYNC_TAIL]); the newest line is ucHead - 1
    unsigned long ulWr;                         // absolute index of the oldest pending line = the next one written to the DDR (slot ulWr % AWTO_DLOG_SLOTS)
    unsigned char ucOld;                        // of the pending lines, the oldest ucOld are the previous boot's (kept over the reset)
    StAwtoSyncTl stTl[AWTO_SYNC_TAIL];
#else
    StAwtoSyncEv stEv[AWTO_SYNC_N];
#endif
} StAwtoSync;
// The ring is no-init XDATA at the top of the linker pool (fw/rl6449_memory.toml pool end = AWTO_SYNC_ADDR): the crt RAM clear stops
// below it, so a warm reset / watchdog bite keeps the previous boot's lines (AwtoSyncInit validates it, a cold power-up clears it).
#if(_AWTO_DRAM_LOG == _ON)
#define AWTO_SYNC_ADDR                                          0xF53F
#else
#define AWTO_SYNC_ADDR                                          0xF3C9
#endif
typedef char tAwtoSyncEnd[(AWTO_SYNC_ADDR + sizeof(StAwtoSync) == 0xF697) ? 1 : -1];     // ends where the backlight knob starts
// Flash-in-video run result (#403 dual writer, StAwtoVfRes in fw/test/video_flash.h): 14 B no-init right below the sync ring (pool end =
// AWTO_VFRES_ADDR, fw/rl6449_memory.toml): the writer copy fills it before its self-reset, the next boot reports it.
#define AWTO_VFRES_ADDR                                         (AWTO_SYNC_ADDR - 14)
#if(_AWTO_DRAM_LOG == _ON)
typedef char tAwtoVfResPin[(AWTO_VFRES_ADDR == 0xF531) ? 1 : -1];     // pinned: a new image reads the record an older image's copy wrote
#endif
// Post-flash console hold (Dan 2026-12-09): the device manifest's image id this boot saw, 6 B no-init below the run result (pool end).
// A warm boot whose manifest id differs (or no record: an older image ran) came after a flash (fw/diag/wdt.c AwtoPostFlashCheck).
#define AWTO_IMGSEEN_N                                          6       // magic, image id (manifest bytes 0x08..0x0B), check
#define AWTO_IMGSEEN_ADDR                                       (AWTO_VFRES_ADDR - AWTO_IMGSEEN_N)
#define AWTO_IMGSEEN_MAGIC                                      0x49
#define AWTO_IMGSEEN_SEED                                       0x3C    // check = seed ^ magic ^ id bytes
#define AWTO_MAN_BANK                                           0x0F    // device manifest sector 0xFD000 (scripts/flash_manifest.py MANIFEST_ADDR)
#define AWTO_MAN_ADDR                                           0xD000
#define AWTO_MAN_ID_OFS                                         0x08    // header: "AWFM", version, flags, count u16, image_id u32 LE (SHA-256 bytes 0..3)
#define AWTO_MAN_COMMIT                                         0xDF00  // commit page: "AWOK" programmed last (blank / torn = no manifest)
#define AWTO_PF_IMAGE                                           1       // g_ucAwtoPostFlash: the manifest image id changed over a warm reset
#define AWTO_PF_VFLASH                                          2       // a flash-in-video run record was reported this boot
extern __xdata unsigned char g_ucAwtoPostFlash;    // != 0: this boot came after a flash; the console holds AWTO_CON_FLASH_HOLD_MS
extern __xdata unsigned char g_ucAwtoMixedBank;    // != 0: that writer bank is from another build (VfBoot, #437): console held, red row
extern void AwtoPostFlashCheck(void);
extern unsigned char AwtoFlashedBoot(void);          // #466: 1 = boot after a flash / an unfinished install (writer copy check due)
extern unsigned char AwtoConMode(void);             // console_mode as the console acts on it (Off -> Until signal after a flash)
extern void AwtoConVfRow(void);                     // fw/osd/console_log.c: latch the writer progress row (#416)
extern __xdata __at(AWTO_SYNC_ADDR) StAwtoSync g_stAwtoSync;
extern __xdata StAwtoSyncEv g_stAwtoSyncPin;  // #150: this boot's reason line, kept out of the ring
// Entry access (8 B ring entry view): AWTO_SYNC_ENT(n) = the entry n lines back (tail / ring, n <= 16 in the DRAM log), AwtoSyncAt(seq) = any
// line the ring shows (AWTO_SYNC_N back; a DRAM log reads the DDR for older ones into a 2-entry cache).
extern __xdata unsigned char g_ucAwtoAtLaps;        // AwtoSyncAt: AWTO_SYNC_WRAP laps further back (console start row only, fw/log/hostnote.c)
extern __xdata unsigned char g_ucAwtoDdrOff;        // 1 while the memory is powered off (ScalerMemoryPowerControl; fw/log/hostnote.c)
extern __xdata unsigned char g_ucAwtoDdrUp;         // 1 after this boot's first memory power up (fw/log/hostnote.c)
extern void AwtoDdrSnap(unsigned char __xdata *pucOut);   // #428 DC state for the DRAM log diagnostics (ScalerMemory.c)
extern __xdata unsigned int g_usAwtoDdrFix;         // #392 CMD << 8 | LEN of a reserved MCU_DC port A command cleared, 0 = none (fw/log/hostnote.c)
#ifndef _AWTO_DDR_KEEP
#define _AWTO_DDR_KEEP                                          _ON     // #365 ON: memory, its PLLs, crystal and M2PLL stay up over power saving / power off; OFF = SDK power-down
#endif
extern __xdata unsigned char g_ucAwtoDdrKept;       // #365 1 = power saving / off entered with memory + clocks kept: the wake skips the clock select (ScalerMemory.c)
#if(_AWTO_DDR_KEEP == _ON)
extern unsigned long ScalerTMDSRxPsRefKhz(void);    // #365 power-saving freq-detect reference, kHz (RL6449_Series_TMDSRx2.c)
#endif
#if(_AWTO_DRAM_LOG == _ON)
#define AWTO_SYNC_ENT(n)                                        ((unsigned char __xdata *)&g_stAwtoSync.stTl[(unsigned char)(g_stAwtoSync.ucHead - (n)) & (AWTO_SYNC_TAIL - 1)])
extern unsigned char __xdata *AwtoSyncAt(unsigned char ucSeq);
extern __xdata unsigned long g_ulAwtoBootAbs;       // absolute index of this boot's boot line (fw/log/sync.c)
extern __xdata unsigned long g_ulAwtoEpAbs;         // absolute index of the current episode's start row (fw/log/sync.c)
#define AWTO_DLOG_AT_B                                          10          // AwtoSyncAt entry: 8 B + ms bits 31..16 (offsets 8, 9) for tail and DDR lines alike
// DDR ring: 2^15 slots of one 16 B burst (entry), header burst just below, the note store (AWTO_DDRN_*) just above (docs/dram-log-design.md)
#define AWTO_DLOG_SLOTS                                         32768UL
#define AWTO_DLOG_UNITS0                                        0x3EC000UL  // first entry; ring ends at AWTO_DDRN_UNITS0
#define AWTO_DLOG_HDR_UNITS                                     0x3EBFFEUL  // header burst
#define AWTO_DLOG_ENTRY_UNITS                                   2
#define AWTO_DLOG_HINT_EVERY                                    64          // header hint (newest entry index) rewritten every 64 entries: a warm start scans <= 64 slots forward
#define AWTO_DLOG_DRAIN_MAX                                     4           // entries a main-loop pass writes to the DDR (~75 us each)
extern void AwtoDlFlush(unsigned char ucOp);                    // main context only: write up to ucOp & 0x3F pending tail lines to the DDR; ucOp | 0x80 = also before Timer2
#define AWTO_DLOG_DRAIN()                                       AwtoDlFlush(AWTO_DLOG_DRAIN_MAX)
#define AWTO_TC_DLOG_FILL                                       0xB4    // test cmd: 34000 demo lines (> the DDR ring) at the drain rate: wrap test
#else
#define AWTO_SYNC_ENT(n)                                        ((unsigned char __xdata *)&g_stAwtoSync.stEv[AWTO_SYNC_IDX(AWTO_SYNC_BACK(g_stAwtoSync.ucSeq, (n)))])
#define AwtoSyncAt(s)                                           ((unsigned char __xdata *)&g_stAwtoSync.stEv[AWTO_SYNC_IDX(s)])
#define AWTO_DLOG_DRAIN()
#endif
#define AWTO_SYNC_K_POWER_ON                                    1
#define AWTO_SYNC_K_SWITCH                                      2
#define AWTO_SYNC_K_WAKE                                        3
#define AWTO_SYNC_K_POWER_KEY                                   4
#define AWTO_SYNC_K_LOST                                        5       // picture lost: ACTIVE / DISPLAY SETTING -> SEARCH (zero = the judge pass that saw it)
#define AWTO_SYNC_BEGIN_IN                                      0x01    // BEGIN value bits 31..24: a switch inside an unsettled episode (no new start)
#define AWTO_SYNC_EV_BEGIN                                      0xC0    // arg kind, value port
#define AWTO_SYNC_EV_TMDS                                       0xC1    // predetect on, HDMI (clock not measured yet)
#define AWTO_SYNC_EV_TMDS_CLK                                   0xC6    // HDMI freq detector stable: value = measured TMDS clock, 0.1 MHz
#define AWTO_SYNC_EV_DP                                         0xC2    // predetect on, DP: value = link rate << 8 | lanes (DPCD 100h / 101h)
#define AWTO_SYNC_EV_LOST                                       0xC4    // predetect off
#define AWTO_SYNC_EV_TIMING                                     0xC5    // timing confirmed: value = H << 16 | V
#define AWTO_SYNC_EV_VFREQ                                      0xC7    // display setting done: exact V freq, mHz (#34)
#define AWTO_SYNC_EV_PCLK                                       0xC8    // exact pixel clock, kHz
#define AWTO_SYNC_EV_VMOVE                                      0xC9    // #460 seamless rate change in ACTIVE: value = old V freq, mHz; C7 + C8 (new) join its row
#define AWTO_SYNC_EV_CONSOLE                                    0xCA    // the console opened by itself
#define AWTO_SYNC_EV_WAKE                                       0xCB    // + AWTO_WAKE_T_*: a trigger woke the monitor, arg = port
#define AWTO_SYNC_EV_DEADPORT                                   0xDF    // #84: arg 1 = port with no cable refused, 2 = fixed port without cable -> auto search; value = port
#define AWTO_SYNC_EV_SEL                                        0xE0    // input selector (#132): arg AWTO_SEL_EV_*, value = port of the item (0xFF = Auto)
#define AWTO_SEL_EV_OPEN_KEY                                    0x01    // opened by SOURCE, highlight on the value
#define AWTO_SEL_EV_OPEN_CARD                                   0x02    // opened by the SDK no-signal / power-saving wake event
#define AWTO_SEL_EV_KEPT_IDLE                                   0x03    // idle commit on the input it opened on: closed, no switch
#define AWTO_SEL_EV_KEPT_AUTO                                   0x04    // AUTO on the input it opened on: closed, no switch
#define AWTO_SEL_EV_CANCEL                                      0x05    // MENU: closed, the input it opened on kept
#define AWTO_SEL_EV_NOCABLE                                     0x06    // take of a port with no cable: switched, dead-port auto search held off
#define AWTO_SEL_EV_NOPORT                                      0x08    // take ignored: the item is no port of this board (value = item)
#define AWTO_SEL_EV_RESET                                       0x09    // closed by the SDK OSD reset (mode reset / signal back), nothing to take
#define AWTO_SEL_EV_CON_CLOSE                                   0x0A    // SOURCE closed a console that opened by itself, for the selector
#define AWTO_SEL_EV_CON_KEY                                     0x0B    // a key closed a console that opened by itself (console_mode Until signal / After sync)
#define AWTO_SEL_EV_CON_DONE                                    0x0C    // AWTO_CON_HOLD_MS after the picture came: the console that opened by itself closed itself
#define AWTO_CON_MODE_OFF                                       0       // registry console_mode (id 110): never opens by itself
#define AWTO_CON_MODE_UNTIL                                     1       // opens, closes AWTO_CON_HOLD_MS after ACTIVE; no picture keeps it open
#define AWTO_CON_MODE_ALWAYS                                    2       // stays open
#define AWTO_CON_MODE_AFTER                                     3       // default (#464): no OSD during bring-up; opens at the settled episode as Until signal, closes AWTO_CON_AFTER_HOLD_MS after ACTIVE
#define AWTO_CON_HOLD_MS                                        3000    // Dan 2026-11-15 (#218, "closes 3 s after ACTIVE"): last lines of the episode readable before it closes
#define AWTO_CON_AFTER_HOLD_MS                                  10000   // After sync log up this long after ACTIVE: Dan pop-up 2026-12-12 (#464 body), no datasheet
#define AWTO_CON_FLASH_HOLD_MS                                  30000   // post-flash log hold: Dan pop-up 2026-12-09 (10/30/60 s/until cleared -> 30 s), #472
#define AWTO_SEL_EV_CON_FLASH                                   0x0D    // AWTO_CON_FLASH_HOLD_MS after the picture came on the boot after a flash: closed itself
#define AWTO_SEL_EV_CON_AFTER                                   0x0E    // AWTO_CON_AFTER_HOLD_MS after the picture came (After sync, #464): closed itself
#define AWTO_SEL_EV_CON_HOST                                    0x0F    // test cmd 0x27 (host clear) closed the console (#472)
#define AWTO_SEL_EV_NOIN_HOLD                                   0x10    // #489 no input hold started, value = minutes
#define AWTO_SEL_EV_NOIN_END                                    0x11    // #489 no input hold ran out: power saving, value = minutes
#define AWTO_SYNC_EV_WAKE_OFF                                   0xCF    // arg = trigger + 1, value = port: wake suppressed
#define AWTO_SYNC_EV_BOOT                                       0xD0    // arg = AWTO_BOOT_* (first line of the power-on episode)
#define AWTO_SYNC_EV_STAGE                                      0xD1    // arg = diag stage 1..8
#define AWTO_SYNC_EV_INIT                                       0xD2    // arg 1 MCU init, 2 Timer2 tick, 3 watchdog run-time mode
#define AWTO_SYNC_EV_UNPLUG                                     0xD3    // arg = port: a cable unplug woke the monitor (AWTO_WAKE_T_UNPLUG)
#define AWTO_SYNC_EV_NV                                         0xD4    // #150 NVRAM save timing: arg 1..5 (sync.tsv), value = ms since the last poke
#define AWTO_NV_LOG_FLASH_TYPE                                  0x0C    // AWTO_SYNC_EV_NV arg: flash type the SDK detected (tFlashInformation index), at the first NVRAM step after it
#define AWTO_SYNC_REPEAT_LINES                                  2       // lines the repeat collapse compares (AwtoSyncSame back 2 and 3)
#define AWTO_SYNC_EV_REPEAT                                     0xD5    // #150 the 2 lines above repeated value times (collapsed)
#define AWTO_SYNC_EV_SDKWAKE                                    0xD6    // #150 wake from power saving not by our poll: arg port, value poll state
#define AWTO_SYNC_EV_MSTEP                                      0xE2    // #165 M-domain / DCLK fine-tune step: arg = step (AWTO_MSTEP), value = arg << 16 | val
#define AWTO_SYNC_EV_MEM                                        0xE3    // #165 memory work mode (test cmds 0x0C / 0x0D): arg AWTO_MEM_LOG_* or AWTO_MEM_LOG_SEL + memory select
#define AWTO_MEM_LOG_FORCE                                      0x01    // frame buffer forced, display setting re-run
#define AWTO_MEM_LOG_RELEASE                                    0x02    // back to the SDK choice, display setting re-run
#define AWTO_MEM_LOG_ALREADY_FORCED                             0x03
#define AWTO_MEM_LOG_ALREADY_SDK                                0x04
#define AWTO_MEM_LOG_STORED                                     0x05    // not ACTIVE: takes effect at the next display setting
#define AWTO_MEM_LOG_NO_FRC                                     0x06    // _AWTO_FRC off: frame buffer not built
#define AWTO_MEM_LOG_SEL                                        0x10    // + _FRAME_SYNC_LINE_BUFFER.._FREE_RUN_NO_INPUT: memory select changed (display setting)
#define AWTO_MEM_LOG_REINIT                                     0x20    // #353 memory power cycle (DDR PLL, DC SYS / PHY, DRAM init): value = failed set-ups before it
#define AWTO_MEM_LOG_REINIT_OK                                  0x21    // #353 display setting passed after the power cycle: value = set-up try of the episode
#define AWTO_MEM_LOG_KEPT                                       0x22    // #365 power saving / off entered, memory + PLLs + clocks kept: value = power action
#define AWTO_MEM_LOG_KEPT_OK                                    0x23    // #365 wake: DC registers intact, no re-init: value = DC_PHY_TMCTRL3 tmfaw A << 16 | B
#define AWTO_MEM_LOG_KEPT_RESET                                 0x24    // #365 wake: DC registers reset (or memory never up), full init: same value
#define AWTO_MEM_LOG_FLASH                                      0x07    // #418 flash-frame mode: frame buffer forced + rotation off, display setting re-run
#define AWTO_MEM_LOG_FRZ_OK                                     0x08    // #418 M1 + M2 capture frozen right after one IVS, no IVS between: value = try
#define AWTO_MEM_LOG_FRZ_SPLIT                                  0x09    // #418 a frame start fell between the M1 and M2 writes on every try: value = tries
#define AWTO_MEM_LOG_FRZ_NO_FB                                  0x0A    // #418 freeze refused: not a frame-buffer memory select (value = select)
#define AWTO_MEM_LOG_FRZ_NO_IN                                  0x0B    // #418 freeze: no input frame start (IVS wait timed out); nothing written
#define AWTO_MEM_LOG_FRZ_HELD                                   0x0C    // #418 after the next frame start: cap_frz_on M1 | M2 << 1 (3 = both held)
#define AWTO_MEM_LOG_FRZ_FRAMES                                 0x0E    // #418 frame starts polled until both cap_frz_on (AWTO_FRZ_HELD_FRAMES + 1 = never)
#define AWTO_MEM_LOG_UNFRZ                                      0x0D    // #418 M1 + M2 capture unfrozen back to back (test cmd 0x0D)
// #353: failed frame-buffer M-domain set-ups in one display setting before the memory power cycle (once per episode).
// 2 leaves ~7 of the ~10 tries the 2.5 s judge timer allows to retry after it; Dan's call (#353).
#define AWTO_MEM_REINIT_AFTER                                   2
#define AWTO_SYNC_EV_ROT                                        0xE4    // #165 picture orientation (set_ap_rotate): arg = what << 2 | flip, value = rotate << 8 | mirror
#define AWTO_FLIP_HV                                            0x03    // flip bits: 1 = left-right (H), 2 = top-bottom (V); both = 180
#define AWTO_ROT_APPLIED                                        0       // what: display re-set now
#define AWTO_ROT_STORED                                         1       // not ACTIVE / boot: applies at the next display setting
#define AWTO_ROT_NOT_BUILT                                      3       // image without _AWTO_ROTATION: stored only
#define AWTO_ROT_OSD_180                                        0x20    // E4 arg: awto OSD now rotated 180 with the picture (fw/osd/text_layer.c AwtoOsdOrient)
#define AWTO_ROT_OSD_UPRIGHT                                    0x21    // E4 arg: awto OSD upright again
extern void AwtoOsdRoll(unsigned char ucOn);    // FRAME_CTRL_18 roll-up on / off, the 180 setting while the OSD is rotated (fw/osd/text_layer.c)
extern void AwtoOsdBlend(void);                                // OSD blend + osd_transparency, every awto screen (fw/osd/text_layer.c)
#define AWTO_TC_MEM_FRAME                                       0x0C    // test cmd: force memory work mode (frame buffer) for the current timing
#define AWTO_TC_MEM_SDK                                         0x0D    // test cmd: back to the SDK's choice (line buffer at 4K60); unfreezes M1 + M2 first
#define AWTO_TC_MEM_FLASH                                       0x19    // test cmd: flash-frame mode = frame buffer + rotation off, user Rotate kept (#418; shadows OSD event 9)
#define AWTO_TC_FLASH_FREEZE                                    0x1A    // test cmd: freeze M1 + M2 capture after one input frame start, same frame (#418; shadows OSD event 10)
#define AWTO_MEM_FORCE_FRAME                                    1       // g_ucAwtoMemForce: frame buffer (0x0C)
#define AWTO_MEM_FORCE_FLASH                                    2       // g_ucAwtoMemForce: frame buffer + rotation off (0x19)
#define AWTO_FRZ_TRIES                                          3       // freeze tries when a frame start splits the M1 / M2 writes
#define AWTO_FRZ_HELD_FRAMES                                    4       // frame starts polled for cap_frz_on on both chips (#418: not after 1)
#define AWTO_FRZ_HELD_BOTH                                      3       // ucHeld: M1 | M2 << 1
// #418 flash-frame freeze result, read by scripts/video_flash_check.py: seq++ per freeze request, state AWTO_FRZ_ST_*, try, cap_frz_on M1 | M2 << 1, frames
typedef struct
{
    unsigned char ucSeq;
    unsigned char ucState;
    unsigned char ucTry;
    unsigned char ucHeld;
    unsigned char ucFrames;                                     // frame starts until both cap_frz_on (AWTO_FRZ_HELD_FRAMES + 1 = never)
} StAwtoFrz;
#define AWTO_FRZ_ST_OK                                          1
#define AWTO_FRZ_ST_SPLIT                                       2
#define AWTO_FRZ_ST_NO_FB                                       3
#define AWTO_FRZ_ST_NO_IN                                       4
extern __xdata StAwtoFrz g_stAwtoFrz;
extern unsigned char AwtoFrzWrite(unsigned char ucOn);        // fw/test/testcmd.c; global so the map (delay_inventory) names them
extern void AwtoFlashFreeze(void);
#define AWTO_TC_HOST_TIME                                       0x0E    // test cmd: AwtoHtSync(g_stAwtoHt.aucPend) (#157 over 0x35)
extern __xdata unsigned char g_ucAwtoMemForce;  // AWTO_MEM_FORCE_*: ScalerMDomainMemoryConfig returns _MEMORY_WORK_MODE (FRC builds); RAM only, 0 at boot
extern __xdata unsigned char g_ucAwtoMemSetN;   // + 1 per M-domain memory select (ScalerMDomain.c): the armed flash run waits for its own set-up (#403)
extern void AwtoMemFlashOff(void);               // fw/test/testcmd.c: SDK memory choice back, both chips unfrozen (as 0x0D)
extern unsigned char AwtoMemFlashReq(void);      // flash-frame mode (as 0x19) in ACTIVE: 0 not ACTIVE, 1 set-up requested, 2 already forced
extern unsigned char AwtoMemFlashReady(void);    // 1 = flash-frame mode is the running set-up (ACTIVE, frame buffer), then AWTO_VF_ARM_SETTLE_IVS frame starts waited
#define AWTO_VF_ARM_SETTLE_IVS                                  2       // frame starts after the set-up before DDR counts as live capture (draw -> DDR ~2 frames, data-channels.md)
#define AWTO_SYNC_EV_WAKE_TMDS                                  0xDC    // arg = port: a TMDS clock woke the monitor, value = clock 0.1 MHz (IOSC ref)
#define AWTO_SYNC_EV_OSDP                                       0xE8    // #226 OSD SRAM probe (test cmd 0x0F): arg 1 done (value = addresses written), 3 refused (OSD on)
#define AWTO_TC_OSD_SRAM_PROBE                                  0x0F    // test cmd: write / read back markers in the OSD font + map SRAM (M1 and M2) from the MCU
#define AWTO_SYNC_EV_ODEMO                                      0xE9    // #226 OSD window demo (test cmds 0xA0..0xA5): arg = case, value = window
#define AWTO_TC_OSD_DEMO                                        0xA0    // test cmd: + 0..4 = demo group, + 5 = close
// Health monitor (fw/diag/monitor.c, docs/monitoring.md): a few slow values sampled every AWTO_MON_MS, sync rows + g_stAwtoMon, registry row monitor.
#define AWTO_SYNC_EV_MON                                        0xEA    // arg AWTO_MON_EV_*, value per arg (fmt mon)
#define AWTO_MON_EV_ADC                                         1       // a channel moved: value = channel << 16 | old << 8 | new (raw LSADC results, 5-bit in [7:3])
#define AWTO_MON_EV_TRIM                                        2       // value = IOSC trim counter (12 bit, temperature proxy)
#define AWTO_MON_EV_LOOP                                        3       // value = passes/s << 16 | longest watchdog poke gap, ms
#define AWTO_MON_EV_HEAD                                        5       // paced loop only (AWTO_LOOP_PACING > 0), on the beat: value = busy % << 24 | worst busy pass (1/16 ms) << 12 | passes/s (12 bit each, clamped)
#define AWTO_MON_EV_UP                                          4       // value = uptime s << 8 | stack high-water (SP)
#define AWTO_MON_EV_CACHE                                       6       // #422 in the heartbeat + when it moves > AWTO_MON_CACHE_STEP: value = program reads / s in k << 16 | misses per 1000 reads (cache meter FDB3..FDC4)
#define AWTO_MON_CACHE_STEP                                     50      // misses per 1000 reads: a move of more than 5 points writes a row (Dan 2026-12-09, #422)
#define AWTO_MON_MS                                             10000   // sample period: the values drift over minutes (IOSC trim constant 30 min at 350.8 MHz); a key ladder is held, not pulsed, to show
#define AWTO_MON_BEAT_K                                         30      // heartbeat = every K samples (5 min): all rows again; between them only a changed row
#define AWTO_MON_ADC_STEP                                       16      // an ADC row changed = a channel moved 2 codes (8 per code)
#define AWTO_MON_TRIM_STEP                                      4       // IOSC trim counter moved this many counts
#define AWTO_MON_GAP_STEP                                       10      // longest stall grew by this much (0.1 ms: 1 ms) = a new LOOP row
#ifndef AWTO_MON_FLASH_CHECK
#define AWTO_MON_FLASH_CHECK(beat)                              // hook, every sample (beat != 0 = heartbeat): the flash read-window CRC check (awto-ddc#238) goes here
#endif
typedef struct                                  // 33 B, byte-only (LE = BE layout); host: scripts/mon_decode.py, unit_health.py
{
    unsigned char ucMagic0;                     // 'M'
    unsigned char ucMagic1;                     // 'N'
    unsigned char ucVersion;                    // 2
    unsigned char ucOn;                         // registry monitor at the last sample
    unsigned char ucBeat;                       // samples taken (wraps)
    unsigned char pucAdc[4];                    // A0..A3 raw
    unsigned char ucTrimHi;                     // IOSC trim counter, 12 bit
    unsigned char ucTrimLo;
    unsigned char ucLoopHi;                     // main-loop passes in the last second
    unsigned char ucLoopLo;
    unsigned char ucMaxPoke;                    // isr_g_stAwtoWdt.ucMaxPoke (x4.58 ms), this boot
    unsigned char ucPokeSite;                   // g_ucAwtoPokeSite: the poke that ended it
    unsigned char ucStack;                      // g_ucAwtoStackHigh (SP high-water)
    unsigned char ucBoot;                       // AwtoBootReason()
    unsigned char pucUp[3];                     // uptime s, high byte first
    unsigned char ucRows;                       // sync rows written by the monitor (saturates)
} StAwtoMon;
typedef char AwtoMonSizeCheck[(sizeof(StAwtoMon) == 21) ? 1 : -1];
extern __xdata StAwtoMon g_stAwtoMon;
extern void AwtoMonSample(void);
extern void AwtoMonCacheOn(void);
extern void AwtoMonCache(void);
extern void AwtoOsdDemo(unsigned char ucGroup);
// OSD icons (#265 m99, docs/osd/icons.md): fw/rtdfw/awto/osd/icons.txt order (gen_font.py checks); part 0..1 small, 2..7 large (3 x 2)
#define AWTO_ICON_DP                                            0
#define AWTO_ICON_HDMI                                          1
#define AWTO_ICON_WARNING                                       2
#define AWTO_ICON_INFO                                          3
#define AWTO_ICON_BRIGHT                                        4
#define AWTO_ICON_SOUND                                         5
#define AWTO_ICON_POWER                                         6
#define AWTO_ICON_SMALL                                         0       // part of the 16 x 16 icon: 2 cells, 1 row
#define AWTO_ICON_LARGE                                         2       // part of the 24 x 24 icon: 3 cells x 2 rows
extern unsigned char osd_icon_tile(unsigned char ucIcon, unsigned char ucPart);
extern unsigned char osd_icons_load(void);        // icon tiles into glyph SRAM (8 px fonts only); 0 = not loaded
extern void osd_font_lost(void);                   // font cache (#443): a glyph SRAM writer other than osd_font_load ran
extern unsigned int osd_font_at(unsigned int usMapEnd);   // glyph base for a map ending at usMapEnd: the fixed cache base, or usMapEnd (cache off)
extern unsigned char osd_tc_rot180(void);          // text layer drawn turned 180 (glyphs load turned)
#define AWTO_TEXT_FONT 0                            // osd_font_load index of the text font, Spleen 8x16 (gen_font.py FONT_SPECS, ui.h OSD_TEXT_FONT)
extern unsigned int osd_font_home(void);            // the text font's fixed glyph base (word)
extern unsigned int osd_tc_font_resident(void);     // the text font at osd_font_home(), turned with the display; loads on a cache miss only
extern __xdata unsigned int g_usAwtoWinOn;         // text-layer windows 0..15 on (fw/osd/text_layer.c, #443)
extern void AwtoOsdShow(void);                      // text layer on: OsdFuncEnableOsd + OSD double buffer on (#443)
#define AWTO_TC_QC_OSD                                          0xB0    // test cmd: 0xB0 Realtek QC OSD test pattern on, 0xB1 off (#227)
extern void AwtoQcOsd(unsigned char ucOn);
extern __xdata BYTE g_ucAwtoOsdRot;                                                    // latched copy of AwtoOsdRot180() for the screen being drawn
extern BYTE AwtoOsdRot180(void);                                                // fw/osd/osd_rot.c (docs/osd/rotation.md): 1 = display Rotate 180, the OSD must be drawn turned
extern BYTE AwtoOsdRevByte(BYTE ucB);
extern WORD AwtoOsdRotCell(WORD usCell, WORD usCells);
extern BYTE AwtoOsdRotSrc(BYTE ucOut, BYTE ucWords);
extern void AwtoOsdTestReset(void);                                                 // fw/test/osd_reset.c: clear the OSD state an earlier image left, for test screens
#define AWTO_OSD_ZERO                                           0x00
// OSD SRAM data port: direct store + 24 nops of store spacing on top of FFF1 sel 12 (sel 12 alone corrupts the savers on unit 3; docs/osd-port-loss.md)
#define AWTO_NOP8                                               __asm nop __endasm; __asm nop __endasm; __asm nop __endasm; __asm nop __endasm; __asm nop __endasm; __asm nop __endasm; __asm nop __endasm; __asm nop __endasm;
#define AWTO_OSD_PORT(v)                                        do { AWTO_XFR(AWTO_R_OSD_DATA_PORT) = (v); AWTO_NOP8 AWTO_NOP8 AWTO_NOP8 } while(0)
#define AWTO_OSD_POS_OFFSET_H                                   0x3B    // global position offset, as the QC pattern
#define AWTO_OSD_POS_OFFSET_V                                   0x04
#define AWTO_OSD_PX_PER_HD                                      4       // OSD horizontal position unit: 4 panel px
#define AWTO_OSD_ROW_B0                                         0x80    // row command byte 0
extern void AwtoOsdWord(WORD usAddr, BYTE ucB0, WORD usB12);   // fw/osd/osd_screen.c: one 3-byte OSD SRAM word (B1 high byte of usB12; 3 params: no XDATA parameter bytes)
extern void AwtoOsdRowCmds(BYTE ucRows, BYTE ucRowH, BYTE ucCols);       // ucRows row commands from SRAM 0 + the end marker word
extern void AwtoOsdPlaceScaleUp(BYTE ucPosH, BYTE ucPosV, BYTE ucCols, BYTE ucRows, BYTE ucFactor);   // map of 12 x 18 tiles scaled up and shown
extern void AwtoOsdMap1(BYTE ucCols, BYTE ucRows, BYTE ucAttr);              // 1-bit map, glyph id = cell, one attribute (fg << 4 | bg); SRAM bases set
extern void AwtoOsdScreenBegin(void);                                           // screen prologue: close, latch rotation, reset, DVS; font cache void
extern void AwtoOsdScreenBeginLow(void);                                        // the same for a screen that writes SRAM below osd_font_home() only
extern void AwtoOsdScreenOff(void);                                             // close + scale-up off
extern __xdata BYTE g_ucAwtoOsdReady;                                           // 0 = OSD not set up since power-on / wake (#479)
extern void AwtoOsdEnsure(void);                                                // OSD set-up on first use: SRAM clear, offsets, palette (#479)
extern void ScalerGlobalOsdSetup(void);                                         // ScalerGlobal.c: the OSD half of the SDK power-on initial (#479)
#define AWTO_TC_DPG                                             0xB2    // test cmd: 0xB2 Realtek QC D-domain pattern generator on, 0xB3 off (#228)
extern void AwtoDpgTest(unsigned char ucOn);
#define AWTO_SAVER_VCP                                          0xEB    // DDC/CI: screensaver now (registry row 121 screensaver_now): 0 stop, 5 flash warning, 6 alert tone, 7 boot splash (docs/games.md)
#define AWTO_TC_SND                                             0xBD    // test cmd: + 0 calibration tone, + 1 stop, + 2 alert tone (1 s)
extern BYTE AwtoFlashDraw(BYTE ucSplash, BYTE ucStep);                                 // one step of the same drawing (boot splash: ucSplash = 1); 1 when shown
extern void AwtoSaverTaken(void);                                                       // OsdDispDisableOsd: the OSD is being reset / reused; a boot splash is over without a redraw
extern void AwtoFlashScreen(BYTE ucOn);                                                 // fw/test/flash_screen.c: huge Pac-Man shown while the host flashes (VCP 0xEB = 5)
extern void AwtoSaverPoll(void);
extern void AwtoSaverKey(void);
extern void AwtoSaverStart(unsigned char ucWhich, unsigned char ucWhy);
extern void AwtoSaverStop(void);
#ifndef _AWTO_EXTRA_APPS
#define _AWTO_EXTRA_APPS                                        _OFF    // -D _AWTO_EXTRA_APPS=_ON (./dev.py build --extra-fw): app hooks of fw/apps, docs/extra-apps.md
#endif
#if(_AWTO_EXTRA_APPS == _ON)
extern __xdata BYTE g_ucAwtoAppRun;                                                     // 0 = no app, else running app index + 1
extern void AwtoAppsPoll(void);                                                         // main loop, once per pass (AwtoDiagTestCmd)
extern BYTE AwtoAppsKey(BYTE ucKey, BYTE ucEv);                                         // key router: 1 = an app took the key
#endif
extern void AwtoPmSound(unsigned char ucCmd);
extern void AwtoPmSoundPoll(void);
extern unsigned char AwtoPmSoundTone(unsigned char ucSc, unsigned int usMs);                  // one tone (S code, audible ms): AWTO_TONE_* result
#define AWTO_TONE_BUSY                                          0       // another sound
#define AWTO_TONE_PLAYED                                        1
extern void osd_tc_win_draw(unsigned char ucWin, unsigned int usX0, unsigned int usY0, unsigned int usX1, unsigned int usY1);
extern void osd_tc_open(unsigned char ucChars, unsigned char ucLines, unsigned char ucFont);   // fw/osd/text_layer.c: shared by the test files
extern void osd_tc_place(unsigned char ucH, unsigned char ucV, unsigned char ucBig);
extern void osd_tc_show(unsigned char ucOn);
extern void osd_tc_close(void);
extern void osd_tc_bar(unsigned char ucWin, unsigned int usX0, unsigned int usY0, unsigned int usX1, unsigned int usY1, unsigned char ucColour);
#define AWTO_SYNC_EV_EDID                                       0xE7    // arg = port: the source read the EDID (awake; the power saving reads are the wake lines)
#define AWTO_SYNC_EV_HPD                                        0xFA    // arg AWTO_HPD_LINE = HPD pins changed (fmt pins); arg 2 = EDID channel enabled (value = HPD pin mask, bit n = D(n+1)); 3 = EDID SRAM load, one line at its end (value = HPD pin mask at the start << 16 | ms it took)
#define AWTO_HPD_LINE                                           0x05    // FA arg: HPD edges of one poll, value = changed mask << 8 | levels (bit n = D(n+1))
#define AWTO_SYNC_EV_PS_DDC                                     0xDD    // arg = port: SDK DDC handshake in power saving, gated (once per sleep)
#define AWTO_SYNC_EV_PS_AUX                                     0xDA    // arg = port: SDK DP AUX toggle in power saving, gated (once per sleep)
#define AWTO_SYNC_EV_PS_AUXCMD                                  0xDB    // arg = port: AUX command in power saving, no wake
#define AWTO_SYNC_EV_PS_BURST                                   0xDE    // arg = port: TMDS clock live shorter than the hold, value ms (once per sleep)
#define AWTO_SYNC_EV_HOST                                       0xD7    // #157 host time: arg = UTC offset (15 min, signed), value = unix s
#define AWTO_SYNC_EV_HOSTFW                                     0xD8    // #157 arg 1 first sync / 2 drift, value = fw ms (AwtoMs) at the sync
#define AWTO_SYNC_EV_DRIFT                                      0xD9    // #157 value = host - local tick, ms (signed)
#define AWTO_SYNC_EV_NOTE                                       0xEE    // #273 host note: arg = length, value = note sequence (text in g_aucAwtoNote while the sequence matches its tag)
#define AWTO_NOTE_CHARS                                         119     // one text slot (128 B DDR line); a full note wraps to a second console row (time columns 22 cells)
#define AWTO_NOTE_TAG                                           0       // slot bytes 0..1 (BE): sequence of the note the text belongs to
#define AWTO_NOTE_LEN                                           2       // slot byte 2: length
#define AWTO_NOTE_TXT                                           3       // slot byte 3..: text
#define AWTO_NOTE_SIZE                                          (AWTO_NOTE_TXT + AWTO_NOTE_CHARS)

// DDR note store (log-keep, option F): each note's text is also written to the top 128 KiB of the 32 MiB DDR through MCU_DC port A, one 128 B line
// per note sequence (docs/note-store.md); the console reads it back when the 119 B slot holds a newer note. Line = tag (2 B BE) len text, rest 0.
#define AWTO_DDRN_UNITS0                                        0x3FC000UL  // first 8 B unit: 2^22 units (the wrap) less 1024 lines of 16 units
#define AWTO_DDRN_SLOTS                                         1024        // lines: note sequence & (slots - 1)
#define AWTO_DDRN_LINE_UNITS                                    16          // 128 B = 8 bursts
#define AWTO_DDRN_BURSTS                                        8
#define AWTO_DDRN_BURST_BYTES                                   16          // MCU_DC burst; write / read buffer halves are swapped (memory byte j = buffer byte j + 8)
#define AWTO_DDRN_HALF                                          8
#define AWTO_DDRN_CMD_WRITE                                     0x80        // MCU_DC_CMD [7:5] = 100 (fw/test/ddr_draw.c AWTO_DRW_OPC_WRITE)
#define AWTO_DDRN_CMD_READ                                      0xA0        // [7:5] = 101
#define AWTO_DDRN_READ_FLAG                                     0x01        // MCU_DC_READ_FLAG_A [0]
#define AWTO_DDRN_SPIN                                          255         // CMD / flag polls before the ms limit
#define AWTO_DDRN_STALL_MS                                      50          // 3 frames of DDR arbitration (ddr_draw.c AWTO_DRW_STALL_MS); expiry = no text, "text overwritten"
#define AWTO_DDRN_LOG_FIX                                       0x01        // #392 AWTO_SYNC_EV_LOGLOST arg: reserved port A command cleared, value = CMD << 8 | LEN
#define AWTO_DDRN_LOG_NOTE                                      0x02        // #392 AWTO_SYNC_EV_LOGLOST arg: note write gave up, value = limit << 16 | ms waited
#define AWTO_DDRN_BYTE(j)                                       AWTO_XB(AWTO_R_MCU_DC_DATABUF_R_00_A + (((j) + AWTO_DDRN_HALF) % AWTO_DDRN_BURST_BYTES))
extern void AwtoDdrNoteWrite(void);                 // g_aucAwtoNote -> its DDR line (sequence g_usAwtoNoteN)
extern unsigned char AwtoDdrNoteRead(unsigned int usSeq, unsigned char ucBurst);    // 1 = burst ucBurst of that line is in the read buffer (AWTO_DDRN_BYTE)
extern __xdata unsigned int g_usAwtoT2Base;         // 0xFFFF until Timer2 runs (AwtoMs is the WDT time then; the tick continues from it)
#define AWTO_TC_VFLASH                                          0x12    // test cmd: flash-in-video pre-validate of the frozen frame (fw/test/video_flash.c, #403): read-only, result g_stAwtoVf + sync lines
#define AWTO_TC_VFWRITE                                        0x13    // test cmd: pre-validate + write the ONE scratch sector of the frozen frame (fw/test/video_flash.c, #403 stage 4); address-guarded
#define AWTO_TC_VFIMAGE                                         0x14    // test cmd: writer copy A (bank 14, EA = 0) writes every listed image sector (banks 0-13), then resets (#403 dual writer)
#define AWTO_TC_VFENGINE                                        0x15    // test cmd: the scratch sector with copy A (EA = 0), the engine on a harmless sector
#define AWTO_TC_VFIMAGE_B                                       0x16    // test cmd: writer copy B (bank 13) writes every listed image sector (banks 0-12, 14), then resets
#define AWTO_TC_VFENGINE_B                                      0x18    // test cmd: the scratch sector with copy B (0x17 = OSD event 7, used by key_sim_test / card_shot)
extern void AwtoVfWriteStart(unsigned char ucMode);     // 1 scratch SDK path, 2 image A, 3 scratch A, 4 image B, 5 scratch B
#define AWTO_TC_VFARM                                           0x1B    // test cmd: one-command run (#403): console, flash-frame mode, frame seen in DDR, freeze, write run g_stAwtoVf.ucGo (shadows OSD event 11)
extern void AwtoVfArm(void);
#define AWTO_SYNC_EV_VFLASH                                     0xBA
// Flash mode (#403 stage 4, Dan 2026-12-02): set for a self-write run (fw/test/video_flash.c), cleared on every exit. While set: system
// machine / source / DP / TMDS handlers held (SysMain.c), power + mode requests dropped (SysMachineRequest), keys dropped (AwtoKeyRoute).
extern __xdata unsigned char g_ucAwtoFlashMode;
extern __xdata unsigned char g_ucAwtoFlashIgn;      // events ignored in this run
extern void SysMachineFlashHeld(void);              // main pass in flash mode: a pending power / mode target logged once (held, not run)
#define AWTO_VF_EV_FM_KEY                                       0x13    // AWTO_SYNC_EV_VFLASH args used outside video_flash.c (sync.tsv BA rows)
#define AWTO_VF_EV_FM_HELD                                      0x14
#define AWTO_FLASH_MODE_IGNORE(arg, val)                        { if(g_ucAwtoFlashIgn != 0xFF) { g_ucAwtoFlashIgn++; } AwtoSyncPush(AWTO_SYNC_EV_VFLASH, (arg), (val)); }    // flash-in-video pre-validate (#403): arg VF_EV_* (fw/test/video_flash.c), value = count / ms
#define AWTO_TC_FLASH_PREP                                      0x71    // test cmd: before ISP: NVRAM flush incl. panel time, LED off, done counter (#404)
#define AWTO_TC_HOST_NOTE                                       0x35    // test cmd: the host wrote the slot (tag = g_usAwtoNoteN + 1) over 0x35: log it (#273)
extern __xdata unsigned int g_usAwtoNoteN;
extern __xdata unsigned char g_aucAwtoNote[AWTO_NOTE_SIZE];
extern void AwtoHostNote(void);
// #157 host time: DDC/CI table write (0xE7) to this VCP, offset 0: unix s BE x4, ms BE x2, UTC offset (15 min, signed)
#define AWTO_HT_VCP                                             0xE9    // host time VCP (#157); get: max = syncs, cur = drift ms
#define AWTO_HT_STALE_MS                                        375000  // HOST marked stale: host_time.py period 300 s (df5eb0c3, #157) x1.25
#define AWTO_HT_DRIFT_MS                                        1000    // a ring line when the local tick and the host differ by more [value: agent, #157]
#define AWTO_HT_GAP_S                                           2000000 // syncs further apart (23 days): drift not computed (ms must fit a long)
#define AWTO_TITLE_MS                                           1000    // Dan: title row live fields about 1/s; expiry = redraw changed cells
typedef struct                                  // host-read (sync_log.py): native words, BE images
{
    unsigned char ucSyncs;                      // syncs since boot (stops at 255), 0 = none yet
    signed char cOfs;                           // UTC offset, 15 min units
    unsigned int usFrac;                        // host ms within the second
    unsigned long ulEpoch;                      // host unix s at the sync
    unsigned long ulFwMs;                       // AwtoMs() at the sync
    int iDrift;                                 // host - local tick at the last sync, ms (clamped)
    unsigned int usUpHi;                        // AwtoMs bits 31..16, bumped by AwtoMs when usT2Isr (bits 15..0) wraps
    unsigned char aucPend[7];                   // host time written over 0x35 (debug link on: no DDC/CI), applied by AWTO_TC_HOST_TIME
} StAwtoHt;
extern __xdata StAwtoHt g_stAwtoHt;
extern unsigned long AwtoMs(void);
extern __xdata unsigned int g_usAwtoLoSeen;       // usT2Isr at the last AwtoMs
extern void AwtoHtSync(unsigned char *puc);
// #144 power-saving wake triggers (fw/log/sync.c AwtoPsWakePoll), each once per port per sleep episode; cable plug-in every time (#145 q8)
#ifndef _AWTO_PS_WAKE
#define _AWTO_PS_WAKE                                           _ON
#endif
// AUX command alone: logged, no wake (_OFF, awto-ddc#163: host DP idle AUX ends every sleep); DPCD 600h = D0 / link training wake
#ifndef _AWTO_PS_AUX_WAKE
#define _AWTO_PS_AUX_WAKE                                       _OFF
#endif
#define AWTO_WAKE_T_CABLE                                       0       // cable status not connected -> connected
#define AWTO_WAKE_T_EDID                                        1       // DDCn_EDID_IRQ bit0: the source read the EDID
#define AWTO_WAKE_T_AUX                                         2       // DP AUX_IRQ_STATUS bit0: an AUX command arrived
#define AWTO_WAKE_T_DPCD                                        3       // DPCD 600h went to D0
#define AWTO_WAKE_T_UNPLUG                                      4       // cable status connected -> not connected (task 6)
#define AWTO_WAKE_T_TMDS                                        5       // HDMI freq detector stable on a port with a cable (#144 q7)
#define AWTO_WAKE_T_N                                           6
// Wake poll period in power saving: 200/s. = the SDK's own freq-measure wait (TMDS PS predetect: 5 ms "for measure 5
// times"), the TMDS check's restart -> read interval; cable debounce (AWTO_SLOW_MS 10) sampled 2x. Not met = max gap readout.
#define AWTO_PS_POLL_MS                                         5
// TMDS wake hold: SDK-stable (FREQDET_STABLE 63 in-bound measurements) at every restarted measurement for 50 ms: ~10 SDK
// stable windows, outlasts the host's short TMDS bursts (#144); expiry = wake, line D7. Gap > 3 polls ends a run (burst, line D9).
#define AWTO_PS_TMDS_HOLD_MS                                    50
#define AWTO_PS_TMDS_GAP_MS                                     (3 * AWTO_PS_POLL_MS)
#define AWTO_IOSC_KHZ                                           28000UL // _INTERNAL_OSC_XTAL: freq-detect reference in power saving
#if(_AWTO_PS_WAKE == _ON)
#define AWTO_PS_CABLE_SDK()                                     (SysPowerGetPowerStatus() == _POWER_STATUS_NORMAL)
#else
#define AWTO_PS_CABLE_SDK()                                     _TRUE
#endif
// selector stage codes (AwtoSyncStage): texts in fw/osd/con_text.c tAwtoCardS from AWTO_CT_STAGE
#define AWTO_SYNC_ST_IDLE                                       0
#define AWTO_SYNC_ST_SEARCH                                     1
#define AWTO_SYNC_ST_SCAN                                       2
#define AWTO_SYNC_ST_STABLE                                     3
#define AWTO_SYNC_ST_MEASURE                                    4
#define AWTO_SYNC_ST_TIMING                                     5
#define AWTO_SYNC_ST_DISPLAY                                    6
#define AWTO_SYNC_ST_ACTIVE                                     7
#define AWTO_SYNC_ST_NOSIGNAL                                   8
#define AWTO_SYNC_ST_NOSUPPORT                                  9
#define AWTO_SYNC_ST_SLEEP                                      10
#define AWTO_SYNC_ST_OFF                                        11
#define AWTO_SYNC_ST_FAST                                       12
#define AWTO_SYNC_ST_INIT                                       13
// DDCn_EDID_IRQ of the port's DDC channel (regdb: DDC1 FFE5, DDC2 FE69, DDC3 FE72; bit2 SCL toggle, bit0 EDID read, W1C)
#define AWTO_DDC_IRQ_REG(sel)                                   (((sel) == _DDC1) ? AWTO_R_DDC1_EDID_IRQ : (((sel) == _DDC2) ? AWTO_R_DDC2_EDID_IRQ : AWTO_R_DDC3_EDID_IRQ))
#define AWTO_DDC_IRQ_D1                                         AWTO_DDC_IRQ_REG(_D1_DDC_CHANNEL_SEL)
#define AWTO_DDC_IRQ_D2                                         AWTO_DDC_IRQ_REG(_D2_DDC_CHANNEL_SEL)
#define AWTO_DDC_IRQ_D3                                         AWTO_DDC_IRQ_REG(_D3_DDC_CHANNEL_SEL)
// Selector rows refresh: a human reads them; 4 Hz (250 ms) shows a switch's stages; expiry = one field compare per port
#define AWTO_SRC_POLL_MS                                        250
// DDC live: HDCP 1.4 Ri checks run every 2 s (the slowest regular DDC traffic) x 1.25 = 2.5 s -> 3 s = 12 polls; expiry = "ddc-"
#define AWTO_SRC_DDC_POLLS                                      12
// Micro-delay long-block record (fw/timer/delay.c): written by AwtoDelayLong in any context, read and cleared by AwtoDelayLongPoll (main)
// TH2 ticks (256 counts, 8.76 us at 350.8 MHz) a delay may exceed its expected ticks by: 8 = Timer2 tick (3) + sampling floor + call overhead,
// + 14 = one EXINT1 host I2C (debug / DDC/CI) interrupt inside the wait (SysEXINT1 row of docs/delay-budget.tsv, 120 us); issue #319
#define AWTO_DLY_SLACK_TICKS                                    22
#define AWTO_DLY_PASS_CNT                                       4       // counts per AwtoDelayXus pass besides the base loop, for the expected ticks
typedef struct
{
    unsigned char ucN;                          // blocks since the last poll, saturates at 255
    unsigned char ucPcHi;                       // return address of the delay call (last block)
    unsigned char ucPcLo;
    unsigned char ucBank;                       // d_isr_bs_cur at the block
    unsigned char ucTicks;                      // elapsed TH2 ticks
    unsigned char ucExp;                        // expected ticks
} StAwtoDlyLong;
extern __xdata StAwtoDlyLong isr_g_stAwtoDlyLong;
extern void AwtoDelayLongPoll(void);
extern void AwtoSyncInit(void);
extern void AwtoSyncMark(void);
extern void AwtoNvEv(unsigned char ucStep);
#define AWTO_NV_EV(k)                                           AwtoNvEv(k)
extern void AwtoSyncT2Start(void);
#define AWTO_SYNC_MARK()                                        AwtoSyncMark()
extern void AwtoSyncBegin(unsigned char ucKind, unsigned char ucPort);
extern void AwtoSyncSettle(void);
extern void AwtoSyncPushL(unsigned char ucId, unsigned char ucArg, unsigned long ulVal);
extern unsigned char AwtoSyncPushQuiet(unsigned char ucId, unsigned char ucArg, unsigned long ulVal);   // ring write only (no flush, no console draw); 1 = written
extern void AwtoSyncPushW(unsigned char ucId, unsigned char ucArg, unsigned int usVal);
// awto: a value of 16 bit or less goes in registers (R7, R5, R2:R3); the long form passes it in XRAM (#336)
#define AwtoSyncPush(id, arg, val)  ((sizeof((val) + 0) <= 2) ? AwtoSyncPushW((id), (arg), (val)) : AwtoSyncPushL((id), (arg), (val)))
extern void AwtoSyncSw(unsigned char ucId, unsigned char ucArg);
extern void AwtoSyncDetect(unsigned char ucPort, unsigned char ucKind, unsigned char ucPre, unsigned char ucType);
extern void AwtoSyncTiming(void);
extern void AwtoSyncFreq(void);
#define AWTO_ONCE_VFREQ                                         0       // AwtoSyncPushOnce slots (#497)
#define AWTO_ONCE_PCLK                                          1
#define AWTO_ONCE_FBUF                                          2
#define AWTO_ONCE_DVF                                           3
#define AWTO_ONCE_SCALE                                         4
#define AWTO_ONCE_N                                             5
// #497 boot phase detail: one line per phase (AWTO_SYNC_EV_PHASE, joined to the line after it), parts' ms (255 = 255 or more); once per boot
#define AWTO_SYNC_EV_PHASE                                      0xC3    // arg = AWTO_PH_*, value = four parts' ms, part 0 in bits 31..24 (ms4; ms3 phases use parts 1..3)
#define AWTO_PH_PRELUDE                                         1       // before the EDID load: settings + source init / chip reset + M2PLL / LDO / memory power-up
#define AWTO_PH_OSD                                             2       // after ACTIVE: first OSD work / info card draw / console open
#define AWTO_PH_CEC                                             3       // ScalerCecInitial / function on / block on
#define AWTO_PH_DSTART                                          4       // before the M-domain set-up: variables / I-domain capture / D-domain capture
#define AWTO_PH_SCAN_A                                          5       // DP scan (#499, AwtoDpScanLog, every found source, not lapped): ms settle / MN meas / meas 2 / display format
#define AWTO_PH_SCAN_B                                          6       // ms stream clock 1 / stream clock 2 / vblank / FIFO
#define AWTO_PH_N                                               5       // lap arrays: ids 1..4
extern void AwtoLapStart(unsigned char ucPh);
extern void AwtoLap(unsigned char ucPh, unsigned char ucPart);
extern void AwtoPhasePush(unsigned char ucPh);
extern void AwtoDpScanLog(unsigned char __xdata *pucSub);
extern void AwtoSyncPushOnce(unsigned char ucSlot, unsigned char ucId, unsigned char ucArg, unsigned long ulVal);
extern void AwtoSyncFreqMove(unsigned long ulOldmHz);
// Input-sync timeline (docs/input-sync-timeline.md, sync.tsv rows F0..FC): one line per stage / decision, durations in the value
#define AWTO_SYNC_EV_SELECT                                     0xF0    // input taken: arg AWTO_SEL_WHY_*, value port << 8 | source type (psrc)
#define AWTO_SYNC_EV_STAGE_MS                                   0xF1    // stage took: arg AWTO_STG_*, value ms
#define AWTO_SYNC_EV_SCANW                                      0xF2    // scan of a predetected port: arg AWTO_SCAN_* (1 = found, else why not), value port << 16 | ms
#define AWTO_SYNC_EV_VISIT                                      0xF3    // search left a port: value port << 16 | ms on it
#define AWTO_SYNC_EV_FORMAT                                     0xF4    // link format at timing confirm: arg kind << 3 | colour space, value = colour depth, bits
#define AWTO_SYNC_EV_FBUF                                       0xF5    // frame buffers: arg = rule (AWTO_FB_RULE_*) | 0x10 when the register disagrees, value = register count
#define AWTO_SYNC_EV_MCFG                                       0xF6    // memory: arg select | config << 4, value = bits per pixel
#define AWTO_SYNC_EV_DVF                                        0xF7    // display frame rate: arg = SDK _x_IVF select, value = frame rate 0.1 Hz
#define AWTO_SYNC_EV_SCALE                                      0xF8    // scaling: arg = H * 3 + V (0 none, 1 up, 2 down), value = display W << 16 | H
#define AWTO_SYNC_EV_LIMIT                                      0xF9    // FRC width limit: arg 0 none / 1 bandwidth / 2 space, value = FIFO width << 16 | limit
#define AWTO_SYNC_EV_WAITSLOW                                   0xFB    // slow / expired wait: arg kind | 0x10 expired, value = register / event << 16 | ms
#define AWTO_SYNC_EV_DLYLONG                                    0xFD    // micro-delay over its limit: arg bank | (N - 1) << 4, value = caller PC << 16 | us (fw/timer/delay.c)
#define AWTO_SYNC_EV_DPLT                                       0xFC    // DP link trained: value port << 16 | ms since the main loop first saw the training under way
#define AWTO_SYNC_EV_SDONE                                      0xEF    // sync DONE at ACTIVE: arg = port idx | kind << 2 | scan retries << 4 | PHY set-ups / DP trainings << 6 (each 0..3), value = scan ok ms << 20 | timing ms << 8 | PHY / link ms (docs/sync-log-design.md)
#define AWTO_SYNC_EV_SFAIL                                      0xFE    // sync FAILED: arg = reason (AWTO_SD_WHY_* or the last scan code), value port << 16 | ms
#define AWTO_SYNC_EV_SLINK                                      0xFF    // link health once after ACTIVE: arg = port idx | kind << 2 | flags << 4, value = ms << 24 | HDMI errors ch0 / 1 / 2 or DP rate / DPCD 202 / 203
#define AWTO_SYNC_EV_ATAIL                                      0x94    // ACTIVE frame confirm EXPIRED: arg AWTO_ATAIL_EXPIRED | IVS edges seen
#define AWTO_ATAIL_EXPIRED                                      0x10    // ATAIL arg | IVS edges seen: the frame confirm expired, back to search; value = limit << 16 | ms
#define AWTO_ACT_CONFIRM_IVS                                    1       // #467 IVS edges after display setting ready, then a measure popped after the last one (Dan 2026-12-12: one frame)
extern __xdata unsigned char g_ucAwtoMeasPops;                  // #467 off-line measure pops in ScalerMeasureTimingChange (8-bit count)
#define AWTO_VFREQ_FRAME_MS                                     10000UL // frame ms = this / VFreq (0.1 Hz units, g_stInputTimingData.usVFreq)
#define AWTO_SYNC_EV_DWELL                                      0x95    // arg = port: predetect re-armed the search dwell (SDK reactive time); value = ms since the search reached the port
#define AWTO_SYNC_EV_HPDLONG                                    0x9A    // arg = port: HPD held low, raised again after value ms (SDK long-HPD event; #193)
#define AWTO_SYNC_EV_PASSSLOW                                   0x96    // arg = stage AWTO_PS_*; value = state << 24 | per-boot count << 16 | ms: one main-loop segment >= AWTO_PS_SLOW_MS (#311)
#define AWTO_SYNC_EV_FASTWAKE                                   0x99    // #313 fast wake: arg 4 = judge memory check failed (value = AwtoFastScalerStatus << 8 | memory check failed), arg 1 = try failed (value = status << 16 | reason << 8 | try; reason bits as AWTO_SW_EV_FAST_WHY, 6 = FIFO), 2 = hold started (value = try counter found)
#define AWTO_SYNC_EV_LOGLOST                                    0x98    // DRAM log: value = lines dropped before this one (tail full of pending lines in a path that cannot write the DDR)
// #311 main-loop stage timing: AWTO_PSTG(id) after each stage; Timer2 ms (usT2Isr). Names: sync.tsv table 19 args 0x20 + id.
#ifndef AWTO_PSTG_SLOW_MS
#define AWTO_PSTG_SLOW_MS                                         20      // a segment this long writes a line (7x a 4K60 pass); constant, no registry row (XDATA / NVRAM)
#endif
#define AWTO_PSTG_FM_ARG                                          0x45    // 96 arg: flash-mode summary, value = slow test-cmd passes << 16 | longest ms (#416)
#define AWTO_PSTG_NOTE_MS                                         4       // shorter segments cost one compare; from here the longest pass per state is tracked
#define AWTO_PSTG_STATES                                          4       // INITIAL, SEARCH, DISPLAY SETTING, ACTIVE (AWTO_SYS_INITIAL + n)
#define AWTO_PSTG_MAIN                                            0       // stage ids: names in AWTO_PSTG_NAMES, below AWTO_PSTG_WORD0
#define AWTO_PSTG_SWPOLL                                          1
#define AWTO_PSTG_DIAG                                            2
#define AWTO_PSTG_GPIO                                            3
#define AWTO_PSTG_KEY                                             4
#define AWTO_PSTG_TESTCMD                                         5
#define AWTO_PSTG_SYSM                                            6
#define AWTO_PSTG_PNL1                                            7
#define AWTO_PSTG_AUDIO                                           8
#define AWTO_PSTG_TIMER                                           9
#define AWTO_PSTG_SOURCE                                          10
#define AWTO_PSTG_WORK                                            11
#define AWTO_PSTG_DPRX                                            12
#define AWTO_PSTG_TMDS                                            13
#define AWTO_PSTG_HDCP                                            14
#define AWTO_PSTG_SETLOOP                                         15
#define AWTO_PSTG_PNL2                                            16
#define AWTO_PSTG_OSD                                             17
#define AWTO_PSTG_DDCPOLL                                         18
#define AWTO_PSTG_DDCCI                                           19
#define AWTO_PSTG_COLOR                                           20
#define AWTO_PSTG_DEBUG                                           21
#define AWTO_PSTG_CON_OFF                                       22      // sub stages inside the OSD handler: the console open (fw/osd/console.c AwtoDiagConsole)
#define AWTO_PSTG_CON_OPEN                                      23
#define AWTO_PSTG_CON_TITLE                                     24
#define AWTO_PSTG_CON_LOG                                       25
#define AWTO_PSTG_CON_PNL                                       26
#define AWTO_PSTG_CON_SHOW                                      27
#define AWTO_PSTG_CON_MAP                                       28
#define AWTO_PSTG_CON_ORIENT                                    29
#define AWTO_PSTG_CON_PAL                                       30
#define AWTO_PSTG_CON_FONT                                      31
#define AWTO_PSTG_CON_PNL1                                      32
#define AWTO_PSTG_CON_WIN                                       33
#define AWTO_PSTG_CON_VIEW                                      34
#define AWTO_PSTG_CON_FRAME                                     35
#define AWTO_PSTG_CON_SURF                                      36
#define AWTO_PSTG_CON_TBAR                                      37
#define AWTO_PSTG_FASTSW                                        38      // main-loop stages after PNL1: AwtoSwFastPoll (fast switch / wake finish, #438)
#define AWTO_PSTG_WAKE                                          39      // AWTO_DEAD_PORT_POLL
#define AWTO_PSTG_WORD0                                         40      // names[40..]: slow pass stage, took, ms in, (#, longest, boot passes:, stage
#define AWTO_PSTG_NAMES                                         "-\0" "sw poll\0" "diag pass\0" "GPIO poll\0" "key poll\0" "test cmd\0" "system machine\0" "panel tick\0" "audio / ALS\0" "timer events\0" "source handler\0" "machine work\0" "DP rx\0" "TMDS rx\0" "HDCP 2\0" "set loop\0" "panel tick 2\0" "OSD handler\0" "DDC/CI poll\0" "DDC/CI handler\0" "colour handler\0" "debug\0" "console: menu close, OSD off\0" "console: text open\0" "console: title bar\0" "console: log backfill\0" "console: panel tick\0" "console: show\0" "console: map apply\0" "console: OSD orient\0" "console: palette\0" "console: font load\0" "console: panel tick (open)\0" "console: place corner\0" "console: viewport\0" "console: frame window\0" "console: surface window\0" "console: title window\0" "fast switch\0" "wake / dead port\0" "slow pass stage \0" " took \0" "ms in \0" " (#\0" " longest \0" "boot passes:\0" "stage \0"
extern __xdata unsigned int g_usAwtoPsLast;     // usT2Isr at the previous stamp (main only)
extern __xdata unsigned int g_usAwtoPsT0;       // usT2Isr at the pass start
extern void AwtoPassStamp(unsigned char ucId);
extern void AwtoPassSlow(unsigned char ucId);
extern void AwtoPassEnd(void);
extern unsigned char AwtoSysStateNow(void);
#define AWTO_PSTG_NOW(v)                                          { do { (v) = isr_g_stAwtoDiag.usT2Isr; } while((v) != isr_g_stAwtoDiag.usT2Isr); }   // 16-bit read torn by the ISR: read again
#define AWTO_PSTG_BEGIN()                                         { unsigned int usPs_; AWTO_PSTG_NOW(usPs_); g_usAwtoPsLast = g_usAwtoPsT0 = usPs_; }
#define AWTO_PSTG(id)                                           AwtoPassStamp(id)    // pinned common (main is there): one lcall per stage
#define AWTO_PSTG_END()                                           { if((unsigned int)(g_usAwtoPsLast - g_usAwtoPsT0) >= AWTO_PSTG_NOTE_MS) { AwtoPassEnd(); } }
#define AWTO_VISIT_REACHED                                      0x80    // F3 arg: search reached a port (bit 0 predetect on, bit 1 cable detected); else it left: flaps in value
#define AWTO_VISIT_DWELL                                        0x08    // F3 left: the dwell was re-armed by predetect (AWTO_SYNC_EV_DWELL)
#define AWTO_VISIT_SEEN                                         0x04    // F3 left: predetect was on at some point
#define AWTO_VISIT_SKIP                                         0x02    // F3 left: the port is disabled by setting, skipped
#define AWTO_SD_WHY_NONE                                        0x00    // nothing detected on the input
#define AWTO_SD_WHY_NOSUPPORT                                   0x40    // SDK mode NO SUPPORT
#define AWTO_SD_WHY_LOST                                        0x41    // signal lost after ACTIVE (value ms = since ACTIVE)
#define AWTO_SD_F_HEALTH                                        0x08    // g_ucAwtoSdFlags bit: link health read pending
#define AWTO_SD_HEALTH_MS                                       100     // link health read this long after ACTIVE: ~6 frames at 60 Hz, a non-blocking check from the main loop (no wait)
#define AWTO_SEL_WHY_FIXED                                      0       // how the input on screen was found (F0 arg, info card "Found by"): fixed port, stored setting
#define AWTO_SEL_WHY_AUTO_LAST                                  1
#define AWTO_SEL_WHY_AUTO_OTHER                                 2
#define AWTO_SEL_WHY_OTHER                                      3
#define AWTO_SEL_WHY_SELECTOR                                   4       // fixed port chosen in the input selector
#define AWTO_SEL_WHY_KVM                                        5       // fixed port by input select: VCP 0x60 / menu / test cmd
#define AWTO_SEL_WHY_FAST                                       6       // fast path: cached set-up, no search (#60; no F0 line, the request line has it)
#define AWTO_SEL_WHY_FAST_WAKE                                  7       // fast wake: signal back on the held port
#define AWTO_SEL_WHYS                                           8
extern __xdata unsigned char g_ucAwtoSelWhy;    // AWTO_SEL_WHY_* of the input on screen
extern __xdata unsigned char g_ucAwtoSelAsk;    // fixed-port origin (SELECTOR / KVM) for the next take; FIXED = stored setting
#define AWTO_STG_MEASURE                                        1       // probes 17 -> 18
#define AWTO_STG_DISPLAY                                        2       // 14 -> 15
#define AWTO_STG_COLOUR                                         3       // 15 -> 16
#define AWTO_STG_ACTIVE                                         4       // 11 -> 12
#define AWTO_SCAN_OK                                            0x01
#define AWTO_SCAN_MEM                                           0x02    // TMDS: the PHY set-up took 1:40 from the per-port memory (_AWTO_TMDS_MODE_MEM)
#define AWTO_SCAN_MEM_NV                                        0x03    // ... and the memory came from the NVRAM (hdmi_ratio_d2 / d3), not learned since the reset
#define AWTO_SCAN_TMDS_PHY                                      0x11    // TMDS: PHY not set, waiting for the clock stable IRQ
#define AWTO_SCAN_TMDS_LOCK                                     0x11    // + 1 CDR / 2 DFE / 3 video detect; + 3 when the 1:40 try failed (retry 1:10)
#define AWTO_SCAN_TMDS_HPD                                      0x10
#define AWTO_SCAN_TMDS_VIDEO                                    0x20    // no RGBHV
#define AWTO_SCAN_TMDS_DE                                       0x21    // DE only
#define AWTO_SCAN_TMDS_DEEP                                     0x22    // deep colour PLL
#define AWTO_SCAN_TMDS_MEAS                                     0x24    // timing measure failed
#define AWTO_SCAN_DP_LT                                         0x30    // + SDK step: 1 HDCP, 2 stream, 3 MSA, 4 video info, 5 format, 6 stream clock, 7 FIFO
#define AWTO_SCAN_LOG_MAX                                       12
#define AWTO_WAIT_SYNC_MS                                       20      // waits of this length or more (and expired ones) reach the sync ring
#define AWTO_WAIT_SYNC_MAX                                      10
#define AWTO_FB_RULE_DEFAULT                                    0
#define AWTO_FB_RULE_ROT_SLOWER                                 1
#define AWTO_FB_RULE_ROT_3                                      2
#define AWTO_FB_RULE_ROT_FASTER                                 3
#define AWTO_FB_RULE_FRC                                        4
extern __xdata unsigned char g_ucAwtoScanStage;
extern __xdata unsigned int g_usAwtoScanT0;
extern __xdata unsigned char g_ucAwtoFbRule;
extern __xdata unsigned int g_usAwtoHsdBw;
extern __xdata unsigned int g_usAwtoHsdSp;
#define AWTO_SCAN_BEGIN(stage)                                  { g_ucAwtoScanStage = (stage); g_usAwtoScanT0 = (unsigned int)AwtoMs(); }
#define AWTO_SCAN_STAGE(k)                                      (g_ucAwtoScanStage = (k))
#define AWTO_FB_RULE(r)                                         (g_ucAwtoFbRule = (r))
extern void AwtoSyncScan(unsigned char ucPort, unsigned char ucType);
extern void AwtoSyncVisit(unsigned char ucOldPort);
extern void AwtoSyncDwell(void);
extern void AwtoStageMs(unsigned char ucStg);
extern void AwtoSyncDisplay(void);
extern void AwtoSyncFormat(unsigned char ucKind);
extern unsigned char AwtoTmdsRx2Hs(void);
extern unsigned char AwtoTmdsRx3Hs(void);
extern unsigned char AwtoFbRegCount(void);
extern unsigned char AwtoDpRx1LtBusy(void);
extern unsigned char AwtoDpRx1Trained(void);
extern void AwtoSyncPoll(void);
extern void AwtoSdPhy(unsigned char ucEnd);
extern void AwtoSdTick(void);
extern __xdata unsigned char g_ucAwtoSdFlags;
extern __xdata unsigned int g_usAwtoSyncMs;        // time to sync of the picture on screen: episode start (search / switch / power-on) to ACTIVE, ms (#357)
#define AWTO_SYNC_MS_NONE                                       0xFFFF  // g_usAwtoSyncMs: no ACTIVE since the episode start
extern unsigned char AwtoSdKind(unsigned char ucPort);    // 0 DVI, 1 HDMI 1.4 (TMDS 1:10), 2 HDMI 2.0 (1:40), AWTO_SD_KIND_DP
#define AWTO_SD_KIND_DP                                         3
extern volatile __xdata unsigned char isr_g_ucAwtoDpLtN;
// #506 DP Rx1 training record: EXINT0 writes (ScalerCommonSyncCommonInclude.h AWTO_DPLT_*), AwtoDpLtPoll (sync.c) logs FA 20 / 21 / 22
#define AWTO_DPLT_RATE                                          0       // DPCD 100h as the source wrote it
#define AWTO_DPLT_LANES                                         1       // DPCD 101h [4:0]
#define AWTO_DPLT_S202                                          2       // DPCD 202h / 203h / 204h after the last pattern step
#define AWTO_DPLT_S203                                          3
#define AWTO_DPLT_S204                                          4
#define AWTO_DPLT_STATUS                                        5       // reserved
#define AWTO_DPLT_MAXPAT                                        6       // highest pattern of this attempt (1 = CR only, 2+ = EQ reached)
#define AWTO_DPLT_PAT                                           7       // last pattern the source wrote (0 = ended)
#define AWTO_DPLT_ATT                                           8       // attempts started (free running)
#define AWTO_DPLT_SEQ                                           9       // bumped at every step
#define AWTO_DPLT_DONE                                          10      // 1 = the source ended the attempt (pattern 0)
#define AWTO_DPLT_CAP                                           11      // source reads of DPCD 2200h (extended receiver cap), saturating
#define AWTO_DPLT_PASS                                          12      // 1 = the attempt ended with a passing status
#define AWTO_DPLT_N                                             13
#define AWTO_DPLT_PAT_EQ                                        2       // DPCD 102h [1:0] training pattern 2: the EQ phase
extern volatile __xdata unsigned char isr_g_pucAwtoDpLt[AWTO_DPLT_N];
// FA 20 arg = lanes | result << 3 | attempts (3+) << 6
#define AWTO_DPLT_R_OK                                          0
#define AWTO_DPLT_R_CR_FAIL                                     1
#define AWTO_DPLT_R_EQ_FAIL                                     2
#define AWTO_DPLT_R_CR_STOP                                     3       // no end by the source, silent for AWTO_DPLT_IDLE_MS, only pattern 1 seen
#define AWTO_DPLT_R_EQ_STOP                                     4
// Silence that ends an attempt: DP 1.4 EQ loop = 5 tries x 16 ms max AUX_RD_INTERVAL = 80 ms, x 1.25
#define AWTO_DPLT_IDLE_MS                                       100
// Link-down repeats within this gap are one streak: the dock's retry period 265 ms (#506) x 1.25
#define AWTO_DP_DOWN_GAP_MS                                     330
#define AWTO_SYNC_EV_DPTRAIN                                    0xAA    // #506 D1 training attempt: arg = lanes | result << 3 | attempts (3+) << 6, value = DPCD 100h << 24 | 202h << 16 | 203h << 8 | 204h (fmt dplt)
#define AWTO_DPLT_LINE_DOWN                                     0x21    // FA arg: D1 link-down repeats of a streak, value = count << 16 | span ms (fmt msn)
#define AWTO_DPLT_LINE_CAP                                      0x22    // FA arg: the source read DPCD 2200h (extended receiver cap), value = reads since the last line
#define AWTO_SD_PHY_BEGIN()                                     { if((isr_g_ucTMDSRxPhyPend[0] | isr_g_ucTMDSRxPhyPend[1]) != 0) { AwtoSdPhy(0); } }
#define AWTO_SD_PHY_END()                                       AwtoSdPhy(1)
#define AWTO_SD_TICK()                                          { if((g_ucAwtoSdFlags & AWTO_SD_F_HEALTH) != 0) { AwtoSdTick(); } }
extern unsigned int AwtoSyncRow(unsigned char ucId, unsigned char ucArg);
extern unsigned char AwtoSyncStage(unsigned char ucPort);
extern unsigned char AwtoDdcLive(unsigned char ucI);
extern unsigned long AwtoTmdsIdleKhz(unsigned char ucPage);
#define AWTO_SYNC_SW(id, arg)                                   AwtoSyncSw((id), (arg))
extern __xdata unsigned char g_ucAwtoSyncPwr;
#if(_AWTO_PS_WAKE == _ON)
extern __xdata unsigned char g_ucAwtoPsWakeCon;
extern unsigned char AwtoPsWakePortTake(void);                // port of the trigger that woke the monitor (0 = none), cleared on read (#510)
extern void AwtoPsWakePoll(void);
extern void AwtoPsWakeArm(void);
extern void AwtoPsWakeReset(void);
extern unsigned char AwtoPsTmdsLive(unsigned char ucPage);    // TMDS freq detector live (our wake poll)
extern void AwtoPsDdcSeen(unsigned char ucPort);
extern void AwtoPsAuxSeen(unsigned char ucPort);              // SDK DP PS predetect: AUX toggle counted, no wake (keil2sdcc sub)              // SDK TMDS PS predetect: DDC handshake counted, no wake (keil2sdcc sub)
// #162 step 3: power status changes are logged by the system machine (AwtoSyncPoll at the transition); per pass only the wake poll
#define AWTO_SYNC_POLL()                                        { if(g_ucAwtoSyncPwr == _POWER_STATUS_SAVING) { AwtoPsWakePoll(); } }
extern void AwtoEdidPoll(void);
// #323 per-port status (index = port - D1): cable pin, TMDS clock (D2 / D3), DP link trained (D1), EDID read, DP AUX seen (D1)
#define AWTO_PST_CABLE                                          0x01
#define AWTO_PST_CLK                                            0x02
#define AWTO_PST_LINK                                           0x04
#define AWTO_PST_DDC                                            0x08
#define AWTO_PST_AUX                                            0x10
#define AWTO_PST_VALID                                          0x80    // the first poll has run
#define AWTO_PST_LINE                                           0x10    // sync.tsv FA: + 2 * bit + level; cable (bit 0) = one pins line per poll
extern __xdata unsigned char g_pucAwtoPortSt[3];
extern volatile __xdata unsigned char isr_g_pucAwtoClkEv[2] [[awto::isr_shared("EXINT0 counts clock-stable events, main reads the count")]];
extern void AwtoPortMonDdc(unsigned char ucI);
extern void AwtoSyncEdidLoad(unsigned char ucEnd);
#define AWTO_SYNC_EDID_LOAD(e)                                  AwtoSyncEdidLoad(e)
#define AWTO_EDID_POLL()                                        AwtoEdidPoll()
// between main-loop handlers (keil2sdcc): armed (AwtoSyncPoll saw SAVING) and still SAVING; the poll returns unless due
// one call per site, the compares in AwtoPsPollSite: 14 sites in main, which is in the full common area (#157 merge)
extern void AwtoPsPollSite(void);
#define AWTO_PS_POLL_SITE()                                     AwtoPsPollSite()
#else
#define AWTO_SYNC_POLL()
#define AWTO_EDID_POLL()
#define AWTO_SYNC_EDID_LOAD(e)
#define AWTO_PS_POLL_SITE()
#endif
#if(_AWTO_PS_WAKE == _ON)
extern unsigned char AwtoPortClass(unsigned char ucPort);        // #324: 0 dead (no cable, no clock, no EDID read, no AUX), 1 cabled but silent, 2 live
extern unsigned char AwtoPortSearchSkip(unsigned char ucPort);   // 1 = the auto search passes this port (dead, and another enabled port is not)
#define AWTO_PORT_SEARCH_GATE(idx)                              { BYTE ucAwtoP = GET_INPUT_PORT(GET_INPUTPORT_TYPE(idx)); if(AWTO_PORT_OFF(ucAwtoP) || (AwtoPortSearchSkip(ucAwtoP) != 0)) { AwtoPortSkipSearch(); } }
#else
#define AwtoPortClass(p)                                        2
#define AwtoPsWakePortTake()                                    0
#define AWTO_PORT_SEARCH_GATE(idx)                              { if(AWTO_PORT_OFF(GET_INPUT_PORT(GET_INPUTPORT_TYPE(idx)))) { AwtoPortSkipSearch(); } }
#endif
extern __xdata unsigned char g_ucAwtoConAuto;  // the open console opened itself: SOURCE closes it for the selector (#132)
extern __xdata unsigned char g_ucAwtoSyncCon;  // 0 = no console auto-open (sim / tests); the setting is registry sync_console
#define AWTO_SYNC_OPEN_KEY                                      2       // ucOpenReq: UP+DOWN in power saving (#132): opens once awake, whatever the setting
extern void AwtoOsdSyncPoll(void);
extern void AwtoConLogSync(void);
extern __xdata unsigned char g_ucAwtoInfoStep;  // stepped info card draw (fw/osd/info_card.c): 0 idle, else the next step
extern __xdata unsigned char g_ucAwtoConStep;   // stepped boot console open (fw/osd/console.c): 0 idle, else the next step
// power saving / off: the OSD is gone anyway, the wake opens it anew
#define AwtoConStepAbort()                                      { if(g_ucAwtoConStep != 0) { g_ucAwtoConStep = 0; isr_g_stAwtoDiag.ucHold &= ~AWTO_HOLD_POPUP; } }
#define AWTO_CON_STEPS                                          14      // steps of the stepped console open: one per main-loop pass
// per pass: call only with work to do (console open, auto-open pending, selector open); a call every pass costs loop rate (#139)
#define AWTO_OSD_SYNC_POLL()                                    { if((g_stAwtoSync.ucOpenReq != 0) || (g_ucAwtoConStep != 0) || (g_ucAwtoInfoStep != 0) || AWTO_KEY_TEST_ON() || \
                                                                     (GET_OSD_STATE() == _MENU_HOTKEY_SOURCE)) { AwtoOsdSyncPoll(); } }
// #144 power-on: mode INITIAL opens the console with the live power-on log (fw/osd/console.c AwtoBootConsole), then
// panel + backlight on so it shows while the input syncs. _OFF: the panel comes on at display setting (no boot console).
#ifndef AWTO_PS_CABLE_SDK
#define AWTO_PS_CABLE_SDK()                                     _TRUE   // no #144 wake poll (sync log off)
#endif
// #466: code cache on in fw/sdcc/crt_rtd_startup.asm (before RAM init), not in ScalerMcuInitial (SDK speed-up option)
#define _STARTUP_SPEED_UP_SUPPORT                               _ON
#ifndef _AWTO_BOOT_PANEL_EARLY
#define _AWTO_BOOT_PANEL_EARLY                                  _ON
#endif
#if(_AWTO_BOOT_PANEL_EARLY == _ON)
extern void AwtoBootConsole(void);
#else
#define AwtoBootConsole()
#endif
// Fast boot (#63, Dan's panel policy 2026-11-07): no waits for the DDR / VCCK rails our board never switches (D026 200 ms,
// D027 2 x 10 ms; PCB_DDR_POWER / PCB_VCCK_OFF_POWER are no-ops), panel VDD right after pin-share, T3 = one frame while the
// scaler shows its own pattern (black background): no host video can glitch, the panel only needs a valid frame.
#define _AWTO_FAST_BOOT                                         _ON
// #60 step 2 (Dan's panel policy 4): no backlight off on mode reset / display setting / DCLK change; the picture is blanked
// (forced background) instead and the active proc unblanks it. Real power saving still turns the backlight off.
#define AWTO_BLANK(site)                                        { ScalerDDomainBackgroundEnable(_ENABLE); AwtoSwEvent(AWTO_SW_EV_BLANK, (site)); }
// #60 step 3: _OFF = the SDK never pulses HDMI HPD low on a switch / timing change (host saw 2 drm uevents per switch to D2)
#define _AWTO_HDMI_HPD_TOGGLE                                   _OFF
// #78: _ON = TMDS Initial keeps the SCDC module (host-written 1/40 ratio, scrambling) after a no-signal power-off; the
// HPD-low IRQ still clears it (SDK). With no HPD pulse the host never rewrites SCDC: DPMS wake searched forever
#ifndef _AWTO_SCDC_KEEP
#define _AWTO_SCDC_KEEP                                         _ON
#endif
// #78: _ON = AWTO_TMDS_STUCK_N "source unstable" judges in a row on HDMI = one HPD pulse (host re-links, rewrites SCDC);
// at most AWTO_TMDS_HPD_MAX per episode. Case: chip reset (flash, watchdog) under a live 4K60 link, no host hot-plug seen
#define _AWTO_TMDS_HPD_RECOVER                                  _ON
#define AWTO_TMDS_STUCK_N                                       3       // one search round ~180 ms: pulse ~0.55 s into a stuck link
#define AWTO_TMDS_HPD_MAX                                       2
#define AWTO_TMDS_HPD_LOW_MS                                    110     // HDMI HPD low >= 100 ms = unplug [unverified: HDMI 1.4b text not in /vendors]
#define AWTO_DP_LOW_SINCE_OFF                                   0xFFFF  // ScalerDpRx1BootHpd: cold boot, D1 HPD low since power-off (#446)
#define AWTO_SW_EV_HPD_RECOVER                                  0xB0    // arg = port pulled low
#define AWTO_SW_EV_HPD_RECOVER_UP                               0xB1    // arg = port high again (AWTO_TMDS_HPD_LOW_MS later, no wait)
#if(_AWTO_TMDS_HPD_RECOVER == _ON)
extern void AwtoTmdsStuck(void);
extern void AwtoTmdsHpdTick(void);
#define AWTO_TMDS_STUCK()                                       AwtoTmdsStuck()
#define AWTO_TMDS_HPD_TICK()                                    AwtoTmdsHpdTick()
#else
#define AWTO_TMDS_STUCK()
#define AWTO_TMDS_HPD_TICK()
#endif
// #60: _ON = ScalerSyncInterfaceSwitch leaves the other ports powered (PHY, Z0, TMDS MAC): the idle receiver stays locked
#ifndef _AWTO_KEEP_IDLE_RX
#define _AWTO_KEEP_IDLE_RX                                      _ON
#endif
#if(_AWTO_KEEP_IDLE_RX == _ON)
#define AWTO_IDLE_RX_OFF(port)
// idle TMDS: freq-detect / clock IRQs off (their ISR forces the shared display to background on a clock mismatch),
// MAC power and the clock count kept (the SDK's ScalerTMDSFreqDetectDisable also cut those)
#define AWTO_IDLE_TMDS_OFF()                                    { ScalerSetBit(P71_E6_HDMI_FREQDET_CTRL, ~_BIT1, 0x00); ScalerSetBit(P71_EF_HDMI_ERROR_TH, ~_BIT7, 0x00);\
                                                                  ScalerSetBit(P72_E6_HDMI_FREQDET_CTRL, ~_BIT1, 0x00); ScalerSetBit(P72_EF_HDMI_ERROR_TH, ~_BIT7, 0x00); }
#else
#define AWTO_IDLE_TMDS_OFF()                                    ScalerTMDSFreqDetectDisable()
#define AWTO_IDLE_RX_OFF(port)                                  ScalerGDIPhyPowerProc((port), _POWER_ACTION_SWITCH_INTERFACE_TO_OFF)
#endif
#if((_AWTO_KEEP_IDLE_RX == _ON) && defined(_AWTO_NEW_SETTINGS))   // #67: Keep idle inputs row, fixed at boot
extern __xdata unsigned char g_ucAwtoKeepIdle;
#undef AWTO_IDLE_RX_OFF
#define AWTO_IDLE_RX_OFF(port)                                  { if(g_ucAwtoKeepIdle == 0) { ScalerGDIPhyPowerProc((port), _POWER_ACTION_SWITCH_INTERFACE_TO_OFF); } }
#endif
// #60: _ON = a switch to a port whose cached timing matches the screen skips search / measure / display setting
// (fw/input/fastsw.c); needs the switch log (timer) and idle receivers kept powered
#ifndef _AWTO_FAST_SWITCH
#define _AWTO_FAST_SWITCH                                       _ON
#endif
#if(_AWTO_KEEP_IDLE_RX == _OFF)
#undef _AWTO_FAST_SWITCH
#define _AWTO_FAST_SWITCH                                       _OFF
#endif
#define AWTO_SW_EV_FAST                                         0xA0    // arg 0 = taken, 1 = refused (state / no cache), 0x21..0x28 = timing field differs, 3 = receiver unstable, 4 = SDK reset meanwhile, 5 = timeout -> full path
#if(_AWTO_FAST_SWITCH == _ON)
extern void AwtoSwCacheStore(void);
extern unsigned char AwtoSwFast(unsigned char ucPort);
extern void AwtoSwFastPoll(void);
extern __xdata unsigned char g_ucAwtoFastPending;      // port being brought up by the fast path, 0 = none
// #162 s3: console lines wait while a fast switch settles; s3b: and inside a panel machine tick / a system transition line (line
// time = transition time; the OSD poll or the next line draws them)
#define AWTO_CON_LIVE()                                         ((g_ucAwtoFastPending == 0) && (g_ucAwtoPanelOwn == 0) && (g_ucAwtoSysOwn == 0))
#define AWTO_SW_EV_FAST_WHY                                     0xA1    // at a fast-path timeout: 1 measure busy, 2 watchdog, 4 FIFO / HV error, 8 receiver unstable, 0x10 timing change, 0x20 judge check
#define AWTO_SW_EV_FAST_FLAGS                                   0xA2    // first M-domain error after a fast unblank: P0_02 bits 6,5,1,0, bit7 = watchdog P0_0C.0
#define AWTO_FAST_SETTLE_FRAMES                                 3       // switch: the frame-sync phase jump is over
#if(_AWTO_SW_MARKS == _ON)
#define AWTO_SW_FAST_POLL()                                     AwtoSwFastPoll()      // also runs the post-unblank flag watch
#else
#define AWTO_SW_FAST_POLL()                                     { if(g_ucAwtoFastPending != 0) { AwtoSwFastPoll(); } }
#endif
#define AWTO_FAST_SCALER_BYTES                                  48      // >= sizeof(StAwtoFastScaler), checked at compile time
extern void AwtoFastScalerSave(unsigned char __xdata *pucBuf);
extern unsigned char AwtoFastScalerMatch(unsigned char __xdata *pucBuf);
extern void AwtoFastScalerClearStatus(unsigned char ucFirst);
extern void AwtoFastScalerFirstActive(unsigned char ucSourceType, unsigned char ucPort);
extern unsigned char AwtoFastScalerApply(unsigned char __xdata *pucBuf, unsigned char ucSourceType, unsigned char ucPort);
extern unsigned char AwtoFastScalerMeasureOk(void);
extern unsigned char AwtoFastScalerStatus(void);
extern bit ScalerMeasureWatchdogStatus(void);                   // ScalerMeasure.c (no SDK header declares it)
extern unsigned char __code tINPUT_PORT_TYPE[];                 // SysSource.c tables behind its local GET_INPUTPORT_TYPE
extern unsigned char g_pucSourceSearchPriority[];
#define AWTO_INPUTPORT_TYPE(x)                                  (tINPUT_PORT_TYPE[g_pucSourceSearchPriority[x]])   // = SysSource.c GET_INPUTPORT_TYPE
#else
#define AwtoSwCacheStore()
#define AwtoSwFastPoll()
#define AWTO_CON_LIVE()                                         ((g_ucAwtoPanelOwn == 0) && (g_ucAwtoSysOwn == 0))
#define AWTO_SW_FAST_POLL()
#endif
// Backlight on (Dan 2026-11-27): pin at eDP stream on, backlight_on_delay (default 120 ms) after power-up as a minimum; pin -> PWM after bl_pwm_ms
#ifdef _AWTO_NEW_SETTINGS
#define AWTO_BL_ON_DELAY_MS                                     AWTO_SET(BACKLIGHT_ON_DELAY)       // #67 registry, default 120 (docs/camera-lcd-timing.md)
#define AWTO_BL_TO_PWM_MS                                       AWTO_SET(BL_PWM_MS)         // #67 registry, default 0
#else
#define AWTO_BL_ON_DELAY_MS                                     120
#define AWTO_BL_TO_PWM_MS                                       0
#endif
#define AWTO_PNL_X_BLK                                          0xE1    // line 11 args of the backlight test knob: E1 pin on (value = ms2 since boot / since video ready)
#define AWTO_PNL_X_BLK_SET                                      0xE2    // knob in effect, reference ACTIVE (value = ms); E4 stream on, E5 power-up
#define AWTO_PNL_X_BLK_SET_STREAM                               0xE4
#define AWTO_PNL_X_BLK_SET_POWERUP                              0xE5
#define AWTO_PNL_X_BLK_DEF                                      0xE6    // pin on at stream on, no test record (value = min delay << 16 | ms since power-up)
#define AWTO_PNL_X_BLK_MIN                                      0xE7    // pin on at the min delay, the stream was on before (same value)
#define AWTO_PNL_X_BLK_LATE                                     0xE3    // no video ready event in time (value = ms from wanted)
// #162 panel machine (UserCommonInterface.c): the one driver of panel VDD, eDP-1 PHY / link / stream, backlight pin and PWM.
// Callers request (UserCommonInterfacePanelPowerAction); UserCommonInterfacePanelPowerTick() steps it, never waits. docs/design-162.md.
#define AWTO_PNL_OFF                                            0       // VDD off, T6 done
#define AWTO_PNL_VDD                                            1       // VDD on: T1, then the PHY once power status is NORMAL
#define AWTO_PNL_HPD                                            2       // PHY on: HPD read each tick, bound T2
#define AWTO_PNL_LINK                                           3       // link training (one step)
#define AWTO_PNL_VIDEO                                          4       // stream on (backlight: its own sub-state)
#define AWTO_PNL_T4                                             9       // backlight off: T4, then the stream idle
#define AWTO_PNL_T5                                             10      // stream idle: T5, then link / PHY / VDD off
#define AWTO_PNL_T6                                             11      // VDD off: T6 before VDD may come on again
#define AWTO_PNL_BL_DARK                                        0       // backlight sub-state (beside VDD .. VIDEO): pin off
#define AWTO_PNL_BL_PIN                                         1       // pin on: bl_pwm_ms, then the PWM duty
#define AWTO_PNL_BL_LIT                                         2       // PWM duty set
#define AWTO_PNL_BL_DIM                                         3       // PWM dark: PWM-to-backlight time, then the pin off
#define AWTO_PNL_BL_ARG(o, n)                                   (0xC0 | ((o) << 2) | (n))   // line 11 arg of a backlight change
#define AWTO_PNL_BL_DELAYED                                     0x10    // + arg: pin on after a non-zero bl_on_delay
#define AWTO_PNL_TGT_OFF                                        0       // request levels: panel off
#define AWTO_PNL_TGT_VIDEO                                      1       // VDD + link + stream, backlight off
#define AWTO_PNL_TGT_BL                                         2       // all on
#define AWTO_PNL_X_HPD                                          0       // AWTO_SW_EV_PANEL_X args
#define AWTO_PNL_X_LINK                                         1
#define AWTO_PNL_X_VDD                                          2       // 2 + resource: written outside the machine
#define AWTO_PNL_X_BL                                           3
#define AWTO_PNL_X_PWM                                          4
#define AWTO_PNL_X_LTCAP                                        5       // eDP link training stopped at the TP1 loop limit (AWTO_DPTX_TP1_MAX_LOOPS)
#define AWTO_DPTX_TP1_MAX_LOOPS                                 10      // DP spec clock recovery: 10 TP1 loops, then the link fails (the SDK loop had no bound)
#define AWTO_PNL_X_ON                                           0x10    // pin args (X_VDD / X_BL): + level on
#define AWTO_PNL_X_SAME                                         0x20    // pin args: + no edge (written to the level it had)
// #162 s3b panel requests: UserCommonInterfacePanelPowerAction(AWTO_PNL_REQ(event, AWTO_PNL_BY_*)), who in bits 7..2
#define AWTO_PNL_REQ(ev, by)                                    ((unsigned char)(((by) << 2) | (ev)))
#define AWTO_PNL_EV(req)                                        ((req) & 0x03)      // _PANEL_ON / _PANEL_OFF / _BACKLIGHT_ON / _BACKLIGHT_OFF
#define AWTO_PNL_REQ_DEFER                                      0x0C    // request line arg 0C + event: deferred (power switch waits for the panel)
#define AWTO_PNL_BY_BOOT_COLD                                   0x01    // who codes: texts in fw/awto/sync.tsv id 1B
#define AWTO_PNL_BY_BOOT_WARM                                   0x02
#define AWTO_PNL_BY_PWR_ON                                      0x03    // SysPowerSwitch OFF_TO_NORMAL
#define AWTO_PNL_BY_PWR_WAKE                                    0x04    // SysPowerSwitch PS_TO_NORMAL
#define AWTO_PNL_BY_WAKE_POLL                                   0x05
#define AWTO_PNL_BY_PWR_DOWN                                    0x06
#define AWTO_PNL_BY_PWR_BACK                                    0x07
#define AWTO_PNL_BY_VIDEO_WANTED                                0x08
#define AWTO_PNL_BY_DS_BL_OFF                                   0x09
#define AWTO_PNL_BY_DS_DCLK                                     0x0A
#define AWTO_PNL_BY_OSD_RESET                                   0x0B
#define AWTO_PNL_BY_FIRST_ACTIVE                                0x0C
#define AWTO_PNL_BY_HOLD_L1                                     0x0D
#define AWTO_PNL_BY_HOLD_BACK                                   0x0E
#define AWTO_PNL_BY_SELECTOR                                    0x0F
#define AWTO_PNL_BY_OSD_NOSIGNAL                                0x10
#define AWTO_PNL_BY_OSD_NOCABLE                                 0x11
#define AWTO_PNL_BY_OSD_NOSUPPORT                               0x12
#define AWTO_PNL_BY_OSD_SOURCE                                  0x13
#define AWTO_PNL_BY_OSD_PS                                      0x14
#define AWTO_PNL_BY_OSD_DPINFO                                  0x15
#define AWTO_PNL_BY_FREESYNC_OD                                 0x16
#define AWTO_PNL_BY_USER_AC_OFF                                 0x17    // RTD2014UserInterface power switch
#define AWTO_PNL_BY_USER_OFF                                    0x18
#define AWTO_PNL_BY_USER_PS                                     0x19
#define AWTO_PNL_BY_KEY_CONSOLE                                 0x1A    // UP+DOWN wake into the console (#132)
#define AWTO_PWM_DARK                                           ((_BACKLIGHT_PWM_INVERSE == _ON) ? 0xFF : 0x00)    // 8-bit duty (_PWM_DUT_RESOLUTION) with the backlight dark
#define AWTO_PWM_FULL                                           ((_BACKLIGHT_PWM_INVERSE == _ON) ? 0x00 : 0xFF)    // 100 %: boot backlight (Dan 2026-11-13)
extern __xdata unsigned char g_ucAwtoPanelOwn;     // 1 while the panel machine drives its pins (AwtoPanelPinLog flags other writers)
extern void UserCommonInterfacePanelPowerTick(void);
extern bit UserCommonInterfacePanelPowerDown(bit bDown, bit bUp);
extern void UserCommonInterfacePanelPwm(unsigned int usDuty);
extern void AwtoPanelForeign(unsigned char ucWhat);
// OSD character command byte 0 (docs/osd/tiles-fonts.md): [7:6] type 01 = 1-bit font, [4:0] cell width px
#define AWTO_OSD_CHAR_1BIT                                      0x40
#define AWTO_OSD_CHAR_1BIT_W(w)                                 ((unsigned char)(AWTO_OSD_CHAR_1BIT | (w)))
#define AWTO_OSD_ROW_ON                                         0x80    // row command byte 0: row present (0 = end of the row list)
#define AWTO_OSD_ROW_END                                        0x00
#define AWTO_OSD_GLYPH_BLANK                                    0       // text-layer glyph id 0 = space
#define AWTO_OSD_CELL_B2(fg, bg)                                ((unsigned char)(((fg) << 4) | (bg)))     // 1-bit char byte 2: fg / bg 4-bit palette index, bg 0 = transparent
// Map B (#357): a card in font B (delay set 2) beside the open console (font A). SRAM, words: A rows + end, B rows + end, B cells, A cells, glyphs.
#define AWTO_MAPB_ROWS                                          15      // tallest card: info card, ACTIVE, with the port rows (console.h static_assert)
#define AWTO_MAPB_COLS                                          34      // widest card: info card ('>' mark + full port names, #357)
#define AWTO_MAPB_WORDS                                         (AWTO_MAPB_ROWS + 1 + AWTO_MAPB_COLS * AWTO_MAPB_ROWS)
#define AWTO_PAL_CARDB_INK                                      7       // tAwtoPal blue deep: the console re-uses 1..4 (Realtek blue = its green)
#define AWTO_PAL_CARDB_DIM                                      5       // tAwtoPal grey 6E
#define AWTO_PAL_CARDB_SURF                                     AWTO_PAL_DIAG_BOOT  // white
extern __xdata unsigned char g_ucAwtoMapB;
extern __xdata unsigned char g_ucAwtoMapBAsk;
#define AWTO_MAP_CHUNK                                          2048    // blank map cells per pass in the stepped console open (the 56 x 135 map = 4 passes)
extern __xdata unsigned char g_ucAwtoMapDefer;           // OsdFuncApplyMap leaves the blank cells to osd_tc_map_cells (one chunk per call)
extern void AwtoMapCellsDefer(unsigned char ucB0, unsigned char ucColor, unsigned int usCells);
extern __xdata unsigned char g_ucAwtoMapBHas;
extern __xdata unsigned char g_ucAwtoMapBRow;
extern __xdata unsigned char g_ucAwtoMapBTo;        // a map B card is being drawn: g_ucOsdWidth / Height are the card's
extern void osd_tc_b_off(unsigned char ucWhy);
extern void osd_tc_b_keep(unsigned char ucKeep);
extern void osd_tc_b_open(unsigned char ucChars, unsigned char ucLines);
extern void osd_tc_b_show(void);
#define AWTO_OSD_SDK_CELL_W                                     12      // SDK menu font cell width (OsdFuncApplyMap's blanks)
#define AWTO_OSD_SDK_CELL_W_ROT90                               18      // the same font turned 90 / 270
extern void UserCommonInterfacePanelBoot(void);
extern void UserCommonInterfacePanelBootDuty(void);
extern void UserCommonInterfacePanelVideoReady(void);
extern void UserCommonInterfacePanelStreamOn(void);
// #162 step 3 system machine (SysJudge.c): one state for power status + mode, one request entry (SysMachineRequest), one driver.
// The SDK views (power status / target, mode state / reset target) are written there only (gate sysm). docs/design-162.md.
#define AWTO_SYS_AC_ON                                          0       // boot: power AC_ON, mode POWER OFF
#define AWTO_SYS_OFF                                            1
#define AWTO_SYS_INITIAL                                        2       // power NORMAL, one pass before the search
#define AWTO_SYS_SEARCH                                         3
#define AWTO_SYS_DISPLAY                                        4       // display setting
#define AWTO_SYS_ACTIVE                                         5
#define AWTO_SYS_FAST                                           6       // mode ACTIVE: cached switch / fast wake in flight (AwtoSwFastPoll)
#define AWTO_SYS_HOLD                                           7       // retired (#489: no L1 hold); id kept for the state names in fw/awto/sync.tsv
#define AWTO_SYS_NOSUPPORT                                      8
#define AWTO_SYS_NOSIGNAL                                       9
#define AWTO_SYS_SAVING                                         10      // power SAVING (or fake saving), mode POWER SAVING
#define AWTO_SYS_WAKE                                           11      // power NORMAL after a wake, mode still POWER SAVING: search
#define AWTO_SYS_DOWN                                           12      // OFF / SAVING requested: panel down first (T4, T5), mode kept
#define AWTO_SYS_STATES                                         13      // state count (and "no state")
#define AWTO_SYS_REQ_MODE                                       0x10    // request = AWTO_SYS_REQ_MODE | EnumModeAction; power = EnumPowerStatus
#define AWTO_SYS_REQ_FAST                                       0x20    // fast path taken (ACTIVE -> FAST)
#define AWTO_SYS_REQ_ACTIVE                                     0x22    // fast path unblanked (FAST -> ACTIVE)
#define AWTO_SYS_BY_KEY                                         0x01    // who / why codes: texts in fw/awto/sync.tsv id 16
#define AWTO_SYS_BY_KEY_WAKE                                    0x02
#define AWTO_SYS_BY_TESTCMD                                     0x03
#define AWTO_SYS_BY_VCP                                         0x04
#define AWTO_SYS_BY_INPUT                                       0x05
#define AWTO_SYS_BY_SELECTOR                                    0x06
#define AWTO_SYS_BY_DEADPORT                                    0x07
#define AWTO_SYS_BY_WAKEPOLL                                    0x08
#define AWTO_SYS_BY_SDK_DETECT                                  0x09
#define AWTO_SYS_BY_CABLE                                       0x0A
#define AWTO_SYS_BY_OSD_PS                                      0x0B
#define AWTO_SYS_BY_SETTINGS                                    0x0C
#define AWTO_SYS_BY_SDK_OSD                                     0x0D
#define AWTO_SYS_BY_HOLD                                        0x0E
#define AWTO_SYS_BY_HOLD_BACK                                   0x0F
#define AWTO_SYS_BY_FAST                                        0x10
#define AWTO_SYS_BY_FAST_DONE                                   0x11
#define AWTO_SYS_BY_FAST_FAIL                                   0x12
#define AWTO_SYS_BY_FAST_RETRY                                  0x13
#define AWTO_SYS_BY_TIMER_NOSIGNAL                              0x14
#define AWTO_SYS_BY_TIMER_NOSUPPORT                             0x15
#define AWTO_SYS_BY_NVRAM                                       0x16
#define AWTO_SYS_BY_SDK                                         0x17
#define AWTO_SYS_BY_WAKE_EMPTY                                  0x18
#define AWTO_SYS_BY_DIRECT                                      0x19    // power target found without a request (host / sim poke)
#define AWTO_SYS_BY_HOLD_TRIES                                  0x1A    // hold released: fast wakes used up (BY_HOLD = L2 time)
#define AWTO_SYS_BY_HOLD_AUTO                                   0x1B    // hold released: auto search, another cable
#define AWTO_SYS_BY_KEY_AUTO                                    0x1C    // AUTO with nothing open: auto source select (#132)
#define AWTO_SYS_BY_KEY_CONSOLE                                 0x1D    // UP+DOWN in power saving: wake into the console (#132)
#define AWTO_SYS_BY_SELECTOR_IDLE                               0x1E    // selector: highlighted input taken after AWTO_SRC_IDLE_COMMIT_MS (#132)
#define AWTO_SYS_BY_SELECTOR_RESET                              0x1F    // selector closed by the SDK OSD reset: its highlighted choice taken (#132)
#define AWTO_SYS_BY_MEMTEST                                     0x20    // test cmd 0x0C / 0x0D: memory work mode changed (#165)
// #359 (Dan 2026-11-27): an "already" request is logged only from outside (key, DDC/CI, host / test cmd, menu, selector pick)
#define AWTO_SYS_BY_BIT(b, k)                                   (((((b) >> 3) == (k)) ? (1 << ((b) & 7)) : 0))
#define AWTO_SYS_BY_EXT_BYTE(k)                                 (AWTO_SYS_BY_BIT(AWTO_SYS_BY_KEY, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_KEY_WAKE, k) | \
    AWTO_SYS_BY_BIT(AWTO_SYS_BY_TESTCMD, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_VCP, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_INPUT, k) | \
    AWTO_SYS_BY_BIT(AWTO_SYS_BY_SELECTOR, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_SETTINGS, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_SDK_OSD, k) | \
    AWTO_SYS_BY_BIT(AWTO_SYS_BY_DIRECT, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_KEY_AUTO, k) | AWTO_SYS_BY_BIT(AWTO_SYS_BY_KEY_CONSOLE, k) | \
    AWTO_SYS_BY_BIT(AWTO_SYS_BY_MEMTEST, k))
#define AWTO_SYS_BY_LAST                                        AWTO_SYS_BY_MEMTEST
#define AWTO_SYS_WHY_INITIAL                                    0x21
#define AWTO_SYS_WHY_TIMING                                     0x22
#define AWTO_SYS_WHY_NO_SOURCE                                  0x24
#define AWTO_SYS_WHY_READY                                      0x25
#define AWTO_SYS_WHY_UNSTABLE                                   0x26    // 0x26..0x2A: SysMachineCheck reasons, in its order
#define AWTO_SYS_WHY_HV                                         0x27
#define AWTO_SYS_WHY_INTERLACE                                  0x28
#define AWTO_SYS_WHY_MEMORY                                     0x29
#define AWTO_SYS_WHY_EDP                                        0x2A
#define AWTO_SYS_WHY_PANEL_DOWN                                 0x2C
#define AWTO_SYS_WHY_CALLED_OFF                                 0x2D
#define AWTO_SYS_WHY_BOOT                                       0x2E    // SysMachineInit: the RESET -> AC ON line
#define AWTO_SYS_WHY_CONFIRM                                    0x2F    // #467 frame confirm expired: no clean frame within its limit
#define AWTO_SYS_WHY_CODE                                       0x3F    // why byte: code bits; 0x40 / 0x80 flags
#define AWTO_SYS_WHY_AT                                         0x40    // SysMachineGo: line only, before the action; the next Go applies it
#define AWTO_SYS_WHY_MODE                                       0x80    // in the ring: the SDK mode changed (line gets the mode text, sync.tsv 1A)
#define AWTO_SYS_OK                                             0       // request outcomes (sync.tsv id 18)
#define AWTO_SYS_ALREADY                                        1
#define AWTO_SYS_REPLACES                                       2
#define AWTO_SYS_REFUSED                                        3
#define AWTO_SYS_KEPT                                           4       // kept until the state can take it
#define AWTO_SYS_DROPPED                                        5       // pending search reset dropped: the no-signal search confirmed a timing first (#132)
#define AWTO_SYS_IGNORED                                        6       // power saving request ignored: pwr_l3_en off (Dan 2026-11-16)
#define AWTO_SYS_FLASHMODE                                      7       // request dropped: flash mode, the firmware writes its own flash (#403)
#define AWTO_SYS_MS_MAX                                         0xFFFFFFUL     // transition line: ms in the old state, 24 bits (4.6 h)
#define AWTO_SW_EV_SYS                                          0x13    // transition: arg old << 4 | new; ring value why << 24 | ms in old
#define AWTO_SW_EV_SYS_REQ                                      0x14    // request: arg request; ring value who << 8 | outcome
#define AWTO_SYNC_EV_SYS_STATE                                  0x15    // sync.tsv name tables for the sys / sysreq fmts (never pushed)
#define AWTO_SYNC_EV_SYS_WHY                                    0x16
#define AWTO_SYNC_EV_SYS_REQNAME                                0x17
#define AWTO_SYNC_EV_SYS_OUTCOME                                0x18
#define AWTO_SYNC_EV_SYS_SEP                                    0x19    // separators of the two line formats (no string literals in that TU)
#define AWTO_SYNC_EV_SYS_MODE                                   0x1A    // mode text per system state (sys fmt, why bit 7)
#define AWTO_SYNC_EV_PNL_BY                                     0x1B    // panel requester names (pby fmt)
extern volatile __xdata unsigned char g_ucAwtoSysOwn;       // 1 while the machine writes the SDK power / mode views (gate sysm) or pushes a transition line
extern void SysMachineInit(void);
extern void SysMachineHandler(void);
extern void SysMachineWork(void);
extern void SysMachineRequest(unsigned char ucReq, unsigned char ucBy);
extern __xdata unsigned char g_ucAwtoSleepOk;      // pwr_l3_en: 0 = every power saving request is ignored (logged)
extern bit SysMachineOffOrGoing(void);
// D1 DPCD default: SDK OSD default is DP 1.1 = HBR max (4K60 pruned by the host); vendor runs 4K60 over DP = HBR2 (#28)
#define _AWTO_DP_D1_VERSION                                     _DP_VER_1_DOT_2
#define _AWTO_INFO_POPUP_BASE_SEC                               6       // input-info pop-up on-screen time before 2026-11-27 (SDK: 3)
#define _AWTO_INFO_POPUP_EXTRA_SEC                              5       // Dan 2026-11-27: +5 s after boot; one timer for every sync to ACTIVE
#define _AWTO_INFO_POPUP_SEC                                    (_AWTO_INFO_POPUP_BASE_SEC + _AWTO_INFO_POPUP_EXTRA_SEC)
#define _CHECKSUM                                               0xA3    // awto NVRAM layout id; change = defaults reload (SDK 0x1A)


/////////////
// General //
/////////////

//--------------------------------------------------
// Pcb Option
//--------------------------------------------------
#define _PCB_TYPE                                               _RL6449_AWTO_JXC4K  // 216-pin; live pinshare (#7)

//--------------------------------------------------
// Panel Option
//--------------------------------------------------
#define _PANEL_TYPE                                             _AWTO_M280DCA_E3B
#define _PANEL_POW_SEQ_FAST_MODE                                _ON

//--------------------------------------------------
// Osd Option
//--------------------------------------------------
#define _OSD_TYPE                                               _REALTEK_2014_OSD

#define _OSD_INCLUDE                                            "RTD2014Include.h"
#define _USER_FUNCTION_INCLUDE                                  "RTD2014UserInclude.h"
#define _USER_TIMER_INCLUDE                                     "RTD2014TimerInclude.h"
#define _FACTORY_INCLUDE                                        "RTDFactoryInclude.h"
#define _USER_HWIIC_INCLUDE                                     "RTD2014HWIICInclude.h"

//--------------------------------------------------
// OSD Window & Font Align to DEN Option
//--------------------------------------------------
#define _OSD_POSITION_OFFSET_CORRECTION                         _ON

//--------------------------------------------------
// OSD Position Align Option
//--------------------------------------------------
#define _OSD_POSITION_SELF_ALIGNMENT                            _ON


///////////
// DDCCI //
///////////

//-------------------------------------------------
// DDCCI Option
//-------------------------------------------------
#define _DDCCI_RXBUF_LENGTH                                     16
#define _DDCCI_TXBUF_LENGTH                                     16
#define _DDCCI_TIMEOUT_LIMIT                                    50 // 0~65535ms

#define _CAPABILITIES_STRING_VGA                                "(prot(monitor)type(LCD)model(RTK)cmds(01 02 03 07 0C E3 F3)vcp(02 04 05 06 08 0B 0C 0E 10 12 14(01 02 04 05 06 08 0B) 16 18 1A 1E 1F 20 30 3E 52 60(01 03 04 0F 10 11 12) 87 AC AE B2 B6 C6 C8 CA CC(01 02 03 04 06 0A 0D) D6(01 04 05) DF FD FF)mswhql(1)asset_eep(40)mccs_ver(2.2))"
#define _CAPABILITIES_STRING_DVI                                "(prot(monitor)type(LCD)model(RTK)cmds(01 02 03 07 0C E3 F3)vcp(02 04 05 06 08 0B 0C 10 12 14(01 02 04 05 06 08 0B) 16 18 1A 52 60(01 03 04 0F 10 11 12) 87 AC AE B2 B6 C6 C8 CA CC(01 02 03 04 06 0A 0D) D6(01 04 05) DF FD FF)mswhql(1)asset_eep(40)mccs_ver(2.2))"
#define _CAPABILITIES_STRING_HDMI                               "(prot(monitor)type(LCD)model(RTK)cmds(01 02 03 07 0C E3 F3)vcp(02 04 05 06 08 0B 0C 10 12 14(01 02 04 05 06 08 0B) 16 18 1A 52 60(01 03 04 0F 10 11 12) 87 AC AE B2 B6 C6 C8 CA CC(01 02 03 04 06 0A 0D) D6(01 04 05) DF FD FF)mswhql(1)asset_eep(40)mccs_ver(2.2))"
#define _CAPABILITIES_STRING_DP                                 "(prot(monitor)type(LCD)model(RTK)cmds(01 02 03 07 0C E3 F3)vcp(02 04 05 06 08 0B 0C 10 12 14(01 02 04 05 06 08 0B) 16 18 1A 52 60(01 03 04 0F 10 11 12) 87 AC AE B2 B6 C6 C8 CA CC(01 02 03 04 06 0A 0D) D6(01 04 05) DF FD FF)mswhql(1)asset_eep(40)mccs_ver(2.2))"


/////////////////////
// Display Setting //
/////////////////////

//-------------------------------------------------
// Embedded Memory Size Option
//-------------------------------------------------
#define _EMBEDDED_MEMORY_SIZE_CONFIG                            _16M_16BIT_DDR2_2PCS
#define _DDR2_MEMORY_CLK_1200M_SUPPORT                          _ON     // vendor fw: DDR PLL 1200000 kHz (bank2 F9B7) + 1200M PHY timings (#26)

//-------------------------------------------------
// OD Option
//-------------------------------------------------
#define _OD_SUPPORT                                             _OFF

//-------------------------------------------------
// FRC Option
//-------------------------------------------------
// FRC (frame buffer): on by default (Dan 2026-11-13, #165); -D _AWTO_FRC=_OFF = line buffer only (no rotation / freeze)
#ifndef _AWTO_FRC
#define _AWTO_FRC                                               _ON
#endif
#if(_AWTO_FRC == _ON)
#define _FRC_SUPPORT                                            _ON
#else
#define _FRC_SUPPORT                                            _OFF
#endif

//-------------------------------------------------
// Display Rotation Option
//-------------------------------------------------
// Default (Dan 2026-11-13, #165): 180 + H / V mirror through the frame buffer, OSD turned with it (menu rows disp_rotate / mirror).
// Build option -D _AWTO_FREEZE=_ON = freeze instead (rotation off: GEN_II cannot have both, Project_Config_Check.h).
#ifndef _AWTO_FREEZE
#define _AWTO_FREEZE                                            _OFF
#endif
#ifndef _AWTO_ROTATION
#if((_AWTO_FREEZE == _ON) || (_AWTO_FRC != _ON))
#define _AWTO_ROTATION                                          _OFF
#else
#define _AWTO_ROTATION                                          _ON
#endif
#endif
#if((_AWTO_ROTATION == _ON) || (_AWTO_FREEZE == _ON))
#if(_AWTO_FRC != _ON)
#error "_AWTO_ROTATION / _AWTO_FREEZE need the frame buffer (_AWTO_FRC _ON)"
#endif
#endif
#if((_AWTO_ROTATION == _ON) && (_AWTO_FREEZE == _ON))
#error "_AWTO_ROTATION and _AWTO_FREEZE are exclusive (GEN_II rotation)"
#endif
#if(_AWTO_ROTATION == _ON)
#define _DISPLAY_ROTATION_SUPPORT                               _ON
#define _DISPLAY_HOR_MIRROR_SUPPORT                             _ON
#define _DISPLAY_VER_MIRROR_SUPPORT                             _ON
#else
#define _DISPLAY_ROTATION_SUPPORT                               _OFF
#endif
#define _FREEZE_SUPPORT                                         _AWTO_FREEZE

//--------------------------------------------------
// Aspect Ratio Option
//--------------------------------------------------
#define _ASPECT_RATIO_SUPPORT                                   _ON
#define _ASPECT_ORIGINAL_MODE_SUPPORT                           _ON

//--------------------------------------------------
// Overscan Option
//--------------------------------------------------
#define _OVERSCAN_VGA_SUPPORT                                   _OFF
#define _OVERSCAN_DVI_SUPPORT                                   _ON
#define _OVERSCAN_HDMI_SUPPORT                                  _ON
#define _OVERSCAN_DP_SUPPORT                                    _ON

#define _OVERSCAN_H_RATIO                                       30
#define _OVERSCAN_V_RATIO                                       30

//-------------------------------------------------
// Adjust H & V Position Max Range Option
//-------------------------------------------------
#define _MAX_H_POSITION_RANGE                                   100 // Pixel
#define _MAX_V_POSITION_RANGE                                   100 // Line


////////////////////
// Color Function //
////////////////////

//--------------------------------------------------
// Digital Functional Option
//--------------------------------------------------
#define _I_DITHER_SUPPORT                                       _ON
#define _D_DITHER_SUPPORT                                       _ON
#define _GAMMA_FUNCTION                                         _ON
#define _COLOR_FORMAT_CONVERT                                   _ON
#define _RGB_QUANTIZATION_RANGE_SUPPORT                         _ON
#define _YCC_QUANTIZATION_RANGE_SUPPORT                         _ON
#define _ULTRA_VIVID_SUPPORT                                    _OFF
#define _DCR_SUPPORT                                            _OFF
#define _DCC_FUNCTION                                           _OFF
#define _DCC_HISTOGRM_INFO                                      _OFF
#define _ICM_SUPPORT                                            _OFF
#define _ICM_BRI_SUPPORT                                        _OFF
#define _SCM_SUPPORT                                            _OFF
#define _SIX_COLOR_SUPPORT                                      _OFF
#define _HIGHLIGHT_WINDOW_SUPPORT                               _OFF
#define _RINGING_FILTER_SUPPORT                                 _OFF
#define _SHARPNESS_SUPPORT                                      _OFF
#define _CONTRAST_SUPPORT                                       _ON
#define _BRIGHTNESS_SUPPORT                                     _ON

//-------------------------------------------------
// Hue and Saturation Option
//-------------------------------------------------
#define _GLOBAL_HUE_SATURATION                                  _OFF

#define _HUE_MAX                                                230
#define _HUE_MIN                                                30
#define _SATURATION_MAX                                         200
#define _SATURATION_MIN                                         0

//-------------------------------------------------
// IAPS Option
//-------------------------------------------------
#define _IAPS_SUPPORT                                           _OFF


////////////////////////////////////////
// Off-Line Display Color Calibration //
////////////////////////////////////////

//-------------------------------------------------
// PCM (Load Code Table) Option
//-------------------------------------------------
#define _PCM_FUNCTION                                           _OFF

//-------------------------------------------------
// 3D Gamma (Load Code Table) Option
//-------------------------------------------------
#define _RGB_3D_GAMMA                                           _OFF

////////////////////////////////////////
// On-Line Display Color Calibration //
////////////////////////////////////////

//-------------------------------------------------
// OGC and OCC (On-Line Calibration) Option
//-------------------------------------------------
#define _OCC_SUPPORT                                            _OFF
#define _OGC_SUPPORT                                            _OFF
#define _OGC_DICOM_SUPPORT                                      _OFF
#define _TWO_BRI_CALIBRATION_TYPE                               _TWO_BRI_CALIBRATION_NONE

#define _OGC_TOTAL_GAMMA                                        5 // 1/2/3/4/5/6
#define _OGC_TOTAL_CT                                           6
#define _OGC_FLASH_BANK                                         14

//-------------------------------------------------
// FreesyncII Option
//-------------------------------------------------
#define _FREESYNC_II_FLASH_BANK                                 13
#define _FREESYNC_II_FLASH_PAGE                                 0

//-------------------------------------------------
// Uniformity (On-Line Calibration) Option
//-------------------------------------------------
#define _UNIFORMITY_SUPPORT                                     _OFF

#define _UNIFORMITY_FLASH_BANK0                                 29

#define _UNIFORMITY_1ST_TABLE_LEVEL                             _UNIFORMITY_NONE
#define _UNIFORMITY_2ND_TABLE_LEVEL                             _UNIFORMITY_NONE
#define _UNIFORMITY_3RD_TABLE_LEVEL                             _UNIFORMITY_NONE
#define _UNIFORMITY_4TH_TABLE_LEVEL                             _UNIFORMITY_NONE
#define _UNIFORMITY_5TH_TABLE_LEVEL                             _UNIFORMITY_NONE
#define _UNIFORMITY_6TH_TABLE_LEVEL                             _UNIFORMITY_NONE

//-------------------------------------------------
// Dimming Option
//-------------------------------------------------
#define _LOCAL_DIMMING_SUPPORT                                  _OFF
#define _GLOBAL_DIMMING_SUPPORT                                 _OFF

#define _DISPLAY_HDR_VERSION                                    _DISPLAY_HDR_VERSION_1_0

////////////
// Eeprom //
////////////

//-------------------------------------------------
// Eeprom Access Function Option
//-------------------------------------------------

//-------------------------------------------------
// System Eeprom Start Address for Kernel Data Option
//-------------------------------------------------
#define _EEPROM_KERNEL_START_ADDRESS                            (_EEPROM_PAGE0_BANK0)


///////////
// Flash //
///////////

//-------------------------------------------------
// Flash Clock Option
//-------------------------------------------------
#define _FLASH_CLK_SPEED                                        _FLASH_FAST_SPEED

//-------------------------------------------------
// Flash Access Function Option
//-------------------------------------------------
#define _FLASH_WRITE_FUNCTION_SUPPORT                           _ON
#define _FLASH_READ_FUNCTION_SUPPORT                            _ON

#define _FLASH_TYPE_W25X20A_OR_W25X21CL                         _FLASH_W25X20A
#define _FLASH_TYPE_W25X40CL_OR_W25X41CL                        _FLASH_W25X40CL
#define _FLASH_TYPE_GD25Q16C_OR_GD25Q16                         _FLASH_GD25Q16C
#define _FLASH_TYPE_MX25L3206E_OR_MX25L3233F_OR_KH25L3236F      _FLASH_MX25L3233F
#define _FLASH_TYPE_GD25Q40B_OR_GD25Q41B                        _FLASH_GD25Q41B
#define _FLASH_TYPE_W25Q16DV_OR_W25Q16JVSIQ                     _FLASH_W25Q16JVSIQ
#define _FLASH_TYPE_FM25Q08_OR_FM25Q08A                         _FLASH_FM25Q08A
#define _FLASH_TYPE_BY25D40C_OR_BY25D40ASTIG                    _FLASH_BY25D40C
#define _FLASH_TYPE_W25Q32F_OR_W25Q32JVSSIQ                     _FLASH_W25Q32F
#define _FLASH_TYPE_BY25D80ASTIG_OR_BY25Q80BSTIG                _FLASH_BY25D80ASTIG

#define _FLASH_EWSR_FUNCTION_SUPPORT                            _OFF

//-------------------------------------------------
// EEPROM Emulation Option
//-------------------------------------------------
#define _SYSTEM_EEPROM_EMULATION_SUPPORT                        _ON

#define _SYSTEM_EEPROM_EMULATION_FLASH_BANK                     15
#define _SYSTEM_EEPROM_EMULATION_START_PAGE                     11
#define _SYSTEM_EEPROM_EMULATION_END_PAGE                       12
#define _START_OF_PAGEID                                        _PAGEID_0
#define _END_OF_PAGEID                                          _PAGEID_0
#define _CHECKSUM_VERSIONCODE_ID                                _PAGEID_0


//////////
// EDID //
//////////

//-------------------------------------------------
// EDID Location Option
//-------------------------------------------------
#define _EDID_ADDRESS_EEPROM                                    (_EEPROM_PAGE7_BANK0)
#define _EDID_ADDRESS_FLASH                                     0
#define _EDID_FLASH_BANK                                        9
#define _EDID_HDR10_AUTO_SWITCH                                 _OFF


//////////////
// HDCP Key //
//////////////

// awto: HDCP parked (#44). _OFF = no key tables in the image, no key load, HDCP DDC slave / DPCD Bcaps not advertised
#ifndef _AWTO_HDCP
#define _AWTO_HDCP                                              _OFF
#endif

//-------------------------------------------------
// HDCP Key Location Option
//-------------------------------------------------
#define _HDCP_1_4_KEY_LOCATION                                  _TABLE_LOCATION_CODE
#define _HDCP_2_2_KEY_LOCATION                                  _TABLE_LOCATION_CODE

//-------------------------------------------------
// For HDCP 1.4 Rx Key (FW Size : 325 Bytes ; Tool Size : 376 Bytes)
//-------------------------------------------------
#define _RX_HDCP_1_4_KEY_ADDRESS_EEPROM                         (_EEPROM_PAGE2_BANK1)
#define _RX_HDCP_1_4_KEY_ADDRESS_FLASH                          0
#define _RX_HDCP_1_4_KEY_FLASH_BANK                             8

//-------------------------------------------------
// For HDCP 2.2 Rx Key (FW Size : 1118 Bytes ; Tool Size : 1120 Bytes)
//-------------------------------------------------
#define _RX_HDCP_2_2_KEY_ADDRESS_EEPROM                         (_EEPROM_PAGE6_BANK0)
#define _RX_HDCP_2_2_KEY_ADDRESS_FLASH                          0
#define _RX_HDCP_2_2_KEY_FLASH_BANK                             15

//-------------------------------------------------
// For HDCP 1.4 Tx Key (FW Size : 325 Bytes ; Tool Size : 376 Bytes)
//-------------------------------------------------
#define _TX_HDCP_1_4_KEY_ADDRESS_EEPROM                         (_EEPROM_PAGE4_BANK0)
#define _TX_HDCP_1_4_KEY_ADDRESS_FLASH                          0x180
#define _TX_HDCP_1_4_KEY_FLASH_BANK                             8

//-------------------------------------------------
// For HDCP 2.2 Tx Key (FW Size : 900 Bytes ; Tool Size : 935 Bytes)
//-------------------------------------------------
#define _TX_HDCP_2_2_KEY_ADDRESS_EEPROM                         (_EEPROM_PAGE8_BANK0)
#define _TX_HDCP_2_2_KEY_ADDRESS_FLASH                          0x180
#define _TX_HDCP_2_2_KEY_FLASH_BANK                             15


///////////////////
// System Source //
///////////////////

//-------------------------------------------------
// System Auto Search Style Option
//-------------------------------------------------
#define _SOURCE_AUTO_SEARCH_STYLE                               _SOURCE_POLLING_IN_SEARCH_STATE

//-------------------------------------------------
// System Source Search Time Option
//-------------------------------------------------
#define _SOURCE_DEFAULT_SEARCH_TIME_VGA                         SEC(0.5)
#define _SOURCE_DEFAULT_SEARCH_TIME_HDMI                        SEC(2)
#define _SOURCE_DEFAULT_SEARCH_TIME_DVI                         SEC(2)
#define _SOURCE_DEFAULT_SEARCH_TIME_DP                          SEC(3)
#define _SOURCE_DEFAULT_SEARCH_TIME_TYPE_C                      SEC(4.5)
#define _SOURCE_DEFAULT_SEARCH_TIME_NO_CABLE_PORT               SEC(0.1)    // one search pass: worst source handler pass 80 ms x 1.25 (awto-ddc#290)
#define _SOURCE_DEFAULT_SEARCH_TIME_SILENT_PORT                 SEC(1)      // cabled, no clock / EDID read / AUX seen: derivation in docs/input-sync-timeline.md (#324)


//////////////////
// System Judge //
//////////////////

//--------------------------------------------------
// System Support Timing Option
//--------------------------------------------------
#define _OOR_H_FREQ_UPPER_BOUND                                 2200 // Unit in 0.1 kHZ
#define _OOR_H_FREQ_LOWER_BOUND                                 100  // Unit in 0.1 kHZ
#define _OOR_V_FREQ_UPPER_BOUND                                 1500 // Unit in 0.1 HZ
#define _OOR_V_FREQ_LOWER_BOUND                                 230  // Unit in 0.1 HZ
#define _OOR_H_WIDTH_UPPER_BOUND                                4096 // Unit in pixel
#define _OOR_V_HEIGHT_LOWER_BOUND                               240  // Unit in line

#define _FAIL_SAVE_H_FREQ_UPPER_BOUND                           2200 // Unit in 0.1 kHZ
#define _FAIL_SAVE_H_FREQ_LOWER_BOUND                           110  // Unit in 0.1 kHZ
#define _FAIL_SAVE_V_FREQ_UPPER_BOUND                           1500 // Unit in 0.1 HZ
#define _FAIL_SAVE_V_FREQ_LOWER_BOUND                           230  // Unit in 0.1 HZ

#define _INPUTCLOCK_RANG_VGA                                    2100 // Unit in 0.1 MHz
#define _INPUTCLOCK_RANG_DVI                                    6000 // Unit in 0.1 MHz
#define _INPUTCLOCK_RANG_HDMI                                   6000 // Unit in 0.1 MHz
#define _INPUTCLOCK_RANG_DP                                     6000 // Unit in 0.1 MHz
#define _INPUTCLOCK_RANG_USBC                                   6000 // Unit in 0.1 MHz


/////////
// VGA //
/////////

//--------------------------------------------------
// VGA YPBPR Option
//--------------------------------------------------
#define _YPBPR_SUPPORT                                          _OFF
#define _SOG_SUPPORT                                            _OFF
#define _VGA_COMPOSITE_SUPPORT                                  _OFF

//--------------------------------------------------
// VGA Mode Search condition reference by picture width Option
//--------------------------------------------------
#define _MODE_SEARCH_BY_ACTIVE_MEASURE_SUPPORT                  _OFF

//--------------------------------------------------
// VGA Auto Adjust Clock Setup Option
//--------------------------------------------------
#define _AUTO_CLOCK_STEP                                        2  // 1 or 2
#define _AUTO_CLOCK_RANGE                                       95 // Set Clock Non-adjusting Range (%) by the active region
#define _AUTO_TOLERANCE_PIXEL                                   2  // Definitions Of tolerance pixel for Auto Clock
#define _AUTO_CLOCK_SAVE_VALUE_OPTION                           _CLOCK_SAVE_PERCENT_VALUE

//--------------------------------------------------
// VGA Gain & Offset Defualt Option
//--------------------------------------------------
#define _ADC_RGB_DEFAULT_RED_GAIN                               128
#define _ADC_RGB_DEFAULT_GREEN_GAIN                             128
#define _ADC_RGB_DEFAULT_BLUE_GAIN                              128
#define _ADC_RGB_DEFAULT_RED_OFFSET                             128
#define _ADC_RGB_DEFAULT_GREEN_OFFSET                           128
#define _ADC_RGB_DEFAULT_BLUE_OFFSET                            128

#define _ADC_YPBPR_DEFAULT_Y_GAIN                               159
#define _ADC_YPBPR_DEFAULT_PB_GAIN                              154
#define _ADC_YPBPR_DEFAULT_PR_GAIN                              154
#define _ADC_YPBPR_DEFAULT_Y_OFFSET                             112
#define _ADC_YPBPR_DEFAULT_PB_OFFSET                            128
#define _ADC_YPBPR_DEFAULT_PR_OFFSET                            128

//--------------------------------------------------
// VGA Self-Calibration Option
//--------------------------------------------------
#define _ADC_SELF_CALIBRATION                                   _OFF

#define _CALIBRATION_R_GAIN_BIAS                                (0)  // Needs modification for EVERY single source
#define _CALIBRATION_G_GAIN_BIAS                                (0)  // Needs modification for EVERY single source
#define _CALIBRATION_B_GAIN_BIAS                                (0)  // Needs modification for EVERY single source
#define _CALIBRATION_R_OFFSET_BIAS                              (-3) // Needs modification for EVERY single source
#define _CALIBRATION_G_OFFSET_BIAS                              (-3) // Needs modification for EVERY single source
#define _CALIBRATION_B_OFFSET_BIAS                              (-3) // Needs modification for EVERY single source

//--------------------------------------------------
// VGA YPBPR Auto Color Method Option
//--------------------------------------------------
#define _YPBPR_AUTO_METHOD                                      _YPBPR_AUTO_BY_SOURCE

#define _AUTO_PB_GAIN_BIAS                                      (5)
#define _AUTO_PR_GAIN_BIAS                                      (5)
#define _AUTO_Y_GAIN_BIAS                                       (0)
#define _AUTO_PB_OFFSET_BIAS                                    (-8)
#define _AUTO_PR_OFFSET_BIAS                                    (-8)
#define _AUTO_Y_OFFSET_BIAS                                     (-16)

//--------------------------------------------------
// VGA Digital Filter Option
//--------------------------------------------------
#define _DIG_FILTER_NSMEAR_ENABLE                               _ENABLE
#define _DIG_FILTER_PSMEAR_ENABLE                               _ENABLE
#define _DIG_FILTER_NRING_ENABLE                                _ENABLE
#define _DIG_FILTER_PRING_ENABLE                                _ENABLE
#define _DIG_FILTER_EXTENSION_ENABLE                            _ENABLE
#define _DIG_FILTER_ENHANCE_PHASE_ENABLE                        _ENABLE


////////////////
// DVI & HDMI //
////////////////

//--------------------------------------------------
// DVI & HDMI Option
//--------------------------------------------------
#define _DVI_DE_ONLY_SUPPORT                                    _OFF
#define _HDMI_FROM_DVI_CONNECT                                  _ON
#define _HDMI_FREESYNC_SUPPORT                                  _OFF
#define _HDMI_HDR10_SUPPORT                                     _OFF
#define _HDMI_FREESYNC_II_SUPPORT                               _OFF
#define _TMDS_HDCP_2_2_SUPPORT                                  _OFF

//--------------------------------------------------
// HDMI CTS Option
//--------------------------------------------------
#define _TMDS_HDCP_FEATURE                                      _HDCP_FEATURE_BY_INPUT
#define _TMDS_Z0_POWER_SAVING_OPTION                            _ALL_CHANNEL_CONNECTED_FOR_CTS


////////
// DP //
////////

//-------------------------------------------------
// DP Capability Option
//-------------------------------------------------
#define _DP_MST_SUPPORT                                         _OFF
#define _DP_TX_SUPPORT                                          _OFF
#define _DP_FREESYNC_SUPPORT                                    _OFF
#define _DP_FREESYNC_II_SUPPORT                                 _OFF
#define _DP_HDR10_SUPPORT                                       _OFF
#define _DP_HDCP_2_2_SUPPORT                                    _OFF

#if((_AWTO_HDCP == _OFF) && ((_TMDS_HDCP_2_2_SUPPORT == _ON) || (_DP_HDCP_2_2_SUPPORT == _ON)))
#error "HDCP 2.2 needs _AWTO_HDCP _ON (#44)"
#endif


/////////
// MHL //
/////////

//--------------------------------------------------
// MHL2.x Option
//--------------------------------------------------
#define _MHL_CBUS_CTS_MODE                                      _OFF
#define _MHL2_UCP_SUPPORT                                       _OFF
#define _MHL2_AUD_CHANNEL                                       _MHL_AUD_2CH
#define _MHL2_ADOPTER_ID                                        0x0000
#define _MHL2_DEVICE_ID                                         0x0000
#define _MHL2_PP_MODE_SUPPORT                                   _OFF


///////////
// Audio //
///////////

//-------------------------------------------------
// Audio Option
//-------------------------------------------------
#define _AUDIO_SUPPORT                                          _ON  // digital HDMI/DP audio -> embedded DAC (docs/audio.md, #93); _AWTO_AUDIO_TEST adds the sine

//-------------------------------------------------
// Audio DAC Option
//-------------------------------------------------
#define _EMBEDDED_DAC_SUPPORT                                   _ON
#define _DAC_SPEAKER_OUTPUT_SWAP                                _OFF // SDK default; _ON writes 06E0 = 0x50 = both aout from DAC_R (docs/audio.md)

// awto: DAC output fixed, set once at DAC start: aout 116/117 -> speaker amp (unit 3 ear test 2026-11-13 [hw]: hpout alone
// silent); hpout unused; no jack switching, so no per-pass output check (#94)
#define _DAC_HP_OUTPUT_SUPPORT                                  _OFF
#define _DAC_OUTPUT_SWITCH_SUPPORT                              _OFF
#define AWTO_AUDIO_OUT_DEFAULT                                  _AUDIO_DAC_OUTPUT_SPEAKER
#define AWTO_SYNC_EV_AUDIO                                      0xE5    // speaker amp pins: arg AWTO_AUDIO_EV_*, value 0
#define AWTO_SYNC_EV_DEMO                                       0xE6    // test cmd 0x3A demo log: 01..03 'line N test ...' short / medium / long
#define AWTO_SYNC_EV_CARD                                       0xED    // pop-up card opened / timed out (#266): arg = AWTO_CT_* text id of the card, 0x80 | AWTO_CARD_SUP_* = not opened (value = message)
#define AWTO_CARD_SUP_SEL                                       0x01    // the input selector is open and keeps the screen
#define AWTO_CARD_SUP_CON                                       0x02    // the open console keeps the screen
#define AWTO_CARD_CLOSE_TIMEOUT                                 0x7F    // ED arg: a card closed by its on-screen timer (value = ms up)
#define AWTO_CARD_ROW_CUT                                       0x7E    // ED arg: an OSD text row wider than its box (value = cells over, incl. the frame cell)
#define AWTO_CARD_MAPB_OPEN                                     0x7D    // ED arg: the card opened in map B beside the console (value = message)
#define AWTO_CARD_MAPB_TIMEOUT                                  0x7C    // ED arg: the map B card's on-screen timer ran out (value = ms up)
#define AWTO_CARD_MAPB_GONE                                     0x7B    // ED arg: the map B card went with the console / another screen (value = ms up)
extern void AwtoCardTimeout(void);
extern __xdata unsigned char g_ucAwtoCardUp;
#define AWTO_SYNC_EV_FRZ                                        0xEC    // #255 picture freeze (_AWTO_FREEZE build): arg AWTO_FRZ_EV_*
#define AWTO_FRZ_EV_ON                                          0x01    // test cmd AWTO_TC_FREEZE_ON: capture frozen
#define AWTO_FRZ_EV_OFF                                         0x02    // test cmd AWTO_TC_FREEZE_OFF: capture running again
#define AWTO_FRZ_EV_KEY_RELEASE                                 0x03    // MENU key released the freeze
#define AWTO_FRZ_EV_KEY_IGNORED                                 0x04    // other key dropped while frozen (value = key id)
#define AWTO_TC_FREEZE_ON                                       0xFE    // test cmd: freeze the picture (_FREEZE_SUPPORT builds only; first in the chain, 0xC0.. is the probe range)
#define AWTO_TC_FREEZE_OFF                                      0xFF    // test cmd: release it
#define AWTO_SYNC_EV_CEC                                        0xEB    // CEC (docs/cec.md): arg = flags | len << 3 | kind, value = header << 24 | opcode << 16 | operand 1 << 8 | operand 2
#define AWTO_CEC_K_RX                                           0       // frame received (header low nibble = destination, flag DEST_UNKNOWN: the block does not tell)
#define AWTO_CEC_K_TX                                           1       // reply queued
#define AWTO_CEC_K_TXRES                                        2       // result of the last reply: value = EnumCecTxEvent
#define AWTO_CEC_K_STATE                                        3       // block initialised / switched: value = cec_en
#define AWTO_CEC_K_HOOK                                         4       // cec_ctl on, message would act: value = CEC_HOOK_* (no action yet)
#define AWTO_CEC_K_DROP                                         5       // frame needs a reply while the last one is not sent: no reply (the initiator asks again)
#define AWTO_CEC_K_MASK                                         0x07
#define AWTO_CEC_LEN_SHIFT                                      3
#define AWTO_CEC_F_DEST_UNKNOWN                                 0x80
#define AWTO_AUDIO_EV_AMP_ON                                    1       // unmute: P7.4 = 1, then P7.3 AMP_MUTE = 0
#define AWTO_AUDIO_EV_AMP_OFF                                   2       // mute: P7.3 AMP_MUTE = 1, then P7.4 = 0
#define AWTO_AUDIO_EV_DVC_SLOW                                  7       // tone gate closed before the DVC ramp to 0 finished: value = DVC gain read
#define AWTO_AUDIO_EV_DVC_TIME                                  8       // first ramp to 0 this boot: value = us to DVC_GAIN_DONE (poll count x period, #430)
#define AWTO_AUDIO_EV_AMP_TEST                                  4       // unmute while an ear-test step is held: its pins; value = step
#define AWTO_AUDIO_EV_CLICK                                     0x50    // key click played
#define AWTO_AUDIO_EV_CLICK_BUSY                                0x51    // key click skipped: another sound
#define AWTO_KEY_CLICK_SC                                       40      // key click pitch: audio PLL S code 40 = 48 kHz / 40 = 1200 Hz (docs/keys.md)
#define AWTO_KEY_CLICK_MS                                       30      // key click audible length (Dan 2026-11-18, #229)
extern void AwtoAudioAmpBoot(void);                             // fw/audio/audio.c: the one owner of P7.3 AMP_MUTE / P7.4
extern void AwtoAudioAmp(bit bMute);
extern __xdata BYTE g_ucAwtoAudioTestN;          // fw/audio/audio.c: ear-test step held (PCB_AMP_MUTE guard)
extern void AwtoAudioAmpEnable(void);                            // P7.4 on, P7.3 stays muted (tone start)
#define AWTO_AUDIO_TEST_VCP                                     0x63    // VCP code: ear-test steps (+ the internal sine in -D _AWTO_AUDIO_TEST test builds)
#define AWTO_AUDIO_TEST_STEPS                                   6       // ear-test steps (fw/audio/audio.c), VCP 0x63 (dev.py sound-test)
#define AWTO_AUDIO_TEST_START                                   0x10    // VCP 0x63 value + n (1..6): step n set up; E5 arg = value
#define AWTO_AUDIO_TEST_DONE                                    0x30    // + n: step n end: amp on, unmuted, user volume
#define AWTO_AUDIO_TEST_HZ                                      0x40    // E5 arg + n: "audio test n: <Hz> Hz" (VCP 0x63 = 0x8000 | Hz)
#define AWTO_AUDIO_TEST_HZ_FLAG                                 0x80    // VCP 0x63 value high byte bit 7: tone frequency announce
extern void AwtoAudioTestStep(unsigned char ucHi, unsigned char ucLo);
extern unsigned int AwtoAudioTestGain(void);                    // ear-test step gain, 0 = none (AwtoAudioGain)
// DVC gain (14 bit linear, 0x3FFF = 0 dB): volume curve ends + ear-test levels (#94)
#define AWTO_AUDIO_GAIN_DAHUA_50                                0x098C  // -16.5 dB: Dahua fw DVC gain at its default volume 50 (sim trace) [fw]
#define AWTO_AUDIO_GAIN_M6DB                                    0x1FFF  // -6 dB
#define AWTO_AUDIO_GAIN_M3DB                                    0x2D4E  // -3 dB
#define AWTO_AUDIO_GAIN_0DB                                     0x3FFF  // 0 dB, DVC maximum
#define AWTO_AUDIO_GAIN_MAX                                     AWTO_AUDIO_GAIN_M6DB    // volume 100 %: default cap until the ear test picks a cleaner one

//-------------------------------------------------
// Audio Line In Option
//-------------------------------------------------
#define _LINE_IN_SUPPORT                                        _OFF

#define _LINE_IN_DAC_AOUT_GAIN_DB                               _AUDIO_DAC_OUTPUT_GAIN_0_DB // 0dB, 1.5dB for each step, Max Gain: 'b111(10.5dB)
#define _LINE_IN_DAC_HPOUT_GAIN_DB                              _AUDIO_DAC_OUTPUT_GAIN_0_DB // 0dB, 1.5dB for each step, Max Gain: 'b111(10.5dB)
#define _LINE_IN_BOOST_GAIN_DB                                  0x17                        // 0dB, 1.5dB for each step, Max Gain: 0x3F(30dB)
#define _LINE_IN_VOLUME_MAX                                     0x3FFF                      // MAX: 0x3FFF
#define _LINE_IN_VOLUME_MIN                                     0x0000

//-------------------------------------------------
// Audio Digital Option
//-------------------------------------------------
#define _DIGITAL_DAC_AOUT_GAIN_DB                               _AUDIO_DAC_OUTPUT_GAIN_0_DB // 0dB, 1.5dB for each step, Max Gain: 'b111(10.5dB)
#define _DIGITAL_DAC_HPOUT_GAIN_DB                              _AUDIO_DAC_OUTPUT_GAIN_0_DB // 0dB, 1.5dB for each step, Max Gain: 'b111(10.5dB)
#define _DIGITAL_VOLUME_MAX                                     0x3FFF                      // MAX: 0x3FFF
#define _DIGITAL_VOLUME_MIN                                     0x0000

//-------------------------------------------------
// Audio PS Option
//-------------------------------------------------
#define _SLEEP_AUDIO_SUPPORT                                    _OFF

#define _PS_AUDIO_INPUT                                         _PS_AUDIO_LINE_IN


///////////////////
// Misc Function //
///////////////////

//-------------------------------------------------
// Instant Timer Events Option
//-------------------------------------------------
#define _INSTANT_TIMER_EVENT_0                                  _OFF    // awto #144: Timer0 only faded the boot logo in
#define _INSTANT_TIMER_EVENT_1                                  _OFF

//--------------------------------------------------
// IRDA Option
//--------------------------------------------------
#define _IR_SUPPORT                                             _IR_OFF

#endif // End of #if(_PROJECT == _RL6410_PROJECT)

