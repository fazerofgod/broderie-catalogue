import os
import tempfile
import socket
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import Database
from emulation_key.config import SimConfig
from emulation_key.fake_key import FakeKey


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: intégration réelle, lancée seulement avec RUN_SLOW=1")


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    d = tmp_path / "appdata"
    monkeypatch.setenv("BRODERIE_DATA_DIR", str(d))
    monkeypatch.delenv("BRODERIE_CACHE_DIR", raising=False)  # une variable de dev partageait le cache entre tests
    from core import paths
    paths.clear_session_override()
    yield d
    paths.clear_session_override()


@pytest.fixture(autouse=True)
def _explore_registries_reset():
    """Registres globaux de l'Explorer vidés après chaque test : un site perso laissé enregistré imposait au test
    suivant la politesse réelle d'1 requête/s (30 s pour test_probe_cards_et_woo_repli)."""
    yield
    ex = sys.modules.get("core.explore")
    if ex is not None:
        for reg in (ex._CUSTOM, ex._BROWSER_HOSTS, ex._last_request, ex._LEARNED, ex._STAGED):
            reg.clear()


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "t.sqlite3")
    yield d
    d.close_all()


@pytest.fixture
def key(tmp_path):
    k = FakeKey(tmp_path / "sd", SimConfig())
    k.start()
    yield k
    k.stop()


# --- garde-fous : jamais le vrai corpus ni le réseau --------------------------
# Seuls les dossiers temporaires peuvent être scannés : jamais les vrais fichiers de l'utilisateur.
TEMP_ROOT = os.path.realpath(tempfile.gettempdir())
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "", None}


@pytest.fixture(autouse=True)
def _no_corpus_no_network(monkeypatch, tmp_path):
    from core import indexer

    real_enum = indexer.enumerate_exp

    def guarded_enum(root, cancel=None):
        if not os.path.realpath(root).startswith(TEMP_ROOT):
            raise AssertionError("Test : scan du vrai corpus interdit")
        return real_enum(root, cancel)

    monkeypatch.setattr(indexer, "enumerate_exp", guarded_enum)
    real_enum_v = indexer.enumerate_variants

    def guarded_enum_v(root, cancel=None):
        if not os.path.realpath(root).startswith(TEMP_ROOT):
            raise AssertionError("Test : scan du vrai corpus interdit")
        return real_enum_v(root, cancel)

    monkeypatch.setattr(indexer, "enumerate_variants", guarded_enum_v)
    real_connect = socket.socket.connect
    real_gai = socket.getaddrinfo

    def guarded_connect(self, addr):
        if isinstance(addr, tuple) and addr and addr[0] not in _LOCAL_HOSTS:
            raise OSError("Test : accès réseau interdit")
        return real_connect(self, addr)

    def guarded_gai(host, *a, **kw):
        if host not in _LOCAL_HOSTS:
            raise socket.gaierror("Test : résolution réseau interdite")
        return real_gai(host, *a, **kw)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_gai)


class _OfflineSession:
    """Session d'Explorer sans réseau : curl_cffi n'est pas filtré par les garde-fous de `socket`, toute requête échoue."""
    headers: dict = {}

    def get(self, *a, **k):
        raise OSError("Test : accès réseau interdit")

    request = head = post = get

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _explore_offline(request, monkeypatch):
    """Aucune recherche / vignette / fiche Explorer ne sort sur le réseau (sauf les tests du core qui testent la session)."""
    if request.module.__name__.rsplit(".", 1)[-1] != "test_explore":
        from core import explore
        monkeypatch.setattr(explore, "_new_session", lambda: _OfflineSession())


@pytest.fixture(autouse=True)
def _reset_explore_learning():
    """Apprentissage d'Explorer (règles devinées, méthodes en attente) : jamais partagé d'un test à l'autre."""
    from core import explore
    explore._LEARNED.clear()
    explore._STAGED.clear()
    yield
    explore._LEARNED.clear()
    explore._STAGED.clear()


@pytest.fixture(autouse=True)
def _clear_thread_lengths():
    """Cache de longueurs de fil (module) : jamais partagé d'un test à l'autre."""
    from ui.widgets import color_step
    color_step._LENGTHS.clear()
    yield
    color_step._LENGTHS.clear()


@pytest.fixture(autouse=True)
def _no_finder(monkeypatch):
    """`reveal()` ne doit jamais ouvrir de vraie fenêtre Finder pendant les tests (le reste de son code s'exécute)."""
    import subprocess
    from PySide6.QtGui import QDesktopServices
    real_popen = subprocess.Popen

    def guarded_popen(cmd, *a, **k):
        if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == "open":
            return None
        return real_popen(cmd, *a, **k)

    # patch global (et non du module) : les tests qui espionnent `subprocess.Popen` gardent la main.
    monkeypatch.setattr(subprocess, "Popen", guarded_popen)
    monkeypatch.setattr(QDesktopServices, "openUrl", staticmethod(lambda *a, **k: True))


@pytest.fixture(autouse=True)
def _reset_popin():
    """`ui.popin` garde un hôte global : on l'oublie après chaque test."""
    yield
    from ui import popin
    popin._host = None
    popin._open.clear()


@pytest.fixture(autouse=True)
def _purge_top_level_widgets(request):
    """Détruit vraiment les fenêtres d'un test avant le suivant.

    Un QWizard (assistant) encore vivant fait boucler indéfiniment `QApplication.setStyle`/`setStyleSheet`
    (changement de thème) dans le test suivant : défaut de Qt déjà présent avant la refonte, voir le rapport.
    Ce nettoyage est exécuté en dernier (fixture autouse instanciée la première)."""
    yield
    if "qapp" not in request.fixturenames and "qtbot" not in request.fixturenames:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        return
    for w in app.topLevelWidgets():
        w.hide()
        w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


# --- fixtures UI --------------------------------------------------------------
@pytest.fixture
def corpus(tmp_path):
    """Faux dossier de motifs (jamais le vrai corpus)."""
    root = tmp_path / "motifs"
    (root / "sous").mkdir(parents=True)
    for i in range(12):
        d = root if i % 2 else root / "sous"
        (d / f"Motif{i:02d}.exp").write_bytes(f"EXP-{i}".encode() * 20)
    return root


@pytest.fixture
def ctx(qapp, data_dir, monkeypatch, tmp_path):
    from core import paths
    from ui.context import AppContext
    from ui.style import ensure_min_font

    monkeypatch.setattr(paths, "DEFAULT_SOURCE", str(tmp_path / "source_par_defaut_absente"))
    ensure_min_font(qapp)
    c = AppContext(poll_ms=100)
    c.discover = lambda **kw: None          # aucune découverte réseau réelle
    yield c
    c.shutdown()
    qapp.processEvents()


# --- catalogue de démonstration réel (JEF/PES/EXP lisibles) ------------------------------------
@pytest.fixture
def demo_corpus(tmp_path):
    from scripts import demo_data
    root = tmp_path / "demo_motifs"
    demo_data.generate(root)
    return root


@pytest.fixture
def dwin(launched_win):
    """Fenêtre de démonstration sans sélection (le 1er motif est sélectionné d'office au lancement)."""
    launched_win.state.set_selection([])
    return launched_win


@pytest.fixture
def launched_win(qtbot, ctx, demo_corpus):
    """Fenêtre principale sur le catalogue de démonstration indexé (34 motifs lisibles = 32 cartes)."""
    from core.analyzer import Analyzer
    from core.indexer import Indexer
    from ui.main_window import MainWindow
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    # 34 motifs en base mais 32 CARTES : « poire 103x78 » existe en .jef, .pes et .exp (3 fichiers = 1 carte,
    # +2 lignes regroupées). Le regroupement initial de MainWindow est asynchrone : on attend son terme
    # (réglage grouping_version posé) AVANT de compter, sinon course entre 34 et 32.
    from ui.main_window import GROUPING_VERSION, KEY_GROUPING
    qtbot.waitUntil(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION, timeout=8000)
    qtbot.waitUntil(lambda: w.state.total == 32 and not w.state.query_pending, timeout=8000)
    return w


# --- i18n : la suite tourne en français ; `lang_en` bascule en anglais le temps d'un test -------------
@pytest.fixture(autouse=True)
def _lang_fr():
    from core import i18n
    i18n.set_language("fr")
    yield
    i18n.set_language("fr")


@pytest.fixture(autouse=True)
def _no_fr_nbsp(monkeypatch):
    """Les tests comparent des gabarits « : » exacts : la normalisation insécable de `tr` est coupée (test_i18n la rétablit)."""
    import re
    from core import i18n
    monkeypatch.setattr(i18n, "_FR_PUNCT", re.compile(r"(?!)(.)"))


@pytest.fixture
def lang_en():
    from core import i18n
    i18n.set_language("en")
    yield
    i18n.set_language("fr")


@pytest.fixture(autouse=True)
def _no_send_review(monkeypatch):
    """La relecture avant envoi ouvre un exec() modal : les tests d'envoi la confirment d'office."""
    from ui.widgets.send_review import SendReviewDialog
    monkeypatch.setattr(SendReviewDialog, "confirm", staticmethod(lambda items, hoops, parent=None: True))


@pytest.fixture(autouse=True)
def _no_save_question(monkeypatch):
    """« Enregistrer le modèle ? » ouvre un exec() modal : à la fermeture d'une fenêtre de test (modèle de l'Atelier resté modifié),
    il bloquerait la suite. Réponse par défaut : ne pas enregistrer ; les tests de la question la remplacent eux-mêmes."""
    from ui import dialogs
    monkeypatch.setattr(dialogs, "ask_save", lambda *a, **k: "discard")
    from ui import key_update                # popin « mise à jour de la clé » au lancement : « Plus tard » d'office
    monkeypatch.setattr(key_update, "ask_update", lambda *a, **k: False)


@pytest.fixture(autouse=True)
def _no_browser_fallback():
    """Repli navigateur d'Explorer : jamais branché ni mémorisé d'un test à l'autre (pas de vrai QtWebEngine)."""
    from core import explore
    explore.browser_fetch = None
    explore._BROWSER_HOSTS.clear()
    yield
    explore.browser_fetch = None
    explore._BROWSER_HOSTS.clear()
