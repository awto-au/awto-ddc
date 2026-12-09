#!/usr/bin/env python3
"""Pixel encoding the host sends on a DRM connector, from sysfs only (#435). Video-flash frames need full-range RGB.

- amdgpu on HDMI sends YCbCr 4:4:4 (BT.709, limited range) whenever the sink's EDID lists YCbCr 4:4:4
  (amdgpu_dm.c fill_stream_properties_from_drm_display_mode); no connector property or module param selects RGB.
- Such a frame lands as limited-range luma: the firmware never finds its ladder (#435).
usage: host_pixel_format.py CONNECTOR   (e.g. card1-HDMI-A-2): prints the reason a frame would not land, or "ok"
"""
import sys
from pathlib import Path

DRM = Path("/sys/class/drm")
FEAT, REV = 0x18, 0x13      # base block feature byte (1.4: bits 4:3 colour encodings, 01 / 11 = YCbCr 4:4:4); EDID revision
# EDID 1.3 bits 4:3 are display type (01 = RGB colour); drm reads the encodings from 1.4 on only (update_display_info).
CTA_TAG, CTA_FLAGS = 0x02, 3  # CTA-861 extension tag; byte 3 bit 5 = YCbCr 4:4:4


def edid_ycbcr444(e: bytes) -> bool:
    """Does the EDID list YCbCr 4:4:4 (base block feature bits, or a CTA extension's byte 3 bit 5)."""
    if len(e) >= 128 and e[REV] >= 4 and (e[FEAT] >> 3) & 1:
        return True
    return any(e[i] == CTA_TAG and e[i + CTA_FLAGS] & 0x20 for i in range(128, len(e) - CTA_FLAGS, 128))


def frame_refusal(conn: str, drm: Path = DRM) -> str | None:
    """Why a video frame on `conn` would not arrive as full-range RGB, or None. Only the amdgpu HDMI case is known."""
    d = drm / conn
    card = drm / conn.split("-", 1)[0] / "device" / "driver"
    drv = card.resolve().name if card.exists() else ""
    if drv != "amdgpu" or "-HDMI-" not in conn:
        return None
    try:
        e = (d / "edid").read_bytes()
    except OSError:
        return None
    if edid_ycbcr444(e):
        return (f"{conn}: amdgpu sends YCbCr 4:4:4 limited range on HDMI when the EDID lists YCbCr 4:4:4 (this one does): "
                "the frame's ladder never lands (#435)")
    return None


if __name__ == "__main__":
    print(frame_refusal(sys.argv[1]) or "ok")
