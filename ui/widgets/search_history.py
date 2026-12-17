"""Bloc « Recherches » du panneau gauche : recherches passées (récentes d'abord), × sur chaque ligne pour en retirer une.

Clic sur une ligne = `chosen(texte)` (la fenêtre remplit le champ de recherche). Mémorisation dans le réglage
`search_history` (par bibliothèque) ; l'enregistrement est déclenché par `FilterBar.search_recorded`."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QAbstractItemView, QLabel, QVBoxLayout, QWidget

from core.i18n import tr
from core.textutil import fold_text
from ui import style
from ui.theme import tokens as tk
from ui.widgets.folders_tree import ROLE_SCOPE, ROW_HEIGHT, _Tree

KEY = "search_history"
KEY_EXTERNAL = "search_history_external"   # sous-ensemble de recherches faites en portée « Explorer »
LIMIT = 20
REMOVE_COL = 1                          # colonne du × (celle du compteur), toujours renseignée


def push(history: list, text: str, limit: int = LIMIT) -> list:
    """`text` en tête, doublon (casse et accents ignorés) retiré, liste tronquée à `limit`."""
    text = text.strip()
    if not text:
        return list(history)[:limit]
    key = fold_text(text)
    return [text] + [h for h in history if fold_text(h) != key][:limit - 1]


class _SearchTree(_Tree):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)   # barre latérale serrée : on défile
        self._on_x = False                  # souris sur la colonne du × de la ligne survolée

    def rowsInserted(self, parent, start, end) -> None:                     # noqa: N802
        """Pas de libellé étalé ici : la colonne 1 porte le × (sinon indexAt() ne rend jamais la colonne du ×)."""
        super().rowsInserted(parent, start, end)
        for r in range(start, end + 1):
            self.setFirstColumnSpanned(r, parent, False)

    def _set_hover(self, index) -> None:
        super()._set_hover(index)
        on_x = index.isValid() and index.column() == REMOVE_COL
        if on_x != self._on_x:
            self._on_x = on_x
            self.viewport().update()

    def _draw_count(self, painter, index, shape, selected, t) -> None:
        """× toujours visible, sans pastille ; fond rouge translucide quand la souris est dessus."""
        r = self.visualRect(index.siblingAtColumn(REMOVE_COL))
        box = QRectF(r.center().x() - 9, shape.center().y() - 9, 18, 18)
        hot = self._on_x and self._hover is not None and index == self._hover
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        if hot:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tk.qcolor(t.danger_soft))
            painter.drawEllipse(box)
        font = QFont(self.font())
        font.setPointSizeF(13.0)
        painter.setFont(font)
        painter.setPen(tk.qcolor(t.danger if hot else t.text2))
        painter.drawText(box, int(Qt.AlignmentFlag.AlignCenter), "×")
        painter.restore()


class SearchHistoryPanel(QWidget):
    content_changed = Signal()
    chosen = Signal(str)                # texte à rechercher
    removed = Signal(str)               # recherche sauvegardée (Explorer) retirée : la fenêtre efface ses résultats gardés

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._settings = ctx.settings
        self.tree = _SearchTree()
        style.name(self.tree, tr("Recherches"), tr("Cliquer relance la recherche ; × retire l'entrée"))
        self.empty = QLabel(tr("Aucune recherche pour l'instant"))
        self.empty.setProperty("role", "secondary")
        self.empty.setWordWrap(True)
        self.empty.setContentsMargins(8, 4, 8, 4)
        style.name(self.empty, tr("Aucune recherche"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(0)
        lay.addWidget(self.tree)
        lay.addWidget(self.empty)
        self.tree.itemClicked.connect(self._clicked)
        self.refresh()

    def entries(self) -> list[str]:
        v = self._settings.get(KEY, [])
        return [s for s in v if isinstance(s, str)] if isinstance(v, list) else []

    def external(self) -> list[str]:
        v = self._settings.get(KEY_EXTERNAL, [])
        return [s for s in v if isinstance(s, str)] if isinstance(v, list) else []

    def has_external(self) -> bool:
        """Vrai si l'historique contient au moins une recherche externe (le bloc n'apparaît qu'alors)."""
        ext = {fold_text(t) for t in self.external()}
        return any(fold_text(t) in ext for t in self.entries())

    def record(self, text: str, external: bool = False) -> None:
        self._settings.set(KEY, push(self.entries(), text))
        if external:
            self._settings.set(KEY_EXTERNAL, push(self.external(), text))
        self.refresh()

    def has(self, text: str, external: bool = True) -> bool:
        """La recherche est-elle déjà mémorisée (comparaison insensible à la casse et aux accents) ?"""
        return fold_text(text) in {fold_text(t) for t in (self.external() if external else self.entries())}

    def remove(self, text: str, notify: bool = True) -> None:
        """Retire l'entrée ; `removed` n'est émis (cache à effacer) que pour une recherche sauvegardée et si `notify`."""
        was_saved = self.has(text) and notify
        k = fold_text(text)
        self._settings.set(KEY, [h for h in self.entries() if fold_text(h) != k])
        self._settings.set(KEY_EXTERNAL, [h for h in self.external() if fold_text(h) != k])
        self.refresh()
        if was_saved:
            self.removed.emit(text)

    def refresh(self) -> None:
        rows = self.entries()
        self.tree.clear()
        self.tree._items = []
        for text in rows:
            it = self.tree._mk(self.tree, text, ("search", text), None, "search")
            it.setToolTip(0, text)
            it.setSizeHint(REMOVE_COL, QSize(24, ROW_HEIGHT))   # colonne du × sans texte brut : peinte par _draw_count
        self.tree.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        if rows:
            self.tree.setMaximumHeight(self.tree.content_height())   # défile si la barre latérale manque de place
        self.content_changed.emit()

    def _clicked(self, item, col: int) -> None:
        text = item.data(0, ROLE_SCOPE)[1]
        if col == REMOVE_COL:
            self.remove(text)                       # × : retire sans relancer
        else:
            self.chosen.emit(text)

    def content_height(self) -> int:
        m = self.layout().contentsMargins()
        inner = self.tree.content_height() if not self.tree.isHidden() else self.empty.sizeHint().height()
        return m.top() + m.bottom() + max(inner, ROW_HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return QSize(0, ROW_HEIGHT)

    def set_tokens(self, t) -> None:
        self.tree.set_tokens(t)
        self.refresh()
