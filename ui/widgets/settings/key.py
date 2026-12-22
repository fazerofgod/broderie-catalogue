"""Réglages › Clé : toutes les options de la clé (état, mise à jour, énergie, actions, maintenance, lien, Wi-Fi, dépôt libre)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from core import i18n
from core.contract import STORAGE_FLASH
from core.i18n import tr
from ui import dialogs, link as lk, style
from ui.widgets.key_actions import KeyActionsWidget
from ui.widgets.settings.key_energy import KeyEnergy
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch

KEY_DROP_WARNING_OFF = "key_drop_warning_off"


class KeyStatusCard(QWidget):
    """Fiche d'état : adresse, firmware, réseau, SD. Suit `ctx.dongle.state_changed`."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.state_label = QLabel()
        self.state_label.setProperty("role", "tagbadge")          # pastille d'état teintée (voir refresh)
        style.name(self.state_label, tr("État de la clé"))
        self.details = QLabel()
        self.details.setWordWrap(True)
        style.name(self.details, tr("Détails de la clé"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.state_label, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.details)
        ctx.dongle.state_changed.connect(self.refresh)
        ctx.key_update.changed.connect(self.refresh)
        self.refresh(ctx.dongle.state)

    def refresh(self, st=None) -> None:
        st = st if hasattr(st, "kind") else self._ctx.dongle.state
        self.state_label.setText(tr(st.label) + (tr(" (simulation)") if st.simulated else ""))
        tone = {"online": "ok", "busy": "ok", "offline": "warn"}.get(st.kind, "")
        if self.state_label.property("tone") != tone:
            self.state_label.setProperty("tone", tone)
            self.state_label.style().unpolish(self.state_label)
            self.state_label.style().polish(self.state_label)
        lines = [tr("Adresse : {addr}", addr=self._ctx.dongle.url.split('//', 1)[-1])] if self._ctx.dongle.url else []
        s = st.status
        if s is not None:
            lines.append(self._ctx.key_update.version_line
                         or tr("Logiciel : {fw}", fw=s.firmware or tr("inconnu")))
            net = tr("Réseau : {net}", net=s.network) + (f" · {s.ip}" if s.ip else "")
            lines.append(net + (tr(" · signal {rssi} dBm", rssi=s.rssi) if s.rssi is not None else ""))
            if s.sd.present and s.storage == STORAGE_FLASH:
                lines.append(tr("Mémoire interne : {free} sur {total} Mo", free=lk.space_text(s.sd.free),
                                total=round(s.sd.total / 1e6)))
            elif s.sd.present:
                total = f"{s.sd.total / 1e9:.1f}"
                lines.append(tr("Carte SD : {free} sur {total} Go", free=lk.space_text(s.sd.free),
                                total=total.replace(".", ",") if i18n.language() == "fr" else total))
            else:
                lines.append(tr("Carte SD : absente"))
        self.details.setText("\n".join(lines) or tr("Aucune clé reliée."))


class KeyUpdateRow(QWidget):
    """Version du logiciel, « Vérifier la connexion » et « Mettre à jour la clé… » (visible si une mise à jour existe)."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.label = QLabel()
        self.label.setWordWrap(True)
        style.name(self.label, tr("Version du logiciel de la clé"))
        self.check_btn = button(tr("Vérifier la connexion"), ctx.dongle.check_now)
        self.update_btn = button(tr("Mettre à jour la clé…"), ctx.key_update.request)     # MainWindow ouvre le dialogue
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.label)
        lay.addLayout(row(self.check_btn, self.update_btn))
        ctx.key_update.changed.connect(self.refresh)
        ctx.dongle.state_changed.connect(self.refresh)
        self.refresh()

    def refresh(self, *_a) -> None:
        ku = self._ctx.key_update
        self.label.setText(tr("Mise à jour disponible : {old} → {new}", old=ku.installed, new=ku.available)
                           if ku.pending and ku.online
                           else tr("Logiciel à jour ({v})", v=ku.installed) if ku.status is not None and not ku.pending
                           else ku.state_line)
        self.check_btn.setEnabled(self._ctx.dongle.url is not None)
        self.update_btn.setVisible(ku.offer)
        self.update_btn.setText(ku.button_label)
        self.update_btn.setEnabled(ku.offer and not self._ctx.sending and not self._ctx.key_busy)


class KeyActions(QWidget):
    """Dépôt libre (avertissement) et réinitialisation de la clé."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.warn_switch = Switch(tr("Prévenir avant un dépôt libre sur la clé"))
        style.name(self.warn_switch, tr("Prévenir avant un dépôt libre sur la clé"))
        self.warn_switch.setChecked(not ctx.settings.get(KEY_DROP_WARNING_OFF))
        self.warn_switch.toggled.connect(lambda on: ctx.settings.set(KEY_DROP_WARNING_OFF, None if on else True))
        self.reset_btn = button(tr("Réinitialiser la clé…"), self.forget, tr("Réinitialiser la clé"))
        self.reset_btn.setProperty("role", "danger")
        self.feedback = style.secondary_label()
        style.name(self.feedback, tr("Message sur la clé"))
        self.feedback.setVisible(False)                  # affiché au premier message
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.warn_switch)
        lay.addLayout(row(self.reset_btn))
        lay.addWidget(self.feedback)

    def forget(self) -> bool:
        if not dialogs.confirm(
                self, tr("Réinitialiser la clé"),
                tr("L'app oubliera cette clé pour refaire l'appairage. Le Wi-Fi mémorisé dans la clé n'est pas "
                   "effacé : maintenez le bouton BOOT 10 s sur la clé pour cela."), ok_text=tr("Réinitialiser")):
            return False
        if not self._ctx.forget_key():
            self.feedback.show()
            self.feedback.setText(tr("Un envoi est en cours."))
            return False
        self.feedback.show()
        self.feedback.setText(tr("Clé oubliée : vous pouvez en relier une nouvelle."))
        return True


def build(ctx, key, wifi, on_open_files=None) -> SettingsPage:
    page = SettingsPage("key", tr("Clé"), "usb")
    page.group(tr("État de la clé"))
    page.status = KeyStatusCard(ctx)
    page.add(page.status, tr("État de la clé"), "statut firmware réseau ip signal rssi carte sd espace libre adresse")
    page.update_row = KeyUpdateRow(ctx)
    page.add(page.update_row, tr("Logiciel de la clé"), "mise à jour version firmware logiciel vérifier connexion tester")
    page.group(tr("Lien avec la clé"))
    page.add(key, tr("Lien avec la clé"), "clé connexion adresse IP détection automatique simulateur bernina.local",
             key="link")
    page.group(tr("Wi-Fi de la clé"))
    page.add(wifi, tr("Wi-Fi de la clé"), "wifi réseau ssid mot de passe 2,4 GHz", key="wifi")
    page.group(tr("Énergie et écran"))
    page.energy = KeyEnergy(ctx)
    page.add(page.energy, tr("Énergie et écran"),
             "énergie écran veille luminosité préréglage réactif équilibré fraîcheur chauffe wifi processeur voyant "
             "puissance", key="energy")
    page.group(tr("Actions"))
    page.usage = KeyActionsWidget(ctx, "usage", with_delay=False, columns=3)
    if on_open_files is not None:
        page.usage.open_requested.connect(on_open_files)
    page.add(page.usage, tr("Actions sur la clé"), "réveiller veille maintenant délai écran allumer éteindre identifier "
             "clignote ouvrir contenu fichiers")
    page.group(tr("Maintenance"), tone="danger")
    page.maintenance = KeyActionsWidget(ctx, "maintenance", columns=3)
    page.add(page.maintenance, tr("Maintenance de la clé"), "redémarrer vider carte supprimer effacer réinitialiser wifi "
             "à distance")
    page.group(tr("Dépôt libre et réinitialisation"), tone="danger")
    page.actions = KeyActions(ctx)
    page.add(page.actions, tr("Dépôt libre et réinitialisation"),
             "prévenir avertissement dépôt glisser fichiers réinitialiser oublier appairage boot")
    return page.finish()
