"""Atelier : registre de commandes (ui/atelier/commands.py) et menus de la fenêtre selon la page affichée."""
from core.atelier.digitize.params import KINDS
from tests.test_ui_atelier import make_pes
from tests.test_ui_atelier_lot6 import make_vector, needs_zigzag
from tests.test_ui_window import win  # noqa: F401  (fixture)
from ui.main_window import PAGE_ATELIER, PAGE_LIST


def menu(win, title):  # noqa: F811
    """Menu de l'Atelier de ce titre."""
    return next(m for m in win._atelier_menus if m.title() == title)


def shown(win):  # noqa: F811
    return [a.text() for a in win.menuBar().actions() if a.isVisible()]


def entries(m):
    return [a.text() for a in m.actions() if a.isVisible() and a.text()]


def walk(m):
    for a in m.actions():
        yield a
        if a.menu() is not None:
            yield from walk(a.menu())


def atelier_actions(win):  # noqa: F811
    return [a for m in win._atelier_menus for a in walk(m) if not a.isSeparator() and a.menu() is None]


def with_objects(page, tmp_path, n=2):
    page.open_path(make_pes(tmp_path / "f.pes"))
    objs = [make_vector(name=f"v{i}") for i in range(n)]
    page.doc.page.objects.extend(objs)
    page._reload()
    return objs


def test_barre_de_menus_selon_la_page(win):  # noqa: F811
    win.center.setCurrentIndex(PAGE_LIST)
    base = shown(win)
    assert not {"Atelier", "Objet", "Texte"} & set(base)
    win.center.setCurrentIndex(PAGE_ATELIER)
    assert shown(win) == ["Atelier", "Fichier", "Édition", "Objet", "Texte", "Présentation", "Fenêtre", "Aide"]
    win.center.setCurrentIndex(PAGE_LIST)
    assert shown(win) == base


def test_arbre_atelier(win):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    assert entries(menu(win, "Atelier")) == ["À propos de l'Atelier", "Paramètres…", "Vérifier les mises à jour…", "Quitter"]
    assert entries(menu(win, "Texte"))[0] == "Ajouter du texte…" and "Vectoriser" in entries(menu(win, "Texte"))
    obj = next(a for a in menu(win, "Objet").actions() if a.text() == "Type de point").menu()
    assert [a.text() for a in obj.actions()][:4] == ["Remplissage", "Satin", "Point droit", "Remplissage contour"]
    assert len([a for a in obj.actions() if a.data() != "stub"]) == len(KINDS)
    fichier = entries(menu(win, "Fichier"))
    assert fichier[:3] == ["Nouveau", "Ouvrir…", "Ouvrir l'élément récent"] and "Envoyer vers la machine…" in fichier
    assert [a.text() for a in next(a for a in menu(win, "Fichier").actions() if a.text() == "Exporter").menu().actions()][:5] == [
        "PES…", "DST…", "EXP…", "JEF…", "VP3…"]
    ed = entries(menu(win, "Édition"))
    assert ed[:2] == ["Annuler", "Rétablir"] and "Centrer dans le cadre" not in ed


def test_menus_hors_atelier_inchanges(win):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    win.center.setCurrentIndex(PAGE_LIST)
    cat = {m.title(): m for m in win._catalog_menus}
    assert entries(cat["Fichier"]) == [
        "Ajouter un dossier", "Retirer le dossier", "Rescanner les dossiers", "Tout rescanner", "Importer des motifs…", "Importer des dessins…",
        "Copier sur clé USB",
        "Enregistrer en PDF", "Imprimer le catalogue", "Paramètres…", "Quitter"]
    assert entries(cat["Édition"]) == ["Annuler la dernière action", "Rétablir l'action annulée", "Copier", "Rechercher", "Effacer les filtres", "Tout sélectionner dans la grille"]
    win.center.setCurrentIndex(PAGE_ATELIER)
    assert not win.act_find.isVisible() and not win.act_copy.isVisible() and not win.act_fav.isVisible()
    assert not win.act_undo.isVisible() and not win.act_redo.isVisible()      # une seule paire ⌘Z visible : celle de l'Atelier
    assert win.act_settings.isVisible() and win.act_zoom_in.isVisible() and win.act_quit.isVisible()
    win.center.setCurrentIndex(PAGE_LIST)
    assert win.act_find.isVisible() and win.act_copy.isVisible()


def test_barre_de_menus_integree_a_la_page(win):  # noqa: F811
    from PySide6.QtWidgets import QMenuBar
    win.center.setCurrentIndex(PAGE_ATELIER)
    bar = win.atelier.actions.menubar
    assert isinstance(bar, QMenuBar) and not bar.isNativeMenuBar() and win.atelier.actions.left.isAncestorOf(bar)
    assert not bar.isHidden() and bar.width() > 0                  # macOS masque une QMenuBar sans parent affiché
    titles = [a.text() for a in bar.actions()]
    assert titles == ["Fichier", "Édition", "Objet", "Texte", "Présentation", "Fenêtre", "Aide"]      # « Atelier » : barre globale seulement
    assert not any("ZigZag" in t for t in titles)
    leaves = lambda menus: [a for m in menus for a in walk(m) if not a.isSeparator() and a.menu() is None]      # noqa: E731
    mine = leaves(a.menu() for a in bar.actions())
    assert len(mine) > 150 and not any("ZigZag" in a.text() for a in mine)
    assert set(map(id, mine)) == set(map(id, leaves(win._atelier_menus[1:])))        # mêmes QAction que la barre globale


def test_aucun_zigzag_dans_les_menus(win):  # noqa: F811
    texts = [m.title() for m in win._atelier_menus] + [a.text() for a in atelier_actions(win)]
    assert len(texts) > 150
    assert not [t for t in texts if "ZigZag" in t] and not [t for t in texts if "recent" in t.lower()]


def test_aucun_raccourci_en_double_en_mode_atelier(win):  # noqa: F811
    from PySide6.QtGui import QKeySequence
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    seen: dict[str, str] = {}
    acts = list({id(a): a for a in atelier_actions(win) if a.isVisible()}.values())
    pairs = [(a.text(), s.toString()) for a in acts for s in a.shortcuts()] + [(n, sc.key().toString()) for n, sc in page.tool_shortcuts.items()]
    dup = []
    for name, key in pairs:
        if key in seen and not (key == "Ctrl+Y" and QKeySequence("Ctrl+Y") in QKeySequence.keyBindings(QKeySequence.StandardKey.Redo)):
            dup.append((key, seen[key], name))
        seen[key] = name
    assert not dup
    assert {"Ctrl+N", "Ctrl+O", "Ctrl+W", "Ctrl+Shift+P", "Ctrl+Y"} <= set(seen)


def test_menu_state_trois_cas(win, tmp_path):  # noqa: F811
    from ui.atelier.commands import menu_state
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    st = menu_state(page)                                          # document vide
    assert st["always"] and st["hasDocument"] and not st["hasSelection"] and not st["hasMultipleSelection"]
    assert not st["canUndo"] and not st["hasLockedObjects"] and not st["hasHiddenObjects"] and not st["hasEditableStitchesTarget"]
    a, b = with_objects(page, tmp_path)
    page.select([a])
    st = menu_state(page)
    assert st["hasSelection"] and not st["hasMultipleSelection"] and st["hasSelectedText"] and not st["hasSelectedPath"]
    assert st["hasEditableStitchesTarget"] and st["hasPointsOrSelection"] and not st["hasSatinSelection"]
    page.select([a, b])
    st = menu_state(page)
    assert st["hasMultipleSelection"] and not st["hasEditableStitchesTarget"] and not st["hasGroupSelection"]


def test_activation_en_direct(win, tmp_path):  # noqa: F811
    from ui.atelier import page as page_mod
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    page_mod.clipboard.clear()
    a, _b = with_objects(page, tmp_path)
    page.select([])
    assert not page.cmd["copy"].isEnabled() and not page.cmd["paste"].isEnabled() and not page.cmd["undo"].isEnabled()
    page.select([a])
    assert page.cmd["copy"].isEnabled() and not page.cmd["paste"].isEnabled()
    page.cmd["copy"].trigger()
    assert page.cmd["paste"].isEnabled()                           # sync après copy() : le presse-papiers n'a pas de signal
    page.cmd["paste"].trigger()
    assert page.cmd["undo"].isEnabled() and not page.cmd["redo"].isEnabled()
    page.cmd["undo"].trigger()
    assert page.cmd["redo"].isEnabled()
    page_mod.clipboard.clear()


def test_verrouiller_masquer_et_selection(win, tmp_path):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    a, b = with_objects(page, tmp_path)
    assert not page.cmd["unlock_all"].isEnabled() and not page.cmd["show_all"].isEnabled()
    page.select_all()
    assert len(page.selected()) == 3
    page.select([a])
    page.lock_selection()
    page.hide_selection()
    assert a.locked and not a.visible and page.cmd["unlock_all"].isEnabled() and page.cmd["show_all"].isEnabled()
    page.select([b])
    page.select_same_kind()
    assert page.selected() == [b]                                  # « a » est masqué et verrouillé : exclu
    page.unlock_all()
    page.show_all()
    assert not a.locked and a.visible and not page.cmd["unlock_all"].isEnabled()
    page.select_same_kind()
    assert {id(o) for o in page.selected()} == {id(a), id(b)}      # le fichier de points (« f ») n'est pas du même type
    page.select_none()
    assert not page.selected()
    for d in page.docs:
        d.dirty = False                                            # sinon la fermeture de la fenêtre de test attend une réponse


def test_coches_synchronisees(win):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    page.set_pref("grid", False)
    assert not page.cmd["grid"].isChecked() and page.cmd["unit_mm"].isChecked() and not page.cmd["unit_cm"].isChecked()
    page.set_pref("jumps", True)
    assert page.cmd["jumps"].isChecked()
    page.set_pref("density", True)
    assert page.cmd["density"].isChecked() and page.view.show_density
    page.set_pref("density", False)
    page.set_unit("cm")
    assert page.cmd["unit_cm"].isChecked() and not page.cmd["unit_mm"].isChecked()
    page.prefs["view_mode"] = "shapes"                             # changement hors du menu : sync reprend l'état réel, sans signal
    calls = []
    page.cmd["view_shapes"].toggled.connect(calls.append)
    page.cmd.sync()
    assert page.cmd["view_shapes"].isChecked() and not page.cmd["view_lines"].isChecked() and not calls
    page.cmd["unit_mm"].trigger()
    assert page.unit == "mm" and page.cmd["unit_mm"].isChecked()
    page.set_pref("grid", True)
    page.set_pref("jumps", False)
    page.prefs["view_mode"] = "lines"
    page._apply_prefs()


def test_stubs_toujours_desactives(win, tmp_path):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    with_objects(page, tmp_path)
    page.select_all()
    page.cmd.sync()
    stubs = [a for a in atelier_actions(win) if a.data() == "stub"]
    assert len(stubs) > 80 and not any(a.isEnabled() for a in stubs)
    assert not menu(win, "Fichier").actions()[2].isEnabled()       # « Ouvrir l'élément récent » : sous-menu sans contenu


def test_commande_declenche_la_methode_de_page(win, monkeypatch):  # noqa: F811
    called = []
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    monkeypatch.setattr(page, "lettering_dialog", lambda: called.append("lettering"))
    monkeypatch.setattr(page, "open_dialog", lambda: called.append("open"))
    from ui.atelier.commands import Commands
    page.cmd = Commands(page)                       # le registre lie les méthodes au moment de sa construction
    page.cmd["lettering"].trigger()
    page.cmd["open"].trigger()
    assert called == ["lettering", "open"]


@needs_zigzag
def test_activation_et_type_de_point(qtbot, win, tmp_path):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)        # une action masquée (page non affichée) est aussi désactivée
    page = win.atelier
    page.open_path(make_pes(tmp_path / "f.pes"))
    page.select([])
    assert not page.cmd["center"].isEnabled()
    obj = make_vector()
    page.doc.page.objects.append(obj)
    page._reload()
    page.select([obj])
    assert page.cmd["center"].isEnabled()
    page.cmd.kinds["satin"].trigger()
    qtbot.waitUntil(lambda: obj.source.params.kind == "satin", timeout=15000)       # recalcul en arrière-plan
    win.center.setCurrentIndex(PAGE_ATELIER)        # la boucle d'événements a ramené la fenêtre de test sur le catalogue
    assert obj.source.params.kind == "satin"
    assert page.cmd["undo"].isEnabled()
    page.cmd["undo"].trigger()
    assert page.doc.page.objects[-1].source.params.kind == "fill" and page.cmd["redo"].isEnabled()


def test_vue_3d_synchronisee(win):  # noqa: F811
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    act = page.cmd["view_thread"]
    act.setChecked(True)
    assert page.view.view_mode == "thread"
    page.cmd["view_lines"].setChecked(True)
    assert page.view.view_mode == "lines" and not act.isChecked()
    page.set_view_mode("thread")
    assert act.isChecked() and page.view.view_mode == "thread"


def test_raccourcis_types_de_point(win):  # noqa: F811
    page = win.atelier
    assert [page.cmd.kinds[k].shortcut().toString() for k in ("fill", "satin", "run", "contour")] == ["F", "S", "R", "C"]
