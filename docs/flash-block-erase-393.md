# Recoverable full-image erase prototype (#393)

Review date: 2026-11-29, Australia/Sydney. Software only. No monitor, ISP,
DDC, debug link, display configuration, reset, relay or firmware deployment
was accessed. This is an offline planner plus an injected execution prototype,
not a new live-flasher option. Main's behaviour is unchanged.

## Decision and current work checked first

Use 64 KiB D8 erases only for fully changed, aligned, unprotected blocks outside
bank zero. Keep 4 KiB erases for everything else, and for all resumed operations.
Never erase an unchanged neighbour and reconstruct it from a backup. Keep
standalone WREN/WEL checks, engine busy polling, WIP polling, blank checks,
sector verification and a final verification pass.

Inspected before implementation:

| Source | Current finding | Consequence |
|---|---|---|
| [Main cac1c66f7ce73112787040d11f6f5c7903a980e0](https://github.com/awto-au/awto-ddc/commit/cac1c66f7ce73112787040d11f6f5c7903a980e0) | Latest `rtd_flash_image.py` change is 87b448ed, 23 Nov; no block erase path | Prototype is additive, no production loop replacement |
| [#393](https://github.com/awto-au/awto-ddc/issues/393) | Open; no subsequent comments at review | No claimed vendor-flow experiment after the reported decode |
| [#383 decoded sequence](https://github.com/awto-au/awto-ddc/issues/383#issuecomment-7233317473) and subsequent comments | ISP algorithm decoded; later portal work obtained no RTD2795 image | Do not infer a compatible dual-image layout or boot-flag address |
| [dp-flash-speed](https://github.com/awto-au/awto-ddc/tree/dp-flash-speed) | GitHub comparison reports behind main, no ahead commits | Intel AUX fast path is already in the baseline |
| [Draft PR #97](https://github.com/awto-au/awto-ddc/pull/97), head 44e12c22 | Unmerged storage, debug-interlock and recovery safety work; 17 files, 3 commits | Do not reimplement/overwrite that work; reconcile before live-flasher integration |
| [#397](https://github.com/awto-au/awto-ddc/issues/397) | Host blanking can masquerade as flash/health failure | Keep the host awake; diagnose display state before any reflash |
| [Registry at main](https://github.com/awto-au/awto-ddc/blob/cac1c66f/scripts/devices.json) | Unit 3 AWT26110003 only on Intel card1-DP-1; AUX-fast 175 sectors/52 s | Use this baseline; unit 1/2 are working displays, Philips is a reference |

Current main's `recover_isp` can reset while repairing a stuck engine. A block
can leave sixteen sectors incomplete, so this prototype never calls it. Any
uncertain transport/engine/WIP failure stops with durable intent and no reset.
Recovery re-entry itself needs separately approved handling. No claim is made
that a mixed multi-bank image can boot or survive a power cut unattended.

## ISP-entry register database findings

Authority: `re/regdb/RTD2795T-CG.tsv.gz`, checked locally against the vendor write
values in #383. ISP register nn means system register FFnn. Definitions are
register facts, not measured effects of applying the vendor setup on unit 3.

| Register | Regdb name | Vendor value and decoded effect |
|---|---|---|
| FF6C / ISP 6C | READ_INSTRUCTION | 00: normal read, rising-edge SO latch, falling-edge SI output, zero SI delay. Bits 7:6 select read mode; 5, 4, 3:2 select timing |
| FFED / ISP ED | MCU_CONTROL | 88: port_pin_reg=1, flash_clk_div=2, mcu_clk_sel=0 (crystal source), ckout_sel=0. Bit 6 is `isp_addr_inc_ddc1`, a received slave-address LSB indication, not an ordinary clock control |
| FFEE / ISP EE | MCU_CLOCK_CONTROL | 04: mcu_clk_div=1; isp_mode=0 (ordinary ISP); mcu_peri_non_stop=0; reset bits clear. Reset RMW setting bit 1 retains divider, mode and peripheral bits, whereas main's plain 02 write does not |
| 06A0 | OSC_TRIM_CTRL0 | 74 versus reset 54 changes trim_resolution bit 5 from 1000 to 2000 reference counts. trim_en bit 7 remains 0; trim_done bit 6 is a status bit. This does not by itself prove trimming started or any higher flash-clock ceiling |
| FF1B | ADC_DDC_ENABLE | 02: debounce enabled, external EDID SRAM channel bit 0 off |
| FF1C | ADC_DDC_CONTROL_1 | 30: SDA debounce three latch stages, crystal reference, divide 1 |
| FF1D | ADC_DDC_CONTROL_2 | 1C: DDC/CI, ISP and segment channels enabled |
| FF1E | DDC0_DDC_ENABLE | 02: debounce enabled, external EDID SRAM channel bit 0 off |
| FF1F | DDC0_DDC_CONTROL_1 | 00: no SDA latch stages, crystal reference, divide 1 |
| FF20 | DDC0_DDC_CONTROL_2 | 1C: DDC/CI, ISP and segment channels enabled |
| FF2C | DDC1_DDC_ENABLE | 02: debounce enabled, external EDID SRAM channel bit 0 off |
| FF2D | DDC1_DDC_CONTROL_1 | 00: no SDA latch stages, crystal reference, divide 1 |
| FF2E | DDC1_DDC_CONTROL_2 | 1C: DDC/CI, ISP and segment channels enabled |

Reproduce the field decode without hardware:

```sh
python scripts/regdb_query.py RTD2795T-CG fields --reg READ_INSTRUCTION
python scripts/regdb_query.py RTD2795T-CG fields --reg MCU_CONTROL
python scripts/regdb_query.py RTD2795T-CG fields --reg MCU_CLOCK_CONTROL
python scripts/regdb_query.py RTD2795T-CG fields --reg OSC_TRIM_CTRL0
python scripts/regdb_query.py RTD2795T-CG regs --addr 0xFF1B-0xFF2E
```

The vendor selects crystal-derived clocking. This is not evidence for raising
the previously measured 116.9 MHz runtime flash ceiling in `docs/clock-sweep.md`.
Normal READ is rated differently from FAST_READ; do not apply 6C=00 while
retaining an overclocked runtime clock. The DDC writes can affect channel
routing/debounce and auto-increment transport assumptions. None of these setup
writes is implemented by this prototype. Treat clock, DDC and oscillator changes
as separate experiments after the erase-only comparison, with a new approval.
Keep the existing verified WRSR=9C reprotection and CRC calibration/done handling.

## Flash erase support and latency

Primary source: [Macronix MX25L8006E v1.6, PM1613, 28 Aug 2017](https://www.macronix.com/Lists/Datasheet/Attachments/8680/MX25L8006E%2C%203V%2C%208Mb%2C%20v1.6.pdf),
instruction table, sections 8-10, Figure 21 and Table 13.

| Erase | Opcode | Datasheet typical / maximum | Prototype |
|---|---|---|---|
| 4 KiB sector | 20 | 40 / 200 ms | Default, partial/differential/recovery |
| 64 KiB block | D8; datasheet also lists 52 for BE | 0.4 / 2 s | Opt-in D8 only, aligned, all sixteen sectors changed |
| Whole chip | 60 or C7 | 3.5 / 6 s | Forbidden: would destroy settings and recovery data |

Do not assume opcode 52 means 32 KiB on this part. The cited part's BE section
describes 64 KiB and Figure 21 labels it 52 or D8; a generic SFDP note naming
32KB is not proof of a supported 32 KiB erase. No 32 KiB planner operation is
implemented. JEDEC C2 20 14 alone is also not unique to this exact part: confirm
the fitted model from existing board evidence and, if needed, a separately
approved SFDP read before expanding capabilities. The vendor's unknown-flash
fallback must never be adopted.

Keep 0.25 s sector engine/WIP limits. The injected block backend uses 2.5 s
for each wait (1.25 times the block erase maximum), rather than reusing the
sector limit or blindly adopting the vendor's 30 s limit. The sequential waits
can together last about 5 s plus transport overhead; expiry always aborts.

## Command overhead and comparison with 52 seconds

For B eligible blocks, replace 16B sector erases with B block erases. Each erase
retains ENGINE_OPS setup, standalone WREN and its status checks, engine idle,
and explicit WIP polling. Programming page counts and sector verification do
not shrink. The prototype records setup, engine and WIP timings separately.

Main's projection constant `(33 writes, 8 reads)` includes other sector work;
it is **not** an exact erase-command count and must not all be multiplied by
the number of eliminated erases. Setup is six register writes; remaining
WREN/address/status costs depend on AUX batching and variable poll counts.
Measure the physical transaction trace instead of borrowing old NVIDIA rates.

An intentionally optimistic geometry-only example with 175 changed sectors,
10 eligible blocks and 15 sector erases would use 25 erase commands instead
of 175 (150 fewer, 85.7%). Exact eligibility cannot be recovered from a sector
count: unchanged holes, protected data, bank zero and the final partial block
reduce B. For the same 160 sectors, silicon erase time is 6.4 s versus 4.0 s
at datasheet typical values, or 32 s versus 20 s using the maximum-time columns.
These are latency models, not measured savings or a bound on an individual pair.

Let H be measured fixed overhead per erase excluding silicon busy time:

`saving = B * (16*tSE - tBE + 15*H) - extra blank/read/checkpoint cost`

For B=10 and H=1/5/10 ms, fixed-command savings are 0.15/0.75/1.50 s; typical
silicon savings add 2.4 s. Applying just those terms to the historical 52 s
would give 49.45/48.85/48.10 s, before additional safety costs. This is a
sensitivity calculation, not a forecast. In particular this prototype uses
full readback and durable per-sector checkpoints and will not reproduce the
52-second CRC-mode run's total cost. A matched sector-policy run of this same
prototype is the fair A/B control. The 52-second result remains a contextual
reference until its image, changed-address list and phase logs are recovered.

## Planner and recovery invariants

`scripts/flash_erase_plan.py` is stdlib-only apart from existing pure project
memory/state modules. Its command line only reads local files and prints JSON:

```sh
python scripts/flash_erase_plan.py CURRENT_LOCAL_SNAPSHOT.bin UNIT3_TARGET.bin --erase-policy sector
python scripts/flash_erase_plan.py CURRENT_LOCAL_SNAPSHOT.bin UNIT3_TARGET.bin --erase-policy block64 --command-ms 5
python scripts/flash_erase_plan.py CURRENT_LOCAL_SNAPSHOT.bin UNIT3_TARGET.bin --erase-policy block64 --recovery
```

Those placeholders are local files, not devices. Never use a live flasher's
"dry run" as a substitute: it enters ISP, halts the MCU and can reset on exit.
No new dump of our own firmware was taken or retained. An approved live harness
can keep the before/current/after bytes in RAM and persist hashes and intent
only, respecting the project's no-own-build-dumps policy.

Rules implemented and covered by tests:

- Target length must be a positive multiple of 4 KiB, at most CODE_END from
  `chip_mem`. No padding to a 64 KiB boundary, no chip erase.
- Never erase an unchanged sector. A hole in a block forces all changed members
  of that block to sector operations. No read-modify-erase-restore operation.
- Built-in protected ranges include the complete bank 15 and every `CM.RESERVED`
  region. Additional `--protect START:END:NAME` ranges are additive. Any changed
  sector intersecting a protected byte is refused, even on the sector path.
- In particular, `msg` at 9E000-9FFFF is a build-owned reserved message table.
  A target changing it is refused, not silently patched or called complete.
  Supporting a deliberate message-table replacement needs a separately reviewed
  ownership policy; this conservative prototype provides no bypass.
- Per-unit EDID/calibration or any other data inside code banks must be supplied
  as additional protected regions by the live caller. A generic snapshot cannot
  discover unknown embedded data. Reuse `volatile_map`/image metadata during
  integration; reject images whose layout/ownership is not known.
- Bank zero always uses sectors, with common/boot last and reset-vector sector
  zero last of all. Other block erases necessarily group their common and banked
  bytes together. The MCU must remain halted throughout the mixed image.
- Before erasing one unit, save the entire affected set as unknown in a separate
  host journal, file fsync, atomic rename, directory fsync. Never replace the
  existing host flash-state or on-device manifest/recovery data.
- Blank-check the whole erased range using readback before programming. Then
  program and readback-verify each 4 KiB sector, including all-FF targets.
  Re-read a mismatch once; persistent verification or blank failure repairs
  only the affected sector with erase, blank check, program, verify. A failed
  block blank check repairs all sixteen sectors individually. Never replay D8
  after some neighbours have verified.
- Persist checkpoints after each verified sector. A storage fault during a block
  finishes the already-erased set, then stops before another erase. Intent-save
  failure prevents the erase. Unrecoverable bus/verification errors stop immediately.
- A soft stop finishes the current erased unit. A hard interruption leaves the
  durable full-block intent. Resume re-reads actual flash twice and uses sector
  recovery, never journal hashes alone. Already matching sectors are skipped.
- Plan and journal are bound to target SHA-256, original plan and unit serial.
  The before snapshot must still match. Preserve a SHA-256 over all bytes outside
  the original authorised erase set, and check it on resume and at completion.
- Final full readback must equal the target and the preserved-region digest.
  Only then mark complete. Neither core nor injected adapter can open a device,
  reset, power-cycle, or declare a boot/health pass.

`scripts/rtd_block_erase.py` adapts an **already acquired** `Rtd` object. It uses
the named FF60/61/64 register facts, D8 and existing `program_page` handling,
retaining the existing page-level byte fallback. It does not use the existing
image retry function because that may reset a mixed image. Its erase events
include address, size and setup/engine/WIP/total seconds. Mocked register traces
prove the D8 sequence and both polls; real silicon acceptance remains untested.

## Exact unit-3-only hardware benchmark procedure (proposed, not executed)

There is deliberately no hardware CLI in this patch. First reconcile the live
session wrapper with PR #97 (debug interlock, durable flash-state, stop/exit,
diagnostics and ownership). The following is an operation-level procedure for
that wrapper, not a claim that a deployable benchmark command already exists.
Do not manually call `execute` from an unowned or running session.

1. **Offline preparation:** pin this review commit and the reconciled wrapper
   commit; choose an already built, gated, known-good image A for AWT26110003 and
   a second such image B. Record absolute paths, SHA-256, sizes and build gates.
   Require 4 KiB alignment, length <= F0000, unit-3 EDID, explicit ownership
   ranges and no changed protected sectors. Keep the approved recovery image
   and existing recovery records. Do not rebuild images between arms.
2. **First approval, before any hardware probe:** present those exact hashes,
   unit 3 / AWT26110003, Intel card1-DP-1, proposed identity/EDID reads, debug-link
   disable, ISP entry, JEDEC/SFDP if needed, read-only clock/status capture,
   in-RAM double snapshot, and the proposed exit reset. No erase/program/relay
   is included in this first stage. Do not use cached bus numbers. The known
   historical AUX node is drm_dp_aux0, which must be revalidated. No access to
   units 1/2 or the Philips; no display-mode/layout changes.
3. **Approved preflight:** keep GNOME awake with the existing idle-inhibitor
   mechanism from `host_dpms.py`/watchdog notes. Acquire the per-unit and host
   debug/ISP locks, confirm debug silence, bind EDID serial to Intel DP-1 and
   its AUX/I2C node, confirm ISP-enabled and two identical C2 20 14 IDs. Capture
   FF6C/ED/EE/E9, 06A0 and status without changing clock/DDC/oscillator setup.
   Wait for engine/WIP idle before reading flash. Stop on ambiguity or unstable
   reads; do not reset/recover/reflash automatically as a diagnostic response.
4. **Offline plan review and second approval:** generate sector and block64 plans
   for A->B and B->A using the approved snapshot/image data; list every address,
   block and sector count, protected ranges and final image hash. Confirm actual
   B>0 eligible blocks. Present the exact wrapper invocation once it exists,
   backend mode (Intel AUX-fast, burst chunk unchanged, byte fallback logged),
   full-readback blank/verify mode, journal path and boot-last order. Seek explicit
   approval for the initial normalisation to A, six timed image transitions,
   verified 9C reprotection and one reset/health read after each complete image.
   Keep the final successful A image if approved. No relay or power cuts.
5. **Matched six-arm sequence:** normalise to A with the existing sector path,
   verifying it fully before timing. Run A->B sector, B->A block64, A->B block64,
   B->A sector, A->B sector, B->A block64. This gives three observations per
   policy and includes both directions. If only one direction has eligible
   blocks, select another approved image pair or report the limitation. Do not
   force unchanged erases with `--full` to manufacture comparable counts.
6. **For every arm:** use a fresh journal and stable in-RAM snapshot, identical
   transport, clocks, image pair, blank/verify mode, lock and checkpoint policy.
   Record monotonic total session time and separate ISP entry, preflight/diff,
   intent fsync, setup/WREN, erase engine busy, WIP, blank, pages, verify, final
   read, reprotect and reset/health times. Record changed-sector addresses,
   D8/20 counts, nonblank pages, physical AUX transaction counts, poll counts,
   retries and byte fallbacks. Hash retained ranges and settings before/after.
   Use the existing tracing mechanism equally in both arms. A logger failure
   must not interrupt a partially erased block.
7. **Acceptance:** zero bytes changed outside the reviewed erase set; complete
   target readback match; bank-15, reserved, settings and recovery digests
   identical; Rotate 180 and console Always preserved; no unexpected resets,
   missing journals, lost verified sectors or persistent verification failures.
   Transport must remain Intel AUX-fast. After a verified image only, check
   protected SR mask 9C, reset, then the existing unit-3 health baseline (13/13
   when the host display is awake), input and serial. Any safety mismatch fails
   the candidate regardless of speed.
8. **Performance gate:** report median and range for each arm and each direction.
   Require observed D8 count equal to the plan, exactly 15 eliminated erases per
   block, at least 10% lower median erase phase and at least 5% lower median
   matched total write phase, with no extra retries/fallbacks. If variation masks
   5%, report inconclusive and seek approval for repeats; do not silently add
   cycles. To claim improvement over 52 s, additionally reproduce its exact
   image/delta/modes and timing boundary and achieve <=49.4 s under that same
   protocol. The stricter readback prototype alone cannot establish that claim.
9. **Fault tests:** offline interruption/storage/verification tests are included.
   Do not cause a physical interruption, inject corruption, power-cut, clock
   change, suppress WIP or drop WREN in this benchmark. Each would need a
   separate exact operation proposal and explicit approval. If a real failure
   occurs, remain halted; retain journal and existing recovery metadata, inspect
   the cause, then seek approval for sector-only recovery of that same image.

Unit 3 has no assigned relay; so-th-1 powers unit 2 and must never be operated
for this test. A mains loss could boot a mixed image; external HDMI recovery
access would require Dan's cable change and separate approval.

## Offline validation

Result: **111 tests passed** across the five modules below, including 53 new
planner/execution/adapter cases. Ruff, Python compilation and whitespace checks
passed. The environment emitted one pytest plugin deprecation warning; no test
failed or required a firmware image. No full firmware build or simulator gate
was run because production firmware and flashing entry points are unchanged.

```sh
python -m pytest tests/test_flash_erase_plan.py tests/test_flash_incremental.py \
  tests/test_flash_aux_fast.py tests/test_flash_burst.py tests/test_flash_stop.py -q
python -m ruff check scripts/flash_erase_plan.py scripts/rtd_block_erase.py tests/test_flash_erase_plan.py
python -m compileall -q scripts/flash_erase_plan.py scripts/rtd_block_erase.py tests/test_flash_erase_plan.py
git diff --check
```

The added tests exercise the actual planner/executor, a bit-clearing NOR model
and the injected adapter register trace. They do not establish live flash
timing, analogue signal integrity, clock tolerance or successful hardware recovery.
