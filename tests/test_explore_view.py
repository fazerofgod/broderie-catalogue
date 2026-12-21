"""Explorer : vignettes (badges, bookmark, lien), filtres prix / site, en-tête (menus, engrenage, sauvegarde animée)."""
from __future__ import annotations

import dataclasses
import sys
import types

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QDesktopServices, QImage, QPainter
from PySide6.QtTest import QTest

from core import explore, explore_lists
from ui import anim
from ui.widgets import grid as grid_mod
from ui.explore_search import ExploreSearch
from ui.widgets.filter_bar import SEARCH_EXPLORE
from tests.test_explore_ui import RES, _isolated, show, win  # noqa: F401  (fixture autouse)

PAID = dataclasses.replace(RES, source="custom:p", key="custom:p:1", title="Payant", price="4,50 €",
                           formats=("pes", "dst"), dims="100x150", description="Un joli lapin brodé")
SITES = [{"id": "custom:p", "name": "Boutique", "url": "https://shop.example/?q={q}", "enabled": True,
          "type": "paid", "method_id": ""}]


FREE_SITE = {"id": "custom:f", "name": "Mixte", "url": "https://mix.example/?q={q}", "enabled": True,
             "type": "free", "method_id": ""}


def setup(qtbot, ctx, results=(RES, PAID), w=None, sites=SITES):
    ctx.settings.set(explore.KEY_SITES, sites)
    w = w or win(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.explore._found_list = list(results)
    w.explore._show()
    return w


def ids(w):
    return [m.id for m in w.grid.motifs.rows]


def pick_price(w, key):
    w.price_btns[key].click()


def click(w, mid, which):
    idx = w.grid.motifs.index(w.grid.motifs.row_of(mid))
    cell = w.grid.visualRect(idx)
    box = getattr(w.grid.delegate, which)(cell)
    QTest.mouseClick(w.grid.viewport(), Qt.MouseButton.LeftButton, pos=box.center())


def test_price_and_site_filters_do_not_research(qtbot, ctx):
    w = setup(qtbot, ctx)
    assert len(ids(w)) == 2 and w.explore.site_type("custom:p") == "paid" and w.explore.site_type("bunnycup") == "free"
    pick_price(w, "paid")
    assert [w.explore.results[i].key for i in ids(w)] == ["custom:p:1"]
    pick_price(w, "free")
    assert [w.explore.results[i].key for i in ids(w)] == [RES.key]
    pick_price(w, "all")
    w.explore.set_site_filter({"bunnycup"})
    assert len(ids(w)) == 1
    w.explore.set_site_filter(None)
    assert len(ids(w)) == 2


def test_price_filter_uses_each_result_price(qtbot, ctx):
    priced = dataclasses.replace(RES, source="custom:f", key="custom:f:1", price="4,99 €")
    zero = dataclasses.replace(PAID, key="custom:p:2", price="0")
    w = setup(qtbot, ctx, results=(RES, PAID, priced, zero), sites=SITES + [FREE_SITE])
    keys = lambda: sorted(w.explore.results[i].key for i in ids(w))
    pick_price(w, "paid")
    assert keys() == sorted(["custom:p:1", "custom:f:1"])
    pick_price(w, "free")
    assert keys() == sorted([RES.key, "custom:p:2"])


def test_price_filter_restored_and_sanitized(qtbot, ctx):
    w = setup(qtbot, ctx)
    pick_price(w, "paid")
    assert ctx.settings.get("explore_price_filter") == "paid"
    assert ExploreSearch(ctx, w.state, w.explore._loader).price_filter == "paid"
    assert setup(qtbot, ctx).price_btns["paid"].isChecked()          # nouvelle fenêtre : bouton recalé
    for bad in ("freemium", None, 3):
        ctx.settings.set("explore_price_filter", bad)
        assert ExploreSearch(ctx, w.state, w.explore._loader).price_filter == "all"


def test_site_types_read_once_per_show(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    pick_price(w, "free")
    calls = []
    real = explore_lists.effective_sites
    monkeypatch.setattr(explore_lists, "effective_sites", lambda s: calls.append(1) or real(s))
    w.explore._show()
    assert len(calls) == 1


def _pm(n):
    from PySide6.QtGui import QPixmap
    return QPixmap(n, n)


def _png_bytes(n):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    img, buf = QImage(n, n, QImage.Format.Format_RGB32), QBuffer()
    img.fill(0xFF8800)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def test_filter_keeps_thumbnails_on_their_cards(qtbot, ctx):
    w = setup(qtbot, ctx)
    ld, mid = w.explore._loader, lambda k: w.explore._mid_of[k]
    ld.set_external(mid(RES.key), _pm(10))
    ld.set_external(mid(PAID.key), _pm(20))
    pick_price(w, "paid")
    assert ld.external(mid(PAID.key)).width() == 20
    pick_price(w, "all")
    assert ld.external(mid(RES.key)).width() == 10 and ld.external(mid(PAID.key)).width() == 20
    w.explore.set_site_filter({"custom:p"})
    assert ld.external(mid(PAID.key)).width() == 20


def test_late_thumbnail_lands_on_its_card(qtbot, ctx):
    w = setup(qtbot, ctx)
    png = _png_bytes(16)
    pick_price(w, "paid")
    w.explore._thumb((PAID.key, png))
    assert w.explore._loader.external(w.explore._mid_of[PAID.key]).width() == 16
    w.explore._thumb((RES.key, png))                # carte filtrée : rien n'est posé
    assert RES.key not in w.explore._mid_of


def test_synthetic_rows_get_no_thumbnail(qtbot, ctx):
    w = setup(qtbot, ctx)
    ld = w.explore._loader
    for m in list(w.grid.motifs.rows):
        ld.set_external(m.id, _pm(10))
    w.explore._skel = 6
    pick_price(w, "paid")                           # 1 carte + 5 emplacements vides
    rows = w.grid.motifs.rows
    assert len(rows) == 6 and all(ld.external(m.id) is None for m in rows if m.sha256.startswith("~"))


def test_enriched_price_moves_card_out_of_filter(qtbot, ctx):
    w = setup(qtbot, ctx)
    pick_price(w, "free")
    assert RES.key in w.explore._mid_of
    w.explore._enriched([dataclasses.replace(RES, price="3,00 €")])
    assert RES.key not in w.explore._mid_of and ids(w) == []
    pick_price(w, "paid")
    assert sorted(w.explore._mid_of) == sorted([RES.key, PAID.key])


def test_filter_bar_segment_only_in_explore(qtbot, ctx):
    w = win(qtbot, ctx)
    fb = w.filter_bar
    fb.set_context("list")
    assert not hasattr(fb, "price_box") and not fb.fav_btn.isHidden()
    fb.set_search_scope(SEARCH_EXPLORE)
    assert fb.fav_btn.isHidden() and w.explore.price_filter == "all"
    assert not fb.sites_box.isHidden() and fb.type_box.isHidden() and not fb.explore_gear_btn.isHidden()
    fb.set_search_scope("library")
    fb.set_context("list")                      # fenêtre sans dossier : le retour en Collection ramène la page vide
    assert not fb.fav_btn.isHidden()
    assert fb.sites_box.isHidden() and not fb.type_box.isHidden() and fb.explore_gear_btn.isHidden()


def test_explore_cards_skip_convert_badges(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    calls = []
    monkeypatch.setattr(grid_mod, "paint_badges", lambda *a, **k: calls.append(a) or 0)
    w.grid.viewport().grab()
    assert calls == []
    w.explore.leave()                                   # contrôle : la bibliothèque, elle, peint ses badges
    assert w.state.explore is False


def hover(w, mid):
    idx, vp = w.grid.motifs.index(w.grid.motifs.row_of(mid)), w.grid.viewport()
    QTest.mouseMove(vp, QPoint(vp.width() - 2, vp.height() - 2))      # Qt ignore un déplacement vers la dernière position vue
    QTest.mouseMove(vp, w.grid.visualRect(idx).center())
    return w.explore_hover


def test_bookmark_toggle_and_link_click(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: opened.append(u.toString()) or True)
    mid = ids(w)[0]
    h = hover(w, mid)
    qtbot.waitUntil(lambda: h.current == mid and not h.overlay.isHidden(), timeout=2000)
    h.overlay.fav_btn.click()                           # le bloc de survol est la seule porte d'entrée : aucun repère au repos
    assert w.explore_actions.is_favorite(w.explore.results[mid].key)
    h.overlay.fav_btn.click()
    assert not w.explore_actions.is_favorite(w.explore.results[mid].key)
    h.overlay.link_btn.click()
    assert opened == [w.explore.results[mid].page_url]
    assert h.overlay.link_btn.toolTip() == w.explore.results[mid].page_url


def test_hover_action_block_shows_only_available_actions(qtbot, ctx, monkeypatch):
    free = dataclasses.replace(RES, download_url="https://www.bunnycup.com/f.zip")
    nolink = dataclasses.replace(PAID, page_url="", download_url="")
    w = setup(qtbot, ctx, results=(free, nolink))
    monkeypatch.setattr(explore, "can_download", lambda r: bool(r.download_url) and r.source == "bunnycup")
    a, b = ids(w)
    h = hover(w, a)
    qtbot.waitUntil(lambda: h.current == a, timeout=2000)
    ov = h.overlay
    assert not ov.isHidden() and not ov.link_btn.isHidden() and not ov.add_btn.isHidden() and not ov.fav_btn.isHidden()
    assert w.grid.delegate.actions_on == a              # un seul jeu d'actions : le repère de la carte s'efface sous le bloc
    h = hover(w, b)
    qtbot.waitUntil(lambda: h.current == b, timeout=2000)
    assert ov.link_btn.isHidden() and ov.add_btn.isHidden() and not ov.fav_btn.isHidden()      # ni page ni téléchargement : bookmark seul
    QTest.mouseMove(w.grid.viewport(), QPoint(w.grid.viewport().width() - 2, w.grid.viewport().height() - 2))
    qtbot.waitUntil(lambda: ov.isHidden() and h.current is None, timeout=2000)
    assert w.grid.delegate.actions_on is None


def test_bookmark_marker_only_when_bookmarked(qtbot, ctx):
    w = setup(qtbot, ctx)
    d = w.grid.delegate
    mid = ids(w)[0]
    cell = w.grid.visualRect(w.grid.motifs.index(w.grid.motifs.row_of(mid)))
    assert w.grid.hit_test(d.heart_rect(cell).center())[1] == "tile"        # rien de peint au repos : rien de cliquable
    w.explore_actions.toggle_favorite(w.explore.results[mid])
    assert w.grid.hit_test(d.heart_rect(cell).center())[1] == "heart"


def test_description_adds_one_line_only_in_explore(qtbot, ctx):
    w = setup(qtbot, ctx)
    d = w.grid.delegate
    d.cell_w = 200                                      # largeur figée : le relayout du viewport ne fausse pas la mesure
    w.grid.relayout_cells = lambda: None
    idx = lambda: w.grid.motifs.index(0)
    base = d.sizeHint(None, idx()).height()
    w._set_explore_field("desc", True)
    assert d.sizeHint(None, idx()).height() == base + grid_mod.DESC_H
    w.grid.viewport().grab()                            # peint formats, dimensions et descriptif sans erreur
    w._set_explore_field("desc", False)
    assert d.sizeHint(None, idx()).height() == base
    w._set_explore_field("price", False)                # corps non vide (formats, dimensions) : hauteur inchangée
    assert d.sizeHint(None, idx()).height() == base
    for k in ("formats", "dims"):
        w._set_explore_field(k, False)
    assert d.sizeHint(None, idx()).height() == base - grid_mod.BODY_H      # plus aucune ligne de corps


def test_grouped_header_rows_are_short(qtbot, ctx):
    w = setup(qtbot, ctx)
    w.explore.set_grouped(True)
    d = w.grid.delegate
    d.cell_w = 200
    rows = w.grid.motifs.rows
    hdr = next(i for i, m in enumerate(rows) if m.sha256.startswith("~hdr:"))
    assert d.sizeHint(None, w.grid.motifs.index(hdr)).height() == grid_mod.GROUP_H
    assert not w.grid.uniformItemSizes()


def test_fields_menu_persists(qtbot, ctx):
    w = setup(qtbot, ctx)
    acts = {a.text(): a for a in w.explore_fields_menu.actions()}
    assert acts["Formats"].isChecked() and not acts["Descriptif"].isChecked() and "Site" in acts and "Prix" in acts
    acts["Descriptif"].trigger()
    acts["Formats"].trigger()
    acts["Site"].trigger()
    assert ctx.settings.get("explore_card_fields") == ["price", "site", "dims", "desc"]
    assert w._explore_fields() == {"price", "site", "dims", "desc"}
    w.explore_fields_menu.aboutToShow.emit()               # reconstruit : coches relues des réglages
    assert {a.text() for a in w.explore_fields_menu.actions() if a.isChecked()} == {"Prix", "Site", "Dimensions", "Descriptif"}


def texts(box):
    return [box.itemText(i) for i in range(box.count()) if box.itemText(i)]


def pick_site(w, label):
    box = w.filter_bar.sites_box
    box.setCurrentIndex(next(i for i in range(box.count()) if box.itemText(i).startswith(label)))


def test_sites_box_counts_and_filters_results(qtbot, ctx):
    w = setup(qtbot, ctx)
    w._sync_sites_box()
    box = w.filter_bar.sites_box
    assert texts(box)[:2] == ["Ajouter un nouveau site…", "Tous (2)"] and "Boutique (1)" in texts(box) and "Bunnycup (1)" in texts(box)
    assert box.currentText() == "Tous (2)"
    pick_site(w, "Boutique")
    assert w.explore.site_filter == {"custom:p"} and [w.explore.results[i].source for i in ids(w)] == ["custom:p"]
    pick_site(w, "Tous")
    assert w.explore.site_filter is None and len(ids(w)) == 2
    pick_price(w, "paid")                                   # les comptes suivent le filtre de prix
    assert box.itemText(box.findData("")) == "Tous (1)" and "Bunnycup (0)" in texts(box)


def test_replace_result_ignore_autre_cle(qtbot, ctx):
    w = setup(qtbot, ctx)
    mid = ids(w)[0]
    before = list(w.explore._found_list)
    w.explore.replace_result(mid, dataclasses.replace(w.explore.results[mid], key="autre", title="Intrus"))
    assert w.explore._found_list == before and w.explore.result_of(mid).title != "Intrus"
    w.explore.replace_result(12345, RES)                    # id inconnu
    assert w.explore._found_list == before


def test_sites_box_purge_site_desactive(qtbot, ctx):
    w = setup(qtbot, ctx)
    pick_site(w, "Boutique")
    ctx.settings.set(explore.KEY_SITES, [{**s, "enabled": False} for s in SITES])          # « custom:p » désactivé ailleurs
    w._sync_sites_box()
    assert w.explore.site_filter is None and not any("Boutique" in t for t in texts(w.filter_bar.sites_box))
    assert w.filter_bar.sites_box.currentText().startswith("Tous")                      # jamais une grille vide muette


def test_replace_result_updates_row(qtbot, ctx):
    w = setup(qtbot, ctx)
    mid = ids(w)[0]
    new = dataclasses.replace(w.explore.results[mid], description="détail")
    w.explore.replace_result(mid, new)
    assert w.explore.result_of(mid).description == "détail" and w.explore._found_list[0].description == "détail"


def test_save_search_immediate_without_animation(qtbot, ctx):
    w = setup(qtbot, ctx)
    w.explore.query, w.explore.busy = "lapin", False
    w._sync_explore()
    anim.set_enabled(False)
    w._save_search()
    assert w.search_history.has_external() and w._ctx.settings is ctx.settings


def test_save_search_records_after_animation(qtbot, ctx, dwin):
    w = setup(qtbot, ctx, w=dwin)
    dwin.show()
    w.explore.query, w.explore.busy = "lapin", False
    w._sync_explore()
    anim.set_enabled(True)
    try:
        w._save_search()
        assert not w.search_history.has_external() and w._fly is not None      # en vol : rien d'enregistré
        qtbot.waitUntil(lambda: w.search_history.has_external(), timeout=3000)
        assert w._fly is None
    finally:
        anim.set_enabled(None)


def test_title_and_tools_vertically_centered(qtbot, ctx, dwin):
    w = setup(qtbot, ctx, w=dwin)
    w.resize(1100, 700)
    qtbot.waitUntil(lambda: w.explore_fields_btn.isVisible())
    c = lambda x: x.mapTo(w.grid_head, QPoint(0, x.height() // 2)).y()
    assert abs(c(w.head_title) - c(w.explore_fields_btn)) <= 2
    assert w.explore_group_box.isVisible() and w.price_seg.x() < w.explore_group_box.x() < w.explore_fields_btn.x()     # prix, affichage, champs : à droite du titre
    for b in (w.explore_fields_btn, w.explore_gear_btn, w.explore_save_btn):
        assert b.toolTip() and b.accessibleName()


def stub_dialog(monkeypatch, ctx, seen):
    class Stub:
        def __init__(self, ctx_, site=None, parent=None):
            from PySide6.QtCore import QObject, Signal

            class Sig(QObject):
                saved = Signal(dict)
            self._s = Sig()
            self.saved = self._s.saved
            seen["ctx"] = ctx_

        def exec(self):
            seen["exec"] = True
            ctx.settings.set(explore.KEY_SITES, SITES + [{"id": "custom:n", "name": "Neuf", "url": "https://n.example/?q={q}",
                                                         "enabled": True, "type": "free", "method_id": ""}])
            self.saved.emit({"id": "custom:n"})

    mod = types.ModuleType("ui.explore_site_dialog")
    mod.ExploreSiteDialog = Stub
    monkeypatch.setitem(sys.modules, "ui.explore_site_dialog", mod)


def test_gear_opens_dialog_and_refreshes_sites_box(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    seen = {}
    stub_dialog(monkeypatch, ctx, seen)
    w.explore_gear_btn.click()
    assert seen.get("exec") and any("Neuf" in t for t in texts(w.filter_bar.sites_box))


def test_sites_box_add_item_opens_dialog_and_keeps_selection(qtbot, ctx, monkeypatch):
    w = setup(qtbot, ctx)
    w._sync_sites_box()
    pick_site(w, "Boutique")
    seen = {}
    stub_dialog(monkeypatch, ctx, seen)
    box = w.filter_bar.sites_box
    box.setCurrentIndex(0)                                  # « Ajouter un nouveau site… »
    assert seen.get("exec") and box.currentText().startswith("Boutique") and w.explore.site_filter == {"custom:p"}


def test_bookmark_toggle_saves_then_removes(qtbot, ctx):
    w = setup(qtbot, ctx)
    anim.set_enabled(False)
    w.explore.query, w.explore.busy = "lapin", False
    w.filter_bar.texte.setText("lapin")
    w._sync_explore()
    btn = w.explore_save_btn
    assert btn.isEnabled() and not w.filter_bar._bookmarked and btn.parent() is w.filter_bar.texte
    btn.click()
    assert w.search_history.has("lapin") and w.filter_bar._bookmarked
    btn.click()                                             # plein : retire la recherche
    assert not w.search_history.has("lapin") and not w.filter_bar._bookmarked and w.search_history.entries() == []


def test_enrichment_merges_from_cache_without_network(qtbot, ctx, monkeypatch):
    from core import explore_detail
    detail = {"ok": True, "fetched_at": 1.0, "price": "9 €", "formats": ["pes"], "dims": "50x50", "description": "Joli"}
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (detail, False))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: (_ for _ in ()).throw(AssertionError("réseau")))
    w = setup(qtbot, ctx, results=(RES,))
    w.explore._enrich()
    qtbot.waitUntil(lambda: w.explore.result_of(ids(w)[0]).price == "9 €", timeout=3000)
    r = w.explore.result_of(ids(w)[0])
    assert r.formats == ("pes",) and r.dims == "50x50" and w.explore._found_list[0].price == "9 €"


def _no_detail(monkeypatch):
    from core import explore_detail
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})        # l'enrichissement ne touche pas au réseau


def _save(w, query="lapin"):
    anim.set_enabled(False)
    w.explore.query, w.explore.busy = query, False
    w.filter_bar.texte.setText(query)
    w._save_search()


def test_saved_search_shows_cache_without_network(qtbot, ctx, monkeypatch):
    _no_detail(monkeypatch)
    w = setup(qtbot, ctx)
    _save(w)
    w.explore.results, w.explore._found_list = {}, []
    w.state.show_rows([])
    assert not w.grid.motifs.rows
    calls = []
    monkeypatch.setattr(explore, "search", lambda *a, **k: calls.append(k) or ([RES, PAID], []))
    w._search_picked("lapin")
    assert len(ids(w)) == 2 and w.explore.query == "lapin"          # cache affiché tout de suite
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert len(calls) == 1 and len(ids(w)) == 2                     # puis actualisation discrète (rien de neuf)


def test_refresh_saved_search_appends_only_new(qtbot, ctx, monkeypatch):
    _no_detail(monkeypatch)
    from core import explore_saved
    w = setup(qtbot, ctx, results=(RES,))
    _save(w)
    msgs = []
    w.explore.message.connect(msgs.append)
    monkeypatch.setattr(explore, "search", lambda *a, **k: ([RES, PAID], []))
    w._refresh_clicked()
    assert w.explore.busy and len(ids(w)) == 1                  # la grille n'est pas vidée pendant la recherche
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert [w.explore.results[i].key for i in ids(w)] == [RES.key, PAID.key] and msgs == ["1 nouveau résultat"]
    assert len(explore_saved.load("lapin")[0]) == 2
    w._refresh_clicked()
    qtbot.waitUntil(lambda: len(msgs) == 2, timeout=3000)
    assert msgs[1] == "Aucun nouveau résultat" and len(ids(w)) == 2


def test_unsaved_refresh_replaces_grid(qtbot, ctx, monkeypatch):
    _no_detail(monkeypatch)
    w = setup(qtbot, ctx, results=(RES,))
    w.explore.query = "lapin"
    monkeypatch.setattr(explore, "search", lambda *a, **k: ([PAID], []))
    w._refresh_clicked()
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert [w.explore.results[i].key for i in ids(w)] == [PAID.key]


def test_bookmark_removal_keeps_cache_in_history(qtbot, ctx):
    from core import explore_saved
    w = setup(qtbot, ctx)
    _save(w)
    assert explore_saved.load("Lapin")[0][0].key == RES.key        # casse ignorée
    w._save_search()
    assert explore_saved.load("lapin") is not None and explore_saved.history() == ["lapin"]    # décision 7 : retour à l'historique


def test_card_title_two_lines(qtbot, ctx):
    from PySide6.QtGui import QFontMetrics
    w = setup(qtbot, ctx)
    d, idx = w.grid.delegate, w.grid.motifs.index(0)
    w.state.set_explore(True)
    cw = d.cell_w or d.tile() + 2 * grid_mod.PAD
    two = 2 * QFontMetrics(grid_mod.title_font()).height()          # deux lignes de la VRAIE police de titre (peinture = hauteur)
    assert d.sizeHint(None, idx).height() == round((cw - 2 * grid_mod.PAD) * 3 / 4) + grid_mod.TEXT_H - grid_mod.TITLE_H + two + 2 * grid_mod.PAD
    fm = QFontMetrics(w.font())
    lines = grid_mod.wrap2(fm, "Un très long titre de motif brodé " * 6, 120)
    assert len(lines) == 2 and lines[1].endswith("…") and all(fm.horizontalAdvance(x) <= 120 for x in lines)
    assert grid_mod.wrap2(fm, "Court", 120) == ["Court"]


def test_scope_button_has_chevron(qtbot, ctx):
    w = win(qtbot, ctx)
    assert w.filter_bar.scope_btn.iconSize().width() > 16


def test_cross_in_searches_block_deletes_cache_and_resyncs_bookmark(qtbot, ctx):
    from core import explore_saved
    w = setup(qtbot, ctx)
    _save(w)
    assert w.filter_bar._bookmarked and explore_saved.load("lapin") is not None
    w.search_history.remove("lapin")                                 # chemin du × du bloc « Recherches »
    assert explore_saved.load("lapin") is None and not w.filter_bar._bookmarked


def test_title_counts_results_and_no_selection_label(qtbot, ctx):
    w = setup(qtbot, ctx)
    w._sync_head()
    assert w.head_title.text() == "Explorer (2)" and not hasattr(w, "head_selection")
    pick_price(w, "paid")
    w._sync_head()
    assert w.head_title.text() == "Explorer (1)"


def test_similar_design_already_shown_is_selected_not_opened(qtbot, ctx, monkeypatch):
    _no_detail(monkeypatch)
    w = setup(qtbot, ctx)
    target = PAID.page_url
    assert w.properties.explore_sheet.select_by_url is not None
    assert w._select_explore_url(target + "/") is True                       # URL normalisée (slash final)
    sel = w.state.selection
    assert len(sel) == 1 and w.explore.results[sel[0]].page_url == target
    assert w._select_explore_url("https://ailleurs.example/x") is False


def test_recherche_rafraichit_les_taux_en_fond(qtbot, ctx, monkeypatch):
    from core import currency
    w = setup(qtbot, ctx)
    calls = []
    monkeypatch.setattr(currency, "refresh", lambda cancel=None: calls.append(1) or {})
    w.explore.run("rose")
    qtbot.waitUntil(lambda: calls == [1])
    monkeypatch.setattr(currency, "stale", lambda: False)           # taux frais : pas de nouvelle requête
    w.explore.run("rose")
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=10000)
    assert calls == [1]
