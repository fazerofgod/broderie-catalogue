"""Style de l'application : Fusion + ajustements de comportement (pas de couleurs : elles viennent du QSS)."""
from __future__ import annotations

from PySide6.QtWidgets import QProxyStyle, QStyle


class AppStyle(QProxyStyle):
    """Fusion avec listes déroulantes « classiques » : le popup s'ouvre SOUS le contrôle (ou au-dessus s'il
    manque de place), jamais centré sur l'élément courant à la macOS."""

    def __init__(self) -> None:
        super().__init__("Fusion")

    def styleHint(self, hint, option=None, widget=None, returnData=None) -> int:        # noqa: N802
        if hint == QStyle.StyleHint.SH_ComboBox_Popup:
            return 0
        return super().styleHint(hint, option, widget, returnData)
