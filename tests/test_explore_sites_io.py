"""Explorer : export/import des sites et méthodes, type par défaut, migration des clés globales."""
from __future__ import annotations

import pytest

from core import explore, explore_extract, explore_sites_io
from core.repositories import SettingsRepo
from core.settings import GlobalSettings, RoutedSettings

URL = "https://x.test/?q={q}"
RULE = {"kind": "cards", "container": "li.product", "link": "a", "img": "img", "title": "h2.t", "price": "span.price"}
MID = "m:" + explore_extract.fingerprint(RULE)         # l'import recalcule l'id : il doit égaler l'empreinte de la règle


def _site(url=URL, typ="free", mid=MID):
    return {"id": explore.custom_id("Mon site", url), "name": "Mon site", "url": url, "enabled": True,
            "type": typ, "method_id": mid}


def _methods():
    return {MID: {"fingerprint": MID[2:], "rule": dict(RULE), "created_at": "2026-12-17"}}


def _payload(site=None, methods=None):
    return {"format": explore_sites_io.EXPORT_FORMAT, "version": 1, "sites": [site or _site()],
            "methods": _methods() if methods is None else methods}


def test_export_import_roundtrip():
    data = explore_sites_io.export_sites([_site(typ="paid")], _methods())
    assert data["format"] == "broderie-explore-sites" and data["version"] == 2 and data["exported_at"].endswith("+00:00")
    sites, meths, added = explore_sites_io.import_sites(data, [], {})
    assert added == 1 and meths == _methods()
    s = next(x for x in sites if x["url"] == URL)
    assert (s["type"], s["method_id"], s["id"]) == ("paid", MID, explore.custom_id("Mon site", URL))
    _, _, again = explore_sites_io.import_sites(data, sites, meths)         # fusion par URL : pas de doublon
    assert again == 0


@pytest.mark.parametrize("site", [_site(url="http://x.test/?q={q}"), _site(url="https://x.test/?q=1"),
                                  {**_site(), "type": "gratuit"}])
def test_import_rejects_bad_sites(site):
    assert explore_sites_io.import_sites(_payload(site), [], {})[2] == 0


@pytest.mark.parametrize("rule", [{**RULE, "title": "h2 > a"}, {**RULE, "link": "a[href]"}, "cards", {"kind": "js"}])
def test_import_bad_rule_drops_method_keeps_site(rule):
    sites, meths, added = explore_sites_io.import_sites(_payload(methods={MID: {"fingerprint": "a", "rule": rule}}), [], {})
    assert added == 1 and meths == {} and next(s for s in sites if s["url"] == URL)["method_id"] == ""


def test_import_drops_unknown_rule_keys_and_checks_format():
    m = {MID: {"fingerprint": "a", "rule": {**RULE, "script": "x"}}}
    assert "script" not in explore_sites_io.import_sites(_payload(methods=m), [], {})[1][MID]["rule"]
    with pytest.raises(ValueError):
        explore_sites_io.import_sites({"format": "autre", "version": 1}, [], {})
    with pytest.raises(ValueError):
        explore_sites_io.import_sites({**_payload(), "version": 3}, [], {})


def test_import_recalcule_id_methode_plafonne_et_refuse_hotes_prives():
    d = _payload(site={**_site(mid="m:menteur"), "name": "N" * 200}, methods={"m:menteur": {"fingerprint": "x", "rule": dict(RULE)}})
    sites, meths, _ = explore_sites_io.import_sites(d, [], {})
    s = next(x for x in sites if x["url"] == URL)
    assert s["method_id"] == MID and list(meths) == [MID] and len(s["name"]) == 80
    many = {**_payload(), "sites": [_site(url=f"https://x{i}.test/?q={{q}}") for i in range(300)]}
    assert explore_sites_io.import_sites(many, [], {})[2] <= 200 - len(explore.SOURCES)
    for bad in ("https://localhost/?q={q}", "https://10.0.0.5/?q={q}", "https://nas.local/?q={q}"):
        assert explore_sites_io.import_sites(_payload(_site(url=bad)), [], {})[2] == 0


def test_valid_rule_fullmatch():
    assert not explore.valid_rule({"kind": "cards", "container": "li.product\n"})


def test_valid_rule():
    assert explore.valid_rule({"kind": "jsonld"}) and explore.valid_rule(RULE)
    assert not explore.valid_rule({"kind": "cards", "link": "A b"}) and not explore.valid_rule("woo")


def test_legacy_custom_site_defaults_to_free():
    out = explore.normalize_sites([{"id": explore.custom_id("Mon site", URL), "name": "Mon site", "url": URL}])
    assert out[0]["type"] == "free" and out[0]["method_id"] == "" and all(s["type"] == "free" for s in out)


def test_migration_copies_once(db, tmp_path):
    repo = SettingsRepo(db)
    repo.set("explore_sites", [{"id": "kara"}])
    repo.set("explore_download_dir", "/tmp/dl")
    rs = RoutedSettings(GlobalSettings(tmp_path / "g.json"), repo)
    keys = ("explore_sites", "explore_favorites", "explore_download_dir")
    assert rs.migrate_from_repo(repo, keys, "_migrated_explore") == 2
    assert rs.get("explore_download_dir") == "/tmp/dl"
    repo.set("explore_download_dir", "/autre")
    rs.set("explore_download_dir", "/choix")
    assert rs.migrate_from_repo(repo, keys, "_migrated_explore") == 0 and rs.get("explore_download_dir") == "/choix"
    assert set(keys) <= __import__("core.settings", fromlist=["x"]).GLOBAL_KEYS
