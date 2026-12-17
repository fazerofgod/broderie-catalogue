"""Style de l'application : Fusion + ajustements de comportement (pas de couleurs : elles viennent du QSS)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu, QProxyStyle


class AppStyle(QProxyStyle):
    """Fusion + menus translucides. Les listes déroulantes « classiques » (popup sous le contrôle) viennent du QSS
    `QComboBox { combobox-popup: 0; }` (apply.py) : pas de surcharge de styleHint, appelé très souvent."""

    def __init__(self) -> None:
        super().__init__("Fusion")

    def polish(self, arg):
        # Menus à coins arrondis (QSS border-radius) : sans fond transparent, la fenêtre opaque
        # laisse voir un rectangle sombre autour de l'arrondi.
        if isinstance(arg, QMenu):
            arg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        return super().polish(arg)
