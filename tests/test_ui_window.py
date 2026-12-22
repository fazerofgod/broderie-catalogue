import re
import sys
import time
from pathlib import Path

import pytest
import requests
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QListWidget,
                               QPlainTextEdit, QProgressBar, QTableWidget, QTabWidget, QToolBar, QToolButton,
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
    assert top_labels(win.library) == ["Tous les motifs", "Bobines", "Atelier (Beta)", "", "Favoris", "Récents", "Alertes", "À convertir",
                                       "Corrections", "", "Configurer ma clé Bernina"]
    assert win.library.all_item.text(1) == "0"
    assert top_labels(win.sidebar) == []                       # l'arbre des dossiers ne porte que des dossiers
    assert list(win.left_panel.sections) == ["library", "tags", "collections", "searches", "machine"]
    assert win.center.currentIndex() == 0
    assert "Aucun dossier source" in win.empty_label.text()
    assert win.machine_card.name_label.text() == "BERNINA B 570 QE"
    assert win.machine_card.state_label.text() == "Non reliée"
    assert not win.library_switcher.button.sim
    assert win.properties.stack.currentIndex() == 0           # propriétés : aucun motif sélectionné


def test_sidebar_counts_grid_and_pagination(qtbot, ctx, win, corpus, monkeypatch):
    """Équivalent grille de l'ancienne liste paginée : compteurs, tri, pages (fetchMore), portées."""
    from ui import state as st
    monkeypatch.setattr(st, "PAGE", 5)
    index_all(qtbot, ctx, corpus)
    qtbot.waitUntil(ok(lambda: win.state.total == 12 and not win.state.query_pending), timeout=5000)
    qtbot.waitUntil(lambda: win.library.all_item.text(1) == "12" and win.sidebar.topLevelItemCount() == 1, timeout=3000)
    folder_item = win.sidebar.topLevelItem(0)
    assert folder_item.text(0) == "motifs" and folder_item.text(1) == "12"
    assert win.center.currentIndex() == 1
    win.state.set_selection([])                       # le 1er motif est sélectionné d'office au lancement
    assert win.count_label.text() == "12 motifs"
    # pages de 5 : la vue appelle fetchMore tant que la zone visible n'est pas remplie
    win.resize(1400, 1100)                            # cartes plus hautes (vignette 4:3 + en-tête) : fenêtre assez grande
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
    qtbot.waitUntil(ok(lambda: "Analyse de vos motifs :" in win.index_label.text().replace("\u00a0", " ").replace("\u202f", " ")), timeout=3000)
    win.index_cancel.click()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=5000)
    assert "annulée" in win.index_label.text() and not win.index_bar.isVisibleTo(win)
    assert win.act_reindex.isEnabled()


def test_simulation_flag_on_library_switcher_and_machine_state_in_sidebar(qtbot, ctx, win):
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: win.library_switcher.button.sim), timeout=5000)     # le sélecteur le signale
    assert "(simulation)" in win.library_switcher.button.accessibleName() and win.act_fake.isChecked()
    qtbot.waitUntil(ok(lambda: "Connectée" in win.machine_card.state_label.text()), timeout=5000)
    ctx.simulator.reconfigure(offline=True)
    qtbot.waitUntil(ok(lambda: "Hors ligne" in win.machine_card.state_label.text()), timeout=5000)
    assert ctx.link.state.kind == "offline" and win.machine_card.glyph._st.kind == "offline"   # symbole + texte
    ctx.use_later()
    qtbot.waitUntil(ok(lambda: not win.library_switcher.button.sim), timeout=5000)
    assert not win.act_fake.isChecked()


def test_menus_and_actions(win):
    menus = {m.title(): m.menuAction() for m in win._catalog_menus}        # les menus de l'Atelier portent les mêmes titres
    assert {"Fichier", "Édition", "Présentation", "Fenêtre", "Aide"} <= set(menus)
    aide = [a.text() for a in menus["Aide"].menu().actions()]
    assert "Relancer l'assistant…" in aide and "Relancer l'assistant…" not in [
        a.text() for a in menus["Fichier"].menu().actions()]
    assert [a.text() for a in menus["Fenêtre"].menu().actions()] == ["Placer dans le Dock", "Réduire/agrandir"]
    assert win.act_minimize.shortcut() == QKeySequence("Ctrl+M") and win.act_copy.shortcut() == QKeySequence.StandardKey.Copy
    assert win.act_pdf.shortcut() == QKeySequence("Ctrl+Shift+E") and win.act_left.shortcut() == QKeySequence("Meta+Ctrl+S")
    texts = [a.text() for a in menus["Fichier"].menu().actions()]
    for t in ("Paramètres…", "Quitter", "Ajouter un dossier", "Retirer le dossier",
              "Rescanner les dossiers", "Copier sur clé USB", "Enregistrer en PDF", "Imprimer le catalogue"):
        assert t in texts, t
    assert win.act_settings.shortcut() == QKeySequence("Ctrl+,")      # Cmd+, sur macOS
    assert win.act_quit.shortcut() == QKeySequence("Ctrl+Q")
    assert win.act_settings.menuRole().name == "PreferencesRole"
    assert win.act_quit.menuRole().name == "QuitRole"
    assert not win.findChildren(QToolBar)                             # plus de barre supérieure
    assert win.act_settings in menus["Fichier"].menu().actions()


def test_settings_dialog_and_replay_wizard(qtbot, ctx, win):
    win.act_settings.trigger()
    dlg = win.settings_dialog
    assert isinstance(dlg, SettingsDialog) and dlg.isVisible()
    assert dlg.windowTitle() == "Paramètres"
    assert [dlg.sections.item(i).text() for i in range(dlg.sections.count())] == [
        "Application", "Général", "Interface", "Raccourcis", "Avancé",
        "Catalogue", "Bibliothèques", "Tags", "Bobines", "Exploration",
        "Matériel", "Machine", "Clé", "Informations", "Changelog", "À propos"]
    assert not dlg.sections.item(0).flags() & Qt.ItemFlag.ItemIsSelectable          # en-tête de groupe
    dlg.replay_btn.click()
    assert isinstance(win.wizard, OnboardingWizard) and win.wizard.isVisible()
    assert not dlg.isVisible()
    win.wizard.reject()


def test_cmd_w_closes_settings_and_no_close_button(qtbot, win):
    win.open_settings()
    dlg = win.settings_dialog
    assert not [b for b in dlg.findChildren(QAbstractButton) if b.text() == "Fermer"]
    sc = next(c for c in dlg.findChildren(QShortcut) if c.key() == QKeySequence.StandardKey.Close)
    sc.activated.emit()                                     # la fenêtre offscreen n'est pas « active » pour Qt
    assert not dlg.isVisible() and win.isVisible()


def test_copy_action_copies_selected_files(qtbot, win, monkeypatch):
    from ui import share
    got = []
    monkeypatch.setattr(share.ShareController, "copy_files", lambda self: got.append(self.card_ids))
    win.copy_selection_files()
    assert got == []                                        # rien de sélectionné
    monkeypatch.setattr(win, "_selected_motifs", lambda: [type("M", (), {"id": 1})()])
    win.act_copy.trigger()
    assert got == [[1]]


def test_tree_focus_ring_is_painted(qtbot):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTreeWidgetItem
    from ui.theme import tokens as tk
    from ui.widgets.active_bar import ActiveBarTree
    tree = ActiveBarTree()
    tree.tokens = tk.JOUR
    tree.setHeaderHidden(True)
    tree.addTopLevelItem(QTreeWidgetItem(["a"]))
    tree.addTopLevelItem(QTreeWidgetItem(["b"]))
    qtbot.addWidget(tree)
    tree.resize(200, 120)
    tree.show()
    qtbot.waitExposed(tree)
    idx = tree.model().index(0, 0)
    tree.setCurrentIndex(idx)
    rect = tree.visualRect(idx)

    def ring() -> bool:
        img = tree.grab().toImage()
        return any(img.pixelColor(x, rect.top() + 1).name() == tk.JOUR.focus
                   for x in range(rect.left(), rect.right()))
    tree.clearFocus()
    assert not tree.hasFocus() and not ring()
    tree.activateWindow()
    tree.setFocus()
    qtbot.waitUntil(tree.hasFocus, timeout=3000)
    assert not ring()                                   # focus sans clavier : pas d'anneau
    qtbot.keyClick(tree, Qt.Key.Key_Down)
    qtbot.keyClick(tree, Qt.Key.Key_Up)
    assert ring()


def test_settings_changes_apply(qtbot, ctx, win, corpus):
    win.open_settings()
    dlg = win.settings_dialog
    assert dlg.folders.add_folder(str(corpus))
    win.reload()
    qtbot.waitUntil(lambda: win.sidebar.topLevelItemCount() == 1, timeout=3000)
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


# --- nouvelle fenêtre Paramètres (sections, recherche, rétablir, services) -------------------------------
def test_settings_legacy_tab_names_map_to_sections(qtbot, ctx, win):
    win.open_settings()
    dlg = win.settings_dialog
    for old, new in (("general", "general"), ("folders", "libraries"), ("link", "key"), ("wifi", "key"),
                     ("storage", "libraries"), ("assistant", "advanced"), ("about", "about")):
        dlg.show_tab(old)
        assert dlg.current == new, old
    assert ctx.settings.get("settings_section") == "about"              # dernière section mémorisée
    dlg.show_tab("general#updates")
    assert dlg.current == "general" and dlg.pages["general"].entry("updates") is not None
    dlg.show_tab("interface#shortcuts")                                 # raccourcis : section dédiée
    assert dlg.current == "shortcuts" and dlg.pages["shortcuts"].entry("shortcuts") is not None


def test_settings_search_filters_sections_and_highlights(qtbot, ctx, win):
    win.open_settings()
    dlg = win.settings_dialog
    dlg.search.setText("cerceau")
    shown = [dlg._items[s].isHidden() is False for s in dlg.pages]
    assert [s for s, v in zip(dlg.pages, shown) if v] == ["machine", "changelog"] and dlg.current == "machine"   # « Mes cerceaux » est un titre du journal
    hits = [e for e in dlg.pages["machine"].entries if e.frame.property("hit") == "true"]
    assert [e.key for e in hits] == ["hoops"]
    dlg.search.setText("zzzz introuvable")
    assert not dlg.empty.isHidden() and all(dlg._items[s].isHidden() for s in dlg.pages)
    dlg.search.clear()
    assert all(not dlg._items[s].isHidden() for s in dlg.pages) and dlg.empty.isHidden()


def test_settings_reset_section_and_live_density_text(qtbot, ctx, win):
    from PySide6.QtWidgets import QApplication
    from ui.theme import apply as ta
    win.open_settings()
    dlg = win.settings_dialog
    page = dlg.pages["interface"]
    base = QApplication.instance().styleSheet()
    page.display.density_box.setCurrentIndex(page.display.density_box.findData("compacte"))
    page.display.text_box.setCurrentIndex(page.display.text_box.findData("grande"))
    qss = QApplication.instance().styleSheet()
    assert qss != base and "min-height: 20px" in qss and "15pt" in qss                  # appliqué en direct
    assert ctx.settings.get("ui_density") == "compacte" and ctx.settings.get("ui_text_size") == "grande"
    assert page.reset_to_defaults(confirm=False)
    assert ctx.settings.get("ui_density") is None and ctx.settings.get("ui_text_size") is None
    assert QApplication.instance().styleSheet() == base
    ta.set_scale(None, None)


def test_shortcuts_follow_registry_and_help_dialog(qtbot, ctx, win):
    from ui.widgets.shortcuts_help import pretty
    assert win.act_shortcuts_help.shortcut() == QKeySequence("Ctrl+/") and pretty("Ctrl+Shift+F") == "⇧⌘F"
    assert win.act_shortcuts_help in next(a.menu() for a in win.menuBar().actions() if a.text() == "Aide").actions()
    assert ctx.shortcuts.set("find", "Ctrl+Shift+G") == []
    assert win.act_find.shortcut() == QKeySequence("Ctrl+Shift+G")
    assert win.act_preview.shortcutContext().name == "WidgetShortcut"
    ctx.shortcuts.reset()
    assert win.act_find.shortcut() == QKeySequence("Ctrl+F")
    dlg = win.show_shortcuts_help()
    assert dlg.isVisible() and dlg.tree.topLevelItemCount() >= 5
    dlg.search.setText("rechercher")
    labels = [dlg.tree.topLevelItem(i).child(j).text(0) for i in range(dlg.tree.topLevelItemCount())
              for j in range(dlg.tree.topLevelItem(i).childCount())]
    assert "Rechercher" in labels and "Zoom avant" not in labels
    dlg.close()


def test_shortcuts_section_owns_its_reset(qtbot, ctx, win):
    """Raccourcis sortis d'Interface : chaque section rétablit seulement ses propres réglages."""
    win.open_settings()
    dlg = win.settings_dialog
    assert ctx.shortcuts.set("find", "Ctrl+Shift+G") == []
    assert dlg.pages["interface"].reset_to_defaults(confirm=False)
    assert ctx.shortcuts.get("find").current == "Ctrl+Shift+G"
    assert dlg.pages["shortcuts"].reset_to_defaults(confirm=False)
    assert ctx.shortcuts.get("find").current == "Ctrl+F"


def test_settings_shortcut_editor_flags_conflicts(qtbot, ctx, win, monkeypatch):
    from ui import dialogs
    win.open_settings()
    ed = win.settings_dialog.pages["shortcuts"].shortcuts
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    ed.edits["find"].setKeySequence(QKeySequence("Ctrl+D"))          # déjà « Ajouter aux favoris »
    ed._edited("find")
    assert "déjà utilisé" in ed.feedback.text() and ctx.shortcuts.get("find").current == "Ctrl+F"
    assert ed.edits["find"].keySequence() == QKeySequence("Ctrl+F")        # champ remis à la valeur en vigueur
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    ed.edits["find"].setKeySequence(QKeySequence("Ctrl+D"))
    ed._edited("find")
    assert ctx.shortcuts.get("find").current == "Ctrl+D" and ctx.shortcuts.get("fav").current == ""
    ctx.shortcuts.reset()


def test_settings_hoops_add_remove_and_owned(qtbot, ctx, win):
    from core import hoops
    win.open_settings()
    hw = win.settings_dialog.pages["machine"].hoops
    assert hw.add_btn.isEnabled() and not hw.add_custom() and "nom" in hw.feedback.text().lower()
    hw.name_edit.setText("Rond 100")
    hw.w_spin.setValue(100)
    hw.h_spin.setValue(100)
    assert hw.add_custom() and "Rond 100" in hw.checks
    first = next(n for n in hw.checks if n != "Rond 100")
    hw.checks[first].setChecked(False)
    assert first not in [h.name for h in hoops.owned(ctx.settings)]
    hw.remove_custom("Rond 100")
    assert "Rond 100" not in hw.checks
    hw.reset()
    assert all(c.isChecked() for c in hw.checks.values())


def test_update_available_shows_status_link_and_settings_widget(qtbot, ctx, win, monkeypatch):
    from ui.update_service import UpdateService
    monkeypatch.setattr(UpdateService, "mode", property(lambda s: "archive"))   # sources sans archive publiée
    from core.updater import UpdateInfo
    info = UpdateInfo("9.9.9", "v9.9.9", False, "Nouveautés", "https://example.invalid")
    win.update_service.info = info
    win.update_service.available.emit(info)
    assert win.update_banner.isVisibleTo(win) and "9.9.9" in win.update_banner.label.text()
    assert win.update_dialog.info is info                          # le signal ouvre la fiche
    win.update_dialog.close()
    win.update_banner.link.click()
    assert win.update_dialog is not None
    win.update_banner.close_btn.click()                            # masquée pour la session
    assert not win.update_banner.isVisibleTo(win)
    win.update_service.available.emit(info)
    assert not win.update_banner.isVisibleTo(win)
    win.update_service.available.emit(UpdateInfo("9.9.10", "v9.9.10", False, "N", "https://example.invalid"))
    assert win.update_banner.isVisibleTo(win)
    win.open_settings("general#updates")
    dlg = win.settings_dialog
    assert dlg.current == "general"
    up = dlg.pages["general"].updates
    assert "9.9.9" in up.status.text() and up.notes.toPlainText() == "Nouveautés" and not up.dev_note.isHidden()
    assert not up.download_btn.isVisibleTo(dlg)                      # sources sans archive : pas d'installation


def test_backup_and_watch_widgets_write_settings(qtbot, ctx, win):
    win.open_settings()
    page = win.settings_dialog.pages["libraries"]
    page.backup.freq_box.setCurrentIndex(page.backup.freq_box.findData("monthly"))
    page.backup.keep_spin.setValue(3)
    assert ctx.settings.get("backup_auto") == "monthly" and ctx.settings.get("backup_keep") == 3
    assert page.reset_to_defaults(confirm=False)
    assert win.backup_service.frequency == "weekly" and win.backup_service.keep == 8
    page.watch.switch.setChecked(False)
    assert ctx.watch.enabled is False
    page.watch.reset()
    assert ctx.watch.enabled is True


def test_first_motif_is_selected_at_launch(qtbot, launched_win):
    w = launched_win
    assert w.state.selection == [w.grid.motifs.rows[0].id]
    qtbot.waitUntil(lambda: w.properties.stack.currentIndex() == 1, timeout=5000)      # page « un motif »
    assert w.properties.current_motif().id == w.state.selection[0]


def test_empty_library_launches_without_selection(qtbot, win):
    qtbot.waitUntil(lambda: not win.state.query_pending, timeout=5000)
    assert win.state.selection == [] and win._first_select


def test_grid_edge_margin_equals_gap_between_cards(qtbot, ctx, win, corpus):
    """Bord gauche/haut de la grille → 1re carte = écart entre deux cartes, à tout zoom et largeur (structurel)."""
    index_all(qtbot, ctx, corpus)
    qtbot.waitUntil(ok(lambda: win.state.total == 12 and not win.state.query_pending), timeout=5000)
    g = win.grid
    for width in (1280, 1000):
        win.resize(width, 800)
        for zoom in (96, 160, 260, 360):
            win.state.set_zoom(zoom)
            g.relayout_cells()
            g.doItemsLayout()
            g.verticalScrollBar().setValue(0)
            assert g.motifs.rowCount() >= 2
            d = g.delegate
            r0, r1 = (d.card_rect(g.visualRect(g.motifs.index(i))) for i in (0, 1))
            gap = (r1.left() - r0.right() if r1.top() == r0.top() else r1.top() - r0.bottom()) - 1   # ligne ou colonne
            assert r0.left() + g.viewport().x() == gap, (width, zoom)
            assert r0.top() + g.viewport().y() == gap, (width, zoom)
