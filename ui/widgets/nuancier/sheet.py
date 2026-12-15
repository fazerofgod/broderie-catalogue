"""Fiche couleur complète d'un nuancier (modale) : valeurs, bobine, équivalent DMC, couleurs proches, stock."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import nuancier, spools
from core.i18n import tr, trn
from ui import popin
from ui import style
from ui.theme import tokens as tk
from ui.widgets.nuancier.swatch import Swatch

def not_available() -> str:
    return tr("Non disponible")


def stock_text(brand: str, code: str) -> str:
    sp = spools.get_store().find_duplicate(brand, code)
    if sp is None:
        return tr("Pas dans mon stock")
    return trn(sp.qty, "Dans mon stock : {n} bobine", "Dans mon stock : {n} bobines")


def hue_label(key: str) -> str:
    return dict(nuancier.hue_groups()).get(key, key)


class ColorSheetDialog(QDialog):
    def __init__(self, brand: dict, color: dict, textured: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setModal(True)
        self._brand = brand
        self._textured = textured
        theme = getattr(parent, "theme", None)
        self._tokens = theme.tokens if theme is not None else tk.JOUR
        self.big = Swatch(120, 16)
        self.big.set_texture(textured)
        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.stock = QLabel()
        self.stock.setProperty("role", "secondary")
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(4)
        self.similar_row = QHBoxLayout()
        self.similar_row.setSpacing(8)
        self.similar_swatches: list[Swatch] = []
        close = QPushButton(tr("Fermer"))
        close.clicked.connect(self.close)
        style.name(close, tr("Fermer la fiche couleur"))
        near = QLabel(tr("Couleurs proches"))
        near.setProperty("role", "section")
        head = QHBoxLayout()
        head.addWidget(self.big)
        info = QVBoxLayout()
        info.addWidget(self.title)
        info.addWidget(self.stock)
        info.addStretch(1)
        head.addLayout(info, 1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(close)
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.addLayout(head)
        lay.addLayout(self.grid)
        lay.addWidget(near)
        lay.addLayout(self.similar_row)
        lay.addLayout(foot)
        self.setMinimumWidth(460)
        self.set_color(color)
        popin.embed(self)

    def set_color(self, color: dict) -> None:
        b = self._brand
        self.color = color
        self.setWindowTitle(tr("Fiche couleur — {brand} {code}", brand=b["brand"], code=color["code"]))
        self.big.set_color(color["hex"])
        self.title.setText(f"{color['code']} — {color['name']}")
        self.stock.setText(stock_text(b["brand"], color["code"]))
        rgb = color["rgb"]
        rows = [("HEX", color["hex"]), ("RGB", ", ".join(str(v) for v in rgb)),
                ("CMYK", ", ".join(f"{v:g}" for v in color["cmyk"])),
                (tr("Groupe de teinte"), hue_label(color["hue_group"])),
                *nuancier.spool_rows(b, color),
                (tr("Équivalent DMC"), color.get("dmc_equivalent") or not_available())]
        rows += [(str(k), str(v)) for k, v in (color.get("details") or {}).items()]
        self._clear(self.grid)
        for i, (k, v) in enumerate(rows):
            key = QLabel(k)
            key.setProperty("role", "secondary")
            val = QLabel(v)
            val.setWordWrap(True)
            self.grid.addWidget(key, i, 0)
            self.grid.addWidget(val, i, 1)
        self._clear(self.similar_row)
        self.similar_swatches = []
        for c in nuancier.similar(b, color, 6):
            s = Swatch(52, 8, c["code"], clickable=True)
            s.set_color(c["hex"])
            s.set_texture(self._textured)
            s.setToolTip(f"{c['code']} — {c['name']}")
            style.name(s, f"{c['code']} {c['name']}", tr("Afficher la fiche de cette couleur"))
            s.clicked.connect(lambda c=c: self.set_color(c))
            self.similar_row.addWidget(s)
            self.similar_swatches.append(s)
        self.similar_row.addStretch(1)

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
