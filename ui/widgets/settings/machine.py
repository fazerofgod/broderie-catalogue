"""Réglages › Machine & clé : machine, lien, Wi-Fi, mes cerceaux, envoi."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QLabel, QLineEdit, QVBoxLayout, QWidget)

from core import hoops
from ui import style
from ui.widgets.color_step import KEY_COLORS_STEP
from ui.widgets.machine_card import KEY_IMAGE
from ui.widgets.send_dialog import KEY_LONG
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
        self.name_edit.setPlaceholderText("Nom du cerceau")
        style.name(self.name_edit, "Nom du cerceau personnalisé")
        self.w_spin, self.h_spin = QDoubleSpinBox(), QDoubleSpinBox()
        for sp, label in ((self.w_spin, "Largeur"), (self.h_spin, "Hauteur")):
            sp.setRange(0, hoops.MAX_MM)
            sp.setDecimals(1)
            sp.setSuffix(" mm")
            style.name(sp, f"{label} de la zone de broderie en millimètres")
        self.add_btn = button("Ajouter", self.add_custom, "Ajouter le cerceau personnalisé")
        self.reset_btn = button("Réinitialiser les cerceaux", self.reset, "Réinitialiser Mes cerceaux")
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        style.name(self.feedback, "Message sur les cerceaux")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(style.secondary_label("Cochez les cerceaux que vous possédez : l'envoi, les alertes et les "
                                            "corrections ne proposent que ceux-là."))
        lay.addLayout(self.list_box)
        lay.addWidget(QLabel("Ajouter un cerceau (zone de broderie)"))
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
            c = QCheckBox(f"{h.name} — {h.width_mm:g} × {h.height_mm:g} mm" + (" (personnalisé)" if info.custom else ""))
            style.name(c, f"Cerceau possédé : {h.name}")
            c.setChecked(info.owned)
            c.toggled.connect(self._owned_changed)
            self.checks[h.name] = c
            if info.custom:
                rm = button("Supprimer", lambda _c=False, n=h.name: self.remove_custom(n), f"Supprimer le cerceau {h.name}")
                self.list_box.addLayout(row(c, rm))
            else:
                self.list_box.addWidget(c)

    def _owned_changed(self, _on: bool) -> None:
        hoops.set_owned([n for n, c in self.checks.items() if c.isChecked()], self._ctx.settings)
        self.feedback.setText("" if any(c.isChecked() for c in self.checks.values()) else
                              "Aucun cerceau coché : tous ceux de la machine restent proposés.")

    def add_custom(self) -> bool:
        err = hoops.add_custom(self.name_edit.text(), self.w_spin.value(), self.h_spin.value(), self._ctx.settings)
        self.feedback.setText(err or "Cerceau ajouté.")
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
        self.colors_switch = Switch("Proposer l'étape « Définition des couleurs » à chaque envoi")
        style.name(self.colors_switch, "Proposer l'étape de définition des couleurs à chaque envoi")
        self.colors_switch.setChecked(bool(st.get(KEY_COLORS_STEP, True)))
        self.colors_switch.toggled.connect(lambda on: st.set(KEY_COLORS_STEP, bool(on)))
        self.long_switch = Switch("Noms longs par défaut (32 caractères au lieu de 8.3)")
        style.name(self.long_switch, "Noms longs par défaut à l'envoi")
        self.long_switch.setChecked(bool(st.get(KEY_LONG, False)))
        self.long_switch.toggled.connect(lambda on: st.set(KEY_LONG, bool(on)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.colors_switch)
        lay.addWidget(self.long_switch)

    def reset(self) -> None:
        self.colors_switch.setChecked(True)
        self.long_switch.setChecked(False)


def build(ctx, gs, key, wifi) -> SettingsPage:
    def reset() -> None:
        gs.format_box.setCurrentIndex(gs.format_box.findData("exp"))
        ctx.settings.set(KEY_IMAGE, None)
        gs._sync_image()
        gs.machine_image_changed.emit()
        page.hoops.reset(keep_custom=True)
        page.send.reset()

    page = SettingsPage("machine", "Machine & clé", "usb", reset,
                        "La connexion à la clé et le réseau Wi-Fi enregistrés ne sont pas modifiés.")
    page.group("Machine")
    page.add(gs.sections["Machine"], "Machine", "format de fichier image illustration exp bernina")
    page.group("Lien avec la clé")
    page.add(key, "Lien avec la clé", "clé connexion adresse IP détection automatique simulateur bernina.local",
             key="link")
    page.group("Wi-Fi de la clé")
    page.add(wifi, "Wi-Fi de la clé", "wifi réseau ssid mot de passe 2,4 GHz", key="wifi")
    page.group("Mes cerceaux")
    page.hoops = HoopsWidget(ctx)
    page.add(page.hoops, "Mes cerceaux", "cerceau cadre possédé personnalisé dimensions largeur hauteur mm",
             key="hoops")
    page.group("Envoi")
    page.send = SendOptions(ctx)
    page.add(page.send, "Envoi", "étape couleurs noms longs 8.3 envoyer machine")
    return page.finish()
