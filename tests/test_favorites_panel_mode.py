"""Onglet Favoris : favoris locaux en Collection, bookmarks seuls en Explorer."""
from __future__ import annotations

from core import explore
from core.models import Motif
from ui.explore_actions import KEY_FAVS, ExploreActions
from ui.state import CatalogueState
from ui.thumbs import ThumbLoader
from ui.widgets.favorites_panel import REMOTE_BASE, FavoritesPanel, SubRole

RES = explore.Result("bunnycup", "bunnycup:Bunny", "Bunny", "https://www.bunnycup.com/x", "", price="4,50 €", dims="100x150")
FREE = explore.Result("alice", "alice:Free", "Free", "https://alice.test/y", "")


def panel(qtbot, ctx, favs):
    ctx.settings.set(KEY_FAVS, [explore.result_to_dict(r) for r in favs])
    p = FavoritesPanel(ctx, CatalogueState(ctx), ThumbLoader(ctx))
    qtbot.addWidget(p)
    p.set_remote(ExploreActions(ctx))
    p._fill(p._serial, [Motif(id=1, sha256="a", title="Local", format="pes")])
    return p


def test_modes_and_count(qtbot, ctx):
    p = panel(qtbot, ctx, [RES, FREE])
    counts = []
    p.count_changed.connect(counts.append)
    assert [m.title for m in p.model.rows] == ["Local"]
    p.set_explore(True)
    assert [m.id for m in p.model.rows] == [REMOTE_BASE, REMOTE_BASE - 1] and counts == [2]
    p.set_explore(False)
    assert [m.title for m in p.model.rows] == ["Local"] and counts == [2, 1]


def test_row_text_and_idempotent(qtbot, ctx):
    p = panel(qtbot, ctx, [RES, FREE])
    p.set_explore(True)
    counts = []
    p.count_changed.connect(counts.append)
    p.set_explore(True)
    assert counts == []
    sub = [p.model.index(i).data(SubRole) for i in range(2)]
    assert sub[0] == "Bunnycup · 4,50 € · 10 × 15 cm" and sub[1].endswith("· Gratuit")
    assert "distant" not in " ".join(sub)


def test_empty_text_follows_mode(qtbot, ctx):
    p = panel(qtbot, ctx, [])
    local = p.empty.text()
    p.set_explore(True)
    assert p.model.rows == [] and "bookmark" in p.empty.text() and p.empty.text() != local


def test_sous_titre_prix_zero_et_site_payant(qtbot, ctx):
    zero = explore.Result("bunnycup", "bunnycup:Z", "Zero", "https://www.bunnycup.com/z", "", price="0")
    cid = explore.custom_id("Boutique", "https://shop.test/?q={q}")
    explore.save_sites(ctx.settings, [{"id": cid, "name": "Boutique", "url": "https://shop.test/?q={q}", "type": "paid"}])
    paid = explore.Result(cid, f"{cid}:1", "Payant", "https://shop.test/p", "")
    p = panel(qtbot, ctx, [zero, paid])
    p.set_explore(True)
    sub = [p.model.index(i).data(SubRole) for i in range(2)]
    assert sub == ["Bunnycup · Gratuit", "Boutique"]


def test_sous_titre_prix_zero_sur_site_payant(qtbot, ctx):
    cid = explore.custom_id("Boutique", "https://shop.test/?q={q}")
    explore.save_sites(ctx.settings, [{"id": cid, "name": "Boutique", "url": "https://shop.test/?q={q}", "type": "paid"}])
    zero = explore.Result(cid, f"{cid}:0", "Offert", "https://shop.test/o", "", price="0")
    p = panel(qtbot, ctx, [zero])
    p.set_explore(True)
    assert p.model.index(0).data(SubRole) == "Boutique · Gratuit"


def test_sous_titre_prix_converti_en_euros(qtbot, ctx):
    from tests.test_currency import _seed
    _seed({"USD": 1.0704})
    cid = explore.custom_id("Boutique", "https://shop.test/?q={q}")
    explore.save_sites(ctx.settings, [{"id": cid, "name": "Boutique", "url": "https://shop.test/?q={q}", "type": "paid"}])
    p = panel(qtbot, ctx, [explore.Result(cid, f"{cid}:1", "Rose", "https://shop.test/r", "", price="$1.40")])
    p.set_explore(True)
    assert p.model.index(0).data(SubRole) == "Boutique · ≈ 1,31 €"
