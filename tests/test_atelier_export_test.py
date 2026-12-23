"""Atelier : « Exporter une zone test » écrit seulement la sélection, sans marquer le modèle enregistré."""
import pyembroidery as pe

from core.atelier import document as D
from tests.test_atelier_density import dense
from tests.test_ui_atelier_commands import with_objects
from tests.test_ui_atelier_lot4 import atelier  # noqa: F401  (fixture)
from tests.test_ui_window import win  # noqa: F401  (fixture)


def test_export_selection_writes_only_selected(atelier, tmp_path, monkeypatch):  # noqa: F811
    a, b = D.StitchObject(dense(10), "a"), D.StitchObject(dense(30), "b")
    b.dx = 300
    atelier.doc.page.objects[:] = [a, b]
    atelier._reload()
    atelier.doc.dirty = True
    asked = {}

    def save(_parent, title, default, *_a):
        asked.update(title=title, default=default)
        return str(tmp_path / "essai.exp"), "EXP (*.exp)"
    monkeypatch.setattr("ui.atelier.page.QFileDialog.getSaveFileName", save)
    assert not atelier.export_selection()                                  # rien de sélectionné : rien à écrire
    atelier.select([b])
    assert atelier.export_selection()
    assert asked["title"] == "Exporter une zone test" and asked["default"].endswith(" - essai.exp")
    pat = pe.read(str(tmp_path / "essai.exp"))
    assert pat.count_stitch_commands(pe.STITCH) == 33                      # les 31 + 2 points de b, aucun des 13 de a
    assert (tmp_path / "essai.INF").exists()
    assert atelier.doc.dirty                                               # le modèle entier n'est pas enregistré
    atelier.doc.dirty = False


def test_menu_entry_needs_selection(win, tmp_path):  # noqa: F811
    from ui.main_window import PAGE_ATELIER
    win.center.setCurrentIndex(PAGE_ATELIER)
    page = win.atelier
    a, _b = with_objects(page, tmp_path)
    page.select([])
    assert not page.cmd["export_test"].isEnabled()
    page.select([a])
    assert page.cmd["export_test"].isEnabled()
    for d in page.docs:
        d.dirty = False
