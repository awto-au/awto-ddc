# Power levels, sleep requests, wake and EDID log (awto-ddc#78, #216)

Code: `fw/sdk/Kernel/System/Code/SysJudge.c` (system machine), `fw/input/fastsw.c` (hold), `fw/settings/settings_glue.c`, `fw/log/sync.c`.

## Settings (registry power group)

| row | name | firmware function |
|---|---|---|
| 75 | `pwr_l1_en` | signal lost in ACTIVE -> hold with backlight off (`g_stAwtoPower.ucL1`) |
| 76 | `pwr_l1_ms` | inert (L1 delay) |
| 77 | `pwr_l2_en` | hold ends after `pwr_l2_s` and goes to the SDK no-signal path (`ucL2`) |
| 78 | `pwr_l2_s` | seconds in the hold before L2 (`usL2Sec`); default 60 (`AWTO_L2_SEC`) |
| 79 | `pwr_l3_en` | **off = every power saving request is ignored, the monitor stays on** (`g_ucAwtoSleepOk`) |
| 80 | `pwr_l3_s` | inert (stored only): it timed the no-signal screensaver, removed with the games (`docs/games.md`); not the hold's L3 (`AWTO_L3_SEC`). Superseded by 137; retire = Dan decision (#489) |
| 137 | `no_input_min` | no input hold, minutes 0..254, default 10 (`g_ucAwtoNoInMin`, below) |
| 81-83 | `wake_d1..d3` | inert |

- Registry source: `fw/rtdfw/settings/registry.tsv` -> generated `fw/rtdfw/awto/settings/set_table.c` (`scripts/settings_gen.py`).

## No input hold (#489, Dan 2026-12-12)

- The one no-signal power-saving timing. Code: `fw/osd/selector.c` `AwtoNoInStart` / `AwtoNoInPoll` (called from `RTDOsdSystemFlowProc` in mode NO SIGNAL); minutes -> ms `AWTO_NOIN_MS_PER_MIN`, timer from `AwtoMs`.
- Start: the search settles in NO SIGNAL (power-on, input switch, wake, signal lost). Line `no input:console + input search stay up N min, then power saving` (E0 10).
- Meanwhile: console (After sync / Until signal open at the settled episode), the SDK no-signal / no-cable card (2 s after the settle, as before), the SDK search keeps scanning. A signal at any time = normal picture path; the hold just stops.
- Restart: a key press (`g_stAwtoKey.ucCount` change), our menu open or the key test screen open (they held the SDK timers off before).
- End after N min: line `no input for N min:power saving` (E0 11), then the SDK chain's last step (`_OSDEVENT_GO_TO_POWER_SAVING_EVENT_MSG`: OSD off, `SysMachineRequest(SAVING, BY_OSD_PS)`). `pwr_l3_en` off: the request is logged as ignored, the screen stays.
- 0 = power saving at the settle: start + end lines, no card.
- Removed for NO SIGNAL: the SDK no-signal / no-cable card's 3 s power-saving card chain (`RTD2014Osd.c`), the selector's `AWTO_SRC_SLEEP_SEC` (60 s), the selector close's immediate power saving. No support keeps the SDK 3 s chain; a selector open in no support / power saving keeps 60 s.
- Signal lost from a picture with `pwr_l1_en` on (`_AWTO_WAKE_HOLD` on): first the L1 hold (backlight off, fast wake) for `pwr_l2_s` (60 s), then SEARCH -> NO SIGNAL -> this hold.
  Unit 3, image 546def4c, 2026-12-12: host DPMS off -> `HOLD L1`; reset with the host off -> `no input:... stay up 10 min` at NO SIGNAL.
- Sim: `scripts/noinput_hold_sim.py` (gate `noinput`, extensive): N = 0, N = 1, a source in the hold, a key restart.

## Sleep requests: one gate

- Every power saving request ends in `SysMachineRequest(_POWER_STATUS_SAVING, who)`. With `pwr_l3_en` = 0 the outcome is `AWTO_SYS_IGNORED` (sync.tsv `18 06`): target not set, state unchanged.
- Sources (who codes): DDC/CI VCP 0xD6 standby/suspend/off (`BY_VCP`; the force-saving flag is not set), OSD no-signal power-saving card (`BY_OSD_PS`; the card is not shown, the NO SIGNAL card stays), SDK wake that found no source (`BY_WAKE_EMPTY`).
- No other fallback: no timer. If L3 is off the monitor stays lit.
- Log line: `power saving by <who> (IGNORED:power saving is off in the settings (L3 deep sleep), the monitor stays on)`.
- Tested: VCP 0xD6 = 4 on unit 3 (2026-11-16). Not tested: host DPMS / no-signal timer, wake-empty.

## What power saving does (SDK `SysPowerSwitch(_POWER_ACTION_NORMAL_TO_PS)`, `SysPower.c` 300-360)

- Frame buffer memory power off (`ScalerMemoryPowerControl`; DDR content is lost over power saving and POWER off [HW #348]; keeping the DDR on is in progress, #365; the DRAM log writes nothing while the memory is off, #358), mode state reset, interface power saving, MCU PWM + pin-share to saving, system clock to crystal / IOSC (`_SYS_PS_CLOCK_SOURCE`), power isolation, `ScalerLDOPowerControl(SAVING)` (empty in this build).
- `ScalerPowerIsolation` (`RL6449_Series_Power.c`): groups A, B, ADI, D0-D3 isolated; ADI, D0-D3 and A power-cut. Wake (`PS_TO_NORMAL`): `ScalerPowerAllGroupPowerCutReset` then the cuts are released.
- `ScalerGlobalWholeChipReset` runs only at MCU boot (`SysPowerInitial`), never on a sleep wake. It clears OSD SRAM and registers on a warm boot (watchdog / host ISP reset).
- Open: whether OSD registers / SRAM of the isolated, not cut groups (B, C, E) survive a sleep (a 2026-11-15 page-00 dump compare was inconclusive; the dump tool skips the OSD ports).

## Log lines

- Wake triggers in power saving (sync.tsv `CB` cable, `CC` EDID read, `CD` AUX, `CE` DPCD 600h, `D3` unplug, `DC` TMDS clock) and their suppressed repeats (`CF`) are unchanged.
- `E7` (new): `<port> EDID read` - an EDID read by the source in any state but power saving. `AwtoEdidPoll` (per main-loop pass, `swlog.c`): logs on the 0 -> 1 edge of the DDCn_EDID_IRQ bit 0 flag and clears it (W1C).
- `E5` audio: text is "audio on / off"; a mute / unmute that changes nothing logs `E5 05 / 06` "already on / already off" on main; dropped as a cheap no-op on branch `log-merge` (#359, [sync-log-design.md](sync-log-design.md) "Line rules").
- Request outcomes `18`: 00 accepted, 01 already, 02 replaces, 03 refused, 04 kept, 05 dropped, 06 **ignored**.

## Reading the log on a unit

- Sync log: `./dev.py synclog --unit 3 [--whole | --dram]` (link on / off and map from the flash record). Direct: `dbg_link.py on <bus>`, then `sync_log.py <bus> --map M --serial S --tsv T [--whole]` (real time + delta columns, as the console), then `dbg_link.py off <bus>`. Without the link on, `sync_log.py` prints "read over 0x35 failed" (`wait_log.py` turns the link on itself).
- Blocking waits: `wait_log.py <bus> --serial S --map M` (waits under 2 ms are only counted).

## Drop one host output (video loss on one unit)

- `scripts/host_output_drop.py <unit> [--hold-s 5]`: removes that unit's logical monitor with a temporary `gdctl set`, restores the exact layout read before. All outputs: `host_dpms.py` (blanks every screen).
- Result 2026-11-16, unit 3 (HDMI D2) 5 s drop: fast wake times out after 147 ms in FAST SWITCH, "fast wakes used up", full search, ACTIVE at 1159 ms. Host DPMS (all outputs) instead: fast wake, picture up at 67 ms. Details #78.

## DPMS fast wake gives up (#313, 2026-11-22, image b607180d, host DPMS off 15 s then on)

- Ring lines (`sync.tsv` 99): `fast wake hold start, tries N` (counter the last hold left; the counter is reset at every hold start, no carry-over) and `fast wake failed, reason+try 0xRRTT` per timed-out try (RR = A1 reason bits: 1 measure busy, 2 watchdog, 4 M-domain memory check; TT = try number).
- Unit 3 (HDMI D2), n = 10 before: 7 fell back to the full path, each with 4 timeouts of ~137 ms, all reason 4 (memory check); 3 took the fast path (picture ~50 ms). No retry after a first failure succeeded (0 of 21).
- Change: a memory check timeout counts 2 tries (`AWTO_HOLD_TRIES_MEM`) instead of 4; other reasons keep 4. n = 10 after: 10 fell back, 2 timeouts each (the fast path did not succeed in this batch: the first-try result varies between batches); saving per fallback 2 x 137 ms.
- Unit 1 (HDMI D2, NVIDIA), n = 10 (also the pre-change image, n = 3): the fast wake shows the picture at ~55 ms, 121 ms later `judge:memory / timing gen` sends the mode to SEARCH, ACTIVE at ~855 ms.
- Root cause (both units): status 0x80 = P0_0C bit 0 display vsync timeout; the fast path restored the IVS-to-DVS registers but never re-locked the display timing to the returned IVS. Fix 2949ca69: `AwtoFastScalerApply` (`fw/input/fastsw_scaler.c`) re-locks in frame-sync modes at 1 IVF. DPMS x10 after: unit 3 10/10 fast (picture 67..84 ms), unit 1 10/10 (67..100 ms). Not measured: fast input switch, 2 / 3 IVF modes, DP.
- Pacing held off after a fast wake: fixed by `AwtoSyncSettle()` at the end of the fast path (gate `pacewake`, #313).
