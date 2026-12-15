"""Relecture avant envoi vers la clé : aperçu, chiffres et contrôles du fichier tel qu'il sera envoyé."""
from __future__ import annotations

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QVBoxLayout, QWidget)

from core import design_check as dc
from core.i18n import tr
from core.preview.playback import playback_from_exp
from core.preview.renderer import render_design
from core.send_review import ReviewData, build_review
from ui import style, thumbs
from ui.widgets.send_dialog import _footer, _panel
from ui.widgets.stitch_player import StitchPlayer

PREVIEW_PX = 320


class SendReviewDialog(QDialog):
    def __init__(self, items, hoops, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Relire avant l'envoi"))
        style.name(self, tr("Relire avant l'envoi"))
        self.items = list(items)
        self.reviews: list[ReviewData | None] = [build_review(it, hoops) for it in self.items]
        self.blocked = any(r is not None and not r.report.ok_to_send for r in self.reviews)
        lay = QVBoxLayout(self)
        body = QHBoxLayout()
        lay.addLayout(body, 1)
        self.names = QListWidget()
        style.name(self.names, tr("Motifs à envoyer"))
        for it in self.items:
            self.names.addItem(it.source.title)
        self.names.setVisible(len(self.items) > 1)
        self.names.setMaximumWidth(220)
        body.addWidget(self.names)
        card = _panel()
        body.addWidget(card, 1)
        cl = QVBoxLayout(card)
        self.preview_host = QVBoxLayout()
        cl.addLayout(self.preview_host)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        cl.addWidget(self.summary)
        self.issues = QListWidget()
        style.name(self.issues, tr("Contrôles du fichier"))
        cl.addWidget(self.issues, 1)
        self.send_btn = QPushButton(tr("Envoyer"))
        self.send_btn.setProperty("role", "primary")
        self.send_btn.setDefault(True)
        self.send_btn.setEnabled(not self.blocked)
        self.send_btn.clicked.connect(self.accept)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
        lay.addLayout(_footer(QWidget(), cancel, self.send_btn))
        self.names.currentRowChanged.connect(self._show)
        self.names.setCurrentRow(0)
        self._show(0)
        self.resize(720, 520)

    def _preview_widget(self, rd: ReviewData | None) -> QWidget:
        """Lecteur de points sur les octets envoyés (motif complet affiché) ; aperçu fixe en repli."""
        pb = None if rd is None else playback_from_exp(rd.exp)
        if pb is not None:
            player = StitchPlayer(pb)
            player.slider.setValue(len(pb.steps))
            return player
        lab = QLabel()
        img = None if rd is None else render_design(rd.design, [c.rgb if c else 0x808080 for c in rd.design.colors],
                                                    PREVIEW_PX)
        if img is None:
            lab.setText(tr("Aperçu indisponible"))
        else:
            lab.setPixmap(QPixmap.fromImage(thumbs._pil_to_qimage(img)))
        lab.setAlignment(lab.alignment() | lab.alignment().AlignHCenter)
        return lab

    def _show(self, row: int) -> None:
        if not 0 <= row < len(self.reviews):
            return
        rd = self.reviews[row]
        while self.preview_host.count():
            w = self.preview_host.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.preview_host.addWidget(self._preview_widget(rd))
        self.issues.clear()
        if rd is None:
            self.summary.setText(tr("Aperçu indisponible"))
            return
        self.summary.setText(tr("Points : {n} · Sauts : {j} · Coupes : {t} · Couleurs : {c} · Temps estimé : ≈ {d}",
                                n=rd.stitches, j=rd.jumps, t=rd.trims, c=rd.design.color_count,
                                d=dc.format_duration(rd.seconds)))
        for i in rd.report.issues:
            self.issues.addItem(("⛔ " if i.level == dc.ERROR else "⚠ ") + i.message)
        if not rd.report.issues:
            self.issues.addItem(tr("✓ Aucun problème détecté"))

    @staticmethod
    def confirm(items, hoops, parent: QWidget | None = None) -> bool:
        """Point unique d'ouverture (à remplacer dans les tests)."""
        return SendReviewDialog(items, hoops, parent).exec() == QDialog.DialogCode.Accepted
