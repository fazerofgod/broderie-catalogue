"""Barre d'outils verticale de l'Atelier (à gauche du canevas) : outils exclusifs + lettrage."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QToolButton, QVBoxLayout, QWidget

from core.i18n import tr
from ui import style
from ui.theme import icons, tokens as tk

LETTERING = "lettering"             # action (pas un outil exclusif) : ouvre la fenêtre de lettrage


def tool_specs() -> list[tuple[str, str, str, str, str]]:
    """(nom, icône, libellé, aide, touche) ; appelé à l'exécution pour que tr() suive la langue."""
    return [("select", "tool-select", tr("Sélection"), tr("Sélectionner et déplacer les objets"), "V"),
            ("nodes", "tool-nodes", tr("Édition des points"), tr("Modifier les points d'un objet"), "A"),
            ("hand", "tool-hand", tr("Main"), tr("Déplacer la vue (ou maintenir Espace et glisser)"), "H"),
            ("zoom", "zoom-in", tr("Zoom"), tr("Clic : zoom avant, Option-clic : zoom arrière"), "Z"),
            ("measure", "tool-measure", tr("Mesure"), tr("Glisser pour mesurer une distance et un angle"), "I"),
            (LETTERING, "tool-text", tr("Lettrage"), tr("Créer un texte brodé"), "T")]


class ToolBar(QWidget):
    tool_chosen = Signal(str)       # outil exclusif choisi
    lettering_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "atelier-bar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.buttons: dict[str, QToolButton] = {}
        self._icons: dict[str, str] = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 6)
        lay.setSpacing(2)
        for name, icon, label, tip, key in tool_specs():
            b = QToolButton()
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setFixedSize(34, 34)
            b.setAutoRaise(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(f"{label} ({key}) : {tip}")
            style.name(b, label, tip)
            if name == LETTERING:
                b.clicked.connect(lambda _c=False: self.lettering_requested.emit())
            else:
                b.setCheckable(True)
                self.group.addButton(b)
                b.clicked.connect(lambda _c=False, n=name: self.tool_chosen.emit(n))
            self.buttons[name], self._icons[name] = b, icon
            lay.addWidget(b)
        lay.addStretch(1)
        self.buttons["select"].setChecked(True)
        self.set_tokens(tk.for_palette(self.palette()))

    def set_tokens(self, t: tk.Tokens) -> None:
        for name, b in self.buttons.items():
            b.setIcon(icons.icon(self._icons[name], t, 20))

    def set_current(self, name: str) -> None:
        """Reflète l'outil de la vue (raccourci clavier, changement programmatique) sans réémettre."""
        if name in self.buttons and name != LETTERING:
            self.buttons[name].setChecked(True)
