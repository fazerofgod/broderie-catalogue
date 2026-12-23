"""Réglages › Général : apparence, démarrage, mises à jour."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QLabel, QProgressBar, QVBoxLayout, QWidget

from core import changelog, mail_share, version
from core.i18n import tr
from ui import style
from ui.theme.controller import JOUR
from ui.update_service import CHANNELS, UpdateService
from ui.widgets.fit_list import FitText
from ui.widgets.settings.base import SettingsPage, button, row
from ui.widgets.switch import Switch

_UPD_KW = "github release télécharger installer bêta stable canal notes ignorer"


def channel_labels() -> dict:
    return {"stable": tr("Stable"), "beta": tr("Bêta (versions de test)")}


def dev_note_text() -> str:
    return tr("Application lancée depuis les sources : l'installation automatique n'est pas disponible. "
              "Relancez le build (packaging/build_app.sh) pour obtenir la nouvelle version.")


def _mb(n: int) -> str:
    return tr("{size} Mo", size=f"{n / 1024 / 1024:.1f}")


class UpdateWidget(QWidget):
    """Mises à jour GitHub : vérification, notes de version, téléchargement, installation."""

    def __init__(self, service: UpdateService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = u = service
        self.no_check_switch = Switch(tr("Ne pas vérifier les nouvelles versions"))
        style.name(self.no_check_switch, tr("Ne pas vérifier les nouvelles versions"),
                   tr("Désactive la vérification silencieuse faite à chaque lancement"))
        self.no_check_switch.setChecked(not u.auto_check)
        self.no_check_switch.toggled.connect(lambda on: u.set_auto_check(not on))
        self.channel_box = QComboBox()
        style.name(self.channel_box, tr("Canal des mises à jour"))
        for c in CHANNELS:
            self.channel_box.addItem(channel_labels()[c], c)
        self.channel_box.setCurrentIndex(self.channel_box.findData(u.channel))
        self.channel_box.currentIndexChanged.connect(lambda _i: u.set_channel(self.channel_box.currentData()))
        self.version_label = QLabel()
        self.version_label.setProperty("role", "tagbadge")         # pastille : verte à jour, orange si mise à jour
        style.name(self.version_label, tr("Version installée"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, tr("État des mises à jour"))
        self.notes = FitText()                          # la hauteur suit les notes (la page défile déjà)
        self.notes.setReadOnly(True)
        style.name(self.notes, tr("Notes de version"))
        self.bar = QProgressBar()
        style.name(self.bar, tr("Progression du téléchargement"))
        self.check_btn = button(tr("Vérifier maintenant"), u.check_now)
        self.test_switch = Switch(tr("Simuler une version"))
        self.test_switch.setToolTip(tr("Fait croire à l'application qu'elle est dans une ancienne version, pour "
                                       "tester la mise à jour."))
        self.test_box = QComboBox()                      # versions publiées (CHANGELOG), visible seulement si activé
        style.name(self.test_box, tr("Version à simuler"))
        real = version.current_version()
        for v in dict.fromkeys([u.test_version or "", *(r.version for r in changelog.load())]):
            if v and v != real:
                self.test_box.addItem(v)
        self.test_box.setCurrentIndex(max(self.test_box.findText(u.test_version or ""), 0))
        self.test_switch.setChecked(u.test_version is not None)
        self.test_switch.setEnabled(self.test_box.count() > 0)
        self.test_box.setVisible(self.test_switch.isChecked())
        self.test_switch.toggled.connect(self._simulate)
        self.test_box.currentTextChanged.connect(lambda _v: self._simulate(self.test_switch.isChecked()))
        self.download_btn = button(tr("Mettre à jour"), lambda: u.update_now())     # un clic : télécharge, installe, relance
        self.install_btn = button(tr("Installer et relancer"), u.install_and_restart)  # reprise après un échec d'installation
        self.install_btn.setProperty("role", "primary")
        self.image_btn = button(tr("Ouvrir l'image d'installation"), u.open_installer_image)
        self.image_btn.setVisible(False)                 # proposé seulement après un échec d'installation
        self.page_btn = button(tr("Ouvrir la page de la version"), self._open_page)
        self.cancel_btn = button(tr("Annuler le téléchargement"), u.cancel)
        self.skip_btn = button(tr("Ignorer cette version"), self._skip)
        self.dev_note = style.secondary_label(dev_note_text())
        self.dev_note.setVisible(False)                  # seulement si l'installation automatique est impossible
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.no_check_switch)
        lay.addLayout(row(QLabel(tr("Canal")), self.channel_box))
        lay.addWidget(self.version_label, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(row(self.check_btn, self.download_btn, self.install_btn, self.page_btn, self.cancel_btn))
        lay.addLayout(row(self.image_btn, self.skip_btn))
        lay.addLayout(row(self.test_switch, self.test_box))
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addWidget(self.notes)
        lay.addWidget(self.dev_note)
        u.available.connect(lambda _i: self.refresh())
        u.up_to_date.connect(lambda: self._say(tr("Vous utilisez la dernière version.")))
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
        self.status.setText(tr("Téléchargement : {done} sur {total}", done=_mb(done), total=_mb(total)) if total
                            else tr("Téléchargement : {done}", done=_mb(done)))

    def _open_page(self) -> None:
        if self.service.info is not None and self.service.info.html_url:
            QDesktopServices.openUrl(QUrl(self.service.info.html_url))

    def _simulate(self, on: bool) -> None:
        self.test_box.setVisible(on)
        self.service.set_test_version(self.test_box.currentText() if on else None)
        self.status.clear()
        self.refresh()

    def _skip(self) -> None:
        self.service.skip_version()
        self.refresh()

    def refresh(self) -> None:
        u = self.service
        info, busy, state = u.info, u.busy, u.state
        when = time.strftime('%d/%m/%Y %H:%M', time.localtime(u.last_check)) if u.last_check else ""
        v = tr("{v} (simulée)", v=u.current_version) if u.test_version else u.current_version
        self.version_label.setText(tr("Version installée : {v} · dernière vérification : {when}", v=v,
                                      when=when) if when else tr("Version installée : {v}", v=v))
        tone = "warn" if info is not None and info.version != u.skipped_version else "ok" if u.last_check else ""
        if self.version_label.property("tone") != tone:
            self.version_label.setProperty("tone", tone)
            self.version_label.style().unpolish(self.version_label)
            self.version_label.style().polish(self.version_label)
        self.check_btn.setEnabled(not busy)
        auto = u.can_auto(info)
        self.download_btn.setVisible(auto and state == "idle")
        self.page_btn.setVisible(info is not None and bool(info.html_url) and not auto)    # pas d'installation automatique possible
        self.dev_note.setVisible(info is not None and not auto and not u.frozen)
        self.install_btn.setVisible(auto and state in ("ready", "installing"))
        self.install_btn.setEnabled(state == "ready")
        self.cancel_btn.setVisible(state == "downloading")
        self.bar.setVisible(state == "downloading")
        self.skip_btn.setVisible(info is not None)
        self.skip_btn.setEnabled(info is not None and info.version != u.skipped_version)
        self.notes.setVisible(info is not None)
        if state == "checking":
            self.status.setText(tr("Vérification en cours…"))
        elif info is not None:
            self.status.setText(tr("Version {v} disponible (bêta).", v=info.version) if info.prerelease
                                else tr("Version {v} disponible.", v=info.version))
            self.notes.setPlainText(info.notes or tr("Pas de notes de version."))
        elif state == "idle" and not self.status.text():
            self.status.setText(tr("Aucune vérification effectuée depuis l'ouverture."))

    def reset(self) -> None:
        self.no_check_switch.setChecked(False)
        self.channel_box.setCurrentIndex(self.channel_box.findData("stable"))


class ShareOptions(QWidget):
    """Messagerie utilisée par « Envoyer par e-mail » (menu du clic droit sur un motif)."""

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.mail_box = QComboBox()
        style.name(self.mail_box, tr("Messagerie pour « Envoyer par e-mail »"))
        for key, label in mail_share.mail_app_labels().items():
            self.mail_box.addItem(label, key)
        self.mail_box.setCurrentIndex(self.mail_box.findData(mail_share.mail_app(ctx.settings)))
        self.mail_box.currentIndexChanged.connect(lambda _i: ctx.settings.set(mail_share.KEY_MAIL_APP, self.mail_box.currentData()))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(row(QLabel(tr("Messagerie")), self.mail_box))
        lay.addWidget(style.secondary_label(tr("Dans le navigateur, le message s'ouvre avec son objet ; le Finder montre les "
                                               "fichiers du motif, à glisser dans le message.")))

    def reset(self) -> None:
        self.mail_box.setCurrentIndex(self.mail_box.findData(mail_share.MAIL))


def build(ctx, gs, update: UpdateService, theme=None) -> SettingsPage:
    def reset() -> None:
        if theme is not None:
            theme.set_mode(JOUR)
        gs.startup_switch.setChecked(True)
        if gs.deps_auto_switch.isEnabled():
            gs.deps_auto_switch.setChecked(True)
        page.updates.reset()
        page.share.reset()

    page = SettingsPage("general", tr("Général"), "settings", reset)
    page.group(tr("Apparence"))
    page.add(gs.sections["Apparence"], tr("Thème"), "jour nuit auto sombre clair mode apparence macOS")
    page.group(tr("Langue"))
    page.add(gs.sections["Langue"], tr("Langue"), "langue interface français anglais english traduction automatique")
    page.group(tr("Démarrage"))
    page.add(gs.sections["Démarrage"], tr("Démarrage"), "écran d'état lancement composants installation automatique")
    page.group(tr("Partage"))
    page.share = ShareOptions(ctx)
    page.add(page.share, tr("Partage"), "e-mail mail messagerie gmail outlook airdrop envoyer partager navigateur")
    page.group(tr("Mises à jour"))
    page.updates = UpdateWidget(update)
    page.add(page.updates, tr("Mises à jour"), f"version {version.__version__} {_UPD_KW} {tr(_UPD_KW)}", key="updates")
    return page.finish()
