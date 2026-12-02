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
#define VfuErase                VFW_N(VfuErase)
#define VfuProgram              VFW_N(VfuProgram)
#define VfuHalt                 VFW_N(VfuHalt)
#define VfuEntry                VFW_N(VfuEntry)
#define VfuPage                 VFW_N(VfuPage)
#define VfuSector               VFW_N(VfuSector)
#define VfuResult               VFW_N(VfuResult)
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
#define VF_INST_GO              0x01                    // FF60 bit0: start; the MCU halts until the SPI command ends
#define VF_PAGE_ADDR_MASK       0xF0                    // FF65: sector address bits 15:12
#define VF_CKCON_MOVX           (_BIT2 | _BIT1 | _BIT0)
#define VF_FF60(x)              { CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MCU_SLOW_CYCLE; MCU_FF60_COMMON_INST_EN = (x); \
                                  CKCON = (CKCON & ~VF_CKCON_MOVX) | _CKCON_MOVX_DEFAULT_CYCLE; }      // MCU_SET_BYTE_WITH_CKCON without its constant branch (W126)
#define VF_DDR_STALL_TICKS      AWTO_DDRN_STALL_MS      // EA = 0: Timer2 overflows (1 ms) polled through TF2
#define VF_LED_SLOW_MS          500                     // halt: LED toggles every 500 ms (1 Hz slow blink, Dan 2026-12-02)
#define VF_SOFT_RESET           _BIT1                   // MCU_FFEE sof_rst (regdb; as AwtoWdtBite / the host's ISP 0xEE <- 0x02)

static const u8 CD tcVfSyncP[4] = {'A', 'W', 'V', 'P'};
static const u8 CD tcVfSyncF[4] = {'A', 'W', 'V', 'F'};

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
    u8 XD a;

    while((VF_RB(AWTO_R_MCU_DC_CMD_A) & AWTO_F_MCU_DC_CMD_A_DDR_A_CMD) != 0)
    {
        if((u16)(VfMs() - ulT) >= VF_DDR_STALL_TICKS)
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
    u8 XD j;

    while((VF_RB(AWTO_R_MCU_DC_READ_FLAG_A) & AWTO_DDRN_READ_FLAG) == 0)
    {
        if((u16)(VfMs() - ulT) >= VF_DDR_STALL_TICKS)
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
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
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
    u8 XD c;
    u8 XD t;
    u8 XD st;
    u16 XD usGot;

    for(c = 0; c < VF_COPIES; c++)
    {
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
    return (u8)(((ulA + usLen) <= VFW_IMG_END) && (((ulA + usLen) <= VF_OWN_LO) || (ulA >= VF_OWN_HI)));
}

static void VfFlashAt(u32 ulA)                          // FF7B data port at ulA, auto-increment (ScalerFlashRead)
{
    AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_CTRL) |= (AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_ADDR_AUTO_INC | AWTO_F_ACCESS_FLASH_DATA_CTRL_ACCESS_FLASH_EN);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_0) = (u8)(ulA >> VF_BANK_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_1) = (u8)(ulA >> VF_PAGE_SHIFT);
    AWTO_XB(AWTO_R_ACCESS_FLASH_ADDR_2) = (u8)ulA;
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
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
        if((u16)(VfMs() - t) >= usLimit)
        {
            return 0;
        }
    }
    return 1;
}

static u8 VfuUnprotect(void)                            // block protect stays off (Dan 2026-12-02): one WRSR(0) only if SR has BP / SRWD set
{
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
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

static u8 VfuErase(u32 ulA)                             // sector erase; 1 = WIP clear within VF_WIP_LIMIT_MS
{
    VfuSet(VF_INST_ERASE, VF_OP_SE);
    MCU_FF64_FLASH_PROG_ISP0 = (u8)(ulA >> VF_BANK_SHIFT);
    MCU_FF65_FLASH_PROG_ISP1 = (u8)(ulA >> VF_PAGE_SHIFT) & VF_PAGE_ADDR_MASK;
    MCU_FF66_FLASH_PROG_ISP2 = 0;
    VfuGo(VF_INST_ERASE);
    return VfuWip(VF_WIP_LIMIT_MS);
}

static void VfuProgram(u32 ulA, const u8 XD *pucBuf)   // one 256 B page through the FF7B port (one byte program per write, the SDK path);
{                                                       // the page engine (FF70 / FF6F prog_en) from the MCU hung unit 3 (#403, #415)
    u16 XD i;

    VfFlashAt(ulA);
    for(i = 0; i < VF_PAGE_B; i++)
    {
        AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) = pucBuf[i];
    }
    VfFlashOff();
}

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
    u16 XD i;

    if(VfCopyRecord(g_stAwtoVfw.usRec, tcVfSyncP, usTag) == 0)
    {
        return VF_W_WR_LOST;
    }
    g_stAwtoVfw.usRec++;
    if(VfOk(ulP, VF_PAGE_B) == 0)
    {
        return VF_W_GUARD;
    }
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    VfuProgram(ulP, g_aucAwtoVfPage);
    g_stAwtoVf.usWrPages++;
    AWTO_LED_PIN(g_stAwtoVf.usWrPages & 1);             // LED toggles per page written (led.c is in a bank that may be mid-rewrite)
    VfFlashAt(ulP);
    for(i = 0; i < VF_PAGE_B; i++)
    {
        if(AWTO_XB(AWTO_R_ACCESS_FLASH_DATA_PORT) != g_aucAwtoVfPage[i])
        {
            break;
        }
    }
    VfFlashOff();
    if(i == VF_PAGE_B)
    {
        return VF_W_OK;
    }
    g_stAwtoVf.usWrBad++;
    return VF_W_VERIFY;
}

static u8 VfuSector(void)                               // one sector: guard, erase (WIP poll), pages, read-back CRC32; VF_W_* result
{
    u8 XD s = g_stAwtoVfw.aucEnt[0];
    u32 XD ulA = (u32)s << VF_4K_SHIFT;
    u8 XD p;
    u8 XD w;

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
    g_stAwtoVf.ucWrFlags |= VF_WR_F_ERASED;
    if(VfuErase(ulA) == 0)
    {
        return VF_W_ERASE;
    }
    for(p = 0; p < VF_PAGES_PER_4K; p++)
    {
        if(((g_stAwtoVfw.usMask >> p) & 1) != 0)        // blank pages stay erased (checked by the sector CRC)
        {
            w = VfuPage(ulA + ((u32)p << VF_PAGE_SHIFT), (u16)s * VF_PAGES_PER_4K + p);
            if(w != VF_W_OK)
            {
                return w;
            }
        }
    }
    AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
    (void)VfSectorScan(ulA);
    for(p = 0; p < VF_CRC_BYTES; p++)
    {
        if((u8)~g_stAwtoVfw.aucCrc[p] != g_stAwtoVfw.aucEnt[VF_E_CRC + p])
        {
            return VF_W_VERIFY;
        }
    }
    g_stAwtoVf.usWrSecDone++;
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
    for(i = 0; i < VFW_RES_N; i++)
    {
        c ^= p[i];
    }
    g_stAwtoVfRes.ucCheck = c;
}

static void VfuHalt(void)                               // image write failed after an erase: banks are mixed, stay here (WDT poked, LED slow blink) for ISP rescue
{
    VfuResult(1);
    for(;;)
    {
        AWTO_WDT_FEED(AWTO_WDT_S_VFENGINE);
        AWTO_LED_PIN((u8)(((VfMs() / VF_LED_SLOW_MS) & 1) ^ 1));
    }
}

static u8 VfRun(void)                                   // write phase, EA = 0: sectors in header order (boot_last from the host)
{
    u8 XD w;
    u8 XD ea = EA;

    EA = 0;
    g_stAwtoVfw.ucEa0 = 1;
    g_stAwtoVf.ucWrCopy = tcVfwDesc[VFW_D_COPY];
    g_stAwtoVfw.usRec = g_stAwtoVfw.ucHdrRec;
    w = (VfuUnprotect() != 0) ? VF_W_OK : VF_W_PROTECT;
    for(g_stAwtoVfw.usSec = 0; (g_stAwtoVfw.usSec < g_stAwtoVfw.usNsec) && (w == VF_W_OK); g_stAwtoVfw.usSec++)
    {
        w = (VfuEntry() == 0) ? VF_W_WR_LOST : VfuSector();
    }
    MCU_FF6D_PROGRAM_OP_CODE = VF_OP_NONE;
    g_stAwtoVf.ucWrSr = VfuRdsr();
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
