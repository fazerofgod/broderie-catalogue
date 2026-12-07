"""Socle d'une page de Réglages : groupes titrés, réglages recherchables, « Rétablir les valeurs par défaut »."""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QToolButton, QScrollArea, QVBoxLayout, QWidget)

from core.i18n import tr
from ui import dialogs, style


def fold(text: str) -> str:
    """Texte comparable pour la recherche : minuscules, sans accents."""
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").casefold()) if not unicodedata.combining(c))


@dataclass
class Entry:
    frame: QFrame
    title: str
    haystack: str
    key: str | None


def search_field(name: str, placeholder: str) -> QLineEdit:
    """Champ de recherche avec bouton d'effacement nommé (accessibilité)."""
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setClearButtonEnabled(True)
    style.name(e, name)
    for b in e.findChildren(QToolButton):
        style.name(b, tr("Effacer la recherche"))
    return e


def box(*items, spacing: int = 6) -> QWidget:
    """Empile des widgets/layouts sans marge (un réglage = un bloc)."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(spacing)
    for it in items:
        lay.addWidget(it) if isinstance(it, QWidget) else lay.addLayout(it)
    return w


def row(*widgets: QWidget, stretch: bool = True) -> QHBoxLayout:
    lay = QHBoxLayout()
    for w in widgets:
        lay.addWidget(w)
    if stretch:
        lay.addStretch(1)
    return lay


def button(text: str, slot=None, name: str | None = None) -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    style.name(b, name or text)
    if slot:
        b.clicked.connect(slot)
    return b


class SettingsPage(QWidget):
    """Page défilante : `group()` ouvre un groupe titré, `add()` ajoute un réglage (cadre recherchable)."""

    def __init__(self, sid: str, title: str, icon: str, reset: Callable[[], None] | None = None,
                 reset_hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sid, self.title, self.icon = sid, title, icon
        self._reset, self._group = reset, ""
        self.entries: list[Entry] = []
        self._hits: list[QFrame] = []
        body = QWidget()
        self._lay = QVBoxLayout(body)
        self._lay.setContentsMargins(24, 20, 24, 20)
        self._lay.setSpacing(8)
        head = QLabel(title)
        head.setProperty("role", "title")
        style.name(head, title)
        self._lay.addWidget(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        style.name(self.scroll, tr("Réglages : {title}", title=title))
        self.reset_btn = button(tr("Rétablir les valeurs par défaut"), self.reset_to_defaults,
                                tr("Rétablir les valeurs par défaut de la section {title}", title=title))
        self.reset_btn.setProperty("role", "danger")
        self.reset_btn.setVisible(reset is not None)
        self._reset_hint = reset_hint
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll, 1)

    # --- construction ---------------------------------------------------------------------------------
    def group(self, title: str) -> None:
        self._group = title
        lab = QLabel(title)
        lab.setProperty("role", "section")
        lab.setContentsMargins(0, 12, 0, 0)
        style.name(lab, title)
        self._lay.addWidget(lab)

    def add(self, widget: QWidget | QHBoxLayout, title: str, keywords: str = "", key: str | None = None) -> QFrame:
        frame = QFrame()
        frame.setProperty("role", "setting")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(8, 6, 8, 6)
        fl.addWidget(widget) if isinstance(widget, QWidget) else fl.addLayout(widget)
        if isinstance(widget, QWidget) and widget.isHidden():          # bloc sans objet ici (ex. thème sans contrôleur)
            frame.hide()
        kw = f"{keywords} {tr(keywords)}" if keywords else ""       # mots-clés français ET anglais indexés
        self.entries.append(Entry(frame, title, fold(f"{title} {self._group} {kw} {self.title}"), key))
        self._lay.addWidget(frame)
        return frame

    def finish(self) -> "SettingsPage":
        """Termine la page : bouton de rétablissement en bas, puis espace libre."""
        if self._reset is not None:
            self._lay.addSpacing(12)
            r = QHBoxLayout()
            r.addWidget(self.reset_btn)
            r.addStretch(1)
            self._lay.addLayout(r)
        self._lay.addStretch(1)
        return self

    # --- recherche ------------------------------------------------------------------------------------
    def matches(self, needle: str) -> list[Entry]:
        words = fold(needle).split()
        return [e for e in self.entries if words and all(w in e.haystack for w in words)]

    def highlight(self, hits: list[Entry]) -> None:
        for f in self._hits:
            self._mark(f, False)
        self._hits = [e.frame for e in hits]
        for f in self._hits:
            self._mark(f, True)

    @staticmethod
    def _mark(frame: QFrame, on: bool) -> None:
        frame.setProperty("hit", "true" if on else "")
        frame.style().unpolish(frame)
        frame.style().polish(frame)

    def scroll_to(self, frame: QFrame) -> None:
        """Place le réglage en haut de la zone visible (après le calcul de la mise en page)."""
        bar = self.scroll.verticalScrollBar()
        go = lambda: bar.setValue(max(0, frame.y() - 24))                  # noqa: E731
        go()
        QTimer.singleShot(0, self, go)           # lié à la page : annulé si elle est détruite

    def entry(self, key: str) -> Entry | None:
        return next((e for e in self.entries if e.key == key), None)

    # --- rétablissement -------------------------------------------------------------------------------
    def reset_to_defaults(self, confirm: bool = True) -> bool:
        if self._reset is None:
            return False
        if confirm and not dialogs.confirm(
                self, tr("Rétablir la section « {title} »", title=self.title),
                tr("Rétablir les valeurs par défaut de la section « {title} » ?", title=self.title),
                self._reset_hint or tr("Vos données (motifs, tags, bobines, dossiers) ne sont pas touchées."),
                tr("Rétablir")):
            return False
        self._reset()
        return True
