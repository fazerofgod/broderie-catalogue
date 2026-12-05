"""Réglages › Général : apparence, démarrage, mises à jour."""
from __future__ import annotations

import time

from PySide6.QtWidgets import QComboBox, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout, QWidget

from core import version
from ui import style
from ui.theme.controller import AUTO
from ui.update_service import CHANNELS, UpdateService
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch

CHANNEL_LABELS = {"stable": "Stable", "beta": "Bêta (versions de test)"}
DEV_NOTE = ("Application lancée depuis les sources : l'installation automatique n'est pas disponible. "
            "Relancez le build (packaging/build_app.sh) pour obtenir la nouvelle version.")


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} Mo"


class UpdateWidget(QWidget):
    """Mises à jour GitHub : vérification, notes de version, téléchargement, installation."""

    def __init__(self, service: UpdateService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = u = service
        self.auto_switch = Switch("Rechercher automatiquement les mises à jour")
        style.name(self.auto_switch, "Rechercher automatiquement les mises à jour")
        self.auto_switch.setChecked(u.auto_check)
        self.auto_switch.toggled.connect(u.set_auto_check)
        self.channel_box = QComboBox()
        style.name(self.channel_box, "Canal des mises à jour")
        for c in CHANNELS:
            self.channel_box.addItem(CHANNEL_LABELS[c], c)
        self.channel_box.setCurrentIndex(self.channel_box.findData(u.channel))
        self.channel_box.currentIndexChanged.connect(lambda _i: u.set_channel(self.channel_box.currentData()))
        self.version_label = QLabel()
        style.name(self.version_label, "Version installée")
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, "État des mises à jour")
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(130)
        style.name(self.notes, "Notes de version")
        self.bar = QProgressBar()
        style.name(self.bar, "Progression du téléchargement")
        self.check_btn = button("Vérifier maintenant", u.check_now)
        self.download_btn = button("Télécharger", u.download)
        self.install_btn = button("Installer et relancer", u.install_and_restart)
        self.install_btn.setProperty("role", "primary")
        self.image_btn = button("Ouvrir l'image d'installation", u.open_installer_image)
        self.image_btn.setVisible(False)                 # proposé seulement après un échec d'installation
        self.cancel_btn = button("Annuler le téléchargement", u.cancel)
        self.skip_btn = button("Ignorer cette version", self._skip)
        self.dev_note = style.secondary_label(DEV_NOTE)
        self.dev_note.setVisible(not u.frozen)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.auto_switch)
        lay.addLayout(row(QLabel("Canal"), self.channel_box))
        lay.addWidget(self.version_label)
        lay.addLayout(row(self.check_btn, self.download_btn, self.install_btn, self.cancel_btn))
        lay.addLayout(row(self.image_btn, self.skip_btn))
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addWidget(self.notes)
        lay.addWidget(self.dev_note)
        u.available.connect(lambda _i: self.refresh())
        u.up_to_date.connect(lambda: self._say("Vous utilisez la dernière version."))
        u.failed.connect(lambda m: self._say(m, error=True))
        u.not_writable.connect(lambda m: self._say(m, error=True, image=True))
        u.ready.connect(lambda _i: self.refresh())
        u.progress.connect(self._progress)
        u.state_changed.connect(lambda _s: self.refresh())
        self.refresh()

    def _say(self, text: str, error: bool = False, image: bool = False) -> None:
        self.status.setText(text)
        self.status.setProperty("role", "error" if error else "secondary")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.image_btn.setVisible(image or self.service.downloaded_path is not None and not self.service.frozen)

    def _progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(total, 0))
        self.bar.setValue(done)
        self.status.setText(f"Téléchargement : {_mb(done)}" + (f" sur {_mb(total)}" if total else ""))

    def _skip(self) -> None:
        self.service.skip_version()
        self.refresh()

    def refresh(self) -> None:
        u = self.service
        info, busy, state = u.info, u.busy, u.state
        last = f" · dernière vérification : {time.strftime('%d/%m/%Y %H:%M', time.localtime(u.last_check))}" \
            if u.last_check else ""
        self.version_label.setText(f"Version installée : {u.current_version}{last}")
        self.check_btn.setEnabled(not busy)
        can_install = u.frozen
        self.download_btn.setVisible(info is not None and can_install and state in ("idle",))
        self.install_btn.setVisible(info is not None and can_install and state in ("ready", "installing"))
        self.install_btn.setEnabled(state == "ready")
        self.cancel_btn.setVisible(state == "downloading")
        self.bar.setVisible(state == "downloading")
        self.skip_btn.setVisible(info is not None)
        self.skip_btn.setEnabled(info is not None and info.version != u.skipped_version)
        self.notes.setVisible(info is not None)
        if state == "checking":
            self.status.setText("Vérification en cours…")
        elif info is not None:
            self.status.setText(f"Version {info.version} disponible"
                                + (" (bêta)" if info.prerelease else "") + ".")
            self.notes.setPlainText(info.notes or "Pas de notes de version.")
        elif state == "idle" and not self.status.text():
            self.status.setText("Aucune vérification effectuée depuis l'ouverture.")

    def reset(self) -> None:
        self.auto_switch.setChecked(True)
        self.channel_box.setCurrentIndex(self.channel_box.findData("stable"))


def build(ctx, gs, update: UpdateService, theme=None) -> SettingsPage:
    def reset() -> None:
        if theme is not None:
            theme.set_mode(AUTO)
        gs.startup_switch.setChecked(True)
        if gs.deps_auto_switch.isEnabled():
            gs.deps_auto_switch.setChecked(True)
        page.updates.reset()

    page = SettingsPage("general", "Général", "settings", reset)
    page.group("Apparence")
    page.add(gs.sections["Apparence"], "Thème", "jour nuit auto sombre clair mode apparence macOS")
    page.group("Démarrage")
    page.add(gs.sections["Démarrage"], "Démarrage", "écran d'état lancement composants installation automatique")
    page.group("Mises à jour")
    page.updates = UpdateWidget(update)
    page.add(page.updates, "Mises à jour", f"version {version.__version__} github release télécharger installer "
             "bêta stable canal notes ignorer", key="updates")
    return page.finish()
