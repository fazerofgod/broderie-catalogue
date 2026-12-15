import re
import sys
from pathlib import Path

import pytest

from core import zigzag_bin

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(params=["frozen", "sources"])
def layout(request, tmp_path, monkeypatch):
    """(dossier du binaire, dossier des polices) selon le mode, redirigés vers tmp_path."""
    if request.param == "frozen":
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
        return tmp_path / "bin", tmp_path / "bin" / "zigzag-fonts"
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(zigzag_bin, "_VENDOR", tmp_path / "vendor" / "zigzag")
    return tmp_path / "vendor" / "zigzag", tmp_path / "vendor" / "zigzag" / "fonts"


def test_binary_absent_not_executable_then_present(layout):
    d, _ = layout
    assert zigzag_bin.binary() is None
    d.mkdir(parents=True)
    exe = d / "zigzag"
    exe.write_bytes(b"x")
    exe.chmod(0o644)
    assert zigzag_bin.binary() is None
    exe.chmod(0o755)
    assert zigzag_bin.binary() == exe


def test_fonts_dir(layout):
    _, fonts = layout
    assert zigzag_bin.fonts_dir() is None
    fonts.mkdir(parents=True)
    assert zigzag_bin.fonts_dir() == fonts


def test_version_and_sha_match_fetch_script():
    sh = (ROOT / "packaging" / "fetch_zigzag.sh").read_text(encoding="utf-8")
    assert f'ZZ_VERSION="{zigzag_bin.VERSION}"' in sh and f'ZZ_SHA256="{zigzag_bin.SHA256}"' in sh
    assert re.fullmatch(r"[0-9a-f]{64}", zigzag_bin.SHA256)
