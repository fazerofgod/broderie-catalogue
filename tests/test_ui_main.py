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
    (data / "settings.json").write_text('{"ui_language": "fr"}', encoding="utf-8")      # indépendant de la langue du Mac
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
    assert 'PY_DATA="data/migrations:data/migrations assets/models/siglip:assets/models/siglip data/nuanciers/brands:data/nuanciers/brands assets/textures:assets/textures' in conf
    assert "$FW/app.h:$FW" in conf and "$FW_BUILD/BerninaKey.ino.bin:$FW_BUILD" in conf     # logiciel de la clé (OTA)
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


# --- service de mises à jour (ui/update_service.py) ---------------------------------------------
def _upd_info(**kw):
    from core.updater import UpdateInfo
    d = dict(version="1.1.0", tag="v1.1.0", prerelease=False, notes="n", html_url="", asset_name="A.dmg",
             asset_url="https://github.com/o/r/a.dmg", asset_size=3, sha256="0" * 64)
    d.update(kw)
    return UpdateInfo(**d)


def test_update_service_schedule_skip_manual_and_silent_failure(ctx, qtbot, monkeypatch):
    from core import updater
    from ui.update_service import UpdateService
    now = [1_800_000_000.0]
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0", clock=lambda: now[0])
    result = [_upd_info()]

    def fake_check(current, channel, *a, **k):
        assert (current, channel) == ("1.0.0", ctx.settings.get("update_channel", "stable"))
        if isinstance(result[0], Exception):
            raise result[0]
        return result[0]
    monkeypatch.setattr(updater, "check", fake_check)
    assert svc.auto_check and svc.channel == "stable" and svc.skipped_version is None
    with qtbot.waitSignal(svc.available, timeout=5000) as sig:
        assert svc.check_if_due() is True
    assert sig.args[0].version == "1.1.0" and ctx.settings.get("update_last_check") == now[0]
    assert svc.check_if_due() is False                                   # au plus une vérification par 24 h
    with qtbot.waitSignal(svc.state_changed, timeout=5000, check_params_cb=lambda s: s == "idle"):
        assert svc.check_if_due(0) is True                               # lancement : vérifie à chaque fois
    now[0] += 25 * 3600
    svc.skip_version()                                                   # « Ignorer cette version »
    assert ctx.settings.get("update_skipped_version") == "1.1.0"
    with qtbot.waitSignal(svc.state_changed, timeout=5000, check_params_cb=lambda s: s == "idle"):
        assert svc.check_if_due() is True                                # ignorée : pas de signal automatique
    with qtbot.waitSignal(svc.available, timeout=5000):
        assert svc.check_now() is True                                   # la vérification manuelle la propose
    now[0] += 25 * 3600
    result[0] = updater.UpdateError("hors ligne")                       # échec automatique : silencieux
    fails = []
    svc.failed.connect(fails.append)
    with qtbot.waitSignal(svc.state_changed, timeout=5000, check_params_cb=lambda s: s == "idle"):
        svc.check_if_due()
    assert fails == [] and ctx.settings.get("update_last_check") != now[0]
    with qtbot.waitSignal(svc.failed, timeout=5000):
        svc.check_now()
    result[0] = None
    with qtbot.waitSignal(svc.up_to_date, timeout=5000):
        svc.check_now()
    ctx.settings.set("update_auto_check", False)
    now[0] += 99 * 3600
    assert svc.check_if_due() is False
    assert svc.check_if_due(0) is False                                  # « Ne pas vérifier les nouvelles versions »


def test_update_service_download_install_and_dev_refusal(ctx, qtbot, monkeypatch, tmp_path):
    from core import updater
    from ui.update_service import UpdateService
    monkeypatch.setattr(UpdateService, "mode", property(lambda s: "app"))   # le .dmg, pas le mode sources (.git)
    svc = UpdateService(ctx.runner, ctx.settings, current="1.0.0")
    svc.info = _upd_info(sha256=None)
    with qtbot.waitSignal(svc.failed, timeout=2000):
        assert svc.download() is False                                   # sans empreinte : jamais téléchargé
    svc.info = _upd_info()
    dmg = tmp_path / "A.dmg"
    dmg.write_bytes(b"x")
    monkeypatch.setattr(updater, "download", lambda info, d, progress, cancel: (progress(1, 2), dmg)[1])
    seen = []
    svc.progress.connect(lambda d, t: seen.append((d, t)))
    with qtbot.waitSignal(svc.ready, timeout=5000):
        assert svc.download() is True
    assert svc.downloaded_path == dmg and (1, 2) in seen and svc.state == "ready"
    # développement : install refuse, l'app n'est pas touchée, l'état reste « prêt »
    with qtbot.waitSignal(svc.failed, timeout=5000) as sig:
        assert svc.install_and_restart() is True
    assert "git pull" in sig.args[0] and svc.state == "ready"
    # dossier non inscriptible : signal dédié
    def deny(d, a):
        raise updater.UpdateNotWritable("Impossible de remplacer l'application (droits).", d)
    monkeypatch.setattr(updater, "install", deny)
    with qtbot.waitSignal(svc.not_writable, timeout=5000):
        svc.install_and_restart()
    opened = []
    monkeypatch.setattr(updater, "open_dmg", opened.append)
    assert svc.open_installer_image() and opened == [dmg]
    # succès : restart_required
    monkeypatch.setattr(updater, "install", lambda d, a: None)
    with qtbot.waitSignal(svc.restart_required, timeout=5000):
        svc.install_and_restart()
    # occupé (envoi…) : refus
    svc2 = UpdateService(ctx.runner, ctx.settings, busy=lambda: "Envoi en cours")
    svc2.info, svc2.state, svc2.downloaded_path = svc.info, "ready", dmg
    with qtbot.waitSignal(svc2.failed, timeout=2000):
        assert svc2.install_and_restart() is False


def test_update_and_backup_settings_are_global_keys():
    from core.settings import GLOBAL_KEYS
    assert {"update_auto_check", "update_channel", "update_last_check", "update_skipped_version",
            "backup_auto", "backup_dir", "backup_keep", "backup_last"} <= GLOBAL_KEYS
