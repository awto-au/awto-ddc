#include "ScalerCommonFunctionInclude.h"

// Timer2 snapshot (EA off) and counts since an arbitrary origin: whole ticks x reload period + TH2:TL2 offset.
// A pending TF2 is an overflow whose tick the ISR has not counted yet.
typedef struct
{
    unsigned int usTick;
    unsigned char ucF, ucH, ucL;
} StAwtoT2Snap;

static void AwtoDiagT2Snap(__xdata StAwtoT2Snap *p)
{
    unsigned char ucEa = EA;

    EA = 0;
    do
    {
        p->ucF = TF2;
        p->usTick = d_isr_g_usTimerCounter;
        do
        {
            p->ucH = TH2;
            p->ucL = TL2;
        }
        while(p->ucH != TH2);
    }
    while(p->ucF != TF2);
    EA = ucEa;
}

// Counts from snapshot a to b (tick difference mod 65536, so a d_isr_g_usTimerCounter wrap is harmless).
static unsigned long AwtoDiagT2Diff(__xdata StAwtoT2Snap *a, __xdata StAwtoT2Snap *b, unsigned int usRcap)
{
    unsigned int usTicks = (unsigned int)((b->usTick + b->ucF) - (a->usTick + a->ucF));

    return ((unsigned long)usTicks * (0x10000UL - usRcap)) + (((unsigned int)b->ucH << 8) | b->ucL) - (((unsigned int)a->ucH << 8) | a->ucL);
}

static __xdata StAwtoT2Snap s_stSnapA, s_stSnapB, s_stT3A, s_stT3B;

// Snapshot pair around a body, EA off for the body (<= 100 us: the Timer2 ISR only runs later, TF2 holds one overflow);
// result = raw counts minus the empty snapshot pair, never below 0. Bodies are unrolled: loop overhead would not cancel.
#define AWTO_CAL_RUN(dst, body)                                  \
    do                                                            \
    {                                                             \
        EA = 0;                                                   \
        AwtoDiagT2Snap(&s_stSnapA);                               \
        body;                                                     \
        AwtoDiagT2Snap(&s_stSnapB);                               \
        EA = ucEa;                                                \
        ulD = AwtoDiagT2Diff(&s_stSnapA, &s_stSnapB, usRcap);   \
        (dst) = (ulD > ulOvh) ? (unsigned int)(ulD - ulOvh) : 0;  \
    }                                                             \
    while(0)

#define AWTO_X10(op)    op; op; op; op; op; op; op; op; op; op

static __xdata unsigned long s_ulOvh;
static __xdata unsigned char s_ucEa;            // xdata, not a bit sloc: the direct-RAM holes are full

static void AwtoDiagCalLive(void)               // every boot (us, no wait): the values seen + the empty snapshot pair
{
    s_ucEa = EA;
    isr_g_stAwtoDiag.ucDelay5usN = d_g_ucDelay5usN_Base;
    isr_g_stAwtoDiag.ucRcap2h = RCAP2H;
    EA = 0;
    AwtoDiagT2Snap(&s_stSnapA);
    AwtoDiagT2Snap(&s_stSnapB);
    EA = s_ucEa;
    s_ulOvh = AwtoDiagT2Diff(&s_stSnapA, &s_stSnapB, ((unsigned int)RCAP2H << 8) | RCAP2L);
    isr_g_stAwtoDiag.ucDelayOvh = (s_ulOvh > 0xFF) ? 0xFF : (unsigned char)s_ulOvh;
}

static void AwtoDiagDelayCal(void)              // first boot of an image (#243): ~11 ms of waits + the 4 timed bodies
{
    unsigned long ulD;
    unsigned long ulOvh = s_ulOvh;
    unsigned int usRcap = ((unsigned int)RCAP2H << 8) | RCAP2L;
    unsigned char ucEa = EA;

    ScalerTimerDelayXms(1);                                       // align to a tick edge: the next 10 ticks are exact
    AwtoDiagT2Snap(&s_stSnapA);
    ScalerTimerDelayXms(10);
    AwtoDiagT2Snap(&s_stSnapB);
    isr_g_stAwtoDiag.usDelayXms10 = (unsigned int)((AwtoDiagT2Diff(&s_stSnapA, &s_stSnapB, usRcap)) >> AWTO_DIAG_XMS_SHIFT);

    AWTO_CAL_RUN(isr_g_stAwtoDiag.usDelay5us10, AWTO_X10(DELAY_5US()));
    AWTO_CAL_RUN(isr_g_stAwtoDiag.usDelayXus100, DELAY_XUS(100));
    AWTO_CAL_RUN(isr_g_stAwtoDiag.usDelayXusIsr100, DELAY_XUS_EXINT(100));
    AWTO_CAL_RUN(isr_g_stAwtoDiag.usDelay5usIsr10, AWTO_X10(DELAY_5US_EXINT()));
}

// #243 (Dan 2026-12-12): the result is stored per image (NVRAM item AWTO_NV_DCAL_ID: image id + the 5 words); a boot whose
// image id matches loads it, the others (first boot after a flash, no stored item) measure and store it through the NV gate.
#if((_AWTO_WDT == _ON) && defined(_AWTO_NEW_SETTINGS))
static __xdata unsigned char s_pucCal[AWTO_NV_DCAL_LEN];

static unsigned int AwtoDiagCalWord(unsigned char ucI)
{
    return ((unsigned int)s_pucCal[ucI] << 8) | s_pucCal[ucI + 1];
}

static void AwtoDiagCalPut(unsigned char ucI, unsigned int usV)
{
    s_pucCal[ucI] = (unsigned char)(usV >> 8);
    s_pucCal[ucI + 1] = (unsigned char)usV;
}

#define AWTO_CAL_W(n)   (AWTO_NV_DCAL_ID_LEN + 2 * (n))     // word n of the item

static unsigned char AwtoDiagCalStored(void)    // 1 = this image's stored result is in isr_g_stAwtoDiag
{
    static __xdata unsigned char s_pucId[AWTO_NV_DCAL_ID_LEN];
    unsigned char ucI;
    unsigned char ucSame = 0;

    // no lib memcmp / memset: their DATA parameters don't fit the direct-RAM holes
    if(AwtoManId(s_pucId) == 0)
    {
        for(ucI = 0; ucI < AWTO_NV_DCAL_ID_LEN; ucI++)
        {
            s_pucCal[ucI] = 0;                  // no manifest (blank / mid-install): measure, don't store
        }
        return 0;
    }
    ucSame = AwtoNvDcalLoad(s_pucCal);
    for(ucI = 0; ucI < AWTO_NV_DCAL_ID_LEN; ucI++)
    {
        if(s_pucCal[ucI] != s_pucId[ucI])
        {
            ucSame = 0;
            s_pucCal[ucI] = s_pucId[ucI];       // the id the next store carries
        }
    }
    if(ucSame == 0)
    {
        return 0;
    }
    isr_g_stAwtoDiag.usDelayXms10 = AwtoDiagCalWord(AWTO_CAL_W(0));
    isr_g_stAwtoDiag.usDelay5us10 = AwtoDiagCalWord(AWTO_CAL_W(1));
    isr_g_stAwtoDiag.usDelayXus100 = AwtoDiagCalWord(AWTO_CAL_W(2));
    isr_g_stAwtoDiag.usDelayXusIsr100 = AwtoDiagCalWord(AWTO_CAL_W(3));
    isr_g_stAwtoDiag.usDelay5usIsr10 = AwtoDiagCalWord(AWTO_CAL_W(4));
    return 1;
}

static void AwtoDiagCalSave(void)               // after a measurement: id (from AwtoDiagCalStored) + result; no manifest = not stored
{
    unsigned char ucI;

    for(ucI = 0; (ucI < AWTO_NV_DCAL_ID_LEN) && (s_pucCal[ucI] == 0); ucI++)
    {
    }
    if(ucI == AWTO_NV_DCAL_ID_LEN)
    {
        return;
    }
    AwtoDiagCalPut(AWTO_CAL_W(0), isr_g_stAwtoDiag.usDelayXms10);
    AwtoDiagCalPut(AWTO_CAL_W(1), isr_g_stAwtoDiag.usDelay5us10);
    AwtoDiagCalPut(AWTO_CAL_W(2), isr_g_stAwtoDiag.usDelayXus100);
    AwtoDiagCalPut(AWTO_CAL_W(3), isr_g_stAwtoDiag.usDelayXusIsr100);
    AwtoDiagCalPut(AWTO_CAL_W(4), isr_g_stAwtoDiag.usDelay5usIsr10);
    AwtoNvDcalStore(s_pucCal);
}
#else
#define AwtoDiagCalStored()     0
#define AwtoDiagCalSave()
#endif

// Mark pair 0 / 1 (diag.c, first 1 s tick after sync settles, #436): once per boot; the delay result (stored, or measured on
// the first boot of an image) and usT3Wait64 = the mark pair's length (health). Diag only: the loop counts are compile time, AWTO_DELAY_CNT.
void AwtoDiagT3Mark(unsigned char ucEnd)
{
    if((TR2 == _OFF) || (isr_g_stAwtoDiag.usT3Wait64 != 0))         // as ScalerTimerDelayXms: no tick, no measurement
    {
        return;
    }
    if(ucEnd == 0)
    {
        AwtoSwEvent(AWTO_SW_EV_T3, 0);
        AwtoDiagT2Snap(&s_stT3A);
        if(isr_g_stAwtoDiag.usDelayXms10 == 0)
        {
            AwtoDiagCalLive();
            if(AwtoDiagCalStored() == 0)
            {
                AwtoDiagDelayCal();
                AwtoDiagCalSave();
            }
        }
        return;
    }
    AwtoDiagT2Snap(&s_stT3B);
    AwtoSwEvent(AWTO_SW_EV_T3, 1);
    isr_g_stAwtoDiag.usT3Wait64 = (unsigned int)(AwtoDiagT2Diff(&s_stT3A, &s_stT3B, ((unsigned int)RCAP2H << 8) | RCAP2L) >> AWTO_DIAG_T3_SHIFT);
}
