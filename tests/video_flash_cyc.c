/* Cycle / size probe of tests/video_flash_dec.c on the DW8051 core (scripts/video_flash_fw_cost.py). Not firmware.
 * VF_V: 0 empty, 1 ladder, 2 34 x vf_burst, 3 ladder + record. vf_burst here = 16 MOVX byte copies from XDATA (stand-in for the MCU_DC read).
 */
#include "video_flash_dec.c"

#define DDR_BURSTS (VF_LADDER_BURSTS + VF_REC_BURSTS)
#include "ddr_data.h"                 /* generated: `__xdata u8 ddr[] = {...}` (ladder + one page record, stored bytes of a clean frame) */
__xdata u8 page[VF_PAGE_B];
__xdata u8 result[4];
__xdata u8 done;
static const u8 __code sync_p[4] = {'A', 'W', 'V', 'P'};

u8 vf_burst(u32 burst, u8 __xdata *dst)
{
    const u8 __xdata *s = ddr + (u16)burst * VF_BURST_B;
    u8 i;
    for (i = 0; i < VF_BURST_B; i++) dst[i] = s[i];
    return 1;
}

void main(void)
{
    u16 tag = 0;
#if VF_V == 2
    u8 i;
#endif
#if VF_V == 1
    result[0] = vf_ladder(0);
#elif VF_V == 2
    static __xdata u8 tmp[VF_BURST_B];
    for (i = 0; i < VF_REC_BURSTS; i++) vf_burst(VF_LADDER_BURSTS + i, tmp);
#elif VF_V == 3
    result[0] = vf_ladder(0);
    result[1] = vf_record(VF_LADDER_BURSTS, sync_p, &tag, page);
    result[2] = (u8)(tag >> 8);
    result[3] = (u8)tag;
#endif
    (void)tag;
    result[0] |= 0;
    done = 1;
    for (;;) ;
}
