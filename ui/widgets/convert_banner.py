"""Bannière de la vue « À convertir » : entre la barre de recherche et la grille.

Deux états, un fondu entre les deux :
- repos : texte « Il y a XX motifs non compatibles… » + bouton « Convertir XX motifs » (`convert_requested`) ;
- process : « Conversion 3/30 · etoile.pes » + bouton discret « Annuler » (`cancel_requested`), et une barre FINE
  sur la bordure basse qui montre l'avancée GLOBALE (animée) ; à la fin, la synthèse (« 28 motifs convertis · 2
  ignorés », détail en infobulle / lien « Détails ») jusqu'au rafraîchissement ou au clic sur « OK »."""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from core.i18n import tr, trn
from ui import anim, style
from ui.theme import icons, tokens as tk
from ui.widgets import tooltip
from ui.widgets.filter_bar import spaced

BAR_H = 3                        # épaisseur de la barre de progression (bordure basse)
BAR_MS = 320                     # glissement de la barre entre deux avancées
SUMMARY_MS = 9000                # durée d'affichage de la synthèse avant retour à l'état de repos


def banner_text(n: int) -> str:
    # `n or 2` : zéro prend le pluriel ici (comportement historique), alors que trn() met 0 au singulier en français
    return trn(n or 2, "Il y a {count} motif non compatible, voulez-vous le convertir en EXP pour plus de compatibilité ?",
               "Il y a {count} motifs non compatibles, voulez-vous les convertir en EXP pour plus de compatibilité ?",
               count=spaced(n))


def button_text(n: int) -> str:
    return trn(n or 2, "Convertir {count} motif", "Convertir {count} motifs", count=spaced(n))


def process_text(index: int, total: int, name: str) -> str:
    """« Conversion 3/30 · etoile.pes » (index : rang de la tâche en cours, à partir de 0)."""
    head = tr("Conversion {i}/{total}", i=index + 1, total=total)
    return head + (f" · {name}" if name else "")


class ConvertBanner(QFrame):
    convert_requested = Signal(list)          # ids d'unités du scope
    cancel_requested = Signal()               # « Annuler » pendant le process
    summary_dismissed = Signal()              # la synthèse a disparu (OK, délai) : la bannière doit se recalculer

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ConvertBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._ids: list[int] = []
        self._running = False
        self._summary = False
        self._details = ""
        self._t: tk.Tokens = tk.JOUR
        self._fraction = 0.0                  # barre affichée (animée)
        self._target = 0.0                    # barre visée (avancée globale)
        self._bar_on = False
        self._bar_anim = None
        self._switch_gen = 0
        # --- page de repos
        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        style.name(self.label, tr("Modèles non compatibles"))
        self.button = QPushButton()
        self.button.setProperty("role", "primary")
        self.button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.button.clicked.connect(lambda: self.convert_requested.emit(list(self._ids)))
        self.idle_page = QWidget()
        lay = QHBoxLayout(self.idle_page)
        lay.setContentsMargins(14, 8, 12, 8)
        lay.setSpacing(10)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        # --- page de process / synthèse
        self.run_label = QLabel()
        self.run_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        style.name(self.run_label, tr("Conversion en EXP"))
        self.details_btn = QPushButton(tr("Détails"))
        self.details_btn.setProperty("role", "link")
        self.details_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.details_btn.clicked.connect(self._show_details)
        style.name(self.details_btn, tr("Détails de la conversion"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.cancel_btn.setProperty("role", "link")           # discret : texte seul
        self.cancel_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.cancel_btn.clicked.connect(self._action)
        style.name(self.cancel_btn, tr("Annuler la conversion"))
        self.run_page = QWidget()
        rl = QHBoxLayout(self.run_page)
        rl.setContentsMargins(14, 8, 12, 8)
        rl.setSpacing(10)
        rl.addWidget(self.run_label, 1)
        rl.addWidget(self.details_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        rl.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.idle_page)
        self.pages.addWidget(self.run_page)
        # même hauteur que l'état de repos : le bouton principal fixe la hauteur des deux pages
        self.pages.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.pages)
        self.summary_timer = QTimer(self)
        self.summary_timer.setSingleShot(True)
        self.summary_timer.setInterval(SUMMARY_MS)
        self.summary_timer.timeout.connect(self.dismiss_summary)
        self.set_ids([])

    def set_tokens(self, t) -> None:
        self._t = t
        self.icon.setPixmap(icons.pixmap("convert", t.accent, 18))
        self.update()

    @property
    def ids(self) -> list[int]:
        return list(self._ids)

    def set_ids(self, ids: list[int]) -> None:
        """Unités du scope : fixe le nombre affiché et ce que le bouton émet (n'interrompt ni process ni synthèse)."""
        self._ids = list(ids)
        self._refresh()

    # --- états ------------------------------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._running

    @property
    def summary_active(self) -> bool:
        return self._summary

    @property
    def content_hidden(self) -> bool:
        """Le texte et le bouton de repos sont masqués (process ou synthèse affichés à leur place)."""
        return self.pages.currentWidget() is not self.idle_page

    @property
    def progress_fraction(self) -> float:
        """Avancée affichée de la barre (0 à 1) : suit `progress_target` avec une animation."""
        return self._fraction

    @property
    def progress_target(self) -> float:
        return self._target

    @property
    def bar_visible(self) -> bool:
        return self._bar_on

    def set_running(self, on: bool) -> None:
        self._summary = False
        self.summary_timer.stop()
        self._running = bool(on)
        if on:
            self._details = ""
            self.run_label.setText(tr("Conversion…"))
            self.cancel_btn.setText(tr("Annuler"))
            style.name(self.cancel_btn, tr("Annuler la conversion"))
            self.cancel_btn.setEnabled(True)
            self.details_btn.setVisible(False)
            self.run_label.setToolTip("")
            self._set_bar(True, 0.0, animate=False)
            self._show(self.run_page)
        else:
            self._set_bar(False, 0.0, animate=False)
            self._show(self.idle_page)
        self._refresh()

    def set_progress(self, done: int, total: int) -> None:
        """Avancement par nombre de motifs traités (texte générique) ; `set_process` donne le détail."""
        self.run_label.setText(tr("Conversion en cours : {done} sur {total}…", done=spaced(done), total=spaced(total)))
        self._set_bar(True, done / total if total else 0.0)

    def set_process(self, index: int, total: int, name: str, overall: float) -> None:
        """« Conversion 3/30 · etoile.pes » et barre globale (`overall` : 0 à 1, jamais en arrière)."""
        self.run_label.setText(process_text(index, total, name))
        self._set_bar(True, overall)

    def show_summary(self, text: str, details: str = "") -> None:
        """Fin du process : synthèse (détail en infobulle et lien « Détails ») puis retour au repos au délai /
        au clic sur « OK » / au rafraîchissement."""
        self._running, self._summary, self._details = False, True, details
        self.run_label.setText(text)
        self.run_label.setToolTip(details)
        self.details_btn.setVisible(bool(details))
        self.cancel_btn.setText("OK")
        self.cancel_btn.setEnabled(True)
        style.name(self.cancel_btn, tr("Fermer la synthèse"))
        self._set_bar(True, 1.0, on_done=lambda: self._set_bar(False, 1.0, animate=False))
        self._show(self.run_page)
        self.summary_timer.start()
        self._refresh()

    def dismiss_summary(self) -> None:
        if not self._summary:
            return
        self._summary = False
        self.summary_timer.stop()
        self._show(self.idle_page)
        self._refresh()
        self.summary_dismissed.emit()

    def _action(self) -> None:
        if self._summary:
            self.dismiss_summary()
        elif self._running:
            self.cancel_btn.setEnabled(False)
            self.run_label.setText(self.run_label.text() + " · " + tr("annulation…"))
            self.cancel_requested.emit()

    def _show_details(self) -> None:
        if self._details:
            tooltip.show_text(self.details_btn.mapToGlobal(self.details_btn.rect().bottomLeft()), self._details,
                              self.details_btn)

    def _refresh(self) -> None:
        n = len(self._ids)
        self.label.setText(banner_text(n))
        self.button.setEnabled(n > 0 and not self._running)
        self.button.setText(button_text(n))
        style.name(self.button, button_text(n))

    # --- transition douce entre les deux pages -------------------------------------------------------------------
    def _show(self, page: QWidget) -> None:
        self._switch_gen += 1
        gen, old = self._switch_gen, self.pages.currentWidget()
        if old is page:
            return
        if not (anim.enabled() and self.isVisible()):
            self.pages.setCurrentWidget(page)
            return
        eff = QGraphicsOpacityEffect(old)
        eff.setOpacity(1.0)
        old.setGraphicsEffect(eff)
        a = QPropertyAnimation(eff, b"opacity", old)
        a.setDuration(anim.FAST)
        a.setStartValue(1.0)
        a.setEndValue(0.0)

        def swap() -> None:
            old.setGraphicsEffect(None)
            if gen == self._switch_gen:
                self.pages.setCurrentWidget(page)
                anim.fade_in(page)

        a.finished.connect(swap)
        a.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)

    # --- barre de progression sur la bordure basse ------------------------------------------------------------------
    def _set_bar(self, on: bool, target: float, animate: bool = True, on_done=None) -> None:
        self._bar_on = on
        if on and animate:
            target = max(self._target, min(1.0, target))        # monotone
        else:
            target = min(1.0, max(0.0, target))
        self._target = target
        anim.stop(self._bar_anim)
        self._bar_anim = None
        if not animate or not on:
            self._fraction = target
            self.update()
            if on_done:
                on_done()
            return
        self._bar_anim = anim.value(self, self._fraction, target, self._bar_step, on_done, ms=BAR_MS)

    def _bar_step(self, v: float) -> None:
        self._fraction = float(v)
        self.update()

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        if not self._bar_on:
            return
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        w, y = self.width(), self.height() - BAR_H
        p.setBrush(tk.alpha(self._t.accent, 0.18))
        p.drawRect(QRectF(0, y, w, BAR_H))
        p.setBrush(tk.qcolor(self._t.accent))
        p.drawRect(QRectF(0, y, w * max(0.0, min(1.0, self._fraction)), BAR_H))
        p.end()
