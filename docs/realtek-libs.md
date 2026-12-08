# Realtek libraries (FunctionLib, AdvancedLib)

Status 2026-11-06. Issues: #11 (toolchain, audit), #30 (library signature DB).

## What they are

| Library | Form in our SDK copy | Size | Contents | Used |
|---|---|---|---|---|
| FunctionLib `Kernel/Scaler/RL6449_Series_Scaler/Lib/Output/RL6449_FunctionLib.LIB` | Keil OMF `.LIB` + 150 C sources | 438 KB | register/data-port access, burst + multi-byte R/W, flash R/W (settings), 32-bit mul/div, timer polling, OSD engine, colour (gamma, dither, CSC, contrast, brightness), parts of DP / memory / auto / OD / TCON | yes: 78 of 289 modules |
| AdvancedLib `.../Lib/Code/RL6449_AdvancedLib.LIB` | Keil `.LIB` only, no source | 16 KB | advanced motion-blur reduction (RtkAdvMbr: `ScalerMbrRtkAdvMbrAdjust`, ...), advanced TCON (`ScalerTconAdjustByIndex`, ...) | no (features off) |

- SDK copy: `/mnt/2tb/git_mirror/Kingdomwhisky/RTD-Scaler-TEST`.
- C sources: `RL6449_Series_Scaler/Lib/Code/**`, `ScalerCommonFunction/Lib/Code/**`.
- Linked modules (last build): OSD 40+, colour/gamma/dither, data-port access, burst write, flash R/W, `ScalerComputeDwordMulDiv`, M-domain DB helpers. List: `tmp/logs/fw_build.log` line `lib: N/M modules selected`.

## How we build them

- SDCC cannot link Keil OMF. `scripts/fw_build.py` compiles `RL6449_Series_Lib.Uv2` sources with SDCC, then links only referenced modules (linker-style pull).
- So lib code = Realtek C + SDCC codegen, not Realtek's Keil binary.
- Cost: SDCC passes params/locals via xdata (22,810 param DPTR loads in the image); Keil uses registers + link-time packing. Image: 13 banks (SDCC) vs 7 (Realtek Keil build), #11.
- Hot paths (every main-loop pass or ISR): data-port access, burst write, mul/div, timer polling.
- Scaler register access itself is a macro, not a lib call: `ScalerSetByte(a, v)` = `*(volatile xdata *)a = v` (registers are XDATA-mapped at `page << 8 | reg`).

## Options

| Option | Gives | Effort | Risk | Decision (2026-11-06) |
|---|---|---|---|---|
| Size/speed audit vs vendor | per-function ours vs Realtek Keil size, hotness ranking | hours | none (read-only) | chosen |
| Hand-written asm, top 5-10 functions | smaller/faster hot paths, register params | days; equivalence test each | medium: exact C semantics, big-endian, banking, ISR copies | chosen |
| Wait for SDCC register-call fork (#11) | register params for all code incl. libs | weeks (awto-sdcc) | medium-high | not the only path; fork continues |
| Use AdvancedLib (MBR, adv. TCON) | backlight-strobe motion-blur reduction | weeks: OMF conversion or reversing | high: no source, Keil-convention calls, Realtek binary | not chosen |

### Not chosen, detail

- **SDCC register-call fork only**
  - Fork = first args in CPU registers like Keil (upstream RFE #934/#79: no work).
  - Fixes every function, not just libs; must be proven on all code before trust.
  - Hand asm keeps SDCC's call convention at call sites, so it survives the fork; drop any hand function the fork beats.
- **AdvancedLib**
  - 16 KB Keil object only: needs OMF -> SDCC-linker conversion (relocation, Keil register-param calls both ways) or reversing.
  - Feature: MBR backlight strobing at 60 Hz: less blur, less brightness, possible flicker. Gaming value; not needed for a desktop monitor.
  - Panel TCON tuning needs confirmed panel data (panel ID open, #3).
  - Revisit after 4K60 (#26) works, only if MBR becomes a product goal.

## Work in flight

1. Audit done 2026-11-06 (`scripts/lib_audit.py` -> `tmp/lib_audit.tsv`, #11 comment): 93 linked lib fns, 14,087 B; where Keil size known, SDCC 13,536 B vs Keil 7,547 B (1.79x). Close on big register sequences (1.1-1.25x), 1.4-3x on small fns (xdata params).
2. Hand asm done, branch `worktree-agent-a2e2a42cc8a983a00` (not merged): `fw/asmlib/*.asm` replaces 6 lib modules (MulDiv/PowDiv, data-port byte/bit/word, ScalerRead/Write), SDCC ABI unchanged; 2,539 B -> 1,230 B; e.g. PowDiv 74,879 -> 5,438 cycles. Tests: `scripts/asmlib_test.py` (asm vs C reference vs Realtek C). `AWTO_NO_ASMLIB=1` = baseline. Register access order not simulator-checked. Next: flash on unit 3, then merge.
3. Vendor match (#30), done 2026-11-06 (commit 622f97e):
    - Tools: `scripts/omf51_lib.py` (Keil extended OMF-51 parser); `scripts/rtk_libsig.py build|match|srccheck|list` (masked signatures per library version in `~/vendors/realtek/analysis/libsigs/`).
    - Verdict: vendor JXC image uses the **same FunctionLib build** as our SDK copy. Of 370 lib functions: 111 EXACT (110 vendor addresses), 2 NEAR (95.8%), 48 too short to judge, 209 ABSENT (163 not linked by the vendor; AdvancedLib MBR/TCON not present).
    - Line-by-line review (#31, `re/lib-review/README.md`): of the 'variants', only `ScalerColorRGBOutputGammaAdjust` (gamma-on test reads GAMMA_CTRL_SETA bit 6 in the vendor vs RGB_GAMMA_CTRL_M1 bit 0 in the .LIB) and the DCR local-dimming THD read are real source-revision differences; the rest were matcher artefacts (now class SIBLING). No sign of a patched library.
    - Sources vs `.LIB`: 160 `.LIB` functions lack source in the two Lib trees (169 was a regex bug); 145 of those have source in `Kernel/Scaler/ScalerFunction`. Only 15 have no source anywhere: 11 `ScalerMbr*`, 3 advanced-TCON helpers, 1 stub; vendor uses none; all behind MBR options that are off.
    - 110 vendor function names -> `~/vendors/realtek/analysis/lib_match_names_bank0..6.tsv` (status `[lib]`), fed to the Ghidra naming pass.
4. Other monitors' images vs our FunctionLib signatures (`rtk_libsig.py match`, 2026-11-06, outputs `~/vendors/realtek/analysis/libmatch_other/`, #30 comments). FunctionLib functions, of 355 scored:

    | Image (scaler) | EXACT | Verdict |
    |---|---|---|
    | our JXC vendor image (RTD2795T) | 111 | reference |
    | Lenovo T32p-30 L1.2 / L1.3, T34w-30 L1.6 (RTD2795QT) | 108 | same chip family + same lib build: the only confirmed RL6449 siblings |
    | LG RTD2595LT (UK670, UL850, UN850, BN85U, BN88U, BL85U, BK67U, UP850, 32UN880) | 121-125 | same SDK generation (shared OSD / colour / mul-div code), chip not shown to be RL6449 |
    | LG 27QN880 (RTD2583UT), 32QP880N (RTD2785T) | 113, 111 | same as above |
    | LG 43UN700 (RTD2797) | 71 | older / partial match |
    | LG 43UD79 (RTD2797, 2018), Dell G3223D, HP E27k G5 | 0-10 | different library |

    - Unknown: which of the LG parts share RL6449 chip code. Needs the chip-specific score (RL6449_Series_* modules apart from common lib), not run (#30 coordinator note 2026-11-06).
5. More versions: firmware-package hunt and RTDCustomerTool version hunt feed the signature DB; finds indexed in `~/vendors/realtek/analysis/found_images.tsv`, `found_symbols.tsv`, `found_hostapps.tsv`.

## Open questions (Dan)

- Is MBR (motion-blur reduction) ever a product goal? Yes -> AdvancedLib moves up.
- After the SDCC fork lands: keep hand asm that is still smaller/faster, or remove it for one source of truth?
