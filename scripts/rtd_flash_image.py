#!/usr/bin/env python3
"""Write a multi-bank firmware image to a Realtek RTD scaler's SPI flash in ONE ISP session.

usage: rtd_flash_image.py <bus> <image.bin> --serial AWT2611000N [--write] [--no-backup] [--full] [--verify crc|readback]
                          [--write-mode byte|burst] [--burst-chunk N]
                          [--manifest PATH] [--tag TAG] [--backup-dir DIR] [--reprotect V|none] [--identity HOW]
  default = DRY RUN: enter ISP, JEDEC check, read the whole 1 MiB flash once (backup) and the image region again, require identical reads,
            save the backup + flash-state manifest, list the 4 KiB sectors inside the image length that differ. Nothing written.
  --write : then erase + program + verify each differing sector (rtd_flash_sector.py routines), stop at the
            first verify failure (flash left unprotected, no reprotect of a bad image), else re-protect.
  --no-backup (own builds, no dump): INCREMENTAL by the per-unit manifest <main checkout>/tmp/fw/<serial>-flash-state.json (scripts/flash_state.py):
            only sectors whose CRC differs from the valid device manifest are written (no manifest: hardware CRC diff of every sector).
            --truth-check: also CRC every unchanged sector against the image (off by default, Dan 2026-12-02).
            No manifest = write every image sector (then the manifest is created).
  --full  : ignore the manifest, write every image sector.
  --verify: crc (default) = on-chip CRC8 per sector, auto-falls back to readback if the engine fails its
            calibration (docs/flash-crc.md; once per unit, recorded as crc_cal in the flash-state file; later flashes: one read of
            sector 0 against its hardware CRC = read gate + engine check); readback = compare all 4 KiB back (old behaviour).
  --write-mode: burst (default) = one I2C write of --burst-chunk bytes per page to the 0x70 FIFO; byte = 1 data byte per
            I2C message (#12). A burst error redoes that sector in byte mode. byte on a DP AUX bus is switched to burst
            (~90 s per sector in byte mode there, #177).
  --bus-kind ddc|dp-aux|auto: auto = i2cbus.bus_kind (adapter name / connector link); NVIDIA needs it from devices.json.
  --max-min M: time budget, checked BEFORE the first erase: the run projected at the burst page bound (DRY_PAGE_BOUND_S); near the
            budget or in byte mode a dry page program (256 x 0xFF, flash unchanged) is timed instead; over budget -> byte is retried
            as burst, else refuse (rc 8, nothing erased).
            Once writing has started the run never stops for time: a stop would leave a mixed image (#177).
Exit: never sends the scaler reset while the image region is mixed (erased / part-written in this or an earlier
  session, manifest source write-in-progress|write-failed): the MCU stays halted in ISP and a rerun continues.
  Last line: `UNIT STATE: ...`.
  --serial: must equal the EDID serial on <bus> (i2cbus.require_unit, checked here before ISP is entered, #50.28).
  --identity HOW: only when the EDID is silent (unit held in the safe window): how the caller proved the bus; logged.
  Revert: rerun with the backup (1 MiB) as <image.bin>: only sectors that differ are rewritten.
  Image sectors beyond its length are never touched (bank 15 = NVRAM / manifest / spare; bank 14 is code only once the image reaches it, #44).
Single session = the MCU stays halted throughout, so a half-written image never runs.
Backups: ~/vendors/realtek/analysis/dumps/ (flash contents = vendor binary store, repo CLAUDE.md).
Log: ./tmp/logs/rtd_flash_image.log
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import chip_mem as CM
import isostamp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard
import flash_erase_plan as EP
import flash_manifest as FM
import flash_screen as FSCR
import flash_state as S
import i2cbus
import rtd_flash_sector as F
import rtd_proto
import unit_flock
from rtd_flash_sector import (
    ENGINE_OPS,
    JEDEC_OK,
    PAGE,
    SECTOR,
    SR_PROT,
    T_ERASE_LIMIT,
    T_READ,
    Rtd,
)

FLASH = 1 << 20
DUMPS = Path.home() / "vendors/realtek/analysis/dumps"


def unit_log(serial: str, s: str) -> None:
    """ISP enter/exit into the per-monitor log Dan watches (dev.py writes the rest there); a write error never stops ISP (#82)"""
    try:
        with (F.repo_root() / f"tmp/logs/unit-{serial}.log").open("a") as f:
            f.write(f"{isostamp.now()} [rtd_flash_image] {s}\n")
    except OSError as e:
        log(f"WARN: unit log not written ({e!r}): {s}")


def log(s):
    F.log(s)


SECTOR_TRIES = 5            # failures cluster (i915 stays bit-bang after a GMBUS timeout); 3 aborted once (#12)
BLANK = b"\xff" * SECTOR
BLANK_CRC = S.crc8(BLANK)
BLANK_CHECK = False                 # set by --blank-check


PH: dict[str, float] = {}                           # seconds per phase, for the SUMMARY split


@dataclass
class RunState:
    """What the flash holds, for the exit decision (reset or stay halted in ISP, #177)."""
    mixed_at_start: bool = False                    # manifest: an earlier session stopped part-way
    touched: bool = False                           # this session erased a sector of the image region
    complete: bool = False                          # every changed sector written + verified (+ final CRC)
    written: int = 0                                # sectors written + verified this session
    total: int = 0                                  # sectors this session set out to write
    source: str = ""                                # where the diff came from (summary)
    manifest: str = "not written"                   # device manifest outcome (summary)
    manifest_cur: bytes | None = None               # manifest sector as read at the start
    skipped: int = 0                                # image sectors that already match (shown on the warning screen)
    image: int = 0                                  # sectors in the image
    blocks: int = 0                                 # 64 KiB block erases planned (#393)
    erased: int = 0                                 # erase operations (retries and redone sectors count again)
    screen_s: float = 0.0                           # projected warning screen time (flash_screen.simulate), 0 when not shown

    @property
    def mixed(self) -> bool:
        return (self.touched or self.mixed_at_start) and not self.complete


RUN = RunState()


@contextmanager
def phase(name: str):
    t = time.monotonic()
    try:
        yield
    finally:
        PH[name] = PH.get(name, 0.0) + time.monotonic() - t


class _QuietStream:
    """stdout/stderr after a stop request: the parent (dev.py / agent shell) may be gone; a broken pipe must not abort a flash."""

    def __init__(self, s):
        self.s = s

    def write(self, t):
        try:
            return self.s.write(t)
        except (OSError, ValueError):
            return len(t)

    def flush(self):
        try:
            self.s.flush()
        except (OSError, ValueError):
            pass


class StopGuard:
    """SIGINT/SIGTERM/SIGHUP during a write never stop mid-sector (unit 3, 2026-11-07T19:42: killed after the erase-all, dead).
    Per-sector: stop at the next sector boundary. Erase-all: erased sectors only boot once written, so finish the run.
    The 3rd signal forces an exit (KeyboardInterrupt). SIGKILL cannot be caught: never send it to a flash."""
    SIGS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def __init__(self):
        self.count, self.old = 0, {}

    @property
    def stop(self) -> bool:
        return self.count > 0

    def _on(self, signum, _frame):
        self.count += 1
        if not isinstance(sys.stdout, _QuietStream):
            sys.stdout, sys.stderr = _QuietStream(sys.stdout), _QuietStream(sys.stderr)
        if self.count >= 3:
            log(f"{signal.Signals(signum).name} x{self.count}: forced exit, flash state unknown (manifest marks it)")
            raise KeyboardInterrupt
        log(f"{signal.Signals(signum).name}: stop requested ({self.count}/3); finishing the current sector / erased set first")

    def __enter__(self):
        for s in self.SIGS:
            self.old[s] = signal.signal(s, self._on)
        return self

    def __exit__(self, *_):
        for s, h in self.old.items():
            signal.signal(s, h)


IO_ERRORS = (RuntimeError, TimeoutError, OSError)   # TimeoutError: engine/CRC/WIP poll limits; OSError: ENXIO when i915 drops to bit-bang


def _nudge_safe(nudge) -> None:
    try:
        nudge()
    except OSError as e:
        log(f"GMBUS nudge failed: {e}")


# #167: a NAK mid-burst can leave the SPI engine busy (reg 0x60 go bit stuck); retries on the same ISP session then fail.
ENGINE_GO = 0x01                                     # reg 0x60 bit0: command go / busy
ISP_EN = 0x80                                        # reg 0x6F bit7: ISP enable (MCU halted)
RESET_ISP_LIMIT_S = 5.0                              # ISP answering again after the 0xEE reset: no datasheet figure; the
                                                     # 5 s monitor-return bound; expiry raises (flash stays failed)
RESET_POLL_S = 0.02
RECOVERIES = {"clear": 0, "reset": 0}


def _engine_idle(isp) -> bool:
    try:
        return not isp.read(0x60) & ENGINE_GO
    except OSError:
        return False


def recover_isp(isp, why: str, force_reset: bool = False) -> None:
    """Stuck SPI engine: clear the go bit (MCU stays halted); still busy -> scaler reset, ISP re-entry, JEDEC, WP release."""
    engine_unsure(isp)
    if not force_reset:
        try:
            isp.write(0x60, 0x00)
        except OSError:
            pass
        if _engine_idle(isp):
            RECOVERIES["clear"] += 1
            log(f"recover ({why}): reg 0x60 cleared, SPI engine idle"); return
    t0 = time.monotonic()
    try:
        isp.write(0xEE, 0x02)
    except OSError:
        pass                                         # the reset can cut its own ACK
    while True:
        try:
            isp.write(0x6F, ISP_EN)
            if isp.read(0x6F) & ISP_EN and _engine_idle(isp):
                break
        except OSError:
            pass
        if time.monotonic() - t0 > RESET_ISP_LIMIT_S:
            raise TimeoutError(f"recover ({why}): ISP not back {RESET_ISP_LIMIT_S} s after the scaler reset")
        time.sleep(RESET_POLL_S)
    jid = isp.common(T_READ, 0x9F, nr=3).to_bytes(3, "big")
    if jid != JEDEC_OK:
        raise RuntimeError(f"recover ({why}): JEDEC {jid.hex()} != {JEDEC_OK.hex()} after the ISP re-entry")
    sr = isp.status()
    if sr & SR_PROT:
        isp.release_wp(); isp.unprotect(sr)
    RECOVERIES["reset"] += 1
    log(f"recover ({why}): scaler reset + ISP re-entry in {time.monotonic() - t0:.2f} s, JEDEC ok, status 0x{isp.status():02x}")


def _recover_if_stuck(isp, why: str) -> None:
    forced = INJECT.take_reset()
    if forced or not _engine_idle(isp):
        recover_isp(isp, why, force_reset=forced)


class _Inject:
    """Test hook (#167): $AWTO_FLASH_INJECT = JSON file {"sector": "0x20000", "fail": N, "reset": M}. The first N programs of
    that sector raise like a burst NAK; the next M recoveries take the reset path. Counts are spent in the file (survive a rerun)."""
    def __init__(self):
        self.path = Path(os.environ["AWTO_FLASH_INJECT"]) if os.environ.get("AWTO_FLASH_INJECT") else None

    def _spend(self, key: str, sector: int | None = None) -> bool:
        if not self.path or not self.path.is_file():
            return False
        import json
        d = json.loads(self.path.read_text())
        if d.get(key, 0) <= 0 or (sector is not None and int(d["sector"], 0) != sector):
            return False
        d[key] -= 1
        self.path.write_text(json.dumps(d))
        log(f"INJECT {key} (left {d[key]})")
        return True

    def take_fail(self, sector: int) -> bool:
        return self._spend("fail", sector)

    def take_reset(self) -> bool:
        return self._spend("reset")


INJECT = _Inject()


def write_sector(isp, addr, new, crc_ok=False, nudge=lambda: None):
    """erase+program+verify; on mismatch re-read once (read-path glitch), else redo, up to SECTOR_TRIES.
    Timeout/OSError (bus dropped to bit-bang) nudge GMBUS first, then retry like a verify failure (#50.1)."""
    for n in range(1, SECTOR_TRIES + 1):
        try:
            return _write_sector(isp, addr, new, crc_ok)
        except IO_ERRORS as e:
            PH["retries"] = PH.get("retries", 0) + 1
            engine_unsure(isp)
            if not isinstance(e, RuntimeError):
                _nudge_safe(nudge)
            _recover_if_stuck(isp, f"0x{addr:06x} try {n}")
            try:
                with phase("verify"):
                    same = isp.read_flash(addr, SECTOR) == new
            except IO_ERRORS as e2:
                log(f"0x{addr:06x}: re-read failed: {e2!r}")
                same = False
            if same:
                log(f"0x{addr:06x}: {e!r}; re-read matches (read glitch), accepted"); return
            log(f"0x{addr:06x}: {e!r}; try {n}/{SECTOR_TRIES}")
            if n == SECTOR_TRIES:
                raise


def erase_with_retry(isp, addr, nudge=lambda: None):
    """One erase, SECTOR_TRIES attempts; nudge GMBUS between tries (#50.1/#50.4). Erase is idempotent."""
    for n in range(1, SECTOR_TRIES + 1):
        try:
            return erase_sector(isp, addr)
        except IO_ERRORS as e:
            PH["retries"] = PH.get("retries", 0) + 1
            log(f"0x{addr:06x}: erase {e!r}; try {n}/{SECTOR_TRIES}")
            engine_unsure(isp)
            if n == SECTOR_TRIES:
                raise
            _nudge_safe(nudge)


BLOCK_BLANK_CRC = S.crc8(b"\xff" * EP.BLOCK)


def erase_block(isp, addr):
    """64 KiB erase of an EP.plan_blocks block: WREN + WEL check, D8, engine wait, WIP poll kept (tBE up to 2 s), then a CRC
    blank check of the whole block (a short block erase must not reach the program step)."""
    from rtd_flash_sector import T_BLOCK_LIMIT
    RUN.erased += EP.PER
    engine_setup(isp)
    isp.write_enable()
    isp.erase_block(addr)
    isp.wait_wip(f"block erase 0x{addr:06x}", T_BLOCK_LIMIT)
    if isp.flash_crc(addr, EP.BLOCK) != BLOCK_BLANK_CRC:
        raise RuntimeError(f"block 0x{addr:06x} not blank after erase")


def erase_block_with_retry(isp, addr, nudge=lambda: None):
    """Block erase is idempotent: SECTOR_TRIES attempts like erase_with_retry; after the last, raise (the run stops, the
    unknown sectors stay unknown in the manifest and the rerun uses sector erases only, #393)."""
    for n in range(1, SECTOR_TRIES + 1):
        try:
            return erase_block(isp, addr)
        except IO_ERRORS as e:
            PH["retries"] = PH.get("retries", 0) + 1
            log(f"0x{addr:06x}: block erase {e!r}; try {n}/{SECTOR_TRIES}")
            engine_unsure(isp)
            if n == SECTOR_TRIES:
                raise
            _nudge_safe(nudge)


def erase_sector(isp, addr, wip: bool = False):
    """Engine ops once per session; the engine busy wait inside erase_sector covers tSE, and the sector's CRC verify (or the
    retry path's blank check, wip=True) catches a short erase. Every logged post-erase WIP poll was clear on the first read (#380)."""
    RUN.erased += 1
    engine_setup(isp)
    isp.write_enable()
    isp.erase_sector(addr)
    if wip:
        isp.wait_wip(f"erase 0x{addr:06x}", T_ERASE_LIMIT)


def engine_setup(isp) -> None:
    """ENGINE_OPS once per ISP session (isp.engine_setup); fakes without it get them every call as before."""
    if hasattr(isp, "engine_setup"):
        isp.engine_setup()
    else:
        for ops in ENGINE_OPS:
            isp.write(*ops)


def engine_unsure(isp) -> None:
    """After an I/O error or an ISP re-entry: write the engine ops again before the next erase."""
    isp._engine_ok = False


def program_verify(isp, addr, new, crc_ok):
    """Program an erased sector and verify it; RuntimeError on mismatch."""
    with phase("program"):
        if INJECT.take_fail(addr):
            isp._byte_sector = addr                  # as a real burst failure: the redo runs in byte mode
            raise RuntimeError(f"page 0x{addr:06x} burst failed at +0x00: injected (#167 test)")
        isp.program_setup()
        for off in range(0, SECTOR, PAGE):
            pg = new[off:off + PAGE]
            if pg != b"\xff" * PAGE:
                isp.program_page(addr + off, pg)
        if hasattr(isp, "finish_pages"):
            isp.finish_pages()
    _verify(isp, addr, new, crc_ok)


def _write_sector(isp, addr, new, crc_ok):
    """Retry path: erase + blank check + program + verify one sector."""
    with phase("erase"):
        erase_sector(isp, addr, wip=True)
    # blank check only with --blank-check (Dan 2026-12-02: off by default; the whole-sector CRC after the program, readback on a
    # mismatch, catches a short erase). CRC when validated (~10 ms) else readback (~0.4 s).
    if BLANK_CHECK:
        with phase("blank"):
            not_blank = (isp.flash_crc(addr, SECTOR) != BLANK_CRC) if crc_ok else (isp.read_flash(addr, SECTOR) != b"\xff" * SECTOR)
        if not_blank:
            raise RuntimeError(f"sector 0x{addr:06x} not blank after erase")
    program_verify(isp, addr, new, crc_ok)


def _verify(isp, addr, new, crc_ok):
    with phase("verify"):
        if crc_ok and isp.flash_crc(addr, SECTOR) == S.crc8(new):
            return                                       # CRC8 miss chance 1/256 per corrupted sector (docs/flash-crc.md)
        back = isp.read_flash(addr, SECTOR)              # CRC mismatch (or crc off): readback names the bad bytes
    if back != new:
        bad = [i for i in range(SECTOR) if back[i] != new[i]]
        detail = " ".join(f"+{i:03x}:{new[i]:02x}->{back[i]:02x}(x{new[i] ^ back[i]:02x})" for i in bad[:12])
        log(f"0x{addr:06x}: {len(bad)} bad byte(s), off%4={sorted({i % 4 for i in bad})}: {detail}")
        raise RuntimeError(f"VERIFY FAILED at 0x{addr + bad[0]:06x}")
    if crc_ok:
        raise RuntimeError(f"0x{addr:06x}: hw CRC != crc8(new) but readback matches: CRC engine untrustworthy")


# normal sector (erase + 16 pages + verify) ~2.5 s on i915 GMBUS; bit-bang ~25 s. 3x normal = slow
SLOW_SECTOR_S = 7.5


class ReadPathUnstable(RuntimeError):
    """Two readbacks of one range differ: every readback-based decision (diff, drift, blank, verify) is unsafe."""


def read_gate(isp) -> bytes:
    """Before any erase: two readbacks of sector 0 must match. Seen on unit 3 in D1 power saving at 1 MHz: ~60 bad
    bytes per 4 KiB plus a stale first byte per 1 KiB read, while the on-chip CRC stayed right (#71)."""
    t = time.monotonic()
    r1, r2 = isp.read_flash(0, SECTOR), isp.read_flash(0, SECTOR)
    S.STATS.sector_reads += 2
    S.STATS.read_s = (time.monotonic() - t) / 2
    if r1 != r2:
        nd = sum(x != y for x, y in zip(r1, r2))
        raise ReadPathUnstable(f"read path unstable: two readbacks of sector 0 differ in {nd} byte(s)")
    return r1


CRC_CAL_ID = f"crc8 hw == py, JEDEC {JEDEC_OK.hex()}"     # flash-state crc_cal: what a passed calibration recorded for this unit


def gate_and_calibrate(isp, cal: str, verify: str) -> bool:
    """Read gate (#71) + CRC engine check before any erase; True = verify by on-chip CRC. With this unit's calibration record:
    one read of sector 0 against its hardware CRC (a bad read or a bad CRC both differ); on a mismatch the full gate decides."""
    if verify == "crc" and cal == CRC_CAL_ID:
        t = time.monotonic()
        r1 = isp.read_flash(0, SECTOR)
        S.STATS.sector_reads += 1
        S.STATS.read_s = time.monotonic() - t
        if isp.flash_crc(0, SECTOR) == S.crc8(r1):
            log("read gate + CRC engine by the calibration record: one read of sector 0 == its hardware CRC")
            return True
        log("read gate: sector 0 read != its hardware CRC: second read + full calibration")
    s0 = read_gate(isp)
    return verify == "crc" and crc_calibrate(isp, s0)


def crc_calibrate(isp, s0: bytes) -> bool:
    """Is the on-chip CRC the CRC8 we reproduce? Compare against crc8 of a readback of sector 0 (real code,
    non-trivial) and of its first 1 KiB (a second range, catches a stale crc_done/result). False -> readback verify.
    s0 = sector 0 as read_gate read it (twice, equal), so a mismatch means the CRC engine, not the read path."""
    try:
        for n in (SECTOR, 1024):
            data = s0[:n]
            hw, py = isp.flash_crc(0, n), S.crc8(data)
            if hw != py:
                log(f"CRC calibration FAILED 0x0+{n}: hw 0x{hw:02x} != py 0x{py:02x} "
                    f"(py excl-end 0x{S.crc8(data[:-1]):02x}, py skip-first 0x{S.crc8(data[1:]):02x}); verifying by readback")
                return False
    except (OSError, RuntimeError, ValueError) as e:
        log(f"CRC calibration error ({e}); verifying by readback")
        return False
    log("CRC calibration OK: hw CRC == crc8(readback) over 0x0+4096 and 0x0+1024")
    return True


PROJECT_AFTER = 5                                     # log the measured rate after 5 sectors (no stop, #177)
MIXED_SOURCES = ("write-in-progress", "write-failed")  # manifest sources of a session that ended part-way
COMMON_END = CM.COMMON_END                            # fw_build --common: [0, COMMON_END) of every bank = common code + vectors


def _phase(i: int) -> str:
    """Name of the boot_last group sector i belongs to (shown on the flash warning screen)."""
    per = BANK // SECTOR
    common = (i % per) * SECTOR < COMMON_END
    return ("BOOT" if i < per else "COMMON") if common else ("BANK0" if i < per else "BANKED")


def _screen_info(diff: list[int], k: int, t: float, bad: int = 0, recov: int = 0) -> dict:
    """Warning screen progress after sector diff[k] at t s (flash_screen.rows_text); also the projection's simulated run."""
    s = diff[k] * SECTOR
    return {"phase": _phase(diff[k]), "bank": s // BANK, "nbank": FLASH // BANK - 1, "addr": s, "sec": k + 1, "nsec": len(diff),
            "pct": (k + 1) * 100 // len(diff), "bad": bad, "recov": recov, "t": t, "skip": RUN.skipped, "nimg": RUN.image}


def boot_last(diff: list[int]) -> list[int]:
    """Order for a stop mid-run: banked sectors of banks 1.. first, then bank 0's banked part (DDR/startup init,
    the image bank layout, region 0), then common of banks 1.., bank 0's common (reset vector 0x0000) very last.
    A relinked image is still unbootable when mixed (calls cross banks): the pre-write budget is the real guard (#177)."""
    per = BANK // SECTOR
    def key(i):
        common = (i % per) * SECTOR < COMMON_END
        return (common, i < per, i)
    return sorted(diff, key=key)


ERASE_S = 0.2                       # MX25L8006E tSE max (Table 13); poll messages are counted on top
# (writes, reads) per sector outside the pages, counted on a counting fake bus (tests/test_flash_msgcount.py):
# program_setup, WREN + WEL check, erase, CRC verify, + the lean path's start and end idle polls
SECTOR_MSGS = (20, 9)
SECTOR_MSGS_AUX = (18, 9)           # 0x4B: erase and CRC addresses in one message each


def _msg_cost(isp, n: int = 4) -> tuple[float, float]:
    """Seconds per register write and per register read on this bus (0x64 = staged address byte, re-staged by every op)."""
    t = time.monotonic()
    for _ in range(n):
        isp.write(0x64, 0)
    tw = (time.monotonic() - t) / n
    t = time.monotonic()
    for _ in range(n):
        isp.read(0x6F)
    return tw, (time.monotonic() - t) / n


def dry_page(isp, addr: int, crc_ok: bool) -> float:
    """Seconds for one page program through the session's real path, flash unchanged: 256 x 0xFF at `addr` (a sector of
    this run, far from boot; NOR program clears no bits with 0xFF; a protected flash ignores it). Sector checked after."""
    engine_setup(isp)                               # engine's per-page WREN opcode must be set before any program kick
    sec = addr & ~(SECTOR - 1)
    before = isp.flash_crc(sec, SECTOR) if crc_ok else isp.read_flash(sec, SECTOR)
    fails, byte_sec = getattr(isp, "burst_fails", 0), getattr(isp, "_byte_sector", None)
    isp.dry = True
    isp.program_setup()                             # once per sector in a real run: not part of the per-page time (#380)
    t = time.monotonic()
    try:
        isp.program_page(addr, b"\xff" * PAGE)
    finally:
        dt = time.monotonic() - t
        isp.dry = False
        if hasattr(isp, "finish_pages"):
            isp.finish_pages()
        if hasattr(isp, "burst_fails"):
            isp.burst_fails, isp._byte_sector = fails, byte_sec
        if (isp.flash_crc(sec, SECTOR) if crc_ok else isp.read_flash(sec, SECTOR)) != before:
            RUN.touched = True                      # impossible for NOR; if it happens, never reset onto it
            raise RuntimeError(f"sector 0x{sec:06x} changed after the 0xFF dry page program: flash state unknown")
    return dt


DRY_PAGE_BOUND_S = 0.33     # burst page upper bound: 1.25 x the slowest burst dry page in the flash log (NVIDIA DP AUX, #404)
SCREEN_TEXT_MIN_S = 60      # flash work under this: the warning screen stays, no progress text (Dan 2026-12-02, #404)


def project_s(isp, img: bytes, diff: list[int], crc_ok: bool, max_s: float = 0) -> float:
    """Projected seconds to write `diff`: per non-blank page the page time, per sector the fixed messages + tSE, plus the
    warning screen text (its time budget run on the port model at the measured write time, #404). Page time: burst with the
    run's upper bound (DRY_PAGE_BOUND_S) inside the budget = the bound; else (byte, near the budget) a timed dry page."""
    tw, tr = _msg_cost(isp)
    pages = sum(img[i * SECTOR + o:i * SECTOR + o + PAGE] != b"\xff" * PAGE for i in diff for o in range(0, SECTOR, PAGE))
    mw, mr = SECTOR_MSGS_AUX if getattr(isp, "aux_fast", False) else SECTOR_MSGS
    fixed = mw * tw + mr * tr + ERASE_S
    bound = pages * DRY_PAGE_BOUND_S + len(diff) * fixed
    timed = getattr(isp, "write_mode", "byte") != "burst" or (max_s and bound > max_s)
    tp = dry_page(isp, max(diff) * SECTOR + SECTOR - PAGE, crc_ok) if timed else DRY_PAGE_BOUND_S
    work = pages * tp + len(diff) * fixed
    FSCR.TEXT = work >= SCREEN_TEXT_MIN_S
    scr = FSCR.simulate(len(diff), work, tw, lambda k, t: _screen_info(diff, k, t)) if FSCR.shown() and FSCR.TEXT else None
    RUN.screen_s = scr.first_s + scr.spent if scr else 0.0
    total = work + RUN.screen_s
    log(f"projection ({getattr(isp, 'write_mode', '?')}): {'dry page' if timed else 'page bound (no dry page)'} {tp * 1e3:.1f} ms, write {tw * 1e3:.2f} ms, "
        f"read {tr * 1e3:.2f} ms -> {pages} pages + {len(diff)} sectors = {work / 60:.1f} min"
        + (f" + screen {RUN.screen_s:.0f} s ({scr.summary()})" if scr else
           f" (no screen text: work < {SCREEN_TEXT_MIN_S} s)" if FSCR.shown() else " (no screen)") + f" = {total / 60:.1f} min")
    return total


def budget(isp, img: bytes, diff: list[int], o, crc_ok: bool) -> float | None:
    """Before any erase: projected seconds within o.max_min, else (byte) retry the projection in burst.
    Returns the projection, or None = refuse (nothing erased). A failing burst dry page switches the run to byte."""
    if not diff:
        return 0.0
    try:
        proj = project_s(isp, img, diff, crc_ok, o.max_min * 60)
    except RuntimeError as e:
        if getattr(isp, "write_mode", "byte") != "burst" or "changed after the 0xFF dry page" in str(e):
            raise
        log(f"WARN: burst dry page failed ({e}); this run uses byte mode (#167)")
        isp.write_mode = "byte"
        proj = project_s(isp, img, diff, crc_ok, o.max_min * 60)
    if not o.max_min or proj <= o.max_min * 60:
        return proj
    if getattr(isp, "write_mode", "burst") == "byte":
        log(f"byte mode projects {proj / 60:.1f} min > {o.max_min:g} min: trying burst")
        isp.write_mode = "burst"
        try:
            proj = project_s(isp, img, diff, crc_ok, o.max_min * 60)
        except RuntimeError as e:
            log(f"burst dry page failed ({e})")
            isp.write_mode, proj = "byte", float("inf")
        if proj <= o.max_min * 60:
            log(f"WARN: write mode switched byte -> burst ({proj / 60:.1f} min)")
            return proj
    log(f"REFUSED before any erase: {len(diff)} sectors project to {proj / 60:.1f} min > budget {o.max_min:g} min. "
        f"Flash unchanged. Use a DDC (HDMI) bus, or raise --max-min")
    return None


def latency_probe(isp, n: int = 10) -> None:
    """Read-only-ish timing inside the ISP session (#380 lever g): per-message cost of a 0x4A register write (0x64, staging only),
    index+read, bare read after the index (does the slave keep its pointer?), a 0x4B stage write. No erase, no program."""
    def per(f):
        t = time.monotonic()
        for _ in range(n):
            f()
        return (time.monotonic() - t) / n * 1e3
    log(f"latency probe ({n} each): write 0x4A 0x64 {per(lambda: isp.write(0x64, 0)):.1f} ms")
    log(f"latency probe: index+read 0x6F {per(lambda: isp.read(0x6F)):.1f} ms")
    log(f"latency probe: 0x4B stage write {per(lambda: isp.write_regs(0x64, [0, 0, 0])) if getattr(isp, 'aux_fast', False) else float('nan'):.1f} ms")
    isp.write(0x6E, 0x05)                                          # RDSR opcode config, its own value
    first = isp.read(0x6E)
    t = time.monotonic()
    bare = [i2cbus.run_ops(isp._xfer, F.ISP_ADDR, [1])[0][0] for _ in range(3)]
    dt = (time.monotonic() - t) / 3 * 1e3
    log(f"latency probe: bare read after index 0x6E: {[hex(b) for b in bare]} (indexed read {first:#x}), {dt:.1f} ms each; "
        + ("pointer kept" if all(b == first for b in bare) else "pointer moves / not kept"))


def _uncounted_erase(isp, addr, nudge) -> None:
    n = RUN.erased
    erase_with_retry(isp, addr, nudge)
    RUN.erased = n                                   # manifest erases are not image sector erases


def invalidate_manifest(isp, crc_ok: bool, nudge) -> None:
    """Erase the manifest sector (when not blank) before the first image erase."""
    a = FM.MANIFEST_ADDR
    with phase("manifest"):
        blank = isp.flash_crc(a, SECTOR) == BLANK_CRC if crc_ok else isp.read_flash(a, SECTOR) == BLANK
        if not blank:
            _uncounted_erase(isp, a, nudge)
    RUN.manifest_cur = None
    RUN.manifest = "invalidated (erased) at the start of the writes"
    log("device manifest invalidated before the first image erase")


def write_manifest(isp, img: bytes, crc_ok: bool, nudge) -> None:
    """Device manifest for `img`: skipped when the device already holds exactly it; else erase (unless blank),
    program the body pages, the commit page LAST, verify. Failure is logged, never fails the flash (image already verified)."""
    a, want = FM.MANIFEST_ADDR, FM.build(img)
    if len(img) // SECTOR > FM.capacity() or len(img) // SECTOR > a // SECTOR:
        RUN.manifest = "not written (image too large for the manifest)"
        log(f"WARN: {RUN.manifest}")
        return
    cur = RUN.manifest_cur
    if cur == want:
        RUN.manifest = "unchanged (valid, identical): nothing written"
        log(f"device manifest {RUN.manifest}")
        return
    with phase("manifest"):
        try:
            if cur is None or cur != BLANK:
                if cur is None:                          # invalidated by us: blank already, unless that erase was skipped
                    if (isp.flash_crc(a, SECTOR) != BLANK_CRC) if crc_ok else (isp.read_flash(a, SECTOR) != BLANK):
                        _uncounted_erase(isp, a, nudge)
                else:
                    _uncounted_erase(isp, a, nudge)
            isp.program_setup()
            for off, pg in FM.pages(want):
                isp.program_page(a + off, pg)
            _verify(isp, a, want, crc_ok)
        except IO_ERRORS as e:
            RUN.manifest = f"NOT written ({e!r}); next flash rebuilds the diff from the device"
            log(f"WARN: device manifest {RUN.manifest}")
            return
    RUN.manifest = f"written (erase + {len(FM.pages(want))} pages, valid word last)"
    log(f"device manifest {RUN.manifest}")


def program(isp, img, diff, reprot, state, hashes, crc_ok, nudge, bk="the unit's vendor backup", tag="", commit="",
            per_sector: bool = False, max_min: float = 0, dm: bool = False, erase_policy: str = "sector", partial: bool = False) -> int:
    """Write+verify the sectors in `diff`; the manifest follows: a sector is unknown (null) from its erase until
    its verify passes, so a kill or failure never leaves a stale hash."""
    sr0 = isp.status()
    log(f"status reg = 0x{sr0:02x}")
    if sr0 & SR_PROT:
        isp.release_wp(); isp.unprotect(sr0)
    nudge()
    for i in diff:
        state.sectors[i] = None
    state.save(image=tag, image_size=len(img), source="write-in-progress", commit=commit)   # mandatory: before the first erase

    def checkpoint(**kw) -> None:
        """saves after that: the file on disk already has every diff sector unknown, so a failed save (ENOSPC) only loses
        verified hashes (the rerun reads them back); it never stops a run with erased sectors still to write (#82, #96)"""
        try:
            state.save(**kw)
        except OSError as e:
            log(f"WARN: flash-state manifest not saved ({e!r}); on disk the written sectors stay unknown, the rerun reads them")
    global INCOMPLETE
    INCOMPLETE = True                                 # from the first erase until the final CRC: never reset into this
    t0 = time.monotonic()
    RUN.total, RUN.written = len(diff), 0
    RUN.touched = RUN.touched or bool(diff)         # from the first erase on, a reset would boot a mixed image
    guard = StopGuard()
    try:
        guard.__enter__()
        if dm and diff:
            invalidate_manifest(isp, crc_ok, nudge)      # before the first image erase: an abort leaves "no manifest"
        nimg = len(img) // SECTOR
        blocks = EP.plan_blocks(img, diff, volatile=volatile_map(img, nimg), policy=erase_policy, recovery=RUN.mixed_at_start,
                                crc_ok=crc_ok)
        bfirst: dict[int, int] = {}                       # first sector of a block unit -> block index
        bmember: set[int] = set()                         # every sector of a planned block
        blast: set[int] = set()                           # last diff sector of each block unit (stop point)
        if blocks:
            for b in blocks:
                bmember |= set(range(b * EP.PER, (b + 1) * EP.PER))
            nsec = sum(i in bmember for i in diff)
            log(f"block erase plan ({erase_policy}): {len(blocks)} x 64 KiB {blocks} replace {nsec} sector erases")
            RUN.blocks = len(blocks)
        if per_sector:
            # no-relay units: erase+program+verify one sector at a time, boot/common last; a stop leaves at most one
            # sector erased and the old boot path intact longest
            order, seen = [], set()
            for i in boot_last(diff):                     # a block unit sits at its first member's place, programmed contiguously
                b = i // EP.PER
                if i in bmember:
                    if b in seen:
                        continue
                    seen.add(b)
                    mem = [m for m in diff if m // EP.PER == b]
                    bfirst[mem[0]] = b
                    blast.add(mem[-1])
                    order += mem
                else:
                    order.append(i)
            diff = order
            log(f"per-sector mode: {len(diff)} sectors, boot/common last")
        else:
            # Dan 2026-11-06: erase every changed sector up front, then program; no per-sector blank check
            # (a bad erase fails the verify, and that sector is redone alone by write_sector)
            with phase("erase"):
                for b in blocks:
                    erase_block_with_retry(isp, b * EP.BLOCK, nudge)
                for k, i in enumerate(x for x in diff if x not in bmember):
                    erase_with_retry(isp, i * SECTOR, nudge)
                    if k % S.SAVE_EVERY == S.SAVE_EVERY - 1:
                        log(f"erased {k + 1}/{len(diff)} sectors ({time.monotonic() - t0:.0f}s)")
            log(f"erased {len(diff)} sectors ({time.monotonic() - t0:.1f}s)")
        for k, i in enumerate(diff):
            s = i * SECTOR
            ts = time.monotonic()
            try:
                if per_sector and i in bfirst:
                    with phase("erase"):
                        try:
                            erase_block_with_retry(isp, bfirst[i] * EP.BLOCK, nudge)
                        except IO_ERRORS as e:             # still unknown after the retries: this block goes by sectors
                            log(f"block 0x{bfirst[i] * EP.BLOCK:06x}: {e!r}; its sectors are erased one by one")
                            bmember -= set(range(bfirst[i] * EP.PER, (bfirst[i] + 1) * EP.PER))
                            erase_with_retry(isp, s, nudge)
                elif per_sector and i not in bmember:
                    with phase("erase"):
                        erase_with_retry(isp, s, nudge)
                if img[s:s + SECTOR] != BLANK:          # blank in the new image: erase was the whole job
                    program_verify(isp, s, img[s:s + SECTOR], crc_ok)
                else:                                   # but check it, ~10 ms CRC (Dan: else a failed erase reads as good)
                    _verify(isp, s, BLANK, crc_ok)
            except IO_ERRORS as e:
                log(f"0x{s:06x}: {e!r}; redo sector alone (erase+program+verify)")
                if not isinstance(e, RuntimeError):
                    _nudge_safe(nudge)
                _recover_if_stuck(isp, f"0x{s:06x}")
                write_sector(isp, s, img[s:s + SECTOR], crc_ok, nudge)
            state.sectors[i] = hashes[i]
            RUN.written = k + 1
            with phase("screen"):                       # #232: progress text on the warning screen, best effort
                FSCR.tick(isp, k, _screen_info(diff, k, time.monotonic() - t0, getattr(isp, "burst_fails", 0), sum(RECOVERIES.values())))
            dt = time.monotonic() - ts
            if dt > SLOW_SECTOR_S:
                log(f"0x{s:06x}: {dt:.1f} s > {SLOW_SECTOR_S} s: host I2C on bit-bang? nudging GMBUS")
                nudge()
            if k % S.SAVE_EVERY == S.SAVE_EVERY - 1 or k == len(diff) - 1:
                checkpoint()
                log(f"written+verified {k + 1}/{len(diff)} sectors ({time.monotonic() - t0:.0f}s)")
            if per_sector and guard.stop and k + 1 < len(diff) and (i in blast or i not in bmember):
                checkpoint()
                log(f"STOP (signal) at a sector boundary: {k + 1}/{len(diff)} written, none erased-unwritten "
                    f"(manifest saved; rerun continues)")
                if reprot is not None:
                    isp.reprotect(reprot)
                return 9
            if k + 1 == PROJECT_AFTER and len(diff) > PROJECT_AFTER:
                # no time stop once writing: a stop here leaves a mixed image (#177); the budget ran before the first erase
                # screen time out of the rate (its first update), its projected total added back
                act = ((time.monotonic() - t0 - PH.get("screen", 0.0)) / PROJECT_AFTER * len(diff) + RUN.screen_s) / 60
                over = max_min and act > max_min
                log(f"{'WARN: ' if over else ''}after {PROJECT_AFTER} sectors: {act:.1f} min projected for {len(diff)}"
                    + (f" (budget {max_min:g} min); continuing, a stop would leave a mixed image" if over else ""))
        if crc_ok:                                      # end-to-end over the image region, written or skipped (partial: written only)
            runs = S._runs([i for i in (sorted(diff) if partial else range(len(img) // SECTOR)) if img[i * SECTOR:(i + 1) * SECTOR] != BLANK])
            with phase("final crc"):                    # every non-blank run of the image, written or skipped
                for a, b in runs:
                    lo, hi = a * SECTOR, (b + 1) * SECTOR
                    hw, py = isp.flash_crc(lo, hi - lo), S.crc8(img[lo:hi])
                    if hw != py:
                        for i in range(a, b + 1):
                            state.sectors[i] = None     # unlocalised: next run reads back
                        raise RuntimeError(f"CRC mismatch 0x{lo:06x}-0x{hi:06x} hw 0x{hw:02x} != 0x{py:02x}")
            log(f"final CRC OK over {len(runs)} non-blank run(s)")
        if dm and partial:
            RUN.manifest = "left invalidated (--banks: the flash holds a mix); the next flash diffs from the device"
            log(f"device manifest {RUN.manifest}")
        elif dm:
            write_manifest(isp, img, crc_ok, nudge)      # LAST: valid word after everything else verified
    except BaseException:
        checkpoint(source="write-failed")               # a save error must not replace the original one
        raise
    finally:
        guard.__exit__()
    if guard.stop:
        log("stop request deferred to the end of the run (erase-all mode: erased sectors must be written first)")
    checkpoint(image=f"{tag} (partial: {len(diff)} sectors)" if partial else tag, image_size=len(img), source="write-partial" if partial else "write",
               commit=commit)
    INCOMPLETE = False
    log(f"burst failures redone in byte mode: {getattr(isp, 'burst_fails', 0)}; ISP recoveries {RECOVERIES}; "
        f"aux-fast pages {getattr(isp, 'aux_pages', 0)}, done-polls {getattr(isp, 'aux_polls', 0)}")
    RUN.complete = True
    FSCR.clear(isp)                                     # #232: OSD off, the new firmware starts with an empty OSD
    log(f"VERIFY OK: {len(diff)} sectors written ({time.monotonic() - t0:.0f}s); revert = rerun with {bk}")
    if reprot is not None:
        isp.reprotect(reprot)
    return 0


@dataclass
class Opts:
    serial: str
    write: bool = False
    no_backup: bool = False
    full: bool = False
    verify: str = "crc"
    reprot: int | None = None                       # block protect stays off (Dan 2026-12-02); a protected flash is opened once
    backup_dir: Path = DUMPS
    manifest: Path | None = None
    tag: str = ""
    commit: str = ""
    per_sector: bool = False
    max_min: float = 0
    seed: int | None = None
    erase_policy: str = "block64"                   # "sector" = 4 KiB erases only (#393)
    device_manifest: bool = False                   # write the on-device manifest (docs/flash-registry.md); dev.py flash: on
    banks: frozenset | None = None                  # --banks: only these banks' changed sectors (partial image, #403)
    truth_check: bool = False                       # --truth-check: CRC the unchanged sectors even with a valid device manifest
    manifest_only: bool = False                     # --manifest-only: CRC-prove the device == img, then write its device manifest


def volatile_map(img: bytes, nimg: int) -> dict:
    """Runtime-written sectors inside the image (flash_state.VOLATILE_RANGES) + the sector with the per-unit EDID tables."""
    extra = {}
    try:
        from build_fw_edid_sector import edid_offsets
        extra[edid_offsets(img)[0] // SECTOR] = "per-unit EDID tables (dev.py deploy)"
    except Exception as e:                           # noqa: BLE001 - an image without EDID tables: no such sector
        log(f"volatile: no EDID sector found in the image ({e!r})")
    return S.volatile_sectors(nimg, extra)


def manifest_only(isp, img: bytes, o: Opts, state, crc_ok: bool, nudge) -> int:
    """After a video-flash install (#403): hardware CRC of every non-blank, non-volatile image run == img, then the device manifest
    for img (as the I2C flasher writes it last). Any mismatch: nothing written, rc 1. Volatile sectors are compared every flash anyway."""
    if not crc_ok:
        log("refuse --manifest-only: CRC engine not calibrated (a readback proof of the image is not done here)"); return 1
    nimg = len(img) // SECTOR
    vol = volatile_map(img, nimg)
    runs = S._runs([i for i in range(nimg) if i not in vol and img[i * SECTOR:(i + 1) * SECTOR] != BLANK])
    with phase("final crc"):
        for a, b in runs:
            lo, hi = a * SECTOR, (b + 1) * SECTOR
            if isp.flash_crc(lo, hi - lo) != S.crc8(img[lo:hi]):
                log(f"refuse --manifest-only: device differs from {o.tag} in 0x{lo:06x}-0x{hi - 1:06x}; no manifest written"); return 1
    log(f"device == {o.tag}: hardware CRC OK over {len(runs)} non-blank run(s) (volatile {sorted(vol)} excluded)")
    sr0 = isp.status()
    if sr0 & SR_PROT:
        isp.release_wp(); isp.unprotect(sr0)
    RUN.manifest_cur = None
    write_manifest(isp, img, crc_ok, nudge)
    if o.reprot is not None:
        isp.reprotect(o.reprot)
    state.sectors[:nimg] = S.sector_hashes(img)
    state.save(image=o.tag, image_size=len(img), source="write", commit=o.commit)
    RUN.complete = True
    log(f"SUMMARY: --manifest-only: device manifest {RUN.manifest}; time split (s): "
        + ", ".join(f"{k} {v:.1f}" for k, v in PH.items()))
    return 0 if RUN.manifest.startswith(("written", "unchanged")) else 1


def flash(isp, img: bytes, o: Opts, nudge=lambda: None) -> int:
    """Everything after the JEDEC check. Returns rc."""
    t_all = time.monotonic()
    hashes = S.sector_hashes(img)
    nimg = len(hashes)
    RUN.__init__()
    prev = S.FlashState.load(o.manifest, o.serial, log)
    if prev is not None and prev.source in MIXED_SOURCES:
        RUN.mixed_at_start = True
        log(f"manifest source {prev.source!r} ({prev.image}): the flash holds a MIXED image from an earlier session")
    state = None if o.full else prev
    if state is None:
        state = S.FlashState.empty(o.manifest, o.serial)
        if not o.full:
            log(f"no usable flash-state manifest {o.manifest}: full path")
    else:
        log(f"flash-state manifest: {o.manifest} ({state.image or '?'}, {state.source}, {state.time}, {state.commit})")
    S.STATS.__init__()
    crc_ok = o.write and gate_and_calibrate(isp, prev.crc_cal if prev else "", o.verify)      # raises before any erase (#71)
    state.crc_cal = CRC_CAL_ID if crc_ok else ""
    if o.manifest_only:
        return manifest_only(isp, img, o, state, crc_ok, nudge)
    if o.no_backup and o.write:
        # Dan 2026-11-05: re-dumping our own builds is wasted time; the vendor backup per unit is kept once
        bk = "the unit's vendor backup in ~/vendors/realtek/analysis/dumps"
        icrc = [FM.crc32(img[i * SECTOR:(i + 1) * SECTOR]) for i in range(nimg)]
        vol = volatile_map(img, nimg)
        cur = man = None                            # manifest sector as the device holds it (None = not read / erased), parsed
        with phase("gate"):
            if o.full:
                diff = list(range(nimg))
                RUN.source = "--full: every image sector written"
            else:
                cur = isp.read_flash(FM.MANIFEST_ADDR, SECTOR)          # (1) one 4 KiB read
                S.STATS.sector_reads += 1
                man, why = FM.parse(cur)
                if man is not None and man.count != nimg:
                    man, why = None, f"manifest covers {man.count} sectors, this image has {nimg}"
                if man is None:
                    log(f"no valid device manifest ({why}): hardware CRC / read of every image sector builds the diff")
                    RUN.source = f"no valid manifest ({why}); diff from the device"
                    diff = S.device_diff(isp, img, crc_ok, log)
                else:
                    RUN.source = f"device manifest (image_id {man.image_id:08x})"
                    log(f"device manifest valid: {man.count} sectors, image_id {man.image_id:08x}")
                    vsec = sorted(vol)
                    diff = [i for i in range(nimg) if i not in vol and man.crcs[i] != icrc[i]]          # (2)
                    if vsec:
                        log(f"volatile sectors {vsec} ({sorted(set(vol.values()))}): read and compared every flash")
                        for i in vsec:
                            S.STATS.sector_reads += 1
                            if isp.read_flash(i * SECTOR, SECTOR) != img[i * SECTOR:(i + 1) * SECTOR]:
                                diff.append(i)
                    if o.truth_check:                   # (3) opt-in: a valid manifest + its invalidation before every erase is the default truth
                        skip = [i for i in range(nimg) if i not in vol and i not in set(diff)]
                        stale = S.truth_check(isp, img, skip, crc_ok, log)
                        diff = sorted(set(diff) | set(stale))
                        if stale:
                            RUN.source += f"; STALE at {len(stale)} sector(s)"
        if o.banks is not None:
            rest = [i for i in diff if i * SECTOR // BANK not in o.banks]
            diff = [i for i in diff if i * SECTOR // BANK in o.banks]
            RUN.source += f"; --banks {sorted(o.banks)}: {len(rest)} changed sector(s) of other banks left as they are"
            log(f"--banks {sorted(o.banks)}: writing {[hex(i) for i in diff]}; left unwritten {[hex(i) for i in rest]}")
        skipped = nimg - len(diff)
        RUN.skipped, RUN.image = skipped, nimg
        log(f"--no-backup: writing {len(diff)}/{nimg} sectors, skipping {skipped} unchanged ({RUN.source})")
        if not o.truth_check and man is not None:
            log(f"truth check skipped: device manifest valid ({len(diff)} sector(s) differ); --truth-check CRCs the unchanged sectors")
        if budget(isp, img, diff, o, crc_ok) is None:
            return 8
        t_prog = time.monotonic()
        RUN.manifest_cur = cur
        rc = program(isp, img, diff, o.reprot, state, hashes, crc_ok, nudge, bk, o.tag, o.commit, o.per_sector, o.max_min,
                     dm=o.device_manifest, erase_policy=o.erase_policy, partial=o.banks is not None)
        summary(diff, nimg, time.monotonic() - t_prog, time.monotonic() - t_all, img)
        return rc
    t0 = time.monotonic()
    d1 = isp.read_flash(0, FLASH)
    log(f"dump 1 read in {time.monotonic() - t0:.1f}s")
    d2 = isp.read_flash(0, len(img))                  # 2nd read only where we write; the rest is never touched (Dan 2026-11-05)
    if d1[:len(img)] != d2:
        nd = sum(x != y for x, y in zip(d1, d2))
        log(f"refuse: two reads differ in {nd} bytes of the image region (unstable read path)"); return 5
    o.backup_dir.mkdir(parents=True, exist_ok=True)
    bk = o.backup_dir / f"jxc-4k-flash-{o.serial}-{time.strftime('%Y%m%d-%H%M%S')}.bin"
    bk.write_bytes(d1)
    log(f"two reads identical over the image region ({len(img)} B); backup {bk}")
    t_prog = time.monotonic()
    for i in range(S.FLASH_SECTORS):                  # a full read is the best manifest source there is
        state.sectors[i] = S.sha(d1[i * SECTOR:(i + 1) * SECTOR])
    state.save(image=f"flash-readback {bk.name}", image_size=FLASH, source="readback", commit=o.commit)
    diff = list(range(nimg)) if o.full else [i for i in range(nimg) if d1[i * SECTOR:(i + 1) * SECTOR] != img[i * SECTOR:(i + 1) * SECTOR]]
    log(f"{len(diff)}/{nimg} sectors differ: "
        + ", ".join(f"0x{i * SECTOR:05x}" for i in diff[:12]) + (" ..." if len(diff) > 12 else ""))
    if not o.write:
        log("DRY-RUN complete: nothing erased or programmed"); return 0
    if budget(isp, img, diff, o, crc_ok) is None:
        return 8
    rc = program(isp, img, diff, o.reprot, state, hashes, crc_ok, nudge, str(bk), o.tag, o.commit, o.per_sector, o.max_min)
    summary(diff, nimg, time.monotonic() - t_prog, time.monotonic() - t_all, img)
    return rc


BANK = 0x10000                                        # 8051 code bank = 64 KiB of flash


def summary(diff: list[int], nimg: int, t_write: float, t_total: float, img: bytes = b"") -> None:
    """End-of-run summary: image / erased / programmed / skipped sectors, pages, bytes, ISP time, reads avoided."""
    per = BANK // SECTOR
    nb = -(-nimg // per)
    by_bank: dict[int, int] = {}
    for i in diff:
        by_bank[i // per] = by_bank.get(i // per, 0) + 1
    skipped = nimg - len(diff)
    prog = [i for i in diff if img[i * SECTOR:(i + 1) * SECTOR] != BLANK] if img else list(diff)
    pages = sum(img[i * SECTOR + o:i * SECTOR + o + PAGE] != b"\xff" * PAGE for i in prog for o in range(0, SECTOR, PAGE)) if img else 0
    wb = len(prog) * SECTOR
    rate = wb / t_write / 1024 if t_write > 0 and wb else 0.0
    st = S.STATS
    avoided = max(0, nimg - st.sector_reads)
    log(f"SUMMARY: sectors: image {nimg}, erased {len(diff)}, programmed {len(prog)} ({pages} pages), "
        f"skipped {skipped} (already match, no need to flash); erase operations {RUN.erased}")
    log(f"SUMMARY: bytes: erased {len(diff) * SECTOR // 1024} KiB, programmed {wb // 1024} KiB, skipped {skipped * SECTOR // 1024} KiB; "
        f"ISP time {t_write:.1f} s writing, {t_total:.1f} s total")
    log(f"SUMMARY: diff from: {RUN.source}")
    log(f"SUMMARY: device reads: {st.sector_reads} of {nimg} image sectors read, {avoided} avoided "
        f"(~{avoided * st.read_s:.1f} s at the measured {st.read_s * 1e3:.0f} ms per 4 KiB); "
        f"truth check: {st.crc_runs} CRC run(s) over {st.crc_sectors} sectors in {st.crc_s:.2f} s")
    log(f"SUMMARY: device manifest {RUN.manifest}")
    log(f"SUMMARY: {nimg} sectors (4 KiB) in {nb} banks (64 KiB): {len(diff)} changed, {skipped} unchanged")
    log("SUMMARY: changed per bank: " + (", ".join(f"bank {b} {n}/{per}" for b, n in sorted(by_bank.items()))
                                        or "none") + f"; {nb - len(by_bank)} banks untouched")
    log(f"SUMMARY: wrote {wb // 1024} KiB in {t_write:.1f} s = {rate:.1f} KiB/s ({rate / 1024:.3f} MB/s); "
        f"{t_total:.1f} s total incl. checks")
    named = ("gate", "erase", "blank", "program", "verify", "final crc", "manifest", "screen")
    split = ", ".join(f"{k} {PH.get(k, 0.0):.1f}" for k in named)
    other = t_total - sum(PH.get(k, 0.0) for k in named)
    log(f"SUMMARY: time split (s): {split}, other (ISP enter/JEDEC/protect/reset) {other:.1f}; "
        f"sector retries {int(PH.get('retries', 0))}")
    global DONE
    DONE = (f"{len(diff)}/{nimg} sectors changed, {wb / 1e6:.3f} MB at {rate * 1024 / 1e6:.4f} MB/s; "
            f"erased {len(diff)} programmed {len(prog)} skipped {skipped} of {nimg}")


DONE = ""                                             # one-line result, logged last by main()
INCOMPLETE = False                                    # program() failed mid-image: MCU stays halted, no reset (#167)
RC_INCOMPLETE = 10                                    # dev.py reruns once in a fresh ISP session


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bus", type=int)
    ap.add_argument("image", type=Path)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--backup-dir", type=Path, default=DUMPS)
    ap.add_argument("--reprotect", default="none", help="SR to leave after the write; default none: block protect stays off (Dan 2026-12-02)")
    ap.add_argument("--no-backup", action="store_true",
                    help="skip the dump reads (unit already runs our own build); incremental by the flash-state manifest")
    ap.add_argument("--full", action="store_true", help="ignore the manifest: write every image sector")
    ap.add_argument("--verify", choices=("crc", "readback"), default="crc")
    ap.add_argument("--write-mode", choices=F.WRITE_MODES, default="burst")
    ap.add_argument("--burst-chunk", type=int, default=F.BURST_CHUNK, help="data bytes per I2C write in burst mode (1..256)")
    ap.add_argument("--manifest", type=Path, help="default: <main checkout>/tmp/fw/<serial>-flash-state.json (shared by every worktree, #434)")
    ap.add_argument("--identity", help="EDID silent (unit held): how the bus was proven to be this unit")
    ap.add_argument("--max-min", type=float, default=0, help="time budget in minutes, checked before the first erase from a "
                    "timed dry page (0 = off); never stops a run that has started writing")
    ap.add_argument("--bus-kind", choices=("auto", *i2cbus.BUS_KINDS), default="auto",
                    help="ddc / dp-aux (devices.json); auto = from the adapter name / connector link")
    ap.add_argument("--aux-fast", choices=("auto", "off"), default="auto",
                    help="DP-AUX only: 0x4B auto-increment address writes + 2-transfer pages (#254); off = the 0x4A burst path")
    ap.add_argument("--per-sector", action="store_true",
                    help="erase+program+verify one sector at a time, boot/common sectors last (units without a relay)")
    ap.add_argument("--read-chunk", type=int, default=64, choices=(64, 128, 256),
                    help="bytes per 0x70 FIFO read (256 = NVIDIA DP-AUX cap; transactions, not bytes, cost the time)")
    ap.add_argument("--tag", default="", help="image tag recorded in the manifest (default: image file stem)")
    ap.add_argument("--erase-policy", choices=EP.POLICIES, default="block64",
                    help="block64: 64 KiB erase for banks whose sectors are all rewritten or already blank (#393); sector: 4 KiB only")
    ap.add_argument("--blank-check", action="store_true", help="CRC/readback blank check after every erase in the sector retry path "
                    "(default off: the post-program whole-sector CRC is the check)")
    ap.add_argument("--latency-probe", action="store_true", help="log per-message latency in the ISP session before the flash (#380)")
    ap.add_argument("--manifest-only", action="store_true", help="no erase / program of the image: prove the device holds IMAGE "
                    "(hardware CRC) and write its device manifest (after `dev.py video-flash image`, #403)")
    ap.add_argument("--truth-check", action="store_true", help="CRC every unchanged sector even when the device manifest is valid (default: off)")
    ap.add_argument("--no-device-manifest", action="store_true", help="do not write the on-device manifest (docs/flash-registry.md)")
    ap.add_argument("--direct", action="store_true", help="allow --write outside dev.py flash (both #167 failures were direct runs)")
    ap.add_argument("--banks", help="only the changed sectors of these 64 KiB banks (e.g. 14: the video-flash engine bank, #403); "
                    "the flash then holds a mix: final CRC over the written sectors only, device manifest left invalidated")
    a = ap.parse_args()
    if a.write and not os.environ.get("AWTO_VIA_DEV") and not a.direct:
        print("refuse: --write runs through ./dev.py flash (unit guard, 1 MHz bus, retry on an incomplete image, #167); "
              "--direct to override", file=sys.stderr)
        return 2
    with unit_flock.hold(a.serial, "rtd_flash_image", long=True):            # one work stream per unit (#65)
        return flash_main(a)


def flash_main(a) -> int:
    i2cbus.dev_hint("flash", "rtd_flash_image.py")
    t_main = time.monotonic()
    reprot = None if a.reprotect.lower() == "none" else int(a.reprotect, 0)
    root = F.repo_root()
    (root / "tmp/logs").mkdir(parents=True, exist_ok=True)
    lg = rtd_proto.setup_logs("rtd_flash_image", raw=os.environ.get("AWTO_RAW_TRACE") == "1", merge_pages=True,
                              detail=True)            # per-sector protocol lines -> rtd_flash_image.detail.log
    F.LOG, F.DETAIL = lg.main, lg.detail
    img = a.image.read_bytes()
    if len(img) % SECTOR or len(img) > FLASH:
        log(f"refuse: image {len(img)} B must be a multiple of {SECTOR} and <= {FLASH}"); return 2
    log(f"mode={'WRITE' if a.write else 'DRY-RUN'} bus=/dev/i2c-{a.bus} image={a.image} ({len(img)} B) serial={a.serial} "
        f"no_backup={a.no_backup} full={a.full} verify={a.verify} write_mode={a.write_mode} burst_chunk={a.burst_chunk}")
    kind = i2cbus.bus_kind(a.bus) if a.bus_kind == "auto" else a.bus_kind
    log(f"bus kind: {kind} ({i2cbus.adapter_name(a.bus) or 'no adapter name'}{', given' if a.bus_kind != 'auto' else ''})")
    FSCR.BUS = a.bus                                    # the screen marker file is per bus
    if kind == "dp-aux" and a.write_mode == "byte":
        log("WARN: --write-mode byte on DP AUX (~90 s per sector, #177): using burst")
        a.write_mode = "burst"
    global BLANK_CHECK
    BLANK_CHECK = a.blank_check
    o = Opts(serial=a.serial, write=a.write, no_backup=a.no_backup, full=a.full, verify=a.verify, reprot=reprot, per_sector=a.per_sector, max_min=a.max_min,
             backup_dir=a.backup_dir, manifest=a.manifest or S.manifest_path(a.serial),
             tag=a.tag or a.image.stem, commit=S.git_commit(root),
             device_manifest=not a.no_device_manifest, erase_policy=a.erase_policy,
             banks=frozenset(int(b, 0) for b in a.banks.split(",")) if a.banks else None, truth_check=a.truth_check,
             manifest_only=a.manifest_only)
    if o.manifest_only and not (a.write and a.no_backup and o.device_manifest and o.banks is None):
        log("refuse: --manifest-only needs --write --no-backup, a device manifest and no --banks"); return 2
    if o.banks is not None and not (a.no_backup or not a.write):
        log("refuse: --banks needs --no-backup (incremental path)"); return 2
    prev = S.FlashState.load(o.manifest, o.serial, lambda _m: None)
    RUN.mixed_at_start = prev is not None and prev.source in MIXED_SOURCES   # also guards exits before flash()
    if not 1 <= a.burst_chunk <= PAGE:
        log(f"refuse: --burst-chunk {a.burst_chunk} outside 1..{PAGE}"); return 2
    if a.write:
        disk_guard.require_free("flash")                           # ENOSPC mid-flash left unit 2 mixed (#77)
    seen = i2cbus.require_unit(a.bus, a.serial, a.identity)        # before any ISP traffic (#50.28)
    log(f"unit guard: EDID serial {seen!r} on bus {a.bus}" + (f"; EDID silent, identity per caller: {a.identity}" if seen is None else ""))
    isp = Rtd(a.bus)
    isp.read_chunk = a.read_chunk
    isp.write_mode, isp.burst_chunk = a.write_mode, a.burst_chunk
    entered = False                                   # 0xEE reset only once the ISP-enable write was attempted
    global INCOMPLETE
    INCOMPLETE = False                                # per run (module state outlives a call in tests / imports)
    try:
        entered = True
        unit_log(a.serial, f"ISP enter (MCU halted) bus {a.bus}")
        t_isp = time.monotonic()
        isp.write(0x6F, 0x80)
        if not isp.read(0x6F) & 0x80:
            entered = False                           # MCU never halted: nothing to reset
            log("ISP mode not enabled; aborting"); return 3
        jid = isp.common(T_READ, 0x9F, nr=3).to_bytes(3, "big")
        log(f"JEDEC {jid.hex()}")
        if jid != JEDEC_OK:
            log(f"refuse: JEDEC != {JEDEC_OK.hex()}"); return 4
        if kind == "dp-aux" and a.aux_fast == "auto" and a.write_mode == "burst":
            isp.enable_aux_fast(nvidia=True)     # NVIDIA I2C-over-AUX (#380): same 0x4B probe, 128 B messages, tPP wait
        if a.latency_probe:
            latency_probe(isp)
        return flash(isp, img, o, nudge=lambda: i2cbus.gmbus_nudge(a.bus))
    except ReadPathUnstable as e:
        log(f"refuse: {e}; nothing erased or programmed. Unit in power saving / low flash clock? "
            f"Bring it to an active input, or rerun at 100 kHz (#71)")
        return 5
    except Exception as e:  # noqa: BLE001  last resort: logged with the rerun command; finally re-protects / resets
        again = f"./dev.py flash --reason dan-asked --unit <n> {a.image}" if a.no_backup else f"rtd_flash_image.py {a.bus} <backup> --serial {a.serial} --write"
        if INCOMPLETE:
            log(f"ERROR: {e!r}. Image INCOMPLETE: MCU left halted in ISP (no reset into a partial image). Rerun: {again}")
            return RC_INCOMPLETE
        log(f"ERROR: {e!r}. Flash NOT re-protected. Rerun: {again}")
        return 7
    finally:
        if entered and (INCOMPLETE or RUN.mixed):
            # a reset boots the mixed image: on DP the link (and with it this bus) dies with it (unit 3, #177)
            st = (f"MIXED image ({RUN.written}/{RUN.total} sectors of {o.tag} written this session"
                  + (", earlier session part-way too" if RUN.mixed_at_start else "")
                  + "), MCU HALTED in ISP, NO reset sent. "
                  f"Rerun the same flash on bus {a.bus} to continue (manifest); do not power-cycle (it would boot the mix)")
            log(f"UNIT STATE: {st}")
            unit_log(a.serial, f"ISP held (no reset, mixed / incomplete image) after {time.monotonic() - t_isp:.1f} s")
        elif entered:
            try:
                isp.write(0xEE, 0x02)
            except OSError:
                pass
            log("scaler reset sent (0xEE <- 0x02)")
            log("UNIT STATE: " + ("new image verified, reset sent (rebooting into it)" if RUN.complete
                                  else "flash unchanged by this session (old image), reset sent"))
            unit_log(a.serial, f"ISP exit (reset) after {time.monotonic() - t_isp:.1f} s")
        log(f"DONE: {time.monotonic() - t_main:.1f} s total, " + (DONE or "nothing written (see above)")
            + (", DP AUX (I2C speed n/a)" if kind == "dp-aux" else f", bus {i2cbus.rate_khz()} kHz"))


if __name__ == "__main__":
    sys.exit(main())
