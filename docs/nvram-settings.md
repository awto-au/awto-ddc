# NVRAM: stores, flush gate, write policy

- Hand-written. Field lists are generated, not kept here:
  - Registry rows (stored flag, range, default): `docs/settings.md` (`scripts/settings_gen.py`).
  - SDK item ids + SDK struct fields (byte.bit, defaults, registry duplicates): `python3 scripts/nvram_list.py` (offline; writes `tmp/nvram-settings.md`). `--unit N --map MAP` adds live RAM values (read-only, needs the debug link).
- Replaced the 2026-11-12 generated snapshot (unit 2 live values, removed-worktree sources) on 2026-12-09, #374.

## Stores

| store | where | format | writers |
|---|---|---|---|
| SDK | bank 15 pages 11-12, flash 0xFB000-0xFCFFF | 16 B items (14 B payload), EEPROM emulation, unchanged items not written (SDK compare), page move every ~239 item writes | the flush gate only |
| AUX | SDK items from `AWTO_NV_AUX_ID` 0x40 (same store) | aux block: check byte + registry rows without an SDK field | the flush gate only |
| REG (retired) | flash 0xFD000-0xFEFFF | old registry record: read once at the first boot of the #151 layout, never written; 0xFD000 now holds the flash manifest (`docs/flash-registry.md`) | - |

## Flush gate

- `fw/nvram/nv_gate.c`, constants `AWTO_NV_*` in `fw/sdk/Project/Header/RL6449_Project.h`.
- Writes when ACTIVE stable `AWTO_NV_STABLE_MS` (10 s), no DDC/CI for `AWTO_NV_DDC_IDLE_MS` (10 s) and `AWTO_NV_SAVE_MS` (2 s) since the last change (Dan 2026-11-20; menu / selector close skips the 2 s: 'Saving to memory' card).
- Forced `AWTO_NV_FORCE_MS` (60 s) after the first dirty value (sync row D4 12 'forced at max wait'); still needs ACTIVE >= `AWTO_NV_FORCE_STABLE_MS` (3 s): never inside a switch / sync / training.
- At once at power off / power-saving entry, and at flash prepare (#404).
- Why: a flash halt blocks DDC/CI, DP AUX, the TMDS ISR and the tick for 80-600 ms (#150). DDC/CI handlers only mark dirty.
- Counters: `g_stAwtoNv` (`scripts/nv_test.py`).

## Write policy (#151, Dan 2026-11-18)

- No unchanged writes: registry equal value = no dirty (`set_put`); the SDK item compare skips equal items; menu close with nothing dirty = log line only; `nv_store` skips a payload equal to the newest slot (`fw/rtdfw/tests/host/test_nvequal.c`).
- Input switch (selector choice) is written by the gate only. KVM / auto search are never stored; the registry record is retired (no duplicate write).
- Panel used time (Dan 2026-11-20): the RAM counter keeps counting; the 20 min SDK timer only marks it pending (no flash). Stored only by a flush that writes another item (`AwtoNvWrite`, item compare skips an unchanged one), never alone, never on a timer, never at power-off by itself. A power cut loses the time since the last unrelated write (accepted).
- Flash halts (`g_stAwtoNv.usOps` = page programs + erases), `scripts/nv_policy_sim.py`, fast core, 1080p60, 2026-11-18, before = 9a0e583 tree e9a3c32, after = b316d882:

| scenario | before | after |
|---|---|---|
| 10 equal VCP 0x10 sets | 0 | 0 |
| menu open + close, no change | 0 | 0 |
| input switch D2 -> D3 (selector, idle commit) | 8 (4 items) | 6 (3 items) |
| 25 min of backlight | 0 (1 save deferred, rode along with the next flush) | 0 |
| one changed VCP 0x10 set (gate) | 6 (3 items) | 4 (2 items) |
| POWER off | 4 | 4 (power status; no panel-only write) |

- Burst test, unit 1 (HDMI D3, bus 18), 2026-11-21, `scripts/nv_burst.py`: 20 x `gui set osd_transparency` (alternating 40 / 45, 3 s per call = 52-65 s, DDC/CI traffic throughout) then 75 s idle.
  - main 6439f66b (gate 3 s / 500 ms / 30 s): 11-12 flush episodes (a write after almost every call).
  - nv-policy fa57f59d (gate 10 s / 10 s / 60 s): 1 flush, 'forced at max wait (60s)', 2 programs (OSD data + used time), 5 ms.
  - One set then idle: written 10 s after the last DDC/CI (gate open, 'OSD data, panel time'); value 55 survived an ISP MCU reset.
  - Set then DDC/CI sleep 2 s later: flush at once (counter `why` 3), not after 10 s.
