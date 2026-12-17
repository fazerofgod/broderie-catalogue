"""Barres flottantes de l'Atelier (enfants du viewport) : base à fondu, puis bandeau d'instructions de l'outil actif."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QToolButton

from core.i18n import tr
from ui import anim, style
from ui.atelier.sections import KIND_NAMES, ThreadsSection, block_counts, kind_of
from ui.atelier.toolbar import hint_for

MODIFIER_WORDS = {Qt.KeyboardModifier.AltModifier: ("Option", "Alt"), Qt.KeyboardModifier.ShiftModifier: ("Maj", "Shift")}
MARGIN = 16                                 # px entre la barre et le bord du canevas
HINT_MS = 4000                              # durée d'affichage du bandeau d'aide après un changement de consigne


class Floating(QFrame):
    """Barre flottante : apparaît et disparaît en fondu (~150 ms) ; ne déplace jamais la mise en page."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.setProperty("role", "toast")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._gen, self._fade = 0, None
        self.hide()

    def fade(self, on: bool) -> None:
        self._gen += 1
        gen = self._gen
        anim.stop(self._fade)
        self._fade = None
        self.setGraphicsEffect(None)
        if on:
            was = not self.isHidden()
            self.show()
            self.raise_()
            if not was:
                anim.fade_in(self, anim.POPUP)
        elif not self.isHidden():
            self._fade = anim.fade_out(self, anim.POPUP, lambda: self.hide() if gen == self._gen else None)


def selection_line(sel: list) -> str:
    """Explication de la sélection courante."""
    if not sel:
        return tr("La sélection désigne ce que modifient le type de point, la transformation, l'ordre de broderie et les actions rapides"
                  " · cliquez un objet ou faites glisser pour en entourer plusieurs")
    if len(sel) > 1:
        keys = QKeySequence(QKeySequence.StandardKey.SelectAll).toString(QKeySequence.SequenceFormat.NativeText)
        return tr("{n} objets : les réglages s'appliquent à tous · Maj-clic retire · {keys} tout sélectionner", n=len(sel), keys=keys)
    kind = kind_of(sel[0])
    rgb = next((c for c, n in block_counts(sel[0]) if n), None)
    return tr("1 objet : {kind} · fil {thread} · Point et Transformation s'appliquent à lui · Maj-clic ajoute",
              kind=tr(KIND_NAMES[kind]) if kind else tr("fichier de points"),
              thread=ThreadsSection.thread_name(rgb)[0] if rgb is not None else "—")


class HintBanner(Floating):
    """Consigne de l'outil actif + explication de la sélection, centrée en bas du canevas."""

    def __init__(self, page) -> None:
        super().__init__(page.view.viewport())
        self.page, self.enabled, self.busy, self.text = page, True, False, ""
        self.label = QLabel()
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)   # sur le texte seul : les boutons restent cliquables
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.addWidget(self.label, 1)
        self.never_btn = QPushButton(tr("Ne plus afficher"))
        self.never_btn.setFlat(True)
        self.never_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn = QToolButton()
        self.close_btn.setText("×")
        self.close_btn.setAutoRaise(True)
        style.name(self.never_btn, tr("Ne plus afficher l'explication de la sélection"))
        style.name(self.close_btn, tr("Masquer l'explication de la sélection"))
        self.close_btn.setToolTip(tr("Masquer jusqu'au prochain changement de sélection"))
        lay.addWidget(self.never_btn)
        lay.addWidget(self.close_btn)
        self._sel_key, self._dismissed = (), False
        self.close_btn.clicked.connect(self._dismiss)
        self.never_btn.clicked.connect(self._never)
        self._shown = ""                        # dernier libellé affiché : le même texte ne réapparaît pas
        self._timer = QTimer(self, singleShot=True, interval=HINT_MS)
        self._timer.timeout.connect(lambda: self.fade(False))

    def _dismiss(self) -> None:
        self._dismissed = True
        self.refresh()

    def _never(self) -> None:
        self.page._save_pref("hint_selection", False)
        self.refresh()

    def set_enabled(self, on: bool) -> None:
        self.enabled, self._shown = on, ""      # réactivé : la consigne courante se montre de nouveau
        self.refresh()

    def set_gesture(self, on: bool) -> None:
        self.busy = on
        self.refresh()

    def refresh(self) -> None:
        p = self.page
        hint, mods = hint_for(p.view.tool), p.view.mods
        sel = p.selected()
        key = tuple(id(o) for o in sel)
        if key != self._sel_key:                                    # nouvelle sélection : la ligne masquée par × revient
            self._sel_key, self._dismissed = key, False
        show = bool(p.prefs["hint_selection"]) and not self._dismissed
        self.never_btn.setVisible(show)
        self.close_btn.setVisible(show)
        line = selection_line(sel)
        if p.view.tool == "pipette" and not sel:
            line = tr("Sélectionnez d'abord l'objet à modifier, puis cliquez sur la source")
        self.text = f"{hint}\n{line}" if show else hint
        # les segments qui parlent d'une touche maintenue (Option, Maj) sont mis en gras
        segs = [f"<b>{escape(s)}</b>" if any(mods & m and w in s for m, ws in MODIFIER_WORDS.items() for w in ws) else escape(s)
                for s in hint.split(" · ")]
        html = " · ".join(segs) + ("<br>" + escape(line) if show else "")
        self.label.setText(html)
        self.place()
        if not (self.enabled and not self.busy and p.doc is not None and bool(hint)):
            self._timer.stop()
            self.fade(False)
        elif html != self._shown:
            self._shown = html
            self.fade(True)
            self._timer.start()

    def place(self) -> None:
        vp = self.page.view.viewport().rect()
        w = max(min(vp.width() - 2 * MARGIN, 760), 120)
        self.resize(w, self.layout().totalHeightForWidth(w))
        self.move((vp.width() - w) // 2, max(vp.height() - self.height() - MARGIN, 0))
