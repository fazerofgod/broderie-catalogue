"""Panneau droit à onglets : chaque onglet est un `PanelTab`, le 3e est donc remplaçable.

Une page « superposée » (mode classement) peut remplacer provisoirement les onglets : la barre d'onglets est
masquée, l'onglet courant est mémorisé et rétabli à la sortie."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetricsF, QKeyEvent, QPainter
from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from core.i18n import tr
from ui import anim, style
from ui.theme import tokens as tk


@dataclass(frozen=True)
class PanelTab:
    """Un onglet. `widget` peut fournir `set_tokens(t)` ; rien d'autre n'est exigé."""
    id: str
    title: str
    widget: QWidget


class TabStrip(QWidget):
    """Onglets à repère glissant ; flèches gauche/droite au clavier."""
    chosen = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.titles: list[str] = []
        self.hidden: set[int] = set()           # onglets masqués (ni dessinés, ni cliquables, ni atteints au clavier)
        self.badges: dict[int, int] = {}
        self._cur = 0
        self._pos = 0.0
        self._hover = -1
        self._anim = None
        self._t: tk.Tokens = tk.JOUR
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_tokens(self, t) -> None:
        self._t = t
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(220, 36)

    def minimumSizeHint(self) -> QSize:
        return QSize(180, 36)

    def current(self) -> int:
        return self._cur

    def set_current(self, i: int) -> None:
        if not 0 <= i < len(self.titles):
            return
        anim.stop(self._anim)
        self._cur = i
        self._anim = anim.value(self, self._pos, i, self._step, ms=anim.NORMAL)
        style.name(self, tr("Onglets : {title} sélectionné", title=self.titles[i]))

    def set_badge(self, i: int, n: int) -> None:
        if self.badges.get(i, 0) != n:
            self.badges[i] = n
            self.update()

    def _step(self, v) -> None:
        self._pos = float(v)
        self.update()

    def _label(self, i: int) -> str:
        n = self.badges.get(i, 0)
        return f"{self.titles[i]} · {n}" if n else self.titles[i]

    def _font(self, bold: bool) -> QFont:
        f = QFont(self.font())
        f.setPointSizeF(self._pt())
        f.setWeight(f.Weight.DemiBold if bold else f.Weight.Normal)
        return f

    def _pt(self) -> float:
        """Corps du texte : 12 pt, réduit jusqu'à 10 pt si les onglets ne tiennent pas dans la largeur."""
        vis = [k for k in range(len(self.titles)) if k not in self.hidden]
        for pt in (12.0, 11.5, 11.0, 10.5, 10.0):
            f = QFont(self.font())
            f.setPointSizeF(pt)
            f.setWeight(f.Weight.DemiBold)
            fm = QFontMetricsF(f)
            if sum(fm.horizontalAdvance(self._label(k)) + 12 for k in vis) <= self.width() - 16:
                break
        return pt

    def _widths(self) -> list[float]:
        """Largeur de chaque onglet (0 si masqué) : égale si tout tient, sinon proportionnelle au texte."""
        vis = [k for k in range(len(self.titles)) if k not in self.hidden]
        avail = self.width() - 16
        fm = QFontMetricsF(self._font(True))
        nat = {k: fm.horizontalAdvance(self._label(k)) + 12 for k in vis}
        out = [0.0] * len(self.titles)
        equal = avail / max(1, len(vis))
        tight = bool(vis) and max(nat.values()) > equal
        total = sum(nat.values()) or 1.0
        for k in vis:
            out[k] = avail * nat[k] / total if tight else equal
        return out

    def _rect(self, i: float) -> QRectF:
        """Rectangle de l'onglet `i` (interpolé entre deux onglets pendant l'animation)."""
        w = self._widths()
        vis_w = [x for x in w if x] or [1.0]
        mean = sum(vis_w) / len(vis_w)
        wk = lambda k: w[k] or mean                                                # noqa: E731
        left = lambda k: 8 + sum(w[:k])                                            # noqa: E731
        lo = int(i)
        hi = min(lo + 1, len(w) - 1)
        f = i - lo
        return QRectF(left(lo) + f * (left(hi) - left(lo)), 4, wk(lo) + f * (wk(hi) - wk(lo)), self.height() - 8)

    def set_hidden(self, i: int, hidden: bool) -> None:
        if (i in self.hidden) != hidden:
            self.hidden.symmetric_difference_update({i})
            self.update()

    def paintEvent(self, _e) -> None:
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i in range(len(self.titles)):
            if i in self.hidden:
                continue
            r = self._rect(i)
            if i == self._hover and i != self._cur:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(tk.qcolor(t.hover))
                p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 6, 6)
            f = self._font(i == self._cur)
            p.setFont(f)
            p.setPen(tk.qcolor(t.text if i == self._cur else t.text2))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter,
                       QFontMetricsF(f).elidedText(self._label(i), Qt.TextElideMode.ElideRight, r.width() - 4))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.selection if not t.dark else t.focus))
        bar = self._rect(self._pos)
        p.drawRoundedRect(QRectF(bar.center().x() - 14, self.height() - 3, 28, 2.5), 1.2, 1.2)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(tk.qcolor(t.focus))
            p.drawRoundedRect(self._rect(self._cur).adjusted(2, 1, -2, -2), 6, 6)
        p.end()

    def _index_at(self, x: float) -> int:
        edge = 8.0
        for k, w in enumerate(self._widths()):
            if w and edge <= x < edge + w:
                return k
            edge += w
        return -1

    def mouseMoveEvent(self, e) -> None:
        i = self._index_at(e.position().x())
        if i != self._hover:
            self._hover = i
            self.setToolTip(self.titles[i] if i >= 0 else "")      # libellé complet si élidé
            self.update()

    def leaveEvent(self, _e) -> None:
        self._hover = -1
        self.update()

    def mousePressEvent(self, e) -> None:
        i = self._index_at(e.position().x())
        if i >= 0:
            self.chosen.emit(i)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        d = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if d is None:
            super().keyPressEvent(e)
            return
        vis = [k for k in range(len(self.titles)) if k not in self.hidden]
        if self._cur in vis:
            self.chosen.emit(vis[(vis.index(self._cur) + d) % len(vis)])


class RightPanel(QWidget):
    tab_changed = Signal(str)

    def __init__(self, tabs: list[PanelTab], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("RightPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.tabs = list(tabs)
        self.strip = TabStrip()
        self.strip.titles = [t.title for t in self.tabs]
        self.stack = QStackedWidget()
        for t in self.tabs:
            self.stack.addWidget(t.widget)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.strip)
        lay.addWidget(self.stack, 1)
        self._cur = 0                           # onglet courant (distinct de la page affichée si la superposition est active)
        self._overlay: QWidget | None = None
        self.overlay_on = False
        self._alt: QWidget | None = None                 # panneaux d'une page (Atelier) : remplacent les onglets
        self.alt_on = False
        self.strip.chosen.connect(self.show_index)
        self.strip.set_current(0)

    # --- page superposée (mode classement) -----------------------------------------------------------
    def set_overlay(self, widget: QWidget) -> None:
        """Enregistre la page qui remplace les onglets en mode classement (ajoutée à la pile, hors onglets)."""
        self._overlay = widget
        self.stack.addWidget(widget)

    def set_alt(self, widget: QWidget) -> None:
        """Enregistre les panneaux propres à une page (hors onglets, barre d'onglets masquée tant qu'ils sont actifs)."""
        self._alt = widget
        self.stack.addWidget(widget)

    def set_alt_active(self, on: bool) -> None:
        on = bool(on) and self._alt is not None
        if on == self.alt_on:
            return
        self.alt_on = on
        self.strip.setVisible(not on and not self.overlay_on)
        if on:
            self.stack.setCurrentWidget(self._alt)
        else:
            self.stack.setCurrentWidget(self._overlay if self.overlay_on else self.tabs[self._cur].widget)

    def set_overlay_active(self, on: bool) -> None:
        """Affiche la page superposée sans onglets (True) ou rétablit les onglets et l'onglet courant (False)."""
        on = bool(on) and self._overlay is not None
        if on == self.overlay_on:
            return
        self.overlay_on = on
        self.strip.setVisible(not on)
        if on:
            self.stack.setCurrentWidget(self._overlay)
            anim.fade_in(self._overlay, anim.FAST)
        else:
            self.stack.setCurrentIndex(self._cur)
            anim.fade_in(self.tabs[self._cur].widget, anim.FAST)

    def show_index(self, i: int) -> None:
        if self.overlay_on or self.alt_on or not 0 <= i < len(self.tabs) or i == self._cur or i in self.strip.hidden:
            return
        self._cur = i
        self.strip.set_current(i)
        self.stack.setCurrentIndex(i)
        anim.fade_in(self.tabs[i].widget, anim.FAST)
        self.tab_changed.emit(self.tabs[i].id)

    def show_tab(self, tab_id: str) -> None:
        self.show_index(next((i for i, t in enumerate(self.tabs) if t.id == tab_id), -1))

    def set_tab_visible(self, tab_id: str, on: bool) -> None:
        """Affiche/masque l'onglet ; masqué alors qu'il est courant : repli sur « properties »."""
        i = next((k for k, t in enumerate(self.tabs) if t.id == tab_id), -1)
        if i < 0:
            return
        self.strip.set_hidden(i, not on)
        if not on and self._cur == i:
            if self.overlay_on:                          # repli silencieux : l'onglet s'affichera à la sortie
                self._cur = next((k for k, t in enumerate(self.tabs) if t.id == "properties"), 0)
                self.strip.set_current(self._cur)
            else:
                self.show_tab("properties")

    def is_tab_visible(self, tab_id: str) -> bool:
        return all(t.id != tab_id or k not in self.strip.hidden for k, t in enumerate(self.tabs))

    @property
    def current_id(self) -> str:
        return self.tabs[self._cur].id

    def set_badge(self, tab_id: str, n: int) -> None:
        for i, t in enumerate(self.tabs):
            if t.id == tab_id:
                self.strip.set_badge(i, n)

    def set_tokens(self, t) -> None:
        self.strip.set_tokens(t)
        for tab in self.tabs:
            if hasattr(tab.widget, "set_tokens"):
                tab.widget.set_tokens(t)
        if self._overlay is not None and hasattr(self._overlay, "set_tokens"):
            self._overlay.set_tokens(t)
        if self._alt is not None and hasattr(self._alt, "set_tokens"):
            self._alt.set_tokens(t)
