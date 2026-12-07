"""launch_detached : code d'erreur remonté si l'app plante vite, 0 si elle tourne."""
import importlib.util
import sys
from pathlib import Path

_p = Path(__file__).resolve().parent.parent / "scripts" / "bootstrap.py"
_spec = importlib.util.spec_from_file_location("bootstrap_under_test", _p)
bootstrap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bootstrap)


def test_crash_rapide(tmp_path, capsys):
    log = tmp_path / "sub" / "launch.log"
    cmd = [sys.executable, "-c", "import sys; print('boum'); sys.exit(3)"]
    assert bootstrap.launch_detached(cmd, log, grace=10) == 3
    assert "boum" in log.read_text()
    assert "boum" in capsys.readouterr().err


def test_app_qui_tourne(tmp_path):
    cmd = [sys.executable, "-c", "import time; time.sleep(2)"]
    assert bootstrap.launch_detached(cmd, tmp_path / "launch.log", grace=0.5) == 0
