"""Page 4 : configuration Wi-Fi de la clé (facultative). Le mot de passe n'est jamais conservé."""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWizardPage

from core.i18n import tr
from ui.context import AppContext
from ui.widgets.wifi_widget import WifiWidget

_DELEGATED = {"sim_note", "no_key", "ssid", "password", "show_pw", "hostname", "validation",
              "warnings", "send_btn", "bar", "result", "send", "sent"}


class WifiPage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setTitle(tr("Réseau Wi-Fi de la clé"))
        self.setSubTitle(tr("Étape facultative : indiquez à la clé le réseau Wi-Fi de la maison."))
        self.widget = WifiWidget(ctx)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.widget)

    def __getattr__(self, name: str):
        if name in _DELEGATED and "widget" in self.__dict__:
            return getattr(self.widget, name)
        raise AttributeError(name)

    def initializePage(self) -> None:
        self.widget.refresh()
