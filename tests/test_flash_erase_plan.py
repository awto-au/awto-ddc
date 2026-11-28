"""#393 offline planner, interrupted NOR operations and RTD register trace tests."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flash_erase_plan as P
import rtd_block_erase as R


class Nor:
    def __init__(self, current):
        self.flash = bytearray(current)
        self.erases, self.programs = [], []
        self.fail_at = None
        self.corrupt = set()
        self.corrupt_once = set()
        self.missed_erase = set()
        self.stop_requested = False

    def read_flash(self, address, size):
        return bytes(self.flash[address:address + size])

    def erase(self, op):
        self.erases.append(op)
        if op.address in self.missed_erase:
            self.missed_erase.remove(op.address)
            return
        self.flash[op.address:op.address + op.size] = b"\xff" * op.size

    def program_sector(self, address, data):
        self.programs.append(address)
        if address == self.fail_at:
            # Interruption half way through a program, with the rest of a block blank.
            for i, value in enumerate(data[:P.SECTOR // 2]):
                self.flash[address + i] &= value
            raise KeyboardInterrupt("injected interrupted program")
        for i, value in enumerate(data):
            self.flash[address + i] &= value
        if address in self.corrupt or address in self.corrupt_once:
            self.flash[address + 3] ^= 1
            self.corrupt_once.discard(address)


def fixture(n=48, changes=None, policy="block64", **kwargs):
    # Deterministic nonblank target; tail sentinels cover settings and recovery data.
    current = bytes([0xA5]) * P.FLASH
    target = bytearray(current[:n * P.SECTOR])
    for i in (range(n) if changes is None else changes):
        target[i * P.SECTOR:(i + 1) * P.SECTOR] = bytes([i % 97 + 1]) * P.SECTOR
    target = bytes(target)
    return current, target, P.make_plan(current, target, policy=policy, **kwargs)


def journal(tmp_path):
    return P.Journal(tmp_path / "unit3-block-intent.json", "AWT26110003")


def test_default_is_sector_and_block_is_explicit():
    current, target, _ = fixture()
    assert all(op.size == P.SECTOR for op in P.make_plan(current, target).operations)
    plan = P.make_plan(current, target, policy="block64")
    assert [op.address for op in plan.operations if op.size == P.BLOCK] == [P.BLOCK, 2 * P.BLOCK]
    assert plan.operations[-1].address == 0  # reset vector last


@pytest.mark.parametrize("n", [1, 15, 16, 17, 31, 32, 33, 47, 48, 49])
def test_alignment_and_partial_tail_never_widen(n):
    _, _, plan = fixture(n=n)
    covered = [i for op in plan.operations for i in op.sectors]
    assert sorted(covered) == list(range(n))
    assert len(covered) == len(set(covered))
    assert all(op.address % op.size == 0 and op.address + op.size <= n * P.SECTOR for op in plan.operations)
    assert all(op.size == P.SECTOR for op in plan.operations if op.address < P.BLOCK)


def test_one_unchanged_sector_prevents_whole_block_erase():
    _, _, plan = fixture(changes=[i for i in range(48) if i != 23])
    assert P.Erase(P.BLOCK, P.BLOCK) not in plan.operations
    assert 23 not in [i for op in plan.operations for i in op.sectors]
    assert P.Erase(2 * P.BLOCK, P.BLOCK) in plan.operations


def test_sparse_differential_update_uses_only_sectors():
    _, _, plan = fixture(changes=[1, 17, 23, 47])
    assert {op.address for op in plan.operations} == {i * P.SECTOR for i in (1, 17, 23, 47)}
    assert all(op.size == P.SECTOR for op in plan.operations)


@pytest.mark.parametrize("n", [0, 1, P.SECTOR - 1, P.CODE_END + P.SECTOR, P.FLASH])
def test_invalid_target_length_refused(n):
    with pytest.raises(ValueError, match="target"):
        P.make_plan(b"\xff" * P.FLASH, bytes(n))


def test_changed_reserved_message_table_refused():
    current = b"\xff" * P.FLASH
    target = bytearray(current[:P.CODE_END])
    target[P.CM.RESERVED["msg"][0]] = 0
    with pytest.raises(ValueError, match="protected msg"):
        P.make_plan(current, target, policy="block64")


def test_unaligned_protection_protects_entire_intersecting_sector():
    region = P.Region(P.BLOCK + 1, P.BLOCK + 2, "existing recovery data")
    with pytest.raises(ValueError, match="recovery"):
        fixture(protected=(region,))
    _, _, plan = fixture(changes=[i for i in range(48) if i != 16], protected=(region,))
    assert P.Erase(P.BLOCK, P.BLOCK) not in plan.operations


def test_recovery_forces_sector_policy():
    _, _, plan = fixture(recovery=True)
    assert plan.policy == "sector"
    assert all(op.size == P.SECTOR for op in plan.operations)


def test_opt_in_checked_before_backend_or_journal_access(tmp_path):
    _, target, plan = fixture()
    with pytest.raises(PermissionError):
        P.execute(plan, target, object(), journal(tmp_path))
    assert not list(tmp_path.iterdir())


def test_success_preserves_tail_and_settings_and_uses_real_nor(tmp_path):
    current, target, plan = fixture()
    backend, j = Nor(current), journal(tmp_path)
    assert P.execute(plan, target, backend, j, allow_write=True)
    assert backend.flash == target + current[len(target):]
    assert j.load()["source"] == "write" and not j.load()["unknown"]
    assert len(backend.erases) == 18  # two blocks + bank zero's sixteen sectors


def test_durable_intent_covers_entire_block_before_erase(tmp_path):
    current, target, plan = fixture(changes=range(16, 32))
    backend, j = Nor(current), journal(tmp_path)
    original = backend.erase
    def erase(op):
        assert set(j.load()["unknown"]) >= set(op.sectors)
        original(op)
    backend.erase = erase
    assert P.execute(plan, target, backend, j, allow_write=True)


def test_interrupted_block_resume_never_reerases_verified_neighbours(tmp_path):
    current, target, plan = fixture(changes=range(16, 48))
    backend, j = Nor(current), journal(tmp_path)
    backend.fail_at = 19 * P.SECTOR
    with pytest.raises(KeyboardInterrupt):
        P.execute(plan, target, backend, j, allow_write=True)
    record = j.load()
    assert record["source"] == "write-failed"
    assert set(range(19, 32)) <= set(record["unknown"])
    assert set(range(16, 19)) <= set(record["verified"])
    assert backend.erases == [P.Erase(P.BLOCK, P.BLOCK)]
    backend.fail_at = None
    split = len(backend.erases)
    assert P.execute(plan, target, backend, j, allow_write=True)
    resumed = backend.erases[split:]
    assert all(op.size == P.SECTOR for op in resumed)
    assert not any(op.address in {i * P.SECTOR for i in range(16, 19)} for op in resumed)
    assert backend.flash == target + current[len(target):]


def test_interruption_immediately_after_erase_recovers_from_persisted_intent(tmp_path):
    current, target, plan = fixture(changes=range(16, 32))
    backend, j = Nor(current), journal(tmp_path)
    original = backend.erase
    def interrupted(op):
        original(op)
        raise KeyboardInterrupt("after erase")
    backend.erase = interrupted
    with pytest.raises(KeyboardInterrupt):
        P.execute(plan, target, backend, j, allow_write=True)
    assert set(j.load()["unknown"]) == set(range(16, 32))
    backend.erase = original
    assert P.execute(plan, target, backend, j, allow_write=True)
    assert all(op.size == P.SECTOR for op in backend.erases[1:])


def test_soft_stop_finishes_erased_block_and_does_not_erase_next(tmp_path):
    current, target, plan = fixture(changes=range(16, 48))
    backend, j = Nor(current), journal(tmp_path)
    def stop():
        return bool(backend.programs)
    assert not P.execute(plan, target, backend, j, allow_write=True, stop=stop)
    assert len(backend.erases) == 1
    assert len(backend.programs) == 16
    assert j.load()["unknown"] == []
    assert j.load()["source"] == "write-in-progress"


def test_one_verify_failure_repairs_only_failed_sector(tmp_path):
    current, target, plan = fixture(changes=range(16, 32))
    backend, j = Nor(current), journal(tmp_path)
    backend.corrupt_once = {20 * P.SECTOR}
    assert P.execute(plan, target, backend, j, allow_write=True)
    assert backend.erases == [P.Erase(P.BLOCK, P.BLOCK), P.Erase(20 * P.SECTOR)]


def test_persistent_verify_failure_stops_without_claiming_completion(tmp_path):
    current, target, plan = fixture(changes=range(16, 48))
    backend, j = Nor(current), journal(tmp_path)
    backend.corrupt = {20 * P.SECTOR}
    with pytest.raises(P.VerificationError, match="verify failed"):
        P.execute(plan, target, backend, j, allow_write=True)
    assert len(backend.erases) == 1 + P.RETRIES
    assert all(op.address == 20 * P.SECTOR for op in backend.erases[1:])
    assert j.load()["source"] == "write-failed" and 20 in j.load()["unknown"]


def test_missed_block_erase_blank_check_repairs_sectors(tmp_path):
    current, target, plan = fixture(changes=range(16, 32))
    backend, j = Nor(current), journal(tmp_path)
    backend.missed_erase = {P.BLOCK}
    assert P.execute(plan, target, backend, j, allow_write=True)
    assert len(backend.erases) == 17
    assert all(op.size == P.SECTOR for op in backend.erases[1:])


def test_erase_timeout_does_not_attempt_program_or_retry(tmp_path):
    current, target, plan = fixture()
    backend, j = Nor(current), journal(tmp_path)
    def timeout(op):
        raise TimeoutError("WIP still busy")
    backend.erase = timeout
    with pytest.raises(TimeoutError):
        P.execute(plan, target, backend, j, allow_write=True)
    assert backend.programs == []
    assert j.load()["unknown"] == list(range(16, 32))


def test_intent_storage_failure_prevents_erase(tmp_path):
    current, target, plan = fixture()
    backend, j = Nor(current), journal(tmp_path)
    save = j.save
    def full(record):
        if record["unknown"]:
            raise OSError("disk full")
        save(record)
    j.save = full
    with pytest.raises(OSError):
        P.execute(plan, target, backend, j, allow_write=True)
    assert backend.erases == []


def test_checkpoint_failure_finishes_current_block_and_stops(tmp_path):
    current, target, plan = fixture(changes=range(16, 48))
    backend, j = Nor(current), journal(tmp_path)
    save = j.save
    def full(record):
        if backend.programs:
            raise OSError("disk full after first sector")
        save(record)
    j.save = full
    with pytest.raises(OSError):
        P.execute(plan, target, backend, j, allow_write=True)
    assert len(backend.erases) == 1 and len(backend.programs) == 16
    assert j.load()["unknown"] == list(range(16, 32))
    j.save = save
    assert P.execute(plan, target, backend, j, allow_write=True)
    assert P.Erase(P.BLOCK, P.BLOCK) not in backend.erases[1:]


def test_stale_plan_refused_without_erase(tmp_path):
    current, target, plan = fixture()
    backend = Nor(current)
    backend.flash[-1] ^= 1
    with pytest.raises(ValueError, match="stale"):
        P.execute(plan, target, backend, journal(tmp_path), allow_write=True)
    assert backend.erases == []


def test_resume_preservation_failure_refused(tmp_path):
    current, target, plan = fixture(changes=range(16, 48))
    backend, j = Nor(current), journal(tmp_path)
    assert not P.execute(plan, target, backend, j, allow_write=True, stop=lambda: bool(backend.programs))
    backend.flash[-1] ^= 1  # recovery/settings tail changed
    with pytest.raises(P.VerificationError, match="preserved"):
        P.execute(plan, target, backend, j, allow_write=True)
    assert len(backend.erases) == 1


def test_final_verification_detects_late_corruption(tmp_path):
    current, target, plan = fixture(changes=range(16, 32))
    backend, j = Nor(current), journal(tmp_path)
    read = backend.read_flash
    def corrupt_late(address, size):
        if size == P.FLASH and backend.programs:
            backend.flash[17 * P.SECTOR] ^= 1
        return read(address, size)
    backend.read_flash = corrupt_late
    with pytest.raises(P.VerificationError, match="final"):
        P.execute(plan, target, backend, j, allow_write=True)
    assert j.load()["source"] == "write-failed"


def test_wrong_target_or_journal_identity_refused_before_erase(tmp_path):
    current, target, plan = fixture()
    backend, j = Nor(current), journal(tmp_path)
    with pytest.raises(ValueError, match="target"):
        P.execute(plan, bytes(len(target)), backend, j, allow_write=True)
    j.path.write_text(json.dumps({"version": P.VERSION, "serial": "AWT26110002", "plan": "wrong"}))
    with pytest.raises(ValueError, match="another"):
        P.execute(plan, target, backend, j, allow_write=True)
    assert backend.erases == []


def test_typical_175_sector_model_is_explicitly_illustrative():
    # Avoid the fixed reserved message block when making the synthetic delta.
    _, _, plan = fixture(n=224, changes=[i for i in range(192) if i not in range(144, 161)])
    stats = P.estimate(plan, command_ms=5)
    assert stats["changed_sectors"] == 175
    assert stats["saved_commands"] == stats["blocks64"] * 15
    assert stats["command_overhead_saving_s"] == stats["saved_commands"] * .005


class TraceIsp:
    def __init__(self):
        self.calls = []
    def write(self, *args): self.calls.append(("write", *args))
    def write_regs(self, *args): self.calls.append(("write_regs", *args))
    def write_enable(self): self.calls.append(("wren",))
    def wait_engine(self, *args): self.calls.append(("engine", *args))
    def wait_wip(self, *args): self.calls.append(("wip", *args))
    def erase_sector(self, *args): self.calls.append(("sector", *args))
    def program_setup(self): self.calls.append(("program_setup",))
    def program_page(self, *args): self.calls.append(("page", *args))


def test_rtd_block_trace_retains_wren_engine_and_wip():
    isp = TraceIsp()
    backend = R.RtdBackend(isp)
    backend.erase(P.Erase(P.BLOCK, P.BLOCK))
    calls = isp.calls
    assert calls[:len(R.F.ENGINE_OPS)] == [("write", *ops) for ops in R.F.ENGINE_OPS]
    assert calls[-7:] == [("wren",), ("write_regs", R.FLASH_PROG_ISP0, [1, 0, 0]),
                          ("write", R.COMMON_INST_EN, R.ERASE_SETUP),
                          ("write", R.COMMON_OP_CODE, R.OP_ERASE_64K),
                          ("write", R.COMMON_INST_EN, R.ERASE_SETUP | R.COMMON_INST_GO),
                          ("engine", "block erase 0x10000", R.T_BLOCK_LIMIT),
                          ("wip", "erase 0x10000", R.T_BLOCK_LIMIT)]
    assert len(backend.events) == 1 and backend.events[0]["size"] == P.BLOCK


@pytest.mark.parametrize("op", [P.Erase(1), P.Erase(P.BLOCK + P.SECTOR, P.BLOCK),
                                  P.Erase(0, P.BLOCK), P.Erase(P.CODE_END, P.BLOCK),
                                  P.Erase(P.BLOCK, P.BLOCK // 2)])
def test_rtd_backend_rejects_invalid_erase_before_any_writes(op):
    isp = TraceIsp()
    with pytest.raises(ValueError):
        R.RtdBackend(isp).erase(op)
    assert isp.calls == []


def test_rtd_sector_path_and_program_all_ff_skipping():
    isp = TraceIsp()
    backend = R.RtdBackend(isp)
    backend.erase(P.Erase(P.SECTOR))
    assert isp.calls[-2:] == [("sector", P.SECTOR), ("wip", "erase 0x1000", R.F.T_ERASE_LIMIT)]
    backend.program_sector(P.BLOCK, b"\x00" * R.F.PAGE + b"\xff" * (P.SECTOR - R.F.PAGE))
    pages = [call for call in isp.calls if call[0] == "page"]
    assert len(pages) == 1 and pages[0][1] == P.BLOCK


def test_rtd_burst_failure_enters_sector_repair_only_after_idle_checks():
    isp = TraceIsp()
    def failed_page(*args):
        isp._byte_sector = P.BLOCK
        raise RuntimeError("burst failed, redo in byte mode")
    isp.program_page = failed_page
    with pytest.raises(P.VerificationError, match="burst failed"):
        R.RtdBackend(isp).program_sector(P.BLOCK, b"\x00" * P.SECTOR)
    assert isp._byte_sector == P.BLOCK
    assert isp.calls[-2:] == [("engine", "program retry 0x10000", R.F.T_PROG_LIMIT),
                              ("wip", "program retry 0x10000", R.F.T_PROG_LIMIT)]


def test_rtd_stuck_engine_after_burst_does_not_offer_sector_repair():
    isp = TraceIsp()
    def failed_page(*args): raise RuntimeError("burst failed")
    def stuck(*args): raise TimeoutError("engine stuck")
    isp.program_page, isp.wait_engine = failed_page, stuck
    with pytest.raises(TimeoutError, match="engine stuck"):
        R.RtdBackend(isp).program_sector(P.BLOCK, b"\x00" * P.SECTOR)
    assert not any(call[0] == "wip" for call in isp.calls)


def test_all_ff_target_is_still_erased_blank_checked_and_verified(tmp_path):
    current = b"\x00" * P.FLASH
    target = current[:P.BLOCK] + b"\xff" * P.BLOCK
    plan = P.make_plan(current, target, policy="block64")
    backend = Nor(current)
    assert P.execute(plan, target, backend, journal(tmp_path), allow_write=True)
    assert backend.erases == [P.Erase(P.BLOCK, P.BLOCK)] and backend.programs == []
    assert backend.flash == target + current[len(target):]


def test_unstable_current_snapshot_aborts_before_any_erase(tmp_path):
    current, target, plan = fixture()
    backend = Nor(current)
    count = 0
    def unstable(address, size):
        nonlocal count
        count += 1
        return current if count == 1 else bytes(len(current))
    backend.read_flash = unstable
    with pytest.raises(P.VerificationError, match="unstable"):
        P.execute(plan, target, backend, journal(tmp_path), allow_write=True)
    assert backend.erases == []


@pytest.mark.parametrize("stage", ["file-sync", "rename", "directory-sync"])
def test_journal_atomic_failures_before_intent_never_erase(tmp_path, monkeypatch, stage):
    current, target, plan = fixture()
    backend = Nor(current)
    calls = 0
    fsync = P.os.fsync
    def full(*args): raise OSError("injected storage failure")
    def sync(fd):
        nonlocal calls
        calls += 1
        if calls == (1 if stage == "file-sync" else 2):
            full()
        fsync(fd)
    if stage == "rename":
        monkeypatch.setattr(P.os, "replace", full)
    else:
        monkeypatch.setattr(P.os, "fsync", sync)
    with pytest.raises(OSError):
        P.execute(plan, target, backend, journal(tmp_path), allow_write=True)
    assert backend.erases == []
    assert not list(tmp_path.glob("*.json.*"))


def test_cli_is_offline_and_sector_by_default(tmp_path, monkeypatch, capsys):
    current, target, _ = fixture()
    (tmp_path / "current.bin").write_bytes(current)
    (tmp_path / "target.bin").write_bytes(target)
    monkeypatch.setattr(sys, "argv", ["flash_erase_plan.py", str(tmp_path / "current.bin"), str(tmp_path / "target.bin")])
    P.main()
    data = json.loads(capsys.readouterr().out)
    assert data["plan"]["policy"] == "sector" and data["estimate"]["blocks64"] == 0
