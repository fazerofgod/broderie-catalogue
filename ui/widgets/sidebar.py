"""Barre latérale : blocs repliables et masquables (état mémorisé, réaffichage dans Paramètres)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QMenu, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from core.i18n import tr
from ui import anim, style
from ui.theme import icons

KEY_ORDER = "sidebar_order"             # [id, …] : ordre des blocs (hors BOTTOM)
KEY_BLOCKS = "sidebar_blocks"            # {id: {"open": bool, "shown": bool}}
BLOCKS = (("library", "Bibliothèque"), ("tags", "Tags"), ("collections", "Collections"), ("searches", "Recherches"), ("machine", "Machine"))
BOTTOM = frozenset({"machine"})          # blocs dockés en bas du panneau, sous l'espace libre
def ordered(saved, default: list) -> list:
    """Ordre mémorisé : ids inconnus ou doublons ignorés, ids manquants ajoutés dans l'ordre par défaut."""
    saved = saved if isinstance(saved, list) else []
    out = [i for n, i in enumerate(saved) if i in default and i not in saved[:n]]
    return out + [i for i in default if i not in out]


HEAD_BTN = 22                            # boutons d'en-tête de bloc : 4 boutons + titre tiennent dans 220 px
FOOT_H = 5                               # vide sous le corps d'un bloc ouvert : 5 + 1 px de pilule = 6 px, comme autour d'une ligne-filet
MIN_ROWS_PX = 112                        # hauteur de corps garantie à un bloc extensible (4 lignes) si la place manque


def share_heights(demands: list[int], floors: list[int], avail: int) -> list[int]:
    """Répartit `avail` px entre des blocs de demandes `demands` (hauteur de contenu) : un bloc qui demande peu garde
    sa demande et cède le reste ; ceux qui dépassent se partagent équitablement ce qui reste (défilement interne)."""
    out = [0] * len(demands)
    todo = sorted(range(len(demands)), key=lambda i: demands[i])
    left = max(0, avail)
    while todo:
        share = left // len(todo)
        i = todo[0]
        if demands[i] <= share:
            out[i] = demands[i]
            left -= demands[i]
            todo.pop(0)
            continue
        for j in todo:
            out[j] = min(demands[j], max(share, floors[j]))
        break
    return out


class SidebarSection(QWidget):
    """En-tête cliquable (repli) + corps ; `stretch` : part de la hauteur libre quand le bloc est ouvert."""
    open_changed = Signal(str, bool)
    hide_requested = Signal(str)
    reorder_requested = Signal()
    content_changed = Signal()          # la hauteur de contenu du corps a changé : répartition à recalculer

    def __init__(self, sid: str, title: str, body: QWidget, stretch: int = 0, actions: tuple = ()) -> None:
        super().__init__()
        self.sid, self.title, self.body, self.stretch = sid, title, body, stretch
        self._open = True
        self.extra_menu = None          # fonction(menu) ajoutant des actions propres au bloc
        self.measure = None             # fonction() -> hauteur de contenu du corps (px) ; active la répartition adaptative
        self._t = None
        self.header = QToolButton()
        self.header.setText(tr(title))             # `title` = clé française (BLOCKS)
        self.header.setProperty("role", "section")
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setIconSize(QSize(11, 11))
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setFixedHeight(28)
        self.header.setMinimumWidth(24)            # le bloc peut rétrécir : les actions se replient (_fold_actions)
        f = QFont(self.header.font())            # le QSS ne gère ni les capitales ni l'espacement des lettres
        f.setCapitalization(QFont.Capitalization.AllUppercase)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        self.header.setFont(f)
        self.header.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.header.clicked.connect(lambda: self.set_open(not self._open))
        self.header.installEventFilter(self)       # Entrée / Retour replient comme Espace
        self.header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.header.customContextMenuRequested.connect(
            lambda pt: self._menu(self.header.mapToGlobal(pt)))
        head = self._head = QHBoxLayout()
        head.setContentsMargins(style.PANEL_X, 8, style.PANEL_X, 4)          # respiration au-dessus et au-dessous de l'en-tête
        head.setSpacing(0)
        head.addWidget(self.header, 1)
        self._actions = [w for w in actions if isinstance(w, QAbstractButton)]
        self._folded: list = []          # actions masquées faute de place : proposées dans le menu « … »
        for w in actions:
            head.addWidget(w)
            if isinstance(w, QAbstractButton):                            # bloc replié : une action le rouvre d'abord
                w.clicked.connect(lambda *_a: self.set_open(True))
        self.more = QToolButton()
        self.more.setIconSize(QSize(14, 14))
        self.more.setFixedSize(HEAD_BTN, HEAD_BTN)
        self.more.setToolTip(tr("Options du bloc"))
        style.name(self.more, tr("Options du bloc {title}", title=tr(title)))
        self.more.clicked.connect(lambda: self._menu(self.more.mapToGlobal(QPoint(0, self.more.height()))))
        head.addWidget(self.more)
        lay = self._vlay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self._sep = QFrame()                  # filet entre blocs, dans la section (caché pour le premier)
        self._sep.setObjectName("Separator")
        lay.addWidget(self._sep)
        self.head_bar = QWidget()             # transparent, sauf en bloc encadré (as_card) : bandeau d'en-tête
        self.head_bar.setLayout(head)
        lay.addWidget(self.head_bar)
        self._card = False
        lay.addWidget(body, 1)
        self._foot = QWidget()                # FOOT_H px sous le corps + 1 px de la pilule = 6 px avant le filet du bloc suivant
        self._foot.setFixedHeight(FOOT_H)     # (même vide que sous une ligne-filet de la bibliothèque)
        lay.addWidget(self._foot)
        self._collapser = anim.Collapser(body)
        self._sync()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fold_actions()

    def _fold_actions(self) -> None:
        """Titre prioritaire : si les actions le rognent, elles passent dans « … » ; revenues dès qu'il y a la place."""
        if not self._actions:
            return
        m = self._head.contentsMargins()
        shown = self._folded or [b for b in self._actions if not b.isHidden()]
        room = self.width() - m.left() - m.right() - self.more.width() - sum(b.width() for b in shown)
        fold = room < self.header.sizeHint().width()
        if fold and not self._folded:
            self._folded = shown
            for b in shown:
                b.hide()
        elif not fold and self._folded:
            for b in self._folded:
                b.show()
            self._folded = []

    def eventFilter(self, obj, e) -> bool:
        if obj is self.header and e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.header.click()
            return True
        return super().eventFilter(obj, e)

    @property
    def is_open(self) -> bool:
        return self._open

    def chrome_height(self) -> int:
        """Hauteur de l'en-tête (boutons d'action compris) et de l'espacement avant le corps."""
        return (self._head.sizeHint().height() + self._vlay.spacing() + (0 if self._sep.isHidden() else 1)
                + (FOOT_H if self._open else 0))

    def set_first(self, first: bool) -> None:
        self._sep.setHidden(first or self._card)

    def as_card(self) -> None:
        """Bloc encadré (Atelier) : en-tête en bandeau, corps aéré, sans filet ni pied ; style dans la QSS."""
        self._card = True
        for w, role in ((self, "panel-block"), (self.head_bar, "panel-block-head")):
            w.setProperty("role", role)
            w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._vlay.setContentsMargins(1, 1, 1, 1)                 # le bandeau reste dans le cadre de 1 px
        self._head.setContentsMargins(8, 2, 4, 2)
        self.header.setFixedHeight(24)
        self._sep.hide()
        self._foot.setFixedHeight(0)
        self.body.setContentsMargins(2, 6, 2, 8)                  # s'ajoute aux marges propres du corps
        self._sync()

    def wanted_height(self) -> int:
        """Hauteur souhaitée du bloc entier (en-tête + contenu du corps) ; 0 si non mesurable."""
        return self.chrome_height() + max(0, int(self.measure())) if self.measure is not None else 0

    def set_open(self, on: bool, animate: bool = True) -> None:
        if on == self._open:
            return
        self._open = on
        self._foot.setVisible(on)
        # corps extensible (arbre, liste) : pas de hauteur naturelle à animer, simple fondu
        self._collapser.set_open(on, animate and not self.stretch)
        if on and animate and self.stretch:
            anim.fade_in(self.body)
        self._sync()
        self.open_changed.emit(self.sid, on)

    def _sync(self) -> None:
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding if self._open and self.stretch
                           else QSizePolicy.Policy.Maximum)
        title = tr(self.title)
        self.header.setToolTip(tr("Replier « {title} »" if self._open else "Déplier « {title} »", title=title))
        style.name(self.header, tr("{title}, ouvert" if self._open else "{title}, replié", title=title))
        if self._t is not None:
            self.header.setIcon(icons.icon("chevron-down" if self._open else "chevron-right", self._t, 11))
        if self._card and self.head_bar.property("open") != self._open:     # coins et filet du bandeau (QSS)
            self.head_bar.setProperty("open", self._open)
            self.head_bar.style().unpolish(self.head_bar)
            self.head_bar.style().polish(self.head_bar)

    def set_tokens(self, t) -> None:
        self._t = t
        self.more.setIcon(icons.icon("more", t, 14))
        self._sync()

    def build_menu(self) -> QMenu:
        menu = QMenu(self)
        for b in self._folded:                                            # actions d'en-tête repliées faute de place
            a = menu.addAction(b.icon(), b.toolTip() or b.text() or b.accessibleName(), b.click)
            a.setEnabled(b.isEnabled())
            a.setCheckable(b.isCheckable())
            a.setChecked(b.isChecked())
        if self._folded:
            menu.addSeparator()
        if self.extra_menu is not None:
            self.extra_menu(menu)
            for a in menu.actions():                                      # actions propres au bloc : ouvrent le bloc
                a.triggered.connect(lambda *_a: self.set_open(True))
            menu.addSeparator()
        menu.addAction(tr("Réorganiser…"), self.reorder_requested.emit)
        menu.addAction(tr("Replier") if self._open else tr("Déplier"), lambda: self.set_open(not self._open))
        menu.addAction(tr("Masquer ce bloc"), lambda: self.hide_requested.emit(self.sid))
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
        self._lay.setSpacing(0)
        self._tail = QWidget()
        self._tail.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self._lay.addWidget(self._tail)
        self._detached: set[str] = set()         # blocs sortis du flux (overlay flottant)
        self._temp_shown: set[str] = set()       # blocs masqués affichés le temps d'une action
        self._fit_pending = False

    def set_header(self, w: QWidget) -> None:
        """Widget fixe en tête du panneau, au-dessus des blocs (sélecteur de bibliothèque)."""
        self._lay.insertWidget(0, w)

    def _saved(self) -> dict:
        raw = self._settings.get(KEY_BLOCKS, {})
        return raw if isinstance(raw, dict) else {}

    def add(self, section: SidebarSection) -> None:
        self.sections[section.sid] = section
        self._insert(section)
        self.apply_order(self.order())
        st = self._saved().get(section.sid, {})
        st = st if isinstance(st, dict) else {}
        section.set_open(bool(st.get("open", True)), animate=False)
        section.setVisible(bool(st.get("shown", True)))
        section.open_changed.connect(lambda *_a: self._save())
        section.open_changed.connect(lambda *_a: QTimer.singleShot(anim.NORMAL + 40, self, self.request_fit))   # fin du repli animé
        section.content_changed.connect(self.request_fit)
        section.hide_requested.connect(lambda sid: self.set_shown(sid, False))
        self._restretch()

    def _insert(self, section: SidebarSection) -> None:
        if section.sid in BOTTOM:
            self._lay.addWidget(section)                                  # sous l'espace libre : collé en bas
        else:
            self._lay.insertWidget(self._lay.indexOf(self._tail), section)

    def order(self) -> list[str]:
        return ordered(self._settings.get(KEY_ORDER), [b for b, _t in BLOCKS if b not in BOTTOM])

    def apply_order(self, ids: list[str]) -> None:
        """Replace les blocs du flux dans l'ordre `ids` (les blocs dockés en bas et les blocs sortis du flux restent)."""
        for sid in ids:
            sec = self.sections.get(sid)
            if sec is not None and sid not in BOTTOM and sid not in self._detached:
                self._lay.removeWidget(sec)
                self._insert(sec)
        self._mark_first()
        self._fit()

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
            self._mark_first()
            self.blocks_changed.emit()

    def conceal(self, sid: str) -> None:
        if sid in self._temp_shown:
            self._temp_shown.discard(sid)
            self.sections[sid].setVisible(False)
            self._mark_first()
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

    def _mark_first(self) -> None:
        """Le premier bloc visible du flux n'a pas de filet au-dessus."""
        first = True
        for i in range(self._lay.count()):
            w = self._lay.itemAt(i).widget()
            if isinstance(w, SidebarSection) and self._flow(w):
                w.set_first(first)
                first = False
        for sid in self._detached:
            self.sections[sid].set_first(True)

    def _restretch(self) -> None:
        self._mark_first()
        any_stretch = False
        for s in self.sections.values():
            k = s.stretch if s.is_open and not s.isHidden() else 0
            any_stretch = any_stretch or k > 0
            self._lay.setStretchFactor(s, k)
        self._lay.setStretchFactor(self._tail, 0 if any_stretch else 1)
        self._tail.setVisible(not any_stretch)
        self._fit()

    # --- répartition adaptative de la hauteur ----------------------------------------------------------------
    def request_fit(self) -> None:
        """Recalcul groupé (un seul passage par tour de boucle d'événements)."""
        if not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self, self._fit_now)

    def _fit_now(self) -> None:
        self._fit_pending = False
        try:
            self._fit()
        except RuntimeError:                      # widgets déjà détruits (fermeture de la fenêtre)
            pass

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self._fit()

    def _flow(self, s: SidebarSection) -> bool:
        return s.sid not in self._detached and not s.isHidden()

    def _fit(self) -> None:
        """Les blocs extensibles mesurables se partagent la hauteur restante au prorata de leur contenu : un bloc
        court garde sa hauteur de contenu, les longs se partagent le reste ; le surplus éventuel va à `_tail`."""
        flex = [s for s in self.sections.values()
                if s.stretch > 0 and s.measure is not None and s.is_open and self._flow(s)]
        if not flex or any(s.stretch > 0 and s.measure is None and s.is_open and self._flow(s)
                           for s in self.sections.values()):
            return
        lay, fixed, n = self._lay, 0, 1                                  # n : éléments visibles (la queue compte)
        for i in range(lay.count()):
            w = lay.itemAt(i).widget()
            if w is None or w is self._tail or w.isHidden() or any(w is f for f in flex):
                continue
            fixed += w.sizeHint().height()
            n += 1
        n += len(flex)
        m = lay.contentsMargins()
        avail = self.height() - m.top() - m.bottom() - lay.spacing() * (n - 1) - fixed
        want = [s.wanted_height() for s in flex]
        floors = [min(w, s.chrome_height() + MIN_ROWS_PX) for s, w in zip(flex, want)]
        alloc = share_heights(want, floors, avail)
        for s, h in zip(flex, alloc):
            lay.setStretchFactor(s, max(1, h))
        for s in self.sections.values():
            if s not in flex:
                lay.setStretchFactor(s, 0)
        lay.setStretchFactor(self._tail, max(0, avail - sum(alloc)))
        self._tail.setVisible(True)

    def set_tokens(self, t) -> None:
        for s in self.sections.values():
            s.set_tokens(t)
