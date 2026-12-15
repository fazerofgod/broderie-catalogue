"""Régression : le nombre de colonnes de la grille ne doit pas osciller 3 ↔ 4 quand la barre de défilement apparaît."""
from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from core.models import Motif
from core.preview.store import ThumbStore
from ui import thumbs
from ui.state import CatalogueState, QueryResult
from ui.thumbs import ThumbLoader
from ui.widgets.grid import MotifGrid, PAD

N = 7


def _cols(g) -> int:
    g.executeDelayedItemsLayout()
    return len({g.visualRect(g.model().index(i, 0)).x() for i in range(g.model().rowCount())})


def test_columns_stable_when_scrollbar_toggles(qtbot, ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(thumbs, "render_image", lambda *a, **k: None)
    runner = SimpleNamespace(submit=lambda *a, **k: object())
    loader = ThumbLoader(SimpleNamespace(runner=runner, db=None, cache_limit_bytes=lambda: 10 ** 7),
                         store=ThumbStore(tmp_path / "thumbs"))
    state = CatalogueState(ctx)
    g = MotifGrid(state, loader)
    qtbot.addWidget(g)
    g.resize(900, 600)
    g.show()
    state.reset.emit(QueryResult(1, [Motif(id=i + 1, sha256=f"{i:064x}", title=f"M{i}", format="jef")
                                     for i in range(N)], N, {}))
    qtbot.waitUntil(lambda: g.motifs.rowCount() == N, timeout=3000)
    base = state.tile_size + 2 * PAD
    unstable = []
    for w in range(3 * base, 5 * base, 7):                  # balaie les largeurs autour du seuil 3 / 4 colonnes
        g.resize(w, 2 * base + 40)                          # 2 lignes de 4 tiennent, 3 lignes de 3 débordent
        seen = set()
        for _ in range(12):
            QApplication.processEvents()
            seen.add(_cols(g))
        if len(seen) > 1:
            unstable.append((w, sorted(seen)))
    assert not unstable
