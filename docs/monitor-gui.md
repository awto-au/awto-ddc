# PC monitor menu: GUI (monitor tab of the OSD editor)

Dated 2026-11-20. Design chosen by Dan: "Tree + unit strip". Code: `tools/osd_editor/monitor.py`, `unit_jobs.py`.
Launch: `python3 tools/osd_editor/run.py --monitor` (opens on the monitor tab) or toolbar "monitor". Never started by dev.py (#376).

## Registry
- `scripts/settings_table.py`: 118 rows, 15 pages (picture 4, colour 11, sixaxis 12, display 6, input 10, kvm 3, signal 11, power 10, osd 13, panel 7, debug 7, audio 5, system 3, service 6, info 10).
- 54 int / 29 enum / 29 bool / 6 action; 10 `ro`, 11 `risky`, 8 `reboot`.
- group == page name, so the tree has two levels: page > setting.

## Layout
- Top: unit strip (one button per unit) + search box.
- Quick strip: volume (VCP 0x62, live), mute (0x8D), backlight (VCP 0x10, live), input select (`scripts/kvm.py`), screensaver start / stop (VCP 0xEB).
- Left: tree page > setting (counts per page; `[risky]`, `[action]`, `[ro]` tags).
- Middle: form of the selected page, one `SettingRow` per row; selecting a setting highlights its row and shows id, VCP code, range, default, flags, note.
- Right: host time, health, action log, boot / sync log, last output.
- Sync table (`monitor.sync_rows`): parses the decoder's row (docs/sync-log-design.md "Host decoded row"), never its own arithmetic: time (host clock / `u` uptime), +delta (`sync_log.fmt_delta`), line.
  - Start rows (`-- text started --`) and `relative time reset: counter wrap` rows red, `--- boot N` grey; raw `[fw .. ms, ring ..]` in the tooltip; delta > 100 ms red.
  - Test: `test_smoke.py` `sync_rows_on_decoder_output` (ring 32-bit and 16-bit with wrap rows, `--dram`), input `sync_fixture.py` built with `sync_log.ring_rows` / `dram_log.con_lines`.
- Bottom: status line of the selected unit (see "Status line").

## Unit strip
- Source: `scripts/devices.json` (names, serial, input, `test`). Button: hotkey number, unit, last 4 of serial, input, status dot.
- Hotkeys: Ctrl+1..9 anywhere on the page, plain 1..9 when focus is not in a text field, Ctrl+Tab next unit, Ctrl+F search.
- Dot: green = probe answered, amber = a job queued or running, red = no answer or monitor not detected, grey = read-only unit (not probed).
- Probe policy per unit (`monitor.probe_policy`): `ddc` (HDMI / DVI) = `dev.py ddc get 0x62 --unit N` (read-only, EDID guard inside dev.py), per idle unit every 15 s while the tab is visible; the reply also refreshes the volume value.
  - `light` (connector `card*-DP-*`, I2C over DP AUX) = no DDC/CI at all: dot green when the sysfs scan sees the unit's EDID; Get all / quick read / sets stay on demand.
  - `dev.py ddc` / `ddc_ctl.py --bus N` no longer runs a full `ddcutil detect` (all buses incl. AUX, ~1 s): the connector comes from the DRM sysfs `ddc` link, one `ddcutil --bus N getvcp`.
  - Unit 2 went black 2026-11-20 23:00: brightness set to 0 from the GUI (15 sets); the probe was tested and did not blank the unit; cause of the POWER-key pair near 23:02 unknown.
- Auto-detect: EDID serials from `/sys/class/drm/*/edid` (kernel copy, no I2C from the GUI), rescanned every 15 s (hotplug). A unit whose serial is not seen is red and not probed or read. No known serial seen at all = no scan result, devices.json stands.
- Per-unit state in memory (values, touched-not-set values, last read, tree node, output, banner): a switch is a view swap, no read.
- "Get all" (`settings list`) runs only on the button. The live-refresh checkbox and a selected unit's view older than 60 s (or never read) run `settings changes SEQ` (#412): one 24 B block read of the firmware's change counter + row map (`_set_chg`); only the marked rows are read, then acked. No counter yet / unit rebooted / image before #412: every row once.
  - Read-only status rows (info page) are not marked: they refresh only on Get all; the status line carries the live values.
  - One change reader per unit (the GUI): the ack clears the map for every reader; `settings list` never acks.
- QSettings (`awto/osd_editor`): last unit, tree node per unit.
- Only `test=true` units are writable; other units grey out every control and `run()` refuses. Since cc529a7a only unit 3 is `test=true` (Dan 2026-11-27: tests on unit 3 only).

## Jobs
- One `QThreadPool` with one worker per unit (`unit_jobs.UnitQueues`): different units run in parallel, one unit's jobs one at a time (one bus).
- Backend stays `dev.py` / `scripts/` subprocesses with per-call limits (`LIMIT_S`); debug link on/off and EDID guard are inside dev.py. No I2C in the GUI.
- A failed or timed-out call sets a per-unit red banner and the unit's dot red.

## Job limits (awto-ddc#358, #404, #406)
- Every unit job: `gui_client.job_limit` = 1.25 x (`HOST_S` 2.2 s + fixed waits + messages x `i2cbus.msg_cost_s`). Logged in the job's started line with the arithmetic. The port request and client waits are the sum of the request's job limits + `SERVER_LIMIT_S` (queueing). A `dev.py` unit command records the same limit in its unit flock: other tools wait that long for it (docs/unit-flock.md).
- Message cost = nominal message time of the adapter + the #406 pause (`NVIDIA_YIELD_MS` 20 ms on NVIDIA, 0 elsewhere). The GUI reads the adapter from sysfs before the job runs (`i2cbus.unit_msg_cost_s`: the connector's ddc link, else the card's driver).
  - NVIDIA 25 ms: 40.2 messages/s back to back, EDID idx128 reads, unit 3 bus 11, #406 sweep 2026-12-02; 1 B writes 21.1 ms (#406 proof run). With the pause: ~45 ms per message.
  - Intel (gmbus DDC, DP AUX) 0.5 ms: 77.7 DDR bursts/s x 26 messages (Intel DP-1 AUX, 2026-11-27, below); `settings list` ~6.4 s for 12428 messages (gmbus, 2026-11-18).
  - AMD (`AMDGPU DM aux`, DP AUX) 3.8 ms: 411 DDR bursts in 32.4 s x 21 messages (unit 3 card1-DP-4 bus 18, image `f56975e2`, `synclog --dram --last 500`, 2026-12-09, #425).
  - AMD DDC (`AMDGPU DM i2c hw bus`, HDMI) 0.5 ms: ISP 0x4A 1 B register read (2 messages) 0.50 ms median at 100 kHz, unit 1 bus 17, `scripts/ddc_rate_probe.py`, 2026-12-09, #433.
  - Unknown adapter: the NVIDIA value.
- Message counts per step (one count = one I2C message; on NVIDIA every message is its own ioctl + pause): bus scan 2 per display bus (NVIDIA has no connector link) + ACK + `require_unit` EDID 2; debug link on/off 25 (`dbg_link.linked`); settings mailbox call (#412, box read as one block): get / row page 8, set 14, first call + 2; #412 image: row page = 6 rows, change poll 2, ack 12; DDR burst 21 (verified 2-message register polls, #413), synclog `--dram` + 2 bursts (header, write-index check) + 8 per note text (one modelled); health 148 (66 transfers traced 2026-12-02 12:20 + fw_probe).
- Seen 2026-12-02 12:16 on unit 3 (NVIDIA, f7fd31e0) with the old fixed limits: `settings get` of 4 rows killed at 20 s (~4.4 s per row = 104 messages x ~42 ms); `synclog` killed at 5.6 s, the ring read run directly took ~80 s (~67 DDR entries x 26 + ~60 XDATA messages). Limits now on unit 3 (5 display buses, 45 ms per message): `settings get` 4 rows 31.3 s, one-episode synclog 217.5 s, `--dram --last 64` 102 s, health 20.9 s, `settings list` (119 rows) 704 s (10.7 s on Intel).
- Settings refresh (#412), fw_sim counts 2026-12-02 (image setchg1 = branch settings-delta, `scripts/settings_delta_sim.py`), protocol messages only (+ per-job bus scan + link 25): idle poll 2 (was a full list, 12428); one changed row 21; attach (every row, ack + token) 230 (~10 s on NVIDIA). The sim polls the box once more per call than NVIDIA needs (10 ms fw waits).
- `synclog` entries: `--dram --last K` = K (default 64); `--all` / `--boot` / `--since` = `AWTO_DLOG_SLOTS` (32768); `--whole` = `AWTO_SYNC_N` (88) - 32 tail lines from XDATA; one episode = `AWTO_SYNC_WRAP` - 1 (175) - 32.
  - Measured 2026-11-27, unit 3 on Intel DP-1 AUX, image `55cbc742`, through the app: `--dram --last 200` 202 bursts in 2.6 s, job 3.9 s; `--last 1000` (968 entries) 1002 bursts in 12.9 s, job 15.1 s: 77.7 entries/s, fixed part 1.3-2.2 s.
  - `--dram` reads also get a stall guard (`gui_client.synclog_stall_s`): `dram log: K of N entries read` every `PROGRESS_N` 100 entries (`dram_log.py`); no output line for 1.25 x (2.2 s + 100 bursts) = TERM, rc 124, the last line named. The overall limit stays as the backstop.
- Expiry: the worker sends SIGTERM to the job's process group (`unit_jobs._signal_group`). dev.py turns SIGTERM into SystemExit, stops its script, and `dbg_link.linked`'s finally turns the debug link off. KILL after `TERM_GRACE_S` = `gui_client.term_grace_s` on the NVIDIA cost (ucHold read, console close, `dbg_link.off` worst case).
  - Before (#404): TERM reached dev.py only; it died without its finally (link left on for `DEFAULT_MIN` 10 min) and the script went on reading the bus unsupervised next to the following jobs.
- Script-side poll windows (`settings_cli` mailbox, `host_note` counter) add one poll's messages to the firmware window (`i2cbus.poll_limit_s`): an NVIDIA poll (~0.36 s) is longer than the 0.32-0.47 s windows.

## Log view (awto-ddc#358, Dan 2026-11-27)
- Window page "log" (toolbar, or `run.py --log`): one unit's whole DRAM log (up to `AWTO_DLOG_SLOTS` 32768 lines), not the 88-line ring view. Code `tools/osd_editor/log_view.py`.
- Columns: index (absolute DDR index), time, +delta, line. Rows = `sync_log.con_rows` over the JSON entries, as `dram_log.con_lines` (joined groups, starts with `started`, boot zero, 32-bit deltas). Time = the read join `poll_wall` (this boot, marked `~`), else the decoder's `u` uptime.
- Red rows: episode starts (and `relative time reset: counter wrap` if the decoder prints one); grey `--- boot N ---` before each boot counter. Filter box (separators stay), jump list (boots + starts), Copy (selected rows, else all shown), Save... (shown rows).
- Source: `dev.py synclog --dram --json` (SYNCJSON) through the unit's job queue, rows deduplicated by index; a new DDR log generation drops the old rows.
  - History: newest `CHUNK` 300, then older pages `--since A --count 300` down to the oldest slot, one job at a time. A decoder without `--count` (older tree): one `--last 1000` job, the view says "newest 1000 only".
  - Follow: every `FOLLOW_S` 10 s, `--since next [--count 300]`.
- Bus budget (measured 2026-11-27, unit 3, through the app): `--since` poll with a few new lines = 1.2 s job, debug link held ~0.4 s: ~4 % of the time at 10 s. A 300-entry chunk: 3.9 s at 77 entries/s + 2.2 s fixed (limit 7.6 s).
- Yields: no read while the page is hidden, while the unit flashes, has other jobs, or has a log read in flight.
- Tests: `test_log_view.py` (fake DDR log of 1601 lines: chunked history, follow, dedupe, filter / jump / save, fallback, yields, screenshot `tmp/scratch/qt/log-view.png`); `--snapshot FILE` renders a captured `synclog --dram --json` output (`log-view-real.png`).

## Confirm
- `risky` rows (11) and action rows (6) ask before Set / Run (dialog names the unit and row; notes a needed reboot).

## Search
- Substring over name, label, id and VCP code (`0x10`, `10` or decimal); non-matching rows and empty pages are hidden, page counts show `matches/total`, Enter selects the first match.

## Tests
- `tools/osd_editor/test_monitor_gui.py` (fake backend, offscreen; strip, hotkeys, tree counts, search, confirm, read-only, parallel vs serial queues, remembered unit, detect + probe, status line, screenshot).
- `tools/osd_editor/test_smoke.py` (editor tabs, monitor page get / set / quick / banner).
- `tools/osd_editor/test_control_port.py` (port: commands change model and view, save read back, failed call, parallel / serial queues, events, socket perms, raw i2c, a CLI flash followed through its unit flock, a short CLI holder, no window = error, second window refused, sized synclog limit; fake backend and `fake_flasher.py`). `tests/test_gui_client.py`: gui forms, flash progress parsing, no auto-start (no Qt).
- Run: `QT_QPA_PLATFORM=offscreen tools/osd_editor/.venv/bin/python tools/osd_editor/test_monitor_gui.py`.

## Live pass 2026-11-20 (units 1, 2, 3 read-only, locks held, GUI on Dan's desktop)
- Probe (`dev.py ddc get 0x62`): 0.55-1.2 s alone, 1.2-2.4 s with other units' calls in flight. Unit switch (view swap): 1-7 ms. Scan (sysfs EDID, UI thread): <1 ms. Max UI-thread stall over 50 s of live use: 55 ms.
- Every `dev.py ddc` call runs `ddcutil detect` over all buses: three units in parallel were no faster than in turn (1.6 / 2.4 / 3.0 s vs 2.3 s) and hit the 4.5 s detect limit (rc 124 / rc 2). Fix: ddc calls of all units are serialised in `unit_jobs.DDC_LOCK` (limit starts when the call starts); mailbox jobs (`settings list`) stay parallel per unit.
- Quick read = ONE call `dev.py ddc get 0x62 0x8D 0x10 0x60 0xEB` (ddc_ctl `get` takes several codes, one detect): 1.9-2.5 s per unit, was 5 calls, 9-12 s. A failed read now returns rc 1 (was rc 0 with an `ERROR` line).
- Get all (`settings list`) fails on all three units today (units 1, 2: "mailbox magic missing", old image; unit 3: map `AWT26110003-7bce876+-be.map` gone with its worktree). Failing call 0.9-2.0 s; three in parallel 2.0 s wall vs 2.8 s one after another. Banner names the reason line; it is not "no answer" and the dot stays green.
- Probe dot needs 2 failed probes in a row to go red (`dev.py` EDID bus lookup misses now and then, #76).
- Auto-detect: units 1, 2, 3 found by EDID serial; a fourth monitor (Philips, serial `UK52307000611`) shows as read-only "unknown".
- Values read live: volume 100 / 100 / 50, mute On on all, brightness 64 / 100 / 51, input D2 / D1 / D2 (unit 3 `devices.json` says DP, unit 2 says HDMI: the file's `input` field is not updated by the GUI), screensaver Stop on all.
- Not tested live: the real Wayland window cannot be grabbed by an agent; screenshots are offscreen renders (`tmp/scratch/qt/monitor-gui.png`). The live window run showed no stall and the offscreen grab of it matched.
- Limits (stated): probe `ddc` 5 s, quick read `ddcmany` 10 s, Get all `list` 20 s, health 13 s; expiry = TERM, banner + red dot, UI never blocks (all calls in worker threads).

## One-click rows (#275, 2026-11-20)
- Widget from the registry row (`SettingRow`, counts at f1d51dfe): bool (32) = switch (one checkable button showing off / on); enum 2..4 options (20) = segmented buttons, all options visible; enum 5+ options (8) = combo box (2 live: write on pick, 6 + Set); int (59) = slider (10 live: write on release, no Set; 49 + Set).
- A click sends exactly one write, then one read-back (`settings get NAME`, or `ddc get` for volume / mute); the row shows what the unit reports.
- Every row write reads back, Set rows included (2026-12-02); action rows do not; the control port reads back itself.
- Cancelled confirm (risky / action rows) or failed write puts the widget back to the last known value.
- Quick strip: mute = switch, input = D1 / D2 / D3 segmented (one click runs `scripts/kvm.py`), screensaver = combo + Start / Stop (3 options).
- Greyed on read-only and unknown units.

## Advanced pages, unknown units, last read
- "show advanced (debug, service)" under the tree: pages hidden by default (tree, form, search), remembered in QSettings `monitor/advanced`.
- Monitors seen by EDID and not in devices.json: strip button "unknown (ro)", grey dot, read-only, never probed; removed when unplugged.
- Strip tooltip: last successful read (any kind) as ISO time, or "not read yet".

## Control port (#276, 2026-11-20; unit flock #376, 2026-12-09)
- The window is not the bus owner: every tool talks to the unit itself under the unit flock (docs/unit-flock.md). The port drives the
  window (`./dev.py gui ...`); it is never started by dev.py: no window = an error naming `run.py --monitor`. Headless mode,
  auto-start, idle exit, takeover, tree restart, `passthrough`, port `flash` and `jobs` are gone (#376).
- Writes (set / run / save / kvm / saver / note / host-time / vcp set / i2c with write bytes) need an explicit `unit` or `serial`: no fallback to the window's selected unit, error "a write needs an explicit unit or serial". Reads keep the fallback.
- Code: `tools/osd_editor/control_port.py` (server), `scripts/gui_client.py` (client + job limit model), `scripts/unit_ops.py` (the device ops, run by `dev.py <cmd>`).
- Socket: `$XDG_RUNTIME_DIR/awto-gui.sock` (fallback `tmp/run/`), mode 0600; server checks `SO_PEERCRED` uid (other user = refused); client refuses a socket not owned by it or open to others. Env `AWTO_GUI_SOCKET` overrides the path.
- One window per socket (= per user): `flock` on `<socket>.lock` for its life, holder `pid root @head` in it; a second window keeps its banner, no port.
- Wire: one JSON object per line. Request `{"id", "method", "params"}`; reply `{"id", "ok", "result" | "error", "elapsed_ms"}`; job-based replies carry `rc` + `output`. `subscribe` turns the connection into an event stream (`select`, `status`, `job`, `sline`, `live`, `cli`, `flash`, `flash_done`).
- Threads: connection threads parse and wait; every request runs on the UI thread; device calls go through the per-unit queues (parallel across units, serial per unit, ddc calls serialised app-wide). Request limit = `SERVER_LIMIT_S` 45 s + the job limits of the request: expiry = error reply, jobs still finish.
- `ping` returns `root`, `head` (the tree the window runs) and `busy`; `dev.py gui` prints one line when the window runs another tree (its code serves the call).
- The window follows the port: a command with a unit selects it; `state` dumps what the window shows.
- Writes only for `test=true` units (the page refuses others, with the reason in the reply). Reads of other units are refused too (dev.py needs `--force` there).

### Commands (`./dev.py gui [--serial S | --unit N] [--hdmi | --dp] [--confirm] [--json] CMD ...`)
- `ping`, `list` (serial, status, pending, flashing %), `state` (unit, page, node, banner, quick widgets, every row's widget / unit value / dirty), `select [--page P] [--row NAME]`.
- `get NAME... | --all | --quick`: value + label read from the unit. `set NAME VALUE`: value or option label (`on`, `2.2`), range checked, read back, `verified`. `run NAME --confirm` (action rows). Risky / action rows need `--confirm` (replaces the dialog).
- `save [NAME...]`: `settings save`, then reads the named rows back. `kvm TARGET` (`hdmi-1`, `D2`, `dp`, `next`, `here`): kvm.py, then VCP 0x60 read back vs expected. `saver NAME | stop`. `health`, `synclog [--whole]`, `host-time`, `note TEXT`.
- Raw: `vcp get CODE...`, `vcp set CODE VALUE` (read back), `i2c ADDR [BYTES...] [--read N]` (7-bit; write, repeated start, read; `scripts/i2c_raw.py` via `dev.py i2c`, EDID-proven bus).
- `events`: print the event stream. `flash-status` (the long job the window follows), `quit`.
- Flag form, run in order, a failed step stops the rest: `--kvm T`, `--set NAME=VALUE`, `--volume N`, `--mute on`, `--brightness N`, `--saver NAME`, `--get NAME`, `--save` (verifies everything set before it), `--i2c ADDR BYTES... [--read N]`.
- Examples:
  - `./dev.py gui --serial AWT26110002 --kvm hdmi-1 --save` (view changes, input switches, setting saved, read back)
  - `./dev.py gui --serial AWT26110002 --hdmi --i2c 0x34 0x22`
  - `./dev.py gui --unit 1 get volume mute` / `set gamma 2.2` / `state --json`

### Flash and other tools on a unit (#376)
- `./dev.py flash ...` runs in dev.py (any tree, no window needed) and holds the unit flock as a `long` job; its shielded `rtd_flash_image` child inherits the fd (a dead dev.py keeps the unit held until the flash ends).
- The window follows it through the flock record + event file (docs/unit-flock.md "GUI window"): strip dot violet "FLASHING 47 %", progress panel (bar, sectors, errors, recoveries, ETA, last lines) from its `out` lines, `flash` / `flash_done` events. Closing the window never touches a flash.
- A short holder (a CLI `dev.py synclog`, any tree): dot amber with the holder in the tooltip; the window's jobs and status passes for that unit are refused ("busy: held by pid ... (command) since ..."), probes skip it.
- The window's own jobs run `dev.py` with `AWTO_LOCK_WAIT_S=0`: a unit held elsewhere fails at once naming the holder (banner), never a hidden wait.

## Live sliders (#277, 2026-11-20)
- Live rows = registry flag `live`, not `risky` / `ro`; sliders 11: brightness (label Backlight), black_level, contrast, user_red / green / blue, osd_hpos / vpos / transparency, volume, screensaver_s. Combos 3 (stored settings only): gamma, colour_temp, screensaver (one write on pick). `power_mode` and `screensaver_now` are `live` but commands: keep Set. Other rows keep Set; a live row has no Set button. Quick strip volume + backlight are the same rows.
- Coalescing, per unit + setting (`tools/osd_editor/live_writer.py`): one write in flight, one pending value (the latest). A completed write sends the latest pending value at once. A value equal to the last sent value (or the pre-drag value) is skipped. Release sends the exact released value last, then ONE read-back. Keyboard / wheel steps coalesce the same way; no release event, so `SETTLE_S` 0.5 s without a change = released (above key-repeat and wheel gaps).
- Floor between write starts = max(30 ms, 1.25 x median of the unit's last 8 write times). 30 ms: the firmware serves DDC/CI in one pass per `AWTO_SET_LOOP_MS` (20 ms), one deferred request per engine. A slow bus (DP AUX) raises the floor by itself from its measured latency.
- Esc during a drag / key run: the pre-drag value is written back (one write, none if nothing was sent), read back, the widget shows it. Row shows "sending" while a write or the read-back runs; the label shows the read-back as `unit: N`.
- Log: one line per drag, e.g. `drag 20 -> 100: 161 value changes, 55 writes sent, 70 values never sent, 0 saves, 1.77 s, median write 2.1 ms, floor 30 ms`; event `live` on the port stream.
- Backlight safety (unit 2 was blacked by `set brightness = 0` x15, 2026-11-20): the backlight slider (row `brightness`) stops at `BL_MIN` 5 % ("min 5 %"; Home / wheel too). 0 % only through the "0 %..." button, which asks "Backlight 0 % = black screen. Set?"; port `set brightness 0` needs `--confirm`, any 1..100 never does. After any backlight set below `BL_LOW` 10 % the quick strip shows "Restore previous backlight (N %)" for 10 s (`BL_RESTORE_MS`).
- Port: `./dev.py gui --unit N drag NAME FROM TO [--steps N] [--step-ms M]` = a scripted drag through the same path (summary reply); `set` is unchanged (one write). `vcp set CODE VALUE` now runs in-process too.

### Fast write path
- `scripts/unit_ops.py`: `set_frame` / `get_frame` / `parse_get_reply` (frame `51 84 03 code hi lo chk`, chk = 0x6E ^ all bytes; reply chk seeded 0x50), `DdcSession` (persistent `/dev/i2c-N` fd via `i2cbus.Bus`, EDID serial proven once at open, frames spaced >= 20 ms, 40 ms Get wait, paged rows 0xE0 select once per drag then 0xE1). The app keeps one session per unit and runs it on the unit's worker thread (`UnitQueues.submit_fn`); no `ddcutil detect`.
- `dev.py ddc set CODE VALUE` (also the workers' subprocess) uses the same session. A bus error is logged (`fast DDC/CI write failed ... falling back to ddcutil`) and then runs the old `ddc_ctl.py` path; get / list / sleep / wake stay on ddcutil.
- Measured 2026-11-20, unit 1 (NVIDIA HDMI, bus 18, HDMI DDC), backlight 0x10: old `ddc_ctl.py set` 1.24-1.28 s per write (detect); first in-process write 0.6 s (open + EDID proof); warm write 2-3 ms; Get read-back 65 ms (40 ms MCCS wait); `gui vcp set` with read-back 67-70 ms over the port. DP AUX units not measured (unit 2 is out of bounds today): the floor derives from the measured median at run time.
- Scripted drag 100 -> 20 and back, 161 value changes 10 ms apart, 6 drags: 49-56 writes each (1.8 s, floor 30 ms), 0 saves, every read-back = the released value, no NAK. Unit restored to backlight 64, read back 64.

### NVRAM (#151) during a drag
- A VCP set = `vcp_set` -> `set_put(.., apply_now 1)`: RAM store + apply; a changed stored value marks the record dirty (`set_sdk_put` / `set_nv_dirty`), an equal value stores nothing. No flash write in the handler.
- The flush gate (`fw/nvram/nv_gate.c`, constants `AWTO_NV_*` in `RL6449_Project.h`): writes when stable >= 3000 ms, DDC/CI idle >= 500 ms (every DDC/CI request restarts it) and 2000 ms since the last change; or 30000 ms after the first dirty value regardless (`AWTO_NV_FORCE_MS`, the forced branch does not wait for DDC idle). MCCS save (0x0C) only sets a commit flag (no 2 s wait).
- Consequences for a live drag: writes 30 ms apart keep DDC idle at 0, so no flush while moving. One flush ~2 s after the last change. A pause > 2 s mid-drag with the mouse held flushes once (and each later pause > 2 s again). A drag longer than 30 s from the first change is forced to flush once mid-drag. The live path never sends 0x0C; the row stays dirty until the firmware gate or the explicit Save.

## Status line (#277, 2026-11-21)
- One label at the bottom, selected unit only: `unit 3  CPU 350.8 PLL 350.8 SPI 116.9  3840x2160 60.1Hz  power On  input D2 HDMI  sound muted vol 50  bright 50  contrast 50  PWM 125 (51 %)  loop 300/s  fw <tag>`.
- Read-only. `unit_ops.status` (`scripts/unit_ops.py`, decode / format in `scripts/unit_status.py`) runs on the unit's queue (`UnitQueues.submit_fn`); port command `./dev.py gui --unit N status` = one fresh pass, same code.
- Sources, in order:
  - DDC/CI Get VCP: volume 0x62, mute 0x8D, brightness 0x10, contrast 0x12, power 0xD6, input 0x60.
  - Info rows by the paged read: its only Set frame is the RAM-only row selector 0xE0 (no setting changes; same path as the live sliders).
    - `info_hres / vres / vfreq / loop`.
    - `info_cpu / pll / spi` (0.1 MHz; PLL / SPI 0 on the crystal clock; `AwtoClkMhz10` in `fw/osd/console.c`, same formula as the console title), `info_pwm` (PWM4 duty `0xFF50`, backlight % = (255 - duty) / 255, inverse), `info_tag_hi / lo` (first 6 hex digits of the commit in the build tag, 12 bit each; `scripts/msg_tokenise.py` `tag_hex12`) (awto-ddc#279).
  - Debug slave 0x35, only when it ALREADY answers (no DDC <-> debug swap: that is a Set of a unit mode): diag block (stage, loop rate 0x2A), exact timing when the flashed image's map exists; clocks and PWM from the registers as fallback for firmware without the rows.
  - Firmware tag: the rows' hash; the flash record (`flash_registry.current`) is shown instead when it contains that hash, and is the only source on firmware without the rows.
- A missing source shows `n/a` and its reason in brackets (`dbg_err` / `ddc_err`); a stale value is never kept for a failed source. Debug-link readings win over the info rows for timing and loop; the info rows win for clocks and PWM.
- Pace: timer `STATUS_S` 2 s, single shot, re-armed after each tick; no pass while the unit flashes ("status reads paused"), has a queued / running job, a slider drag is active, a pass is already in flight, or it is a DP AUX (`light`) / read-only / undetected unit. Pass = 6 Gets + 10 paged reads (each a selector Set + Get).
- Measured 2026-11-21, unit 3 (`lk2` image, HDMI DDC): pass 0.69 s (5 passes via the port, 691-1045 ms). A slider drag that starts while a pass runs waits at most that long for its first write.
- Unit 3's 0x35 did not answer in that run (`dbg_link.py state`: 0x35 NAK, 0x37 ACK: DDC/CI owns the bus by default, #79), so CPU / PLL / SPI / PWM showed `n/a` until the firmware rows of awto-ddc#279 (image with `info_cpu`..`info_tag_lo` flashed).
- Tests: `test_monitor_gui.py` `status_line` / `status_clocks` (selected unit only, no write, paused while flashing / dragging, one at a time, failed source named), `tests/test_unit_ops_ddc.py` (Get frames + selector only, debug part over a fake 0x35, no link).

## Not done
- Search flattens by hiding tree items, not a separate result list.
- Get all needs an image with the mailbox and its `.map` (units 1, 2, 3 have neither today): flashing is out of scope here.
- Closing the window waits for running calls (at most their limit).
