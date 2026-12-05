"""Grand aperçu : l'image est toujours ajustée à la fenêtre, jamais débordante ; flèches pour parcourir."""
from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from core.preview.sizes import PREVIEW_SIZE
from core.repos import MotifRepo
from core.repos.families import FamilyRepo
from ui import anim, style, thumbs
from ui.orientation_service import OrientationService, turns_text
from ui.theme import icons, tokens as tk
from ui.widgets.cards import NO_EXP, dims_text, ordered_formats
from ui.widgets.size_widgets import SizePicker, SizeSendButton, largest_size, ratio_text, relative_scale
from core.orientation import DEFAULT_THRESHOLD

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
        self._angle = self._angle_to = 0.0      # rotation affichée / visée (degrés, sens horaire)
        self._scale = self._scale_to = 1.0      # échelle relative affichée / visée (1 = ajustée au cadre)
        self._anim = None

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

    def view(self) -> tuple[float, float]:
        """(rotation, échelle) visées, sans tenir compte d'une transition en cours."""
        return self._angle_to, self._scale_to

    def set_view(self, angle: float, scale: float = 1.0, animate: bool = False) -> None:
        """Rotation (degrés horaires, cumulée : 360 de plus = un tour complet visible) et échelle relative ;
        transition douce (≈180 ms, coupée en offscreen / mouvement réduit)."""
        a0, s0, self._angle_to, self._scale_to = self._angle, self._scale, float(angle), float(scale)
        if self._anim is not None:
            try:
                self._anim.stop()
            except RuntimeError:
                pass
            self._anim = None
        if not animate or (a0 == self._angle_to and s0 == self._scale_to):
            self._angle, self._scale = self._angle_to, self._scale_to
            self.update()
            return

        def step(t: float) -> None:
            self._angle = a0 + (self._angle_to - a0) * t
            self._scale = s0 + (self._scale_to - s0) * t
            self.update()

        def done() -> None:
            self._anim = None
            step(1.0)

        self._anim = anim.value(self, 0.0, 1.0, step, done, ms=anim.NORMAL, easing=QEasingCurve.Type.InOutCubic)

    def _fit(self) -> tuple[float, float, float]:
        """(facteur d'échelle du pixmap, largeur, hauteur) de l'emprise de l'image tournée et mise à l'échelle."""
        pad = 18
        w, h = max(1, self.width() - 2 * pad), max(1, self.height() - 2 * pad)
        th = math.radians(self._angle)
        c, s = abs(math.cos(th)), abs(math.sin(th))
        pw, ph = self._pm.width(), self._pm.height()
        bw, bh = pw * c + ph * s, pw * s + ph * c
        k = min(w / bw, h / bh) * self._scale
        return k, bw * k, bh * k

    def target(self) -> QRectF:
        """Emprise de l'image (tournée, à l'échelle) dans le cadre : contenue dans la zone utile, centrée."""
        if self._pm is None:
            return QRectF()
        _k, tw, th = self._fit()
        return QRectF((self.width() - tw) / 2, (self.height() - th) / 2, tw, th)

    def paintEvent(self, e) -> None:
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if self._pm is not None:
            k, _tw, _th = self._fit()
            p.translate(self.width() / 2, self.height() / 2)
            p.rotate(self._angle)
            pw, ph = self._pm.width() * k, self._pm.height() * k
            p.drawPixmap(QRectF(-pw / 2, -ph / 2, pw, ph), self._pm, QRectF(self._pm.rect()))
        elif self._text:
            p.setPen(tk.qcolor(self.ink))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        p.end()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.resized.emit()


class _TurnsLabel(QLabel):
    """Indicateur d'orientation ; un double-clic la réinitialise."""
    reset_requested = Signal()

    def mouseDoubleClickEvent(self, e) -> None:
        self.reset_requested.emit()


class PreviewDialog(QDialog):
    """Flèches ←/→ (et ↑/↓) : motif voisin. Page préc./suiv. : taille voisine de la famille (même motif)."""
    reveal_requested = Signal(int)
    send_requested = Signal(int)              # id de la carte affichée (la taille choisie)
    size_changed = Signal(int)                # id de la carte (taille) maintenant affichée

    def __init__(self, ctx, store, motif, parent=None, neighbour=None) -> None:
        """`neighbour(id, pas)` : motif voisin dans la grille (ou None)."""
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx, self._store, self._neighbour = ctx, store, neighbour
        self.motif = motif
        self._size = 0
        self._serial = 0
        self._qt = 0                              # quarts de tour horaires affichés (mémorisés par motif)
        self._turn_source = "manual"
        self._fit_each = False                    # « Ajuster chaque taille au cadre » (désactivé par défaut)
        self._auto_serial = 0                     # change à chaque motif / rotation : suggestion périmée ignorée
        self._busy = False
        self._auto_task = None                    # tâche d'analyse en cours (annulable)
        self._spin = 0
        self.orient = OrientationService(ctx)
        theme = getattr(parent, "theme", None)
        self._tokens = theme.tokens if theme is not None else tk.JOUR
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
        self._build_tools()
        if theme is not None:
            theme.changed.connect(self._retheme)
        foot = QHBoxLayout()
        foot.addStretch(1)
        for b in (self.reveal_btn, self.send_split, self.close_btn):
            foot.addWidget(b)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(10)
        lay.addWidget(self.image, 1)
        lay.addLayout(self.tools)
        lay.addWidget(self.size_picker)
        lay.addWidget(self.info)                 # ligne propre : taille · dimensions · échelle relative
        lay.addLayout(foot)
        self.send_note = QLabel()                # raison du bouton Envoyer désactivé, comme `properties.send_note`
        self.send_note.setProperty("role", "secondary")
        self.send_note.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.send_note.setWordWrap(True)
        self.send_note.setVisible(False)
        lay.addWidget(self.send_note)
        self._upgrade = QTimer(self)             # meilleure définition après un agrandissement
        self._upgrade.setSingleShot(True)
        self._upgrade.setInterval(150)
        self._upgrade.timeout.connect(self._load)
        self.image.resized.connect(self._upgrade.start)
        self._fit_screen()
        self.show_motif(motif)

    # --- orientation ---------------------------------------------------------------------------------
    def _build_tools(self) -> None:
        """Rangée sous l'image : ↺ ↻ ✦ (orientation), indicateur, message bref, bascule d'échelle des tailles."""
        self.turn_left_btn, self.turn_right_btn, self.auto_btn = QToolButton(), QToolButton(), QToolButton()
        for b, text, tip in (
                (self.turn_left_btn, "Pivoter vers la gauche", "Quart de tour anti-horaire (⌘[ ou ⇧R)"),
                (self.turn_right_btn, "Pivoter vers la droite", "Quart de tour horaire (⌘] ou R)"),
                (self.auto_btn, "Orienter automatiquement", "Orienter automatiquement (analyse du motif)")):
            b.setAutoRaise(True)
            b.setFixedSize(30, 28)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setToolTip(tip)
            style.name(b, text, tip)
        self.turn_left_btn.clicked.connect(lambda: self.rotate(-1))
        self.turn_right_btn.clicked.connect(lambda: self.rotate(1))
        self.auto_btn.clicked.connect(self.auto_orient)
        self.turns_label = _TurnsLabel()
        self.turns_label.setProperty("role", "accent")
        self.turns_label.setToolTip("Orientation de l'aperçu — double-clic pour réinitialiser")
        self.turns_label.reset_requested.connect(self.reset_orientation)
        self.turns_label.setVisible(False)
        self.note = QLabel()
        self.note.setProperty("role", "secondary")
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(4500)
        self._note_timer.timeout.connect(lambda: self.note.setText(""))
        self.fit_check = QCheckBox("Ajuster chaque taille au cadre")
        self.fit_check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.fit_check.setToolTip("Désactivé : les tailles plus petites sont montrées à l'échelle de la plus grande")
        self.fit_check.toggled.connect(self._set_fit_each)
        self.fit_check.setVisible(False)
        self._spinner = QTimer(self)
        self._spinner.setInterval(90)
        self._spinner.timeout.connect(self._spin_step)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(2)
        for w in (self.turn_left_btn, self.turn_right_btn, self.auto_btn):
            self.tools.addWidget(w)
        self.tools.addSpacing(8)
        self.tools.addWidget(self.turns_label)
        self.tools.addSpacing(8)
        self.tools.addWidget(self.note, 1)
        self.tools.addWidget(self.fit_check)
        sh = getattr(self._ctx, "shortcuts", None)           # raccourcis personnalisables (Réglages › Interface)
        for aid, default, fn in (("preview_rotate_left", "Ctrl+[", lambda: self.rotate(-1)),
                                 ("preview_rotate_right", "Ctrl+]", lambda: self.rotate(1))):
            act = QAction(self)
            act.setShortcuts([QKeySequence(q) for q in (sh.sequences(aid) if sh else [default])])
            act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            act.triggered.connect(fn)
            self.addAction(act)
        self._retheme()

    def _retheme(self, *_a) -> None:
        theme = getattr(self.parent(), "theme", None)
        if theme is not None:
            self._tokens = theme.tokens
        t = self._tokens
        self.turn_left_btn.setIcon(icons.icon("rotate-left", t, 18))
        self.turn_right_btn.setIcon(icons.icon("rotate-right", t, 18))
        if not self._busy:
            self.auto_btn.setIcon(icons.icon("wand", t, 18))

    def _card_ids(self) -> list[int]:
        return [s.card_id for s in self._sizes] or [self.card_id]

    def _say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setToolTip(text)
        style.name(self.note, text)
        self._note_timer.start()

    def _angle_for(self, qt: int, step: int = 0) -> float:
        """Angle visé : ±90° depuis le courant pour un pas de bouton, sinon l'équivalent le plus proche."""
        cur = self.image.view()[0]
        if step:
            return cur + 90 * step
        d = (qt * 90 - cur) % 360
        return cur + (d - 360 if d > 180 else d)

    def _apply_turns(self, qt: int, step: int = 0, animate: bool = True) -> None:
        self._qt = qt % 4
        self.image.set_view(self._angle_for(self._qt, step), self._scale(), animate)
        self._sync_turns()

    def _sync_turns(self) -> None:
        text = turns_text(self._qt)
        if text and self._turn_source == "auto":
            text += " · auto"
        self.turns_label.setText(text)
        self.turns_label.setVisible(bool(text))
        if text:
            style.name(self.turns_label, f"Orientation {text}", "Double-clic pour réinitialiser")
        self._refresh_info()

    def rotate(self, step: int) -> None:
        """Quart de tour horaire (+1) ou anti-horaire (-1) ; mémorisé pour le motif (toutes ses tailles)."""
        self._cancel_auto()
        self._turn_source = "manual"
        self._apply_turns(self._qt + step, step)
        self.orient.save(self._card_ids(), self._qt, "manual")

    def reset_orientation(self) -> None:
        self._cancel_auto()
        if self._qt == 0 and self.orient.get(self.card_id) is None:
            return
        self._turn_source = "manual"
        self._apply_turns(0)
        self.orient.reset(self._card_ids())
        self._say("Orientation réinitialisée")

    def auto_orient(self) -> None:
        """Analyse en tâche de fond ; un second clic (ou un changement de motif) annule."""
        if self._busy:
            self._cancel_auto()
            self._say("Analyse annulée")
            return
        self._auto_serial += 1
        serial = self._auto_serial
        task = self.orient.suggest(self.motif, lambda g: self._auto_done(serial, g),
                                   lambda m: self._auto_done(serial, None))
        if task is None:
            self._say("Orientation automatique impossible : aucun fichier source à analyser")
            return
        self._auto_task = task
        self._set_busy(True)

    def _cancel_auto(self) -> None:
        self._auto_serial += 1
        task, self._auto_task = self._auto_task, None
        if task is not None:
            try:
                task.cancel()                    # l'analyse ONNX s'arrête au plus tôt, son résultat est ignoré
            except Exception:  # noqa: BLE001 - annulation au mieux
                pass
        self._set_busy(False)

    def done(self, r: int) -> None:
        self._cancel_auto()
        super().done(r)

    def closeEvent(self, e) -> None:
        self._cancel_auto()
        super().closeEvent(e)

    def hideEvent(self, e) -> None:
        if not e.spontaneous():                  # masqué par le programme (pas une simple minimisation)
            self._cancel_auto()
        super().hideEvent(e)

    def _auto_done(self, serial: int, guess) -> None:
        if serial != self._auto_serial:
            return                               # motif changé / rotation manuelle / aperçu fermé entre-temps
        self._auto_task = None
        self._set_busy(False)
        if guess is None or guess.method == "none":
            why = getattr(guess, "reason", "") or "analyse impossible"
            self._say(f"Orientation automatique indisponible : {why}")
        elif guess.confidence >= DEFAULT_THRESHOLD:
            self._turn_source = "auto"
            self._apply_turns(guess.quarter_turns, 0)
            self.orient.save(self._card_ids(), self._qt, "auto", guess.confidence)
            self._say(f"Orientation automatique : {turns_text(self._qt)}" if self._qt
                      else "Le motif est déjà à l'endroit")
        else:
            self._say("Orientation incertaine : laissée telle quelle")

    def _set_busy(self, on: bool) -> None:
        self._busy = on
        if on:
            self._spin = 0
            self._spinner.start()
            self.auto_btn.setToolTip("Analyse en cours… (cliquer pour annuler)")
            self._spin_step()
        else:
            self._spinner.stop()
            self.auto_btn.setToolTip("Orienter automatiquement (analyse du motif)")
            self.auto_btn.setIcon(icons.icon("wand", self._tokens, 18))

    def _spin_step(self) -> None:
        """Spinner discret : l'icône « actualiser » tourne dans le bouton."""
        self._spin = (self._spin + 30) % 360
        src = icons.pixmap("refresh", self._tokens.accent, 18)
        out = QPixmap(src.size())
        out.setDevicePixelRatio(src.devicePixelRatio())
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(9, 9)
        p.rotate(self._spin)
        p.drawPixmap(-9, -9, src)
        p.end()
        self.auto_btn.setIcon(QIcon(out))

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        menu.addAction("Pivoter vers la droite  ⌘]", lambda: self.rotate(1))
        menu.addAction("Pivoter vers la gauche  ⌘[", lambda: self.rotate(-1))
        menu.addAction("Orienter automatiquement", self.auto_orient)
        reset = menu.addAction("Réinitialiser l'orientation", self.reset_orientation)
        reset.setEnabled(self._qt != 0)
        menu.popup(e.globalPos())
        e.accept()

    # --- échelle entre tailles -----------------------------------------------------------------------
    def _current_size(self):
        return next((x for x in self._sizes if x.card_id == self.card_id), None)

    def _scale(self) -> float:
        """Échelle relative : la plus grande taille remplit le cadre, les autres sont réduites au prorata."""
        if self._fit_each or len(self._sizes) < 2:
            return 1.0
        return relative_scale(self._current_size(), largest_size(self._sizes))

    def _set_fit_each(self, on: bool) -> None:
        self._fit_each = on
        self.image.set_view(self.image.view()[0], self._scale(), True)
        self._refresh_info()

    def _refresh_info(self) -> None:
        m = self.motif
        dims = dims_text(m)
        if dims and self._qt % 2:                # tourné d'un quart de tour : largeur et hauteur échangées
            dims = f"{round(m.height_mm)} × {round(m.width_mm)} mm"
        ratio = "" if self._fit_each or len(self._sizes) < 2 else ratio_text(self._current_size(), largest_size(self._sizes))
        parts = [self.size_label or "", dims, ratio, f"{m.stitch_count} points" if m.stitch_count is not None else "",
                 ", ".join(f.upper() for f in ordered_formats(m)), "" if m.has_exp else NO_EXP]
        self.info.setText(" · ".join(x for x in parts if x))
        self.info.setToolTip(self.info.text())

    def _fit_screen(self) -> None:
        """Taille initiale : confortable, toujours contenue dans l'écran (portrait compris)."""
        scr = self.parent().screen() if self.parent() is not None else self.screen()
        if scr is None:
            return
        area = scr.availableGeometry()
        self.setMaximumSize(area.size())
        self.resize(min(900, round(area.width() * 0.8)), min(820, round(area.height() * 0.82)))

    def set_send_state(self, reason: str | None, convert: bool = False) -> None:
        self.send_btn.setEnabled(reason is None)
        self.send_btn.setToolTip(reason or "")
        self.send_split.set_state(reason, convert)
        self.send_note.setText("" if reason is None else f"Envoi indisponible : {reason}.")
        self.send_note.setVisible(reason is not None)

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
        self.show_motif(m, same_family=True)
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

    def show_motif(self, motif, prefer_label: str | None = None, same_family: bool = False) -> None:
        """`prefer_label` : taille à retrouver si le motif est une famille (navigation entre motifs).
        `same_family` : autre taille du même motif (orientation conservée, transition d'échelle animée)."""
        self._cancel_auto()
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
        keep = same_family and self.image.pixmap() is not None
        if not keep:                              # autre motif : orientation mémorisée, appliquée sans transition
            o = self.orient.get(self.card_id)
            self._qt, self._turn_source = (o.quarter_turns % 4, o.source) if o else (0, "manual")
            self.image.set_image(None, "Chargement de l'aperçu…")
        self.fit_check.setVisible(len(self._sizes) > 1)
        self.image.set_view(self._angle_for(self._qt), self._scale(), keep)
        self._sync_turns()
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
        if e.key() == Qt.Key.Key_R and not e.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                                           | Qt.KeyboardModifier.AltModifier
                                                           | Qt.KeyboardModifier.MetaModifier):
            self.rotate(-1 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            return
        if e.key() in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.step_size(-1 if e.key() == Qt.Key.Key_PageUp else 1)
            return
        d = {Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1}.get(e.key())
        if d is not None:
            self.step(d)
            return
        super().keyPressEvent(e)
