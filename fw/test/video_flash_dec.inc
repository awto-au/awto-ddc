/* Flash-in-video record decoder (awto-ddc#403; format 2: docs/video-flash-design.md 3a). Included by video_flash.c (host model / cycle probe,
 * VF_HOST) and vf_engine.inc (both writer copies: names renamed per copy; vf_raw / vf_hdr = g_stAwtoVfw fields).
 * Format 2: level k sent as 16k + 8, so a stored byte's high nibble is the level (margin +-7); bursts arrive in data order (the host
 * pre-swaps the MCU_DC halves); per-record check = Fletcher-16 (host-computed trailer). vf_burst(): one burst, 0 = read-flag timeout. */
enum { VF_OK, VF_TIMEOUT, VF_CRC, VF_SYNC, VF_TAG, VF_LADDER, VF_RANGE };
enum { VF_BURST_B = 16, VF_REC_BURSTS = 34, VF_LADDER_BURSTS = 3, VF_NLEV = 16, VF_PAGE_B = 256,
       VF_HDR_B = 8, VF_CHK_BURSTS = VF_REC_BURSTS - 1, VF_CHAN = 3, VF_NIB = 0xF0 };

extern u8 vf_burst(u32 burst, u8 XD *dst16);

#ifndef VF_SHARED_STATE
static u8 XD vf_raw[VF_BURST_B];
static u8 XD vf_hdr[VF_HDR_B];                  /* sync 4, tag 2, ~tag 2 */
#endif

#include "video_flash_crctab.inc"

/* CRC-32/ISO-HDLC, state = 4 bytes big endian (c[0] MSB), byte-wise tables (sector read-back, header): no 32-bit shifts on the 8051 */
#define VF_CRC_STEP(c, by) do { u8 DL x_ = (u8)((c)[3] ^ (by)); (c)[3] = (c)[2] ^ vf_t3[x_]; (c)[2] = (c)[1] ^ vf_t2[x_]; \
                                (c)[1] = (c)[0] ^ vf_t1[x_]; (c)[0] = vf_t0[x_]; } while (0)
/* Fletcher-16 sum mod 255 in 8 bits: end-around carry (255 == 0, folded at the end) */
#define VF_F16_ADD(s, by) do { (s) += (by); if ((s) < (u8)(by)) (s)++; } while (0)

/* ladder of the copy at burst `at` (48 bytes = 16 grey pixels): a check only. VF_LADDER = not ascending per channel (no ladder),
 * VF_RANGE = ascending but some high nibble != its level (wrong range / dither) */
u8 vf_ladder(u32 at)
{
    u8 DL prev[VF_CHAN];
    u8 DL j, k = 0, ch = 0, i, bad = 0;
    for (i = 0; i < VF_LADDER_BURSTS; i++) {
        if (!vf_burst(at + i, vf_raw)) return VF_TIMEOUT;
        for (j = 0; j < VF_BURST_B; j++) {
            u8 DL v = vf_raw[j];
            if (k && v <= prev[ch]) return VF_LADDER;
            if ((v >> 4) != k) bad = 1;
            prev[ch] = v;
            if (++ch == VF_CHAN) { ch = 0; k++; }
        }
    }
    return bad ? VF_RANGE : VF_OK;
}

/* record at burst b; pg = 256 B buffer; *tag = page tag. Image byte = (s0 & 0xF0) | (s1 >> 4) */
u8 vf_record(u32 b, const u8 CD *sync, u16 XD *tag, u8 XD *pg)
{
    u8 DL s1 = 0, s2 = 0, i, j, by;
    u8 DL got[2] = {0, 0};
    u8 XD *DL dst;
    for (i = 0; i < VF_REC_BURSTS; i++) {
        if (!vf_burst(b + i, vf_raw)) return VF_TIMEOUT;
        dst = i == 0 ? vf_hdr : pg + (u16)(i - 1) * (VF_BURST_B / 2);
        for (j = 0; j < VF_BURST_B; j += 2) {
            by = (u8)((vf_raw[j] & VF_NIB) | (vf_raw[j + 1] >> 4));
            if (i < VF_CHK_BURSTS) {
                VF_F16_ADD(s1, by);
                VF_F16_ADD(s2, s1);
                dst[j >> 1] = by;
            } else if (j < 4) {
                got[j >> 1] = by;
            }
        }
    }
    if (s1 == 0xFF) s1 = 0;
    if (s2 == 0xFF) s2 = 0;
    if (got[0] != s2 || got[1] != s1) return VF_CRC;
    for (i = 0; i < 4; i++)
        if (vf_hdr[i] != sync[i]) return VF_SYNC;
    *tag = ((u16)vf_hdr[4] << 8) | vf_hdr[5];
    if ((u16)(*tag ^ (((u16)vf_hdr[6] << 8) | vf_hdr[7])) != 0xFFFF) return VF_TAG;
    return VF_OK;
}
