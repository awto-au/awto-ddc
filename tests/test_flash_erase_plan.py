"""64 KiB block erase (#393): planner rules and the flasher on a fake 1 MiB flash incl. an interrupted block erase. No hardware.

Run: pytest tests/test_flash_erase_plan.py -q
"""
from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flash_erase_plan as EP
import flash_state as S
import rtd_flash_image as I
import rtd_flash_sector as F
from test_flash_incremental import SENTINEL, FakeIsp

SECTOR, PER, N = 4096, EP.PER, 48          # 3 banks


@pytest.fixture(autouse=True)
def _log():
    F.LOG = open(os.devnull, "w")  # noqa: SIM115 - test-lifetime null sink
    yield


def image(seed=1, blank=(), n=N):
    r = random.Random(seed)
    b = bytearray(r.getrandbits(8) for _ in range(n * SECTOR))
    for i in blank:
        b[i * SECTOR:(i + 1) * SECTOR] = b"\xff" * SECTOR
    return bytes(b)


class BlockIsp(FakeIsp):
    def __init__(self, **kw):
        super().__init__(**kw)
        for s in range(24, 48):                  # FakeIsp's sentinel tail starts at its NIMG=24: this image is 48 sectors
            self.flash[s * SECTOR:(s + 1) * SECTOR] = b"\xff" * SECTOR
        for s in range(N, 256):
            self.flash[s * SECTOR:(s + 1) * SECTOR] = SENTINEL
        self.blocks: list[int] = []
        self.fail_block = 0                       # raise TimeoutError this many times from erase_block
        self.die_after = None                     # erase_block clears 8 sectors then raises KeyboardInterrupt (power cut)
        self.short_once = False                   # first block erase leaves sector 3 of the block un-erased

    def erase_block(self, addr):
        self.blocks.append(addr)
        if self.fail_block:
            self.fail_block -= 1
            raise TimeoutError("block erase: engine busy")
        n = 8 if self.die_after else PER
        self.flash[addr:addr + n * SECTOR] = b"\xff" * (n * SECTOR)
        if self.die_after:
            raise KeyboardInterrupt
        if self.short_once:
            self.short_once = False
            self.flash[addr + 3 * SECTOR] = 0x00

    def flash_crc(self, addr, n):
        return super().flash_crc(addr, n)


def opts(tmp_path, **kw):
    return I.Opts(serial="AWT0", write=True, no_backup=True, manifest=tmp_path / "AWT0-flash-state.json",
                  backup_dir=tmp_path / "bk", seed=7, tag="t", commit="abc", **kw)


# ---- planner -------------------------------------------------------------------------------------------------

def test_block_when_all_sixteen_rewritten_never_bank_zero():
    img = image()
    assert EP.plan_blocks(img, range(N)) == [1, 2]            # bank 0 never, banks 1 and 2 qualify


def test_policy_sector_recovery_and_uncalibrated_crc_give_no_blocks():
    img = image()
    assert EP.plan_blocks(img, range(N), policy="sector") == []
    assert EP.plan_blocks(img, range(N), recovery=True) == []
    assert EP.plan_blocks(img, range(N), crc_ok=False) == []
    with pytest.raises(ValueError):
        EP.plan_blocks(img, range(N), policy="nope")


def test_unchanged_nonblank_member_disqualifies_the_block():
    img = image()
    diff = [i for i in range(N) if i != 20]                    # sector 20 (bank 1) unchanged and not blank
    assert EP.plan_blocks(img, diff) == [2]


def test_unchanged_blank_member_qualifies_looser_rule():
    img = image(blank=(20, 21))
    diff = [i for i in range(N) if i not in (20, 21)]          # unchanged and blank in the target: the erase keeps it blank
    assert EP.plan_blocks(img, diff) == [1, 2]


def test_blank_target_that_changes_counts_as_rewritten():
    img = image(blank=(20,))
    assert EP.plan_blocks(img, range(N)) == [1, 2]


def test_min_diff_reserved_volatile_and_image_edge():
    img = image()
    assert EP.plan_blocks(img, [16, 17, 18]) == []             # 3 < MIN_DIFF, rest of the block not blank
    img2 = image(blank=tuple(range(20, 32)))
    assert EP.plan_blocks(img2, [16, 17, 18, 19]) == [1]
    assert EP.plan_blocks(img2, [16, 17, 18, 19], volatile=[25]) == []
    assert EP.plan_blocks(img2, [16, 17, 18, 19], protected=((0x10000 + 7 * SECTOR, 16),)) == []
    assert EP.plan_blocks(image(n=40), range(40)) == [1]       # block 2 would run past the image


# ---- flasher on the fake flash -------------------------------------------------------------------------------

@pytest.mark.parametrize("per_sector", [True, False])
def test_full_flash_uses_blocks_for_banks_1_2_and_sectors_for_bank_0(tmp_path, per_sector):
    img, isp = image(), BlockIsp()
    assert I.flash(isp, img, opts(tmp_path, per_sector=per_sector)) == 0
    assert sorted(isp.blocks) == [0x10000, 0x20000]
    assert sorted(a // SECTOR for a in isp.erased) == list(range(PER))   # bank 0 by sectors
    assert bytes(isp.flash[:len(img)]) == img
    for s in range(N, 256):
        assert bytes(isp.flash[s * SECTOR:(s + 1) * SECTOR]) == SENTINEL


def test_sector_policy_never_erases_a_block(tmp_path):
    img, isp = image(), BlockIsp()
    assert I.flash(isp, img, opts(tmp_path, erase_policy="sector")) == 0
    assert isp.blocks == [] and len(isp.erased) == N


def test_delta_flash_keeps_sector_erases_and_untouched_sectors(tmp_path):
    img, isp = image(), BlockIsp()
    I.flash(isp, img, opts(tmp_path))
    new = bytearray(img)
    for s in (3, 20, 40):
        new[s * SECTOR] ^= 0xFF
    isp.blocks.clear()
    isp.erased.clear()
    assert I.flash(isp, bytes(new), opts(tmp_path, per_sector=True)) == 0
    assert isp.blocks == [] and sorted(a // SECTOR for a in isp.erased) == [3, 20, 40]


def test_block_with_blank_neighbours_is_erased_as_a_block_and_blanks_stay_blank(tmp_path):
    img = image(blank=(20, 21))
    isp = BlockIsp()
    I.flash(isp, image(seed=2, blank=(20, 21)), opts(tmp_path))   # device holds another image with the same blank sectors
    isp.blocks.clear()
    assert I.flash(isp, img, opts(tmp_path, per_sector=True)) == 0
    assert 0x10000 in isp.blocks
    assert bytes(isp.flash[:len(img)]) == img


def test_failing_block_erase_falls_back_to_sector_erases(tmp_path):
    img, isp = image(), BlockIsp()
    isp.fail_block = I.SECTOR_TRIES                              # the first block: every try times out
    assert I.flash(isp, img, opts(tmp_path, per_sector=True)) == 0
    assert bytes(isp.flash[:len(img)]) == img
    assert len(isp.blocks) == I.SECTOR_TRIES + 1                 # then the next block went through
    assert sorted(a // SECTOR for a in isp.erased if a // SECTOR in range(16, 32)) == list(range(16, 32))


def test_short_block_erase_is_caught_by_the_block_blank_check_and_retried(tmp_path):
    img, isp = image(), BlockIsp()
    isp.short_once = True
    assert I.flash(isp, img, opts(tmp_path, per_sector=True)) == 0
    assert bytes(isp.flash[:len(img)]) == img
    assert len(isp.blocks) == 3                                  # block 1 twice, block 2 once


def test_interrupted_block_erase_is_finished_by_the_rerun_with_sector_erases(tmp_path):
    img, isp = image(), BlockIsp()
    isp.die_after = True                                         # power cut half way through a block erase
    with pytest.raises(KeyboardInterrupt):
        I.flash(isp, img, opts(tmp_path, per_sector=True))
    st = S.FlashState.load(tmp_path / "AWT0-flash-state.json", "AWT0")
    assert st.source == "write-failed"
    assert all(st.sectors[i] is None for i in range(N))          # every sector of the interrupted run is unknown
    isp.die_after = None
    isp.blocks.clear()
    isp.erased.clear()
    assert I.flash(isp, img, opts(tmp_path, per_sector=True)) == 0
    assert isp.blocks == []                                      # recovery: sector erases only, never a block replay
    assert bytes(isp.flash[:len(img)]) == img
    for s in range(N, 256):
        assert bytes(isp.flash[s * SECTOR:(s + 1) * SECTOR]) == SENTINEL
