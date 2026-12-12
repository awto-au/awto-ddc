"""#498 / #474: the 0xEE reset cuts its own ACK (AMD AUX errno 110): done when the ISP enable bit reads off, failed when it stays on."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import rtd_reset  # noqa: E402


class _Lg:
    def log(self, s):
        pass


class _Isp:
    def __init__(self, reads):
        self.reads = list(reads)

    def read(self, reg):
        v = self.reads.pop(0)
        if isinstance(v, Exception):
            raise v
        return v


def test_dropped_write_reset_done():
    assert rtd_reset._reset_done(_Isp([OSError(5, "io"), OSError(5, "io"), 0x00]), _Lg())


def test_dropped_write_not_reset(monkeypatch):
    monkeypatch.setattr(rtd_reset, "RESET_CHECK_S", 0.05)
    assert not rtd_reset._reset_done(_Isp([0x80] * 100), _Lg())
