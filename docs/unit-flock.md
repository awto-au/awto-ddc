# Unit flock: one holder per monitor unit (#376 option c1, Dan 2026-12-08)

Code: `scripts/unit_flock.py`. Replaces the GUI app as bus owner (#276 closed), `scripts/unit_lock.py` (O_EXCL, pid-based) and the
per-bus 0x35 session lock of #417 (`dbg_link.session` is now the unit flock).

## Lock
- `flock` on `<main checkout>/tmp/locks/<serial>.flock` (one dir for every worktree; `AWTO_LOCK_DIR` overrides it, the tests use a per-run dir).
- Released by the kernel when the last fd closes: a `kill -9` frees it. Never `LOCK_UN`: a child that inherited the fd keeps the unit.
- Holder record in the file: `pid src tool cmd tree since since_s limit_s long`. `unit_flock.py status` lists holders.
- Takers:
  - `dev.py`: every unit command (`_unit()` -> `_lock_unit`), held until the process ends. Not: `build`, `flash-record show/list/adopt`, `synclog --follow` (each poll is its own `dev.py synclog`).
  - Scripts run on their own: `unit_health`, `fw_probe`, `rtd_flash_image` (long), `bl_sweep` (long), `port_watch` (long), `kvm.py` (every selected unit, serial order), `host_time` (never waits), `dbg_link.session` / `linked` (key = the unit on that bus: `note_bus`, else its EDID serial, else `bus<N>`).
  - The GUI window: each job is a `dev.py` subprocess (takes it itself); its in-process live writes and status passes take it on the unit's worker thread.
- Re-entry: same process (per-serial RLock; another thread waits its turn); children via env `AWTO_UNIT_FLOCK` (`serial:pid:fd:buses`) with the inherited fd (`pass_fds()`), else a live ancestor that is the recorded holder. `dev.py _py` passes the fd: a shielded flash child keeps the unit when dev.py dies.
- Several units in one holder: `hold_many` (sorted by serial, no deadlock).

## Waiting
- Busy unit: one line names the holder (pid, command, since, age, tree) on stderr and in `tmp/logs/unit_flock.log`.
- `long` holder (`dev.py` `LONG_CMDS`: flash, deploy, edid, recover, video-flash, bl-sweep, power-cycle; and the long scripts above): refused at once.
- Other holders: wait up to the holder's own `limit_s` = its modelled job limit (`gui_client.job_limit`, the GUI's job model) from `since`; a holder without one: `DEFAULT_WAIT_S` 21 s (dev.py health on NVIDIA). Expiry: `Busy` (SystemExit), nothing done.
- `AWTO_LOCK_WAIT_S` caps the wait; 0 = refuse at once (the GUI's workers, `unit_log.py follow` polls).

## Event file
- `tmp/locks/<serial>.events`, append-only, one decoded line per action: `<ISO ms> <src> pid <pid> <kind> <tool>: <text>`.
- Kinds: `start` / `end rc N after S s` (holders that are not `quiet`), `wait`, `log` (every `dev.py log()` line while it holds the unit), `out` (the flash tool's output lines, `_py(shield=True)`).
- `quiet` holders write none: the GUI's status passes and live writes, `host_time`, `dbg_link.session`.
- Rotated to `.events.1` past 1 MiB. `unit_flock.py tail SERIAL`.

## GUI window
- Every `FLASH_POLL_S` (1 s) per unit: holder refresh + new event lines (its own `src` = `gui<pid>` skipped).
- Another tool's holder: dot amber + tooltip names it; the window's jobs, status passes and probes are refused / skipped. A `long` holder: dot violet, progress panel fed from its `out` lines, `flash` / `flash_done` events; gone without an `end` line = rc 255.
- Event lines (not `out`) go to the actions log as `unit N [cli pid P tool] kind: text` and to port subscribers as `cli` events.
- The window is never started by dev.py; `dev.py gui` talks to a running window only (`python3 tools/osd_editor/run.py --monitor`).

## Tests
- `tests/test_unit_flock.py`: exclusion, kill -9, inherited fd after the parent dies, long refusal, wait bounded by the holder's limit, env cap, threads, sorted multi-unit, bus note, event lines.
- `tools/osd_editor/test_control_port.py` `cli_flash_followed`, `cli_short_holder` (fake CLI flasher `fake_flasher.py`).
- `tests/test_dev_hw_args.py`: a dev.py unit command runs direct, start / end lines; `tests/test_host_time.py`: the 0x35 session = the flock.
