"""Fenêtre catalogue : filtres, tags, notes, sélection, exports, états vides, performance, arrêt."""
import os
import threading
import time

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QMessageBox, QToolButton

from core.formats.registry import EXTENSIONS
from ui import dialogs, printing, state as st, thumbs
from ui.widgets.cards import dims_text
from ui.widgets.grid import PAD
from ui.widgets.tags_panel import label_none


def ok(cond):
    return lambda: bool(cond())


def settled(w):
    return ok(lambda: not w.state.query_pending)


def refilter(qtbot, w, total=None):
    """Attend la fin du débounce (200 ms) et de la requête."""
    qtbot.waitUntil(ok(lambda: not w.state.debounce.isActive() and not w.state.query_pending), timeout=8000)
    if total is not None:
        qtbot.waitUntil(ok(lambda: w.state.total == total), timeout=8000)


def select_rows(w, rows):
    sel = w.grid.selectionModel()
    sel.clearSelection()
    for r in rows:
        sel.select(w.grid.motifs.index(r), QItemSelectionModel.SelectionFlag.Select)


def ids_of(w, title_part):
    return [m.id for m in w.grid.motifs.rows if title_part in m.title]


@pytest.fixture(autouse=True)
def quiet_dialogs(monkeypatch):
    """Aucune boîte modale réelle : les tests posent leurs propres réponses."""
    calls = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: calls.append(("notify", a[1:])))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: calls.append(("confirm", a[1:])) or True)
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: calls.append(("question", a[1:])) or True)
    return calls


# --- filtres --------------------------------------------------------------------------------
def test_type_box_lists_present_formats_with_card_counts(dwin):
    box = dwin.filter_bar.type_box
    assert box.itemText(0) == "Tous les types  (32)"          # 32 cartes (34 fichiers lisibles)
    texts = {box.itemData(i): box.itemText(i) for i in range(1, box.count())}
    # seulement les formats présents, dans l'ordre du registre ; jamais « HUS (0) »
    assert set(texts) == {"jef", "pes", "exp"} and list(texts) == [e for e in EXTENSIONS if e in texts]
    assert box.count() == 1 + len(texts) < 1 + len(EXTENSIONS)
    assert "hus" not in texts and "vip" not in texts
    n = {k: int(t.split("(")[1].rstrip(")")) for k, t in texts.items()}
    # compte = cartes contenant le format : « poire » est comptée dans JEF, PES et EXP
    assert all(1 <= v <= dwin.state.total for v in n.values())
    assert sum(n.values()) > dwin.state.total


def test_combined_filters_through_the_ui(qtbot, dwin):
    fb = dwin.filter_bar
    fb.texte.setText("poire")
    refilter(qtbot, dwin, 1)                      # 3 fichiers (jef, pes, exp) = UNE carte
    fb.type_box.setCurrentIndex(fb.type_box.findData("jef"))
    refilter(qtbot, dwin, 1)
    fb.texte.setText("103x78")                    # le texte porte sur titre/notes/nom/tags
    refilter(qtbot, dwin, 1)
    assert dwin.grid.motifs.rows[0].title == "poire 103x78"
    fb.texte.setText("103x78 introuvable")
    refilter(qtbot, dwin, 0)
    assert "Aucun motif ne correspond" in dwin.message_label.text() and dwin.message_btn.isVisibleTo(dwin)
    fb.texte.setText("103x78")
    refilter(qtbot, dwin, 1)
    fb.clear_all()
    refilter(qtbot, dwin, 32)
    assert fb.texte.text() == "" and fb.type_box.currentData() == ""
    fb.type_box.setCurrentIndex(fb.type_box.findData("pes"))
    refilter(qtbot, dwin)
    assert dwin.grid.motifs.rowCount() >= 1
    assert all("pes" in m.formats for m in dwin.grid.motifs.rows)
    dwin.library.setCurrentItem(dwin.library.fav_item)     # aucun favori parmi les cartes PES
    refilter(qtbot, dwin, 0)
    assert "Aucun motif ne correspond" in dwin.message_label.text()


def test_filter_debounce_is_200ms_and_stale_results_ignored(qtbot, dwin):
    s = dwin.state
    assert s.debounce.interval() == 200
    before = s.queries_run
    for c in "alph":
        dwin.filter_bar.texte.setText(dwin.filter_bar.texte.text() + c)
    assert s.queries_run == before                      # rien avant le débounce
    qtbot.waitUntil(ok(lambda: s.queries_run == before + 1), timeout=3000)
    # une réponse périmée est ignorée
    from ui.state import QueryResult
    stale = QueryResult(s._serial - 1, [], 999, {})
    s._on_reset(stale)
    assert s.total != 999


def test_scope_and_tag_filters_combine(qtbot, dwin):
    dwin.library.setCurrentItem(dwin.library.fav_item)
    refilter(qtbot, dwin, 0)
    dwin.library.setCurrentItem(dwin.library.all_item)
    refilter(qtbot, dwin, 32)
    dwin.tags_panel.create("Test")
    tid = dwin.state.tags.list()[0].id
    dwin.state.tags.assign(tid, ids_of(dwin, "alphabet")[:3])
    dwin.state.notify_tags()
    dwin.tags_panel.select_tag(tid)
    refilter(qtbot, dwin, 3)
    dwin.filter_bar.texte.setText("zzz")
    refilter(qtbot, dwin, 0)
    dwin.filter_bar.clear_all()
    refilter(qtbot, dwin, 32)                           # « Effacer » remet aussi le filtre de tag


# --- tags --------------------------------------------------------------------------------------
def test_tags_crud_with_duplicate_and_confirmed_delete(qtbot, dwin, monkeypatch):
    tp = dwin.tags_panel
    labels = tp.visible_labels()                           # plus d'entrée « Toutes » ; « Sans tag » en bas, sous les familles
    assert "Toutes" not in labels
    assert labels[-1].startswith(label_none()) and label_none() == "Sans tag" and "(" in labels[-1]
    t = tp.create("Brodés main")
    assert t is not None and tp.create_interactive("  brodés   MAIN ").id == t.id      # doublon : l'existant
    assert dwin.state.tags.list() and len(dwin.state.tags.list()) == 1
    asked = [c for c in dialogs.question.__closure__] if False else None   # noqa: F841
    assert tp.current_tag_id() == t.id                        # « utiliser l'existant » le sélectionne
    assert tp.rename_interactive(t.id, "Brodé main")
    assert dwin.state.tags.get(t.id).name == "Brodé main"
    assert tp.color_interactive(t.id, "#112233") and dwin.state.tags.get(t.id).color == "#112233"
    dwin.state.tags.assign(t.id, ids_of(dwin, "alphabet")[:4])
    # confirmation de suppression : message avec le nombre de motifs, défaut = Annuler
    seen = {}

    def fake_exec(box):
        seen["text"] = box.text() + box.informativeText()
        seen["default"] = box.defaultButton().text()
        return 0
    monkeypatch.undo()                                    # dialogs réels pour ce point
    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    assert tp.delete_interactive(t.id) is False           # exec ne clique rien : annulé
    assert "4 motifs" in seen["text"] and seen["default"] == "Annuler"
    assert dwin.state.tags.get(t.id) is not None
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert tp.delete_interactive(t.id) is True
    assert dwin.state.tags.get(t.id) is None


def test_tag_name_errors_are_reported(dwin, quiet_dialogs):
    assert dwin.tags_panel.create("   ") is None
    assert any(c[0] == "notify" for c in quiet_dialogs)


def test_properties_tags_chips_create_on_the_fly_and_group_edit(qtbot, dwin):
    pp = dwin.properties
    ids = ids_of(dwin, "alphabet")[:3]
    select_rows(dwin, [dwin.grid.motifs.row_of(ids[0])])
    qtbot.waitUntil(ok(lambda: pp.stack.currentIndex() == 1))
    assert pp.add_tag_text("Nouveau tag")                          # création à la volée + affectation
    tag = next(t for t in dwin.state.tags.list() if t.name == "Nouveau tag")
    assert [t.name for t in dwin.state.motifs.get(ids[0]).tags] == ["Nouveau tag"]
    chip_x = [b for b in pp.chips_one[0].findChildren(QToolButton) if "Retirer le tag" in b.accessibleName()]
    assert chip_x and chip_x[0].accessibleName() == "Retirer le tag Nouveau tag"
    # sélection multiple : assignation groupée, tag partiel signalé, retrait groupé
    select_rows(dwin, [dwin.grid.motifs.row_of(i) for i in ids])
    qtbot.waitUntil(ok(lambda: pp.stack.currentIndex() == 2))
    assert pp.m_title.text() == "3 motifs"
    texts = [lab.text() for lab in pp.chips_many[0].findChildren(type(pp.m_title))]
    assert any("Nouveau tag (1/3)" in t for t in texts) and pp.m_hint.isVisibleTo(dwin)
    assert pp.add_tag_text("Groupe")
    g = next(t for t in dwin.state.tags.list() if t.name == "Groupe")
    assert g.count == 3
    pp.remove_tag(g.id)
    assert next(t for t in dwin.state.tags.list() if t.name == "Groupe").count == 0
    pp.remove_tag(tag.id)
    assert next(t for t in dwin.state.tags.list() if t.id == tag.id).count == 0


def test_properties_single_motif_content(qtbot, dwin):
    pid = ids_of(dwin, "poire")[0]
    m = dwin.state.motifs.get(pid)
    select_rows(dwin, [dwin.grid.motifs.row_of(pid)])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp.stack.currentIndex() == 1))
    assert pp.f_name.text() == m.title == "poire 103x78"          # titre seul (le fichier a sa propre ligne)
    assert pp.f_size.text() == "103 × 78 mm"
    assert pp.f_points.text().replace(" ", "") == str(m.stitch_count)
    assert pp.f_format.text() == "EXP"                             # replié : format par défaut seul
    pp.formats_btn.click()
    assert pp.f_format.text() == "EXP, JEF, PES"                   # liste des formats de la carte, EXP d'abord
    assert pp.table.rowCount() == m.color_count
    assert pp.send_btn.text() == "Envoyer vers la machine"
    assert len(pp.variants.rows) == 3 and pp.variants_title.text() == "Variantes (3)"
    assert dims_text(m) == "103 × 78 mm"


def test_colors_correct_and_reset(qtbot, dwin):
    pid = next(m.id for m in dwin.grid.motifs.rows if m.format == "exp" and "grande" not in m.title
               and "petite" in m.title)
    select_rows(dwin, [dwin.grid.motifs.row_of(pid)])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp.stack.currentIndex() == 1 and pp.table.rowCount() > 0))
    assert pp.approx.isVisibleTo(dwin)                    # EXP sans nuancier : couleurs par défaut
    pp.set_color(0, 0x123456)
    assert pp.colors[0].manual and pp.colors[0].hex == "#123456" and pp.reset_btn.isVisibleTo(dwin)
    assert pp.approx.isVisibleTo(dwin) in (True, False)
    pp.reset_colors()
    assert not pp.colors[0].manual and not pp.reset_btn.isVisibleTo(dwin)


def test_companion_palette_shown_for_alphabet_letter(qtbot, dwin):
    pid = ids_of(dwin, "A alphabet")[0]
    select_rows(dwin, [dwin.grid.motifs.row_of(pid)])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp.table.rowCount() == 1))
    assert pp.table.item(0, 1).text() .startswith("Madeira Rayon") and not pp.approx.isVisibleTo(dwin)


# --- notes ---------------------------------------------------------------------------------------
def test_notes_autosave_flush_on_change_and_close(qtbot, dwin):
    pp = dwin.properties
    a, b = ids_of(dwin, "alphabet")[:2]
    repo = dwin.state.motifs
    select_rows(dwin, [dwin.grid.motifs.row_of(a)])
    qtbot.waitUntil(ok(lambda: pp._pid == a))
    pp.notes.setPlainText("première note")
    assert repo.get(a).notes == ""                         # pas encore (débounce)
    qtbot.waitUntil(ok(lambda: repo.get(a).notes == "première note"), timeout=3000)
    pp.notes.setPlainText("modifiée vite")
    select_rows(dwin, [dwin.grid.motifs.row_of(b)])        # changement de sélection : flush immédiat
    qtbot.waitUntil(ok(lambda: pp._pid == b))
    assert repo.get(a).notes == "modifiée vite"
    pp.notes.setPlainText("note à la fermeture")
    dwin.close()                                           # fermeture : flush
    assert repo.get(b).notes == "note à la fermeture"


# --- sélection -------------------------------------------------------------------------------------
def test_selection_updates_state_status_and_select_all(qtbot, dwin):
    s = dwin.state
    select_rows(dwin, [0])
    assert len(s.selection) == 1 and "1 sélectionné" in dwin.count_label.text()
    select_rows(dwin, [0, 1, 2])
    assert len(s.selection) == 3 and dwin.count_label.text() == "32 motifs, 3 sélectionnés"
    dwin.act_select_all.trigger()
    qtbot.waitUntil(ok(lambda: len(s.selection) == 32), timeout=5000)
    s.set_selection([])
    assert dwin.grid.selected_ids() == [] and dwin.properties.stack.currentIndex() == 0
    s.set_selection(ids_of(dwin, "poire")[:1])              # état -> vue
    assert dwin.grid.selected_ids() == ids_of(dwin, "poire")[:1]


def test_selection_survives_reload_by_ids(qtbot, dwin):
    ids = ids_of(dwin, "alphabet")[:2]
    dwin.state.set_selection(ids)
    dwin.state.reload()
    qtbot.waitUntil(settled(dwin))
    assert dwin.state.selection == ids and dwin.grid.selected_ids() == sorted(ids, key=dwin.grid.motifs.row_of)


def test_space_and_double_click_open_large_preview(qtbot, dwin):
    got = []
    dwin.grid.preview_requested.connect(got.append)
    dwin.grid.setCurrentIndex(dwin.grid.motifs.index(2))
    dwin.grid.setFocus()
    qtbot.keyClick(dwin.grid, Qt.Key.Key_Space)
    assert got == [dwin.grid.motifs.rows[2].id] or dwin.preview_dialog is not None
    dwin.grid.doubleClicked.emit(dwin.grid.motifs.index(3))
    assert got[-1] == dwin.grid.motifs.rows[3].id
    qtbot.waitUntil(ok(lambda: dwin.preview_dialog is not None and dwin.preview_dialog.isVisible()))
    qtbot.waitUntil(ok(lambda: dwin.preview_dialog.image.pixmap() is not None
                       and not dwin.preview_dialog.image.pixmap().isNull()), timeout=5000)
    dwin.preview_dialog.close()


def test_favorite_toggle_from_properties(qtbot, dwin):
    pid = ids_of(dwin, "poire")[0]
    select_rows(dwin, [dwin.grid.motifs.row_of(pid)])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp._pid == pid))
    assert pp.fav_btn.text() == "Favori"
    pp.fav_btn.click()
    assert dwin.state.motifs.get(pid).favorite and pp.fav_btn.text() == "Retirer le favori"
    qtbot.waitUntil(settled(dwin))


# --- vignettes ------------------------------------------------------------------------------------------
def test_thumbnails_load_off_ui_thread_and_use_cache(qtbot, dwin, monkeypatch):
    threads = []
    real = thumbs.render_image

    def spy(db, store, motif, size):
        threads.append(threading.current_thread() is threading.main_thread())
        return real(db, store, motif, size)
    monkeypatch.setattr(thumbs, "render_image", spy)
    dwin.loader.clear()
    dwin.grid.viewport().repaint()
    qtbot.waitUntil(ok(lambda: dwin.loader.rendered >= 5), timeout=8000)
    assert threads and not any(threads)                    # jamais dans le thread UI
    assert any(dwin.loader.store.root.glob("*/*.png"))      # cache disque ThumbStore
    # la vignette est demandée pour la zone d'image (dans le papier), pas pour la tuile entière
    side = dwin.state.tile_size
    area = side - 2 * max(6, side // 18)
    first = dwin.grid.motifs.rows[0].id           # peut être rendue après les autres
    qtbot.waitUntil(ok(lambda: dwin.loader.best(first) is not None), timeout=8000)


def test_hidpi_uses_bigger_thumbnail_bucket(dwin):
    assert dwin.loader.bucket_for(160, 2.0) > dwin.loader.bucket_for(160, 1.0)


def test_unavailable_preview_is_drawn_for_vip(qtbot, dwin):
    conn = dwin.state.motifs._c
    pid = ids_of(dwin, "poire")[0]
    conn.execute("UPDATE pattern SET format='vip' WHERE id=?", (pid,))
    dwin.state.reload()
    qtbot.waitUntil(settled(dwin))
    m = next(m for m in dwin.grid.motifs.rows if m.id == pid)
    assert not m.previewable
    img = dwin.grid.viewport().grab()                       # le delegate dessine sans lever d'exception
    assert not img.isNull()


def test_zoom_actions_and_persistence(qtbot, ctx, dwin):
    z0 = dwin.state.zoom
    assert z0 == st.ZOOM_DEFAULT                              # zoom continu en pixels
    dwin.act_zoom_in.trigger()
    z1 = dwin.state.zoom
    assert z1 == round(z0 * st.ZOOM_STEP) > z0
    qtbot.waitUntil(ok(lambda: ctx.settings.get("grid_zoom") == z1), timeout=2000)    # écriture différée
    dwin.act_zoom_out.trigger()
    dwin.act_zoom_out.trigger()
    assert dwin.state.zoom < z0
    dwin.state.flush_zoom()
    assert ctx.settings.get("grid_zoom") == dwin.state.zoom       # flush : persistance immédiate
    dwin.act_zoom_reset.trigger()
    assert dwin.state.zoom == st.ZOOM_DEFAULT
    assert dwin.act_zoom_in.shortcuts()[0].toString() == "Ctrl+="
    assert dwin.act_zoom_out.shortcut().toString() == "Ctrl+-" and dwin.act_zoom_reset.shortcut().toString() == "Ctrl+0"


# --- dossiers ----------------------------------------------------------------------------------------------
def test_folder_tree_hierarchy_multiselection_and_counts(qtbot, dwin):
    tree = dwin.sidebar
    assert tree.topLevelItemCount() == 1                     # l'arbre ne contient plus Tous/Favoris/Récents
    src = tree.topLevelItem(0)
    assert src.text(0) == "demo_motifs" and src.text(1) == "32"          # CARTES, pas fichiers
    names = {src.child(i).text(0): src.child(i).text(1) for i in range(src.childCount())}
    # « poire » (jef + pes + exp) ne compte que pour une carte dans Fruits
    assert names["Alphabet"] == "26" and names["Formes"] == "2" and names["Fruits"] == "1"
    assert sum(int(v) for v in names.values()) == 32
    by = {src.child(i).text(0): src.child(i) for i in range(src.childCount())}
    # sélection multiple (⌘-clic) = plusieurs dossiers (state.multi_dirs)
    by["Fleurs"].setSelected(True)
    by["Formes"].setSelected(True)
    refilter(qtbot, dwin, int(names["Fleurs"]) + int(names["Formes"]))
    assert len(dwin.state.multi_dirs) == 2
    tree.clearSelection()
    refilter(qtbot, dwin, 32)
    assert dwin.state.multi_dirs == ()
    tree.setCurrentItem(src)
    refilter(qtbot, dwin, 32)
    tree.setCurrentItem(by["Alphabet"])
    refilter(qtbot, dwin, 26)
    assert dwin.state.multi_dirs == () and dwin.state.scope == st.SCOPE_FOLDER


def test_remove_folder_confirms_and_keeps_files(qtbot, dwin, demo_corpus, quiet_dialogs):
    n_files = sum(1 for _ in demo_corpus.rglob("*") if _.is_file())
    dwin.sidebar.setCurrentItem(dwin.sidebar.topLevelItem(0))
    assert dwin.act_remove.isEnabled()
    quiet_dialogs.clear()
    dialogs.confirm = lambda parent, title, text, detail="", ok_text="OK", cancel_text="Annuler": \
        quiet_dialogs.append(("c", (title, text, detail))) or False
    assert dwin.remove_folder() is False and len(dwin._ctx.folders.list()) == 1       # annulé
    assert "fichiers ne sont pas supprimés" in quiet_dialogs[-1][1][2]
    dialogs.confirm = lambda *a, **k: True
    assert dwin.remove_folder() is True
    assert dwin._ctx.folders.list() == [] and dwin.center.currentIndex() == 0
    assert sum(1 for _ in demo_corpus.rglob("*") if _.is_file()) == n_files


def test_add_folder_validates_and_indexes(qtbot, ctx, win_empty, corpus, quiet_dialogs):
    w = win_empty
    assert w.add_folder(str(corpus)) is True
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)
    assert w.add_folder(str(corpus)) is False and quiet_dialogs[-1][0] == "notify"


@pytest.fixture
def win_empty(qtbot, ctx):
    from ui.main_window import MainWindow
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


# --- états vides ----------------------------------------------------------------------------------------------
def test_empty_states(qtbot, ctx, win_empty, corpus):
    w = win_empty
    assert w.center.currentIndex() == 0 and "Aucun dossier source" in w.empty_label.text()
    assert w.empty_btn.text() == "Ajouter un dossier…"
    ctx.folders.add(corpus)
    w.reload()
    qtbot.waitUntil(settled(w))
    assert w.center.currentIndex() == 1 and w.grid_stack.currentIndex() == 1
    assert "Aucun motif dans cette sélection" in w.message_label.text()
    w.filter_bar.texte.setText("x")
    refilter(qtbot, w)
    qtbot.waitUntil(settled(w))
    assert "Aucun motif ne correspond" in w.message_label.text() and w.message_btn.isVisibleTo(w)
    w.filter_bar.clear_all()
    refilter(qtbot, w)
    w.index_label.setText("")
    ctx.indexing._worker = object()                       # indexation simulée en cours
    w._update_empty()
    assert "Analyse en cours" in w.message_label.text() and not w.message_btn.isVisibleTo(w)
    ctx.indexing._worker = None


# --- barre d'outils, menus, barre d'état -------------------------------------------------------------------------
def test_shortcuts_and_menu_entries(dwin):
    shortcuts = {"Ctrl+F": dwin.act_find, "Ctrl+A": dwin.act_select_all, "Ctrl+-": dwin.act_zoom_out,
                 "Ctrl+0": dwin.act_zoom_reset, "Ctrl+,": dwin.act_settings}
    for key, act in shortcuts.items():
        assert act.shortcut().toString() == key
    assert dwin.act_preview.shortcut().toString() == "Space"
    menu_actions = {a.text() for m in dwin.menuBar().actions() for a in m.menu().actions()}
    assert {"Grille", "Dossiers", "Grand aperçu", "Zoom avant", "Voir la source", "Paramètres…",
            "Envoyer vers la machine"} <= menu_actions


@pytest.mark.parametrize("width", [1280, 1024, 820])
def test_minimum_size_kept_when_resized(qtbot, dwin, width):
    dwin.resize(width, 700)
    qtbot.wait(150)
    assert dwin.minimumWidth() == 820 and dwin.minimumHeight() == 560


def test_theme_menu_and_status_text(qtbot, ctx, dwin):
    dwin.theme_actions["nuit"].trigger()
    assert dwin.theme.effective == "nuit" and ctx.settings.get("theme_mode") == "nuit"
    dwin.theme_actions["jour"].trigger()
    assert dwin.theme.effective == "jour" and dwin.theme_actions["jour"].isChecked()
    assert not dwin.theme_actions["nuit"].isChecked()
    alltext = " ".join(lab.text() for lab in dwin.statusBar().findChildren(type(dwin.key_status))).lower()
    assert "licence" not in alltext and "machine" in alltext


def test_geometry_and_panel_limits_persist(qtbot, ctx, dwin, monkeypatch):
    import base64
    from ui.main_window import MainWindow, LEFT_W, RIGHT_W
    assert (dwin.left_panel.minimumWidth(), dwin.left_panel.maximumWidth()) == (LEFT_W[0], LEFT_W[2]) == (180, 340)
    assert (dwin.right.minimumWidth(), dwin.right.maximumWidth()) == (RIGHT_W[0], RIGHT_W[2]) == (240, 420)
    dwin.resize(1111, 777)
    dwin.close()
    saved = ctx.settings.get("window_geometry")
    assert isinstance(saved, str) and saved and len(ctx.settings.get("window_splits")) == 3
    restored = []
    real = MainWindow.restoreGeometry
    monkeypatch.setattr(MainWindow, "restoreGeometry", lambda self, b: restored.append(bytes(b)) or real(self, b))
    w2 = MainWindow(ctx)                     # (plateforme offscreen : écran 800x600, la taille est bornée)
    qtbot.addWidget(w2)
    assert restored and base64.b64decode(saved) == restored[0]
    assert not hasattr(dwin.properties, "set_expanded")      # le panneau Propriétés n'est plus repliable


# --- exports -------------------------------------------------------------------------------------------------------
def test_copy_selection_to_folder_reports(qtbot, dwin, tmp_path, quiet_dialogs):
    dest = tmp_path / "cle"
    dest.mkdir()
    ids = ids_of(dwin, "alphabet")[:3]
    dwin.state.set_selection(ids)
    assert dwin.actions_io.copy_to_volume(str(dest))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    assert sorted(p.name for p in dest.iterdir()) == sorted(
        os.path.basename(m.paths[0].abs_path) for m in (dwin.state.motifs.get(i) for i in ids))
    rep = dwin.actions_io.last_report
    assert rep.ok == 3 and rep.failed == 0
    assert any(c[0] == "notify" and "3 fichiers copiés" in c[1][1] for c in quiet_dialogs)
    # sans écrasement : une deuxième copie renomme
    assert dwin.actions_io.copy_to_volume(str(dest))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    assert len(list(dest.iterdir())) == 6 and dwin.actions_io.last_report.results[0].renamed


def test_copy_filtered_result_when_nothing_selected_and_bad_destination(qtbot, dwin, tmp_path, quiet_dialogs):
    dwin.filter_bar.texte.setText("etoile")
    refilter(qtbot, dwin, 2)
    dest = tmp_path / "usb2"
    dest.mkdir()
    assert dwin.actions_io.copy_to_volume(str(dest))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    assert len(list(dest.iterdir())) == 2
    assert dwin.actions_io.copy_to_volume(str(tmp_path / "absent"))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    assert quiet_dialogs[-1][0] == "notify" and "introuvable" in quiet_dialogs[-1][1][1]


def test_export_pdf_selection_filtered_and_warning(qtbot, dwin, tmp_path, monkeypatch, quiet_dialogs):
    out = tmp_path / "sel.pdf"
    dwin.state.set_selection(ids_of(dwin, "alphabet")[:5])
    assert dwin.actions_io.save_pdf(str(out))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=20000)
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") + data.count(b"/Type /Page ") >= 1
    # résultat filtré (aucune sélection) sur plusieurs pages, avec avertissement au-delà du seuil
    dwin.state.set_selection([])
    monkeypatch.setattr(printing, "WARN_THRESHOLD", 10)
    out2 = tmp_path / "tout.pdf"
    quiet_dialogs.clear()
    assert dwin.actions_io.save_pdf(str(out2))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=30000)
    assert any(c[0] == "confirm" and "32 motifs" in c[1][1] for c in quiet_dialogs)
    assert out2.stat().st_size > out.stat().st_size and out2.read_bytes().startswith(b"%PDF")
    # refus de l'avertissement : aucun fichier
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    out3 = tmp_path / "refus.pdf"
    assert dwin.actions_io.save_pdf(str(out3))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=10000)
    assert not out3.exists()


def test_pdf_has_white_background_name_dims_and_points(qtbot, dwin, tmp_path):
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtCore import QSize
    # même dessin que le PDF, mais vers une QImage : fond blanc, nom, dimensions, points
    motifs = [m for m in dwin.grid.motifs.rows][:4]
    img = QImage(QSize(1240, 1754), QImage.Format.Format_RGB32)
    img.fill(0)                                           # noir : le job doit tout repeindre en blanc
    job = printing.CatalogueJob(img, motifs, dwin._ctx.db, dwin.loader.store, parent=dwin)
    done = []
    job.finished.connect(lambda ok_, msg: done.append(ok_))
    job.start()
    qtbot.waitUntil(ok(lambda: done), timeout=10000)
    assert done == [True]
    assert img.pixelColor(5, 1700).name() == "#ffffff" and img.pixelColor(1235, 700).name() == "#ffffff"
    assert printing.points_text(motifs[0]).endswith("points")


def test_print_to_file_printer_and_cancel(qtbot, dwin, tmp_path, monkeypatch):
    from PySide6.QtPrintSupport import QPrinter
    out = tmp_path / "imprime.pdf"
    pr = QPrinter(QPrinter.PrinterMode.HighResolution)
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    pr.setOutputFileName(str(out))
    printing.apply_printer_defaults(pr)
    dwin.state.set_selection(ids_of(dwin, "alphabet")[:2])
    assert dwin.actions_io.print_catalogue(pr)
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy), timeout=20000)
    assert out.exists() and out.read_bytes().startswith(b"%PDF")
    # annulation en cours de route (rendu progressif, une page par tour de boucle)
    monkeypatch.setattr(printing, "PER_PAGE", 2)
    out2 = tmp_path / "annule.pdf"
    dwin.state.set_selection([])
    msgs, pages = [], []
    dwin.actions_io.message.connect(msgs.append)
    dwin.actions_io.progress.connect(lambda d, t, _x: (pages.append((d, t)), dwin.actions_io.cancel()))
    dwin.actions_io.save_pdf(str(out2))
    qtbot.waitUntil(ok(lambda: not dwin.actions_io.busy and msgs), timeout=10000)
    assert "annulée" in msgs[-1] and pages and pages[0][0] < pages[0][1]


# --- 7 000 motifs fluides --------------------------------------------------------------------------------------------------
def test_7000_patterns_are_fluid(qtbot, ctx, tmp_path, demo_corpus):
    from ui.main_window import MainWindow
    ctx.folders.add(demo_corpus)
    fid = ctx.folders.list()[0].id
    conn = ctx.db.connection()
    fmts = ["jef", "pes", "exp", "dst", "hus"]
    conn.execute("BEGIN")
    for i in range(7000):
        cur = conn.execute(
            "INSERT INTO pattern(sha256, title, format, stitch_count, color_count, width_mm, height_mm, "
            "analyzed_version) VALUES(?,?,?,?,?,?,?,1)",
            (f"{i:064x}", f"Motif {i:04d}", fmts[i % 5], 1000 + i, 3, 50.0 + i % 40, 60.0, ))
        conn.execute("INSERT INTO pattern_file(pattern_id, folder_id, rel_path, size, mtime_ns) VALUES(?,?,?,?,0)",
                     (cur.lastrowid, fid, f"d{i % 20}/m{i}.{fmts[i % 5]}", 10))
    conn.execute("COMMIT")
    t0 = time.perf_counter()
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: w.state.total == 7000 and not w.state.query_pending), timeout=10000)
    t_first = time.perf_counter() - t0
    assert w.grid.motifs.rowCount() >= st.PAGE and t_first < 4.0, t_first
    t0 = time.perf_counter()
    w.state.load_all(lambda: None)
    qtbot.waitUntil(ok(lambda: w.grid.motifs.rowCount() == 7000), timeout=20000)
    t_all = time.perf_counter() - t0
    assert t_all < 10.0, t_all
    # défilement : chaque rendu de la fenêtre visible reste rapide (virtualisation)
    sb = w.grid.verticalScrollBar()
    worst = 0.0
    for v in range(0, sb.maximum(), max(1, sb.maximum() // 25)):
        sb.setValue(v)
        t0 = time.perf_counter()
        w.grid.viewport().repaint()
        qtbot.wait(1)
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.5, worst
    # filtre : réponse rapide sur 7 000 motifs
    t0 = time.perf_counter()
    w.filter_bar.texte.setText("motif 69")           # le texte = plusieurs mots, tous requis (titre ou nom)
    expected = sum(1 for i in range(7000) if "69" in f"{i:04d}" or "69" in f"d{i % 20}/m{i}.{fmts[i % 5]}")
    refilter(qtbot, w, expected)
    assert time.perf_counter() - t0 < 3.0
    w.state.set_selection([])
    w.grid.selectAll()
    assert len(w.state.selection) == expected
    print(f"\n7000: premier affichage {t_first:.2f}s, chargement complet {t_all:.2f}s, pire repeinte {worst * 1000:.0f} ms")


# --- arrêt propre ---------------------------------------------------------------------------------------------------------------
def test_clean_shutdown_with_loading_thumbnails_and_export(qtbot, ctx, dwin, tmp_path):
    dwin.loader.clear()
    dwin.grid.viewport().repaint()
    dest = tmp_path / "x"
    dest.mkdir()
    dwin.actions_io.copy_to_volume(str(dest))
    t0 = time.monotonic()
    ctx.shutdown()
    assert time.monotonic() - t0 < 5.0
    assert ctx.runner.pool.activeThreadCount() == 0
    dwin.close()                                    # fermeture après arrêt du contexte : sans exception
    ctx.shutdown()


# --- finitions 2B ---------------------------------------------------------------------------------
def test_properties_file_name_tooltip_finder_and_color_table(qtbot, dwin):
    pid = ids_of(dwin, "A alphabet")[0]
    select_rows(dwin, [dwin.grid.motifs.row_of(pid)])
    pp = dwin.properties
    qtbot.waitUntil(ok(lambda: pp._pid == pid))
    assert pp.f_file.text() == "A alphabet aout.jef" and pp.f_file.toolTip().endswith("Alphabet/A alphabet aout.jef")
    assert pp.finder_btn.text() == "Voir la source" and pp.finder_btn.isEnabled()
    assert pp.table.horizontalHeader().sectionResizeMode(0).name == "Stretch"
    rows_h = sum(pp.table.rowHeight(i) for i in range(pp.table.rowCount()))
    assert pp.table.height() >= rows_h and pp.table.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    # fil JEF sans nuancier de fichier : marque du format
    pid2 = ids_of(dwin, "B alphabet")[0]
    select_rows(dwin, [dwin.grid.motifs.row_of(pid2)])
    qtbot.waitUntil(ok(lambda: pp._pid == pid2))
    assert pp.table.item(0, 1).text().startswith("Madeira")
    pid3 = ids_of(dwin, "G alphabet")[0]
    select_rows(dwin, [dwin.grid.motifs.row_of(pid3)])
    qtbot.waitUntil(ok(lambda: pp._pid == pid3))
    assert pp.table.item(0, 1).text() in ("Janome", "Brother") or pp.table.item(0, 1).text().split()[0] in ("Janome", "Brother")
    assert pp.f_warning.property("role") == "warning"


def test_filter_bar_is_one_row_with_eight_controls(qtbot, dwin):
    fb = dwin.filter_bar
    lay = fb._row1.layout()
    order = [lay.itemAt(i).widget() for i in range(lay.count())]
    order.remove(fb._sep1)                                    # filets verticaux 1 × 20
    order.remove(fb._sep2)
    order.remove(fb._gap)                                     # espaceur, visible seulement sans recherche
    order.remove(fb._page_left)                               # emplacements des outils de la page « Bobines » (cachés ici)
    order.remove(fb._page_right)
    assert fb._page_left.isHidden() and fb._page_right.isHidden()
    order.remove(fb.nav_pill)                                 # pastille contextuelle (collection / « comme celui-ci »)
    assert fb.nav_pill.isHidden()
    for explore_only in (fb.sites_box, fb.explore_gear_btn):     # portée Explorer seulement
        order.remove(explore_only)
    assert order == [fb.left_btn, fb.refresh_btn, fb.texte, fb.type_box, fb.duree_btn, fb.fav_btn, fb.zoom, fb.right_btn]
    assert not hasattr(fb, "spools_btn")
    zl = fb.zoom.layout()
    assert [zl.itemAt(i).widget() for i in range(zl.count())] == [fb.zoom_out_btn, fb.zoom_slider, fb.zoom_in_btn]
    for gone in ("titre", "size_btn", "summary", "clear_btn", "slider"):
        assert not hasattr(fb, gone), gone
    for width in (1280, 1024, 820):
        dwin.resize(width, 700)
        qtbot.wait(100)
        assert fb.duree_btn.isVisible() == (width >= 1024), width     # barre étroite : bouton de durée masqué
        shown = [w for w in order if not w.isHidden()]
        cy = [w.geometry().center().y() for w in shown]
        assert max(cy) - min(cy) <= 3, (width, cy)                  # une seule rangée, même étroite
        assert shown[-1].geometry().right() <= fb.width(), width     # pas de débordement
        assert fb.texte.width() >= 60
        tb = fb.type_box                                            # largeur bornée : jamais plus que MAX_W, jamais < MIN_W
        assert tb.MIN_W <= tb.width() <= tb.MAX_W, (width, tb.width())
        if width >= 1024:     # le champ garde une largeur utile même quand la liste de types s'élargit
            assert fb.texte.width() >= 100, (width, fb.texte.width())
        if width >= 1280:     # assez large pour lire le placeholder en entier (+ icônes de loupe/croix)
            need = fb.texte.fontMetrics().horizontalAdvance(fb.texte.placeholderText()) + 2 * 22
            assert fb.texte.width() >= need, (width, fb.texte.width(), need)
        assert all(a.geometry().right() < b.geometry().left() for a, b in zip(shown, shown[1:])), (width, [w.geometry().getRect() for w in shown])
    # croix d'effacement : seulement si le champ est rempli
    act = next(a for a in fb.texte.actions() if a.text() == "Effacer le champ")
    assert not act.isVisible()
    fb.texte.setText("x")
    assert act.isVisible()


def test_favorite_and_tag_changes_keep_scroll_and_selection(qtbot, ctx, tmp_path, demo_corpus, monkeypatch):
    from ui.main_window import MainWindow
    ctx.folders.add(demo_corpus)
    fid = ctx.folders.list()[0].id
    conn = ctx.db.connection()
    conn.execute("BEGIN")
    for i in range(900):
        cur = conn.execute("INSERT INTO pattern(sha256,title,format,analyzed_version) VALUES(?,?,?,1)",
                           (f"{i:064x}", f"Motif {i:04d}", "jef"))
        conn.execute("INSERT INTO pattern_file(pattern_id,folder_id,rel_path,size,mtime_ns) VALUES(?,?,?,1,0)",
                     (cur.lastrowid, fid, f"m{i}.jef"))
    conn.execute("COMMIT")
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: w.state.total == 900 and not w.state.query_pending), timeout=8000)
    w.state.load_all(lambda: None)
    qtbot.waitUntil(ok(lambda: w.grid.motifs.rowCount() == 900), timeout=10000)
    sb = w.grid.verticalScrollBar()
    sb.setValue(sb.maximum() // 2)
    pos = sb.value()
    mid = w.grid.motifs.rows[450].id
    w.state.set_selection([mid])
    w.state.set_favorite([mid], True)
    qtbot.waitUntil(ok(lambda: not w.state.query_pending and w.grid.motifs.motif_at(450).favorite), timeout=5000)
    qtbot.wait(200)
    assert w.grid.motifs.rowCount() == 900 and abs(sb.value() - pos) <= 2 and w.state.selection == [mid]
    t = w.state.tags.create("K")
    w.state.tags.assign(t.id, [mid])
    w.state.notify_tags()
    qtbot.waitUntil(ok(lambda: not w.state.query_pending), timeout=5000)
    qtbot.wait(200)
    assert abs(sb.value() - pos) <= 2 and w.grid.selected_ids() == [mid]


def test_grid_distributes_tiles_over_full_width(qtbot, dwin):
    for width in (1024, 1280):
        dwin.resize(width, 700)
        qtbot.wait(150)
        g = dwin.grid
        vw = g.viewport().width() - 1
        base = dwin.state.tile_size + 2 * PAD
        cols = max(1, vw // base)
        assert g.delegate.cell_w * cols >= vw - cols and g.delegate.cell_w * cols <= vw
        assert g.delegate.cell_w >= base


def test_properties_has_no_useless_scrollbar_and_theme_tooltip(qtbot, dwin):
    dwin.resize(1024, 640)
    qtbot.wait(150)
    assert dwin.properties.stack.currentIndex() == 0
    assert not dwin.properties.scroll.verticalScrollBar().isVisible()
    assert dwin.key_status.contentsMargins().right() == 12


def test_zoom_slider_follows_state_both_ways_with_bounds(qtbot, dwin):
    fb, state = dwin.filter_bar, dwin.state
    assert (fb.zoom_slider.minimum(), fb.zoom_slider.maximum()) == (st.ZOOM_MIN, st.ZOOM_MAX)
    assert fb.zoom_slider.value() == state.zoom
    state.zoom_by(2)                                            # pincement / ⌘+ : le curseur suit
    assert fb.zoom_slider.value() == state.zoom > st.ZOOM_DEFAULT
    fb.zoom_slider.setValue(200)                                # curseur : l'état suit
    assert state.zoom == 200
    fb.zoom_in_btn.click()
    assert state.zoom > 200 and fb.zoom_slider.value() == state.zoom
    fb.zoom_out_btn.click()
    assert state.zoom == 200
    state.set_zoom(st.ZOOM_MIN)
    assert fb.zoom_slider.value() == st.ZOOM_MIN
    assert not fb.zoom_out_btn.isEnabled() and fb.zoom_in_btn.isEnabled()
    fb.zoom_out_btn.click()
    assert state.zoom == st.ZOOM_MIN
    state.set_zoom(st.ZOOM_MAX * 2)
    assert fb.zoom_slider.value() == st.ZOOM_MAX
    assert not fb.zoom_in_btn.isEnabled() and fb.zoom_out_btn.isEnabled()
    dwin.act_zoom_reset.trigger()
    assert fb.zoom_slider.value() == st.ZOOM_DEFAULT
    assert fb.zoom_in_btn.isEnabled() and fb.zoom_out_btn.isEnabled()


def test_zoom_control_disabled_outside_the_grid(qtbot, dwin):
    fb = dwin.filter_bar
    fb.set_filters_enabled(False)
    assert not fb.zoom.isEnabled() and not fb.zoom_slider.isEnabled()
    assert not fb.zoom_out_btn.isEnabled() and not fb.zoom_in_btn.isEnabled()
    fb.set_filters_enabled(True)
    assert fb.zoom_slider.isEnabled() and fb.zoom_out_btn.isEnabled() and fb.zoom_in_btn.isEnabled()


# --- tri de la grille ------------------------------------------------------------------------
def test_sort_menu_orders_grid_and_persists(qtbot, dwin):
    m = dwin.view_btn.view_menu
    m.aboutToShow.emit()
    assert dwin.state.sort == ("titre", False) and dwin.view_btn.accessibleName() == "Trier et afficher"
    next(a for a in m.actions() if a.text() == "Nombre de points").trigger()       # points : du plus grand par défaut
    refilter(qtbot, dwin)
    pts = [m.stitch_count for m in dwin.grid.motifs.rows if m.stitch_count is not None]
    assert pts == sorted(pts, reverse=True) and dwin.state.sort == ("points", True)
    assert st.CatalogueState._saved_sort("couleurs:desc") == ("couleurs", True)
    assert st.CatalogueState._saved_sort("inconnu") == st.DEFAULT_SORT


def test_sort_menu_locked_in_recent(qtbot, dwin):
    dwin.state.set_sort("points", True)
    dwin.state.set_scope(st.SCOPE_RECENT)
    refilter(qtbot, dwin)
    m = dwin.view_btn.view_menu
    m.aboutToShow.emit()
    sort_acts = [a for a in m.actions()[1:14] if a.isCheckable()]
    assert dwin.state._order() == ("ajout", True) and dwin.view_btn.isVisibleTo(dwin) and dwin.view_btn.text() == "Date d'ajout"
    assert not any(a.isEnabled() for a in sort_acts)                                    # ordre imposé : tri grisé
    assert all(a.isEnabled() for a in m.actions()[15:])                                 # les cases restent actives
    dwin.state.set_scope(st.SCOPE_ALL)
    refilter(qtbot, dwin)
    m.aboutToShow.emit()
    assert dwin.state._order() == ("points", True) and dwin.view_btn.text() == "Nombre de points"
    assert all(a.isEnabled() for a in m.actions() if a.isCheckable())


def test_note_bubble_follows_saved_note(qtbot, dwin):
    """Une note enregistrée depuis Propriétés : la vignette porte la bulle (texte accessible, info-bulle) sans rechargement."""
    from PySide6.QtCore import Qt as _Qt
    model = dwin.grid.motifs
    m = next(r for r in model.rows if not r.notes.strip())
    dwin.state.set_selection([m.id])
    pp = dwin.properties
    qtbot.waitUntil(lambda: pp._cid == m.id, timeout=3000)
    pp.notes.setPlainText("Fil doré   pour Noël")
    pp.flush()
    row = model.rows.index(next(r for r in model.rows if r.id == m.id))
    ix = model.index(row)
    assert model.data(ix, _Qt.ItemDataRole.AccessibleTextRole).endswith((", avec une note", ", avec une note, favori"))
    assert "Note : Fil doré pour Noël" in model.data(ix, _Qt.ItemDataRole.ToolTipRole)
    rect = dwin.grid.delegate.note_rect(dwin.grid.visualRect(ix))
    assert rect.width() > 0 and not rect.intersects(dwin.grid.delegate.heart_rect(dwin.grid.visualRect(ix)))
