"""Bannière de recherche Explorer : sous la barre de filtres, même habillage que la bannière « À convertir » (accent doux).

À gauche les 3 dernières vignettes reçues ; titre « Recherche « q » · k/n sites » ; ligne d'activité (« Bunnycup +12 ·
dmc.com via navigateur… ») ; « Annuler » (sites en attente) ; barre fine sur le bord bas (k/n sites). Pas de bouton de
fermeture : elle disparaît en fondu à la fin de la recherche."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from core.i18n import tr, trn
from ui import anim, style
from ui.theme import tokens as tk

BAR_H, THUMB = 3, 30            # épaisseur de la barre de progression ; côté d'une vignette (px)


class SearchBanner(QFrame):
    cancel_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("ConvertBanner")
        self.setProperty("variant", "search")                   # QSS : teinte d'accent doux (ui/theme/apply.py)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.active = False
        self._t = tk.JOUR
        self._fraction = 0.0
        self.thumbs = [QLabel() for _ in range(3)]
        strip = QWidget()
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(4)
        for lab in self.thumbs:
            lab.setFixedSize(THUMB, THUMB)
            lab.setObjectName("ExploreImg")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setVisible(False)
            sl.addWidget(lab)
        self.title = QLabel()
        self.title.setProperty("role", "strong")
        self.activity = QLabel()
        self.activity.setProperty("role", "secondary")
        self.activity.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # texte long : élidé par la mise en page
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title)
        texts.addWidget(self.activity)
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.cancel_btn.setProperty("role", "link")
        self.cancel_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.cancel_btn.clicked.connect(self.cancel_requested)
        style.name(self.cancel_btn, tr("Annuler la recherche"))
        style.name(self.title, tr("Recherche en cours"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 12, 8 + BAR_H)
        lay.setSpacing(10)
        lay.addWidget(strip, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(texts, 1)
        lay.addWidget(self.cancel_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.hide()

    def set_tokens(self, t) -> None:
        self._t = t
        self.update()

    def begin(self) -> None:
        if self.active:
            return
        self.active = True
        self.setGraphicsEffect(None)
        self.show()
        anim.fade_in(self)

    def set_state(self, query: str, done: int, total: int, activity: str, pixmaps) -> None:
        self.title.setText(trn(total, "Recherche « {q} » · {k}/{n} site", "Recherche « {q} » · {k}/{n} sites", q=query, k=done))
        self.activity.setText(activity)
        self._fraction = done / total if total else 0.0
        pms = list(pixmaps)[-3:]
        for lab, pm in zip(self.thumbs, pms + [None] * (3 - len(pms))):
            lab.setVisible(pm is not None)
            if pm is not None:
                lab.setPixmap(pm.scaled(THUMB, THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        self.update()

    def finish(self) -> None:
        """Fin ou annulation : barre pleine, puis fondu et masquage."""
        if not self.active:
            return
        self.active = False
        self._fraction = 1.0
        self.update()
        anim.fade_out(self, on_done=lambda: None if self.active else self.hide())

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        w, y = self.width(), self.height() - BAR_H
        p.setBrush(tk.alpha(self._t.accent, 0.18))
        p.drawRect(QRectF(0, y, w, BAR_H))
        p.setBrush(tk.qcolor(self._t.accent))
        p.drawRect(QRectF(0, y, w * max(0.0, min(1.0, self._fraction)), BAR_H))
        p.end()
