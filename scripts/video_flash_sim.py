#!/usr/bin/env python3
"""Flash-in-video pre-validate (test cmd 0x12, stage 3) and scratch-sector write (test cmd 0x13, stage 4) of fw/test/video_flash.c in fw_sim
against a simulated DDR on MCU_DC port B and a simulated SPI flash (awto-ddc#403, offline).

usage: AWTO_SIM_CORE=fast video_flash_sim.py BIN MAP [--image IMG] [--sectors 1] [--case NAME ...]
- Frame = scripts/video_flash_encode.py (plan + memory levels), stored = sent value of the level (full range, as measured on unit 3 / NVIDIA); DDR line order per chip:
  flip (memory line L holds encoded line 1079 - L) or plain; the firmware finds it from the ladder (#405: CAP_M1_ROTATION does not predict it). The real firmware image runs
  the real command; the host reads g_stAwtoVf and the sync ring.
- Cases: clean (flip) | plain (identity) | copy0-record (one record bad in copy 0 -> read from copy 1) | all-copies (one record bad everywhere -> lost) |
  sector-crc (header CRC of one sector wrong) | live (capture not frozen -> refused) | no-ladder (neither line 0 nor line 1079 holds a ladder -> refused) | timeouts (bursts missing -> re-reads, next copy).
- Write cases (test cmd 0x13, flash model = FF60 common instructions + FF78..FF7C port, MX25L8006E BP protection, every erase / program logged):
  w-clean (erase + 16 pages + read-back = the pattern, SR 0 after: block protect off) | w-retry (bad record in copy 0 + burst timeouts in both phases) |
  w-all-bad (record bad in every copy -> lost in the pre-pass, NO erase) | w-guard (one sector that is not the scratch sector -> guard refuses, NO erase / program) |
  w-two (two sectors -> refused before anything) | w-live (not frozen -> refused). Every write case: no erase / program outside the scratch sector.
- Flash mode (Dan 2026-12-02): every write case ends with flash mode off; LED (P3.5, the one LED) toggles per page, on (ok) / slow blink (error)
  for 2 s, then the system state's LED; P3.6 stays low. w-events (last: leaves the sim unplugged): at the erase the D2 cable is pulled and the source goes away (host DPMS off), D3 is
  plugged, DDC/CI VCP D6 = 4 and test cmd 0x3E (POWER key path) arrive, mid-write a SOURCE key (key router): all ignored + logged, the write
  completes, power / mode state unchanged, capture freeze never written. (P3.0 POWER is not driven: the paced key reader needs >= 5 passes.)
- Dual writer (#403, dual_cases): d-a-own / d-b-own / d-a-stale / d-cut1 / d-cut2 by default; d-a-full / d-b-full (each copy rewrites the
  whole image, ~65 s) only by --case (gate vflash_full). Image runs end in a self-reset: the result comes from the next boot (ChipReset model).
Log: tmp/logs/video_flash_sim.log ; exit 1 on a failed check.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import flash_manifest as FM
import fw_sim as FS
import osd_render as R
import sync_log as S
import vf_writer as VW
import video_flash_encode as E
import video_flash_fmt as F
from _log import log_line as _log_line
from _repo import ROOT
from ddc_sim import DdcEngine

LOG = ROOT / "tmp/logs/video_flash_sim.log"
TC_VFLASH = 0x12                                    # RL6449_Project.h AWTO_TC_VFLASH
TC_VFWRITE, TC_VFIMAGE, TC_VFENGINE = 0x13, 0x14, 0x15        # AWTO_TC_VFWRITE / VFIMAGE / VFENGINE
IE = 0xA8                                           # SFR IE: bit 7 = EA
CKCON, CKCON_MOVX, CKCON_MOVX_9 = 0x8E, 0x07, 0x07  # SFR CKCON MOVX stretch bits; 7 = 9 cycles (SDK _CKCON_MOVX_9_CYCLE)
PROG_EN, PROG_WIN = 0x20, 0xE000                    # FF6F prog_en; the page engine's data window in XDATA (#415)
IMG_SECTORS = (0x00, 0x01, 0x10, 0x25, 0x33)        # image cases: bank 0 sectors 0 / 1 (vectors, common), bank 1 common, two banked sectors
SCRATCH = E.SCRATCH_ADDR >> 12                      # fw/test/video_flash.c VF_WR_SECTOR_ADDR
SR_PROT, SR_OPEN = 0x9C, 0x00
P3, D2_PIN, D3_PIN = 0xB0, 0xFE32, 0xFE2C           # P3.5 LED, P3.6 held low; D2 / D3 cable status cells (wake_sim.py, 1 = no cable)
WR_FLAGS_ALL = 0x0D                                 # video_flash.c VF_WR_F_ERASED | VERIFIED | PROTECTED
WR_F_WRSR = 0x20                                    # VF_WR_F_WRSR: the run found block protect set, wrote SR = 0
WR_F_RETRY = 0x40                                   # VF_WR_F_RETRY: a sector failed its read-back once and was rewritten (#485)
RES_N, RES_MAGIC, RES_HALT = 13, 0x57, 10           # video_flash.h StAwtoVfRes: VFW_RES_N, VFW_RES_MAGIC, ucHalt offset
TBP_TYP_MS = 0.009                                  # MX25L8006E tBP typ (byte program)
TC_KEY_SOURCE = 0x05                                # test cmd: SOURCE key injected through AwtoKeyRoute (fw/test/testcmd.c #33)
LED_HOLD_MS = 2000                                  # video_flash.c VF_LED_HOLD_MS
NV_LO, NV_HI = 0xFB000, 0xFD000                     # settings store (docs/flash-registry.md): the flush gate may write it after a run
LED_AFTER_MS = 300                                  # sim time after the hold: the restore line lands                       # ucProtectWRSR / the SDK WREN row for bank 15 (ScalerCommonNVRamWren_gen.inc)
WR_FIELDS = ("wr_sector", "wr_before", "wr_pages", "wr_bad", "wr_ms")
R_CAP_M1_FREEZE, R_CAP_M2_FREEZE = 0x0527, 0x4527
FREEZE_BIT = 0x04
CHUNK = 2_000_000                                   # instructions per poll of the state byte
BUDGET = 600_000_000                                # instructions for one command: 17 records ~ 4 M instr each in the sim, x 8 margin
ST_RUN, ST_OK, ST_FAIL = 1, 2, 3
WHY = {0: "ok", 1: "not frozen", 2: "header", 3: "lost", 4: "sector", 5: "stall", 6: "rotation"}
GO_VERIFY = 0x80                                    # video_flash.h VFW_GO_VERIFY
PG = {"on": 86, "rot": 87, "addr": 90, "pre": 92, "dig": 112, "buf": 124}       # StAwtoVfw offsets (video_flash.h; SDCC packs, BE words)
DITHER = 1                                          # stored = sent +- 1 (NVIDIA full range, design 11)
VF_BYTES = 38                                       # StAwtoVf (fw/test/video_flash.h) incl. ucWrCopy / ucAOk / ucBOk
TC_VFIMAGE_B, TC_VFENGINE_B = 0x16, 0x18            # AWTO_TC_VFIMAGE_B / VFENGINE_B (copy B, bank 13)
W_GUARD, W_COPY = 7, 16                             # video_flash.h VF_W_GUARD / VF_W_COPY
BOOT_BUDGET = 400_000_000                           # instructions from a chip reset to the first main-loop poll (sim boot ~25 M), x16
CON_OPEN_CHUNKS = 60                                # 120 M instructions: the stepped console open (AWTO_CON_STEPS passes) is done well before
WR_MS_MIN = 0.9                                     # write-phase ms vs the modelled flash halts it must at least contain (WDT units truncate)
BOOT_MIN = 30_000_000                               # run at least the sim boot (~25 M to ACTIVE) before reading the diag stage again
REC_INSTR = 10_000_000                              # per record, pre-pass + write: ~4 M each in the sim (BUDGET line), x1.25
OWN = {"a": 14, "b": 13}                            # vf_writer.COPIES: the bank each copy never writes
TC_VFARM = 0x1B                                     # AWTO_TC_VFARM: one-command run (mode, frame in DDR, freeze, write)
ARM_IMAGE_A, ARM_SCRATCH_A = 0x00, 0x04             # ucGo: arm code << 1 (video_flash.h VFW_GO_ARM_*): 0 image A, 2 scratch A
W_ERASE, W_NOFRAME = 9, 18                          # VF_W_ERASE / VF_W_NOFRAME
ARM_LIMIT_MS = 2800                                 # video_flash.c VF_ARM_LIMIT_MS
MAN = FM.MANIFEST_ADDR
SETUP_MS = 1000                                     # one display-setting re-run in the sim ~450 ms (mem_mode_sim STEP_S 1.0 s)


def say(s: str) -> None:
    _log_line(s, LOG, stamp_stdout=False)


class PortB(FS.DdrPort):
    """MCU_DC port B (0x3740..): same model as port A, its own memory; `drop` = {unit: n}: the first n reads of that unit never raise READ_FLAG (read-flag timeouts)."""
    R_CMD, R_ADDR, R_WBUF, R_RBUF, R_FLAG = 0x3740, 0x3744, 0x3750, 0x3760, 0x3774
    writes = (R_CMD,)
    reads = (R_CMD, R_FLAG)                         # a read answers LAT_MS after its command: CMD busy, READ_FLAG 0 until then
    LAT_MS = 0.0387                                 # MCU_DC read, command -> READ_FLAG, measured on unit 3 (#267)

    def __init__(self):
        self.mem: dict[int, bytes] = {}
        self.bursts_w = self.bursts_r = 0
        self.busy = False
        self.drop: dict[int, int] = {}              # unit -> reads that get no READ_FLAG (CMD completes, the answer never comes)
        self.n_reads = 0
        self.pend = None                            # (sim wall ms when the answer lands, 16 B as the buffer shows them)

    def on_read(self, m, a):
        if self.pend is not None and m.wall_ms >= self.pend[0]:
            m.wr(self.R_RBUF, self.pend[1])
            m.wr(self.R_FLAG, b"\x01")
            m.wr(self.R_CMD, b"\x00")
            self.pend = None

    def on_write(self, m, a):
        cmd = m.rd(self.R_CMD)[0]
        if cmd != self.CMD_READ:
            return
        h, mid, lo, u0 = m.rd(self.R_ADDR, 4)
        unit = h << 24 | mid << 16 | lo << 8 | u0
        self.n_reads += 1
        if self.drop.get(unit, 0) > 0:
            self.drop[unit] -= 1
            m.wr(self.R_FLAG, b"\x00")                  # a data read clears the flag on the chip (regdb); the sim cell keeps the last 1
            m.wr(self.R_CMD, b"\x00")
            return                                   # no flag: the firmware's 50 ms limit expires, it re-reads
        mem = self.mem.get(unit, bytes(16))
        m.wr(self.R_FLAG, b"\x00")
        self.pend = (m.wall_ms + self.LAT_MS, bytes(mem[(j - 8) % 16] for j in range(16)))


class Flash(FS.FlashDev, FS.FlashHalt):
    """SPI flash for writes: FF60 common instructions (WRSR 01, sector erase 20, RDSR 05; WREN / WRDI no effect), FF7B data port reads
    and byte programs (FF7C access_flash_en, FF6D = 02), FF6F prog_en page engine (FF71 + 1 bytes from XDATA 0xE000 to FF64-66 within the
    page; start needs the 9-cycle MOVX, else the chip hangs: counted as refused, #415); MX25L8006E block protect from the top (BP2..0,
    datasheet Table 2). Logs every erase / program address; WDT halt time as FlashHalt."""
    reads = (FS.FlashPort.PORT,)
    writes = (FS.FlashPort.ADDR + 2, FS.FlashPort.PORT, 0xFF60, 0xFF6F)

    def __init__(self, img: bytes):
        FS.FlashDev.__init__(self, img)
        FS.FlashHalt.__init__(self)
        self.mem = bytearray(img.ljust(1 << 20, b"\xff"))
        self.fp.byte = lambda a: self.mem[a]
        self.sr = SR_PROT
        self.erases: list[int] = []
        self.programs: list[int] = []
        self.wrsr: list[int] = []
        self.refused = 0
        self.ea: set = set()                            # EA levels seen at erases / programs
        self.on_erase = self.on_page = None             # w-events hooks: (m) at the erase, (m, n) after program byte n
        self.tl: list[tuple] = []                       # (sim wall ms, 'E' erase / 'P' page start) for the engine's CPU time per page

    JEDEC = bytes((0xC2, 0x20, 0x14))                   # MX25L8006E RDID (all dumped units)
    REMS = bytes((0xC2, 0x13))

    def protected(self, a: int) -> bool:
        bp = (self.sr >> 2) & 7
        return bp >= 5 or (bp > 0 and a >> 16 >= 16 - (1 << (bp - 1)))

    def on_write(self, m, a):
        if a == FS.FlashPort.PORT:
            v = m.rd(a)[0]
            if m.rd(0xFF7C)[0] & 1 and m.rd(0xFF6D)[0] == 0x02:
                if self.protected(self.fp.ptr):
                    self.refused += 1
                else:
                    self.mem[self.fp.ptr] &= v
                    if self.fp.ptr % F.PAGE == 0:
                        self.tl.append((m.wall_ms, "P"))
                    self.programs.append(self.fp.ptr)
                    if not NV_LO <= self.fp.ptr < NV_HI:                        # the settings store (SDK path, EA = 1) is not a run write
                        self.ea.add(m.rd(IE, 1, "sfr")[0] >> 7)
                    if self.on_page:
                        self.on_page(m, len(self.programs))
            self.fp.ptr += 1
            self._preload(m)
            return
        if a == 0xFF6F:
            self._page_engine(m)
            return
        if a == 0xFF60:
            FS.FlashHalt.on_write(self, m, a)
            if not m.rd(0xFF60)[0] & 1:
                return
            op = m.rd(0xFF61)[0]
            if op == 0x01:
                self.sr = m.rd(0xFF64)[0]
                self.wrsr.append(self.sr)
            elif op == 0x20:
                h, mid, lo = m.rd(0xFF64, 3)
                ad = (h << 16 | mid << 8 | lo) & ~0xFFF
                if self.protected(ad):
                    self.refused += 1
                else:
                    self.mem[ad:ad + F.SECTOR] = b"\xff" * F.SECTOR
                    self.tl.append((m.wall_ms, "E"))
                    self.erases.append(ad)
                    if ad != FM.MANIFEST_ADDR:              # main invalidates the manifest (SDK erase, EA = 1) before the copy's EA = 0 phase
                        self.ea.add(m.rd(IE, 1, "sfr")[0] >> 7)
                    if self.on_erase:
                        self.on_erase(m)
            elif op == 0x05:
                m.wr(0xFF67, bytes([self.sr]))
            elif op == 0x9F:
                m.wr(0xFF67, self.JEDEC)
            elif op == 0x90:
                m.wr(0xFF67, self.REMS)
            m.wr(0xFF60, bytes([m.rd(0xFF60)[0] & 0xFE]))
            return
        FS.FlashDev.on_write(self, m, a)


    def _page_engine(self, m):
        v = m.rd(0xFF6F)[0]
        if not v & PROG_EN:
            return
        m.wr(0xFF6F, bytes([v & ~PROG_EN]))             # the MCU is halted until the program ends (#415): done when it runs again
        if m.rd(CKCON, 1, "sfr")[0] & CKCON_MOVX != CKCON_MOVX_9 or m.rd(0xFF6D)[0] != 0x02:
            self.refused += 1                           # plain MOVX start: unit 3 hung (#415)
            return
        h, mid, lo = m.rd(0xFF64, 3)
        ad = h << 16 | mid << 8 | lo
        data = m.rd(PROG_WIN, m.rd(0xFF71)[0] + 1)
        if self.protected(ad):
            self.refused += 1
            return
        if ad % F.PAGE == 0:
            self.tl.append((m.wall_ms, "P"))
        for i, b in enumerate(data):
            p = (ad & ~(F.PAGE - 1)) | ((ad + i) & (F.PAGE - 1))
            self.mem[p] &= b
            self.programs.append(p)
        self.ea.add(m.rd(IE, 1, "sfr")[0] >> 7)
        cr = next(x for x in m.devs if isinstance(x, FS.ChipReset))
        cr.advance(m)
        d = (self.MAX if self.use_max else self.TYP)[0x02]
        counted = not (m.rd(0xFFEA)[0] & 0x20)
        cr._threshold(m, cr.since, cr.since + d) if counted else None
        cr.clock += d
        if counted:
            cr.since += d
        self.halts.append((0x02, d, counted))
        if self.on_page:
            self.on_page(m, len(self.programs))


class Ivs(FS.Dev):
    """IVS event flag (bit 0 of P0_03 / P40_03 STATUS1, write 1 = clear): set again at the next frame start of the sim's wall clock.
    Off by default (the plain cell reads set after its clear, as before: the 0x1A freeze counts as split); on for the armed-run cases."""
    reads = writes = (0x0003, 0x4003)
    FRAME_MS = 1000 / 60

    def __init__(self):
        self.on = False
        self.clr: dict[int, float] = {}

    def on_write(self, m, a):
        if self.on and m.rd(a)[0] & 1:
            m.wr(a, bytes([m.rd(a)[0] & 0xFE]))
            self.clr[a] = m.wall_ms

    def on_read(self, m, a):
        if self.on and a in self.clr and m.wall_ms // self.FRAME_MS > self.clr[a] // self.FRAME_MS:
            m.wr(a, bytes([m.rd(a)[0] | 1]))
            del self.clr[a]


class Watch(FS.Dev):
    """P3 SFR writes (LED pins: t, p35, p36 on a change) and capture-freeze register writes (with the flash-mode byte at that moment)."""
    swrites, writes = (P3,), (R_CAP_M1_FREEZE, R_CAP_M2_FREEZE)

    def __init__(self):
        self.led: list[tuple] = []
        self.frz: list[tuple] = []
        self.fm = None                                  # address of g_ucAwtoFlashMode

    def on_swrite(self, m, a):
        v = m.rd(P3, 1, "sfr")[0]
        pins = (v >> 5 & 1, v >> 6 & 1)
        if not self.led or self.led[-1][1:] != pins:
            self.led.append((m.wall_ms, *pins))

    def on_write(self, m, a):
        self.frz.append((a, m.rd(a)[0], m.rd(self.fm)[0] if self.fm else None))


def ddr_of(b: int, rotation: str) -> int:
    return ((F.LINES - 1 - b // 720) * 720 + b % 720) if rotation == "180" else b


def rec_stored(plan: E.Plan, k: int, err) -> list[bytes]:
    """The 34 stored bursts of record k with err(symbol index, sent) -> stored instead of the dither (format 2 levels, pre-swapped)."""
    sym = F.preswap(F.to_symbols(plan.records[k]))
    sent = F.level_sent()[sym].astype(int)
    st = np.clip([err(i, s) for i, s in enumerate(sent)], 0, 255).astype(np.uint8)
    return [st[i * 16:(i + 1) * 16].tobytes() for i in range(F.REC_BURSTS)]


def ddr_bursts(plan: E.Plan, rotation: str, filler: int = E.FILLER_LEVEL, dither: int = DITHER) -> dict[int, bytes]:
    """DDR unit -> 16 B as the chip stores them: copies' ladder + records only (the rest reads as zeros: never a valid record).
    Stored = sent +- dither (NVIDIA: sent +-1, design 11), fixed seed."""
    lv = E.memory_levels(plan, 1, filler)
    sent = np.clip(F.level_sent()[lv].astype(np.int16) + np.random.default_rng(11).integers(-dither, dither + 1, lv.shape), 0, 255).astype(np.uint8)
    lv = np.arange(len(lv))                             # index into the stored bytes below
    out = {}
    nb = len(plan.records) * F.REC_BURSTS + F.LADDER_BURSTS
    for c in range(plan.header.copies):
        for b in range(F.copy_base(c, plan.header.copies), F.copy_base(c, plan.header.copies) + nb):
            d = ddr_of(b, rotation)
            out[2 * d] = sent[lv[b * 16:(b + 1) * 16]].tobytes()
    return out


class Run:
    def __init__(self, a):
        self.a = a
        self.pb = PortB()
        self.img0 = Path(a.bin).read_bytes()
        self.fl = Flash(self.img0)
        self.w = Watch()
        self.eng = DdcEngine()
        self.ivs = Ivs()
        self.s = R.Session(a.bin, a.map, "1080p60", devs=[self.pb, self.fl, self.w, self.eng, self.ivs])
        self.m = self.s.bus.m
        self.sym = S.sym(a.map, "g_stAwtoVf")
        self.vfw = S.sym(a.map, "g_stAwtoVfw")
        self.diag = self.s.diag + R.T.TESTCMD_OFF
        self.ring = S.sym(a.map, "g_stAwtoSync")
        self.fails = 0
        if getattr(a, "pre_boot", None):                # vf_handoff_sim: the no-init XDATA an older image left (warm reset)
            a.pre_boot(self)
        try:
            self.s.boot(sync_console=False)
        except SystemExit as e:
            if not getattr(a, "boot_any", False):
                raise
            say(f"boot: {e} (the handoff checks do not need ACTIVE)")
            self.s.bus.dbg_link_on()
        self.chip = next(d for d in self.m.devs if isinstance(d, FS.ChipReset))
        self.reset_seen = 0
        self.fm = self.m.addr("g_ucAwtoFlashMode")
        self.w.fm = self.fm

    def check(self, ok, what, detail=""):
        say(f"  {'PASS' if ok else 'FAIL'} {what}{(': ' + detail) if detail else ''}")
        self.fails += 0 if ok else 1

    def vf(self) -> dict:
        b = bytes(self.m.rd(self.sym, VF_BYTES))
        w = lambda o: int.from_bytes(b[o:o + 2], "big")
        return {"go": b[0], "seq": b[1], "state": b[2], "why": b[3], "sectors": w(4), "pages": w(6), "alt": w(8), "lost": w(10),
                "sec_ok": w(12), "sec_bad": w(14), "retry": w(16), "ms": w(18), **{k: w(20 + 2 * i) for i, k in enumerate(WR_FIELDS)},
                "wr_flags": b[30], "wr_sr": b[31], "wr_ign": b[32], "wr_done": int.from_bytes(b[33:35], "big"),
                "copy": b[35], "a_ok": b[36], "b_ok": b[37]}

    def resets(self) -> int:
        return self.chip.resets

    def wait_boot(self, r0: int) -> None:
        """After a chip reset (self-reset at a run end, or a cut): run until the main loop polls again (diag stage 8 + one
        poll: VfBoot reported), then the debug link on as Session.boot does (#79)."""
        used = 0
        while used < BOOT_BUDGET and (self.resets() == r0 or used < BOOT_MIN or self.s.bus.diag()["stage"] < 8):
            self.m.run(CHUNK)
            used += CHUNK
        self.m.run(CHUNK)
        self.s.bus.dbg_link_on()

    def run_cmd(self, frozen: bool = True, tc: int = TC_VFLASH, budget: int = 0, until_reset: bool = False,
                verify: bool = False) -> tuple[dict, float, list[str]]:
        """Test cmd tc; done = seq + 1 with a final state (a run that ends in a reset reports it from the next boot, same seq).
        until_reset: stop at the first chip reset (a cut from a flash hook); the caller then waits for the boot.
        verify: ucGo bit 7 first (VFW_GO_VERIFY: full pre-pass before the erase; default off)."""
        if verify:
            self.m.wr(self.sym, bytes([GO_VERIFY]))
        self.m.wr(R_CAP_M1_FREEZE, bytes([FREEZE_BIT if frozen else 0]))
        self.m.wr(R_CAP_M2_FREEZE, bytes([FREEZE_BIT if frozen else 0]))
        seq0 = self.vf()["seq"]
        r0 = self.resets()
        n0 = set(self.lines())
        w0 = self.m.wall_ms
        b = self.s.bus
        b.write(0x6A, 0x01, bytes([self.diag >> 8])) and b.write(0x6A, 0x03, bytes([tc])) and b.write(0x6A, 0x3B, bytes([self.diag & 0xFF]))
        used = 0
        while used < (budget or BUDGET):
            self.m.run(CHUNK)
            used += CHUNK
            v = self.vf()
            if (until_reset and self.resets() != r0) or (v["seq"] == (seq0 + 1) & 0xFF and v["state"] in (ST_OK, ST_FAIL)):
                break
        self.reset_seen = self.resets() - r0
        if self.reset_seen and not until_reset:
            self.s.bus.dbg_link_on()
        return self.vf(), self.m.wall_ms - w0, [ln for ln in self.lines() if ln not in n0]

    def run_arm(self, go: int, budget: int) -> tuple[dict, float, list[str], int]:
        """The host side of an armed run: ucGo (only when not 0), test cmd 0x1B; the firmware switches the mode, finds the frame, freezes.
        Returns (result, sim ms, flash-frame lines, debug-slave messages the host sent)."""
        self.m.wr(R_CAP_M1_FREEZE, b"\x00")
        self.m.wr(R_CAP_M2_FREEZE, b"\x00")
        seq0 = self.vf()["seq"]
        r0 = self.resets()
        n0 = set(self.lines())
        w0 = self.m.wall_ms
        b = self.s.bus
        msgs = 0
        for a_, v_ in ([(self.sym, go)] if go else []) + [(self.diag, TC_VFARM)]:
            b.write(0x6A, 0x01, bytes([a_ >> 8])) and b.write(0x6A, 0x03, bytes([v_])) and b.write(0x6A, 0x3B, bytes([a_ & 0xFF]))
            msgs += 3
        used = 0
        while used < budget:
            self.m.run(CHUNK)
            used += CHUNK
            v = self.vf()
            if v["seq"] == (seq0 + 1) & 0xFF and v["state"] in (ST_OK, ST_FAIL):
                break
        self.reset_seen = self.resets() - r0
        if self.reset_seen:
            self.s.bus.dbg_link_on()
        return self.vf(), self.m.wall_ms - w0, [ln for ln in self.lines() if ln not in n0], msgs

    def lines(self) -> list[str]:
        rows = S.load_rows(S.tsv_for(self.a.map))
        _, lines = S.decode(S.read_ring(self.m.rd, self.ring), rows, whole=True)
        return [ln for ln in lines if "flash frame" in ln]

    def sys_lines(self, before: set | None = None) -> list[str]:
        """Decoded ring lines; with `before`: only lines not in it (the ring wraps, so no index; lines carry their ms stamp)."""
        rows = S.load_rows(S.tsv_for(self.a.map))
        _, lines = S.decode(S.read_ring(self.m.rd, self.ring), rows, whole=True)
        return [ln for ln in lines if before is None or ln not in before]


def load(a):
    img = Path(a.image).read_bytes() if a.image else bytes(np.random.default_rng(3).integers(0, 256, 4 * F.SECTOR, dtype=np.uint8))
    sec = [int(x) for x in a.sectors.split(",")]
    return img, sec, E.plan(img, sec, None, 0x403)


def write_cases(r: Run, cases: list[str]) -> None:
    """Stage 4: test cmd 0x13 against the flash model. Image = 1 MiB blank with the test pattern in sectors F7, F8, F9."""
    img = bytearray(b"\xff") * (1 << 20)
    for sct in (SCRATCH - 1, SCRATCH, SCRATCH + 1):
        img[sct * F.SECTOR:(sct + 1) * F.SECTOR] = E.test_pattern(sct)
    img = bytes(img)
    old = bytes(range(256)) * 16                        # what the scratch sector holds before: not blank
    for case in cases:
        secs = [SCRATCH - 1] if case == "w-guard" else [SCRATCH, SCRATCH + 1] if case == "w-two" else [SCRATCH]
        plan = E.plan(img, secs, None, 0x403)
        mem = ddr_bursts(plan, "180")
        if case in ("w-retry", "w-all-bad"):
            for c in range(1 if case == "w-retry" else F.COPIES):
                u = 2 * ddr_of(F.record_burst(c, 4) + 5, "180")
                mem[u] = bytes(x ^ 0x5A for x in mem[u])
        r.pb.mem, r.pb.n_reads = mem, 0
        r.pb.drop = {2 * ddr_of(F.record_burst(0, 7) + 3, "180"): 10} if case == "w-retry" else {}   # 8 in the pre-pass (-> copy 1), 2 in the write phase
        fl = r.fl
        fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR] = old
        fl.erases, fl.programs, fl.wrsr, fl.refused, fl.sr = [], [], [], 0, SR_OPEN     # as booted: AwtoFlashOpenBoot
        fl.on_erase = fl.on_page = None
        seen: dict = {}
        if case == "w-events":
            pwr_addr, mode_addr = r.m.addr("isr_g_stPowerInfo"), r.m.addr("isr_g_stModeInfo")

            def at_erase(m, seen=seen, pwr_addr=pwr_addr, mode_addr=mode_addr):
                seen["fm_at_erase"] = m.rd(r.fm)[0]
                seen["pwr0"], seen["mode0"] = m.rd(pwr_addr)[0], m.rd(mode_addr)[0]
                m.wr(D2_PIN, b"\x01")                                    # D2 cable pulled
                r.s.bus.hdmi.present = False                             # host DPMS off: the source goes away
                m.wr(D3_PIN, b"\x00")                                    # D3 cable plugged in (not the active port: its status changes)
                pkt = bytes([0x51, 0x84, 0x03, 0xD6, 0x00, 0x04])          # MCCS set VCP D6 = 4 (power saving)
                chk = 0x6E
                for x in pkt:
                    chk ^= x
                r.eng.request(m, pkt + bytes([chk]))
                m.wr(r.diag, bytes([0x3E]))                              # test cmd 0x3E: the POWER key path of the system machine
                for k in range(3):                                       # stretch the program phase (~1 s): the key reader needs up to 453 ms (keys_sim KEY_MS)
                    r.pb.drop[2 * ddr_of(F.record_burst(0, 2 + 4 * k), "180")] = 7

            def at_page(m, n, seen=seen, pwr_addr=pwr_addr, mode_addr=mode_addr):
                if n == 8 * F.PAGE:
                    m.wr(r.diag, bytes([TC_KEY_SOURCE]))                 # SOURCE front key through the key router (test cmd 0x05 = injected key)
                if n == F.SECTOR:
                    seen["pwr1"], seen["mode1"] = m.rd(pwr_addr)[0], m.rd(mode_addr)[0]
            fl.on_erase, fl.on_page = at_erase, at_page
        r.w.led, r.w.frz = [], []
        n_sys = set(r.sys_lines())
        before = bytes(fl.mem)
        v, ms, lines = r.run_cmd(frozen=case != "w-live", tc=TC_VFWRITE, verify=case in ("w-retry", "w-all-bad"))   # these test the pre-pass
        t_end = r.m.wall_ms
        n_er, n_pr = len(fl.erases), len(fl.programs)           # the run only: a settings flush in the LED hold after it is not the run's
        fm_after = r.m.rd(r.fm)[0]
        led_run = list(r.w.led)
        while r.m.wall_ms - t_end < LED_HOLD_MS + LED_AFTER_MS:
            r.m.run(CHUNK)
        sysl = r.sys_lines(n_sys)
        sect = fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR]
        outside = [x for x in fl.erases[:n_er] + fl.programs[:n_pr] if x >> 12 != SCRATCH]
        pages = sorted({x >> 8 for x in fl.programs})
        say(f"[{case}] state {v['state']} why {v['why']} pre: pages {v['pages']} alt {v['alt']} lost {v['lost']} sec ok {v['sec_ok']} retries {v['retry']}; "
            f"write: sector {v['wr_sector']:#x} before {v['wr_before']} pages {v['wr_pages']} bad {v['wr_bad']} flags {v['wr_flags']:#x} SR {v['wr_sr']:#04x}; "
            f"model: erases {[hex(x) for x in fl.erases]}, pages programmed {len(pages)}, WRSR {len(fl.wrsr)} (last {fl.wrsr[-1] if fl.wrsr else None}), SR {fl.sr:#04x}, sim wall {ms:.0f} ms")
        for ln in lines:
            say(f"      {ln}")
        if outside:
            for ln in sysl:
                say(f"      ring: {ln}")
        r.check(not outside and not fl.refused, f"{case}: no erase / program outside sector {SCRATCH:#x}, none refused by protection",
                f"outside {len(outside)} {sorted({hex(x >> 8 << 8) for x in outside})[:6]}, refused {fl.refused}")
        nv = range(NV_LO, NV_HI)
        r.check(all(before[i] == fl.mem[i] for i in range(len(before)) if i >> 12 != SCRATCH and i not in nv)
                and not [x for x in fl.programs[:n_pr] if x in nv], f"{case}: every other flash byte unchanged (the settings store only by a flush after the run)")
        r.check(fl.sr == SR_OPEN and not fl.wrsr, f"{case}: SR 0 at the end, no WRSR in the run (SDK path, block protect off)", f"{fl.sr:#04x} {fl.wrsr}")
        r.check(fm_after == 0 and any("flash mode off" in ln for ln in sysl), f"{case}: flash mode left (flag 0, 'flash mode off' line)")
        frz_in_fm = [x for x in r.w.frz if x[2]]
        r.check(not frz_in_fm, f"{case}: capture freeze registers never written in flash mode", str(frz_in_fm[:3]))
        r.check(all(x[2] == 0 for x in r.w.led), f"{case}: P3.6 stays low (one LED on P3.5)")
        say(f"      LED (ms, P3.5, P3.6) during the run: {[(round(t), a_, b_) for t, a_, b_ in led_run][:24]}{' ...' if len(led_run) > 24 else ''}")
        say(f"      LED after: {[(round(t), a_, b_) for t, a_, b_ in r.w.led[len(led_run):]][:12]}")
        back = [ln for ln in sysl if "power LED back" in ln]
        r.check(bool(back), f"{case}: LED back to the system state after the hold", f"{len(back)} line(s)")
        if case == "w-events":
            ign = [ln for ln in sysl if "IGNORED:flash mode" in ln or "flash mode:ignored key" in ln or "held until the write ends" in ln]
            for ln in sysl:
                say(f"      ring: {ln}")
            r.check(v["state"] == ST_OK and v["wr_flags"] == WR_FLAGS_ALL and sect == img[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR],
                    "w-events: the write completes, sector == the pattern", str(v))
            r.check(seen.get("fm_at_erase") == 1, "w-events: flash mode on at the erase")
            r.check(any("flash mode:ignored key" in ln for ln in ign), "w-events: front key (SOURCE, key router) ignored + logged")
            r.check(any("ignored port change" in ln for ln in sysl), "w-events: D3 cable plugged during the write: port change ignored + logged")
            r.check(sum("IGNORED:flash mode" in ln for ln in ign) >= 2, "w-events: DDC/CI D6 power saving + test cmd 0x3E power off ignored + logged",
                    f"{sum('IGNORED:flash mode' in ln for ln in ign)} request line(s)")
            r.check(seen.get("pwr0") == seen.get("pwr1") and seen.get("mode0") == seen.get("mode1"),
                    "w-events: power + mode state unchanged through the write (cable pulled, source gone)", str(seen))
            r.check(v["wr_ign"] >= 4, f"w-events: {v['wr_ign']} event(s) counted as ignored")
        elif case in ("w-clean", "w-retry"):
            r.check(v["state"] == ST_OK and v["why"] == 0 and fl.erases == [SCRATCH * F.SECTOR] and v["wr_pages"] == 16 and v["wr_bad"] == 0
                    and v["wr_flags"] == WR_FLAGS_ALL and v["wr_sr"] == SR_OPEN and v["wr_before"] == sum(b != 0xFF for b in old),
                    f"{case}: one erase, 16 pages, read-back CRC ok, SR 0", str(v))
            r.check(sect == img[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR], f"{case}: flash sector == the test pattern (independent compare)")
            tog = sum(1 for i in range(1, len(led_run)) if led_run[i][1] != led_run[i - 1][1])
            r.check(tog >= 15 and led_run[-1][1:] == (1, 0) and any("power LED on (write ok)" in ln for ln in sysl),
                    f"{case}: LED toggles per page ({tog} toggles), on at the end", str(led_run[-3:]))
            r.check(any("read-back CRC32 ok" in ln for ln in lines) and any("16 page(s) programmed" in ln for ln in lines), f"{case}: sync lines say so")
            if case == "w-retry":
                r.check(v["alt"] >= 2 and v["retry"] >= 10, "w-retry: copy fallback in both phases, burst re-reads counted", f"alt {v['alt']} retry {v['retry']}")
        else:
            why = {"w-all-bad": 3, "w-guard": 7, "w-two": 11, "w-live": 1}[case]
            r.check(v["state"] == ST_FAIL and v["why"] == why and not fl.erases and not fl.programs and sect == old,
                    f"{case}: refused (why {why}), nothing erased or programmed, the scratch sector keeps its old bytes", str(v))
            if case == "w-guard":
                r.check(any("REFUSED by the address guard" in ln for ln in lines), "w-guard: the guard line is logged")
                blink = r.w.led[len(led_run) - 1:]
                tog = sum(1 for i in range(1, len(blink)) if blink[i][1] != blink[i - 1][1])
                r.check(tog >= 3 and any("power LED slow blink" in ln for ln in sysl),
                        f"w-guard: error = LED slow blink after the run ({tog} toggles in the 2 s hold)", str(blink[:6]))


def engine_cases(r: Run, cases: list[str]) -> None:
    """Stage 7 engine (bank 14, EA = 0): e-clean = test cmd 0x15 on the scratch sector (e-clean-b: copy B, 0x18; #427 caught here); i-clean = test cmd 0x14 rewrites IMG_SECTORS of the real
    image (pre-corrupted in the model) in boot_last order; i-guard = a bank-14 sector listed -> refused before any erase; i-lost = a record bad in
    every copy -> pre-pass abort, nothing erased."""
    fwimg = bytes(r.fl.mem)                             # the firmware image as the model holds it
    for case in cases:
        fl = r.fl
        fl.erases, fl.programs, fl.wrsr, fl.refused, fl.ea, fl.tl = [], [], [], 0, set(), []
        fl.sr = SR_PROT if case == "i-clean" else SR_OPEN        # i-clean: a flash left protected (I2C flasher / old image)
        n_halt = len(fl.halts)
        fl.on_erase = fl.on_page = None
        ec = case in ("e-clean", "e-clean-b")
        if ec or case in ("e-seccrc", "e-progress", "e-fletch"):
            img, secs, tc = E.test_image(SCRATCH), [SCRATCH], TC_VFENGINE_B if case == "e-clean-b" else TC_VFENGINE
            fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR] = bytes(range(256)) * 16
        else:
            img, tc = fwimg, TC_VFIMAGE
            secs = [*IMG_SECTORS, 0xE1] if case == "i-guard" else list(IMG_SECTORS)
            for sct in IMG_SECTORS:                     # stale device content: the write must restore the image
                fl.mem[sct * F.SECTOR:(sct + 1) * F.SECTOR] = bytes(x ^ 0x0F for x in fwimg[sct * F.SECTOR:(sct + 1) * F.SECTOR])
        plan = E.plan(img, secs, None, 0x403)
        if case == "e-seccrc":                          # records fine, the header's sector CRC32 wrong: only the read-back can catch it
            h = plan.header
            h.sectors = [(s, m, crc ^ 1) for s, m, crc in h.sectors]
            blob = h.pack().ljust(h.hdr_records * F.PAGE, b"\0")
            plan.records[:h.hdr_records] = [F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]) for k in range(h.hdr_records)]
        mem = ddr_bursts(plan, "180")
        if case == "e-fletch":                          # #485: a byte 0x00 -> 0xFF in copy 0 (passed Fletcher-16): the record CRC-32 refuses it
            k, j = next((k, j) for k in range(plan.header.hdr_records, len(plan.records)) for j in range(F.PAGE) if plan.records[k][F.OFF_PAY + j] == 0)
            bad = bytearray(plan.records[k])           # trailer kept: the CRC-32 of the record as sent
            bad[F.OFF_PAY + j] = 0xFF
            p2 = E.plan(img, secs, None, 0x403)
            p2.records[k] = bytes(bad)
            m2 = ddr_bursts(p2, "180")
            for i in range(F.REC_BURSTS):
                u = 2 * ddr_of(F.record_burst(0, k) + i, "180")
                mem[u] = m2[u]
        if case == "i-lost":
            for c in range(F.COPIES):
                u = 2 * ddr_of(F.record_burst(c, plan.header.hdr_records + 5) + 5, "180")
                mem[u] = bytes(x ^ 0x5A for x in mem[u])
        r.pb.mem, r.pb.n_reads, r.pb.drop = mem, 0, {}
        before = bytes(fl.mem)
        r.w.led = []
        if case == "e-progress":                        # console open (test cmd 0x26, stepped open): the copy writes its progress row
            r.s.bus.write(0x6A, 0x01, bytes([r.diag >> 8])) and r.s.bus.write(0x6A, 0x03, bytes([0x26])) and r.s.bus.write(0x6A, 0x3B, bytes([r.diag & 0xFF]))
            for _ in range(CON_OPEN_CHUNKS):
                r.m.run(CHUNK)
            snap: dict = {}

            def at_erase(m, snap=snap):                 # the row as the copy left it, before the log lines after the run redraw the console
                g = bytes(m.rd(r.vfw, PG["buf"] + 30))
                a0 = int.from_bytes(g[PG["addr"]:PG["addr"] + 2], "big")
                snap["cells"] = [r.s.model.st.font.get(a0 + i, [0, 0, 0])[1] for i in range(30)]
            fl.on_erase = at_erase
        h0 = len(fl.halts)
        v, ms, lines = r.run_cmd(tc=tc, verify=case == "i-lost")
        halt_ms = sum(d for _op, d, _c in fl.halts[h0:])
        n_er = len(fl.erases)
        order = [x >> 12 for x in fl.erases]
        say(f"[{case}] state {v['state']} why {v['why']} sectors {v['sectors']} pages {v['pages']} lost {v['lost']}; write: sectors done {v['wr_done']} "
            f"pages {v['wr_pages']} bad {v['wr_bad']} flags {v['wr_flags']:#x} SR {v['wr_sr']:#04x}; model: erase order {[hex(x) for x in order]}, "
            f"programs {len(fl.programs)} B, EA at erase/program {sorted(fl.ea)}, WRSR {len(fl.wrsr)}, sim wall {ms:.0f} ms")
        for ln in lines:
            say(f"      {ln}")
        if fl.tl and case == "i-clean":
            npg = sum(1 for _, k in fl.tl if k == "P")
            cpu = fl.tl[-1][0] - fl.tl[0][0]
            chip: dict = {}
            for op, d, _c in fl.halts[n_halt:]:
                chip[op] = chip.get(op, 0.0) + d
            pp = npg * F.PAGE * TBP_TYP_MS                                                         # FF7B byte programs, tBP typ
            say(f"      TIMING {case}: {len(fl.erases)} sectors, {npg} pages; engine CPU (sim wall, first erase -> last page start) {cpu:.1f} ms "
                f"= {cpu / max(npg, 1):.2f} ms per page; chip typ (FF60 halts) {', '.join(f'op {op:#04x} {v:.0f} ms' for op, v in sorted(chip.items()))}"
                f" + byte programs {pp:.0f} ms; WRSR count {len(fl.wrsr)}")
        r.check(not fl.refused and fl.sr == SR_OPEN, f"{case}: nothing refused by protection, SR 0 at the end", f"refused {fl.refused} SR {fl.sr:#04x}")
        listed = {x for x in secs}
        r.check(all(before[i] == fl.mem[i] for i in range(len(before)) if (i >> 12) not in listed and not NV_LO <= i < NV_HI),
                f"{case}: no byte outside the listed sectors changed")
        if ec or case == "e-progress":
            r.check(v["wr_ms"] >= halt_ms * WR_MS_MIN, f"{case}: write phase {v['wr_ms']} ms incl. the EA = 0 time (flash halts {halt_ms:.0f} ms, "
                    f"sim wall {ms:.0f} ms): the ms clock no longer stops in the engine (#416)")
        if case == "e-progress":
            g = bytes(r.m.rd(r.vfw, PG["buf"] + 30))
            on, rot, addr = g[PG["on"]], g[PG["rot"]], int.from_bytes(g[PG["addr"]:PG["addr"] + 2], "big")
            pre, dig, buf = g[PG["pre"]:PG["pre"] + 20], g[PG["dig"]:PG["dig"] + 12], g[PG["buf"]:PG["buf"] + 30]
            want = pre + bytes([dig[1], dig[11], dig[10], dig[11], dig[1]]) + bytes([dig[11]]) * 5
            cells = snap.get("cells", [0] * 30)
            if rot:
                cells = cells[::-1]
            say(f"      progress row: on {on} rot {rot} addr {addr:#x}, cells {bytes(cells).hex()}")
            r.check(on == 1 and buf == want and bytes(cells) == want, "e-progress: 'flash write: sector 1 / 1' written into the console row by the copy (EA = 0)",
                    f"buf {buf.hex()} want {want.hex()}")
        if ec or case == "i-clean":
            r.check(v["wr_flags"] == WR_FLAGS_ALL | (WR_F_WRSR if case == "i-clean" else 0), f"{case}: flags {v['wr_flags']:#x}")
            r.check(fl.wrsr == ([SR_OPEN] if case == "i-clean" else []), f"{case}: WRSR only on a protected flash (one), none on an open one", str(fl.wrsr))
            want = secs if ec else E.sector_order(secs)
            r.check(not ec or v["wr_before"] == F.SECTOR - F.PAGES_PER_SECTOR, "e-clean: the engine counted the old content before its erase (4096 - 16 bytes 0xFF)", str(v["wr_before"]))
            r.check(v["state"] == ST_OK and v["wr_done"] == len(secs) and v["wr_flags"] & ~WR_F_WRSR == WR_FLAGS_ALL and fl.ea == {0},
                    f"{case}: every sector written + verified, EA = 0 at every erase / program", str(v))
            r.check(order == want and (ec or set(order[-2:]) == {0, 1}), f"{case}: erase order = header order (boot_last: bank 0 common sectors last)", str(order))
            r.check(all(fl.mem[x * F.SECTOR:(x + 1) * F.SECTOR] == img[x * F.SECTOR:(x + 1) * F.SECTOR] for x in secs), f"{case}: flash == the image in every listed sector")
            r.check(r.m.rd(r.fm)[0] == 0 and r.m.rd(IE, 1, "sfr")[0] >> 7 == 1, f"{case}: flash mode off, EA back on")
            if case == "e-clean-b":
                r.check(v["copy"] == 1, "e-clean-b: copy B ran the write", str(v["copy"]))
                werr = VW.window_errors(Path(r.a.map).read_text(errors="replace"))
                r.check(not werr, "e-clean-b: no writer XDATA under the page engine's window (#427)", "; ".join(werr))
            r.check(r.reset_seen == (1 if case == "i-clean" else 0), f"{case}: {'image run ends in a self-reset' if case == 'i-clean' else 'scratch run returns, no reset'}")
        elif case == "e-seccrc":
            r.check(v["state"] == ST_FAIL and v["why"] == 10 and fl.erases == [SCRATCH * F.SECTOR] * 2 and v["wr_flags"] & WR_F_RETRY
                    and r.reset_seen == 0, "e-seccrc: a sector whose bytes differ from the header CRC32 fails the read-back (10) after one retry", str(v))
        elif case == "e-fletch":
            r.check(v["state"] == ST_OK and v["why"] == 0 and v["alt"] >= 1 and fl.erases == [SCRATCH * F.SECTOR] and v["wr_flags"] == WR_FLAGS_ALL
                    and v["wr_pages"] == F.PAGES_PER_SECTOR and v["wr_bad"] == 0
                    and fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR] == img[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR],
                    "e-fletch: a copy-0 byte 0x00 -> 0xFF is refused by the record CRC-32, copy 1 delivers; one erase, no retry (#485)", str(v))
        elif case in ("i-guard", "i-lost"):
            why = {"i-guard": 7, "i-lost": 3}[case]
            r.check(v["state"] == ST_FAIL and v["why"] == why and n_er == 0 and not fl.programs, f"{case}: refused (why {why}) before any erase", str(v))


def nonblank(img: bytes, banks) -> list[int]:
    return [i for i in range(VW.BANK * 15 // F.SECTOR) if i * F.SECTOR // VW.BANK in banks and img[i * F.SECTOR:(i + 1) * F.SECTOR] != bytes([F.BLANK]) * F.SECTOR]


def dual_cases(r: Run, cases: list[str]) -> None:
    """Dual writer (#403): d-a-full / d-b-full = copy A (0x14) / B (0x16) rewrites every non-blank sector of banks 0-14 except its own from a
    pre-corrupted flash, ends in a self-reset, the next boot reports it; d-a-own / d-b-own = a sector of the copy's own bank listed -> refused
    before any erase; d-a-stale = one byte of A differs from this build -> 0x14 refused (16), 0x12 check runs on B; d-cut1 = power cut while A
    rewrites bank 13 (B's zone erased), d-cut2 = cut while B rewrites bank 14: after the reboot the other copy is ok, a rerun completes."""
    img = r.img0
    want = VW.expected(img, Path(r.a.map).read_text(errors="replace"))
    for case in [c for c in cases if c != "d-halt"]:
        fl = r.fl
        fl.erases, fl.programs, fl.wrsr, fl.refused, fl.ea, fl.tl, fl.sr = [], [], [], 0, set(), [], SR_OPEN
        fl.on_erase = fl.on_page = None
        key = "a" if case.startswith("d-a") or case == "d-cut1" else "b"
        tc = TC_VFIMAGE if key == "a" else TC_VFIMAGE_B
        own = OWN[key]
        secs = {"d-a-full": nonblank(img, set(range(15)) - {14}), "d-b-full": nonblank(img, set(range(15)) - {13}),
                "d-a-own": [0x25, 0xE3], "d-b-own": [0x25, 0xD3], "d-a-stale": [0x25],
                "d-cut1": nonblank(img, {13}) + [0x25], "d-cut2": nonblank(img, {14})}[case]
        bad = [] if case in ("d-a-own", "d-b-own", "d-a-stale") else secs
        for s in bad:                                   # stale device content: the run must restore the image
            fl.mem[s * F.SECTOR:(s + 1) * F.SECTOR] = bytes(x ^ 0x0F for x in img[s * F.SECTOR:(s + 1) * F.SECTOR])
        poke = None
        if case == "d-a-stale":                         # an A from another build: its last byte differs
            poke = VW.zone_of("a")[0] + int.from_bytes(img[VW.zone_of("a")[0] + VW.D_LEN:VW.zone_of("a")[0] + VW.D_LEN + 2], "big") - 1
            fl.mem[poke] ^= 0xFF
        plan = E.plan(img, secs, None, 0x403)
        r.pb.mem, r.pb.n_reads, r.pb.drop = ddr_bursts(plan, "180"), 0, {}
        before = bytes(fl.mem)
        budget = BUDGET + REC_INSTR * len(plan.records)
        cut = {"d-cut1": 0xD3, "d-cut2": 0xE3}.get(case)
        if cut is not None:
            def at_erase(m, cut=cut, fl=fl):            # power cut right after the erase of the copy's zone sector
                if fl.erases[-1] >> 12 == cut:
                    fl.on_erase = None
                    r.chip.reset(m)
            fl.on_erase = at_erase
            r0 = r.resets()
            v, ms, _lines = r.run_cmd(tc=tc, budget=budget, until_reset=True)
            r.wait_boot(r0)
            v = r.vf()
            mid = bytes(fl.mem)
            other = "b" if key == "a" else "a"
            say(f"[{case}] cut after erase of {cut:#x} ({len(fl.erases)} erases, {len(fl.programs)} B programmed); after the reboot: A ok {v['a_ok']} "
                f"B ok {v['b_ok']}; flash: A {VW.copy_ok(mid, 'a', want['a'])} B {VW.copy_ok(mid, 'b', want['b'])}")
            r.check(r.resets() == r0 + 1 and v[f"{key}_ok"] == 1 and v[f"{other}_ok"] == 0 and VW.copy_ok(mid, key, want[key])
                    and not VW.copy_ok(mid, other, want[other]) and mid[own * VW.BANK:(own + 1) * VW.BANK] == img[own * VW.BANK:(own + 1) * VW.BANK],
                    f"{case}: after the cut {key.upper()}'s bank {own} is untouched and {key.upper()} checks out; {other.upper()} (zone erased) is "
                    "refused, so the rerun can only use the intact copy", str({k: v[k] for k in ('a_ok', 'b_ok', 'state')}))
            fl.erases, fl.programs = [], []
        r0 = r.resets()
        v, ms, lines = r.run_cmd(tc=tc, budget=budget)
        say(f"[{case}] {'rerun: ' if cut else ''}state {v['state']} why {v['why']} copy {v['copy']} A ok {v['a_ok']} B ok {v['b_ok']}; sectors {len(secs)} "
            f"done {v['wr_done']} pages {v['wr_pages']} flags {v['wr_flags']:#x}; reset {r.reset_seen}; model: {len(fl.erases)} erases, "
            f"{len(fl.programs)} B programmed, EA {sorted(fl.ea)}; sim wall {ms:.0f} ms")
        for ln in lines:
            say(f"      {ln}")
        own_lo, own_hi = own * VW.BANK, (own + 1) * VW.BANK
        r.check(not [x for x in fl.erases if own_lo <= x < own_hi] and fl.mem[own_lo:own_hi] == before[own_lo:own_hi],
                f"{case}: copy {key.upper()} never erased / programmed its own bank {own}")
        if case in ("d-a-full", "d-b-full", "d-cut1", "d-cut2"):
            r.check(v["state"] == ST_OK and v["why"] == 0 and v["copy"] == (0 if key == "a" else 1) and v["wr_done"] == len(secs)
                    and r.reset_seen == 1 and fl.ea == {0}, f"{case}: {len(secs)} sectors written + verified by {key.upper()}, EA = 0, self-reset, "
                    "the result reported by the next boot", str(v))
            r.check(all(fl.mem[x * F.SECTOR:(x + 1) * F.SECTOR] == img[x * F.SECTOR:(x + 1) * F.SECTOR] for x in secs),
                    f"{case}: flash == the image in every listed sector")
            r.check(v["a_ok"] == 1 and v["b_ok"] == 1 and VW.copy_ok(bytes(fl.mem), "a", want["a"]) and VW.copy_ok(bytes(fl.mem), "b", want["b"]),
                    f"{case}: both copies check out after the boot (firmware + host)")
            r.check(any("boot after a flash (video)" in ln and "written + verified" in ln for ln in r.sys_lines()), f"{case}: one boot line 'boot after a flash (video)' logged (#497)")
        elif case in ("d-a-own", "d-b-own"):
            r.check(v["state"] == ST_FAIL and v["why"] == W_GUARD and not fl.erases and not fl.programs and r.reset_seen == 0,
                    f"{case}: sector of bank {own} refused by {key.upper()}'s guard before any erase", str(v))
        elif case == "d-a-stale":
            r.check(v["state"] == ST_FAIL and v["why"] == W_COPY and v["a_ok"] == 0 and v["b_ok"] == 1 and not fl.erases,
                    "d-a-stale: A differs from this build -> 0x14 refused (16), nothing erased; B ok", str(v))
            v2, _ms, _l = r.run_cmd(tc=TC_VFLASH)
            r.check(v2["state"] == ST_OK and v2["copy"] == 1 and v2["sec_ok"] == len(secs), "d-a-stale: the 0x12 check runs on copy B", str(v2))
            fl.mem[poke] ^= 0xFF
    if "d-halt" in cases:
        halt_case(r)


def halt_case(r: Run) -> None:
    """d-halt (#485): copy A image run, one sector whose header CRC32 never matches: read-back fails twice (retry) -> VfuHalt. The copy
    publishes FAIL (seq + 1) before its EA = 0 loop, so the host's poll ends then; a chip reset after (ISP rescue stand-in) reports the run."""
    fl, img, sct = r.fl, r.img0, 0x25
    fl.erases, fl.programs, fl.wrsr, fl.refused, fl.ea, fl.tl, fl.sr = [], [], [], 0, set(), [], SR_OPEN
    fl.on_erase = fl.on_page = None
    plan = E.plan(img, [sct], None, 0x403)
    h = plan.header
    h.sectors = [(x, m, crc ^ 1) for x, m, crc in h.sectors]
    blob = h.pack().ljust(h.hdr_records * F.PAGE, b"\0")
    plan.records[:h.hdr_records] = [F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]) for k in range(h.hdr_records)]
    r.pb.mem, r.pb.n_reads, r.pb.drop = ddr_bursts(plan, "180"), 0, {}
    v, ms, _lines = r.run_cmd(tc=TC_VFIMAGE, budget=BUDGET + REC_INSTR * len(plan.records))
    rec = bytes(r.m.rd(r.m.addr("g_stAwtoVfRes"), RES_N + 1))
    say(f"[d-halt] state {v['state']} why {v['why']} flags {v['wr_flags']:#x} done {v['wr_done']} pages {v['wr_pages']}; reset {r.reset_seen}; "
        f"erases {[hex(x >> 12) for x in fl.erases]}; run record {rec.hex()}; sim wall {ms:.0f} ms")
    r.check(v["state"] == ST_FAIL and v["why"] == 10 and v["wr_flags"] & (WR_F_RETRY | 1) == (WR_F_RETRY | 1) and r.reset_seen == 0
            and fl.erases == [sct * F.SECTOR] * 2 and rec[0] == RES_MAGIC and rec[RES_HALT] == 1,
            "d-halt: read-back fails after the retry -> halt record + FAIL published (seq + 1) with the copy still looping, no reset", str(v))
    r0 = r.resets()
    before = set(r.sys_lines())
    fl.mem[sct * F.SECTOR:(sct + 1) * F.SECTOR] = img[sct * F.SECTOR:(sct + 1) * F.SECTOR]     # the ISP rescue's content
    r.chip.reset(r.m)
    r.wait_boot(r0)
    new = r.sys_lines(before)
    for ln in new:
        if "before this reset" in ln:
            say(f"      {ln}")
    r.check(any("before this reset FAILED" in ln and ln.rstrip().endswith(":10") for ln in new)
            and any(f"before this reset:flags {v['wr_flags']} " in ln for ln in new),
            "d-halt: the boot after the reset logs the failed run (copy A, why 10) and its flags (retry bit set)")


def man_state(fl) -> str:
    m, why = FM.parse(bytes(fl.mem[MAN:MAN + F.SECTOR]))
    return f"valid, image_id {m.image_id:08x}" if m else f"invalid ({why})"


def man_cases(r: Run, cases: list[str]) -> None:
    """Device manifest in the frame (#403): m-last = copy A writes IMG_SECTORS + the manifest of the image as the LAST sector (old valid manifest
    in flash): main invalidates it before the copy's first erase, the copy writes it after every image sector verified, commit page last;
    m-cut = power cut while the copy erases a sector (B's zone, the boot survives): after the reboot the manifest is invalid, not the old one;
    the rerun completes and writes it; m-guard = the manifest listed before an image sector -> refused before any erase, old manifest intact."""
    img = r.img0
    for case in cases:
        fl = r.fl
        fl.erases, fl.programs, fl.wrsr, fl.refused, fl.ea, fl.tl, fl.sr = [], [], [], 0, set(), [], SR_OPEN
        fl.on_erase = fl.on_page = None
        secs = [0x25, 0xD3] if case == "m-cut" else list(IMG_SECTORS)
        old = bytearray(img)
        for sct in secs:                                # stale device content: the run must restore the image
            old[sct * F.SECTOR:(sct + 1) * F.SECTOR] = bytes(x ^ 0x0F for x in img[sct * F.SECTOR:(sct + 1) * F.SECTOR])
            fl.mem[sct * F.SECTOR:(sct + 1) * F.SECTOR] = old[sct * F.SECTOR:(sct + 1) * F.SECTOR]
        fl.mem[MAN:MAN + F.SECTOR] = FM.build(bytes(old))       # the running image's valid manifest
        inval = [MAN]                                   # main erases a valid manifest before the copy's first erase
        if case == "m-guard":                           # manifest + sector 0x10: boot_last puts the banked 0xFD first
            pad = bytes(img).ljust(MAN, b"\xff") + FM.build(img)
            plan = E.plan(pad, [0x10, E.MAN_SECTOR], None, 0x403)
        else:
            plan = E.plan(img, secs, None, 0x403, manifest=True)
        order = [e[0] for e in plan.header.sectors]
        r.pb.mem, r.pb.n_reads, r.pb.drop = ddr_bursts(plan, "180"), 0, {}
        budget = BUDGET + REC_INSTR * len(plan.records)
        if case == "m-cut":
            def at_erase(m, fl=fl):                     # power cut right after the erase of B's zone sector (main boots without it)
                if fl.erases[-1] >> 12 == 0xD3:
                    fl.on_erase = None
                    r.chip.reset(m)
            fl.on_erase = at_erase
            r0 = r.resets()
            r.run_cmd(tc=TC_VFIMAGE, budget=budget, until_reset=True)
            r.wait_boot(r0)
            st = man_state(fl)
            say(f"[{case}] cut after the erase of 0xd3 (erases {[hex(x >> 12) for x in fl.erases]}); after the reboot the manifest is {st}")
            r.check(fl.erases[0] == MAN and st.startswith("invalid"), "m-cut: manifest erased before the copy's first erase; after the cut it is "
                    "invalid (the old one is gone: the next I2C flash diffs from the device)", st)
            fl.erases, fl.programs = [], []
            inval = []                                  # the rerun finds it invalid already: no erase before the image
        v, ms, lines = r.run_cmd(tc=TC_VFIMAGE, budget=budget)
        st = man_state(fl)
        prog_s = [x >> 12 for x in fl.programs]
        say(f"[{case}] state {v['state']} why {v['why']} done {v['wr_done']} pages {v['wr_pages']} reset {r.reset_seen}; header order "
            f"{[hex(x) for x in order]}; erases {[hex(x >> 12) for x in fl.erases]}; manifest {st}; sim wall {ms:.0f} ms")
        for ln in lines:
            say(f"      {ln}")
        if case == "m-guard":
            r.check(v["state"] == ST_FAIL and v["why"] == W_GUARD and not fl.erases and not fl.programs and st.startswith("valid"),
                    "m-guard: manifest not last -> refused by the guard before any erase; the old manifest stays valid", str(v))
            continue
        want = FM.build(img)
        man_pg = [i for i, x in enumerate(prog_s) if x == E.MAN_SECTOR]
        img_pg = [i for i, x in enumerate(prog_s) if x != E.MAN_SECTOR]
        r.check(v["state"] == ST_OK and v["wr_done"] == len(secs) + 1 and r.reset_seen == 1 and order[-1] == E.MAN_SECTOR,
                f"{case}: {len(secs)} sectors + the manifest written + verified, self-reset", str(v))
        r.check(fl.erases == inval + [x << 12 for x in order], f"{case}: erase order = {'manifest (invalidated by main), ' if inval else ''}"
                "the image in header order, the manifest (written last)",
                str([hex(x >> 12) for x in fl.erases]))
        r.check(bool(man_pg) and bool(img_pg) and min(man_pg) > max(img_pg) and fl.programs[-1] >> 8 == (MAN + FM.COMMIT_AT) >> 8,
                f"{case}: manifest pages programmed after every image page, the commit page last")
        r.check(bytes(fl.mem[MAN:MAN + F.SECTOR]) == want and st.startswith("valid")
                and FM.parse(want)[0].matches(bytes(fl.mem[:len(img)])) == list(range(len(img) // F.SECTOR)),
                f"{case}: flash manifest == flash_manifest.build(image) (rtd_flash_image's bytes), valid, every sector matches")


def arm_cases(r: Run, cases: list[str]) -> None:
    """One-command run (test cmd 0x1B, #403): a-noframe = no flash frame in DDR -> why 18 after the arm limit, SDK memory mode back, nothing
    erased; a-limited = the frame in limited range (amdgpu HDMI YCbCr, #435) -> the same, logged once, no watchdog reset;
    a-scratch = copy A on the scratch sector from ucGo 0x04: flash-frame mode, the frame's ladder at line 0 (rotation off, plain), freeze
    on one frame (IVS model), write, mode back; a-image = image A from ucGo 0 (no ucGo write: 3 host messages) + the manifest, reset."""
    img = r.img0
    force = r.m.addr("g_ucAwtoMemForce")
    for case in cases:
        fl = r.fl
        fl.erases, fl.programs, fl.wrsr, fl.refused, fl.ea, fl.tl, fl.sr = [], [], [], 0, set(), [], SR_OPEN
        fl.on_erase = fl.on_page = None
        r.ivs.on = True
        r.w.frz = []
        if case == "a-scratch":
            plan = E.plan(E.test_image(SCRATCH), [SCRATCH], None, 0x403)
            fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR] = bytes(range(256)) * 16
            go = ARM_SCRATCH_A
        else:
            plan = E.plan(img, list(IMG_SECTORS), None, 0x403, manifest=True)
            for sct in IMG_SECTORS:
                fl.mem[sct * F.SECTOR:(sct + 1) * F.SECTOR] = bytes(x ^ 0x0F for x in img[sct * F.SECTOR:(sct + 1) * F.SECTOR])
            go = ARM_IMAGE_A
        r.pb.mem = {} if case == "a-noframe" else ddr_bursts(plan, "off")
        if case == "a-limited":                         # amdgpu HDMI YCbCr: every byte lands as 16 + v x 219 / 255 (#435 cap-state)
            r.pb.mem = {u: bytes(round(16 + x * 219 / 255) for x in d) for u, d in r.pb.mem.items()}
        r.pb.n_reads, r.pb.drop = 0, {}
        if case == "a-limited":                         # + ladder reads that time out (unit 1, 2026-12-09: a 50 ms READ_FLAG wait bit the 44.6 ms WDT)
            r.pb.drop = {2 * ddr_of(F.copy_base(0), "off"): 3 * 8}
        n_sys = set(r.sys_lines())
        v, ms, lines, msgs = r.run_arm(go, BUDGET + REC_INSTR * len(plan.records))
        r.ivs.on = False
        t_end = r.m.wall_ms
        while r.m.wall_ms - t_end < SETUP_MS:           # the restore's display set-up runs on: the next case's freeze bits must not race it
            r.m.run(CHUNK)
        sysl = r.sys_lines(n_sys)
        say(f"[{case}] host messages {msgs}; state {v['state']} why {v['why']} done {v['wr_done']} pages {v['wr_pages']} reset {r.reset_seen}; "
            f"erases {[hex(x >> 12) for x in fl.erases]}; freeze writes {[(hex(a_), b_) for a_, b_, _f in r.w.frz][:6]}; force {r.m.rd(force)[0]}; "
            f"sim wall {ms:.0f} ms")
        for ln in lines:
            say(f"      {ln}")
        for ln in sysl:
            if "flash frame" not in ln:
                say(f"      ring: {ln}")
        r.check(msgs == (3 if go == 0 else 6), f"{case}: the host sends {msgs} debug-slave messages to start the run")
        r.check(any("flash frame armed:" in ln for ln in lines), f"{case}: arm lines logged (the run's reset can push the first out of the ring window)")
        if case == "a-limited":
            r.check(v["state"] == ST_FAIL and v["why"] == W_NOFRAME and not fl.erases and not fl.programs and ARM_LIMIT_MS <= ms
                    and r.reset_seen == 0, f"a-limited: limited-range ladder -> refused (18) after the {ARM_LIMIT_MS} ms limit, no reset", f"{v} {ms:.0f} ms")
            r.check(sum("no frame ladder at DDR line 0 in time, last probe why 17" in ln for ln in lines) == 1,
                    "a-limited: the wrong-range ladder logged once, at the limit")
        elif case == "a-noframe":
            r.check(v["state"] == ST_FAIL and v["why"] == W_NOFRAME and not fl.erases and not fl.programs and ARM_LIMIT_MS <= ms,
                    f"a-noframe: no frame -> refused (18) after the {ARM_LIMIT_MS} ms limit, nothing erased", f"{v} {ms:.0f} ms")
        elif case == "a-scratch":
            r.check(v["state"] == ST_OK and fl.erases == [SCRATCH * F.SECTOR] and v["wr_flags"] == WR_FLAGS_ALL and
                    fl.mem[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR] == E.test_image(SCRATCH)[SCRATCH * F.SECTOR:(SCRATCH + 1) * F.SECTOR],
                    "a-scratch: flash-frame mode, frame found, frozen, the scratch sector written", str(v))
            r.check(any("flash-frame mode up" in ln for ln in lines) and any("frame seen in DDR and frozen" in ln for ln in lines),
                    "a-scratch: mode + frame lines logged")
            r.check(any(a_ == R_CAP_M1_FREEZE and b_ & FREEZE_BIT for a_, b_, _f in r.w.frz), "a-scratch: the firmware froze the capture itself")
        else:
            r.check(v["state"] == ST_OK and v["wr_done"] == len(IMG_SECTORS) + 1 and r.reset_seen == 1 and man_state(fl).startswith("valid"),
                    "a-image: armed image run + manifest last, self-reset, manifest valid", f"{v} {man_state(fl)}")
        if case != "a-image":
            r.check(r.m.rd(force)[0] == 0 and any("capture back to the SDK memory mode" in ln for ln in lines),
                    f"{case}: the firmware put the SDK memory mode back itself (no host 0x0D)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bin", type=Path)
    ap.add_argument("map", type=Path)
    ap.add_argument("--image")
    ap.add_argument("--sectors", default="1,2")
    ap.add_argument("--case", action="append")
    a = ap.parse_args()
    cases = a.case or ["clean", "plain", "copy0-record", "all-copies", "sector-crc", "live", "no-ladder", "timeouts", "e7", "e9", "nibble1", "range",
                       "w-clean", "w-retry", "w-all-bad", "w-guard", "w-two", "w-live",
                       "e-clean", "e-clean-b", "e-seccrc", "e-fletch", "e-progress", "i-clean", "i-guard", "i-lost", "d-a-own", "d-b-own", "d-a-stale", "d-cut1", "d-cut2", "d-halt", "w-events",
                       "a-noframe", "a-limited", "a-scratch", "m-guard", "m-last", "m-cut", "a-image"]
    wcases = [c for c in cases if c.startswith("w-")]
    ecases = [c for c in cases if c[:2] in ("e-", "i-")]
    dcases = [c for c in cases if c.startswith("d-")]
    mcases = [c for c in cases if c[:2] in ("m-", "a-")]
    cases = [c for c in cases if c[:2] not in ("w-", "e-", "i-", "d-", "m-", "a-")]
    _img, sec, plan = load(a)
    r = Run(a)
    n_pages = plan.header.pages
    npg = len(plan.records)
    say(f"video_flash_sim {a.bin.name}: sectors {sec}, {n_pages} page records + {plan.header.hdr_records} header")
    r.check(r.fl.sr == SR_OPEN and r.fl.wrsr == [SR_OPEN], "boot: a protected flash (0x9C) opened once (AwtoFlashOpenBoot, one WRSR)", str(r.fl.wrsr))
    for case in cases:
        rot = "off" if case == "plain" else "180"
        mem = ddr_bursts(plan, rot)
        if case == "copy0-record" or case == "all-copies":
            k = 3
            for c in range(1 if case == "copy0-record" else F.COPIES):
                u = 2 * ddr_of(F.record_burst(c, k) + 5, rot)
                mem[u] = bytes(x ^ 0x5A for x in mem[u]) if u in mem else bytes(16)
        if case == "no-ladder":
            mem = {u: bytes([0x7B] * 16) for u in mem}                # flat grey everywhere: no ladder at either end
        k_err = plan.header.hdr_records + 3                             # a page record
        if case in ("e7", "e9", "nibble1"):                             # copy 0 only: e7 = every symbol +-7 (decodes); e9 / nibble1 = one symbol off
            err = {"e7": lambda i, s: s + (7 if i % 2 else -7), "e9": lambda i, s: s + (9 if i == 40 and s < 240 else -9 if i == 40 else 0),
                   "nibble1": lambda i, s: s + (16 if i == 40 and s < 240 else -16 if i == 40 else 0)}[case]
            for i, g in enumerate(rec_stored(plan, k_err, err)):
                mem[2 * ddr_of(F.record_burst(0, k_err) + i, rot)] = g
        if case == "range":                                             # ladder +8 in every copy: ascending, off 16k + 8
            for c in range(F.COPIES):
                for i in range(F.LADDER_BURSTS):
                    u = 2 * ddr_of(F.copy_base(c) + i, rot)
                    mem[u] = bytes(min(x + 8, 255) for x in mem[u])
        r.pb.mem = mem
        r.pb.drop = {}
        r.pb.n_reads = 0
        if case == "timeouts":
            r.pb.drop = {2 * ddr_of(F.record_burst(0, 2) + 7, rot): 5}      # 5 timeouts (< 8 tries): the burst is re-read, the record passes
        if case == "sector-crc":                          # a valid header (all CRCs pass) whose table lists a wrong CRC32 for sector 1
            h = plan.header
            h.sectors = [(h.sectors[0][0], h.sectors[0][1], h.sectors[0][2] ^ 1), *h.sectors[1:]]
            blob = h.pack().ljust(h.hdr_records * F.PAGE, b"\0")
            sent = F.level_sent()
            for k in range(h.hdr_records):
                lv0 = F.to_symbols(F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]))
                for c in range(F.COPIES):
                    for i in range(F.REC_BURSTS):
                        mem[2 * ddr_of(F.record_burst(c, k) + i, rot)] = sent[F.preswap(lv0)[i * 16:(i + 1) * 16]].tobytes()
        v, ms, lines = r.run_cmd(frozen=case != "live")
        say(f"[{case}] state {v['state']} why {WHY.get(v['why'])} sectors {v['sectors']} pages {v['pages']} alt {v['alt']} lost {v['lost']} "
            f"sec ok/bad {v['sec_ok']}/{v['sec_bad']} burst retries {v['retry']} fw {v['ms']} ms, sim wall {ms:.1f} ms, MCU_DC reads {r.pb.n_reads}")
        for ln in lines:
            say(f"      {ln}")
        if case in ("clean", "plain"):
            r.check(v["state"] == ST_OK and v["pages"] == n_pages and v["sec_ok"] == len(sec) and v["sec_bad"] == 0 and v["lost"] == 0 and v["alt"] == 0,
                    f"{case}: every record CRC ok, every sector CRC matches the header table", str(v))
            r.check(r.pb.n_reads == F.LADDER_BURSTS + F.REC_BURSTS * (npg + len(sec)) + (case == "clean"), f"{case}: port B only, ladder + every record + one header re-read per sector (+1 burst: the plain ladder probe before the flipped one)", f"{r.pb.n_reads} reads")
            if case == "clean":
                per = ms / max(n_pages + plan.header.hdr_records * (1 + len(sec)), 1)
                say(f"  [clean] sim wall {ms:.1f} ms for {n_pages} pages + {plan.header.hdr_records} header records + {len(sec)} entry re-reads: {per:.2f} ms per record (with the free-running DDR model)")
            r.check(any("sector(s) match" in ln for ln in lines) and not any("differ" in ln or "lost" in ln for ln in lines), f"{case}: sync log lines say so", "; ".join(lines))
        elif case == "copy0-record":
            r.check(v["state"] == ST_OK and v["alt"] == 1 and v["lost"] == 0 and v["sec_ok"] == len(sec), "one bad record in copy 0: read from copy 1, result ok", str(v))
        elif case == "all-copies":
            r.check(v["state"] == ST_FAIL and v["why"] == 3 and v["lost"] == 1 and v["sec_bad"] >= 1, "a record bad in every copy: lost, its sector not verified, result FAIL", str(v))
            r.check(any("lost in every copy" in ln for ln in lines), "all-copies: the log says a record was lost")
        elif case == "sector-crc":
            r.check(v["state"] == ST_FAIL and v["sec_bad"] == 1 and v["sec_ok"] == len(sec) - 1 and v["lost"] == 0, "a wrong sector CRC in the header table: that sector bad, the others ok", str(v))
        elif case == "live":
            r.check(v["state"] == ST_FAIL and v["why"] == 1 and r.pb.n_reads == 0, "capture not frozen: refused, no DDR read", str(v))
        elif case == "no-ladder":
            r.check(v["state"] == ST_FAIL and v["why"] == 6 and v["pages"] == 0, "no ladder at DDR line 0 or 1079: refused, nothing decoded", str(v))
        elif case == "timeouts":
            r.check(v["state"] == ST_OK and v["retry"] >= 1 and v["lost"] == 0, "a burst that times out is re-read, the record still passes", str(v))
        elif case == "e7":
            r.check(v["state"] == ST_OK and v["alt"] == 0 and v["lost"] == 0, "every symbol of a record +-7 off its level: still decodes from copy 0", str(v))
        elif case in ("e9", "nibble1"):
            r.check(v["state"] == ST_OK and v["alt"] == 1 and v["lost"] == 0 and v["sec_ok"] == len(sec),
                    f"{case}: one symbol off by {9 if case == 'e9' else 16}: the record CRC-32 refuses copy 0, copy 1 delivers, sectors match", str(v))
        elif case == "range":
            r.check(v["state"] == ST_FAIL and v["why"] == 17 and v["pages"] == 0, "ladder off 16k + 8: refused (17), nothing decoded", str(v))
    write_cases(r, [c for c in wcases if c != "w-events"])
    engine_cases(r, ecases)
    arm_cases(r, [c for c in mcases if c.startswith("a-")])     # before w-events: it leaves the input unplugged (the arm needs ACTIVE)
    write_cases(r, [c for c in wcases if c == "w-events"])
    dual_cases(r, dcases)                               # last: chip resets (the sim's eDP retrain after a warm reset fails, w-events reads the LED owner)
    man_cases(r, [c for c in mcases if c.startswith("m-")])
    say(f"{'PASS' if not r.fails else 'FAIL'}: {r.fails} failed check(s)")
    return 1 if r.fails else 0


if __name__ == "__main__":
    sys.exit(main())
