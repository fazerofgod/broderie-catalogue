"""Barre latérale étroite : libellés entiers (le compteur s'efface) et actions d'en-tête repliées dans « … »."""
from PySide6.QtCore import QModelIndex, QSize
from PySide6.QtWidgets import QToolButton, QTreeWidgetItem, QWidget

from ui.widgets.active_bar import ActiveBarTree
from ui.widgets.sidebar import SidebarSection


def _section():
    btns = []
    for tip in ("Rechercher", "Ajouter", "Renommer"):
        b = QToolButton()
        b.setToolTip(tip)
        b.setFixedSize(QSize(22, 22))
        btns.append(b)
    btns[0].setCheckable(True)
    return SidebarSection("collections", "Collections", QWidget(), 0, tuple(btns)), btns


def test_actions_repliees_dans_le_menu_puis_restaurees(qtbot):
    sec, btns = _section()
    qtbot.addWidget(sec)
    sec.show()
    sec.resize(400, 60)
    assert all(b.isVisible() for b in btns)
    sec.resize(150, 60)
    assert not any(b.isVisible() for b in btns)
    menu = sec.build_menu()
    act = next(a for a in menu.actions() if a.text() == "Rechercher")
    act.trigger()
    assert btns[0].isChecked()                                  # l'entrée du menu agit comme le bouton
    sec.resize(400, 60)
    assert all(b.isVisible() for b in btns)
    assert "Rechercher" not in [a.text() for a in sec.build_menu().actions()]


def test_libelle_couvre_la_ligne_et_compteur_efface_si_etroit(qtbot):
    tree = ActiveBarTree()
    tree.setColumnCount(2)
    tree.setHeaderHidden(True)
    qtbot.addWidget(tree)
    it = QTreeWidgetItem(["Tous les motifs de la bibliothèque", "3419"])
    tree.addTopLevelItem(it)
    assert tree.isFirstColumnSpanned(0, QModelIndex())         # jamais rogné par la colonne du compteur
    tree.show()
    tree.resize(400, 80)
    idx = tree.indexFromItem(it)
    wide = tree._text_end(idx)
    tree.resize(120, 80)
    assert tree._text_end(idx) == wide                          # libellé mesuré en entier, quelle que soit la largeur
