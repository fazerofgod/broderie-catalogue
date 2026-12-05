"""Panneau droit à onglets : chaque onglet est un `PanelTab`, le 3e est donc remplaçable.

Une page « superposée » (mode classement) peut remplacer provisoirement les onglets : la barre d'onglets est
masquée, l'onglet courant est mémorisé et rétabli à la sortie."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QPainter
from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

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
        style.name(self, f"Onglets : {self.titles[i]} sélectionné")

    def set_badge(self, i: int, n: int) -> None:
        if self.badges.get(i, 0) != n:
            self.badges[i] = n
            self.update()

    def _step(self, v) -> None:
        self._pos = float(v)
        self.update()

    def _slot(self, i: float) -> float:
        """Position visuelle de l'onglet `i` parmi les onglets visibles (interpolée pendant l'animation)."""
        pos = lambda k: k - sum(1 for h in self.hidden if h < k)                    # noqa: E731
        lo = int(i)
        hi = min(lo + 1, len(self.titles) - 1)
        return pos(lo) + (i - lo) * (pos(hi) - pos(lo))

    def _width(self) -> float:
        return (self.width() - 16) / max(1, len(self.titles) - len(self.hidden))

    def _rect(self, i: float) -> QRectF:
        w = self._width()
        return QRectF(8 + self._slot(i) * w, 4, w, self.height() - 8)

    def set_hidden(self, i: int, hidden: bool) -> None:
        if (i in self.hidden) != hidden:
            self.hidden.symmetric_difference_update({i})
            self.update()

    def paintEvent(self, _e) -> None:
        t = self._t
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = p.font()
        f.setPointSizeF(12.0)
        for i, title in enumerate(self.titles):
            if i in self.hidden:
                continue
            r = self._rect(i)
            if i == self._hover and i != self._cur:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(tk.qcolor(t.hover))
                p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 6, 6)
            f.setWeight(f.Weight.DemiBold if i == self._cur else f.Weight.Normal)
            p.setFont(f)
            p.setPen(tk.qcolor(t.text if i == self._cur else t.text2))
            n = self.badges.get(i, 0)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{title} · {n}" if n else title)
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
        vis = [k for k in range(len(self.titles)) if k not in self.hidden]
        n = int((x - 8) // self._width())
        return vis[n] if 0 <= n < len(vis) else -1

    def mouseMoveEvent(self, e) -> None:
        i = self._index_at(e.position().x())
        if i != self._hover:
            self._hover = i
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
        self.strip.chosen.connect(self.show_index)
        self.strip.set_current(0)

    # --- page superposée (mode classement) -----------------------------------------------------------
    def set_overlay(self, widget: QWidget) -> None:
        """Enregistre la page qui remplace les onglets en mode classement (ajoutée à la pile, hors onglets)."""
        self._overlay = widget
        self.stack.addWidget(widget)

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
        if self.overlay_on or not 0 <= i < len(self.tabs) or i == self._cur or i in self.strip.hidden:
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
