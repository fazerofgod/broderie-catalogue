"""Widget Wi-Fi de la clé, partagé par l'assistant et les réglages. Le mot de passe n'est jamais conservé."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from core import contract as c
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

        self.sim_note = QLabel("Mode simulation : rien n'est réellement configuré, la clé simulée "
                               "enregistre seulement la demande.")
        self.sim_note.setWordWrap(True)
        self.sim_note.setVisible(False)
        self.no_key = QLabel("Aucune clé n'est connectée. Revenez à l'étape précédente ou passez "
                             "cette étape.")
        self.no_key.setWordWrap(True)

        self.ssid = QLineEdit()
        self.ssid.setPlaceholderText("Nom du réseau")
        style.name(self.ssid, "Nom du réseau Wi-Fi (SSID)")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        style.name(self.password, "Mot de passe du réseau Wi-Fi")
        self.password.setPlaceholderText("Mot de passe")
        self.show_pw = QCheckBox("Afficher le mot de passe")
        self.hostname = QLineEdit(ctx.settings.get(KEY_HOSTNAME) or DEFAULT_HOSTNAME)
        style.name(self.hostname, "Nom de la clé sur le réseau")
        self.validation = QLabel()
        self.validation.setWordWrap(True)
        style.name(self.validation, "Validation des champs")
        self.warnings = style.secondary_label(
            "Attention : la clé ne gère que les réseaux Wi-Fi 2,4 GHz. Le mot de passe est envoyé "
            "en clair (HTTP, sans chiffrement) sur votre réseau local ; il n'est ni enregistré ni "
            "journalisé.")
        self.send_btn = QPushButton("Envoyer à la clé")
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setVisible(False)
        style.name(self.bar, "Envoi de la configuration en cours")
        self.result = QLabel()
        self.result.setWordWrap(True)
        style.name(self.result, "Résultat de l'envoi")

        form = QFormLayout()
        form.addRow("Réseau (SSID) :", self.ssid)
        form.addRow("Mot de passe :", self.password)
        form.addRow("", self.show_pw)
        form.addRow("Nom de la clé :", self.hostname)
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
            self.validation.setText("Saisissez le nom du réseau (SSID).")
        else:
            self.validation.setText(("À corriger : " + err) if err else "Les informations sont valides.")
        self._update_button()

    def _update_button(self) -> None:
        has_key = self._ctx.dongle.mode is not None
        self.no_key.setVisible(not has_key)
        self.send_btn.setEnabled(has_key and self._error() is None and not self.bar.isVisible())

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
        self.result.setText("Envoi en cours…")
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
            text = "Configuration envoyée ; la clé répond (GET /status réussi)."
        else:
            text = ("Configuration envoyée. La clé redémarre : elle n'a pas encore répondu, ce qui "
                    "est normal.")
        if sim:
            text += " Simulation : aucune vraie clé n'a été configurée."
        self.result.setText(text)

    def _failed(self, text: str) -> None:
        self.result.setText(f"Échec de l'envoi : {text}")

    def _finished(self) -> None:
        self.bar.setVisible(False)
        self._update_button()
