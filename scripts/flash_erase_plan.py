"""Offline, conservative erase planning and injectable execution prototype for #393.

The CLI only reads local files and prints JSON. It never opens a monitor.
Execution requires an injected backend AND allow_write=True. Session ownership,
identity, ISP entry, protection and reset belong to a separately reviewed caller.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

import chip_mem as CM
from flash_state import FLASH_SECTORS, SECTOR

FLASH = FLASH_SECTORS * SECTOR
BLOCK = CM.BANK_SIZE
CODE_END = CM.CODE_BANKS * BLOCK
SECTORS_PER_BLOCK = BLOCK // SECTOR
POLICIES = ("sector", "block64")
RETRIES = 3
VERSION = 1


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class Region:
    start: int
    end: int
    name: str


DEFAULT_PROTECTED = tuple(Region(a, a + n, name) for name, (a, n) in CM.RESERVED.items()) + (
    Region(CODE_END, FLASH, "bank 15: settings, device manifest, spare and recovery data"),
)


@dataclass(frozen=True)
class Erase:
    address: int
    size: int = SECTOR

    @property
    def sectors(self) -> range:
        return range(self.address // SECTOR, (self.address + self.size) // SECTOR)


@dataclass(frozen=True)
class Plan:
    before_sha256: str
    target_sha256: str
    image_size: int
    changed: tuple[int, ...]
    operations: tuple[Erase, ...]
    protected: tuple[Region, ...]
    policy: str

    def to_dict(self) -> dict:
        return asdict(self)


def _order(op: Erase) -> tuple:
    bank0 = op.address < BLOCK
    common = op.address % BLOCK < CM.COMMON_END
    # Blocks include common bytes; permit them only outside bank zero.
    phase = 3 if op.address == 0 else 2 if bank0 and common else 1 if common and op.size == SECTOR else 0
    return phase, bank0, op.address


def make_plan(before: bytes, target: bytes, *, policy="sector", protected=(), recovery=False) -> Plan:
    """Only erase changed sectors. Never widen a partial block or restore neighbours.

    Full image means a complete desired image region, not --full's forced erases.
    Caller regions ADD to the built-in protection; no flag removes protection.
    Recovery always uses sectors, even if block64 was requested.
    """
    if len(before) != FLASH:
        raise ValueError("current snapshot must be exactly one full flash")
    if not target or len(target) % SECTOR or len(target) > CODE_END:
        raise ValueError("target must contain whole sectors and end before bank 15")
    if policy not in POLICIES:
        raise ValueError("unknown erase policy")
    regions = tuple(sorted(set(DEFAULT_PROTECTED + tuple(protected)), key=lambda r: (r.start, r.end, r.name)))
    if any(not 0 <= r.start < r.end <= FLASH for r in regions):
        raise ValueError("invalid protected range")
    changed = tuple(i for i in range(len(target) // SECTOR)
                    if before[i * SECTOR:(i + 1) * SECTOR] != target[i * SECTOR:(i + 1) * SECTOR])
    for i in changed:
        for r in regions:
            if i * SECTOR < r.end and r.start < (i + 1) * SECTOR:
                raise ValueError(f"changed sector {i:#x} intersects protected {r.name}")
    remaining = set(changed)
    operations = []
    for addr in range(BLOCK, len(target) - BLOCK + 1, BLOCK):
        members = set(range(addr // SECTOR, (addr + BLOCK) // SECTOR))
        if policy == "block64" and not recovery and members <= remaining:
            operations.append(Erase(addr, BLOCK))
            remaining -= members
    operations.extend(Erase(i * SECTOR) for i in remaining)
    return Plan(digest(before), digest(target), len(target), changed, tuple(sorted(operations, key=_order)),
                regions, "sector" if recovery else policy)


def preserved_digest(data: bytes, changed: tuple[int, ...]) -> str:
    """Hash every byte outside the original authorised erase set, with addresses."""
    mutable = set(changed)
    h = hashlib.sha256()
    for i in range(FLASH_SECTORS):
        if i not in mutable:
            h.update(i.to_bytes(4, "big"))
            h.update(data[i * SECTOR:(i + 1) * SECTOR])
    return h.hexdigest()


class Journal:
    """Host-only intent record. Never overwrite the existing flash-state or recovery files.

    Caller must hold the per-unit lock. Existing malformed records fail closed.
    Atomic rename plus file and directory fsync before the first erase of a unit.
    """
    def __init__(self, path: Path, serial: str):
        self.path, self.serial = Path(path), serial

    def load(self) -> dict | None:
        if not self.path.exists():
            return None
        return json.loads(self.path.read_text())

    def save(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(record, f, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            dirfd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


class VerificationError(RuntimeError):
    pass


def _read(backend, address: int, size: int) -> bytes:
    data = backend.read_flash(address, size)
    if len(data) != size:
        raise VerificationError(f"short read at {address:#x}")
    return data


def _blank(backend, op: Erase) -> None:
    if _read(backend, op.address, op.size) != b"\xff" * op.size:
        raise VerificationError(f"not blank after erase at {op.address:#x}")


def _program_verify(backend, address: int, want: bytes) -> None:
    if want != b"\xff" * SECTOR:
        backend.program_sector(address, want)
    # Preserve the existing reread guard against transient read-path errors.
    if _read(backend, address, SECTOR) != want and _read(backend, address, SECTOR) != want:
        raise VerificationError(f"verify failed at {address:#x}")


def execute(plan: Plan, target: bytes, backend, journal: Journal, *, allow_write=False, stop=lambda: False) -> bool:
    """Injectable block-at-a-time prototype. True means fully verified; False is a safe stop.

    backend.erase must return only after engine-idle AND WIP-clear, raising on
    timeout. There is no reset, reprotect, debug-link or transport-opening API.
    Blank/verify failures repair individual sectors; an uncertain erase or bus
    failure stops immediately, leaving intent persisted. Never replay a block
    on resume: reread and replan remaining differences using sector erases.
    """
    if not allow_write:
        raise PermissionError("execution requires allow_write=True")
    if digest(target) != plan.target_sha256 or len(target) != plan.image_size:
        raise ValueError("target does not match plan")
    # Validate the supplied plan's coverage before consulting the backend.
    covered = [i for op in plan.operations for i in op.sectors]
    if sorted(covered) != list(plan.changed) or len(covered) != len(set(covered)):
        raise ValueError("invalid plan coverage")
    if any(op.size not in (SECTOR, BLOCK) or op.address % op.size or
           op.address < 0 or op.address + op.size > plan.image_size or
           (op.size == BLOCK and (op.address == 0 or plan.policy != "block64"))
           for op in plan.operations):
        raise ValueError("invalid erase operation")
    record = journal.load()
    fingerprint = digest(json.dumps(plan.to_dict(), sort_keys=True).encode())
    if record is not None and (record.get("version") != VERSION or record.get("serial") != journal.serial or
                               record.get("plan") != fingerprint):
        raise ValueError("journal belongs to another target, unit or plan")
    current = _read(backend, 0, FLASH)
    if current != _read(backend, 0, FLASH):
        raise VerificationError("unstable current snapshot")
    if record is None:
        if digest(current) != plan.before_sha256:
            raise ValueError("stale plan: current flash changed")
        # Recreate and compare to prevent forged protected ranges/erase sets.
        checked = make_plan(current, target, policy=plan.policy, protected=plan.protected)
        if checked != plan:
            raise ValueError("plan failed safety validation")
        record = {"version": VERSION, "serial": journal.serial, "plan": fingerprint,
                  "source": "write-in-progress", "unknown": [], "verified": [],
                  "preserved_sha256": preserved_digest(current, plan.changed)}
        active = plan
    else:
        if preserved_digest(current, plan.changed) != record.get("preserved_sha256"):
            raise VerificationError("preserved data changed since original plan")
        active = make_plan(current, target, policy="sector", protected=plan.protected, recovery=True)
        if not set(active.changed) <= set(plan.changed):
            raise VerificationError("a previously unchanged target sector changed")
    journal.save(record)  # Fail closed before ANY erase, including resumed operations.
    try:
        for op in active.operations:
            if stop():
                return False
            members = list(op.sectors)
            record["source"] = "write-in-progress"
            record["unknown"] = sorted(set(record["unknown"]) | set(members))
            record["verified"] = sorted(set(record["verified"]) - set(members))
            journal.save(record)  # All 16 sectors unknown durably BEFORE a block erase.
            backend.erase(op)
            try:
                _blank(backend, op)
                blank = True
            except VerificationError:
                blank = False
            checkpoint_error = None
            for i in members:
                address, want = i * SECTOR, target[i * SECTOR:(i + 1) * SECTOR]
                try:
                    if not blank:
                        raise VerificationError("block blank check failed; repair sector")
                    _program_verify(backend, address, want)
                except VerificationError:
                    for attempt in range(RETRIES):
                        # No block retries: previously verified neighbours survive.
                        repair = Erase(address)
                        backend.erase(repair)
                        try:
                            _blank(backend, repair)
                            _program_verify(backend, address, want)
                            break
                        except VerificationError:
                            if attempt == RETRIES - 1:
                                raise
                record["unknown"] = [x for x in record["unknown"] if x != i]
                record["verified"] = sorted(set(record["verified"]) | {i})
                try:
                    journal.save(record)
                except OSError as e:
                    # Finish the already-erased block despite a storage failure.
                    checkpoint_error = e
            if checkpoint_error is not None:
                raise checkpoint_error  # Never erase the next unit without a checkpoint.
        final = _read(backend, 0, FLASH)
        if final[:len(target)] != target or preserved_digest(final, plan.changed) != record["preserved_sha256"]:
            record["unknown"] = list(plan.changed)
            raise VerificationError("final image/preserved-region verification failed")
        record.update(source="write", unknown=[], verified=list(plan.changed))
        journal.save(record)
        return True
    except BaseException:
        record["source"] = "write-failed"
        try:
            journal.save(record)
        except OSError:
            pass  # The last durable erase intent is conservative; preserve the original exception.
        raise


def estimate(plan: Plan, *, command_ms=0.0) -> dict:
    """Illustrative erase-only model, not a prediction of wall-clock flashing time.

    command_ms is measured fixed setup/WREN/erase/status overhead per erase unit,
    excluding silicon busy latency. Polling within busy time must not be counted twice.
    MX25L8006E v1.6 Table 13: tSE 40/200 ms, tBE 400/2000 ms typical/max.
    """
    if command_ms < 0:
        raise ValueError("command overhead cannot be negative")
    blocks = sum(op.size == BLOCK for op in plan.operations)
    sectors = len(plan.operations) - blocks
    n = len(plan.changed)
    return {"changed_sectors": n, "blocks64": blocks, "sector_erases": sectors,
            "erase_commands": len(plan.operations), "saved_commands": n - len(plan.operations),
            "sector_latency_typ_s": n * .040, "sector_latency_max_s": n * .200,
            "hybrid_latency_typ_s": blocks * .400 + sectors * .040,
            "hybrid_latency_max_s": blocks * 2.000 + sectors * .200,
            "command_overhead_saving_s": (n - len(plan.operations)) * command_ms / 1000}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("current", type=Path, help="local full-flash snapshot; never read a device")
    p.add_argument("target", type=Path)
    p.add_argument("--erase-policy", choices=POLICIES, default="sector")
    p.add_argument("--recovery", action="store_true")
    p.add_argument("--protect", action="append", default=[], metavar="START:END:NAME")
    p.add_argument("--command-ms", type=float, default=0)
    o = p.parse_args()
    try:
        regions = tuple(Region(int(a, 0), int(b, 0), name) for a, b, name in (r.split(":", 2) for r in o.protect))
        plan = make_plan(o.current.read_bytes(), o.target.read_bytes(), policy=o.erase_policy,
                         protected=regions, recovery=o.recovery)
        print(json.dumps({"plan": plan.to_dict(), "estimate": estimate(plan, command_ms=o.command_ms)}, indent=2))
    except ValueError as e:
        p.error(str(e))


if __name__ == "__main__":
    main()
