"""Simulation de couture : calque de la scène (SimItem) et barre de lecture sous le canevas (TimelineBar)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontDatabase, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QGraphicsItem, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

from core.atelier.document import Page, flatten
from core.design_check import estimate_seconds
from core.atelier.simulate import STITCHES_PER_SECOND, Simulation, build
from core.i18n import tr
from ui import style
from ui.theme import icons, tokens as tk

CHUNK = 256                     # points par morceau de tracé mis en cache : seul le dernier morceau est reconstruit à chaque pas
NEEDLE_R = 7.0                  # rayon du repère d'aiguille, en pixels
TICK_MS = 33
DIRTY_MAX = 2000                # écart d'index au-delà duquel toute la scène est redessinée
SPEEDS = (1, 2, 5, 10, 50)
SLIDER_H = 22
SLIDER_MAX_W = 220              # frise compacte : tient dans la barre d'état
THIN_H = 6                      # épaisseur de la piste au repos (pleine hauteur au survol ou en lecture)


class SimItem(QGraphicsItem):
    """Peint les points cousus jusqu'à l'index courant : morceaux complets en cache, un seul morceau partiel reconstruit."""

    def __init__(self, sim: Simulation, t: tk.Tokens) -> None:
        super().__init__()
        self.sim, self.t, self.n = sim, t, 0
        x0, y0, x1, y1 = sim.bounds()
        self._rect = QRectF(x0, y0, x1 - x0, y1 - y0).adjusted(-600, -600, 600, 600)   # marge : repère d'aiguille
        self._acc: dict[int, list] = {}                 # run -> [morceaux complets ajoutés, chemin cumulé]
        self._bbox: dict[int, QRectF] = {}              # run -> cadre (calculé à la demande)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemUsesExtendedStyleOption, True)

    def set_index(self, n: int) -> None:
        old, self.n = self.n, min(max(n, 0), self.sim.total)
        if old == self.n:
            return
        lo, hi = sorted((old, self.n))
        views = self.scene().views() if self.scene() else []
        if hi - lo > DIRTY_MAX or not views:
            self.update()
            return
        pts = self.sim.positions[max(lo - 1, 0):hi]          # zone modifiée : segments cousus ou défaits + repère d'aiguille
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        pad = (NEEDLE_R + 4) / views[0].scale_px
        self.update(QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-pad, -pad, pad, pad))

    def _run_rect(self, ri: int) -> QRectF:
        r = self._bbox.get(ri)
        if r is None:
            pts = self.sim.runs[ri].pts
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            r = self._bbox[ri] = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-2, -2, 2, 2)
        return r

    def boundingRect(self) -> QRectF:
        return self._rect

    @staticmethod
    def _path(pts: list) -> QPainterPath:
        path = QPainterPath()
        path.moveTo(*pts[0])
        for x, y in pts[1:]:
            path.lineTo(x, y)
        return path

    def paint(self, p, option, _widget=None) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        n = self.n
        for ri, run in enumerate(self.sim.runs):
            if run.cum[0] > n:
                break                                       # les tracés suivants ne sont pas commencés
            m = run.visible(n)
            if m < 2 or not self._run_rect(ri).intersects(option.exposedRect):
                continue
            full = (m - 1) // CHUNK                         # morceaux [k*CHUNK, (k+1)*CHUNK] entièrement visibles
            acc = self._acc.get(ri)
            if acc is None or acc[0] > full:                # retour en arrière : cumul à refaire
                acc = self._acc[ri] = [0, QPainterPath()]
            while acc[0] < full:
                acc[1].addPath(self._path(run.pts[acc[0] * CHUNK:(acc[0] + 1) * CHUNK + 1]))
                acc[0] += 1
            pen = QPen(QColor.fromRgb(run.rgb), 1.4)
            pen.setCosmetic(True)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            if full:
                p.drawPath(acc[1])
            tail = run.pts[full * CHUNK:m]
            if len(tail) > 1:
                p.drawPath(self._path(tail))
        pos = self.sim.needle(n)
        if pos is not None:
            r = NEEDLE_R / option.levelOfDetailFromTransform(p.worldTransform())
            ring = QPen(tk.qcolor(self.t.accent), 2)
            ring.setCosmetic(True)
            p.setPen(ring)
            p.setBrush(tk.alpha(self.t.accent, 0.25))
            p.drawEllipse(QRectF(pos[0] - r, pos[1] - r, 2 * r, 2 * r))


def clock(seconds: int) -> str:
    h, rest = divmod(max(seconds, 0), 3600)
    return f"{h}:{rest // 60:02d}:{rest % 60:02d}" if h else f"{rest // 60}:{rest % 60:02d}"


class TimelineSlider(QWidget):
    """Frise des blocs de couleur (largeur proportionnelle aux points) avec tête de lecture ; clic ou glisser = chercher."""
    moved = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.sim: Simulation | None = None                  # blocs de couleur (pendant la simulation seulement)
        self.total = 0
        self.value: int | None = None                       # None : pas de simulation en cours
        self.playing = False
        self.t = tk.for_palette(self.palette())
        self.setFixedHeight(SLIDER_H)
        self.setMaximumWidth(SLIDER_MAX_W)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self, tr("Chronologie de couture"), tr("Cliquer ou glisser pour se placer dans la couture"))

    def sizeHint(self) -> QSize:
        return QSize(160, SLIDER_H)

    def _x(self, n: int) -> float:
        total = self.total
        return 2 + (self.width() - 4) * (n / total if total else 0)

    def _seek(self, x: float) -> None:
        total = self.total
        if total:
            self.moved.emit(round(min(max((x - 2) / max(self.width() - 4, 1), 0.0), 1.0) * total))

    def mousePressEvent(self, e) -> None:
        self._seek(e.position().x())

    def mouseMoveEvent(self, e) -> None:
        self._seek(e.position().x())

    def keyPressEvent(self, e) -> None:
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if step is None or not self.total:
            return super().keyPressEvent(e)
        self.moved.emit((self.value or 0) + step * max(1, self.total // 100))

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        t = self.t
        full = self.underMouse() or self.playing or self.hasFocus()
        h = SLIDER_H - 10 if full else THIN_H
        track = QRectF(2, (SLIDER_H - h) / 2, self.width() - 4, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.field))
        p.drawRoundedRect(track, 3, 3)
        if self.sim is not None:
            for b in self.sim.blocks:
                x0, x1 = self._x(b.start), self._x(b.end)
                base = QColor.fromRgb(b.rgb)
                p.setBrush(base)
                p.drawRect(QRectF(x0, track.top(), max(x1 - x0, 1), track.height()))
                if self.value is not None and self.value < b.end:        # partie pas encore cousue : voilée
                    cut = max(x0, self._x(self.value))
                    p.setBrush(tk.alpha(t.left_b, 0.7))
                    p.drawRect(QRectF(cut, track.top(), max(x1 - cut, 0), track.height()))
        if self.value is not None:
            x = self._x(self.value)
            p.setPen(QPen(tk.qcolor(t.text), 2))
            p.drawLine(int(x), 1, int(x), SLIDER_H - 1)
        if self.hasFocus():
            p.setPen(QPen(tk.qcolor(t.focus), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-1, -2, 1, 2), 4, 4)
        p.end()


class TimelineBar(QWidget):
    """Lecture/pause, vitesse, arrêts de couleur et frise ; pilote le calque de simulation de la vue."""
    width_changed = Signal()                                # le compteur a changé de largeur : la barre d'état refait sa mise en page

    def __init__(self, page) -> None:
        super().__init__()
        self.page = page
        self.index, self.active, self.playing = 0, False, False
        self._sim: Simulation | None = None
        self._tot = (0, 0)                                  # (points, secondes) de la page, d'après ses métriques
        self._acc = 0.0                                     # points fractionnaires non encore avancés
        self.timer = QTimer(self)                           # le fond est celui de la barre d'état qui l'intègre
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(lambda: self.advance(TICK_MS / 1000))
        self.prev_btn = self._btn(tr("Couleur précédente"), self.prev_stop)
        self.play_btn = self._btn(tr("Lire la couture"), self.toggle)
        self.next_btn = self._btn(tr("Couleur suivante"), self.next_stop)
        self.stop_btn = self._btn(tr("Arrêter la simulation"), self.stop)
        self.speed = QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"x{s}", s)
        self.speed.setToolTip(tr("Vitesse de lecture"))
        style.name(self.speed, tr("Vitesse de lecture"))
        self.slider = TimelineSlider()
        self.label = QLabel()
        self.label.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))     # chasse fixe : le compteur ne saute pas
        self.label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        style.name(self.label, tr("Avancement de la couture"))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        for w in (self.prev_btn, self.play_btn, self.next_btn, self.slider, self.label, self.speed, self.stop_btn):
            lay.addWidget(w)
        self.slider.moved.connect(self.set_index)
        self.set_tokens(tk.for_palette(self.palette()))
        self.sync()

    def _btn(self, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        style.name(b, tip)
        b.clicked.connect(lambda _c=False: slot())
        return b

    def set_tokens(self, t: tk.Tokens) -> None:
        self.t = self.slider.t = t
        for b, name in ((self.prev_btn, "skip-prev"), (self.next_btn, "skip-next"), (self.stop_btn, "stop")):
            b.setIcon(icons.icon(name, t, 16))
        self.slider.update()
        self.sync()

    # --- données ------------------------------------------------------------------------------------
    @property
    def sim(self) -> Simulation:
        if self._sim is None:
            doc = self.page.doc
            self._sim = build(flatten(doc.page, doc.settings.hat) if doc is not None else flatten(Page("")))
        return self._sim

    def refresh(self, m: dict | None) -> None:
        """Le contenu a changé (`m` : métriques de la page) : la simulation en cours, périmée, s'arrête ; elle sera
        recalculée à la demande (lecture ou déplacement), jamais ici."""
        self.stop()
        self._sim = None
        self._tot = (m["stitches"], estimate_seconds(m["stitches"], m["trims"], m["color_changes"])) if m else (0, 0)
        self.sync()

    @property
    def rate(self) -> float:
        return STITCHES_PER_SECOND * self.speed.currentData()

    # --- lecture ------------------------------------------------------------------------------------
    def set_index(self, n: int) -> None:
        sim = self.sim
        self.index = min(max(n, 0), sim.total)
        self.active = True
        self.page.view.set_simulation(sim, self.index)
        self.sync()

    def play(self) -> None:
        if not self._tot[0]:
            return
        if not self.active or self.index >= self.sim.total:
            self._acc = 0.0
            self.set_index(0)
        self.playing = True
        self.timer.start()
        self.sync()

    def pause(self) -> None:
        self.playing = False
        self.timer.stop()
        self.sync()

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def stop(self) -> None:
        was = self.active
        self.playing = self.active = False
        self.timer.stop()
        self.index, self._acc = 0, 0.0
        if was:
            self.page.view.set_simulation(None)
        self.sync()

    def advance(self, dt: float) -> None:
        """Avance de `dt` secondes à la vitesse choisie ; s'arrête sur le dernier point."""
        self._acc += self.rate * dt
        whole = int(self._acc)
        self._acc -= whole
        if whole:
            self.set_index(self.index + whole)
        if self.index >= self.sim.total:
            self.pause()

    def next_stop(self) -> None:
        self.set_index(self.sim.next_stop(self.index if self.active else 0))

    def prev_stop(self) -> None:
        self.set_index(self.sim.prev_stop(self.index))

    # --- affichage ----------------------------------------------------------------------------------
    def sync(self) -> None:
        if not self.isVisible():                            # recalculé à l'affichage
            return
        has = self._tot[0] > 0
        for w in (self.prev_btn, self.play_btn, self.next_btn, self.speed, self.slider):
            w.setEnabled(has)
        self.stop_btn.setEnabled(self.active)
        self.play_btn.setIcon(icons.icon("pause" if self.playing else "play", self.t, 16))
        self.play_btn.setToolTip(tr("Pause") if self.playing else tr("Lire la couture"))
        self.slider.playing = self.playing
        self.slider.sim = self._sim if self.active else None      # la frise n'existe que pendant la simulation
        self.slider.value = self.index if self.active else None
        self.slider.update()
        total, secs = self._tot
        self.slider.total = total
        n = self.index if self.active else total
        self.label.setText(f"{n} / {total}")
        w = self.label.fontMetrics().horizontalAdvance("9" * (2 * len(str(total)) + 3))        # plus large valeur possible
        if w != self.label.width():
            self.label.setFixedWidth(w)
            self.width_changed.emit()
        self.label.setToolTip(tr("Points cousus · temps : {t} / {tt}", t=clock(self.sim.seconds(n) if self.active else secs), tt=clock(secs)))

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.sync()
