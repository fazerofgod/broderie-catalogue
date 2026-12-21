"""Fiche d'un résultat d'exploration dans l'onglet Propriétés."""
from __future__ import annotations

import threading
import time

import pytest

from core import explore, explore_detail
from ui.state import CatalogueState
from ui.widgets import explore_props
from ui.widgets.properties import PAGE_EXPLORE, PAGE_NONE, PropertiesPanel


def _r(n=1, **kw):
    base = dict(source="x", key=f"k{n}", title=f"Rose {n}", page_url=f"https://ex.test/p{n}", thumb_url="")
    base.update(kw)
    return explore.Result(**base)


def _ok(url, **kw):
    return {"url": url, "fetched_at": time.time(), "ok": True, "error": "", "price": "3,50 €", "formats": ["pes"],
            "dims": "100x150", "description": "Une rose", "author": "Ana", "category": "Fleurs", "images": [], "files": [], **kw}


@pytest.fixture
def panel(ctx, qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (None, True))
    p = PropertiesPanel(ctx, CatalogueState(ctx))
    qtbot.addWidget(p)
    p.result_of = {-1: _r(1), -2: _r(2)}.get
    return p


def test_selection_shows_explore_page(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    panel.show_selection([-1])
    assert panel.stack.currentIndex() == PAGE_EXPLORE
    assert panel.explore_sheet.title.text() == "Rose 1"
    panel.show_selection([-99])                      # inconnu : comportement existant
    assert panel.stack.currentIndex() == PAGE_NONE


def test_fresh_cache_no_fetch(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (_ok(url), False))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: pytest.fail("réseau"))
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert s.price_badge.text() == "3,50 €" and s._shown.formats == ("pes",) and s.status.text().startswith("Mis à jour")


def test_stale_cache_shows_then_updates(panel, qtbot, monkeypatch):
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (_ok(url, author="Vieux"), True))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: _ok(r.page_url, author="Neuf"))
    got = []
    panel.detail_ready.connect(lambda m, r: got.append((m, r)))
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert s._rows["author"][1].text() == "Vieux" and s.status.text() == "Mise à jour…"
    qtbot.waitUntil(lambda: s._rows["author"][1].text() == "Neuf", timeout=3000)
    assert got and got[0][0] == -1 and got[0][1].price == "3,50 €"


def test_refresh_forces(panel, qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (_ok(url), False))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: calls.append(k) or _ok(r.page_url))
    panel.show_selection([-1])
    panel.explore_sheet.refresh_btn.click()
    qtbot.waitUntil(lambda: bool(calls), timeout=3000)
    assert calls[0]["force"] is True


def test_fast_reselection_ignores_stale(panel, qtbot, monkeypatch):
    def fake(r, **k):
        return _ok(r.page_url, author=r.title)
    monkeypatch.setattr(explore_detail, "fetch_detail", fake)
    s = panel.explore_sheet
    panel.show_selection([-1])
    panel.show_selection([-2])
    s._on_detail(-1, _ok("u", author="tardif"))      # résultat de l'ancienne sélection
    assert s._rows["author"][1].text() != "tardif"
    qtbot.waitUntil(lambda: s._rows["author"][1].text() == "Rose 2", timeout=3000)


def test_error_state(panel, qtbot, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail",
                        lambda r, **k: {"url": r.page_url, "fetched_at": time.time(), "ok": False, "error": "HTTP 500"})
    panel.show_selection([-1])
    s = panel.explore_sheet
    qtbot.waitUntil(lambda: "HTTP 500" in s.status.text(), timeout=3000)
    assert s.status.text() == "Impossible de lire la page : HTTP 500" and s.title.text() == "Rose 1"


def test_site_type_and_free_badge(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    seen = []
    panel.site_type_of = lambda src: seen.append(src) or "paid"
    panel.show_selection([-1])
    assert seen == ["x"] and panel.explore_sheet.price_badge.isHidden()


def test_fiche_fraiche_annule_fetch_en_cours_et_hote_passe(panel, qtbot, monkeypatch):
    keys = []
    real = panel._ctx.runner.submit
    monkeypatch.setattr(panel._ctx.runner, "submit", lambda fn, **kw: keys.append(kw.get("key")) or real(fn, **kw))
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (_ok(url), False))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: pytest.fail("réseau"))
    panel.show_selection([-1])
    assert "explore-detail" in keys
    seen = []
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (None, True))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: seen.append(k["host"]) or {})
    monkeypatch.setitem(explore._CUSTOM, "x", ("X", "ex.test", "free"))
    panel.show_selection([-2])
    qtbot.waitUntil(lambda: bool(seen), timeout=3000)
    assert seen == ["ex.test"]


def test_prix_zero_est_gratuit(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    panel.result_of = {-1: _r(1, price="0")}.get
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert s.price_badge.text() == "Gratuit" and not s.price_badge.isHidden()


def test_dims_format():
    assert explore_props.dims_display("100x150") == "10 × 15 cm · 100 × 150 mm"
    assert explore_props.dims_display("105x70") == "10,5 × 7 cm · 105 × 70 mm"
    assert explore_props.dims_display("n/a") == "n/a"


def test_open_page(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    urls = []
    monkeypatch.setattr(explore_props.QDesktopServices, "openUrl", lambda u: urls.append(u.toString()) or True)
    panel.show_selection([-1])
    panel.explore_sheet.open_btn.click()
    assert urls == ["https://ex.test/p1"]


def test_carrousel_si_plusieurs_images(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    panel.result_of = {-1: _r(1, thumb_url="https://ex.test/a.jpg", images=("https://ex.test/b.jpg", "https://ex.test/c.jpg")),
                       -2: _r(2)}.get
    s = panel.explore_sheet
    panel.show_selection([-1])
    assert not s.nav.isHidden() and s.counter.text() == "1/3"
    s.next_btn.click()
    assert s.counter.text() == "2/3"
    s.prev_btn.click()
    s.prev_btn.click()
    assert s.counter.text() == "3/3"                 # boucle
    panel.show_selection([-2])
    assert s.nav.isHidden()


def test_tags_et_ordre(panel, monkeypatch):
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    monkeypatch.setattr(explore_detail, "cached", lambda url, ttl=24: (_ok(url), False))
    panel.result_of = {-1: _r(1, tags=("rose", "fleur"))}.get
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert [w.text() for w in s.tags_host.findChildren(type(s.title))] == ["rose", "fleur", "Fleurs"]
    assert [w.text() for w in s.formats_host.findChildren(type(s.title))] == ["PES"]


def _png(color="red") -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage
    im = QImage(120, 90, QImage.Format.Format_RGB32)
    im.fill(QColor(color))
    b = QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    im.save(b, "PNG")
    return bytes(b.data())


def test_image_deja_chargee_pour_la_grille_affichee_tout_de_suite(panel, qtbot, ctx, monkeypatch):
    from PySide6.QtGui import QPixmap
    from ui.thumbs import ThumbLoader
    loader = ThumbLoader(ctx)
    pm = QPixmap()
    pm.loadFromData(_png())
    loader.set_external(-1, pm)
    assert loader.external(-1) is pm and loader.external(-5) is None
    gate, got = threading.Event(), []
    monkeypatch.setattr(explore, "thumbnail", lambda url, src, **k: got.append(url) or _png("blue"))
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: gate.wait(5) and _ok(r.page_url, images=["https://ex.test/big.jpg"]))
    panel.result_of = {-1: _r(1, thumb_url="https://ex.test/t1.jpg")}.get
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert not s.image.pixmap().isNull() and got == []          # tout de suite, sans nouveau téléchargement de la vignette
    gate.set()
    qtbot.waitUntil(lambda: "https://ex.test/big.jpg" in s._pms, timeout=3000)
    assert got == ["https://ex.test/big.jpg"] and s.counter.text() == "1/2"      # le reste de la galerie arrive ensuite, en fond


def test_image_indisponible_affiche_un_etat_visible(panel, qtbot, monkeypatch):
    def boom(url, src, **k):
        raise explore.ExploreError("HTTP 500")
    monkeypatch.setattr(explore, "thumbnail", boom)
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    panel.result_of = {-1: _r(1, thumb_url="https://ex.test/t1.jpg")}.get
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert s.image.text() == "Chargement de l'image…" or s.image.text() == "Image indisponible"
    qtbot.waitUntil(lambda: s.image.text() == "Image indisponible", timeout=3000)
    assert s.image.pixmap().isNull()


def test_squelettes_pendant_la_lecture_puis_sections_de_la_page(panel, qtbot, monkeypatch):
    from ui import anim
    anim.set_enabled(False)
    gate = threading.Event()
    extra = {"colors": ["Rouge", "Vert"], "specs": [["Points", "5 200"], ["Fils", "Polyneon"]],
             "related": [{"url": "https://ex.test/p/tulipe", "image": "https://ex.test/t.jpg", "title": "Tulipe"}]}
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: _png())
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda r, **k: gate.wait(5) and _ok(r.page_url, **extra))
    panel.show()
    panel.show_selection([-1])
    s = panel.explore_sheet
    assert not s.skel_desc.isHidden() and not s.skel_rows.isHidden() and not s.skel_desc._timer.isActive()   # figés sans animations
    assert s.colors_title.isHidden() and s.specs_title.isHidden() and s.related_title.isHidden()               # sections vides : masquées
    gate.set()
    qtbot.waitUntil(lambda: s.colors_title.isVisibleTo(s), timeout=3000)
    assert s.skel_desc.isHidden() and s.skel_rows.isHidden() and s.desc.text() == "Une rose"
    assert [w.text() for w in s.colors_host.findChildren(type(s.title))] == ["Rouge", "Vert"]
    assert len(s.specs_host.findChildren(type(s.title))) == 4 and not s.specs_title.isHidden()
    (btn,) = s.related_host.findChildren(type(s.next_btn))
    assert btn.toolTip() == "Tulipe"
    qtbot.waitUntil(lambda: not btn.icon().isNull(), timeout=3000)
    urls, chosen = [], []
    monkeypatch.setattr(explore_props.QDesktopServices, "openUrl", lambda u: urls.append(u.toString()) or True)
    btn.click()
    assert urls == ["https://ex.test/p/tulipe"]                  # pas dans les résultats : ouvert dans le navigateur
    s.select_by_url = lambda u: chosen.append(u) or True
    btn.click()
    assert chosen == ["https://ex.test/p/tulipe"] and len(urls) == 1


def test_prix_etranger_converti_avec_original(panel, monkeypatch):
    from tests.test_currency import _seed
    _seed({"USD": 1.0704})
    monkeypatch.setattr(explore_detail, "fetch_detail", lambda *a, **k: {})
    panel.result_of = {-1: _r(1, price="$1.40")}.get
    panel.show_selection([-1])
    assert panel.explore_sheet.price_badge.text() == "≈ 1,31 € ($1.40)"
