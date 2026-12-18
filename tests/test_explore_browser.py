"""Repli navigateur intégré d'Explorer : branchement, mémorisation par hôte, garde-fous. Sans réseau ni QtWebEngine."""
from __future__ import annotations

import threading

import pytest

from core import explore, explore_extract as ex, explore_sites_io
from tests.test_explore import FakeResp, FakeSession, fx
from tests.test_explore_extract import _BlockedSession

URL = "https://shop.example/search?q={q}"


class FakeBrowser:
    def __init__(self, html: str):
        self.html, self.calls = html, []

    def __call__(self, url, cancel=None, render=False):
        self.calls.append(url)
        return self.html


def _site(**kw):
    return {"id": explore.custom_id("S", URL), "name": "S", "url": URL, "enabled": True, "type": "free", "method_id": "", **kw}


def test_get_page_repli_navigateur_et_hote_memorise(monkeypatch):
    fb = FakeBrowser("<html>ok</html>")
    monkeypatch.setattr(explore, "browser_fetch", fb)
    sess = _BlockedSession()
    assert explore._get_html(sess, "https://shop.example/a", "probe", host="shop.example") == b"<html>ok</html>"
    assert explore.needs_browser("https://www.shop.example/b") and len(sess.sent) == 1
    explore._get_html(sess, "https://shop.example/b", "probe", host="shop.example")
    assert len(sess.sent) == 1 and len(fb.calls) == 2              # hôte connu : directement le navigateur


def test_sans_browser_fetch_blocked_inchange():
    with pytest.raises(explore.Blocked):
        explore._get_html(_BlockedSession(), "https://shop.example/a", "probe", host="shop.example")


def test_hote_non_autorise_jamais_envoye_au_navigateur(monkeypatch):
    fb = FakeBrowser("x")
    monkeypatch.setattr(explore, "browser_fetch", fb)
    with pytest.raises(explore.Blocked):
        explore._browser_get("https://evil.example/a", "probe", "shop.example")
    assert not fb.calls


def test_search_site_perso_via_navigateur_marque_le_site(monkeypatch):
    monkeypatch.setattr(explore, "browser_fetch", FakeBrowser(fx("custom_cards.html").decode()))
    site = _site()
    sites = [{"id": b, "enabled": False} for b in explore.SOURCES] + [site]
    res, errs = explore.search("fleur", sites=sites, session=_BlockedSession())
    assert [r for r in res if r.kind != "link"] and not errs        # lecture générique, sans méthode enregistrée
    flagged = explore.flag_browser_sites([site])
    assert flagged and flagged[0]["via_browser"] is True and explore.flag_browser_sites(flagged) is None


def test_probe_utilise_le_repli(monkeypatch):
    monkeypatch.setattr(explore, "browser_fetch", FakeBrowser(fx("custom_cards.html").decode()))
    out = ex.probe(URL, "fleur", host="shop.example", session=_BlockedSession())
    assert out["total"] == 3 and out["via_browser"] is True and not out["error"]


def test_probe_sans_blocage_pas_de_navigateur(monkeypatch):
    monkeypatch.setattr(explore, "browser_fetch", FakeBrowser("x"))
    out = ex.probe(URL, "fleur", host="shop.example", session=FakeSession({"shop.example/search": fx("custom_cards.html")}))
    assert out["total"] == 3 and out["via_browser"] is False


def test_drapeau_persiste_par_normalize_export_import():
    s = _site(via_browser=True)
    assert explore.normalize_sites([s])[0]["via_browser"] is True
    assert "via_browser" not in explore.normalize_sites([_site()])[0] and "via_browser" not in explore.normalize_sites([_site(via_browser="oui")])[0]
    data = explore_sites_io.export_sites([s], {})
    assert data["sites"][0]["via_browser"] is True
    data["sites"][0]["url"] = "https://autre.example/?q={q}"
    new, _m, n = explore_sites_io.import_sites(data, [], {})
    assert n == 1 and next(x for x in new if x["id"].startswith("custom:"))["via_browser"] is True
    explore._BROWSER_HOSTS.clear()
    explore.register_sites([s])
    assert explore.needs_browser("https://shop.example/x")


def test_looks_challenge_page():
    assert explore.looks_challenge_page("<html><head><title>Just a moment...</title></head></html>")
    assert explore.looks_challenge_page("<html><script src='/cdn-cgi/challenge-platform/x'></script></html>")
    assert not explore.looks_challenge_page("<html>" + "x" * 30_000 + "challenge-platform</html>")


def test_politesse_par_hote_perso(monkeypatch):
    waits = []
    monkeypatch.setattr(explore, "_sleep", waits.append)
    monkeypatch.setattr(explore, "_clock", lambda: 100.0)
    explore._last_request.clear()
    explore.register_sites([_site()])
    explore._throttle("https://shop.example/a")
    explore._throttle("https://shop.example/b")
    assert waits == [explore.CUSTOM_DELAY]
    explore._last_request.clear()


def test_web_fetch_garde_url_et_import():
    from ui import web_fetch
    assert web_fetch.url_allowed("https://shop.example/x")
    for bad in ("http://shop.example/", "https://127.0.0.1/", "https://localhost/a", "https://10.0.0.1/", "file:///etc/passwd", ""):
        assert not web_fetch.url_allowed(bad)


def test_web_fetch_refuse_hote_prive_avant_toute_file(qtbot):
    from ui import web_fetch
    f = web_fetch.WebFetcher()
    with pytest.raises(explore.ExploreError):
        f.fetch_html("http://shop.example/")
    f.deleteLater()


def test_fetch_html_refuse_thread_gui(qtbot):
    from ui import web_fetch
    f = web_fetch.WebFetcher()
    with pytest.raises(RuntimeError):
        f.fetch_html("https://shop.example/")
    f.deleteLater()


def test_dialogue_affiche_lecture_via_navigateur_et_memorise(qtbot, ctx, monkeypatch):
    from core import explore_detail, explore_links
    from tests import test_settings_search as t
    probe = t._fake_probe(t._res())
    monkeypatch.setattr(ex, "probe", lambda *a, **kw: {**probe(*a, **kw), "via_browser": True})
    monkeypatch.setattr(explore_links, "verify", lambda urls, **kw: {u: "ok" for u in urls})
    monkeypatch.setattr(explore_detail, "first_result_report", lambda r, **kw: t.DETAIL)
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **kw: b"")
    from ui.explore_site_dialog import ExploreSiteDialog
    dlg = ExploreSiteDialog(ctx)
    qtbot.addWidget(dlg)
    t._fill(dlg, qtbot)
    assert "navigateur intégré" in dlg.report.text()
    dlg.save_btn.click()
    assert [x for x in ctx.settings.get(explore.KEY_SITES) if x["id"].startswith("custom:")][0]["via_browser"] is True
