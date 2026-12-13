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

### 3a2. Frame format 2 (Dan 2026-12-02; replaces the v1 levels, ladder decode, half swap and record CRC32; header format byte = 2)
- Level k sent as 16k + 8 (8..248), full range; NVIDIA stores sent +-1 (section 11). Level = stored >> 4 (margin +-7). No thresholds; `ddr_levels.json` unused.
- Image byte = (s0 & 0xF0) | (s1 >> 4).
- Ladder (3 bursts) = check only: ascending per channel (else no ladder: why 6) and every high nibble = its level (else why 17, line "ladder not on 16k+8").
- Bursts pre-swapped in memory by the host (`video_flash_fmt.preswap`): MCU_DC returns data order, the firmware copies the 16 B as they come.
- Record trailer = CRC-32 (big endian, the sector CRC tables) over bytes 0..263, then 4 zero bytes; header format byte 3. Format 2 used Fletcher-16, dropped in #485: mod 255 passed a byte 0x00 <-> 0xFF. Sector check unchanged: read-back CRC32 vs the header table.
- Record addresses unchanged: start = copy base + 3 + 34 k (compile-time stride); the reader steps bursts incrementally.
- Sim (`video_flash_sim`): dither +-1 on every symbol; e7 (+-7 on a record: decodes), e9 / nibble1 (one symbol off: the record CRC refuses copy 0, copy 1 used), e-fletch (a byte 0x00 -> 0xFF in copy 0: refused, copy 1 used), range (why 17), e-seccrc (right records, wrong sector CRC: read-back fails, why 10).
- Cost per record, decode + check (`video_flash_fw_cost.py`, sdcc fw flags, 350.8 MHz): v1 tree + CRC32 454 k clk (1.29 ms) -> ladder LUT + CRC32 287 k (0.82 ms, intermediate, dropped) -> format 2 115 k clk (0.33 ms) -> format 3 CRC-32 trailer 138 k clk (0.39 ms; 2026-12-12, #485). Ladder 31 k -> 22 k clk.

### 3b. Firmware decode model (stage 1: `tests/video_flash_dec.c`, probe `scripts/video_flash_fw_cost.py`)
- C text shared by gcc (host model, `tests/video_flash_model.c`, compared record by record with the Python reader) and sdcc (firmware flags: large model, code-size, keil-compat, big-endian, sdcccall 3). Not linked into the firmware: the updater is stage 3+, so no fw_sim run of a full image; the loop runs standalone on the fw_sim fast core (DW8051 cycle model, no flash-fetch stall).
- Interface: `vf_burst(burst, dst16)` supplied by the platform (MCU_DC read, retries inside); `vf_ladder(copy_burst)`; `vf_record(burst, sync, &tag, page256)`; streaming, so no 544-symbol buffer. Page buffer is valid only after `VF_OK`.
- Cost (2026-12-02, unit-less probe, sdcc 4.6.4 fw flags, DATA locals): code 1 384 B + 1 024 B CRC tables (byte-wise tables; the first build with a 64 B nibble table, u32 shifts and a looped level search took 954 k clk per record) = ~2.4 KB of the 2-4 KB updater budget; XDATA 75 B + 256 B page buffer; DATA overlay 31 B (IRAM direct has 16 B free: the updater needs aliased firmware IRAM, as with the XDATA buffer, EA = 0).
- Cycles: record decode + CRC32 = 454 k CPU clk = 1.29 ms at 350.8 MHz (= 4 x 87.7 MHz machine cycles), ladder 0.09 ms. Plus the MCU_DC read 34 x 38.7 us = 1.3 ms measured (#267) => ~2.6 ms per page, decode ~50 %. Full image 3 201 pages: ~8.3 s per read pass, vs the ~3.9 s read-only figure in section 6. Two passes (pre-validate + program) ~17 s: the section 6 total is ~+9 s until the decode loop is hand-tuned (hand asm for the symbol loop is the lever; the C decision tree + byte CRC already halved the first build).

### Displaying the frame exactly
- `scripts/host_pattern.py --connector C --initial "raw FILE"`: borderless fullscreen GTK4 window on one connector, 1:1 BGRX file, cairo antialias off, no layout change (existing, used by #347/#348). Needs the unit in 4K60 (the mode the capture geometry was mapped in); RGB 4:4:4 8 bpc, no scaling, no night-light / colour management on that output, no compositor effects.
- Geometry: capture is rotate-180 in frame mode: memory (L, p) = frame row 2L, x 3839 - p (`data-channels.md:68`); `ddr_levels.frame_from_levels` already produces that frame from memory-order levels. New: a 16-level encoder in the same module (`scripts/ddr_levels.py`) + `scripts/video_flash.py` host tool, `./dev.py video-flash` entry (rule: everything via dev.py).
- Frame mode: at 4K60 the SDK uses the line buffer and DDR holds stale data unless frame-buffer mode is on (Rotate 180 on unit 3, or test cmd 0x0C; `data-channels.md:58`, `ddr-map.md:64`). The arm step makes sure of it; a mode set unfreezes (`ddr-map.md:55`).
- Flash-frame mode (#418, images with `g_stAwtoFrz`): test cmd 0x19 = frame buffer + rotation off (user Rotate kept, `SysMode.c` SET_ROT_TYPE), then 0x1A = firmware freeze of M1 + M2 right after one IVS (no IVS between the two writes, else retried, 3 tries); 0x0D unfreezes both together and restores rotation / SDK memory choice.
  - Why: with CW180 in 1-buffer mode the capture write order flips every frame and the host's two slow freeze writes landed frames apart (#418); rotation off = one fixed order, frame drawn unmirrored, both ports plain (the host refuses anything else).
  - Older images: 0x0C + host P5_27 / P45_27 writes, Rotate 180 frame, per-chip orientation (`video_flash_check.Capture`).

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
2. Flash the gated stage 3 image incrementally over NVIDIA DP-3: `./dev.py flash --reason dan-asked --unit 3 tmp/fw/<image>.bin` (34 sectors / 161 pages differ from the running 8e0703fb image: the common sector of every bank + bank 14; the tool prints its own projection first, [estimate] 3-6 min at #380 speeds); the unit shows the flash screen meanwhile. Afterwards health 13 / 13, `disp_rotate` still 180, host time re-sent.
3. `./dev.py video-flash --unit 3 fw --sectors 1,2,3`: frame mode 0x0C, flash frame on the screen, freeze, test cmd 0x12, poll `g_stAwtoVf`, restore; expect state 2, sectors 3, pages 48, sectors ok 3, lost 0; screen time ~3-5 s (hold limit is computed and printed). Sync lines: `./dev.py diag --sync` (`flash frame check` rows).
4. Optional second run, whole image: `--sectors all` (3 201 page records, ~14 s of flash frame on screen).
5. Restore: the tool unfreezes, sets test cmd 0x0D (SDK memory mode) and clears the console; confirm health 13 / 13, `disp_rotate` 180, port B / A untouched. Reflash of the normal image is not needed (the test command is inert unless called).

## 13. Stage 4 + 7: the firmware writes its own flash (#403)
- Code: `fw/test/video_flash.c` (bank 14). Test cmds: 0x13 scratch sector, SDK path (EA = 1, one op per main pass); 0x15 scratch sector, bank-14 engine (EA = 0); 0x14 image (banks 0-13), bank-14 engine. 0x12 (stage 3 check) unchanged.
- Host: `./dev.py video-flash --unit 3 write [--engine]` (test pattern frame), `image` (stage 7: the running image's sectors), `isp-read --sector A --expect blank|pattern|image`. Host displays woken first (#397).
- Host flow per run: one frame, one freeze, one test cmd, result polls (0.25 s; image 0.5 s), restore. No ISP read-back by default: the firmware's per-sector read-back CRC32 is the verify; `--isp-verify` adds one ISP sector read (write: the scratch sector; image: the last sector written).

### Scratch sector 0xF8000
- Bank 15 page 8. Blank in every vendor dump (`~/vendors/realtek/analysis/dumps/`: bank 15 holds data only in 0xFB000-0xFCFFF); read blank over ISP on unit 3 2026-12-02 (SR 0x9C).
- No user: settings store 0xFB000-0xFCFFF (SDK EEPROM emulation pages 11-12), manifest 0xFD000, spare 0xFE000 (`flash_state.VOLATILE_RANGES`, kept for the session record); SDK flash-bank options in bank 15 (HDCP 2.2 keys page 0) are off (`_HDCP_*_KEY_LOCATION` = code, HDCP parked); 0xF0000 avoided anyway.

### Flow
1. Flash mode on (below), LED on.
2. Pre-pass: every record decoded + its record CRC32 + tag; any lost record, refusal or a sector outside the guard -> stop, nothing erased. Scratch modes: exactly one sector listed (why 11). The sector CRC32 vs the header table is computed in the check (0x12) only: in a write run the read-back CRC32 (step 3) covers it (Dan 2026-12-02: no double checking).
3. Write, per sector in header order (host `boot_last`: bank 0 common sectors last): guard -> erase -> WIP poll -> per non-blank page: record (8 reads per burst, 8 tries, next copy of 7, port B) -> guard -> program -> read-back compare -> sector CRC32 vs header table. No blank check after the erase: the read-back CRC32 catches a bad erase (same as the I2C flasher's default, Dan 2026-12-02).
4. SR read back: BP / SRWD / WIP clear, else fail (why 12). Block protect is off (Dan 2026-12-02): the engine writes SR = 0 once only if it finds BP set (flag 0x20), never re-protects; the address guards are the protection.
5. Flash mode off; result `g_stAwtoVf` (35 B, `ucWrFlags` = ERASED 0x01 | VERIFIED 0x04 | PROTECTED 0x08) + sync lines `flash frame write ...`; LED result 2 s, then the system state's LED.

### Address guard
- `VfGuard` before every erase and every page program: scratch modes `[0xF8000, 0xF9000)`; image mode banks 0-14 except the copy's own (section 15). Refused -> why 7, line `flash frame write REFUSED by the address guard: sector index N`, nothing erased.
- Image mode also checks every listed sector in the pre-pass (a bank-14 / bank-15 sector refuses the frame before any erase). Host refuses non-scratch sectors for `write`.

### Two write paths
- SDK path (0x13): `UserCommonFlashErasePage` / `UserCommonFlashWrite` / `ScalerFlashReadSR`; on MX25L8006E `AwtoFlashWren` / `AwtoFlashWrDis` (ScalerCommonNVRam.c) only gate FF6D, no WRSR (block protect off; SE / PP get WREN from the engine); boot `AwtoFlashOpenBoot` writes SR = 0 once if BP is set, slow SPI clock (`AwtoFlashWrBegin`). `ScalerFlashWrite` runs WREN / WRDis twice per 256 B page (an empty second page iteration).
- Bank-14 engine (0x14 / 0x15): re-coded in bank 14 (`Vfu*`): SE + WIP poll, FF7B byte programs (the page engine FF70 / FF6F prog_en started from the MCU hung unit 3, #403 2026-12-02), EA = 0 for the whole write phase; calls only bank 14 + the common area (bank 14's own common copy is never written). No sync push / SDK call / AwtoMs inside; time from TF2 polls (Timer2 1 ms). Checked from the listing: callees = `Vf*` (bank 14), `AwtoMs` / `AwtoWdtPoke` / runtime library (common).
- Image write failed after an erase -> `VfuHalt`: WDT poked, LED slow blink, EA = 0 for ISP rescue (`dev.py flash --reason rescue --unit 3 --full`); no reset onto a mixed image.

### Flash mode (Dan 2026-12-02)
- `g_ucAwtoFlashMode`, set at the write-run start (pre-pass included: no mode set may unfreeze the frame), cleared in `VfFinish` (every exit).
- Held: `SysMachineHandler`, `SysSourceHandler`, `SysMachineWork`, `SysDpRxHandler`, `SysTMDSRxHandler` (`SysMain.c`); a pending power / mode target is logged once (`held until the write ends`), it runs after.
- Dropped + logged: every `SysMachineRequest` (power key path, DDC/CI VCP D6, power-saving timer, input select, cable resets: outcome `IGNORED:flash mode`), every key (`AwtoKeyRoute`), port status changes (cable / clock / link / DDC / AUX: `ignored port change`), settings flush (nv_gate).
- Watchdog: FFEA[5] `sf_hlt_wdt_en` must be set (checked, else refused, why 14): the counter stops in flash halts (tSE max 200 ms vs warning 367.6 ms / reset 585.9 ms, `docs/watchdog.md`). Poked per burst, per WRSR pair, in the WIP poll.
- Run limit before the first erase: 4 s scratch (1.25 x 3.2 s datasheet worst case), image + 10 ms per record (1.25 x 8.1 ms measured; 744b3049 has 6 ms: a 175-sector run hit it, below); expiry = why 13, nothing erased.
- Power LED: one LED on P3.5 (Dan 2026-12-02, #95; P3.6 held low, role unknown). On at start, toggles per page written, then solid on 2 s (ok) or slow blink (1 Hz) 2 s (error), then `SysMachineLedNow`. I2C flash prepare (0x71, #404): LED off through the ISP halt.

### Times (datasheet MX25L8006E v1.6 Table: tW 5 / 40 ms, tSE 40 / 200 ms, tBP 9 / 50 us, tPP 0.6 / 3 ms typ / max)
- No firmware delays: every SPI command halts the MCU until it ends (SDK); the WIP poll after an erase is a timeout (1.25 x tSE max = 250 ms, why 9).
- Firmware `usWrMs` is Timer2 time: flash halts are not counted (Timer2 ISR blocked). The host times the whole run.

### Sizes / speed (2026-12-02, image 744b3049)
- Bank 14 +3.9 KB vs main (12 442 B free), sync texts +1.2 KB (bank 10), XDATA +51 B (`video_flash` re-homed).
- Main loop idle: 172 773 vs 172 792 sim cycles per pass (main d2b07133), work equal (`docs/speed-bench.tsv`).

### Offline tests (`scripts/video_flash_sim.py`, gate `vflash`, ~9 s)
- Flash model: FF60 common instructions (WRSR / SE / RDSR / RDID / WRDI), FF7B byte program, MX25L8006E BP protection, every erase / program logged with EA.
- w-clean, w-retry (bad record in copy 0 + burst timeouts in both phases), w-all-bad (lost -> no erase), w-guard (non-scratch sector -> guard, no erase), w-two, w-live, e-clean (engine, EA = 0), i-clean (5 sectors of the real image, pre-corrupted in the model, restored, boot_last order, EA = 0), i-guard (bank-14 sector listed -> refused before any erase), i-lost, w-events (cable pull + DPMS off + D3 plug + VCP D6 + POWER test cmd + SOURCE key during the write: ignored + logged, write completes, power / mode state unchanged, freeze never written). Every case: no byte outside the listed sectors changed, SR 0x9C at the end, flash mode left, LED sequence (P3.5 toggles, P3.6 low).
- Not simulated: physical POWER (P3.0) during a write (the paced key reader needs >= 5 passes; the router gate is tested with an injected key).

### Hardware, unit 3 (NVIDIA DP-3, Rotate 180), image 744b3049 (2026-12-02)
- Flash of the test image: incremental ISP, 61 of 240 sectors, 1436 s incl. the settings snapshot / restore; health 13/13, disp_rotate 180, console Always, osd_font Spleen.
- Scratch 0xF8000 read blank over ISP first (SR 0x9C). NVIDIA I2C-over-AUX returns a zeroed 64 B chunk now and then: `isp-read` re-reads until two reads agree (2-4 reads).
- Stage 4, SDK path (0x13), 11:20: pre-pass 127 ms, write phase 202 ms Timer2 (halts not counted), host 0.75 s from command to result, flash frame 4.0 s on screen; 16 pages, 0 retries, SR 0x9C. ISP read-back: 4081 non-blank bytes, equal to the pattern, SR 0x9C.
- Engine on the scratch sector (0x15), 11:21: OK, host 0.75 s; ISP read-back equal.
- Stage 7 (0x14), running image rewritten, banks 0-13 minus nothing (175 sectors, 2464 pages; EDID sector 0xE2 is in bank 14):
  - one run: refused by the pre-pass limit at 18.8 s (2170 of 2464 pages checked, 8.1 ms per record incl. entries vs 6 ms budgeted); nothing erased, unit unaffected.
  - three runs (`image --part k/3`, boot_last over the whole list, bank 0 common in run 3): 59 / 59 / 57 sectors, 840 / 783 / 841 pages, 0 retries, 0 bad pages, SR 0x9C; pre-pass 4.6 / 5.9 / 6.2 s; host 24.3 / 26.3 / 28.3 s from command to result (engine ~20 s per run, ~23 ms per page incl. erase); flash frame 28-31 s on screen per run. Health 13/13 between runs.
  - After: ISP read of sectors 0x00 and 0x76 equal to the image (two scaler resets = two boots of the rewritten image); health 13/13, settings kept.
- A different image (e.g. 49cfeacf) cannot be installed this way when its bank 14 differs: the engine never writes bank 14 (it runs there, Q1), and 49cfeacf differs in 0xE5 / 0xEE (engine code) and 0xE2 (build tag). Bank 14 changes stay ISP-only.

## 14. Stand-alone recovery in bank 14 + boot stub in sector 0 (Dan 2026-12-02, offline size study)

Design (Dan): ISP writes once a minimal sector 0 (boot stub) and a stand-alone recovery firmware in bank 14; afterwards the unit rewrites its whole image over video by itself, also with a broken main firmware. The flash frame does not reach the panel: no eDP TX, panel timing, backlight or OSD; one fixed input mode only. Replaces the section 9 claim "boot-time video recovery not feasible / 80-100 KB" (that figure was as-built incl. panel).

### Method (measured, not guessed)
- `scripts/vf_recovery_size.py`: call graph from the build's per-module asm (`tmp/sdcc-port/asm`, `sdcc_bank.Module` call sites, direct `lcall` / `ljmp` only; function pointers not followed), sizes from the linked `bank_layout.tsv`, consts referenced by kept code (log strings excluded).
- Per group: roots -> transitive callees minus a cut list (logs / sync / diag, settings, TMDS / CEC / HDCP / audio, panel / display side, user / system layers, DP PHY compliance-test mode); cut edges logged. Bytes count once, in the first group that reaches them.
- Builds: groups 1-7 from `AWT26110003-d2b07133-be` (= main firmware + stage 3); updater + flash write from the stage 4 work-in-progress build `3bf74893+` (worktree `awto-ddc-vfwrite`, uncommitted; its attribution between the two groups moves with edits, the sum does not). Log: `tmp/logs/vf_recovery_size.log`.
- Register-replay bound (`--dump`): RW bytes != regdb reset in a live dump of unit 2 on DisplayPort-1 (`tmp/regs/live/AWT26110002-C-20261119-004617.json`, 2026-11-19): DDR controller + PHY 284, DP D1 MAC / stream / AUX 112, DP PHY pages 1D + 7A 81, capture (VGIP / sync 24, CAP_* 10, format conversion 7) 41 = 518 B -> <= 1.6 KB as (address, value) triples. Upper bound: status / counters included.

### Fixed input mode: 3840x2160 59.94 Hz, RGB 8 bpc, SST, HBR2 x 4 lanes on D1
- The mode unit 3 already runs (rest mode) and the only mode whose capture layout is verified [HW]: E/O split, 1080 lines per chip, line order per chip from the ladder (sections 11-12, #405). Frame format v1 (3a) stays unchanged.
- Host does nothing: the recovery presents the same EDID (copy of `tEDID_TABLE_D1`) and the same DPCD caps as the main firmware, so after HPD NVIDIA retrains HBR2 x 4 and restores the configured mode, like every post-flash reset today. No `gdctl` / layout change.
- Not chosen: 4K30 (HBR x 4) or 1080p60 (HBR x 2): lower rate eases equalisation but needs a host modeset (layout change) and a different capture layout (1080p E/O mapping unverified, #350). Training code size is the same for one rate either way.
- If NVIDIA falls back to a lower rate after a failed training, the recovery has no stream: it re-asserts HPD and waits; the host tool reports "no recovery link".

### Sizes (bytes)
| group | as built (code + tables) | one fixed mode [estimate] | what a one-mode version cuts |
|---|---|---|---|
| services: timer, delay, poll, WDT, LED | 1 655 | 1 300 | soft-WDT record (`AwtoSwRec` 176, WDT record keeping) |
| chip init: MCU, M2PLL clock, pinshare, DDC + EDID RAM | 4 967 + 888 | 1 800 + 300 | `ScalerPinshareAdjustConfig` 1 148 (all pins) -> HPD / LED / WP# / DDC pins; timer-event infra -> 1 ms tick; 3 EDID tables -> D1 only (296) |
| DDR: DDR PLL + DDR2 PHY / DC init | 7 732 + 21 | 3 000 | PLL maths for any frequency (`SetMPLLFreq` 1 445, `SetDDR2PLLFreq` 886, `PLLOutputCtrl` 914, `WritePhase` 579, `CalcWrlvlConfig` 558) -> fixed values; PHY / DC sequence and lock waits kept; replay bound 284 B |
| DP RX bring-up: AUX, DPCD, PHY, MAC, HPD | 9 024 | 2 000 | `ScalerSyncDpMeasureCountInitial` 3 613 (counts for RBR / HBR / HBR2 x 2 widths) -> constants; `ChangeDpcdVersion` 1 152 -> one DPCD 1.2 table; timer events -> polls |
| DP RX link training (EXINT0) | 18 066 | 18 066 (kept as SDK); 9-11 K if specialised | 1 / 2 / 4-lane switch bodies and RBR / HBR / HBR2 branches in `Tp1/Tp2 SetPhy / Check / LaneCheck` (`RL6449_Series_DPRx1_INT.c:106-297, 444-630, 895-922`) |
| DP RX stream: pre-detect, stable detect, MSA, stream clock | 28 347 | 6 000-8 000 | `InterlaceCheck` 3 365 -> 0; `StreamClkRegenerate` 4 196 -> one N.F code (~0.8 K); `RebuildPhy` 4 865 -> one rate (~1.8 K); `DisplayFormatSetting` 1 802 + `GetBStoVSDelay` 1 165 + `AdjustVsyncDelay` 759 -> replay; 64-bit maths (`rnd_shl`, `mul64`, `ar_muldiv` 1 365) -> 0 |
| capture: VGIP, FmtCnv, M1 / M2 capture, FRC input | 25 465 | 2 500 | scaling up / down 7 106 -> 0 (1:1); measure ~6.5 K -> MSA values + one check; `FRCInputCtrl` 2 340, VGIP, memory-step maths -> replay (41 B bound) + enable / freeze |
| updater + flash write (stage 4 build) | 14 124 + 4 953 | 8 100 + 1 208 | flash-type detection / ID (1 440), multi-chip WREN / WRDis code + tables (~2.9 K + 3 745) -> MX25L8006E only; report / sync lines (~1 K); +0.5 K whole-image sector loop and guard |
| runtime library, HOME, GSINIT, XINIT, vectors (#403 sector-0 facts) | 2 188 | 2 000 | no banking trampoline |
| recovery main / state machine (new) | - | 1 500 [guess] | bring-up order, HPD retry, frame poll, exit |
| **total** | **117 430** | **~48 800** (~39-41 K with specialised training) | |

### Verdict: fits with these cuts
- Bank 14 = 65 536 B. The recovery is single-bank: it never switches banks for code, so it has no replicated common; its 0x0000-0x27FF holds its own vectors, startup and code. Usable 65 528 B (8 B landing for the stub's bank switch, below).
- As built (SDK code minus logs / panel / other inputs): 117 430 B -> does NOT fit one bank (two banks with their own common = 120 832 B: no margin).
- One fixed mode, DP link training kept as SDK code unchanged: ~48.8 K -> fits, ~16 K margin. Specialising training to HBR2 x 4 too: ~40 K, not needed for size; keeping the training as-is lowers the NVIDIA risk.
- Everything mode-dependent becomes a register replay (bound 1.6 K) taken from a live dump of the working main firmware in the fixed mode, plus the SDK sequences that wait for locks (DDR PLL / PHY, DP CDR, stream clock).
- Cannot tell without building: callees reached only through function pointers; SDK globals / XDATA the training code expects from the main-loop state machine; exact replay count.

### Decisions (Dan 2026-12-02, #403)
- Q11: the recovery is the ONLY updater. The main firmware only arms it (request + WDT reset); the stage 3/4 code leaves the main image. Panel dark during updates, LED shows progress.
- Q12: no-frame wait = seconds: host time after the restart into the recovery (DP retrain ~1.3 s seen after POWER on + frame draw 0.2-0.35 s) x 1.25 = ~2.1 s [calc]; fixed from the V1 measurement. On expiry: back to a valid main firmware.
- Q13: yes, a tiny 0x35 status / GO slave in the recovery.
- Q14 (changed): sector 0 is NOT frozen. After the boot stub it is filled with code that rarely changes, so normal builds leave it byte-identical without growing `common_end`; when it does change it is written last.

### Boot stub (start of sector 0 of bank 0)
- Reset: banking off (`MCU_FFFC` `sw_mode` reset 0, `PBANK_SWITCH` 0xFFFF reset 0x00 [regdb]), fetch from flash 0x00000 [likely: units 1-3 boot our vectors]; our startup turns banking on (`fw/sdcc/crt_rtd_startup.asm:23-33`). WDT on from reset, N = 1: reset at 585.9 ms (`docs/watchdog.md:12,18`).
- Flow:
  1. WDT clear (FFEA bit 6); FFFC |= 0x1F (XRAM, XFR, Pbank switch), as the startup does.
  2. Boot record in no-init XDATA (magic, recovery request, consecutive-WDT-reset count; survives a WDT reset like the #138 snapshot, not AC off).
  3. Request set (main firmware armed an update) -> recovery.
  4. Manifest commit page (0xFDF00 `AWOK` + CRC32 over 0xFD000-0xFD3FF, `docs/flash-registry.md:28`) via the flash data port FF78-FF7C (MOVC reaches only the 64 KiB mapped at reset; bank 15 needs the port): ~2.6 ms [calc, 2.5 us/B]. Invalid (update unfinished, ISP aborted) -> recovery.
  5. WDT-reset count >= 3 (Dan's Q10 answer) -> recovery; the main firmware clears the count once healthy.
  6. Recovery header word in bank 14 bad -> run main anyway (ISP rescue if that fails).
  7. Else `ljmp` main reset slot 0x1000.
- To recovery: `mov dptr,#0xFFFF; mov a,#14; movx @dptr,a` at a fixed address; the next fetch comes from bank 14, which holds `ljmp recovery_start` at that address (the 8 B landing).
- Size [estimate]: WDT / FFFC 20 + flash-port read 80 + CRC32 nibble table 64 + loop 60 + boot record 50 + decisions 60 = ~340 B + reset / vectors 83; budget 600 B. Initialises nothing else (SP 0x07 at reset is enough for 2 call levels; crystal clock; flash-port reads at reset clock [measure]).
- Vectors: `ljmp 0x1000 + 3n` into per-build slots at the start of sector 1 (+2 cycles = 23 ns per interrupt, section 9); the main reset entry is slot 0x1000.

### Rarely-changing sector 0 (Q14): measured
- Tool: `scripts/sector0_stability.py` over the 261 distinct images flashed to units (`tmp/flashed/images`, 2026-11-20 .. 2026-12-02, all branches in flash order). Areas from each map's area table (one `CH_*` area per chunk); content compared raw and with absolute operands masked (`LJMP` / `LCALL` / `MOV DPTR` / `AJMP` / `ACALL`: what the bytes would be if the targets were pinned); "closed" = every call and CONST reference of the chunk stays inside the set (else its operand moves). Log: `tmp/logs/sector0_stability.log`.
- Today: bank 0 sector 0 changed between 121 of 260 consecutive images (hot chunks move, GSINIT / XINIT / vector targets change).
- Stable areas (masked + closed): last 10 images 92 615 B (common 5 643), last 25 68 019 B (common 1 727), last 50 / 100 / 260 33 187 B (common 364; mostly SDK tables: 4 gamma LUTs of 6 156 B, `tFONT_FACTORY_EUROPE` 2 592, `tFlashInformation` 1 001). The 50+ windows span several compilers (5 compiler ids on 2026-11-28 alone, `tmp/size/size-history.tsv`), so code is stable per compiler, tables across compilers.
- Startup / runtime areas over 260 images (masked): HOME 56 B, 0 changes; vectors (`ljmp` to slots) 0 changes; runtime library `CSEG` 1 786 B, 15 distinct versions (37 changes in flash order, last 2026-11-28; the `fw/sdcc` asm did not change since 2026-11-19, so these are compiler / library changes); GSINIT* 170 B (27 changes) and XINIT 93 B (8 changes) follow the globals.
- Layout of sector 0 (4 096 B):

| part | B | changes when |
|---|---|---|
| reset `ljmp` + 10 vector `ljmp`s to slots | 83 | never (slot addresses fixed) |
| HOME | 56 | never in 260 images |
| boot stub | <= 600 | stub edit (ISP-era decision) |
| runtime library + bank switch (`CSEG`) | 1 786 | compiler / library change |
| stable common chunks (greedy, last 25 images, common only) | 1 500 | source edit of a listed chunk |
| slack | 71 | |

- Fill list (28 chunks, 1 500 B, `--budget 1500 --fill-common --fill-window 25`): `UserCommonNVRamGetSystemData` 308, `UserAdjustZoomRatio` 180, `UserInterfaceGetAspectRatio` 155, `SysModeDisplayTimingInitial` 105, `ScalerSyncDigitalClrColorimetry(Ext)Changed` 61 (map area names are cut at 32 chars; the first of two equal keys is measured), `ScalerSyncDigitalClrQuantizationChanged` 61, `SysPowerGetPowerStatus` 55, `AwtoNvMark` 47, `dp_rmw` 45, `UserInterfaceGetAspectRatioType` 41, `ScalerDpRx1SetHotPlugEvent` 40, `ScalerDpRx1GetDpcdInfo` 37, `ScalerDpVersionSwitch` 36, `AwtoFastNear` 32, `AwtoSdClear` 32, `AwtoKeyBusy` 30, `AwtoPs4` 29, `AwtoStackPaint` 25, `tAwtoSdCed` 24, `dp_test` 23, `ScalerMemorySetFrameTrackingEnable` 22, `dp_wr` 20, `ScalerSyncDpCheckUrgentHotPlugEventExist` 19, `ScalerSyncDpSetCableStatus` 16, `SysDpCableStatus` 16, `AwtoStackDeepTest` 16, `ScalerSyncDpCableStatus` 15, `tINPUT_PORT_TYPE` 10. Sizes from the newest image; the list is regenerated at V0 from the then-current history.
- Common space, no `common_end` change: out of sector 0 go GSINIT* + XINIT (263 B) and the hot chunks (1 904 B) = 2 167 B; into sectors 1-2 they find ~1 031 B free (last non-FF 0x23F8 of 0x2800) + the 1 500 B the fill chunks vacated - 33 B vector / reset slots = ~330 B spare [calc]. If a build overflows it, the least-hot common chunks go to banks (`scripts/common_audit.py`), never `common_end`.
- Why common chunks only for the fill: a chunk moved from common into sector 0 frees its common bytes 1:1; a banked chunk would not help common. Tables (gamma LUTs, fonts) are more stable but do not free common space and are too big (6 156 B) or would cost the fill budget.

### What the build / bank map must enforce
- Placement rule: `fw/sector0.tsv` (tracked): the ordered list of sector-0 areas (stub, HOME, `CSEG`, fill chunks) with their offset and a masked-content hash. `fw_build` places them first at those offsets; vectors as fixed `ljmp` slots; GSINIT / XINIT / every other chunk at >= 0x1000.
- Closure check (build fails): a sector-0 chunk may call or reference only sector-0 symbols, the runtime library, the fixed slots, or XDATA / IRAM in pinned module slots (`fw/xdata_layout.tsv`).
- Sticky by default: when a listed chunk's source changes, the build keeps the old bytes in sector 0 as dead code and places the new version outside (callers use the new one), so sector 0 stays byte-identical. Dead bytes are reclaimed only by an explicit `--sector0-repack`.
- Gate `sector0` (fw_gates): new image's sector 0 vs the image last flashed to the unit (`tmp/flashed/<serial>.json`): identical = pass; different = FLAG naming the changed areas (expected after a compiler change or a repack) and the dead bytes held; also checks that sector 0 is identical in all 14 main banks.
- Write order when sector 0 changed (recovery and ISP flash): every other sector, then sector 0 of banks 1-13, then bank 0 sector 0, then the manifest. Power loss inside the bank-0 sector-0 window (erase <= 200 ms + 16 x 3 ms program) = ISP rescue (HDMI). The recovery's address guard accepts sector 0 only when the frame header flags it and only in that order; bank 14 never.

### Bank 14 and migration
- Bank 14 leaves the main image: today 33 931 B of main code + EDID tables + the stage 3/4 updater; bank 6 alone has 51 732 B free (`.build.json` 6530720e). Main image = banks 0-13; bank 14 = recovery (own build, ISP only); bank 15 = data / manifest.
- Migration, once per unit by ISP: common sectors 0-2 of 14 banks + bank 14 (16 sectors) + manifest = ~59 sectors [calc]; HDMI ~7.5 s (126 ms / sector), NVIDIA minutes (#380).

### Recovery flow
- Bring-up: chip init -> DDR -> DP AUX / DPCD / EDID RAM -> HPD -> training in EXINT0 -> stream / MSA check (must equal the fixed mode) -> capture replay -> poll DDR for the ladder at line 0 / 1079 on port B (stage 3 code) or the host's GO on 0x35 -> freeze -> pre-validate every record (Q2: 8 reads, 8 tries, next copy, abort before any erase on any loss) -> per sector: device CRC equal = skip, else erase / program / verify with the address guard -> sector 0 last if flagged -> manifest last -> clear request -> WDT reset into the stub.
- No-frame wait (Q12): ~2.1 s from HPD assert [calc], value from V1; expiry with a valid manifest -> clear the request, WDT reset into main; invalid manifest -> keep waiting (nothing else can run).
- Status: power LED (one LED on P3.5: toggle / on / slow blink, stage 4 pattern) + 0x35 status block (state, sector, pages done, retries, error code) and a GO byte (Q13): EXINT1 handler + DDC1 slave init, ~0.5-1 KB [guess]; reached over DP through I2C-over-AUX to the D1 DDC channel. Panel dark (no eDP TX).
- Size with the slave: ~48.8 K + 0.5-1 K = ~49.5-50 K of 65 528 B: still fits.

### Host side
- Frame format v1 (3a) unchanged; the header lists every image sector with its CRC32 (no device state is known in recovery) plus a "sector 0 included" flag; the recovery skips equal sectors itself (diff scan ~2.2 s, section 6). Full image ~3 201 pages fits one frame (7 copies).
- Mode: as above, no host action on NVIDIA; the host tool shows the frame 1:1 on the unit's output with the existing host window (`./dev.py video-flash send`).
- Flow: arm via the main firmware (or find the unit already in recovery on 0x35) -> wait for the recovery link -> draw the frame within the ~2.1 s window -> GO / poll status on 0x35 -> done when 0x35 reports done and the main firmware answers DDC/CI (version VCP).
- Time: ~50 s full image (accepted) + recovery boot (DDR + DP training) [measure].

### Risks
1. DP training without the SDK's main-loop state machine on NVIDIA: training (EXINT0) stays SDK code; dropped are `SysDpRxHandler`, HPD handler timer events, capability switch, fake-LT protect, PHY CTS. Open: NVIDIA link maintenance (IRQ_HPD, status reads), the `RebuildPhy` resume path, retrain cadence after HPD. Measure at V1.
2. Watchdog: stub clears within 585.9 ms; recovery feeds inside DDR / DP waits; erase halt 200 ms + WRSR 40 ms within the 820 ms gap budget (`docs/watchdog.md:57-58`).
3. Bank 14 corrupt: ISP only (HDMI DDC always; DP only while a firmware brings DP up, section 10). Stub checks a header word each boot; a full CRC (~164 ms [calc]) only on the recovery path.
4. Power loss: during a video update the manifest is invalid -> next power-up enters the recovery, the host re-sends, equal sectors are skipped. Inside the bank-0 sector-0 write (only when sector 0 changed, compiler change or repack) -> ISP rescue. Bank 14 is never written by video.
5. A main firmware that hangs while feeding the WDT is not detected (no boot loop): needs a manual request (front-key combo at power-on is not in the stub v1).
6. Boot record lost on AC off: counts restart at 0 (by design).
7. HPD drop during the reboot into the recovery: same event as every post-flash reset today; host layout unchanged as long as EDID / DPCD match [measure at V1].
8. The ~2.1 s no-frame window is short: a slow host draw (busy AUX bus: section 11 saw no draw within 4.7 s while reads ran) returns to main; the host then re-arms. V1 measures it.
9. Fill stability is history-based: a listed chunk edited each build costs dead bytes (sticky) until a repack.

### Staged plan (revised; unit 3 only, each hardware step needs Dan's OK; HDMI ISP is the way back)
- V0 offline: (a) main layout: `fw/sector0.tsv` + placement, closure check, sticky dead-bytes policy, `--sector0-repack`, gate `sector0`, vector slots, GSINIT / XINIT / hot chunks out of sector 0, bank 14 excluded, stage 3/4 code removed from main (arm only); (b) recovery build target (single-bank link: own vectors / startup, size gate <= 65 528 B), replay tables by regdb names, 0x35 status / GO slave, no-frame timer as a named constant; (c) fw_sim: stub decision paths, sector-0 identity across two builds with a one-line edit elsewhere, DDR sequence, flash routines vs FlashDev.
- V1: read-only live dump of unit 3 in the fixed mode (replay source); move main code out of bank 14 (one main reflash); ISP-write the recovery into bank 14; enter it from the main firmware by test command (no stub yet). Measures: DDR, HPD, NVIDIA training at HBR2 x 4, mode kept without layout change, retrain + draw time after the restart (sets the Q12 window = measured x 1.25), 0x35 status reads, capture + pre-validate of a flash frame; exit by WDT reset into main.
- V2: recovery writes the scratch sector (stage 4 equivalent).
- V3: ISP install of the new layout (stub + rarely-changing sector 0, slots) + manifest (~59 sectors); normal boot, request -> recovery -> no frame -> back to main within the window, invalid manifest -> recovery.
- V4: full image over video from the recovery, main valid, sector 0 unchanged (skipped).
- V5: broken main (manifest invalidated, one bad sector) -> recovery -> full image -> main boots; then one repacked image with a changed sector 0 (written last).
- V6: power-cut test only with Dan's OK (Q7).

## 15. Dual writer (Dan 2026-12-02, #403; offline, not on hardware)
- Copy A = `fw/test/vf_writer_a.c`, bank 14 at 0x2800; copy B = `vf_writer_b.c`, bank 13 at 0x2800. One body: `vf_engine.inc` (decoder `video_flash_dec.inc`, record reads, EA = 0 write phase). Zone 0x2800-0x4FFF (10 KB) each (#415).
- Each copy writes banks 0-14 except its own (A: all but 14, B: all but 13); scratch runs 0xF8000 only. Guard = compile-time ranges in the copy (`VfOk`) + main's pre-pass check (`VfGuard`): a listed own-bank sector refuses the frame before any erase (why 7). Bank 15 never.
- Bank 14 holds copy A only (its ~34 KB of main code moved to bank 6; the per-unit EDID tables moved with it, kept in one 4 KB sector by `sdcc_layout.SECTOR_GROUPS`). Bank 13 = copy B in its zone + main code after it.
- Interface `fw/test/video_flash.h`: entry `AwtoVfw_<X>(op)` right after the 16 B descriptor; ops ORIENT / RECORD (main's pre-pass reads records through the copy) / RUN (write phase). Shared state `g_stAwtoVfw` (XDATA, main's module).
- Descriptor: 'AWVW', copy, bank, length, tag (CRC32 of video_flash.h), CRC32 over the bank's common copy + descriptor + copy. `fw_build` patches it (`scripts/vf_writer.py`) and writes both CRCs into main's `tcAwtoVfCrc`. Main calls a copy only if its flash bytes give this build's CRC (`VfCopyCheck`, at the first poll and before every run: `ucAOk` / `ucBOk`, line `flash frame writer copies:N`). Stale = any byte of the copy or its bank's common differs = refused (why 16).
- Run end (image runs that erased): the copy writes a 12 B no-init result (`AWTO_VFRES_ADDR`, below the sync ring) and soft-resets (FFEE sof_rst; WDT as backstop). The next boot (`VfBoot`) reports it in `g_stAwtoVf` with seq + 1 and lines `write before this reset ...`. A failure after an erase still halts (LED slow blink, ISP rescue): a mixed image is never booted on purpose.
- Test cmds: 0x14 A over a sector list, 0x15 A scratch, 0x16 B over a sector list, 0x18 B scratch (0x17 = OSD event 7, used by `key_sim_test` / `card_shot`).
- Host (`video_flash_check.install_runs`, `dev.py video-flash image --changed-from FILE`; FILE must exist, no value = the flash record's image, #483): bank 14 untouched -> A writes everything; bank 13 untouched -> B writes everything; both touched -> run 1 = A over all but bank 14 (bank 13 main code must not stay mixed under B), self-reset into NEW, run 2 = B over bank 14. The device manifest: section 16 (legacy images: the ISP manifest step). `flash --banks 14` stays as a fallback.
- Between the runs (#437): every image run polls the mode state (`isr_g_stModeInfo`) for ACTIVE before its arm, limit `ACTIVE_WAIT_S` = worst measured warm reset -> ACTIVE x 1.25; expiry = nothing sent, rc 3.
- A failed run 2 leaves NEW + old bank 14 (it boots and runs). Unit: boot line `MIXED image:bank 14 is from another build` (BA 27, from `ucAOk` / `ucBOk`). Screen (Dan 2026-12-12): `g_ucAwtoMixedBank` = the bank; the console acts as console_mode Always (opens, never closes itself; SOURCE still dismisses it for the episode) with a red row under the title `MIXED image: bank N from another build - finish the install`, until the reset that ends a complete install. Gate `mixed` (`scripts/mixed_row_sim.py`). Host: flash record = mid-flash (`mixed`, `resume`); `resume` = `video-flash image ... --changed-from OLD --map NEW.map --run 2`, which records the install when it is the last run.
- Bank 14 differs between two images exactly when copy A is stale for the new main (its bytes or the common area changed): such installs take two runs. Today the common area changes with most builds.
- Sizes at c9684580 (dev layout): A 5 624 B, B 5 624 B of 6 144; bank 6 53 250 / 55 296 B slots; bank 13 37 279; bank 14 5 624. XDATA +72 B (`g_stAwtoVfw`, copies' locals 21 B each), IRAM unchanged (the copies' DATA locals are overlaid: `sdcc_overlay` now reads `.inc` sources).
- Sim (`scripts/video_flash_sim.py`): d-a-full / d-b-full (A 186 sectors / 2 675 pages, B 178 / 2 552 incl. bank 14, from a corrupted flash; gate `vflash_full`, extensive), d-a-own / d-b-own, d-a-stale, d-cut1 (cut after the erase of B's zone sector while A writes bank 13), d-cut2 (cut while B writes bank 14). Gate `vfdual` = `vf_writer.py check`.
- Pre-check off by default (Dan 2026-12-02): write runs read the header + entries (address guard before any erase) and check each record (CRC-32) as it is written; `--verify` (`g_stAwtoVf.ucGo` bit 7) runs the full pre-pass first. A lost record after an erase = halt (ISP).
- #416 in the copy: write-phase time = watchdog-counter gaps summed (the WDT counts the flash halts during the run: sf_hlt_wdt_en cleared, restored after; poke every 50 ms), added to the ms clock after EA is back and logged (sim full image 14.4 s, was 1 ms); BA 0B only for scratch runs, BA 20 = sectors erased; progress "flash write: sector k / n" written into the console's next / last log row (latched by `AwtoConVfRow` before EA = 0) once per sector (sim: rotation 0 only).
- Fetch: address bytes only when changed, the next burst of a record read ahead while the current one decodes. Engine CPU per page in fw_sim (MCU_DC 38.7 us modelled): 4.32 ms (tree) -> 3.61 (ladder LUT) -> 3.59 (address bytes) -> 3.38 (read ahead) -> 2.72 (format 2) -> 2.48 ms (+ #416 items, pokes every 50 ms).
- Copy size 6 040 of 6 144 B (104 B free).
- Migration: one I2C full flash per unit (new layout); afterwards installs go over video.

### Sector retry, halt report, host stall check (#485)
- Cause: the Fletcher-16 record check passed a byte 0x00 <-> 0xFF; the page read-back matched the wrong buffer, only the sector CRC32 caught it (why 10). Fix = the CRC-32 record trailer (section 3a, Dan 2026-12-12); the retry below is a second line.
- Format 3 is not readable by a format-2 copy: a unit on a pre-#485 image takes one I2C flash (`dev.py flash`) before its next video install.
- Retry (section 13 rule "one retry of the sector, then stop"): a sector whose read-back fails (why 10) is erased again and rewritten with the FF7B byte path, records read from frame copy 1 on (copy 0 last). Flag `VF_WR_F_RETRY` 0x40; page / bad counts are the retry's. Second failure = why 10 as before.
- Halt (`VfuHalt`): the copy also sets `g_stAwtoVf` state FAIL + seq + 1 before its EA = 0 loop. 0x35 reads XDATA without the MCU, so the host's poll ends at once (#485 waited 115.9 s). Sim `d-halt`.
- Boot after a failed or retried run: lines `before this reset:% sector(s) written`, `% page(s) programmed`, `flags %` (BA 1E / 0C / 28).
- Host (`video_flash_check`):
  - Hold limit: no record pre-pass unless `--verify`; + one sector retry.
  - Stall: while state = RUN, `usWrPages` is polled; no change for `STALL_S` (2 erases at tSE max + 1 byte-path page, x 1.25, + one poll) = stall.
  - On failure: `UNIT STATE:` line (refused before erase / halted after erase at sector X / no answer) and `ISP rescue needed: ./dev.py flash --reason rescue --unit N --full` when the flash is mixed; `dev.py` marks the flash record invalid and logs FATAL.

## 16. Install overhead: device manifest in the frame, one-command arm (Dan 2026-12-02, #403; offline, not on hardware)
Before (hardware, 14-19 changed sectors): 35-38 s per install = firmware write ~2 s + ISP manifest step 12-15 s (`rtd_flash_image --manifest-only`: final CRC 4.7 s, manifest 2.8 s, ISP enter / exit) + ~9 s host set-up before the frame.

### Device manifest as the frame's last sector
- Host: `video_flash_encode.plan(..., manifest=True)` appends sector 0xFD = `flash_manifest.build(NEW)` (the bytes `rtd_flash_image` writes) after the `boot_last` order. Pages 0-3 (header + CRC32 table) and 15 (commit `AWOK`) are non-blank; pages go ascending, so the commit page is the last page of the run.
- Which run carries it: the last run of the install (`install_runs`, `--part k/n` with k = n), and only when the image that executes that run has `AwtoVfArm` in its map (same build generation). Else the legacy ISP step runs (`dev.py` reads `manifest` in `tmp/logs/video_flash_image.json`).
- Guards: main's `VfGuard` and the copy's `VfOk` accept 0xFD000 only as the last listed sector (pre-pass refuses it elsewhere before any erase: sim m-guard). Copy guard compares address bytes (callers stay inside one sector); +51 B per copy (6 091 of 6 144 B).
- Invalidation (as the I2C flasher): main erases 0xFD000 right before the copy's write phase of every image run, if its commit page is not blank (SDK erase, EA = 1, WIP poll 250 ms = why 9). Then the copy writes the image sectors, then the manifest sector (erase, 5 pages, read-back CRC32 vs the header).
- Failure before the manifest: the manifest stays erased = invalid (not the old one): the next `dev.py flash` takes the no-manifest path (hardware CRC diff of every sector). Same as an aborted I2C flash. A failure after an erase halts for ISP as before.
- Proof of the image: the per-sector read-back CRC32 of every written sector (replaces the ISP final CRC). Unwritten sectors are trusted to equal the flash record's running image; the next I2C flash's truth check (CRC8 per skipped run) still covers drift.
- Host after the run: shared flash record + archive + `tmp/fw/<serial>-flash-state.json` (all sectors = NEW, source write), no ISP session.

### One-command arm: test cmd 0x1B `AWTO_TC_VFARM`
- `g_stAwtoVf.ucGo` = run code << 1 (0 image A, 1 image B, 2 scratch A, 3 scratch B, 4 scratch SDK path) | 0x80 verify; 0 = image A without verify, so the usual install writes only the test cmd.
- Firmware: console open (as 0x26), arm line, copy check, flash-frame request (as 0x19, only in ACTIVE: `AwtoMemFlashReq`), wait for that M-domain set-up (`g_ucAwtoMemSetN` moves) + ACTIVE + frame buffer + 2 frame starts (DDR = live input), then per main pass the ladder of copy 0 at DDR line 0 (rotation off), then the 0x1A freeze, then the write run (`AwtoVfWriteStart`). Its end puts the SDK memory mode back itself (as 0x0D); an image run ends in its reset.
- Limit `VF_ARM_LIMIT_MS` 2 800 ms (mode switch 2.5 s + 1.25 x the 0.25 s draw -> DDR budget): expiry = why 18, mode restored, nothing written.
- Host order: window first (no bus traffic until the draw is logged), then the arm; no `LAND_S` wait, no mode / freeze / console / restore messages.
- Sync lines BA 21-24: armed (run code), flash-frame mode up after N ms, frame seen + frozen after N ms, SDK mode back.

### Host I2C messages on 0x35 (one install run; dev.py's link on / off not counted, unchanged)
| step | before (legacy) | after |
|---|---|---|
| before the window | console note ~208 (byte writes of a ~60-char note) + 0x19 and P5_AC polls ~30 | seq read 2 |
| window -> run start | 0x1A + freeze polls ~19, seq 4, test cmd 3 (+3 verify) | arm 3 (+3 when ucGo != 0) |
| per result poll | 4 | 2 (4 B), whole result 4 once |
| end without reset | 0x0D 6, log reads 6, console note ~200 | 0 |
- Legacy counts from the code (~25-35 ms per message on NVIDIA: ~6.6-9.2 s, the ~9 s measured); new counts from `tests/test_video_flash.py::test_armed_run_host_messages` (counting fake slave).

### Sim (`video_flash_sim`, gate `vflash`, 165 checks, 56 s)
- a-noframe (no frame: why 18 at 2 803 ms, mode back, nothing erased), a-scratch (ucGo 0x04: mode up 566 ms sim, frame + freeze 85 ms later, scratch written, mode back), a-image (3 host messages, 5 sectors + manifest, reset, manifest valid).
- m-last (old valid manifest: erases 0xFD, image in header order, 0xFD; manifest pages after every image page, commit page last; bytes == `flash_manifest.build`), m-cut (cut after the erase of 0xD3: manifest invalid after the reboot, not the old one; rerun completes), m-guard (manifest listed first: refused, why 7, no erase, old manifest valid).
- The sim's IVS flag model (`Ivs`, on for the a-* cases only) sets bit 0 of P0_03 / P40_03 at the next 60 Hz frame start after its clear, so the 0x1A same-frame freeze succeeds in the sim.

### Not measured (hardware step)
- Per-phase times on unit 3: arm -> mode up (sim display set-up ~450 ms; hardware ~217 ms #26), frame -> freeze, write, reset -> first result read, dev.py record. Live-capture ladder reads on port B (#392 timeouts) during the arm.
- First install from a running image without `AwtoVfArm` goes the legacy way (its copies refuse bank 15): migration install = legacy, the next ones use the new path.

## 17. Cross-version handoff (unit 3, 67f7cd10 install, 2026-12-02 20:11; fix offline)
- Symptom on hardware: run 1 (ee548d64's copy A, 172 sectors) wrote and verified; after the reset 67f7cd10 ran but its `g_stAwtoVf` stayed zero, the run record kept magic 0x56, test cmd 0x12 changed nothing.
- Cause: the host left the EDID sector out of the install (`image_sectors` skipped it as "per-unit"). Since the dual writer it is 0x62 = bank 6 offsets 0x2000-0x2FFF: bank 6's copy of the common area 0x2000-0x27FF (42 bytes differ between the two images) + the EDIDs. Bank 6 kept OLD's common tail; `vf_main` (and other bank-6 code) calls common code there, so the flash-in-video poll misbehaved.
- Proof (`scripts/vf_handoff_sim.py`: OLD's copy-A run in fw_sim, then the mixed flash booted with NEW's map, no-init XDATA carried over): `--skip-edid` reproduces every hardware symptom (record left, `g_stAwtoVf` zero, copy B refused, run 2 why 16); with the sector sent, NEW reports the run, clears the record, refuses A, accepts B, run 2 writes bank 14 + manifest.
- Fix: the install sends every differing sector, the EDID sector with this unit's EDIDs (`unit_image`, = what `dev.py deploy` writes; the old image is compared the same way). The manifest keeps the shared image's CRCs, as `rtd_flash_image`.
- Handoff hardening: record address pinned (0xF531, compile-time check `tAwtoVfResPin`); the magic byte is the record version (0x56 v1, 0x57 v2, same 14 B); the boot reports both and clears a known-version record whose check byte fails (line BA 25), never leaves one. The host, after the reset, reads the raw record at 0xF531 too: if NEW has not reported the run, the record is the result (logged WARN).
- Sim-only effect seen, not explained: with OLD's bank-14 common copy, the sim's 1080p HDMI boot ends in NO SUPPORT (2 bytes at 0x12E, GSINIT); hardware reached ACTIVE in that state. The handoff checks do not need ACTIVE.

