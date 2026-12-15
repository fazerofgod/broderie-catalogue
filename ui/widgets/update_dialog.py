"""Fiche « Version X disponible » : notes de version groupées, téléchargement puis installation."""
from __future__ import annotations

from PySide6.QtCore import QDateTime, QLocale, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from core import changelog as cl
from core.i18n import tr
from ui import popin
from ui import style
from ui.theme.illustrations import logo


def _group_title(name: str) -> str:
    return {"Nouveautés": tr("Nouveautés"), "Améliorations": tr("Améliorations"),
            "Corrections": tr("Corrections")}.get(name, name)


def _label(text: str, role: str | None = None) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        lab.setProperty("role", role)
    return lab


class UpdateDialog(QDialog):
    """Non modale ; les signaux du service sont reliés à des méthodes liées (déconnexion automatique)."""

    def __init__(self, service, info, tokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service, self.info = service, info
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("Version {version} disponible", version=info.version))
        self.setMinimumSize(520, 460)
        head = QHBoxLayout()
        self.logo = QLabel()
        self.logo.setPixmap(logo(48, tokens))
        head.addWidget(self.logo)
        titles = QVBoxLayout()
        self.title = _label(tr("Version {version} disponible", version=info.version), "strong")
        sub = tr("Vous avez la version {current}", current=service.current_version)
        dt = QDateTime.fromString(info.published_at, Qt.DateFormat.ISODate)
        if info.published_at and dt.isValid():
            sub += " · " + QLocale().toString(dt.date(), QLocale.FormatType.ShortFormat)
        self.subtitle = style.secondary_label(sub)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)

        body = QWidget()
        self.body_layout = QVBoxLayout(body)
        self.groups = cl.group_notes(info.notes_md)
        for name, entries in self.groups:
            self.body_layout.addWidget(_label(_group_title(name), "section"))
            for e in entries:
                self.body_layout.addWidget(_label(e.title, "strong"))
                self.body_layout.addWidget(style.secondary_label(e.change or e.solution or e.problem))
        if not self.groups:
            self.body_layout.addWidget(_label(info.notes or tr("Pas de notes de version.")))
        self.body_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        style.name(scroll, tr("Notes de version"))

        self.bar = QProgressBar()
        self.bar.hide()
        self.status = _label("")
        self.status.hide()
        self.main_btn = QPushButton(tr("Mettre à jour"))
        self.main_btn.setProperty("role", "primary")
        self.main_btn.clicked.connect(self._main)
        self.page_btn = QPushButton(tr("Ouvrir la page de la version"))
        self.page_btn.clicked.connect(self._open_page)
        self.auto = service.can_auto(info)
        self.main_btn.setVisible(self.auto)
        self.page_btn.setVisible(not self.auto and bool(info.html_url))
        self.page_btn.setProperty("role", "primary" if not self.auto else "")
        self.later_btn = QPushButton(tr("Me le rappeler plus tard"))
        self.later_btn.clicked.connect(self.close)
        self.skip_btn = QPushButton(tr("Ignorer cette version"))
        self.skip_btn.clicked.connect(self._skip)
        btns = QHBoxLayout()
        btns.addWidget(self.skip_btn)
        btns.addStretch(1)
        btns.addWidget(self.later_btn)
        btns.addWidget(self.page_btn)
        btns.addWidget(self.main_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(head)
        lay.addWidget(scroll, 1)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addLayout(btns)

        service.progress.connect(self._progress)
        service.ready.connect(self._ready)
        service.failed.connect(self._failed)
        service.not_writable.connect(self._not_writable)
        service.state_changed.connect(self._state)
        theme = getattr(parent, "theme", None)
        if theme is not None:
            theme.changed.connect(self._recolor)         # méthode liée : déconnexion automatique
        # reprise de l'état du service (fiche rouverte pendant un téléchargement ou après celui-ci)
        if self.auto and service.info is not None and service.info.version == info.version:
            if service.state == "downloading":
                self.main_btn.setEnabled(False)
                self.bar.setRange(0, 0)
                self.bar.show()
            elif service.state == "ready" and service.downloaded_path is not None:
                self._ready(service.info)
            elif service.state == "installing":
                self._state("installing")
        popin.embed(self)

    def _recolor(self, *_a) -> None:
        self.logo.setPixmap(logo(48, self.parent().theme.tokens))

    def _say(self, text: str, error: bool = False) -> None:
        self.status.setText(text)
        self.status.setProperty("role", "error" if error else "secondary")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.show()

    def _main(self) -> None:
        """Un clic : téléchargement (progression), vérification, installation puis relance."""
        if not self.auto:
            return
        self.status.hide()
        if self.service.update_now(self.info):
            self.main_btn.setEnabled(False)
            self.bar.setRange(0, 0)
            self.bar.show()

    def _state(self, state: str) -> None:
        if state == "downloading":
            self._say(tr("Téléchargement de la mise à jour…"))
        elif state == "installing":
            self.main_btn.setEnabled(False)
            self.bar.setRange(0, 0)
            self.bar.show()
            self._say(tr("Installation… l'application va se fermer puis redémarrer."))

    def _open_page(self) -> None:
        if self.info.html_url:
            QDesktopServices.openUrl(QUrl(self.info.html_url))

    def _progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(total, 0))
        self.bar.setValue(done)

    def _ready(self, _info) -> None:
        self.bar.hide()
        self.main_btn.setEnabled(True)               # téléchargé sans installer (fiche rouverte) : un clic installe

    def _failed(self, message: str) -> None:
        self.bar.hide()
        self.main_btn.setEnabled(True)
        self.page_btn.setVisible(bool(self.info.html_url))  # repli : télécharger à la main depuis la release
        self._say(message, error=True)

    def _not_writable(self, message: str) -> None:
        self._failed(message)
        self.service.open_installer_image()          # installation manuelle depuis l'image disque

    def _skip(self) -> None:
        self.service.skip_version(self.info.version)
        self.close()
