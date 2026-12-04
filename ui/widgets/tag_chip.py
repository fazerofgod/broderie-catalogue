"""Pastille d'un tag ajouté automatiquement : ✦, contour pointillé, actions ✓ / × visibles au survol."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton

from ui import style

AUTO_MARK = "✦"


def source_tip(source: str, confidence: float | None) -> str:
    """Infobulle d'origine d'un tag automatique."""
    if source == "auto_vision":
        pct = "" if confidence is None else f", {round(confidence * 100)} %"
        return f"Ajouté automatiquement (vision{pct})"
    return "Ajouté automatiquement d'après le nom du fichier"


class AutoChip(QFrame):
    confirm_requested = Signal(int)
    reject_requested = Signal(int)

    def __init__(self, tag, source: str, confidence: float | None, parent=None) -> None:
        super().__init__(parent)
        self.tag_id = tag.id
        self.setProperty("role", "chip")
        self.setProperty("auto", True)
        self.setProperty("hot", False)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 1, 2, 1)
        lay.setSpacing(2)
        self.label = QLabel(f"{AUTO_MARK} {tag.name}")
        lay.addWidget(self.label)
        self.confirm_btn = self._button("✓", "chipok", f"Confirmer le mot-clé {tag.name}",
                                        "Confirmer : le mot-clé devient un mot-clé à vous")
        self.reject_btn = self._button("×", "chipx", f"Retirer le mot-clé automatique {tag.name}",
                                       "Retirer : ce mot-clé automatique ne reviendra plus sur ce motif")
        self.confirm_btn.clicked.connect(lambda: self.confirm_requested.emit(self.tag_id))
        self.reject_btn.clicked.connect(lambda: self.reject_requested.emit(self.tag_id))
        lay.addWidget(self.confirm_btn)
        lay.addWidget(self.reject_btn)
        tip = source_tip(source, confidence)
        self.setToolTip(tip)
        self.label.setToolTip(tip)
        style.name(self, f"Mot-clé automatique {tag.name} ({tip})")
        for b in (self.confirm_btn, self.reject_btn):
            b.installEventFilter(self)

    def _button(self, text: str, role: str, name: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setProperty("role", role)
        b.setMinimumSize(24, 24)
        b.setToolTip(tip)
        style.name(b, name)
        return b

    # --- survol : les actions n'apparaissent qu'au survol ou au clavier (mise en page stable) ---------
    def set_hot(self, on: bool) -> None:
        if bool(self.property("hot")) != on:
            self.setProperty("hot", on)
            for w in (self, self.confirm_btn, self.reject_btn):
                w.style().unpolish(w)
                w.style().polish(w)
                w.update()

    @property
    def hot(self) -> bool:
        return bool(self.property("hot"))

    def enterEvent(self, event) -> None:
        self.set_hot(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if not any(b.hasFocus() for b in (self.confirm_btn, self.reject_btn)):
            self.set_hot(False)
        super().leaveEvent(event)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self.set_hot(True)
        elif event.type() == QEvent.Type.FocusOut and not self.underMouse():
            self.set_hot(False)
        return super().eventFilter(obj, event)
