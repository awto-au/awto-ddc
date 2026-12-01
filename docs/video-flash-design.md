# Flash over the video path: design + feasibility (#403)

Status 2026-12-02, offline study + stage 1 (format, encoder, decoder, C decode model, tests). No hardware, nothing flashed, no writes to any unit.
Tags: [HW] measured here, [regdb], [SDK] source read, [calc] arithmetic from tagged inputs, [guess], [measure] = a hardware step answers it.
Builds on `docs/self-flash.md` (#232; layers, risks, T0-T6 test plan), `docs/data-channels.md` row 26, `docs/ddr-map.md`, `docs/ddr-draw.md`, `docs/flash-registry.md`.

## Verdict
- GO for a staged study; the transport (video frame -> DDR) is proven, the missing parts are the firmware flash writer for code sectors and the DDR read loop.
- Design: host sends the image as 16-level video frame(s); firmware freezes the frame (the flash frame stays on the panel), validates it, then a pinned updater in a never-rewritten bank programs flash sector by sector, with an OSD progress overlay.
- Link speed is not a limit (a 4K frame holds the whole image 7x). The limit is flash: erase ~70 ms/sector + program (3 ms/page max).
- Estimate: ~40 s full image (202 sectors), ~8-19 s for a typical incremental, on ANY DP/HDMI port (NVIDIA included). Today: 37 min NVIDIA, 13 min after #380 levers, 26 s HDMI 1 MHz, 62 s Intel AUX.

## 1. Firmware self-flash

### What the SDK does (file:line, main e665717e)
- Chain: `UserCommonFlashWrite / ErasePage` -> `ScalerFlashWrite` (`fw/sdk/Kernel/Scaler/ScalerCommonFunction/Lib/Code/ScalerCommonNVRam/ScalerCommonFlashWrite.c:58`) / `ScalerFlashErasePage` (`.../Code/ScalerCommonNVRam.c:998`). Our wrapper `AwtoFlIo` (`fw/nvram/flash_io.c:18`).
- Access method FLASH_PORT: address FF78-FF7A (bank, hi, lo), FF7C bit0 `access_flash_en` + bit1 auto-inc, data one byte at a time to FF7B (`ScalerCommonFlashWrite.c:103,149-151,239`) [SDK] [regdb FF78-FF7C].
- Erase = common instruction: FF60 `com_inst` 101, op code FF61, sector address FF64-FF66, start = FF60 bit0 (`ScalerCommonNVRam.c:1017-1024`).
- Each op wrapped: `ScalerFlashWREN(bank,page)` -> WRSR unprotect (+WREN) (`ScalerCommonNVRamWren_gen.inc`, one SR row per bank range), op, `ScalerFlashWRDis` -> WRSR re-protect (`ScalerCommonNVRam.c:611-763`). WP# = P8.6 released around each WRSR (`ScalerFlashSetWRSR`, `:787-811`).
- Flash clock: erase / program / WRSR at <= 70.2 MHz (`fw/nvram/flash_clk.c:AwtoFlashWrBegin`), reads at the fast clock.
- Any bank 0-15: guard is `ucBank < MCU_FFFD_XDATA_BANK_START` (`ScalerCommonNVRam.c:1001`, `ScalerCommonFlashWrite.c:77`), FFFD = 0 in our build, so nothing is excluded. Code sectors are not special-cased [SDK].

### Why the CPU halts
- The 8051 fetches code from the same SPI flash. A common instruction (FF60 start) occupies the SPI controller; fetches wait until the command ends: "8051 will halt when common instruction executes" (`ScalerCommonNVRam.c:778,805,1026`) [SDK].
- Halt = stall, not a fault: no code, no interrupts (Timer2, EXINT0 DP AUX), no DDC/CI. Max: erase 200 ms, WRSR 40 ms, page program 3 ms (datasheet; `docs/watchdog.md:31`). Typical erase ~70 ms per sector (host ISP, 15.6 s / 224 sectors incl. engine ops, `docs/flash-dp-aux.md`, `docs/flash-registry.md`).
- FF7B byte writes: whether the controller halts per byte, per page or only at WRDis is not known (#151 unknowns, `docs/self-flash.md:49`) [measure, step 3].
- Peripherals (scaler pipeline, OSD, panel, PWM) keep running (`FFEE[6] mcu_peri_non_stop`, `docs/self-flash.md:41-46`).
- WDT: `FFEA[5] sf_hlt_wdt_en` on (`AWTO_WDT_HALT_FLASH`, `docs/watchdog.md:187`): counter frozen in a halt. N = 1: hard reset 585.9 ms after the last poke; poke between ops.

### Erasing the sector under the running code
- After the halt the fetch returns 0xFF. 0xFF is `MOV R7,A` (1 byte), so the PC slides through the erased sector, runs off the end and into whatever follows: runaway until the WDT resets (585.9 ms) [calc from 8051 opcode map].
- XRAM execution: not possible. 8051 is Harvard; XRAM 0xD700-0xF6FF is xdata only; no code overlay in regdb or SDK (`docs/self-flash.md:48`, `docs/reversing/realtek-rtd/mcu-8051.md:30`). Flash cache SRAM is not exposed (FDA0, FDC7-FDC9 debug port only). ISP mode (FF6F bit7) gates the 8051 clock, so it is the host path only.

### Options
| option | verdict |
|---|---|
| run from XRAM / IRAM | impossible (above) |
| BP-bit protected boot region | MX25L8006E block protect is top-down only (SDK table: target bank N protects only banks above N, `ScalerCommonNVRamWren_gen.inc`); bank 0 (reset vector) cannot be hardware-protected. Software guard only |
| A/B images + swap | no space: image 224 of 256 sectors, rest NVRAM / manifest / spare (`docs/self-flash.md:60`); flash has no atomic swap |
| ISP-style stub that boots from a cold start and takes a video frame | the frame needs the DP/HDMI RX + FRC bring-up = the whole firmware; not a stub |
| **pinned updater in a dedicated never-rewritten bank** | **chosen** |

### Chosen: pinned updater in bank 14
- Bank 14 is a normal code bank in the dev layout (33 931 B used, 21 365 B free, `.build.json` bank_free, verified 2026-12-02; the release layout uses fewer banks). The updater (~2-4 KB, one sector, [guess] sized in `docs/self-flash.md:120`) is linked into ONE pinned 4 KiB sector of bank 14 (`-a` pin like the bank map; release: any free bank) and that sector is NEVER erased by itself or by the host flasher (host: opt-in flag only).
- Entry: a normal cross-bank stub (`__bs_call`) from the main firmware. Bank 14 also needs the stub tail bytes at the same common address (the instruction after the FFFF bank write is fetched from bank 14); 16 B pinned, not rewritten.
- Run: `EA = 0`, no call out of bank 14 except to its own code, own register-level routines for FF78-FF7C / FF60-FF66 / MCU_DC / OSD poke / CRC32 (no SDK function, those live in banks that are being rewritten). Poke WDT between ops.
- Because the updater sector is never erased, every OTHER sector (all banks 0-13 incl. the running window's common area, vectors, bank stubs) can be erased and programmed from it. No bank hop needed (the hop in `docs/self-flash.md:83` is only needed when the updater itself lives in a rewritten sector).
- The updater changes only through the existing slow ISP path (gate: a build that changes the pinned sector without the explicit flag is refused).
- Sector guard (never touched by the updater): bank 14 updater sectors, NVRAM `0xFB000-0xFCFFF`, spare `0xFE000` (session record, optional). Allowed: image sectors `0 .. code_banks*16-1`, manifest `0xFD000` (invalidate before first erase, write last, same format as `docs/flash-registry.md`).
- One WRSR pair per update (unprotect at start, re-protect at end), not per page: avoids the 3-halts-per-call of `ScalerFlashWrite` (`docs/self-flash.md:82`, #151) and SR endurance wear.
- Order: `boot_last` (`scripts/rtd_flash_image.py:411`): banked sectors of banks 1.., bank 0 banked, common of banks 1.., bank 0 common (reset vector) last. Host puts the sector order in the frame header; the firmware stays dumb.
- Skipping equal sectors: firmware reads each flash sector (FF7B, `ScalerCommonFlashRead.c:56-78`), CRC32 vs the header table, erases only the differing ones.

### Risks
| risk | effect | mitigation |
|---|---|---|
| power cut / reset in the write window (~25 s full, ~120 ms per sector) | mixed image, dark unit | manifest invalidated before first erase (rescan on rescue); ISP slave 0x4A is hardware and recovers any state over HDMI DDC (#167); over DP only if the AUX link is up (section 10, #177); window shrinks with sector skipping |
| cut while the reset-vector sector is erased (<= 200 ms + 16 pages) | no code runs | written last; or pin sector 0 as well (#102, Q3) |
| DP AUX / DDC deaf for the whole write phase (EA = 0; erase halts alone starve AUX up to 200 ms each) | host may retrain, drop the link, blank | frozen frame keeps the panel; the update never needs the link after the handshake; [measure] step 2 with a real source |
| bank 14 pin needs fw_build / bank map support | build work | `fw/bank_map.tsv` already pins areas; add a reserved region |
| FF7B program time unknown (per byte vs per page) | estimate off by up to 100x | step 3 times one scratch sector before anything else |
| WP# / WRSR left open after failure | stray writes | re-protect on every exit path, SR check (0x9C) |
| updater bug erases a wrong sector | dead unit | sector guard table, address checked against the header list + the pinned allowed range, T1-T2 first on scratch / non-running sectors |

## 2. Reading the staged image from DDR

### Does the data go DDR -> XRAM before flashing? Yes, 256 B per page
- The flash side accepts only CPU-written bytes: `ScalerFlashWrite(ucBank, usAddr, usLength, BYTE *pucData)` copies `pucData[i]` to FF7B (`ScalerCommonFlashWrite.c:58,239`) [SDK]. The XDATA-map write path (`:241-270`, FFF0[0] / FFFE) is the same CPU copy. The only buffered path is the 256 B page SRAM FF70 + `prog_en` FF6F bit5, which needs `isp_en` (FF6F bit7 gates the 8051 clock): host only [regdb FF6F, FF70].
- No DDR -> SPI path: regdb has no DMA to the flash controller; the "MCU DDR DMA" block is `MCU_DC_*` (page 0x37), a 16 B `DATABUF_R/W` window the CPU reads or writes [regdb `MCU_DC_CMD_A..`]. The SPI controller has FF7B (CPU port) and FF70 (ISP page SRAM) only.
- So per page: DDR -> 16 B DATABUF_R -> decode (4-bit symbols to bytes) -> 256 B XDATA buffer -> CRC check -> FF7B. A direct DATABUF_R -> FF7B stream without the buffer would program bytes before the record CRC is known: rejected (the buffer is what lets a bad record be retried from another copy before it touches flash).
- XDATA available: 559 B free of 7324 B, in fragments (largest hole `E580` 256 B, `E780` 202 B) (`docs/flash-sector-churn.md:103`; `docs/self-flash.md:118` "1541 B" is stale). A 256 B page buffer fits the E580 hole. The updater runs with `EA = 0` and the rest of the firmware quiescent, so it may alias module slots from `fw/xdata_layout.tsv` for a bigger buffer; a 4 KiB sector buffer (validate the whole sector before erasing it, no DDR re-read) is possible only if the firmware may be clobbered after the first erase (it resets at the end anyway). Default = 256 B, no clobbering.

### Per-page plan (page = one record)
1. Read record = 34 bursts (see format) from port B, copy 0: write `LEN` = 2, clear a late READ_FLAG (read DATABUF_R), `ADDR_H/M/L/ADDR`, `CMD` = 101, poll READ_FLAG, read 16 B (`fw/log/hostnote.c:105-116,54-73,159-160`). Halves of the 16 B are swapped (`ddr-draw.md:52`).
2. Decode 544 symbols (ladder thresholds, below) -> 8 B tag + 256 B payload + CRC32; compare tag with the expected page, CRC32 over tag + payload.
3. Bad: re-read the same record from the next copy / port A. Retry limits and abort rule: Q2 (Dan's decision).
4. Good: `WREN`, FF7B x 256, `WRDis` (erase of the sector happened before page 0; verify after page 15).
5. No overlap: the CPU is the only reader and is halted during the program, so a double buffer saves nothing (a second buffer would only help if the controller let the CPU run during a page program; [guess], [measure] at step 3). Reads and programs alternate.
- Cost per page: read 34 bursts ~1.3 ms [HW basis 38.7 us/burst] + program <= 3 ms: reads add ~43 % to the page phase.

### MCU_DC read facts
- Block 1, memory order, pitch exactly 1440 units = 11 520 B (no padding), address unit 8 B; burst = 16 B = 2 units at an even unit (`ddr-draw.md:8-10`); 28-bit addresses wrap at 2^22 units per chip (`ddr-map.md:10`).
- Chips: port A = chip A (even screen rows), port B = chip B (odd rows), each 12 441 600 B in block 1 (`ddr-map.md:41-44`). Port B: no DRAM log / note store (they sit on chip A), so it is the preferred read port. [HW] port B lane order = A's (#348 test 1).
- Port A busy 89-99 % under 4K60 Rotate 180 capture, wedge on `LEN != 2` or a reserved command (#392): fixed by writing `LEN_A` and clearing a late READ_FLAG before each command (`hostnote.c:105-116`), 12 496 bursts read with no wedge (#392 comment 2026-11-28). A frozen frame stops capture writes, so DDR traffic is display reads only.
- Measured firmware read-back (unit 2, frozen 4K60, 2026-11-20, `ddr-draw.md:59`): 777 600 bursts, 0 mismatches single read, 50.1 s of which 401 read timeouts x 50 ms = 20 s: 38.7 us per burst, timeout rate 0.05 %.
- The varying 8 B beat offset (`data-channels.md:60`) was seen on host-driven reads (unit 1, 2026-11-19); the firmware loop did not see it. The record format is self-describing anyway (sync + page tag + CRC), so a shifted burst fails the tag or CRC and is retried.
- MCU clock for the estimates: 87.7 MHz (`data-channels.md:49`), MOVX 2 cycles.

### 217-level decode on the MCU: rejected
- The 217-level packing (`scripts/ddr_levels.py`) is a base-217 big number: 32 digits per 248-bit chunk. On an 8051: 32 x (31-byte multiply-add by 217) ~ 12 k cycles = ~135 us per 31 B [calc] = ~4 s per MB, plus a code-size and XDATA cost.
- Capacity is 13x more than needed, so the alphabet is chosen for robustness and decode cost instead: 16 levels, 1 stored byte = 1 nibble.

## 3. Host side

### 3a. Frame format v1 (stage 1, implemented: `scripts/video_flash_fmt.py` / `_encode.py` / `_decode.py`; tests `tests/test_video_flash.py`)
- Symbol = one memory byte of block 1, 16 levels (one nibble). Image byte = 2 symbols, high nibble first. Burst (16 B, 1 MCU_DC read) = 16 symbols = 8 image bytes.
- Levels: stored centres 23 + 14 k (k = 0..15 = 23..233), decision margin +-7. Sent value = `ddr_levels.json` LUT entry of that stored value (limited range, #347: all 16 inside 16..234, none on an edge). NVIDIA +-1 dither is far inside the margin.
- Noise budget: ladder noise adds to data noise (midpoint error), so +-3 on both is the tested bound; +-9 is refused by CRC, never mis-decoded.
- Memory order: byte index i = line L x 11 520 + pixel p x 3 + channel c (B, G, R), channel = i mod 3. Frame: memory (L, p, c) -> row 2L, x 3839 - p (rotate-180 capture); odd rows (chip B) copy the row above, so ports A and B hold the same bytes. Port B primary (no DRAM log), port A fallback; MCU_DC returns the two 8 B halves swapped.
- Copy k starts at burst k x S, S = floor(777 600 / 7 / 3) x 3 = 111 084 bursts (a multiple of 3 bursts = 48 B = whole pixels, so the ladder keeps channel phase). 7 copies; the rest of block 1 and the tail of each stride = the filler: one flat level (7, mid-grey; `--filler random` = seeded PRNG levels, tests only). The filler is outside every record and ladder; a flat filler cannot carry a valid sync + CRC32, tested (`test_flat_filler_...`). Record address = burst arithmetic, no search. Copy count is also in the header; the reader is told it (needed to find copy 1 before copy 0's header is readable).
- Copy layout (bursts): ladder 3, header records H (6 for ~200 sectors), page records P x 34. Capacity 3 267 records per copy at 7 copies.
  - Ladder = 16 grey pixels (k, k, k) k = 0..15 = 48 symbols. Reader builds 3 x 15 midpoints (45 B), requires strictly ascending per channel (else copy skipped), decodes by a 4-compare tree. Independent of the sink's range / curve (monotone curve tested).
  - Record = 34 bursts = 272 B: sync 4 | tag u16 | ~tag u16 | payload 256 | CRC32 u32 | reserved 4 (zero). CRC-32/ISO-HDLC over bytes 0..263. Check order: CRC, sync, tag complement; the payload is released only after all three pass.
  - Page record: sync `AWVP`, tag = flash address / 256, payload = the page. Order: header sector order (`boot_last`), ascending pages; only non-blank pages (page != all 0xFF) are sent.
  - Header record: sync `AWVF`, tag = header record index, payload = 256 B slice of the header blob (zero padded).
  - Header blob (big endian): format u8 (1) | copies u8 | session u32 | image id u32 (first 4 B of SHA-256 of the full target image, `flash_manifest.image_id`) | sector count u16 | page records u16 | hdr_len u16 | per sector (7 B): sector u8, page mask u16 (bit p = page p sent), CRC32 of the full 4096 B target sector | CRC32 of everything before it.
- Incremental: the host lists only changed sectors (`--base OLD` or `--sectors`); header image id is still the target image's. Whole 224-sector images with every page do not fit 7 copies (3 584 records > 3 267): 6 copies hold 3 811 (`--copies 6`, decoder told). A current fw.bin (216 sectors, 3 201 page + 6 header records) fills 98.2 % of a stride.
- Decoder (per record): ports in the given order, copies 0..6; a burst read is retried N times (N = parameter, no default, Q2), then the attempt fails; first copy passing CRC + sync + tag wins. Lost record = reported, nothing of it output. After all pages: sector CRC32 vs header table; a sector is output only if it matches. `ok` only if no record lost and no sector mismatch.
- Not done in v1: per-symbol vote across copies (a record failing everywhere stays failed; any vote result would still need to pass CRC).
- Wrong-reader checks: format byte, copies mismatch, hdr_len, page count == mask popcount.

### 3b. Firmware decode model (stage 1: `tests/video_flash_dec.c`, probe `scripts/video_flash_fw_cost.py`)
- C text shared by gcc (host model, `tests/video_flash_model.c`, compared record by record with the Python reader) and sdcc (firmware flags: large model, code-size, keil-compat, big-endian, sdcccall 3). Not linked into the firmware: the updater is stage 3+, so no fw_sim run of a full image; the loop runs standalone on the fw_sim fast core (DW8051 cycle model, no flash-fetch stall).
- Interface: `vf_burst(burst, dst16)` supplied by the platform (MCU_DC read, retries inside); `vf_ladder(copy_burst)`; `vf_record(burst, sync, &tag, page256)`; streaming, so no 544-symbol buffer. Page buffer is valid only after `VF_OK`.
- Cost (2026-12-02, unit-less probe, sdcc 4.6.4 fw flags, DATA locals): code 1 384 B + 1 024 B CRC tables (byte-wise tables; the first build with a 64 B nibble table, u32 shifts and a looped level search took 954 k clk per record) = ~2.4 KB of the 2-4 KB updater budget; XDATA 75 B + 256 B page buffer; DATA overlay 31 B (IRAM direct has 16 B free: the updater needs aliased firmware IRAM, as with the XDATA buffer, EA = 0).
- Cycles: record decode + CRC32 = 454 k CPU clk = 1.29 ms at 350.8 MHz (= 4 x 87.7 MHz machine cycles), ladder 0.09 ms. Plus the MCU_DC read 34 x 38.7 us = 1.3 ms measured (#267) => ~2.6 ms per page, decode ~50 %. Full image 3 201 pages: ~8.3 s per read pass, vs the ~3.9 s read-only figure in section 6. Two passes (pre-validate + program) ~17 s: the section 6 total is ~+9 s until the decode loop is hand-tuned (hand asm for the symbol loop is the lever; the C decision tree + byte CRC already halved the first build).

### Displaying the frame exactly
- `scripts/host_pattern.py --connector C --initial "raw FILE"`: borderless fullscreen GTK4 window on one connector, 1:1 BGRX file, cairo antialias off, no layout change (existing, used by #347/#348). Needs the unit in 4K60 (the mode the capture geometry was mapped in); RGB 4:4:4 8 bpc, no scaling, no night-light / colour management on that output, no compositor effects.
- Geometry: capture is rotate-180 in frame mode: memory (L, p) = frame row 2L, x 3839 - p (`data-channels.md:68`); `ddr_levels.frame_from_levels` already produces that frame from memory-order levels. New: a 16-level encoder in the same module (`scripts/ddr_levels.py`) + `scripts/video_flash.py` host tool, `./dev.py video-flash` entry (rule: everything via dev.py).
- Frame mode: at 4K60 the SDK uses the line buffer and DDR holds stale data unless frame-buffer mode is on (Rotate 180 on unit 3, or test cmd 0x0C; `data-channels.md:58`, `ddr-map.md:64`). The arm step makes sure of it; a mode set unfreezes (`ddr-map.md:55`).

### Handshake (no new hardware channel)
- Control = the existing debug-slave struct pattern (`fw/test/ddr_draw.c:6,83`: params in a map-symbol struct, `ucGo` last), works over I2C-over-AUX on NVIDIA (~21-29 ms per message, #380).
1. Host: `ARM session, image_id, frames` -> firmware: frame mode, status ARMED.
2. Host: show the frame full screen. Firmware polls the first burst of block 1 for magic + session id (stable for 2 frames).
3. Firmware: freeze (P5_27 / P45_27 bit2, `RL6449_Series_FRC.c:1382-1388`), read the whole staged data once (pre-validate every record CRC and the sector table), status STAGED_OK or STAGED_FAIL(n bad records).
4. Host reads status; on OK sends `GO`. Host may close the window now: the frozen frame stays until a mode set.
5. Firmware: write phase (EA = 0). Final status in a DRAM note / OSD; after reset the host reads the version over DDC/CI and records it (`flash-record`).
- Freeze: `docs/data-channels.md:59` shows the bit poke holds the frame (unit 1, FRC image); `docs/ddr-draw.md:6` says it did NOT on the freeze image (unit 1, same day) and uses SDK freeze 0xFE (`ScalerFRCDisplayFreeze` needs `_FREEZE_SUPPORT`, `:1370`). Conflict stays open until step 1.

## 4. The frame stays visible (Dan 2026-12-02)

### What a viewer sees
- Display clients M1/M2 read the same blocks the MCU reads: block 1 on chip A (even rows) and chip B (odd rows) (`ddr-map.md:26-28`). Proof: MCU_DC writes to block 1 appear on the panel (`ddr-draw.md`, DCR counts exact, #267).
- Screen row = 2 x memory line (+1 from chip B, a copy of the row above), screen x = memory pixel p (`ddr-draw.md:11`; x not mirrored, [guess], one photo at step 1). Data fills from the TOP, left to right.
- Each 3-byte pixel = 3 independent 16-level symbols = coloured data pattern. Each copy starts at a fixed 1/7 stride (154.3 memory lines = 309 screen rows) and fills 98 % of it for a 216-sector image (less for incremental: the rest of the stride is the flat filler level). The records show as a coloured pattern from the top of each copy, the rest of the screen is flat grey.
- OSD is composited after the frame buffer and survives CPU halts (`docs/self-flash.md:46`, `docs/flash-screen.md`), so progress shows on top.

### Progress overlay (updater, EA = 0, bank 14 only)
- Before the first erase (full firmware alive, banks intact): draw the flash screen (`fw/test/flash_screen.c`, `AwtoFlashScreen`) and hold it with `AWTO_HOLD_POPUP` (`docs/self-flash.md:91`). Labels ERASE / PROGRAM / VERIFY / DONE / ERROR are separate OSD windows.
- Updater: only register pokes: show / hide a label window, set the bar window width (sector n of N), a 3-digit chunk counter via direct OSD font-index writes, result window for the CRC check. No call into banked OSD code (those banks are rewritten). [measure] the OSD register cost per poke.
- Needs a pinned OSD register map for the screen (window ids, positions fixed at draw time); the draw itself stays in the normal firmware.

### Option (a): staged image stays in the displayed frame buffer (recommended)
- Noise on the panel from the host frame until reset (~40 s full, ~10-20 s incremental).
- No copy: the bytes validated in step 3 are the bytes programmed. Frozen DDR = quiet (no capture writes), no extra MCU_DC traffic on a busy port.
- Risks: anything that unfreezes (mode set, source loss with firmware reaction, power saving: `ddr-map.md:55-59`) destroys the stage. Before the first erase that is harmless (pre-validate fails, abort). After GO the firmware does not react (EA = 0), so only hardware events matter.

### Option (b): copy to non-displayed DDR, picture returns early
- Free DDR above 0x3B5380 in every 1-2 buffer mode: chip B 2 450 432 B, chip A 1 795 056 B (log at the top of A) (`ddr-map.md:47-49`); intact over cmd 0x0C/0x0D, input switch, rotate on/off, resets (`:60`). 917 504 B raw fits (one copy, or two on chip B).
- Cost: decode + MCU_DC write of 57 344 bursts; a data-changing 16 B buffer load costs ~68 us (`ddr-draw.md:45`, ~0.25 MB/s) => ~3.9 s on top of the 3.8 s read [calc from HW]. Noise duration ~10 s instead of ~40 s.
- Costs: write traffic on a port with capture running again (port A busy 89-99 %, #392; port B untested live), unfreezing needs a mode set that the deaf firmware cannot react to, live frames then drive the display while the MCU is deaf (source loss = garbage until the final reset), a second copy path to validate. The programmed data would not be the validated frame bytes unless re-CRC'd per page (it is, per record).
- Compare: (a) simpler, lower risk, longer flash-frame time (that is Dan's "cool"); (b) shorter flash-frame time, +4 s, more risk. Recommendation: (a); (b) only as a later `--picture-back` flag after step 4 has the busy numbers.

## 5. Integrity and recovery
- Before ANY erase: whole-image pre-validate (header CRC, every page record CRC, per-sector CRC32 recomputed from decoded pages vs the header table, image id vs the host's, ladder OK). A refusal leaves flash and the flash record untouched (the pre-erase refusal rule, #380 comment 2026-11-28: a refusal must not mark the image "not completed"). The pre-validate runs with `EA = 1` in slices (DDC/CI and AUX stay alive).
- Per sector: erase, program 16 pages (each record CRC checked again before FF7B), read back through FF7B, CRC32 vs the header table (software; the hardware CRC FF72-FF75 only works in ISP mode, `docs/self-flash.md:68`). Mismatch: one retry of the sector, then stop (flash unprotected state closed, WRSR re-protect, OSD ERROR, DDC/CI is deaf: Q2).
- End: whole-image CRC32 over flash vs the header, manifest written last (commit page), re-protect, reset (0xFFEE sof_rst) only after all OK.
- Half-written unit: manifest invalid; image mixed; old firmware may or may not boot; no DDC/CI possible. Rescue = the existing ISP path (`dev.py flash`, hardware slave 0x4A/0x4B via Intel AUX, HDMI DDC, or NVIDIA AUX at 37 min today): the missing manifest sends it through the CRC-diff path and it rewrites only the damaged sectors.
- Power loss behaviour: before the first erase nothing changed; during writes = half-written unit as above; reset-vector sector last keeps the unit bootable as long as possible; pinning sector 0 (#102) would remove the dead window entirely (Q3).
- The updater never touches: bank 14 updater sectors, `0xFB000-0xFCFFF` NVRAM, `0xFE000` spare.
- Per-unit EDID sector is part of the per-unit image the host encodes (`dev.py deploy` patches it before the frame is built), otherwise the manifest rule from `flash-registry.md:47` applies.

## 6. Time estimate (full image 202 sectors / 2917 pages, one frame)
| step | s | basis |
|---|---|---|
| host: arm, show frame, 2-frame settle, freeze, status polls on NVIDIA (~25 ms/message x ~40) | ~5 | [calc] #380 message cost |
| pre-validate: 99.4 k bursts x 38.7 us | 3.9 | [HW 38.7 us/burst] x 99.4 k (2917 x 34 + header 256) |
| diff scan: read + CRC32 all 224 sectors (~2.5 us/B) | 2.2 | [calc], 87.7 MHz |
| erase 202 x ~70 ms | 14.1 | [HW] host ISP |
| page read for program 3.9 + program 2917 x 3 ms max | 3.9 + 8.8 | [HW] + datasheet max |
| verify readback + CRC32 202 sectors | 2.0 | [calc] |
| total | ~40 | typical program time not measured; page phase could be much shorter |
- Fixed floor = flash: erase 14 s + program <= 8.8 s ~ 23 s. 4 K frame transfer and DDR read are < 20 % of the total.
- Effective rate: 917 KB in ~35 s of firmware time ~26 KB/s overall; flash alone: erase 4 KiB / 70 ms = 58 KB/s, program 256 B / 3 ms = 85 KB/s max.
- Incremental: skipped sectors cost only the 2.2 s scan. per changed sector ~0.17 s (erase 70 ms + pre-validate read 21 ms + page reads 21 ms + program <= 48 ms + verify 10 ms) [calc]. 2 sectors (day-to-day edit, #380) ~ 5 + 2.2 + 0.3 ~ 8 s; 68 sectors ~ 5 + 2.2 + 11.6 ~ 19 s; common edit (56 sectors) ~ 17 s.
- Lever: 64 KiB block erase D8 (0.4 s typ vs 16 x 70 ms, #322) for blocks with >= 12 changed sectors, never banks 14 / 15: saves up to ~8 s on a full image; larger mixed window.
- Compared: 37 min NVIDIA today, ~13 min after the #380 levers, 62 s Intel AUX, ~26 s HDMI DDC 1 MHz. Value = port independence (NVIDIA DP-only unit 3) and no AUX floor, not beating a good HDMI cable.

## 7. Staged plan (unit 3 only; each step needs Dan's OK; debug link off before any flash)
| step | what | hardware effect | output |
|---|---|---|---|
| 0 | offline: `video_flash.py` encoder, decoder, sim of the record format; fw_sim test of the DDR read loop + updater against a flash model; build support for the pinned bank 14 | none | tests green, image size / XDATA numbers |
| 1 | needs Dan's OK. Host-only frame send: arm (frame mode 0x0C), show the 16-level frame, freeze, read it back with the EXISTING firmware ddr-keep / addr read ops over 0x35, decode on the host. Photo of the flash frame (orientation x not mirrored?). Check freeze method (bit poke vs 0xFE) | display shows the flash frame ~5 s (short-visible-tests) | decoded == sent, per-record CRC pass rate, ladder values, which freeze works |
| 2 | needs Dan's OK. Firmware reads the staged frame (read-only, no flash call): pre-validate pass in slices, EA = 1, timed; same on NVIDIA DP-4 | flash frame ~15 s | us/burst, timeouts, port A vs B, picture/AUX impact, XDATA used |
| 3 | needs Dan's OK. Firmware writes ONE scratch sector 0xFE000 (the spare): erase + 16 pages from a staged record set + readback CRC; SR == 0x9C after; time each halt (Timer2 ticks), DDC/CI NAK pattern, OSD overlay alive. (= `docs/self-flash.md` T1) | 1 erase, 16 programs on a spare sector | FF7B program time per page, erase typ, deafness |
| 4 | needs Dan's OK. Non-code self-flash from the frame: the manifest sector 0xFD000 + `0xFE000`, with the full updater in bank 14 and the OSD progress, interrupted by a forced reset to test the invalid-manifest path | manifest sector only | state machine, progress overlay, rescue of a failed run |
| 5 | needs Dan's OK. Identical-content rewrite of one non-running code sector, then a changed single sector (T2/T3), reboot, health 13/13 | code sector write | proves code-sector path |
| 6 | needs Dan's OK. Full image, one run (single-hw-test rule), `boot_last`, flash record, then incremental runs | full flash | total time vs ~40 s |
| 7 | real power-cut test only if Dan agrees (mains switch) | unit may need ISP rescue | window facts |
- Stop at the first failure; recover by host ISP; findings to #403.

## 8. Questions for Dan (numbered for the issue)
1. Q1. Pin the updater in a never-rewritten bank 14 (needs a bank-map reserved region, first install by ISP, later updater changes only by ISP)? Alternative = hop scheme with the updater in common (needs ~3 KB in a common area with 1.7 KB free).
2. Q2. After the first erase, a sector that fails readback / has no good record copy: how many retries, then stop with OSD ERROR and deaf DDC/CI, or reset into ISP rescue? (thresholds are Dan's decision.)
3. Q3. Pin sector 0 (vectors / reset path, #102) as part of the updater region so the unit stays bootable during an update?
4. Q4. (a) staged frame stays on screen the whole update, (b) copy to hidden DDR so the picture returns after ~10 s: start with (a)?
5. Q5. May the updater clobber firmware XDATA after the first erase (4 KiB sector buffer, saves ~3.8 s) or keep the 256 B page buffer only?
6. Q6. Incremental v2 (host sends only sectors it believes changed) in the first build or whole image only?
7. Q7. Power-cut tests allowed on unit 3?

## 9. Where the updater lives: bank 14 (A) vs boot sector (B / C) (Dan 2026-12-02)

### Options
- A: resident updater in bank 14, entered from the running main firmware (section 1). Sector 0 stays a normal rewritable sector.
- B: first-stage boot sector = first 4 KiB sector (vectors + boot check + the updater itself), rewritten only by ISP, skipped by the manifest diff.
- C: like B, but sector 0 holds only vectors + boot check + jump; the updater stays in bank 14.

### Evidence
- Sector 0 today (verified on the real image AWT26110003-6530720e-be.bin + .map + bank_layout.tsv, `scripts/fw_build.py:289-293,506-508`): `ljmp` reset (3 B), 10 vectors (0x50 B, `vectors_end` 0x53, each `ljmp ISR` or `reti`), HOME 56 B, GSINIT 170 B, CSEG runtime library 1786 B (incl. `__bs_call` / `__bs_ret` trampoline, `__gptrget/put`, mul/div, memcpy), XINIT 93 B, pad to `resid_end` 0x890, then 1904 B of hot function / const chunks (20 fn 1887 B, 14 const 145 B). 3740 B non-FF, 356 B FF. NO bank stubs in sector 0 (stubs are at 0x227D+ and per bank with `--local-stubs`; the earlier '~1100 stubs / 3.5 KB' text was the 0x5000-era layout). `_ScalerMDomainDHVtotalFinetune` (0xE07, 669 B) straddles 0x1000. The first 2192 B (0x0000-0x088F) are stable per compiler / source; the ~1.9 KB of hot chunks changes whenever the layout moves.
- Common = `[0, common_end)`, `common_end` 0x2800 = 10 240 B (last non-FF 0x23F8), byte-identical in all 15 banks (verified); the instruction after a bank switch is fetched from the new bank's copy and interrupts vector through the CURRENT bank's copy. That replication (150 KiB) is an existing cost, not new for a boot sector.
- Marginal cost of a FIXED sector 0 (never changes between builds): case A, pad everything except ~0x100-0x200 B of boot bytes: ~3.5 KB lost per bank = ~52 KiB over 15 banks. Case B, freeze the stable 0x0000-0x088F (2192 B, needs a stable compiler / library, not verified across builds) and move only the hot chunks: ~1.9 KB x 15 = ~29 KiB. Free banked space is ~395 KB in total (`.build.json` bank_free; tightest bank 7 with 17 834 B free), so either case is 7-13 % of the free space, not the ~45 % the earlier ~135 KB figure implied.
- A fixed sector 0 cannot be rewritten by the normal updater: its erase wipes 4 KiB (up to 200 ms + 16 x 3 ms dead window with no vectors), so it is ISP-only. The minimal boot part (reset + vectors + check / jump) is ~0x100-0x200 B.
- Protection (MX25L8006E datasheet `/vendors/macronix/MX25L8006E_v1.6.pdf`, Table 2): BP2..BP0 protect from the TOP only (1 block = block 15 ... 8 blocks = 8-15, 5-7 = all). No TB / CMP bit in this part. SRWD = 1 + WP# low = hardware protected mode: SR becomes read-only, but WP# is a scaler GPIO (P8.6) the firmware and the ISP host release (`docs/flash-unprotect.md`, `WP_RELEASE` in `scripts/rtd_flash_sector.py:75`). Result: sector 0 / bank 0 CANNOT be hardware-protected alone, only "all" (blocks the updater too). Protection of sector 0 = updater discipline only (address guard, never in the write list). All dumped units are C2 20 14 (`rtd_flash_sector.py:65`); third-party RTDTool boards use P25Q80H (other SR bits) - not ours.
- Boot: no mask-ROM validation found. The chip fetches at flash offset 0 (reset vector `ljmp`, bank register reset 0, `docs/self-flash.md:57`) [likely]; the Realtek boot code (`ScalerMcuBootInitial`, partition options) is not in our SDK tree. `fwimage.py` / `fw_build.py` write no checksum or trailer. Evidence a changed sector 0 boots: units 1-3 run our own vector table + startup instead of the original image [HW], so nothing validates the vendor's sector 0. Where the chip would fetch from if sector 0 were erased: cannot tell (#102 question "can the scaler boot from a different sector" is still open).
- Vector indirection: boot-sector vectors `ljmp 0x1000 + 3n` (fixed slots in the rewritable sector 1), each slot `ljmp real_ISR` (per build). Cost: one extra LJMP = 2 cycles = 23 ns at 87.7 MHz, plus a possible extra flash fetch line [measure]. Budgets: DP AUX reply ~300 us (`docs/self-flash.md:39`, #308), Timer2 1 ms; EXINT0 is masked for ms in places (#306, #307). 23 ns is < 0.01 % of 300 us; the reset vector needs no table (one-time `ljmp` to a fixed slot).
- Boot check (B/C): read manifest header + commit page `AWOK` + CRC32 over 1 KiB (`docs/flash-registry.md:26-28`) via FF78-FF7C reads, ~2.5 ms [calc]; 16-entry CRC table. Valid -> `ljmp` to main startup. A whole-image CRC at every boot is too slow (~2.3 s, [calc] 2.5 us/B). Both the video update and the ISP flasher invalidate the manifest at the first erase and write it last, so it detects interrupted updates of either.

### Sizes [guess, from the SDK sizes in `tmp/fw/*.bank_layout.tsv`, not built]
- Pure boot sector (C): vectors 83 B + reset slot + CRC32 table 64 B + manifest read + compare ~250-350 B + jump = **~0.5 KB** of the 4 KiB.
- B adds the updater: DDR read ~150 B, flash routines ~500 B, CRC32 ~150 B, nibble decode ~150 B, OSD pokes ~150 B, state machine ~500 B = ~1.6-2.5 KB: **fits one 4 KiB sector** (total ~2.1-3 KB). Little room to grow; a bug fix needs ISP.
- Stage 1 measured the decode part alone (3b): 1.4 KB code + 1 KB CRC tables, vs ~450 B (DDR read + CRC + nibble decode) above; the 1.6-2.5 KB total is low by ~2 KB unless the table is cut to nibble size (slower) or the loop is hand asm.
- C leaves 3.5 KB of sector 0 unused (an erase unit cannot be shared with rewritable code; case A above); freezing the stable 2192 B instead (case B) wastes nothing but needs a stable build.

### Boot-time video recovery (main firmware corrupted): not feasible in a boot sector
- Receiving a video frame without the main firmware needs, from the SDK function sizes (`tmp/fw/AWT26110003-testimg-be.bank_layout.tsv`, test image 2026-12): DDR PLL + DDR2 init (`ScalerDDR2DCPHYInitial` 1574 B, `ScalerPLLSetMPLLFreq` 1445, `ScalerPLLDDR2PLLOutputCtrl` 914, `ScalerPLLSetDDR2PLLFreq` 886, `...WritePhase` 579, `ScalerDDR2CalcWrlvlConfig` 558, `DCSysInitial` 364, ...) ~6.7 KB without register tables; M-domain / FRC / capture set-up (`ScalerFRCSetOneFrameDVTotal` 1244, `ScalerMDomainSetDisplayFormat` 1022, timing gen 1023, ...) ~5 KB of the 17 KB FRC + 11 KB M-domain + 7.6 KB scaling; DP RX with link training (the `DpRx` functions total ~60 KB, `ScalerDpRx1TrainingPattern*_EXINT0` run in the AUX interrupt, plus EDID / DPCD) - training IS needed, no link = no frame; eDP TX to the panel (`ScalerDisplayDPTx1LinkTraining` and pattern functions ~2.3 KB) and D-domain timing to show anything. Total well over 80-100 KB with callees; a 4 KiB sector cannot hold it, bank 14 (45 056 B) cannot hold it without dropping most features, and each part's minimal init path is untested.
- Practical conclusion: if the main firmware is corrupted, recovery is ISP (hardware slave 0x4A/0x4B: works on blank flash over HDMI DDC; over DP it needs the AUX link, section 10). A video-recovery stub = a second full firmware (A/B), which has no flash space (`docs/self-flash.md:60`).
- Partial, cheap case (v1.5, [measure]): an update interrupted by a reset or crash (not a power cut) with the staged frame still in DDR. DDR content survived ISP and watchdog resets (`ddr-map.md:60`); a boot-sector updater could resume from it if the DDR controller is still readable after reset without re-init. Unknown; step 4 can test it.

### What each choice covers
| need | A (bank 14, from main) | B (boot sector = vectors + check + updater) | C (boot sector small, updater bank 14) |
|---|---|---|---|
| video update with healthy main firmware | yes | yes (main calls the sector-0 updater) | yes |
| reset-vector sector never in the dead window | no (written last; window ~120 ms; #102 Q3) | yes | yes |
| detect interrupted update at boot | no | yes (manifest check) | yes |
| run recovery code when main is broken | no | updater alone cannot capture video (needs DDR/DP bring-up): only DDR-resume, [measure] | same |
| ISP rescue | needed | needed | needed |
| flash cost | one pinned sector in bank 14 | fixed sector 0 x 15: ~52 KiB (case A) or ~29 KiB (case B) | same + bank 14 sector |
| updater fix | ISP | ISP | ISP (bank 14) |
| migration | bank-map + one ISP flash | layout rework (residual moves behind 0x1000), one ISP flash of all 15 copies | both |

### Migration (existing units 1-3)
- A: one pinned sector in bank 14 (linker pin, no `code_banks` change), first image with bank 14 content goes by the normal incremental ISP flash (new sectors only; ~1-2 sectors + stub tail sectors in every bank).
- B / C: sector 0 of all 15 banks changes (vectors via table, residual areas moved): a full-common rewrite = 56+ sectors ISP flash (`flash-layout.md` "common edit" = 56 sectors, ~7 s at 126 ms/sector HDMI 1 MHz, minutes on NVIDIA, #380). Once, per unit. Afterwards the manifest diff skips sector 0 (CRC equal) in every normal flash; a gate refuses an image whose sector 0 differs unless flagged.

### Recommendation
- Take **A for v1**, designed so B can follow: the pinned updater is position-independent of the vector sector, and the vector table already goes through the fixed slots only when B lands.
- Reasons: A needs no layout rework and no ISP-only sector, A's extra dead window is one sector (~120 ms) written last, and no hardware protection of sector 0 exists either way (discipline only). B/C/D cost ~29-52 KiB of the ~395 KB free banked space (7-13 %) and make sector 0 ISP-only; that is affordable, so the decision is value, not space: B's real gains - no dead window, boot-time detection of an interrupted update - do not give recovery by video. See section 10: with the DP finding, the boot sector with keep-alive (E) is the main recovery candidate.
- Revisit B (not C) once step 4 shows the DDR-resume case is real, or if Q3 (#102) is accepted: then the reserved sector 0 holds the updater too and bank 14 is not needed.
- Cannot tell: boot fetch address if sector 0 is erased (#102 open), whether DDR is readable after a reset without re-init, extra flash-fetch latency per interrupt through the slot, exact byte sizes (nothing built).

### Option D: boot sector + I2C-only backdoor (Dan: "the boot stage is just for the I2C path")
- D = C (vectors + manifest check + jump; video updater stays in bank 14, called from the healthy main firmware) + a tiny firmware I2C slave in the boot sector, active only when the boot check fails: no DDR, no capture, no video. Host sends 256 B flash pages, firmware erases / programs / verifies them.
- Hardware the boot stage must bring up (from SDK function sizes in `tmp/fw/AWT26110003-testimg-be.bank_layout.tsv`; not built, sizes [guess]):
  - HDMI DDC: debug slave 0x35 is an IIC engine answered in the EXINT1 ISR (`SysEXINT1` 112 B, `ScalerDebugIntProc_EXINT1` 373 B, `AwtoDbgIsrCmd_EXINT1` 489 B; `docs/diag-block.md:55-62`). Needs: DDC channel pin switch (`ScalerPinshareGpioDdcPinSwitch` 122 B), `ScalerMcuDdcInitial` 302 B / `ScalerMcuDdcRamEnable` 121 B (hand-minimal ~100-150 B), EX1 enable, slave address, FIFO handling. Does not need the DDC/CI RAM (0x37) or EDID RAM.
  - DP: I2C-over-AUX reaches the same slave engines, but the AUX block must be powered and HPD asserted (`ScalerDpRx1AuxPowerOnInitial` 265 B, HPD GPIO, `ScalerDpAuxJudgeHandler_EXINT0` 1569 B answers DPCD from the EXINT0 ISR). Known: a mixed image leaves HPD low and the AUX bus dead; recovery then needed an HDMI cable (`docs/flash-burst.md:48`, #177). Whether the AUX block answers I2C-over-AUX for 0x35 with only HPD + AUX power (no DPCD table, no EXINT0 handler) - cannot tell [measure]; whether the source even talks I2C-over-AUX before it reads DPCD - cannot tell.
  - Flash side: clock divider / tune (`flash_clk.c`), FF78-FF7C read, FF60 erase / WRSR, page program: ~500 B; CRC32 ~150 B; WDT feed ~50 B.
- Write protect from firmware (SDK precedent): release WP# (P8.6, `PCB_FLASH_WRITE_PROTECT`, `ScalerCommonNVRam.c:789,810`; host equivalent `WP_RELEASE` = pinshare 0x1036 + 0xFE26, `rtd_flash_sector.py:75`), WRSR 0x00 once at the start (`ScalerFlashSetWRSR`, FF60 0x68 / op 0x01), WRSR 0x9C + WP# assert at the end; MX25L8006E datasheet: WRSR is accepted only while WP# is released when SRWD = 1 (HPM). ~100-150 B; whether the pinshare 0x1036 write is needed after reset (reset default of that pin function) - cannot tell.
- Size of the boot sector in D [guess]: 83 B vectors + 300 B boot check + 1.5-2.6 KB backdoor (the DP part ~0.3-0.5 KB of it) = **~2-3 KB of 4 KiB**, so it fits one sector with the video updater left in bank 14.
- Time over the backdoor (a message carries up to 256 B, address implicit after one set-address message, firmware auto-increments; status read per sector):
  - NVIDIA DP, cost is per message, flat in length (EDID bench 21-29 ms, 41-48 ms inside an ISP session, #380 comment 2026-12-02): 2917 page messages x 29-48 ms = 85-140 s, plus per sector set-address + erase + 1-2 status polls (202 x ~3 messages x 21-41 ms = 13-25 s), erase 70 ms mostly hidden behind the poll gap: **~2-3 min** [calc]. Versus 13 min after the #380 ISP levers, 37 min today, ~40 s by video.
  - HDMI DDC 1 MHz: 256 B ~ 2.6 ms wire (110 KB/s) => 917 KB ~ 8-9 s + erase 14 s + program ~9 s ~ **~30 s**, the same as hardware ISP 26 s (`docs/data-channels.md` row 13). Intel AUX: 9.9 ms per 256 B (`flash-dp-aux.md`) => ~29 s + 14 s + ~9 s ~ 50 s vs 61.8 s ISP. No real gain off NVIDIA.
- What it adds over the hardware ISP slave 0x4A (`docs/flash-dp-aux.md:6`, #167, #177):
  - (corrected in section 10: over DP the ISP slave is NOT always reachable) ISP is not disabled by the chip: `ddcisp_en` per DDC channel resets to 1 (regdb FF20 bit3), our firmware sets it per `usISPChannel` (`RL6449_Series_Mcu.c:2054-2062`), a chip reset restores the default; it works on blank flash. Not WP-gated (the host releases WP# itself).
  - Gains: speed on NVIDIA (the only port where ISP costs ~15 messages per page); no ISP session halting the MCU; if the boot stage also asserts HPD / powers the AUX block, DP recovery would no longer need an HDMI cable (#177) - but that HPD part is separable from the backdoor (DP-only ~0.3-0.5 KB, and may make the hardware ISP reachable over DP by itself [measure]).
  - Costs: sector 0 becomes a rare-ISP-only sector with a layout rework (section 9 migration), a bug in the backdoor can block boot, and a firmware-writable path without ISP's hardware independence must be gated (unlock sequence, active only after a failed boot check).
- Coverage: main firmware corrupted, sector 0 intact: boot check fails, backdoor answers, host rewrites everything except sector 0 and bank 14 (HDMI: no ISP needed; NVIDIA DP: if HPD / AUX come up). NOT covered: sector 0 itself, bank 14 updater, no AUX / no HPD on DP (ISP over HDMI then). Power cut during an update: the boot check sees the invalid manifest and enters the backdoor at the next power-up, instead of a dark unit.

### Updated recommendation (replaces the one above)
- v1 = A. Video flash from the main firmware, updater in bank 14, rescue = ISP (as today). Nothing in v1 needs a boot sector.
- D is a separate, later decision (own issue), worth it only for NVIDIA-DP-only units like unit 3 where rescue by ISP is 13-37 min: ~2-3 min by backdoor. It needs: sector 0 rework (~29-52 KiB of banked space, one ISP flash of 15 sector copies per unit), a test that the 0x35 slave answers after reset on DP with minimal init (step: boot stage prototype in a test image, unit 3, flash by ISP), and Dan's call on Q3 (#102 pin sector 0).
- The cheaper alternative to D for NVIDIA rescue speed: the #380 ISP levers (c1 / d1: 15 -> 4-6 messages per page) - no firmware change at all.
- Video recovery with a broken main firmware stays out (section 9): ~100 KB of bring-up, no flash space.
- Q8 for Dan: is a faster NVIDIA rescue (backdoor) worth the sector-0 rework, or do the #380 ISP levers suffice?

## 10. Recovery per port (correction, Dan 2026-12-02)

The earlier "the hardware ISP slave always works" holds for HDMI DDC only. Over DP it needs the firmware's AUX / HPD / DPCD set-up.

### Evidence
- Unit 3, 2026-11-13 (#177, `scripts/devices.json`): half-flashed over NVIDIA DP-4 AUX (5 of 214 sectors written, scaler reset onto the mixed image); afterwards nothing answered on bus 21 (0x4A, 0x50, 0x37), also with the connector forced on. Recovery needed an HDMI DDC bus with ISP (unit 2 had come back from fully erased flash that way, #167). `docs/flash-burst.md:48`: over DP the AUX bus dies with the mixed image (no HPD).
- No ISP-over-DP run exists on blank flash. DP ISP runs so far (`docs/flash-dp-aux.md`) were on live firmware.

### What the registers say (regdb `re/regdb/RTD2795T-CG.tsv.gz`, SDK)
- ISP slave itself (hardware, no MCU code): `ISP_SLAVE_ADDRESS` 0xFFEC reset 0x97 = address 0x25 (0x4A / 0x4B on the wire); `ddcisp_en` per DDC channel (VGA 0xFF1D bit3, DDC0 0xFF20 bit3, ...) resets to 1; ISP mode gates the 8051 clock (`FF6F` bit7). Nothing in firmware has to run for an enabled channel.
- Gating: firmware only. With `_CODE_DIGITAL_SIGNATURE_SUPPORT != OFF` the SDK disables ISP on all channels except an initial one and sets an "error" ISP slave address (`ScalerMcu.c:104-115`, `ScalerMcuSetISPChannel`, `RL6449_Series_Mcu.c:2072`: "_DISABLE: disable DDC ISP function, protect"); ours is OFF (`RL6449_Project_Default.h:2075`) and enables all channels. So a manufacturer lock = runtime register writes by their firmware (reset restores the default); bad / blank firmware leaves ISP open. No strap or ISP-disable pin found in the regdb. The only hardware write gate is the ISP_WP GPIO (`docs/flash-unprotect.md`); it gates WRSR, not ISP access.
- DDC channel map (our PCB, `RL6449_AWTO_JXC4K.h`): D0 -> DDC0, D1 -> DDC1, D2 -> DDC2, D3 -> DDC3. HDMI DDC pins reach the channel's slave engines (ISP 0x4A, debug 0x35, DDC-CI 0x37, EDID 0x50) directly.
- DP AUX reset defaults (page 0xBA = D1 port; D0 = 0xB7): `dp_aux_en` 1, `dp_aux_auto_en` 1 (hardware answers native AUX from the DPCD table), `dp_mcuiic_en` 0 (I2C-over-AUX auto-mapped to the port's DDC channel in hardware), `aux_reset` / `dpcd_reset` 0 (powered). So the I2C-over-AUX passthrough to the ISP slave exists from reset.
- What the SDK sets before AUX works (`ScalerDpRx1AuxPowerOnInitial`, `RL6449_Series_DPRx1.c:122-200`, 265 B): AUX clock select / average (PBA_72-75), enable channel (PBA_D0), IIC clock (PBA_D1 = 0x02), error handler / timers (PBA_DA, DB, F0, F1, F4, 78), analog AUX auto-K toggle (PBA_65), `ScalerDpRx1AuxSet` 120 B (single-ended / resistance), AUX current / talk-mode (PBA_60/64/67/79), AUX clock from IOSC (P0_0B). Plus the DPCD table: reset values are 0 (DPCD rev 0 = not a DP sink for a driver); `ScalerDpRx1DpcdInitial` 467 B writes revision, link rate, lanes. Plus HPD: a board GPIO the firmware asserts (`ScalerDpRx1BeforeHpdToggleProc` 227 B / After 126 B); with HPD low the source never talks AUX.
- Not known without a test: whether the analog AUX PHY works on reset defaults (the SDK runs an auto-K toggle), whether a source accepts a sink whose EDID RAM is empty, whether NVIDIA (no `drm_dp_aux`, I2C-over-AUX only through its adapter) creates the bus for a sink with a minimal DPCD.

### Recovery per port
| port | ISP reachable with bad main firmware? | what it needs |
|---|---|---|
| HDMI DDC | yes [HW #167, unit 2 from erased] | DDC pins + source; hardware reset defaults only |
| DP AUX, healthy firmware | yes [HW, `flash-dp-aux.md`] | firmware has done AUX / DPCD / HPD |
| DP AUX, firmware crashed before DP init, or blank | NO [HW #177]; blank flash over DP never tested | HPD + AUX analog + DPCD must be set by some code |
| DP-only unit | not recoverable by cable swap if it has no HDMI path to a host with HDMI DDC | boot stage must keep the DP link alive |

### What the boot stage must set up (E: keep-alive; written for the hardware ISP slave, no I2C slave code)
- Runs only when the boot check says "do not start the main firmware" (manifest invalid, or N consecutive watchdog resets from the retained reset record; N = Dan's decision).
- Per DP port wired on the board: MCU clock / IOSC state as at reset; WDT poke loop; AUX power-on + analog set-up (the `AuxPowerOnInitial` + `AuxSet` register list, ~385 B each port as the SDK builds it, [guess] 250-400 B hand-reduced); minimal DPCD table (revision, max link rate, lane count, ~100-150 B); minimal EDID RAM image if a source needs a mode list (128 B const + MCU_DDCRAM enable ~120 B); HPD GPIO assert with the datasheet-based timing (`PCB_D1_HPD`); HDMI: nothing (hardware).
- Result: the hardware ISP slave (0x4A / 0x4B, `ddcisp_en` default 1) is reachable over DP AUX with the existing `dev.py flash` path (`--aux-fast` on Intel). No firmware I2C slave, no flash code in the boot stage.
- Size [guess]: vectors 83 B + boot check ~300 B + CRC32 table 64 B + keep-alive ~1.0-1.6 KB (2 DP ports) = **~1.5-2.2 KB**, fits sector 0; the video updater stays in bank 14 (A/C layout) and may call the keep-alive.
- Optional (D): add the 0x35 I2C slave + flash page routines (~1-1.5 KB more, total ~3-3.5 KB, still one sector) for 2-3 min NVIDIA rescue instead of ISP 13-37 min. The keep-alive part is the same code and is the prerequisite.
- Unknowns that decide whether E works: analog AUX on reset defaults, DPCD minimum a source accepts, EDID need, NVIDIA bus creation: all [measure] on unit 3 with a test image that runs only the keep-alive (flash by ISP over HDMI, then unplug HDMI and try ISP over DP: step R1 below).

### Effect on the recommendation (supersedes sections 9 recommendation)
- The boot sector option is worth more than assumed: on a DP-only unit the current rescue is a cable swap to an HDMI-DDC host (not always possible), and a mixed image can leave the unit unrecoverable over DP.
- Order of work:
  1. Video flash with the bank-14 updater (A) proceeds unchanged (steps 0-6 above). It does not depend on the boot sector.
  2. Boot sector = C + keep-alive (E): vectors via fixed slots, manifest + watchdog-loop check, DP/HDMI keep-alive, jump. Updater stays in bank 14. Prototype first as a test image on unit 3 (step R1 below), because the keep-alive is only valuable if ISP over DP then answers.
  3. D (I2C backdoor in the boot sector) only after R1/R2, for speed.
- Step R1 (needs Dan's OK, unit 3, ISP over HDMI available as the way back): test image whose boot path only runs the keep-alive and idles; flash by ISP over HDMI; move to the DP cable; ISP over DP AUX (Intel `drm_dp_aux` and NVIDIA I2C-over-AUX) enters and reads JEDEC; then reflash the normal image over DP. Measures: PHY on defaults, DPCD minimum, EDID need, NVIDIA bus creation.
- Step R2: the same with a half-erased image (manifest erased) to check the boot-check path.
- Sector-0 migration (15 copies, one ISP flash per unit) and the ~29-52 KiB fixed-sector cost from section 9 apply to E and D; E's fixed part is the reset + vectors + check / jump + keep-alive, ~1.5-2.2 KB, so sector 0 is mostly stable boot code (case B reuses the stable 2192 B, the hot chunks move out).
- Q9 for Dan: build the boot sector with keep-alive (E) before D? (R1 first.) Q10: N consecutive watchdog resets that send the boot stage into keep-alive.

## 11. Stage 2 result (unit 3, NVIDIA DP-3, 2026-12-02; tool `./dev.py video-flash send|check`, `scripts/video_flash_check.py`)
- Frame: 3 sectors (45, 108, 138) of the main image, 4 page records + 1 header record, 7 copies, 16 levels; 10 bursts read back on port B (ladder of copy 0 + first 7 bursts of header record 0), freeze at 0.9 s, window 4.7 s.
- Capture on NVIDIA is full range: stored = sent +-1 (dither), not the Intel limited-range LUT; ladder stored 9, 25, 41, 57, 75, 90, 108, 123, 140, 156, 173, 189, 205, 221, 238, 254; the ladder calibrates it (midpoints 17..246), the fixed LUT of `ddr_levels.json` only picks the sent values.
- Orientation: memory line L holds encoded line 1079 - L, same pixel (`--flip`, default on; model of docs/data-channels.md was line L). Found by searching the 8 B units of the reads in the encoded memory; bursts 0..9 sat at encoded line 1079.
- Symbols: 10/10 bursts decode to the encoder's levels (0 wrong); beat offset 0 on all 10.
- Host MCU_DC read over NVIDIA I2C-over-AUX: 355 ms per burst (~10 I2C messages, ~30 ms each), vs ~15 ms on Intel: one 34-burst record = 12 s, copy 0 of the test frame (173 bursts) = 61 s. Not possible inside the 5 s screen cap; a record CRC / sector CRC check needs a longer hold (Dan's decision) or a faster bus.
- While reads run, the NVIDIA AUX bus was busy and the host window did not draw within 4.7 s (first run); idle it draws in 0.2-0.35 s. The tool waits for the draw before any bus traffic.
- Complete sector (run 3, 2026-12-02T08:21, flat filler level 7, `video-flash send --sectors 1 --copy0`): 581 bursts of copy 0 on port B (ladder + header record + 16 page records) in 197.8 s (338.7 ms each), flash frame on screen 199.0 s; 0 timeouts, beat offset 0 on 581/581.
  - 17/17 records CRC32 ok, sector 1 CRC32 matches the header table, sector byte-identical to the source image: BYTE-EXACT.
  - Calibration: ladder stored 9..254 (full range), stored - centre -14..+21 incl. +-1 dither; every symbol equal to the encoder's.
  - Port A, 3 bursts at the same (flipped) DDR addresses: the flat filler (0x7b/0x7c), not the data. Chip A's line mapping differs from chip B's (hypothesis: no flip on chip A; untested, read port A at the unflipped address next).

## 12. Stage 3: firmware pre-validate (read-only), built offline (#403)
- Code: `fw/test/video_flash.c` (decode loop of 3b + the pre-validate, bank 14, one text for firmware / gcc model / cycle probe), `fw/test/video_flash_buf.c` (256 B page buffer, a module of its own: largest free XDATA hole is 256 B), CRC tables `fw/test/video_flash_crctab.inc`. Test cmd `AWTO_TC_VFLASH` 0x12 starts it (or `g_stAwtoVf.ucGo = 1`). Sync-log id `AWTO_SYNC_EV_VFLASH` 0xBA (`fw/awto/sync.tsv`, 9 rows, class flash / error). Writes nothing to flash.
- Flow (one state per call, 4 records per main pass, EA stays 1): refuse unless the capture is frozen (P5_27 / P45_27 bit2) -> orientation: ladder of copy 0 at DDR line 0 (plain) or line 1079 (flip) on port B, per chip and per run (CAP_M1_ROTATION does not predict it, #405) -> header records 0..n (own CRC32 each, blob CRC32, format / copies / hdr_len checks) -> per sector: header entry re-read (one page buffer), its page records through the buffer, sector CRC32 over 16 pages (blank pages fed as 0xFF) vs the header table.
- Retry rule (Dan Q2): 8 reads per burst (`VF_TRIES`), a CRC / sync / tag failure re-reads the record up to 8 times, then the next copy of 7 (port B only: port A is not used by the firmware yet). A burst that never answers writes NOP to CMD (#392) and counts as a retry.
- Result: `g_stAwtoVf` (20 B: go, seq, state 1 run / 2 ok / 3 fail, why, sectors, pages ok, records from a later copy, lost, sectors ok / bad, burst retries, ms) + sync lines `flash frame check: ...` (header, pages ok, sectors ok, later copy, burst retries, lost, sectors differ, ms). Host: `./dev.py video-flash fw`.
- Size: bank 14 +5 054 B code (decode 1.4 KB + 1 KB CRC tables + pre-validate), sync texts in bank 10 +491 B; XDATA +399 B (256 page buffer + 143 state / thresholds / struct), direct IRAM 0 B (locals in the overlay; `direct_free` 4 before and after). Main loop idle cost +15 cycles per pass (172 782 vs 172 784 sim cycles, `speed_bench`, 2026-12-02), no slow path.
- Time per record on the unit (sim + #267): decode + sector CRC ~3.1 ms in the sim (1.29 ms decode in the stage 1 probe) + 1.3 ms MCU_DC read = ~4.4 ms; 4 per pass = ~18 ms per pass (limit 50 ms health gap). Full image 3 201 pages: ~14 s + ~3 s overhead. Test frame of 3 sectors: ~0.3 s.
- Offline tests: `scripts/video_flash_sim.py` runs the real image in fw_sim against a simulated DDR on port B (gate `vflash`): clean flip, plain, one record bad in copy 0 (read from copy 1), bad in every copy (lost, sector not verified), wrong sector CRC in the header, burst timeouts re-read, capture not frozen, no ladder. Hardware-verified: nothing of the firmware; the line orientation and port B reads are verified on unit 3 (sections 11, #405).

### Hardware procedure for the stage 3 run (unit 3 only, needs Dan's OK; nothing is written to flash by the command)
1. `./dev.py health --unit 3` = 13 / 13; unit on the main image (rotate 180).
2. Flash the gated stage 3 image incrementally over NVIDIA DP-3: `./dev.py flash --unit 3 tmp/fw/<image>.bin` (34 sectors / 161 pages differ from the running 8e0703fb image: the common sector of every bank + bank 14; the tool prints its own projection first, [estimate] 3-6 min at #380 speeds); the unit shows the flash screen meanwhile. Afterwards health 13 / 13, `disp_rotate` still 180, host time re-sent.
3. `./dev.py video-flash --unit 3 fw --sectors 1,2,3`: frame mode 0x0C, flash frame on the screen, freeze, test cmd 0x12, poll `g_stAwtoVf`, restore; expect state 2, sectors 3, pages 48, sectors ok 3, lost 0; screen time ~3-5 s (hold limit is computed and printed). Sync lines: `./dev.py diag --sync` (`flash frame check` rows).
4. Optional second run, whole image: `--sectors all` (3 201 page records, ~14 s of flash frame on screen).
5. Restore: the tool unfreezes, sets test cmd 0x0D (SDK memory mode) and clears the console; confirm health 13 / 13, `disp_rotate` 180, port B / A untouched. Reflash of the normal image is not needed (the test command is inert unless called).
