"""Barre latérale : blocs repliables et masquables (état mémorisé, réaffichage dans Paramètres)."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from ui import anim, style
from ui.theme import icons

KEY_BLOCKS = "sidebar_blocks"            # {id: {"open": bool, "shown": bool}}
BLOCKS = (("library", "Bibliothèque"), ("folders", "Dossiers"), ("tags", "Étiquettes"), ("machine", "Machine"))
BOTTOM = frozenset({"machine"})          # blocs dockés en bas du panneau, sous l'espace libre


class SidebarSection(QWidget):
    """En-tête cliquable (repli) + corps ; `stretch` : part de la hauteur libre quand le bloc est ouvert."""
    open_changed = Signal(str, bool)
    hide_requested = Signal(str)

    def __init__(self, sid: str, title: str, body: QWidget, stretch: int = 0, actions: tuple = ()) -> None:
        super().__init__()
        self.sid, self.title, self.body, self.stretch = sid, title, body, stretch
        self._open = True
        self.extra_menu = None          # fonction(menu) ajoutant des actions propres au bloc
        self._t = None
        self.header = QToolButton()
        self.header.setText(title)
        self.header.setProperty("role", "section")
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setIconSize(QSize(11, 11))
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.header.clicked.connect(lambda: self.set_open(not self._open))
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(
            lambda pt: self._menu(self.header.mapToGlobal(pt)))
        head = QHBoxLayout()
        head.setContentsMargins(6, 0, 6, 0)
        head.setSpacing(0)
        head.addWidget(self.header, 1)
        for w in actions:
            head.addWidget(w)
        self.more = QToolButton()
        self.more.setIconSize(QSize(14, 14))
        self.more.setFixedSize(22, 22)
        self.more.setToolTip("Options du bloc")
        style.name(self.more, f"Options du bloc {title}")
        self.more.clicked.connect(lambda: self._menu(self.more.mapToGlobal(QPoint(0, self.more.height()))))
        head.addWidget(self.more)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        lay.addLayout(head)
        lay.addWidget(body, 1)
        self._collapser = anim.Collapser(body)
        self._sync()

    @property
    def is_open(self) -> bool:
        return self._open

    def set_open(self, on: bool, animate: bool = True) -> None:
        if on == self._open:
            return
        self._open = on
        # corps extensible (arbre, liste) : pas de hauteur naturelle à animer, simple fondu
        self._collapser.set_open(on, animate and not self.stretch)
        if on and animate and self.stretch:
            anim.fade_in(self.body)
        self._sync()
        self.open_changed.emit(self.sid, on)

    def _sync(self) -> None:
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding if self._open and self.stretch
                           else QSizePolicy.Policy.Maximum)
        self.header.setToolTip(("Replier " if self._open else "Déplier ") + f"« {self.title} »")
        style.name(self.header, f"{self.title}, {'ouvert' if self._open else 'replié'}")
        if self._t is not None:
            self.header.setIcon(icons.icon("chevron-down" if self._open else "chevron-right", self._t, 11))

    def set_tokens(self, t) -> None:
        self._t = t
        self.more.setIcon(icons.icon("more", t, 14))
        self._sync()

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        if self.extra_menu is not None:
            self.extra_menu(menu)
            menu.addSeparator()
        menu.addAction("Replier" if self._open else "Déplier", lambda: self.set_open(not self._open))
        menu.addAction("Masquer ce bloc", lambda: self.hide_requested.emit(self.sid))
        return menu

    def _menu(self, at: QPoint) -> None:
        self.build_menu().exec(at)


class Sidebar(QWidget):
    """Empile les blocs, mémorise leur état ; un bloc masqué se réaffiche dans Paramètres."""
    blocks_changed = Signal()

    def __init__(self, settings, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("LeftPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._settings = settings
        self.sections: dict[str, SidebarSection] = {}
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 8, 0, 8)
        self._lay.setSpacing(6)
        self._tail = QWidget()
        self._tail.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._lay.addWidget(self._tail)
        self._detached: set[str] = set()         # blocs sortis du flux (overlay flottant)
        self._temp_shown: set[str] = set()       # blocs masqués affichés le temps d'une action

    def set_header(self, w: QWidget) -> None:
        """Widget fixe en tête du panneau, au-dessus des blocs (sélecteur de bibliothèque)."""
        self._lay.insertWidget(0, w)

    def _saved(self) -> dict:
        raw = self._settings.get(KEY_BLOCKS, {})
        return raw if isinstance(raw, dict) else {}

    def add(self, section: SidebarSection) -> None:
        self.sections[section.sid] = section
        self._insert(section)
        st = self._saved().get(section.sid, {})
        st = st if isinstance(st, dict) else {}
        section.set_open(bool(st.get("open", True)), animate=False)
        section.setVisible(bool(st.get("shown", True)))
        section.open_changed.connect(lambda *_a: self._save())
        section.hide_requested.connect(lambda sid: self.set_shown(sid, False))
        self._restretch()

    def _insert(self, section: SidebarSection) -> None:
        if section.sid in BOTTOM:
            self._lay.addWidget(section)                                  # sous l'espace libre : collé en bas
        else:
            self._lay.insertWidget(self._lay.indexOf(self._tail), section)

    def take(self, sid: str) -> SidebarSection:
        """Sort le bloc du flux ; l'appelant l'héberge aussitôt ailleurs (re-parentage) et restaure sa visibilité."""
        sec = self.sections[sid]
        self._lay.removeWidget(sec)
        self._detached.add(sid)
        self._restretch()
        return sec

    def put_back(self, sid: str) -> None:
        """Remet un bloc sorti du flux à sa place."""
        sec = self.sections[sid]
        shown = self.is_shown(sid)
        self._detached.discard(sid)
        self._insert(sec)
        sec.setVisible(shown)
        self._restretch()

    def is_detached(self, sid: str) -> bool:
        return sid in self._detached

    def reveal(self, sid: str) -> None:
        """Affiche un bloc masqué sans le mémoriser (le temps d'une action) ; `conceal` le recache."""
        if not self.is_shown(sid):
            self._temp_shown.add(sid)
            self.sections[sid].setVisible(True)
            self.blocks_changed.emit()

    def conceal(self, sid: str) -> None:
        if sid in self._temp_shown:
            self._temp_shown.discard(sid)
            self.sections[sid].setVisible(False)
            self.blocks_changed.emit()

    def is_shown(self, sid: str) -> bool:
        return not self.sections[sid].isHidden()

    def set_shown(self, sid: str, on: bool) -> None:
        temp = sid in self._temp_shown
        self._temp_shown.discard(sid)
        if self.is_shown(sid) != on or temp:
            self.sections[sid].setVisible(on)
            self._save()
            self.blocks_changed.emit()

    def set_open(self, sid: str, on: bool) -> None:
        self.sections[sid].set_open(on)

    def _save(self) -> None:
        self._restretch()
        self._settings.set(KEY_BLOCKS, {k: {"open": s.is_open, "shown": self.is_shown(k) and k not in self._temp_shown}
                                        for k, s in self.sections.items()})

    def _restretch(self) -> None:
        any_stretch = False
        for s in self.sections.values():
            k = s.stretch if s.is_open and not s.isHidden() else 0
            any_stretch = any_stretch or k > 0
            self._lay.setStretchFactor(s, k)
        self._lay.setStretchFactor(self._tail, 0 if any_stretch else 1)
        self._tail.setVisible(not any_stretch)

    def set_tokens(self, t) -> None:
        for s in self.sections.values():
            s.set_tokens(t)
