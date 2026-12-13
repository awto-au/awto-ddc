# awto-ddc

Global rules apply (`~/.claude/CLAUDE.md`). Repo specifics:

- Taking over: open issues + `docs/history.md` (its last section is the former handover, frozen 2026-11-16, Dan). Hardware tests on the `test` unit in `scripts/devices.json` only (unit 3, top monitor, since 2026-11-13); debug link off before any flash.
- **Flash over video every time (Dan, 2026-12-12/13).** I2C `dev.py flash` only when required (it refuses without `--reason video-refused|video-failed|rescue|dan-asked`): video-flash refuses the image, a video run and its retry failed, rescue (no picture), or Dan asks. A big diff or convenience is not a reason. State which one and quote the log line.
- Writes to a monitor's flash/ISP are never default; `--allow-write` style flags stay opt-in.
  - Dump twice and compare only before the FIRST write over vendor firmware; keep that one original per unit in `~/vendors/realtek/analysis/dumps/`.
  - Reflashing our own builds: `rtd_flash_image.py ... --write --no-backup`. Never keep dumps of our own builds (Dan, 2026-11-05).
- Vendor binaries, flash dumps and the Ghidra project (firmware bytes) stay in `~/vendors/realtek/`; this repo holds our own tools, measurements, notes and names TSVs.
- **Exception (Dan, 2026-11-04):** full JSON extracted from Realtek's tool data (register databases etc.) may be committed under `re/regdb/`.
- **Exception (Dan, 2026-11-06):** RE review docs quoting Realtek lib / vendor disassembly may be committed under `re/lib-review/`.
- Repo root in scripts: `$AWTO_DDC_REPO` → file-relative. Logs: `./tmp/logs/`.
- Findings and open questions: GitHub issues (this repo; tracking issue #1), not chat.
- **Only Dan closes issues (Dan, 2026-11-12):** agents never `gh issue close`; when done, comment `🤖 Ready to close:` + the evidence and add label `ready-to-close`. Review of past agent closes: awto-ddc#170.
- Reversing conventions (confidence tags): awto-dan `docs/embedded/reversing/README.md`.
- DW8051 / SDCC coding rules (flags, banking, ISRs, stack, types, speed, C23 use): awto-dan `docs/embedded/dw8051-rules.md`; rules without a gate: #361.
- **Firmware = build on the Realtek RL6449 SDK (Dan, 2026-11-04):** we write board/panel/project/OSD/DDC layers;
  Realtek Kernel source and the FunctionLib *sources* are compiled with SDCC (Keil `.LIB`s can't be linked; AdvancedLib unused) (awto-sdcc#36). Compiler/Keil issues and docs live in awto-au/awto-sdcc. Board facts come from the old firmware (RE)
  and RTDCustomerTool data. The repo is public (Dan, 2026-11-13).
  - Host-side tools (`scripts/`) stay clean-room: from hardware facts (regdb + measurements), cite the fact.
  - GPL projects (ORTD2662 etc.) are understood, not pasted.
- **No magic numbers in our code (Dan, 2026-11-12):** register addresses and bits by their regdb name (`re/regdb/RTD2795T-CG.tsv.gz` → generated header), colours / palette indices / timings by named constants. A raw `0x3Axx` in a `Scaler*` call is a defect; a lint gate enforces it (awto-ddc#161). Realtek SDK files stay as they are.
