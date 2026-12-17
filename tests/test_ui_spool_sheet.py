"""Vue « Couleurs » : barre d'actions, ajout rapide par code, fiche bobine (Propriétés), auto-sélection, état vide,
onglet Activité masqué."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QToolButton

from core import nuancier, spools
from core.repos.spool_map import SpoolUsage
from ui.main_window import MainWindow
from ui.state import SCOPE_ALL
from ui.widgets import spool_sheet as ss
from ui.widgets.properties import PAGE_NONE, PAGE_ONE, PAGE_SPOOL
from ui.widgets.spool_manager import SpoolManager

DMC_WHITE = 0xFCFCFC


@pytest.fixture(autouse=True)
def brands(data_dir):
    nuancier.install_default()


@pytest.fixture
def win(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    return w


def add(**kw):
    kw.setdefault("rgb", "#112233")
    return spools.get_store().add(**kw)


def m(text: str) -> str:
    return text.replace(" ", " ")


def type_code(qtbot, sm, code):
    sm.quick_code.setFocus()
    qtbot.keyClicks(sm.quick_code, code)
    qtbot.keyClick(sm.quick_code, Qt.Key.Key_Return)


# --- barre ---------------------------------------------------------------------------------------------------
def test_bar_single_row_icons_and_no_merge(win, qtbot):
    add(brand="Madeira", ref="2400")
    win.show_spools()
    sm = win.spool_manager
    qtbot.wait(200)
    assert not hasattr(sm, "merge_btn")
    names = ("brand_box", "sort_box", "texture_btn", "add_btn", "import_btn", "export_btn")
    pos = {n: getattr(sm, n).mapTo(win, QPoint(0, 0)) for n in names}
    xs = [pos[n].x() for n in names]
    fb = win.filter_bar                                    # outils dans l'en-tête : [filtres] [recherche] [actions]
    sx = fb.texte.mapTo(win, QPoint(0, 0)).x()
    assert xs == sorted(xs) and len(set(xs)) == 6 and xs[2] < sx < xs[3]
    assert fb.texte.width() >= 140 and sm.title.mapTo(win, QPoint(0, 0)).y() > pos["add_btn"].y()
    assert sm.quick.mapTo(win, QPoint(0, 0)).y() < sm.list.mapTo(win, QPoint(0, 0)).y()
    assert abs(sm.quick.y() + sm.quick.height() // 2 - sm.title.y() - sm.title.height() // 2) <= 6   # même ligne que le titre
    assert sm.quick.x() > sm.title.x() + sm.title.width()
    assert max(abs(p.y() + getattr(sm, n).height() // 2 - pos["add_btn"].y() - sm.add_btn.height() // 2)
               for n, p in pos.items()) <= 3                                   # une seule ligne
    for btn, tip in ((sm.import_btn, "Importer des bobines (.INF, JSON)…"), (sm.export_btn, "Exporter mes bobines…")):
        assert isinstance(btn, QToolButton) and btn.text() == "" and not btn.icon().isNull()
        assert btn.toolTip() == tip and btn.accessibleName() == tip and btn.menu() is not None


# --- find_color ----------------------------------------------------------------------------------------------
def test_find_color():
    assert nuancier.find_color("Madeira", "2400")["name"] == "Black"
    assert nuancier.find_color("madeira", " 0101 ")["code"] == "0101"
    assert nuancier.find_color("Madeira", "101")["code"] == "0101"          # zéros de tête tolérés
    assert nuancier.find_color("Madeira", "9") is None and nuancier.find_color("Inconnue", "2400") is None
    assert nuancier.find_color("Madeira", "") is None
    assert nuancier.find_color("Rainbow Gallery Rainbow Linen", "r401") ["code"] == "R401"


# --- ajout rapide --------------------------------------------------------------------------------------------
def test_quick_add_success_keeps_focus(win, qtbot):
    win.show_spools()
    sm = win.spool_manager
    assert sm.quick_brand.currentData() == "Madeira"
    type_code(qtbot, sm, "2400")
    (sp,) = spools.get_store().list()
    assert (sp.brand, sp.ref, sp.name, sp.qty) == ("Madeira", "2400", "Black", 1)
    assert sm.selected_ids() == [sp.id] and sm.quick_code.text() == "" and sm.quick_code.hasFocus()
    assert win.properties.stack.currentIndex() == PAGE_SPOOL and win.properties.spool_sheet.name_lbl.text() == "Black"


def test_quick_add_duplicate_and_unknown(win, qtbot):
    win.show_spools()
    sm = win.spool_manager
    type_code(qtbot, sm, "2400")
    type_code(qtbot, sm, "2400")
    (sp,) = spools.get_store().list()
    assert sp.qty == 1 and sm.quick_msg.text() == "Déjà dans vos bobines" and sm.selected_ids() == [sp.id]
    type_code(qtbot, sm, "zzz")
    assert sm.quick_msg.text() == "Code inconnu" and sm.quick_code.text() == "zzz"
    assert len(spools.get_store()) == 1
    qtbot.keyClick(sm.quick_code, Qt.Key.Key_A)
    assert sm.quick_msg.text() == "" and not sm.quick_msg.isVisible()


def test_quick_add_is_one_compact_control_right_of_the_title(win, qtbot):
    add(brand="Madeira", ref="2400")
    win.show_spools()
    sm = win.spool_manager
    q = sm.quick
    assert sm.quick_brand.parent() is q.frame and sm.quick_code.parent() is q.frame and sm.quick_plus.parent() is q.frame
    xs = [w.mapTo(q.frame, QPoint(0, 0)).x() for w in (sm.quick_brand, sm.quick_code, sm.quick_plus)]
    assert xs == sorted(xs)                                                  # dropdown à gauche, + à droite
    cy = lambda w: w.mapTo(sm, QPoint(0, 0)).y() + w.height() // 2            # noqa: E731
    assert abs(cy(q) - cy(sm.title)) <= 6 and q.x() > sm.title.x() + sm.title.width()   # à droite du titre, même ligne
    assert not hasattr(sm, "count") and q.width() < 260
    w0 = sm.quick_brand.width()                                              # largeur = libellé de la marque courante
    assert w0 < sm.quick_brand.fontMetrics().horizontalAdvance("Madeira") + 60
    sm.quick_brand.setCurrentIndex(sm.quick_brand.findData("DMC"))
    assert sm.quick_brand.width() != w0 or sm.quick_brand.currentText() == "Madeira"


def test_quick_add_plus_button_and_feedback(win, qtbot):
    win.show_spools()
    sm = win.spool_manager
    assert not sm.quick_plus.isEnabled()
    qtbot.keyClicks(sm.quick_code, "2400")
    assert sm.quick_plus.isEnabled()
    sm.quick_plus.click()
    (sp,) = spools.get_store().list()
    assert sp.ref == "2400" and sm.quick_code.text() == "" and not sm.quick_plus.isEnabled()
    assert sm.quick.frame.property("state") == "ok"
    qtbot.keyClicks(sm.quick_code, "zzz")
    sm.quick_plus.click()
    assert sm.quick.frame.property("state") == "error" and len(spools.get_store()) == 1


def test_quick_add_unknown_shakes_when_animations_on(win, qtbot):
    from ui import anim
    anim.set_enabled(True)
    try:
        win.show_spools()
        sm = win.spool_manager
        qtbot.keyClicks(sm.quick_code, "zzz")
        qtbot.keyClick(sm.quick_code, Qt.Key.Key_Return)
        lay = sm.quick.layout()
        qtbot.waitUntil(lambda: lay.contentsMargins().left() != lay.contentsMargins().right(), timeout=1000)
        qtbot.waitUntil(lambda: lay.contentsMargins().left() == lay.contentsMargins().right(), timeout=1500)
    finally:
        anim.set_enabled(None)


def test_title_counts_collection_live_and_no_count_line(win):
    win.show_spools()
    sm = win.spool_manager
    assert sm.title.text() == "Bobines (0)"
    assert sm.add_btn.isHidden() and not sm.empty_add.isHidden()         # un seul « Ajouter une bobine… » à l'état vide
    add(brand="Madeira", ref="2400")
    add(brand="DMC", ref="310")
    sm._changed()
    assert not sm.add_btn.isHidden()
    assert sm.title.text() == "Bobines (2)"
    sm.brand_box.setCurrentIndex(sm.brand_box.findData("DMC"))
    assert sm.title.text() == "Bobines (2)"                              # total de la collection, pas du filtre
    spools.get_store().delete(spools.get_store().list()[0].id)
    sm._changed()
    assert sm.title.text() == "Bobines (1)"


def test_view_toggle_squares_rects_persists_and_keeps_behaviour(win, ctx, qtbot):
    from ui.widgets.spool_manager import KEY_VIEW, SQUARE, CARD, VIEW_RECTS, VIEW_SQUARES
    a = add(brand="Madeira", ref="2400", name="Black", favorite=True)
    add(brand="Madeira", ref="1100", name="Noir")
    win.show_spools()
    sm = win.spool_manager
    assert sm.view_mode() == VIEW_RECTS and sm.view_btns[VIEW_RECTS].isChecked()
    texts = [sm.list.item(i).data(Qt.ItemDataRole.AccessibleTextRole) for i in range(2)]
    sm.view_btns[VIEW_SQUARES].click()
    assert sm.view_mode() == VIEW_SQUARES and ctx.settings.get(KEY_VIEW) == VIEW_SQUARES
    assert sm.list.gridSize() == SQUARE and sm.list.item(0).sizeHint() == SQUARE
    assert [sm.list.item(i).data(Qt.ItemDataRole.AccessibleTextRole) for i in range(2)] == texts
    sm.select_spool(a.id)
    assert sm.selected_ids() == [a.id] and sm.build_menu().actions()
    for tex in (True, False):
        sm.texture_btn.setChecked(tex)
        assert not sm.grab().isNull()
    sm.list.setFocus()
    sm.delete_spools = lambda ids: setattr(sm, "_deleted", ids)
    qtbot.keyClick(sm.list, Qt.Key.Key_Delete)
    assert sm._deleted == [a.id]
    sm2 = SpoolManager(ctx)                                                  # choix mémorisé
    qtbot.addWidget(sm2)
    assert sm2.view_mode() == VIEW_SQUARES
    sm2.view_btns[VIEW_RECTS].click()
    assert sm2.list.gridSize() == CARD


def test_quick_brand_default_and_setting(ctx, qtbot):
    sm = SpoolManager(ctx)
    qtbot.addWidget(sm)
    assert sm.quick_brand.currentData() == "Madeira"
    ctx.settings.set(nuancier.KEY_DEFAULT_BRAND, "DMC")
    sm2 = SpoolManager(ctx)
    qtbot.addWidget(sm2)
    assert sm2.quick_brand.currentData() == "DMC"
    from core.settings import GLOBAL_KEYS
    assert nuancier.KEY_DEFAULT_BRAND in GLOBAL_KEYS


def test_general_settings_default_brand_combo(ctx, qtbot):
    from ui.widgets.general_settings import GeneralSettings
    g = GeneralSettings(ctx)
    qtbot.addWidget(g)
    assert g.default_brand_box.currentData() == "Madeira"
    g.default_brand_box.setCurrentIndex(g.default_brand_box.findData("DMC"))
    assert ctx.settings.get(nuancier.KEY_DEFAULT_BRAND) == "DMC"


# --- fiche ---------------------------------------------------------------------------------------------------
def test_sheet_fields_and_equivalents(win):
    sp = add(brand="Madeira", ref="2400", name="Black", rgb=DMC_WHITE)
    win.show_spools()
    sh = win.properties.spool_sheet
    assert sh.name_lbl.text() == "Black" and sh.meta_lbl.text() == "Madeira · Réf. 2400"
    assert sh.hex_lbl.text() == sp.hex and not sh.copy_btn.icon().isNull()
    assert "BLANC" in sh.dmc_lbl.text()
    assert sh.spool_box.isVisibleTo(sh) and sh.spool_vals["Fibre"].text() == "Coton"
    assert sh.others_btn.isVisibleTo(sh) and not sh.others_box.isVisibleTo(sh)
    sh.others_btn.click()
    assert sh.others_box.isVisibleTo(sh) and sh.others_lay.count() >= 1


def test_sheet_manual_spool_shows_only_what_exists(win):
    add(brand="", ref="", name="Maison", rgb="#abcdef")
    win.show_spools()
    sh = win.properties.spool_sheet
    assert sh.name_lbl.text() == "Maison" and sh.meta_lbl.isHidden() and not sh.spool_box.isVisibleTo(sh)
    assert ss.length_hint() in sh.remaining_lbl.text() and sh.left_spin.isHidden() and sh.new_btn.isHidden()


def test_sheet_stock_editing(win):
    sp = add(brand="Madeira", ref="2400")
    win.show_spools()
    sh, store = win.properties.spool_sheet, spools.get_store()
    sh.length_spin.setValue(100)
    sh.qty_spin.setValue(3)
    assert (store.get(sp.id).qty, store.get(sp.id).length_m) == (3, 100.0)
    assert m(sh.remaining_lbl.text()) == "300 m restants · 3 bobines"
    sh.left_spin.setValue(40)                                  # bobine entamée : 40 m restants -> 60 m consommés
    assert store.get(sp.id).used_m == 60.0 and m(sh.remaining_lbl.text()) == "240 m restants · 3 bobines"
    assert sh.progress.value() == 400
    sh.new_btn.click()
    got = store.get(sp.id)
    assert got.used_m == 0 and got.qty == 3 and m(sh.remaining_lbl.text()) == "300 m restants · 3 bobines"
    sh.length_spin.setValue(1234)
    sh.qty_spin.setValue(1)
    assert m(sh.remaining_lbl.text()) == "1 234 m restants · 1 bobine"


def test_sheet_remove(win, monkeypatch):
    add(brand="Madeira", ref="2400")
    add(brand="Madeira", ref="0101")
    win.show_spools()
    sh, sm = win.properties.spool_sheet, win.spool_manager
    assert sh.remove_btn.property("role") == "danger"
    monkeypatch.setattr(ss, "spool_usage", lambda ids, db: ({i: SpoolUsage(2, 1) for i in ids}, []))
    monkeypatch.setattr(ss.dialogs, "confirm", lambda *a, **k: False)
    shown = sm.selected_ids()[0]
    assert sh.remove() is False and len(spools.get_store()) == 2
    monkeypatch.setattr(ss.dialogs, "confirm", lambda *a, **k: True)
    assert sh.remove() is True
    left = spools.get_store().list()
    assert len(left) == 1 and left[0].id != shown
    assert sm.selected_ids() == [left[0].id] and len(sm._shown_ids) == 1       # carte retirée, suivante sélectionnée


# --- sélection -----------------------------------------------------------------------------------------------
def test_autoselect_first_added(win):
    first = add(brand="Madeira", ref="2400", name="Black")
    second = add(brand="Madeira", ref="0101")
    spools.get_store().update(second.id, favorite=True)           # la favorite passe en tête de grille
    win.show_spools()
    sm = win.spool_manager
    assert sm._shown_ids[0] == second.id and sm.selected_ids() == [first.id]
    assert win.properties.spool_sheet.name_lbl.text() == "Black"
    sm.list.clearSelection()                                       # sélection vide : première ajoutée de nouveau
    sm.refresh()
    assert sm.selected_ids() == [first.id]


def test_all_motifs_never_shows_a_spool_sheet(dwin):
    """Couleurs -> grille : Propriétés du motif (ou invite), jamais la fiche d'une bobine ; et inversement."""
    add(brand="Madeira", ref="2400")
    add(brand="Madeira", ref="0101")
    dwin.spool_manager._changed()
    p = dwin.properties
    assert dwin.state.scope == SCOPE_ALL and not dwin.state.selection
    assert p.stack.currentIndex() == PAGE_NONE
    dwin.show_spools()
    assert p.stack.currentIndex() == PAGE_SPOOL and p.spool_sheet._id is not None
    assert not dwin.right.is_tab_visible("favorites") and not dwin.right.is_tab_visible("activity")
    dwin.state.set_scope(SCOPE_ALL)                                   # Couleurs -> « Tous les motifs » sans sélection
    assert p.stack.currentIndex() == PAGE_NONE and dwin.right.is_tab_visible("favorites")
    dwin.state.set_selection([dwin.grid.motifs.rows[0].id])
    assert p.stack.currentIndex() == PAGE_ONE
    dwin.show_spools()
    assert p.stack.currentIndex() == PAGE_SPOOL
    dwin.state.set_scope(SCOPE_ALL)                                   # sélection conservée : fiche du motif
    assert p.stack.currentIndex() == PAGE_ONE
    dwin.state.set_selection([])
    assert p.stack.currentIndex() == PAGE_NONE


def test_classify_entries_leave_the_spool_sheet(dwin):
    from ui.state import TAG_NONE
    add(brand="Madeira", ref="2400")
    dwin.show_spools()
    assert dwin.properties.stack.currentIndex() == PAGE_SPOOL
    dwin.state.set_tag_filter(TAG_NONE)                               # « Sans tag » : panneau de classement
    assert dwin.right.overlay_on and dwin.state.scope == SCOPE_ALL
    dwin.state.set_tag_filter("all")
    assert not dwin.right.overlay_on and dwin.properties.stack.currentIndex() != PAGE_SPOOL


@pytest.mark.parametrize("brand,ref", [("Madeira", "2400"), ("DMC", "100")])
def test_sheet_fits_minimum_right_width_without_overflow(win, brand, ref):
    """Fiche bobine à la largeur minimale du panneau droit : aucun défilement horizontal, champs et bouton entiers."""
    from ui.main_window import RIGHT_W
    add(brand=brand, ref=ref)
    win.resize(1280, 800)
    win.show_spools()
    win.split.setSizes([200, 1280 - 200 - RIGHT_W[0], RIGHT_W[0]])
    sh, sc = win.properties.spool_sheet, win.properties.scroll
    sh.length_spin.setValue(1000.0)
    QApplication.processEvents()
    assert win.right.width() == RIGHT_W[0] and sh.isVisible()
    assert sc.horizontalScrollBar().maximum() == 0
    vp = sc.viewport().rect()
    for w in (sh.qty_spin, sh.length_spin, sh.left_spin, sh.remove_btn, sh.new_btn, sh.name_lbl):
        r = w.mapTo(sc.viewport(), w.rect().topLeft())
        assert r.x() >= 0 and r.x() + w.width() <= vp.width(), w.objectName() or type(w).__name__
    assert sh.qty_spin.width() >= sh.qty_spin.minimumSizeHint().width()
    assert sh.remove_btn.width() >= sh.remove_btn.sizeHint().width()


def test_toast_sits_above_the_drawer_tab(win):
    win.show_spools()
    QApplication.processEvents()
    win.toast.say("Ajouté")
    tab, t = win.nuancier.tab, win.toast
    assert tab.isVisible()
    tab_top = tab.mapTo(win, tab.rect().topLeft()).y()
    toast_bottom = t.mapTo(win, t.rect().topLeft()).y() + t.height()
    assert toast_bottom <= tab_top - 8
    assert abs(t.geometry().center().x() - win.center.width() // 2) <= 1          # toujours centré
    win.state.set_scope(SCOPE_ALL)                                                   # tirette absente : position basse
    win.toast.say("Ajouté")
    assert t.y() + t.height() == win.center.height() - 18


def test_all_motifs_without_spools_keeps_hint(win):
    assert win.properties.stack.currentIndex() == PAGE_NONE


def test_empty_collection_state(win):
    win.show_spools()
    sh, sm = win.properties.spool_sheet, win.spool_manager
    assert win.properties.stack.currentIndex() == PAGE_SPOOL
    assert sh.empty_lbl.isVisibleTo(sh) and sh.empty_lbl.text() == ss.empty_text() and not sh.body.isVisibleTo(sh)
    assert sm.stack.currentWidget() is sm.empty


# --- onglet Activité -----------------------------------------------------------------------------------------
def test_activity_tab_hidden_in_colors(win):
    r = win.right
    win.show_tab("activity")
    assert r.current_id == "activity"
    win.show_spools()
    assert not r.is_tab_visible("activity") and r.current_id == "properties" and 3 in r.strip.hidden
    win.show_tab("activity")                                     # raccourci / mise en file : ignoré en « Couleurs »
    assert r.current_id == "properties"
    win.tab_actions[3].trigger()
    assert r.current_id == "properties"
    r.strip.setFocus()
    for _ in range(3):                                           # navigation clavier : jamais sur l'onglet caché
        r.strip.chosen.emit((r.strip.current() + 1) % 3)
        assert r.current_id != "activity"
    win.state.set_scope(SCOPE_ALL)
    assert r.is_tab_visible("activity")
    win.show_tab("activity")
    assert r.current_id == "activity"


def test_tab_strip_keyboard_skips_hidden(win, qtbot):
    r = win.right
    r.set_tab_visible("activity", False)
    r.strip.setFocus()
    for _ in range(2):
        qtbot.keyClick(r.strip, Qt.Key.Key_Right)
    assert r.current_id == "properties"                          # Favoris -> Propriétés (Clé USB et Activité sautées)


def test_sidebar_couleurs_counter_follows_collection(win, qtbot):
    from ui.state import SCOPE_ALL
    add(brand="Madeira", ref="2400")
    add(brand="DMC", ref="310")
    win.state.set_scope(SCOPE_ALL)
    win.show_spools()                                    # collection modifiée sans signal : rattrapée à l'arrivée sur la page
    qtbot.waitUntil(lambda: win.library.spools_item.text(1) == "2", timeout=3000)
    assert win.spool_manager.title.text() == "Bobines (2)"
    win.spool_manager.quick_code.setText("1001")
    win.spool_manager.quick_add()                        # ajout via le contrôle rapide : compteur mis à jour en direct
    qtbot.waitUntil(lambda: win.library.spools_item.text(1) == "3", timeout=3000)


def test_quick_add_geometry_is_stable_on_hover_focus_and_error(win, qtbot):
    from PySide6.QtGui import QEnterEvent
    win.show_spools()
    sm = win.spool_manager
    q = sm.quick

    def geo():
        return (q.frame.geometry(), sm.quick_code.geometry(), sm.quick_brand.geometry(), sm.quick_plus.geometry())
    qtbot.wait(30)
    rest = geo()
    QApplication.sendEvent(sm.quick_code, QEnterEvent(sm.quick_code.rect().center(), sm.quick_code.rect().center(),
                                                      sm.quick_code.rect().center()))
    sm.quick_code.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
    sm.quick_code.style().unpolish(sm.quick_code)
    sm.quick_code.style().polish(sm.quick_code)
    assert geo() == rest
    sm.quick_code.setFocus()
    qtbot.wait(20)
    assert geo() == rest
    q.flash("error")
    assert geo() == rest
    # le QSS n'a aucun décalage au survol : même padding pour tous les états du champ
    from ui.theme.apply import build_qss
    from ui.theme.tokens import JOUR
    qss = build_qss(JOUR)
    assert "QFrame#QuickAdd QLineEdit:hover" in qss and "padding: 0 2px" in qss
    assert "QFrame#QuickAdd QLineEdit:hover {" not in qss                    # pas de règle de survol à part


def test_quick_add_field_white_in_day_and_plus_is_a_real_button(win, qtbot):
    from ui.theme.apply import build_qss
    from ui.theme.tokens import JOUR, NUIT
    for t in (JOUR, NUIT):                                  # champ d'ajout rapide : fond de champ du thème
        assert f"QFrame#QuickAdd {{ background: {t.input_bg}; border: 1px solid" in build_qss(t)
    win.show_spools()
    sm = win.spool_manager
    p = sm.quick_plus
    assert not p.isEnabled() and p.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert p.focusPolicy() & Qt.FocusPolicy.TabFocus
    qtbot.keyClicks(sm.quick_code, "24")
    assert p.isEnabled() and not p.icon().isNull()
    assert not p.icon().pixmap(14, 14, mode=p.icon().Mode.Disabled).isNull()


def test_quick_add_success_turns_plus_into_animated_check_then_back(win, qtbot):
    from ui import anim
    import ui.widgets.quick_add as qa
    win.show_spools()
    sm = win.spool_manager
    p = sm.quick_plus
    qa.CHECK_HOLD_MS = 120
    try:
        qtbot.keyClicks(sm.quick_code, "2400")
        qtbot.keyClick(sm.quick_code, Qt.Key.Key_Return)                     # animations coupées : ✓ statique
        assert p.property("done") == "true" and p._p == 1.0
        qtbot.waitUntil(lambda: p.property("done") == "false" and p._p == 0.0, timeout=1500)
        assert not p.icon().isNull()
        anim.set_enabled(True)                                               # animations réelles : tracé progressif
        qtbot.keyClicks(sm.quick_code, "1001")
        qtbot.keyClick(sm.quick_code, Qt.Key.Key_Return)
        qtbot.waitUntil(lambda: 0.0 < p._p < 1.0 or p._p == 1.0, timeout=1000)
        qtbot.waitUntil(lambda: p.property("done") == "false", timeout=2500)
    finally:
        anim.set_enabled(None)
        qa.CHECK_HOLD_MS = 800
    qtbot.keyClicks(sm.quick_code, "zzz")
    qtbot.keyClick(sm.quick_code, Qt.Key.Key_Return)
    assert p.property("done") != "true" and sm.quick_msg.text() == "Code inconnu"


def test_squares_names_wrap_two_lines_and_size_slider(win, ctx, qtbot):
    from PySide6.QtGui import QFontMetrics
    from ui.widgets.spool_manager import (KEY_SQ, SQ_DEFAULT, SQ_MAX, SQ_MIN, VIEW_RECTS, VIEW_SQUARES, square_cell,
                                          wrap_lines)
    from core.settings import GLOBAL_KEYS
    assert KEY_SQ in GLOBAL_KEYS
    fm = win.fontMetrics()
    assert wrap_lines("Orange", fm, 200) == ["Orange"]
    two = wrap_lines("Antique Blue Very Dark", fm, fm.horizontalAdvance("Antique Blue") + 4)
    assert two == ["Antique Blue", "Very Dark"]
    three = wrap_lines("Antique Blue Very Dark Greyish Tone", fm, fm.horizontalAdvance("Antique Blue") + 4)
    assert len(three) == 2 and three[1].endswith("…")
    add(brand="Madeira", ref="2400", name="Antique Blue Very Dark")
    win.resize(1500, 800)                      # l'en-tête partage sa ligne avec la recherche : à 1280 le curseur est retiré
    win.show_spools()
    sm = win.spool_manager
    assert not sm.size_ctl.isVisibleTo(win)                                   # visible en vue Carrés seulement
    sm.view_btns[VIEW_SQUARES].click()
    assert sm.size_ctl.isVisibleTo(win) and sm.size_slider.value() == SQ_DEFAULT
    assert sm.list.gridSize() == square_cell(SQ_DEFAULT) and "Antique Blue Very Dark" in sm.list.item(0).toolTip()
    sm.size_in.click()
    v = sm.size_slider.value()
    assert v > SQ_DEFAULT and sm.list.gridSize() == square_cell(v) and ctx.settings.get(KEY_SQ) == v
    sm.size_slider.setValue(SQ_MIN)
    assert not sm.size_out.isEnabled()
    sm.size_slider.setValue(SQ_MAX)
    assert not sm.size_in.isEnabled() and not sm.grab().isNull()
    sm2 = SpoolManager(ctx)
    qtbot.addWidget(sm2)
    assert sm2.size_slider.value() == SQ_MAX                                 # mémorisée
    sm.view_btns[VIEW_RECTS].click()
    assert not sm.size_ctl.isVisibleTo(win)


def test_view_selector_sits_right_after_export(win):
    from ui.widgets.spool_manager import VIEW_RECTS, VIEW_SQUARES
    add(brand="Madeira", ref="2400")
    win.resize(1500, 800)                      # assez large pour garder le curseur de taille (niveau < 3)
    win.show_spools()
    sm = win.spool_manager
    sm.view_btns[VIEW_RECTS].click()
    x = lambda w: w.mapTo(win, QPoint(0, 0)).x()                     # noqa: E731
    assert x(sm.export_btn) < x(sm.view_btns[VIEW_SQUARES]) < x(sm.view_btns[VIEW_RECTS])
    assert sm.view_group.parentWidget() is sm.header_right and not sm.size_ctl.isVisibleTo(win)
    sm.view_btns[VIEW_SQUARES].click()
    assert sm.size_ctl.isVisibleTo(win) and x(sm.size_ctl) > x(sm.view_btns[VIEW_RECTS])   # curseur près du sélecteur
    for w in (sm.view_seg, sm.size_ctl):
        assert w.mapTo(win, QPoint(w.width(), 0)).x() <= win.width()                         # rien de rogné
    win.resize(820, 700)
    QApplication.processEvents()
    for w in (sm.view_seg, sm.size_ctl, sm.export_btn):
        assert w.mapTo(win, QPoint(w.width(), 0)).x() <= win.width()


def test_spools_header_never_squeezes_the_side_panels(win, qtbot):
    """L'en-tête de la page Bobines se compacte lui-même : les panneaux latéraux gardent leur largeur."""
    add(brand="Madeira", ref="2400")
    add(brand="DMC", ref="310")
    for size in ((1280, 800), (820, 700)):
        win.resize(*size)
        win.state.set_scope("all")
        qtbot.wait(300)
        base = (win.left_panel.width(), win.right.width())
        win.show_spools()
        qtbot.wait(300)
        fb, sm = win.filter_bar, win.spool_manager
        assert (win.left_panel.width(), win.right.width()) == base, size
        assert fb.minimumSizeHint().width() <= 400, size                     # jamais plus que la page motifs à 820 px
        assert fb.texte.width() >= 100
        row = [w for w in (fb.left_btn, fb._page_left, fb.texte, fb._page_right, fb.right_btn) if w.isVisible()]
        xs = [(w.mapTo(fb, QPoint(0, 0)).x(), w.mapTo(fb, QPoint(w.width(), 0)).x()) for w in row]
        assert all(a[1] <= b[0] for a, b in zip(xs, xs[1:])) and xs[-1][1] <= fb.width(), (size, xs)
        for w in (sm.brand_box, sm.sort_box, sm.add_btn):                   # rien de chevauché dans les emplacements
            assert w.mapTo(fb, QPoint(w.width(), 0)).x() <= fb._page_right.mapTo(fb, QPoint(fb._page_right.width(), 0)).x()
    assert sm.more_btn.isVisible() and not sm.import_btn.isVisible()        # 820 px : actions regroupées dans « … »
    assert {a.text() for a in sm.more_menu.actions() if a.text()} >= {"Texture", "Vue carrés"}
