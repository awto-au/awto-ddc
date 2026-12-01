"""Offline tests for the NVIDIA I2C-over-AUX lean page path and the per-session engine ops (#380). No hardware.

Counting fake bus = the AuxRtd model of test_flash_aux_fast (messages per I2C_RDWR counted per kind).
Run: pytest tests/test_flash_nvidia_lean.py -q
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import i2cbus
import rtd_flash_image as I
import rtd_flash_sector as F
from test_flash_aux_fast import BASE, PAGE, SECTOR, AuxRtd, page


@pytest.fixture(autouse=True)
def _nv(monkeypatch):
    F.LOG = open(os.devnull, "w")  # noqa: SIM115 - test-lifetime null sink
    I.LOG = F.LOG
    monkeypatch.setattr(i2cbus, "adapter_name", lambda bus: "NVIDIA i2c adapter 6 at 1:00.0")
    monkeypatch.setattr(F, "T_PP_MAX", 0.0)


class Counting(AuxRtd):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.msgs = 0
        self.ioctls = 0
        self.sizes = []

    def _xfer(self, msgs):
        self.ioctls += 1
        self.msgs += len(msgs)
        self.sizes += [m.len for m in msgs]
        super()._xfer(msgs)


def test_probe_needs_nvidia_flag_and_autoincrement():
    assert not Counting().enable_aux_fast()                     # NVIDIA name without the flag: not an AUX adapter
    r = Counting()
    assert r.enable_aux_fast(nvidia=True) and r.aux_split == 128
    r = Counting(inc=False)
    assert not r.enable_aux_fast(nvidia=True) and r.aux_split == 0


def test_page_is_four_messages_and_lands():
    r = Counting()
    r.enable_aux_fast(nvidia=True)
    r.program_setup()
    r.program_page(BASE, page(9))                               # first page of a sector: one ready poll (2 messages)
    r.msgs = r.ioctls = 0
    r.sizes.clear()
    pg = page(1)
    r.program_page(BASE + PAGE, pg)
    assert bytes(r.m.flash[PAGE:2 * PAGE]) == pg
    assert r.msgs == 4 and r.ioctls == 2                        # stage + 2 x data in one ioctl, start in its own
    assert r.sizes[:3] == [3, 129, 129] and max(r.sizes) <= 256  # NVIDIA RM cap per message


def test_sector_of_pages_messages_and_idle_poll():
    r = Counting()
    r.enable_aux_fast(nvidia=True)
    r.program_setup()
    r.msgs = 0
    sec = b"".join(page(i) for i in range(SECTOR // PAGE))
    for off in range(0, SECTOR, PAGE):
        r.program_page(BASE + off, sec[off:off + PAGE])
    r.finish_pages()
    assert bytes(r.m.flash) == sec
    assert r.msgs == 2 + 16 * 4 + 2                             # start poll + 16 pages + end idle poll
    r.msgs = 0
    r.finish_pages()
    assert r.msgs == 0                                          # nothing kicked: no poll


def test_tpp_wait_between_kick_and_next_op(monkeypatch):
    monkeypatch.setattr(F, "T_PP_MAX", 0.02)
    r = Counting()
    r.enable_aux_fast(nvidia=True)
    r.program_setup()
    r.program_page(BASE, page(1))
    import time
    t = time.monotonic()
    r.program_page(BASE + PAGE, page(2))
    assert time.monotonic() - t >= 0.015                         # waited tPP max since the kick before the next load


def test_nak_falls_back_to_0x4a_burst_for_the_sector():
    r = Counting(nak_data_byte=100)                             # NAK mid data message
    r.enable_aux_fast(nvidia=True)
    r.program_setup()
    with pytest.raises(RuntimeError, match="aux-fast write failed"):
        r.program_page(BASE, page())
    assert r._legacy_sector == BASE and r._kick_t is None
    r.m.flash[:] = b"\xff" * SECTOR
    pg = page(3)
    r.program_setup()
    r.program_page(BASE, pg)
    assert bytes(r.m.flash[:PAGE]) == pg


def test_engine_ops_once_per_session_and_again_after_error():
    r = Counting()
    r.m.sr = 0x00
    I.erase_sector(r, BASE)
    first = r.m.regs.get(0x62), r.m.regs.get(0x6E)
    assert first == (0x06, 0x05) and r._engine_ok
    r.m.regs.pop(0x62)
    I.erase_sector(r, BASE)
    assert 0x62 not in r.m.regs                                 # not rewritten: once per session
    I.engine_unsure(r)
    I.erase_sector(r, BASE)
    assert r.m.regs[0x62] == 0x06


def test_erase_has_no_wip_poll_unless_asked():
    r = Counting()
    I.engine_setup(r)
    r.msgs = 0
    I.erase_sector(r, BASE)
    lean = r.msgs
    r.msgs = 0
    I.erase_sector(r, BASE, wip=True)
    assert r.msgs - lean == 5 + 2                                # one status(): 3 writes + engine poll + result read (idx + read each)


def test_blank_check_off_by_default(monkeypatch):
    assert I.BLANK_CHECK is False
    r = Counting()
    r.m.sr = 0x00
    r.enable_aux_fast(nvidia=True)
    calls = []
    monkeypatch.setattr(r, "flash_crc", lambda a, n: (calls.append((a, n)), S_CRC)[1])
    monkeypatch.setattr(I, "program_verify", lambda *a: None)
    I._write_sector(r, BASE, b"\xff" * SECTOR, True)
    assert calls == []
    monkeypatch.setattr(I, "BLANK_CHECK", True)
    I._write_sector(r, BASE, b"\xff" * SECTOR, True)
    assert calls == [(BASE, SECTOR)]


S_CRC = I.BLANK_CRC


def test_sector_fixed_messages_match_projection_constants():
    """erase + program_setup + pages + end poll + CRC verify, without the pages: the (writes, reads) of SECTOR_MSGS_AUX
    (a register read is 2 messages)."""
    r = Counting()
    r.m.sr = 0x00
    r.enable_aux_fast(nvidia=True)
    I.engine_setup(r)
    r.m.flash[:] = b"\xff" * SECTOR
    new = b"\xaa" * PAGE + b"\xff" * (SECTOR - PAGE)
    r.msgs = 0
    I.erase_sector(r, BASE)
    r.program_setup()
    r.program_page(BASE, new[:PAGE])
    r.finish_pages()
    fixed = r.msgs - 4 + 7                                      # minus the page's 4 messages; + CRC verify (3 writes, 2 reads) not modelled
    w, rd = I.SECTOR_MSGS_AUX
    assert abs(fixed - (w + 2 * rd)) <= 8, (fixed, w + 2 * rd)


def test_latency_probe_runs_on_the_fake_bus():
    r = Counting()
    r.enable_aux_fast(nvidia=True)
    I.latency_probe(r, n=2)
