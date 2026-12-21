"""Dialogues du gestionnaire de bobines : fiche (ajout/modification), import des .INF, fusion, remplacement."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidgetItem, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)

from core.i18n import tr, trn
from core import spools
from ui.widgets.fit_list import FitList
from ui import popin
from ui import style
from ui.theme import tokens as tk
from ui.widgets.color_model import hex_rgb, tokens_for


def swatch_icon(rgb: int, size: int = 18, border: str | None = None) -> QIcon:
    px = QPixmap(size, size)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(tk.qcolor(border or tk.JOUR.control_border))
    p.setBrush(tk.qcolor(hex_rgb(rgb)))
    p.drawEllipse(1, 1, size - 2, size - 2)
    p.end()
    return QIcon(px)


def choose_color(parent: QWidget | None, rgb: int) -> int | None:
    """Sélecteur de couleur système ; remplaçable en test."""
    c = QColorDialog.getColor(tk.qcolor(hex_rgb(rgb)), parent, tr("Couleur de la bobine"))
    return (c.red() << 16) | (c.green() << 8) | c.blue() if c.isValid() else None


class SpoolEditDialog(QDialog):
    """Fiche de modification d'une bobine (l'ajout passe par le tiroir nuancier) : marque (liste modifiable des marques connues), référence, nom, couleur, note, favori."""

    def __init__(self, brands: list[str], spool: spools.Spool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spool = spool
        self.setWindowTitle(tr("Modifier la bobine"))
        self.setMinimumWidth(420)
        self.rgb: int | None = spool.rgb
        self.brand = QComboBox()
        self.brand.setEditable(True)
        self.brand.addItems(brands)
        self.brand.setCurrentText(spool.brand)
        self.brand.lineEdit().setPlaceholderText(tr("Isacord, Madeira, Gütermann…"))
        style.name(self.brand, tr("Marque"))
        self.ref = QLineEdit(spool.ref)
        self.ref.setPlaceholderText(tr("Ex. 0020"))
        style.name(self.ref, tr("Référence"))
        self.name = QLineEdit(spool.name)
        self.name.setPlaceholderText(tr("Ex. Noir"))
        style.name(self.name, tr("Nom de la couleur"))
        self.hex = QLineEdit(hex_rgb(self.rgb))
        self.hex.setMaximumWidth(110)
        self.hex.setPlaceholderText("#RRGGBB")
        style.name(self.hex, tr("Couleur au format hexadécimal"))
        self.swatch = QPushButton(tr("Choisir…"))
        self.swatch.setToolTip(tr("Ouvrir le sélecteur de couleur"))
        style.name(self.swatch, tr("Choisir la couleur"))
        self.note = QPlainTextEdit(spool.note)
        self.note.setFixedHeight(64)
        style.name(self.note, tr("Note"))
        self.favorite = QCheckBox(tr("Favorite (affichée en tête)"))
        self.favorite.setChecked(bool(spool.favorite))
        self.error = QLabel("")
        self.error.setProperty("role", "error")
        self.error.setWordWrap(True)
        self.error.setVisible(False)
        row = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(28, 28)
        row.addWidget(self.preview)
        row.addWidget(self.hex)
        row.addWidget(self.swatch)
        row.addStretch(1)
        form = QFormLayout()
        form.addRow(tr("Marque"), self.brand)
        form.addRow(tr("Référence"), self.ref)
        form.addRow(tr("Nom"), self.name)
        form.addRow(tr("Couleur"), row)
        form.addRow(tr("Note"), self.note)
        form.addRow("", self.favorite)
        self.buttons = QDialogButtonBox()
        self.ok_btn = self.buttons.addButton(tr("Enregistrer"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_btn = self.buttons.addButton(tr("Annuler"), QDialogButtonBox.ButtonRole.RejectRole)
        self.ok_btn.setDefault(True)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self.error)
        lay.addWidget(self.buttons)
        self.hex.textChanged.connect(self._hex_edited)
        self.swatch.clicked.connect(self._pick)
        self._paint()
        popin.embed(self)

    def _paint(self) -> None:
        shown = self.rgb if self.rgb is not None else 0x808080
        self.preview.setPixmap(swatch_icon(shown, 26, tokens_for(self).control_border).pixmap(QSize(26, 26)))
        self.preview.setToolTip(hex_rgb(shown) if self.rgb is not None else tr("Couleur invalide"))
        style.name(self.preview, tr("Aperçu de la couleur : {value}", value=hex_rgb(shown) if self.rgb is not None
                                    else tr("couleur invalide")))

    def _hex_edited(self, text: str) -> None:
        self.rgb = spools.parse_color(text)
        self.hex.setProperty("invalid", self.rgb is None)
        self.hex.style().unpolish(self.hex)
        self.hex.style().polish(self.hex)
        self._paint()

    def _pick(self) -> None:
        c = choose_color(self, self.rgb if self.rgb is not None else 0x808080)
        if c is not None:
            self.hex.setText(hex_rgb(c))

    def _accept(self) -> None:
        if self.rgb is None:
            self.error.setText(tr("Couleur invalide : saisissez un code #RRGGBB ou utilisez « Choisir… »."))
            self.error.setVisible(True)
            self.hex.setFocus()
            return
        self.accept()

    def values(self) -> dict:
        return {"brand": self.brand.currentText().strip(), "ref": self.ref.text().strip(),
                "name": self.name.text().strip(), "rgb": self.rgb, "note": self.note.toPlainText().strip(),
                "favorite": self.favorite.isChecked()}


class InfImportDialog(QDialog):
    """Couleurs trouvées dans les .INF de la bibliothèque : cases précochées, on décoche ce qu'on ne veut pas."""

    def __init__(self, colors: list[spools.InfColor], store: spools.SpoolStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Importer depuis mes fichiers .INF"))
        self.setMinimumWidth(600)
        self.colors = list(colors)
        info = QLabel(trn(len(colors), "{n} couleur distincte trouvée dans vos fichiers .INF.",
                         "{n} couleurs distinctes trouvées dans vos fichiers .INF.") + " " +
                      tr("Les bobines déjà présentes dans votre collection ne seront pas dupliquées."))
        info.setWordWrap(True)
        self.list = FitList()
        style.name(self.list, tr("Couleurs trouvées dans les .INF"))
        for col in self.colors:
            head = " ".join(x for x in (col.brand, col.ref) if x)
            text = " — ".join(x for x in (head, col.name) if x) or col.hex
            known = store.find_duplicate(col.brand, col.ref, col.rgb, col.name) is not None
            it = QListWidgetItem(swatch_icon(col.rgb, 20, tokens_for(self).control_border),
                                 f"{text}   {col.hex}   ×{col.count}" + (tr("  · déjà présente") if known else ""))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            it.setCheckState(Qt.CheckState.Unchecked if known else Qt.CheckState.Checked)
            self.list.addItem(it)
        self.all_btn = QPushButton(tr("Tout cocher"))
        self.none_btn = QPushButton(tr("Tout décocher"))
        self.all_btn.clicked.connect(lambda: self._set_all(True))
        self.none_btn.clicked.connect(lambda: self._set_all(False))
        self.count = QLabel()
        self.import_btn = QPushButton(tr("Importer"))
        self.import_btn.setDefault(True)
        self.import_btn.clicked.connect(self.accept)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
        top = QHBoxLayout()
        top.addWidget(self.all_btn)
        top.addWidget(self.none_btn)
        top.addStretch(1)
        top.addWidget(self.count)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.import_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        lay.addLayout(top)
        lay.addWidget(self.list)
        lay.addLayout(bottom)
        self.list.itemChanged.connect(lambda _i: self._sync())
        self._sync()
        popin.embed(self)

    def _set_all(self, on: bool) -> None:
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._sync()

    def _sync(self) -> None:
        n = len(self.selected())
        self.count.setText(trn(n, "{n} sélectionnée", "{n} sélectionnées"))
        self.import_btn.setEnabled(n > 0)

    def selected(self) -> list[spools.InfColor]:
        return [c for i, c in enumerate(self.colors) if self.list.item(i).checkState() == Qt.CheckState.Checked]


class MergeDialog(QDialog):
    """Aperçu des doublons avant fusion : ce qui sera gardé et ce qui disparaît."""

    def __init__(self, groups: list[list[spools.Spool]], used: dict[str, int], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Fusionner les doublons"))
        self.setMinimumWidth(520)
        n_removed = sum(len(g) - 1 for g in groups)
        info = QLabel(tr("{groups} de doublons : {removed} dans la plus ancienne de chaque groupe. Les motifs qui "
                         "utilisaient une bobine fusionnée utiliseront la bobine conservée.",
                         groups=trn(len(groups), "{n} groupe", "{n} groupes"),
                         removed=trn(n_removed, "{n} bobine sera fusionnée", "{n} bobines seront fusionnées")))
        info.setWordWrap(True)
        self.list = FitList()
        style.name(self.list, tr("Doublons à fusionner"))
        border = tokens_for(self).control_border
        for g in groups:
            keep = g[0]
            it = QListWidgetItem(swatch_icon(keep.rgb, 20, border),
                                 tr("{label}  —  {n} bobines → 1 conservée", label=keep.label, n=len(g)))
            self.list.addItem(it)
            for other in g[1:]:
                n = used.get(other.id, 0)
                sub = QListWidgetItem(swatch_icon(other.rgb, 16, border),
                                      tr("      fusionnée : {label} {hex}", label=other.label, hex=other.hex)
                                      + (tr("  (utilisée par {motifs})", motifs=trn(n, "{n} motif", "{n} motifs")) if n else ""))
                sub.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(sub)
        self.merge_btn = QPushButton(tr("Fusionner"))
        self.merge_btn.setDefault(True)
        self.merge_btn.clicked.connect(self.accept)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.merge_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        lay.addWidget(self.list)
        lay.addLayout(bottom)
        popin.embed(self)


class ReplaceDialog(QDialog):
    """Suppression d'une bobine utilisée : la remplacer par une autre (ou la supprimer sans remplacer)."""

    def __init__(self, spool: spools.Spool, others: list[spools.Spool], n_patterns: int,
                 parent: QWidget | None = None, n_libraries: int = 1) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Supprimer une bobine utilisée"))
        self.setMinimumWidth(460)
        info = QLabel(tr("La bobine « {label} » est utilisée par {motifs} dans {libraries}. "
                         "Vous pouvez la remplacer par une autre bobine dans ces motifs, ou la supprimer : "
                         "les parties concernées reprendront alors la couleur du fichier.",
                         label=spool.label, motifs=trn(n_patterns, "{n} motif", "{n} motifs"),
                         libraries=trn(n_libraries, "{n} bibliothèque", "{n} bibliothèques")))
        info.setWordWrap(True)
        self.combo = QComboBox()
        border = tokens_for(self).control_border
        self.combo.addItem(tr("Supprimer sans remplacer"), None)
        for o in others:
            self.combo.addItem(swatch_icon(o.rgb, 16, border), tr("Remplacer par : {label}", label=o.label), o.id)
        if others:
            self.combo.setCurrentIndex(1)
        style.name(self.combo, tr("Bobine de remplacement"))
        self.ok_btn = QPushButton(tr("Supprimer"))
        cancel = QPushButton(tr("Annuler"))
        cancel.setDefault(True)
        self.ok_btn.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(cancel)
        bottom.addWidget(self.ok_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        lay.addWidget(self.combo)
        lay.addLayout(bottom)
        popin.embed(self)

    def replacement(self) -> str | None:
        return self.combo.currentData()
