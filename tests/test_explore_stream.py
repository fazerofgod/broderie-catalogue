"""Explorer : recherche en flux (emplacements vides, insertions sans reset), bannière, site illisible, préchargement
par priorité, survol sans infobulle, bookmark pendant la frappe, historique (chevron, ×, Tout supprimer), vignette rechargée."""
from __future__ import annotations

import dataclasses
import threading

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage, QPixmap

from core import explore, explore_detail, explore_saved
from core.explore import SourceEvent
from tests.test_explore_ui import RES, _isolated, win  # noqa: F401  (fixture autouse)
from tests.test_explore_view import PAID, SITES, ids, setup
from ui import anim
from ui.explore_search import PREFETCH
from ui.widgets.filter_bar import SEARCH_EXPLORE


def res(n: int, source: str = "bunnycup", **kw) -> explore.Result:
    return dataclasses.replace(RES, source=source, key=f"{source}:{n}", title=f"Motif {n}",
                               page_url=f"https://www.bunnycup.com/p/{n}", **kw)


def fake_search(monkeypatch, script):
    """`explore.search` remplacé : `script(on_source, cancel)` tourne dans le fil de la tâche, comme le vrai."""
    def search(q, **k):
        return script(k["on_source"], k["cancel"])
    monkeypatch.setattr(explore, "search", search)


def explorer(qtbot, ctx, cols=3, rows=2):
    w = win(qtbot, ctx)
    ctx.settings.set(explore.KEY_SITES, SITES)
    explore.register_sites(SITES)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    w.explore.columns, w.explore.visible_rows = (lambda: cols), (lambda: rows)
    anim.set_enabled(False)
    return w


def skeletons(w) -> int:
    return sum(1 for m in w.grid.motifs.rows if m.sha256.startswith("~skel"))


def test_streaming_inserts_rows_without_reset_and_replaces_skeletons(qtbot, ctx, monkeypatch):
    gate = threading.Event()
    a, b = [res(1), res(2)], [res(3, "custom:p")]

    def script(on_source, cancel):
        on_source(SourceEvent("bunnycup", results=a))
        gate.wait(5)
        on_source(SourceEvent("custom:p", results=b))
        return a + b, []

    fake_search(monkeypatch, script)
    w = explorer(qtbot, ctx)
    resets = []
    w.grid.motifs.modelReset.connect(lambda: resets.append(1))
    w.explore.run("lapin")
    assert skeletons(w) == 6 and w.explore.busy and not w.explore_group_box.isEnabled()      # 3 colonnes × 2 lignes
    qtbot.waitUntil(lambda: skeletons(w) == 4, timeout=3000)                                  # le site rapide a rempli 2 emplacements
    rows = w.grid.motifs.rows
    assert [m.title for m in rows[:2]] == ["Motif 1", "Motif 2"] and w.explore.busy
    assert w.head_title.text() == "Explorer (2)"
    gate.set()
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert skeletons(w) == 0 and [m.title for m in w.grid.motifs.rows] == ["Motif 1", "Motif 2", "Motif 3"]   # ordre d'arrivée
    assert len(resets) == 1 and w.explore_group_box.isEnabled() and w.head_title.text() == "Explorer (3)"
    assert explore_saved.load("lapin") is not None


def test_pending_browser_site_keeps_banner_then_cancel(qtbot, ctx, monkeypatch):
    stop = threading.Event()

    def script(on_source, cancel):
        on_source(SourceEvent("bunnycup", results=[res(1)]))
        on_source(SourceEvent("custom:p", via_browser=True, pending=True))
        stop.wait(5)
        return [res(1)], []

    fake_search(monkeypatch, script)
    w = explorer(qtbot, ctx)
    w.explore.run("lapin")
    qtbot.waitUntil(lambda: "via navigateur" in w.search_banner.activity.text(), timeout=3000)
    b = w.search_banner
    assert b.active and "Bunnycup +1" in b.activity.text() and "Boutique via navigateur" in b.activity.text()
    assert "1/2 sites" in b.title.text() or "1/" in b.title.text()
    assert w.explore.busy and not w.explore_group_box.isEnabled() and not b.cancel_btn.isHidden()
    b.cancel_btn.click()                                    # annule les sites en attente
    assert not w.explore.busy and not b.active and w.explore_group_box.isEnabled() and skeletons(w) == 0
    assert [m.title for m in w.grid.motifs.rows] == ["Motif 1"]
    stop.set()


def test_unreadable_site_is_only_mentioned_in_banner(qtbot, ctx, monkeypatch):
    stop = threading.Event()

    def script(on_source, cancel):
        on_source(SourceEvent("custom:p", link_url="https://shop.example/?q=lapin"))
        stop.wait(5)
        return [], [], []

    fake_search(monkeypatch, script)
    w = explorer(qtbot, ctx)
    w.explore.run("lapin")
    qtbot.waitUntil(lambda: "aucun résultat lisible" in w.search_banner.activity.text(), timeout=3000)
    assert w.search_banner.activity.text() == "Boutique : aucun résultat lisible"
    assert not any(not m.sha256.startswith("~") for m in w.grid.motifs.rows)          # aucune carte, aucune pastille
    assert not hasattr(w.filter_bar, "set_link_pills")
    stop.set()
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)


def test_prefetch_first_12_then_hovered_first(qtbot, ctx, monkeypatch):
    monkeypatch.setattr("ui.explore_search.DETAIL_WORKERS", 1)      # l'ordre de file se lit mieux en série
    order, gate = [], threading.Event()
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (None, False))

    def fetch(r, **k):
        if "force" in k:                                    # panneau de propriétés (sélection), pas le préchargement
            return {}
        order.append(r.key)
        if len(order) == 1:
            gate.wait(5)
        return {}

    monkeypatch.setattr(explore_detail, "fetch_detail", fetch)
    w = setup(qtbot, ctx, results=[res(i) for i in range(15)])
    w.explore._enrich()
    qtbot.waitUntil(lambda: order == ["bunnycup:0"], timeout=3000)
    hovered = next(i for i, r in w.explore.results.items() if r.key == "bunnycup:14")      # hors des 12 premières
    w.explore.prioritize(hovered)
    gate.set()
    qtbot.waitUntil(lambda: len(order) == PREFETCH + 1, timeout=3000)
    assert order[:3] == ["bunnycup:0", "bunnycup:14", "bunnycup:1"] and "bunnycup:12" not in order
    assert order[-1] == "bunnycup:11"


def test_hover_for_250ms_prioritizes_without_tooltip(qtbot, ctx):
    w = setup(qtbot, ctx, results=[PAID])
    seen = []
    w.explore.prioritize = seen.append
    h = w.explore_hover
    h._enter(-1)
    assert h._prio_timer.interval() == 250 and h._prio_timer.isActive()
    h._prio_timer.timeout.emit()
    assert seen == [-1] and not hasattr(h, "card")
    assert w.grid.tip_at(w.grid.visualRect(w.grid.motifs.index(0)).center()) == ("", w.grid.visualRect(w.grid.motifs.index(0)))


def test_bookmark_outline_follows_typed_text(qtbot, ctx):
    w = setup(qtbot, ctx)
    anim.set_enabled(False)
    w.filter_bar.texte.setText("lapin")
    w.explore.query = "lapin"
    w._save_search()
    assert w.filter_bar._bookmarked
    w.filter_bar.texte.setText("lapins")                    # le texte s'écarte de la recherche sauvegardée
    assert not w.filter_bar._bookmarked
    w.filter_bar.texte.setText("Lapin")                     # casse ignorée
    assert w.filter_bar._bookmarked


def test_history_chevron_only_when_empty_in_explorer(qtbot, ctx):
    w = win(qtbot, ctx)
    b = w.filter_bar.explore_hist_btn
    assert b.isHidden()                                     # Collection
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    assert not b.isHidden()
    w.filter_bar.texte.setText("x")
    assert b.isHidden()
    w.filter_bar.texte.clear()
    assert not b.isHidden()
    w.filter_bar.set_search_scope("library")
    assert b.isHidden()


def test_history_menu_rows_cross_and_delete_all(qtbot, ctx, monkeypatch):
    for q in ("a", "b", "c"):
        explore_saved.record(q, [RES])
    explore_saved.record("fav", [RES], saved=True)
    w = explorer(qtbot, ctx)
    monkeypatch.setattr("ui.main_window.HistoryMenu.popup_under", lambda self, field: None)
    w._show_history()
    m = w._history_menu
    assert list(m.rows) == ["c", "b", "a"]                  # récentes d'abord, sans les sauvegardées
    m._remove("b")
    assert explore_saved.load("b") is None and explore_saved.history() == ["c", "a"]
    m._clear()
    assert explore_saved.history() == [] and explore_saved.load("fav") is not None      # sauvegardées intactes


def test_history_pick_shows_cache_then_silent_refresh(qtbot, ctx, monkeypatch):
    explore_saved.record("lapin", [RES])
    calls = []
    monkeypatch.setattr(explore, "search", lambda q, **k: calls.append(1) or ([RES, PAID], [], []))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    w = explorer(qtbot, ctx)
    msgs = []
    w.explore.message.connect(msgs.append)
    w._history_picked("lapin")
    assert w.filter_bar.texte.text() == "lapin" and [r.key for r in w.explore.results.values()] == [RES.key]   # cache tout de suite
    assert not w.search_banner.active and skeletons(w) == 0
    qtbot.waitUntil(lambda: not w.explore.busy, timeout=3000)
    assert len(calls) == 1 and len(w.explore.results) == 2 and msgs == [] and not w.search_banner.active


def test_thumbnail_reloaded_after_merge_fills_thumb_url(qtbot, ctx, monkeypatch):
    img = QImage(4, 4, QImage.Format.Format_RGB32)
    img.fill(0xFF00AA00)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    got = []
    monkeypatch.setattr(explore, "thumbnail", lambda url, src, **k: got.append(url) or bytes(buf.data()))
    w = setup(qtbot, ctx, results=[res(1, thumb_url="")])
    mid = next(iter(w.explore.results))
    assert mid not in w.loader._external
    w.explore.replace_result(mid, dataclasses.replace(w.explore.results[mid], thumb_url="https://www.bunnycup.com/n.jpg"))
    qtbot.waitUntil(lambda: mid in w.loader._external, timeout=3000)
    assert "https://www.bunnycup.com/n.jpg" in got
    w.loader.set_external(mid, w.loader._external[mid])      # URL changée : l'ancienne vignette est retirée avant rechargement
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    w.explore.replace_result(mid, dataclasses.replace(w.explore.results[mid], thumb_url="https://www.bunnycup.com/n2.jpg"))
    assert mid not in w.loader._external


# --- vitesse : images et titres d'abord, fiches ensuite ---------------------------------------------------------
def _png() -> bytes:
    img = QImage(4, 4, QImage.Format.Format_RGB32)
    img.fill(0xFF00AA00)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def _slow_search(monkeypatch, n=24):
    items = [res(i, thumb_url=f"https://www.bunnycup.com/t{i}.jpg") for i in range(1, n + 1)]
    fake_search(monkeypatch, lambda on_source, cancel: (on_source(SourceEvent("bunnycup", results=items)) or items, []))
    return items


def _wall(qtbot, ctx, monkeypatch, workers, delay=0.2, n=24):
    """Temps entre la recherche et l'arrivée de TOUTES les vignettes (miniature factice de 200 ms)."""
    import time
    monkeypatch.setattr("ui.explore_search.THUMB_WORKERS", workers)
    png = _png()
    monkeypatch.setattr(explore, "thumbnail", lambda url, src, **k: time.sleep(delay) or png)
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: ({"ok": True, "fetched_at": 4e9}, False))
    _slow_search(monkeypatch, n)
    w = explorer(qtbot, ctx, cols=4, rows=3)
    t0 = time.monotonic()
    w.explore.run("lapin")
    qtbot.waitUntil(lambda: len(w.loader._external) == n, timeout=15000)
    return time.monotonic() - t0


def test_thumbnails_load_in_parallel(qtbot, ctx, monkeypatch):
    seq = _wall(qtbot, ctx, monkeypatch, 1)
    par = _wall(qtbot, ctx, monkeypatch, 8)
    print(f"\n24 vignettes x 200 ms : 1 fil {seq:.2f} s -> 8 fils {par:.2f} s (x{seq / par:.1f})")
    assert seq >= 24 * 0.2 and par < seq / 4


def test_visible_cards_first_then_details_after_visible_thumbs(qtbot, ctx, monkeypatch):
    import time
    started, fetched = [], []
    png = _png()
    lock = threading.Lock()

    def thumb(url, src, **k):
        with lock:
            started.append((time.monotonic(), url))
        time.sleep(0.15)
        return png

    monkeypatch.setattr("ui.explore_search.THUMB_WORKERS", 2)
    monkeypatch.setattr(explore, "thumbnail", thumb)
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (None, False))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: fetched.append(time.monotonic()) or {})
    _slow_search(monkeypatch, 16)
    w = explorer(qtbot, ctx, cols=4, rows=1)                         # 4 cartes visibles
    w.explore.run("lapin")
    qtbot.waitUntil(lambda: len(w.loader._external) == 16 and len(fetched) >= 1, timeout=10000)
    first_four = {f"https://www.bunnycup.com/t{i}.jpg" for i in range(1, 5)}
    order = [u for _t, u in sorted(started)]
    assert set(order[:4]) == first_four                              # cartes visibles d'abord
    last_visible = max(t for t, u in started if u in first_four) + 0.15
    assert min(fetched) >= last_visible - 0.05                       # fiches (réseau) seulement après les vignettes visibles


def test_card_height_follows_enrichment_without_relayout_gap(qtbot, ctx, monkeypatch, tmp_path):
    (tmp_path / "lib").mkdir()
    ctx.folders.add(tmp_path / "lib")                                # une bibliothèque : sans elle, la grille est une page vide
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: _png())
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (None, True))
    gate = threading.Event()
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: gate.wait(5) and {
        "url": r.page_url, "fetched_at": 4e9, "ok": True, "error": "", "formats": ["pes"], "dims": "100x150", "images": [], "files": []})
    items = [res(i) for i in range(1, 7)]
    fake_search(monkeypatch, lambda on_source, cancel: (on_source(SourceEvent("bunnycup", results=items)) or items, []))
    w = explorer(qtbot, ctx, cols=3, rows=2)
    ctx.settings.set("explore_card_fields", ["formats"])
    w.explore.run("lapin")
    qtbot.waitUntil(lambda: not w.explore.busy and len(w.explore.results) == 6, timeout=3000)
    assert w.explore.card_lines == (False, False)
    idx = w.grid.motifs.index(0)
    short = w.grid.visualRect(idx).height()
    gate.set()
    qtbot.waitUntil(lambda: w.explore.card_lines == (True, False), timeout=5000)
    qtbot.waitUntil(lambda: w.grid.visualRect(idx).height() == w.grid.delegate.sizeHint(None, idx).height() > short, timeout=3000)


# --- objectif n° 1 : une image dans chaque vignette -------------------------------------------------------------
def test_thumbnail_falls_back_to_other_images_when_first_fails(qtbot, ctx, monkeypatch):
    png, got = _png(), []

    def thumb(url, src, **k):
        got.append(url)
        if url.endswith("bad.jpg"):
            raise OSError("délai dépassé")
        return b"pas une image" if url.endswith("junk.jpg") else png
    monkeypatch.setattr(explore, "thumbnail", thumb)
    r = res(1, thumb_url="https://www.bunnycup.com/bad.jpg",
            images=("https://www.bunnycup.com/junk.jpg", "https://www.bunnycup.com/ok.jpg"))
    w = setup(qtbot, ctx, results=[r])
    mid = next(iter(w.explore.results))
    qtbot.waitUntil(lambda: mid in w.loader._external, timeout=3000)
    assert got[-1].endswith("ok.jpg")


def test_detail_image_fills_empty_grid_thumbnail(qtbot, ctx, monkeypatch):
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    w = setup(qtbot, ctx, results=[res(1, thumb_url="")])
    mid = next(iter(w.explore.results))
    pm = QPixmap.fromImage(QImage.fromData(_png()))
    w.properties.explore_sheet.image_ready.emit(mid, pm)       # image affichée dans Details
    assert w.loader.external(mid) is pm
    other = QPixmap.fromImage(QImage.fromData(_png()))
    w.explore.set_thumb(mid, other)                             # une vignette déjà posée n'est jamais remplacée
    assert w.loader.external(mid) is pm
