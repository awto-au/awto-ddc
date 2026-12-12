# OSD system: overview and entry point

Overview only; each fact lives in the linked doc. Tracking: awto-ddc#1 (index), #67 (menu), #85 (keys), #87 / #89 (look), #120 (SDK menu), #128 (console menu), #129 (key dispatcher), #39 (key test panel).

## Naming
Never write bare "vendor": say which one.

| name | what | where it runs |
|---|---|---|
| **Dahua firmware** | the monitor's original factory firmware (Dahua/JXC). Known only by RE of the flash dump: buttons, boot logo, fonts | units as shipped; dump in `~/vendors/realtek/analysis/dumps/` |
| **Realtek SDK menu** | Realtek's RTD2014 demo OSD: 9-icon main menu and its pages | built out of the default image since 2026-11-11 (#120): [osd-realtek-sdk-menu.md](osd-realtek-sdk-menu.md) |
| **awto menu** | our registry menu (#67) | our images (AUTO key default) |

- Tag `[sdk-ui]` in `fw/rtdfw/settings/registry.tsv` = Realtek SDK menu fact.

## 1. Layers
### Hardware (RL6449 / RTD2795T)
- Registers, SRAM layout, windows, palette, scale-up, limits, tests: the [OSD manual](osd/README.md) (limits table: [osd/limits.md](osd/limits.md)).
- No framebuffer: everything (menus, pop-ups, console) is glyph cells + windows.

### Text layer (`osd_tc_*`): the one text path for our screens
- API: `fw/rtdfw/awto/include/osd.h` (`osd_tc_open`, `osd_tc_rowh`, `osd_tc_cells`, `osd_tc_bar`, `osd_tc_place`, `osd_tc_show`, `osd_tc_close`, `osd_tc_viewport`, `osd_tc_scroll`, `osd_tc_vlc_*`).
- Implementation: `fw/osd/text_layer.c`.
- Grid: one map row per text row; cell width and row height come from the loaded font (`osd_cw` / `osd_rh`).
- Viewport + hardware scroll: `osd_tc_viewport` fixes the shown height; `osd_tc_scroll` rolls the view (0x3A18..0x3A1C). Limits: [Limits](#limits).
- Placement: `osd_tc_place` (own code, not the SDK): cell size from the loaded font, clamped at 0.
- Menu bars in `ui.c` assume 8x18 cells (`OSD_CHAR_W` / `OSD_CHAR_H`, `osd.h`): smaller fonts misplace them (#128).

### Limits
- Hardware limits (map fetch below word 8192, roll-up base wrap at 4095, SRAM 12288 words, ids): [osd/limits.md](osd/limits.md).
- `OsdDispSetPosition` wraps above the panel height at 2x (60+ rows): #108, row 1 (unit 2, 2026-11-11) [hw]; `osd_tc_place` is our own placement.
- Console rule: grid cols x rows + rows + 1 < 8192 (#157).

### Realtek SDK engine (RTD2014 demo OSD, compiled into our image)
- Ours on the text layer (`fw/osd/osd_cards.c`, `info_card.c`, `selector.c`): message cards and the input-info card (`OsdDispOsdMessage`, SDK body removed, #124), source selector (`AwtoSourceOpen` / `AwtoSourceKey`, SDK hot-key source menu removed, #134). SDK timers and OSD states still drive them.
- SDK DDC/CI and DP-version hot-key menus: removed (42862ea, #122); `OsdPropPutString*` is no longer in the linked source.
- Source: Realtek SDK `RTD2014*Osd*.c`, rewritten by `scripts/keil2sdcc.py` (generated output in `tmp/sdcc-port/src`); drawn by `OsdDispOsdMessage` and the OSD state machine.
- Realtek 9-icon main menu: built out by default (`_AWTO_REALTEK_MENU`, `RL6449_Project.h`, default `_OFF`). Re-enable with `-D _AWTO_REALTEK_MENU=_ON` (works at 6bd79ce; #129 removes the operation-table path it uses).
- Walkthrough of its pages and key actions (historical): [osd-realtek-sdk-menu.md](osd-realtek-sdk-menu.md).

### Our parts
- Diagnostic console (#89, #128; #34 closed)
  - Code: `fw/osd/console.c` (`AwtoDiagConsole`), `fw/keys/keytest.c`, `fw/input/inputs.c`.
  - Opened at power-on (mode INITIAL, `AwtoBootConsole`, #144: replaces the boot logo), by itself after a switch / wake (#139, registry `console_mode`, see below), by UP+DOWN, test cmd 0x20 / 0x26, 0x41 / 0x42: main page. Menu "GPIO inputs" / test cmd 0x43: GPIO page. Closed by UP+DOWN, 0x44. Host: `scripts/osd_test.py`.
  - Look: green on black (palette 1..4 set in `fw/osd/console.c`); font Spleen 8x16 (font 0, 8 x 18 cells) at 2x; 0x60+n picks a font, 0x4A / 0x4B = 1x / 2x.
  - Log line colour classes: optional 5th column of `fw/awto/sync.tsv`, names in `fw/awto/sync_classes.tsv` (the one place; generator, host decoder, tests read it).
    - normal (no column) green = palette 1 (the existing look); error red = 4; warning yellow = 13; timing cyan = 14; boot / flash white = 15 (`AWTO_PAL_DIAG_*`, `RL6449_Project.h`, set in `AwtoTextOpen`).
    - Per row: `tAwtoSyncCls` (generated, bank 11) -> `AWTO_T_STYLE_*` -> `tAwtoStyle` (`text_layer.c`) -> the char command's fg nibble. No map memory.
    - Glyph depth limit: the console font is 1 bpp, so one foreground per cell (4 bit index, 0..15; 12 are the text layer's menu entries, 13..15 are ours) and a cell cannot hold two colours. 2 bpp fonts give 4 colours per glyph but need 2 planes and a 256-id budget (`osd/tiles-fonts.md`).
    - Host: `./dev.py synclog` / `rtd_diag.py --sync` colour the same class with ANSI on a terminal (`AWTO_TTY=1` set by dev.py, `NO_COLOR` off); files and pipes get plain text. Sim picture: `scripts/con_colours_sim.py`.
  - Log keeping (log-keep branch, #139 / #144): the console is a VIEW of the sync ring, never a clear.
    - Ring (`_AWTO_DRAM_LOG` on, default): `g_stAwtoSync` = header + a 32-line XDATA tail (10 B: 8 B entry + fw ms bits 31..16), the history in the DDR (32768 lines, docs/dram-log-design.md). `AwtoSyncAt(seq)` reads any line from the tail or the DDR; `AWTO_SYNC_N` (88) is the window of seq-addressed views (`--whole`), `AWTO_SYNC_WRAP` (176) the seq lap. No-init XDATA at `AWTO_SYNC_ADDR` (top of the linker pool, `fw/rl6449_memory.toml`): the crt clear skips it. `_AWTO_DRAM_LOG` off: 88 x 8 B in XDATA, 16-bit times.
    - Opening / reopening / a map-full redraw shows the current episode (#358): its start row first (red), then its lines; an episode longer than the view: the start row with `(N lines not shown)`, then the newest `AWTO_LOG_VIEW_N` lines (a redraw: `AWTO_LOG_REDRAW_N` - 1, fits when every line wraps). Time columns: real time + `+delta` from 32-bit fw ms (docs/sync-log-design.md). Older episodes: `./dev.py synclog --whole` / `--dram`.
    - Draw budget (#463): `AWTO_CON_CELLS_PASS` cells per main-loop pass (one row): one step per pass, either a log row or a map roll + title bar; a wrapped line's second row is composed again on a later pass. The open's first log row is the pass after the title + header. Sim: `scripts/con_pass_sim.py` (worst pass, console share).
    - Cleared only by a cold power-up (canary lost: `AwtoSyncInit`) or the ring failing its header. A warm reset / watchdog bite keeps it; the new boot's `boot:` line is the boundary to the previous boot (its lines print ms since their own episode).
    - Note text: one 119 B slot (#273, decision A): the console row shows the text when the note is pushed; a ring decode of an older note says `text overwritten`. The host keeps every text: `host_note.py` appends it to the unit log at write time.
    - Host saver `./dev.py synclog --follow --save [--interval S]` (`scripts/unit_log.py`, 30 s) and the GUI tab "Unit log": append to `tmp/logs/units/<serial>-sync.log`, dedupe by ring seq, gap marker on a cold restart or >= 80 lines between polls; no poll during a flash.
    - Tests: gate `conkeep` (`scripts/con_keep_sim.py`), `tests/test_unit_log.py`, `tools/osd_editor/test_monitor_gui.py` (unit_log_tab).
  - Grid 135 columns x 56 map rows + the map B room (57 + 526 + 135 * 56 = 8143 < 8192, #157, #357); 50 rows shown (2160 x 1836 px on the 3840 x 2160 panel); the other 6 rows are roll-up room (8 before #357; a new log line scrolls one row; a full redraw when they run out). UP / DOWN scroll on the GPIO page (`AwtoConScroll`).
  - Cards beside the open console (#357): [Map B card](#map-b-card-beside-the-console-357).
  - Registry `console_mode` (id 110, #218; was bool `sync_console`, stored 0 / 1 keep their meaning), menu OSD page:
    - Off: never opens by itself.
    - Until signal: opens once the episode has settled (power-on / switch / wake: after the picture, drawn from the sync ring; the early open at power-on cost 209 ms to the picture, #216); closes `AWTO_CON_HOLD_MS` (3 s) after the picture is on (mode ACTIVE; log line `closed 3s after the picture came`); any key closes it at once (SOURCE then opens the selector; every other key only dismisses it; log line `closed by a key`). No signal / no support / searching keeps it open.
    - Always: opens at power-on / wake (INITIAL, `AwtoBootConsole`, #144) and stays open (SOURCE still closes it for the selector, #132). Cards show beside it in map B (#357).
    - After sync (default, #464): no OSD write for the console during bring-up (power-on / switch / wake); the ring logs as always (I2C, `./dev.py diag`). Once the episode settles (as Until signal) the whole episode log is drawn at once; closes `AWTO_CON_AFTER_HOLD_MS` (10 s) after the picture is on (log line `closed 10s after the picture came (After sync)`, E0 0E), any key sooner. Later rows are logged, not drawn. No signal: shown as Until signal (stays open until a picture; Dan 2026-12-12), for the no input hold ([power-levels.md](power-levels.md), #489).
    - Log colours (#465, `fw/awto/sync_classes.tsv`): normal light grey, milestone green (C0 01 power on, EF sync DONE, 11 34 eDP stream on, 11 E1 / E6 / E7 backlight on), error red, warning yellow, timing cyan, boot / flash white.
    - A console opened on purpose (UP+DOWN, test cmd 0x20 / 0x26) never closes by itself. Test: `scripts/console_mode_sim.py` (gate `conmode`).
  - Pages (#157; `AwtoDiagConsole(AWTO_CON_MAIN / AWTO_CON_GPIO)`, a page change redraws the map):
    - Main (power-on, auto-open, UP+DOWN): title row + sync / power event log, cols 1..118, 47 lines, live at each sync push. Host time + its fw ms on one row.
    - GPIO: input table (left) + the input-change list (right, backfilled from the 32-entry change ring). Input changes never go into the event log.
  - Title row on both: `AWTO DIAGNOSTICS  FW <tag>` + `CPU 350.8 PLL 350.8 SPI 116.9 3840x2160 59.940Hz HOST 08:45:10` (`HOST` -> `STALE`; one space after the clocks: osd_fit), 1 s refresh, only changed 2-cell groups written (`AwtoConTitle`).
    - Clocks (MHz) read live from registers, not build constants: PLL = crystal x M / (N x O) (`01E0` `01E1` `01E7`); CPU = PLL / `FFED[5:2]` / `FFEE[5:2]`; SPI = PLL / `FFED[5:2]` / `FFE9[3:0]` (`docs/clock-sweep.md` clock tree). Crystal clock: `CPU 14.3 PLL off`.
    - Input = active input's `GET_INPUT_TIMING_*` width x height + exact refresh counter (`g_stAwtoFreq`), the source of `./dev.py health` "input timing"; `NO INPUT` when mode is not ACTIVE.
    - Panel hours / minutes are not in the title: menu System > Service `panel_hours` / `panel_min` (`docs/settings.md`). Fw uptime left the title for width: monitor row `uptime ...` (`docs/monitoring.md`).
    - Cost: compose once per refresh (1 s): 3 register reads, 5 32-bit divides (+ the 2 it replaces); unchanged cells write nothing (about 2 per refresh: HOST seconds). Estimated < 100 us per refresh (< 0.01 % of the 1 s), not measured.
  - Below the view on both (UP / DOWN scroll): key test, debug, watchdog panels. Debug rows are written only when their text changed and only while in view.
  - Power-on in the sim: `scripts/boot_sim.py` (PNGs at set times, console survives display setting).
  - Inputs panel: rows from `fw/awto/inputs.tsv` through `scripts/gen_awto_inputs.py` (generated `AWTO_IN_*`); unlogged inputs red with a legend.
  - Owns the OSD only while its map is in place: an SDK pop-up or mode reset releases it (`AwtoConLost`).
- Information card (input info pop-up, `OsdDispOsdMessage`, `fw/osd/info_card.c` / `osd_cards.c`; #357)
  - On screen `_AWTO_INFO_POPUP_SEC` = 11 s (base 6 + 5, Dan 2026-11-27): one timer for every sync to ACTIVE (boot, switch, wake, VCP 0x60 / KVM, fast path).
  - Row "Found by" = `g_ucAwtoSelWhy` (`AWTO_SEL_WHY_*`, `RL6449_Project.h`; also the F0 sync line arg): Fixed, stored / Auto, previous / Auto, other / Other scan / Input selector / KVM / menu / Fast switch / Fast wake.
  - Rows (Dan 2026-12-09): Input, Resolution, Refresh, Pixel clock, Colour (`GET_COLOR_SPACE` / `GET_COLOR_DEPTH`, as the format sync line), Link (DP lanes + rate; HDMI version / 1:10 or 1:40 / scrambled from `SCRAM_DET`; DVI), Found by, Sync time (`g_usAwtoSyncMs` = the sync DONE line's ACTIVE ms: episode start to ACTIVE), Firmware (build tag); then one row per board port in selector order: icon, full name, state (selector texts); the input on screen marked `>` (cell 1) and in text ink, the others dim. Port names in full on the Input row and the port rows: `DisplayPort 1 (DP1)`, `HDMI 1 (HDMI1)`, `HDMI 2 (HDMI2)` (`AwtoPortNameFull`, Dan 2026-12-09). Not ACTIVE: Input, Status, Firmware, ports. HDCP / H frequency / swing rows removed (their text ids stay as empty slots).
  - Width `AWTO_INFO_COLS` = 34 (2026-12-09): port row = margin + `>` + icon 2 + name 19 + blank + state 9 + frame cell. The 34th column came from the console: 136 -> 135 columns (its column 134 was never written; text still ends at column 133). The OSD fetch limit (`AWTO_OSD_FETCH_END` static_assert, console.h) stands ([limits](osd/limits.md)); close line `pop-up closed: its on-screen time ran out, up N ms`.
  - Sim renders: `scripts/card_shot.py --only info,console_info [--input dp]` (DP-1 source: `fw_sim_dp.session_dp`). Goldens paint out sync time + firmware (`osd_golden.py` VARY).
  - Console open (e.g. `console_mode` Always): the card is suppressed (`pop-up suppressed: the console is open ...`). Card in its own OSD window next to the console: in progress (Dan 2026-11-27, #357).
- OSD fit check (#357): static `scripts/osd_fit.py` + `fw/osd/osd_fit.tsv` (build step + gate `osdfit`); sim gate `osdfitsim` (extensive); firmware guard `AwtoFitCheck` logs `OSD text row cut: N cell(s) over its box`. Log panes (selector, GPIO page) are exempt (`AWTO_FIT_OFF`); wrapping them like the main console: decided (Dan 2026-11-27, #357), not built.
- Boot splash: registry `boot_splash` (default Off since 2026-12-12: it delays ACTIVE): big Pac-Man (flash screen drawing, title AWTO) on a cold power-up only, drawn in the first INITIAL main pass until ACTIVE / key / console / 3 s: [flash-screen.md](flash-screen.md) "Boot splash".
- Boot logo: removed (#144); the console shows the power-on log instead. Dahua splash RE notes: [boot-logo.md](boot-logo.md).
- Registry menu (#67)
  - Code: `fw/rtdfw/awto/settings/menu.c`, `settings.c`, `vcp.c`, `set_table.c` (generated); `fw/rtdfw/awto/osd/ui.c`; header `fw/rtdfw/awto/include/menu.h`; registry `fw/rtdfw/settings/registry.tsv` + `pages.tsv`.
  - Drawn through the text layer with our fonts; blue text on white (`tAwtoPal`).
  - Opened with the front keys, `menu_cli.py open`, or VCP 0xE4. Key roles use SDK names (Menu / Right / Left / Exit); physical keys (Dan, 2026-11-08, keys6): AUTO = open / enter / edit / confirm (Menu role), UP / DOWN = move, MENU = back (Exit role). Footer: `UP/DOWN move  AUTO open  MENU back`.
  - Look target: #89 (white on black, red decorations, decided 2026-11-08); not yet built.
  - Doc (generated): [settings.md](settings.md).
- Key test panel (#39)
  - Shown in the console; `AwtoKeyTestSet` (`fw/keys/keytest.c`).
  - Live ADC key values + decoded key; host log reader `scripts/rtd_keywatch.py`.
  - Key routing: #129.

## 2. Fonts in use
- One text font, Spleen 8x16 (font 0), plus 5 diagnostic test fonts: fixed fonts generated by `fw/rtdfw/tools/gen_font.py` from native Spleen and Tamzen bitmaps (`fw/rtdfw/awto/osd/*.hex`) into `fw/rtdfw/awto/osd/font_data.inc`; loader `fw/rtdfw/awto/osd/font.c` (`osd_font_load`).

  | font | cell (w x row h, px) |
  |---|---|
  | Spleen 8x16 (text font) | 8 x 18 |
  | Spleen 6x12 | 6 x 12 |
  | Spleen 5x8 | 5 x 8 |
  | Tamzen 5x9 | 5 x 9 |
  | Tamzen 6x12 | 6 x 12 |
  | Tamzen 7x13 | 7 x 13 |

- Each glyph is a window in the 12x18 1-bit RTD tile, centred horizontally (`x0 = (12 - w + 1) / 2`) and placed at a per-font top row. Odd widths start on the right column (seen on hardware, #108 row 4).
- Full printable ASCII (0x20..0x7E): 95 tiles, id 0 = blank (space), others 1..94; unknown characters use `?`. Fixed pitch, one tile id per cell.
- Tile = 9 OSD words (27 bytes); VLC-downloaded (`osd_tc_vlc_*`).
- Every screen uses font 0 (#144); the menu font setting `osd_font` (id 106) and Tamzen 8x15 were removed (Dan 2026-12-11, #443). Test fonts: test cmd 0x60 + n (n = table index); limit probe: font 2 (Spleen 5x8).
- Blob bank pin: font loader and constants in different ROM banks (#111, build workaround).
- Realtek SDK pop-ups: SDK font tables from flash, VLC-compressed (`0x3A17[0]`), 1-/2-/4-bit modes; glyph blobs of the Dahua firmware: [osd-font-download.md](reversing/realtek-rtd/osd-font-download.md). Proportional widths come from the char command width field (B0 [4:0], [osd/tiles-fonts.md](osd/tiles-fonts.md)).
- Our screens (console, message cards, selector, menu) use the fixed-cell text layer; SDK proportional text is left only in SDK-drawn screens.
- Font SRAM budget and id limits: [osd/limits.md](osd/limits.md).

## 3. Inputs to the OSD
- Front keys: physical order SOURCE, MENU, DOWN, UP, AUTO, POWER (POWER = digital P3.0, others on ADC A0 / A1). Decode, ADC bands (settled, #85): [reversing/realtek-rtd/buttons.md](reversing/realtek-rtd/buttons.md), `fw/awto/inputs.tsv`. #129: one input poller and one dispatcher (in progress).
- Test command byte (`fw/test/testcmd.c`, host `scripts/osd_test.py`):
  - 0x01..0x05 = key messages menu (AUTO) / UP / DOWN / exit (MENU) / SOURCE, injected.
  - 0x10+n = OSD event n.
  - 0x20 / 0x26 = debug pop-up (console), 0x27 = clear holds.
  - 0x72 = info card held (`osd info-hold`): its timeout does not close it; a front key closes it and then acts, 0x27 closes it (#28, #357).
  - 0x21 / 0x24 / 0x25: free (were the boot logo, removed in #144).
  - 0x41 / 0x42 key test, 0x43 / 0x44 GPIO panel.
  - 0x28 / 0x29 = debug messages on / off (NVRAM, #74).
  - 0x31..0x33 = input D1..D3 (#60).
  - 0x0C = frame buffer forced at the current timing (memory work mode, display setting re-run; FRC image only, else a "refused" line), 0x0D = back to the SDK choice (#165). RAM only. Sync log E3: one line per request and per memory-select change. Host: `scripts/mem_mode.py` (tools-frc) reads the DDR PHY flags before / after.
  - 0x19 = flash-frame mode (frame buffer + rotation off, #418), 0x1A = freeze M1 + M2 capture on one frame (result `g_stAwtoFrz`); both shadow OSD events 9 / 10. 0x0D also unfreezes both chips.
- Menu mailbox (`_vcp_box`, debug slave 0x35) and DDC/CI VCP 0xE0..0xE5 (0xE4 = menu command / state): [settings.md](settings.md), host `scripts/menu_cli.py`, `./dev.py settings|menu`.
- VCP 0xCA (OSD button control) may inject keys via the Dahua firmware's path [?, buttons.md].

## 4. Tools
- `scripts/osd_render.py` + `scripts/osd_model.py`: simulator render of OSD frames (key actions, PNGs); `scripts/osd_manual.py`: the manual's pictures.
- `scripts/osd_catalog.py`: renders every layout, writes `sheet.png` + index.html.
- `scripts/asset_sheet.py` (awto-ddc-ui): contact sheets of every screen and font (SDK and awto).
- `scripts/menu_cli.py`: drive / read our menu (state, key, hold, open, select, set, get, back, close, walk); `--sim BIN` or `--bus N --serial S`.
- `scripts/osd_test.py`: raise OSD events / keys in the running firmware, hold or clear visuals.
- `scripts/rtd_osd.py`: clean-room PC-driven OSD over ISP (raw SRAM words, palette, windows, text); halts the MCU unless `--keep`.
- `scripts/rtd_keywatch.py`: live key press watch from the ADC regs.
- Other: `scripts/logo_decode.py` (OSD tile sheet), `scripts/vlc_probe.py`, `scripts/glyph_decode.py` (VLC font data).

## 5. Open work
- #87: menu look: always-on per-input status strip (2 lines), 2-line key legend, V freq with 3 decimals; colours per #89.
- #89: one design system for every screen (style, font, components; screens as data: [osd-screens-as-data.md](osd-screens-as-data.md)).
- #128: menu on the console display (one text layer, any font size, viewport scroll).
- #129: one key dispatcher; remove the SDK OSD state table.
- Inert registry rows: [settings.md](settings.md).
- #108: SDK defect list.
- #111: font loader bank pin.

## Source selector: take of a port with no cable (Dan 2026-11-19, replaces the #84 refusal for the selector)
- SOURCE opens the selector (rows Auto, HDMI-1 = D2, HDMI-2 = D3, DP-1 = D1: the old SDK order, #137 q1); SOURCE / UP step, DOWN back, AUTO takes, MENU cancels, 2 s idle after a step takes.
- Each port row starts with its input icon (DP / HDMI, 16 px): [osd/icons.md](osd/icons.md).
- The rows show the live cable / clock / AUX detects; the selector does not scan on open.
- No signal / no cable / no support while it is open: the SDK card does not replace it (sync line `pop-up suppressed: the input selector is open and keeps the screen (message N)`); it stays on its own 60 s sleep timer (no support: #141 q3, Dan 2026-12-08). In NO SIGNAL no selector timer: the no input hold times it, and closing the selector brings the no-signal card back (#489).
- Take of a port with no cable: switched anyway, sync line `input selector:% taken, no cable: no-signal card, dead-port auto search held off`, switch log 0xB8 arg 4. The SDK no-cable / no-signal card for that port shows.
- `AwtoDeadPortPoll` (fixed port, no cable, no signal, another port cabled -> auto search) is held off `AWTO_SRC_NOCABLE_HOLD_MS` (30 s) for that port: waits for the user to cable it; human-time value, Dan to tune.
- Expiry: the poll's auto search back to a cabled port (`no cable on %, no signal, another port cabled:auto search`). Cabling the port in time = normal signal path, hold unused. Any other selection clears the hold.
- Still refused: VCP 0x60 / DDC menu row to a cable-less port (#84, `AwtoInputSelect`); test cmds go. A disabled port is enabled by the take (#81).
- Sims: `deadport_sim.py --case sel` (D2 held, no picture) and `selhold` (held ~30 s, then ACTIVE on D3). Gate `deadport` limit 80 s.
- An open diag console (`g_stAwtoGpio.ucOpen` != 0) swallows SOURCE (`AwtoKeyRouteDo`: only MENU closes it unless it opened by itself); clear with test cmd 0x27. Not changed.

## Map B card beside the console (#357)
- Dan 2026-11-27: the info card in its own OSD window while the console stays open. The chip has 2 text maps (font A, font B: `0x3A18[3]` fontx2_en), 2 delay sets, 26 window rectangles; a window holds no text, so the card's own window is font B.
- With the console open (any page) every message card (`OsdDispOsdMessage`, info card, saving card) opens in font B on delay set 2, top right; the console keeps font A, its windows 0..2 and its roll-up. The selector, backlight bar and menus keep the font A path (they replace the console, as before).
- SRAM (words, console open): A rows 0..55 + end 56, B rows 57..71 + end 72, B cells 73..582 (room `AWTO_MAPB_WORDS` = 34 x 15 + 16), A cells 583..8142, glyphs from 8143 (console font, then the icon tiles when a card or the selector draws one).
- Console map 135 x 56 (roll-up room 6 rows): each map B room growth costs console rows or columns (2026-11-27: 57 rows; 2026-12-09: 56 rows for the 15-row info card, 135 columns for its 34th column). GPIO-page panels start at row 50, the first row below the view; rows past the map are not drawn (`AwtoTextAt`).
- Shared by both maps: glyphs (one font base: the card uses the console font), palette (card colours 7 blue deep / 5 grey / 15 white: 1..4 are the console's green), global scale.
- Card look: opaque cells (title row white on blue, body blue on white), no frame windows: windows on delay set 2 are untested (OT-6).
- Roll-up: regdb `fs_base1` "not effective when ROLL-UP": while B shows, roll-up is off and font A scrolls by `row_base0` / `fs_base0` alone (`osd_tc_scroll` writes them at every step); B off puts roll-up back.
- Close: the card's timer (`_AWTO_INFO_POPUP_SEC`, SDK `OSD_DISABLE`) turns font B off only; the console closing or another screen opening takes it too. A console redraw (map full, page change) keeps it (`osd_tc_b_keep`).
- A card asked during the stepped console open (boot / wake) waits for the open, then shows in map B with a fresh timer.
- Sync lines: ED 7D open, ED 7C timer close, ED 7B closed with the console / by another screen. Sim gate: `cardwin`, `cardwin_rot` (`scripts/card_window_sim.py`, golden `tests/golden/card_window/card_window*_card.png`).

