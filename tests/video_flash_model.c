/* Host harness for fw/test/video_flash.c (awto-ddc#403 stage 1): decode one copy of a block-1 memory dump.
 * usage: video_flash_model DUMP COPY COPIES   (DUMP = stored bytes in memory order)
 * stdout: "L status" for the ladder, then "R k status tag crc-ok-page-hex" per record (page hex only when status 0).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "video_flash.c"

#define CAP_BURSTS 777600UL
static unsigned char *mem;

u8 vf_burst(u32 burst, u8 *dst)
{
    if (burst >= CAP_BURSTS) return 0;
    for (unsigned j = 0; j < VF_BURST_B; j++)          /* MCU_DC returns the halves swapped: memory holds them pre-swapped (format 2) */
        dst[j] = mem[burst * VF_BURST_B + (j + VF_BURST_B / 2) % VF_BURST_B];
    return 1;
}

int main(int argc, char **argv)
{
    static const u8 sync_p[4] = {'A', 'W', 'V', 'P'}, sync_f[4] = {'A', 'W', 'V', 'F'};
    unsigned long copies, stride, base;
    unsigned c, k, nrec, hlen, nsec, i, p, m;
    u8 pg[VF_PAGE_B], hdr[4096];
    u16 tag;
    u8 st;
    FILE *f;
    if (argc != 4) return 2;
    f = fopen(argv[1], "rb");
    mem = malloc(CAP_BURSTS * VF_BURST_B);
    if (!f || fread(mem, 1, CAP_BURSTS * VF_BURST_B, f) != CAP_BURSTS * VF_BURST_B) return 2;
    fclose(f);
    c = (unsigned)atoi(argv[2]);
    copies = (unsigned long)atoi(argv[3]);
    stride = CAP_BURSTS / copies / 3 * 3;
    base = c * stride;
    st = vf_ladder(base);
    printf("L %d\n", st);
    if (st) return 0;
    for (k = 0, nrec = 1; k < nrec; k++) {              /* header records; nrec known after record 0 */
        st = vf_record(base + VF_LADDER_BURSTS + (unsigned long)k * VF_REC_BURSTS, sync_f, &tag, pg);
        printf("R %u %d %u\n", k, st, st ? 0 : tag);
        if (st) return 0;
        memcpy(hdr + k * VF_PAGE_B, pg, VF_PAGE_B);
        if (k == 0) {
            hlen = (hdr[14] << 8) | hdr[15];
            nrec = (hlen + VF_PAGE_B - 1) / VF_PAGE_B;
        }
    }
    nsec = (hdr[10] << 8) | hdr[11];
    for (i = 0; i < nsec; i++) {
        u8 *e = hdr + 16 + 7 * i;
        m = (e[1] << 8) | e[2];
        for (p = 0; p < 16; p++) {
            if (!(m >> p & 1)) continue;
            st = vf_record(base + VF_LADDER_BURSTS + (unsigned long)k * VF_REC_BURSTS, sync_p, &tag, pg);
            printf("R %u %d %u ", k, st, st ? 0 : tag);
            if (!st) for (unsigned x = 0; x < VF_PAGE_B; x++) printf("%02x", pg[x]);
            printf("\n");
            k++;
        }
    }
    return 0;
}
