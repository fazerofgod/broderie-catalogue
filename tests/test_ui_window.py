import re
import sys
import time
from pathlib import Path

import pytest
import requests
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QListWidget,
                               QPlainTextEdit, QProgressBar, QTableWidget, QTabWidget, QToolButton,
                               QTreeWidget,
                               QWidget)

from core import indexer, paths
from ui import catalogue_query as cq
from ui.main_window import MainWindow
from ui.onboarding.wizard import OnboardingWizard
from ui.settings import SettingsDialog

ROOT = Path(__file__).resolve().parent.parent


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture
def win(qtbot, ctx):
    w = MainWindow(ctx)                       # grille par défaut (la vue Dossiers est dans Présentation)
    qtbot.addWidget(w)
    w.show()
    return w


def index_all(qtbot, ctx, corpus):
    ctx.folders.add(corpus)
    ctx.indexing.start()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)


def top_labels(tree):
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


def test_empty_state_is_honest(win):
    assert top_labels(win.library) == ["Tous les motifs", "Favoris", "Récents", "Alertes", "À convertir"]
    assert win.library.all_item.text(1) == "0"
    assert top_labels(win.sidebar) == []                       # l'arbre des dossiers ne porte que des dossiers
    assert list(win.left_panel.sections) == ["library", "folders", "tags", "machine"]
    assert win.center.currentIndex() == 0
    assert "Aucun dossier source" in win.empty_label.text()
    assert win.machine_card.name_label.text() == "BERNINA B 570 QE"
    assert win.machine_card.state_label.text() == "Non reliée"
    assert not win.fake_pill_act.isVisible()
    assert win.properties.stack.currentIndex() == 0           # propriétés : aucun motif sélectionné


def test_sidebar_counts_grid_and_pagination(qtbot, ctx, win, corpus, monkeypatch):
    """Équivalent grille de l'ancienne liste paginée : compteurs, tri, pages (fetchMore), portées."""
    from ui import state as st
    monkeypatch.setattr(st, "PAGE", 5)
    index_all(qtbot, ctx, corpus)
    qtbot.waitUntil(ok(lambda: win.state.total == 12 and not win.state.query_pending), timeout=5000)
    assert win.library.all_item.text(1) == "12"
    folder_item = win.sidebar.topLevelItem(0)
    assert folder_item.text(0) == "motifs" and folder_item.text(1) == "12"
    assert win.center.currentIndex() == 1
    assert win.count_label.text() == "12 motifs"
    # pages de 5 : la vue appelle fetchMore tant que la zone visible n'est pas remplie
    qtbot.waitUntil(ok(lambda: win.grid.motifs.rowCount() == 12), timeout=5000)
    assert not win.grid.motifs.canFetchMore() and win.state.loaded == 12
    titles = [m.title for m in win.grid.motifs.rows]
    assert titles == sorted(titles, key=str.lower)
    win.sidebar.setCurrentItem(folder_item)
    qtbot.waitUntil(ok(lambda: win.state.total == 12 and not win.state.query_pending), timeout=5000)
    assert win.count_label.text() == "12 motifs"
    ctx.db.connection().execute("UPDATE pattern SET favorite=1 WHERE id IN (SELECT id FROM pattern LIMIT 3)")
    win.library.setCurrentItem(win.library.fav_item)
    qtbot.waitUntil(ok(lambda: win.state.total == 3 and not win.state.query_pending), timeout=5000)
    assert win.count_label.text() == "3 motifs"


def test_main_window_indexing_bar(qtbot, ctx, win, corpus, monkeypatch):
    real = indexer.sha256_file

    def slow(path, cancel=None):
        time.sleep(0.05)
        return real(path, cancel)

    monkeypatch.setattr(indexer, "sha256_file", slow)
    ctx.folders.add(corpus)
    win.reload()
    assert not win.index_bar.isVisibleTo(win)
    ctx.indexing.start()
    qtbot.waitUntil(ok(lambda: win.index_bar.isVisibleTo(win)), timeout=3000)
    assert not win.act_reindex.isEnabled()
    qtbot.waitUntil(ok(lambda: "Indexation :" in win.index_label.text()), timeout=3000)
    win.index_cancel.click()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=5000)
    assert "annulée" in win.index_label.text() and not win.index_bar.isVisibleTo(win)
    assert win.act_reindex.isEnabled()


def test_simulation_pill_in_top_bar_and_machine_state_in_sidebar(qtbot, ctx, win):
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: win.fake_pill_act.isVisible()), timeout=5000)     # la barre supérieure le signale
    assert win.fake_pill.text() == "Simulation" and win.act_fake.isChecked()
    qtbot.waitUntil(ok(lambda: "Connectée" in win.machine_card.state_label.text()), timeout=5000)
    ctx.simulator.reconfigure(offline=True)
    qtbot.waitUntil(ok(lambda: "Hors ligne" in win.machine_card.state_label.text()), timeout=5000)
    assert ctx.link.state.kind == "offline" and win.machine_card.glyph._st.kind == "offline"   # symbole + texte
    ctx.use_later()
    qtbot.waitUntil(ok(lambda: not win.fake_pill_act.isVisible()), timeout=5000)
    assert not win.act_fake.isChecked()


def test_menus_and_actions(win):
    menus = {a.text(): a for a in win.menuBar().actions()}
    assert {"Fichier", "Édition", "Présentation"} <= set(menus)
    texts = [a.text() for a in menus["Fichier"].menu().actions()]
    for t in ("Relancer l'assistant…", "Paramètres…", "Quitter", "Ajouter un dossier", "Retirer le dossier",
              "Rescanner les dossiers", "Copier sur clé USB", "Enregistrer en PDF", "Imprimer le catalogue"):
        assert t in texts, t
    assert win.act_settings.shortcut() == QKeySequence("Ctrl+,")      # Cmd+, sur macOS
    assert win.act_quit.shortcut() == QKeySequence("Ctrl+Q")
    assert win.act_settings.menuRole().name == "PreferencesRole"
    assert win.act_quit.menuRole().name == "QuitRole"
    assert win.unifiedTitleAndToolBarOnMac() is True
    assert win.toolbar.actions()


def test_settings_dialog_and_replay_wizard(qtbot, ctx, win):
    win.act_settings.trigger()
    dlg = win.settings_dialog
    assert isinstance(dlg, SettingsDialog) and dlg.isVisible()
    assert dlg.windowTitle() == "Paramètres"
    assert [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())] == [
        "Général", "Dossiers", "Lien", "Wi-Fi", "Stockage", "Assistant"]
    dlg.replay_btn.click()
    assert isinstance(win.wizard, OnboardingWizard) and win.wizard.isVisible()
    assert not dlg.isVisible()
    win.wizard.reject()


def test_settings_changes_apply(qtbot, ctx, win, corpus):
    win.open_settings()
    dlg = win.settings_dialog
    assert dlg.folders.add_folder(str(corpus))
    win.reload()
    assert win.sidebar.topLevelItemCount() == 1
    dlg.key.radios["sim"].setChecked(True)
    dlg.key.sim_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)


# --- conformité macOS --------------------------------------------------------------------
INTERACTIVE = (QAbstractButton, QLineEdit, QComboBox, QAbstractSpinBox, QListWidget, QTableWidget,
               QTreeWidget, QProgressBar, QPlainTextEdit, QTabWidget)


def internal(w: QWidget) -> bool:
    while w is not None:
        if w.objectName().startswith("qt_"):
            return True
        if w.metaObject().className() == "QTableCornerButton":   # sans nom « qt_ » avant Qt 6.8
            return True
        w = w.parentWidget()
    return False


def audit(root: QWidget) -> list[str]:
    problems = []
    for w in [root, *root.findChildren(QWidget)]:
        if internal(w):
            continue
        if w.styleSheet():
            problems.append(f"feuille de style sur {type(w).__name__}")
        pt = w.font().pointSizeF()
        if 0 < pt < 11:
            problems.append(f"police {pt} pt sur {type(w).__name__}")
        if isinstance(w, INTERACTIVE):
            named = w.accessibleName() or (isinstance(w, QAbstractButton) and w.text())
            if not named:
                problems.append(f"{type(w).__name__} sans accessibleName ({w.objectName()})")
    return problems


def test_window_conformity(qtbot, ctx, win):
    assert audit(win) == []


def test_settings_conformity(qtbot, ctx, win):
    win.open_settings()
    assert audit(win.settings_dialog) == []


def test_wizard_conformity_every_page(qtbot, ctx, win):
    win.run_onboarding()
    wiz = win.wizard
    for page_id in wiz.pageIds():
        wiz.setCurrentId(page_id)
        assert audit(wiz.page(page_id)) == [], page_id
    assert audit(wiz) == []


def test_no_hardcoded_colors_or_stylesheets_in_sources():
    """Seul ui/theme/ peut écrire des couleurs en dur, du QSS ou changer le style."""
    pattern = re.compile(r"QColor\(|#[0-9a-fA-F]{6}\b|setStyleSheet|setStyle\(|QFont\(\"")
    offenders = []
    for f in (ROOT / "ui").rglob("*.py"):
        if "theme" in f.relative_to(ROOT / "ui").parts[:1]:
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                offenders.append(f"{f.name}:{n}")
    assert offenders == []


def test_keyboard_navigation_focus_policy(win):
    # Les boutons de barre d'outils ne prennent pas le focus (convention macOS) : leurs actions
    # ont des raccourcis et des entrées de menu équivalentes.
    focusable = [w for w in win.findChildren(QWidget) if isinstance(w, INTERACTIVE)
                 and not isinstance(w, (QProgressBar, QToolButton)) and not internal(w) and w.isVisibleTo(win)]
    assert focusable
    assert [type(w).__name__ for w in focusable if w.focusPolicy().name == "NoFocus"] == []


# --- fermeture propre -------------------------------------------------------------------------
def test_clean_shutdown(qtbot, ctx, corpus, monkeypatch):
    real = indexer.sha256_file

    def slow(path, cancel=None):
        time.sleep(0.1)
        return real(path, cancel)

    monkeypatch.setattr(indexer, "sha256_file", slow)
    ctx.simulator.config.update(latency_s=3.0)
    ctx.save_simulator_config()                  # réglage de l'utilisateur : prime sur les valeurs du mode simulation
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: ctx.simulator.running), timeout=5000)
    url = ctx.simulator.url
    ctx.folders.add(corpus)
    ctx.indexing.start()
    qtbot.wait(300)
    conn = ctx.db.connection()
    t0 = time.monotonic()
    ctx.shutdown()
    assert time.monotonic() - t0 < 4.0
    assert ctx.simulator._key is None and not ctx.simulator.running
    with pytest.raises(requests.RequestException):
        requests.get(url + "/status", timeout=1)
    assert ctx.runner.pool.activeThreadCount() == 0 and ctx.simulator._runner.pool.activeThreadCount() == 0
    with pytest.raises(Exception):
        conn.execute("select 1")                 # connexion fermée
    ctx.shutdown()                               # idempotent
    qtbot.wait(100)
