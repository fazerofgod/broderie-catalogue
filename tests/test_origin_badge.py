"""Badge et fond de provenance des motifs ajoutés : libellé, lecture en base, peinture de la carte."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QStyleOptionViewItem

from core.i18n import tr
from core.models import Filtres, Motif
from core.repos import MotifRepo
from core.repos.origins import Origin, OriginRepo
from tests.test_cards import lib  # noqa: F401  (fixture)
from ui.theme import tokens as tk
from ui.widgets.cards import origin_label
from ui.widgets.grid import MotifDelegate, MotifRole


def test_origin_label_mapping():
    assert [origin_label(s) for s in ("nas_shared", "external", "openclipart", "met", "sitebrod.com")] == \
        ["NAS", "Import", "Dessin", "Dessin", "Web"]
    assert origin_label("") == "" == origin_label("manual")


def test_en_labels(lang_en):
    assert [origin_label(s) for s in ("nas_shared", "external", "openclipart", "x.com")] == \
        ["NAS", "Import", "Drawing", "Web"]


def test_query_exposes_origin_site(ctx, lib):  # noqa: F811
    repo = MotifRepo(ctx.db)
    cards = repo.query(Filtres(inclure_illisibles=False), limit=100)
    assert cards and all(m.origin_site == "" for m in cards)
    OriginRepo(ctx.db).record(Origin(cards[0].sha256, "external"))
    again = {m.id: m.origin_site for m in repo.query(Filtres(inclure_illisibles=False), limit=100)}
    assert again[cards[0].id] == "external" and list(again.values()).count("external") == 1


class _Loader:
    def is_light(self, _i): return False
    def peek(self, *_a): return False, None
    def bucket_for(self, *_a): return 256
    def best(self, *_a): return None


def _render(delegate, m: Motif, t: tk.Tokens, path=None) -> QImage:
    delegate.set_tokens(t)
    img = QImage(220, 260, QImage.Format.Format_ARGB32)
    img.fill(QColor(t.left_b))
    opt = QStyleOptionViewItem()
    opt.rect = QRect(0, 0, 220, 260)
    delegate.cell_w = 220
    p = QPainter(img)
    delegate.paint(p, opt, type("I", (), {"data": lambda self, role: m if role == MotifRole else None})())
    p.end()
    if path:
        img.save(str(path))
    return img


@pytest.mark.parametrize("t,name", [(tk.JOUR, "jour"), (tk.NUIT, "nuit")])
def test_card_paints_tint_and_badge(qapp, ctx, t, name):
    from ui.state import CatalogueState
    d = MotifDelegate(_Loader(), CatalogueState(ctx))
    base = dict(id=1, sha256="a" * 64, title="Rose", format="pes")
    plain = _render(d, Motif(**base), t, f"/tmp/bc_badge_{name}_plain.png")
    added = _render(d, Motif(**base, origin_site="external"), t, f"/tmp/bc_badge_{name}_import.png")
    card_px = (110, 250)                                        # bas de carte : fond seul
    assert plain.pixelColor(*card_px) == QColor(t.surface_raised)
    assert added.pixelColor(*card_px) == QColor(t.origin_tint)
    assert added != plain and added.copy(100, 120, 100, 80) != plain.copy(100, 120, 100, 80)   # pastille dans la vignette
