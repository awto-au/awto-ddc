"""OSD icons (#265 m99): icons.txt grids -> 8 px cell tiles of gen_font.py, back to the same pixels; the committed font_data.inc
holds the blob gen_font.py makes now."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import osd_vlc

GEN = ROOT / "fw/rtdfw/tools/gen_font.py"


def gen():
    spec = importlib.util.spec_from_file_location("awto_gen_font_icons", GEN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_icon_tiles_round_trip():
    g = gen()
    grids = g.icon_grids()
    names, tiles = g.icon_tiles(grids)
    g.check_icon_ids(names)
    x0 = (g.CW - g.ICON_CW + 1) // 2
    for i, name in enumerate(names):
        for size, top, nrow, ncol, part0 in ((16, 1, 1, 2, 0), (24, 6, 2, 3, 2)):
            px = [[0] * (ncol * g.ICON_CW) for _ in range(nrow * g.CH)]
            for r in range(nrow):
                for c in range(ncol):
                    rows = g.unpacked(tiles[i * g.ICON_TILES + part0 + r * ncol + c])
                    assert all(
                        not any(row[:x0]) and not any(row[x0 + g.ICON_CW :])
                        for row in rows
                    ), (name, size, "ink outside the cell")
                    for y in range(g.CH):
                        px[r * g.CH + y][c * g.ICON_CW : (c + 1) * g.ICON_CW] = rows[y][
                            x0 : x0 + g.ICON_CW
                        ]
            got = [row[:size] for row in px[top : top + size]]
            assert got == grids[(name, size)], (name, size)


def test_blob_committed():
    g = gen()
    _, tiles = g.icon_tiles(g.icon_grids())
    blob = osd_vlc.encode(b"".join(tiles))
    inc = (ROOT / "fw/rtdfw/awto/osd/font_data.inc").read_text()
    body = inc.split("font_blob_icons[", 1)[1].split("{", 1)[1].split("}", 1)[0]
    assert bytes(int(x, 16) for x in body.replace(",", " ").split()) == blob
