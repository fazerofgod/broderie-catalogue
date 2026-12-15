"""Explorer : boutons « + » / favori sur la vignette survolée et carte de détails du résultat (image, taille, site, lien)."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtGui import QCursor, QFontMetrics, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from core import explore
from core.i18n import tr
from ui import style
from ui.theme import icons

CARD_DELAY_MS, HIDE_DELAY_MS, IMG_PX, MAX_IMAGES = 350, 200, 150, 3


class _Overlay(QFrame):
    """Deux boutons posés sur le coin de la vignette survolée."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ExploreOverlay")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        self.add_btn, self.fav_btn = QToolButton(), QToolButton()
        for b, tip in ((self.add_btn, tr("Ajouter à la collection")), (self.fav_btn, tr("Ajouter aux favoris"))):
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            style.name(b, tip)
            lay.addWidget(b)
        self.hide()


class _Card(QFrame):
    """Carte flottante (sans prise de focus ni de souris) : galerie, titre, site, infos, lien."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setProperty("role", "card")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.images = QHBoxLayout()
        self.title = QLabel()
        self.title.setProperty("role", "title")
        self.title.setWordWrap(True)
        self.lines = QLabel()
        self.lines.setWordWrap(True)
        self.link = QLabel()
        self.link.setProperty("role", "secondary")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addLayout(self.images)
        for w in (self.title, self.lines, self.link):
            lay.addWidget(w)
        self.setFixedWidth(IMG_PX * MAX_IMAGES + 60)
        self.labels: dict[str, QLabel] = {}            # URL d'image -> étiquette

    def fill(self, r: explore.Result, pixmaps: dict[str, QPixmap]) -> None:
        while self.images.count():
            self.images.takeAt(0).widget().deleteLater()
        self.labels = {}
        for url in list(dict.fromkeys(u for u in (*r.images, r.thumb_url) if u))[:MAX_IMAGES]:
            lab = QLabel()
            lab.setFixedSize(IMG_PX, IMG_PX)
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.labels[url] = lab
            self.set_image(url, pixmaps.get(url))
            self.images.addWidget(lab)
        self.images.addStretch(1)
        self.title.setText(r.title)
        site = explore.source_names().get(r.source, r.source)
        parts = [tr("Site : {site}", site=site)]
        if r.info:
            parts.append(tr("Taille / format : {info}", info=r.info))
        if r.license:
            parts.append(r.license)
        if r.tags:
            parts.append(tr("Mots-clés : {tags}", tags=", ".join(r.tags[:8])))
        if not explore.can_download(r):
            parts.append(tr("Pas de téléchargement direct : « + » ouvre la page du site."))
        self.lines.setText("\n".join(parts))
        self.link.setText(QFontMetrics(self.link.font()).elidedText(r.page_url, Qt.TextElideMode.ElideMiddle,
                                                                    self.width() - 24))
        self.adjustSize()

    def set_image(self, url: str, pm: QPixmap | None) -> None:
        lab = self.labels.get(url)
        if lab is not None and pm is not None and not pm.isNull():
            lab.setPixmap(pm.scaled(IMG_PX, IMG_PX, Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation))


class ExploreHover(QObject):
    """Filtre d'événements du viewport de la grille (grid.py reste intact) : actions et carte du résultat survolé."""

    def __init__(self, grid, state, search, actions, runner) -> None:
        super().__init__(grid)
        self._grid, self._search, self._actions, self._runner = grid, search, actions, runner
        self._vp = grid.viewport()
        self.overlay = _Overlay(self._vp)
        self.card = _Card()
        self.current: int | None = None
        self._pm: dict[str, QPixmap] = {}
        self._card_timer = QTimer(self, singleShot=True, interval=CARD_DELAY_MS)
        self._card_timer.timeout.connect(self._show_card)
        self._hide_timer = QTimer(self, singleShot=True, interval=HIDE_DELAY_MS)
        self._hide_timer.timeout.connect(self._maybe_hide)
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
        self.current = None
        self._card_timer.stop()
        self.overlay.hide()
        self.card.hide()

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
        elif t == QEvent.Type.MouseButtonPress:
            self.card.hide()
        return False

    def _maybe_hide(self) -> None:
        pos = self._vp.mapFromGlobal(QCursor.pos())
        m, _z = self._grid.hit_test(pos)
        if self.current is not None and (self.overlay.geometry().contains(pos) or (m is not None and m.id == self.current)):
            return
        self.hide()

    def _enter(self, motif_id: int) -> None:
        self.current = motif_id
        idx = self._grid.motifs.index(self._grid.motifs.row_of(motif_id))
        card = self._grid.delegate.card_rect(self._grid.visualRect(idx))
        self._sync_fav()
        self.overlay.adjustSize()
        self.overlay.move(card.right() - self.overlay.width() - 6, card.top() + 6)
        self.overlay.show()
        self.overlay.raise_()
        self.card.hide()
        self._card_timer.start()

    def _sync_fav(self) -> None:
        r = self._search.result_of(self.current) if self.current is not None else None
        t = self._grid.delegate.tokens
        fav = r is not None and self._actions.is_favorite(r.key)
        self.overlay.add_btn.setIcon(icons.icon("plus", t, 18))
        self.overlay.fav_btn.setIcon(icons.icon("star", t, 18, accent=fav))
        tip = tr("Retirer des favoris") if fav else tr("Ajouter aux favoris")
        self.overlay.fav_btn.setToolTip(tip)

    def _show_card(self) -> None:
        r = self._search.result_of(self.current) if self.current is not None else None
        if r is None:
            return
        self.card.fill(r, self._pm)
        tile = self._vp.mapToGlobal(self.overlay.geometry().topLeft())
        screen = QApplication.screenAt(tile) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        x = tile.x() - self.card.width() - 8
        if x < area.left():
            x = tile.x() + self.overlay.width() + 8
        self.card.move(QPoint(min(x, area.right() - self.card.width()), min(max(tile.y(), area.top()),
                                                                           area.bottom() - self.card.height())))
        self.card.show()
        todo = [u for u in self.card.labels if u not in self._pm]
        if todo:
            self._runner.submit(lambda tc: self._fetch(tc, r, todo), key="explore-hover", on_event=self._image)

    @staticmethod
    def _fetch(tc, r: explore.Result, urls: list[str]) -> None:
        for u in urls:
            if tc.cancelled:
                return
            try:
                tc.event((u, explore.thumbnail(u, r.source, cancel=tc.cancel)))
            except Exception:                           # une image manquante ne gêne pas les autres
                continue

    def _image(self, item) -> None:
        pm = QPixmap()
        if pm.loadFromData(item[1]):
            self._pm[item[0]] = pm
            self.card.set_image(item[0], pm)
