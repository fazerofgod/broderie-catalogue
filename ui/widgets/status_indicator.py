"""Pastille d'état + texte. La forme du symbole varie : jamais d'information par la couleur seule."""
from __future__ import annotations

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from core.i18n import tr

# kind -> (symbole, rôle de palette)
_KINDS = {
    "online": ("●", QPalette.ColorRole.Highlight),
    "busy": ("◐", QPalette.ColorRole.Text),
    "offline": ("○", QPalette.ColorRole.PlaceholderText),
    "unknown": ("◌", QPalette.ColorRole.PlaceholderText),
    "unconfigured": ("–", QPalette.ColorRole.PlaceholderText),
}


class StatusIndicator(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dot = QLabel()
        self._dot.setAccessibleName("")
        self._text = QLabel()
        self._text.setWordWrap(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._dot)
        lay.addWidget(self._text, 1)
        self.set_state("unconfigured", tr("Non configurée"))

    def set_state(self, kind: str, text: str) -> None:
        glyph, role = _KINDS.get(kind, _KINDS["unknown"])
        self._dot.setText(glyph)
        self._dot.setForegroundRole(role)
        self._text.setText(text)
        self.setAccessibleName(tr("État de la clé : {text}", text=text))
        self.kind = kind

    @property
    def text(self) -> str:
        return self._text.text()
