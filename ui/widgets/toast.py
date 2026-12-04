"""Message bref en bas de la grille (envoi, scan, favori) ; ne prend jamais le focus."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from ui import anim, style

SHOW_MS = 2600


class Toast(QFrame):
    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setProperty("role", "toast")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._host = host
        self.label = QLabel()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.addWidget(self.label)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        host.installEventFilter(self)
        self.hide()

    def say(self, text: str, ms: int = SHOW_MS) -> None:
        self.label.setText(text)
        style.name(self, text)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        anim.fade_in(self, anim.FAST)
        self._timer.start(ms)

    def _place(self) -> None:
        w = min(self.sizeHint().width(), max(120, self._host.width() - 32))
        self.resize(w, self.sizeHint().height())
        self.move((self._host.width() - w) // 2, self._host.height() - self.height() - 18)

    def eventFilter(self, obj, e) -> bool:
        if obj is self._host and e.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return False
