import json
import sys
from pathlib import Path

import pytest

from core import nuancier, paths
from core.spools import Spool, SpoolStore

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_nuancier import OUT, SRC, build  # noqa: E402

CSV = SRC / "madeira_chart.csv"
SOURCES = sorted(SRC.glob("*.csv"))
BUILT = {p.name: build(p) for p in SOURCES}              # nom de fichier de sortie -> dict construit


def _write(tmp_path, **over):
    data = {"format": "broderie-nuancier", "version": 1, "brand": "Test",
            "colors": [{"code": "01", "name": "Rouge", "hex": "#FF0000"}]}
    data.update(over)
    p = tmp_path / "t.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def test_build_csv():
    d = build(CSV)
    cols = d["colors"]
    assert len(cols) == 381
    assert any(c["code"] == "0101" for c in cols)
    keys = {k for k, _ in nuancier.hue_groups()}
    for c in cols:
        assert c["hue_group"] in keys
        assert c["hex"] == "#%02X%02X%02X" % tuple(c["rgb"])
    assert d["spool_defaults"] == {"fiber": "Coton", "plies": 6, "length_m": 8}


@pytest.mark.parametrize("name", sorted(BUILT))
def test_each_source_builds(name):
    d = BUILT[name]
    assert d["colors"], name
    assert len(d["colors"]) <= nuancier.MAX_COLORS
    assert len({c["code"] for c in d["colors"]}) == len(d["colors"])


def test_committed_jsons_are_up_to_date():
    built = {f"{nuancier.slug_of(d['brand'])}.json": d for d in BUILT.values()}
    assert {p.name for p in OUT.glob("*.json")} == set(built)      # aucun JSON orphelin
    for name, d in built.items():
        assert json.loads((OUT / name).read_text(encoding="utf-8")) == d, name


def test_brand_names_and_spool_defaults():
    brands = {d["brand"]: d for d in BUILT.values()}
    assert {"DMC Pearl Cotton", "J&P Coats", "Anchor Multicolour", "Presencia", "Madeira"} <= set(brands)
    assert brands["DMC Pearl Cotton"]["spool_defaults"] == {"fiber": "Coton perlé", "plies": 1, "length_m": None}
    assert brands["Anchor"]["spool_defaults"] == {"fiber": "Coton", "plies": 6, "length_m": None}
    assert brands["Coats Puppets"]["spool_defaults"] == {"fiber": None, "plies": None, "length_m": None}


def test_codes_keep_zeros_and_alphanumerics():
    codes = {d["brand"]: {c["code"] for c in d["colors"]} for d in BUILT.values()}
    assert "B5200" in codes["DMC"] and "0001" in codes["Finca Perle"] and "0101" in codes["PNK Kirov"]
    assert "M801" in codes["Rainbow Gallery Mandarin Floss"] and "R401" in codes["Rainbow Gallery Rainbow Linen"]


def test_cyrillic_name_preserved():
    gamma = nuancier.load_brand(OUT / "gamma.json")
    assert any(c["code"] == "0001" and c["name"] == "св-бежевый" for c in gamma["colors"])


def test_build_skips_bad_rows_and_duplicates(tmp_path, capsys):
    f = tmp_path / "x.csv"
    f.write_text("Foo Code,Color Name,HEX,R,G,B,C,M,Y,K\n"
                 "0001,A,#000000,0,0,0,0,0,0,100\n"
                 "0001,Doublon,#000000,0,0,0,0,0,0,100\n"
                 "B5200,Hors plage,#000000,300,0,0,0,0,0,0\n"
                 "0003,,#000000,0,0,0,0,0,0,0\n"
                 "0004,Court,#000000\n", encoding="utf-8")
    d = build(f)
    assert d["brand"] == "Foo" and [(c["code"], c["name"]) for c in d["colors"]] == [("0001", "A")]
    err = capsys.readouterr().err
    assert err.count("AVERTISSEMENT") == 4 and "en double" in err


def test_hue_group_basics():
    assert nuancier.hue_group((255, 255, 0)) == "jaunes"
    assert nuancier.hue_group((0, 0, 0)) == "neutres"
    assert nuancier.hue_group((0, 0, 255)) == "bleus"


@pytest.mark.parametrize("over", [
    {"format": "autre"}, {"brand": ""}, {"colors": "x"},
    {"colors": [{"code": "1", "name": "n", "hex": "zzz"}]},
    {"colors": [{"code": "1", "name": "n", "hex": "#000000"}] * (nuancier.MAX_COLORS + 1)},
])
def test_load_brand_rejects(tmp_path, over):
    with pytest.raises(nuancier.NuancierError):
        nuancier.load_brand(_write(tmp_path, **over))


def test_load_brand_defaults_hue_group(tmp_path):
    assert nuancier.load_brand(_write(tmp_path))["colors"][0]["hue_group"] == "rouges"


def test_bundled_brands_exclude_sources():
    bundled = nuancier.bundled_brands()
    assert len(bundled) == len(BUILT) and all(p.parent == OUT for p in bundled)
    assert nuancier.bundled_default() in bundled


def test_install_import_available(tmp_path):
    assert nuancier.available_brands() == []
    dest = nuancier.install_default()
    assert dest.parent == paths.nuanciers_dir() and dest.name == "madeira.json"
    names = {n for n, _ in nuancier.available_brands()}
    assert names == {nuancier.load_brand(p)["brand"] for p in nuancier.bundled_brands()}
    assert {"Madeira", "DMC Pearl Cotton", "J&P Coats"} <= names
    imp = nuancier.import_brand(_write(tmp_path))
    (paths.nuanciers_dir() / "bad.json").write_text("{", encoding="utf-8")
    assert {n for n, _ in nuancier.available_brands()} == names | {"Test"}              # bad.json ignoré
    assert imp.name == "test.json"


def test_spool_of_and_similar():
    b = nuancier.load_brand(nuancier.bundled_default())
    c = b["colors"][1]
    assert nuancier.spool_of(b, c)["plies"] == 6
    sim = nuancier.similar(b, c)
    assert len(sim) == 6 and c not in sim


def test_spool_qty(tmp_path):
    assert Spool.from_dict({"hex": "#000000"}).qty == 1
    assert Spool.from_dict({"hex": "#000000", "qty": "x"}).qty == 1
    assert Spool.from_dict({"hex": "#000000", "qty": 5000}).qty == 999
    store = SpoolStore(tmp_path / "s.json")
    s = store.add(rgb="#112233", brand="Madeira", ref="0101")
    store.update(s.id, qty=3)
    assert SpoolStore(tmp_path / "s.json").get(s.id).qty == 3


# --- robustesse de la collection de bobines (chargement, import, concurrence, bibliothèques) ----------
@pytest.mark.parametrize("text", ['{"spools": null}', '{"spools": 5}', "[1, 2]", "{", "\x00", '{"spools": [1, null]}'])
def test_spool_store_survives_bad_file(tmp_path, text):
    f = tmp_path / "s.json"
    f.write_text(text, encoding="utf-8")
    store = SpoolStore(f)
    assert len(store) == 0
    store.add(rgb="#112233", ref="1")                      # utilisable et réinscriptible
    assert len(SpoolStore(f)) == 1


def test_spool_store_quarantines_corrupt_file(tmp_path):
    f = tmp_path / "s.json"
    f.write_text('{"spools": 5}', encoding="utf-8")
    SpoolStore(f)
    assert list(tmp_path.glob("s.*.corrupt")) and not f.exists()


def test_spool_import_recursion_error(tmp_path, monkeypatch):
    import core.spools as sp
    src = tmp_path / "in.json"
    src.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(sp.json, "loads", lambda *_a, **_k: (_ for _ in ()).throw(RecursionError()))
    rep = SpoolStore(tmp_path / "s.json").import_json(src)
    assert rep.errors and "imbriqué" in rep.errors[0]


def test_spool_import_fast_index_and_cap(tmp_path, monkeypatch):
    import time
    import core.spools as sp
    items = [{"brand": "B", "ref": str(i), "name": f"n{i}", "hex": f"#{i * 37 % 0xFFFFFF:06X}"} for i in range(4000)]
    src = tmp_path / "in.json"
    src.write_text(json.dumps(items), encoding="utf-8")
    store = SpoolStore(tmp_path / "s.json")
    t0 = time.perf_counter()
    rep = store.import_json(src)
    assert rep.added == 4000 and time.perf_counter() - t0 < 3.0
    assert store.import_json(src).skipped == 4000
    monkeypatch.setattr(sp, "MAX_SPOOLS", 10)
    capped = SpoolStore(tmp_path / "c.json").import_json(src)
    assert capped.added == 10 and len(capped.errors) == 1 and "3990" in capped.errors[0]


def test_spool_import_never_overwrites_color(tmp_path):
    store = SpoolStore(tmp_path / "s.json")
    s = store.add(rgb="#000000", brand="Madeira", ref="1100")
    src = tmp_path / "in.json"
    src.write_text(json.dumps([{"brand": "Madeira", "ref": "1100", "name": "Orange", "hex": "#FF8800"}]),
                   encoding="utf-8")
    rep = store.import_json(src)
    assert rep.updated == 1 and rep.color_conflicts == 1 and "couleur différente ignorée" in rep.summary()
    got = store.get(s.id)
    assert got.hex == "#000000" and got.name == "Orange"


def test_spool_delete_alias_keeps_spool(tmp_path):
    store = SpoolStore(tmp_path / "s.json")
    keep = store.add(rgb="#111111", ref="1")
    store._aliases["old"] = keep.id
    assert store.delete("old") is True
    assert store.get(keep.id) is not None and store.get("old") is None
    assert store.delete(keep.id) is True and store.get(keep.id) is None


def test_spool_two_stores_do_not_lose_additions(tmp_path):
    f = tmp_path / "s.json"
    a, b = SpoolStore(f), SpoolStore(f)
    x = a.add(rgb="#111111", ref="1")
    y = b.add(rgb="#222222", ref="2")
    c = SpoolStore(f)
    assert c.get(x.id) is not None and c.get(y.id) is not None
    a.delete(y.id)                                          # a voit la bobine de b et la supprime
    assert SpoolStore(f).get(y.id) is None and SpoolStore(f).get(x.id) is not None


def test_spool_usage_and_remap_across_libraries(tmp_path, monkeypatch):
    import sqlite3
    from types import SimpleNamespace
    from core.repos import spool_map

    def make(name, rows):
        d = tmp_path / name
        d.mkdir()
        c = sqlite3.connect(d / "catalogue.sqlite3")
        c.execute("CREATE TABLE pattern_spool(pattern_id INTEGER, block_index INTEGER, spool_id TEXT, "
                  "PRIMARY KEY(pattern_id, block_index))")
        c.executemany("INSERT INTO pattern_spool VALUES(?,?,?)", rows)
        c.commit()
        c.close()
        return SimpleNamespace(name=name, available=True, db_path=d / "catalogue.sqlite3")

    libs = [make("A", [(1, 0, "x")]), make("B", [(5, 0, "x"), (5, 1, "x"), (6, 0, "y")]),
            SimpleNamespace(name="Absente", available=False, db_path=tmp_path / "nope" / "c.sqlite3")]
    monkeypatch.setattr("core.libraries.list_libraries", lambda: libs)
    use, skipped = spool_map.spool_usage(["x", "y"], None)
    assert (use["x"].patterns, use["x"].libraries) == (2, 2) and use["y"].libraries == 1 and not skipped
    n, skipped = spool_map.remap_everywhere({"x": "z"}, None)
    assert n == 3
    assert spool_map.spool_usage(["x", "z"], None)[0]["z"].patterns == 2


def test_spool_inf_leading_zero_ref_kept_in_name():
    from core.spool_inf import entry_for_spool
    from core.formats.design import Block, Design
    from core.inf import read_inf
    from core.spool_inf import build_inf_for
    sp = Spool("i", "Isacord", "0020", "Noir", 0)
    assert entry_for_spool(sp).name == "0020 Noir"
    thr = read_inf(build_inf_for(Design(blocks=[Block()]), {0: sp})).threads[0]
    assert (thr.ref, thr.name) == (20, "0020 Noir") or (str(thr.ref), thr.name) == ("20", "0020 Noir")
    assert entry_for_spool(Spool("i", "Isacord", "20", "Noir", 0)).name == "Noir"



def test_existing_collection_receives_new_bundled_brands():
    import json
    from core import nuancier
    d = nuancier.user_dir()
    d.mkdir(parents=True, exist_ok=True)
    src = nuancier.bundled_default()
    (d / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")   # ancienne collection : Madeira seule
    names = [b for b, _p in nuancier.available_brands()]
    assert len(names) == len(nuancier.bundled_brands()) and "Madeira" in names and "DMC" in names
    assert json.loads((d / src.name).read_text(encoding="utf-8"))["brand"] == "Madeira"


def test_no_collection_stays_empty():
    from core import nuancier
    assert nuancier.available_brands() == []                  # l'état vide « créer ? » reste affiché


def test_spool_rows_handles_missing_values():
    from core import nuancier
    brand = {"spool_defaults": {"fiber": "Coton", "plies": None, "length_m": None}}
    assert nuancier.spool_rows(brand, {"spool": None}) == [
        ("Fibre", "Coton"), ("Brins", "Non renseigné"), ("Conditionnement", "Non renseigné")]
    assert nuancier.spool_rows({}, {"spool": {"length_m": 8}})[2] == ("Conditionnement", "8 m")
