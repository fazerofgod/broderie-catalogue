"""Widget Wi-Fi de la clé, partagé par l'assistant et les réglages. Le mot de passe n'est jamais conservé."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from core import contract as c
from core.i18n import tr
from core.key_client import DongleError
from ui import style
from core.discovery import DEFAULT_HOSTNAME
from ui.context import KEY_HOSTNAME, AppContext
from ui.dongle_service import DongleState


class WifiWidget(QWidget):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.sent = False

        self.sim_note = QLabel(tr("Mode simulation : rien n'est réellement configuré, la clé simulée "
                               "enregistre seulement la demande."))
        self.sim_note.setWordWrap(True)
        self.sim_note.setVisible(False)
        self.no_key = QLabel(tr("Aucune clé n'est connectée. Revenez à l'étape précédente ou passez "
                             "cette étape."))
        self.no_key.setWordWrap(True)

        self.ssid = QLineEdit()
        self.ssid.setPlaceholderText(tr("Nom du réseau"))
        style.name(self.ssid, tr("Nom du réseau Wi-Fi (SSID)"))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        style.name(self.password, tr("Mot de passe du réseau Wi-Fi"))
        self.password.setPlaceholderText(tr("Mot de passe"))
        self.show_pw = QCheckBox(tr("Afficher le mot de passe"))
        self.hostname = QLineEdit(ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME)
        style.name(self.hostname, tr("Nom de la clé sur le réseau"))
        self.validation = QLabel()
        self.validation.setWordWrap(True)
        style.name(self.validation, tr("Validation des champs"))
        self.warnings = style.secondary_label(tr(
            "Attention : la clé ne gère que les réseaux Wi-Fi 2,4 GHz. Le mot de passe est envoyé "
            "en clair (HTTP, sans chiffrement) sur votre réseau local ; il n'est ni enregistré ni "
            "journalisé."))
        self.send_btn = QPushButton(tr("Envoyer à la clé"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setVisible(False)
        style.name(self.bar, tr("Envoi de la configuration en cours"))
        self.result = QLabel()
        self.result.setWordWrap(True)
        style.name(self.result, tr("Résultat de l'envoi"))
        self.result.setVisible(False)                    # affiché au premier message (pas de ligne vide)

        form = QFormLayout()
        form.addRow(tr("Réseau (SSID) :"), self.ssid)
        form.addRow(tr("Mot de passe :"), self.password)
        form.addRow("", self.show_pw)
        form.addRow(tr("Nom de la clé :"), self.hostname)
        lay = QVBoxLayout(self)
        lay.addWidget(self.sim_note)
        lay.addWidget(self.no_key)
        lay.addLayout(form)
        lay.addWidget(self.validation)
        lay.addWidget(self.warnings)
        send_row = QHBoxLayout()
        send_row.addWidget(self.send_btn)
        send_row.addStretch(1)
        lay.addLayout(send_row)
        lay.addWidget(self.bar)
        lay.addWidget(self.result)
        lay.addStretch(1)

        self.show_pw.toggled.connect(self._toggle_pw)
        for e in (self.ssid, self.password, self.hostname):
            e.textChanged.connect(self._validate)
        self.send_btn.clicked.connect(self.send)
        ctx.dongle.state_changed.connect(self._on_state)
        ctx.dongle.state_changed.connect(self._reset_hostname)
        self._on_state(ctx.dongle.state)

    def refresh(self) -> None:
        self._on_state(self._ctx.dongle.state)

    def _toggle_pw(self, on: bool) -> None:
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)

    def _error(self) -> str | None:
        return c.validate_wifi(self.ssid.text(), self.password.text(), self.hostname.text().strip())

    def _validate(self) -> None:
        err = self._error()
        if not self.ssid.text():
            self.validation.setText(tr("Saisissez le nom du réseau (SSID)."))
        else:
            self.validation.setText(tr("À corriger : {err}", err=err) if err else tr("Les informations sont valides."))
        self._update_button()

    def _update_button(self) -> None:
        has_key = self._ctx.dongle.mode is not None
        self.no_key.setVisible(not has_key)
        self.send_btn.setEnabled(has_key and self._error() is None and not self.bar.isVisible())

    def _reset_hostname(self, st: DongleState) -> None:
        if st.kind == "unconfigured":            # clé oubliée : retour au nom par défaut
            self.hostname.setText(self._ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME)

    def _on_state(self, _st: DongleState | None = None) -> None:
        self.sim_note.setVisible(self._ctx.dongle.simulated)
        self._validate()

    # --- envoi ----------------------------------------------------------------
    def send(self) -> None:
        if self._error() is not None or self._ctx.dongle.mode is None:
            return
        ssid, password, host = self.ssid.text(), self.password.text(), self.hostname.text().strip()
        self._sent_host = host
        self.bar.setVisible(True)
        self.result.show()
        self.result.setText(tr("Envoi en cours…"))
        self._update_button()
        factory, url = self._ctx.dongle.factory, self._ctx.dongle.url

        def job(tc):
            client = factory(url)
            try:
                client.configure_wifi(ssid, password, host)
                for _ in range(3):                      # la clé peut redémarrer : on réessaie
                    if tc.cancelled:
                        break
                    try:
                        return client.status()
                    except DongleError:
                        tc.cancel.wait(1.0)
                return None
            finally:
                client.close()

        self._ctx.runner.submit(job, key="wifi-send", on_result=self._sent, on_error=self._failed,
                                on_finished=self._finished)

    def _sent(self, status) -> None:
        self.sent = True
        self._ctx.settings.set(KEY_HOSTNAME, self._sent_host)     # nom mémorisé pour la découverte
        self.password.clear()                  # jamais conservé après l'envoi
        self.show_pw.setChecked(False)
        sim = self._ctx.dongle.simulated
        if status is not None:
            text = tr("Configuration envoyée ; la clé répond (GET /status réussi).")
        else:
            text = tr("Configuration envoyée. La clé redémarre : elle n'a pas encore répondu, ce qui "
                      "est normal.")
        if sim:
            text += " " + tr("Simulation : aucune vraie clé n'a été configurée.")
        self.result.show()
        self.result.setText(text)

    def _failed(self, text: str) -> None:
        self.result.show()
        self.result.setText(tr("Échec de l'envoi : {err}", err=text))

    def _finished(self) -> None:
        self.bar.setVisible(False)
        self._update_button()
