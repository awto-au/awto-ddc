#!/usr/bin/env python3
"""Firmware image build engine (internal): used only by `./dev.py build`; there is no command line here (Dan 2026-11-18: everything via dev.py).
Builds an image with the rolled compiler setup and files it as tmp/fw/<serial>-<tag>-be.{bin,map,sync.tsv,settings_table.py}.

usage: ./dev.py build [--unit N | --serial S] [--tree DIR] --tag T [-D NAME=VAL ...] [--audio-test] [--force]   (options below are dev.py build options)
- Compiler = /usr/local (awto-sdcc main 21ec5e00dd, keil-compat), BE, --sdcccall 3, far locals per fw/far_locals_select.txt (awto-sdcc#36, ddc#205).
  The install's stamp (awto-sdcc-commit.txt) must start with SDCC_COMMIT and the tree must use --keil-compat
  (fw_compile refuses a compiler without it). A default-env fw_build gives an LE image (byte-swapped diag, #75).
- -D: extra defines (K2S_SDCC_EXTRA), e.g. -D _AWTO_LOOP_PROF=_ON.
- --extra-fw DIR: extra source root (dev.py build --extra-fw / $AWTO_EXTRA_FW): its sources join the build, -D _AWTO_EXTRA_APPS=_ON,
  tmp/fw/<stem>.apps.tsv = the app index -> name table (docs/extra-apps.md).
- --fw-args: more fw_build args; fresh layout = `--layout <missing file> --cluster fn --cluster-weights fw/cluster_weights.json`.
- --bin/--src/--level/--flags/--expect: compiler A/B (install bin dir, its source tree for the ISR lib clones, --sdcccall,
  extra flags, stamp prefix; --expect '' skips the stamp check, for unstamped installs).
Log: ./tmp/logs/fwimage.log (+ <tree>/tmp/logs/build_<tag>_<serial>.out = fw_build output)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SDCC_INSTALL = Path("/usr/local")
SDCC_COMMIT = "21ec5e00dd"
SDCC_SRC = str(SDCC_INSTALL / "share/sdcc/awto-src")   # ISR lib clones (sdcc_isr_libs) compile from this tree's device/lib
SDCCCALL = "3"


import size_log
from _log import Logger
from _repo import repo_root


def stamp(bin_dir: Path) -> str:
    for f in (bin_dir.parent / "share/sdcc/awto-sdcc-commit.txt", bin_dir.parent / "awto-sdcc-commit.txt"):
        if f.exists():
            return f.read_text().strip()
    return "unstamped"


def _tree_git(tree, *args) -> str:
    r = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dev.py build")
    ap.add_argument("--tree", type=Path, required=True)
    ap.add_argument("--serial", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("-D", dest="defs", action="append", default=[])
    ap.add_argument("--bin", type=Path, default=SDCC_INSTALL / "bin")
    ap.add_argument("--src", help="default: <install>/share/sdcc/awto-src if the install has it, else SDCC_SRC")
    ap.add_argument("--level", default=SDCCCALL)
    ap.add_argument("--expect", default=SDCC_COMMIT, help="install stamp prefix ('' = no check)")
    ap.add_argument("--flags", default="", help="extra sdcc flags")
    ap.add_argument("--extra-fw", default="", help="extra source root (docs/extra-apps.md)")
    ap.add_argument("--fw-args", default="", help="more fw_build args (e.g. '--cluster fn --cluster-weights fw/cluster_weights.json')")
    a = ap.parse_args(argv)
    if a.extra_fw:
        a.extra_fw = str(Path(a.extra_fw).resolve())
        a.fw_args = f"{a.fw_args} --extra-fw {a.extra_fw}".strip()
        if "_AWTO_EXTRA_APPS=_ON" not in a.defs:
            a.defs.append("_AWTO_EXTRA_APPS=_ON")
    root = repo_root()
    (root / "tmp/logs").mkdir(parents=True, exist_ok=True)
    (a.tree / "tmp/logs").mkdir(parents=True, exist_ok=True)
    log = Logger(root / "tmp/logs/fwimage.log")

    say = log.say

    st = stamp(a.bin)
    if a.expect and not st.startswith(a.expect):
        say(f"REFUSED: compiler {a.bin} stamp {st!r}, expected {a.expect} (pass --expect '' for an A/B with another install)")
        return 2
    own = a.bin.parent / "share/sdcc/awto-src"          # newer installs ship their library sources (awto-sdcc#80)
    a.src = a.src or str(own if own.is_dir() else SDCC_SRC)
    say(f"library sources {a.src}")
    env = dict(os.environ, AWTO_SDCC_BE="1", AWTO_SDCC_BIN=str(a.bin), AWTO_SDCCCALL=a.level, AWTO_FW_TAG=a.tag,
               AWTO_SDCC_SRC=a.src, K2S_SDCC_EXTRA=" ".join([*(f"-D{d}" for d in a.defs), *a.flags.split()]))
    out = a.tree / f"tmp/logs/build_{a.tag}_{a.serial}.out"
    say(f"build {a.tag} serial {a.serial} tree {a.tree} bin {a.bin} ({st[:10]}) sc{a.level} flags {a.flags!r} "
        f"defs {a.defs or 'none'} -> {out}")
    with out.open("w") as fh:
        rc = subprocess.run([sys.executable, "scripts/fw_build.py", "--serial", a.serial, *a.fw_args.split()], cwd=a.tree, env=env,
                            stdout=fh, stderr=subprocess.STDOUT, check=False).returncode
    head = out.read_text().splitlines()[:1]
    say(f"rc={rc}; {head[0][25:] if head else 'no output'}")
    if rc:
        return rc
    bj = json.loads((a.tree / f"tmp/fw/{a.serial}/build.json").read_text())
    got = (bj.get("compiler") or {}).get("commit", "not recorded")
    if a.expect and not got.startswith(a.expect):
        say(f"REFUSED: build.json compiler {got!r}, expected {a.expect} (tree without the stamp in build.json?)")
        return 2
    (root / "tmp/fw" / f"{a.serial}-{a.tag}-be.xdata.json").write_text(
        json.dumps({k: bj.get(k) for k in ("xdata_free", "xdata_pool")}) + "\n")     # shown in the gates record; no build fails on it
    (root / "tmp/fw" / f"{a.serial}-{a.tag}-be.build.json").write_text(            # variant + clock of this image (scripts/image_variant.py)
        json.dumps({"defines": [*a.defs, *(f for f in a.flags.split() if f.startswith("-D"))], "xdata_free": bj.get("xdata_free"),
                    "layout_mode": bj.get("layout_mode"), "image_bytes": bj.get("bin_bytes"),      # dev | release (docs/flash-layout.md)
                    **({"extra_fw": a.extra_fw} if a.extra_fw else {}),               # the gates read the same sources (AWTO_EXTRA_FW)
                    "commit": _tree_git(a.tree, "rev-parse", "--short", "HEAD"),        # #285: provenance of this image
                    "dirty": bool(_tree_git(a.tree, "status", "--porcelain", "--untracked-files=no"))}) + "\n")
    shutil.copy2(a.tree / "tmp/sdcc-port/bank_layout.new.tsv", root / "tmp/fw" / f"{a.serial}-{a.tag}-be.bank_layout.tsv")
    shutil.copy2(a.tree / "tmp/sdcc-port/xdata_layout.new.tsv", root / "tmp/fw" / f"{a.serial}-{a.tag}-be.xdata_layout.tsv")
    if a.extra_fw and (a.tree / "tmp/sdcc-port/apps_gen.tsv").is_file():
        shutil.copy2(a.tree / "tmp/sdcc-port/apps_gen.tsv", root / "tmp/fw" / f"{a.serial}-{a.tag}-be.apps.tsv")
    for ext in ("bin", "map"):
        dst = root / "tmp/fw" / f"{a.serial}-{a.tag}-be.{ext}"
        shutil.copy2(a.tree / f"tmp/fw/{a.serial}/fw.{ext}", dst)
    if (a.tree / "fw/awto/sync.tsv").exists():          # #139: the sync-log texts of this image (scripts/sync_log.py)
        dst = root / "tmp/fw" / f"{a.serial}-{a.tag}-be.sync.tsv"
        gen = a.tree / "scripts/gen_awto_sync.py"
        if gen.exists():                                  # #162: {NAME} tokens resolved against the tree's header
            import importlib.util
            sp = importlib.util.spec_from_file_location("gen_awto_sync_tree", gen)
            mod = importlib.util.module_from_spec(sp)
            old = os.environ.get("AWTO_DDC_REPO")
            os.environ["AWTO_DDC_REPO"] = str(a.tree)
            sp.loader.exec_module(mod)
            os.environ.pop("AWTO_DDC_REPO") if old is None else os.environ.__setitem__("AWTO_DDC_REPO", old)
            dst.write_text("\n".join((ln if ln.startswith("#") else mod.resolve(ln, mod.HEADER)) for ln in (a.tree / "fw/awto/sync.tsv").read_text().splitlines()) + "\n")
        else:
            shutil.copy2(a.tree / "fw/awto/sync.tsv", dst)
    rtdfw = os.environ.get("AWTO_RTDFW_REPO") or str(a.tree / "fw/rtdfw")   # the registry this image was built from (live dir, else the pinned export): its host settings table
    if rtdfw:
        subprocess.run([sys.executable, str(root / "scripts/settings_gen.py"), "--rtdfw", rtdfw, "--tree", str(a.tree), "--host-out",
                        str(root / "tmp/fw" / f"{a.serial}-{a.tag}-be.settings_table.py")], check=True)
    say(f"image tmp/fw/{a.serial}-{a.tag}-be.bin (compiler {got[:10]}, sdcccall {bj.get('sdcccall')})")
    try:                                                  # per-build size row + report (docs/size-log.md)
        size_log.record_build(a.tree, root / "tmp/fw" / f"{a.serial}-{a.tag}-be",
                              [*a.defs, *(f for f in a.flags.split() if f.startswith("-D"))], say=say)
    except (OSError, ValueError, KeyError) as e:          # the image is good; the missing row is reported, not hidden
        say(f"ERROR: size log not written: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit("fwimage.py is internal: run ./dev.py build")
