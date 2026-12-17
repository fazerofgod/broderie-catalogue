"""Explorer : bloc d'actions (lien, « + », bookmark) sur la vignette survolée ; un survol de 250 ms place la fiche en tête du préchargement."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton, QWidget

from core import explore
from core.i18n import tr
from ui import style
from ui.theme import icons

HIDE_DELAY_MS, PRIORITY_MS = 200, 250


class _Overlay(QFrame):
    """Bloc d'actions posé sur le coin de la vignette survolée ; seules les actions disponibles sont visibles."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ExploreOverlay")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        self.link_btn, self.add_btn, self.fav_btn = QToolButton(), QToolButton(), QToolButton()
        for b, tip in ((self.link_btn, tr("Ouvrir la page du site")), (self.add_btn, tr("Ajouter à la collection")),
                       (self.fav_btn, tr("Ajouter aux bookmarks"))):
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            style.name(b, tip)
            lay.addWidget(b)
        self.hide()


class ExploreHover(QObject):
    """Filtre d'événements du viewport de la grille (grid.py reste intact) : actions et carte du résultat survolé."""

    def __init__(self, grid, state, search, actions, runner) -> None:
        super().__init__(grid)
        self._grid, self._search, self._actions, self._runner = grid, search, actions, runner
        self._vp = grid.viewport()
        self.overlay = _Overlay(self._vp)
        self.current: int | None = None
        self._prio_timer = QTimer(self, singleShot=True, interval=PRIORITY_MS)      # survol 250 ms : fiche lue en priorité
        self._prio_timer.timeout.connect(lambda: self.current is not None and search.prioritize(self.current))
        self._hide_timer = QTimer(self, singleShot=True, interval=HIDE_DELAY_MS)
        self._hide_timer.timeout.connect(self._maybe_hide)
        self.overlay.link_btn.clicked.connect(lambda: self.current is not None and grid.link_requested.emit(self.current))
        self.overlay.add_btn.clicked.connect(lambda: self._act(lambda r: actions.add_to_collection(r, search.query)))
        self.overlay.fav_btn.clicked.connect(lambda: self._act(actions.toggle_favorite))
        actions.favorites_changed.connect(self._sync_fav)
        state.reset.connect(lambda *_a: self.hide())
        self._vp.installEventFilter(self)

    def _act(self, fn) -> None:
        r = self._search.result_of(self.current) if self.current is not None else None
        if r is not None:
            fn(r)

    def hide(self) -> None:
        self._grid.delegate.actions_on = None
        if self.current is not None:
            self._vp.update()                                   # le repère de bookmark de la carte reprend sa place
        self.current = None
        self._prio_timer.stop()
        self.overlay.hide()

    def eventFilter(self, obj, e) -> bool:
        t = e.type()
        if t == QEvent.Type.MouseMove:
            m, _zone = self._grid.hit_test(e.position().toPoint())
            if m is not None and m.id != self.current and self._search.result_of(m.id) is not None:
                self._enter(m.id)
            elif m is None or self._search.result_of(m.id) is None:
                self._hide_timer.start()
        elif t in (QEvent.Type.Leave, QEvent.Type.Wheel, QEvent.Type.Resize):
            self._hide_timer.start() if t == QEvent.Type.Leave else self.hide()
            if t == QEvent.Type.Resize:
                QTimer.singleShot(0, self._search.relayout)     # colonnes changées : en-têtes de groupe recalés
        return False

    def _maybe_hide(self) -> None:
        pos = self._vp.mapFromGlobal(QCursor.pos())
        m, _z = self._grid.hit_test(pos)
        if self.current is not None and (self.overlay.geometry().contains(pos) or (m is not None and m.id == self.current)):
            return
        self.hide()

    def _enter(self, motif_id: int) -> None:
        self.current = motif_id
        self._grid.delegate.actions_on = motif_id
        self._sync_fav()
        self.overlay.show()
        self.overlay.raise_()
        self._vp.update()
        self._prio_timer.start()

    def _sync_fav(self) -> None:
        r = self._search.result_of(self.current) if self.current is not None else None
        t = self._grid.delegate.tokens
        fav = r is not None and self._actions.is_favorite(r.key)
        can = r is not None and explore.can_download(r)
        self.overlay.link_btn.setIcon(icons.icon("link", t, 18))
        self.overlay.link_btn.setVisible(r is not None and bool(r.page_url))
        self.overlay.link_btn.setToolTip(r.page_url if r is not None and r.page_url else tr("Ouvrir la page du site"))
        self.overlay.add_btn.setIcon(icons.icon("plus", t, 18))
        self.overlay.add_btn.setVisible(can)
        self.overlay.fav_btn.setIcon(icons.icon("bookmark-fill" if fav else "bookmark", t, 18, accent=fav))
        tip = tr("Retirer des bookmarks") if fav else tr("Ajouter aux bookmarks")
        self.overlay.fav_btn.setToolTip(tip)
        style.name(self.overlay.fav_btn, tip)
        if self.current is not None:                            # largeur du bloc selon les actions disponibles
            self.overlay.adjustSize()
            idx = self._grid.motifs.index(self._grid.motifs.row_of(self.current))
            self.overlay.move(self._grid.delegate.card_rect(self._grid.visualRect(idx)).right() - self.overlay.width() - 6,
                              self._grid.delegate.card_rect(self._grid.visualRect(idx)).top() + 6)
