"""Explorer côté interface : liste Collection/Explorer, carte au survol, « + », favoris distants. Aucun accès réseau."""
from __future__ import annotations

import os

import pytest

from core import explore
from core.repos.motifs import MotifRepo
from core.repos.tags import TagRepo
from tests.test_explore import FakeSession, make_exp, make_zip
from ui.explore_actions import KEY_DL_DIR, KEY_FAVS, ExploreActions, download_dir
from ui.main_window import MainWindow
from ui.widgets.filter_bar import SEARCH_EXPLORE, SEARCH_LIBRARY
from ui.widgets.favorites_panel import REMOTE_BASE

RES = explore.Result("bunnycup", "bunnycup:Bunny", "Bunny", "https://www.bunnycup.com/free-embroidery-designs",
                     "https://www.bunnycup.com/t.jpg", "https://www.bunnycup.com/designs/free/Bunny.zip", "Perso",
                     images=("https://www.bunnycup.com/big.jpg",), tags=("lapin",), info="ZIP")


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(explore, "_root", lambda: tmp_path / "cache")
    monkeypatch.setattr(explore, "thumbnail", lambda *a, **k: (_ for _ in ()).throw(OSError("pas de réseau")))


def win(qtbot, ctx):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def show(w, results):
    w.explore.results = {-(i + 1): r for i, r in enumerate(results)}
    from core.models import Motif
    w.state.show_rows([Motif(id=-(i + 1), sha256=r.key, title=r.title, format="") for i, r in enumerate(results)])


def test_dropdown_empties_and_restores_grid(qtbot, ctx):
    w = win(qtbot, ctx)
    fb = w.filter_bar
    assert fb.scope_btn.text() == "Collection" and not fb.scope_btn.isHidden()
    fb.scope_btn.menu().actions()[1].trigger()
    assert fb.search_scope == SEARCH_EXPLORE and w.state.explore and not w.grid.motifs.rows
    assert fb.scope_btn.text() == "Explorer" and "Entrée" in w.message_label.text()
    fb.scope_btn.menu().actions()[0].trigger()
    assert fb.search_scope == SEARCH_LIBRARY and not w.state.explore and fb.scope_btn.text() == "Collection"


def test_hover_card_shows_metadata(qtbot, ctx):
    w = win(qtbot, ctx)
    w.filter_bar.set_search_scope(SEARCH_EXPLORE)
    show(w, [RES])
    h = w.explore_hover
    h._enter(-1)
    assert not h.overlay.isHidden()
    h._show_card()
    text = h.card.lines.text()
    assert h.card.title.text() == "Bunny" and "Bunnycup" in text and "ZIP" in text and "lapin" in text
    assert "bunnycup.com" in h.card.link.text() and len(h.card.labels) == 2
    h.hide()
    assert h.card.isHidden() and h.overlay.isHidden()


def folder(ctx, tmp_path):
    d = tmp_path / "lib"
    d.mkdir()
    ctx.folders.add(d)
    return d


def fake_zip(monkeypatch, files):
    sess = FakeSession({"Bunny.zip": make_zip(files)})
    monkeypatch.setattr(explore, "_new_session", lambda: sess)
    return sess


def test_add_downloads_indexes_and_tags(qtbot, ctx, tmp_path, monkeypatch):
    d = folder(ctx, tmp_path)
    exp = make_exp(tmp_path / "a.exp").read_bytes()
    fake_zip(monkeypatch, {"Bunny.exp": exp, "../evil.exp": exp, "readme.txt": b"x"})
    assert download_dir(ctx) == str(d)
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.finished.emit(None) or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [42])
    assigned = []
    monkeypatch.setattr(TagRepo, "assign", lambda self, tag_id, ids: assigned.append((tag_id, list(ids))) or 1)
    said = []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    act.add_to_collection(RES, "joli lapin")
    qtbot.waitUntil(lambda: any("Ajouté à la collection" in s for s in said), timeout=5000)
    assert sorted(os.listdir(d)) == ["Bunny.exp"] and not (tmp_path / "evil.exp").exists()
    names = {t.name for t in TagRepo(ctx.db).list()} if hasattr(TagRepo, "list") else set()
    assert len(assigned) == 3 and (not names or {"Bunnycup", "lapin", "joli"} <= names)
    act.add_to_collection(RES)                                   # 2e ajout : rien n'est écrasé
    qtbot.waitUntil(lambda: sorted(os.listdir(d)) == ["Bunny (2).exp", "Bunny.exp"], timeout=5000)


def test_add_without_direct_file_opens_page(qtbot, ctx, monkeypatch):
    opened, said = [], []
    act = ExploreActions(ctx)
    act.message.connect(said.append)
    monkeypatch.setattr(act, "open_page", opened.append)
    page = explore.Result("alice", "alice:1", "X", "https://www.alicebroderie.com/1-x.html", "", "")
    act.add_to_collection(page)
    assert opened == [page] and "Pas de téléchargement direct" in said[0]


def test_download_dir_setting_and_traversal_rejected(ctx, tmp_path):
    d = folder(ctx, tmp_path)
    ctx.settings.set(KEY_DL_DIR, str(tmp_path / "autre"))
    assert download_dir(ctx) == str(tmp_path / "autre")
    ctx.settings.set(KEY_DL_DIR, None)
    assert download_dir(ctx) == str(d)
    with pytest.raises(explore.ExploreError):
        explore.add_to_folder(RES.__class__(**{**explore.result_to_dict(RES), "download_url": "http://evil.test/x.zip"}), str(d))


def test_remote_favorite_persists_without_download_then_add_tags_and_removes(qtbot, ctx, tmp_path, monkeypatch):
    d = folder(ctx, tmp_path)
    sess = fake_zip(monkeypatch, {"Bunny.exp": make_exp(tmp_path / "a.exp").read_bytes()})
    w = win(qtbot, ctx)
    w.explore_actions.toggle_favorite(RES)
    assert sess.calls == [] and ctx.settings.get(KEY_FAVS)[0]["page_url"] == RES.page_url
    assert ExploreActions(ctx).favorites() == [RES]
    rows = w.favorites.model.rows
    assert [m.id for m in rows] == [REMOTE_BASE] and rows[0].title == "Bunny"
    monkeypatch.setattr(ctx.indexing, "start", lambda force=False: ctx.indexing.failed.emit("") or True)
    monkeypatch.setattr(MotifRepo, "ids_for_paths", lambda self, paths, by_hash=True: [7])
    assigned = []
    monkeypatch.setattr(TagRepo, "assign", lambda self, tag_id, ids: assigned.append(list(ids)) or 1)
    w.explore_actions.add_to_collection(w.favorites._remote_of(REMOTE_BASE))
    qtbot.waitUntil(lambda: bool(assigned), timeout=5000)
    assert os.listdir(d) == ["Bunny.exp"] and ctx.settings.get(KEY_FAVS) == [] and not w.favorites.model.rows
