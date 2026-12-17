"""Coque de l'interface : barre d'outils, barres latérale et droite, zoom, aperçu, « Voir la source », démarrage."""
from __future__ import annotations

import subprocess
import sys

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QImage, QWheelEvent
from PySide6.QtWidgets import QApplication, QLabel, QSizePolicy, QToolBar, QToolButton, QTreeWidgetItemIterator, QWidget

from core import deps
from ui import startup, state as st
from ui.main_window import KEY_PANELS, MainWindow
from ui.state import CatalogueState
from ui.widgets.preview_dialog import FitImage
from ui.widgets.sidebar import BLOCKS, KEY_BLOCKS


def ok(cond):
    return lambda: bool(cond())


def settled(w):
    return ok(lambda: not w.state.query_pending)


# --- plus de barre supérieure ---------------------------------------------------------------------
def test_no_toolbar_and_settings_reachable_from_menu_and_switcher(qtbot, dwin):
    assert not dwin.findChildren(QToolBar)
    for gone in ("toolbar", "title_label", "fake_pill", "fake_pill_act"):
        assert not hasattr(dwin, gone), gone
    assert dwin.act_settings.icon().isNull() is False and dwin.act_settings.property("iconname") == "settings"
    assert dwin.act_settings in next(a.menu() for a in dwin.menuBar().actions() if a.text() == "Fichier").actions()
    assert dwin.act_left.isCheckable() and dwin.act_right.isCheckable()
    sw = dwin.library_switcher
    pop = sw.open_popup()
    btns = list(pop.actions.values())
    assert btns[-1] is pop.actions["settings"] and btns[-1].text() == "Paramètres…"
    with qtbot.waitSignal(sw.settings_requested, timeout=2000):
        btns[-1].click()
    qtbot.waitUntil(lambda: dwin.settings_dialog is not None, timeout=5000)


def test_theme_is_chosen_in_settings_and_menu_not_in_main_window(qtbot, ctx, dwin):
    for gone in ("seg", "seg_group", "seg_buttons", "_build_theme_segment"):
        assert not hasattr(dwin, gone), gone
    assert not any(w.property("role") == "segment" for w in dwin.findChildren(QWidget))
    assert dwin.theme.mode == "jour"                                   # défaut : Atelier de jour
    for mode in ("nuit", "jour", "auto"):
        dwin.theme_actions[mode].trigger()                             # menu Présentation
        assert dwin.theme.mode == mode and ctx.settings.get("theme_mode") == mode
        assert [a.isChecked() for a in dwin.theme_actions.values()] == [m == mode for m in dwin.theme_actions]
    dwin.theme.set_mode("nuit")                                        # même réglage que les radios de Paramètres
    assert dwin.theme_actions["nuit"].isChecked() and dwin.theme.effective == "nuit"


def test_panel_buttons_in_filter_bar_reflect_state_and_toggle(qtbot, dwin):
    fb = dwin.filter_bar
    for btn, act, panel in ((fb.left_btn, dwin.act_left, dwin.left_panel), (fb.right_btn, dwin.act_right, dwin.right)):
        assert isinstance(btn, QToolButton) and btn.property("role") == "framed"
        assert not btn.icon().isNull() and btn.toolTip().startswith("Replier le panneau")
        key_open = btn.icon().cacheKey()
        btn.click()
        assert panel.isHidden() and not act.isChecked()
        assert btn.toolTip().startswith("Ouvrir le panneau") and btn.icon().cacheKey() != key_open
        btn.click()
        assert not panel.isHidden() and act.isChecked() and btn.toolTip().startswith("Replier le panneau")
    assert "⌃⌘S" in fb.left_btn.toolTip() and "⌥⌘I" in fb.right_btn.toolTip()
    dwin.act_left.trigger()                                            # le raccourci met aussi le bouton à jour
    assert fb.left_btn.toolTip().startswith("Ouvrir")
    dwin.act_left.trigger()


def test_favorites_toggle_filters_the_grid_and_follows_clear_filters(qtbot, ctx, dwin):
    fb = dwin.filter_bar
    qtbot.waitUntil(settled(dwin), timeout=5000)
    total = dwin.state.total
    ctx.db.connection().execute("UPDATE pattern SET favorite=1 WHERE id IN (SELECT id FROM pattern WHERE lead_id IS NULL LIMIT 2)")
    assert fb.fav_btn.isCheckable() and not fb.fav_btn.isChecked()
    fb.fav_btn.click()
    assert dwin.state.favoris
    qtbot.waitUntil(ok(lambda: dwin.state.total == 2 and not dwin.state.query_pending), timeout=5000)
    assert dwin.grid.motifs.rowCount() == 2
    fb.clear_all()
    assert not dwin.state.favoris and not fb.fav_btn.isChecked()
    qtbot.waitUntil(ok(lambda: dwin.state.total == total and not dwin.state.query_pending), timeout=5000)


def test_simulation_is_shown_on_the_library_switcher(qtbot, ctx, dwin):
    btn = dwin.library_switcher.button
    assert not btn.sim and "(simulation)" not in btn.accessibleName()
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: btn.sim), timeout=5000)
    assert "(simulation)" in btn.accessibleName() and dwin.act_fake.isChecked()
    assert btn.grab().toImage().width() > 0 and btn.height() == 52       # rendu 2 lignes sans changer la hauteur (52 px : design Lovable)
    ctx.link.set_fake(False, reopen=False)
    qtbot.waitUntil(ok(lambda: not btn.sim), timeout=5000)


# --- aucune case à cocher ------------------------------------------------------------------------------
def all_items(tree):
    it = QTreeWidgetItemIterator(tree)
    out = []
    while it.value():
        out.append(it.value())
        it += 1
    return out


def test_no_checkbox_anywhere_in_trees_grid_or_lists(qtbot, dwin):
    """Aucune case visible : aucune donnée d'état de case (Qt n'en dessine pas sans elle)."""
    for tree in (dwin.sidebar, dwin.library):
        items = all_items(tree)
        assert items and all(i.data(c, Qt.ItemDataRole.CheckStateRole) is None for i in items for c in (0, 1))
    model = dwin.grid.motifs
    assert model.rowCount() > 0
    for row in range(min(model.rowCount(), 40)):
        assert not (model.flags(model.index(row)) & Qt.ItemFlag.ItemIsUserCheckable), row
        assert model.data(model.index(row), Qt.ItemDataRole.CheckStateRole) is None
    dwin.tags_panel.create("Test")
    tags = dwin.tags_panel.tree
    items = all_items(tags)
    assert len(items) >= 3 and any(i.text(0).startswith("Test") for i in items)
    assert all(i.data(0, Qt.ItemDataRole.CheckStateRole) is None for i in items)
    # ni l'arbre ni l'état n'ont gardé la notion de dossiers cochés
    assert not hasattr(dwin.state, "checked_dirs") and not hasattr(dwin.sidebar, "checked_dirs")


def test_no_item_carries_the_user_checkable_flag(qtbot, dwin):
    dwin.tags_panel.create("Test")
    for tree in (dwin.sidebar, dwin.library):
        assert all(not (i.flags() & Qt.ItemFlag.ItemIsUserCheckable) for i in all_items(tree))
    assert all(not (i.flags() & Qt.ItemFlag.ItemIsUserCheckable) for i in all_items(dwin.tags_panel.tree))


def test_folder_tree_multiselection_with_command_click_drives_multi_dirs(qtbot, dwin):
    tree = dwin.sidebar
    src = tree.topLevelItem(0)
    by = {src.child(i).text(0): src.child(i) for i in range(src.childCount())}
    assert not hasattr(dwin.state, "checked_dirs") and dwin.state.multi_dirs == ()
    by["Alphabet"].setSelected(True)
    by["Fleurs"].setSelected(True)                  # ⌘-clic : ajoute à la sélection
    qtbot.waitUntil(ok(lambda: len(dwin.state.multi_dirs) == 2), timeout=3000)
    assert {d.rel for d in dwin.state.multi_dirs} == {"Alphabet", "Fleurs"}
    qtbot.waitUntil(ok(lambda: dwin.state.total == 26 + 3 and not dwin.state.query_pending), timeout=8000)
    by["Fleurs"].setSelected(False)
    qtbot.waitUntil(ok(lambda: dwin.state.multi_dirs == () and dwin.state.total == 26 and
                       not dwin.state.query_pending), timeout=8000)
    dwin.library.setCurrentItem(dwin.library.all_item)           # choisir « Tous » vide la sélection de dossiers
    qtbot.waitUntil(ok(lambda: dwin.sidebar.selectedItems() == [] and dwin.state.total == 32), timeout=8000)


# --- barre latérale : repli, masquage, persistance --------------------------------------------------------------
def test_sidebar_sections_and_defaults(dwin):
    sb = dwin.left_panel
    assert list(sb.sections) == [sid for sid, _t in BLOCKS] == ["library", "tags", "collections", "searches", "machine"]
    assert all(sb.is_shown(s) and sb.sections[s].is_open for s in sb.sections if s != "searches")
    assert not sb.is_shown("searches")                    # n'apparaît qu'après une recherche externe
    assert dwin.machine_card.parent() is not None and dwin.left_panel.sections["machine"].extra_menu is not None
    labels = [a.text() for a in sb.sections["tags"].build_menu().actions() if a.text()]
    assert labels[-3:] == ["Réorganiser…", "Replier", "Masquer ce bloc"]
    assert {"Rechercher…", "Nouvelle famille…", "Supprimer…"} <= set(labels)       # actions retirées de l'en-tête


def test_collapse_and_hide_are_persisted_and_restored(qtbot, ctx, dwin):
    sb = dwin.left_panel
    sb.set_open("collections", False)
    sb.set_shown("tags", False)
    assert not sb.sections["collections"].is_open and not sb.is_shown("tags")
    saved = ctx.settings.get(KEY_BLOCKS)
    assert saved["collections"] == {"open": False, "shown": True} and saved["tags"]["shown"] is False
    assert saved["machine"] == {"open": True, "shown": True}
    w2 = MainWindow(ctx)                                     # « redémarrage »
    qtbot.addWidget(w2)
    w2.show()
    s2 = w2.left_panel
    assert not s2.sections["collections"].is_open and not s2.is_shown("tags") and s2.is_shown("collections")
    assert s2.sections["machine"].is_open and s2.is_shown("machine")


def test_hidden_block_is_shown_again_from_settings(qtbot, ctx, dwin):
    sb = dwin.left_panel
    changes = []
    sb.blocks_changed.connect(lambda: changes.append(1))
    sb.sections["tags"].hide_requested.emit("tags")          # « Masquer ce bloc » du menu du bloc
    sb.sections["library"].build_menu().actions()[-1].trigger()
    assert not sb.is_shown("tags") and not sb.is_shown("library") and len(changes) == 2
    dwin.open_settings("interface")                          # les blocs visibles sont dans la section Interface
    gs = dwin.settings_dialog.general
    assert dwin.settings_dialog.current == "interface"
    assert not gs.block_switches["tags"].isChecked() and gs.block_switches["collections"].isChecked()
    gs.block_switches["tags"].setChecked(True)               # un interrupteur réaffiche le bloc
    assert sb.is_shown("tags") and ctx.settings.get(KEY_BLOCKS)["tags"]["shown"] is True
    gs.show_all_btn.click()
    assert sb.is_shown("library") and all(gs.block_switches[s].isChecked() for s in gs.block_switches)
    assert all(v["shown"] for v in ctx.settings.get(KEY_BLOCKS).values())


def test_collapsing_a_section_hides_its_body_and_restores_it(qtbot, dwin):
    sec = dwin.left_panel.sections["library"]
    sec.header.click()
    assert not sec.is_open
    qtbot.waitUntil(ok(lambda: not sec.body.isVisible()), timeout=2000)
    assert "Déplier" in sec.header.toolTip()
    sec.header.click()
    assert sec.is_open
    qtbot.waitUntil(ok(lambda: sec.body.isVisible()), timeout=2000)
    assert "Replier" in sec.header.toolTip()


def test_machine_card_menu_and_state(qtbot, ctx, dwin):
    card = dwin.machine_card
    assert card.state_label.text() == "Non reliée"
    texts = [a.text() for a in card.build_menu().actions() if a.text()]
    assert texts == ["Configurer une nouvelle clé…", "Configurer le lien…", "Passer en mode simulation"]
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == "ready"), timeout=8000)
    assert card.state_label.text() == "Connectée · 64 Mo" and card.glyph._st.bars == 4
    texts = [a.text() for a in card.build_menu().actions() if a.text()]
    assert texts == ["Configurer une nouvelle clé…", "Configurer le lien…", "Vérifier la connexion",
                     "Voir le contenu de la clé…", "Identifier la clé", "Quitter le mode simulation"]
    # le bloc Machine du panneau latéral offre les mêmes actions, puis replier/masquer
    menu = dwin.left_panel.sections["machine"].build_menu()
    assert [a.text() for a in menu.actions() if a.text()][-3:] == ["Réorganiser…", "Replier", "Masquer ce bloc"]
    wanted = []
    card.fake_requested.connect(wanted.append)
    next(a for a in card.build_menu().actions() if a.text() == "Quitter le mode simulation").trigger()
    assert wanted == [False]


# --- panneaux gauche / droit, onglets ----------------------------------------------------------------------------------
def test_panels_can_be_hidden_and_restored_and_are_persisted(qtbot, ctx, dwin):
    dwin.act_left.trigger()
    dwin.act_right.trigger()
    assert dwin.left_panel.isHidden() and dwin.right.isHidden()
    assert not dwin.act_left.isChecked() and not dwin.act_right.isChecked()
    assert ctx.settings.get(KEY_PANELS) == {"left": False, "right": False, "tab": "properties"}
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    w2.show()
    assert w2.left_panel.isHidden() and w2.right.isHidden() and not w2.act_left.isChecked()
    w2.act_left.trigger()                                     # réaffichage
    w2.set_right_shown(True)
    assert not w2.left_panel.isHidden() and not w2.right.isHidden()
    assert ctx.settings.get(KEY_PANELS)["left"] is True and ctx.settings.get(KEY_PANELS)["right"] is True
    # le résumé de la machine est rappelé dans la barre d'état tant que le bloc Machine n'est pas visible
    w2.left_panel.set_shown("machine", False)
    assert w2.key_status.isVisibleTo(w2) and w2.key_status.text().replace("\u00a0", " ").replace("\u202f", " ").startswith("Machine : ")
    w2.left_panel.set_shown("machine", True)
    assert not w2.key_status.isVisibleTo(w2)


def test_right_panel_tabs_badge_and_persistence(qtbot, ctx, dwin):
    r = dwin.right
    assert [t.id for t in r.tabs] == ["properties", "favorites", "key", "activity"]
    assert [t.title for t in r.tabs] == ["Détails", "Favoris", "Clé USB", "Activité"]
    assert r.tabs[0].widget is dwin.properties and r.tabs[1].widget is dwin.favorites
    assert r.tabs[3].widget is dwin.activity and not r.is_tab_visible("key") and r.current_id == "properties"
    seen = []
    r.tab_changed.connect(seen.append)
    r.show_tab("favorites")
    assert r.current_id == "favorites" and r.stack.currentWidget() is dwin.favorites and seen == ["favorites"]
    r.show_tab("inconnu")                                     # ignoré
    assert r.current_id == "favorites"
    assert ctx.settings.get(KEY_PANELS)["tab"] == "favorites"
    dwin.act_right.trigger()
    assert dwin.right.isHidden()
    dwin.show_tab("activity")                                 # raccourci d'onglet : réaffiche aussi le panneau
    assert not dwin.right.isHidden() and r.current_id == "activity" and dwin.act_right.isChecked()
    assert [a.shortcut().toString() for a in dwin.tab_actions] == ["Ctrl+Alt+1", "Ctrl+Alt+2", "Ctrl+Alt+3", "Ctrl+Alt+4"]
    dwin.tab_actions[1].trigger()
    assert r.current_id == "favorites"
    assert ctx.settings.get(KEY_PANELS) == {"left": True, "right": True, "tab": "favorites"}
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    assert w2.right.current_id == "favorites"
    r.set_badge("activity", 2)
    assert r.strip.badges == {3: 2}
    r.set_badge("activity", 0)
    assert r.strip.badges == {3: 0}


def test_tab_strip_keyboard_navigation_wraps(qtbot, dwin):
    r = dwin.right
    r.strip.setFocus()
    qtbot.keyClick(r.strip, Qt.Key.Key_Right)
    assert r.current_id == "favorites"
    for _ in range(2):                                        # « Clé USB » masquée sans clé : sautée
        qtbot.keyClick(r.strip, Qt.Key.Key_Right)
    assert r.current_id == "properties"                       # retour au début
    qtbot.keyClick(r.strip, Qt.Key.Key_Left)
    assert r.current_id == "activity"


def test_properties_is_no_longer_collapsible(dwin):
    p = dwin.properties
    assert not hasattr(p, "set_expanded") and not hasattr(p, "toggle_btn")
    assert p.isVisibleTo(dwin) and dwin.right.stack.currentWidget() is p
    assert dwin.right.maximumWidth() == 420 and dwin.right.minimumWidth() == 240


def test_queue_badge_counts_pending_sends(qtbot, ctx, dwin):
    ctx.queue.jobs.append(__import__("ui.send_queue", fromlist=["Job"]).Job("x"))
    ctx.queue.changed.emit()
    assert dwin.right.strip.badges.get(3) == 1
    ctx.queue.jobs.clear()
    ctx.queue.changed.emit()
    assert dwin.right.strip.badges.get(3) == 0


# --- FitImage et aperçu ---------------------------------------------------------------------------------------------------
IMAGES = [(100, 100), (400, 50), (50, 400), (3000, 40), (30, 900), (1, 1), (1, 5000), (4000, 3000), (640, 480)]
FRAMES = [(160, 120), (640, 560), (900, 300), (300, 900), (40, 40), (17, 5), (1200, 800), (360, 320)]


@pytest.mark.parametrize("iw,ih", IMAGES)
def test_fit_image_target_is_always_inside_the_frame(qtbot, iw, ih):
    fit = FitImage()
    qtbot.addWidget(fit)
    img = QImage(iw, ih, QImage.Format.Format_RGB32)
    img.fill(0x336699)
    fit.set_image(img)
    assert fit.pixmap() is not None and (fit.pixmap().width(), fit.pixmap().height()) == (iw, ih)
    for fw, fh in FRAMES:
        fit.resize(fw, fh)
        frame = QRectF(0, 0, fit.width(), fit.height())
        t = fit.target()
        assert not t.isEmpty()
        assert frame.adjusted(-0.001, -0.001, 0.001, 0.001).contains(t), (iw, ih, fw, fh, t)
        assert t.width() / t.height() == pytest.approx(iw / ih, rel=1e-6)          # proportions conservées
        assert t.center().x() == pytest.approx(fit.width() / 2) and t.center().y() == pytest.approx(fit.height() / 2)
        fit.grab()                                                                # le dessin ne lève rien


def test_fit_image_without_image_and_loading_text(qtbot):
    fit = FitImage()
    qtbot.addWidget(fit)
    assert fit.pixmap() is None and fit.target().isEmpty()
    fit.set_image(None, "Aperçu indisponible pour ce motif.")
    fit.resize(300, 200)
    assert not fit.grab().isNull()
    assert fit.minimumSizeHint().width() < 200 and fit.minimumSizeHint().height() < 150    # n'impose pas sa taille


def test_preview_dialog_image_stays_contained_when_resized(qtbot, dwin):
    dwin.open_preview(dwin.grid.motifs.rows[0].id)
    dlg = dwin.preview_dialog
    qtbot.waitUntil(ok(lambda: dlg.image.pixmap() is not None and not dlg.image.pixmap().isNull()), timeout=8000)
    screen = dlg.screen().availableGeometry()
    assert dlg.maximumWidth() <= screen.width() and dlg.maximumHeight() <= screen.height()
    for w, h in ((900, 820), (361, 321), (400, 1200), (1200, 340), (5000, 5000)):
        dlg.resize(w, h)
        qtbot.wait(30)
        frame = QRectF(0, 0, dlg.image.width(), dlg.image.height())
        assert frame.adjusted(-0.001, -0.001, 0.001, 0.001).contains(dlg.image.target()), (w, h)
        assert dlg.width() <= screen.width() and dlg.height() <= screen.height(), (w, h)
    dlg.close()


def test_preview_arrows_go_to_neighbours_and_space_closes(qtbot, dwin):
    rows = dwin.grid.motifs.rows
    dwin.open_preview(rows[1].id)
    dlg = dwin.preview_dialog
    assert dlg.isVisible() and dlg.motif.id == rows[1].id and dlg.windowTitle() == rows[1].title
    qtbot.keyClick(dlg, Qt.Key.Key_Right)
    assert dlg.motif.id == rows[2].id and dwin.state.selection == [rows[2].id]     # la sélection suit
    qtbot.keyClick(dlg, Qt.Key.Key_Down)
    assert dlg.motif.id == rows[3].id
    qtbot.keyClick(dlg, Qt.Key.Key_Left)
    qtbot.keyClick(dlg, Qt.Key.Key_Up)
    assert dlg.motif.id == rows[1].id
    qtbot.keyClick(dlg, Qt.Key.Key_Left)
    assert dlg.motif.id == rows[0].id
    qtbot.keyClick(dlg, Qt.Key.Key_Left)                                           # au début : reste là
    assert dlg.motif.id == rows[0].id and dlg.isVisible()
    assert dlg.step(-1) is False and dlg.step(1) is True and dlg.motif.id == rows[1].id
    qtbot.waitUntil(ok(lambda: dlg.image.pixmap() is not None), timeout=8000)
    qtbot.keyClick(dlg, Qt.Key.Key_Space)
    assert not dlg.isVisible()


def test_preview_dialog_reuses_one_window_and_follows_the_send_state(qtbot, dwin):
    rows = dwin.grid.motifs.rows
    dwin.open_preview(rows[0].id)
    dlg = dwin.preview_dialog
    dwin.open_preview(rows[4].id)
    assert dwin.preview_dialog is dlg and dlg.motif.id == rows[4].id
    assert not dlg.send_btn.isEnabled() and dlg.send_btn.toolTip()                   # machine non reliée : raison
    assert dlg.reveal_btn.text() == "Voir la source" and dlg.send_btn.text() in ("Envoyer vers ma machine", "Convertir puis envoyer")
    dlg.close()


# --- zoom continu ---------------------------------------------------------------------------------------------------------
def wheel(widget, dy, mods=Qt.KeyboardModifier.NoModifier, pixel=0):
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    ev = QWheelEvent(pos, widget.mapToGlobal(pos), QPoint(0, pixel), QPoint(0, dy), Qt.MouseButton.NoButton,
                     mods, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)
    return ev


def test_command_wheel_zooms_and_plain_wheel_scrolls(qtbot, ctx, dwin):
    s = dwin.state
    z0 = s.zoom
    assert z0 == st.ZOOM_DEFAULT
    ev = wheel(dwin.grid.viewport(), 120, Qt.KeyboardModifier.ControlModifier)       # Cmd sur macOS = Contrôle pour Qt
    assert ev.isAccepted() and s.zoom == round(z0 * st.ZOOM_STEP) > z0
    wheel(dwin.grid.viewport(), -240, Qt.KeyboardModifier.ControlModifier)           # deux crans en arrière
    assert s.zoom == round(round(z0 * st.ZOOM_STEP) * st.ZOOM_STEP ** -2)
    z = s.zoom
    wheel(dwin.grid.viewport(), 120)                                                 # sans Cmd : défilement, pas de zoom
    assert s.zoom == z
    wheel(dwin.grid.viewport(), 0, Qt.KeyboardModifier.ControlModifier, pixel=60)    # trackpad : un cran
    assert s.zoom == round(z * st.ZOOM_STEP)
    for _ in range(40):
        wheel(dwin.grid.viewport(), 120, Qt.KeyboardModifier.ControlModifier)
    assert s.zoom == st.ZOOM_MAX == 360
    for _ in range(60):
        wheel(dwin.grid.viewport(), -120, Qt.KeyboardModifier.ControlModifier)
    assert s.zoom == st.ZOOM_MIN == 96
    s.flush_zoom()
    assert ctx.settings.get("grid_zoom") == 96


def test_zoom_changes_tile_size_and_relayouts_the_grid(qtbot, dwin):
    g = dwin.grid
    sizes = []
    dwin.state.zoom_changed.connect(sizes.append)
    before = g.sizeHintForRow(0)
    dwin.state.set_zoom(300)
    qtbot.wait(50)
    assert sizes == [300] and dwin.state.tile_size == 300 and g.delegate.tile() == 300
    assert g.sizeHintForRow(0) > before and g.delegate.cell_w >= 300 + 2 * 7
    dwin.state.set_zoom(300)
    assert sizes == [300]                                                            # même valeur : aucun signal


class FakeSettings:
    def __init__(self, v=None) -> None:
        self.v = {} if v is None else {"grid_zoom": v}
        self.writes = []

    def get(self, key, default=None):
        return self.v.get(key, default)

    def set(self, key, value):
        self.v[key] = value
        self.writes.append((key, value))


class FakeCtx:
    def __init__(self, v=None) -> None:
        self.settings = FakeSettings(v)


@pytest.mark.parametrize("saved,expected", [
    (None, 160), (0, 96), (1, 128), (2, 160), (3, 200), (4, 256), (5, 320),     # anciens réglages 0 à 5
    (96, 96), (160, 160), (333, 333), (360, 360),                                # pixels
    (6, 96), (95, 96), (361, 360), (9999, 360), (-1, 96),                        # hors plage : borné
    ("grand", 160), (True, 160), (3.7, 160), ([], 160)])                         # valeur invalide : défaut
def test_saved_zoom_is_converted_or_clamped(saved, expected):
    assert st.LEGACY_ZOOM == (96, 128, 160, 200, 256, 320)
    s = CatalogueState(FakeCtx(saved))
    assert s.zoom == expected and s.tile_size == expected


def test_zoom_api_clamps_rounds_and_persists_only_on_flush(qtbot):
    ctx = FakeCtx()
    s = CatalogueState(ctx)
    got = []
    s.zoom_changed.connect(got.append)
    s.set_zoom(200.4)
    assert s.zoom == 200 and got == [200]
    s.set_zoom(10)
    assert s.zoom == st.ZOOM_MIN
    s.set_zoom(10_000)
    assert s.zoom == st.ZOOM_MAX
    assert ctx.settings.writes == []                                   # rien n'est écrit pendant le geste
    s.set_zoom(160)
    s.zoom_by(1)
    assert s.zoom == round(160 * st.ZOOM_STEP) and s.zoom > 160
    s.zoom_by(-1)
    assert abs(s.zoom - 160) <= 1
    s.zoom_by(0)
    z = s.zoom
    s.zoom_by(2.5)
    assert s.zoom > z
    s.flush_zoom()
    assert ctx.settings.writes == [("grid_zoom", s.zoom)]
    qtbot.wait(300)                                                    # la minuterie différée a été arrêtée
    assert ctx.settings.writes == [("grid_zoom", s.zoom)]


def test_zoom_is_written_after_the_gesture_ends(qtbot):
    ctx = FakeCtx()
    s = CatalogueState(ctx)
    for px in (170, 190, 230, 250):
        s.set_zoom(px)
    assert ctx.settings.writes == []
    qtbot.waitUntil(ok(lambda: ctx.settings.writes == [("grid_zoom", 250)]), timeout=2000)     # une seule écriture


# --- « Voir la source » ---------------------------------------------------------------------------------------------------------
@pytest.fixture
def popen(monkeypatch):
    calls = []

    class FakePopen:
        def __init__(self, args, *a, **k):
            calls.append(list(args))

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    return calls


pytestmark_darwin = pytest.mark.skipif(sys.platform != "darwin", reason="open -R : macOS seulement")


@pytestmark_darwin
def test_view_source_menu_action_runs_open_dash_R(qtbot, dwin, popen):
    m = next(m for m in dwin.grid.motifs.rows if m.title == "poire 103x78")
    dwin.state.set_selection([m.id])
    qtbot.waitUntil(ok(lambda: dwin.act_reveal.isEnabled()), timeout=3000)
    menu = dwin.build_grid_menu()
    act = next(a for a in menu.actions() if a.text() == "Voir la source")
    assert act.isEnabled()
    act.trigger()
    assert len(popen) == 1 and popen[0][:2] == ["open", "-R"]
    assert popen[0][2].endswith("Fruits/poire 103x78.exp")                 # le fichier du chef (EXP) de la carte


@pytestmark_darwin
def test_view_source_buttons_and_variants_use_their_own_file(qtbot, dwin, popen):
    m = next(m for m in dwin.grid.motifs.rows if m.title == "poire 103x78")
    dwin.state.set_selection([m.id])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp._pid == m.id and len(pp.variants.rows) == 3), timeout=3000)
    pp.finder_btn.click()
    assert popen[-1][:2] == ["open", "-R"] and popen[-1][2].endswith("poire 103x78.exp")
    row = next(r for r in pp.variants.rows if r.motif.format == "pes")
    row.toggle.setChecked(True)
    btn = next(b for b in row.findChildren(QToolButton) if b.text() == "Voir la source")
    btn.click()
    assert popen[-1][2].endswith("poire 103x78.pes") and len(popen) == 2
    dwin.act_reveal.trigger()                                                 # raccourci ⇧⌘O
    assert len(popen) == 3 and popen[-1][2].endswith(".exp")
    assert dwin.act_reveal.shortcut().toString() == "Ctrl+Shift+O"


@pytestmark_darwin
def test_view_source_with_a_missing_file_says_so_and_runs_nothing(qtbot, dwin, popen, tmp_path):
    m = next(m for m in dwin.grid.motifs.rows if m.title == "poire 103x78")
    path = next(p.abs_path for p in dwin.state.motifs.get(m.id).paths)
    import os
    os.rename(path, path + ".parti")
    try:
        assert dwin.reveal_motif(m.id) is False
        assert popen == [] and dwin.toast.isVisible()
    finally:
        os.rename(path + ".parti", path)


def test_view_source_is_disabled_without_a_single_selection(qtbot, dwin):
    dwin.state.set_selection([])
    qtbot.waitUntil(ok(lambda: not dwin.act_reveal.isEnabled()), timeout=3000)
    ids = [m.id for m in dwin.grid.motifs.rows[:2]]
    dwin.state.set_selection(ids)
    qtbot.waitUntil(ok(lambda: len(dwin.state.selection) == 2), timeout=3000)
    assert not dwin.act_reveal.isEnabled()
    assert not any(a.text() == "Voir la source" and a.isEnabled() for a in dwin.build_grid_menu().actions())


# --- écran de démarrage ---------------------------------------------------------------------------------------------------------
def snap(folders=(), patterns=0, missing=(), **kw):
    return startup.Snapshot(tuple(folders), patterns=patterns, missing=tuple(missing), **kw)


def test_should_show_only_when_something_is_wrong_or_hide_is_off(ctx, tmp_path):
    good = startup.run_checks(snap([str(tmp_path)], patterns=3))
    assert startup.all_ok(good) and [c.id for c in good] == ["deps", "folders", "catalog", "link"]
    assert ctx.settings.get(startup.KEY_HIDE_IF_OK) is None                       # défaut : masqué si tout va bien
    assert startup.should_show(ctx.settings, good) is False
    ctx.settings.set(startup.KEY_HIDE_IF_OK, False)
    assert startup.should_show(ctx.settings, good) is True                         # l'utilisateur veut le voir
    ctx.settings.set(startup.KEY_HIDE_IF_OK, True)
    no_folder = startup.run_checks(snap([], patterns=0))
    assert not startup.all_ok(no_folder) and startup.should_show(ctx.settings, no_folder) is True
    gone = startup.run_checks(snap([str(tmp_path / "disparu")]))
    assert not startup.all_ok(gone) and startup.should_show(ctx.settings, gone) is True
    assert "disparu" in next(c for c in gone if c.id == "folders").detail
    miss = startup.run_checks(snap([str(tmp_path)], missing=["PySide6"]))
    assert not startup.all_ok(miss) and "PySide6" in next(c for c in miss if c.id == "deps").detail
    assert startup.should_show(ctx.settings, miss) is True


def test_non_blocking_items_never_trigger_the_startup_screen(ctx, tmp_path):
    for s in (snap([str(tmp_path)], patterns=0), snap([str(tmp_path)], simulated=True, link_configured=True),
              snap([str(tmp_path)], link_kind="offline", link_label="Hors ligne", link_configured=True)):
        checks = startup.run_checks(s)
        assert startup.all_ok(checks) and startup.should_show(ctx.settings, checks) is False
    cat = next(c for c in startup.run_checks(snap([str(tmp_path)], patterns=0)) if c.id == "catalog")
    assert cat.kind == "info" and cat.detail == "À indexer"
    assert next(c for c in startup.run_checks(snap([str(tmp_path)], patterns=1)) if c.id == "catalog").detail == "1 motif"
    assert next(c for c in startup.run_checks(snap([str(tmp_path)], patterns=7)) if c.id == "catalog").detail == "7 motifs"


def test_link_check_levels():
    assert startup.link_check(snap(simulated=True)).detail == "Mode simulation actif"
    assert startup.link_check(snap()).detail == "Non configuré" and startup.link_check(snap()).kind == "info"
    ready = startup.link_check(snap(link_configured=True, link_kind="ready", link_label="Connectée · 58 Mo libres"))
    assert ready.kind == "ok" and ready.detail == "Connectée · 58 Mo libres"
    busy = startup.link_check(snap(link_configured=True, link_kind="busy", link_label="Transfert en cours"))
    assert busy.kind == "ok"
    off = startup.link_check(snap(link_configured=True, link_kind="offline", link_label="Hors ligne"))
    assert off.kind == "info" and off.ok and not off.blocking


def test_snapshot_reads_cards_links_and_folders(ctx, dwin):
    s = startup.snapshot(ctx)
    assert s.patterns == 32 and len(s.folders) == 1 and s.link_kind == "none" and not s.simulated
    assert s.missing == tuple(deps.missing())
    ctx.link.set_fake(True)
    assert startup.snapshot(ctx).simulated is True                                    # simulation vue sans attendre le sondage


def test_startup_dialog_appears_for_a_blocking_problem_and_follows_the_link(qtbot, ctx):
    got = []
    startup.start(ctx, None, on_dialog=got.append)                                    # aucun dossier : bloquant
    qtbot.waitUntil(ok(lambda: got), timeout=5000)
    dlg = got[0]
    qtbot.addWidget(dlg)
    assert dlg.isVisible() and dlg.title.text() == "Quelques points à vérifier"
    assert set(dlg.rows) == {"deps", "folders", "catalog", "link"}
    assert "Aucun dossier actif" in dlg.rows["folders"][1].text()
    assert "Non configuré" in dlg.rows["link"][1].text()
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: "simulation" in dlg.rows["link"][1].text()), timeout=8000)
    assert dlg.title.text() == "Quelques points à vérifier"                           # le titre reste celui du lancement
    assert dlg.hide_switch.isChecked()
    dlg.hide_switch.setChecked(False)
    assert ctx.settings.get(startup.KEY_HIDE_IF_OK) is False
    dlg.accept()


def test_startup_is_silent_when_everything_is_fine(qtbot, ctx, corpus):
    ctx.folders.add(corpus)
    got = []
    startup.start(ctx, None, on_dialog=got.append)
    qtbot.wait(500)
    assert got == []
    ctx.settings.set(startup.KEY_HIDE_IF_OK, False)
    startup.start(ctx, None, on_dialog=got.append)
    qtbot.waitUntil(ok(lambda: got), timeout=5000)
    assert got[0].title.text() == "Broderie Catalogue est prêt"
    qtbot.addWidget(got[0])
    got[0].accept()


def test_startup_menu_entry_opens_the_screen_and_its_button_opens_folder_settings(qtbot, ctx, dwin):
    dwin.show_startup(force=True)
    dlg = dwin.startup_dialog
    assert dlg is not None and dlg.isVisible()
    dlg.settings_btn.click()
    assert not dlg.isVisible() and dwin.settings_dialog is not None
    assert dwin.settings_dialog.current == "libraries"               # ancien onglet « Dossiers » -> Bibliothèques
    assert dwin.settings_dialog.sections.currentItem().text() == "Bibliothèques"
    assert dwin.act_startup.text() == "État de l'application…"
    assert dwin.act_startup in next(a.menu() for a in dwin.menuBar().actions() if a.text() == "Aide").actions()


def test_opening_settings_does_not_reapply_or_rewrite_the_theme(qtbot, ctx, dwin):
    """DEFAUT CONNU (ui/widgets/general_settings.py `_sync_theme` -> `r.setChecked(True)` -> `toggled` ->
    `ThemeController.set_mode`) : construire l'onglet Général relance tout le thème (refresh forcé, QSS global
    réappliqué, signal `changed`) et écrit `theme_mode`, sans aucune action de l'utilisateur."""
    assert ctx.settings.get("theme_mode") is None
    changed = []
    dwin.theme.changed.connect(changed.append)
    dwin.open_settings("general")
    qtbot.wait(50)
    assert changed == [] and ctx.settings.get("theme_mode") is None


def test_tag_click_switches_to_filtered_grid(dwin):
    from ui.main_window import KEY_VIEW, PAGE_LIST, PAGE_SPOOLS, VIEW_FOLDERS, VIEW_LIST
    from ui.state import SCOPE_ALL, SCOPE_SPOOLS
    tp = dwin.tags_panel
    tag = tp.create("Cliquable")
    tp.select_tag(tag.id)
    item = tp.tree.find(tag.id)

    dwin.act_view_folders.trigger()                                  # vue Dossiers -> clic sur le tag -> Grille
    assert dwin.center.currentIndex() != PAGE_LIST
    tp.tree.itemClicked.emit(item, 0)
    assert dwin.center.currentIndex() == PAGE_LIST and dwin.act_view_list.isChecked()
    assert dwin._ctx.settings.get(KEY_VIEW) == VIEW_LIST and dwin.state.tag_filter == tag.id

    dwin.state.set_scope(SCOPE_SPOOLS)                               # page Couleurs (efface le filtre) -> clic -> grille + filtre
    assert dwin.center.currentIndex() == PAGE_SPOOLS and dwin.state.tag_filter == "all"
    tp.select_tag(tag.id)
    tp.tree.itemClicked.emit(item, 0)
    assert dwin.state.scope == SCOPE_ALL and dwin.center.currentIndex() == PAGE_LIST
    assert dwin.state.tag_filter == tag.id and tp.tree.currentItem() is item


def test_left_edges_are_aligned(qtbot, dwin):
    from ui import style as ui_style
    dwin.resize(1200, 800)
    dwin.show()
    qtbot.wait(200)
    at = lambda w, dx=0: w.mapTo(dwin, QPoint(0, 0)).x() + dx          # noqa: E731
    sec = dwin.left_panel.sections["collections"]
    sidebar_x = at(sec.header, 4)                                      # padding QSS de l'en-tête
    bar_x = at(dwin.filter_bar.left_btn)
    tab_x = dwin.nuancier.tab.mapTo(dwin, QPoint(0, 0)).x() + dwin.nuancier._tab_icon.x()
    assert abs(tab_x - bar_x) <= 1
    assert sidebar_x == ui_style.SIDEBAR_TEXT_X


def test_sidebar_separators_between_blocks_only(qtbot, dwin):
    dwin.show()
    qtbot.wait(100)
    secs = [s for s in dwin.left_panel.sections.values() if not s.isHidden()]
    assert not secs[0]._sep.isVisible() and all(s._sep.isVisible() for s in secs[1:])
    assert all(s._sep.height() == 1 for s in secs[1:])
    dwin.left_panel.set_shown(secs[0].sid, False)                      # le nouveau premier perd son filet
    nxt = next(s for s in dwin.left_panel.sections.values() if not s.isHidden())
    assert not nxt._sep.isVisible()


# --- registre des raccourcis (core/shortcuts.py) ------------------------------------------------------------------
class _Sett:
    def __init__(self):
        self.d = {}

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        if v is None:
            self.d.pop(k, None)
        else:
            self.d[k] = v


def test_shortcuts_defaults_match_main_window_actions(dwin):
    from core.shortcuts import Shortcuts, normalize
    reg = Shortcuts(_Sett())
    by_id = {d.id: d for d in reg.actions()}
    checks = {"find": dwin.act_find, "reindex": dwin.act_reindex, "send": dwin.act_send, "validate": dwin.act_validate,
              "fav": dwin.act_fav, "view_folders": dwin.act_view_folders, "view_list": dwin.act_view_list,
              "left": dwin.act_left, "right": dwin.act_right, "zoom_in": dwin.act_zoom_in, "quit": dwin.act_quit,
              "settings": dwin.act_settings, "reindex_all": dwin.act_reindex_all, "parent": dwin.act_parent,
              "preview": dwin.act_preview}
    for key, act in checks.items():
        assert set(reg.sequences(key)) == {normalize(s.toString()) for s in act.shortcuts()}, key
    assert [normalize(s.toString()) for s in dwin.tab_actions[0].shortcuts()] == [by_id["tab_1"].default]
    assert len({d.id for d in reg.actions()}) == len(reg.actions())


def test_shortcuts_customize_conflicts_reset_persist():
    from core.shortcuts import Shortcuts, normalize
    st = _Sett()
    reg = Shortcuts(st)
    seen = []
    reg.add_listener(lambda: seen.append(1))
    assert normalize("shift+cmd+F") == "Ctrl+Shift+F" and normalize("Enter") == "Enter"
    assert [d.id for d in reg.conflicts("Ctrl+F")] == ["find"]
    assert [d.id for d in reg.conflicts("ctrl+enter")] == ["send"]                 # Enter ≡ Return
    assert reg.conflicts("Ctrl+F", exclude_id="find") == [] and reg.conflicts("Ctrl+[", "main") == []
    assert [d.id for d in reg.set("fav", "Ctrl+F")] == ["find"] and st.d == {}      # refusé, rien écrit
    assert reg.set("fav", "Ctrl+Alt+Y") == [] and st.d == {"shortcuts": {"fav": "Ctrl+Alt+Y"}}
    assert reg.get("fav").current == "Ctrl+Alt+Y" and reg.get("fav").customized and reg.sequences("fav") == ["Ctrl+Alt+Y"]
    assert reg.conflicts("Ctrl+D") == []                                           # l'ancien défaut est libre
    reg.set("find", "Ctrl+Alt+Y", force=True)                                      # libère « fav »
    assert reg.get("fav").current == "" and reg.sequences("fav") == [] and reg.get("find").current == "Ctrl+Alt+Y"
    assert Shortcuts(st).get("find").current == "Ctrl+Alt+Y"                       # persisté
    reg.set("find", "Ctrl+F")                                                      # retour au défaut = pas d'écart
    assert "find" not in st.d["shortcuts"]
    reg.reset("fav")
    assert reg.get("fav").current == "Ctrl+D"
    reg.set("quit", "")
    reg.reset()
    assert "shortcuts" not in st.d and all(not d.customized for d in reg.actions()) and seen
    assert reg.sequences("send") == ["Ctrl+Return", "Ctrl+Enter"]
    with pytest.raises(ValueError):
        reg.set("nope", "Ctrl+X")
    assert [d.id for d in reg.conflicts("Ctrl+]", "preview")] == ["preview_rotate_right"]


def test_key_setup_button_fits_left_panel_at_default_and_min_width(qtbot, dwin):
    from ui.main_window import LEFT_W
    dwin.resize(1280, 800)
    dwin.show()
    btn = dwin.key_setup_btn
    qtbot.waitUntil(btn.isVisible, timeout=3000)
    for w in (LEFT_W[1], LEFT_W[0]):
        dwin.split.setSizes([w, 1280 - w - 300, 300])
        qtbot.wait(50)
        par = btn.parentWidget()
        assert btn.isVisible() and par.rect().contains(btn.geometry())
        m = btn.contentsMargins()
        assert btn.fontMetrics().horizontalAdvance(btn.text()) <= btn.width() - m.left() - m.right(), w


def test_atelier_rail_holds_left_panel_button_in_place(qtbot, dwin):
    from ui.main_window import PAGE_ATELIER
    dwin.resize(1200, 800)
    dwin.show()
    qtbot.wait(100)
    fb = dwin.filter_bar
    pos = fb.left_btn.mapTo(dwin, QPoint(0, 0))
    dwin.center.setCurrentIndex(PAGE_ATELIER)
    qtbot.wait(100)
    assert dwin.atelier_rail.isVisible() and not fb.left_btn.isVisible()
    assert dwin.rail_left_btn.mapTo(dwin, QPoint(0, 0)) == pos          # le bouton de repli ne bouge pas
    assert dwin.atelier.toolbar.parent() is dwin.atelier_rail
    cx = lambda w: w.mapTo(dwin, QPoint(w.width() // 2, 0)).x()          # noqa: E731
    assert {cx(b) for b in dwin.atelier.toolbar.group_buttons.values() if b.isVisible()} == {cx(dwin.rail_left_btn)}
    assert cx(dwin.atelier.toolbar.fit_btn) == cx(dwin.rail_left_btn)
    assert dwin.atelier.toolbar.geometry().right() < dwin.atelier_rail.width() - 1      # liseret droit non recouvert
    first = next(b for b in dwin.atelier.toolbar.group_buttons.values() if b.isVisible())
    assert first.mapTo(dwin, QPoint(0, 0)).y() == dwin.atelier.top_ruler.mapTo(dwin, QPoint(0, 0)).y()   # au niveau de la zone de travail
    shown = not dwin.left_panel.isHidden()
    dwin.rail_left_btn.click()
    assert dwin.left_panel.isHidden() == shown
    dwin.center.setCurrentIndex(0)
    assert not dwin.atelier_rail.isVisible() and fb.left_btn.isVisible()
