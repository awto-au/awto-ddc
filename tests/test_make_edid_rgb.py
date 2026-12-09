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
    assert e[132] >> 5 == 2 and set(e[133:133 + (e[132] & 0x1F)]) == {95, 16, 4, 1}   # 60 Hz family + 4K30; no VIC 97, no 2 / 3 (Dan 2026-12-09)
    assert e[108 + 3] == 0xFD and (e[108 + 5], e[108 + 6]) == (29, 61)                        # range limits 29-61 Hz V (4K29.97)
    colorimetry =e.find(bytes([0xE3, 0x05]), 132)
    assert colorimetry > 0 and e[colorimetry + 2] == 0 and e[colorimetry + 3] == 0x20     # no xvYCC / sYCC; sRGB kept
    vcdb = e.find(bytes([0xE2, 0x00]), 132)
    assert vcdb > 0 and e[vcdb + 2] & 0x80 == 0 and e[vcdb + 2] & 0x40                   # no QY; QS kept
    hdmi_vsdb = e.find(bytes([0x03, 0x0C, 0x00]), 128)
    if port.startswith("hdmi"):
        assert hdmi_vsdb > 0 and e[hdmi_vsdb + 5] & 0x08 == 0   # no DC_Y444


def _dtd(d):
    """DTD bytes -> (clock kHz, hact, hsync_start, hsync_end, htotal, vact, vsync_start, vsync_end, vtotal, flags)."""
    clk = (d[0] | d[1] << 8) * 10
    ha, hb = d[2] | (d[4] >> 4) << 8, d[3] | (d[4] & 15) << 8
    va, vb = d[5] | (d[7] >> 4) << 8, d[6] | (d[7] & 15) << 8
    hfp, hsw = d[8] | (d[11] >> 6) << 8, d[9] | ((d[11] >> 4) & 3) << 8
    vfp, vsw = (d[10] >> 4) | ((d[11] >> 2) & 3) << 4, (d[10] & 15) | (d[11] & 3) << 4
    return clk, ha, ha + hfp, ha + hfp + hsw, ha + hb, va, va + vfp, va + vfp + vsw, va + vb, d[17] & 6


VIC97 = (594000, 3840, 4016, 4104, 4400, 2160, 2168, 2178, 2250, 6)   # CTA-861 VIC 97 (= VIC 107 timing), +H +V


@pytest.mark.parametrize("port", ["dp", "hdmi", "hdmi-d3"])
def test_dtd1_is_it_timing(port):
    """#435: DTD1 has VIC 97's clock / totals / active start (same 60.000 Hz Mutter id) but not its sync timing, so drm_match_cea_mode
    (exact hsync_start / hsync_end / ... + flags) returns 0 and amdgpu HDMI picks full-range RGB."""
    t = _dtd(build(port, "AWT26110001")[54:72])
    assert (t[0], t[1], t[4], t[5], t[8], t[9]) == (VIC97[0], VIC97[1], VIC97[4], VIC97[5], VIC97[8], VIC97[9])
    assert t[4] - t[2] == VIC97[4] - VIC97[2] == 384 and t[6:8] == VIC97[6:8]   # sync start + active start (sync + back porch) kept
    assert t != VIC97


def _cta_dtds(e):
    o = 128 + e[130]
    return [e[i:i + 18] for i in range(o, 256 - 18, 18) if e[i] | e[i + 1]]


@pytest.mark.parametrize("port", ["dp", "hdmi", "hdmi-d3"])
def test_4k5994_it_dtd(port):
    """#265: no VIC 97, so drm adds no 59.94 variant; a CTA DTD = DTD1 at 594/1.001 MHz gives the 3840x2160@59.940 Mutter id."""
    e = build(port, "AWT26110001")
    t1 = _dtd(e[54:72])
    t = [_dtd(d) for d in _cta_dtds(e) if _dtd(d)[1] == 3840]
    assert len(t) == 1 and t[0][1:] == t1[1:] and t[0][0] == 593410
    assert round(t[0][0] * 1000 / (t[0][4] * t[0][8]), 3) == 59.940
