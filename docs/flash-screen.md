# Flash warning screen, alert tone, 1 MHz ISP (#232, #229)

Status 2026-11-18. Seen on unit 3 (Dan: "looked great").

## What `dev.py flash` shows and plays

- 1 s alert tone first, so the host never starts while the generator is on: `scripts/alert.py --wait`, DDC/CI VCP 0xEB = 6.
  - Rising beep, beep, long beep (880 / 1175 / 1568 Hz, 150 + 50 + 150 + 50 + 600 ms), monitor speaker at the monitor's own volume (VCP 0x62).
  - Same call for "an agent needs Dan": `./dev.py alert --unit 3`.
  - Mute means mute: the flash warning (and the saver tour) call `alert.py --auto`: VCP 0x8D = 1 (muted), an unreadable mute state, or env `AWTO_SOUND=off` skips the tone; one log line either way (`alert tone skipped: ...` / `alert tone played`). Explicit `./dev.py alert` always plays.
- Red full-panel screen with a static 36 x 36 px Pac-Man (3 x 2 tiles, mouth open, drawn once, never redrawn) and text rows, from the running firmware (VCP 0xEB = 5), then updated over ISP:
  - title: FLASHING - DO NOT POWER OFF
  - row 1: phase + bank (BANKED / BANK0 / COMMON / BOOT, `boot_last` order) + `SKIP n/N` (image sectors already matching, no need to flash / image sectors; erased = the `SEC n/N` of row 2; totals + on-device manifest: `docs/flash-registry.md`), row 2: address, sector n/N, %
  - row 3: interface (bus kind, ISP kHz, write mode), row 4: burst failures + ISP recoveries, row 5: elapsed + ETA
- OSD off before the exit reset, so the new firmware starts empty.
- Best effort: a screen / tone failure is logged (`tmp/logs/flash_screen.log`, `alert.log`) and never fails the flash. Firmware that does not know VCP 0xEB = 5 / 6 (max < value) is skipped; `AWTO_FLASH_SCREEN_OFF=1` disables the screen (use it when the running image has a different screen layout).

## How it works

- Firmware: `fw/test/flash_screen.c` draws the screen (window 0 red, 30 x 11 tiles scaled 64 / 6 = 10.67, 1-bit glyphs);
  - text in the resident text font (Spleen 8x16, 12 px cells), the 8 Pac-Man tiles just below it: the font cache stays valid (#443, `docs/osd/glyph-load.md` "Font cache");
  - glyph ids: Pac-Man 0..7, text = 8 + the font's id (`gen_flash_screen.py` reads `font_ids` from `font_data.inc`; one source for firmware and host);
  - `fw/test/saver.c` serves VCP 0xEB in the main loop; sound: tone player in `fw/audio/audio.c`, track `alert` (316327d4).
- The OSD circuit keeps drawing while the MCU is held in ISP. The flasher (`scripts/rtd_flash_image.py`) calls `flash_screen.tick(isp, k, info)` per sector: it rewrites only changed char commands over the ISP F4 / F5 window (`rtd_osd.Osd`), text rows only (#404):
  - what: the changed cells as runs of consecutive map words (one address set per run, auto-increment); 1-cell gaps bridged (3 messages < a new run's 5); the first update writes only the text (the firmware drew the rows blank).
  - when: first update always; then at most once per `THROTTLE_S` = 5 s and only while the updates after the first stay within `SCREEN_SHARE` = 5 % (proposal, Dan's value) of the time since it, the next update's cost = its messages x the message time the last update measured. Fast buses stay at 5 s; slow ones update less often.
  - a change of the burst-failure / recovery counts and the last sector draw at once.
  - the pre-erase projection (`rtd_flash_image.project_s`) adds the screen: `flash_screen.simulate` runs the same budget on a port model at the measured write time.
- Layout source `scripts/gen_flash_screen.py` (-> `fw/test/flash_screen_data.inc`); host `scripts/flash_screen.py`; `tests/test_flash_screen.py` keeps them equal.
- Older running image (another glyph set): `dev.py flash` passes the recorded image to `flash_screen.py show --image`; without this layout's title bytes in it the screen shows without host text (log: `running image ... has another screen layout`).
- Rotate 180: the firmware turns map and glyphs, the host writes the mirrored cell (`docs/osd/rotation.md`); the marker file `tmp/flash_screen.<bus>.shown` (per bus: flashes of several units run in parallel) carries the rotate flag from `show` to the flasher process.
- Picture of old vs new, upright and Rotate 180, in the sim: `python scripts/flash_screen_pic.py OLD.bin NEW.bin` (`tmp/flash_screen_pic.png`). Rotate 180: text and Pac-Man turned, mouth to the left, as the panel is mounted.
- Dry run of the screen without a flash: `python scripts/flash_screen.py test --bus 11`.

## Screen cost (2026-11-20, `dev.py flash --reason dan-asked --full`, 224 sectors, gated images, main 505a3fd)

- Old = origin/main (72 x 72 px Pac-Man, mouth every 2 sectors, text per sector, DP duty cap 10 %), new = static 36 x 36 px Pac-Man + text at most 1 x / s, off = new image with `AWTO_FLASH_SCREEN_OFF=1`.
- Seconds of `rtd_flash_image` total (`DONE:` line); in brackets the `screen` bucket of its time split. One run per variant, units flashed in parallel; repeats where listed.

| bus | old | new | off | new vs off | old vs off |
|---|---|---|---|---|---|
| HDMI, NVIDIA, 100 kHz (unit 1) | 125.0 (4.4) | 124.8 (4.6), 121.9 (4.3) | 117.2, 116.8 | +6.3 s mean (+5 %) | +7.9 s (+7 %) |
| DP AUX (unit 2) | 68.5 (1.9) | 69.7 (7.1) | 60.8, 60.6 | +9.0 s (+15 %) | +7.8 s (+13 %) |
| HDMI, Intel DDC, 1 MHz (unit 3, Rotate 180) | 27.6 (3.8) | 24.1 (0.4) | 23.7 | +0.4 s (+2 %) | +3.9 s (+16 %) |

- Text period 5 s (`THROTTLE_S` = 5.0, Dan 2026-11-20; the table above is the 1 s version). Same method, gated new image, `rtd_flash_image` total in s (screen bucket):

| bus | new 5 s | off | new vs off |
|---|---|---|---|
| HDMI NVIDIA (unit 1), 1 run | 126.0 (2.5) | 117.0 mean (2 runs) | +9.0 s (+8 %) |
| DP AUX (unit 2), 2 runs | 63.0 (3.0), 63.7 (3.2) | 60.1, 61.1 | +2.8 s (+4.6 %) |
| HDMI Intel 1 MHz (unit 3), 1 run | 23.7 (0.3) | 23.7 | +0.0 s |

- DP AUX at 1 s was +9.0 s (+15 %): the 5 s period cuts that to +2.8 s. Unit 1 is within the spread of its 1 s runs (121.9 - 124.8).
- DP AUX: a second `new` run did not show the screen (firmware not yet answering VCP 0xEB after the previous flash), so it is not counted; its 60.1 s equals the off runs.
- The bucket under-reports on DP AUX: old was +7.8 s over off with 1.9 s in the bucket (OSD writes slow the ISP traffic around them as well).
- Rotate 180 (unit 3): disp_rotate stayed 180 after every flash.

### Time budget (#404, model 2026-12-02, no hardware run)

- Measured: 2026-12-02 full flash of unit 3 over NVIDIA I2C-over-AUX (240 sectors, flash-speed 8e0703fb, 21 ms per ISP message, before the #408 pause): 540.2 s total, screen bucket 169.5 s (31 %); first update ~25 s (sector 1: 28.1 s), ~100 updates at ~1.44 s.
- Model: `tests/test_flash_screen.py::test_estimate_nvidia_full_flash` (`-s` prints it): 370.7 s of flash work (540.2 - 169.5) spread over 240 sectors, port model charging a fixed time per message. Old per-update cost in the model 1.45 s = measured.

| per message | old (per cell, 5 s) | new 5 % | new 10 % | new, 5 s only |
|---|---|---|---|---|
| 21 ms (2026-12-02) | 169.5 measured | 27.6 s (first 7.7, 15 updates) | 48.9 s (35) | 75.1 s (61) |
| 41 ms (+ #408 pause) | ~330 (169.5 x 41 / 21) | 36.2 s (first 15.1, 8 updates) | 57.3 s (16) | 148.5 s (61) |

- Messages: first update 368 (was 1204: every text cell, 8 messages each); later ~56 per update at the 5 s period (was ~71), ~75 at 5 % (more digits change between updates); a lone changed digit stays 8 messages (5 run + 3 cell).
- Next lever, not done (hardware unverified): B1-only writes (`bytesel`, docs/osd/path-cost.md row 5) = 1 message per cell instead of 3.
- Sim picture (`flash_screen_pic.py`): Rotate 180 half not turned by the firmware in the sim, on main as well (#409).
- Intel ~2 ms per message: same update sectors as the 5 s period alone (test).

## 1 MHz ISP

- `dev.py flash` loads `tools/gmbus_rate` (i915 GMBUS 1 MHz) around the ISP session, 100 kHz otherwise.
- A kernel update left the module built for the old kernel; the load failed and every flash ran at 100 kHz without saying so. `scripts/gmbus_rate.py` now rebuilds when the module is missing or its vermagic differs from `uname -r` (needs `/usr/src/kernels/<release>`).
- Measured 2026-11-18 on unit 3, full image 896 KiB, burst, 224 sectors: 109 s at 100 kHz, 26 s at 1 MHz, 0 burst failures, 0 ISP recoveries, final CRC OK (2 runs).

## Boot splash (Dan's idea: big Pac-Man at power-on)

Status 2026-12-12: default Off (Dan 2026-12-12: no boot splash if it slows the time to live video); switchable, stored. Sim only (no hardware run).

- Cold power-up only (Dan, 2026-11-18): `AwtoBootReason() == AWTO_BOOT_COLD`. Warm resets (host ISP 0xEE, watchdog bite, probe / hardware watchdog reset, any warm start) show nothing.
- Registry `boot_splash` (id 122, bool, group osd, default Off, no VCP code; menu OSD page / DDC paged pair 0xE0 / 0xE1). Off = no splash, no OSD set-up; `AwtoSaverPoll` is byte compares per pass after one setting read in pass 1.
  - A unit with a saved settings record keeps its stored value: set `boot_splash` 0 there.
- Drawing: the flash screen's (red window, 36 x 36 px Pac-Man mouth open, rotate 180 turned) with the title row "AWTO" (second row of `g_aucFsTitle`, `gen_flash_screen.py` `TITLE_SPLASH`). `AwtoFlashDraw(ucSplash, ucStep)` = one step; `AwtoFlashScreen(1 | 2)` runs all steps (flash / preview).
- Preview: DDC/CI VCP 0xEB = 7 ("Boot splash"); stays until VCP 0xEB = 0.
- Start: first main pass (`AwtoSaverPoll`, `fw/test/saver.c`) arms it (run SPLASH / why BOOT, sync line E9 79); one draw step per main pass from mode SEARCH on (#475).
  - Not in POWER_OFF / INITIAL: the SDK's INITIAL OSD init wipes anything drawn there (white fill seen in the sim), and INITIAL is the path to the picture.
  - With a signal, ACTIVE can come before the last step: the splash then ends half drawn or unseen; a no-signal boot shows it whole.
  - A hold (`AWTO_HOLD_POPUP`) is set at the first step so SDK OSD resets cannot wipe it; Stop / the console release it.
- Ends:
  - mode ACTIVE: `AwtoSaverStop` closes it (the console auto-open waits for the hold)
  - first front key (`AwtoSaverKey`); DDC/CI commands do not end it (the host talks at power-on)
  - console / test command taking the OSD (`OsdDispDisableOsd` past the hold -> `AwtoSaverTaken`): ends, nothing closed
  - hard maximum `AWTO_SPLASH_MAX_MS` 3 s from the arming pass: ~4x power-on -> ACTIVE in the sim (0.75 s), = console hold `AWTO_CON_HOLD_MS`; expiry closes the OSD
- Check: `scripts/splash_sim.py BIN MAP` (cold boot vs the same image at boot_splash = 0, key end, warm reset + watchdog bite show none, setting off, preview frames upright / Rotate 180 in `tmp/splash_sim/`).

### Cold boot timeline (sim, `splash_sim.py`, unit-3 image ed71b1c4, 1080p60, 2026-12-12, fw ms)

- Default Off: ACTIVE 460, console 473, first OSD = console (same as main ed71b1c4 with the setting off).
- On, all steps in the INITIAL pass (main ed71b1c4): ACTIVE 468 (+8), console 478 (+5), OSD on 447 (before the picture).
- On, one step per pass from SEARCH (this change): ACTIVE 467 (+7), console 477 (+4), OSD on 450.
- On forces the text font load (`osd_tc_font_resident`), palette and OSD enable before the picture (boot audit #475 wants that deferred): reason for default Off.

## Open

- Self-flashing from firmware: #232 part 2.
- The screen shows 26 s at 1 MHz; hold the last state longer only if asked.
