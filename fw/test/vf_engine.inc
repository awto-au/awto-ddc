/* Flash-in-video writer copy (awto-ddc#403 dual writer): included by vf_writer_a.c (bank 14) and vf_writer_b.c (bank 13), which set
 * VFW_SUF (name suffix), VFW_COPY and VFW_OWN_BANK. Pinned at 0x2800 of its bank (scripts/sdcc_layout.py ZONES); calls only its own code and
 * the common area (every other bank may be mid-rewrite). Guard: image runs write banks 0-14 except VFW_OWN_BANK, scratch runs 0xF8000 only. */
#include "UserCommonInclude.h"
#include "ScalerCommonFunctionInclude.h"                // MCU_FF6x / FF7x, CKCON cycles
#include "video_flash.h"
#define XD __xdata
#define CD __code
#define DL __data
typedef unsigned char u8;
typedef unsigned int u16;
typedef unsigned long u32;

/* per-copy names: the bank map keys chunks by name, so every symbol of the two modules differs */
#define VFW_N3(x, s)            x##s
#define VFW_N2(x, s)            VFW_N3(x, s)
#define VFW_N(x)                VFW_N2(x, VFW_SUF)
#define vf_t0                   VFW_N(vf_t0)
#define vf_t1                   VFW_N(vf_t1)
#define vf_t2                   VFW_N(vf_t2)
#define vf_t3                   VFW_N(vf_t3)
#define vf_ladder               VFW_N(vf_ladder)
#define vf_record               VFW_N(vf_record)
#define vf_burst                VFW_N(vf_burst)
#define tcVfwDesc               VFW_N(tcVfwDesc)
#define tcVfSyncP               VFW_N(tcVfSyncP)
#define tcVfSyncF               VFW_N(tcVfSyncF)
#define VfReg                   VFW_N(VfReg)
#define VfMs                    VFW_N(VfMs)
#define VfIssue                 VFW_N(VfIssue)
#define VfTake                  VFW_N(VfTake)
#define VfCopyRecord            VFW_N(VfCopyRecord)
#define VfFlashAt               VFW_N(VfFlashAt)
#define VfFlashOff              VFW_N(VfFlashOff)
#define VfSectorScan            VFW_N(VfSectorScan)
#define VfOk                    VFW_N(VfOk)
#define VfuSet                  VFW_N(VfuSet)
#define VfuGo                   VFW_N(VfuGo)
#define VfuRdsr                 VFW_N(VfuRdsr)
#define VfuWip                  VFW_N(VfuWip)
#define VfuUnprotect            VFW_N(VfuUnprotect)
#define VfuProgram              VFW_N(VfuProgram)
#define VfuSwap                 VFW_N(VfuSwap)
#define VfuAddr                 VFW_N(VfuAddr)
#define VfuPort                 VFW_N(VfuPort)
#define VfuEraseAt              VFW_N(VfuEraseAt)
#define VfuErase(a)             (VfuAddr(a), VfuEraseAt())      // sector erase of the sector holding a
#define VfuHalt                 VFW_N(VfuHalt)
#define VfuEntry                VFW_N(VfuEntry)
#define VfuPage                 VFW_N(VfuPage)
#define VfuSector               VFW_N(VfuSector)
#define VfuSectorTry            VFW_N(VfuSectorTry)
#define VfuResult               VFW_N(VfuResult)
#define VfFeed                  VFW_N(VfFeed)
#define VfFeedEnd               VFW_N(VfFeedEnd)
#define VfGap                   VFW_N(VfGap)
#define VfuNum                  VFW_N(VfuNum)
#define VfuProgress             VFW_N(VfuProgress)
#define VfOrient                VFW_N(VfOrient)
#define VfRun                   VFW_N(VfRun)
#define AwtoVfw                 VFW_N(AwtoVfw)

#define VF_SHARED_STATE
#define vf_raw                  g_stAwtoVfw.aucRaw
#define vf_hdr                  g_stAwtoVfw.aucHdr

/* descriptor first in the zone (sdcc_layout ZONES order); len / tag / CRC patched by fw_build (scripts/vf_writer.py) */
const u8 CD tcVfwDesc[VFW_DESC_B] = {VFW_MAGIC0, VFW_MAGIC1, VFW_MAGIC2, VFW_MAGIC3, VFW_COPY, VFW_OWN_BANK, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};

#include "video_flash_dec.inc"

#define VF_PORT_B_OFF           (AWTO_R_MCU_DC_CMD_B - AWTO_R_MCU_DC_CMD_A)     // port B registers = port A + this (ddr_draw.c)
#define VF_RB(reg)              AWTO_XB((reg) + VF_PORT_B_OFF)
#define VF_LINES                1080                    // memory lines of block 1
#define VF_LINE_BURSTS          720                     // 1440 units / 2 (CAP_M1_LINE_STEP 0x5A0)
#define VF_TRIES                8                       // Dan Q2 2026-12-02: re-reads per spot
#define VF_COPIES               7
#define VF_UNITS_PER_BURST      2
#define VF_NO_COPY              0xFF
#define VF_NO_BURST             0xFFFFFFFFUL
#define VF_PAGES_PER_4K         16
#define VF_BLANK                0xFF
#define VF_H_FIXED              16                      // header blob: sector table offset, entry size (docs/video-flash-design.md 3a)
#define VF_H_ENTRY              7
#define VF_E_MASK               1
#define VF_E_CRC                3
#define VF_CRC_INIT             0xFF
#define VF_CAP_BURSTS           777600UL                // block 1: 1080 lines x 720 bursts
#define VF_STRIDE               (VF_CAP_BURSTS / VF_COPIES / 3 * 3)     // copy start, whole pixels
#define VF_CRC_BYTES            4
#define VF_4K_SHIFT             12
#define VF_BANK_SHIFT           16
#define VF_PAGE_SHIFT           8
#define VF_OWN_LO               ((u32)VFW_OWN_BANK << VF_BANK_SHIFT)
#define VF_OWN_HI               (VF_OWN_LO + 0x10000UL)
#define VF_OP_RDSR              0x05                    // MX25L8006E op codes (datasheet command table)
#define VF_OP_WRSR              0x01
#define VF_OP_SE                0x20
#define VF_OP_PP                0x02
#define VF_OP_NONE              0xFF                    // FF61 / FF6D idle value the SDK leaves
#define VF_SR_WIP               0x01
#define VF_SR_PROT_MASK         0x9C                    // SRWD | BP2..0
#define VF_SR_OPEN              0x00                    // block protect off (Dan 2026-12-02): the address guard is the protection
#define VF_WRSR_LIMIT_MS        50                      // tW max 40 ms (MX25L8006E) x 1.25: WIP poll after a WRSR
#define VF_WIP_LIMIT_MS         250                     // tSE max 200 ms (MX25L8006E) x 1.25: WIP poll after the erase; expiry stops the run
#define VF_INST_WRSR            0x68                    // FF60 com_inst 011 (write after WREN), 1 byte written (ScalerFlashSetWRSR)
#define VF_INST_ERASE           0xB8                    // com_inst 101 erase, 3 address bytes (ScalerFlashErasePage)
#define VF_INST_RDSR            0x42                    // com_inst 010 read, 1 byte read (ScalerFlashReadSR)
#define VF_INST_WREN            0x20                    // FF60 com_inst 001 write, 0 data bytes: the op code alone
#define VF_OP_WREN              0x06                    // MX25L8006E WREN
#define VF_PP_LIMIT_MS          4                       // tPP max 3 ms (MX25L8006E) x 1.25: WIP poll after a page program; expiry = page failed
#define VF_PROG_EN              _BIT5                   // FF6F prog_en (regdb PROGRAM_INSTRUCTION)
#define VF_PROG_WIN             0xE000                  // the page engine's data: XDATA 0xE000.. (SDK _XDATA_MAP_ACCESS; #415); no
                                                        // writer XDATA may sit under it (vf_writer.py PROG_WIN, gate vfdual; #427)
#define VF_PPC_CRUMB            (AWTO_BLK_ADDR + 0)     // #415 page path breadcrumbs (bl-knob no-init bytes, survive a WDT reset): step
#define VF_PPC_PAGE             (AWTO_BLK_ADDR + 1)     // FF65 right after the page program (address middle byte)
#define VF_PPC_FF6F             (AWTO_BLK_ADDR + 2)     // FF6F right after the start
#define VF_PPC_OK               (AWTO_BLK_ADDR + 3)     // 1 = WIP clear in time
#define VF_PPC_BAD              (AWTO_BLK_ADDR + 4)     // read-back bytes that differ (256 = 0)
enum { VF_PPC_SWAP_IN = 0xC1, VF_PPC_WREN, VF_PPC_START, VF_PPC_SWAP_OUT, VF_PPC_WIP, VF_PPC_VERIFY, VF_PPC_DONE };
#define VF_PAGE_ADDR_MASK       0xF0                    // FF65: sector address bits 15:12
#define VF_INST_GO              0x01                    // FF60 bit0: start; the MCU halts until the SPI command ends
#define VF_CKCON_MOVX           (_BIT2 | _BIT1 | _BIT0)
#define VF_FF60(x)              { CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MCU_SLOW_CYCLE; MCU_FF60_COMMON_INST_EN = (x); \
                                  CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_DEFAULT_CYCLE; }      // MCU_SET_BYTE_WITH_CKCON without its constant branch (W126)
#define VF_DDR_STALL_TICKS      AWTO_DDRN_STALL_MS      // EA = 0: Timer2 overflows (1 ms) polled through TF2
#define VF_LED_SLOW_MS          500                     // halt: LED toggles every 500 ms (1 Hz slow blink, Dan 2026-12-02)
#define VF_SOFT_RESET           _BIT1                   // MCU_FFEE sof_rst (regdb; as AwtoWdtBite / the host's ISP 0xEE <- 0x02)
#define VF_PG_SLASH             10                      // aucPgDig: '0'..'9', '/', ' '
#define VF_PG_SP                11
#define VF_OSD_MSB              0x7F                    // OSD_ADR_PORT_MSB osd_addr_msb [6:0] (regdb)
#define VF_POKE_UNITS           5594                    // EA = 0 poke period 50 ms / 8.938 us: a gap far below the WDT reset (N x 586 ms), one truncated unit per 50 ms
#define VF_UNIT_X16_US          143                     // 16 watchdog units = 16 x 8.938 us (AWTO_STALL_UNIT_NS)

static const u8 CD tcVfSyncP[4] = {'A', 'W', 'V', 'P'};
static const u8 CD tcVfSyncF[4] = {'A', 'W', 'V', 'F'};

static u16 VfGap(void)                                  // watchdog units (8.938 us) the latched counters hold; 0xFFFF = a CNT3 wrap or more
{
    if((AWTO_XFR(AWTO_R_WATCHDOG_CNT1_VALUE) & AWTO_F_WATCHDOG_CNT1_VALUE_WDT_CNT1_VALUE) != 0)
    {
        return 0xFFFF;
    }
    return ((u16)(AWTO_XFR(AWTO_R_WATCHDOG_CNT3_VALUE) & AWTO_F_WATCHDOG_CNT3_VALUE_WDT_CNT3_H_VALUE) << 9) |
           ((u16)AWTO_XFR(AWTO_R_WATCHDOG_CNT23_VALUE) << 1) | (AWTO_XFR(AWTO_R_WATCHDOG_CNT2_VALUE) >> 7);
}

static void VfFeedEnd(void)                             // poke + add the gap it ended (WDT counters run on the crystal through the flash halts,
{                                                       // Timer2 / the ms clock do not: #416)
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    g_stAwtoVfw.ulEaUnits += VfGap();
}

static void VfFeed(void)                                // EA = 0: poke only every VF_POKE_UNITS, so the per-poke truncation (one unit) stays < 0.02 %
{
    if(g_stAwtoVfw.ucEa0 == 0)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
        return;
    }
    MCU_FFEB_WDT_TEST = (MCU_FFEB_WDT_TEST & (u8)~_BIT7) | _BIT3;       // latch the counters without a clear (as AwtoWdtIrq)
    if(VfGap() >= VF_POKE_UNITS)
    {
        VfFeedEnd();
    }
}

#if !defined(AWTO_VF_PP_PROBE)                         // probe builds: no progress row, the probe takes its room
static u8 VfuNum(u8 i, u16 v)                           // decimal glyphs of v (< 1000) into the progress row from cell i; next cell
{
    u8 XD d[3];
    u8 XD n = 0;

    do
    {
        d[n++] = (u8)(v % 10);
        v /= 10;
    }
    while((v != 0) && (n < 3));
    while(n != 0)
    {
        g_stAwtoVfw.aucPgBuf[i++] = g_stAwtoVfw.aucPgDig[d[--n]];
    }
    return i;
}

static void VfuProgress(void)                           // "flash write: sector k / n" into the latched console row (AwtoConVfRow), plain OSD port writes
{
    u8 XD i;
    u8 XD j;

    if(g_stAwtoVfw.ucPgOn == 0)
    {
        return;
    }
    for(i = 0; i < VFW_PG_PRE; i++)
    {
        g_stAwtoVfw.aucPgBuf[i] = g_stAwtoVfw.aucPgPre[i];
    }
    i = VfuNum(i, g_stAwtoVfw.usSec + 1);
    g_stAwtoVfw.aucPgBuf[i++] = g_stAwtoVfw.aucPgDig[VF_PG_SP];
    g_stAwtoVfw.aucPgBuf[i++] = g_stAwtoVfw.aucPgDig[VF_PG_SLASH];
    g_stAwtoVfw.aucPgBuf[i++] = g_stAwtoVfw.aucPgDig[VF_PG_SP];
    i = VfuNum(i, g_stAwtoVfw.usNsec);
    while(i < VFW_PG_N)
    {
        g_stAwtoVfw.aucPgBuf[i++] = g_stAwtoVfw.aucPgDig[VF_PG_SP];
    }
    AWTO_XFR(AWTO_R_OSD_WRITE_OPTION) = (AWTO_XFR(AWTO_R_OSD_WRITE_OPTION) & (u8)~(AWTO_F_OSD_WRITE_OPTION_BYTESEL | AWTO_F_OSD_WRITE_OPTION_SRAM_SEL)) |
                                        _OSD_BYTEALL | _OSD_SRAM;      // ScalerOsdAddrSet(_OSD_SRAM, _OSD_BYTEALL, ...)
    AWTO_XFR(AWTO_R_OSD_ADR_PORT_MSB) = (AWTO_XFR(AWTO_R_OSD_ADR_PORT_MSB) & (u8)~VF_OSD_MSB) | ((u8)(g_stAwtoVfw.usPgAddr >> 8) & VF_OSD_MSB);
    AWTO_XFR(AWTO_R_OSD_ADR_PORT_LSB) = (u8)g_stAwtoVfw.usPgAddr;
    for(j = 0; j < VFW_PG_N; j++)                       // B0 B1 B2 per cell, the address steps by itself (osd_tc_cells); rotated: last cell first
    {
        AWTO_OSD_PORT(g_stAwtoVfw.ucPgB0);
        AWTO_OSD_PORT(g_stAwtoVfw.aucPgBuf[(g_stAwtoVfw.ucPgRot != 0) ? (VFW_PG_N - 1 - j) : j]);
        AWTO_OSD_PORT(g_stAwtoVfw.ucPgB2);
    }
}
#else
#undef VfuProgress
#define VfuProgress()
#endif

static void VfReg(void)                                 // before every command: LEN, late flag (ddr_note path of hostnote.c, port B)
{
    VF_RB(AWTO_R_MCU_DC_LEN_A) = VF_UNITS_PER_BURST;
    if((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) != 0)
    {
        (void)VF_RB(AWTO_R_MCU_DC_DATABUF_R_00_A);
    }
}

static u16 VfMs(void)                                   // ms: AwtoMs (common), or with EA = 0 the Timer2 overflows seen here (TF2 polled, cleared)
{
    if(g_stAwtoVfw.ucEa0 == 0)
    {
        return (u16)AwtoMs();
    }
    if(TF2 != 0)
    {
        TF2 = 0;
        g_stAwtoVfw.usTick++;
    }
    return g_stAwtoVfw.usTick;
}

static u8 VfIssue(u32 ulUnit)                           // read command for ulUnit (port idle first); address bytes only when changed (MCU_DC: no auto-increment)
{
    u16 XD ulT = VfMs();
    u16 XD d;
    u8 XD a;

    while((VF_RB(AWTO_R_MCU_DC_CMD_A) & AWTO_F_MCU_DC_CMD_A_DDR_A_CMD) != 0)
    {
        d = (u16)(VfMs() - ulT);
        if(d != 0)
        {
            VfFeed();                                   // the 50 ms bound is over the 44.6 ms WDT warning (docs/watchdog.md; #435 bite)
        }
        if(d >= VF_DDR_STALL_TICKS)
        {
            VF_RB(AWTO_R_MCU_DC_CMD_A) = 0;             // NOP: a command that never completes must not block the next try (#392)
            g_stAwtoVfw.ucAdOk = 0;
            return 0;
        }
    }
    VfReg();
    a = (u8)(ulUnit >> 24);
    if((g_stAwtoVfw.ucAdOk == 0) || (a != g_stAwtoVfw.aucAd[0]))
    {
        VF_RB(AWTO_R_MCU_DC_ADDR_H_A) = a;
        g_stAwtoVfw.aucAd[0] = a;
    }
    a = (u8)(ulUnit >> 16);
    if((g_stAwtoVfw.ucAdOk == 0) || (a != g_stAwtoVfw.aucAd[1]))
    {
        VF_RB(AWTO_R_MCU_DC_ADDR_M_A) = a;
        g_stAwtoVfw.aucAd[1] = a;
    }
    a = (u8)(ulUnit >> 8);
    if((g_stAwtoVfw.ucAdOk == 0) || (a != g_stAwtoVfw.aucAd[2]))
    {
        VF_RB(AWTO_R_MCU_DC_ADDR_L_A) = a;
        g_stAwtoVfw.aucAd[2] = a;
    }
    VF_RB(AWTO_R_MCU_DC_ADDR_A) = (u8)ulUnit;           // changes every burst
    g_stAwtoVfw.ucAdOk = 1;
    VF_RB(AWTO_R_MCU_DC_CMD_A) = AWTO_DDRN_CMD_READ;
    return 1;
}

static u8 VfTake(u8 XD *dst)                            // READ_FLAG within AWTO_DDRN_STALL_MS, then the 16 B out of the buffer; 0 = timeout
{
    u16 XD ulT = VfMs();
    u16 XD d;
    u8 XD j;

    while((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) == 0)
    {
        d = (u16)(VfMs() - ulT);
        if(d != 0)
        {
            VfFeed();                                   // as VfIssue: a read that never lands must not bite (#435)
        }
        if(d >= VF_DDR_STALL_TICKS)
        {
            return 0;
        }
    }
    for(j = 0; j < VF_BURST_B; j++)                     // data order: the host pre-swaps the halves MCU_DC swaps (format 2)
    {
        dst[j] = VF_RB(AWTO_R_MCU_DC_DATABUF_R_00_A + j);
    }
    return 1;
}

u8 vf_burst(u32 burst, u8 XD *dst16)                    // encoded burst -> DDR burst (line flip per VfOrient), VF_TRIES reads
{
    u32 XD ulD;
    u8 XD t;

    if((burst == g_stAwtoVfw.ulB + 1) && (g_stAwtoVfw.ulB != VF_NO_BURST))  // the next burst of a record: no 32-bit divide
    {
        g_stAwtoVfw.ulD++;
        if(++g_stAwtoVfw.usCol == VF_LINE_BURSTS)
        {
            g_stAwtoVfw.usCol = 0;
            if(g_stAwtoVfw.ucFlip != 0)
            {
                g_stAwtoVfw.ulD -= 2UL * VF_LINE_BURSTS;        // flip: the next encoded line is the previous memory line
            }
        }
    }
    else
    {
        g_stAwtoVfw.usCol = (u16)(burst % VF_LINE_BURSTS);
        g_stAwtoVfw.ulD = (g_stAwtoVfw.ucFlip != 0) ? (u32)(VF_LINES - 1 - burst / VF_LINE_BURSTS) * VF_LINE_BURSTS + g_stAwtoVfw.usCol : burst;
    }
    g_stAwtoVfw.ulB = burst;
    ulD = g_stAwtoVfw.ulD;

    for(t = 0; t < VF_TRIES; t++)
    {
        VfFeed();
        if(((g_stAwtoVfw.ucPf != 0) && (g_stAwtoVfw.ulPfD == ulD)) || (VfIssue(ulD * VF_UNITS_PER_BURST) != 0))
        {
            g_stAwtoVfw.ucPf = 0;
            if(VfTake(dst16) != 0)
            {
                if(burst + 1 < g_stAwtoVfw.ulPfEnd)     // the next burst of this record: its read runs while this one is decoded
                {
                    ulD += ((g_stAwtoVfw.usCol + 1 == VF_LINE_BURSTS) && (g_stAwtoVfw.ucFlip != 0)) ? (u32)(1 - 2L * VF_LINE_BURSTS) : 1;
                    g_stAwtoVfw.ulPfD = ulD;
                    g_stAwtoVfw.ucPf = VfIssue(ulD * VF_UNITS_PER_BURST);
                }
                return 1;
            }
        }
        g_stAwtoVfw.ucPf = 0;
        g_stAwtoVf.usBurstRetry++;
    }
    return 0;
}

static u8 VfCopyRecord(u16 usK, const u8 CD *sync, u16 usTag)   // record k of the first copy that delivers it; 1 = ok (payload in g_aucAwtoVfPage)
{
    u8 XD i;
    u8 XD c;
    u8 XD t;
    u8 XD st;
    u16 XD usGot;

    for(i = 0; i < VF_COPIES; i++)
    {
        c = i + g_stAwtoVfw.ucC0;                       // sector retry: start at another copy (#485)
        if(c >= VF_COPIES)
        {
            c -= VF_COPIES;
        }
        if(g_stAwtoVfw.ucLad != c)
        {
            g_stAwtoVfw.ucLad = VF_NO_COPY;
            if(vf_ladder((u32)c * VF_STRIDE) != VF_OK)
            {
                continue;
            }
            g_stAwtoVfw.ucLad = c;
        }
        for(t = 0; t < VF_TRIES; t++)
        {
            g_stAwtoVfw.ulPfEnd = (u32)c * VF_STRIDE + VF_LADDER_BURSTS + (u32)(usK + 1) * VF_REC_BURSTS;   // prefetch inside this record only
            st = vf_record((u32)c * VF_STRIDE + VF_LADDER_BURSTS + (u32)usK * VF_REC_BURSTS, sync, &usGot, g_aucAwtoVfPage);
            g_stAwtoVfw.ulPfEnd = 0;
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

static u8 VfOrient(void)                                // ladder of copy 0 at DDR line 0 (plain) or line 1079 (flip) on port B (#405); VF_W_*
{
    u8 XD r;
    u8 XD q;

    g_stAwtoVfw.ucFlip = 0;
    g_stAwtoVfw.ulB = VF_NO_BURST;
    r = vf_ladder(0);
    if(r != VF_OK)
    {
        g_stAwtoVfw.ucFlip = 1;
        g_stAwtoVfw.ulB = VF_NO_BURST;
        q = vf_ladder(0);
        if(q != VF_OK)
        {
            g_stAwtoVfw.ucLad = VF_NO_COPY;
            return ((r == VF_RANGE) || (q == VF_RANGE)) ? VF_W_RANGE : VF_W_ORIENT;
        }
    }
    g_stAwtoVfw.ucLad = 0;
    return VF_W_OK;
}

static u8 VfOk(u32 ulA, u16 usLen)                      // address guard (compile-time ranges): 1 = [ulA, ulA + usLen) may be written by this copy
{
    if(g_stAwtoVfw.ucRun == VFW_RUN_SCRATCH)
    {
        return (u8)((ulA >= VFW_SCRATCH) && ((ulA + usLen) <= (VFW_SCRATCH + VFW_4K)));
    }
    if(((u8)(ulA >> VF_BANK_SHIFT) == VFW_MAN_BANK) && (((u8)(ulA >> VF_PAGE_SHIFT) & VF_PAGE_ADDR_MASK) == VFW_MAN_HI))
    {
        return (u8)(g_stAwtoVfw.usSec + 1 == g_stAwtoVfw.usNsec);     // device manifest (callers stay inside one sector): last listed sector only
    }
    return (u8)(((ulA + usLen) <= VFW_IMG_END) && (((ulA + usLen) <= VF_OWN_LO) || (ulA >= VF_OWN_HI)));
}

static void VfuAddr(u32 ulA)                            // FF64-66: address of an erase / page program
{
    MCU_FF64_FLASH_PROG_ISP0 = (u8)(ulA >> VF_BANK_SHIFT);
    MCU_FF65_FLASH_PROG_ISP1 = (u8)(ulA >> VF_PAGE_SHIFT);
    MCU_FF66_FLASH_PROG_ISP2 = (u8)ulA;
}

static void VfuPort(void)                               // FF7B port at the FF64-66 address (VfuAddr)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) |= (AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_ADDR_AUTO_INC | AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_0) = MCU_FF64_FLASH_PROG_ISP0;
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_1) = MCU_FF65_FLASH_PROG_ISP1;
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_2) = MCU_FF66_FLASH_PROG_ISP2;
}

static void VfFlashAt(u32 ulA)                          // FF7B data port at ulA, auto-increment (ScalerFlashRead)
{
    VfuAddr(ulA);
    VfuPort();
}

static void VfFlashOff(void)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) &= (u8)~AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN;
}

static u16 VfSectorScan(u32 ulA)                        // whole sector: CRC32 into aucCrc, returns its non-blank byte count
{
    u16 XD i;
    u16 XD n = 0;
    u8 XD b;

    for(i = 0; i < VF_CRC_BYTES; i++)
    {
        g_stAwtoVfw.aucCrc[i] = VF_CRC_INIT;
    }
    VfFlashAt(ulA);
    for(i = 0; i < VFW_4K; i++)
    {
        b = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
        VF_CRC_STEP(g_stAwtoVfw.aucCrc, b);
        if(b != VF_BLANK)
        {
            n++;
        }
    }
    VfFlashOff();
    return n;
}

/* ---- write phase (EA = 0): register-level SDK sequence for MX25L8006E (ScalerFlashErasePage / Write / SetWRSR, ScalerCommonNVRamWren_gen.inc) */
static void VfuSet(u8 ucInst, u8 ucOp)                  // FF60 command type, FF61 op code; arguments go to FF64.. before VfuGo
{
    VF_FF60(ucInst);
    MCU_FF61_COMMON_OP_CODE = ucOp;
}

static void VfuGo(u8 ucInst)                            // start: the MCU halts for the SPI command (SDK: "no need to polling")
{
    VF_FF60(ucInst | VF_INST_GO);
    MCU_FF61_COMMON_OP_CODE = VF_OP_NONE;
}

static u8 VfuRdsr(void)                                 // ScalerFlashReadSR
{
    VfuSet(VF_INST_RDSR, VF_OP_RDSR);
    VfuGo(VF_INST_RDSR);
    return MCU_FF67_COMMON_INST_READ_PORT0;
}

static u8 VfuWip(u16 usLimit)                           // 1 = WIP clear within usLimit ms (TF2 ticks); polls, no fixed wait
{
    u16 XD t = VfMs();

    while((VfuRdsr() & VF_SR_WIP) != 0)
    {
        VfFeed();
        if((u16)(VfMs() - t) >= usLimit)
        {
            return 0;
        }
    }
    return 1;
}

static u8 VfuUnprotect(void)                            // block protect stays off (Dan 2026-12-02): one WRSR(0) only if SR has BP / SRWD set
{
    VfFeed();
    MCU_FF6D_PROGRAM_OP_CODE = VF_OP_PP;                // FF7B byte path gate
    if((VfuRdsr() & VF_SR_PROT_MASK) == 0)
    {
        return 1;
    }
    g_stAwtoVf.ucWrFlags |= VF_WR_F_WRSR;
    PCB_FLASH_WRITE_PROTECT(_FLASH_WRITE_PROTECT_DISABLE);     // ScalerFlashSetWRSR: WP# released around the WRSR
    VfuSet(VF_INST_WRSR, VF_OP_WRSR);
    MCU_FF64_FLASH_PROG_ISP0 = VF_SR_OPEN;
    VfuGo(VF_INST_WRSR);
    PCB_FLASH_WRITE_PROTECT(_FLASH_WRITE_PROTECT_ENABLE);
    return VfuWip(VF_WRSR_LIMIT_MS);
}

static u8 VfuEraseAt(void)                              // sector erase at the FF64-66 address (SE ignores A11..A0); 1 = WIP clear in time
{
    VfuSet(VF_INST_ERASE, VF_OP_SE);
    VfuGo(VF_INST_ERASE);
    return VfuWip(VF_WIP_LIMIT_MS);
}

static void VfuSwap(void)                               // page buffer <-> the page engine's XDATA window, 256 B
{
    u8 i = 0;
    u8 t;

    do
    {
        t = AWTO_XB(VF_PROG_WIN + i);
        AWTO_XB(VF_PROG_WIN + i) = g_aucAwtoVfPage[i];
        g_aucAwtoVfPage[i] = t;
    }
    while(++i != 0);
}

static u8 VfuProgram(void)                              // g_aucAwtoVfPage to the page at FF64-66, then read back; 1 = programmed and equal
{
    u8 i;
    u8 n;
    u8 ok = 1;
    u16 t;
    u8 a0;
    u8 a1;
    u8 a2;
    u8 pp;

#if defined(AWTO_VF_PP_OFF)                             // test build: byte path only, flag 0x10 set from the first page (#415 timing reference)
    g_stAwtoVf.ucWrFlags |= VF_WR_F_BYTES;
#endif
    pp = (u8)(((g_stAwtoVf.ucWrFlags & VF_WR_F_BYTES) == 0) && (g_stAwtoVfw.ucByte == 0));

    if(pp == 0)                                         // fallback: FF7B port, one byte program per write (the SDK path)
    {
        VfuPort();
        i = 0;
        do
        {
            AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) = g_aucAwtoVfPage[i];
        }
        while(++i != 0);
    }
    else                                                // page engine: scratch and image runs (Dan 2026-12-02 21:40)
    {
        a1 = MCU_FF65_FLASH_PROG_ISP1;                  // the engine moves FF64-66 on (#415 run 2: read-back of the next page)
        a2 = MCU_FF66_FLASH_PROG_ISP2;
        a0 = MCU_FF64_FLASH_PROG_ISP0;
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_SWAP_IN;
        VfuSwap();                                      // data from XDATA 0xE000.. (FF70 is ignored with isp_en = 0, #415)
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_WREN;
        VfuSet(VF_INST_WREN, VF_OP_WREN);
        VfuGo(VF_INST_WREN);
        MCU_FF71_PROGRAM_LENGTH = (u8)(VF_PAGE_B - 1);
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_START;
        CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_9_CYCLE; // 9-cycle MOVX start (SDK MCU_SET_BIT_WITH_CKCON); a plain MOVX start hangs (#415)
        MCU_FF6F_PROGRAM_INSTRUCTION |= VF_PROG_EN;     // the MCU halts until the page program ends (prog_en clear, WIP clear: #415)
        CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_DEFAULT_CYCLE;
        AWTO_XB(VF_PPC_FF6F) = MCU_FF6F_PROGRAM_INSTRUCTION;
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_WIP;
        t = VfMs();                                     // program done before the window changes (#415 scratch run 1: swap-back first = page wrong);
        while(((VfuRdsr() & VF_SR_WIP) != 0) && ((u16)(VfMs() - t) < VF_PP_LIMIT_MS))  // no VfFeed here: its poke bytes sit in the window
        {
        }
        ok = (u8)((VfuRdsr() & VF_SR_WIP) == 0);
        AWTO_XB(VF_PPC_OK) = ok;
        AWTO_XB(VF_PPC_PAGE) = MCU_FF65_FLASH_PROG_ISP1;
        MCU_FF64_FLASH_PROG_ISP0 = a0;
        MCU_FF65_FLASH_PROG_ISP1 = a1;
        MCU_FF66_FLASH_PROG_ISP2 = a2;
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_SWAP_OUT;
        VfuSwap();                                      // the live XDATA under the window back
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_VERIFY;
    }
    VfuPort();
    i = 0;
    n = 0;
    do
    {
        if(AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) != g_aucAwtoVfPage[i])
        {
            ok = 0;
            if(n != 0xFF)
            {
                n++;
            }
        }
    }
    while(++i != 0);
    VfFlashOff();
    if(pp != 0)
    {
        AWTO_XB(VF_PPC_BAD) = n;
        AWTO_XB(VF_PPC_CRUMB) = VF_PPC_DONE;
    }
    return ok;
}

#if defined(AWTO_VF_PP_PROBE)
/* #415 test build: ONE byte through the FF6F page engine from the MCU, SDK _XDATA_MAP_ACCESS order (ScalerCommonFlashWrite.c:185-215).
 * AWTO_VF_PP_PROBE: 1 = data via FF70, 9-cycle MOVX start | 3 = data via XDATA 0xE000, 9-cycle | 4 = 0xE000, plain MOVX start.
 * 256 B = VfuProgram. Results in the bl-knob no-init bytes (survive a hardware WDT reset, #415). */
#define VfuPpProbe              VFW_N(VfuPpProbe)
#define VF_PPP_CRUMB            (AWTO_BLK_ADDR + 0)     // last step reached (VF_PPP_C_*)
#define VF_PPP_SR               (AWTO_BLK_ADDR + 1)     // SR after WREN (WEL = bit 1)
#define VF_PPP_FF6F             (AWTO_BLK_ADDR + 2)     // FF6F read right after the start
#define VF_PPP_WIP              (AWTO_BLK_ADDR + 3)     // 1 = WIP clear within VF_PP_LIMIT_MS
#define VF_PPP_BYTE             (AWTO_BLK_ADDR + 4)     // the flash byte read back through FF7B
enum { VF_PPP_C_WREN = 0xB1, VF_PPP_C_DATA, VF_PPP_C_START, VF_PPP_C_POLL, VF_PPP_C_READ, VF_PPP_C_DONE };
#define VF_PPP_VALUE            0xA5

static void VfuPpProbe(u32 ulA)                         // ulA = the erased scratch sector (caller checks)
{
    u8 XD ucKeep = AWTO_XB(VF_PROG_WIN);                // live XDATA under the window

    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_WREN;
    VfuSet(VF_INST_WREN, VF_OP_WREN);
    VfuGo(VF_INST_WREN);
    AWTO_XB(VF_PPP_SR) = VfuRdsr();
    VfuAddr(ulA);
    MCU_FF71_PROGRAM_LENGTH = 0;                        // 1 byte (SDK "Set Data length 1 byte")
    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_DATA;
#if(AWTO_VF_PP_PROBE == 1)
    MCU_FF70_PROGRAM_DATA_PORT = VF_PPP_VALUE;
#else
    AWTO_XB(VF_PROG_WIN) = VF_PPP_VALUE;
#endif
    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_START;
#if(AWTO_VF_PP_PROBE == 4)
    MCU_FF6F_PROGRAM_INSTRUCTION |= VF_PROG_EN;
#else
    CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_9_CYCLE;     // MCU_SET_BIT_WITH_CKCON's 9-cycle branch
    MCU_FF6F_PROGRAM_INSTRUCTION |= VF_PROG_EN;
    CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_DEFAULT_CYCLE;
#endif
    AWTO_XB(VF_PPP_FF6F) = MCU_FF6F_PROGRAM_INSTRUCTION;
    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_POLL;
    AWTO_XB(VF_PPP_WIP) = VfuWip(VF_PP_LIMIT_MS);
    AWTO_XB(VF_PROG_WIN) = ucKeep;
    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_READ;
    VfFlashAt(ulA);
    AWTO_XB(VF_PPP_BYTE) = AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT);
    VfFlashOff();
    AWTO_XB(VF_PPP_CRUMB) = VF_PPP_C_DONE;
}
#endif

static u8 VfuEntry(void)                                // header entry of sector usSec (header records re-read: one page buffer)
{
    u16 XD o = VF_H_FIXED + (u16)VF_H_ENTRY * g_stAwtoVfw.usSec;
    u8 XD b;
    u8 XD r;

    g_stAwtoVfw.ucCur = VF_NO_COPY;
    for(b = 0; b < VF_H_ENTRY; b++)
    {
        r = (u8)((o + b) / VF_PAGE_B);
        if(r != g_stAwtoVfw.ucCur)
        {
            if(VfCopyRecord(r, tcVfSyncF, r) == 0)
            {
                return 0;
            }
            g_stAwtoVfw.ucCur = r;
        }
        g_stAwtoVfw.aucEnt[b] = g_aucAwtoVfPage[(o + b) % VF_PAGE_B];
    }
    g_stAwtoVfw.usMask = ((u16)g_stAwtoVfw.aucEnt[VF_E_MASK] << 8) | g_stAwtoVfw.aucEnt[VF_E_MASK + 1];
    return 1;
}

static u8 VfuPage(u32 ulP, u16 usTag)                   // one non-blank page: record (8 reads / 8 tries / next copy) -> guard -> program -> read-back compare
{
    if(VfCopyRecord(g_stAwtoVfw.usRec, tcVfSyncP, usTag) == 0)
    {
        return VF_W_WR_LOST;
    }
    g_stAwtoVfw.usRec++;
    if(VfOk(ulP, VF_PAGE_B) == 0)
    {
        return VF_W_GUARD;
    }
    VfuAddr(ulP);
    VfFeed();
    g_stAwtoVf.usWrPages++;
    AWTO_LED_PIN(g_stAwtoVf.usWrPages & 1);             // LED toggles per page written (led.c is in a bank that may be mid-rewrite)
    while(VfuProgram() == 0)
    {
        if((g_stAwtoVf.usWrPages != 1) || ((g_stAwtoVf.ucWrFlags & VF_WR_F_BYTES) != 0) || (g_stAwtoVfw.ucByte != 0))
        {
            g_stAwtoVf.usWrBad++;
            return VF_W_VERIFY;
        }
        g_stAwtoVf.ucWrFlags |= VF_WR_F_BYTES;          // the run's first page failed on the page engine: its sector erased again (pages
        if(VfuEraseAt() == 0)                           // before it are blank), this page and the rest of the run by the byte path
        {
            return VF_W_ERASE;
        }
    }
    return VF_W_OK;
}

static u8 VfuSectorTry(u32 ulA);

static u8 VfuSector(void)                               // one sector: guard, then a write try; a read-back failure gets ONE more try (#485)
{
    u8 XD s = g_stAwtoVfw.aucEnt[0];
    u32 XD ulA = (u32)s << VF_4K_SHIFT;
    u8 XD w;
    u16 XD usP;
    u16 XD usB;

    g_stAwtoVf.usWrSector = s;
    if(VfOk(ulA, VFW_4K) == 0)
    {
        return VF_W_GUARD;
    }
    if(g_stAwtoVfw.ucRun == VFW_RUN_SCRATCH)
    {
        g_stAwtoVf.usWrBefore = VfSectorScan(ulA);      // scratch: what the erase must clear (image runs skip it)
    }
    g_stAwtoVfw.usRecBase = g_stAwtoVfw.usRec;
    usP = g_stAwtoVf.usWrPages;
    usB = g_stAwtoVf.usWrBad;
    w = VfuSectorTry(ulA);
    if(w == VF_W_VERIFY)                                // the retry: byte path (no page engine) + records from frame copy 1 on
    {
        g_stAwtoVf.ucWrFlags |= VF_WR_F_RETRY;          // the flag records the failed try; page / bad counts are the retry's
        g_stAwtoVf.usWrPages = usP;
        g_stAwtoVf.usWrBad = usB;
        g_stAwtoVfw.usRec = g_stAwtoVfw.usRecBase;
        g_stAwtoVfw.ucC0 = 1;
        g_stAwtoVfw.ucByte = 1;
        w = VfuSectorTry(ulA);
        g_stAwtoVfw.ucC0 = 0;
        g_stAwtoVfw.ucByte = 0;
    }
    if(w == VF_W_OK)
    {
        g_stAwtoVf.usWrSecDone++;
    }
    return w;
}

static u8 VfuSectorTry(u32 ulA)                         // erase (WIP poll), pages, read-back CRC32; VF_W_* result
{
    u8 XD p;
    u8 XD w;

    g_stAwtoVf.ucWrFlags |= VF_WR_F_ERASED;
    if(VfuErase(ulA) == 0)
    {
        return VF_W_ERASE;
    }
#if defined(AWTO_VF_PP_PROBE)
    if(g_stAwtoVfw.ucRun == VFW_RUN_SCRATCH)            // the guard above limits a scratch run to VFW_SCRATCH
    {
        VfuPpProbe(ulA);
        if(VfuErase(ulA) == 0)                          // erased again: the run then goes on as without the probe
        {
            return VF_W_ERASE;
        }
    }
#endif
    for(p = 0; p < VF_PAGES_PER_4K; p++)
    {
        if(((g_stAwtoVfw.usMask >> p) & 1) != 0)        // blank pages stay erased (checked by the sector CRC)
        {
            w = VfuPage(ulA + ((u32)p << VF_PAGE_SHIFT), (u16)(ulA >> VF_PAGE_SHIFT) + p);
            if(w != VF_W_OK)
            {
                return w;
            }
        }
    }
    VfFeed();
    (void)VfSectorScan(ulA);
    for(p = 0; p < VF_CRC_BYTES; p++)
    {
        if((u8)~g_stAwtoVfw.aucCrc[p] != g_stAwtoVfw.aucEnt[VF_E_CRC + p])
        {
            return VF_W_VERIFY;
        }
    }
    return VF_W_OK;
}

static void VfuResult(u8 ucHalt)                        // no-init run result for the next boot (video_flash.c AwtoVfBoot)
{
    u8 XD *p = (u8 XD *)&g_stAwtoVfRes;
    u8 XD i;
    u8 XD c = VFW_RES_SEED;

    g_stAwtoVfRes.ucMagic = VFW_RES_MAGIC;
    g_stAwtoVfRes.ucCopy = tcVfwDesc[VFW_D_COPY];
    g_stAwtoVfRes.ucWhy = g_stAwtoVf.ucWhy;
    g_stAwtoVfRes.ucFlags = g_stAwtoVf.ucWrFlags;
    g_stAwtoVfRes.ucSr = g_stAwtoVf.ucWrSr;
    g_stAwtoVfRes.ucSeq = g_stAwtoVf.ucSeq;
    g_stAwtoVfRes.usSecDone = g_stAwtoVf.usWrSecDone;
    g_stAwtoVfRes.usPages = g_stAwtoVf.usWrPages;
    g_stAwtoVfRes.ucHalt = ucHalt;
    g_stAwtoVfRes.usMs = g_stAwtoVf.usWrMs;
    for(i = 0; i < VFW_RES_N; i++)
    {
        c ^= p[i];
    }
    g_stAwtoVfRes.ucCheck = c;
}

static void VfuHalt(void)                               // image write failed after an erase: banks are mixed, stay here (WDT poked, LED slow blink) for ISP rescue
{
    VfuResult(1);
    g_stAwtoVf.ucState = VF_ST_FAIL;                    // the host's result poll ends now (0x35 reads XDATA without the MCU), not at its hold limit
    g_stAwtoVf.ucSeq++;
    for(;;)
    {
        VfFeed();
        AWTO_LED_PIN((u8)(((VfMs() / VF_LED_SLOW_MS) & 1) ^ 1));
    }
}

static u8 VfRun(void)                                   // write phase, EA = 0: sectors in header order (boot_last from the host)
{
    u8 XD w;
    u8 XD hlt;
    u8 XD ea = EA;

    EA = 0;
    hlt = AWTO_XB(AWTO_R_WATCHDOG_TIMER) & AWTO_F_WATCHDOG_TIMER_SF_HLT_WDT_EN;
    AWTO_XB(AWTO_R_WATCHDOG_TIMER) &= (u8)~AWTO_F_WATCHDOG_TIMER_SF_HLT_WDT_EN;   // the WDT counts the flash halts now: the sum is the real time
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);                 // the EA = 0 sum starts at this poke
    g_stAwtoVfw.ulEaUnits = 0;
    g_stAwtoVfw.ucEa0 = 1;
    g_stAwtoVf.ucWrCopy = tcVfwDesc[VFW_D_COPY];
    g_stAwtoVfw.usRec = g_stAwtoVfw.ucHdrRec;
    g_stAwtoVfw.ucC0 = 0;
    g_stAwtoVfw.ucByte = 0;
    w = (VfuUnprotect() != 0) ? VF_W_OK : VF_W_PROTECT;
    for(g_stAwtoVfw.usSec = 0; (g_stAwtoVfw.usSec < g_stAwtoVfw.usNsec) && (w == VF_W_OK); g_stAwtoVfw.usSec++)
    {
        VfuProgress();
        w = (VfuEntry() == 0) ? VF_W_WR_LOST : VfuSector();
    }
    MCU_FF6D_PROGRAM_OP_CODE = VF_OP_NONE;
    g_stAwtoVf.ucWrSr = VfuRdsr();
    VfFeedEnd();
    g_stAwtoVf.usWrMs = (u16)(((g_stAwtoVfw.ulEaUnits >> 4) * VF_UNIT_X16_US) / 1000);     // main adds it to the ms clock (VfStepEngine)
    if(w == VF_W_OK)
    {
        g_stAwtoVf.ucWrFlags |= VF_WR_F_VERIFIED;
        if((g_stAwtoVf.ucWrSr & (VF_SR_PROT_MASK | VF_SR_WIP)) != VF_SR_OPEN)
        {
            w = VF_W_PROTECT;
        }
        else
        {
            g_stAwtoVf.ucWrFlags |= VF_WR_F_SR_OPEN;
        }
    }
    if((g_stAwtoVfw.ucRun == VFW_RUN_IMAGE) && ((g_stAwtoVf.ucWrFlags & VF_WR_F_ERASED) != 0))
    {
        g_stAwtoVf.ucWhy = w;                           // the image changed under main: never return into it
        if(w != VF_W_OK)
        {
            VfuHalt();
        }
        VfuResult(0);
        MCU_FFEE_MCU_CLOCK_CONTROL |= VF_SOFT_RESET;    // run end = self-reset into the new image (Dan 2026-12-02); no poke: the WDT is the backstop
        for(;;)
        {
        }
    }
    AWTO_XB(AWTO_R_WATCHDOG_TIMER) |= hlt;              // halts off the WDT again (AwtoVfWriteStart's precondition)
    MCU_FFEB_WDT_TEST = (MCU_FFEB_WDT_TEST & (u8)~_BIT3) | _BIT7;   // a threshold match while EA = 0 (a gap over the warning: halts counted, 50 ms pokes) cleared: no bite capture
    g_stAwtoVfw.ucEa0 = 0;
    EA = ea;
    return w;
}

BYTE AwtoVfw(BYTE ucOp)                                 // the copy's one entry (right after the descriptor): VFW_OP_*
{
    g_stAwtoVfw.ucAdOk = 0;                             // other code may have used port B since the last op
    g_stAwtoVfw.ucPf = 0;
    if(ucOp == VFW_OP_ORIENT)
    {
        return VfOrient();
    }
    if(ucOp == VFW_OP_RECORD)
    {
        return VfCopyRecord(g_stAwtoVfw.usK, (g_stAwtoVfw.ucSync == VFW_SYNC_F) ? tcVfSyncF : tcVfSyncP, g_stAwtoVfw.usTag);
    }
    return VfRun();
}
