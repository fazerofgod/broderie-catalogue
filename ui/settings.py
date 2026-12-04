"""Paramètres : général, dossiers, lien machine, Wi-Fi, stockage, assistant."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from ui import style
from ui.context import AppContext
from ui.widgets.folders_widget import FoldersWidget
from ui.widgets.general_settings import GeneralSettings
from ui.widgets.indexing_widget import IndexingWidget
from ui.widgets.key_widget import KeyConnectionWidget
from ui.widgets.storage_widget import StorageWidget
from ui.widgets.wifi_widget import WifiWidget

MARGIN = 16
TABS = ("general", "folders", "link", "wifi", "storage", "assistant")


def _page(*widgets: tuple[QWidget, int] | QWidget) -> QWidget:
    page = QWidget()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
    for w in widgets:
        w, stretch = w if isinstance(w, tuple) else (w, 0)
        lay.addWidget(w, stretch)
    return page


class SettingsDialog(QDialog):
    wizard_requested = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None, theme=None, sidebar=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Paramètres")
        self._resize_to_screen(720, 620)
        self.tabs = QTabWidget()
        style.name(self.tabs, "Catégories de paramètres")

        self.general = GeneralSettings(ctx, theme, sidebar)
        self.folders = FoldersWidget(ctx)
        self.indexing = IndexingWidget(ctx)
        self.key = KeyConnectionWidget(ctx)
        self.wifi = WifiWidget(ctx)
        self.storage = StorageWidget(ctx)
        assistant = QWidget()
        al = QVBoxLayout(assistant)
        al.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        intro = QLabel("Rejouez l'assistant de première utilisation pour revoir les "
                       "composants, les dossiers, la clé et le Wi-Fi.")
        intro.setWordWrap(True)
        al.addWidget(intro)
        self.replay_btn = QPushButton("Relancer l'assistant…")
        style.name(self.replay_btn, "Relancer l'assistant de première utilisation")
        self.replay_btn.clicked.connect(self.wizard_requested)
        al.addWidget(self.replay_btn)
        al.addStretch(1)
        pages = {
            "general": (self.general, "Général"),
            "folders": (_page((self.folders, 1), self.indexing), "Dossiers"),
            "link": (_page(self.key), "Lien"),
            "wifi": (_page(self.wifi), "Wi-Fi"),
            "storage": (_page(self.storage), "Stockage"),
            "assistant": (assistant, "Assistant"),
        }
        self._index: dict[str, int] = {}
        for name, (w, title) in pages.items():
            self._index[name] = self.tabs.addTab(w, title)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.button(QDialogButtonBox.StandardButton.Close).setText("Fermer")
        box.rejected.connect(self.accept)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addWidget(box)

    def _resize_to_screen(self, w: int, h: int) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w, h = min(w, avail.width() - 40), min(h, avail.height() - 40)
        self.resize(w, h)

    def show_tab(self, nom: str) -> None:
        """Affiche l'onglet « general », « folders », « link », « wifi », « storage » ou « assistant »."""
        if nom in self._index:
            self.tabs.setCurrentIndex(self._index[nom])
