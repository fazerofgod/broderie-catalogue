"""Pastille de tag : « proposé » (contour pointillé, clic = valider) ou « validé » (plein, ✓)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton

from core.i18n import tr
from core.tag_names import display_name
from ui import style


def source_tip(source: str, confidence: float | None) -> str:
    """Infobulle d'origine d'un tag automatique."""
    if source == "auto_vision":
        if confidence is None:
            return tr("Ajouté automatiquement (vision)")
        return tr("Ajouté automatiquement (vision, {pct} %)", pct=round(confidence * 100))
    return tr("Ajouté automatiquement d'après le nom du fichier")


class ClassifyChip(QFrame):
    """Chip de classement : « proposé » (pointillé, clic = valider, × = rejeter) ou « validé » (plein)."""
    clicked = Signal(int)
    removed = Signal(int)

    def __init__(self, tag, state: str, *, tip: str = "", removable: bool = True, toggle: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self.tag_id = tag.id
        self.state = state
        self._toggle = toggle                    # un chip validé reste cliquable (re-clic = dévalider)
        self.setProperty("role", "pchip")
        self.setProperty("state", state)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 1, 2 if removable else 9, 1)
        lay.setSpacing(2)
        ok = state == "ok"
        name = display_name(tag.name)
        self.label = QLabel(("✓ " if ok else "") + name)
        self.label.setProperty("role", "pchiptext")
        self.label.setProperty("state", state)
        lay.addWidget(self.label)
        self.x_btn = QToolButton()
        self.x_btn.setText("×")
        self.x_btn.setProperty("role", "chipx")
        self.x_btn.setMinimumSize(24, 24)
        self.x_btn.setVisible(removable)
        if ok:
            style.name(self.x_btn, tr("Retirer le tag {name}", name=name))
            self.x_btn.setToolTip(tr("Retirer ce tag"))
            style.name(self, tr("Tag validé {name} : cliquer pour annuler" if toggle else "Tag validé {name}", name=name))
            if toggle:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.setToolTip(tr("Cliquer pour annuler la validation"))
        else:
            style.name(self.x_btn, tr("Rejeter le tag {name}", name=name))
            self.x_btn.setToolTip(tr("Rejeter : ce tag ne reviendra plus sur ce motif"))
            style.name(self, tr("Tag proposé {name} : cliquer pour valider", name=name))
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip((tip + " · " if tip else "") + tr("Cliquer pour valider"))
        self.x_btn.clicked.connect(lambda: self.removed.emit(self.tag_id))
        lay.addWidget(self.x_btn)

    def mouseReleaseEvent(self, e) -> None:
        if (e.button() == Qt.MouseButton.LeftButton and (self.state != "ok" or self._toggle)
                and self.rect().contains(e.position().toPoint())):
            self.clicked.emit(self.tag_id)
            return
        super().mouseReleaseEvent(e)
