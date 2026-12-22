"""Intégration dans la fenêtre principale : flux broderie, sorties et catalogue (file, brodé, courses, fiche,
collections, motifs similaires, doublons)."""
import pytest

from core.repos import CollectionRepo
from ui import actions as out_actions, catalogue_actions, workflow_actions
from ui.widgets.send_dialog import SendDialog

ACTIONS = ("act_queue", "act_embroidered", "act_similar", "act_shopping", "act_workshop")


def pick(win, n=1):
    ids = [m.id for m in win.grid.motifs.rows[:n]]
    win.state.set_selection(ids)
    return ids


def entries(menu):
    return [a.text() for a in menu.actions() if a.text()]


def test_actions_disabled_without_selection_enabled_with(dwin):
    assert not any(getattr(dwin, a).isEnabled() for a in ACTIONS)
    assert dwin.act_duplicates.isEnabled()
    pick(dwin)
    assert all(getattr(dwin, a).isEnabled() for a in ACTIONS)
    pick(dwin, 2)
    assert not dwin.act_similar.isEnabled() and dwin.act_shopping.isEnabled()


def test_actions_call_modules(dwin, monkeypatch):
    calls = {}
    for mod, name in ((workflow_actions, "add_to_queue"), (workflow_actions, "open_mark_embroidered"),
                      (out_actions, "open_shopping_list"), (out_actions, "save_workshop_sheet"),
                      (catalogue_actions, "show_similar"), (catalogue_actions, "open_duplicates")):
        # renvoie 1 : add_to_queue renvoie un nombre (passé à trn)
        monkeypatch.setattr(mod, name, lambda *a, _n=name, **k: calls.setdefault(_n, (a, k)) and 1)
    ids = pick(dwin, 2)
    dwin.act_queue.trigger()
    assert calls["add_to_queue"][0][1] == ids
    dwin.act_embroidered.trigger()
    assert calls["open_mark_embroidered"][0][2] == ids
    dwin.act_shopping.trigger()
    assert calls["open_shopping_list"][0][2] == ids
    dwin.act_workshop.trigger()
    assert [m.id for m in calls["save_workshop_sheet"][0][2]] == ids
    one = pick(dwin)[0]
    dwin.act_similar.trigger()
    assert calls["show_similar"][0][2] == one


def test_queue_toggle_label_and_toast(dwin):
    ids = pick(dwin, 2)
    assert dwin.act_queue.text() == "Ajouter à la file À broder"
    dwin.act_queue.trigger()
    assert workflow_actions.in_queue(dwin._ctx, ids[0])
    assert dwin.act_queue.text() == "Retirer de la file À broder"
    dwin.act_queue.trigger()
    assert not workflow_actions.in_queue(dwin._ctx, ids[0])


def test_send_queue_requested_keeps_order(dwin, monkeypatch):
    monkeypatch.setattr(SendDialog, "show", lambda self: None)
    ids = [m.id for m in dwin.grid.motifs.rows[:3]][::-1]
    dwin.activity.send_queue_requested.emit(ids)
    dlg = dwin.send_dialog
    assert isinstance(dlg, SendDialog)
    assert [p.source.pattern_id for p in dlg.plan] == ids
    dlg.close()


def test_collections_block_filters_grid(dwin):
    sec = dwin.left_panel.sections["collections"]
    assert sec.measure == dwin.collections_panel.content_height
    ids = pick(dwin, 2)
    cid = CollectionRepo(dwin._ctx.db).create("Hiver").id
    dwin.collections_panel.add_motifs(cid, ids)
    dwin.collections_panel.item_for(cid).setSelected(True)
    assert dwin.state.scope == "collection"
    assert dwin._scope.kind == "collection" and dwin.effective_view() == "list"


def test_similar_sets_pill(dwin, monkeypatch):
    ids = pick(dwin)
    monkeypatch.setattr("core.similar.similar_in_library", lambda db, pid: [ids[0]])
    dwin.act_similar.trigger()
    qtbot_wait(dwin)
    assert dwin.state.scope == "similar"
    assert "Motifs comme" in dwin.filter_bar.nav_pill.text()


def qtbot_wait(win):
    from PySide6.QtTest import QTest
    for _ in range(50):
        if win.state.scope == "similar":
            break
        QTest.qWait(50)


def test_grid_and_motif_menus_order(dwin):
    pick(dwin)
    menu = dwin.build_grid_menu()
    names = entries(menu)
    want = ["Broder", ("Envoyer vers la machine", "Convertir puis envoyer"), dwin.act_queue.text(), "Marquer comme brodé…",       # groupes par usage
            "Ranger", "Ajouter aux favoris", "Ajouter à une collection", "Motifs comme celui-ci",
            "Préparer", "Liste de courses de fils…", "Fiche atelier PDF…",
            "Partager", "Copier sur clé USB", "Autres partages",
            "Retirer du catalogue", "Mettre à la corbeille…", "Tout sélectionner dans la grille"]
    pos = [next(i for i, n in enumerate(names) if n.startswith(w)) for w in want]
    assert pos == sorted(pos) and names[-1] == "Tout sélectionner dans la grille"
    heads = {"Broder", "Ranger", "Préparer", "Partager"}
    items = [a for a in menu.actions() if a.text() and a.text() not in heads]
    assert all(not a.icon().isNull() for a in items), [a.text() for a in items if a.icon().isNull()]   # une icône partout
    acts = menu.actions()
    trash = next(i for i, a in enumerate(acts) if a.text() == "Mettre à la corbeille…")
    assert acts[trash - 2].isSeparator() and acts[trash + 1].isSeparator()                  # suppressions à part, en bas
    dwin.menu_motif.aboutToShow.emit()
    motif = entries(dwin.menu_motif)
    assert "Ajouter à une collection" in motif
    assert motif.index("Motifs comme celui-ci") < motif.index("Ajouter à une collection") \
        < motif.index("Liste de courses de fils…")
    assert motif[-1] == "Rechercher les doublons…"
    dwin.menu_motif.aboutToShow.emit()               # pas de doublon d'entrées à la réouverture
    assert entries(dwin.menu_motif).count("Ajouter à une collection") == 1


def test_duplicates_action_refreshes(dwin, monkeypatch):
    seen = []
    monkeypatch.setattr(dwin, "_rebuild_tree", lambda: seen.append(1))
    dwin.act_duplicates.trigger()
    from ui.widgets.duplicates_dialog import DuplicatesDialog
    dlg = dwin.findChildren(DuplicatesDialog)[-1]
    dlg.changed.emit()
    assert seen
    dlg.reject()


def test_send_rows_fit_once_columns_are_laid_out(dwin, monkeypatch, qtbot):
    from ui.widgets import send_dialog as sd
    monkeypatch.setattr(SendDialog, "show", lambda self: None)
    dwin.activity.send_queue_requested.emit([m.id for m in dwin.grid.motifs.rows[:3]])
    dlg = dwin.send_dialog
    sd.SendDialog.__bases__[0].show(dlg)
    qtbot.wait(100)
    shown = [dlg.table.rowHeight(r) for r in range(dlg.table.rowCount())]
    sd._pad_rows(dlg.table)                  # hauteurs recalculées sur les largeurs finales : rien ne doit changer
    assert shown == [dlg.table.rowHeight(r) for r in range(dlg.table.rowCount())]
    dlg.close()
