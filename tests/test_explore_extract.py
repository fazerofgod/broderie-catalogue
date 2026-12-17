"""core.explore_extract : détection, extraction, normaliseurs, empreintes, probe. Aucun accès réseau."""
from __future__ import annotations

import json

import pytest

from core import explore, explore_extract as ex
from core.explore import ExploreError
from tests.test_explore import FakeResp, FakeSession, fx

BASE = "https://shop.example/search?q=fleur"


def page(name: str) -> str:
    return fx(name).decode("utf-8")


def test_detect_woo_et_cards():
    rules = ex.detect(page("woo_cards.html"), BASE)
    assert [r["kind"] for r in rules] == ["woo", "cards", "wp"]
    assert rules[1]["container"] == "li.product" and rules[1]["title"].startswith("h2.") and rules[1]["price"] == "span.price"


def test_detect_jsonld():
    assert ex.detect(page("jsonld_itemlist.html"), "https://ld.example/s")[0] == {"kind": "jsonld"}


def test_detect_cards_custom_et_js_only():
    (r,) = ex.detect(page("custom_cards.html"), BASE)
    assert r == {"kind": "cards", "container": "div.card.item", "link": "a", "img": "img", "title": "h3.name",
                 "price": "span.cost.price"}
    assert ex.detect(page("js_only.html"), BASE) == []          # nav sans image, script ignoré


def test_apply_cards_champs():
    (r,) = ex.detect(page("custom_cards.html"), BASE)
    res = ex.apply(r, page("custom_cards.html"), BASE, "custom:x")
    assert [x.title for x in res] == ["Papillon", "Hibou", "Renard"]         # le lien externe est écarté
    p = res[0]
    assert (p.page_url, p.thumb_url, p.price, p.formats, p.dims) == (
        "https://shop.example/m/papillon", "https://shop.example/t/papillon.jpg", "4,99 €", ("pes", "dst"), "100x150")
    assert p.key.startswith("custom:x:") and p.kind == "design"
    assert res[1].dims == "100x150" and res[2].price == "0" and res[2].dims == "102x102"
    assert res[2].thumb_url == "https://shop.example/t/renard2.jpg"           # srcset : la plus petite d'au moins 400 px


def test_apply_selecteur_invalide_et_limite():
    page_ = page("custom_cards.html")
    assert ex.apply({"kind": "cards", "container": "div > a"}, page_, BASE, "s") == []
    (r,) = ex.detect(page_, BASE)
    assert len(ex.apply(r, page_, BASE, "s", limit=2)) == 2


def test_parse_jsonld():
    res = ex.parse_jsonld(page("jsonld_itemlist.html"), "https://ld.example/s", "ld")
    assert [(r.title, r.price, r.thumb_url) for r in res] == [
        ("Chat", "4,50 €", "https://ld.example/i/chat.jpg"), ("Chien", "0", "https://ld.example/i/chien.jpg")]
    assert res[0].description == "Un chat brodé"


def test_parse_jsonld_graph_et_http_ignore():
    doc = json.dumps({"@graph": [{"@type": "Product", "name": "A", "url": "http://x.example/a"},
                                 {"@type": ["Product"], "name": "B", "url": "https://x.example/b",
                                  "offers": [{"price": "5", "priceCurrency": "USD"}]}]})
    res = ex.parse_jsonld(f'<script type="application/ld+json">{doc}</script><script type="application/ld+json">{{oups</script>',
                          "https://x.example/", "s")
    assert [(r.title, r.price) for r in res] == [("B", "$5.00")]


def test_parse_woo():
    data = [{"id": 1, "name": "Rose &amp; Co", "permalink": "https://w.example/p/1", "short_description": "<p>Joli</p>",
             "prices": {"price": "499", "currency_minor_unit": 2, "currency_symbol": "€"},
             "images": [{"src": "https://w.example/a.jpg", "thumbnail": "https://w.example/a-t.jpg"}]},
            {"id": 2, "name": "Gratuit", "permalink": "https://w.example/p/2", "prices": {"price": "0"}}]
    res = ex.parse_woo(data, "w", free_only=False)
    assert (res[0].title, res[0].price, res[0].description, res[0].thumb_url) == ("Rose & Co", "4,99 €", "Joli", "https://w.example/a-t.jpg")
    assert [r.title for r in ex.parse_woo(data, "w", free_only=True)] == ["Gratuit"]


def test_parse_og():
    og = ex.parse_og('<meta property="og:title" content="T &amp; U"><meta content="9.9" property="product:price:amount">'
                     '<meta name="og:image" content="https://i/x.jpg">')
    assert og == {"og:title": "T & U", "product:price:amount": "9.9", "og:image": "https://i/x.jpg"}


@pytest.mark.parametrize("text,cur,want", [
    ("4,99 €", "", "4,99 €"), ("$5.00", "", "$5.00"), ("5", "USD", "$5.00"), ("1.234,56 €", "", "1234,56 €"),
    ("4.99 EUR", "", "4,99 €"), ("Gratuit", "", "0"), ("FREE", "", "0"), ("0,00 €", "", "0"), ("sur devis", "", ""), ("", "", ""),
    ("12", "", "12.00"),
])
def test_norm_price(text, cur, want):
    assert ex.norm_price(text, cur) == want


@pytest.mark.parametrize("text,want", [
    ("10 x 15 cm", "100x150"), ("100×150mm", "100x150"), ("4.5x6.2 cm", "45x62"), ("10,5 x 8 cm", "105x80"),
    ("4x4 in", "102x102"), ('4"x4"', "102x102"), ("10 x 15", ""), ("rien", ""),
])
def test_norm_dims(text, want):
    assert ex.norm_dims(text) == want


def test_norm_formats():
    assert ex.norm_formats("PES, DST ; pes jpg") == ("pes", "dst")
    assert ex.norm_formats([".JEF", "vp3", "zip"]) == ("jef", "vp3")
    assert ex.norm_formats(None) == ()


def test_fingerprint_et_methodes_partagees():
    (r1,) = ex.detect(page("custom_cards.html"), BASE)
    (r2,) = ex.detect(page("custom_cards_other_site.html"), "https://autre-site.example/s?q=x")
    assert ex.fingerprint(r1) == ex.fingerprint({k: r1[k] for k in reversed(list(r1))}) == ex.fingerprint(r2)
    assert len(ex.fingerprint(r1)) == 12
    m1, id1 = ex.match_or_create({}, r1)
    m2, id2 = ex.match_or_create(m1, r2)
    assert id1 == id2 == "m:" + ex.fingerprint(r1) and m2.keys() == m1.keys() and m2[id1]["rule"] == r1
    assert m2[id1]["created_at"].endswith("+00:00")


def test_match_or_create_ne_mute_pas():
    base = {}
    new, _ = ex.match_or_create(base, {"kind": "woo"})
    assert base == {} and len(new) == 1


def test_arbre_tolere_html_casse():
    html = "<ul><li><a href='/1'><img src=/a.jpg>Un<li><a href='/2'><img src=/b.jpg>Deux<li><a href='/3'><img src=/c.jpg>Trois</ul></p>"
    (r,) = ex.detect(html, BASE)
    assert [x.title for x in ex.apply(r, html, BASE, "s")] == ["Un", "Deux", "Trois"]


def test_probe_cards_et_woo_repli():
    sess = FakeSession({"shop.example/search": fx("custom_cards.html")})
    out = ex.probe("https://shop.example/search?q={q}", "fleur", host="shop.example", session=sess)
    assert out["error"] == "" and out["total"] == 3 and out["rule"]["kind"] == "cards"
    assert out["method_fp"] == ex.fingerprint(out["rule"])
    assert out["coverage"] == {"title": 3, "image": 3, "price": 3, "formats": 3, "dims": 3, "description": 0, "link": 3}
    # Woo : l'API répond vide -> repli sur les cartes
    sess = FakeSession({"wp-json": b"[]", "shop.example/search": fx("woo_cards.html")})
    out = ex.probe("https://shop.example/search?q={q}", "x y", host="shop.example", session=sess)
    assert out["rule"]["kind"] == "cards" and any("q=x+y" in c for c in sess.calls)


def test_probe_woo_api():
    data = json.dumps([{"id": 1, "name": "Rose", "permalink": "https://shop.example/p/1", "prices": {"price": "300", "currency_symbol": "€"}}]).encode()
    sess = FakeSession({"wp-json": data, "shop.example/search": fx("woo_cards.html")})
    out = ex.probe("https://shop.example/search?q={q}", "rose", host="shop.example", session=sess)
    assert out["rule"] == {"kind": "woo"} and out["results"][0].price == "3,00 €"
    assert any("search=rose&per_page=40" in c for c in sess.calls)


def test_probe_erreurs():
    out = ex.probe("https://shop.example/s?q={q}", "x", host="shop.example", session=FakeSession({}))
    assert out["error"] and out["rule"] is None and out["total"] == 0           # HTTP 404
    out = ex.probe("http://shop.example/s?q={q}", "x", host="shop.example", session=FakeSession({}))
    assert out["error"]                                                          # pas https
    out = ex.probe("https://shop.example/s?q={q}", "x", host="shop.example", session=FakeSession({"shop": explore.requests.ConnectionError()}))
    assert out["error"] and out["results"] == []
    out = ex.probe("https://shop.example/s?q={q}", "x", host="shop.example", session=FakeSession({"shop": fx("js_only.html")}))
    assert out["error"] == "" and out["rule"] is None


def test_liens_hors_site_ignores_jsonld_et_woo():
    doc = ('{"@type":"Product","name":"A","url":"https://evil.example/a","offers":{"price":"1"}}')
    assert ex.parse_jsonld(f'<script type="application/ld+json">{doc}</script>', "https://ld.example/s", "ld") == []
    data = [{"name": "A", "permalink": "https://evil.example/a", "prices": {"price": "0"}},
            {"name": "B", "permalink": "https://w.example/b", "prices": {"price": "0"}}]
    assert [r.title for r in ex.parse_woo(data, "w", free_only=False, host="w.example")] == ["B"]
    assert len(ex.parse_woo(data, "w", free_only=False)) == 2       # hôte inconnu : pas de restriction


def test_selecteur_fullmatch():
    assert ex.select_all(ex.parse_tree("<li class='a'>x</li>"), "li.a\n") == []


class _BlockedSession:
    def __init__(self):
        self.sent = []

    def get(self, url, headers=None, stream=False, timeout=None, allow_redirects=True):
        self.sent.append((url, headers))
        r = FakeResp(b"<html>Just a moment</html>", url, 403)
        r.headers["cf-mitigated"] = "challenge"
        return r


def test_probe_403_cf_mitigated_leve_blocked_et_envoie_en_tetes_navigateur():
    sess = _BlockedSession()
    out = ex.probe("https://shop.example/search?q={q}", "fleur", host="shop.example", session=sess)
    assert out["blocked"] and out["total"] == 0 and "anti-robot" in out["error"]
    assert sess.sent[0][0] == "https://shop.example/"                       # accueil d'abord (cookies)
    url, h = sess.sent[-1]
    assert h["Referer"] == "https://shop.example/" and "Safari" in h["User-Agent"]
    assert h["Accept-Language"].startswith("fr-FR") and h["Upgrade-Insecure-Requests"] == "1"
    with pytest.raises(explore.Blocked):
        explore._get(sess, url, "probe", max_bytes=1000, host="shop.example")
    assert issubclass(explore.Blocked, ExploreError)


def test_image_repli_cartes_lazy_srcset_source_style_noscript():
    cards = "".join(f'<li class="product"><a href="/p/{i}"><h2 class="t">Motif {i}</h2>{img}</a></li>' for i, img in enumerate([
        '<img src="data:image/gif;base64,xx" data-src="/a.jpg">',
        '<img src="data:x" srcset="/s1.jpg 300w, /s3.jpg 900w, /s2.jpg 600w">',
        '<picture><source srcset="/pic.webp 1x, /pic2.webp 2x"><img src="data:x"></picture>',
        '<img src="data:x"><noscript><img src="/ns.jpg"></noscript>',
        '<img src="data:x" data-original="/orig.jpg">',
    ]))
    page = f"<ul>{cards}</ul><div class='x'></div>"
    rule = {"kind": "cards", "container": "li.product", "link": "a", "img": "img", "title": "h2.t", "price": ""}
    got = [r.thumb_url for r in ex.apply(rule, page, "https://shop.example/s?q=1", "s")]
    assert got == ["https://shop.example/a.jpg", "https://shop.example/s2.jpg", "https://shop.example/pic2.webp",
                   "https://shop.example/ns.jpg", "https://shop.example/orig.jpg"]
    bg = ('<ul>' + "".join(f'<li class="c"><a href="/p/{i}">T{i}</a><div style="background-image: url(\'/bg{i}.jpg\')"></div></li>'
                           for i in range(3)) + '</ul>')
    rule = {"kind": "cards", "container": "li.c", "link": "a", "img": "img", "title": "", "price": ""}
    assert ex.apply(rule, bg, "https://shop.example/s", "s")[1].thumb_url == "https://shop.example/bg1.jpg"


def test_jsonld_image_formes_et_listitem():
    doc = ('{"@type":"ItemList","itemListElement":['
           '{"@type":"Product","name":"A","url":"https://shop.example/a","image":"https://shop.example/a.jpg"},'
           '{"@type":"Product","name":"B","url":"https://shop.example/b","image":["https://shop.example/b.jpg"]},'
           '{"@type":"Product","name":"C","url":"https://shop.example/c","image":{"@type":"ImageObject","url":"https://shop.example/c.jpg"}},'
           '{"@type":"ListItem","image":"https://shop.example/d.jpg","item":{"@type":"Product","name":"D","url":"https://shop.example/d"}}]}')
    res = ex.parse_jsonld(f'<script type="application/ld+json">{doc}</script>', "https://shop.example/s", "s")
    assert [r.thumb_url.rsplit("/", 1)[1] for r in res] == ["a.jpg", "b.jpg", "c.jpg", "d.jpg"]


def test_parse_og_twitter_image():
    assert ex.parse_og('<meta name="twitter:image" content="https://i/t.jpg">') == {"twitter:image": "https://i/t.jpg"}


def test_probe_detail_premier_resultat(monkeypatch, tmp_path):
    from core import explore_detail
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "_sleep", lambda s: None)
    page = ('<html><head><meta property="og:image" content="https://cdn.example/x.jpg"><meta property="og:title" content="Rose | Shop">'
            '<meta name="description" content="Une rose"></head><body>PES DST 10 x 8 cm</body></html>')
    r = explore.Result("probe", "k", "Rose", "https://shop.example/p/1", "")
    rep = explore_detail.first_result_report(r, host="shop.example", session=FakeSession({"/p/1": page.encode()}))
    assert rep["ok"] and rep["image"] == "https://cdn.example/x.jpg" and rep["formats"] == ["pes", "dst"]
    assert rep["dims"] == "100x80" and rep["description"] == "Une rose"
    bad = explore_detail.first_result_report(explore.Result("probe", "k", "Rose", "https://shop.example/p/2", ""),
                                             host="shop.example", session=FakeSession({}))
    assert not bad["ok"] and bad["error"] and bad["image"] == ""
