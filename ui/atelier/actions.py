"""Barre d'actions de l'Atelier, montée dans l'en-tête de la fenêtre (FilterBar.set_page_tools) : les menus de la page, puis
« Convert » (objet vectoriel seul) et la taille de la sélection."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenuBar, QSizePolicy, QToolButton, QWidget

from core.atelier.digitize import LetteringSource, VectorSource
from core.i18n import tr
from ui import style
from ui.atelier.rulers import fmt_size


def _row() -> tuple[QWidget, QHBoxLayout]:
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    return w, h


class ActionBar:
    """Deux conteneurs (`left`, `right`) à poser de part et d'autre de la recherche."""

    def __init__(self, page) -> None:
        self.page = page
        self.left, lh = _row()
        self.right, rh = _row()
        self.menubar = QMenuBar(self.left)                       # remplie par la fenêtre (ui/atelier/menus.build) avec les QAction du registre
        self.menubar.setNativeMenuBar(False)            # dans la page, pas dans la barre globale de macOS
        self.menubar.setVisible(True)                   # macOS la masque à la création (barre native présumée) : la réafficher
        self.menubar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.menubar.setObjectName("AtelierMenus")      # style dédié (ui/theme/apply.py) : items sans fond, plus espacés
        style.name(self.menubar, tr("Menus de l'Atelier"))
        lh.addWidget(self.menubar)
        rh.addStretch(1)                                # taille du motif calée à droite de la ligne des menus
        self.convert_btn = QToolButton()
        self.convert_btn.setText(tr("Convertir"))
        self.convert_btn.setToolTip(tr("Modifier la vectorisation ou le lettrage de l'objet"))
        self.convert_btn.setAutoRaise(True)
        style.name(self.convert_btn, tr("Convertir"), self.convert_btn.toolTip())
        self.convert_btn.clicked.connect(lambda _c=False: page.convert_selected())
        self.convert_btn.setVisible(False)
        rh.addWidget(self.convert_btn)
        self.size_label = QLabel()                      # taille de la sélection, sinon du motif ouvert, calée à droite des menus
        style.name(self.size_label, tr("Taille du motif"))
        rh.addWidget(self.size_label)

    def sync(self) -> None:
        """Reflète sélection et unité : activation des commandes, bouton « Convert », taille W×H."""
        sel = self.page.selected()
        self.page.cmd.sync()
        vec = len(sel) == 1 and isinstance(sel[0].source, (VectorSource, LetteringSource))
        self.convert_btn.setVisible(vec)
        self.convert_btn.setEnabled(vec)
        doc = self.page.doc
        objs = sel or ([o for o in doc.page.objects if o.visible] if doc is not None else [])
        if objs:
            box = self.page.view.objects_rect(objs, visible_only=False)       # boîte des items : pas de motif retransformé
            self.size_label.setText(fmt_size(box.width() / 10, box.height() / 10, self.page.unit))
        else:
            self.size_label.setText("")
