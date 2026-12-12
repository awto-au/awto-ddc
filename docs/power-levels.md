# No input, power saving, wake and EDID log (awto-ddc#489, #78, #216)

Code: `fw/sdk/Kernel/System/Code/SysJudge.c` (system machine), `fw/osd/selector.c` (no input hold), `fw/settings/settings_glue.c`, `fw/log/sync.c`.

## Settings (registry power group)

| row | name | firmware function |
|---|---|---|
| 79 | `pwr_l3_en` | **off = every power saving request is ignored, the monitor stays on** (`g_ucAwtoSleepOk`) |
| 137 | `no_input_min` | no input hold, minutes 0..254, default 10 (`g_ucAwtoNoInMin`, below) |
| 81-83 | `wake_d1..d3` | inert |

- Retired (#489, Dan 2026-12-12): 75 `pwr_l1_en`, 76 `pwr_l1_ms`, 77 `pwr_l2_en`, 78 `pwr_l2_s`, 80 `pwr_l3_s`. The #78 L1 (backlight off at signal loss) / L2 / L3 levels were an agent invention (Dan: "I never asked for the backlight off"); code deleted.
- Registry source: `fw/rtdfw/settings/registry.tsv` -> generated `fw/rtdfw/awto/settings/set_table.c` (`scripts/settings_gen.py`).

## No input = one rule (#489, Dan 2026-12-12)

- No input (no source at power-on / switch / wake, or a lost picture: host DPMS, cable pulled): backlight stays on, console + no-signal / no-cable card visible, the SDK search keeps scanning; `no_input_min` minutes later power saving. No backlight-off step on any path.
- Code: `fw/osd/selector.c` `AwtoNoInStart` / `AwtoNoInLost` / `AwtoNoInPoll` (from `RTDOsdSystemFlowProc`); minutes -> ms `AWTO_NOIN_MS_PER_MIN`, timer from `AwtoMs`.
- Start:
  - lost picture: the SEARCH entry of a `K_LOST` episode (same pass as the loss): hold start, console open (`AwtoSyncConPoll`, no wait for the settled search), card at once.
  - otherwise: the search settles in NO SIGNAL; card 2 s later (SDK timer).
  - Line `no input:console + input search stay up N min, then power saving` (E0 10).
- Runs on through SEARCH <-> NO SIGNAL (no restart); any other mode (picture, no support, power saving) ends it.
- A signal at any time = normal picture path (full search; the #78 held set-up / fast wake is gone with L1).
- Restart: a key press (`g_stAwtoKey.ucCount` change), our menu open or the key test screen open.
- End after N min: line `no input for N min:power saving` (E0 11), then `_OSDEVENT_GO_TO_POWER_SAVING_EVENT_MSG` (OSD off, `SysMachineRequest(SAVING, BY_OSD_PS)`). `pwr_l3_en` off: the request is logged as ignored, the screen stays (no re-request until a picture / power saving).
- 0 = power saving at once (at the loss / the settle): start + end lines, no card.
- Removed for NO SIGNAL: the SDK card's 3 s power-saving chain (`RTD2014Osd.c`), the selector's `AWTO_SRC_SLEEP_SEC` (60 s), the selector close's immediate power saving. No support keeps the SDK 3 s chain; a selector open in no support / power saving keeps 60 s.
- Sim: `scripts/noinput_hold_sim.py` (gate `noinput`, extensive): N = 0, N = 1, a source in the hold, a key restart; lost picture N = 1 (hold + console + card at the loss, backlight lit, power saving 1 min after the loss), source back after 8 s, N = 0.
- Unit 3, image e00824e5, 2026-12-12T20:03+11:00, `no_input_min` 1, unit 3's host output dropped (`scripts/lost_picture_test.py`, DP D1):
  picture lost 20:03:56.805 -> hold start + console open +47 ms, no-signal card +56 ms (beside the console); SEARCH -> NO SIGNAL at +4.1 s; backlight pin on from boot to the power-saving entry (no off in between); `no input for 1 min:power saving` at +60.054 s, POWER SAVING +61.3 s.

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
- Results with the old L1 hold / fast wake: #78.

## Fast wake from the L1 hold (#313)

- Gone with the L1 hold (#489). Measurements: #313, #78.
