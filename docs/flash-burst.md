# Burst page program (#12)

`rtd_flash_image.py --write-mode burst` (default); `dev.py flash` takes the unit's `write_mode` from `scripts/devices.json`, `--write-mode` overrides.

## Protocol facts
- 0x70 `PROGRAM_DATA_PORT` = "write data port to SRAM", 0x71 `PROGRAM_LENGTH` (8 bit, len-1), 0x6F bit4 `prog_buf_wr_en` (SRAM writable), bit5 `prog_en` (start, auto-clear), bit0 `rst_flash_ctrl` [regdb RTD2795T-CG page FF]
- Page SRAM = 256 B (0x71 = 255 is the max). No FIFO-depth field beyond that in the regdb
- 0x70 is a port, not a register file: no per-byte address, the SRAM write pointer advances per byte [oss: all tools]
- Burst sizes in the wild:
  - ghent360/RTD-2660-Programmer, KunYi/RTD266x: 63 B per write (their USB-I2C gizmo's 64 B limit), 5 writes per page, wait only on 0x6F bit6 (RTD2660) [oss]
  - naorunaoru/rtdflash (RTD2795 family, same ISP slave 0x4A): ONE 256 B write to 0x70 per page through an RP2040 (`i2c_write_timeout_us`, 100-550 kHz), gated by 0x6F.4 before, 0x6F.5 after [oss]
  - wbcbz7/RTDTool-Comm-CH341A (Comm shim only), balika011/realtek_display (docs/firmware repo, no programmer code): no extra protocol info
- No RTD27xx-specific burst limit found. The ISP slave takes 256 B in one transaction on RTD2795; unverified on this unit through GMBUS

- DP-AUX buses use the two-transfer page path of `docs/flash-dp-aux.md` (`--aux-fast`); the 0x4A burst above remains its fallback and the DDC path.

## Host bus limits (i915, kernel 7.1 `intel_gmbus.c`)
- GMBUS byte count: 9 bit, 511 max on display ver >= 9 (`GEN9_GMBUS_BYTE_COUNT_MAX`), 256 before. Bigger messages are split into separate GMBUS cycles (new START + address) = broken stream, so gen<9 needs `--burst-chunk <=255`. Here: Tiger Lake class (`gmbus tc3`) = ok
- `gmbus_xfer_write_chunk` feeds 4 B per GMBUS3 write and waits HW_RDY per dword
- i2c-dev: `I2C_RDWR` message len <= 8192, <= 42 messages; `write()` <= 8192 (`i2c-dev.c`)
- Resend hazard (#12): `do_gmbus_xfer` restarts the whole transfer on ENXIO when the failing message is index 0 (once). A mid-message NAK on a 257 B write would duplicate the accepted prefix in the FIFO

## Design
- `Rtd.burst_write`: one `I2C_RDWR` of 3 messages: `[0x6F select][read 1][0x70 + data]`. The select+read pair is an index cycle (i = 0); the data write is i = 2, so a mid-data NAK surfaces as ENXIO instead of being resent. The read byte is 0x6F (buffer-writable check for free)
- Burst error: flush the partial page (kick a program of it into the sector that gets erased and redone, so the SRAM pointer restarts at 0), raise `RuntimeError`; the sector redo runs in byte mode; `SECTOR_TRIES` + CRC/readback verify unchanged
- Not validated: whether the engine resets the SRAM pointer on start (the flush assumes it; `rst_flash_ctrl` is the alternative)
- Tests: `tests/test_flash_burst.py` (bus-level fake with i915 first-message resend model)

## Time estimate (bus arithmetic, 100 kHz, 9 clocks/byte = 90 us)
- Byte mode: 4096 msgs x ~340 us (3 bytes on the wire + driver) = 1.4 s/sector (matches the measured ~1.4 s)
- Burst: 16 pages x 258 wire bytes x 90 us = 0.37 s, + per page ~7 small transfers (addr x2, poll, preface read, 6F r/w, done poll) ~4 ms = 0.07 s -> ~0.45 s/sector
- Sector 2.5 s -> ~1.55 s (erase, CRC ops, setup unchanged); 152-sector image ~380 s -> ~235 s. Assumes all 16 pages non-blank, no NAK redo (each redo costs ~1.5 s)

## Bus rate: rated max | board allows | we run | why the gap (#12)
| link | rated max | board allows | we run | why |
|---|---|---|---|---|
| ISP slave 0x4A (flash) | not documented | 1 MHz measured clean (4 flashes of 34 sectors + 1 full image, 0 retries/redos) | 100 kHz default; 1 MHz with `tools/gmbus_rate` loaded | i915 hardcodes `GMBUS_RATE_100KHZ`; rate set by `scripts/gmbus_rate.py load 1000` |
| firmware debug slave 0x35 (rtd_diag, osd_test) | not documented | 1 MHz NAKs intermittently (diag read failed 2 of 4 runs) | 100 kHz | measured failure: unload the module for diag/OSD work |
| ISP slave 0x4A on AMD RX 5600 XT HDMI DDC (amdgpu DM HW I2C, unit 1 bus 17) | not documented (scaler); HDMI DDC 100 kHz | 800 kHz requested (~705 kHz on the wire) 0 errors; 900 kHz: every EDID read garbled, ISP NAKs; 1000 kHz: ~58 % errors | 100 kHz default; 800 kHz only with `dev.py flash --fast-ddc` (module around ISP) | 800 = highest clean (900 fails); opt-in: unit 2 (DP-6, same card) locked up during the first 800 kHz flash, cause open (Dan 2026-12-09, #433) |
- amdgpu: `amdgpu_dm_i2c_xfer` hardcodes `cmd.speed = 100`; no module param / sysfs / debugfs knob. `tools/amdgpu_ddc_rate` kprobes `dc_submit_i2c` and rewrites the speed for one link (`scripts/amdgpu_ddc_rate.py load <kHz> --adapter N`); the HW engine's own transaction timeout scales with it (`get_transaction_timeout_hw`).
- Sweep: `scripts/ddc_rate_probe.py` (EDID 128/256 B + ISP 0x6F / 0x67-0x69 reads, 200 each per rate); numbers in #433.
- GMBUS0 rate bits 10:8: code 1 = 50 kHz, 0 = 100 kHz measured; code 2 ("400 kHz") measures 100 kHz on Raptor Lake UHD 770; code 3 = 1 MHz. No 400 kHz step exists on this host
- Module: `tools/gmbus_rate/` sets `bus->reg0` (offset 1100 in `struct intel_gmbus`, from i915 BTF via pahole); unload restores. Numbers and EDID timing proof: #12
- Proposal (not implemented): `dev.py flash` loads 1 MHz around the ISP write only (`gmbus_rate.py load 1000` before `rtd_flash_image.py`, `unload` in a finally and before the post-flash diag); needs `sudo -n`

## Stop and exit rules (#177)
- Time budget (`--max-min`, dev.py 20 min) is checked BEFORE the first erase: a dry page program (256 x 0xFF at 0x000000, NOR clears no bits, flash protected anyway; sector 0 re-checked) is timed in the session's write mode, plus per-sector fixed messages + tSE max
- Over budget: byte -> retried as burst; still over -> rc 8, nothing erased, reset sent (old image runs)
- Burst dry page fails -> the run uses byte (#167)
- Once a sector is erased the run never stops for time; after 5 sectors the measured rate is logged only
- No scaler reset (0xEE <- 0x02) while the image region is mixed: erased / part-written this session, or manifest source `write-in-progress` / `write-failed` from an earlier one. MCU stays halted in ISP; a rerun on the same bus continues. A reset or power cycle boots the mix: over DP the AUX bus dies with it (no HPD), recovery then needs an HDMI DDC cable (ISP is hardware there)
- Last line of every run: `UNIT STATE: ...`; `dev.py flash` repeats it from the manifest on failure
- Bus kind: `i2cbus.bus_kind` (i915 `gmbus` = ddc, `AUX` = dp-aux, else the DRM connector's ddc link); NVIDIA names DP and HDMI alike -> `devices.json` `bus_kind`. Byte on dp-aux is always switched to burst (~90 s per sector in byte there)
- Per-sector order (`boot_last`): banked sectors of banks 1.., bank 0 banked (DDR/startup init), common of banks 1.., bank 0 common last. A relinked mixed image still does not boot (cross-bank calls); the budget is the guard
- Tests: `tests/test_flash_stop.py` (fake clock + DP AUX message costs)
