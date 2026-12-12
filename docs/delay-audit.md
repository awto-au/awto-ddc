# Delay audit: every wait at 350.8 MHz (default) and 87.7 MHz

- Decision (Dan 2026-11-18): fixed clock MCU 350.8 MHz, flash 116.9 MHz default (F 1, F2 3 = `AWTO_FLASH_MHZ` 117; 87 / 70 selectable), M 1, M2PLL 350.79 MHz, [hw] stable on unit 3 (`docs/clock-sweep.md`). F2 is in no timer / delay / debounce product (`_FLASH_CLK_DIV` x `_MCU_CLK_DIV` only), so no constant changed with the flash clock; gate `delays` passes at F2 3. Every delay is a compile-time constant from that clock; no run-time calibration, no division at run time.
- Rule (Dan 2026-11-13): delay = datasheet / spec value minus 10 %, never a margin. Timeouts: global timeout rule (what, expected + source, multiplier, expiry).
- Evidence tags: [hw] unit 3, [emu] sim with the clock model (`scripts/sim_clock.py`), [databook], [spec], [sdk-hypothesis], [?].
- Inventory (typed): `docs/delay-audit.tsv` = sites of the default image + our `..._MS` constants; `docs/delay-audit-hwtest.tsv` = the sites only the `-D _AWTO_OSD_HWTEST` image links (test ops; same columns and verdict rule; `delay_audit.py --check --variant hwtest`, chosen by gate `delays` from the image's build defines); `docs/delay-audit-freeze.tsv` = the same for `-D _AWTO_FREEZE=_ON` (`--variant freeze`; blocking budget + masked sections still checked; #349). A `--write` on the default image only rewrites the main file, so a variant-only site needs its variant file (`--write --variant <v>` on that image). Sources and value rationale of the SDK constants: `docs/delays.md`. Generated from the post-link listing (`scripts/delay_inventory.py`).
- Merge checklist: a change to a delay site (SDK or our code) -> build default, `delay_audit.py --write`, commit `docs/delay-audit.tsv`; `fw_gates.py` `delays` gate must pass on that build. Macro table cache `tmp/delay_inventory/macros.txt` is rebuilt whenever `tmp/sdcc-port/src` is newer (test `test_macro_cache_is_rebuilt_when_the_port_tree_is_newer`).

## One clock switch: `AWTO_CLOCK_MHZ`
- `fw/sdk/Kernel/Common/Project_Option.h`: `350` (default) | `175` | `87` (stock). Build: `./dev.py build -D AWTO_CLOCK_MHZ=87 --tag <tag>-clk87`.
- Dividers (`Scaler_Option.h`): 350 = F 1 / F2 3 (4 / 5 with `AWTO_FLASH_MHZ` 87 / 70) / M 1; 175 = F 2 / F2 4 / M 1; 87 = F 4 / F2 2 / M 1. MCU = M2PLL / F / M, SPI = M2PLL / F / F2.
- Derived at build time from `_FLASH_CLK_DIV * _MCU_CLK_DIV`: Timer2 / Timer0 / UART reloads (`ScalerCommonTimerFunction.c`; Timer2 reload 0x8DCF = 29233 counts per ms at 350.8, 0xC6E7 at 175.4, 0xE373 at 87.7), delay loop counts and DDC debounce (below).
- `_MCU_SPEED_UP_SUPPORT` = clock above 87: keeps the SDK 9-cycle MOVX wrapper (`_CKCON_MCU_SLOW_CYCLE`) around the NVRAM flash-controller writes (FF60..FF6F); scaler registers and the OSD port need no wrapper at 350.8 MHz [hw]. `_TIMER01_STEP_TIME_MS` is not linked (`t0ev.c` ticks from RCAP2).
- Not clock-derived and unchanged: power-saving (IOSC 28 MHz) and boot (crystal 14.318 MHz) states; their loop counts come from the same formula with their own clock (below).

## Loop counts (class B): `AWTO_DELAY_CNT` in `ScalerCommonPLLInclude.h`
- `count = ceil((T us x kHz / 1000 - ovh clk) / 12)`. Every loop is `mov R7,base; djnz R7,$` in `fw/timer/delay.c`: 12 clk per count (`AWTO_DELAY_CLK_PER_CNT`, DW8051 djnz Rn = 3 cycles of 4 clk); `AWTO_DELAY5US_OVH_CLK` 8, `AWTO_DELAYXUS_OVH_CLK` 20 per outer pass.
- Counts: `delay_audit.py --counts` (350.8 MHz 146 / 116, 175.4 73 / 57, 87.7 36 / 28, XTAL 6 / 4, IOSC 11 / 8). The variable `d_g_ucDelay5usN_Base` (DATA) is set at each clock-state change by `ScalerMcu5usDelayCalc`; `d_isr_g_ucDelay5usN_Call` = Base - `AWTO_DELAY_CALL_CNT`.

- The SDK 26 / 21 at 350.8 MHz is what the old code would have run if the calibration had been skipped (it was calibrated to 105 % only at the stock reload); 4x faster loops, the case Dan flagged.
- Tolerance: ceil() makes the hot loop >= nominal; upper = nominal + one count (0.9 % at 350.8 MHz, 3.7 % at 87.7 MHz for 5 us) + entry. [emu] hot loops 100..108 %; cold (first fetch, ISR) up to 175 %.
- Hardware limit (clk_sweep `delay` check, `rtd_diag.CAL_ROWS`): lower 97 %, upper 150 %. The 96 % run came from a calibration count that was not the formula's; with compile-time counts expect 100..107 % (the diag runs 10 unrolled cold DELAY_5US: 103..138 % cold in the sim).
- IOSC (power saving): formula uses the 28 MHz nominal. The RC oscillator is trimmed, not crystal exact, tolerance not measured [?]; a delay is short by that tolerance. Only `ScalerPLLM2PLLPower` (M2PLL power-up) and the DDC debounce (`_TMDS_DDC_DEBOUNCE_PS` = 55, SDK value kept: 197 us at 100.5 clk per pass, the normal value is 263 us) run timed loops there. Decision for Dan after the one-off IOSC period measurement below.

## Timer waits (class A), our constants (E), spec minimums (D)
- `ScalerTimerDelayXms`, `ScalerTimerPollingFlagProc`, `ScalerTimerWaitForEvent`, timer events, panel T1..T6, backlight, saver frame schedules, key / sound / pump timing count Timer2 ms (`AwtoMs()` deadlines): same wall time at every clock by construction. [emu] Timer2 ms per wall ms 1.00020 (350.8), 0.99996 (175.4), 0.99976 (87.7) in a 2 s steady window.
- Clock switches lose Timer2 time (24 changes in the panel scenario, about 4 ms each on the 7 MHz crystal step): whole-scenario Timer2 / wall = 0.995 [emu]; not a wait error.
- Delay = spec - 10 % rows (panel T-values etc.): `docs/delays.md`; unchanged.
- ACTIVE frame confirm limit (#467, `SysMachineConfirmArm`, `AwtoMs()` deadline; the inventory does not list it): waits for `AWTO_ACT_CONFIRM_IVS` (1) IVS edge at the measured rate, then one pass that pops a fresh off-line measure. Worst case = 1 frame (edge up to a frame after the arm) + 2 passes (edge seen; fresh pop) at `AWTO_PSTG_SLOW_MS` (20 ms, a longer pass logs its own slow-pass line); limit = 1.25 x that: 71 ms at 60 Hz, 75 at 50, 102 at 24. Expiry: 94 10 / 11 line (elapsed + limit), then the judge's reset to search (why 2F). No measured rate: limit 0. Replaces the SDK `_WAIT_TIME_TO_ACTIVE_*` timer (100 ms, no spec), removed.

## Findings and open decisions (2026-11-18/19)
- Decision: delays are build-time constants from `AWTO_CLOCK_MHZ` (above); boot-time calibration deleted. Freed: code -1135 B, XDATA -2 B (map before / after).
- Error found: SDK counts 26 / 21 (`_M2PLL_DELAY*_CNT`) at 350.8 MHz would have run at ~24 % of nominal; boot calibration was skipped above `RCAP2H` 0xE3 [sdk-hypothesis wrong at this clock, derived from the count arithmetic and the sim]. IOSC old counts 3 / 6 gave 43 % of nominal.
- Inventory (2026-11-18): 586 linked sites, 0 FIX / UNKNOWN; classes A 306 (timer), B 157 (micro-delay), C 47 (loop count: 31 NOCLOCK, 15 SCALES-BENIGN, 1 OK), D 13, E 63.
- Finding, not fixed (Dan's call): `AwtoMs()` / Timer2 loses ticks while a high-priority EXINT0 handler runs >= ~1 ms (power-saving priority swap). Sim: 2.0 ms wall = 1.14 ms firmware ms. Timer0 events are unaffected.
  - Gate `wdt` case `t0_arm_from_isr` now judges the EXINT0-armed Timer0 event in wall ms with derived bounds 8.0..12.0 ms: not a firmware regression.
- Gate fixes: `delays` inventory keys were absolute worktree paths (now repo-relative); gates `inputrate` and canary timeouts 90 s.
- Open decisions (listed with ids in `docs/open-decisions.md`):
  - IOSC tolerance: measure the PS Timer2 period vs host clock once; sets the IOSC counts 8 / 6 and `_TMDS_DDC_DEBOUNCE_PS`.
  - `_TMDS_DDC_DEBOUNCE_PS` = 55 gives 197 us vs 263 us normal (SDK comment says 300 us) [sdk-hypothesis].
  - Delete the 807 B diag delay measurement after hardware confirmation of the compile-time counts.
  - DPS17 pass-row pulse counted in only 45 % of phases (existing, #110).
  - 9-cycle MOVX wrapper around `FF60..FF6F` kept; NVRAM write / erase above 87.7 MHz untested.

## Spin loops (class C): 44 rows
- DDC debounce (`ScalerSyncDdcDetectDebounce_EXINT1`): 100.2..100.5 clk per pass [emu]; count = `AWTO_CPU_KHZ_M2PLL / 381` = 920 (350.8) / 460 (175.4) / 230 (87.7) = 262.7 / 263.0 / 263.5 us. SDK comment says 300 us [sdk-hypothesis]; the stock count never gave 300. Sweep [hw]: debounce 920 at 350.8.
- `ScalerDebugMessage` / `ScalerDebug`: 5 FIFO reads, about 5 us at 87.7 MHz, 1.3 us at 350.8: a give-up not a wait (the host drains at I2C rate). Not our log path. SCALES-BENIGN.
- Other C rows: hardware-bound state loops (NOCLOCK) or loops whose pass contains a class A / B wait (power-cut polls = 50 x DELAY_5US).
- No pass-count waits (main-loop passes as time) in our code (grep of `Pass|Cnt|Count` against constants).
- Pulse detection that depends on pass time, not a wait: the DPS17 edge counter misses 4 ms pulses in 55 % of phases at every clock [emu, `input_rate_sim.py` informational line, #110]; the gate's calibration now includes the pulse-triggered long pass (worst gap 12.2 ms at 350.8, 19.8 at 87.7).

## Changes (wrong or unproven at the fast clock)
| file | was | now |
|---|---|---|
| `fw/diag/delaycal.c` boot calibration, `g_ucAwtoCal5/X` (2 B XDATA), `RCAP2H == 0xE3` gate, `AWTO_DELAY_TARGET_PCT` / `AWTO_DELAY_CAL_RCAP2H` | run-time calibration, only at the stock reload | removed (-1135 B code with `ScalerMcu5usDelayCalc`); the diag measurement stays as the hardware check |
| `ScalerCommonMcu.c` `ScalerMcu5usDelayCalc` | M2PLL: calibrated override; IOSC 3 / 6; XTAL 2 / 2 | `AWTO_DELAY_CNT` per state |
| `Scaler_Option.h` `_M2PLL_DELAY*_CNT` enum | SDK counts 26 / 21, 53 / 44 | removed |
| `ScalerCommonPLLInclude.h` | - | `AWTO_DELAY_CNT`, `AWTO_CPU_KHZ_M2PLL / XTAL / IOSC` |
| `Project_Option.h`, `Scaler_Option.h` | `_MCU_SPEED_UP_SUPPORT` from local dimming; F 4, F2 2 | `AWTO_CLOCK_MHZ`; F / F2 per clock |
| `RL6449_Gen_Option.h` `_TMDS_DDC_DEBOUNCE_NORMAL` | `230 * 2` | `AWTO_CPU_KHZ_M2PLL / 381` |
| `rtd_diag.PERIOD` | no 350.8 / 175.4 MHz row: health "RCAP2H not in the Timer2 table" | 0x8D: 29233, 0xC6: 14617 |
| `fw/test/testcmd.c` | sweep target `AWTO_DELAY_TARGET_PCT` from `RL6449_Project.h` | local define (sweep op only; image counts are compile time) |
| `delay_cal_check.var_addrs` | failed on the 32-char truncated map name of the `_EXINT` counters | prefix match |
| `wdt_test.py`, `fw_gates.py` | wdt on the 8052 model (no clock model: the 350.8 MHz boot never reached stage 8) | dw8051; two Timer0 cases judged in wall ms (bounds 12.5 / 15.5 ms) |
| `input_rate_sim.py` | calibration window without pulses (missed the pulse-triggered pass at 350.8) | 6 s with one DPS17 pulse per second |

## Blocking budget (gate `delays`, `delay_audit.py --check`)
- Per function: sum of its wait rows at their bound (micro-delays as written, `ScalerTimerDelayXms` / polls / event waits at their timeout, branch-unaware upper bound) + declared extras; per ISR handler root: the same over everything it can call.
- Default caps: ISR function / handler tree and any function that clears EX0 or EA: 100 us; main-context function: 1000 us. Above the cap = FAIL unless `docs/delay-budget.tsv` has a row for it: `budget_us` (the new cap), `extra_us` (blocking the inventory cannot see: flash erase, AUX retries, the HPD-IRQ loop), `reason` (one line, required), `review` (ok / unreviewed).
- A new wait that pushes a function over its cap fails the gate; raising a cap is a reviewed edit of that TSV. `delay_audit.py --write-budget` adds rows (unreviewed) for functions over their default.

## Waits the inventory cannot see (rows with `extra_us` in `docs/delay-budget.tsv`)
- Timer2 HPD-IRQ loop (`ScalerSyncDpHpdIrqAssertTimer2EventProc_EXINT`, `DP_RX_HPD_IRQ_ASSERT_T2_DELAY`): passes of the 4 us base through `AwtoDelayXus`, in the Timer2 ISR; the 1190 us cap is the maximum count.
  - What it does: Timer2 tick -> wait ((95 - GET_DP_IRQ_TIME_10US) x 10) us with AUX in manual mode -> HPD low; the next tick (HPD high process) ends the pulse, so the wait sets the pulse width.
  - Design (not built): one-shot on Timer1 (16-bit, TMOD 0x11, unused by the firmware; counts what Timer2 counts, 1 count = 1 loop count, so counts = delay us x f_cpu / 12) armed at the tick; its ISR runs the AUX-manual recover and drops HPD. Timer0 events are 1 ms granular and cannot place an edge at 250..950 us.
  - Cost / risk: new vector (Timer1, `SysTimer1Proc`), ISR stack +3 B, ET1 enable in power-saving states; the edge moves from "tick + loop" to "tick + timer", jitter below the loop's (ISR entry latency only). Pulse-width spec: DP 1.4 HPD_IRQ 0.5..1 ms.
  - Test plan: unit 2 DP-1 (or unit 3 DP-4): HPD IRQ pulse width on a scope / source-side AUX log, 20 IRQ events, link stays up; sim: Timer1 vector + pulse width from the PC hooks of `stall_sim.py`.
- `ScalerDisplayDPTx1AuxRead` / `AuxWrite`: per try `DELAY_XUS(400)` blind, then up to 25 x (`DELAY_5US` + AUX-done poll), 7 retries: 805 us per try, 5635 us per call, main context.
  - Design (not built): poll the AUX-done bit (`P9D_B1` bit 5) from the start of each try at 5 us steps and keep the 525 us bound (400 + 25 x 5, the DP AUX reply timeout of 400 us + margin); the blind 400 us goes away, a try ends when the sink replies (typically ~100..200 us). Retry count 7 unchanged (HW retry semantics). Worst case unchanged, typical call about 3x shorter.
  - Test plan: unit 2 DP-1 / unit 3 DP-4 link training + DPCD reads 20 x, eDP panel link up at boot (DPTx is the panel side: 10 boots), compare `AwtoWaitLog` durations.
- Flash sector erase (`ScalerFlashErasePage`): the MCU halts until the flash finishes; capped at the flash datasheet worst case, not shortened by software.
- Interrupt-masked sections: a function that clears EX0 or EA gets the ISR cap (100 us); PhySetDeferred (EX0 masked) is allowed 2645 us by row until the tmds-phy work shortens it.

## Run
- Gate: `scripts/fw_gates.py <stem> --only delays` (about 55 s with both images): panel_sim scenario (cold boot, POWER off / on, signal loss, power saving = IOSC, wake) at the image's clock, class A wall time vs argument, Timer2 / wall, every executed loop site >= 99 % of nominal, image counts = formula, DDC debounce, `delay_audit.py --check`. A sibling image `<stem minus -be>-clk87-be` (`-D AWTO_CLOCK_MHZ=87`) is measured too and compared.
- Manual: `scripts/delay_sim.py BIN MAP --other BIN87 MAP87 --audit`; regenerate the inventory after a build: `scripts/delay_audit.py --write`; counts: `scripts/delay_audit.py --counts`. Logs `tmp/logs/delay_sim.log`, `tmp/logs/delay_audit.log`.
- Sim coverage: 27 of 379 compiled loop sites run in the panel scenario (the rest are in paths the sim does not reach: DP RX, HDCP, DDR training variants); the others rest on the formula and `scripts/delay_cal_check.py`. `ScalerTimerDelayXms` is not called in the scenario (0 calls).

## Add a delay
- Use a Timer2 wait (`ScalerTimerDelayXms`, timer event, `AwtoMs()` deadline), or `DELAY_5US` / `DELAY_XUS` for <= 1 ms: never a counted loop of your own.
- Build, run `scripts/delay_audit.py --write --map <HWTEST image .map>` (the HWTEST build links every site; the default image links a subset, extra rows only show as `info`), set the new row's verdict (OK / NOCLOCK / SCALES-BENIGN with the reason), commit the TSV. The gate fails on a linked site that is not in it.
- Spec minimum: value = datasheet - 10 %, source in the row `spec`; timeout: 1.25 x expected worst case (host processes: stall rule), expiry logged.

## Hardware verification plan (unit 3, one session at the default 350.8 MHz image, not run)
| check | how | expect | tolerance | tests which change |
|---|---|---|---|---|
| loop counts 109 / 87 | `clk_sweep.py` `delay` check (diag `usDelay5us10` etc. read at boot) | DELAY_5US 100..107 %, DELAY_XUS(100) 100..107 % | 97..150 % | `AWTO_DELAY_CNT`, `ScalerMcu5usDelayCalc` |
| Timer2 reload 0x8DCF | `tick` + `formula` checks vs crystal | 1.000 | +-0.5 % | `AWTO_CLOCK_MHZ` dividers |
| fw ms vs host ms | `heartbeat` check | 1.000 | +-1.5 % | same |
| DDC debounce count | sweep info line | 920 | exact | `_TMDS_DDC_DEBOUNCE_NORMAL` |
| DDC/CI reply latency, sync-log ms stamps, boot to first picture | `./dev.py health`, `sync_log` stamps vs host clock, `boot_profile.py` | stock spread | +-10 % | timer constants |
| panel VDD / backlight pin timing T4..T6, key debounce / repeat | `dev.py health` pins, `key_hold` + ring stamps | as `panel_sim` (T4+T5 >= 270 ms, T6 >= 900 ms) | +-3 ms | timer constants |
| NVRAM write / erase at 350.8 MHz, soak | `nv_test.py` flushlog + read back, settings save / reload | wrote N B, read back identical | exact | kept 9-cycle MOVX wrapper (FF60..FF6F untested above 87.7 MHz [hw]) |
| IOSC period (power saving) | read Timer2 period in power saving vs host clock (PS reload 0xFB) | 1.000 | measure: sets the IOSC tolerance | IOSC counts 8 / 6, `_TMDS_DDC_DEBOUNCE_PS` |
| M2PLL power-up (`ScalerPLLM2PLLPower` 5 us at IOSC) | wake from power saving x20, HDMI lock | no failed wake | 0 failures | IOSC counts 3 -> 8 |
| `ScalerTimerDelayXms` | not called in the sim scenario: boot with the wait log ring (`AwtoWaitLog`) | arg - 1 .. arg ms | +-1 tick | timer constants |
| HDMI / DP link, audio | soak with source, audio test tone | no drop | - | whole clock change |
- Not observable without a scope / logic analyser: each DELAY_5US / DELAY_XUS site against its datasheet (PHY settle, AUX 30 us, I2C bit times). The diag measures them against Timer2, which shares the PLL: it proves the ratio; the absolute time rests on the Timer2 / host heartbeat check.
