"""Every unit EDID is RGB only (#435): no YCbCr bit a host could pick, checksums valid, host guard agrees."""
import pytest

import host_pixel_format as H
from make_edid import build


@pytest.mark.parametrize("port", ["dp", "hdmi", "hdmi-d3"])
def test_edid_rgb_only(port):
    e = build(port, "AWT26110001")
    assert len(e) == 256 and sum(e[:128]) % 256 == 0 and sum(e[128:]) % 256 == 0
    if e[H.REV] >= 4:
        assert (e[H.FEAT] >> 3) & 3 == 0          # 1.4: RGB 4:4:4 only
    else:
        assert (e[H.FEAT] >> 3) & 3 == 1          # 1.3: "RGB colour display"
    assert e[128] == H.CTA_TAG and e[128 + H.CTA_FLAGS] & 0x30 == 0
    assert not H.edid_ycbcr444(e)
    assert e[132] >> 5 == 2 and set(e[133:133 + (e[132] & 0x1F)]) == {97, 95, 16, 4, 1, 2, 3}   # 60 Hz family + 4K30 (Dan 2026-12-09)
    assert e[108 + 3] == 0xFD and (e[108 + 5], e[108 + 6]) == (29, 61)                        # range limits 29-61 Hz V (4K29.97)
    colorimetry =e.find(bytes([0xE3, 0x05]), 132)
    assert colorimetry > 0 and e[colorimetry + 2] == 0 and e[colorimetry + 3] == 0x20     # no xvYCC / sYCC; sRGB kept
    vcdb = e.find(bytes([0xE2, 0x00]), 132)
    assert vcdb > 0 and e[vcdb + 2] & 0x80 == 0 and e[vcdb + 2] & 0x40                   # no QY; QS kept
    hdmi_vsdb = e.find(bytes([0x03, 0x0C, 0x00]), 128)
    if port.startswith("hdmi"):
        assert hdmi_vsdb > 0 and e[hdmi_vsdb + 5] & 0x08 == 0   # no DC_Y444
