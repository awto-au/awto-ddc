/* Flash-in-video (awto-ddc#403; format: docs/video-flash-design.md 3a). ONE text for three builds: the firmware main part (below), the host model
 * tests (gcc, VF_HOST, tests/video_flash_model.c) and the cycle probe (tests/video_flash_cyc.c); VF_HOST builds get the decoder only.
 * Firmware: pre-validate, reports, flash mode, SDK scratch path. Record reads and the write phase go to a writer copy (vf_engine.inc, A bank 14 /
 * B bank 13) through its entry, only after its bytes check out against this build (VfCopyCheck). */
#ifdef __SDCC
#define XD __xdata
#define CD __code
#define DL __data                  /* locals: the firmware build moves them to the DATA overlay (sdcc_overlay.py); explicit here so a standalone build matches */
typedef unsigned char u8;
typedef unsigned int u16;
typedef unsigned long u32;
#else
#include <stdint.h>
#define XD
#define CD
#define DL
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#endif

#ifdef VF_HOST
#include "video_flash_dec.inc"
#else
#include "UserCommonInclude.h"
#include "ScalerCommonFunctionInclude.h"                // MCU_FF6x / FF7x, g_ucFlashType
#include "video_flash.h"
#include "video_flash_crctab.inc"
#define VF_CRC_STEP(c, by) do { u8 DL x_ = (u8)((c)[3] ^ (by)); (c)[3] = (c)[2] ^ vf_t3[x_]; (c)[2] = (c)[1] ^ vf_t2[x_]; \
                                (c)[1] = (c)[0] ^ vf_t1[x_]; (c)[0] = vf_t0[x_]; } while (0)        // = video_flash_dec.inc
/* Host: freeze the capture, send the test cmd; result = g_stAwtoVf (map symbol) + one sync-log line per outcome (fw/awto/sync.tsv, id AWTO_SYNC_EV_VFLASH).
 * Port B only (#405). Pre-validate: a few records per main pass (EA stays 1). Q2 (#403): 8 reads per burst, 8 attempts per record, then the next copy. */
#define VF_R_CAP_M1_DDR_CTRL1   0x0527                  // regdb CAP_M1_DDR_CTRL1 [2] freeze (ScalerFRCDisplayFreeze)
#define VF_R_CAP_M2_DDR_CTRL1   0x4527                  // regdb CAP_M2_DDR_CTRL1 [2]
#define VF_CAP_FREEZE           0x04
#define VF_PAGE_B               256
#define VF_RECORDS_PER_PASS     4                       // 4 x (1.3 ms decode + 1.3 ms read) = ~10 ms per main pass, under the 50 ms health gap limit (tests/video_flash_sim)
#define VF_FM_PASS_MS           30                      // flash mode (handlers held): records until 30 ms of the pass, under the same 50 ms gap limit
#define VF_COPIES               7
#define VF_NO_COPY              0xFF
#define VF_PAGES_PER_4K         16
#define VF_BLANK                0xFF
#define VF_FORMAT               2                       // 16k + 8 levels, pre-swapped bursts, Fletcher-16 records (design 3a)
#define VF_H_FORMAT             0                       // header blob offsets (docs/video-flash-design.md 3a)
#define VF_H_COPIES             1
#define VF_H_NSEC               10
#define VF_H_PAGES              12
#define VF_H_LEN                14
#define VF_H_FIXED              16
#define VF_H_ENTRY              7
#define VF_E_MASK               1
#define VF_E_CRC                3
#define VF_CRC_INIT             0xFF
#define VF_CRC_BYTES            4
#define VF_BC_OFF               0                       // boot copy check g_ucAwtoVfBc (#466): phase | copy B bit | seq held bit
#define VF_BC_DESC              1
#define VF_BC_COMMON            2
#define VF_BC_REST              3
#define VF_BC_PHASE             0x0F
#define VF_BC_COPY_B            0x10
#define VF_BC_SEQ               0x80                    // a run's result waits for the check: ucSeq = record seq + 1 at its end
#define VF_BC_D                 g_aucAwtoVfBcD          // the descriptor being checked (boot and run checks, one at a time)
#define VF_BC_BANK(c)           ((u32)(((c) == VFW_COPY_A) ? VFW_A_BANK : VFW_B_BANK) << VF_BANK_SHIFT)
#define VF_BC_CHUNK             512                     // flash bytes per main pass: the pass stays under AWTO_PSTG_NOTE_MS (#466)
#define VF_BC_ALL               0xFFFF                  // VfBcRun budget: to the end (a run's own check)
#define VF_PAGE_BLANK_FILL      VF_BLANK

enum { VF_S_IDLE, VF_S_ORIENT, VF_S_HDR, VF_S_ENTRY, VF_S_PAGE, VF_S_DONE, VF_S_ERASE, VF_S_PROG, VF_S_VERIFY, VF_S_ENGINE, VF_S_ARM };
enum { VF_ST_IDLE, VF_ST_RUN, VF_ST_OK, VF_ST_FAIL };
#define VF_EV_HEADER            1                       // sync lines: arg
#define VF_EV_PAGES_OK          2
#define VF_EV_ALT               3
#define VF_EV_LOST              4
#define VF_EV_VERIFIED          5
#define VF_EV_MISMATCH          6
#define VF_EV_TOOK              7
#define VF_EV_REFUSED           8
#define VF_EV_BURST_RETRY       9
#define VF_EV_GUARD             10                      // write phase (stage 4)
#define VF_EV_ERASED            11
#define VF_EV_PROGRAMMED        12
#define VF_EV_PAGE_BAD          13
#define VF_EV_WR_VERIFIED       14
#define VF_EV_WR_DIFFERS        15
#define VF_EV_WR_TOOK           16
#define VF_EV_WR_STOPPED        17
#define VF_EV_WIP_TIMEOUT       18
#define VF_EV_FM_ON             0x15                    // flash mode (0x13 key / 0x14 held: RL6449_Project.h AWTO_VF_EV_FM_*)
#define VF_EV_FM_OFF            0x16
#define VF_EV_LED_OK            0x17
#define VF_EV_LED_ERR           0x18
#define VF_EV_LED_BACK          0x19
#define VF_EV_WDT               0x1A
#define VF_EV_FM_PORT           0x1B
#define VF_EV_COPIES            0x1C                    // dual writer: copies that check out; the result of a run that ended in a reset
#define VF_EV_RES_OK            0x1D
#define VF_EV_RES_SECS          0x1E
#define VF_EV_RES_FAIL          0x1F
#define VF_EV_ERASED_N          0x20                    // image run: sectors erased (BA 0B = the scratch sector's old bytes)
#define VF_EV_ARM               0x21                    // armed run (test cmd AWTO_TC_VFARM): run code, mode up, frame frozen, SDK mode back
#define VF_EV_ARM_MODE          0x22
#define VF_EV_ARM_FRAME         0x23
#define VF_EV_ARM_BACK          0x24
#define VF_EV_RES_BAD           0x25                    // a run record (known version) whose check byte fails: cleared, logged
#define VF_EV_ARM_BAD           0x26                    // armed run at VF_ARM_LIMIT_MS: what the last ladder probe saw (VF_W_ORIENT / VF_W_RANGE)
#define VF_EV_MIXED             0x27                    // boot: a writer bank is not this build's (value = the bank)
#define VF_PORTS                3                       // g_pucAwtoPortSt: D1..D3
#define VF_PORT_SHIFT           8
/* Flash mode run limit: datasheet worst case of one scratch-sector run on the SDK path (MX25L8006E Table: tW 40 ms, tSE 200 ms, tBP 50 us):
 * pre-pass 17 records x 4.4 ms + erase (2 WRSR + SE) 280 ms + 16 pages x (record 4.4 ms + 4 WRSR 160 ms + 256 x tBP 12.8 ms) = ~3.2 s; x 1.25.
 * AwtoMs does not count the halts (Timer2 ISR blocked), so the limit is an upper bound; expiry stops the run (why VF_W_TIME), logged. */
#define VF_RUN_LIMIT_MS         4000
#define VF_REC_LIMIT_MS         10                      // image mode: + per page record, 1.25 x 8.1 ms measured pre-pass rate on unit 3 (design section 13)
#define VF_LED_HOLD_MS          2000                    // result (on / slow blink) shown this long after the run, then the system state's LED
#define VF_LED_SLOW_MS          500                     // error: LED toggles every 500 ms (1 Hz slow blink, Dan 2026-12-02)
#define VF_4K_SHIFT             12
#define VF_BANK_SHIFT           16
#define VF_PAGE_SHIFT           8
#define VF_OP_RDSR              0x05                    // MX25L8006E RDSR op code (datasheet command table)
#define VF_SR_WIP               0x01                    // MX25L8006E status register: write in progress
#define VF_SR_PROT_MASK         0x9C                    // SRWD | BP2..0
#define VF_SR_OPEN              0x00                    // block protect off (Dan 2026-12-02): the address guards are the protection
#define VF_WIP_LIMIT_MS         250                     // tSE max 200 ms (MX25L8006E datasheet) x 1.25: WIP poll after the erase halt; expiry logged, write stopped
#define VF_NO_SECTOR            0xFFFF
enum { VF_MODE_CHECK, VF_MODE_SDK, VF_MODE_IMAGE, VF_MODE_ENGINE };       // s_ucVfWr: 0x12 check, 0x13 scratch SDK path, image, scratch engine
/* AwtoVfWriteStart(test cmd - AWTO_TC_VFWRITE + 1): 1 SDK path, 2 image A, 3 scratch A, 4 image B, 5 scratch B */
#define VF_WS_SDK               1
#define VF_WS_LAST              5
/* armed run: test cmd -> frame in DDR within the mode switch (SELECT_LIMIT_S 2.5 s, scripts/mem_mode.py) + 1.25 x the host's draw -> DDR
 * budget (LAND_S 0.25 s, video_flash_check.py); expiry = why VF_W_NOFRAME, SDK memory mode back, nothing written */
#define VF_ARM_LIMIT_MS         2800
/* one ladder probe per input frame (60 Hz: 16.7 ms, minus 10 %): a new frame cannot land sooner; a ladder that never matches
 * (limited-range YCbCr from amdgpu HDMI, #435) costs ~170 probes up to VF_ARM_LIMIT_MS, not one per main pass */
#define VF_ARM_PROBE_MS         15
#define VF_ARM_CODES            5                       // ucGo arm codes (video_flash.h VFW_GO_ARM_*)
static const u8 CD tcVfArmMode[VF_ARM_CODES] = {2, 4, 3, 5, VF_WS_SDK};      // arm code -> AwtoVfWriteStart mode

__xdata StAwtoVf g_stAwtoVf;
__xdata StAwtoVfw g_stAwtoVfw;
__xdata __at(AWTO_VFRES_ADDR) StAwtoVfRes g_stAwtoVfRes;    // no-init (above the linker pool): a run's result over its own reset
/* this build's copy CRC32s (VFW_D_CRC of A, B), patched by fw_build (scripts/vf_writer.py): a copy whose bytes differ is never called */
const u8 CD tcAwtoVfCrc[2][VF_CRC_BYTES] = {{0, 0, 0, 0}, {0, 0, 0, 0}};
static u32 XD s_ulVfT0;
static u16 XD s_usVfSec;                                // sector being checked
static u16 XD s_usVfRec;                                // next page record index (header records first)
static u16 XD s_usVfHdrLen;
static u16 XD s_usVfNsec;
static u16 XD s_usVfPages;
static u8 XD s_ucVfHdrRec;                              // header records
static u8 XD s_ucVfState;
static u8 XD s_ucVfPage;
static u16 XD s_usVfMask;
static u8 XD s_aucVfCrc[4];                             // running CRC32 (sector, header or copy check)
static u8 XD s_aucVfEnt[VF_H_ENTRY];
static u8 XD s_aucVfGot[4];
static u8 XD s_ucVfBroken;                              // a record of this sector was lost
static u8 XD s_ucVfCur;                                 // header record held in the page buffer (entry reads)
static u8 XD s_ucVfWr;                                  // VF_MODE_*: what a clean pre-validate leads to
static u8 XD s_ucVfCopy;                                // VFW_COPY_* of this run
static u32 XD s_ulVfLimit;                              // flash-mode limit for the pre-pass (ms); the engine call itself is bounded per op
static u8 XD s_ucVfWrPhase;                             // 1 = pre-validate done, write phase running
static u16 XD s_usVfRecBase;                            // first page record of the (one) sector
static u32 XD s_ulVfWrT0;
static u8 XD s_ucVfLed;                                 // 0 none, else the result hold after a write run (VF_EV_LED_OK / ERR)
static u16 XD s_usVfLedT0;
static u8 XD s_ucVfBooted;                              // first poll: copy check + the result of a run that ended in a reset
static u8 XD s_ucVfVerify;                              // write run with the full pre-pass (VFW_GO_VERIFY); default: header + guard only
static u8 XD s_ucVfArmGo;                               // armed run: ucGo as the host wrote it (arm code, verify)
static u8 XD s_ucVfArmed;                               // 1 = this run was armed: its end puts the SDK memory mode back (unless it reset)
static u8 XD s_ucVfArmStep;                             // 0 = flash-frame request to make (ACTIVE), 1 = waiting for its set-up, 2 = for the frame's ladder
static u8 XD s_ucVfArmNew;                              // AwtoMemFlashReq: 1 = set-up requested (wait for g_ucAwtoMemSetN to move), 2 = forced already
static u8 XD s_ucVfArmN0;
static u8 XD s_ucVfArmBad;                              // VF_W_* of the last failed ladder probe (VF_W_OK = none), logged at the limit
static u16 XD s_usVfArmProbe;                           // AwtoMs of the last ladder probe
__xdata BYTE g_ucAwtoFlashMode;                         // RL6449_Project.h: flash mode
static u8 XD s_aucVfPort[VF_PORTS];                     // port status (cable / clock / link / DDC / AUX) at flash mode entry: changes are logged, not acted on
__xdata BYTE g_ucAwtoFlashIgn;
extern BYTE ScalerFlashReadSR(BYTE ucOpCode);           // SDK ScalerCommonNVRam.c: RDSR common instruction

#pragma place group(vf_main)
static void VfFlashAt(u32 ulA)                          // FF7B data port at ulA, auto-increment (ScalerFlashRead)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) |= (AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_ADDR_AUTO_INC | AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_0) = (u8)(ulA >> VF_BANK_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_1) = (u8)(ulA >> VF_PAGE_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_2) = (u8)ulA;
}

#pragma place group(vf_main)
static void VfFlashOff(void)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) &= (u8)~AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN;
}

#pragma place group(vf_main)
static void VfCrcRead(u32 ulA, u16 usN)                 // CRC32 state s_aucVfCrc over usN flash bytes from ulA (FF7B port)
{
    u16 XD i;
    u8 XD b;

    VfFlashAt(ulA);
    for(i = 0; i < usN; i++)
    {
        b = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
        VF_CRC_STEP(s_aucVfCrc, b);
    }
    VfFlashOff();
}

#pragma place group(vf_main)
static u16 VfCopyDesc(u8 ucCopy)                        // descriptor into VF_BC_D; 0 = not this copy's, else its length (CRC32 state seeded)
{
    u16 XD n;
    u8 XD i;

    VfFlashAt(VF_BC_BANK(ucCopy) + VFW_BASE);
    for(i = 0; i < VFW_DESC_B; i++)
    {
        VF_BC_D[i] = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
    }
    VfFlashOff();
    n = ((u16)VF_BC_D[VFW_D_LEN] << 8) | VF_BC_D[VFW_D_LEN + 1];
    if((VF_BC_D[VFW_D_MAGIC] != VFW_MAGIC0) || (VF_BC_D[VFW_D_MAGIC + 1] != VFW_MAGIC1) || (VF_BC_D[VFW_D_MAGIC + 2] != VFW_MAGIC2) ||
       (VF_BC_D[VFW_D_MAGIC + 3] != VFW_MAGIC3) || (VF_BC_D[VFW_D_COPY] != ucCopy) || (VF_BC_D[VFW_D_BANK] != (u8)(VF_BC_BANK(ucCopy) >> VF_BANK_SHIFT)) ||
       (n <= VFW_DESC_B) || (n > VFW_ZONE))
    {
        return 0;
    }
    for(i = 0; i < VF_CRC_BYTES; i++)
    {
        s_aucVfCrc[i] = VF_CRC_INIT;
    }
    return n;
}

#pragma place group(vf_main)
static void VfCopyDescCrc(void)                         // the descriptor's bytes before its CRC field, between the common part and the rest
{
    u8 XD i;

    for(i = 0; i < VFW_D_CRC; i++)
    {
        VF_CRC_STEP(s_aucVfCrc, VF_BC_D[i]);
    }
}

#pragma place group(vf_main)
static u8 VfCopyCrcOk(u8 ucCopy)                        // 1 = CRC32 matches the descriptor and this build's (tcAwtoVfCrc)
{
    u8 XD i;

    for(i = 0; i < VF_CRC_BYTES; i++)
    {
        if(((u8)~s_aucVfCrc[i] != VF_BC_D[VFW_D_CRC + i]) || (VF_BC_D[VFW_D_CRC + i] != tcAwtoVfCrc[ucCopy][i]))
        {
            return 0;
        }
    }
    return 1;
}

static void VfBcRun(u16 usBudget);

#pragma place group(vf_main)
static u8 VfCopyCheck(u8 ucCopy)                        // 1 = the copy's descriptor + bytes + its bank's common copy are this build's (CRC32 = tcAwtoVfCrc)
{
    u16 XD n;

    VfBcRun(VF_BC_ALL);                                 // a boot check still running ends first: it shares the CRC32 state and descriptor
    n = VfCopyDesc(ucCopy);
    if(n == 0)
    {
        return 0;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_POLL);
    VfCrcRead(VF_BC_BANK(ucCopy), VFW_BASE);
    VfCopyDescCrc();
    VfCrcRead(VF_BC_BANK(ucCopy) + VFW_BASE + VFW_DESC_B, n - VFW_DESC_B);
    return VfCopyCrcOk(ucCopy);
}

#pragma place group(vf_main)
static void VfCopies(void)                              // ucAOk / ucBOk, before every dispatch
{
    g_stAwtoVf.ucAOk = VfCopyCheck(VFW_COPY_A);
    g_stAwtoVf.ucBOk = VfCopyCheck(VFW_COPY_B);
}

// #466 boot copy check: the same CRC32 as VfCopyCheck, VF_BC_CHUNK flash bytes per main pass (not one long first pass)
#pragma place group(vf_main)
static void VfBcStep(void)                              // phase end: descriptor -> common part -> rest -> result, A then B
{
    u8 XD ucCopy = ((g_ucAwtoVfBc & VF_BC_COPY_B) != 0) ? VFW_COPY_B : VFW_COPY_A;
    u8 XD ucOk = 0;

    if((g_ucAwtoVfBc & VF_BC_PHASE) == VF_BC_DESC)
    {
        g_usAwtoVfBcN = VfCopyDesc(ucCopy);
        if(g_usAwtoVfBcN != 0)
        {
            g_ulAwtoVfBcA = VF_BC_BANK(ucCopy);
            g_usAwtoVfBcN = VFW_BASE;
            g_ucAwtoVfBc += VF_BC_COMMON - VF_BC_DESC;
            return;
        }
    }
    else if((g_ucAwtoVfBc & VF_BC_PHASE) == VF_BC_COMMON)
    {
        VfCopyDescCrc();
        g_ulAwtoVfBcA = VF_BC_BANK(ucCopy) + VFW_BASE + VFW_DESC_B;
        g_usAwtoVfBcN = (((u16)VF_BC_D[VFW_D_LEN] << 8) | VF_BC_D[VFW_D_LEN + 1]) - VFW_DESC_B;
        g_ucAwtoVfBc += VF_BC_REST - VF_BC_COMMON;
        return;
    }
    else
    {
        ucOk = VfCopyCrcOk(ucCopy);
    }
    if(ucCopy == VFW_COPY_A)
    {
        g_stAwtoVf.ucAOk = ucOk;
        g_ucAwtoVfBc = (g_ucAwtoVfBc & VF_BC_SEQ) | VF_BC_COPY_B | VF_BC_DESC;
        return;
    }
    g_stAwtoVf.ucBOk = ucOk;
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_COPIES, g_stAwtoVf.ucAOk | (g_stAwtoVf.ucBOk << 1));
    if((g_stAwtoVf.ucAOk == 0) || (g_stAwtoVf.ucBOk == 0))    // a writer bank from another build = an unfinished install (#437)
    {
        g_ucAwtoMixedBank = (g_stAwtoVf.ucAOk == 0) ? VFW_A_BANK : VFW_B_BANK;
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_MIXED, g_ucAwtoMixedBank);
    }
    if((g_ucAwtoVfBc & VF_BC_SEQ) != 0)
    {
        g_stAwtoVf.ucSeq = g_stAwtoVfRes.ucSeq + 1;     // the host reads ucAOk / ucBOk with the result: the new seq only once they are set
    }
    g_ucAwtoVfBc = VF_BC_OFF;
}

#pragma place group(vf_main)
static void VfBcRun(u16 usBudget)                       // boot copy check: up to usBudget flash bytes (VF_BC_ALL: to the end)
{
    u16 XD k;

    while(g_ucAwtoVfBc != VF_BC_OFF)
    {
        if(g_usAwtoVfBcN == 0)
        {
            VfBcStep();
            continue;
        }
        if(usBudget == 0)
        {
            return;
        }
        k = (g_usAwtoVfBcN < usBudget) ? g_usAwtoVfBcN : usBudget;
        if(usBudget == VF_BC_ALL)
        {
            AWTO_WDT_FEED(AWTO_WDT_S_POLL);
        }
        else
        {
            usBudget -= k;
        }
        VfCrcRead(g_ulAwtoVfBcA, k);
        g_ulAwtoVfBcA += k;
        g_usAwtoVfBcN -= k;
    }
}

#pragma place group(vf_main)
static u8 VfCall(u8 ucOp)                               // the run's copy (checked at the start of the run)
{
    if(s_ucVfCopy == VFW_COPY_A)
    {
        return AwtoVfw_A(ucOp);
    }
    return AwtoVfw_B(ucOp);
}

#pragma place group(vf_main)
static u8 VfRec(u16 usK, u8 ucSync, u16 usTag)          // record k through the copy; 1 = ok (payload in g_aucAwtoVfPage)
{
    g_stAwtoVfw.usK = usK;
    g_stAwtoVfw.ucSync = ucSync;
    g_stAwtoVfw.usTag = usTag;
    return VfCall(VFW_OP_RECORD);
}

#pragma place group(vf_main)
static void VfCrcPage(const u8 XD *p, u8 ucFill)        // sector CRC32 over a page: the record payload, or 256 x 0xFF for a blank page
{
    u16 XD i;
    u8 XD b;

    for(i = 0; i < VF_PAGE_B; i++)
    {
        b = (p != 0) ? p[i] : ucFill;
        VF_CRC_STEP(s_aucVfCrc, b);
    }
}

#pragma place group(vf_main)
static void VfuLed(u8 ucOn)                             // power LED pin directly (flash mode owns it)
{
    AWTO_LED_PIN(ucOn);
}

#pragma place group(vf_main)
static void VfPreReport(void)                           // pre-validate outcome lines
{
    if(g_stAwtoVf.ucWhy == VF_W_OK)
    {
        if(g_stAwtoVf.usLost != 0)
        {
            g_stAwtoVf.ucWhy = VF_W_LOST;
        }
        else if((g_stAwtoVf.usSecBad != 0) || ((s_ucVfWr == VF_MODE_CHECK) && (g_stAwtoVf.usSecOk != s_usVfNsec)))
        {
            g_stAwtoVf.ucWhy = VF_W_SECTOR;
        }
    }
    if((g_stAwtoVf.ucWhy == VF_W_HEADER) || (g_stAwtoVf.ucWhy == VF_W_NOT_FROZEN) || (g_stAwtoVf.ucWhy == VF_W_ORIENT) || (g_stAwtoVf.ucWhy == VF_W_NSEC) ||
       (g_stAwtoVf.ucWhy == VF_W_WDT) || (g_stAwtoVf.ucWhy == VF_W_COPY) || (g_stAwtoVf.ucWhy == VF_W_RANGE) || (g_stAwtoVf.ucWhy == VF_W_NOFRAME))
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_REFUSED, g_stAwtoVf.ucWhy);
    }
    else
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_HEADER, g_stAwtoVf.usSectors);
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_PAGES_OK, g_stAwtoVf.usPagesOk);
        if(s_ucVfWr == VF_MODE_CHECK)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_VERIFIED, g_stAwtoVf.usSecOk);
        }
        if(g_stAwtoVf.usAlt != 0)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ALT, g_stAwtoVf.usAlt);
        }
        if(g_stAwtoVf.usBurstRetry != 0)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_BURST_RETRY, g_stAwtoVf.usBurstRetry);
        }
        if(g_stAwtoVf.usLost != 0)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_LOST, g_stAwtoVf.usLost);
        }
        if(g_stAwtoVf.usSecBad != 0)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_MISMATCH, g_stAwtoVf.usSecBad);
        }
    }
    g_stAwtoVf.usMs = (WORD)(AwtoMs() - s_ulVfT0);
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_TOOK, g_stAwtoVf.usMs);
}

#pragma place group(vf_main)
static void VfWrReport(void)                            // write phase outcome lines
{
    g_stAwtoVf.usWrMs = (WORD)(AwtoMs() - s_ulVfWrT0);
    if(g_stAwtoVf.ucWhy == VF_W_GUARD)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_GUARD, g_stAwtoVf.usWrSector);
    }
    if((g_stAwtoVf.ucWrFlags & VF_WR_F_ERASED) != 0)
    {
        if(s_ucVfWr == VF_MODE_IMAGE)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ERASED_N, g_stAwtoVf.usWrSecDone);
        }
        else
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ERASED, g_stAwtoVf.usWrBefore);
        }
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_PROGRAMMED, g_stAwtoVf.usWrPages);
    }
    if(g_stAwtoVf.usWrBad != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_PAGE_BAD, g_stAwtoVf.usWrBad);
    }
    if((g_stAwtoVf.ucWrFlags & VF_WR_F_VERIFIED) != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WR_VERIFIED, g_stAwtoVf.ucWrSr);
    }
    else if(g_stAwtoVf.ucWhy == VF_W_VERIFY)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WR_DIFFERS, g_stAwtoVf.ucWrSr);
    }
    if(g_stAwtoVf.ucWhy != VF_W_OK)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WR_STOPPED, g_stAwtoVf.ucWhy);
    }
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WR_TOOK, g_stAwtoVf.usWrMs);
}

#pragma place group(vf_main)
static void VfFinish(void)                              // VF_S_DONE and every failure: a clean pre-validate of a write run starts the write phase
{
    if(s_ucVfWrPhase == 0)
    {
        VfPreReport();
        if((s_ucVfWr != VF_MODE_CHECK) && (g_stAwtoVf.ucWhy == VF_W_OK))
        {
            s_ucVfWrPhase = 1;
            s_ulVfWrT0 = AwtoMs();
            s_ucVfState = (s_ucVfWr == VF_MODE_SDK) ? VF_S_ERASE : VF_S_ENGINE;
            return;
        }
    }
    else
    {
        VfWrReport();
    }
    g_stAwtoVf.ucState = (g_stAwtoVf.ucWhy == VF_W_OK) ? VF_ST_OK : VF_ST_FAIL;
    if(g_ucAwtoFlashMode != 0)                          // every exit of a write run leaves flash mode here
    {
        g_ucAwtoFlashMode = 0;
        g_stAwtoVf.ucWrIgn = g_ucAwtoFlashIgn;
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_FM_OFF, g_ucAwtoFlashIgn);
        s_ucVfLed = (g_stAwtoVf.ucWhy == VF_W_OK) ? VF_EV_LED_OK : VF_EV_LED_ERR;
        s_usVfLedT0 = (u16)AwtoMs();
        VfuLed(1);                                      // ok: solid on; error: slow blink from on (AwtoVfPoll)
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, s_ucVfLed, 0);
    }
    if(s_ucVfArmed != 0)                                // after flash mode is off: the mode request must not be dropped
    {
        s_ucVfArmed = 0;
        AwtoMemFlashOff();
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ARM_BACK, 0);
    }
    s_ucVfState = VF_S_IDLE;
    s_ucVfWr = VF_MODE_CHECK;
    g_stAwtoVf.ucSeq++;
}

#pragma place group(vf_main)
static void VfFail(u8 ucWhy)
{
    g_stAwtoVf.ucWhy = ucWhy;
    VfFinish();
}

#pragma place group(vf_main)
void AwtoVfStart(void)                                  // test cmd AWTO_TC_VFLASH (or ucGo = 1); AwtoVfWriteStart sets s_ucVfWr / s_ucVfCopy first
{
    u8 XD *p = (u8 XD *)&g_stAwtoVf;
    u8 XD i;

    if(s_ucVfState != VF_S_IDLE)
    {
        g_stAwtoVf.ucGo = 0;
        return;                                         // one run at a time (a write run must not be restarted mid-way)
    }
    s_ucVfVerify = (u8)((g_stAwtoVf.ucGo & VFW_GO_VERIFY) != 0);
    g_stAwtoVf.ucGo = 0;
    for(i = 4; i < sizeof(g_stAwtoVf); i++)             // keep ucGo / ucSeq / ucState / ucWhy position: counters only
    {
        p[i] = 0;
    }
    g_stAwtoVf.ucWhy = VF_W_OK;
    g_stAwtoVf.ucState = VF_ST_RUN;
    g_stAwtoVf.usWrSector = VF_NO_SECTOR;
    s_ucVfWrPhase = 0;
    s_ulVfT0 = AwtoMs();
    s_usVfNsec = 0;
    VfCopies();
    if((s_ucVfWr == VF_MODE_CHECK) || (s_ucVfWr == VF_MODE_SDK))       // reads only: whichever copy checks out, A first
    {
        s_ucVfCopy = (g_stAwtoVf.ucAOk != 0) ? VFW_COPY_A : VFW_COPY_B;
    }
    g_stAwtoVf.ucWrCopy = s_ucVfCopy;
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_COPIES, g_stAwtoVf.ucAOk | (g_stAwtoVf.ucBOk << 1));
    if(((s_ucVfCopy == VFW_COPY_A) ? g_stAwtoVf.ucAOk : g_stAwtoVf.ucBOk) == 0)
    {
        VfFail(VF_W_COPY);                              // a stale or broken copy is never called (a run after half an install)
        return;
    }
    if(((AWTO_XB(VF_R_CAP_M1_DDR_CTRL1) & VF_CAP_FREEZE) == 0) || ((AWTO_XB(VF_R_CAP_M2_DDR_CTRL1) & VF_CAP_FREEZE) == 0))
    {
        VfFail(VF_W_NOT_FROZEN);                        // a live capture overwrites the frame while it is read
        return;
    }
    s_ucVfHdrRec = 0;
    s_ucVfState = VF_S_ORIENT;
}

#pragma place group(vf_main)
static void VfStepOrient(void)                          // ladder of copy 0 at DDR line 0 (plain) or line 1079 (flip) on port B (in the copy)
{
    u8 XD w = VfCall(VFW_OP_ORIENT);

    if(w != VF_W_OK)
    {
        VfFail(w);                                      // no ladder at either end (6), or a ladder off 16k + 8 (17: wrong range / dither)
        return;
    }
    s_ucVfState = VF_S_HDR;
}

#pragma place group(vf_main)
static void VfStepHdr(void)                             // header record k: parse (k = 0), stream the blob CRC32
{
    u8 XD k = s_ucVfHdrRec;
    u16 XD i;
    u16 XD g;
    u8 XD b;

    if(VfRec(k, VFW_SYNC_F, k) == 0)
    {
        VfFail(VF_W_HEADER);
        return;
    }
    if(k == 0)
    {
        s_usVfHdrLen = ((u16)g_aucAwtoVfPage[VF_H_LEN] << 8) | g_aucAwtoVfPage[VF_H_LEN + 1];
        s_usVfNsec = ((u16)g_aucAwtoVfPage[VF_H_NSEC] << 8) | g_aucAwtoVfPage[VF_H_NSEC + 1];
        s_usVfPages = ((u16)g_aucAwtoVfPage[VF_H_PAGES] << 8) | g_aucAwtoVfPage[VF_H_PAGES + 1];
        if((g_aucAwtoVfPage[VF_H_FORMAT] != VF_FORMAT) || (g_aucAwtoVfPage[VF_H_COPIES] != VF_COPIES) ||
           (s_usVfHdrLen != VF_H_FIXED + (u16)VF_H_ENTRY * s_usVfNsec + VF_CRC_BYTES))
        {
            VfFail(VF_W_HEADER);
            return;
        }
        g_stAwtoVf.usSectors = s_usVfNsec;
        s_ulVfLimit = VF_RUN_LIMIT_MS + ((s_ucVfWr == VF_MODE_IMAGE) ? (u32)s_usVfPages * VF_REC_LIMIT_MS : 0);
        if(((s_ucVfWr == VF_MODE_SDK) || (s_ucVfWr == VF_MODE_ENGINE)) && (s_usVfNsec != 1))
        {
            VfFail(VF_W_NSEC);                          // a scratch frame lists exactly one sector
            return;
        }
        for(i = 0; i < VF_CRC_BYTES; i++)
        {
            s_aucVfCrc[i] = VF_CRC_INIT;
        }
    }
    for(i = 0; i < VF_PAGE_B; i++)
    {
        g = (u16)k * VF_PAGE_B + i;
        b = g_aucAwtoVfPage[i];
        if(g < s_usVfHdrLen - VF_CRC_BYTES)
        {
            VF_CRC_STEP(s_aucVfCrc, b);
        }
        else if(g < s_usVfHdrLen)
        {
            s_aucVfGot[g - (s_usVfHdrLen - VF_CRC_BYTES)] = b;
        }
    }
    s_ucVfHdrRec++;
    if((u16)s_ucVfHdrRec * VF_PAGE_B >= s_usVfHdrLen)   // last header record
    {
        for(i = 0; i < VF_CRC_BYTES; i++)
        {
            if((u8)~s_aucVfCrc[i] != s_aucVfGot[i])
            {
                VfFail(VF_W_HEADER);
                return;
            }
        }
        s_usVfRec = s_ucVfHdrRec;
        s_usVfSec = 0;
        s_ucVfState = VF_S_ENTRY;
    }
}

#pragma place group(vf_main)
static u8 VfGuard(u32 ulA, u16 usLen)                   // 1 = [ulA, ulA + usLen) may be written: scratch sector, or (image) banks 0-14 except the copy's own
{
    u32 XD ulOwn;

    if(s_ucVfWr == VF_MODE_IMAGE)
    {
        if(ulA == VFW_MANIFEST)
        {
            return (u8)((usLen == VFW_4K) && (s_usVfSec + 1 == s_usVfNsec));    // device manifest: last listed sector only (written after the image)
        }
        ulOwn = (u32)((s_ucVfCopy == VFW_COPY_A) ? VFW_A_BANK : VFW_B_BANK) << VF_BANK_SHIFT;
        return (u8)(((ulA + usLen) <= VFW_IMG_END) && (((ulA + usLen) <= ulOwn) || (ulA >= ulOwn + 0x10000UL)));
    }
    return (u8)((ulA >= VFW_SCRATCH) && ((ulA + usLen) <= VFW_SCRATCH + VFW_4K));
}

#pragma place group(vf_main)
static void VfStepEntry(void)                           // sector entry s of the header table (re-read: one page buffer)
{
    u16 XD o = VF_H_FIXED + (u16)VF_H_ENTRY * s_usVfSec;
    u8 XD b;
    u8 XD r;

    if(s_usVfSec == s_usVfNsec)
    {
        s_ucVfState = VF_S_DONE;
        return;
    }
    s_ucVfCur = VF_NO_COPY;
    for(b = 0; b < VF_H_ENTRY; b++)
    {
        r = (u8)((o + b) / VF_PAGE_B);
        if(r != s_ucVfCur)
        {
            if(VfRec(r, VFW_SYNC_F, r) == 0)
            {
                VfFail(VF_W_HEADER);
                return;
            }
            s_ucVfCur = r;
        }
        s_aucVfEnt[b] = g_aucAwtoVfPage[(o + b) % VF_PAGE_B];
    }
    s_usVfMask = ((u16)s_aucVfEnt[VF_E_MASK] << 8) | s_aucVfEnt[VF_E_MASK + 1];
    s_usVfRecBase = s_usVfRec;
    if((s_ucVfWr == VF_MODE_IMAGE) && (VfGuard((u32)s_aucVfEnt[0] << VF_4K_SHIFT, VFW_4K) == 0))
    {
        g_stAwtoVf.usWrSector = s_aucVfEnt[0];
        VfFail(VF_W_GUARD);                             // image frame lists a sector of the copy's own bank or bank 15: refused before any erase
        return;
    }
    if((s_ucVfWr != VF_MODE_CHECK) && (s_ucVfVerify == 0))
    {
        for(b = 0; b < VF_PAGES_PER_4K; b++)            // no pre-check (Dan 2026-12-02): the records are checked as they are written
        {
            s_usVfRec += (s_usVfMask >> b) & 1;
        }
        g_stAwtoVf.usSecOk++;
        s_usVfSec++;
        return;
    }
    for(b = 0; b < VF_CRC_BYTES; b++)
    {
        s_aucVfCrc[b] = VF_CRC_INIT;
    }
    s_ucVfPage = 0;
    s_ucVfBroken = 0;
    s_ucVfState = VF_S_PAGE;
}

#pragma place group(vf_main)
static void VfStepPage(void)                            // one page of the current sector
{
    u8 XD p = s_ucVfPage;
    u8 XD i;
    u8 XD crc = (u8)(s_ucVfWr == VF_MODE_CHECK);        // sector CRC32 in the check only: a write run checks records here, the sector by read-back

    if(((s_usVfMask >> p) & 1) != 0)
    {
        if(VfRec(s_usVfRec, VFW_SYNC_P, (u16)s_aucVfEnt[0] * VF_PAGES_PER_4K + p) != 0)
        {
            if(crc != 0)
            {
                VfCrcPage(g_aucAwtoVfPage, 0);
            }
            g_stAwtoVf.usPagesOk++;
        }
        else
        {
            s_ucVfBroken = 1;
        }
        s_usVfRec++;
    }
    else if(crc != 0)
    {
        VfCrcPage(0, VF_PAGE_BLANK_FILL);
    }
    s_ucVfPage++;
    if(s_ucVfPage == VF_PAGES_PER_4K)
    {
        for(i = 0; (crc != 0) && (i < VF_CRC_BYTES); i++)
        {
            if((u8)~s_aucVfCrc[i] != s_aucVfEnt[VF_E_CRC + i])
            {
                s_ucVfBroken = 1;
            }
        }
        if(s_ucVfBroken == 0)
        {
            g_stAwtoVf.usSecOk++;
        }
        else
        {
            g_stAwtoVf.usSecBad++;
        }
        s_usVfSec++;
        s_ucVfState = VF_S_ENTRY;
    }
}

#pragma place group(vf_main)
static u16 VfSectorScan(u32 ulA)                        // read the whole sector: CRC32 into s_aucVfCrc, returns its non-blank byte count
{
    u16 XD i;
    u16 XD n = 0;
    u8 XD b;

    for(i = 0; i < VF_CRC_BYTES; i++)
    {
        s_aucVfCrc[i] = VF_CRC_INIT;
    }
    VfFlashAt(ulA);
    for(i = 0; i < VFW_4K; i++)
    {
        b = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
        VF_CRC_STEP(s_aucVfCrc, b);
        if(b != VF_BLANK)
        {
            n++;
        }
    }
    VfFlashOff();
    return n;
}

#pragma place group(vf_main)
static u8 VfReadSr(void)                                // RDSR at the in-spec write clock, as the SDK runs its flash commands
{
    u8 XD v;

    AwtoFlashWrBegin();
    v = ScalerFlashReadSR(VF_OP_RDSR);
    AwtoFlashWrEnd();
    return v;
}

#pragma place group(vf_main)
static void VfStepErase(void)                           // guard, erase the one sector (SDK path: WREN / SE / WRDis), WIP poll
{
    u8 XD s = s_aucVfEnt[0];
    u32 XD ulA = (u32)s << VF_4K_SHIFT;
    u32 XD ulT;

    g_stAwtoVf.usWrSector = s;
    if(VfGuard(ulA, VFW_4K) == 0)
    {
        VfFail(VF_W_GUARD);                             // nothing erased, nothing programmed
        return;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_POLL);
    g_stAwtoVf.usWrBefore = VfSectorScan(ulA);
    (void)UserCommonFlashErasePage((BYTE)(s >> (VF_BANK_SHIFT - VF_4K_SHIFT)), (BYTE)(s & (VF_PAGES_PER_4K - 1)));
    g_stAwtoVf.ucWrFlags |= VF_WR_F_ERASED;
    ulT = AwtoMs();
    while((VfReadSr() & VF_SR_WIP) != 0)        // the halt should cover the erase; this proves it
    {
        AWTO_WDT_FEED(AWTO_WDT_S_POLL);
        if((AwtoMs() - ulT) >= VF_WIP_LIMIT_MS)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WIP_TIMEOUT, (u16)(AwtoMs() - ulT));
            VfFail(VF_W_ERASE);
            return;
        }
    }
    s_ucVfPage = 0;
    s_usVfRec = s_usVfRecBase;
    s_ucVfState = VF_S_PROG;
}

#pragma place group(vf_main)
static void VfStepProg(void)                            // one page: record (8 reads / 8 tries / next copy) -> guard -> program -> read-back compare
{
    u8 XD p = s_ucVfPage;
    u16 XD i;
    u32 XD ulA = ((u32)s_aucVfEnt[0] << VF_4K_SHIFT) + ((u32)p << VF_PAGE_SHIFT);

    if(((s_usVfMask >> p) & 1) != 0)
    {
        if(VfRec(s_usVfRec, VFW_SYNC_P, (u16)s_aucVfEnt[0] * VF_PAGES_PER_4K + p) == 0)
        {
            VfFail(VF_W_WR_LOST);                       // after the erase: stop, the sector stays partly programmed (ISP rescue not needed: scratch)
            return;
        }
        s_usVfRec++;
        if(VfGuard(ulA, VF_PAGE_B) == 0)
        {
            VfFail(VF_W_GUARD);
            return;
        }
        AWTO_WDT_FEED(AWTO_WDT_S_POLL);
        (void)UserCommonFlashWrite((BYTE)(ulA >> VF_BANK_SHIFT), (WORD)ulA, VF_PAGE_B, g_aucAwtoVfPage);
        g_stAwtoVf.usWrPages++;
        VfuLed(g_stAwtoVf.usWrPages & 1);               // LED toggles per page written
        VfFlashAt(ulA);
        for(i = 0; i < VF_PAGE_B; i++)
        {
            if(AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) != g_aucAwtoVfPage[i])
            {
                g_stAwtoVf.usWrBad++;
                break;
            }
        }
        VfFlashOff();
    }
    s_ucVfPage++;
    if(s_ucVfPage == VF_PAGES_PER_4K)
    {
        s_ucVfState = VF_S_VERIFY;
    }
}

#pragma place group(vf_main)
static void VfStepVerify(void)                          // whole sector read back: CRC32 vs the header table; status register open
{
    u8 XD i;

    AWTO_WDT_FEED(AWTO_WDT_S_POLL);
    (void)VfSectorScan((u32)s_aucVfEnt[0] << VF_4K_SHIFT);
    g_stAwtoVf.ucWrSr = VfReadSr();
    for(i = 0; i < VF_CRC_BYTES; i++)
    {
        if((u8)~s_aucVfCrc[i] != s_aucVfEnt[VF_E_CRC + i])
        {
            VfFail(VF_W_VERIFY);
            return;
        }
    }
    g_stAwtoVf.ucWrFlags |= VF_WR_F_VERIFIED;
    if((g_stAwtoVf.ucWrSr & (VF_SR_PROT_MASK | VF_SR_WIP)) != VF_SR_OPEN)
    {
        VfFail(VF_W_PROTECT);
        return;
    }
    g_stAwtoVf.ucWrFlags |= VF_WR_F_SR_OPEN;
    if(g_stAwtoVf.usWrBad != 0)
    {
        VfFail(VF_W_VERIFY);
        return;
    }
    VfFinish();
}

#pragma place group(vf_main)
static void VfClockAdd(u16 usMs)                        // the EA = 0 write phase into the ms clock (Timer2 stops with EA = 0; #416 drift)
{
    u16 XD usLo;
    u8 XD ea = EA;

    EA = 0;
    usLo = isr_g_stAwtoDiag.usT2Isr + usMs;
    if(usLo < isr_g_stAwtoDiag.usT2Isr)
    {
        g_stAwtoHt.usUpHi++;
    }
    isr_g_stAwtoDiag.usT2Isr = usLo;
    g_usAwtoLoSeen = usLo;
    EA = ea;
}

#pragma place group(vf_main)
static u8 VfManOff(void)                                // image run, right before the copy's first erase: the device manifest goes invalid
{                                                       // (as the I2C flasher: a run that stops leaves no valid manifest); 1 = done
    u32 XD ulT;
    u8 XD v;

    VfFlashAt(VFW_MAN_COMMIT);
    v = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
    VfFlashOff();
    if(v == VF_BLANK)
    {
        return 1;                                       // no commit word: invalid already
    }
    AWTO_WDT_FEED(AWTO_WDT_S_POLL);
    (void)UserCommonFlashErasePage((BYTE)(VFW_MANIFEST >> VF_BANK_SHIFT), (BYTE)((VFW_MANIFEST >> VF_4K_SHIFT) & (VF_PAGES_PER_4K - 1)));
    ulT = AwtoMs();
    while((VfReadSr() & VF_SR_WIP) != 0)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_POLL);
        if((AwtoMs() - ulT) >= VF_WIP_LIMIT_MS)
        {
            return 0;
        }
    }
    return 1;
}

#pragma place group(vf_main)
static void VfStepEngine(void)                          // the whole write phase in the copy (EA = 0); an image run that erased returns only by a reset
{
    u8 XD w;

    if(g_ucFlashType == _FLASH_UNDETECT)
    {
        ScalerFlashDetectFlashType();
    }
    if(g_ucFlashType != _FLASH_MX25L8006E)
    {
        VfFail(VF_W_CHIP);                              // SR bits / op codes are this chip's
        return;
    }
    if(VfCopyCheck(s_ucVfCopy) == 0)
    {
        VfFail(VF_W_COPY);                              // checked again right before the write phase
        return;
    }
    g_stAwtoVfw.ucRun = (s_ucVfWr == VF_MODE_IMAGE) ? VFW_RUN_IMAGE : VFW_RUN_SCRATCH;
    if((g_stAwtoVfw.ucRun == VFW_RUN_IMAGE) && (VfManOff() == 0))
    {
        VfFail(VF_W_ERASE);                             // manifest erase still busy after VF_WIP_LIMIT_MS: no image sector touched
        return;
    }
    g_stAwtoVfw.ucHdrRec = s_ucVfHdrRec;
    g_stAwtoVfw.usNsec = s_usVfNsec;
    AwtoConVfRow();                                     // progress row for the copy (console bank: every bank is intact here)
    AwtoFlashWrBegin();                                 // in-spec SPI clock for SE / WRSR / byte programs (bank 12)
    w = VfCall(VFW_OP_RUN);
    AwtoFlashWrEnd();
    VfClockAdd(g_stAwtoVf.usWrMs);
    if(w != VF_W_OK)
    {
        VfFail(w);
        return;
    }
    VfFinish();
}

#pragma place group(vf_main)
void AwtoVfWriteStart(BYTE ucMode)                      // test cmds 0x13..0x17 (AWTO_TC_VFWRITE + ucMode - 1): pre-validate, then write
{
    u8 XD n;

    if((s_ucVfState != VF_S_IDLE) || (ucMode < VF_WS_SDK) || (ucMode > VF_WS_LAST))
    {
        return;
    }
    s_ucVfWr = (ucMode == VF_WS_SDK) ? VF_MODE_SDK : (((ucMode & 1) == 0) ? VF_MODE_IMAGE : VF_MODE_ENGINE);
    s_ucVfCopy = (ucMode <= 3) ? VFW_COPY_A : VFW_COPY_B;
    s_ulVfLimit = VF_RUN_LIMIT_MS;
    g_ucAwtoFlashIgn = 0;
    g_ucAwtoFlashMode = 1;                              // before the pre-pass: no mode set may unfreeze the frame between check and write
    for(n = 0; n < VF_PORTS; n++)
    {
        s_aucVfPort[n] = g_pucAwtoPortSt[n];
    }
    s_ucVfLed = 0;
    VfuLed(1);
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_FM_ON, 0);
    AwtoVfStart();
    if((s_ucVfState != VF_S_IDLE) && ((AWTO_XB(AWTO_R_WATCHDOG_TIMER) & AWTO_F_WATCHDOG_TIMER_SF_HLT_WDT_EN) == 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WDT, 0);
        VfFail(VF_W_WDT);                               // the WDT would count a 200 ms erase halt against its warning (docs/watchdog.md wd8)
    }
}

#pragma place group(vf_main)
void AwtoVfArm(void)                                    // test cmd AWTO_TC_VFARM: the whole run from one host message; ucGo = arm code + verify
{
    u8 XD c = (u8)((g_stAwtoVf.ucGo & VFW_GO_ARM_MASK) >> VFW_GO_ARM_SHIFT);

    if(s_ucVfState != VF_S_IDLE)
    {
        return;                                         // one run at a time
    }
    s_ucVfArmGo = g_stAwtoVf.ucGo;
    g_stAwtoVf.ucGo = 0;
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ARM, s_ucVfArmGo >> VFW_GO_ARM_SHIFT);
    g_stAwtoVf.ucState = VF_ST_RUN;
    g_stAwtoVf.ucWhy = VF_W_OK;
    s_ucVfWr = VF_MODE_CHECK;
    s_ucVfWrPhase = 0;
    s_ucVfArmed = 1;
    s_ulVfT0 = AwtoMs();
    if(c >= VF_ARM_CODES)
    {
        VfFail(VF_W_NSEC);                              // unknown run code: nothing armed
        return;
    }
    VfCopies();
    s_ucVfCopy = ((c == 1) || (c == 3)) ? VFW_COPY_B : VFW_COPY_A;
    if((c == 4) && (g_stAwtoVf.ucAOk == 0))
    {
        s_ucVfCopy = VFW_COPY_B;                        // SDK path: reads only, whichever copy checks out (as AwtoVfStart)
    }
    if(((s_ucVfCopy == VFW_COPY_A) ? g_stAwtoVf.ucAOk : g_stAwtoVf.ucBOk) == 0)
    {
        VfFail(VF_W_COPY);                              // before the mode switch: nothing changed on screen
        return;
    }
    s_ucVfArmStep = 0;
    s_ucVfArmBad = VF_W_OK;
    s_ucVfState = VF_S_ARM;
}

#pragma place group(vf_main)
static void VfStepArm(void)                             // flash-frame set-up done -> the frame's ladder at DDR line 0 -> freeze -> the write run
{
    u8 XD w;

    if((AwtoMs() - s_ulVfT0) >= VF_ARM_LIMIT_MS)
    {
        if(s_ucVfArmBad != VF_W_OK)
        {
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ARM_BAD, s_ucVfArmBad);     // once: what the last probe saw
        }
        VfFail(VF_W_NOFRAME);
        return;
    }
    if(s_ucVfArmStep == 0)
    {
        s_ucVfArmN0 = g_ucAwtoMemSetN;
        s_ucVfArmNew = AwtoMemFlashReq();
        if(s_ucVfArmNew == 0)
        {
            return;                                     // a set-up is running (e.g. the previous run's restore): ask when ACTIVE
        }
        s_ucVfArmStep = 1;
    }
    if(s_ucVfArmStep == 1)
    {
        if(((s_ucVfArmNew == 1) && (g_ucAwtoMemSetN == s_ucVfArmN0)) || (AwtoMemFlashReady() == 0))
        {
            return;                                     // the set-up this arm asked for has not run yet
        }
        s_ucVfArmStep = 2;
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ARM_MODE, (WORD)(AwtoMs() - s_ulVfT0));
        s_usVfArmProbe = (u16)AwtoMs() - VF_ARM_PROBE_MS;
    }
    if((u16)((u16)AwtoMs() - s_usVfArmProbe) < VF_ARM_PROBE_MS)
    {
        return;
    }
    s_usVfArmProbe = (u16)AwtoMs();
    w = VfCall(VFW_OP_ORIENT);
    if((w == VF_W_OK) && (g_stAwtoVfw.ucFlip != 0))
    {
        w = VF_W_ORIENT;                                // rotation off: the frame's ladder is at line 0
    }
    if(w != VF_W_OK)
    {
        s_ucVfArmBad = w;
        return;                                        // desktop still captured, or a frame in the wrong range: NOFRAME at the limit
    }
    AwtoFlashFreeze();
    if(g_stAwtoFrz.ucState != AWTO_FRZ_ST_OK)
    {
        VfFail(VF_W_NOT_FROZEN);
        return;
    }
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ARM_FRAME, (WORD)(AwtoMs() - s_ulVfT0));
    s_ucVfState = VF_S_IDLE;
    g_stAwtoVf.ucGo = s_ucVfArmGo & VFW_GO_VERIFY;
    AwtoVfWriteStart(tcVfArmMode[(s_ucVfArmGo & VFW_GO_ARM_MASK) >> VFW_GO_ARM_SHIFT]);
}

#pragma place group(vf_main)
static void VfLedHold(void)                             // result after a write run; another LED owner (state change) ends it
{
    if(isr_g_ucAwtoLedMode != AWTO_LED_FLASH)
    {
        s_ucVfLed = 0;
    }
    else if((u16)((u16)AwtoMs() - s_usVfLedT0) >= VF_LED_HOLD_MS)
    {
        s_ucVfLed = 0;
        SysMachineLedNow();
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_LED_BACK, 0);
    }
    else if(s_ucVfLed == VF_EV_LED_ERR)
    {
        VfuLed((u8)(((((u16)AwtoMs() - s_usVfLedT0) / VF_LED_SLOW_MS) & 1) ^ 1));
    }
}

#pragma place group(vf_main)
static void VfPass(void)                                // VF_RECORDS_PER_PASS steps; in flash mode until VF_FM_PASS_MS of the pass
{
    u8 XD n;
    u16 XD t = (u16)AwtoMs();

    for(n = 0; (s_ucVfState != VF_S_IDLE) && ((n < VF_RECORDS_PER_PASS) || ((g_ucAwtoFlashMode != 0) && ((u16)((u16)AwtoMs() - t) < VF_FM_PASS_MS))); n++)
    {
        if((g_ucAwtoFlashMode != 0) && ((AwtoMs() - s_ulVfT0) >= s_ulVfLimit))
        {
            VfFail(VF_W_TIME);
            break;
        }
        if(s_ucVfState == VF_S_ORIENT)
        {
            VfStepOrient();
        }
        else if(s_ucVfState == VF_S_HDR)
        {
            VfStepHdr();
        }
        else if(s_ucVfState == VF_S_ENTRY)
        {
            VfStepEntry();
        }
        else if(s_ucVfState == VF_S_PAGE)
        {
            VfStepPage();
        }
        else if(s_ucVfState == VF_S_ERASE)
        {
            VfStepErase();
        }
        else if(s_ucVfState == VF_S_PROG)
        {
            VfStepProg();
        }
        else if(s_ucVfState == VF_S_VERIFY)
        {
            VfStepVerify();
        }
        else if(s_ucVfState == VF_S_ENGINE)
        {
            VfStepEngine();
        }
        else if(s_ucVfState == VF_S_ARM)
        {
            VfStepArm();
            break;                                      // one ladder probe per main pass
        }
        else
        {
            VfFinish();
        }
    }
}

#pragma place group(vf_main)
static void VfBoot(void)                                // first poll: which copies check out; the result of a run that ended in a reset (no-init record)
{
    u8 XD *p = (u8 XD *)&g_stAwtoVfRes;
    u8 XD i;
    u8 XD c = VFW_RES_SEED;

    g_ucAwtoVfBc = VF_BC_DESC;                          // copy A then B over the next passes (VfBcRun, #466)
    for(i = 0; i < VFW_RES_N; i++)
    {
        c ^= p[i];
    }
    i = g_stAwtoVfRes.ucMagic;
    if((i != VFW_RES_MAGIC) && (i != VFW_RES_MAGIC_V1))
    {
        return;                                         // cold RAM or no run before this reset
    }
    g_stAwtoVfRes.ucMagic = 0;                          // reported or cleared once: never left for a later boot (#403 handoff)
    g_ucAwtoPostFlash |= AWTO_PF_VFLASH;                // the console holds AWTO_CON_FLASH_HOLD_MS (Dan 2026-12-09)
    if(g_stAwtoVfRes.ucCheck != c)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_RES_BAD, i);
        return;
    }
    g_stAwtoVf.ucWhy = g_stAwtoVfRes.ucWhy;
    g_stAwtoVf.ucState = ((g_stAwtoVfRes.ucWhy == VF_W_OK) && (g_stAwtoVfRes.ucHalt == 0)) ? VF_ST_OK : VF_ST_FAIL;
    g_stAwtoVf.ucWrFlags = g_stAwtoVfRes.ucFlags;
    g_stAwtoVf.ucWrSr = g_stAwtoVfRes.ucSr;
    g_stAwtoVf.usWrSecDone = g_stAwtoVfRes.usSecDone;
    g_stAwtoVf.usWrPages = g_stAwtoVfRes.usPages;
    g_stAwtoVf.ucWrCopy = g_stAwtoVfRes.ucCopy;
    g_stAwtoVf.usWrMs = g_stAwtoVfRes.usMs;
    g_ucAwtoVfBc |= VF_BC_SEQ;                          // the host waits for a new seq, as without the reset: set by VfBcStep at the check's end
    if(g_stAwtoVf.ucState == VF_ST_OK)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_RES_OK, g_stAwtoVfRes.ucCopy);
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_RES_SECS, g_stAwtoVfRes.usSecDone);
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WR_TOOK, g_stAwtoVfRes.usMs);
    }
    else
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_RES_FAIL, ((u16)g_stAwtoVfRes.ucCopy << 8) | g_stAwtoVfRes.ucWhy);
    }
}

#pragma place group(vf_main)
void AwtoVfPoll(void)                                   // main pass (entry point, called from bank 5)
{
    u8 XD n;

    if(s_ucVfBooted == 0)
    {
        s_ucVfBooted = 1;
        VfBoot();
    }
    VfBcRun(VF_BC_CHUNK);
    if(((g_stAwtoVf.ucGo & VFW_GO_RUN) != 0) && (s_ucVfState == VF_S_IDLE))
    {
        AwtoVfStart();
    }
    if(s_ucVfLed != 0)
    {
        VfLedHold();
    }
    for(n = 0; (g_ucAwtoFlashMode != 0) && (n < VF_PORTS); n++)       // cable / clock / link / HPD-side changes: logged, the handlers stay held
    {
        if(g_pucAwtoPortSt[n] != s_aucVfPort[n])
        {
            s_aucVfPort[n] = g_pucAwtoPortSt[n];
            AWTO_FLASH_MODE_IGNORE(VF_EV_FM_PORT, ((u16)(n + 1) << VF_PORT_SHIFT) | s_aucVfPort[n]);
        }
    }
    VfPass();
}
#endif
