"""Moteur d'analyse déterministe (sans Qt) : étiquettes, métadonnées, convertibilité EXP."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core.embroidery_engine import analyze, tags_for
from tests.helpers_send import make_pattern


class _D:
    def __init__(self, w, h=0.0):
        self.width_mm, self.height_mm = w, h


def test_tags_dossiers_format_taille():
    t = tags_for("Animaux/Chats noirs/chat.exp", _D(40, 30))
    assert {"animaux", "chats", "noirs", "exp", "petit", "small"} <= set(t)
    assert t == tuple(sorted(set(t)))


def test_tags_fr_en_et_tailles():
    t = tags_for("lapin.pes", _D(100, 20))
    assert {"lapin", "rabbit", "pes", "moyen", "medium"} <= set(t)
    assert {"grand", "large"} <= set(tags_for("a/x.pes", _D(10, 151)))
    assert "moyen" in tags_for("x.pes", _D(150, 1)) and "petit" in tags_for("x.pes", _D(59.9, 1))
    assert not {"petit", "moyen", "grand"} & set(tags_for("x.pes", None))


def test_analyze_fichiers(tmp_path):
    for name in ("a.exp", "b.pes"):
        make_pattern(tmp_path / name, seed=2)
        r = analyze(str(tmp_path / name), name, with_thumb=True)
        assert r.error is None and r.exp_convertible and r.exp_error is None
        assert r.stitches > 0 and r.colors == 2 and len(r.palette) == 2 and r.thumb_png[:4] == b"\x89PNG"
        assert r.format == name[-3:] and r.title == name[0]
    bad = tmp_path / "x.pes"
    bad.write_bytes(b"garbage" * 5)
    assert analyze(str(bad), "x.pes").error


def test_import_sans_pyside6():
    code = "import sys; sys.modules['PySide6'] = None; import core.embroidery_engine"
    r = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parent.parent)
    assert r.returncode == 0, r.stderr
