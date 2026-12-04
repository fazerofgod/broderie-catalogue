"""Grand aperçu : l'image est toujours ajustée à la fenêtre, jamais débordante ; flèches pour parcourir."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from core.preview.sizes import PREVIEW_SIZE
from core.repos import MotifRepo
from core.repos.families import FamilyRepo
from ui import anim, style, thumbs
from ui.theme import tokens as tk
from ui.widgets.cards import NO_EXP, dims_text, ordered_formats
from ui.widgets.size_widgets import SizePicker, SizeSendButton

SIZES = (PREVIEW_SIZE, PREVIEW_SIZE * 2)         # définitions de rendu (px), la seconde pour les écrans Retina


class FitImage(QWidget):
    """Dessine un pixmap ajusté au cadre (proportions conservées) ; n'impose aucune taille minimale."""
    resized = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PreviewImage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._pm: QPixmap | None = None
        self._text = ""
        self.ink = tk.JOUR.paper_text

    def sizeHint(self) -> QSize:
        return QSize(640, 560)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 120)

    def pixmap(self) -> QPixmap | None:
        return self._pm

    def set_image(self, img: QImage | None, text: str = "") -> None:
        self._pm = None if img is None else QPixmap.fromImage(img)
        self._text = text
        self.update()

    def target(self) -> QRectF:
        """Rectangle de l'image dans le cadre : contenu dans la zone utile, centré."""
        if self._pm is None:
            return QRectF()
        pad = 18
        w, h = max(1, self.width() - 2 * pad), max(1, self.height() - 2 * pad)
        k = min(w / self._pm.width(), h / self._pm.height())
        tw, th = self._pm.width() * k, self._pm.height() * k
        return QRectF((self.width() - tw) / 2, (self.height() - th) / 2, tw, th)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self._pm is not None:
            p.drawPixmap(self.target(), self._pm, QRectF(self._pm.rect()))
        elif self._text:
            p.setPen(tk.qcolor(self.ink))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.resized.emit()


class PreviewDialog(QDialog):
    """Flèches ←/→ (et ↑/↓) : motif voisin. Page préc./suiv. : taille voisine de la famille (même motif)."""
    reveal_requested = Signal(int)
    send_requested = Signal(int)              # id de la carte affichée (la taille choisie)
    size_changed = Signal(int)                # id de la carte (taille) maintenant affichée

    def __init__(self, ctx, store, motif, parent=None, neighbour=None) -> None:
        """`neighbour(id, pas)` : motif voisin dans la grille (ou None)."""
        super().__init__(parent)
        self._ctx, self._store, self._neighbour = ctx, store, neighbour
        self.motif = motif
        self._size = 0
        self._serial = 0
        self.setMinimumSize(360, 320)
        self.image = FitImage()
        self.info = QLabel()
        self.info.setProperty("role", "secondary")
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.reveal_btn = QPushButton("Voir la source")
        self.send_split = SizeSendButton("Envoyer vers ma machine")   # « Envoyer · 6X10 ▾ » si plusieurs tailles
        self.send_btn = self.send_split.main
        self.close_btn = QPushButton("Fermer")
        for b in (self.reveal_btn, self.close_btn):
            b.setAutoDefault(False)
            style.name(b, b.text())
        self.reveal_btn.clicked.connect(lambda: self.reveal_requested.emit(self.motif.id))
        self.send_btn.clicked.connect(lambda: self.send_requested.emit(self.motif.id))
        self.send_split.size_send_requested.connect(self._size_send)
        self.close_btn.clicked.connect(self.accept)
        self.size_picker = SizePicker()
        self.size_picker.size_selected.connect(self.show_size)
        self._sizes: list = []                   # tailles de l'unité affichée (aire croissante)
        foot = QHBoxLayout()
        foot.addWidget(self.info, 1)
        for b in (self.reveal_btn, self.send_split, self.close_btn):
            foot.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(10)
        lay.addWidget(self.image, 1)
        lay.addWidget(self.size_picker)
        lay.addLayout(foot)
        self._upgrade = QTimer(self)             # meilleure définition après un agrandissement
        self._upgrade.setSingleShot(True)
        self._upgrade.setInterval(150)
        self._upgrade.timeout.connect(self._load)
        self.image.resized.connect(self._upgrade.start)
        self._fit_screen()
        self.show_motif(motif)

    def _fit_screen(self) -> None:
        """Taille initiale : confortable, toujours contenue dans l'écran (portrait compris)."""
        scr = self.parent().screen() if self.parent() is not None else self.screen()
        if scr is None:
            return
        area = scr.availableGeometry()
        self.setMaximumSize(area.size())
        self.resize(min(900, round(area.width() * 0.8)), min(820, round(area.height() * 0.82)))

    def set_send_state(self, reason: str | None) -> None:
        self.send_btn.setEnabled(reason is None)
        self.send_btn.setToolTip(reason or "")
        self.send_split.set_state(reason)

    @property
    def card_id(self) -> int:
        """Carte (taille) affichée, même si l'image montre une de ses variantes."""
        return self.motif.lead_id if self.motif.lead_id is not None else self.motif.id

    @property
    def size_label(self) -> str | None:
        s = next((x for x in self._sizes if x.card_id == self.card_id), None)
        return s.size_label if s is not None else None

    def _load_sizes(self, prefer_label: str | None) -> int | None:
        """Tailles de l'unité du motif ; id de la carte voisine portant `prefer_label` (None : on garde)."""
        try:
            unit = MotifRepo(self._ctx.db).unit_of(self.card_id)
            self._sizes = FamilyRepo(self._ctx.db).sizes_of(unit)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            self._sizes = []
        if len(self._sizes) < 2:
            self._sizes = []
            return None
        if prefer_label:
            hit = next((s for s in self._sizes if s.size_label == prefer_label), None)
            if hit is not None and hit.card_id != self.card_id:
                return hit.card_id
        return None

    def show_size(self, card_id: int) -> bool:
        """Affiche une autre taille de la même famille ; l'image est re-rendue et reste ajustée au cadre."""
        if not any(s.card_id == card_id for s in self._sizes):
            return False
        m = MotifRepo(self._ctx.db).get(card_id)
        if m is None:
            return False
        self.show_motif(m)
        self.size_changed.emit(card_id)
        return True

    def step_size(self, d: int) -> bool:
        """Taille précédente (-1) ou suivante (+1), sans boucler ; False aux extrémités ou sans famille."""
        ids = [s.card_id for s in self._sizes]
        if self.card_id not in ids:
            return False
        i = ids.index(self.card_id) + d
        return 0 <= i < len(ids) and self.show_size(ids[i])

    def _size_send(self, card_id: int) -> None:
        if self.show_size(card_id) or card_id == self.card_id:
            self.send_requested.emit(card_id)

    def show_motif(self, motif, prefer_label: str | None = None) -> None:
        """`prefer_label` : taille à retrouver si le motif est une famille (navigation entre motifs)."""
        self.motif = motif
        other = self._load_sizes(prefer_label)
        if other is not None:                    # même taille que le motif précédent, si elle existe ici
            alt = MotifRepo(self._ctx.db).get(other)
            if alt is not None:
                self.motif = motif = alt
        self.size_picker.set_sizes(self._sizes, self.card_id)
        self.send_split.set_sizes(self._sizes, self.card_id)
        self._size = 0
        self.setWindowTitle(motif.title)
        style.name(self.image, f"Aperçu de {motif.title}")
        parts = [self.size_label or "", dims_text(motif), f"{motif.stitch_count} points" if motif.stitch_count is not None else "",
                 ", ".join(f.upper() for f in ordered_formats(motif)), "" if motif.has_exp else NO_EXP]
        self.info.setText(" · ".join(x for x in parts if x))
        self.info.setToolTip(self.info.text())
        self.image.set_image(None, "Chargement de l'aperçu…")
        self._load()

    def _wanted(self) -> int:
        px = max(self.image.width(), self.image.height()) * self.devicePixelRatioF()
        return next((s for s in SIZES if s >= px), SIZES[-1])

    def _load(self) -> None:
        size = self._wanted()
        if size <= self._size:
            return
        self._size = size
        self._serial += 1
        serial, db, store, motif = self._serial, self._ctx.db, self._store, self.motif
        self._ctx.runner.submit(lambda c: thumbs.render_image(db, store, motif, size),
                                on_result=lambda img: self._show(serial, img),
                                on_error=lambda m: self._show(serial, None))

    def _show(self, serial: int, img: QImage | None) -> None:
        if serial != self._serial:
            return
        if img is None and self.image.pixmap() is not None:
            return                               # une version moins fine est déjà affichée
        first = self.image.pixmap() is None
        self.image.set_image(img, "" if img is not None else "Aperçu indisponible pour ce motif.")
        if first and img is not None:
            anim.fade_in(self.image, anim.FAST)

    def step(self, d: int) -> bool:
        m = self._neighbour(self.motif.id, d) if self._neighbour else None
        if m is None:
            return False
        self.show_motif(m, prefer_label=self.size_label)
        if self.card_id != m.id:
            self.size_changed.emit(self.card_id)  # même taille retrouvée sur un autre motif : l'envoi suit
        return True

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Space:
            self.accept()
            return
        if e.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.step_size(-1 if e.key() == Qt.Key.Key_PageUp else 1)
            return
        d = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}.get(e.key())
        if d is not None:
            self.step(d)
            return
        super().keyPressEvent(e)
