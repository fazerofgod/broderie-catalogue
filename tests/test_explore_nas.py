"""Collection NAS dans l'Explorer : recherche locale, vignettes, fichiers vérifiés, filtres format / cerceau."""
from __future__ import annotations

import dataclasses
import importlib.util
import shutil
import sqlite3
from pathlib import Path

import pytest

from core import explore, explore_nas, keychain
from core.nas import FILES_DIR, INDEX_DB, INDEX_DIR, SITE, THUMBS
from core.nas.sync import cache_root
from core.nas.transport import NasUnavailable
from tests.helpers_send import make_pattern
from tests.test_explore_ui import RES
from tests.test_explore_view import ids, setup

_spec = importlib.util.spec_from_file_location(
    "index_nas_collection", Path(__file__).resolve().parent.parent / "scripts" / "index_nas_collection.py")
nas = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nas)


class Fake:
    """Transport factice : sert `root` (parent de embroidery_files / embroidery_index)."""

    def __init__(self, root):
        self.root, self.gets, self.down = root, [], False

    def get(self, rel, dest, cancel=None, progress=None, limit=0):
        if self.down:
            raise NasUnavailable("down")
        self.gets.append(rel)
        shutil.copyfile(self.root / rel, dest)


@pytest.fixture(autouse=True)
def _no_keychain(monkeypatch):
    monkeypatch.setattr(keychain, "get_secret", lambda a: None)
    monkeypatch.setattr(explore_nas, "_token_loaded", False)


@pytest.fixture
def col(tmp_path, monkeypatch, ctx):   # ctx d'abord : son démarrage applique le réglage (vide)
    """Index réel d'une petite arborescence copié dans le cache ; transport factice branché."""
    root = tmp_path / "nas"
    make_pattern(root / FILES_DIR / "Animaux" / "Chats" / "chat_noir.exp", seed=1)
    make_pattern(root / FILES_DIR / "fleur.exp", seed=2)
    nas.build_index(root / FILES_DIR, root / INDEX_DIR, thumbs=True)
    shutil.copyfile(root / INDEX_DIR / INDEX_DB, cache_root() / INDEX_DB)
    t = Fake(root)
    monkeypatch.setattr("core.nas.transport.transport_for", lambda url, session=None, token=None: t)
    explore_nas.configure("/Volumes/nas")
    yield t
    explore_nas.configure(None)


def _chat():
    return next(r for r in explore_nas.search("chats") if "chat_noir" in r.download_url)


def test_search_fts_free_results(col):
    (r,) = explore_nas.search("Chât")                    # repli de casse / accents + préfixe
    assert (r.source, r.formats, r.price, r.kind) == (SITE, ("exp",), "", "design")
    assert r.key == f"{SITE}:{r.thumb_url[4:]}" and r.download_url == "nas:Animaux/Chats/chat_noir.exp"
    assert explore.site_type(SITE) == "free" and "points" in r.info and "x" in r.dims
    assert len(explore_nas.search("")) == 2 and explore_nas.search("zzz") == []


def test_search_like_fallback(col):
    con = sqlite3.connect(cache_root() / INDEX_DB)
    con.execute("DROP TABLE pattern_fts")
    con.commit()
    con.close()
    assert [r.title for r in explore_nas.search("chats")] == [_chat().title]
    assert explore_nas.search("100%") == []              # % littéral, pas un joker


def test_unavailable_is_silent(col, monkeypatch):
    explore_nas.configure(None)
    assert not explore_nas.available()
    assert explore._search_source(SITE, "chats", None, None, 10) == []
    assert explore.search("chats", sources=(SITE,)) == ([], [])
    called = []
    monkeypatch.setattr(explore, "_search_source", lambda src, *a: called.append(src) or [])
    assert explore.search("chats", sites=[{"id": SITE, "enabled": True, "type": "free"}]) == ([], [])
    assert SITE not in called                           # pas même interrogé : aucun site NAS fantôme


def test_explore_search_reaches_nas(col):
    out, errors = explore.search("chats", sources=(SITE,))
    assert errors == [] and [r.source for r in out] == [SITE]


def test_fetch_cache_corrupt_and_mismatch(col):
    r = _chat()
    f = explore_nas.fetch(r)
    assert f.read_bytes() == (col.root / FILES_DIR / "Animaux/Chats/chat_noir.exp").read_bytes() and len(col.gets) == 1
    assert explore_nas.fetch(r) == f and len(col.gets) == 1                       # cache valide : pas de transport
    f.write_bytes(b"corrompu")
    assert explore_nas.fetch(r) == f and len(col.gets) == 2 and f.read_bytes() != b"corrompu"
    f.unlink()
    (col.root / FILES_DIR / "Animaux/Chats/chat_noir.exp").write_bytes(b"change sur le NAS")
    with pytest.raises(ValueError):
        explore_nas.fetch(r)
    assert not f.exists()
    with pytest.raises(ValueError):
        explore_nas.fetch("0" * 64)                                               # absent de l'index


def test_fetch_offline_and_add_to_folder(col, tmp_path):
    r = _chat()
    col.down = True
    with pytest.raises(explore.ExploreError):
        explore.fetch(r)
    col.down = False
    (out,) = explore.add_to_folder(r, str(tmp_path / "dest"))
    assert Path(out).name == "chat_noir.exp" and explore.can_download(r)


def test_thumbnail(col):
    sha = _chat().thumb_url[4:]
    png = explore_nas.thumbnail(sha)
    assert png and png.startswith(b"\x89PNG") and len(col.gets) == 1
    assert explore_nas.thumbnail(sha) == png and len(col.gets) == 1               # cache
    (cache_root() / THUMBS / f"{sha}.png").unlink()
    col.down = True
    assert explore_nas.thumbnail(sha) is None and explore_nas.thumbnail("../x") is None


def test_explore_thumbnail_never_hits_network(col, monkeypatch):
    monkeypatch.setattr(explore, "_get", lambda *a, **k: pytest.fail("réseau"))
    sha = _chat().thumb_url[4:]
    assert explore.thumbnail(f"nas:{sha}", SITE).startswith(b"\x89PNG")
    assert explore.thumbnail("nas:" + "1" * 64, SITE) == b""


def _db(path, exp=False, rows=()):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE pattern(rel_path TEXT PRIMARY KEY, sha256 TEXT, mtime_ns INTEGER, format TEXT, width_mm, "
                "height_mm, stitches, title TEXT, tags_text TEXT, thumb TEXT" + (", exp_convertible INTEGER, exp_error TEXT)" if exp else ")"))
    for r in rows:
        con.execute(f"INSERT INTO pattern VALUES ({','.join('?' * (12 if exp else 10))})", r)
    con.commit()
    con.close()


def _row(i, fmt="PES", w=40.2, h=30.0, title="chat", exp=None):
    base = (f"d/{i}.pes", f"{i:064x}", i, fmt, w, h, 100, title, "chat", None)
    return base if exp is None else base + exp


def test_ligne_corrompue_ignoree_v1(col):
    (cache_root() / INDEX_DB).unlink()
    _db(cache_root() / INDEX_DB, rows=[_row(1), _row(2, w=float("nan")), _row(3, w=-5, h=float('inf')), _row(4, fmt=b"x"),
                                       (None,) + _row(5)[1:]])
    out = {r.download_url: r for r in explore_nas.search("")}
    assert out["nas:d/1.pes"].dims == "41x30" and out["nas:d/1.pes"].formats == ("pes",)
    assert out["nas:d/2.pes"].dims == "" and out["nas:d/3.pes"].dims == "" and out["nas:d/4.pes"].formats == ()
    assert "nas:d/5.pes" not in out and len(out) == 4              # chemin NULL : ligne ignorée, la recherche aboutit


def test_index_v2_non_convertible(col):
    (cache_root() / INDEX_DB).unlink()
    _db(cache_root() / INDEX_DB, exp=True, rows=[_row(1, exp=(0, "trop de points")), _row(2, exp=(1, None))])
    out = {r.download_url: r for r in explore_nas.search("")}
    assert "Non convertible en EXP : trop de points" in out["nas:d/1.pes"].description
    assert "Non convertible" in out["nas:d/1.pes"].info and "Non convertible" not in out["nas:d/2.pes"].info


def test_uri_avec_diese_dans_le_cache(col, monkeypatch, tmp_path):
    d = tmp_path / "a#b?c%d"
    d.mkdir()
    _db(d / INDEX_DB, rows=[_row(1)])
    monkeypatch.setattr(explore_nas, "cache_root", lambda: d)
    assert len(explore_nas.search("")) == 1


def test_creds_jeton_transmis(col, monkeypatch):
    got = []
    monkeypatch.setattr("core.nas.transport.transport_for", lambda url, session=None, token=None: got.append((url, token)) or col)
    explore_nas.configure("/Volumes/nas", token="tok")
    explore_nas.fetch(_chat())
    assert got == [("/Volumes/nas", "tok")]


def test_fetch_detail_nas_sans_reseau(col, monkeypatch):
    from core import explore_detail
    monkeypatch.setattr(explore, "_get_html", lambda *a, **k: pytest.fail("réseau"))
    monkeypatch.setattr(explore_detail, "_store_quiet", lambda *a: pytest.fail("cache"))
    d = explore_detail.fetch_detail(_chat())
    assert d["ok"] and explore_detail.merge(_chat(), d) == _chat()


A = dataclasses.replace(RES, key="a", formats=("pes",), dims="100x80")
B = dataclasses.replace(RES, key="b", formats=("dst", "exp"), dims="300x300")
C = dataclasses.replace(RES, key="c", formats=("EXP",), dims="")


def keys(w):
    return sorted(w.explore.results[i].key for i in ids(w))


def test_format_filter(qtbot, ctx):
    w = setup(qtbot, ctx, results=(A, B, C))
    w.explore.set_format_filter("EXP")
    assert keys(w) == ["b", "c"] and ctx.settings.get("explore_format_filter") == "exp"
    w.explore.set_format_filter(None)
    assert keys(w) == ["a", "b", "c"]


def test_hoop_filter_hides_unknown_dims(qtbot, ctx):
    from core import hoops
    name = hoops.owned(ctx.settings)[0].name
    w = setup(qtbot, ctx, results=(A, B, C))
    w.explore.set_hoop_filter(name)
    assert keys(w) == ["a"] and ctx.settings.get("explore_hoop_filter") == name      # B trop grand, C sans dimensions
    w.explore.set_hoop_filter("cerceau disparu")
    assert keys(w) == ["a", "b", "c"]                                                # cerceau retiré : filtre ignoré
    w.explore.set_hoop_filter(None)
    assert keys(w) == ["a", "b", "c"]


def test_filters_restored(qtbot, ctx):
    from ui.explore_search import ExploreSearch
    w = setup(qtbot, ctx)
    w.explore.set_format_filter("pes")
    w.explore.set_hoop_filter("Midi")
    e = ExploreSearch(ctx, w.state, w.explore._loader)
    assert (e.format_filter, e.hoop_filter) == ("pes", "Midi")
    ctx.settings.set("explore_format_filter", 3)
    assert ExploreSearch(ctx, w.state, w.explore._loader).format_filter is None


# --- recherche en ligne (passerelle publique, sans index local) -------------------------------------------------

class Remote(Fake):
    """Transport factice avec `get_json` ; les fichiers viennent de `root`."""

    def __init__(self, root, rows):
        super().__init__(root)
        self.rows, self.calls = rows, []

    def get_json(self, rel, params, limit=0):
        if self.down:
            raise NasUnavailable("Limite atteinte")
        self.calls.append((rel, params))
        return {"results": self.rows}


@pytest.fixture
def remote(col, monkeypatch):
    """Même arborescence que `col`, mais sans index local : la recherche passe par l'API."""
    (cache_root() / INDEX_DB).unlink()
    con = sqlite3.connect(col.root / INDEX_DIR / INDEX_DB)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM pattern ORDER BY rel_path")]
    con.close()
    t = Remote(col.root, rows)
    monkeypatch.setattr("core.nas.transport.transport_for", lambda url, session=None, token=None: t)
    explore_nas._remote.clear()
    explore_nas.configure("https://nas.example.ts.net")
    return t


def test_recherche_en_ligne(remote):
    out = explore_nas.search("chat", limit=200)
    assert len(out) == 2 and remote.calls == [("api/search", {"q": "chat", "limit": 50})]    # limité à 50
    sha = out[0].key.rpartition(":")[2]
    e = explore_nas.entry(sha)
    assert e["sha256"] == sha and e["version"] is None and explore_nas.entry("0" * 64) is None


def test_fetch_apres_recherche_en_ligne(remote):
    r = explore_nas.search("")[0]
    f = explore_nas.fetch(r)
    assert f.is_file() and remote.gets == [f"{FILES_DIR}/{explore_nas.entry(r.key.rpartition(':')[2])['rel_path']}"]
    assert explore_nas.thumbnail(r.key.rpartition(":")[2])


def test_recherche_en_ligne_erreur_et_lignes_invalides(remote):
    remote.rows = [{"rel_path": "a.pes", "sha256": "zz"}, "x", {"sha256": "a" * 64}]
    assert explore_nas.search("a") == [] and not explore_nas._remote
    remote.down = True
    assert explore_nas.search("a") == []


def test_cache_distant_borne(remote, monkeypatch):
    monkeypatch.setattr(explore_nas, "_REMOTE_MAX", 2)
    remote.rows = [{"rel_path": f"{i}.pes", "sha256": f"{i:064x}"} for i in range(3)]
    explore_nas.search("x")
    assert list(explore_nas._remote) == [f"{i:064x}" for i in (1, 2)]


def test_index_local_prioritaire(col, monkeypatch):
    monkeypatch.setattr(explore_nas, "_search_remote", lambda *a: pytest.fail("en ligne"))
    assert explore_nas.search("chats")


def test_disponible_sans_index(remote):
    assert explore_nas.available()
    explore_nas.configure(None)
    assert not explore_nas.available()
