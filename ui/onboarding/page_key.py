"""Page 3 : connexion à la clé (détection, IP, simulation ou plus tard)."""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWizardPage

from ui.context import AppContext
from ui.widgets.key_widget import KeyConnectionWidget


class KeyPage(QWizardPage):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setTitle("Votre clé Wi-Fi Bernina")
        self.setSubTitle("Connectez la clé, utilisez le simulateur ou faites-le plus tard.")
        self.key_widget = KeyConnectionWidget(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(self.key_widget)
