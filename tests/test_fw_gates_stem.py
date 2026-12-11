"""fw_gates IMAGE_STEM: a bare stem resolves to <tree>/tmp/fw/<stem>.bin (was FileNotFoundError)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fw_gates as G


def test_bare_stem_resolves_in_the_tree(tmp_path, monkeypatch):
    (tmp_path / "tmp/fw").mkdir(parents=True)
    img = tmp_path / "tmp/fw/AWT1-abc123-be.bin"
    img.write_bytes(b"image")
    monkeypatch.chdir(ROOT)
    assert G.image_path("AWT1-abc123-be", tmp_path) == img
    assert G.image_path("AWT1-abc123-be.bin", tmp_path) == img


def test_path_given_is_kept(tmp_path):
    img = tmp_path / "x-be.bin"
    img.write_bytes(b"image")
    assert G.image_path(str(tmp_path / "x-be"), ROOT) == img


def test_missing_bare_stem_exits_cleanly(tmp_path):
    import subprocess
    r = subprocess.run([sys.executable, str(ROOT / "scripts/fw_gates.py"), "no-such-stem-be", "--tree", str(tmp_path)],
                       capture_output=True, text=True, cwd=tmp_path, check=False, timeout=30)
    assert r.returncode != 0 and "no image" in r.stderr and "Traceback" not in r.stderr
