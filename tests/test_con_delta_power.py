"""#411: applied power edges, not periodic samples or a transition log written before the action."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import con_delta_sim as C
import con_wrap_sim as W

PWR_ADDR, MODE_ADDR = 0xE100, 0xE200
NORMAL, SAVING, OFF = 0x22, 0x33, 0x11  # SDK byte: applied status high nibble, requested target low nibble


class Memory:
    def __init__(self):
        self.cells = {PWR_ADDR: NORMAL}

    def rd(self, addr):
        return bytes([self.cells.get(addr, 0)])


class Scenario(C.PowerSim):
    """A bus wait may execute past the whole SAVING visit, as in the two #411 layouts."""
    def __init__(self, writes, *, start=0, step=50, set_ms=0):
        self.power_events, self.results, self.samples = [], [], []
        self.time, self.step, self.pending = start, step, list(writes)
        self.m = Memory()
        self.a_pwr = PWR_ADDR
        self.watch = C.StateWatch(self, PWR_ADDR, MODE_ADDR)
        self.watch.init(self.m)
        self.bus = SimpleNamespace(now=lambda: self.time / 1000, _t2=lambda: self.time, wait=self.wait)
        self.mccs = SimpleNamespace(set=lambda vcp, value: self.advance(self.time + set_ms))

    def advance(self, end):
        while self.pending and self.pending[0][0] <= end:
            self.time, addr, value = self.pending.pop(0)
            self.m.cells[addr] = value
            self.watch.on_write(self.m, addr)
        self.time = end

    def wait(self, sec):
        self.advance(self.time + max(round(sec * 1000), self.step))
        self.samples.append(self.m.rd(PWR_ADDR)[0] >> 4)

    def check(self, ok, what, detail=""):
        self.results.append((ok, what, detail))

    def cmd(self, cmd):
        assert cmd == W.K_SOURCE


def writes(*events):
    return [(ms, PWR_ADDR, value) for ms, value in events]


@pytest.mark.parametrize("offset", [0, 4])
@pytest.mark.parametrize("step", [50, 1000])
def test_issue_411_190ms_visit_survives_layout_and_sampling_alignment(offset, step):
    s = Scenario(writes((12419 + offset, SAVING), (12609 + offset, NORMAL)), start=11177 + offset, step=step)
    C.power_save_wake(s)
    assert all(ok for ok, _, _ in s.results), s.results
    assert s.power_events == [(12419 + offset, W.PWR_NORMAL, W.PWR_SAVING),
                              (12609 + offset, W.PWR_SAVING, W.PWR_NORMAL)]
    if step == 1000:
        assert W.PWR_SAVING not in s.samples  # the original sampled predicate would fail


def test_transition_during_ddc_set_is_not_lost():
    s = Scenario(writes((100, SAVING), (290, NORMAL)), set_ms=500)
    C.power_save_wake(s)
    assert all(ok for ok, _, _ in s.results), s.results
    assert not s.samples  # both writes happened before the first until()


@pytest.mark.parametrize("events", [[], [(100, 0x23)], [(100, OFF)], [(100, OFF), (200, SAVING), (390, NORMAL)],
                                    [(3001, SAVING), (3191, NORMAL)]])
def test_absent_target_only_wrong_order_or_late_saving_fails(events):
    s = Scenario(writes(*events), step=1000)
    s.logged = lambda _: True  # even a plausible or stale transition log cannot substitute for the applied status
    C.power_save_wake(s)
    assert not s.results[0][0], s.results


@pytest.mark.parametrize("wake_ms", [None, 6501])
def test_absent_or_late_return_to_normal_fails(wake_ms):
    events = [(100, SAVING)] + ([] if wake_ms is None else [(wake_ms, NORMAL)])
    s = Scenario(writes(*events), step=1000)
    C.power_save_wake(s)
    assert s.results[0][0] and not s.results[1][0], s.results


def test_target_and_mode_writes_do_not_count_as_status_edges():
    s = Scenario([(10, PWR_ADDR, 0x23), (20, MODE_ADDR, 6), (30, MODE_ADDR + 1, 0x10),
                  (100, PWR_ADDR, SAVING), (290, PWR_ADDR, NORMAL)], step=1000)
    C.power_save_wake(s)
    assert all(ok for ok, _, _ in s.results), s.results
    assert len(s.power_events) == 2


@pytest.mark.parametrize("extra", [OFF, SAVING])
def test_wrong_state_after_an_apparently_valid_cycle_fails(extra):
    s = Scenario(writes((100, SAVING), (290, NORMAL), (300, extra)), step=1000)
    C.power_save_wake(s)
    assert s.results[0][0] and not s.results[1][0], s.results


@pytest.mark.parametrize("pwr,mode", [(PWR_ADDR, MODE_ADDR), (0xD780, 0xF000)])
@pytest.mark.parametrize("chunk", [1, 1000])
def test_fastcore_write_hooks_and_map_relocation(tmp_path, monkeypatch, pwr, mode, chunk):
    """Real MOVX instructions and StateWatch registration, with two symbol layouts; no full firmware image needed."""
    import fastmachine as F

    mapp = tmp_path / "power.map"
    mapp.write_text(f"D:   {pwr:08X}  _isr_g_stPowerInfo\nD:   {mode:08X}  _isr_g_stModeInfo\n")
    img = bytearray(0x10000)
    code = bytearray()
    for addr, value in [(pwr, NORMAL), (pwr, 0x23), (mode, 6), (pwr, SAVING), (pwr, NORMAL)]:
        code += bytes([0x90, addr >> 8, addr & 255, 0x74, value, 0xF0])  # MOV DPTR,#addr; MOV A,#value; MOVX @DPTR,A
    code += b"\x80\xfe"  # SJMP $
    img[:len(code)] = code

    def parent_init(self, binp, mapp, *, devs):
        self.m = F.FastMachine(bytes(img), mapp, "power-watch-test", devs=devs, ret_pc=0)
        self.bus = SimpleNamespace(_t2=lambda: self.m.p.instr)

    monkeypatch.setattr(W.Sim, "__init__", parent_init)
    s = C.PowerSim(tmp_path / "unused.bin", mapp)
    try:
        for _ in range(1000 // chunk):
            s.m.run(chunk)
        assert [e[1:] for e in s.power_events] == [(0, W.PWR_NORMAL), (W.PWR_NORMAL, W.PWR_SAVING), (W.PWR_SAVING, W.PWR_NORMAL)]
        assert [e[0] for e in s.power_events] == sorted(e[0] for e in s.power_events)
        assert s.m.rd(pwr)[0] >> 4 == W.PWR_NORMAL
    finally:
        s.m.close()
