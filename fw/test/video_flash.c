/* Flash-in-video decode loop (awto-ddc#403; format: docs/video-flash-design.md 3a) + the read-only pre-validate of the staged frame (stage 3).
 * ONE text for three builds: the firmware (bank 14), the host model tests (gcc, VF_HOST, tests/video_flash_model.c) and the cycle probe (tests/video_flash_cyc.c).
 * Platform provides vf_burst(): one MCU_DC burst (halves already in memory order), 0 = read-flag timeout; retries live there.
 * Streaming: 34 bursts -> 8 B tag / 256 B payload straight into the caller's page buffer / CRC32 on the fly. The buffer is
 * only valid after VF_OK. Level decode = 4 compares against the per-channel midpoints of the ladder.
 */
#ifndef VF_HOST
#include "UserCommonInclude.h"
#include "ScalerCommonFunctionInclude.h"                // MCU_FF6x / FF7x, CKCON cycles, g_ucFlashType (the bank-14 flash engine)
#endif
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

enum { VF_OK, VF_TIMEOUT, VF_CRC, VF_SYNC, VF_TAG, VF_LADDER };
enum { VF_BURST_B = 16, VF_REC_BURSTS = 34, VF_LADDER_BURSTS = 3, VF_NLEV = 16, VF_NTHR = VF_NLEV - 1, VF_PAGE_B = 256,
       VF_HDR_B = 8, VF_CRC_BURSTS = VF_REC_BURSTS - 1, VF_CHAN = 3 };

extern u8 vf_burst(u32 burst, u8 XD *dst16);

u8 XD vf_thr[VF_CHAN][VF_NTHR];                 /* 45 B */
static u8 XD vf_raw[VF_BURST_B];
static u8 XD vf_hdr[VF_HDR_B];                  /* sync 4, tag 2, ~tag 2 */

#include "video_flash_crctab.inc"

/* CRC-32/ISO-HDLC, state = 4 bytes big endian (c[0] MSB), byte-wise tables: no 32-bit shifts on the 8051 */
#define VF_CRC_STEP(c, by) do { u8 DL x_ = (u8)((c)[3] ^ (by)); (c)[3] = (c)[2] ^ vf_t3[x_]; (c)[2] = (c)[1] ^ vf_t2[x_]; \
                                (c)[1] = (c)[0] ^ vf_t1[x_]; (c)[0] = vf_t0[x_]; } while (0)

/* level = number of midpoints <= v (decision tree, constant offsets) */
#define VF_LEVEL(v, t, out) do { \
    if ((v) >= (t)[7]) { \
        if ((v) >= (t)[11]) (out) = (v) >= (t)[13] ? ((v) >= (t)[14] ? 15 : 14) : ((v) >= (t)[12] ? 13 : 12); \
        else (out) = (v) >= (t)[9] ? ((v) >= (t)[10] ? 11 : 10) : ((v) >= (t)[8] ? 9 : 8); \
    } else { \
        if ((v) >= (t)[3]) (out) = (v) >= (t)[5] ? ((v) >= (t)[6] ? 7 : 6) : ((v) >= (t)[4] ? 5 : 4); \
        else (out) = (v) >= (t)[1] ? ((v) >= (t)[2] ? 3 : 2) : ((v) >= (t)[0] ? 1 : 0); \
    } } while (0)

/* ladder of the copy starting at burst `at`: 48 stored bytes = 16 grey pixels; thresholds = midpoints, strictly ascending required */
u8 vf_ladder(u32 at)
{
    u8 DL prev[VF_CHAN];
    u8 DL j, k = 0, ch = 0, i;
    for (i = 0; i < VF_LADDER_BURSTS; i++) {
        if (!vf_burst(at + i, vf_raw)) return VF_TIMEOUT;
        for (j = 0; j < VF_BURST_B; j++) {
            u8 DL v = vf_raw[j];
            if (k) {
                if (v <= prev[ch]) return VF_LADDER;
                vf_thr[ch][k - 1] = (u8)(((u16)prev[ch] + v + 1) >> 1);
            }
            prev[ch] = v;
            if (++ch == VF_CHAN) { ch = 0; k++; }
        }
    }
    return VF_OK;
}

/* record at burst b of a copy whose ladder is in vf_thr; pg = 256 B buffer; *tag = page tag. phase = channel of the first symbol = b mod 3 (16 = 1 mod 3) */
u8 vf_record(u32 b, const u8 CD *sync, u16 XD *tag, u8 XD *pg)
{
    u8 DL crc[4] = {0xFF, 0xFF, 0xFF, 0xFF};
    u8 DL got[4] = {0, 0, 0, 0};
    u8 DL ch = (u8)(b % VF_CHAN), i, j, by, hi, lo, v;
    u8 XD *DL dst;
    u8 XD *DL t;
    for (i = 0; i < VF_REC_BURSTS; i++) {
        if (!vf_burst(b + i, vf_raw)) return VF_TIMEOUT;
        dst = i == 0 ? vf_hdr : pg + (u16)(i - 1) * (VF_BURST_B / 2);
        for (j = 0; j < VF_BURST_B; j += 2) {
            v = vf_raw[j];
            t = vf_thr[ch];
            VF_LEVEL(v, t, hi);
            if (++ch == VF_CHAN) ch = 0;
            v = vf_raw[j + 1];
            t = vf_thr[ch];
            VF_LEVEL(v, t, lo);
            if (++ch == VF_CHAN) ch = 0;
            by = (u8)(hi << 4) | lo;
            if (i < VF_CRC_BURSTS) {
                VF_CRC_STEP(crc, by);
                dst[j >> 1] = by;
            } else if (j < VF_BURST_B / 2) {
                got[j >> 1 & 3] = by;
            }
        }
    }
    for (i = 0; i < 4; i++)
        if ((u8)~crc[i] != got[i]) return VF_CRC;
    for (i = 0; i < 4; i++)
        if (vf_hdr[i] != sync[i]) return VF_SYNC;
    *tag = ((u16)vf_hdr[4] << 8) | vf_hdr[5];
    if ((u16)(*tag ^ (((u16)vf_hdr[6] << 8) | vf_hdr[7])) != 0xFFFF) return VF_TAG;
    return VF_OK;
}

#ifndef VF_HOST
/* ---- firmware part: pre-validate of the staged flash frame (#403 stage 3, test cmd AWTO_TC_VFLASH, writes nothing) and the
 * stage 4 write of ONE scratch sector (test cmd AWTO_TC_VFWRITE: pre-validate -> erase -> program -> read back; docs/video-flash-design.md 13).
 * Host: freeze the capture, send the test cmd; result = g_stAwtoVf (map symbol) + one sync-log line per outcome (fw/awto/sync.tsv, id AWTO_SYNC_EV_VFLASH).
 * Port B only (chip A line mapping differs, #405); DDR line L holds encoded line 1079 - L (measured on unit 3, NVIDIA DP, 2026-12-02).
 * One page record per main pass (EA stays 1). Q2 (#403): 8 reads per burst, 8 attempts per record, then the next copy. */
#define VF_PORT_B_OFF           (AWTO_R_MCU_DC_CMD_B - AWTO_R_MCU_DC_CMD_A)     // port B registers = port A + this (ddr_draw.c)
#define VF_RB(reg)              AWTO_XB((reg) + VF_PORT_B_OFF)
#define VF_R_CAP_M1_DDR_CTRL1   0x0527                  // regdb CAP_M1_DDR_CTRL1 [2] freeze (ScalerFRCDisplayFreeze)
#define VF_R_CAP_M2_DDR_CTRL1   0x4527                  // regdb CAP_M2_DDR_CTRL1 [2]
#define VF_CAP_FREEZE           0x04
#define VF_LINES                1080                    // memory lines of block 1
#define VF_LINE_BURSTS          720                     // 1440 units / 2 (CAP_M1_LINE_STEP 0x5A0)
#define VF_RECORDS_PER_PASS     4                       // 4 x (1.3 ms decode + 1.3 ms read) = ~10 ms per main pass, under the 50 ms health gap limit (tests/video_flash_sim)
#define VF_FM_PASS_MS           30                      // flash mode (handlers held): records until 30 ms of the pass, under the same 50 ms gap limit
#define VF_TRIES                8                       // Dan Q2 2026-12-02: re-reads per spot
#define VF_COPIES               7
#define VF_UNITS_PER_BURST      2
#define VF_NO_COPY              0xFF
#define VF_NO_BURST             0xFFFFFFFFUL
#define VF_PAGES_PER_4K     16
#define VF_BLANK                0xFF
#define VF_FORMAT               1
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
#define VF_CAP_BURSTS           777600UL                // block 1: 1080 lines x 720 bursts
#define VF_STRIDE               (VF_CAP_BURSTS / VF_COPIES / 3 * 3)     // docs/video-flash-design.md 3a: copy start, whole pixels
#define VF_CRC_BYTES            4
#define VF_PAGE_BLANK_FILL      VF_BLANK

enum { VF_S_IDLE, VF_S_ORIENT, VF_S_HDR, VF_S_ENTRY, VF_S_PAGE, VF_S_DONE, VF_S_ERASE, VF_S_PROG, VF_S_VERIFY, VF_S_ENGINE };
enum { VF_ST_IDLE, VF_ST_RUN, VF_ST_OK, VF_ST_FAIL };
enum { VF_W_OK, VF_W_NOT_FROZEN, VF_W_HEADER, VF_W_LOST, VF_W_SECTOR, VF_W_STALL, VF_W_ORIENT,
       VF_W_GUARD, VF_W_WR_LOST, VF_W_ERASE, VF_W_VERIFY, VF_W_NSEC, VF_W_PROTECT, VF_W_TIME, VF_W_WDT, VF_W_CHIP, VF_W_PP_ENGINE };
#define VF_EV_HEADER            1                       // sync lines: arg
#define VF_EV_PAGES_OK          2
#define VF_EV_ALT               3
#define VF_EV_LOST              4
#define VF_EV_VERIFIED            5
#define VF_EV_MISMATCH           6
#define VF_EV_TOOK                7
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
#define VF_EV_PP_BYTES          0x1C
#define VF_PORTS                3                       // g_pucAwtoPortSt: D1..D3
#define VF_PORT_SHIFT           8
/* Flash mode run limit: datasheet worst case of one scratch-sector run on the SDK path (MX25L8006E Table: tW 40 ms, tSE 200 ms, tBP 50 us):
 * pre-pass 17 records x 4.4 ms + erase (2 WRSR + SE) 280 ms + 16 pages x (record 4.4 ms + 4 WRSR 160 ms + 256 x tBP 12.8 ms) = ~3.2 s; x 1.25.
 * AwtoMs does not count the halts (Timer2 ISR blocked), so the limit is an upper bound; expiry stops the run (why VF_W_TIME), logged. */
#define VF_RUN_LIMIT_MS         4000
#define VF_REC_LIMIT_MS         10                      // image mode: + per page record, 1.25 x 8.1 ms measured pre-pass rate on unit 3 (design section 13)
#define VF_LED_HOLD_MS          2000                    // result (on / slow blink) shown this long after the run, then the system state's LED
#define VF_LED_SLOW_MS          500                     // error: LED toggles every 500 ms (1 Hz slow blink, Dan 2026-12-02)
/* Stage 4 scratch sector: bank 15 page 8, blank in every vendor dump, no SDK / awto user (docs/video-flash-design.md 13).
 * Hard guard: every erase and program address must lie inside [VF_WR_SECTOR_ADDR, VF_WR_SECTOR_END), else refused + logged. */
#define VF_WR_SECTOR_ADDR       0xF8000UL
#define VF_4K_B             4096U
#define VF_WR_SECTOR_END        (VF_WR_SECTOR_ADDR + VF_4K_B)
#define VF_4K_SHIFT         12
#define VF_BANK_SHIFT           16
#define VF_PAGE_SHIFT           8
#define VF_OP_RDSR              0x05                    // MX25L8006E RDSR op code (datasheet command table)
#define VF_SR_WIP               0x01                    // MX25L8006E status register: write in progress
#define VF_SR_PROT_MASK         0x9C                    // SRWD | BP2..0
#define VF_SR_PROTECTED         0x9C                    // tFlashInformation MX25L8006E ucProtectWRSR: what ScalerFlashWRDis leaves
#define VF_WRSR_LIMIT_MS        50                      // tW max 40 ms (MX25L8006E) x 1.25: WIP poll after a WRSR
#define VF_PP_LIMIT_MS          5                       // tPP max 3 ms x 1.25 = 3.75 ms, + 1 TF2 tick of granularity: page engine idle / WIP clear
#define VF_PROG_BUSY            0x20                    // FF6F prog_en: write 1 = start the page program, 0 = finished (regdb PROGRAM_INSTRUCTION)
#define VF_PROG_BUF_RDY         0x10                    // FF6F prog_buf_wr_en: the program SRAM (FF70) takes data
enum { VF_PP_TRY, VF_PP_PAGE, VF_PP_BYTES };
#define VF_ROW_NONE             0xFF            // s_ucVfPp: page engine untried / proven this run / failed (byte path)
#define VF_WIP_LIMIT_MS         250                     // tSE max 200 ms (MX25L8006E datasheet) x 1.25: WIP poll after the erase halt; expiry logged, write stopped
#define VF_WR_F_ERASED          0x01                    // ucWrFlags (0x02 was the post-erase blank check: dropped, the read-back CRC32 catches a bad erase)
#define VF_WR_F_VERIFIED        0x04
#define VF_WR_F_PROTECTED       0x08
#define VF_WR_F_BYTES           0x10                    // the page engine failed its first page: the run used the FF7B byte path
#define VF_NO_SECTOR            0xFFFF
/* Bank-14 flash engine (test cmds 0x14 image, 0x15 scratch): the SDK's register sequence for MX25L8006E (ScalerFlashWREN / ErasePage / Write /
 * WRDis / SetWRSR, ScalerCommonNVRamWren_gen.inc rows), re-coded here so the write phase runs with EA = 0 and calls nothing outside bank 14 and
 * the common area (bank 14's own common copy is never written). docs/video-flash-design.md 13. */
#define VF_INST_WRSR            0x68                    // FF60 com_inst 011 (write after WREN), 1 byte written (ScalerFlashSetWRSR)
#define VF_INST_ERASE           0xB8                    // com_inst 101 erase, 3 address bytes (ScalerFlashErasePage)
#define VF_INST_CMD             0x20                    // com_inst 001, op code only (ScalerFlashSetWREN)
#define VF_INST_RDSR            0x42                    // com_inst 010 read, 1 byte read (ScalerFlashReadSR)
#define VF_INST_GO              0x01                    // FF60 bit0: start; the MCU halts until the SPI command ends
#define VF_OP_WRSR              0x01                    // MX25L8006E op codes (datasheet command table)
#define VF_OP_SE                0x20
#define VF_OP_WRDI              0x04
#define VF_OP_PP                0x02
#define VF_OP_NONE              0xFF                    // FF61 / FF6D idle value the SDK leaves
#define VF_PAGE_ADDR_MASK       0xF0                    // FF65: sector address bits 15:12
#define VF_SR_ROW_B0_7          0x12                    // WREN rows for MX25L8006E: BP protects only the banks above the target
#define VF_SR_ROW_B8_11         0x0E
#define VF_SR_ROW_B12_13        0x0A
#define VF_SR_ROW_B14           0x06
#define VF_SR_ROW_B15           0x02
#define VF_CKCON_MOVX           (_BIT2 | _BIT1 | _BIT0)
#define VF_FF60(x)              { CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MCU_SLOW_CYCLE; MCU_FF60_COMMON_INST_EN = (x); \
                                  CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_DEFAULT_CYCLE; }      // MCU_SET_BYTE_WITH_CKCON without its constant branch (W126)
#define VF_IMG_END              0xE0000UL               // image mode: banks 0-13 only (bank 14 = this engine, bank 15 = settings / manifest / scratch)
#define VF_DDR_STALL_TICKS      AWTO_DDRN_STALL_MS      // EA = 0: Timer2 overflows (1 ms) polled through TF2
enum { VF_MODE_CHECK, VF_MODE_SDK, VF_MODE_IMAGE, VF_MODE_ENGINE };       // s_ucVfWr: 0x12 check, 0x13 scratch SDK path, 0x14 image, 0x15 scratch engine

typedef struct
{
    BYTE ucGo;
    BYTE ucSeq;
    BYTE ucState;                                       // VF_ST_*
    BYTE ucWhy;                                         // VF_W_*
    WORD usSectors;                                     // header: sectors listed
    WORD usPagesOk;                                     // page records that passed
    WORD usAlt;                                         // records read from a copy other than 0 (or after a re-read)
    WORD usLost;                                        // records no copy delivered
    WORD usSecOk;                                       // check: sectors whose CRC32 matches the header table; write runs: sectors with no lost record
    WORD usSecBad;
    WORD usBurstRetry;                                  // MCU_DC reads repeated after a timeout
    WORD usMs;
    WORD usWrSector;                                    // write: sector index the guard passed (VF_NO_SECTOR = none)
    WORD usWrBefore;                                    // write: non-blank bytes in the sector before the erase
    WORD usWrPages;                                     // write: pages programmed
    WORD usWrBad;                                       // write: pages whose read-back differed from the record
    WORD usWrMs;                                        // write phase ms (Timer2: the flash halts are not counted)
    BYTE ucWrFlags;                                     // VF_WR_F_*
    BYTE ucWrSr;                                        // flash status register after the write phase
    BYTE ucWrIgn;                                       // flash mode: events ignored during the run
    WORD usWrSecDone;                                   // engine: sectors erased + programmed + verified
} StAwtoVf;

__xdata StAwtoVf g_stAwtoVf;
extern __xdata BYTE g_aucAwtoVfPage[VF_PAGE_B];         // fw/test/video_flash_buf.c: its own XDATA hole slot (largest free hole is 256 B)
static u32 XD s_ulVfT0;
static u16 XD s_usVfSec;                                // sector being checked
static u16 XD s_usVfRec;                                // next page record index (header records first)
static u16 XD s_usVfHdrLen;
static u16 XD s_usVfNsec;
static u16 XD s_usVfPages;
static u8 XD s_ucVfHdrRec;                              // header records
static u8 XD s_ucVfState;
static u8 XD s_ucVfPage;
static u8 XD s_ucVfLad;                                 // copy whose ladder is in vf_thr
static u16 XD s_usVfMask;
static u8 XD s_aucVfCrc[4];                             // running CRC32 (sector or header)
static u8 XD s_aucVfEnt[VF_H_ENTRY];
static u8 XD s_aucVfGot[4];
/* Orientation: memory line L holds encoded line L (plain) or 1079 - L (flip), PER CHIP AND PER RUN (#405: CAP_M1_ROTATION read 3 in every run and did not predict it).
 * Found by the ladder of copy 0: encoded burst 0 is at DDR line 0 (plain) or line 1079 (flip); the strictly ascending 16-level ladder says which. Port B is used. */
static u8 XD s_ucVfFlip;                                // 1 = memory line L holds encoded line 1079 - L (VfStepOrient)
static u8 XD s_ucVfBroken;                              // a record of this sector was lost
static u8 XD s_ucVfCur;                                 // header record held in the page buffer (entry reads)
static const u8 CD tcVfSyncP[4] = {'A', 'W', 'V', 'P'};
static const u8 CD tcVfSyncF[4] = {'A', 'W', 'V', 'F'};
static u8 XD s_ucVfWr;                                  // VF_MODE_*: what a clean pre-validate leads to
static u8 XD s_ucVfEa0;                                 // 1 = engine phase, EA = 0: time from TF2 polls
static u16 XD s_usVfTick;
static u32 XD s_ulVfLimit;                              // flash-mode limit for the pre-pass (ms); the engine call itself is bounded per op
static u8 XD s_ucVfWrPhase;                             // 1 = pre-validate done, write phase running
static u16 XD s_usVfRecBase;                            // first page record of the (one) sector
static u32 XD s_ulVfWrT0;
static u8 XD s_ucVfLed;                                 // 0 none, else the result hold after a write run (VF_EV_LED_OK / ERR)
static u16 XD s_usVfLedT0;
__xdata BYTE g_ucAwtoFlashMode;                         // RL6449_Project.h: flash mode
static u8 XD s_aucVfPort[VF_PORTS];                     // port status (cable / clock / link / DDC / AUX) at flash mode entry: changes are logged, not acted on
__xdata BYTE g_ucAwtoFlashIgn;
// new statics below this line only: g_ucAwtoFlashMode / Ign keep their XDATA address for a mixed bank-14 install (vf_mixed_check.py)
static u32 XD s_ulVfB;                                  // vf_burst: last encoded burst (VF_NO_BURST = none), its DDR burst and column
static u32 XD s_ulVfD;
static u16 XD s_usVfCol;
extern BYTE ScalerFlashReadSR(BYTE ucOpCode);           // SDK ScalerCommonNVRam.c: RDSR common instruction
static u8 VfGuard(u32 ulA, u16 usLen);
static void VfuLed(u8 ucOn);
static u8 XD s_ucVfPp;                                  // VF_PP_*: how the engine programs a page this run
static u16 XD s_usVfPg0;                                // pages written before the current sector (page-engine fallback redoes it)
static u8 XD s_ucVfRow;                                 // SR row the engine set (VF_ROW_NONE = protected)

#pragma place bank(14)
static void VfReg(void)                                 // before every command: LEN, late flag (ddr_note path of hostnote.c, port B)
{
    VF_RB(AWTO_R_MCU_DC_LEN_A) = VF_UNITS_PER_BURST;
    if((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) != 0)
    {
        (void)VF_RB(AWTO_R_MCU_DC_DATABUF_R_00_A);
    }
}

#pragma place bank(14)
static u16 VfMs(void)                                   // ms: AwtoMs, or with EA = 0 the Timer2 overflows seen here (TF2 polled, cleared)
{
    if(s_ucVfEa0 == 0)
    {
        return (u16)AwtoMs();
    }
    if(TF2 != 0)
    {
        TF2 = 0;
        s_usVfTick++;
    }
    return s_usVfTick;
}

#pragma place bank(14)
static u8 VfRead1(u32 ulUnit, u8 XD *dst)               // one MCU_DC read, 0 = idle / flag timeout (AWTO_DDRN_STALL_MS)
{
    u16 XD ulT = VfMs();
    u8 XD j;

    while((VF_RB(AWTO_R_MCU_DC_CMD_A) & AWTO_F_MCU_DC_CMD_A_DDR_A_CMD) != 0)
    {
        if((u16)(VfMs() - ulT) >= VF_DDR_STALL_TICKS)
        {
            VF_RB(AWTO_R_MCU_DC_CMD_A) = 0;             // NOP: a command that never completes must not block the next try (#392)
            return 0;
        }
    }
    VfReg();
    VF_RB(AWTO_R_MCU_DC_ADDR_H_A) = (u8)(ulUnit >> 24);
    VF_RB(AWTO_R_MCU_DC_ADDR_M_A) = (u8)(ulUnit >> 16);
    VF_RB(AWTO_R_MCU_DC_ADDR_L_A) = (u8)(ulUnit >> 8);
    VF_RB(AWTO_R_MCU_DC_ADDR_A) = (u8)ulUnit;
    VF_RB(AWTO_R_MCU_DC_CMD_A) = AWTO_DDRN_CMD_READ;
    ulT = VfMs();
    while((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) == 0)
    {
        if((u16)(VfMs() - ulT) >= VF_DDR_STALL_TICKS)
        {
            return 0;
        }
    }
    for(j = 0; j < VF_BURST_B; j++)                     // the two 8 B halves come swapped
    {
        dst[j] = VF_RB(AWTO_R_MCU_DC_DATABUF_R_00_A + ((j + VF_BURST_B / 2) % VF_BURST_B));
    }
    return 1;
}

#pragma place bank(14)
u8 vf_burst(u32 burst, u8 XD *dst16)                    // encoded burst -> DDR burst (line flip per VfStepOrient), VF_TRIES reads
{
    u32 XD ulD;
    u8 XD t;

    if((burst == s_ulVfB + 1) && (s_ulVfB != VF_NO_BURST))  // the next burst of a record: no 32-bit divide (2 per burst otherwise)
    {
        s_ulVfD++;
        if(++s_usVfCol == VF_LINE_BURSTS)
        {
            s_usVfCol = 0;
            if(s_ucVfFlip != 0)
            {
                s_ulVfD -= 2UL * VF_LINE_BURSTS;        // flip: the next encoded line is the previous memory line
            }
        }
    }
    else
    {
        s_usVfCol = (u16)(burst % VF_LINE_BURSTS);
        s_ulVfD = (s_ucVfFlip != 0) ? (u32)(VF_LINES - 1 - burst / VF_LINE_BURSTS) * VF_LINE_BURSTS + s_usVfCol : burst;
    }
    s_ulVfB = burst;
    ulD = s_ulVfD;

    for(t = 0; t < VF_TRIES; t++)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_POLL);
        if(VfRead1(ulD * VF_UNITS_PER_BURST, dst16) != 0)
        {
            return 1;
        }
        g_stAwtoVf.usBurstRetry++;
    }
    return 0;
}

#pragma place bank(14)
static u8 VfCopyRecord(u16 usK, const u8 CD *sync, u16 usTag)   // record k of the first copy that delivers it; 1 = ok (payload in g_aucAwtoVfPage)
{
    u8 XD c;
    u8 XD t;
    u8 XD st = VF_LADDER;
    u16 XD usGot;

    for(c = 0; c < VF_COPIES; c++)
    {
        if(s_ucVfLad != c)
        {
            s_ucVfLad = VF_NO_COPY;
            if(vf_ladder((u32)c * VF_STRIDE) != VF_OK)
            {
                continue;
            }
            s_ucVfLad = c;
        }
        for(t = 0; t < VF_TRIES; t++)
        {
            st = vf_record((u32)c * VF_STRIDE + VF_LADDER_BURSTS + (u32)usK * VF_REC_BURSTS, sync, &usGot, g_aucAwtoVfPage);
            if((st == VF_OK) && (usGot == usTag))
            {
                if((c != 0) || (t != 0))
                {
                    g_stAwtoVf.usAlt++;
                }
                return 1;
            }
            if(st == VF_TIMEOUT)
            {
                break;                                  // the bursts were already tried VF_TRIES times
            }
        }
    }
    g_stAwtoVf.usLost++;
    return 0;
}

#pragma place bank(14)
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

#pragma place bank(14)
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
    if((g_stAwtoVf.ucWhy == VF_W_HEADER) || (g_stAwtoVf.ucWhy == VF_W_NOT_FROZEN) || (g_stAwtoVf.ucWhy == VF_W_ORIENT) || (g_stAwtoVf.ucWhy == VF_W_NSEC) || (g_stAwtoVf.ucWhy == VF_W_WDT))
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

#pragma place bank(14)
static void VfWrReport(void)                            // write phase outcome lines
{
    g_stAwtoVf.usWrMs = (WORD)(AwtoMs() - s_ulVfWrT0);
    if(g_stAwtoVf.ucWhy == VF_W_GUARD)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_GUARD, g_stAwtoVf.usWrSector);
    }
    if((g_stAwtoVf.ucWrFlags & VF_WR_F_ERASED) != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_ERASED, g_stAwtoVf.usWrBefore);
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

#pragma place bank(14)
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
    s_ucVfState = VF_S_IDLE;
    s_ucVfWr = VF_MODE_CHECK;
    g_stAwtoVf.ucSeq++;
}

#pragma place bank(14)
static void VfFail(u8 ucWhy)
{
    g_stAwtoVf.ucWhy = ucWhy;
    VfFinish();
}

#pragma place bank(14)
void AwtoVfStart(void)                                  // test cmd AWTO_TC_VFLASH (or ucGo = 1); AwtoVfWriteStart sets s_ucVfWr first
{
    u8 XD *p = (u8 XD *)&g_stAwtoVf;
    u8 XD i;

    g_stAwtoVf.ucGo = 0;
    if(s_ucVfState != VF_S_IDLE)
    {
        return;                                         // one run at a time (a write run must not be restarted mid-way)
    }
    for(i = 4; i < sizeof(g_stAwtoVf); i++)             // keep ucGo / ucSeq / ucState / ucWhy position: counters only
    {
        p[i] = 0;
    }
    g_stAwtoVf.ucWhy = VF_W_OK;
    g_stAwtoVf.ucState = VF_ST_RUN;
    g_stAwtoVf.usWrSector = VF_NO_SECTOR;
    s_ucVfWrPhase = 0;
    s_ulVfT0 = AwtoMs();
    if(((AWTO_XB(VF_R_CAP_M1_DDR_CTRL1) & VF_CAP_FREEZE) == 0) || ((AWTO_XB(VF_R_CAP_M2_DDR_CTRL1) & VF_CAP_FREEZE) == 0))
    {
        s_usVfNsec = 0;
        VfFail(VF_W_NOT_FROZEN);                        // a live capture overwrites the frame while it is read
        return;
    }
    s_ucVfLad = VF_NO_COPY;
    s_ucVfHdrRec = 0;
    s_ucVfState = VF_S_ORIENT;
}

#pragma place bank(14)
static void VfStepOrient(void)                          // ladder of copy 0 at DDR line 0 (plain) or line 1079 (flip) on port B
{
    s_ucVfFlip = 0;
    s_ulVfB = VF_NO_BURST;
    if(vf_ladder(0) != VF_OK)
    {
        s_ucVfFlip = 1;
        s_ulVfB = VF_NO_BURST;
        if(vf_ladder(0) != VF_OK)
        {
            VfFail(VF_W_ORIENT);                        // no ladder at either end: the frame is not in this chip's block 1
            return;
        }
    }
    s_ucVfLad = 0;
    s_ucVfState = VF_S_HDR;
}

#pragma place bank(14)
static void VfStepHdr(void)                             // header record k: parse (k = 0), stream the blob CRC32
{
    u8 XD k = s_ucVfHdrRec;
    u16 XD i;
    u16 XD g;
    u8 XD b;

    if(VfCopyRecord(k, tcVfSyncF, k) == 0)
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
            VfFail(VF_W_NSEC);                          // a write frame lists exactly one sector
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

#pragma place bank(14)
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
            if(VfCopyRecord(r, tcVfSyncF, r) == 0)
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
    if((s_ucVfWr == VF_MODE_IMAGE) && (VfGuard((u32)s_aucVfEnt[0] << VF_4K_SHIFT, VF_4K_B) == 0))
    {
        g_stAwtoVf.usWrSector = s_aucVfEnt[0];
        VfFail(VF_W_GUARD);                             // image frame lists a sector outside banks 0-13: refused before any erase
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

#pragma place bank(14)
static void VfStepPage(void)                            // one page of the current sector
{
    u8 XD p = s_ucVfPage;
    u8 XD i;
    u8 XD crc = (u8)(s_ucVfWr == VF_MODE_CHECK);        // sector CRC32 in the check only: a write run checks records here, the sector by read-back

    if(((s_usVfMask >> p) & 1) != 0)
    {
        if(VfCopyRecord(s_usVfRec, tcVfSyncP, (u16)s_aucVfEnt[0] * VF_PAGES_PER_4K + p) != 0)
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

#pragma place bank(14)
static u8 VfGuard(u32 ulA, u16 usLen)                   // 1 = [ulA, ulA + usLen) may be written: the scratch sector, or (image mode) banks 0-13
{
    if(s_ucVfWr == VF_MODE_IMAGE)
    {
        return (u8)((ulA + usLen) <= VF_IMG_END);
    }
    return (u8)((ulA >= VF_WR_SECTOR_ADDR) && ((ulA + usLen) <= VF_WR_SECTOR_END));
}

#pragma place bank(14)
static void VfFlashAt(u32 ulA)                          // FF7B data port at ulA, auto-increment (ScalerFlashRead)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) |= (AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_ADDR_AUTO_INC | AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_0) = (u8)(ulA >> VF_BANK_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_1) = (u8)(ulA >> VF_PAGE_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_2) = (u8)ulA;
}

#pragma place bank(14)
static void VfFlashOff(void)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) &= (u8)~AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN;
}

#pragma place bank(14)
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
    for(i = 0; i < VF_4K_B; i++)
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

#pragma place bank(14)
static u8 VfReadSr(void)                                // RDSR at the in-spec write clock, as the SDK runs its flash commands
{
    u8 XD v;

    AwtoFlashWrBegin();
    v = ScalerFlashReadSR(VF_OP_RDSR);
    AwtoFlashWrEnd();
    return v;
}

#pragma place bank(14)
static void VfStepErase(void)                           // guard, erase the one sector (SDK path: WREN / SE / WRDis), WIP poll
{
    u8 XD s = s_aucVfEnt[0];
    u32 XD ulA = (u32)s << VF_4K_SHIFT;
    u32 XD ulT;

    g_stAwtoVf.usWrSector = s;
    if(VfGuard(ulA, VF_4K_B) == 0)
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

#pragma place bank(14)
static void VfStepProg(void)                            // one page: record (8 reads / 8 tries / next copy) -> guard -> program -> read-back compare
{
    u8 XD p = s_ucVfPage;
    u16 XD i;
    u32 XD ulA = ((u32)s_aucVfEnt[0] << VF_4K_SHIFT) + ((u32)p << VF_PAGE_SHIFT);

    if(((s_usVfMask >> p) & 1) != 0)
    {
        if(VfCopyRecord(s_usVfRec, tcVfSyncP, (u16)s_aucVfEnt[0] * VF_PAGES_PER_4K + p) == 0)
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

#pragma place bank(14)
static void VfStepVerify(void)                          // whole sector read back: CRC32 vs the header table; status register = protected again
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
    if((g_stAwtoVf.ucWrSr & VF_SR_PROT_MASK) != VF_SR_PROTECTED)
    {
        VfFail(VF_W_PROTECT);
        return;
    }
    g_stAwtoVf.ucWrFlags |= VF_WR_F_PROTECTED;
    if(g_stAwtoVf.usWrBad != 0)
    {
        VfFail(VF_W_VERIFY);
        return;
    }
    VfFinish();
}

/* ---- bank-14 flash engine (EA = 0). Only bank-14 code + the common area run here: every other bank may be mid-rewrite. No sync-log push,
 * no SDK call, no AwtoMs (Timer2 ISR off: VfMs polls TF2). Lines are pushed after EA is back. */
#pragma place bank(14)
static void VfuSet(u8 ucInst, u8 ucOp)                  // FF60 command type, FF61 op code; arguments go to FF64.. before VfuGo
{
    VF_FF60(ucInst);
    MCU_FF61_COMMON_OP_CODE = ucOp;
}

#pragma place bank(14)
static void VfuGo(u8 ucInst)                            // start: the MCU halts for the SPI command (SDK: "no need to polling")
{
    VF_FF60(ucInst | VF_INST_GO);
    MCU_FF61_COMMON_OP_CODE = VF_OP_NONE;
}

#pragma place bank(14)
static u8 VfuRdsr(void)                                 // ScalerFlashReadSR
{
    VfuSet(VF_INST_RDSR, VF_OP_RDSR);
    VfuGo(VF_INST_RDSR);
    return MCU_FF67_COMMON_INST_READ_PORT0;
}

#pragma place bank(14)
static u8 VfuWip(u16 usLimit)                           // 1 = WIP clear within usLimit ms (TF2 ticks); polls, no fixed wait
{
    u16 XD t = VfMs();

    while((VfuRdsr() & VF_SR_WIP) != 0)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
        if((u16)(VfMs() - t) >= usLimit)
        {
            return 0;
        }
    }
    return 1;
}

#pragma place bank(14)
static u8 VfuWrsr(u8 ucSr)                              // ScalerFlashSetWRSR: WP# released around the WRSR; 1 = tW over (WIP clear)
{
    PCB_FLASH_WRITE_PROTECT(_FLASH_WRITE_PROTECT_DISABLE);
    VfuSet(VF_INST_WRSR, VF_OP_WRSR);
    MCU_FF64_FLASH_PROG_ISP0 = ucSr;
    VfuGo(VF_INST_WRSR);
    PCB_FLASH_WRITE_PROTECT(_FLASH_WRITE_PROTECT_ENABLE);
    return VfuWip(VF_WRSR_LIMIT_MS);
}

#pragma place bank(14)
static u8 VfuUnprotect(u8 ucBank)                       // ScalerFlashWREN rows for MX25L8006E (BP keeps the banks above the target protected):
{                                                       // one WRSR per run of sectors with the same row (SR wear, tW), VfuProtect at the end
    u8 XD r = (ucBank <= 7) ? VF_SR_ROW_B0_7 : (ucBank <= 11) ? VF_SR_ROW_B8_11 : (ucBank <= 13) ? VF_SR_ROW_B12_13 : (ucBank == 14) ? VF_SR_ROW_B14 : VF_SR_ROW_B15;

    if(r == s_ucVfRow)
    {
        return 1;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    MCU_FF6D_PROGRAM_OP_CODE = VF_OP_PP;
    s_ucVfRow = r;
    return VfuWrsr(r);
}

#pragma place bank(14)
static void VfuProtect(void)                            // ScalerFlashWRDis for MX25L8006E: WRSR(protect), WRDI; every exit of the write phase
{
    s_ucVfRow = VF_ROW_NONE;
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    (void)VfuWrsr(VF_SR_PROTECTED);                     // the SR read back at the end of the run decides (why 12)
    VfuSet(VF_INST_CMD, VF_OP_WRDI);
    VfuGo(VF_INST_CMD);
    MCU_FF6D_PROGRAM_OP_CODE = VF_OP_NONE;
}

#pragma place bank(14)
static u8 VfuErase(u32 ulA)                             // sector erase of an unprotected bank (VfuSector); 1 = WIP clear within VF_WIP_LIMIT_MS
{
    VfuSet(VF_INST_ERASE, VF_OP_SE);
    MCU_FF64_FLASH_PROG_ISP0 = (u8)(ulA >> VF_BANK_SHIFT);
    MCU_FF65_FLASH_PROG_ISP1 = (u8)(ulA >> VF_PAGE_SHIFT) & VF_PAGE_ADDR_MASK;
    MCU_FF66_FLASH_PROG_ISP2 = 0;
    VfuGo(VF_INST_ERASE);
    return VfuWip(VF_WIP_LIMIT_MS);
}

#pragma place bank(14)
static u8 VfuProgram(u32 ulA, const u8 XD *pucBuf)     // one 256 B page; 1 = programmed (engine idle, WIP clear in time)
{
    u16 XD i;
    u16 XD t;

    if(s_ucVfPp == VF_PP_BYTES)                         // FF7B port: one byte program per write (the SDK path)
    {
        VfFlashAt(ulA);
        for(i = 0; i < VF_PAGE_B; i++)
        {
            AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) = pucBuf[i];
        }
        VfFlashOff();
        return 1;
    }
    t = VfMs();                                         // page engine: 256 B into the program SRAM, one page program (regdb PROGRAM_INSTRUCTION)
    while((MCU_FF6F_PROGRAM_INSTRUCTION & (VF_PROG_BUSY | VF_PROG_BUF_RDY)) != VF_PROG_BUF_RDY)
    {
        if((u16)(VfMs() - t) >= VF_PP_LIMIT_MS)
        {
            return 0;
        }
    }
    MCU_FF64_FLASH_PROG_ISP0 = (u8)(ulA >> VF_BANK_SHIFT);
    MCU_FF65_FLASH_PROG_ISP1 = (u8)(ulA >> VF_PAGE_SHIFT);
    MCU_FF66_FLASH_PROG_ISP2 = 0;
    MCU_FF71_PROGRAM_LENGTH = (u8)(VF_PAGE_B - 1);
    for(i = 0; i < VF_PAGE_B; i++)
    {
        MCU_FF70_PROGRAM_DATA_PORT = pucBuf[i];
    }
    MCU_FF6F_PROGRAM_INSTRUCTION = VF_PROG_BUSY;        // normal mode, page program (bit3 = 0), start
    t = VfMs();
    while((MCU_FF6F_PROGRAM_INSTRUCTION & VF_PROG_BUSY) != 0)
    {
        if((u16)(VfMs() - t) >= VF_PP_LIMIT_MS)
        {
            return 0;
        }
    }
    return VfuWip(VF_PP_LIMIT_MS);
}

#pragma place bank(14)
static void VfuLed(u8 ucOn)                             // power LED pin directly (led.c is in a bank that may be mid-rewrite)
{
    AWTO_LED_PIN(ucOn);
}

#pragma place bank(14)
static void VfuHalt(void)                               // image write failed after an erase: the image is mixed; stay here (WDT poked, LED slow blink) for ISP rescue
{
    for(;;)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
        VfuLed((u8)(((VfMs() / VF_LED_SLOW_MS) & 1) ^ 1));
    }
}

#pragma place bank(14)
static u8 VfuEntry(void)                                // header entry of sector s_usVfSec (VfStepEntry without its fail / state side effects)
{
    u16 XD o = VF_H_FIXED + (u16)VF_H_ENTRY * s_usVfSec;
    u8 XD b;
    u8 XD r;

    s_ucVfCur = VF_NO_COPY;
    for(b = 0; b < VF_H_ENTRY; b++)
    {
        r = (u8)((o + b) / VF_PAGE_B);
        if(r != s_ucVfCur)
        {
            if(VfCopyRecord(r, tcVfSyncF, r) == 0)
            {
                return 0;
            }
            s_ucVfCur = r;
        }
        s_aucVfEnt[b] = g_aucAwtoVfPage[(o + b) % VF_PAGE_B];
    }
    s_usVfMask = ((u16)s_aucVfEnt[VF_E_MASK] << 8) | s_aucVfEnt[VF_E_MASK + 1];
    return 1;
}

#pragma place bank(14)
static u8 VfuSame(u32 ulP)                              // 1 = the page at ulP reads back equal to g_aucAwtoVfPage
{
    u16 XD i;

    VfFlashAt(ulP);
    for(i = 0; i < VF_PAGE_B; i++)
    {
        if(AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) != g_aucAwtoVfPage[i])
        {
            break;
        }
    }
    VfFlashOff();
    return (u8)(i == VF_PAGE_B);
}

#pragma place bank(14)
static u8 VfuPage(u32 ulA, u8 p)                        // one non-blank page: record (8 reads / 8 tries / next copy) -> guard -> program -> read-back compare
{
    u32 XD ulP = ulA + ((u32)p << VF_PAGE_SHIFT);
    u16 XD i;

    if(VfCopyRecord(s_usVfRec, tcVfSyncP, (u16)s_aucVfEnt[0] * VF_PAGES_PER_4K + p) == 0)
    {
        return VF_W_WR_LOST;
    }
    s_usVfRec++;
    if(VfGuard(ulP, VF_PAGE_B) == 0)
    {
        return VF_W_GUARD;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    i = VfuProgram(ulP, g_aucAwtoVfPage);
    g_stAwtoVf.usWrPages++;
    VfuLed(g_stAwtoVf.usWrPages & 1);                   // LED toggles per page written
    if(i != 0)
    {
        if(VfuSame(ulP) != 0)
        {
            if(s_ucVfPp == VF_PP_TRY)
            {
                s_ucVfPp = VF_PP_PAGE;                  // first page through the page engine read back equal: proven for the run
            }
            return VF_W_OK;
        }
    }
    if(s_ucVfPp == VF_PP_TRY)
    {
        return VF_W_PP_ENGINE;                          // page engine unproven and failed: VfuSector re-erases, byte path
    }
    g_stAwtoVf.usWrBad++;
    return VF_W_VERIFY;
}

#pragma place bank(14)
static u8 VfuSectorPages(u32 ulA)                       // erase (WIP poll) + the sector's pages; the bank is unprotected
{
    u8 XD p;
    u8 XD w;

    g_stAwtoVf.ucWrFlags |= VF_WR_F_ERASED;
    if(VfuErase(ulA) == 0)
    {
        return VF_W_ERASE;
    }
    s_usVfRec = s_usVfRecBase;
    for(p = 0; p < VF_PAGES_PER_4K; p++)
    {
        if(((s_usVfMask >> p) & 1) != 0)                // blank pages stay erased (checked by the sector CRC)
        {
            w = VfuPage(ulA, p);
            if(w != VF_W_OK)
            {
                return w;
            }
        }
    }
    return VF_W_OK;
}

#pragma place bank(14)
static u8 VfuSector(void)                               // one sector: guard, unprotect (row change only), erase + pages, read-back CRC32; VF_W_* result
{
    u32 XD ulA = (u32)s_aucVfEnt[0] << VF_4K_SHIFT;
    u8 XD p;
    u8 XD w;

    g_stAwtoVf.usWrSector = s_aucVfEnt[0];
    if(VfGuard(ulA, VF_4K_B) == 0)
    {
        return VF_W_GUARD;
    }
    if(s_ucVfWr == VF_MODE_ENGINE)
    {
        g_stAwtoVf.usWrBefore = VfSectorScan(ulA);      // scratch: what the erase must clear (image mode skips it)
    }
    s_usVfRecBase = s_usVfRec;
    s_usVfPg0 = g_stAwtoVf.usWrPages;
    w = (VfuUnprotect((u8)(ulA >> VF_BANK_SHIFT)) != 0) ? VfuSectorPages(ulA) : VF_W_PROTECT;
    if(w == VF_W_PP_ENGINE)
    {
        s_ucVfPp = VF_PP_BYTES;                         // the SDK's FF7B byte path for the rest of the run
        g_stAwtoVf.usWrPages = s_usVfPg0;
        g_stAwtoVf.ucWrFlags |= VF_WR_F_BYTES;
        w = VfuSectorPages(ulA);
    }
    if(w != VF_W_OK)
    {
        return w;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    (void)VfSectorScan(ulA);
    for(p = 0; p < VF_CRC_BYTES; p++)
    {
        if((u8)~s_aucVfCrc[p] != s_aucVfEnt[VF_E_CRC + p])
        {
            return VF_W_VERIFY;
        }
    }
    g_stAwtoVf.usWrSecDone++;
    return VF_W_OK;
}

#pragma place bank(14)
static void VfStepEngine(void)                          // the whole write phase in one call, EA = 0: sectors in header order (boot_last from the host)
{
    u8 XD w = VF_W_OK;
    u8 XD ea;

    if(g_ucFlashType == _FLASH_UNDETECT)
    {
        ScalerFlashDetectFlashType();
    }
    if(g_ucFlashType != _FLASH_MX25L8006E)
    {
        VfFail(VF_W_CHIP);                              // the engine's WRSR rows are this chip's (ScalerCommonNVRamWren_gen.inc)
        return;
    }
    AwtoFlashWrBegin();                                 // in-spec SPI clock for SE / PP / WRSR (bank 12: called while every bank is intact)
    ea = EA;
    EA = 0;
    s_ucVfEa0 = 1;
    s_usVfRec = s_ucVfHdrRec;
    s_ucVfRow = VF_ROW_NONE;
    for(s_usVfSec = 0; (s_usVfSec < s_usVfNsec) && (w == VF_W_OK); s_usVfSec++)
    {
        w = (VfuEntry() == 0) ? VF_W_WR_LOST : VfuSector();
    }
    if(s_ucVfRow != VF_ROW_NONE)
    {
        VfuProtect();                                   // ok or failed: 0x9C before the SR read, the halt or the return
    }
    g_stAwtoVf.ucWrSr = VfuRdsr();
    if((w != VF_W_OK) && (s_ucVfWr == VF_MODE_IMAGE) && ((g_stAwtoVf.ucWrFlags & VF_WR_F_ERASED) != 0))
    {
        g_stAwtoVf.ucWhy = w;
        VfuHalt();                                      // never returns: banks are mixed, nothing outside bank 14 may run
    }
    s_ucVfEa0 = 0;
    EA = ea;
    AwtoFlashWrEnd();
    if((g_stAwtoVf.ucWrFlags & VF_WR_F_BYTES) != 0)
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_PP_BYTES, g_stAwtoVf.usWrSector);
    }
    if(w == VF_W_OK)
    {
        g_stAwtoVf.ucWrFlags |= VF_WR_F_VERIFIED;
        if((g_stAwtoVf.ucWrSr & VF_SR_PROT_MASK) != VF_SR_PROTECTED)
        {
            w = VF_W_PROTECT;
        }
        else
        {
            g_stAwtoVf.ucWrFlags |= VF_WR_F_PROTECTED;
        }
    }
    if(w != VF_W_OK)
    {
        VfFail(w);
        return;
    }
    VfFinish();
}

#pragma place bank(14)
void AwtoVfWriteStart(BYTE ucMode)                      // test cmds AWTO_TC_VFWRITE.. : pre-validate, then write (VF_MODE_*)
{
    u8 XD n;

    if((s_ucVfState != VF_S_IDLE) || (ucMode < VF_MODE_SDK) || (ucMode > VF_MODE_ENGINE))
    {
        return;
    }
    s_ucVfWr = ucMode;
    s_ulVfLimit = VF_RUN_LIMIT_MS;
    g_ucAwtoFlashIgn = 0;
    g_ucAwtoFlashMode = 1;                              // before the pre-pass: no mode set may unfreeze the frame between check and write
    for(n = 0; n < VF_PORTS; n++)
    {
        s_aucVfPort[n] = g_pucAwtoPortSt[n];
    }
    s_ucVfLed = 0;
    s_ucVfPp = VF_PP_TRY;
    VfuLed(1);
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_FM_ON, 0);
    AwtoVfStart();
    if((s_ucVfState != VF_S_IDLE) && ((AWTO_XB(AWTO_R_WATCHDOG_TIMER) & AWTO_F_WATCHDOG_TIMER_SF_HLT_WDT_EN) == 0))
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_WDT, 0);
        VfFail(VF_W_WDT);                               // the WDT would count a 200 ms erase halt against its 200.1 ms warning (docs/watchdog.md wd8)
    }
}

#pragma place bank(14)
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

#pragma place bank(14)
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
        else
        {
            VfFinish();
        }
    }
}

#pragma place bank(14)
void AwtoVfPoll(void)                                   // main pass (entry point: called from bank 5, keeps its address)
{
    u8 XD n;

    if((g_stAwtoVf.ucGo != 0) && (s_ucVfState == VF_S_IDLE))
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
