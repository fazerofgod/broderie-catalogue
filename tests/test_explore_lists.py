"""Listes de sources d'Explorer et export / import v2 (aucun accès réseau : session factice)."""
from __future__ import annotations

import json

import pytest

from core import explore, explore_extract, explore_lists as el, explore_sites_io

RULE = {"kind": "cards", "container": "li.product", "link": "a", "img": "img", "title": "h2.t", "price": "span.price"}
MID = "m:" + explore_extract.fingerprint(RULE)


class Store(dict):
    def get(self, k, default=None):
        return dict.get(self, k, default)

    def set(self, k, v):
        self[k] = v


class Resp:
    def __init__(self, status=200, body=b"", headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}

    def iter_content(self, n):
        yield self.body

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class Sess:
    def __init__(self, *resps):
        self.resps, self.calls = list(resps), []

    def get(self, url, headers=None, **kw):
        self.calls.append((url, headers))
        return self.resps.pop(0)


def site(name, url, typ="free", mid=MID):
    return {"id": "custom:x", "name": name, "url": url, "type": typ, "enabled": True, "method_id": mid}


def export(*sites):
    return {"format": explore_sites_io.EXPORT_FORMAT, "version": 1, "sites": list(sites),
            "methods": {MID: {"fingerprint": MID[2:], "rule": RULE, "created_at": ""}}}


def body(*sites) -> bytes:
    return json.dumps(export(*sites)).encode()


def subscribe(st, url="https://raw.githubusercontent.com/u/r/main/l.json", name="L"):
    return el.add_list(st, url, name)


def test_export_v2_roundtrip_with_settings_saved_and_lists(tmp_path):
    st = Store({explore.KEY_SITES: [site("A", "https://a.test/?q={q}")], "explore_methods": {MID: {"fingerprint": MID[2:], "rule": RULE}},
                "explore_card_fields": ["price", "dims"], "explore_group": True, "explore_download_dir": str(tmp_path),
                el.KEY_SAVED: ["fleur", "chat"]})
    subscribe(st)
    data = json.loads(json.dumps(el.build_export(st)))
    assert data["version"] == 2 and data["saved_searches"] == ["fleur", "chat"] and len(data["lists"]) == 1
    assert "results" not in json.dumps(data["saved_searches"])
    dst = Store()
    got = el.apply_import(dst, data)
    assert got == {"sites": 1, "saved": 2, "lists": 1}
    assert dst["explore_card_fields"] == ["price", "dims"] and dst["explore_group"] is True
    assert dst["explore_download_dir"] == str(tmp_path)
    assert dst[el.KEY_SAVED] == ["fleur", "chat"] and dst[el.KEY_HISTORY] == ["fleur", "chat"]
    assert dst["explore_methods"] and len(el.get_lists(dst)) == 1
    again = el.apply_import(dst, data)                                  # fusion : aucun doublon
    assert again == {"sites": 0, "saved": 0, "lists": 0} and dst[el.KEY_SAVED] == ["fleur", "chat"]


def test_import_v1_still_ok_and_invalid_extras_ignored(tmp_path):
    st = Store()
    assert el.apply_import(st, export(site("A", "https://a.test/?q={q}")))["sites"] == 1 and "explore_group" not in st
    bad = {**export(), "version": 2, "unknown": 1,
           "settings": {"explore_card_fields": "x", "explore_group": "oui", "explore_download_dir": str(tmp_path / "absent"), "autre": 1},
           "saved_searches": ["Chat ", 3, "", "chat", None], "lists": [{"url": "http://x.test/l.json"}, {"url": "https://127.0.0.1/l"}, 5]}
    got = el.apply_import(st, bad)
    assert not {"explore_group", "explore_download_dir", "autre"} & set(st) and got["lists"] == 0
    assert st[el.KEY_SAVED] == ["Chat", "chat"] or st[el.KEY_SAVED] == ["Chat"]       # « chat » = doublon de « Chat »
    assert explore_sites_io.import_extras({**bad, "settings": {"explore_card_fields": ["dims", "zzz"]}})["settings"] == {"explore_card_fields": ["dims"]}


def test_fetch_etag_304_oversize_and_refused_hosts():
    st = Store()
    lst = subscribe(st)
    ok = Sess(Resp(200, body(site("A", "https://a.test/?q={q}")), {"ETag": '"v1"'}))
    out = el.refresh_list(lst, ok, now=100)
    assert out["error"] == "" and out["etag"] == '"v1"' and out["fetched_at"] == 100 and el.count_sites(out) == 1
    sess = Sess(Resp(304))
    again = el.refresh_list(out, sess, now=200)
    assert sess.calls[0][1]["If-None-Match"] == '"v1"' and again["fetched_at"] == 200 and el.count_sites(again) == 1
    big = el.refresh_list(again, Sess(Resp(200, b"x", {"Content-Length": str(el.MAX_BYTES + 1)})), now=300)
    assert "volumineux" in big["error"] and big["fetched_at"] == 200 and el.count_sites(big) == 1      # cache conservé
    assert "volumineux" in el.refresh_list(again, Sess(Resp(200, b"x" * (el.MAX_BYTES + 1))))["error"]
    assert el.add_list(st, "http://raw.githubusercontent.com/x.json") is None and el.add_list(st, "https://localhost/x.json") is None
    http = {**lst, "url": "http://example.com/l.json"}
    assert el.refresh_list(http, Sess())["error"]
    priv = Sess(Resp(302, headers={"Location": "https://192.168.0.5/l.json"}))
    assert el.refresh_list({**lst, "etag": ""}, priv)["error"] and not priv.resps
    assert el.refresh_list(lst, Sess(Resp(200, b"pas du json")))["error"]


def test_dedupe_order_overrides_and_removed_site_disappears():
    st = Store({explore.KEY_SITES: [site("Perso", "https://dup.test/?q={q}")]})
    l1, l2 = subscribe(st, name="L1"), subscribe(st, "https://raw.githubusercontent.com/u/r/main/2.json", "L2")
    el.refresh_list(l1, Sess(Resp(200, body(site("Doublon", "https://DUP.test/?q={q}"), site("B", "https://b.test/?q={q}")))), now=1)
    el.refresh_list(l2, Sess(Resp(200, body(site("B bis", "https://b.test?q={q}"), site("C", "https://c.test/?q={q}")))), now=1)
    eff = el.effective_sites(st)
    names = [s["name"] for s in eff if s["url"]]
    assert names == ["Perso", "B", "C"]                         # perso d'abord, puis listes dans l'ordre, doublons retirés
    b = next(s for s in eff if s["name"] == "B")
    assert b["id"].startswith(f"list:{l1['id']}:") and b["origin"] == "L1" and b["enabled"]
    assert el.effective_methods(st)[MID]["rule"] == RULE
    el.set_site_enabled(st, b["id"], False)
    el.refresh_list(l1, Sess(Resp(200, body(site("B renommé", "https://b.test/?q={q}"), site("D", "https://d.test/?q={q}")))), now=2)
    eff = el.effective_sites(st)
    b2 = next(s for s in eff if s["url"] == "https://b.test/?q={q}")
    assert b2["id"] == b["id"] and b2["enabled"] is False and b2["name"] == "B renommé"      # id stable, choix gardé
    el.refresh_list(l1, Sess(Resp(200, body(site("D", "https://d.test/?q={q}")))), now=3)
    assert "https://b.test/?q={q}" not in [s["url"] for s in el.effective_sites(st) if s["id"].startswith(f"list:{l1['id']}")]
    el.set_enabled(st, l2["id"], False)
    assert [s["name"] for s in el.effective_sites(st) if s["url"]] == ["Perso", "D"]


def test_refresh_all_only_due_and_errors_stored():
    st = Store()
    a = subscribe(st)
    big = 10 * el.REFRESH_S
    assert el.refresh_all(st, session=Sess(Resp(500)), now=big) and "500" in el.get_lists(st)[0]["error"]
    st[el.KEY_LISTS][0]["fetched_at"] = float(big)
    assert not el.refresh_all(st, session=Sess(), now=big + 60)             # pas encore due
    assert el.refresh_all(st, session=Sess(Resp(200, body(site("A", "https://a.test/?q={q}")))), now=big + el.REFRESH_S)
    assert el.get_lists(st)[0]["error"] == "" and a["id"] == el.get_lists(st)[0]["id"]


def test_search_keys_match_ui():
    from ui.widgets import search_history as sh
    assert (el.KEY_HISTORY, el.KEY_SAVED) == (sh.KEY, sh.KEY_EXTERNAL)


def test_explore_sites_widget_shows_list_sites_read_only(qtbot, ctx):
    from PySide6.QtCore import Qt
    from ui.widgets.settings.search import ExploreSites
    lst = el.add_list(ctx.settings, "https://raw.githubusercontent.com/u/r/main/l.json", "Ma liste")
    el.refresh_list(lst, Sess(Resp(200, body(site("Distant", "https://far.test/?q={q}")))), now=1)
    el.refresh_all(ctx.settings, session=Sess(Resp(200, body(site("Distant", "https://far.test/?q={q}")))), force=True)
    w = ExploreSites(ctx)
    qtbot.addWidget(w)
    items = [w.sites.item(i) for i in range(w.sites.count())]
    it = next(i for i in items if "Distant" in i.text())
    assert "liste Ma liste" in it.text() or "list Ma liste" in it.text()
    w.sites.setCurrentItem(it)
    assert not w.remove_btn.isEnabled() and not w.edit_btn.isEnabled()
    it.setCheckState(Qt.CheckState.Unchecked)                              # seul l'interrupteur est permis
    sid = it.data(Qt.ItemDataRole.UserRole)[0]
    assert ctx.settings.get(el.KEY_OVERRIDES)[sid] is False
    assert all(not s["id"].startswith("list:") for s in ctx.settings.get(explore.KEY_SITES, []))
    assert explore.source_names()[sid] == "Distant"


def test_list_import_keeps_render_and_via_browser_flags(tmp_path):
    st = Store()
    lst = subscribe(st)
    e = {**site("A", "https://a.test/?q={q}"), "via_browser": True, "render": True}
    el._write_cache(lst, json.dumps(export(e)).encode())
    (s,) = el.list_sites(lst)
    assert s["via_browser"] is True and s["render"] is True
