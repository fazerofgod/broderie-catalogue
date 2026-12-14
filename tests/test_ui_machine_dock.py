"""Bloc Machine : docké en bas de la sidebar, épinglable en overlay, cible de glisser-déposer de motifs."""
import json

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from ui import dialogs
from ui.main_window import KEY_PINNED, MainWindow
from ui.widgets import motif_drag
from ui.widgets.send_dialog import SendDialog

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")        # constructeurs QDrag*Event(QPoint) de PySide
CP = Qt.DropAction.CopyAction


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    calls = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: calls.append(("notify", a[1:])))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: calls.append(("confirm", a[1:])) or True)
    return calls


@pytest.fixture
def sim(qtbot, dwin, ctx):
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    return dwin


@pytest.fixture
def drag_log(monkeypatch):
    """Aucune boucle de glissement système : on note les QDrag lancés."""
    log = []
    monkeypatch.setattr(motif_drag, "_exec", lambda drag: log.append(drag) or Qt.DropAction.IgnoreAction)
    return log


def exp_ids(w, n=2):
    return [m.id for m in w.grid.motifs.rows if m.unit_has_exp][:n]


def no_exp_ids(w, n=1):
    return [m.id for m in w.grid.motifs.rows if not m.unit_has_exp][:n]


def mime_of(ids) -> QMimeData:
    return motif_drag.encode(ids)


def enter(card, mime):
    ev = QDragEnterEvent(card.rect().center(), CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    card.dragEnterEvent(ev)
    return ev


def move(card, mime):
    ev = QDragMoveEvent(card.rect().center(), CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    ev.ignore()
    card.dragMoveEvent(ev)
    return ev


def drop(card, mime):
    ev = QDropEvent(QPointF(card.rect().center()), CP, mime, Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    ev.ignore()
    card.dropEvent(ev)
    return ev


def cell_center(grid, row):
    return grid.visualRect(grid.motifs.index(row)).center()


def mouse(grid, kind, pos, buttons=Qt.MouseButton.LeftButton):
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    ev = QMouseEvent(kind, QPointF(pos), QPointF(grid.viewport().mapToGlobal(pos)), button, buttons,
                     Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(grid.viewport(), ev)


# --- ordre et ancrage -----------------------------------------------------------------------------------
def test_machine_is_last_section_docked_at_bottom(dwin):
    sb = dwin.left_panel
    assert list(sb.sections) == ["library", "folders", "tags", "collections", "machine"]
    sec = sb.sections["machine"]
    assert sb._lay.indexOf(sec) == sb._lay.count() - 1
    assert sec.geometry().bottom() > sb.height() - 14                      # collé en bas du panneau
    assert sec.y() > sb.sections["tags"].y()
    assert dwin.machine_card.parent() is not None and not dwin.machine_pinned
    assert sec.sid == "machine" and dwin.pin_btn.parent() is sec and not dwin.pin_btn.isChecked()


def test_machine_collapse_and_hide_still_work_docked(dwin, ctx):
    sb = dwin.left_panel
    sb.set_open("machine", False)
    assert not sb.sections["machine"].is_open
    sb.set_shown("machine", False)
    assert not sb.is_shown("machine") and ctx.settings.get("sidebar_blocks")["machine"]["shown"] is False
    sb.set_shown("machine", True)
    assert sb.is_shown("machine")


# --- épinglage en overlay -------------------------------------------------------------------------------
def test_pin_moves_block_to_floating_overlay_over_content(qtbot, dwin, ctx):
    ov, sb = dwin.machine_overlay, dwin.left_panel
    assert not ov.isVisible()
    dwin.pin_btn.click()
    assert dwin.machine_pinned and dwin.pin_btn.isChecked() and ctx.settings.get(KEY_PINNED) is True
    sec = sb.sections["machine"]
    assert ov.isVisible() and ov.parent() is dwin.center and sec.parent() is ov.panel
    assert sb._lay.indexOf(sec) == -1 and sb.is_detached("machine")
    assert not ov.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    # coin bas gauche de la zone centrale, au-dessus de la grille, sous la barre de filtres
    r = ov.geometry()
    assert 0 <= r.left() < 30 and r.bottom() <= dwin.center.height()
    assert dwin.center.height() - r.bottom() < 30
    top_in_host = dwin.center.mapTo(dwin.center_host, r.topLeft()).y()
    assert top_in_host >= dwin.filter_bar.geometry().bottom()
    assert ov.panel.graphicsEffect() is not None                               # ombre portée
    assert dwin.pin_btn.toolTip().startswith("Désépingler")


def test_overlay_follows_window_and_splitter_resize(qtbot, dwin):
    dwin.set_machine_pinned(True)
    ov = dwin.machine_overlay

    def anchored():
        return ov.y() + ov.height() == dwin.center.height() - 2 and ov.x() == 2

    qtbot.waitUntil(ok(anchored))
    h0 = dwin.center.height()
    dwin.resize(1280, 640)
    qtbot.waitUntil(ok(lambda: dwin.center.height() < h0 and anchored()))
    w0 = dwin.center.width()
    dwin.split.setSizes([320, 1280 - 320 - 300, 300])                          # séparateur déplacé
    qtbot.waitUntil(ok(lambda: dwin.center.width() != w0 and anchored()))
    sec = dwin.left_panel.sections["machine"]
    h = ov.height()
    sec.set_open(False, animate=False)                                          # replié : la carte rétrécit, reste ancrée
    qtbot.waitUntil(ok(lambda: ov.height() < h and anchored()))


def test_pin_persists_across_windows_and_unpin_returns_to_sidebar(qtbot, dwin, ctx):
    dwin.pin_btn.click()
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    w2.resize(1100, 700)
    w2.show()
    assert w2.machine_pinned and w2.pin_btn.isChecked() and w2.machine_overlay.isVisible()
    assert w2.left_panel._lay.indexOf(w2.left_panel.sections["machine"]) == -1
    w2.close()
    dwin.pin_btn.click()                                                       # désépingler
    sb = dwin.left_panel
    sec = sb.sections["machine"]
    assert not dwin.machine_pinned and ctx.settings.get(KEY_PINNED) is False
    assert not dwin.machine_overlay.isVisible() and sec.parent() is sb
    assert sb._lay.indexOf(sec) == sb._lay.count() - 1 and sec.isVisible()
    assert not sb.is_detached("machine") and dwin.pin_btn.toolTip().startswith("Épingler")


def test_pinned_flag_is_a_global_setting():
    from core.settings import GLOBAL_KEYS
    assert KEY_PINNED == "machine_pinned" and KEY_PINNED in GLOBAL_KEYS


def test_overlay_follows_hide_and_show_of_block(dwin):
    dwin.set_machine_pinned(True)
    sb, ov = dwin.left_panel, dwin.machine_overlay
    sb.set_shown("machine", False)
    assert not ov.isVisible() and not sb.is_shown("machine")
    sb.set_shown("machine", True)
    assert ov.isVisible() and sb.is_shown("machine")


def test_overlay_keeps_card_functions(qtbot, dwin, ctx):
    dwin.set_machine_pinned(True)
    card = dwin.machine_card
    asked = []
    card.configure_requested.connect(lambda: asked.append(1))
    qtbot.mouseClick(card, Qt.MouseButton.LeftButton)
    assert asked == [1]
    sec = dwin.left_panel.sections["machine"]
    labels = [a.text() for a in sec.build_menu().actions() if a.text()]
    assert "Configurer le lien…" in labels and "Passer en mode simulation" in labels
    assert "Masquer ce bloc" in labels and "Replier" in labels
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: "simulation" in card.accessibleName().lower()), timeout=3000)
    assert card.state_label.text() == ctx.link.state.short and card.isVisible()
    assert sec.more.isVisible() and sec.header.isVisible() and dwin.pin_btn.isVisible()


# --- barre d'état ---------------------------------------------------------------------------------------
def test_sync_key_status_considers_overlay_visible(dwin):
    sb = dwin.left_panel
    sec = sb.sections["machine"]
    assert not dwin.key_status.isVisible()                                     # docké, ouvert : visible dans la sidebar
    sb.set_open("machine", False)
    assert dwin.key_status.isVisible()
    sb.set_open("machine", True)
    dwin.set_machine_pinned(True)
    assert not dwin.key_status.isVisible() and sec.is_open
    assert dwin.act_left.isChecked()
    dwin.act_left.trigger()                                                    # sidebar masquée : l'overlay reste
    assert sb.isHidden() and not dwin.key_status.isVisible()
    sb.set_shown("machine", False)
    assert dwin.key_status.isVisible()
    sb.set_shown("machine", True)
    assert not dwin.key_status.isVisible()
    sb.set_open("machine", False)
    assert dwin.key_status.isVisible()


# --- glisser depuis la grille ---------------------------------------------------------------------------
def test_grid_mime_contains_ids_in_row_order(dwin):
    g = dwin.grid
    idx = [g.motifs.index(3), g.motifs.index(1)]
    mime = g.mimeData(idx)
    assert mime.hasFormat(motif_drag.MIME) and mime.hasFormat("application/x-broderie-motifs")
    assert json.loads(bytes(mime.data(motif_drag.MIME))) == [g.motifs.rows[1].id, g.motifs.rows[3].id]
    assert motif_drag.decode(mime) == [g.motifs.rows[1].id, g.motifs.rows[3].id]
    assert g.dragDropMode().name == "DragOnly" and g.dragEnabled()
    assert g.motifs.flags(g.motifs.index(0)) & Qt.ItemFlag.ItemIsDragEnabled


def test_decode_rejects_foreign_or_corrupt_mime():
    m = QMimeData()
    m.setText("coucou")
    assert motif_drag.decode(m) == [] and motif_drag.decode(None) == []
    for raw in (b"not json", b'{"a": 1}', b'["x"]', b"[true]"):
        bad = QMimeData()
        bad.setData(motif_drag.MIME, raw)
        assert motif_drag.decode(bad) == []


def test_start_drag_builds_pixmap_with_counter(qtbot, dwin, drag_log):
    g = dwin.grid
    sel = g.selectionModel()
    sel.clearSelection()
    for r in (0, 1, 2):
        sel.select(g.motifs.index(r), sel.SelectionFlag.Select)
    g.startDrag(Qt.DropAction.CopyAction)
    assert len(drag_log) == 1
    d = drag_log[0]
    assert motif_drag.decode(d.mimeData()) == [g.motifs.rows[r].id for r in (0, 1, 2)]
    multi = d.pixmap()
    assert not multi.isNull()
    sel.clearSelection()
    sel.select(g.motifs.index(0), sel.SelectionFlag.Select)
    g.startDrag(Qt.DropAction.CopyAction)
    single = drag_log[1].pixmap()
    assert single.deviceIndependentSize().height() < multi.deviceIndependentSize().height()   # pile + pastille


def test_drag_starts_only_after_threshold_and_keeps_selection(qtbot, dwin, drag_log):
    g = dwin.grid
    g.setFocus()
    p = cell_center(g, 1)
    thr = QApplication.startDragDistance()
    mouse(g, QEvent.Type.MouseButtonPress, p)
    mouse(g, QEvent.Type.MouseMove, p + QPoint(max(thr // 2, 1) - 1, 0))
    assert drag_log == []                                                      # sous le seuil : pas de glissement
    assert dwin.state.selection == [g.motifs.rows[1].id]
    mouse(g, QEvent.Type.MouseMove, p + QPoint(thr + 6, thr + 6))
    assert len(drag_log) == 1
    assert motif_drag.decode(drag_log[0].mimeData()) == [g.motifs.rows[1].id]
    mouse(g, QEvent.Type.MouseButtonRelease, p + QPoint(thr + 6, thr + 6), Qt.MouseButton.NoButton)


def test_grid_click_heart_alert_and_double_click_unchanged(qtbot, dwin, drag_log):
    g = dwin.grid
    row = 1
    mid = g.motifs.rows[row].id
    cell = g.visualRect(g.motifs.index(row))
    # clic simple : sélection, aucun glissement
    qtbot.mouseClick(g.viewport(), Qt.MouseButton.LeftButton, pos=cell.center())
    assert dwin.state.selection == [mid] and drag_log == []
    # cœur : favori basculé, sélection inchangée
    favs = []
    g.favorite_requested.connect(favs.append)
    other = g.motifs.rows[2].id
    heart = g.delegate.heart_rect(g.visualRect(g.motifs.index(2))).center()
    qtbot.mouseClick(g.viewport(), Qt.MouseButton.LeftButton, pos=heart)
    assert favs == [other] and dwin.state.selection == [mid]
    # icône d'alerte : zone « alert » reconnue (bulle), pas de glissement ni de changement de sélection
    dwin._ctx.db.connection().execute("UPDATE pattern SET parse_warning='Lecture partielle' WHERE id=?", (g.motifs.rows[3].id,))
    dwin.state.reload()                                       # un vrai problème (le défaut d'EXP n'est plus une alerte)
    qtbot.waitUntil(lambda: any(m.alerts for m in g.motifs.rows), timeout=5000)
    alerting = next(r for r, m in enumerate(g.motifs.rows) if m.alerts)
    a_rect = g.delegate.alert_rect(g.visualRect(g.motifs.index(alerting)))
    assert g.hit_test(a_rect.center())[1] == "alert"
    mouse(g, QEvent.Type.MouseMove, a_rect.center(), Qt.MouseButton.NoButton)
    assert drag_log == []
    # double-clic -> aperçu
    got = []
    g.preview_requested.connect(got.append)
    g.doubleClicked.emit(g.motifs.index(3))
    assert got == [g.motifs.rows[3].id]
    # clic sur une tuile d'une multi-sélection la réduit à elle seule (relâchement sans glissement)
    sel = g.selectionModel()
    sel.clearSelection()
    for r in (0, 1):
        sel.select(g.motifs.index(r), sel.SelectionFlag.Select)
    qtbot.mouseClick(g.viewport(), Qt.MouseButton.LeftButton, pos=cell.center())
    assert dwin.state.selection == [mid] and drag_log == []


def test_heart_press_never_starts_a_drag(qtbot, dwin, drag_log):
    g = dwin.grid
    heart = g.delegate.heart_rect(g.visualRect(g.motifs.index(0))).center()
    thr = QApplication.startDragDistance()
    mouse(g, QEvent.Type.MouseButtonPress, heart)
    mouse(g, QEvent.Type.MouseMove, heart + QPoint(thr + 8, thr + 8))
    mouse(g, QEvent.Type.MouseButtonRelease, heart, Qt.MouseButton.NoButton)
    assert drag_log == []


# --- carte Machine : survol pendant un glissement -------------------------------------------------------
def test_card_highlights_when_send_possible_and_clears_on_leave(qtbot, sim):
    card = sim.machine_card
    mime = mime_of(exp_ids(sim, 1))
    assert card.acceptDrops()
    assert enter(card, mime).isAccepted()
    assert card.drop_state == "ok" and card.property("drop") == "ok"
    assert card.drop_label.text() == "Déposer pour envoyer à la BERNINA B 570 QE"
    assert card.right.currentIndex() == 1
    assert move(card, mime).isAccepted()
    card.dragLeaveEvent(None)
    assert card.drop_state == "" and card.right.currentIndex() == 0 and card.property("drop") in (None, "")


def test_card_shows_error_and_refuses_when_machine_not_linked(qtbot, dwin):
    card = dwin.machine_card
    mime = mime_of(exp_ids(dwin, 1))
    assert enter(card, mime).isAccepted()                                     # survol accepté pour afficher la raison
    assert card.drop_state == "error" and card.property("drop") == "error"
    assert card.drop_label.text().startswith("Envoi impossible : ")
    assert not move(card, mime).isAccepted()                                  # curseur « interdit »
    sel_before = list(dwin.state.selection)
    assert not drop(card, mime).isAccepted()
    assert dwin.state.selection == sel_before and dwin.send_dialog is None
    assert card.drop_state == ""


def test_card_accepts_motif_without_exp_and_asks_to_convert(qtbot, sim, monkeypatch):
    card = sim.machine_card
    ids = no_exp_ids(sim, 1)
    assert ids
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a[1:]) or False)
    assert enter(card, mime_of(ids)).isAccepted() and card.drop_state == "ok"
    assert drop(card, mime_of(ids)).isAccepted()
    qtbot.waitUntil(ok(lambda: asked), timeout=3000)             # confirmation refusée : ni conversion ni fenêtre
    assert "sauts" in asked[0][2] and sim.send_dialog is None and not sim.convert.running


def test_card_refuses_foreign_mime(qtbot, sim):
    card = sim.machine_card
    for mime in (QMimeData(), ):
        mime.setText("texte")
        assert not enter(card, mime).isAccepted()
        assert card.drop_state == ""
        assert not drop(card, mime).isAccepted()
    urls = QMimeData()
    urls.setUrls([])
    assert not enter(card, urls).isAccepted()
    bad = QMimeData()
    bad.setData(motif_drag.MIME, b"pas du json")
    assert not enter(card, bad).isAccepted() and sim.send_dialog is None


# --- flux du dépôt --------------------------------------------------------------------------------------
def close_dialog(qtbot, w):
    dlg = w.send_dialog
    assert isinstance(dlg, SendDialog)
    qtbot.waitUntil(ok(lambda: dlg._loaded), timeout=8000)
    dlg.reject()
    qtbot.waitUntil(ok(lambda: w.send_dialog is None), timeout=3000)


@pytest.mark.parametrize("pinned", [False, True])
def test_drop_in_simulation_selects_and_opens_validation_dialog(qtbot, sim, pinned, monkeypatch):
    quick = []
    monkeypatch.setattr(sim, "_quick_send", lambda motifs: quick.append(motifs) or True)   # ne doit PAS servir
    sim.set_machine_pinned(pinned)
    ids = exp_ids(sim, 2)
    pulses = []
    monkeypatch.setattr(sim.machine_card, "pulse", lambda: pulses.append(1))
    mime = mime_of(ids)
    enter(sim.machine_card, mime)
    assert drop(sim.machine_card, mime).isAccepted()
    assert sim.state.selection == ids and pulses == [1]
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    assert quick == []                                                         # la validation est montrée même en simulation
    assert sim._ctx.link.fake and sim.send_dialog.isVisible()
    close_dialog(qtbot, sim)
    assert sim.machine_card.drop_state == ""


def test_drop_in_real_mode_opens_dialog(qtbot, dwin, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    ids = exp_ids(dwin, 1)
    mime = mime_of(ids)
    enter(dwin.machine_card, mime)
    assert dwin.machine_card.drop_state == "ok"
    assert drop(dwin.machine_card, mime).isAccepted()
    assert dwin.state.selection == ids
    qtbot.waitUntil(ok(lambda: dwin.send_dialog is not None), timeout=3000)
    qtbot.waitUntil(ok(lambda: dwin.send_dialog._loaded), timeout=8000)
    assert not ctx.link.fake and dwin.send_dialog.badge.text() == "CLÉ PRÊTE"
    close_dialog(qtbot, dwin)


def test_drop_of_single_unit_uses_chosen_size(qtbot, sim, monkeypatch):
    """Une seule unité déposée : le dialogue reçoit la taille choisie/affichée (`chosen_size`), pas la représentante."""
    a, b = exp_ids(sim, 2)
    monkeypatch.setattr(sim, "chosen_size", lambda sel_id: b if sel_id == a else None)
    drop(sim.machine_card, mime_of([a]))
    assert sim.state.selection == [a] and sim._send_target(a) == b
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    wanted = {p.abs_path for p in sim.state.motifs.get(b).paths}
    plan = sim.send_dialog.plan
    assert len(plan) == 1 and plan[0].source.path in wanted
    close_dialog(qtbot, sim)


def test_drop_expands_collapsed_block(qtbot, sim):
    sb = sim.left_panel
    ids = exp_ids(sim, 1)
    sb.set_open("machine", False)
    sim._machine_dropped(ids)
    assert sb.sections["machine"].is_open and sim.state.selection == ids
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    close_dialog(qtbot, sim)


def test_drop_reveals_hidden_block_temporarily(qtbot, sim, ctx):
    sb = sim.left_panel
    sb.set_shown("machine", False)
    assert ctx.settings.get("sidebar_blocks")["machine"]["shown"] is False
    sim._machine_dropped(exp_ids(sim, 1))
    assert sb.is_shown("machine")
    assert ctx.settings.get("sidebar_blocks")["machine"]["shown"] is False     # affichage non mémorisé
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    close_dialog(qtbot, sim)
    assert not sb.is_shown("machine")                                          # recaché après le dialogue


def test_programmatic_drop_refused_when_send_impossible(qtbot, dwin):
    dwin._machine_dropped(exp_ids(dwin, 1))                                   # machine non reliée
    assert dwin.send_dialog is None and dwin.state.selection == []


def test_pulse_runs_and_ends_clean(qtbot, dwin):
    card = dwin.machine_card
    card.pulse()                                                               # offscreen : valeur finale immédiate
    assert card._pulse == 0.0
    card._pulse_step(0.5)
    assert card._pulse == pytest.approx(1.0)
    card._pulse_step(1.0)
    assert card._pulse == 0.0


# --- glisser depuis Favoris et vue Dossiers -------------------------------------------------------------
def test_drag_from_favorites(qtbot, dwin, drag_log):
    ids = exp_ids(dwin, 2)
    dwin.state.set_favorite(ids, True)
    fav = dwin.favorites
    qtbot.waitUntil(ok(lambda: len(fav.model.rows) == 2), timeout=5000)
    v = fav.view
    assert v.dragEnabled() and fav.model.flags(fav.model.index(0)) & Qt.ItemFlag.ItemIsDragEnabled
    mime = fav.mimeData([fav.model.index(1), fav.model.index(0)])
    assert motif_drag.decode(mime) == [fav.model.rows[0].id, fav.model.rows[1].id]
    v.selectionModel().select(fav.model.index(0), v.selectionModel().SelectionFlag.ClearAndSelect)
    v.startDrag(CP)
    assert len(drag_log) == 1 and motif_drag.decode(drag_log[0].mimeData()) == [fav.model.rows[0].id]
    # le clic sélectionne toujours, le double-clic ouvre toujours l'aperçu
    chosen, prev = [], []
    fav.chosen.connect(chosen.append)
    fav.preview_requested.connect(prev.append)
    v.clicked.emit(fav.model.index(1))
    v.doubleClicked.emit(fav.model.index(1))
    assert chosen == [fav.model.rows[1].id] and prev == [fav.model.rows[1].id]


def test_drag_from_folder_view_tiles_only(qtbot, dwin, drag_log):
    dwin.act_view_folders.trigger()
    fv = dwin.folder_view
    qtbot.waitUntil(ok(lambda: fv.location is not None), timeout=5000)
    root = fv.location
    folder = next(d for d in root.dirs if d.name == "Formes")
    fv.navigate_to(folder.tail() if folder.condensible else folder)
    qtbot.waitUntil(ok(lambda: any(e.kind == "pattern" for e in fv.entries())), timeout=3000)
    rows = [i for i, e in enumerate(fv.entries()) if e.kind == "pattern"]
    assert rows
    model = fv.model
    idx = [model.index(r) for r in rows]
    assert all(model.flags(i) & Qt.ItemFlag.ItemIsDragEnabled for i in idx)
    mime = fv.mimeData(idx)
    ids = motif_drag.decode(mime)
    assert len(ids) == len(rows)                                               # une carte par tuile motif
    sm0 = fv.list.selectionModel()
    sm0.select(idx[0], sm0.SelectionFlag.ClearAndSelect)
    assert ids[0] == fv.selected_card_ids()[0]                                 # ids de carte, comme la sélection globale
    # une tuile « dossier » n'est jamais glissable
    fv.navigate_to(root)
    qtbot.waitUntil(ok(lambda: any(e.kind == "dir" for e in fv.entries())), timeout=3000)
    drow = next(i for i, e in enumerate(fv.entries()) if e.kind == "dir")
    assert not model.flags(model.index(drow)) & Qt.ItemFlag.ItemIsDragEnabled
    assert motif_drag.decode(fv.mimeData([model.index(drow)])) == []
    sm = fv.list.selectionModel()
    sm.select(model.index(drow), sm.SelectionFlag.ClearAndSelect)
    fv.list.startDrag(CP)
    assert drag_log == []                                                      # seulement des dossiers : rien à glisser
    fv.navigate_to(folder.tail() if folder.condensible else folder)
    qtbot.waitUntil(ok(lambda: any(e.kind == "pattern" for e in fv.entries())), timeout=3000)
    sm.select(model.index(rows[0]), sm.SelectionFlag.ClearAndSelect)
    fv.list.startDrag(CP)
    assert len(drag_log) == 1 and motif_drag.decode(drag_log[0].mimeData()) == fv.selected_card_ids()


def test_drop_from_folder_view_ids_reach_send_flow(qtbot, sim):
    sim.act_view_folders.trigger()
    fv = sim.folder_view
    qtbot.waitUntil(ok(lambda: fv.location is not None), timeout=5000)
    ids = exp_ids(sim, 1)
    drop(sim.machine_card, mime_of(ids))
    assert sim.state.selection == ids
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    close_dialog(qtbot, sim)


# --- glissement vers « Relais Wi-Fi USB » et grisage de la barre latérale -------------------------------------
def _drop_on(widget, pos, mime):
    ev = QDropEvent(QPointF(pos), CP, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dropEvent(ev)
    return ev


def _key_row_pos(lib):
    return lib.visualItemRect(lib.keyfiles_item).center()


@pytest.fixture
def relay(qtbot, dwin, ctx, key):
    """Fenêtre avec clé reliée : l'entrée « Relais Wi-Fi USB » est visible."""
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    qtbot.waitUntil(ok(lambda: dwin.library.keyfiles_item.treeWidget() is dwin.library))
    return dwin


def test_drag_greys_sidebar_and_restores(qtbot, relay):
    sim = relay
    sb, lib = sim.left_panel, sim.library
    sb.set_open("machine", False)
    before = {it: it.flags() for it in (lib.topLevelItem(i) for i in range(lib.topLevelItemCount()))}
    motif_drag.notifier().started.emit()
    secs = sb.sections
    assert not secs["folders"].isEnabled() and not secs["tags"].isEnabled() and secs["collections"].isEnabled()
    assert secs["machine"].is_open
    on = [it for it in before if it.flags() & Qt.ItemFlag.ItemIsEnabled]
    assert on == [lib.keyfiles_item]
    motif_drag.notifier().ended.emit()
    assert secs["folders"].isEnabled() and secs["tags"].isEnabled()
    assert not secs["machine"].is_open
    assert {it: it.flags() for it in before} == before


def test_drag_keeps_machine_open_after_machine_drop(qtbot, sim):
    sb = sim.left_panel
    sb.set_open("machine", False)
    motif_drag.notifier().started.emit()
    sim._machine_dropped(exp_ids(sim, 1))
    motif_drag.notifier().ended.emit()
    assert sb.sections["machine"].is_open
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None), timeout=3000)
    close_dialog(qtbot, sim)


def test_drop_on_relay_requests_send(qtbot, relay, monkeypatch):
    sim = relay
    monkeypatch.setattr(sim, "_machine_drop_reason", lambda ids: None)
    monkeypatch.setattr(sim, "open_key_files", lambda *a, **k: None)
    lib = sim.library
    assert lib.keyfiles_item is not None
    ids = exp_ids(sim, 2)
    sent = []
    monkeypatch.setattr(sim, "send_selection", lambda *a, **k: sent.append(list(sim.state.selection)))
    ev = _drop_on(lib, _key_row_pos(lib), mime_of(ids))
    assert ev.isAccepted()
    qtbot.waitUntil(ok(lambda: sent), timeout=3000)
    assert sent == [ids]


def test_drop_elsewhere_in_library_refused(qtbot, relay):
    sim = relay
    lib = sim.library
    got = []
    lib.motifs_dropped_on_key.connect(got.append)
    ev = _drop_on(lib, lib.visualItemRect(lib.all_item).center(), mime_of(exp_ids(sim, 1)))
    assert not ev.isAccepted() and got == []


def test_key_view_accepts_motifs_and_files(qtbot, relay):
    sim = relay
    kv = sim.key_view
    ids = exp_ids(sim, 1)
    with qtbot.waitSignal(kv.secure_send_requested, timeout=3000) as sig:
        _drop_on(kv, kv.rect().center(), mime_of(ids))
    assert sig.args == [ids]
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile("/tmp/x.exp")])
    got = []
    kv.handle_paths = got.append
    _drop_on(kv, kv.rect().center(), m)
    assert got == [["/tmp/x.exp"]]
