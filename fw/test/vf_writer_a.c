// Flash-in-video writer copy A (awto-ddc#403 dual writer): bank 14 at 0x2800, writes every image sector except bank 14. Body: vf_engine.inc.
#define VFW_SUF                 _A
#define VFW_COPY                VFW_COPY_A
#define VFW_OWN_BANK            VFW_A_BANK
#include "vf_engine.inc"
