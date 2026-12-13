"""Fiche d'une bobine du stock (panneau Propriétés, vue « Couleurs ») : aperçu, références, équivalents, stock."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr
from core.i18n import language, tr, trn
from core import nuancier, spools
from core.repos.spool_map import spool_usage
from core.textutil import fold_text
from ui import dialogs, style
from ui.theme import icons, tokens as tk
from ui.widgets.color_model import hex_rgb, tokens_for
from ui.widgets.nuancier.detail import qty_label
from ui.widgets.nuancier.drawer import KEY_TEXTURE
from ui.widgets.nuancier.sheet import not_available
from ui.widgets.nuancier.swatch import Swatch

def empty_text() -> str:
    return tr("Aucune bobine à afficher : vous n'avez pas encore ajouté de bobines.")


def pick_text() -> str:
    return tr("Sélectionnez une bobine pour voir sa fiche.")


def length_hint() -> str:
    return tr("Indiquez la longueur d'une bobine pour suivre le métrage")


def new_tip() -> str:
    return tr("Remet à zéro le fil consommé : la bobine entamée redevient neuve. "
                 "Le nombre de bobines ne change pas.")


MAX_OTHERS = 8
FIELD_MIN_W = 104                   # champs de stock : largeur minimale (valeur + unité lisibles)


def fmt_m(x: float) -> str:
    s = f"{round(x):,}"
    return s.replace(",", " ") if language() == "fr" else s


class SpoolSheet(QWidget):
    changed = Signal()                  # le stock a été modifié (la carte doit être rafraîchie)
    message = Signal(str)

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._id: str | None = None
        self._loading = False
        self._t: tk.Tokens | None = None
        self.empty_lbl = style.secondary_label(empty_text())
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body = QWidget()
        # --- identité
        self.big = Swatch(96, 14)
        self.big.stretch(160)
        self.name_lbl = QLabel()
        self.name_lbl.setProperty("role", "title")
        self.name_lbl.setWordWrap(True)
        self.meta_lbl = QLabel()
        self.meta_lbl.setProperty("role", "secondary")
        self.meta_lbl.setWordWrap(True)
        self.extra_lbl = QLabel()                   # détails du nuancier (seulement s'ils existent)
        self.extra_lbl.setProperty("role", "secondary")
        self.extra_lbl.setWordWrap(True)
        hex_key = QLabel("HEX")
        hex_key.setProperty("role", "secondary")
        self.hex_lbl = QLabel()
        self.hex_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_btn = QToolButton()
        self.copy_btn.setToolTip(tr("Copier le code HEX"))
        style.name(self.copy_btn, tr("Copier le code HEX"))
        self.copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.hex_lbl.text()))
        hexrow = QHBoxLayout()
        hexrow.addWidget(hex_key)
        hexrow.addWidget(self.hex_lbl)
        hexrow.addStretch(1)
        hexrow.addWidget(self.copy_btn)
        # --- équivalents
        dmc_title = QLabel(tr("Équivalent DMC"))
        dmc_title.setProperty("role", "secondary")
        self.dmc_lbl = QLabel()
        self.dmc_lbl.setWordWrap(True)
        self.others_btn = QPushButton(tr("Autres marques…"))
        self.others_btn.setProperty("role", "link")
        self.others_btn.setCheckable(True)
        style.name(self.others_btn, tr("Afficher les équivalents des autres marques"))
        self.others_btn.toggled.connect(self._others_toggled)
        self.others_box = QWidget()
        self.others_lay = QVBoxLayout(self.others_box)
        self.others_lay.setContentsMargins(0, 0, 0, 0)
        self.others_lay.setSpacing(4)
        self.others_box.hide()
        self.dmc_card = QFrame()
        self.dmc_card.setProperty("role", "nuchip")
        dl = QVBoxLayout(self.dmc_card)
        dl.setContentsMargins(12, 8, 12, 8)
        dl.setSpacing(2)
        for w in (dmc_title, self.dmc_lbl):
            dl.addWidget(w)
        dl.addWidget(self.others_btn, 0, Qt.AlignmentFlag.AlignLeft)
        dl.addWidget(self.others_box)
        # --- conditionnement du nuancier
        self.spool_vals: dict[str, QLabel] = {}
        self.spool_box = QWidget()
        grid = QGridLayout(self.spool_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(4)
        for i, key in enumerate((tr("Fibre"), tr("Brins"), tr("Conditionnement"))):
            k = QLabel(key)
            k.setProperty("role", "secondary")
            v = self.spool_vals[key] = QLabel()
            grid.addWidget(k, i, 0)
            grid.addWidget(v, i, 1)
        grid.setColumnStretch(1, 1)
        # --- stock
        stock_title = QLabel(tr("Stock"))
        stock_title.setProperty("role", "caption")
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 999)
        self.qty_spin.setSuffix(tr(" bobine"))
        self.qty_spin.valueChanged.connect(lambda v: self.qty_spin.setSuffix(tr(" bobine") if v < 2 else tr(" bobines")))
        self.qty_spin.setKeyboardTracking(False)
        style.name(self.qty_spin, tr("Nombre de bobines"))
        self.length_spin = QDoubleSpinBox()
        self.length_spin.setRange(0, 100_000)
        self.length_spin.setDecimals(1)
        self.length_spin.setSuffix(" m")
        self.length_spin.setSpecialValueText(tr("Inconnue"))
        self.length_spin.setKeyboardTracking(False)
        style.name(self.length_spin, tr("Longueur d'une bobine neuve en mètres"))
        self.left_spin = QDoubleSpinBox()
        self.left_spin.setDecimals(1)
        self.left_spin.setSuffix(" m")
        self.left_spin.setKeyboardTracking(False)
        style.name(self.left_spin, tr("Métrage restant sur la bobine entamée"))
        self.remaining_lbl = QLabel()
        self.remaining_lbl.setProperty("role", "strong")
        self.remaining_lbl.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFixedHeight(6)
        self.progress.setTextVisible(False)
        self.new_btn = QPushButton(tr("Bobine neuve"))
        self.new_btn.setToolTip(new_tip())
        style.name(self.new_btn, tr("Bobine neuve"), new_tip())
        form = QFormLayout()                        # libellés au-dessus des champs dès que le panneau est étroit
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)
        self.length_key, self.left_key = QLabel(tr("Longueur d'une bobine neuve")), QLabel(tr("Restant sur la bobine entamée"))
        for lab, w in ((QLabel(tr("Nombre de bobines")), self.qty_spin),
                       (self.length_key, self.length_spin), (self.left_key, self.left_spin)):
            lab.setProperty("role", "secondary")
            lab.setWordWrap(True)
            w.setMinimumWidth(FIELD_MIN_W)          # le champ se réduit (le suffixe d'unité reste visible)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            form.addRow(lab, w)
        self.form = form
        self.new_row = QHBoxLayout()
        self.new_row.addWidget(self.new_btn)
        self.new_row.addStretch(1)
        self.qty_spin.valueChanged.connect(lambda v: self._update(qty=int(v)))
        self.length_spin.valueChanged.connect(lambda v: self._update(length_m=float(v) or None))
        self.left_spin.valueChanged.connect(self._left_edited)
        self.new_btn.clicked.connect(lambda: self._update(used_m=0.0))
        # --- retrait
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setProperty("role", "rule")
        self.remove_btn = QPushButton(tr("Retirer de mes bobines"))
        self.remove_btn.setProperty("role", "danger")
        style.name(self.remove_btn, tr("Retirer cette bobine de mes bobines"))
        self.remove_btn.clicked.connect(self.remove)
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        for w in (self.big, self.name_lbl, self.meta_lbl, self.extra_lbl):
            lay.addWidget(w)
        lay.addLayout(hexrow)
        lay.addWidget(self.dmc_card)
        lay.addWidget(self.spool_box)
        lay.addWidget(stock_title)
        lay.addWidget(self.remaining_lbl)
        lay.addWidget(self.progress)
        lay.addLayout(form)
        lay.addLayout(self.new_row)
        lay.addSpacing(6)
        lay.addWidget(rule)
        lay.addWidget(self.remove_btn)
        lay.addStretch(1)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.empty_lbl)
        root.addWidget(self.body)
        self.show_spool(None)

    @property
    def store(self) -> spools.SpoolStore:
        return spools.get_store()

    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = t
        self.copy_btn.setIcon(icons.icon("copy", t, 16))

    # --- affichage ---------------------------------------------------------------------------------
    def show_spool(self, spool_id: str | None) -> None:
        sp = self.store.get(spool_id)
        self._id = sp.id if sp else None
        self.body.setVisible(sp is not None)
        self.empty_lbl.setVisible(sp is None)
        if sp is None:
            self.empty_lbl.setText(pick_text() if len(self.store) else empty_text())
            return
        self._load(sp)

    def _load(self, sp: spools.Spool) -> None:
        self._loading = True
        self.copy_btn.setIcon(icons.icon("copy", self._t or tokens_for(self), 16))
        self.big.set_color(hex_rgb(sp.rgb))
        self.big.set_texture(bool(self._ctx.settings.get(KEY_TEXTURE, True)))
        self.name_lbl.setText(sp.name or sp.label)
        self.meta_lbl.setText(" · ".join(x for x in (sp.brand, tr("Réf. {ref}", ref=sp.ref) if sp.ref else "") if x))
        self.meta_lbl.setVisible(bool(self.meta_lbl.text()))
        self.hex_lbl.setText(sp.hex)
        hit = nuancier.find_entry(sp.brand, sp.ref) if sp.brand and sp.ref else None
        details = (hit[1].get("details") or {}) if hit else {}
        self.extra_lbl.setText("\n".join(tr("{key} : {value}", key=k, value=v) for k, v in details.items()))
        self.extra_lbl.setVisible(bool(details))
        self.spool_box.setVisible(hit is not None)
        if hit:
            for key, val in nuancier.spool_rows(*hit):
                self.spool_vals[key].setText(val)
        self._load_equivalents(sp, hit[1] if hit else None)
        self.qty_spin.setValue(sp.qty)
        self.length_spin.setValue(sp.length_m or 0.0)
        self._load_stock(sp)
        self._loading = False

    def _load_equivalents(self, sp: spools.Spool, color: dict | None) -> None:
        found = nuancier.equivalents(sp.rgb, exclude_brand=sp.brand, k=1)
        is_dmc = fold_text(sp.brand) == "dmc"
        self.dmc_card.setVisible(not is_dmc)
        dmc = (color or {}).get("dmc_equivalent")
        if not dmc:
            dmc = next((f"DMC {c['code']} — {c['name']}" for b, c, _de in found if fold_text(b) == "dmc"), None)
        self.dmc_lbl.setText(dmc or not_available())
        while self.others_lay.count():
            self.others_lay.takeAt(0).widget().deleteLater()
        for b, c, de in found[:MAX_OTHERS]:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            sw = Swatch(16, 4)
            sw.set_color(c["hex"])
            lab = QLabel(f"{b} · {c['code']} · {c['name']} · ΔE {de:.1f}")
            lab.setWordWrap(True)
            rl.addWidget(sw)
            rl.addWidget(lab, 1)
            self.others_lay.addWidget(row)
        self.others_btn.setVisible(bool(found))
        self.others_btn.setChecked(False)
        self.others_box.setVisible(False)

    def _others_toggled(self, on: bool) -> None:
        self.others_btn.setText(tr("Masquer les autres marques") if on else tr("Autres marques…"))
        self.others_box.setVisible(on)

    def _load_stock(self, sp: spools.Spool) -> None:
        known = sp.length_m is not None
        for w in (self.left_key, self.left_spin, self.progress, self.new_btn):
            w.setVisible(known)
        if not known:
            self.remaining_lbl.setText(length_hint())
            return
        self.remaining_lbl.setText(tr("{m} m restants · {qty}", m=fmt_m(sp.remaining_m), qty=qty_label(sp.qty)))
        cur = max(0.0, sp.length_m - sp.used_m)
        self.left_spin.setRange(0, sp.length_m)
        self.left_spin.setValue(cur)
        self.progress.setValue(round(1000 * cur / sp.length_m) if sp.length_m else 0)
        self.new_btn.setEnabled(sp.used_m > 0)

    # --- modifications ---------------------------------------------------------------------------------
    def _update(self, **changes) -> None:
        if self._loading or self._id is None:
            return
        try:
            sp = self.store.update(self._id, **changes)
        except spools.SpoolError as exc:
            self.message.emit(str(exc))
            return
        self._loading = True
        self._load_stock(sp)
        self._loading = False
        self.changed.emit()

    def _left_edited(self, v: float) -> None:
        sp = self.store.get(self._id)
        if sp is not None and sp.length_m is not None and not self._loading:
            self._update(used_m=max(0.0, sp.length_m - float(v)))

    def remove(self) -> bool:
        sp = self.store.get(self._id)
        if sp is None:
            return False
        use = spool_usage([sp.id], getattr(self._ctx, "db", None))[0][sp.id]      # toutes les bibliothèques
        if use.patterns and not dialogs.confirm(
                self, tr("Retirer de mes bobines"),
                tr("Cette bobine est utilisée par {motifs} dans {libraries}. La retirer quand même ?",
                   motifs=trn(use.patterns, "{n} motif", "{n} motifs"),
                   libraries=trn(use.libraries, "{n} bibliothèque", "{n} bibliothèques")),
                tr("Les attributions de couleur de ces motifs seront perdues."), tr("Retirer")):
            return False
        self.store.delete(sp.id)
        self.message.emit(tr("{label} retirée de vos bobines", label=sp.label))
        self.changed.emit()
        return True
