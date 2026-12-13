"""Panneau de détail d'une couleur du nuancier : aperçu, références (copiables), bobine, équivalent DMC et stock."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolButton,
                               QVBoxLayout, QWidget)

from core import nuancier, spools
from core.i18n import tr, trn
from core.repos.spool_map import spool_usage
from ui import dialogs, style
from ui.theme import icons, tokens as tk
from ui.widgets.nuancier.sheet import not_available
from ui.widgets.nuancier.swatch import Swatch

MAX_QTY = 20
REMOVE = "remove"
BIG_H = 160
COPY_FEEDBACK_MS = 1400
_CHECK = (QPointF(5, 12.5), QPointF(9.5, 17), QPointF(19, 7))     # coche dans une boîte de 24 unités


class _Done(QPushButton):
    """« Dans mon stock », peint à la main : fond et libellé suivent la séquence d'ajout (`set_morph`).
    Au repos : fond de succès, coche pleine, « Dans mon stock »."""

    def __init__(self) -> None:
        super().__init__(tr("Dans mon stock"))
        self.t = tk.JOUR
        self.label, self.fill, self.check = 0.0, 1.0, 1.0       # « Ajouter… » (opacité), fond, coche (0..1)
        self.setEnabled(False)
        self.setFixedHeight(32)

    def set_morph(self, label: float, fill: float, check: float) -> None:
        self.label, self.fill, self.check = label, fill, check
        self.update()

    def paintEvent(self, _e) -> None:
        t = self.t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 7, 7)
        ink = tk.mix(t.selection_text, t.success, self.fill)
        p.fillPath(path, tk.mix(t.selection, t.success_soft, self.fill))
        f = QFont(self.font())
        f.setWeight(QFont.Weight.DemiBold)
        p.setFont(f)
        fm = p.fontMetrics()
        w_done, w_add = fm.horizontalAdvance(tr("Dans mon stock")), fm.horizontalAdvance(tr("Ajouter…"))
        icon_w = 14 + 6 if self.check > 0 else 0
        x0 = r.center().x() - (icon_w + w_done) / 2
        k = (0.8 + 0.2 * self.check) * 14 / 24                   # coche : zoom 0,8 → 1, opacité 0 → 1
        p.save()
        p.setOpacity(self.check)
        p.translate(x0 + 7, r.center().y())
        p.scale(k, k)
        p.translate(-12, -12)
        p.setPen(QPen(ink, 2.2 / k, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF(list(_CHECK)))
        p.restore()
        p.setPen(ink)
        p.setOpacity(1.0 - self.label)
        p.drawText(QRectF(x0 + icon_w, 0, w_done + 4, self.height()), Qt.AlignmentFlag.AlignVCenter,
                   tr("Dans mon stock"))
        p.setOpacity(self.label)
        p.setPen(tk.qcolor(t.selection_text))
        p.drawText(QRectF(r.center().x() - w_add / 2, 0, w_add + 4, self.height()),
                   Qt.AlignmentFlag.AlignVCenter, tr("Ajouter…"))
        p.end()


def qty_label(n: int) -> str:
    return trn(n, "{n} bobine", "{n} bobines")


class DetailPanel(QFrame):
    """Carte de détail : grand aperçu, nom, référence et HEX (copiables), stock, équivalent DMC, bobine, fiche."""
    stock_changed = Signal(str, str)          # code, message (toast)
    sheet_requested = Signal()
    copied = Signal(str)                      # référence copiée

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "nucard")
        self._ctx = ctx
        self._t = tk.JOUR
        self.brand: dict | None = None
        self.color: dict | None = None
        self.big = Swatch(96, 14)
        self.big.stretch(BIG_H)
        self.name_lbl = QLabel()
        self.name_lbl.setProperty("role", "title")
        self.name_lbl.setWordWrap(True)
        self.meta_lbl = QLabel()
        self.meta_lbl.setProperty("role", "secondary")
        self.ref_btn = QToolButton()
        self.ref_btn.setToolTip(tr("Copier la référence"))
        self.ref_btn.clicked.connect(self.copy_ref)
        style.name(self.ref_btn, tr("Copier la référence"))
        self._copy_timer = QTimer(self)
        self._copy_timer.setSingleShot(True)
        self._copy_timer.timeout.connect(self._reset_copy_icon)
        hex_key = QLabel("HEX")
        hex_key.setProperty("role", "secondary")
        self.hex_lbl = QLabel()
        self.hex_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_btn = QToolButton()
        self.copy_btn.setToolTip(tr("Copier le code HEX"))
        self.copy_btn.clicked.connect(self.copy_hex)
        style.name(self.copy_btn, tr("Copier le code HEX"))
        self.add_btn = QPushButton(tr("Ajouter à mon stock"))
        self.add_btn.setProperty("role", "primary")
        self.add_btn.clicked.connect(self.add_to_stock)
        style.name(self.add_btn, tr("Ajouter cette couleur à mes bobines"))
        self.in_btn = _Done()
        style.name(self.in_btn, tr("Cette couleur est dans mes bobines"))
        self.qty_box = QComboBox()
        self.qty_box.currentIndexChanged.connect(self._qty_picked)
        style.name(self.qty_box, tr("Nombre de bobines"))
        self.dmc_lbl = QLabel()
        self.dmc_lbl.setWordWrap(True)
        dmc_title = QLabel(tr("Équivalent DMC"))
        dmc_title.setProperty("role", "secondary")
        self.dmc_card = QFrame()
        self.dmc_card.setProperty("role", "nuchip")
        dl = QVBoxLayout(self.dmc_card)
        dl.setContentsMargins(12, 8, 12, 8)
        dl.setSpacing(2)
        dl.addWidget(dmc_title)
        dl.addWidget(self.dmc_lbl)
        self.spool_vals: dict[str, QLabel] = {}
        spool = QGridLayout()
        spool.setHorizontalSpacing(16)
        spool.setVerticalSpacing(4)
        for i, key in enumerate((tr("Fibre"), tr("Brins"), tr("Conditionnement"))):
            k = QLabel(key)
            k.setProperty("role", "secondary")
            v = self.spool_vals[key] = QLabel()
            spool.addWidget(k, i, 0)
            spool.addWidget(v, i, 1)
        spool.setColumnStretch(1, 1)
        self.sheet_btn = QPushButton(tr("Voir la fiche complète de la couleur"))
        self.sheet_btn.setProperty("role", "link")
        self.sheet_btn.clicked.connect(self.sheet_requested)
        style.name(self.sheet_btn, tr("Voir la fiche complète de la couleur"))
        metarow = QHBoxLayout()
        metarow.setSpacing(4)
        metarow.addWidget(self.meta_lbl)
        metarow.addWidget(self.ref_btn)
        metarow.addStretch(1)
        hexrow = QHBoxLayout()
        hexrow.setSpacing(8)
        hexrow.addWidget(hex_key)
        hexrow.addWidget(self.hex_lbl)
        hexrow.addStretch(1)
        hexrow.addWidget(self.copy_btn)
        stock = QHBoxLayout()
        stock.setSpacing(8)
        stock.addWidget(self.add_btn, 1)
        stock.addWidget(self.in_btn, 1)
        stock.addWidget(self.qty_box)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
        lay.addWidget(self.big)
        lay.addWidget(self.name_lbl)
        lay.addLayout(metarow)
        lay.addLayout(hexrow)
        lay.addLayout(stock)
        lay.addWidget(self.dmc_card)
        lay.addLayout(spool)
        lay.addWidget(self.sheet_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = t
        self.in_btn.t = t
        self.copy_btn.setIcon(icons.icon("copy", t, 16))
        self._reset_copy_icon()

    def copy_hex(self) -> None:
        if self.color:
            QGuiApplication.clipboard().setText(self.color["hex"])

    def copy_ref(self) -> None:
        """Copie la référence ; l'icône devient une coche verte un instant, l'info-bulle dit « Copié »."""
        if not self.color:
            return
        QGuiApplication.clipboard().setText(self.color["code"])
        self.ref_btn.setIcon(QIcon(icons.pixmap("check", self._t.success, 16)))
        self.ref_btn.setToolTip(tr("Copié"))
        self._copy_timer.start(COPY_FEEDBACK_MS)                 # redémarre si on reclique
        self.copied.emit(self.color["code"])

    def _reset_copy_icon(self) -> None:
        self._copy_timer.stop()
        self.ref_btn.setIcon(icons.icon("copy", self._t, 16))
        self.ref_btn.setToolTip(tr("Copier la référence"))

    def set_morph(self, label: float, fill: float, check: float) -> None:
        self.in_btn.set_morph(label, fill, check)

    @property
    def store(self) -> spools.SpoolStore:
        return spools.get_store()

    def current_spool(self) -> spools.Spool | None:
        if not (self.brand and self.color):
            return None
        return self.store.find_duplicate(self.brand["brand"], self.color["code"])

    def show_color(self, brand: dict, color: dict, textured: bool) -> None:
        self.brand, self.color = brand, color
        self._reset_copy_icon()
        self.big.set_color(color["hex"])
        self.big.set_texture(textured)
        self.name_lbl.setText(color["name"])
        self.meta_lbl.setText(tr("{brand} · Réf. {code}", brand=brand["brand"], code=color["code"]))
        self.hex_lbl.setText(color["hex"])
        self.dmc_lbl.setText(color.get("dmc_equivalent") or not_available())
        for key, val in nuancier.spool_rows(brand, color):
            self.spool_vals[key].setText(val)
        self.set_morph(0.0, 1.0, 1.0)
        self.refresh_stock()

    def refresh_stock(self) -> None:
        sp = self.current_spool()
        self.add_btn.setVisible(sp is None and self.color is not None)
        self.in_btn.setVisible(sp is not None)
        self.qty_box.setVisible(sp is not None)
        if sp is None:
            return
        box = self.qty_box
        box.blockSignals(True)
        box.clear()
        for n in sorted({*range(1, MAX_QTY + 1), sp.qty}):
            box.addItem(qty_label(n), n)
        box.insertSeparator(box.count())
        box.addItem(tr("Retirer du stock"), REMOVE)
        box.setCurrentIndex(box.findData(sp.qty))
        box.blockSignals(False)

    def add_to_stock(self) -> None:
        b, c = self.brand, self.color
        if not (b and c):
            return
        try:
            self.store.add(rgb=spools.parse_color(c["hex"]), brand=b["brand"], ref=c["code"], name=c["name"], qty=1)
        except spools.SpoolError as e:
            self.stock_changed.emit(c["code"], str(e))
            return
        self.refresh_stock()
        self.stock_changed.emit(c["code"], tr("{brand} {code} ajoutée à votre stock.", brand=b["brand"], code=c["code"]))

    def _qty_picked(self, _i: int) -> None:
        sp, data = self.current_spool(), self.qty_box.currentData()
        if sp is None or data is None:
            return
        code = self.color["code"]
        if data == REMOVE:
            self._remove(sp)
            return
        if data != sp.qty:
            self.store.update(sp.id, qty=int(data))
            self.stock_changed.emit(code, tr("{code} : {qty} en stock.", code=code, qty=qty_label(int(data))))

    def _remove(self, sp: spools.Spool) -> None:
        db = getattr(self._ctx, "db", None)
        use = spool_usage([sp.id], db)[0][sp.id]            # toutes les bibliothèques
        if use.patterns and not dialogs.confirm(self, tr("Retirer du stock"),
                                        tr("Cette bobine est utilisée par {designs} dans {libraries}. La retirer quand même ?",
                                           designs=trn(use.patterns, "{n} motif", "{n} motifs"),
                                           libraries=trn(use.libraries, "{n} bibliothèque", "{n} bibliothèques")),
                                        tr("Les attributions de couleur de ces motifs seront perdues."), tr("Retirer")):
            self.refresh_stock()            # remet la quantité affichée
            return
        self.store.delete(sp.id)
        self.refresh_stock()
        self.stock_changed.emit(sp.ref, tr("{ref} retirée de votre stock.", ref=sp.ref))
