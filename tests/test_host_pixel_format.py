"""video-flash refuses an amdgpu HDMI connector whose EDID lists YCbCr 4:4:4 (#435): the frame lands as limited luma."""
import os

import host_pixel_format as H


def _edid(feat: int, cta3: int, rev: int = 3) -> bytes:
    base = bytearray(128)
    base[H.FEAT], base[H.REV] = feat, rev
    cta = bytearray(128)
    cta[0], cta[1], cta[H.CTA_FLAGS] = H.CTA_TAG, 3, cta3
    return bytes(base + cta)


def _card(tmp_path, conn: str, drv: str, edid: bytes):
    card = conn.split("-", 1)[0]
    (tmp_path / "drivers" / drv).mkdir(parents=True)
    (tmp_path / card / "device").mkdir(parents=True)
    os.symlink(tmp_path / "drivers" / drv, tmp_path / card / "device" / "driver")
    (tmp_path / conn).mkdir()
    (tmp_path / conn / "edid").write_bytes(edid)


def test_edid_flags():
    assert H.edid_ycbcr444(_edid(0x2B, 0xF1))          # unit 1 (2026-12-09): feature bits 4:3 = 01, CTA byte 3 = 0xF1
    assert H.edid_ycbcr444(_edid(0x00, 0x20))          # CTA flag alone
    assert not H.edid_ycbcr444(_edid(0x00, 0x40))      # RGB only, basic audio
    assert not H.edid_ycbcr444(_edid(0x2B, 0xC1))      # 1.3: bits 4:3 = 01 is "RGB colour display", drm ignores them
    assert H.edid_ycbcr444(_edid(0x3B, 0xC1, rev=4))   # 1.4: bits 4:3 = 11 lists YCbCr 4:4:4 + 4:2:2
    assert not H.edid_ycbcr444(_edid(0x23, 0xC1, rev=4))


def test_refusal_only_on_amdgpu_hdmi_with_ycbcr(tmp_path):
    _card(tmp_path, "card1-HDMI-A-2", "amdgpu", _edid(0x2B, 0xF1))
    assert "YCbCr" in H.frame_refusal("card1-HDMI-A-2", tmp_path)


def test_no_refusal_for_dp_or_rgb_only(tmp_path):
    _card(tmp_path, "card1-DP-6", "amdgpu", _edid(0x2B, 0xF1))
    assert H.frame_refusal("card1-DP-6", tmp_path) is None
    (tmp_path / "card1-HDMI-A-1").mkdir()
    (tmp_path / "card1-HDMI-A-1" / "edid").write_bytes(_edid(0x00, 0x40))
    assert H.frame_refusal("card1-HDMI-A-1", tmp_path) is None


def test_no_refusal_off_amdgpu(tmp_path):
    _card(tmp_path, "card2-HDMI-A-1", "nvidia", _edid(0x2B, 0xF1))
    assert H.frame_refusal("card2-HDMI-A-1", tmp_path) is None
