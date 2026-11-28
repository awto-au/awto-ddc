"""Injected RTD backend for the #393 offline execution prototype. No CLI/session opener.

Caller must supply an owned, halted, unprotected, JEDEC-checked Rtd session,
with stable reads and the existing debug interlock. No reset on any error.
Facts: RTD2795T-CG regdb, #383 decoded ISP facts, MX25L8006E v1.6 Table 13.
"""
from __future__ import annotations

import time

import flash_erase_plan as P
import rtd_flash_sector as F

# ISP 0x4A register numbers are the low byte of the FFxx regdb addresses.
COMMON_INST_EN = 0x60
COMMON_OP_CODE = 0x61
FLASH_PROG_ISP0 = 0x64
ERASE_SETUP = (F.T_ERASE << 5) | (3 << 3)
COMMON_INST_GO = 1
OP_ERASE_64K = 0xD8
T_BLOCK_LIMIT = 2.5  # 1.25 * datasheet tBE max (2 s), separately for engine/WIP.


class RtdBackend:
    """No hardware is opened by construction. Metrics split engine and WIP waits.

    Uses full readback blank/verify in P.execute. Existing byte fallback in
    Rtd.program_page is retained. Any transport/engine timeout propagates.
    """
    def __init__(self, isp):
        self.isp = isp
        self.events = []

    def read_flash(self, address, size):
        return self.isp.read_flash(address, size)

    def erase(self, op: P.Erase) -> None:
        if op.size not in (F.SECTOR, P.BLOCK) or op.address % op.size or not 0 <= op.address < P.CODE_END \
                or op.address + op.size > P.CODE_END:
            raise ValueError("unsupported/unaligned/out-of-code erase")
        if op.size == P.BLOCK and op.address == 0:
            raise ValueError("bank-zero block erase is forbidden")
        t0 = time.monotonic()
        for ops in F.ENGINE_OPS:
            self.isp.write(*ops)
        self.isp.write_enable()  # Retain standalone WREN and its WEL/status check.
        setup = time.monotonic()
        limit = F.T_ERASE_LIMIT if op.size == F.SECTOR else T_BLOCK_LIMIT
        if op.size == F.SECTOR:
            self.isp.erase_sector(op.address)  # Includes engine-idle polling.
        else:
            self.isp.write_regs(FLASH_PROG_ISP0, list(op.address.to_bytes(3, "big")))
            self.isp.write(COMMON_INST_EN, ERASE_SETUP)
            self.isp.write(COMMON_OP_CODE, OP_ERASE_64K)
            self.isp.write(COMMON_INST_EN, ERASE_SETUP | COMMON_INST_GO)
            self.isp.wait_engine(f"block erase {op.address:#x}", limit)
        engine = time.monotonic()
        self.isp.wait_wip(f"erase {op.address:#x}", limit)
        done = time.monotonic()
        self.events.append({"address": op.address, "size": op.size, "setup_s": setup - t0,
                            "engine_s": engine - setup, "wip_s": done - engine, "total_s": done - t0})

    def program_sector(self, address, data):
        if address % F.SECTOR or len(data) != F.SECTOR or not 0 <= address < P.CODE_END:
            raise ValueError("program requires one aligned sector")
        self.isp.program_setup()
        try:
            for offset in range(0, F.SECTOR, F.PAGE):
                page = data[offset:offset + F.PAGE]
                if page != b"\xff" * F.PAGE:
                    self.isp.program_page(address + offset, page)
        except RuntimeError as error:
            # Rtd marks failed AUX/burst sectors for its existing lower-level
            # fallback, then raises. Only offer a sector redo after both idle
            # checks succeed. A timeout or transport exception still aborts.
            self.isp.wait_engine(f"program retry {address:#x}", F.T_PROG_LIMIT)
            self.isp.wait_wip(f"program retry {address:#x}", F.T_PROG_LIMIT)
            raise P.VerificationError(str(error)) from error
