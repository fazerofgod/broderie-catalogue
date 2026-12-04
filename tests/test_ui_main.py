"""main.py et packaging : exécutés dans un sous-processus (offscreen, données temporaires)."""
import json
import os
import plistlib
import subprocess
import sys
from pathlib import Path

from core import paths

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = r'''
import sys, json
sys.path.insert(0, {root!r})
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from core import paths
paths.DEFAULT_SOURCE = "/nonexistent-default-source"
import main
orig = QApplication.exec
def fake_exec(*a):
    QTimer.singleShot(1200, QApplication.quit)
    return orig()
QApplication.exec = staticmethod(fake_exec)
main._show_fatal = lambda message, details="": print("FATAL:" + message)
sys.exit(main.main(["x"]))
'''


def run(data_dir, tmp_path):
    env = {**os.environ, "BRODERIE_DATA_DIR": str(data_dir), "QT_QPA_PLATFORM": "offscreen"}
    script = tmp_path / "run_main.py"
    script.write_text(SCRIPT.format(root=str(ROOT)), encoding="utf-8")
    return subprocess.run([sys.executable, str(script)], env=env, capture_output=True,
                          text=True, timeout=60, cwd=str(tmp_path))


def test_main_starts_proposes_wizard_and_quits_cleanly(tmp_path):
    data = tmp_path / "data"
    r = run(data, tmp_path)
    assert r.returncode == 0, r.stderr
    assert (data / "catalogue.sqlite3").exists()
    assert "Arrêt propre terminé" in (data / "logs" / "app.log").read_text(encoding="utf-8")


def test_main_corrupt_database_gives_readable_error(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "catalogue.sqlite3").write_bytes(b"ceci n'est pas une base sqlite" * 50)
    r = run(data, tmp_path)
    assert r.returncode == 1
    assert "FATAL:L'application n'a pas pu démarrer" in r.stdout


def test_main_unusable_data_dir_gives_readable_error(tmp_path):
    blocker = tmp_path / "fichier"
    blocker.write_text("x")
    r = run(blocker / "sous", tmp_path)
    assert r.returncode == 1
    assert "Impossible d'utiliser le dossier de données" in r.stderr


def test_packaging_conf_and_plist():
    conf = (ROOT / "packaging" / "app.conf").read_text(encoding="utf-8")
    assert 'PY_DATA="data/migrations:data/migrations assets/models/siglip:assets/models/siglip"' in conf
    plist = plistlib.loads((ROOT / "packaging" / "Info.extra.plist").read_bytes())
    assert plist["NSLocalNetworkUsageDescription"]
    assert plist["NSBonjourServices"] == ["_http._tcp"]


def test_resource_path_finds_migrations_in_dev_and_frozen(tmp_path, monkeypatch):
    assert (paths.migrations_dir() / "001.sql").exists()
    # simule PyInstaller : --add-data data/migrations:data/migrations
    dest = tmp_path / "meipass" / "data" / "migrations"
    dest.mkdir(parents=True)
    for src in (ROOT / "data" / "migrations").iterdir():
        (dest / src.name).write_bytes(src.read_bytes())
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "meipass"), raising=False)
    assert paths.migrations_dir() == dest
    assert (paths.resource_path("data", "migrations") / "001.sql").exists()
