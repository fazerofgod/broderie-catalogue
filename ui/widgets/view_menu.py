"""Menu « Trier et afficher » de l'en-tête de grille (façon DropdownMenu de shadcn/ui, View Options de Linear).

Un seul bouton (sens ↑/↓ + critère actif) ouvre trois sections, sans défilement ni libellé tronqué :
- « Trier par » : une ligne par critère, choix exclusif ;
- « Ordre » : croissant / décroissant, libellés selon le critère (« Plus récents d'abord », « A → Z »…) ;
- « Afficher sur les cartes » : cases indépendantes ; les cocher ne ferme pas le menu.
Le tri passe par `CatalogueState.set_sort` (persisté) ; les cases par les rappels de la fenêtre (persistés)."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QLabel, QMenu, QToolButton, QWidget, QWidgetAction

from core.i18n import tr
from ui import style
from ui.state import SCOPE_SIMILAR, CatalogueState
from ui.theme import icons

CRITERIA = ("ajout", "titre", "genre", "format", "points", "largeur", "hauteur", "surface", "couleurs", "duree")
DEFAULT_DESC = frozenset({"ajout", "points", "largeur", "hauteur", "surface", "couleurs"})   # sens au choix du critère
MIN_WIDTH = 248


def criterion_label(mode: str) -> str:
    return {"ajout": tr("Date d'ajout"), "titre": tr("Nom"), "genre": tr("Genre (tags)"), "format": tr("Format"),
            "points": tr("Nombre de points"), "largeur": tr("Largeur"), "hauteur": tr("Hauteur"),
            "surface": tr("Surface"), "couleurs": tr("Nombre de couleurs"), "duree": tr("Durée")}.get(mode, mode)


def order_labels(mode: str) -> tuple[str, str]:
    """(croissant, décroissant) dans les mots du critère."""
    if mode == "ajout":
        return tr("Plus anciens d'abord"), tr("Plus récents d'abord")
    if mode == "titre":
        return "A → Z", "Z → A"
    return tr("Croissant"), tr("Décroissant")


def card_field_labels() -> tuple[tuple[str, str], ...]:
    return (("formats", tr("Formats")), ("dims", tr("Dimensions")), ("duree", tr("Durée")))


def menu_section(menu: QMenu, title: str, first: bool = False) -> QWidgetAction:
    """Titre de groupe d'un menu (petites capitales grises, filet au-dessus sauf en tête), jamais cliquable."""
    lab = QLabel(title.upper())
    lab.setProperty("role", "menuSection")
    lab.setProperty("first", first)
    wa = QWidgetAction(menu)
    wa.setDefaultWidget(lab)
    wa.setText(title)                            # lu par VoiceOver et les tests
    wa.setEnabled(False)                         # sauté au clavier
    menu.addAction(wa)
    return wa


class StayOpenMenu(QMenu):
    """Les actions marquées `stay` (cases à cocher) basculent sans fermer le menu, à la souris comme au clavier."""

    def _stay(self):
        a = self.activeAction()
        return a if a is not None and a.property("stay") and a.isEnabled() else None

    def mouseReleaseEvent(self, e) -> None:
        a = self._stay()
        if a is not None and self.actionGeometry(a).contains(e.position().toPoint()):
            a.trigger()
            return
        super().mouseReleaseEvent(e)

    _KEYS = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ShortcutOverride and e.key() in self._KEYS and self._stay() is not None:
            e.accept()                                   # Espace = « Grand aperçu » : la case garde la touche
            return True
        return super().event(e)

    def keyPressEvent(self, e) -> None:
        a = self._stay()
        if a is not None and e.key() in self._KEYS:
            a.trigger()
            return
        super().keyPressEvent(e)


class ViewMenuButton(QToolButton):
    def __init__(self, state: CatalogueState, fields: Callable[[], set], set_field: Callable[[str, bool], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state, self._fields, self._set_field = state, fields, set_field
        self._tokens = None
        self.setProperty("role", "headpick")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.view_menu = StayOpenMenu(self)
        self.view_menu.setToolTipsVisible(True)
        self.setMenu(self.view_menu)
        self.view_menu.aboutToShow.connect(self.rebuild)
        state.sort_changed.connect(self.sync)
        self.sync()

    def set_tokens(self, t) -> None:
        self._tokens = t
        self.sync()

    def _icon(self, name: str):
        return icons.icon(name, self._tokens, 16) if self._tokens is not None else None

    def sync(self) -> None:
        """Bouton : sens + critère actif (Récents : date d'ajout ; « motifs comme X » : ressemblance, sans flèche)."""
        mode, desc = self._state._order()
        similar = self._state.scope == SCOPE_SIMILAR
        self.setText(tr("Ressemblance") if similar else criterion_label(mode))
        ic = None if similar else self._icon("arrow-down" if desc else "arrow-up")
        if ic is not None:
            self.setIcon(ic)
        elif similar:
            self.setIcon(self._icon("grid") or self.icon())
        tip = (tr("Ordre imposé dans cette vue") if self._state.sort_locked else
               tr("Trié par {label} · {sens}", label=criterion_label(mode).lower(),
                  sens=order_labels(mode)[1 if desc else 0]))
        self.setToolTip(tip)
        style.name(self, tr("Trier et afficher"), tip)

    def rebuild(self) -> None:
        m = self.view_menu
        m.clear()
        m.setMinimumWidth(MIN_WIDTH)
        locked = self._state.sort_locked
        mode, desc = self._state._order()
        menu_section(m, tr("Trier par"), first=True)
        crit = QActionGroup(m)
        for k in CRITERIA:
            a = m.addAction(criterion_label(k))
            a.setCheckable(True)
            a.setChecked(k == mode)
            a.setEnabled(not locked)
            crit.addAction(a)
            a.triggered.connect(lambda _c=False, k=k: self._choose(k))
        menu_section(m, tr("Ordre"))
        order = QActionGroup(m)
        for d, label in zip((False, True), order_labels(mode)):
            a = m.addAction(("↓  " if d else "↑  ") + label)
            a.setCheckable(True)
            a.setChecked(d == desc)
            a.setEnabled(not locked)
            order.addAction(a)
            a.triggered.connect(lambda _c=False, d=d: self._state.set_sort(self._state.sort[0], d))
        if locked:
            for a in m.actions():
                if a.isCheckable():
                    a.setToolTip(tr("Ordre imposé dans cette vue"))
        menu_section(m, tr("Afficher sur les cartes"))
        shown = self._fields()
        for key, label in card_field_labels():
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(key in shown)
            a.setProperty("stay", True)
            a.toggled.connect(lambda on, k=key: self._set_field(k, on))

    def _choose(self, mode: str) -> None:
        if mode != self._state.sort[0]:
            self._state.set_sort(mode, mode in DEFAULT_DESC)
