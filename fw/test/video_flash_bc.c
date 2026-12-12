#include "UserCommonInclude.h"

// Writer copy check state (fw/test/video_flash.c VfBcRun, #466): a module of its own, so video_flash keeps its XDATA slot.
__xdata BYTE g_ucAwtoVfBc;                  // boot check: phase | copy B bit | seq held bit (VF_BC_*), 0 = done
__xdata DWORD g_ulAwtoVfBcA;                // next flash byte
__xdata WORD g_usAwtoVfBcN;                 // bytes left in the phase
__xdata BYTE g_aucAwtoVfBcD[16];            // descriptor of the copy being checked (VFW_DESC_B)
