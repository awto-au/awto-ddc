/* Flash-in-video: interface between the main firmware (video_flash.c) and the two writer copies (vf_writer_a.c bank 14, vf_writer_b.c bank 13),
 * awto-ddc#403 "dual writer". One engine source (vf_engine.inc) compiled twice; each copy writes every image sector except its own bank.
 * Copy = 16 B descriptor at 0x2800 of its bank, entry AwtoVfw_<X> right after it. fw_build (scripts/vf_writer.py) patches len / tag / CRC32 and
 * main's expected CRC32 per copy: a copy runs only if its bytes + its bank's common copy equal this build's (stale copy = refused). */
#ifndef VIDEO_FLASH_H
#define VIDEO_FLASH_H

#define VFW_BASE                0x2800                  // copy zone: first banked address (chip_mem common_end)
#define VFW_ZONE                0x2800                  // zone 0x2800-0x4FFF (10 KB, ends at a 4 KB sector boundary; #415)
#define VFW_DESC_B              16
#define VFW_D_MAGIC             0                       // descriptor: 'A' 'W' 'V' 'W'
#define VFW_D_COPY              4                       // VFW_COPY_*
#define VFW_D_BANK              5
#define VFW_D_LEN               6                       // copy bytes from 0x2800, big endian (fw_build)
#define VFW_D_TAG               8                       // CRC32 of this header (interface revision; fw_build)
#define VFW_D_CRC               12                      // CRC32 over bank common [0, 0x2800) + descriptor [0, 12) + copy [16, len) (fw_build)
#define VFW_MAGIC0              'A'
#define VFW_MAGIC1              'W'
#define VFW_MAGIC2              'V'
#define VFW_MAGIC3              'W'
#define VFW_COPY_A              0
#define VFW_COPY_B              1
#define VFW_COPY_NONE           0xFF
#define VFW_A_BANK              14
#define VFW_B_BANK              13
#define VFW_IMG_END             0xF0000UL               // image = banks 0-14; bank 15 (settings, manifest, scratch) never in an image run
#define VFW_SCRATCH             0xF8000UL               // stage 4 scratch sector (bank 15 page 8): the only target of a scratch run
#define VFW_MANIFEST            0xFD000UL               // device manifest sector (scripts/flash_manifest.py MANIFEST_ADDR): image runs, last listed sector only
#define VFW_MAN_COMMIT          0xFDF00UL               // its commit page (COMMIT_AT): 'AWOK' programmed last; blank = no valid manifest
#define VFW_MAN_BANK            0x0F                    // VFW_MANIFEST address bits 23..16 / 15..12 (the copy's guard compares bytes)
#define VFW_MAN_HI              0xD0
#define VFW_4K                  4096U
/* entry ops (AwtoVfw_<X>(op)); arguments / results in g_stAwtoVfw + g_stAwtoVf, page payload in g_aucAwtoVfPage */
#define VFW_OP_ORIENT           0                       // ladder of copy 0 at DDR line 0 or 1079: sets ucFlip; VF_OK or not
#define VFW_OP_RECORD           1                       // record usK of the first copy that delivers it (sync ucSync, tag usTag): 1 = ok
#define VFW_OP_RUN              2                       // write phase, EA = 0: every listed sector; image runs end in a reset (VFW_RES_*)
#define VFW_SYNC_P              0
#define VFW_SYNC_F              1
#define VFW_RUN_IMAGE           0
#define VFW_RUN_SCRATCH         1
#define VFW_PG_TEXT             "flash write: sector "  // progress row (#416): text, then "k / n"
#define VFW_PG_PRE              20
#define VFW_PG_DIG              12                      // '0'..'9', '/', ' '
#define VFW_PG_N                30                      // cells written per update (the rest of the row padded with spaces)
#define VFW_GO_RUN              0x01                    // g_stAwtoVf.ucGo: start a check run
#define VFW_GO_VERIFY           0x80                    // ... with a write cmd: full pre-pass (every record) before the erase; default off (Dan 2026-12-02)
#define VFW_GO_ARM_SHIFT        1                       // test cmd AWTO_TC_VFARM: ucGo bits 3..1 = the armed run (0 image A, 1 image B, 2 scratch A,
#define VFW_GO_ARM_MASK         0x0E                    // 3 scratch B, 4 scratch SDK path), bit 7 verify; 0 = image A, no verify

enum { VF_W_OK, VF_W_NOT_FROZEN, VF_W_HEADER, VF_W_LOST, VF_W_SECTOR, VF_W_STALL, VF_W_ORIENT,
       VF_W_GUARD, VF_W_WR_LOST, VF_W_ERASE, VF_W_VERIFY, VF_W_NSEC, VF_W_PROTECT, VF_W_TIME, VF_W_WDT, VF_W_CHIP, VF_W_COPY, VF_W_RANGE, VF_W_NOFRAME };    // ucWhy
#define VF_WR_F_ERASED          0x01                    // ucWrFlags (0x02 was the post-erase blank check: dropped, the read-back CRC32 catches a bad erase)
#define VF_WR_F_VERIFIED        0x04
#define VF_WR_F_SR_OPEN         0x08                    // SR read back after the run: BP / SRWD clear, WIP clear
#define VF_WR_F_BYTES           0x10                    // the page engine failed on the run's first page: erased again, FF7B byte path after (#415)
#define VF_WR_F_WRSR            0x20                    // the run found BP set and wrote SR = 0 (once)
#define VF_WR_F_RETRY           0x40                    // a sector failed its read-back once: erased again, rewritten (byte path, records from copy 1 on; #485)
enum { VF_ST_IDLE, VF_ST_RUN, VF_ST_OK, VF_ST_FAIL };   // g_stAwtoVf.ucState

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
    BYTE ucWrCopy;                                      // writer copy of the run (VFW_COPY_*)
    BYTE ucAOk;                                         // 1 = copy A (bank 14) is this build's (checked before every dispatch)
    BYTE ucBOk;                                         // 1 = copy B (bank 13) is this build's
} StAwtoVf;

typedef struct                                          // engine state + op arguments: one XDATA struct shared by both copies
{
    BYTE aucRaw[16];                                    // one MCU_DC burst
    BYTE aucHdr[8];                                     // record head: sync 4, tag 2, ~tag 2
    DWORD ulB;                                          // vf_burst: last encoded burst (0xFFFFFFFF = none), its DDR burst and column
    DWORD ulD;
    WORD usCol;
    BYTE ucFlip;                                        // 1 = memory line L holds encoded line 1079 - L
    BYTE ucLad;                                         // copy whose ladder passed its check last
    BYTE ucEa0;                                         // 1 = EA off: ms from TF2 polls
    WORD usTick;
    WORD usK;                                           // VFW_OP_RECORD: record index, tag, sync
    WORD usTag;
    BYTE ucSync;
    BYTE ucRun;                                         // VFW_OP_RUN: VFW_RUN_*, header records, sectors
    BYTE ucHdrRec;
    WORD usNsec;
    WORD usSec;                                         // run state
    WORD usRec;
    WORD usRecBase;
    WORD usMask;
    BYTE aucEnt[7];
    BYTE aucCrc[4];
    BYTE ucCur;
    BYTE aucAd[4];                                      // MCU_DC address bytes last written (ucAdOk = valid)
    BYTE ucAdOk;
    BYTE ucPf;                                          // 1 = read of DDR burst ulPfD issued ahead
    DWORD ulPfD;
    DWORD ulPfEnd;                                      // first encoded burst after the record being read (0 = no read ahead)
    DWORD ulEaUnits;                                    // EA = 0 time: watchdog-counter gaps summed at every poke, x 8.938 us (AWTO_STALL_UNIT_NS)
    BYTE ucPgOn;                                        // progress row (AwtoConVfRow, latched before EA = 0): 1 = draw it
    BYTE ucPgRot;                                       // 1 = OSD rotated 180: cells written backwards from usPgAddr
    BYTE ucPgB0;                                        // OSD cell byte 0 / 2 of the row's style
    BYTE ucPgB2;
    WORD usPgAddr;                                      // font-select SRAM word of the first cell written
    BYTE aucPgPre[VFW_PG_PRE];                          // glyphs of VFW_PG_TEXT
    BYTE aucPgDig[VFW_PG_DIG];                          // glyphs of "0123456789/ "
    BYTE aucPgBuf[VFW_PG_N];                            // the row being written
    BYTE ucC0;                                          // frame copy a record read starts at (sector retry: 1, #485)
    BYTE ucByte;                                        // 1 = FF7B byte path for this sector (sector retry, #485)
} StAwtoVfw;

typedef struct                                          // no-init run result (AWTO_VFRES_ADDR): written by the copy before its reset, reported by the next boot
{
    BYTE ucMagic;                                       // VFW_RES_MAGIC
    BYTE ucCopy;
    BYTE ucWhy;                                         // VF_W_*
    BYTE ucFlags;                                       // VF_WR_F_*
    BYTE ucSr;
    BYTE ucSeq;                                         // g_stAwtoVf.ucSeq of the run
    WORD usSecDone;
    WORD usPages;
    BYTE ucHalt;                                        // 1 = written by the halt after a failed image write (only seen after ISP / power cycle)
    WORD usMs;                                          // EA = 0 write phase, ms (watchdog-counter sum, flash halts included)
    BYTE ucCheck;                                       // VFW_RES_SEED ^ bytes 0..12
} StAwtoVfRes;
#define VFW_RES_MAGIC           0x57                    // 'W' = record version 2 (the magic byte is the version)
#define VFW_RES_MAGIC_V1        0x56                    // 'V' = version 1 (images up to 67f7cd10), same 14 B layout: read and reported too
#define VFW_RES_SEED            0x5A
#define VFW_RES_N               13                      // bytes under ucCheck

extern __xdata StAwtoVf g_stAwtoVf;
extern __xdata StAwtoVfw g_stAwtoVfw;
extern __xdata BYTE g_aucAwtoVfPage[256];
extern __xdata __at(AWTO_VFRES_ADDR) StAwtoVfRes g_stAwtoVfRes;
extern BYTE AwtoVfw_A(BYTE ucOp);
extern BYTE AwtoVfw_B(BYTE ucOp);
#endif
