// Private header of the awto OSD screens on the text layer (fw/osd/console.c, con_*.c, console_log.c, log_fmt.c, osd_cards.c,
// info_card.c, selector.c, generated console_txt.c / gpio_txt.c): layout, text ids, the shared row composer.
#ifndef AWTO_CONSOLE_H
#define AWTO_CONSOLE_H
#if(_OSD_TYPE == _REALTEK_2014_OSD)
// awto OSD screens on the text layer: diagnostic console, debug pop-up (#34), message cards (#124), source selector (#134),
// backlight bar (#132), key test (#39), GPIO table (#139), watchdog panel (#131), NVRAM flush line (#151).
extern void osd_tc_open(BYTE ucChars, BYTE ucLines, BYTE ucFont);
extern BYTE osd_tc_map_cells(void);
extern void osd_tc_open_part(BYTE ucPart, BYTE ucChars, BYTE ucLines, BYTE ucFont);
extern void osd_tc_bar(BYTE ucWin, WORD usX0, WORD usY0, WORD usX1, WORD usY1, BYTE ucColour);
extern void osd_tc_place(BYTE ucH, BYTE ucV, BYTE ucBig);
extern void osd_tc_place_corner(WORD usLeft, WORD usBottom, BYTE ucBig);
extern void osd_tc_close(void);
extern void menu_close(void);
extern void osd_font_load(BYTE ucFont);
extern BYTE __xdata osd_cw;
extern BYTE __xdata osd_rh;
extern void osd_tc_viewport(BYTE ucRows);
extern BYTE osd_tc_scroll(BYTE ucFirst);
extern BYTE osd_font_glyph(char c);
extern void osd_tc_cells(BYTE ucRow, BYTE ucCell, BYTE __xdata *pucTiles, BYTE ucN, BYTE ucStyle);
extern BYTE AwtoConWrapBreak(const __xdata char *pcRow, BYTE ucLen, BYTE ucTxt0, BYTE *pucDrop);    // fw/osd/conwrap.c (pure, host-tested)

#ifndef AWTO_HOLD_POPUP
#define AWTO_HOLD_POPUP     0x02                // same value as awto_testcmd.inc (another translation unit)
#endif
#define AWTO_CON_COLS       135                 // console map columns (map limits: see the console block below)
#define AWTO_T_MAXCOLS      (AWTO_CON_COLS - 1) // widest text row: cols 0..COLS-2, the last column = right margin + frame; probe clamped to this
#define AWTO_T_STYLE_TEXT   0
#define AWTO_T_STYLE_ONACC  2
#define AWTO_T_STYLE_ACCENT 3
#define AWTO_T_STYLE_ALERT  4                   // red: an input that is not in the I2C ring; log class error
#define AWTO_T_STYLE_WARN   5                   // sync log colour classes (fw/awto/sync_classes.tsv): warning, timing, boot / flash
#define AWTO_T_STYLE_TIMING 6
#define AWTO_T_STYLE_BOOT   7
#define AWTO_T_STYLE_LOG    8                   // light grey: log class normal (#465); TEXT (green) = class milestone
#define AWTO_FIT_DROP       0                   // console panels: only characters dropped past the panel
#define AWTO_FIT_FRAME      1                   // framed box (card, selector): also text in its last cell, under the frame
#define AWTO_FIT_OFF        2                   // log rows, clipped to the pane by design
// One diagnostic console (AwtoDiagConsole), #144: 135 x 50 shown, Spleen 8x16 at 2x (2160 x 1836 px on the 4K panel).
// Pages: main (power-on, auto-open) = title + sync / power event log, full width; GPIO (#157) = input table + input changes.
// Main page = terminal: lines added at the bottom, the map rolls up (hardware roll-up). GPIO page: key test, debug,
// watchdog below the view (UP / DOWN scroll). Map 135 x 56 + the map B room (#357): rows + 1 + room + cols x rows < 8192 (docs/osd.md);
// 6 rows roll-up room (8 before #357; one map row each to the map B card room, #357 2026-11-27 and the 15-row info card 2026-12-09).
#define AWTO_PANEL_ACTIVE_W_MM  597             // Innolux M280DCA-E3B active width (docs/monitors/panel-innolux-m280dca-e3b.md)
#define AWTO_CON_EDGE_MM    10                  // console box from the left and bottom edges (Dan 2026-11-13)
#define AWTO_CON_EDGE_PX    ((WORD)((DWORD)_PANEL_DH_WIDTH * AWTO_CON_EDGE_MM / AWTO_PANEL_ACTIVE_W_MM))   // 64 px
#define AWTO_CON_ROWS       55                  // map rows (+ the pad row AwtoTextOpen adds)
#define AWTO_OSD_FETCH_END  8192                // map fetch crosses this word wrong ([hw] unit 2, docs/osd/limits.md)
#define AWTO_OSD_FS_END     4096                // fs_base0 / fs_base1: 12 bit
static_assert((AWTO_CON_ROWS + 2) + AWTO_MAPB_WORDS + (WORD)AWTO_CON_COLS * (AWTO_CON_ROWS + 1) < AWTO_OSD_FETCH_END);
static_assert((AWTO_CON_ROWS + 2) + AWTO_MAPB_ROWS + 1 < AWTO_OSD_FS_END);
#define AWTO_VIEW_ROWS      50                  // rows shown at a time; UP / DOWN scroll the view over the map
#define AWTO_CON_PROBE_FONT 2                   // osd_font_load index: Spleen 5x8 (limit probe; gen_font.py FONT_SPECS)
#define AWTO_CON_FONT       AWTO_TEXT_FONT
#define AWTO_LOG_COL        ((d_s_ucConOpen == AWTO_CON_GPIO) ? 62 : 1)    // log pane: main page full width, GPIO page right of the table
#define AWTO_LOG_W_MAIN     (AWTO_T_MAXCOLS - 1)                     // main-page log row (cells, incl. the leading space)
#define AWTO_LOG_W          ((d_s_ucConOpen == AWTO_CON_GPIO) ? 57 : AWTO_LOG_W_MAIN)
#define AWTO_LOG_TIME_W     22                  // AwtoSyncLine time columns on the main console: "uHH:MM:SS.mmm +xxx ms:" (AwtoPutReal, AwtoPutDelta)
#define AWTO_LOG_TXT0       (1 + AWTO_LOG_TIME_W)                   // text column: a wrapped line continues here (gen_awto_sync.py)
#define AWTO_LOG_HDR        2                   // heading row, then lines to the bottom of the view
#define AWTO_LOG_ROW0       (AWTO_LOG_HDR + 1)
#define AWTO_LOG_LINES      (AWTO_VIEW_ROWS - AWTO_LOG_ROW0)
#define AWTO_LOG_FILL_N     (AWTO_CON_ROWS - AWTO_LOG_ROW0)   // lines a console open backfills: one map row each
#define AWTO_LOG_REDRAW_N   ((AWTO_CON_ROWS - AWTO_LOG_ROW0) / 2)   // lines a map-full redraw backfills (2 rows each at most)
#define AWTO_LOG_VIEW_N     (AWTO_VIEW_ROWS - AWTO_LOG_ROW0 - 2)    // backfill under an episode start row drawn first (2 rows at most): all in view
#define AwtoPutNum(v, min)  ((sizeof((v) + 0) <= 2) ? AwtoPutNumW((v), (min)) : AwtoPutNumL((v), (min)))
#define AwtoRowStart()      do { s_pcAwtoRow[0] = ' '; d_s_ucAwtoLen = 1; } while(0)   // rows start one cell in, clear of the frame
//---- user-facing screens: SDK timers and OSD states drive them as before; only the drawing is ours ----
// - Message cards (#124): OsdDispOsdMessage (the SDK body is removed by keil2sdcc), incl. the ACTIVE input-info card.
// - Source selector (#134): one row per board port + Auto. Backlight bar (#132): UP / DOWN with a picture.
#if(!defined(_AWTO_NEW_SETTINGS))
#error "console.c draws on the awto text layer (_AWTO_NEW_SETTINGS)"
#endif

extern BYTE ui_port_state(BYTE ucI);
// Selector rows: Auto, HDMI-1 (D2), HDMI-2 (D3), DP-1 (D1): the old SDK order (Dan 2026-12-08, #137 q1)
extern const __code BYTE tAwtoSrcType[3];     // selector rows: Auto, HDMI-1 (D2), HDMI-2 (D3), DP-1 (D1)
#define AWTO_SRC_PORTS      ((BYTE)sizeof(tAwtoSrcType))
#define AWTO_SRC_ROW_OF(k)  (((k) == 0) ? AWTO_SRC_PORTS : (k))   // port index k (0 = D1) -> selector row, as tAwtoSrcType
#define AWTO_CARD_COLS      28                  // text cells per card row
#define AWTO_CARD_ROW0      2                   // first body row: title, one blank row, then the body
#define AWTO_SRC_STATE_COL  15                  // selector: port state column
#define AWTO_SRC_ROW0       AWTO_CARD_ROW0
#define AWTO_INFO_VAL_COL   13                  // info card: value column
#define AWTO_INFO_MARK      '>'                 // port row cell 1: the input on screen (Dan 2026-12-09, #357)
#define AWTO_INFO_ICON_COL  2                   // port row: icon cells 2..3; the input on screen in text ink, the others dim
#define AWTO_INFO_NAME_COL  4                   // port row: name column, right after the icon (its tile has a 1..3 px right margin)
#define AWTO_INFO_NAME_W    19                  // widest port name: "DisplayPort 1 (DP1)" (AwtoPortNameFull)
#define AWTO_INFO_PST_COL   (AWTO_INFO_NAME_COL + AWTO_INFO_NAME_W + 1)     // port row: state column, one blank after the name
#define AWTO_INFO_PST_W     9                   // widest port state: "no signal"
#define AWTO_INFO_COLS      (AWTO_INFO_PST_COL + AWTO_INFO_PST_W + 1)       // + the frame cell (scripts/osd_fit.py checks every row)
#define AWTO_INFO_ROWS_ACT  9                   // info card, ACTIVE: input, resolution, refresh, pixel clock, colour, link, found by, sync time, firmware
#define AWTO_INFO_ROWS_IDLE 3                   // not ACTIVE: input, status, firmware
#define AWTO_INFO_ROWS_PORTS 3                 // + one row per board port, the input on screen marked (Dan 2026-12-09, #357)
#define AWTO_MSG_ROWS       (AWTO_CARD_ROW0 + 3)                    // message card: message, second line, pad row
static_assert((AWTO_INFO_COLS <= AWTO_MAPB_COLS) && (AWTO_CARD_COLS <= AWTO_MAPB_COLS));      // every map B card fits its room (#357)
static_assert(AWTO_INFO_ROWS_PORTS == AWTO_SRC_PORTS);
static_assert((AWTO_CARD_ROW0 + AWTO_INFO_ROWS_ACT + AWTO_INFO_ROWS_PORTS + 1 <= AWTO_MAPB_ROWS) && (AWTO_MSG_ROWS <= AWTO_MAPB_ROWS));
#define AWTO_WIN_FRAME      0                   // window ids as the awto menu (awto-rtdfw ui.c)
#define AWTO_WIN_INSET      1
#define AWTO_WIN_TITLE      2
#define AWTO_WIN_HL         5
#define AWTO_T_STYLE_DIM    1
#define AWTO_BAR_SURFACE    0                   // osd_tc_bar colours = awto-rtdfw osd.h AWTO_BAR_SURFACE / AWTO_BAR_ACCENT
#define AWTO_BAR_ACCENT     1

// Fixed texts: one table, read only by AwtoCardTxtN (a constant read through a pointer sits in its reader's bank, awto-sdcc#39).
#define AWTO_CT_INPUT       0
#define AWTO_CT_AUTO        1
#define AWTO_CT_DP          2
#define AWTO_CT_HDMI        3
#define AWTO_CT_PORT        4
#define AWTO_CT_STATE       5                   // + ui_port_state: no cable, no signal, ready, ACTIVE
#define AWTO_UPS_DISABLED   4                   // ui_port_state: off by setting (awto-rtdfw ui.h UPS_DISABLED)
#define AWTO_CT_AWTO        9
#define AWTO_CT_NOSIGNAL    10
#define AWTO_CT_NOCABLE     11
#define AWTO_CT_NOSUPPORT   12
#define AWTO_CT_AUTOADJ     13
#define AWTO_CT_AUTOCOL     14
#define AWTO_CT_DDCCI       15
#define AWTO_CT_PSAVE       16
#define AWTO_CT_PANEL       17
#define AWTO_CT_ON          18                  // + 1 = Off
#define AWTO_CT_INFO        20
#define AWTO_CT_RES         21
#define AWTO_CT_REFRESH     22
#define AWTO_CT_FREE23      23                  // empty slot (was H frequency, Dan 2026-12-09)
#define AWTO_CT_PCLK        24
#define AWTO_CT_FREE25      25                  // empty slot (was HDCP, Dan 2026-12-09)
#define AWTO_CT_LINK        26                  // every input: DP lanes + rate, HDMI version / TMDS ratio / scrambling
#define AWTO_CT_FREE27      27                  // empty slot: text ids are logged (ED lines), later ids keep their numbers
#define AWTO_CT_STATUS      28
#define AWTO_CT_HZ          29                  // + 2 MHz (+ 1 kHz, 32 off, 33 sink, 34 repeater: empty slots since 2026-12-09)
#define AWTO_CT_LANES       35
#define AWTO_CT_RBR         36                  // + 1 HBR, + 2 HBR2
#define AWTO_CT_STAGE       39                  // + AWTO_SYNC_ST_* (#139)
#define AWTO_CT_HBR3        53
#define AWTO_CT_SYNCLOG     54
#define AWTO_CT_NOLINK      55
#define AWTO_CT_TMDS        56
#define AWTO_CT_SAVING      57
#define AWTO_CT_BACKLIGHT   58
#define AWTO_CT_DISABLED    59                  // selector state of a port off by setting (#81; ui_port_state 4)
#define AWTO_CT_RESET       60                  // key-hold reset card (#132 item 7): title, then "in " N " s"
#define AWTO_CT_IN          61                  // + 1 = " s"
#define AWTO_CT_FOUND       63                  // info card "Found by" row
#define AWTO_CT_WHY         (AWTO_CT_FOUND + 1) // + AWTO_SEL_WHY_*
#define AWTO_CT_TRAINED     (AWTO_CT_WHY + AWTO_SEL_WHYS)   // selector, idle DP: DPCD 100h / 101h of the last training (#141 q8)
#define AWTO_CT_COND        (AWTO_CT_TRAINED + 1)
#if(_FREEZE_SUPPORT == _ON)
#define AWTO_CT_FREEZE_OFF  AWTO_CT_COND        // _OSD_DISP_DISABLE_FREEZE_MSG: the picture was released from freeze
#define AWTO_CT_NO_MULTISTREAM    (AWTO_CT_COND + 1)
#else
#define AWTO_CT_NO_MULTISTREAM    AWTO_CT_COND        // _OSD_DISP_MST_WARNING_MSG
#endif
#if((_FREEZE_SUPPORT == _ON) && (_DP_MST_SUPPORT == _ON))     // both first: scripts/osd_fit.py reads the first #define (all #if texts counted)
#define AWTO_CT_COND_N      2
#elif((_FREEZE_SUPPORT == _ON) || (_DP_MST_SUPPORT == _ON))
#define AWTO_CT_COND_N      1
#else
#define AWTO_CT_COND_N      0
#endif
#define AWTO_CT_COLOUR      (AWTO_CT_COND + AWTO_CT_COND_N)     // info card rows added 2026-12-09 (#357), after every earlier id
#define AWTO_CT_SYNCT       (AWTO_CT_COLOUR + 1)
#define AWTO_CT_FW          (AWTO_CT_COLOUR + 2)
#define AWTO_CT_CSPACE      (AWTO_CT_COLOUR + 3)                // + EnumColorSpace (Global.h): RGB, YCbCr 4:2:2 / 4:4:4 / 4:2:0, YPbPr, Y only, RAW
#define AWTO_CT_CSPACES     7
#define AWTO_CT_DPFULL      (AWTO_CT_CSPACE + AWTO_CT_CSPACES)  // info card port names (#357 2026-12-09): "DisplayPort ", + 1 "DP"
#define AWTO_CT_HDMIFULL    (AWTO_CT_DPFULL + 2)                // "HDMI ", + 1 "HDMI"
//---- #139 per-port live status + sync log pane ----
// Layout (AWTO_SRC_COLS wide): Auto; per port 3 lines: name + state, signals (fw/awto/portsig.tsv), stage + rate; the log.
#define AWTO_SRC_COLS       46
#define AWTO_SRC_STAGE_COL  3                   // line 3: sync stage
#define AWTO_SRC_RATE_COL   15                  // line 3: rate (timing / TMDS clock / DP link)
#define AWTO_SRC_RATE_W     (AWTO_SRC_COLS - AWTO_SRC_RATE_COL - 1)
#define AWTO_SRC_LOGN       8                   // log pane lines
#define AWTO_SRC_PROW(i)    (AWTO_SRC_ROW0 + 1 + ((i) - 1) * 3)   // port item i (1..n): first line
#define AWTO_SRC_LOGHDR     (AWTO_SRC_PROW(AWTO_SRC_PORTS) + 4)
#define AWTO_SRC_LINES      (AWTO_SRC_LOGHDR + 1 + AWTO_SRC_LOGN + 1)     // + pad row (the frame covers the last 2 px)
#define AWTO_PS_SRC_IN      0
#define AWTO_PS_SRC_CNT     1
#define AWTO_PS_SRC_XREG    2
#define AWTO_PS_SRC_CABLE   3
#define AWTO_PS_SRC_DDC     4
#define AWTO_PS_SRC_TMDS    5

#define AWTO_SRC_ICON_GAP   "   "               // cells 1..3 before the port name: icon + a space

// con_text.c
extern __xdata char s_pcAwtoRow[AWTO_T_MAXCOLS];
extern __xdata BYTE s_ucAwtoCut;
extern __xdata BYTE s_ucFitMode;
extern BYTE __data d_s_ucAwtoLen;
extern BYTE s_ucAwtoCols;
extern __xdata _Bool s_bAwtoWrap;
extern __xdata _Bool s_bAwtoOver;
extern __xdata _Bool s_bAwtoSkip;
extern __xdata BYTE s_ucLnStyle;
extern __xdata BYTE s_ucLogI;
extern BYTE s_ucPanelCol;
extern BYTE s_ucPanelRow;
void AwtoPutChar(char c);
void AwtoPutCol(BYTE ucCol);
void AwtoPutStr(const char *s);
void AwtoPutNumL(unsigned long ulV, BYTE ucMin);
void AwtoPutNumW(WORD usV, BYTE ucMin);
void AwtoPutHex2(BYTE ucV);
void AwtoPutMilli(unsigned long ulV);
void AwtoPutVolt(BYTE ucRaw);
void AwtoTextAt(BYTE ucRow, BYTE ucCol, char __xdata *pc, BYTE ucN, BYTE ucStyle);
extern __xdata BYTE s_ucFitCut;
void AwtoTextLine(BYTE ucLine, BYTE ucStyle);
void AwtoFieldBegin(void);
void AwtoFieldEnd(BYTE ucRow, BYTE ucCol, BYTE ucStyle);
BYTE AwtoRowHash(BYTE ucFrom, BYTE ucTo);
extern __xdata DWORD s_ulAwtoT;
void AwtoPutClock(void);
void AwtoCardTxtN(BYTE ucI, BYTE ucN);
#define AwtoCardTxt(i)      AwtoCardTxtN((i), 0)
BYTE AwtoSrcPort(BYTE ucI);
void AwtoPortName(BYTE ucPort);
void AwtoPortNameFull(BYTE ucPort);
bit AwtoPortIsDp(BYTE ucPort);
void AwtoPutTenthsW(WORD usV);
void AwtoPutTenthsL(DWORD ulV);
#define AwtoPutTenths(v)    ((sizeof((v) + 0) <= 2) ? AwtoPutTenthsW(v) : AwtoPutTenthsL(v))
void AwtoPutRes(void);
void AwtoPutVHz(void);
void AwtoPutPclkMHz(void);
void AwtoPutDpRateName(BYTE ucRate);
void AwtoPutDpRate(BYTE ucRate, BYTE ucLanes);
void AwtoPortIcon(BYTE ucI, BYTE ucRow, BYTE ucCol, BYTE ucStyle);

// console.c
extern __data BYTE d_s_ucConOpen;
bit AwtoConLost(void);
extern __xdata BYTE s_ucConFirst;
extern __xdata BYTE s_ucConRedraw;
void AwtoConTitleBar(void);
extern __xdata BYTE s_ucCardPend;

// con_panels.c
extern __xdata BYTE s_ucDbgAll;

// console_log.c
extern __xdata DWORD s_ulAwtoLnV;
extern __xdata WORD s_usAwtoLnMs;
extern __xdata DWORD s_ulLnU;
extern __xdata BYTE s_ucLnCur;
extern __xdata BYTE s_ucLnWide;
void AwtoSyncLine(BYTE ucSeq);

// log_fmt.c
extern __xdata signed char s_cAwtoIsoOfs;
void AwtoPutIso(void);
void AwtoPutNote(BYTE ucLen, WORD usN);
void AwtoPutNvFlush(void);
void AwtoPutCec(void);
void AwtoPutMon(BYTE ucArg);
void AwtoPutSdone(BYTE ucArg);
void AwtoPutPass(BYTE ucId, BYTE ucArg);
void AwtoPutPart(BYTE ucMs);
void AwtoPutPins(BYTE ucCh, BYTE ucLv);
void AwtoPutVisit(BYTE ucArg);
void AwtoPutSlink(BYTE ucArg);
void AwtoPutDplt(BYTE ucArg);

// osd_cards.c
extern __xdata WORD s_usCardOpenMs;
extern __xdata WORD s_usCardBLimMs;
void AwtoCardOpenW(BYTE ucCols, BYTE ucLines, BYTE ucTitle);
void AwtoCardShow(void);

// info_card.c
void AwtoInfoCard(void);
void AwtoInfoCardStep(void);                    // one item of the info card per main-loop pass (#463)

// selector.c
extern __xdata WORD s_usSrcPoll;
extern __xdata BYTE s_ucSrcLogSeq;
void AwtoSrcPortFields(BYTE ucI, bit bAll);
void AwtoSrcSigs(bit bAll, WORD usDt);
void AwtoSrcLog(void);
void AwtoSrcSleepArm(void);

// console_txt.c
extern const __code BYTE tAwtoPsPort[AWTO_PS_N];
extern const __code BYTE tAwtoPsSrc[AWTO_PS_N];
extern const __code WORD tAwtoPsA[AWTO_PS_N];
extern const __code BYTE tAwtoPsB[AWTO_PS_N];
extern const __code BYTE tAwtoPsCol[AWTO_PS_N];
extern const __code BYTE tAwtoPsLblCol[AWTO_PS_N];
void AwtoPsLbl(BYTE ucRow);
BYTE AwtoSyncTxt(WORD usRow, BYTE ucPart);
BYTE AwtoSyncClsOf(WORD usRow);
void AwtoSyncName(BYTE ucId, BYTE ucArg);

// gpio_txt.c
extern const __code BYTE tAwtoInKindS[AWTO_IN_N];
extern const __code BYTE tAwtoInPinS[AWTO_IN_N];
extern const __code BYTE tAwtoInFlagsS[AWTO_IN_N];
void AwtoInName(BYTE ucI);
void AwtoInText(BYTE ucI);
void AwtoTxt(BYTE ucI);

#endif//#if(_OSD_TYPE == _REALTEK_2014_OSD)
#endif//AWTO_CONSOLE_H
