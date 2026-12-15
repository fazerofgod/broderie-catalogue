"""Sélection au lasso (rectangle élastique) dans la grille et la vue Dossiers ; le glisser depuis une tuile reste un drag."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QStyledItemDelegate

from core.models import Motif
from core.preview.store import ThumbStore
from ui import thumbs
from ui.state import CatalogueState, QueryResult
from ui.thumbs import ThumbLoader
from ui.widgets import folder_view as fvm
from ui.widgets.grid import MotifGrid

# 6 tuiles tiennent sur 2 lignes (3 ou 4 colonnes) : pas de barre de défilement, donc pas d'oscillation 3 ↔ 4 colonnes
# (7 tuiles en 3 colonnes = 3 lignes > hauteur → barre → 4 colonnes → plus de barre → 3 colonnes…).
N = 6


def _drag(view, a: QPoint, b: QPoint, mods=Qt.KeyboardModifier.NoModifier) -> None:
    """Press / move / release avec modificateurs sur CHAQUE événement (QTest.mouseMove n'en transmet pas)."""
    vp = view.viewport()

    def send(kind, pos, buttons):
        ev = QMouseEvent(kind, QPointF(pos), QPointF(vp.mapToGlobal(pos)), Qt.MouseButton.LeftButton, buttons, mods)
        QApplication.sendEvent(vp, ev)

    L, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    send(QEvent.Type.MouseButtonPress, a, L)
    for t in (0.25, 0.5, 0.75, 1.0):
        send(QEvent.Type.MouseMove, a + (b - a) * t, L)
    send(QEvent.Type.MouseButtonRelease, b, none)


def _settle(qtbot, view) -> None:
    """Attend une mise en page stable : la grille relaie ses cellules après l'affichage (nombre de colonnes variable)."""
    def geo():
        view.executeDelayedItemsLayout()
        return [view.visualRect(view.model().index(i, 0)).getRect() for i in range(view.model().rowCount())]

    last, stable = None, 0
    for _ in range(100):
        cur = geo()
        stable = stable + 1 if cur == last else 0
        if stable >= 4:
            return
        last = cur
        qtbot.wait(25)
    raise AssertionError("mise en page instable")


def _empty_spot(view, n: int) -> QPoint:
    """Zone vide du viewport : à droite de la dernière tuile (dernière ligne incomplète)."""
    r = view.visualRect(view.model().index(n - 1, 0))
    p = QPoint(r.right() + 8, r.center().y())
    assert view.indexAt(p).row() < 0 and view.viewport().rect().contains(p)
    return p


def _first_rect(view) -> QRect:
    return view.visualRect(view.model().index(0, 0))


@pytest.fixture
def grid(qtbot, ctx, tmp_path, monkeypatch):
    monkeypatch.setattr(thumbs, "render_image", lambda *a, **k: None)
    runner = SimpleNamespace(submit=lambda *a, **k: object())
    loader = ThumbLoader(SimpleNamespace(runner=runner, db=None, cache_limit_bytes=lambda: 10 ** 7),
                         store=ThumbStore(tmp_path / "thumbs"))
    state = CatalogueState(ctx)
    g = MotifGrid(state, loader)
    qtbot.addWidget(g)
    g.resize(900, 600)
    g.show()
    rows = [Motif(id=i + 1, sha256=f"{i:064x}", title=f"M{i}", format="jef") for i in range(N)]
    state.reset.emit(QueryResult(1, rows, N, {}))
    qtbot.waitUntil(lambda: g.motifs.rowCount() == N, timeout=3000)
    _settle(qtbot, g)
    return g


@pytest.fixture
def tiles(qtbot, ctx):
    fv = fvm.FolderView(ctx)
    qtbot.addWidget(fv)
    fv.resize(900, 600)
    fv.show()
    fv.list.setItemDelegate(QStyledItemDelegate(fv.list))
    fv.model.set_entries([fvm.Entry("dir", f"D{i}", "", None, None, 1, 0, None, "") for i in range(N)])
    _settle(qtbot, fv.list)
    return fv.list


@pytest.mark.parametrize("which", ["grid", "tiles"])
def test_lasso_on_empty_space_selects_several(request, which):
    view = request.getfixturevalue(which)
    assert view.isSelectionRectVisible()
    n = view.model().rowCount()
    start = _empty_spot(view, n)
    _drag(view, start, _first_rect(view).center())
    assert len(view.selectionModel().selectedIndexes()) >= 3


@pytest.mark.parametrize("which", ["grid", "tiles"])
def test_lasso_with_modifier_adds_to_selection(request, which):
    view = request.getfixturevalue(which)
    n, model = view.model().rowCount(), view.model()
    rect_of = lambda i: view.visualRect(model.index(i, 0))
    start = _empty_spot(view, n)
    end = rect_of(1).topLeft() + QPoint(6, 6)                  # n'effleure pas la tuile 0, qui reste sélectionnée à part
    lasso = QRect(start, end).normalized()
    expected = {i for i in range(n) if rect_of(i).intersects(lasso)}
    assert 0 not in expected and len(expected) >= 2
    view.selectionModel().select(model.index(0, 0), view.selectionModel().SelectionFlag.Select)
    _drag(view, start, end, Qt.KeyboardModifier.ControlModifier)
    rows = {i.row() for i in view.selectionModel().selectedIndexes()}
    assert rows == expected | {0}                              # le lasso AJOUTE, l'ancienne sélection reste



def test_lasso_starts_in_the_gap_between_cards(grid):
    """Les cellules se touchent : seule la marge de 16 px sépare les cartes. Un appui dedans lance le lasso."""
    r0, r4 = grid.visualRect(grid.model().index(0, 0)), grid.visualRect(grid.model().index(N - 1, 0))
    gap = QPoint(r0.right() - 3, r0.center().y())
    assert grid.indexAt(gap).row() < 0 and grid.indexAt(r0.center()).row() == 0
    lasso = QRect(gap, r4.center()).normalized()
    expected = {i for i in range(N) if grid.visualRect(grid.model().index(i, 0)).intersects(lasso)}
    _drag(grid, gap, r4.center())
    assert {i.row() for i in grid.selectionModel().selectedIndexes()} == expected and len(expected) >= 3


def test_drag_from_a_card_still_starts_the_drag(grid, monkeypatch):
    started = []
    monkeypatch.setattr(MotifGrid, "startDrag", lambda self, actions: started.append(1))
    c = grid.visualRect(grid.model().index(1, 0)).center()
    _drag(grid, c, c + QPoint(60, 40))
    assert started and [i.row() for i in grid.selectionModel().selectedIndexes()] == [1]
