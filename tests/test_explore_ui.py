"""Explorer côté interface : liste Collection/Explorer, carte au survol, « + », favoris distants. Aucun accès réseau."""
from __future__ import annotations

import os
from datetime import date

import pytest
from PySide6.QtCore import Qt

from core import explore
from core.repos.motifs import MotifRepo
from core.repos.tags import TagRepo
from tests.test_explore import FakeSession, make_exp, make_zip
from ui.explore_actions import KEY_DL_DIR, KEY_FAVS, ExploreActions, download_dir
from ui.main_window import MainWindow
from ui.widgets.filter_bar import SEARCH_EXPLORE, SEARCH_LIBRARY
from ui.widgets.favorites_panel import REMOTE_BASE

RES = explore.Result("bunnycup", "bunnycup:Bunny", "Bunny", "https://www.bunnycup.com/free-embroidery-designs",
                     "https://www.bunnycup.com/t.jpg", "https://www.bunnycup.com/designs/free/Bunny.zip", "Perso",
                     images=("https://www.bunnycup.com/big.jpg",), tags=("lapin",), info="ZIP")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: (_ for _ in ()).throw(OSError("pas de réseau")))


def win(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def show(w, results):
    w.explore.results = {-(i + 1): r for i, r in enumerate(results)}
    from core.models import Motif
    w.state.show_rows([Motif(id=-(i + 1), sha256=r.key, title=r.title, format="") for i, r in enumerate(results)])


def test_dropdown_empties_and_restores_grid(qtbot, ctx):
    w = win(qtbot, ctx)
    fb = w.filter_bar
    assert fb.scope_btn.accessibleDescription() == "Collection" and not fb.scope_btn.isHidden()
    fb.scope_btn.menu().actions()[1].trigger()
    assert fb.search_scope == SEARCH_EXPLORE and w.state.explore and not w.grid.motifs.rows
    assert fb.scope_btn.accessibleDescription() == "Explorer" and "Entrée" in w.message_label.text()
    fb.scope_btn.menu().actions()[0].trigger()
    assert fb.search_scope == SEARCH_LIBRARY and not w.state.explore and fb.scope_btn.accessibleDescription() == "Collection"


def test_hover_shows_overlay_buttons_only(qtbot, ctx):
    w = win(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    show(w, [RES])
    h = w.explore_hover
    h._enter(-1)
    assert not h.overlay.isHidden() and not hasattr(h, "card")        # plus d'infobulle de détails
    h.hide()
    assert h.overlay.isHidden()


def folder(ctx, tmp_path):
    d = tmp_path / "lib"
    d.mkdir()
    ctx.folders.add(d)
    return d


def fake_zip(monkeypatch, files):
    sess = FakeSession({"Bunny.zip": make_zip(files)})
    monkeypatch.setattr(explore, "_new_session", lambda: sess)
    return sess


TODAY = date.today().isoformat()


def files_in(d):
    """Fichiers rangés sous `d/_external/{slug}-{id}/` (noms seuls)."""
    return sorted(f for _r, _d, fs in os.walk(d) for f in fs)


def test_add_downloads_indexes_and_tags(qtbot, ctx, tmp_path, monkeypatch):
    d = folder(ctx, tmp_path)
    exp = make_exp(tmp_path / "a.exp").read_bytes()
    fake_zip(monkeypatch, {"Bunny.exp": exp, "../evil.exp": exp, "readme.txt": b"x"})
    assert download_dir(ctx) == str(d)
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [42])
    assigned = []
    monkeypatch.setattr(TagRepo, "assign", lambda self, tag_id, ids: assigned.append((tag_id, list(ids))) or 1)
    said = []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    act.add_to_collection(RES, "joli lapin")
    qtbot.waitUntil(lambda: any("Ajouté à la collection" in s for s in said), timeout=5000)
    assert files_in(d) == [f"bunny_{TODAY}.exp"] and not (tmp_path / "evil.exp").exists()
    names = {t.name for t in TagRepo(ctx.db).list()} if hasattr(TagRepo, "list") else set()
    assert len(assigned) == 3 and (not names or {"Bunnycup", "lapin", "joli"} <= names)
    act.add_to_collection(RES)                                   # 2e ajout : rien n'est écrasé
    qtbot.waitUntil(lambda: files_in(d) == [f"bunny_{TODAY}-2.exp", f"bunny_{TODAY}.exp"], timeout=5000)


def test_add_without_direct_file_opens_page(qtbot, ctx, monkeypatch):
    opened, said = [], []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    monkeypatch.setattr(act, "open_page", opened.append)
    page = explore.Result("alice", "alice:1", "X", "https://www.alicebroderie.com/1-x.html", "", "")
    act.add_to_collection(page)
    assert opened == [page] and "Pas de téléchargement direct" in said[0]


def test_download_dir_setting_and_traversal_rejected(ctx, tmp_path):
    d = folder(ctx, tmp_path)
    ctx.settings.set(KEY_DL_DIR, str(tmp_path / "autre"))
    assert download_dir(ctx) == str(tmp_path / "autre")
    ctx.settings.set(KEY_DL_DIR, None)
    assert download_dir(ctx) == str(d)
    with pytest.raises(explore.ExploreError):
        explore.add_to_folder(RES.__class__(**{**explore.result_to_dict(RES), "download_url": "http://evil.test/x.zip"}), str(d))


def test_remote_favorite_persists_without_download_then_add_tags_and_removes(qtbot, ctx, tmp_path, monkeypatch):
    d = folder(ctx, tmp_path)
    sess = fake_zip(monkeypatch, {"Bunny.exp": make_exp(tmp_path / "a.exp").read_bytes()})
    w = win(qtbot, ctx)
    w.favorites.set_explore(True)                       # les bookmarks ne s'affichent qu'en mode Explorer
    w.explore_actions.toggle_favorite(RES)
    assert sess.calls == [] and ctx.settings.get(KEY_FAVS)[0]["page_url"] == RES.page_url
    assert ExploreActions(ctx).favorites() == [RES]
    rows = w.favorites.model.rows
    assert [m.id for m in rows] == [REMOTE_BASE] and rows[0].title == "Bunny"
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.failed.emit("") or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [7])
    assigned = []
    monkeypatch.setattr(TagRepo, "assign", lambda self, tag_id, ids: assigned.append(list(ids)) or 1)
    w.explore_actions.add_to_collection(w.favorites._remote_of(REMOTE_BASE))
    qtbot.waitUntil(lambda: bool(assigned), timeout=5000)
    assert files_in(d) == [f"bunny_{TODAY}.exp"] and ctx.settings.get(KEY_FAVS) == [] and not w.favorites.model.rows


# --- compteur, spinner, sauvegarde, regroupement par source ---------------------------------------------------
def _run(qtbot, w, monkeypatch, results):
    monkeypatch.setattr(explore, "search", lambda q, **k: (results, []))
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.explore.run("lapin")
    assert w.explore.busy and not w.explore_spin.isHidden() and "en cours" in w.count_label.text()
    qtbot.waitUntil(lambda: not w.explore.busy and bool(w.explore.results), timeout=3000)


def test_explore_counter_shows_sites_not_library(qtbot, ctx, monkeypatch):
    w = win(qtbot, ctx)
    _run(qtbot, w, monkeypatch, [RES])
    from core.explore_sources.art import available
    n = sum(1 for s in explore.normalize_sites(ctx.settings.get(explore.KEY_SITES, []))
            if s["enabled"] and available(s["id"]))                         # toutes les sources, clé présente si exigée
    assert n == w.explore.sites_explored >= 4
    assert w.count_label.text().replace(" ", " ") == f"{n} sites explorés"
    assert w.head_library.text() == "" and w.head_title.text() == "Explorer (1)" and w.explore_spin.isHidden()


def test_search_saved_only_on_button(qtbot, ctx, monkeypatch):
    monkeypatch.setattr(explore, "search", lambda q, **k: ([RES], []))
    w = win(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    assert not w.explore_save_btn.isEnabled()
    w.filter_bar.texte.setText("lapin")
    w._explore_requested("lapin")                       # Entrée : ne mémorise plus rien
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert w.search_history.entries() == []
    assert w.explore_save_btn.isEnabled()
    w.explore_save_btn.click()
    assert w.search_history.entries() == ["lapin"] and w.search_history.has_external()


def test_group_by_source_headers_and_chips(qtbot, ctx, monkeypatch):
    monkeypatch.setattr(explore, "_CUSTOM", {})
    other = explore.Result("custom:abc", "custom:abc:u", "Autre", "https://x.test/p", "", "")
    explore.register_sites([{"id": "custom:abc", "name": "Mon site", "url": "https://x.test/?q={q}", "enabled": True}])
    w = win(qtbot, ctx)
    w.explore.columns = lambda: 3
    _run(qtbot, w, monkeypatch, [RES, other, RES.__class__(**{**explore.result_to_dict(RES), "key": "bunnycup:B2"})])
    ids = {r.key: i for i, r in w.explore.results.items()}
    assert w.explore.chip_of(ids["custom:abc:u"]) == "Mon site" and len(w.grid.motifs.rows) == 3   # mélangé : pastilles
    w.explore.set_grouped(True)
    rows = w.grid.motifs.rows
    heads = [(i, m.title) for i, m in enumerate(rows) if m.sha256.startswith("~hdr:")]
    assert heads == [(0, "Bunnycup"), (6, "Mon site")] and len(rows) % 3 == 0       # une ligne par en-tête, groupes alignés
    assert [m.sha256 for m in rows[3:5]] == ["bunnycup:Bunny", "bunnycup:B2"]
    assert w.explore.chip_of(-4) == ""                                                  # groupé : l'en-tête remplace la pastille


def test_scope_and_group_controls_are_icon_only(qtbot, ctx):
    w = win(qtbot, ctx)
    fb = w.filter_bar
    assert fb.scope_btn.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly and not fb.scope_btn.icon().isNull()
    assert fb.scope_btn.text() == "" and fb.scope_btn.toolTip()
    from ui.widgets.quick_add import IconCombo
    g = w.explore_group_box
    assert isinstance(g, IconCombo) and g.itemText(1) == "Par source" and g.toolTip()


def test_registre_des_sites_perso_rempli_au_demarrage(qtbot, ctx):
    cid = explore.custom_id("Boutique", "https://shop.example/?q={q}")
    ctx.settings.set(explore.KEY_SITES, [{"id": cid, "name": "Boutique", "url": "https://shop.example/?q={q}"}])
    ctx._make_repos()
    assert explore.site_host(cid) == "shop.example"


ART = explore.Result("iconify", "iconify:mdi:ring", "Anneau", "https://icon-sets.iconify.design/mdi/ring/",
                     "https://api.iconify.design/mdi/ring.svg", "https://api.iconify.design/mdi/ring.svg", "MIT", "image",
                     author="Pictogrammers")
RING_SVG = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="currentColor" '
            b'd="M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20zm0 4a6 6 0 1 1 0 12a6 6 0 1 1 0-12z"/></svg>')


def test_add_image_vectorizes_indexes_and_records_origin(qtbot, ctx, tmp_path, monkeypatch):
    from core.repos.origins import OriginRepo
    d = folder(ctx, tmp_path)
    monkeypatch.setattr(explore, "_new_session", lambda: FakeSession({"ring.svg": RING_SVG}))
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [42])
    said = []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    act.add_to_collection(ART, "anneau")
    qtbot.waitUntil(lambda: any("Ajouté à la collection" in s for s in said), timeout=10000)
    assert files_in(d) == [f"anneau_{TODAY}.{e}" for e in ("BMP", "EXP", "INF")]
    from core.hashing import sha256_file
    exp = str(next((d / "_external").glob("*/*.EXP")))
    ctx.db.connection().execute("INSERT INTO pattern(id, sha256, title) VALUES(42, ?, 'Anneau')", (sha256_file(exp),))
    o = OriginRepo(ctx.db).get(sha256_file(exp))
    assert (o.site, o.license, o.license_type, o.author) == ("iconify", "MIT", "attribution", "Pictogrammers")
    assert o.original_path and os.path.isfile(o.original_path)
    act.add_to_collection(ART)                                   # même contenu : rien n'est refait
    qtbot.waitUntil(lambda: any("déjà dans la collection" in s for s in said), timeout=10000)
    assert len(files_in(d)) == 3


def test_one_search_queries_all_sources_and_keeps_price_filter(qtbot, ctx, monkeypatch):
    seen = []

    def fake(q, **k):
        seen.append({s["id"] for s in k["sites"] if s["enabled"]})
        return [ART], []
    monkeypatch.setattr(explore, "search", fake)
    w = win(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.explore.run("rose")
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    # sites de motifs, dessins et références ensemble ; Smithsonian : pas de clé, jamais interrogé
    assert {"bunnycup", "iconify", "commons", "openclipart", "met"} <= seen[-1] and "smithsonian" not in seen[-1]
    assert not hasattr(w, "tab_btns") and not w.price_seg.isHidden()
    w.explore.set_price_filter("free")                            # un dessin sans prix reste « gratuit »
    assert [r.key for r in w.explore._visible()] == [ART.key]


def test_raster_that_is_not_line_art_leaves_the_grid(qtbot, ctx, monkeypatch):
    photo = explore.Result("met", "met:1", "Portrait", "https://www.metmuseum.org/art/collection/search/1",
                           "https://images.metmuseum.org/a.jpg", "https://images.metmuseum.org/a.jpg", "CC0", "image")
    w = win(qtbot, ctx)
    _run(qtbot, w, monkeypatch, [ART, photo])
    assert {r.key for r in w.explore.results.values()} >= {ART.key, photo.key}
    w.explore._thumb((photo.key, None))                          # vignette analysée : photo, pas un dessin au trait
    qtbot.waitUntil(lambda: photo.key not in {r.key for r in w.explore.results.values()}, timeout=3000)
    assert ART.key in {r.key for r in w.explore.results.values()}


def test_manual_import_vectorizes_files_and_reports_bad_ones(qtbot, ctx, tmp_path, monkeypatch):
    from core.hashing import sha256_file
    from core.repos.origins import OriginRepo
    d = folder(ctx, tmp_path)
    src = tmp_path / "src"
    src.mkdir()
    (src / "anneau.svg").write_bytes(RING_SVG)
    (src / "faux.png").write_bytes(b"<html>pas une image</html>")
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [7])
    said = []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    act.import_files([str(src / "anneau.svg"), str(src / "faux.png")])
    qtbot.waitUntil(lambda: any("Ajouté à la collection" in s for s in said), timeout=10000)
    assert files_in(d) == [f"anneau_{TODAY}.{e}" for e in ("BMP", "EXP", "INF")]
    assert any(s.startswith("faux.png : ") for s in said)
    o = OriginRepo(ctx.db).get(sha256_file(str(next((d / "_external").glob("*/*.EXP")))))
    assert (o.site, o.license_type, o.status) == ("manual", "unknown", "vectorized")


def test_import_drawings_is_in_file_menu(qtbot, ctx, monkeypatch):
    got = []
    w = win(qtbot, ctx)
    monkeypatch.setattr(w.explore_actions, "import_files", got.append)
    assert w.act_import_art in w.menuBar().actions()[0].menu().actions()
    w.import_drawings(["/tmp/a.svg"])
    assert got == [["/tmp/a.svg"]]


def test_revectorize_opens_the_original_in_the_atelier(qtbot, ctx, tmp_path, monkeypatch):
    from ui.widgets.properties import PropertiesPanel
    opened = []
    w = win(qtbot, ctx)
    monkeypatch.setattr(w.atelier, "import_path", opened.append)
    orig = tmp_path / "o.svg"
    orig.write_bytes(RING_SVG)
    w.properties.revectorize_requested.emit(str(orig))
    assert opened == [str(orig)]
    w.revectorize(str(tmp_path / "absent.svg"))
    assert opened == [str(orig)]
    assert hasattr(PropertiesPanel, "revectorize_requested")
