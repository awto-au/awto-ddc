/* Flash-in-video decode loop (awto-ddc#403; format: docs/video-flash-design.md 3a) + the read-only pre-validate of the staged frame (stage 3).
 * ONE text for three builds: the firmware (bank 14), the host model tests (gcc, VF_HOST, tests/video_flash_model.c) and the cycle probe (tests/video_flash_cyc.c).
 * Platform provides vf_burst(): one MCU_DC burst (halves already in memory order), 0 = read-flag timeout; retries live there.
 * Streaming: 34 bursts -> 8 B tag / 256 B payload straight into the caller's page buffer / CRC32 on the fly. The buffer is
 * only valid after VF_OK. Level decode = 4 compares against the per-channel midpoints of the ladder.
 */
#ifndef VF_HOST
#include "UserCommonInclude.h"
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
/* ---- firmware part: read-only pre-validate of the staged flash frame (#403 stage 3). Writes NOTHING to flash.
 * Host: freeze the capture, test cmd AWTO_TC_VFLASH; result = g_stAwtoVf (map symbol) + one sync-log line per outcome (fw/awto/sync.tsv, id AWTO_SYNC_EV_VFLASH).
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
#define VF_TRIES                8                       // Dan Q2 2026-12-02: re-reads per spot
#define VF_COPIES               7
#define VF_UNITS_PER_BURST      2
#define VF_NO_COPY              0xFF
#define VF_SECTOR_B             4096
#define VF_PAGES_PER_SECTOR     16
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

enum { VF_S_IDLE, VF_S_ORIENT, VF_S_HDR, VF_S_ENTRY, VF_S_PAGE, VF_S_DONE };
enum { VF_ST_IDLE, VF_ST_RUN, VF_ST_OK, VF_ST_FAIL };
enum { VF_W_OK, VF_W_NOT_FROZEN, VF_W_HEADER, VF_W_LOST, VF_W_SECTOR, VF_W_STALL, VF_W_ORIENT };
#define VF_EV_HEADER            1                       // sync lines: arg
#define VF_EV_PAGES_OK          2
#define VF_EV_ALT               3
#define VF_EV_LOST              4
#define VF_EV_SEC_OK            5
#define VF_EV_SEC_BAD           6
#define VF_EV_MS                7
#define VF_EV_REFUSED           8
#define VF_EV_BURST_RETRY       9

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
    WORD usSecOk;                                       // sectors whose CRC32 matches the header table
    WORD usSecBad;
    WORD usBurstRetry;                                  // MCU_DC reads repeated after a timeout
    WORD usMs;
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
static u8 VfRead1(u32 ulUnit, u8 XD *dst)               // one MCU_DC read, 0 = idle / flag timeout (AWTO_DDRN_STALL_MS)
{
    u32 XD ulT = AwtoMs();
    u8 XD j;

    while((VF_RB(AWTO_R_MCU_DC_CMD_A) & AWTO_F_MCU_DC_CMD_A_DDR_A_CMD) != 0)
    {
        if((AwtoMs() - ulT) >= AWTO_DDRN_STALL_MS)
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
    ulT = AwtoMs();
    while((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) == 0)
    {
        if((AwtoMs() - ulT) >= AWTO_DDRN_STALL_MS)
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
    u32 XD ulD = (s_ucVfFlip != 0) ? (u32)(VF_LINES - 1 - burst / VF_LINE_BURSTS) * VF_LINE_BURSTS + burst % VF_LINE_BURSTS : burst;
    u8 XD t;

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
static void VfFinish(void)
{
    g_stAwtoVf.usMs = (WORD)(AwtoMs() - s_ulVfT0);
    if(g_stAwtoVf.ucWhy == VF_W_OK)
    {
        if(g_stAwtoVf.usLost != 0)
        {
            g_stAwtoVf.ucWhy = VF_W_LOST;
        }
        else if((g_stAwtoVf.usSecBad != 0) || (g_stAwtoVf.usSecOk != s_usVfNsec))
        {
            g_stAwtoVf.ucWhy = VF_W_SECTOR;
        }
    }
    g_stAwtoVf.ucState = (g_stAwtoVf.ucWhy == VF_W_OK) ? VF_ST_OK : VF_ST_FAIL;
    if((g_stAwtoVf.ucWhy == VF_W_HEADER) || (g_stAwtoVf.ucWhy == VF_W_NOT_FROZEN) || (g_stAwtoVf.ucWhy == VF_W_ORIENT))
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_REFUSED, g_stAwtoVf.ucWhy);
    }
    else
    {
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_HEADER, g_stAwtoVf.usSectors);
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_PAGES_OK, g_stAwtoVf.usPagesOk);
        AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_SEC_OK, g_stAwtoVf.usSecOk);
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
            AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_SEC_BAD, g_stAwtoVf.usSecBad);
        }
    }
    AwtoSyncPush(AWTO_SYNC_EV_VFLASH, VF_EV_MS, g_stAwtoVf.usMs);
    s_ucVfState = VF_S_IDLE;
    g_stAwtoVf.ucSeq++;
}

#pragma place bank(14)
static void VfFail(u8 ucWhy)
{
    g_stAwtoVf.ucWhy = ucWhy;
    VfFinish();
}

#pragma place bank(14)
void AwtoVfStart(void)                                  // test cmd AWTO_TC_VFLASH (or ucGo = 1)
{
    u8 XD *p = (u8 XD *)&g_stAwtoVf;
    u8 XD i;

    g_stAwtoVf.ucGo = 0;
    for(i = 4; i < sizeof(g_stAwtoVf); i++)             // keep ucGo / ucSeq / ucState / ucWhy position: counters only
    {
        p[i] = 0;
    }
    g_stAwtoVf.ucWhy = VF_W_OK;
    g_stAwtoVf.ucState = VF_ST_RUN;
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
    if(vf_ladder(0) != VF_OK)
    {
        s_ucVfFlip = 1;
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

    if(((s_usVfMask >> p) & 1) != 0)
    {
        if(VfCopyRecord(s_usVfRec, tcVfSyncP, (u16)s_aucVfEnt[0] * VF_PAGES_PER_SECTOR + p) != 0)
        {
            VfCrcPage(g_aucAwtoVfPage, 0);
            g_stAwtoVf.usPagesOk++;
        }
        else
        {
            s_ucVfBroken = 1;
        }
        s_usVfRec++;
    }
    else
    {
        VfCrcPage(0, VF_PAGE_BLANK_FILL);
    }
    s_ucVfPage++;
    if(s_ucVfPage == VF_PAGES_PER_SECTOR)
    {
        for(i = 0; i < VF_CRC_BYTES; i++)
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
void AwtoVfPoll(void)                                   // main pass: VF_RECORDS_PER_PASS records per call
{
    u8 XD n;

    if((g_stAwtoVf.ucGo != 0) && (s_ucVfState == VF_S_IDLE))
    {
        AwtoVfStart();
    }
    for(n = 0; (n < VF_RECORDS_PER_PASS) && (s_ucVfState != VF_S_IDLE); n++)
    {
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
        else
        {
            VfFinish();
        }
    }
}
#endif
