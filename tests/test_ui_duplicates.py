"""Dialogue « Doublons » : recherche en arrière-plan, fusion, masquage dans la grille, annulation de la fusion."""
import pytest

from core.models import Filtres
from core.repos import MotifRepo
from tests.test_embroidery import add_pattern, write
from ui import dialogs
from ui.widgets.duplicates_dialog import DuplicatesDialog, default_keeper


def _grid(ctx) -> list[int]:
    return sorted(m.id for m in MotifRepo(ctx.db).query(Filtres(), "titre", 0, 100, False))


@pytest.fixture
def lib(ctx, tmp_path):
    a, b, c = (tmp_path / "s" / n for n in ("a.exp", "copie_de_a.exp", "autre.exp"))
    write(a)
    write(b, dx=500.0)                                   # même tracé décalé : doublon
    write(c, seed=4, n=70)
    return [add_pattern(ctx.db, p) for p in (a, b, c)]


def _open(qtbot, ctx):
    dlg = DuplicatesDialog(ctx)
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.waitUntil(lambda: not dlg.searching, timeout=8000)
    return dlg


def test_merge_hides_then_unmerge_restores(qtbot, ctx, lib):
    a, b, c = lib
    dlg = _open(qtbot, ctx)
    assert len(dlg.groups) == 1 and not dlg.empty.isVisible() and dlg.all_btn.isEnabled()
    g = dlg.groups[0]
    assert g.kept == a                                          # à égalité de métadonnées : le plus ancien
    changed = []
    dlg.changed.connect(lambda: changed.append(1))
    g.radios[b].setChecked(True)                                # on garde la copie : « a » est masqué
    g.merge_btn.click()
    assert _grid(ctx) == [b, c] and changed and not dlg.groups and dlg.empty.isVisible()
    assert dlg.done_list.count() == 1 and dlg.done_empty.isHidden() and "fusionné dans" in dlg.done_list.item(0).text()
    dlg.done_list.setCurrentRow(0)
    assert dlg.undo_btn.isEnabled()
    dlg.undo_btn.click()
    assert _grid(ctx) == sorted(lib) and dlg.done_list.count() == 0 and len(changed) == 2


def test_merge_all_asks_confirmation(qtbot, ctx, lib, monkeypatch):
    a, b, c = lib
    dlg = _open(qtbot, ctx)
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda parent, title, text, detail="", **k: asked.append(detail) or False)
    dlg.all_btn.click()
    assert asked and "Les fichiers ne sont pas modifiés" in asked[0] and _grid(ctx) == sorted(lib)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    dlg.all_btn.click()
    assert _grid(ctx) == [b, c] or _grid(ctx) == [a, c]
    assert not dlg.groups and not dlg.all_btn.isEnabled()


def test_no_duplicates_empty_state(qtbot, ctx, tmp_path):
    write(tmp_path / "s" / "x.exp")
    write(tmp_path / "s" / "y.exp", seed=3, n=80)
    add_pattern(ctx.db, tmp_path / "s" / "x.exp")
    add_pattern(ctx.db, tmp_path / "s" / "y.exp")
    dlg = _open(qtbot, ctx)
    assert dlg.empty.isVisible() and dlg.empty.text() == "Aucun doublon trouvé" and not dlg.groups


def test_default_keeper_prefers_metadata():
    from types import SimpleNamespace as N
    old = N(id=1, favorite=False, tags=(), notes="")
    rich = N(id=2, favorite=True, tags=(1,), notes="")
    assert default_keeper([old, rich]) == 2 and default_keeper([N(id=5, favorite=False, tags=(), notes=""), old]) == 1
