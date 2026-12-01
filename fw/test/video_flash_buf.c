#include "UserCommonInclude.h"

// Page buffer of the flash-in-video pre-validate (fw/test/video_flash.c): a module of its own so its XDATA area (256 B) fits the largest free hole.
__xdata BYTE g_aucAwtoVfPage[256];
