"""Sélecteur de fil de l'Atelier : popover (nuanciers de marque + Brother, recherche, autres marques, couleur libre)."""
from __future__ import annotations

from PySide6.QtCore import QEventLoop, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QActionGroup, QColor
from PySide6.QtWidgets import (QColorDialog, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMenu, QToolButton, QVBoxLayout, QWidget)

from core import nuancier, spools
from core.i18n import tr
from ui import style
from ui.atelier.sections import swatch

BROTHER = nuancier.BROTHER
CHOSEN: dict[int, str] = {}            # nom du dernier fil choisi par couleur (pastille, tooltip, section Fils)
_REF = Qt.ItemDataRole.UserRole


class _Fold(QWidget):
    """Section repliable : bouton-titre + corps."""

    def __init__(self, title: str, body: QWidget, on_open=None) -> None:
        super().__init__()
        self.body, self._on_open = body, on_open
        self.btn = QToolButton()
        self.btn.setProperty("role", "link")
        self.btn.setCheckable(True)
        self.btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn.setArrowType(Qt.ArrowType.RightArrow)
        self.btn.setText(title)
        self.btn.toggled.connect(self._toggled)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.btn)
        lay.addWidget(body)
        body.hide()

    def _toggled(self, on: bool) -> None:
        self.btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.body.setVisible(on)
        if on and self._on_open:
            self._on_open()


def _default_brand(anchor: QWidget | None) -> str:
    """Marque par défaut des réglages, lue sur le contexte de la fenêtre (`_ctx` de MainWindow) ; "" hors application."""
    ctx = getattr(anchor.window(), "_ctx", None) if anchor is not None else None
    return nuancier.default_brand(ctx.settings.get(nuancier.KEY_DEFAULT_BRAND)) if ctx is not None else ""


class ThreadPicker(QFrame):
    color_chosen = Signal(QColor, str)
    closed = Signal()

    def __init__(self, parent: QWidget | None, rgb: int) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setProperty("role", "panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(340)
        self.rgb, self.name, self.sort_key = rgb, "", 0
        style.name(self, tr("Sélecteur de fil"))
        # en-tête
        self.chip, self.title, self.hex = QLabel(), QLabel(), QLabel()
        self.chip.setFixedSize(22, 22)
        self.title.setProperty("role", "secondary")
        close = QToolButton()
        close.setText("×")
        style.name(close, tr("Fermer"))
        close.clicked.connect(self.close)
        head = QHBoxLayout()
        for w, s in ((self.chip, 0), (self.title, 1), (self.hex, 0), (close, 0)):
            head.addWidget(w, s)
        # outils
        brands = nuancier.brand_table()
        self.combo = QComboBox()
        style.name(self.combo, tr("Nuancier"))
        self.combo.addItems(sorted(brands, key=lambda b: (b != BROTHER, b.casefold())))
        self.combo.setCurrentText(_default_brand(parent) or BROTHER)       # marque par défaut des réglages
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr("Rechercher un nom ou une référence"))
        style.name(self.search, tr("Rechercher un fil"))
        self.view_btn = QToolButton()
        self.view_btn.setCheckable(True)
        self.view_btn.setText("☰")
        self.view_btn.setToolTip(tr("Afficher en liste"))
        style.name(self.view_btn, tr("Grille ou liste"))
        more = QToolButton()
        more.setText("•••")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        style.name(more, tr("Tri"))
        menu, group = QMenu(more), QActionGroup(more)
        for i, label in enumerate((tr("Trier par nom"), tr("Trier par référence"))):
            a = menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(i == 0)
            group.addAction(a)
            a.triggered.connect(lambda _c=False, i=i: self._set_sort(i))
        more.setMenu(menu)
        tools = QHBoxLayout()
        tools.addWidget(self.combo, 1)
        tools.addWidget(self.search, 2)
        tools.addWidget(self.view_btn)
        tools.addWidget(more)
        # grille, autres fils, couleur libre
        self.grid = QListWidget()
        self.grid.setMinimumHeight(170)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setUniformItemSizes(True)
        self.grid.itemClicked.connect(self._item_clicked)
        style.name(self.grid, tr("Fils du nuancier"))
        self.others = QListWidget()
        self.others.setMaximumHeight(150)
        self.others.itemClicked.connect(self._item_clicked)
        style.name(self.others, tr("Dans d'autres fils"))
        self.dialog = QColorDialog()
        self.dialog.setOptions(QColorDialog.ColorDialogOption.NoButtons | QColorDialog.ColorDialogOption.DontUseNativeDialog)
        self.dialog.setWindowFlags(Qt.WindowType.Widget)
        self.dialog.currentColorChanged.connect(lambda c: self.choose(c.rgb() & 0xFFFFFF, tr("Couleur personnalisée"), True))
        self.fold_others = _Fold(tr("Dans d'autres fils"), self.others, self._fill_others)
        self.fold_custom = _Fold(tr("Couleur personnalisée"), self.dialog)
        lay = QVBoxLayout(self)
        for item in (head, tools):
            lay.addLayout(item)
        for w in (self.grid, self.fold_others, self.fold_custom):
            lay.addWidget(w)
        self.combo.currentTextChanged.connect(lambda _t: self._fill())
        self.search.textChanged.connect(lambda _t: self._fill())
        self.view_btn.toggled.connect(lambda _on: self._fill())
        name = next((n for c, n, r, _l in brands[self.combo.currentText()] if r == rgb), "")
        self._show(rgb, CHOSEN.get(rgb) or (f"{self.combo.currentText()} {name}".strip() if name else ""))
        self._fill()

    # --- état ---------------------------------------------------------------------------------------
    def _show(self, rgb: int, name: str) -> None:
        self.rgb, self.name = rgb, name or tr("Couleur personnalisée")
        self.title.setText(self.name)
        self.hex.setText(f"#{rgb:06x}")
        self.chip.setPixmap(swatch(rgb).pixmap(22, 22))
        if self.fold_others.body.isVisible():
            self._fill_others()

    def choose(self, rgb: int, name: str, custom: bool = False) -> None:
        self._show(rgb, name)
        CHOSEN[rgb] = name
        if not custom:                                                     # le pavé suit, sans reboucler
            self.dialog.blockSignals(True)
            self.dialog.setCurrentColor(QColor.fromRgb(rgb))
            self.dialog.blockSignals(False)
        self.color_chosen.emit(QColor.fromRgb(rgb), name)

    def _set_sort(self, i: int) -> None:
        self.sort_key = i
        self._fill()

    def _item_clicked(self, it: QListWidgetItem) -> None:
        rgb, name = it.data(_REF)
        self.choose(rgb, name)

    def _fill(self) -> None:
        brand, q = self.combo.currentText(), self.search.text().strip().casefold()
        rows = [r for r in nuancier.brand_table().get(brand, []) if q in f"{r[0]} {r[1]}".casefold()]
        rows.sort(key=lambda r: (r[0].zfill(8) if r[0].isdigit() else r[0]).casefold() if self.sort_key else r[1].casefold())
        lw, listing = self.grid, self.view_btn.isChecked()
        lw.setViewMode(QListView.ViewMode.ListMode if listing else QListView.ViewMode.IconMode)
        lw.setIconSize(QSize(16, 16) if listing else QSize(22, 22))
        lw.setGridSize(QSize() if listing else QSize(30, 30))
        lw.clear()
        for code, name, rgb, _lab in rows:
            it = QListWidgetItem(swatch(rgb), f"{code}  {name}" if listing else "")
            it.setToolTip(f"{brand} {name} ({code})")
            it.setData(_REF, (rgb, f"{brand} {name} ({code})"))
            lw.addItem(it)

    def _fill_others(self) -> None:
        """Le fil le plus proche de la couleur courante dans chaque autre marque."""
        self.others.clear()
        target, here = spools.rgb_to_lab(self.rgb), self.combo.currentText()
        best = []
        for brand, rows in nuancier.brand_table().items():
            if brand != here and rows:
                best.append(min(((spools.delta_e2000(target, r[3]), r) for r in rows), key=lambda t: t[0]) + (brand,))
        for de, (code, name, rgb, _l), brand in sorted(best, key=lambda t: t[0]):
            it = QListWidgetItem(swatch(rgb), f"{brand} {code} · {name}")
            it.setToolTip(f"ΔE {de:.1f}")
            it.setData(_REF, (rgb, f"{brand} {name} ({code})"))
            self.others.addItem(it)

    # --- fenêtre ------------------------------------------------------------------------------------
    def popup_at(self, anchor: QWidget | None) -> None:
        self.adjustSize()
        if anchor is not None:                      # à droite de l'ancre, sinon à gauche ; toujours dans la fenêtre
            win = anchor.window().geometry()                    # zone cliente : le cadre système ne compte pas
            x = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0)).x()
            if x + self.width() > win.right():
                x = anchor.mapToGlobal(QPoint(-6, 0)).x() - self.width()
            y = anchor.mapToGlobal(QPoint(0, 0)).y()
            fw, fh = self.frameGeometry().width(), self.frameGeometry().height()
            x = max(win.left(), min(x, win.right() - fw))
            y = max(win.top(), min(y, win.bottom() - fh))
            self.move(x, y)
        self.show()
        self.search.setFocus()

    def hideEvent(self, e) -> None:                                         # noqa: N802
        super().hideEvent(e)
        self.closed.emit()


def pick(parent: QWidget | None, rgb: int) -> int | None:
    """Ouvre le popover et attend sa fermeture ; renvoie la dernière couleur choisie (None si aucune)."""
    pk, got = ThreadPicker(parent, rgb), []
    pk.color_chosen.connect(lambda c, _n: got.append(c.rgb() & 0xFFFFFF))
    loop = QEventLoop()
    pk.closed.connect(loop.quit)
    pk.popup_at(parent)
    loop.exec()
    pk.deleteLater()
    return got[-1] if got else None
