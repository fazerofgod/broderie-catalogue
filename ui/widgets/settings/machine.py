"""Réglages › Machine : machine, mes cerceaux, envoi, temps de broderie."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout,
                               QWidget)

from core import design_check, hoops
from core.i18n import tr
from ui import style
from ui.widgets.color_step import KEY_COLORS_STEP
from ui.widgets.machine_card import KEY_IMAGE
from ui.widgets.send_dialog import KEY_LONG, KEY_REVIEW
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch


class HoopsWidget(QWidget):
    """Cerceaux du profil machine (cases « possédé »), cerceaux personnalisés (ajout/suppression), réinitialisation."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.checks: dict[str, QCheckBox] = {}
        self.list_box = QVBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("Nom du cerceau"))
        style.name(self.name_edit, tr("Nom du cerceau personnalisé"))
        self.w_spin, self.h_spin = QDoubleSpinBox(), QDoubleSpinBox()
        for sp, label in ((self.w_spin, tr("Largeur")), (self.h_spin, tr("Hauteur"))):
            sp.setRange(0, hoops.MAX_MM)
            sp.setDecimals(1)
            sp.setSuffix(" mm")
            style.name(sp, tr("{label} de la zone de broderie en millimètres", label=label))
        self.add_btn = button(tr("Ajouter"), self.add_custom, tr("Ajouter le cerceau personnalisé"))
        self.reset_btn = button(tr("Réinitialiser les cerceaux"), self.reset, tr("Réinitialiser Mes cerceaux"))
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        style.name(self.feedback, tr("Message sur les cerceaux"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label(tr("Cochez les cerceaux que vous possédez : l'envoi, les alertes et les "
                                                "corrections ne proposent que ceux-là.")))
        lay.addLayout(self.list_box)
        lay.addWidget(QLabel(tr("Ajouter un cerceau (zone de broderie)")))
        lay.addLayout(row(self.name_edit, self.w_spin, QLabel("×"), self.h_spin, self.add_btn))
        lay.addWidget(self.feedback)
        lay.addLayout(row(self.reset_btn))
        self.refresh()

    def refresh(self) -> None:
        while self.list_box.count():
            it = self.list_box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                while it.layout().count():
                    w = it.layout().takeAt(0).widget()
                    if w:
                        w.deleteLater()
        self.checks.clear()
        for info in hoops.catalogue(self._ctx.settings):
            h = info.hoop
            c = QCheckBox(f"{h.name} — {h.width_mm:g} × {h.height_mm:g} mm" + (tr(" (personnalisé)") if info.custom else ""))
            style.name(c, tr("Cerceau possédé : {name}", name=h.name))
            c.setChecked(info.owned)
            c.toggled.connect(self._owned_changed)
            self.checks[h.name] = c
            if info.custom:
                rm = button(tr("Supprimer"), lambda _c=False, n=h.name: self.remove_custom(n),
                            tr("Supprimer le cerceau {name}", name=h.name))
                self.list_box.addLayout(row(c, rm))
            else:
                self.list_box.addWidget(c)

    def _owned_changed(self, _on: bool) -> None:
        hoops.set_owned([n for n, c in self.checks.items() if c.isChecked()], self._ctx.settings)
        self.feedback.setText("" if any(c.isChecked() for c in self.checks.values()) else
                              tr("Aucun cerceau coché : tous ceux de la machine restent proposés."))

    def add_custom(self) -> bool:
        err = hoops.add_custom(self.name_edit.text(), self.w_spin.value(), self.h_spin.value(), self._ctx.settings)
        self.feedback.setText(err or tr("Cerceau ajouté."))
        if err is None:
            self.name_edit.clear()
            self.w_spin.setValue(0)
            self.h_spin.setValue(0)
            self.refresh()
        return err is None

    def remove_custom(self, name: str) -> None:
        hoops.remove_custom(name, self._ctx.settings)
        self.refresh()

    def reset(self, keep_custom: bool = False) -> None:
        hoops.reset(self._ctx.settings, keep_custom)
        self.feedback.setText("")
        self.refresh()


class SendOptions(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        st = ctx.settings
        self.colors_switch = Switch(tr("Proposer l'étape « Définition des couleurs » à chaque envoi"))
        style.name(self.colors_switch, tr("Proposer l'étape de définition des couleurs à chaque envoi"))
        self.colors_switch.setChecked(bool(st.get(KEY_COLORS_STEP, True)))
        self.colors_switch.toggled.connect(lambda on: st.set(KEY_COLORS_STEP, bool(on)))
        self.review_switch = Switch(tr("Relire le fichier avant l'envoi"))
        style.name(self.review_switch, tr("Relire le fichier avant l'envoi"))
        self.review_switch.setChecked(bool(st.get(KEY_REVIEW, True)))
        self.review_switch.toggled.connect(lambda on: st.set(KEY_REVIEW, bool(on)))
        self.long_switch = Switch(tr("Noms longs par défaut (32 caractères au lieu de 8.3)"))
        style.name(self.long_switch, tr("Noms longs par défaut à l'envoi"))
        self.long_switch.setChecked(bool(st.get(KEY_LONG, False)))
        self.long_switch.toggled.connect(lambda on: st.set(KEY_LONG, bool(on)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.colors_switch)
        lay.addWidget(self.review_switch)
        lay.addWidget(self.long_switch)

    def reset(self) -> None:
        self.colors_switch.setChecked(True)
        self.review_switch.setChecked(True)
        self.long_switch.setChecked(False)


class TimingOptions(QWidget):
    """Temps de broderie : vitesse, changement de fil, coupe ; appliqué aussitôt (design_check.set_timing)."""
    changed = Signal()

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._st = ctx.settings
        t = design_check.timing_from(self._st)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        self._spins = []
        for (key, attr, lo, hi), label, value in zip(
                design_check._TIMING_KEYS,
                (tr("Vitesse de broderie (points/min)"), tr("Changement de fil (s)"), tr("Coupe (s)")),
                (t.spm, t.color_change_s, t.trim_s)):
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(round(value))
            style.name(sp, label)
            sp.valueChanged.connect(lambda v, k=key: self._set(k, v))
            form.addRow(label, sp)
            self._spins.append(sp)
        self.speed_spin, self.change_spin, self.trim_spin = self._spins
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label(tr("Sert à estimer la durée de chaque motif.")))
        lay.addLayout(form)

    def _set(self, key: str, value: int) -> None:
        self._st.set(key, int(value))
        design_check.set_timing(design_check.timing_from(self._st))
        self.changed.emit()

    def reset(self) -> None:
        d = design_check.Timing()
        for sp, v in zip(self._spins, (d.spm, d.color_change_s, d.trim_s)):
            sp.setValue(round(v))


def build(ctx, gs) -> SettingsPage:
    def reset() -> None:
        gs.format_box.setCurrentIndex(gs.format_box.findData("exp"))
        ctx.settings.set(KEY_IMAGE, None)
        gs._sync_image()
        gs.machine_image_changed.emit()
        page.hoops.reset(keep_custom=True)
        page.send.reset()
        page.timing.reset()

    page = SettingsPage("machine", tr("Machine"), "usb", reset)
    page.group(tr("Machine"))
    page.add(gs.sections["Machine"], tr("Machine"), "format de fichier image illustration exp bernina")
    page.group(tr("Mes cerceaux"))
    page.hoops = HoopsWidget(ctx)
    page.add(page.hoops, tr("Mes cerceaux"), "cerceau cadre possédé personnalisé dimensions largeur hauteur mm",
             key="hoops")
    page.group(tr("Envoi"))
    page.send = SendOptions(ctx)
    page.add(page.send, tr("Envoi"), "étape couleurs noms longs 8.3 envoyer machine")
    page.group(tr("Temps de broderie"))
    page.timing = TimingOptions(ctx)
    page.timing.changed.connect(gs.timing_changed)
    page.add(page.timing, tr("Temps de broderie"), "durée temps vitesse points minute coupe changement fil")
    return page.finish()
