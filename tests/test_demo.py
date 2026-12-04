"""Données de démonstration : scripts/demo_data.py (argparse) et main.py --demo en sous-processus."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = r'''
import sys
sys.path.insert(0, {root!r})
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import main
orig = QApplication.exec
def fake_exec(*a):
    QTimer.singleShot(2500, QApplication.quit)
    return orig()
QApplication.exec = staticmethod(fake_exec)
main._show_fatal = lambda message, details="": print("FATAL:" + message)
sys.exit(main.main(["x", "--demo"]))
'''


def test_demo_data_help_creates_nothing(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_data.py"), "--help"],
                       capture_output=True, text=True, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0 and "usage" in r.stdout.lower()
    assert list(tmp_path.iterdir()) == []               # avant : un dossier « --help » était créé
    bad = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_data.py")], capture_output=True,
                         text=True, cwd=str(tmp_path), timeout=60)
    assert bad.returncode == 2 and list(tmp_path.iterdir()) == []


def test_demo_data_generates_expected_files(tmp_path):
    dest = tmp_path / "out"
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "demo_data.py"), str(dest)],
                       capture_output=True, text=True, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0, r.stderr
    for name in ("poire 103x78.jef", "poire 103x78.pes", "poire 103x78.exp"):
        assert (dest / "Fruits" / name).is_file()
    letters = sorted((dest / "Alphabet").glob("*.jef"))
    assert len(letters) == 26 and (dest / "Alphabet" / "A alphabet aout.inf").is_file()


def test_pear_is_103_by_78(tmp_path):
    sys.path.insert(0, str(ROOT))
    from core.formats.reader import read_design
    from scripts import demo_data
    out = tmp_path / "p"
    demo_data.generate(out)
    for ext in ("jef", "pes"):
        d = read_design(out / "Fruits" / f"poire 103x78.{ext}")
        assert d.ok and abs(d.width_mm - 103) < 1.5 and abs(d.height_mm - 78) < 1.5, ext


def test_main_demo_subprocess_builds_catalogue(tmp_path):
    data = tmp_path / "data"
    script = tmp_path / "run_demo.py"
    script.write_text(SCRIPT.format(root=str(ROOT)), encoding="utf-8")
    env = {**os.environ, "BRODERIE_DATA_DIR": str(data), "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr + r.stdout
    assert "FATAL" not in r.stdout
    demo = data / "demo"
    assert "Arrêt propre terminé" in (demo / "logs" / "app.log").read_text(encoding="utf-8")
    db = sqlite3.connect(demo / "catalogue.sqlite3")
    db.row_factory = sqlite3.Row
    fmts = {r["format"]: r["n"] for r in db.execute("SELECT format, count(*) n FROM pattern GROUP BY format")}
    assert fmts["jef"] >= 28 and fmts["pes"] >= 3 and fmts["hus"] == 1
    hus = db.execute("SELECT * FROM pattern WHERE format='hus'").fetchone()
    assert (hus["title"], hus["width_mm"], hus["height_mm"]) == ("poire 103x78", 103.0, 78.0)
    assert "synthétique" in hus["parse_warning"]
    assert db.execute("SELECT count(*) FROM color_block WHERE pattern_id=? AND origin='hus'",
                      (hus["id"],)).fetchone()[0] == 2
    assert list((data / "cache" / "demo" / "thumbs").glob("*/demo-synthetique-poire-hus-*.png"))      # vignette de la fiche HUS
    assert (demo / "motifs" / "Alphabet" / "B alphabet aout.jef").is_file()
    tags = {r["name"]: r["n"] for r in db.execute(
        "SELECT t.name, count(pt.pattern_id) n FROM tag t LEFT JOIN pattern_tag pt ON pt.tag_id=t.id GROUP BY t.id")}
    assert tags["Alphabet"] == 26 and tags["Fruits"] == 4 and "Cadeaux" in tags
    assert db.execute("SELECT count(*) FROM pattern WHERE notes<>''").fetchone()[0] >= 3
    assert db.execute("SELECT count(*) FROM pattern WHERE analyzed_version>0").fetchone()[0] >= 30
