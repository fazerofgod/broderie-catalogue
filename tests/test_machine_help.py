"""Aide « La machine refuse le fichier » : menu Aide, contenu aligné sur les règles d'envoi."""
from core.naming import SHORT_LEN
from ui.widgets.machine_help import MachineHelp, causes, html


def test_causes_match_send_rules():
    text = html()
    assert f"{SHORT_LEN} caractères" in text
    for word in (".EXP", ".INF", "FAT32", "Débranchez la clé", "cadre"):
        assert word in text
    assert len(causes()) == 6 and all(s and fix for s, fix in causes())


def test_help_menu_opens_dialog(dwin, qtbot):
    help_menu = next(a.menu() for a in dwin.menuBar().actions() if a.text() == "Aide")
    act = next(a for a in help_menu.actions() if a.text() == "La machine refuse le fichier…")
    act.trigger()
    dlg = dwin.findChild(MachineHelp)
    assert dlg is not None and dlg.windowTitle() == "La machine refuse le fichier"
    assert "FAT32" in dlg.text.text()
    dlg.close()
