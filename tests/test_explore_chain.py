"""Chaîne d'extraction des sites personnalisés : API de plateforme, JSON embarqué, règle devinée mémorisée, rendu JavaScript.
Aucun accès réseau (FakeSession) ni QtWebEngine (faux `browser_fetch`)."""
from __future__ import annotations

import json
import threading
import time

import pytest

from core import explore, explore_extract as ex, explore_sites_io
from tests.test_explore import FakeSession

URL = "https://shop.example/search?q={q}"
CARDS = "<ul>" + "".join(f'<li class="card"><a href="/p/{i}"><h3>Rose {i}</h3><img src="/t/{i}.jpg"></a></li>' for i in range(4)) + "</ul>"
SHOPIFY_SUGGEST = {"resources": {"results": {"products": [
    {"title": "Rose (Lace)", "url": "/products/rose-lace?_pos=1&_sid=x", "price": "1.40", "body": "<p>Dentelle</p>",
     "image": "https://cdn.shopify.com/s/files/1/0/files/A7253.jpg?v=1", "tags": ["lace", "type:free"]},
    {"title": "Rose 2", "url": "/products/rose-2", "price": "0.00", "image": "https://cdn.shopify.com/s/files/1/0/files/B_1024x1024.jpg"}]}}}
NEXT = {"props": {"pageProps": {"menu": [{"title": "Accueil", "url": "/", "image": "/a.png"}],
                                "items": [{"name": f"Fleur {i}", "slug": f"f{i}", "href": f"/d/{i}", "thumbnail": {"src": f"/img/{i}.jpg"},
                                           "price": 3} for i in range(3)]}}}


def _html(body="", scripts=""):
    return f"<html><head>{scripts}</head><body>{body}</body></html>".encode()


def _site(**kw):
    return {"id": explore.custom_id("S", URL), "name": "S", "url": URL, "enabled": True, "type": "free", "method_id": "", **kw}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    explore._LEARNED.clear()
    explore._STAGED.clear()
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    explore.register_sites([_site()])
    yield
    explore._LEARNED.clear()
    explore._STAGED.clear()


def _run(site, sess, methods=None, query="rose"):
    return explore._search_custom(site, query, sess, None, 60, methods)


class Browser:
    def __init__(self, html):
        self.html, self.calls = html.decode() if isinstance(html, bytes) else html, []

    def __call__(self, url, cancel=None, render=False):
        self.calls.append((url, render))
        return self.html


# --- analyseurs -----------------------------------------------------------------------------------------
def test_parse_shopify_suggest_image_moyenne_et_prix():
    res = ex.parse_shopify_suggest(SHOPIFY_SUGGEST, "https://shop.example/search?q=rose", "s", "USD")
    assert [r.title for r in res] == ["Rose (Lace)", "Rose 2"]
    assert res[0].page_url == "https://shop.example/products/rose-lace" and res[0].price == "$1.40"
    assert res[0].thumb_url.endswith("A7253.jpg?v=1&width=400") and res[0].images[0].endswith("?v=1")
    assert res[1].thumb_url.endswith("B_400x.jpg") and res[1].price == "0" and res[0].tags == ("lace",)


def test_medium_ne_touche_que_shopify():
    assert ex.medium("https://x.example/a.jpg") == "https://x.example/a.jpg"
    assert ex.medium("https://shop.example/cdn/shop/files/a_200x.jpg") == "https://shop.example/cdn/shop/files/a_200x.jpg"
    assert ex.medium("https://shop.example/cdn/shop/files/a.jpg?v=2&width=800").endswith("width=800")


def test_srcset_prefere_une_taille_moyenne():
    assert ex._srcset_best("/s.jpg 200w, /m.jpg 600w, /l.jpg 1200w") == "/m.jpg"
    assert ex._srcset_best("/s.jpg 200w, /m.jpg 300w") == "/m.jpg"
    assert ex._srcset_best("/a.webp 1x, /b.webp 2x") == "/b.webp"


def test_embedded_json_next_et_window():
    page = _html(scripts=f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(NEXT)}</script>').decode()
    res = ex.parse_embedded_json(page, "https://shop.example/s?q=1", "s")
    assert [r.title for r in res] == ["Fleur 0", "Fleur 1", "Fleur 2"]          # le menu (1 entrée) est écarté
    assert res[0].page_url == "https://shop.example/d/0" and res[0].thumb_url == "https://shop.example/img/0.jpg" and res[0].price
    win = f"<script>window.__STATE__ = {json.dumps(NEXT)};</script>"
    assert len(ex.parse_embedded_json(win, "https://shop.example/s", "s")) == 3
    assert ex.parse_embedded_json("<script>window.__X__ = {broken</script>", "https://shop.example/", "s") == []
    other = json.dumps({"l": [{"title": "A", "url": "https://evil.example/a", "image": "/i.jpg"}] * 3})
    assert ex.parse_embedded_json(f'<script type="application/json">{other}</script>', "https://shop.example/", "s") == []


def test_parse_wp_posts_image_moyenne():
    post = {"link": "https://shop.example/rose/", "title": {"rendered": "Rose &amp; co"}, "excerpt": {"rendered": "<p>x</p>"},
            "_embedded": {"wp:featuredmedia": [{"source_url": "https://shop.example/full.jpg", "media_details": {"sizes": {
                "medium_large": {"source_url": "https://shop.example/ml.jpg"}}}}]}}
    (r,) = ex.parse_wp_posts([post, {"link": "https://shop.example/noimg/", "title": {"rendered": "Sans image"}}], "https://shop.example/", "s")
    assert (r.title, r.thumb_url) == ("Rose & co", "https://shop.example/ml.jpg")


def test_detect_ordre_plateforme_json_cartes():
    page = ('<script>var u="https://cdn.shopify.com/s/files/x.jpg"</script>' + CARDS + "wp-json").encode().decode()
    assert [r["kind"] for r in ex.detect(page, "https://shop.example/s")] == ["shopify", "cards", "wp"]
    assert all(explore.valid_rule(r) for r in ({"kind": "shopify"}, {"kind": "wp"}, {"kind": "embedded"}))


# --- chaîne ---------------------------------------------------------------------------------------------
def test_chaine_shopify_detecte_puis_memorise():
    sess = FakeSession({"suggest.json": json.dumps(SHOPIFY_SUGGEST).encode(),
                        "shop.example/search": _html("cdn.shopify.com/s/files/1/a.jpg")})
    res = _run(_site(), sess)
    assert [r.title for r in res] == ["Rose (Lace)", "Rose 2"] and any("resources[type]=product" in c for c in sess.calls)
    assert explore._LEARNED == {}                       # 2 résultats : sous le seuil de mémorisation (3)


def test_chaine_methode_api_sans_lire_la_page():
    sess = FakeSession({"suggest.json": json.dumps(SHOPIFY_SUGGEST).encode(), "cart.js": b'{"currency":"USD"}'})
    methods = {"m:1": {"fingerprint": "1", "rule": {"kind": "shopify"}, "created_at": ""}}
    res = _run(_site(method_id="m:1"), sess, methods)
    assert len(res) == 2 and not any("/search?" in c for c in sess.calls)     # page de recherche jamais lue
    assert res[0].price == "$1.40"                      # devise de la boutique : `/cart.js` (absente de suggest.json)


def test_chaine_api_en_echec_continue_vers_json_embarque():
    page = _html("cdn.shopify.com/s/files/x", f'<script type="application/json">{json.dumps(NEXT)}</script>')
    res = _run(_site(), FakeSession({"shop.example/search": page}))                  # suggest.json : 404
    assert [r.title for r in res] == ["Fleur 0", "Fleur 1", "Fleur 2"]
    assert explore._LEARNED[_site()["id"]]["rule"] == {"kind": "embedded"}


def test_chaine_cartes_devinees_deposees_pour_l_interface():
    res = _run(_site(), FakeSession({"shop.example/search": _html(CARDS)}))
    assert len(res) == 4
    learned = explore._LEARNED[_site()["id"]]
    assert learned["rule"]["kind"] == "cards" and not learned.get("render")


class _Settings:
    def __init__(self, data):
        self.data = data

    def get(self, k, d=None):
        return self.data.get(k, d)

    def set(self, k, v):
        self.data[k] = v


def test_persistance_regle_apprise_par_le_fil_interface():
    _run(_site(), FakeSession({"shop.example/search": _html(CARDS)}))
    st = _Settings({explore.KEY_SITES: [_site()], explore.KEY_METHODS: {"m:old": {"rule": {"kind": "jsonld"}}}})
    flagged = explore.flag_browser_sites(st.get(explore.KEY_SITES))
    (site,) = [s for s in flagged if s["id"] == _site()["id"]]
    assert site["method_id"].startswith("m:") and explore._LEARNED == {}
    explore.save_sites(st, flagged)
    meths = st.get(explore.KEY_METHODS)
    assert meths[site["method_id"]]["rule"]["kind"] == "cards" and "m:old" in meths and explore._STAGED == {}
    assert explore.flag_browser_sites(st.get(explore.KEY_SITES)) is None             # rien de nouveau : pas de réécriture


def test_regle_apprise_n_ecrase_pas_la_methode_choisie():
    explore._learn(_site()["id"], rule={"kind": "cards", "container": "li.x", "link": "a", "img": "img", "title": "", "price": ""})
    flagged = explore.flag_browser_sites([_site(method_id="m:mine")])
    assert flagged is None
    explore._learn(_site()["id"], rule={"kind": "embedded"}, replace=True)           # méthode enregistrée devenue muette
    assert explore.flag_browser_sites([_site(method_id="m:mine")])[0]["method_id"] != "m:mine"


def test_fragment_va_directement_au_rendu():
    tmpl = "https://shop.example/designs#/?pgsearch={q}"
    sess = FakeSession({})
    fb = Browser(_html(CARDS))
    explore.browser_fetch = fb
    res = _run(_site(url=tmpl), sess)
    assert len(res) == 4 and sess.calls == [] and fb.calls == [("https://shop.example/designs#/?pgsearch=rose", True)]
    assert "render" not in explore._LEARNED.get(_site(url=tmpl)["id"], {})           # déjà imposé par l'adresse : rien à mémoriser


def test_fragment_sans_navigateur_bloque_vers_lien():
    with pytest.raises(explore.Blocked):
        _run(_site(url="https://shop.example/designs#/?pgsearch={q}"), FakeSession({}))


def test_fragment_page_hors_sujet_donne_rien_et_pas_de_generique():
    tmpl = "https://shop.example/designs#/?pgsearch={q}"
    explore.browser_fetch = Browser(_html(CARDS.replace("Rose", "Menu")))
    assert _run(_site(url=tmpl), FakeSession({})) == []


def test_statique_vide_puis_rendu_memorise_render():
    sess = FakeSession({"shop.example/search": _html("<p>JS only</p>")})
    fb = Browser(_html(CARDS))
    explore.browser_fetch = fb
    res = _run(_site(), sess)
    assert len(res) == 4 and fb.calls[-1][1] is True
    learned = explore._LEARNED[_site()["id"]]
    assert learned["render"] is True and learned["rule"]["kind"] == "cards"
    flagged = explore.flag_browser_sites([_site()])
    assert flagged[0]["render"] is True and not flagged[0].get("via_browser")


def test_site_render_saute_la_lecture_statique():
    sess, fb = FakeSession({}), Browser(_html(CARDS))
    explore.browser_fetch = fb
    assert len(_run(_site(render=True), sess)) == 4 and sess.calls == [] and fb.calls[0][1] is True


def test_tout_echoue_lien_seulement():
    sid = _site()["id"]
    explore.browser_fetch = Browser(_html("<p>rien</p>"))
    sites = [{"id": x, "enabled": False} for x in explore.SOURCES] + [_site()]
    res, errs, links = explore.search("rose", sites=sites, session=FakeSession({"shop.example/search": _html("<p>JS only</p>")}),
                                      with_links=True)
    assert res == [] and errs == [] and [(e.site_id, e.link_url) for e in links] == [(sid, "https://shop.example/search?q=rose")]
    assert explore._LEARNED == {}


def test_repli_generique_apres_les_etapes_structurees():
    page = _html('<a href="/p/1"><img src="/t1.jpg" alt="Un"></a><a href="/p/2"><img src="/t2.jpg" alt="Deux"></a>')
    res = _run(_site(), FakeSession({"shop.example/search": page}))
    assert [r.title for r in res] == ["Un", "Deux"] and explore._LEARNED == {}        # < 3 cartes : pas de règle devinée


def test_images_attente_ecartees_et_attribut_name():
    cards = "".join(f'<li class="c"><a href="/p/{i}"><h3>T{i}</h3><img src="/loading.gif" name="https://img.example/{i}.webp"></a></li>'
                    for i in range(3))
    (rule,) = [r for r in ex.detect(f"<ul>{cards}</ul>", "https://shop.example/s") if r["kind"] == "cards"]
    assert [r.thumb_url for r in ex.apply(rule, f"<ul>{cards}</ul>", "https://shop.example/s", "s")][0] == "https://img.example/0.webp"
    assert ex._attr_img(ex.parse_tree('<img src="/x-placeholder.webp">').kids[0]) == ""
    nxt = '<img src="/_next/image?url=a&w=3840" srcset="/_next/image?url=a&w=256 256w, /_next/image?url=a&w=640 640w">'
    assert ex._attr_img(ex.parse_tree(nxt).kids[0]) == "/_next/image?url=a&w=640"     # vignette, pas l'image géante


# --- drapeau `render` : normalisation, export, import -------------------------------------------------
def test_render_normalise_exporte_importe():
    (s,) = [x for x in explore.normalize_sites([_site(render=True)]) if x["id"].startswith(explore.CUSTOM_PREFIX)]
    assert s["render"] is True
    assert "render" not in [x for x in explore.normalize_sites([_site(render="oui")]) if x["id"].startswith("custom:")][0]
    data = explore_sites_io.export_sites([_site(render=True)], {})
    assert data["sites"][0]["render"] is True
    entries, _ = explore_sites_io.valid_entries(data)
    assert entries[0]["render"] is True
    sites, _, added = explore_sites_io.import_sites(data, [], {})
    assert added == 1 and [x for x in sites if x["id"].startswith("custom:")][0]["render"] is True


# --- navigateur : attente de stabilisation du DOM ---------------------------------------------------------
def test_webfetch_rendu_pret_quand_le_dom_est_stable(qapp, monkeypatch):
    from ui import web_fetch
    wf = web_fetch.WebFetcher()
    wf._job = web_fetch._Job("https://shop.example/", 25, None, render=True)
    clock = [100.0]
    monkeypatch.setattr(web_fetch.time, "monotonic", lambda: clock[0])
    wf._loaded_at, wf._ready, wf._count = 100.0, False, -1
    for t, n, ready in ((100.0, 0, False), (101.0, 5, False), (103.0, 5, False), (104.5, 5, True)):
        clock[0] = t
        wf._on_count(n)
        assert wf._ready is ready, (t, n)
    wf._ready, wf._count, clock[0] = False, 0, 100.0
    wf._on_count(0)
    clock[0] = 116.0
    wf._on_count(0)
    assert wf._ready                                    # 15 s écoulées sans image : on lit quand même
    wf._job = None
