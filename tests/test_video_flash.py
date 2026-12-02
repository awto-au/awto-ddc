"""Flash-over-video frame format (awto-ddc#403 stage 1): image -> frame -> simulated DDR capture -> decode -> identical bytes.

Simulated DDR: frame row 2L -> chip A line L (x mirrored), row 2L+1 -> chip B line L; stored = LUT inverse of the sent value + noise.
retry counts used here are test values, not decisions (#403 Q2).
"""
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import video_flash_decode as D
import video_flash_encode as E
import video_flash_fmt as F

TEST_TRIES = 8
POL_B = D.Policy(TEST_TRIES, ("b",))
POL_BA = D.Policy(TEST_TRIES, ("b", "a"))


def make_image(sectors=12, seed=7, blank_pages=((2, 3), (5, 0))):
    rng = np.random.default_rng(seed)
    img = bytearray(rng.integers(0, 256, sectors * F.SECTOR, dtype=np.uint8).tobytes())
    img[6 * F.SECTOR:7 * F.SECTOR] = bytes([0xFF]) * F.SECTOR            # a blank sector: not sent
    for s, p in blank_pages:
        img[s * F.SECTOR + p * F.PAGE:s * F.SECTOR + (p + 1) * F.PAGE] = bytes([0xFF]) * F.PAGE
    return bytes(img)


def capture(frame: np.ndarray, noise: int = 0, seed: int = 3, curve=None):
    """(chip A, chip B) memory-order stored bytes from the 4K frame as the capture sees it (rotate 180: memory p = frame x 3839 - p)."""
    st = frame.astype(np.int32)                 # format 2: full range, NVIDIA stores sent (+- the dither below; design 11)
    rng = np.random.default_rng(seed)
    if noise:
        centre = st
        ext = np.zeros(centre.shape, bool)                                                   # 16k + 8: every level has +-7 margin
        st = np.where(ext, st, st + rng.integers(-noise, noise + 1, st.shape))
    if curve is not None:
        st = curve(st)
    st = np.clip(st, 0, 255).astype(np.uint8)
    a = st[0::2][:, ::-1, :].reshape(-1)
    b = st[1::2][:, ::-1, :].reshape(-1)
    return a.copy(), b.copy()


class PortDdr:
    """Per-port memory, optional port A burst drops (read timeout)."""

    def __init__(self, a, b, drop_a=0.0, seed=1):
        self.m, self.drop, self.rng = {"a": a, "b": b}, drop_a, np.random.default_rng(seed)

    def read_burst(self, port, burst):
        if port == "a" and self.rng.random() < self.drop:
            return None
        return F.swap_halves(self.m[port][burst * 16:burst * 16 + 16].tobytes())


@pytest.fixture(scope="module")
def sent():
    img = make_image()
    p = E.plan(img, session=0x1234)
    lv = E.memory_levels(p, seed=5)
    fr = E.frame_from_levels(lv)
    return img, p, lv, fr


@pytest.fixture(scope="module")
def cap(sent):
    return capture(sent[3], noise=1)


def sectors_sent(img):
    return {i for i in range(len(img) // F.SECTOR) if i != 6}


def test_record_geometry():
    assert F.REC_B == 272 and F.REC_SYM == 544 and F.REC_BURSTS * 8 == F.REC_B
    r = F.pack_record(F.SYNC_PAGE, 0x123, bytes(range(256)))
    assert len(r) == F.REC_B and F.unpack_record(r, F.SYNC_PAGE) == (0x123, bytes(range(256)))
    assert F.copy_stride(7) % 3 == 0 and F.copy_stride(7) * 7 <= F.CAP_BURSTS
    for c in range(7):
        assert F.copy_base(c) * 16 % 48 == 0


def test_full_image_fits_seven_copies():
    """2917 non-blank pages / 202 sectors as in the design: one copy uses about 90 % of its stride (not 12.8 % of the chip: stride = 1/7 of it)."""
    rng = np.random.default_rng(1)
    img = bytearray(bytes([0xFF]) * (224 * F.SECTOR))
    pages = 0
    for s in range(202):
        n = min(16, 2917 - pages - (201 - s))            # 2917 pages over 202 sectors, at least one page each
        for p in range(n):
            img[s * F.SECTOR + p * F.PAGE:s * F.SECTOR + (p + 1) * F.PAGE] = rng.integers(0, 255, F.PAGE, dtype=np.uint8).tobytes()
        pages += n
    assert pages == 2917
    p = E.plan(bytes(img))
    assert len(p.header.sectors) == 202
    assert len(p.records) * F.REC_BURSTS + F.LADDER_BURSTS <= F.copy_stride()


def test_frame_geometry_and_levels(sent):
    _, _, lv, fr = sent
    m = lv.reshape(F.LINES, F.W, 3)
    sentv = F.level_sent()
    assert np.array_equal(fr[0::2][:, ::-1, :], sentv[m])
    assert np.array_equal(fr[1::2], fr[0::2])
    assert list(sentv) == [16 * k + 8 for k in range(16)]                       # format 2: high nibble = level, +-7 margin


def test_roundtrip_exact(sent, cap):
    img, p, _, _ = sent
    r = D.decode(PortDdr(*cap), POL_B)
    assert r.ok, D.summary(r)
    assert set(r.sectors) == sectors_sent(img)
    out = r.image(size=len(img))
    assert out == img.replace(img[6 * F.SECTOR:7 * F.SECTOR], bytes([0xFF]) * F.SECTOR)
    assert r.header.session == 0x1234 and r.header.pages == len(p.header.page_tags())
    assert all(a[0].why == "ok" and a[0].copy == 0 for a in r.attempts.values())      # clean frame: copy 0 every time


def test_curve_off_16k8_is_refused(sent):
    """Format 2 has no calibration: a sink curve that moves levels past +-7 fails the ladder check (no wrong data)."""
    _img, _, _, fr = sent
    a, b = capture(fr, noise=1, curve=lambda s: 255 * (s / 255.0) ** 1.15)
    r = D.decode(PortDdr(a, b), POL_B)
    assert not r.ok and not r.sectors


def test_port_a_drops(sent, cap):
    """25 % of port A bursts time out; reads retried."""
    img, _, _, _ = sent
    r = D.decode(PortDdr(*cap, drop_a=0.25), D.Policy(TEST_TRIES, ("a",)))
    assert r.ok, D.summary(r)
    assert r.image(size=len(img))[:F.SECTOR] == img[:F.SECTOR]


def test_noise_within_calibration(sent):
    _, _, _, fr = sent
    a, b = capture(fr, noise=3)                       # ladder +-3 and data +-3 stay inside the +-7 margin (midpoint error adds)
    assert D.decode(PortDdr(a, b), POL_B).ok


def test_noise_beyond_margin_is_refused_not_wrong(sent):
    """+-9 (ladder and data) flips symbols: records fail their CRC in every copy; nothing wrong is returned."""
    _, _, _, fr = sent
    a, b = capture(fr, noise=9)
    r = D.decode(PortDdr(a, b), POL_B)
    assert not r.ok
    assert all(F.crc32(d) is not None for d in r.pages.values())
    for t, d in r.pages.items():                      # whatever was accepted is byte-identical to the source
        assert d == sent[0][t * F.PAGE:(t + 1) * F.PAGE]


def flip(mem, burst, off=0):
    mem[burst * 16 + off] = mem[burst * 16 + off] + 30 if mem[burst * 16 + off] < 200 else mem[burst * 16 + off] - 30


def test_corrupt_record_falls_back_to_next_copy(sent, cap):
    img, p, _, _ = sent
    a, b = cap[0].copy(), cap[1].copy()
    k = p.header.hdr_records + 5
    flip(b, F.record_burst(0, k) + 10, 3)             # payload symbol of record k, port B copy 0
    flip(b, F.record_burst(1, k) + 20, 9)             # and copy 1
    r = D.decode(PortDdr(a, b), POL_B)
    assert r.ok, D.summary(r)
    assert [x.why for x in r.attempts[k]] == ["crc", "crc", "ok"] and r.attempts[k][-1].copy == 2
    assert r.image(size=len(img))[:F.SECTOR * 2] == img[:F.SECTOR * 2]


def test_other_port_is_used_before_next_copy_if_listed(sent, cap):
    _, p, _, _ = sent
    a, b = cap[0].copy(), cap[1].copy()
    k = p.header.hdr_records + 2
    flip(b, F.record_burst(0, k) + 4, 0)
    r = D.decode(PortDdr(a, b), D.Policy(TEST_TRIES, ("b", "a")))
    assert r.ok
    assert [(x.port, x.copy, x.why) for x in r.attempts[k]][:2] == [("b", 0, "crc"), ("b", 1, "ok")]


def test_all_copies_corrupt_is_reported(sent, cap):
    _, p, _, _ = sent
    a, b = cap[0].copy(), cap[1].copy()
    k = p.header.hdr_records + 7
    tag = p.header.page_tags()[7]
    for c in range(F.COPIES):
        flip(b, F.record_burst(c, k) + 7, 5)
    r = D.decode(PortDdr(a, b), POL_B)
    assert not r.ok and r.lost == [k]
    assert tag not in r.pages                          # a failing record never reaches the output
    assert (tag // F.PAGES_PER_SECTOR) not in r.sectors
    with pytest.raises(ValueError):
        r.image()
    r2 = D.decode(PortDdr(a, b), POL_BA)               # port A has clean copies
    assert r2.ok


def test_sector_crc_catches_wrong_sector_table(sent, cap):
    """Page records all verify but the sector CRC in the header disagrees: refused (bad_sectors)."""
    img, _, _, _ = sent
    p = E.plan(img)
    s, m, c = p.header.sectors[0]
    p.header.sectors[0] = (s, m, c ^ 1)
    blob = p.header.pack().ljust(p.header.hdr_records * F.PAGE, b"\0")
    p.records[:p.header.hdr_records] = [F.pack_record(F.SYNC_HDR, k, blob[k * F.PAGE:(k + 1) * F.PAGE]) for k in range(p.header.hdr_records)]
    a, b = capture(E.frame_from_levels(E.memory_levels(p, 5)), noise=1)
    r = D.decode(PortDdr(a, b), POL_B)
    assert not r.ok and r.bad_sectors == [s] and s not in r.sectors


def test_header_all_copies_corrupt(sent, cap):
    a, b = cap[0].copy(), cap[1].copy()
    for c in range(F.COPIES):
        flip(b, F.record_burst(c, 0) + 3, 1)
    r = D.decode(PortDdr(a, b), POL_B)
    assert not r.ok and r.header is None and r.errors


def test_bad_ladder_skips_copy(sent, cap):
    a, b = cap[0].copy(), cap[1].copy()
    b[F.copy_base(0) * 16:F.copy_base(0) * 16 + 48] = 100         # flat ladder: not ascending
    r = D.decode(PortDdr(a, b), POL_B)
    assert r.ok
    assert r.attempts[0][0].why == "ladder not ascending" and r.attempts[0][-1].copy == 1


def test_wrong_copy_count_refused(sent, cap):
    r = D.decode(PortDdr(*cap), D.Policy(TEST_TRIES, ("b",), 5))
    assert not r.ok


def test_incremental_sector_list(sent):
    img, _, _, _ = sent
    base = bytearray(img)
    base[3 * F.SECTOR + 100] ^= 0xFF
    base[9 * F.SECTOR] ^= 0x55
    p = E.plan(img, base=bytes(base))
    assert sorted(s for s, _, _ in p.header.sectors) == [3, 9]
    a, b = capture(E.frame_from_levels(E.memory_levels(p, 5)), noise=1)
    r = D.decode(PortDdr(a, b), POL_B)
    assert r.ok and set(r.sectors) == {3, 9}
    assert r.image(base=bytes(base)) == img                     # sent sectors over the old image = the new image
    assert E.plan(img, sectors=[4, 1]).header.sectors[0][0] in (1, 4)


def test_write_order_is_boot_last():
    img = np.random.default_rng(2).integers(0, 255, 40 * F.SECTOR, dtype=np.uint8).tobytes()
    p = E.plan(img, sectors=[0, 1, 16, 17, 31])
    assert [s for s, _, _ in p.header.sectors] == [31, 16, 17, 0, 1]      # banked of banks 1.. first, bank 0 common (reset vector) last


def test_cli_roundtrip(tmp_path, sent, cap):
    img = sent[0]
    (tmp_path / "mem.bin").write_bytes(cap[1].tobytes())
    sys.argv = ["x", "--dump", str(tmp_path / "mem.bin"), "--burst-tries", "3", "--ports", "b", "--out", str(tmp_path / "out.bin")]
    assert D.main() == 0
    out = (tmp_path / "out.bin").read_bytes()
    assert len(out) == 12 * F.SECTOR and out[:6 * F.SECTOR] == img[:6 * F.SECTOR] and out[7 * F.SECTOR:] == img[7 * F.SECTOR:]


def test_reads_file_ddr(sent, cap):
    """ddr_capture_check reads-file shape: addr in 8 B units, halves swapped; unsampled bursts are timeouts."""
    b = cap[1]
    reads = [{"addr": 2 * k, "hex": F.swap_halves(b[k * 16:k * 16 + 16].tobytes()).hex()} for k in range(F.copy_base(2) + 3)]
    r = D.decode(D.ReadsDdr(reads), POL_B)
    assert r.ok                                         # copies 0..1 are in the sampled range


# ---- C model of the firmware decode loop (fw/test/video_flash.c) against the Python reference
@pytest.fixture(scope="module")
def cmodel(tmp_path_factory):
    import shutil
    import subprocess
    if shutil.which("gcc") is None:
        pytest.skip("gcc missing")
    out = tmp_path_factory.mktemp("vf") / "vfm"
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wextra", "-DVF_HOST", "-I", str(ROOT / "tests"), "-I", str(ROOT / "fw/test"), "-o", str(out), str(ROOT / "tests/video_flash_model.c")], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return out


def run_c(exe, mem, tmp_path, copy):
    import subprocess
    f = tmp_path / "mem.bin"
    f.write_bytes(mem.tobytes())
    r = subprocess.run([str(exe), str(f), str(copy), str(F.COPIES)], capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_c_model_matches_reference(cmodel, sent, cap, tmp_path):
    """Per record and copy: same status class and byte-identical page as the Python reader; corrupted records fail the same way."""
    _, p, _, _ = sent
    b = cap[1].copy()
    nh = p.header.hdr_records
    flip(b, F.record_burst(0, nh + 3) + 12, 2)                      # payload nibble of page record 3: CRC
    b[(F.record_burst(0, nh + 4)) * 16 + 2] = 0                      # sync/tag bytes of record 4: crc catches it first
    lines = run_c(cmodel, b, tmp_path, 0)
    assert lines[0] == "L 0"
    rd = D.Reader(PortDdr(cap[0], b), POL_B)
    code = {0: "ok", 2: "crc", 3: "sync", 4: "tag", 1: "burst timeout"}
    recs = [ln.split() for ln in lines[1:]]
    assert len(recs) == len(p.records)
    for ln in recs:
        k, st = int(ln[1]), int(ln[2])
        sync = F.SYNC_HDR if k < nh else F.SYNC_PAGE
        py = rd.record("b", 0, k, sync)
        if st == 0:
            assert not isinstance(py, str) and py[0] == int(ln[3]) and (k < nh or py[1].hex() == ln[4])
        else:
            assert isinstance(py, str) and py == code[st]
    assert {int(x[1]) for x in recs if x[2] != "0"} == {nh + 3, nh + 4}


def test_c_model_bad_ladder(cmodel, sent, cap, tmp_path):
    b = cap[1].copy()
    b[F.copy_base(1) * 16:F.copy_base(1) * 16 + 48] = 77
    assert run_c(cmodel, b, tmp_path, 1) == ["L 5"]


def test_crc_table_header_current():
    """fw/test/video_flash_crctab.inc = the CRC-32 table split per byte (generated text, kept honest here)."""
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        t.append(c)
    out = "/* generated by tests/test_video_flash.py::test_crc_table_header_current: CRC-32/ISO-HDLC table split per byte (big-endian bytes 0 = MSB). Do not edit. */\n"
    for k in range(4):
        out += f"static const u8 CD vf_t{k}[256] = {{\n"
        for r in range(0, 256, 16):
            out += "    " + ", ".join(f"0x{(t[i] >> (24 - 8 * k)) & 255:02X}" for i in range(r, r + 16)) + ",\n"
        out += "};\n"
    assert (ROOT / "fw/test/video_flash_crctab.inc").read_text() == out


def test_dw8051_cost_probe():
    """The firmware-shaped loop builds with the firmware flags and decodes a clean record on the DW8051 core (sdcc + fw_sim core)."""
    import shutil
    if shutil.which("makebin") is None or not Path("/usr/local/bin/sdcc").exists():
        pytest.skip("sdcc / makebin missing")
    import video_flash_fw_cost as C
    sys.argv = ["x"]
    assert C.main() == 0


# ---- stage 2 host side (scripts/video_flash_check.py): read plan + offline analysis of a sampled read set
def sampled_reads(sent, cap, secs, tmp_path, port_b_drop=()):
    import video_flash_check as K
    img = sent[0]
    f = tmp_path / "img.bin"
    f.write_bytes(img)
    p = E.plan(img, secs, None, 5)
    lv = E.memory_levels(p, 5)
    a, b = capture(E.frame_from_levels(lv), noise=1)
    reads = []
    for _label, first, n in K.sample_plan(p, F.COPIES):
        for k in range(first, first + n):
            reads.append({"port": "b", "addr": 2 * k, "hex": None if k in port_b_drop else F.swap_halves(b[k * 16:k * 16 + 16].tobytes()).hex()})
        if any(first <= k < first + n for k in port_b_drop):
            reads += [{"port": "a", "addr": 2 * k, "hex": F.swap_halves(a[k * 16:k * 16 + 16].tobytes()).hex()}
                      for k in [*range(F.LADDER_BURSTS), *range(first, first + n)]]
    return {"image": str(f), "sectors": secs, "session": 5, "seed": 5, "copies": F.COPIES, "reads": reads}


def test_sample_plan_covers_copy0_and_header_of_copy1(sent):
    import video_flash_check as K
    p = E.plan(sent[0], [1, 2], None, 5)
    st = K.sample_plan(p, F.COPIES)
    assert st[0] == ("c0 ladder", 0, F.LADDER_BURSTS)
    assert sum(n for lab, _, n in st if lab.startswith("c0 rec")) == len(p.records) * F.REC_BURSTS
    assert st[-1] == ("c1 rec 0", F.record_burst(1, 0), F.REC_BURSTS)


def test_check_sample_decodes_byte_exact(sent, cap, tmp_path):
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    j = sampled_reads(sent, cap, [1, 2, 8], tmp_path)
    assert K.analyse(j)


def test_check_falls_back_to_port_a_for_a_dropped_burst(sent, cap, tmp_path):
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    j = sampled_reads(sent, cap, [1, 2, 8], tmp_path, port_b_drop={F.record_burst(0, 2) + 5})
    assert any(r["port"] == "a" for r in j["reads"]) and K.analyse(j)


def test_check_reports_corrupt_read_as_failure(sent, cap, tmp_path):
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    j = sampled_reads(sent, cap, [1, 2, 8], tmp_path)
    for r in j["reads"]:
        if r["addr"] // 2 == F.record_burst(0, 1) + 7 and r["port"] == "b":
            r["hex"] = bytes(16).hex()
    assert not K.analyse(j)


def test_flip_burst_is_an_involution_and_flipped_reads_decode(sent, cap, tmp_path):
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    for b in (0, 719, 720, 777599, 12345):
        assert K.flip_burst(K.flip_burst(b)) == b
    assert K.flip_burst(0) == 1079 * K.LINE_BURSTS
    j = sampled_reads(sent, cap, [1, 2, 8], tmp_path)
    for r in j["reads"]:
        r["addr"] = 2 * K.flip_burst(r["addr"] // 2)
    j["flip"] = True
    assert K.analyse(j)


def capture_full_range(frame, seed=3):
    """NVIDIA path of unit 3 (2026-12-02): stored = sent +-1 (dither on non-extreme values), no limited-range LUT; chip A / B as capture()."""
    rng = np.random.default_rng(seed)
    st = frame.astype(np.int32)
    ext = (st <= 9) | (st >= 253)
    st = np.clip(np.where(ext, st, st + rng.integers(-1, 2, st.shape)), 0, 255).astype(np.uint8)
    flip = lambda x: x[:, ::-1, :].reshape(F.LINES, -1)[::-1].reshape(-1).copy()      # memory line L = encoded line 1079 - L (measured)
    return flip(st[0::2]), flip(st[1::2])


def test_dry_run_whole_sector_full_range_and_flipped(sent, tmp_path):
    """The hardware read logic of `video_flash_check send --copy0` against simulated DDR: flip, full range, one full sector, port B only."""
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    img = sent[0]
    f = tmp_path / "img.bin"
    f.write_bytes(img)
    p = E.plan(img, [1], None, 0x403)
    assert len(p.records) == 1 + F.PAGES_PER_SECTOR
    lv = E.memory_levels(p, 1)
    a, b = capture_full_range(E.frame_from_levels(lv))
    steps = K.sample_plan(p, F.COPIES, None, True)
    n = sum(c for _, _, c in steps)
    assert n == F.LADDER_BURSTS + 17 * F.REC_BURSTS == 581
    hold = K.PRE_READ_S + n * K.BURST_S + K.HOLD_MARGIN_COPY_S
    assert hold >= 0.9 + n * 0.355 + 1.0                     # measured 0.355 s per burst
    reads = []
    for _, first, cnt in steps:
        for k in range(first, first + cnt):
            d = K.flip_burst(k)                              # DDR burst of the encoded burst
            reads.append({"port": "b", "addr": 2 * d, "hex": F.swap_halves(b[d * 16:d * 16 + 16].tobytes()).hex(), "t": 0})
    reads += [{"port": "a", "addr": reads[F.LADDER_BURSTS]["addr"] + 2 * i,
               "hex": F.swap_halves(a[(reads[F.LADDER_BURSTS]["addr"] // 2 + i) * 16:(reads[F.LADDER_BURSTS]["addr"] // 2 + i + 1) * 16].tobytes()).hex(), "t": 0} for i in range(3)]
    j = {"image": str(f), "sectors": [1], "session": 0x403, "seed": 1, "copies": F.COPIES, "flip": True, "reads": reads}
    assert K.analyse(j)
    j["flip"] = False                                        # without the flip the same reads must not decode
    assert not K.analyse(j)


def test_flat_filler_decodes_the_same_and_is_never_accepted_as_a_record(sent):
    p = sent[1]
    flat = E.memory_levels(p, 5)                                   # default: one flat level
    rnd = E.memory_levels(p, 5, "random")
    body = len(p.records) * F.REC_BURSTS + F.LADDER_BURSTS
    assert (flat[body * 16:F.copy_stride() * 16] == E.FILLER_LEVEL).all()
    assert (flat != rnd).any() and (flat[:body * 16] == rnd[:body * 16]).all()      # only the filler differs
    lv = {"flat": flat, "random": rnd}
    out = {}
    for nm, v in lv.items():
        mem = F.level_sent()[v]                                    # stored = sent (full range), no dither: filler must not decode either way
        mem = np.clip(mem.astype(np.int32), 0, 255).astype(np.uint8)
        out[nm] = D.decode(D.DumpDdr(mem), POL_B)
        assert out[nm].ok
    assert out["flat"].sectors == out["random"].sectors
    rd = D.Reader(D.DumpDdr(F.level_sent()[flat]), POL_B)
    # every record slot of every copy past the data, and the unused tail of block 1: refused, never a record
    for c in range(F.COPIES):
        for k in range(len(p.records), len(p.records) + 40):
            if F.record_burst(c, k) + F.REC_BURSTS <= F.CAP_BURSTS:
                r = rd.record("b", c, k, F.SYNC_PAGE)
                assert isinstance(r, str), (c, k)


# ---- #405: orientation is per chip and per run; "ladder read timeout" must not be reported for bursts that were never read
def capture_oriented(frame, flip_a, flip_b, seed=3):
    """Full-range capture as capture_full_range, but each chip's line order chosen separately (unit 3, 2026-12-02: run 1 B plain / A flipped, run 2 B flipped / A plain)."""
    st = frame.astype(np.int32)
    rng = np.random.default_rng(seed)
    ext = (st <= 9) | (st >= 253)
    st = np.clip(np.where(ext, st, st + rng.integers(-1, 2, st.shape)), 0, 255).astype(np.uint8)

    def chip(x, fl):
        m = x[:, ::-1, :].reshape(F.LINES, -1)
        return (m[::-1] if fl else m).reshape(-1).copy()
    return chip(st[0::2], flip_a), chip(st[1::2], flip_b)


@pytest.mark.parametrize("fa,fb", [(True, False), (False, True), (True, True), (False, False)])
def test_detect_flips_and_decode_on_both_ports(sent, tmp_path, fa, fb):
    import video_flash_check as K
    K.LOG = tmp_path / "k.log"
    img = sent[0]
    f = tmp_path / "img.bin"
    f.write_bytes(img)
    p = E.plan(img, [1], None, 0x403)
    a, b = capture_oriented(E.frame_from_levels(E.memory_levels(p, 1)), fa, fb)
    mem = {"a": a, "b": b}
    rd = lambda port, burst: F.swap_halves(mem[port][burst * 16:burst * 16 + 16].tobytes())
    flips = K.detect_flips(rd)
    assert flips == {"a": fa, "b": fb}
    reads = []
    for port in ("b", "a"):
        for _, first, cnt in K.sample_plan(p, F.COPIES, None, True):
            for k in range(first, first + cnt):
                d = K.flip_burst(k) if flips[port] else k
                reads.append({"port": port, "addr": 2 * d, "hex": rd(port, d).hex(), "t": 0})
    j = {"image": str(f), "sectors": [1], "session": 0x403, "seed": 1, "copies": F.COPIES, "flip": flips, "reads": reads}
    for ports in (("b",), ("a",)):                                  # each port alone must give the sector (the fallback port really exists)
        res = D.decode(D.ReadsDdr(reads, K.remap_of(flips)), D.Policy(1, ports, F.COPIES))
        assert res.ok, ports
    assert K.analyse(j)
    wrong = {"a": not fa, "b": not fb}                                  # the old tool: one flip for both ports
    res = D.decode(D.ReadsDdr(reads, K.remap_of(wrong)), D.Policy(1, ("a",), F.COPIES))
    assert not res.ok


def test_unread_copy_is_not_reported_as_timeout(sent):
    """awto-ddc#405 oddity 2: copy 1 was never sampled; the report said 'ladder read timeout'."""
    reads = [{"port": "b", "addr": 2 * k, "hex": bytes(16).hex()} for k in range(3)]
    rd = D.Reader(D.ReadsDdr(reads), D.Policy(1, ("b",), F.COPIES))
    assert rd.record("b", 1, 0, F.SYNC_HDR) == "ladder not read"
    reads.append({"port": "b", "addr": 2 * F.copy_base(1), "hex": None})            # a real read-flag timeout stays a timeout
    rd = D.Reader(D.ReadsDdr(reads), D.Policy(1, ("b",), F.COPIES))
    assert rd.record("b", 1, 0, F.SYNC_HDR) == "ladder read timeout"


def test_ladder_like_and_probe_plan():
    import video_flash_check as K
    cen = F.level_centres()
    lad = bytes(int(cen[i // 3]) for i in range(16))
    assert K.ladder_like(lad.hex())
    assert not K.ladder_like(bytes([121] * 16).hex()) and not K.ladder_like(None)
    pl = K.probe_plan()
    assert {(p, c) for p, _, c in pl} == {(p, c) for p in "ab" for c in (0, 1)}
    assert all(0 <= b < F.CAP_BURSTS for _, b, _ in pl)


def test_parse_vf_matches_the_firmware_struct():
    """StAwtoVf (fw/test/video_flash.c): ucGo ucSeq ucState ucWhy, then eight big-endian words; the sim script reads the same 20 bytes."""
    import video_flash_check as K
    b = bytes([0, 7, 2, 0]) + b"".join(v.to_bytes(2, "big") for v in (3, 48, 1, 0, 3, 0, 5, 321))
    assert K.parse_vf(b) == {"go": 0, "seq": 7, "state": 2, "why": 0, "sectors": 3, "pages": 48, "alt": 1, "lost": 0, "sec_ok": 3, "sec_bad": 0,
                             "retry": 5, "ms": 321}
    assert len(b) == K.VF_BYTES


def test_install_runs_dual_writer():
    """#403 dual writer split: run 1 = the copy whose bank is untouched; banks 13 and 14 both changed = A (all but 14), then B (bank 14)."""
    import video_flash_check as K
    assert K.install_runs([0x25, 0xD3]) == [("a", [0x25, 0xD3])]
    assert K.install_runs([0x25, 0xE2]) == [("b", [0x25, 0xE2])]
    assert K.install_runs([0x00, 0xD3, 0xE2, 0xE3]) == [("a", [0x00, 0xD3]), ("b", [0xE2, 0xE3])]


def test_plan_manifest_is_the_last_sector():
    """#403: the device manifest of the image (flash_manifest.build = rtd_flash_image's bytes) is the frame's last sector, pages ascending
    (commit page 0xF00 last); the header's image id stays the image's."""
    import flash_manifest as FM
    img = make_image(sectors=20)
    p = E.plan(img, [1, 17, 3], None, 1, manifest=True)
    assert [e[0] for e in p.header.sectors][-1] == E.MAN_SECTOR
    man = FM.build(img)
    _s, mask, crc = p.header.sectors[-1]
    assert crc == F.crc32(man) and mask == E.page_mask(man) and mask >> 15 & 1
    assert p.header.image_id == FM.image_id(img)
    assert p.header.page_tags()[-1] == E.MAN_SECTOR * F.PAGES_PER_SECTOR + 15
    assert p.records[-1][F.OFF_PAY:F.OFF_CRC] == man[FM.COMMIT_AT:]


class _Slave:
    """0x35 debug slave over a byte dict: byte writes (0x01 hi, 0x03 value, 0x3B lo), block reads (0x3C + read); the test cmd byte ends the
    run at once (seq + 1, state ok). Counts messages."""

    def __init__(self, vf: int, testcmd: int):
        self.mem, self.vf, self.tc, self.msgs = {vf + 1: 5, vf + 2: 2}, vf, testcmd, 0
        self.hi = self.val = self.cmd = None

    def write(self, dev8, sub, data):
        self.msgs += 1
        if sub == 0x01:
            self.hi = data[0]
        elif sub == 0x03:
            self.val = data[0]
        elif sub == 0x3B:
            a = self.hi << 8 | data[0]
            self.mem[a] = self.val
            if a == self.tc:
                self.mem[self.vf + 1] += 1
        elif sub == 0x3C:
            self.cmd = bytes(data)
        return True

    def read(self, dev8, sub, n):
        self.msgs += 1
        lo, hi, ln, seq = self.cmd
        d = bytes(self.mem.get((hi << 8 | lo) + i, 0) for i in range(ln))
        return d + bytes([(seq + lo + hi + sum(d)) & 0xFF])

    def close(self):
        pass


@pytest.mark.parametrize("verify,arm", [(False, 3), (True, 6)])
def test_armed_run_host_messages(tmp_path, monkeypatch, verify, arm):
    """#403 one-command run: seq read before the window (2 messages), arm = test cmd 0x1B (3; + 3 for ucGo when not 0), one 4-byte poll (2)
    and the whole result (4). No mode / freeze / console / restore traffic from the host."""
    import types

    import ddr_capture_check as C
    import ddr_frame_test as T
    import ddr_freeze_test as FT
    import video_flash_check as K
    vf = 0xE000
    mp = tmp_path / "x.map"
    mp.write_text(f"D:   0000{vf:04X}  _g_stAwtoVf\nC:   00062B00  _AwtoVfArm                         video_flash\n")
    slave = _Slave(vf, FT.TESTCMD)

    dbg_cls = T.Dbg

    def dbg(unit, bus):
        d = dbg_cls.__new__(dbg_cls)
        d.bus, d.io, d.n_tx = bus, slave, 0
        return d
    monkeypatch.setattr(dbg_cls, "_raw", lambda self, s: None)
    monkeypatch.setattr(T, "Dbg", dbg)
    monkeypatch.setattr(C, "pattern_start", lambda F_, c: types.SimpleNamespace(wait=lambda timeout=None: 0))
    monkeypatch.setattr(FT, "pattern_cmd", lambda s: None)
    monkeypatch.setattr(K, "host_lines", lambda: ["x raw y"])
    monkeypatch.setattr(K.E, "write_frame", lambda f, out: None)
    monkeypatch.setattr(K.E, "memory_levels", lambda p, seed: np.zeros(8, np.uint8))
    monkeypatch.setattr(K.E, "frame_from_levels", lambda lv, rotate180=True: lv)
    a = types.SimpleNamespace(map=str(mp), unit=3, bus=1, connector="DP-3", verify=verify)
    assert K.arm_ok(a.map)
    res = K._run_write(a, None, K.COPY_TC["a"], 5.0, 0.0)
    assert res["done"] and res["msgs"] == {"before window": 2, "arm": 2 + arm, "end": 2 + arm + 6}


def test_install_sends_the_edid_sector_and_reads_the_raw_record():
    """#403 (67f7cd10 on unit 3): the EDID sector also holds bank 6's common copy, so an install must send it; the raw run record decodes."""
    import video_flash_check as K
    img = bytearray(b"\xff" * (16 * F.SECTOR))
    img[0x2000:0x2800] = b"\x11" * 0x800
    secs, skipped = K.image_sectors(bytes(img))
    assert 2 in secs and not skipped
    assert K.parse_res(bytes.fromhex("5600000d000200ac09ea0055223b")) == {"ver": 1, "copy": 0, "why": 0, "wr_flags": 13, "wr_sr": 0, "seq": 2,
                                                                          "wr_done": 172, "wr_pages": 2538, "halt": 0, "wr_ms": 21794}
    assert K.parse_res(bytes.fromhex("5600000d000200ac09ea0055223c")) is None
