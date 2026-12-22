"""Infobulle maison, discrète : remplace les QToolTip natifs de toute l'application.

Un filtre d'événements sur QApplication intercepte l'événement ToolTip (déjà retardé par le système), cherche le
texte `toolTip()` du widget survolé (ou de l'item de vue sous la souris) et affiche une petite bulle translucide
à ~6 px SOUS l'élément, centrée sur lui, retournée au-dessus s'il manque de place. Les chaînes ne changent pas :
VoiceOver continue de lire `toolTip()`. Couleurs : uniquement la QPalette du thème (ToolTipBase / ToolTipText /
Dark), aucune couleur en dur.

`show_text` / `hide_text` : points d'entrée pour le code qui affichait un QToolTip à la main (repli sur QToolTip
tant que le filtre n'est pas installé, par exemple dans les tests).
"""
from __future__ import annotations

from ui.theme.tokens import RADIUS_S
from ui.qt_safe import tolerant

import re
import time

from shiboken6 import isValid
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QAbstractTextDocumentLayout, QFont, QGuiApplication, QPainter, QPalette, QTextDocument
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QStyle, QTabBar, QToolTip, QWidget)

from ui import anim
from ui.theme.tokens import alpha, for_palette

_RICH = re.compile(r"</?[A-Za-z][^>]*>|&[A-Za-z#0-9]+;")     # équivalent de Qt::mightBeRichText
GAP = 6                      # px entre l'élément et la bulle
MAX_W = 320                  # largeur maximale de la bulle (px, texte compris)
PAD_X, PAD_Y = 8, 4          # remplissage réduit
RADIUS = RADIUS_S
SHADOW_PX = 8                # marge réservée à l'ombre douce
BG_ALPHA = 0.93              # fond légèrement translucide
POINT_SIZE = 11.5            # pt (11–12)
FADE_MS = 120
CHAIN_S = 0.5                # une infobulle ouverte moins de 0,5 s après la fermeture de la précédente : sans fondu

_HIDE_EVENTS = frozenset({QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.Wheel,
                          QEvent.Type.KeyPress, QEvent.Type.Leave, QEvent.Type.WindowDeactivate,
                          QEvent.Type.FocusOut, QEvent.Type.Hide, QEvent.Type.Close})


class TipBubble(QWidget):
    """Fenêtre sans bordure, translucide, qui ne prend ni le focus ni la souris."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._doc = QTextDocument(self)
        self._doc.setDocumentMargin(0)
        self._body = QRect()
        self._anim = None
        self._closed_at = float('-inf')
        self.setObjectName("TipBubble")

    # --- contenu ---------------------------------------------------------------------------------------
    def set_text(self, text: str) -> None:
        font = QFont(QApplication.font())
        font.setPointSizeF(POINT_SIZE)
        self.setFont(font)
        doc = self._doc
        doc.setDefaultFont(font)
        if _RICH.search(text):
            doc.setHtml(text)
        else:
            doc.setPlainText(text)
        doc.setTextWidth(-1)
        w = min(doc.idealWidth(), MAX_W - 2 * PAD_X)
        doc.setTextWidth(w)
        bw = int(doc.idealWidth() + 0.999) + 2 * PAD_X
        bh = int(doc.size().height() + 0.999) + 2 * PAD_Y
        doc.setTextWidth(bw - 2 * PAD_X)
        self._body = QRect(SHADOW_PX, SHADOW_PX, bw, bh)
        self.resize(bw + 2 * SHADOW_PX, bh + 2 * SHADOW_PX)

    def body_size(self) -> tuple[int, int]:
        return self._body.width(), self._body.height()

    # --- dessin ----------------------------------------------------------------------------------------
    def paintEvent(self, _e) -> None:                                  # noqa: N802
        pal = self.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        shadow = for_palette(pal).shadow
        for i in range(SHADOW_PX, 0, -1):                              # ombre très douce : couches concentriques
            p.setBrush(alpha(shadow, 0.012 + 0.006 * (SHADOW_PX - i) / SHADOW_PX))
            p.drawRoundedRect(QRectF(self._body).adjusted(-i, -i + 2, i, i + 2), RADIUS + i, RADIUS + i)
        bg = pal.color(QPalette.ColorRole.ToolTipBase)
        bg.setAlphaF(BG_ALPHA)
        edge = pal.color(QPalette.ColorRole.Dark)
        edge.setAlphaF(0.9)
        p.setBrush(bg)
        p.setPen(edge)
        p.drawRoundedRect(QRectF(self._body).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)
        p.translate(self._body.left() + PAD_X, self._body.top() + PAD_Y)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        text_pal = QPalette(pal)
        text_pal.setColor(QPalette.ColorRole.Text, pal.color(QPalette.ColorRole.ToolTipText))
        ctx.palette = text_pal
        self._doc.documentLayout().draw(p, ctx)
        p.end()

    # --- affichage -------------------------------------------------------------------------------------
    def popup(self, anchor: QRect, global_pos: QPoint) -> None:
        """`anchor` : rectangle de l'élément en coordonnées globales."""
        w, h = self.body_size()
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.screenAt(global_pos) \
            or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = anchor.center().x() - w // 2
        y = anchor.bottom() + 1 + GAP
        if y + h > area.bottom():                                       # pas de place en bas : au-dessus
            y = anchor.top() - GAP - h
        x = max(area.left() + 2, min(x, area.right() - w - 2))
        y = max(area.top() + 2, min(y, area.bottom() - h - 2))
        self.move(x - SHADOW_PX, y - SHADOW_PX)
        anim.stop(self._anim)
        if not self.isVisible():
            chained = time.monotonic() - self._closed_at < CHAIN_S
            self.setWindowOpacity(0.0 if anim.enabled() and not chained else 1.0)
            self.show()
            if not chained:
                self._anim = anim.value(self, 0.0, 1.0, self.setWindowOpacity, ms=FADE_MS)
        else:
            self.setWindowOpacity(1.0)
        self.update()

    def dismiss(self) -> None:
        anim.stop(self._anim)
        self._anim = None
        self._closed_at = time.monotonic()
        self.hide()


class TooltipFilter(QObject):
    """Filtre d'application : remplace l'affichage des QToolTip par `TipBubble`."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._bubble: TipBubble | None = None
        self._anchor: QWidget | None = None
        self._rect = QRect()            # élément affiché, en coordonnées globales
        self._text = ""
        self._pending: tuple | None = None   # (widget, pos, texte, rect) en attente du délai `tooltip_delay_ms`
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._fire)

    def _fire(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None and isValid(pending[0]):
            self.show_text(pending[1], pending[2], pending[0], pending[3])

    @property
    def bubble(self) -> TipBubble:
        """La bulle (recréée si le ménage des fenêtres de premier niveau l'a détruite)."""
        if self._bubble is None or not isValid(self._bubble):
            self._bubble = TipBubble()
        return self._bubble

    # --- API -------------------------------------------------------------------------------------------
    def show_text(self, global_pos: QPoint, text: str, widget: QWidget | None, rect: QRect | None = None) -> None:
        """Affiche `text` sous `rect` (coordonnées de `widget`) ; sans `rect`, sous le widget entier."""
        if not text:
            self.hide()
            return
        if widget is not None:
            local = rect if rect is not None else widget.rect()
            anchor = QRect(widget.mapToGlobal(local.topLeft()), local.size())
        else:
            anchor = QRect(global_pos, global_pos)
        if self.bubble.isVisible() and text == self._text and anchor == self._rect:
            return
        self._anchor, self._rect, self._text = widget, anchor, text
        self.bubble.set_text(text)
        self.bubble.popup(anchor, global_pos)

    def hide(self) -> None:
        self._timer.stop()
        self._pending = None
        self._anchor, self._text = None, ""
        if self._bubble is not None and isValid(self._bubble) and self._bubble.isVisible():
            self._bubble.dismiss()

    # --- résolution du texte ---------------------------------------------------------------------------
    @staticmethod
    def _resolve(obj: QWidget, pos: QPoint) -> tuple[str, QWidget, QRect] | None:
        """(texte, widget, rectangle local de l'élément) ou None. `pos` : coordonnées locales à `obj`."""
        w, p = obj, pos
        while w is not None:
            view = w.parent() if isinstance(w.parent(), QAbstractItemView) else None
            if view is not None and view.viewport() is w:
                custom = getattr(view, "tip_at", None)
                if custom is not None:
                    res = custom(p)
                    if res is not None:
                        text, rect = res
                        return (text, w, rect) if text else None
                idx = view.indexAt(p)
                if idx.isValid():
                    text = idx.data(Qt.ItemDataRole.ToolTipRole)
                    if text:
                        return str(text), w, view.visualRect(idx)
            elif isinstance(w, QTabBar) and w.tabAt(p) >= 0:
                text = w.tabToolTip(w.tabAt(p))
                if text:
                    return text, w, w.tabRect(w.tabAt(p))
            elif w.toolTip():
                return w.toolTip(), w, w.rect()
            if w.isWindow():
                return None
            p = w.mapToParent(p)
            w = w.parentWidget()
        return None

    # --- filtre ----------------------------------------------------------------------------------------
    @tolerant
    def eventFilter(self, obj, e) -> bool:                              # noqa: N802
        t = e.type()
        if t == QEvent.Type.ToolTip:
            if not _enabled:
                return True                 # avalé : ne pas désinstaller, sinon le QToolTip natif apparaîtrait
            if not isinstance(obj, QWidget) or obj is self.bubble or obj.window() is self.bubble:
                return False
            res = self._resolve(obj, e.pos())
            if res is None:
                if self._anchor is not None and not self._rect.contains(e.globalPos()):
                    self.hide()
                return False                # rien de personnalisé : comportement Qt (rien ne s'affichera)
            text, w, rect = res
            if not text:
                self.hide()
                return True
            delay = w.property("tooltip_delay_ms")      # remplace le délai système pour ce widget
            if delay and self._anchor is not w:
                if self._pending is None or self._pending[0] is not w or self._pending[2:] != (text, rect):
                    wake = w.style().styleHint(QStyle.StyleHint.SH_ToolTip_WakeUpDelay)
                    self._pending = (w, e.globalPos(), text, rect)
                    self._timer.start(max(0, int(delay) - wake))
                return True
            self.show_text(e.globalPos(), text, w, rect)
            return True
        if self._pending is not None and obj is self._pending[0] and t in _HIDE_EVENTS:
            self.hide()
        if self._anchor is None:
            return False
        if not isValid(self._anchor):                                   # widget détruit pendant l'affichage
            self.hide()
            return False
        if t in _HIDE_EVENTS and obj is not self.bubble:
            if t in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.FocusOut):
                if obj is self._anchor or (isinstance(obj, QWidget) and obj.isAncestorOf(self._anchor)):
                    self.hide()
            else:
                self.hide()
        elif t == QEvent.Type.MouseMove and isinstance(obj, QWidget) and obj is self._anchor:
            if not self._rect.contains(obj.mapToGlobal(e.position().toPoint())):
                self.hide()                 # la souris a quitté l'élément (item d'une vue)
        return False


_filter: TooltipFilter | None = None
_enabled = True                      # Réglages › Interface : « Infobulles »


def set_enabled(on: bool) -> None:
    """Active/désactive les infobulles au survol (les `show_text` explicites restent affichés)."""
    global _enabled
    _enabled = bool(on)
    if not _enabled:
        hide_text()


def follow(settings) -> None:
    set_enabled(not settings.get("hide_tooltips"))


def install(app: QApplication | None = None) -> TooltipFilter:
    """Installe le filtre (idempotent)."""
    global _filter
    app = app or QApplication.instance()
    if _filter is None:
        _filter = TooltipFilter(app)
        app.installEventFilter(_filter)
    return _filter


def uninstall() -> None:
    global _filter
    if _filter is not None:
        _filter.hide()
        QApplication.instance().removeEventFilter(_filter)
        _filter.deleteLater()
        _filter = None


def installed() -> bool:
    return _filter is not None


def show_text(global_pos: QPoint, text: str, widget: QWidget | None = None, rect: QRect | None = None) -> None:
    """Infobulle à la demande (remplace `QToolTip.showText`) ; `rect` : élément ciblé, coordonnées de `widget`."""
    if _filter is not None:
        _filter.show_text(global_pos, text, widget, rect)
    elif text:
        QToolTip.showText(global_pos, text, widget)
    else:
        QToolTip.hideText()


def hide_text() -> None:
    if _filter is not None:
        _filter.hide()
    else:
        QToolTip.hideText()
