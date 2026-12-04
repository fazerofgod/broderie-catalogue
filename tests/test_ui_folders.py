"""Vue par dossiers : arbre, navigation, rendu des tambours, contraste, arrêt propre."""
import math
import threading
import time

import pyembroidery
import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel, QToolButton

from tests.test_ui_window import audit
from ui import folder_query as fq
from ui import hoop_cover as hc
from ui import style
from ui.catalogue_query import Scope
from ui.main_window import MainWindow
from ui.widgets import folder_view as fv


def ok(cond):
    return lambda: bool(cond())


# --- données de test --------------------------------------------------------------------------
def make_exp(path, seed: int, n: int | None = None) -> None:
    """Vrai petit .exp (pyembroidery) ; `seed` distingue le contenu, et la taille croît avec lui."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    count = n or 30 + 10 * seed
    for i in range(count):
        if i == count // 2:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        pat.add_stitch_absolute(pyembroidery.STITCH, 150 * math.cos(i / 5 + seed),
                                150 * math.sin(i * 0.7 + seed))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


@pytest.fixture
def fonds(tmp_path):
    root = tmp_path / "fonds"
    make_exp(root / "Papillons" / "p1.exp", 1)
    (root / "Papillons" / "p1_copie.exp").write_bytes((root / "Papillons" / "p1.exp").read_bytes())
    make_exp(root / "Papillons" / "p2.exp", 5)
    make_exp(root / "Papillons" / "Ete" / "e1.exp", 2)
    make_exp(root / "Chaine" / "Niveau2" / "Niveau3" / "deep.exp", 3)
    for i, name in enumerate(("Motif 2", "Motif 10", "Motif 1")):
        make_exp(root / "Noel" / f"{name}.exp", 10 + i)
    make_exp(root / "étoiles" / "s1.exp", 20)
    make_exp(root / "Zèbres" / "z1.exp", 21)
    make_exp(root / "_divers" / "d1.exp", 22)
    make_exp(root / "racine.exp", 23)
    return root


@pytest.fixture
def fwin(qtbot, ctx):
    ctx.settings.set("view_mode", "folders")     # la vue Dossiers est accessible via Présentation
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1100, 700)
    w.show()
    return w


def reindex(qtbot, ctx):
    before = ctx.indexing.last_result
    ctx.indexing.start()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result is not before),
                    timeout=10000)
    qtbot.wait(20)


def index_fonds(qtbot, ctx, fonds):
    ctx.folders.add(fonds)
    reindex(qtbot, ctx)


def labels(view):
    return [e.label for e in view.entries()]


def row_of(view, label):
    return next(i for i, e in enumerate(view.entries()) if e.label == label)


def tile_center(view, row):
    view.list.doItemsLayout()
    return view.list.visualRect(view.model.index(row)).center()


def dclick(qtbot, view, row):
    pos = tile_center(view, row)
    qtbot.mouseClick(view.list.viewport(), Qt.MouseButton.LeftButton, pos=pos)    # QTest : un clic
    qtbot.mouseDClick(view.list.viewport(), Qt.MouseButton.LeftButton, pos=pos)   # précède le double-clic


def open_dir(qtbot, view, label):
    dclick(qtbot, view, row_of(view, label))


# --- arbre (sans widgets) -------------------------------------------------------------------------
def rows(*items, src="/s", fid=1):
    # (rel, size, pid)
    return [(fid, rel, size, pid, f"sha{pid}", src) for rel, size, pid in items]


def test_tree_counts_distinct_and_direct_patterns(qtbot, ctx, fonds):
    index_fonds(qtbot, ctx, fonds)
    tree = fq.load_tree(ctx.db)
    root = tree.root
    assert root.is_source and root.name == "fonds"
    pap = next(d for d in root.dirs if d.name == "Papillons")
    assert len(pap.patterns) == 2                     # p1 et sa copie exacte : une seule tuile
    assert pap.count == 3                             # p1(+copie), p2, e1
    assert [d.name for d in pap.dirs] == ["Ete"]
    assert root.count == 11                           # 12 fichiers, 11 motifs distincts
    assert [p.name for p in root.patterns] == ["racine"]


def test_only_dirs_with_patterns_appear(qtbot, ctx, tmp_path):
    base = tmp_path / "src"
    (base / "vide" / "encore_vide").mkdir(parents=True)
    make_exp(base / "plein" / "x.exp", 1)
    ctx.folders.add(base)
    reindex(qtbot, ctx)
    assert [d.name for d in fq.load_tree(ctx.db).root.dirs] == ["plein"]


def test_condensed_chain(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    entry = view.entries()[row_of(view, "Chaine")]
    assert entry.node.name == "Niveau3"               # l'ouverture mène au bout de la chaîne
    assert entry.tooltip == "Chaine/Niveau2/Niveau3"
    assert entry.counter == "1 motif" and entry.subdirs == 0
    open_dir(qtbot, view, "Chaine")
    assert view.location.name == "Niveau3"
    segs = view.location.breadcrumb()
    assert [s[0] for s in segs] == ["fonds", "Chaine"]      # une seule étape pour la chaîne
    assert segs[-1][1] == "Chaine/Niveau2/Niveau3"
    view.go_parent()
    assert view.location.is_source
    assert view.current_entry().label == "Chaine"     # on resélectionne le dossier dont on vient


def test_labels_and_natural_sort():
    assert fq.display_label("  Mes_Fleurs_ ") == "Mes Fleurs"
    assert fq.display_label("___") == "___"
    names = ["Zèbre", "étoile", "_divers", "Motif 10", "Motif 2", "animal", "Éclair", "Motif 1"]
    assert sorted(names, key=fq.sort_key) == [
        "animal", "Éclair", "étoile", "Motif 1", "Motif 2", "Motif 10", "Zèbre", "_divers"]


def test_count_text_plurals():
    assert fq.count_text(1, 0) == "1 motif"
    assert fq.count_text(12, 3) == "12 motifs · 3 dossiers"
    assert fq.count_text(1, 1) == "1 motif · 1 dossier"


def test_stable_hue_is_deterministic():
    assert fq.stable_hue("/a/b") == fq.stable_hue("/a/b")
    assert fq.stable_hue("/a/b") != fq.stable_hue("/a/c")
    assert 0 <= fq.stable_hue("x") < 1


def test_cover_selection(monkeypatch):
    cap = fq.COVER_CAP
    tree = fq.build_tree(rows(("d/a.exp", 1000, 1), ("d/b.exp", 3000, 2), ("d/sub/c.exp", 9000, 3),
                              ("e/sub/f.exp", 2000, 4), ("e/sub/g.exp", 7000, 5)))
    d = tree.find((1, "d"))
    assert d.cover_entry.name == "b"                  # le plus gros des motifs directs
    assert tree.find((1, "e")).cover_entry.name == "g"       # sinon parmi les descendants
    big = fq.build_tree(rows(("x/a.exp", cap + 10, 1), ("x/b.exp", cap + 5, 2), ("x/c.exp", cap, 3)))
    assert big.find((1, "x")).cover_entry.name == "c"        # plafond : le plus gros sous 400 Ko
    over = fq.build_tree(rows(("x/a.exp", cap + 10, 1), ("x/b.exp", cap + 5, 2)))
    assert over.find((1, "x")).cover_entry.name == "b"       # tout dépasse : le plus petit
    twin = fq.build_tree(rows(("x/b.exp", 5, 1), ("x/a.exp", 5, 2)))
    assert twin.find((1, "x")).cover_entry.name == "a"       # égalité : ordre stable (chemin)


def test_root_single_vs_multiple_sources():
    one = fq.build_tree(rows(("a/x.exp", 1, 1), src="/src/un"))
    assert one.root.is_source and not one.root.virtual and one.root.name == "un"
    two = fq.build_tree(rows(("a/x.exp", 1, 1), src="/src/un", fid=1)
                        + rows(("b/y.exp", 1, 2), src="/src/deux", fid=2))
    assert two.root.virtual and two.root.name == "Tous"
    assert [d.name for d in two.root.dirs] == ["deux", "un"] and two.root.count == 2
    assert [d.is_source for d in two.root.dirs] == [True, True]
    assert two.nearest((9, "zz/yy")) is two.root
    assert two.nearest((1, "a/disparu/profond")).key == (1, "a")


def test_scope_folder_shows_that_source_only(qtbot, ctx, fonds, tmp_path):
    other = tmp_path / "autre"
    make_exp(other / "o" / "o.exp", 40)
    ctx.folders.add(fonds)
    ctx.folders.add(other)
    reindex(qtbot, ctx)
    full = fq.load_tree(ctx.db)
    assert full.root.virtual and len(full.root.dirs) == 2
    fid = next(f.id for f in ctx.folders.list() if f.path.endswith("autre"))
    one = fq.load_tree(ctx.db, Scope("folder", fid))
    assert one.root.is_source and one.root.name == "autre" and one.root.count == 1


# --- vue : navigation ------------------------------------------------------------------------------
def test_default_mode_and_initial_content(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    assert fwin.center.currentIndex() == 2
    assert fwin.act_view_folders.isChecked() and not fwin.act_view_list.isChecked()
    view = fwin.folder_view
    assert labels(view) == ["Chaine", "étoiles", "Noel", "Papillons", "Zèbres", "divers", "racine"]
    kinds = [e.kind for e in view.entries()]
    assert kinds == ["dir"] * 6 + ["pattern"]         # dossiers d'abord, puis motifs
    assert view.total_label.text() == "11 motifs"
    assert view.breadcrumb.last.text() == "fonds"
    pap = view.entries()[row_of(view, "Papillons")]
    assert pap.counter == "3 motifs · 1 dossier" and pap.stacked
    assert not view.entries()[row_of(view, "Noel")].stacked
    assert view.entries()[row_of(view, "divers")].tooltip == "_divers"   # vrai nom en info-bulle


def test_mouse_navigation_and_double_click_on_pattern(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    qtbot.mouseClick(view.list.viewport(), Qt.MouseButton.LeftButton,
                     pos=tile_center(view, row_of(view, "Noel")))
    assert view.current_entry().label == "Noel" and view.location.is_source   # clic = sélection
    open_dir(qtbot, view, "Papillons")
    assert view.location.name == "Papillons"
    assert labels(view) == ["Ete", "p1", "p2"]
    row = row_of(view, "p1")
    dclick(qtbot, view, row)
    assert view.location.name == "Papillons"          # double-clic sur un motif : rien
    assert view.total_label.text() == "3 motifs"


def test_keyboard_navigation_and_type_ahead(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    view.list.setFocus()
    qtbot.keyClicks(view.list, "pap")                 # type-ahead sur le libellé
    assert view.current_entry().label == "Papillons"
    qtbot.keyClick(view.list, Qt.Key.Key_Return)
    assert view.location.name == "Papillons"
    assert view.current_entry().label == "Ete"
    qtbot.keyClick(view.list, Qt.Key.Key_Up, Qt.KeyboardModifier.ControlModifier)   # Cmd+Haut
    assert view.location.is_source and view.current_entry().label == "Papillons"
    qtbot.keyClick(view.list, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)  # Cmd+Bas
    assert view.location.name == "Papillons"
    qtbot.keyClick(view.list, Qt.Key.Key_Return)      # Entrée sur le sous-dossier Ete
    assert view.location.name == "Ete" and labels(view) == ["e1"]
    qtbot.keyClick(view.list, Qt.Key.Key_Return)      # sur un motif : rien
    assert view.location.name == "Ete"
    assert fwin.act_parent.isEnabled()
    fwin.act_parent.trigger()
    assert view.location.name == "Papillons"


def test_breadcrumb_navigation_and_labels(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    assert not fwin.act_parent.isEnabled()
    open_dir(qtbot, view, "Papillons")
    open_dir(qtbot, view, "Ete")
    assert fwin.act_parent.isEnabled()
    bar = view.breadcrumb
    assert [b.text() for b in bar.buttons] == ["fonds", "Papillons"]
    assert bar.last.text() == "Ete" and bar.last.font().bold() and not isinstance(bar.last, QToolButton)
    assert all(b.accessibleName().startswith("Aller au dossier") for b in bar.buttons)
    bar.buttons[0].click()
    assert view.location.is_source
    assert view.current_entry().label == "Papillons"  # resélection depuis le fil d'Ariane
    assert not fwin.act_parent.isEnabled()


def test_breadcrumb_collapses_when_narrow(qtbot, ctx, tmp_path, fwin):
    base = tmp_path / "profond"
    cur = base
    for i in range(1, 6):
        cur = cur / f"Dossier_numero_{i}_au_nom_assez_long"
        make_exp(cur / f"m{i}.exp", i)
    ctx.folders.add(base)
    reindex(qtbot, ctx)
    view = fwin.folder_view
    for i in range(1, 6):
        view.navigate_to(view.entries()[0].node)
    assert view.location.name.startswith("Dossier_numero_5")
    bar = view.breadcrumb
    bar.resize(280, bar.height())
    bar._rebuild()
    assert bar.overflow is not None and bar.hidden
    assert bar.overflow.accessibleName() and [a.text() for a in bar.overflow.menu().actions()]
    assert bar.buttons[0].text() == "profond" and bar.last.text().startswith("Dossier")
    target = bar.hidden[0][2]
    bar.overflow.menu().actions()[0].trigger()
    assert view.location is target
    bar.resize(4000, bar.height())
    bar._rebuild()
    assert bar.overflow is None


def test_accessibility_texts(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    role = Qt.ItemDataRole.AccessibleTextRole
    idx = view.model.index(row_of(view, "Papillons"))
    assert idx.data(role) == "Dossier Papillons, 3 motifs, 1 dossier"
    assert view.model.index(row_of(view, "Noel")).data(role) == "Dossier Noel, 3 motifs"
    assert view.model.index(row_of(view, "racine")).data(role) == "Motif racine, formats EXP"
    assert view.list.accessibleName() and view.total_label.accessibleName() == "Total du dossier : 11 motifs"
    assert audit(fwin) == []


# --- intégration fenêtre -------------------------------------------------------------------------------
def test_view_mode_persistence_and_actions(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    assert fwin.act_view_folders.shortcut().toString() == "Ctrl+1"
    assert fwin.act_view_list.shortcut().toString() == "Ctrl+2"
    assert fwin.act_parent.shortcut().toString() == "Ctrl+Up"
    view_act = next(a for a in fwin.menuBar().actions() if a.text() == "Présentation")
    view_menu = view_act.menu()  # garder l'action : PySide6 6.7 invalide le sous-menu quand elle disparaît
    assert {fwin.act_view_folders, fwin.act_view_list, fwin.act_parent} <= set(view_menu.actions())
    assert fwin.act_view_folders.isCheckable() and fwin.view_group.isExclusive()
    fwin.act_view_list.trigger()
    assert ctx.settings.get("view_mode") == "list" and fwin.center.currentIndex() == 1
    assert fwin.act_view_list.isChecked() and not fwin.act_view_folders.isChecked()
    w2 = MainWindow(ctx)
    qtbot.addWidget(w2)
    assert w2.center.currentIndex() == 1 and w2.view_preference() == "list"
    fwin.act_view_folders.trigger()
    assert ctx.settings.get("view_mode") == "folders" and fwin.center.currentIndex() == 2


def test_favorites_and_recents_force_list_but_keep_preference(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    ctx.db.connection().execute("UPDATE pattern SET favorite=1 WHERE id IN (SELECT id FROM pattern LIMIT 2)")
    lib = fwin.library
    lib.setCurrentItem(lib.fav_item)
    assert fwin.center.currentIndex() == 1 and not fwin.act_view_folders.isEnabled()
    assert fwin.act_view_list.isChecked()
    assert ctx.settings.get("view_mode", "folders") == "folders" and fwin.view_preference() == "folders"
    lib.setCurrentItem(lib.recent_item)
    assert fwin.center.currentIndex() == 1 and not fwin.act_view_folders.isEnabled()
    lib.setCurrentItem(lib.all_item)
    assert fwin.center.currentIndex() == 2 and fwin.act_view_folders.isEnabled()
    assert fwin.act_view_folders.isChecked()


def test_sidebar_source_scope_enters_that_source(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    fwin.sidebar.setCurrentItem(fwin.sidebar.topLevelItem(0))
    assert fwin.center.currentIndex() == 2 and fwin.folder_view.location.is_source


def test_empty_page_stays_priority_and_empty_folder_invite(qtbot, ctx, tmp_path, fwin, monkeypatch):
    assert fwin.center.currentIndex() == 0            # aucun dossier source
    vide = tmp_path / "rien"
    vide.mkdir()
    ctx.folders.add(vide)
    fwin.reload()
    view = fwin.folder_view
    assert fwin.center.currentIndex() == 2 and view.is_empty
    assert view.empty_btn.text() == "Lancer l'indexation" and "indexé" in view.empty_label.text()
    calls = []
    monkeypatch.setattr(ctx.indexing, "start", lambda *a, **k: calls.append(1))
    view.empty_btn.click()
    assert calls == [1]
    for f in ctx.folders.list():
        ctx.folders.remove(f.id)
    fwin.reload()
    assert fwin.center.currentIndex() == 0


def test_position_kept_after_reload_or_nearest_ancestor(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    open_dir(qtbot, view, "Papillons")
    open_dir(qtbot, view, "Ete")
    make_exp(fonds / "Papillons" / "Ete" / "nouveau.exp", 30)
    reindex(qtbot, ctx)
    assert view.location.key[1] == "Papillons/Ete" and labels(view) == ["e1", "nouveau"]
    assert fwin.center.currentIndex() == 2
    for p in (fonds / "Papillons" / "Ete").iterdir():
        p.unlink()
    (fonds / "Papillons" / "Ete").rmdir()
    reindex(qtbot, ctx)
    assert view.location.key[1] == "Papillons"        # ancêtre existant le plus proche
    assert view.breadcrumb.last.text() == "Papillons"


# --- rendu -----------------------------------------------------------------------------------------------
def light_dark_themes(qapp):
    light = QPalette(qapp.palette())
    light.setColor(QPalette.ColorRole.Base, QColor.fromRgb(255, 255, 255))
    light.setColor(QPalette.ColorRole.Window, QColor.fromRgb(236, 236, 236))
    light.setColor(QPalette.ColorRole.WindowText, QColor.fromRgb(0, 0, 0))
    dark = QPalette(qapp.palette())
    dark.setColor(QPalette.ColorRole.Base, QColor.fromRgb(30, 30, 30))
    dark.setColor(QPalette.ColorRole.Window, QColor.fromRgb(40, 40, 40))
    dark.setColor(QPalette.ColorRole.WindowText, QColor.fromRgb(235, 235, 235))
    dark.setColor(QPalette.ColorRole.Mid, QColor.fromRgb(110, 110, 110))
    dark.setColor(QPalette.ColorRole.Dark, QColor.fromRgb(20, 20, 20))
    return {"clair": light, "sombre": dark}


@pytest.mark.parametrize("mode", ["clair", "sombre"])
def test_thread_contrast_against_fabric(qapp, mode):
    pal = light_dark_themes(qapp)[mode]
    theme = hc.Theme.from_palette(pal)
    assert theme.dark == (mode == "sombre")
    fabric = pal.color(QPalette.ColorRole.Base)
    for h in range(0, 100, 5):
        colors = hc.thread_colors(h / 100, theme, 8)
        assert len({c.rgb() for c in colors}) > 1                   # variation de luminosité
        for c in colors:
            assert style.contrast_ratio(c, fabric) >= 3.0, (h, c.name())


@pytest.mark.parametrize("mode", ["clair", "sombre"])
def test_counter_and_total_contrast(qtbot, ctx, qapp, fonds, fwin, mode):
    index_fonds(qtbot, ctx, fonds)
    pal = light_dark_themes(qapp)[mode]
    base, window = pal.color(QPalette.ColorRole.Base), pal.color(QPalette.ColorRole.Window)
    counter = fv.FolderDelegate.counter_color(pal, selected=False)
    assert counter.alphaF() >= 0.65
    assert style.contrast_ratio(style.composite(counter, base), base) >= 4.5
    view = fwin.folder_view
    view.setPalette(pal)                                            # le compteur suit la palette
    qapp.processEvents()
    total = view.total_label.palette().color(QPalette.ColorRole.WindowText)
    assert total.alphaF() >= 0.65
    assert style.contrast_ratio(style.composite(total, window), window) >= 4.5
    ph = pal.color(QPalette.ColorRole.PlaceholderText)              # témoin : ce rôle n'est pas utilisé
    assert counter.rgba() != ph.rgba()


def test_pyembroidery_render_draws_thread(qapp, tmp_path):
    f = tmp_path / "a.exp"
    make_exp(f, 4)
    theme = hc.Theme.from_palette(qapp.palette())
    spec = hc.CoverSpec("folder", str(f), "sha", 0.3, 148, 2.0, True, theme)
    img = hc.render_cover(spec)
    assert img.width() == 296 and img.devicePixelRatio() == 2.0
    blank = hc.blank_cover(spec)
    assert img != blank
    tile = hc.render_cover(hc.CoverSpec("pattern", str(f), "sha", 0.3, 148, 1.0, False, theme))
    assert not tile.isNull() and tile.width() == 148
    blocks = hc.read_blocks(str(f))
    assert len(blocks) == 2                           # un changement de couleur : deux blocs


def test_stacked_hoop_only_when_subfolders(qapp):
    theme = hc.Theme.from_palette(qapp.palette())
    a = hc.blank_cover(hc.CoverSpec("folder", "", "", 0.3, 148, 1.0, True, theme))
    b = hc.blank_cover(hc.CoverSpec("folder", "", "", 0.3, 148, 1.0, False, theme))
    assert a != b


def test_decimation_caps_points(tmp_path, monkeypatch):
    f = tmp_path / "gros.exp"
    make_exp(f, 1, n=20000)
    blocks = hc.read_blocks(str(f))
    assert sum(len(r) for b in blocks for r in b) <= hc.MAX_SEGMENTS + 4


def test_unreadable_or_missing_file_gives_blank_with_sign(qapp, tmp_path):
    theme = hc.Theme.from_palette(qapp.palette())
    bad = tmp_path / "bad.exp"
    bad.write_bytes(b"\x00\x01")
    for path in (str(bad), str(tmp_path / "absent.exp"), str(tmp_path)):
        spec = hc.CoverSpec("folder", path, "s", 0.1, 148, 1.0, False, theme)
        img = hc.render_cover(spec)                   # jamais d'exception
        assert img is not None and img == hc.blank_cover(spec, missing=True)
        assert img != hc.blank_cover(spec)            # signe discret présent
    assert hc.read_blocks(str(bad)) is None


def test_unreadable_pattern_in_view(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    (fonds / "racine.exp").write_bytes(b"\x00")       # illisible (contenu invalide), toujours indexé
    view = fwin.folder_view
    view.list.viewport().repaint()
    qtbot.wait(300)                                   # laisse les rendus se terminer sans erreur
    assert view.is_empty is False and view.loader.cache_size >= 1


def test_lazy_loading_concurrency_and_cache(qtbot, ctx, qapp, tmp_path):
    theme = hc.Theme.from_palette(qapp.palette())
    files = []
    for i in range(6):
        f = tmp_path / f"m{i}.exp"
        make_exp(f, i)
        files.append(f)
    loader = hc.CoverLoader(ctx.runner, capacity=4)
    lock, state = threading.Lock(), {"now": 0, "max": 0, "calls": 0}

    def slow(spec, cancel=None):
        with lock:
            state["now"] += 1
            state["calls"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.05)
        try:
            return hc.render_cover(spec, cancel)
        finally:
            with lock:
                state["now"] -= 1

    loader.render_fn = slow
    specs = [hc.CoverSpec("folder", str(f), f"s{i}", 0.2, 96, 1.0, False, theme)
             for i, f in enumerate(files)]
    blank = loader.pixmap(specs[0])                   # tambour vide immédiat
    assert not blank.isNull() and loader.cache_size == 0
    for s in specs:
        loader.pixmap(s)
        loader.pixmap(s)                              # pas de doublon en file
    qtbot.waitUntil(ok(lambda: state["calls"] == 6 and loader.running == 0), timeout=5000)
    assert state["max"] <= 2
    assert loader.cache_size == 4                     # LRU borné
    assert loader.cached(specs[5].key) is not None and loader.cached(specs[0].key) is None
    loader.close()


def test_stale_results_ignored_and_queue_pruned(qtbot, ctx, qapp, tmp_path):
    theme = hc.Theme.from_palette(qapp.palette())
    f = tmp_path / "a.exp"
    make_exp(f, 1)
    loader = hc.CoverLoader(ctx.runner)
    gate = threading.Event()

    def blocked(spec, cancel=None):
        gate.wait(2)
        return hc.render_cover(spec)

    loader.render_fn = blocked
    s1 = hc.CoverSpec("folder", str(f), "a", 0.2, 96, 1.0, False, theme)
    loader.pixmap(s1)
    loader.clear()                                    # changement de palette : génération périmée
    gate.set()
    qtbot.waitUntil(ok(lambda: loader.running == 0), timeout=3000)
    qtbot.wait(50)
    assert loader.cache_size == 0                     # résultat périmé ignoré
    # file élaguée : seules les tuiles visibles restent
    gate.clear()
    keys = []
    for i in range(5):
        s = hc.CoverSpec("folder", str(f), f"k{i}", 0.2, 96, 1.0, False, theme)
        keys.append(s.key)
        loader.pixmap(s)
    loader.set_wanted({keys[1]})
    gate.set()
    qtbot.waitUntil(ok(lambda: loader.running == 0), timeout=3000)
    qtbot.wait(50)
    done = {k for k in keys if loader.cached(k) is not None}
    assert keys[1] in done and len(done) <= 3         # au plus 2 déjà lancés + la tuile voulue
    loader.close()


def test_palette_change_regenerates_covers(qtbot, ctx, qapp, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    view.list.viewport().repaint()
    qtbot.waitUntil(ok(lambda: view.loader.cache_size > 0), timeout=5000)
    view.setPalette(light_dark_themes(qapp)["sombre"])
    assert view._theme.dark and view.loader.cache_size == 0
    view.list.viewport().repaint()
    qtbot.waitUntil(ok(lambda: view.loader.cache_size > 0), timeout=5000)
    assert all(k[5][0] == view._theme.fabric for k in view.loader._cache)


def test_covers_load_for_visible_tiles(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    view = fwin.folder_view
    view.list.viewport().repaint()
    qtbot.waitUntil(ok(lambda: view.loader.cache_size >= 5), timeout=5000)
    e = view.entries()[row_of(view, "Papillons")]
    assert view.loader.cached(view.spec_for(e, view.list.devicePixelRatioF()).key) is not None


def test_conformity_with_folder_view(qtbot, ctx, fonds, fwin):
    index_fonds(qtbot, ctx, fonds)
    assert audit(fwin) == []
    assert audit(fwin.folder_view) == []
    for lab in fwin.folder_view.findChildren(QLabel):
        assert lab.font().pointSizeF() >= 11


def test_tile_text_metrics_and_elision(qtbot, ctx, qapp):
    f = fv.FolderDelegate.name_font(qapp.font())
    assert f.pointSizeF() == 13.0 and f.weight() == f.Weight.DemiBold
    assert fv.FolderDelegate.count_font(qapp.font()).pointSizeF() >= 11
    lines = fv.wrap_elide("Un très long nom de dossier de broderie qui ne tient jamais sur deux lignes "
                          "du tout, vraiment", f, 150, 2)
    assert len(lines) == 2 and lines[1].endswith("…")
    assert fv.wrap_elide("Court", f, 150, 2) == ["Court"]


# --- arrêt propre ----------------------------------------------------------------------------------------------
def test_clean_shutdown_during_render(qtbot, ctx, fonds, fwin, monkeypatch):
    index_fonds(qtbot, ctx, fonds)
    real = hc._read_pattern

    def slow(path):
        time.sleep(0.4)
        return real(path)

    monkeypatch.setattr(hc, "_read_pattern", slow)
    view = fwin.folder_view
    view.loader.clear()                               # force de nouveaux rendus (lents)
    view.list.viewport().repaint()
    qtbot.waitUntil(ok(lambda: view.loader.running > 0), timeout=3000)
    t0 = time.monotonic()
    ctx.shutdown()
    assert time.monotonic() - t0 < 4.0
    assert ctx.runner.pool.activeThreadCount() == 0
    ctx.shutdown()                                    # idempotent
    qtbot.wait(100)
    view.list.viewport().repaint()                    # après l'arrêt : aucun nouveau rendu, aucune exception
    qtbot.wait(50)
    assert view.loader.running == 0


@pytest.mark.parametrize("dark", [False, True])
def test_hoop_ring_stays_visible_on_fabric(dark):
    """Palettes mesurées sur macOS : Mid est quasi identique à Base en sombre, l'anneau ne doit pas l'utiliser."""
    pal = QPalette()
    ink = QColor(255, 255, 255, 216) if dark else QColor(0, 0, 0, 216)
    pal.setColor(QPalette.ColorRole.Base, QColor("#171717" if dark else "#ffffff"))
    pal.setColor(QPalette.ColorRole.Mid, QColor("#151515" if dark else "#b6b6b6"))
    pal.setColor(QPalette.ColorRole.WindowText, ink)
    th = hc.Theme.from_palette(pal)
    fabric = QColor.fromRgba(th.fabric)
    assert style.contrast_ratio(QColor.fromRgba(th.ring), fabric) >= 1.9
    assert style.contrast_ratio(QColor.fromRgba(th.ring_inner), fabric) >= 3.0
