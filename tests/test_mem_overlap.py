"""mem_overlap.py (#442): IRAM / XDATA overlap gate from the linker map + the .rel files it names."""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import chip_mem as CM
import mem_overlap as M

SCRIPT = Path(M.__file__)


def area(name, addr, size, attrs="REL,CON"):
    return f"{name:<36}{addr:08X}    {size:08X} = {size:>11}. bytes ({attrs})\n"


def sym(name, addr, mod="m", prefix=""):
    return f"{prefix or '    '} {addr:08X}  {name:<34} {mod}\n"


def rel(*areas):
    """.rel text: (name, size, [(symbol, offset)], flags)"""
    out = "XL3\nH 2 areas 1 global symbols\n"
    for a in areas:
        name, size, defs, flags = (*a, 0xC00)[:4]
        out += f"A {name} size {size:X} flags {flags:X} addr 0\n" + "".join(f"S {n} Def{o:06X}\n" for n, o in defs)
    return out


def layout(ddovl5=0x1E, stack=0x80, bseg_bits=0x32, xs=None):
    """main 623dc593's IRAM layout in miniature (#442): DSEG parts to 0x1D, DDOVL5 above them, bits at 0x20."""
    mt = area("REG_BANK_0", 0, 8, "REL,OVR") + area("DSEG", 0, 0x26) + area("BSEG_BYTES", 0x20, 7) + area("BIT_BANK", 0x27, 1, "REL,OVR")
    mt += area("DDOVL5", ddovl5, 2) + area("DDOVL0", 0x28, 0x4C) + area("SSEG", stack, 0x100 - stack, "REL,OVR")
    for n, (a, s) in (xs or {"XS_a": (0xD700, 0x10), "XS_b": (0xD710, 0x10)}).items():
        mt += area(n, a, s, "REL,CON,XDATA")
    mt += sym("_d_x", 0x08) + sym("_d_s_ucAwtoLen", 0x1C, "con_text") + sym("_d_s_ucConOpen", 0x1D, "console")
    mt += sym("__dovl5", ddovl5, "__ovl") + sym("__dovl0", 0x28, "__ovl") + sym("__start__stack", stack, "SysMain")
    mt += sym("s_BSEG", 0, prefix="C:") + sym("l_BSEG", bseg_bits, prefix="C:")
    mods = {"a": rel(("DSEG", 0x10, [("_d_x", 0)])), "con_text": rel(("DSEG", 1, [("_d_s_ucAwtoLen", 0)])),
            "console": rel(("DSEG", 1, [("_d_s_ucConOpen", 0)])),
            "__ovl": rel(("DDOVL0", 0x4C, [("__dovl0", 0)]), ("DDOVL5", 2, [("__dovl5", 0)]), ("BSEG", 0x32, [("__bovl", 0)]))}
    return mt, mods


def test_good_layout_passes():
    bad, ranges = M.check(*layout())
    assert bad == []
    assert ("DSEG:con_text" in {r[2] for r in ranges}) and len([r for r in ranges if r[3] == "xdata"]) == 2 + len(CM.DDC_RAM)


def test_ddovl5_on_console_statics_fails():
    """the #442 bug: DDOVL5 linked at 0x1C over con_text / console DSEG bytes"""
    bad, _ = M.check(*layout(ddovl5=0x1C))
    assert any("DSEG:con_text" in b and "DDOVL5:__ovl" in b for b in bad), bad


def test_overlap_across_a_neighbour_fails():
    """a long range that overlaps a range two places on is still caught"""
    mt, mods = layout()
    mods["a"] = rel(("DSEG", 0x16, [("_d_x", 0)]))          # 0x08..0x1D: over con_text and console
    bad, _ = M.check(mt, mods)
    assert any("con_text" in b for b in bad) and any("console" in b for b in bad), bad


def test_stack_below_data_fails():
    bad, _ = M.check(*layout(stack=0x70))
    assert any("stack" in b and "DDOVL0" in b for b in bad), bad


def test_direct_only_past_0x80_fails():
    mt, mods = layout()
    mt = mt.replace(sym("__dovl0", 0x28, "__ovl"), sym("__dovl0", 0x60, "__ovl"))
    bad, _ = M.check(mt, mods)
    assert any("DDOVL0:__ovl" in b and "past 0x80" in b for b in bad), bad


def test_stale_rel_fails():
    mt, mods = layout()
    mods["console"] = rel(("DSEG", 1, [("_d_s_ucRenamed", 0)]))
    bad, _ = M.check(mt, mods)
    assert any("not in the map" in b for b in bad), bad
    mods["console"] = rel(("DSEG", 2, [("_d_s_ucConOpen", 0), ("_d_s_ucAwtoLen", 1)]))
    bad, _ = M.check(mt, mods)
    assert any("disagree" in b for b in bad), bad


def test_bseg_bits_checked():
    bad, _ = M.check(*layout(bseg_bits=0x40))
    assert any("BSEG" in b for b in bad), bad


def test_part_without_symbol_from_rst(tmp_path):
    """function statics are local labels: placed from the .rst, else a finding"""
    mt, mods = layout()
    mods["fs"] = rel(("DSEG", 1, []))
    bad, _ = M.check(mt, mods)
    assert any("no symbol to place it" in b for b in bad), bad
    r = tmp_path / "fs.rst"
    r.write_text("                                    10 \t.area DSEG    (DATA)\n"
                 "                                    11 _Fn_s_1_2:\n      000018                        12 \t.ds 1\n"
                 "                                    13 \t.area OSEG    (OVR,DATA)\n")
    bad, ranges = M.check(mt, mods, rst={"fs": r})
    assert bad == [] and (0x18, 0x19, "DSEG:fs", "iram") in ranges
    r.write_text(r.read_text().replace("000018", "00001D"))
    bad, _ = M.check(mt, mods, rst={"fs": r})
    assert any("DSEG:fs" in b and "console" in b for b in bad), bad


def test_xdata_overlap_and_ddc_ram_fail():
    bad, _ = M.check(*layout(xs={"XS_a": (0xD700, 0x10), "XS_b": (0xD70F, 0x10)}))
    assert any("XS_a" in b and "XS_b" in b for b in bad), bad
    lo, _ = CM.DDC_RAM[0]
    bad, _ = M.check(*layout(xs={"XS_a": (lo - 4, 8)}))
    assert any("ddc_ram" in b for b in bad), bad


def _cli(mapf):
    return subprocess.run([sys.executable, SCRIPT, mapf], capture_output=True, text=True, timeout=30, check=False)


def test_main_image_passes(fw_image, fw_build_tree):
    """the tree's image + the .rel files its map names: no finding; the same map with DDOVL5 moved onto 0x1C fails"""
    r = _cli(fw_image.map)
    assert r.returncode == 0, r.stdout[-2000:]
    mt = fw_image.map.read_text(errors="replace")
    a5 = M.map_areas(mt)["DDOVL5"][0]
    bad_map = fw_build_tree / "tmp/test_mem_overlap.map"
    moved = re.sub(rf"^(DDOVL5\s+){a5:08X}", r"\g<1>0000001C", mt, flags=re.MULTILINE)
    moved = re.sub(rf"^(\s+){a5:08X}(\s+__dovl5\b)", r"\g<1>0000001C\g<2>", moved, flags=re.MULTILINE)
    bad_map.write_text(moved)
    try:
        r = _cli(bad_map)
    finally:
        bad_map.unlink()
    assert r.returncode == 1 and "DDOVL5:__ovl" in r.stdout, r.stdout[-2000:]
