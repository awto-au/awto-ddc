/* Firmware-shaped model of the flash-over-video decode loop (awto-ddc#403 stage 1; format: docs/video-flash-design.md 3a).
 * Host (gcc) and DW8051 (sdcc) from the same text; not linked into the firmware (the updater is stage 3+).
 * Platform provides vf_burst(): one MCU_DC burst (halves already in memory order), 0 = read-flag timeout; retries live there.
 * Streaming: 34 bursts -> 8 B tag / 256 B payload straight into the caller's page buffer / CRC32 on the fly. The buffer is
 * only valid after VF_OK. Level decode = 4 compares against the per-channel midpoints of the ladder.
 */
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

#include "video_flash_crctab.h"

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
