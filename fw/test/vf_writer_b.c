// Flash-in-video writer copy B (awto-ddc#403 dual writer): bank 13 at 0x2800, writes every image sector except bank 13. Body: vf_engine.inc.
#define VFW_SUF                 _B
#define VFW_COPY                VFW_COPY_B
#define VFW_OWN_BANK            VFW_B_BANK
#include "vf_engine.inc"
