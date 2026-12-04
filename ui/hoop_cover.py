"""Tambours à broder : rendu des couvertures (tracé réel d'un motif) et chargement paresseux.

Le dessin se fait dans un QImage sur un thread de travail (aucun QPixmap, aucune police, aucune
lecture de QPalette hors du thread UI : la palette est copiée dans un `Theme` immuable). Le QPixmap
est créé côté UI. Les couleurs viennent de la palette, les teintes de fil sont calculées
(QColor.fromHslF) puis ajustées en luminosité pour tenir >= 3:1 contre le tissu.
"""
from __future__ import annotations

import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass

import pyembroidery
from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QImageReader, QPainter, QPainterPath, QPalette, QPen,
                           QPixmap)

from core.preview.reader import (MAX_SEGMENTS, Blocks, Trace, read_inf,  # noqa: F401
                                 thread_for, trace_from_pattern, within_tolerance)
from core.variants import PreviewSource
from ui import style
from ui.workers import TaskRunner

MIN_CONTRAST = 3.3          # cible de calcul ; le cahier des charges exige >= 3:1
REAL_MIN_CONTRAST = 1.5     # vraie couleur de fil : en dessous, sous-trait couleur de l'anneau
IMAGE_MAX_BYTES = 64 << 20
IMAGE_MAX_PIXELS = 100_000_000
IMAGE_FORMATS = {b"png", b"jpg", b"jpeg", b"bmp", b"gif", b"webp", b"tif", b"tiff"}
CACHE_SIZE = 600
MAX_INFLIGHT = 2



# --- thème (copie immuable de la palette, utilisable depuis un thread) -----------------------
def _blend(pal: QPalette, amount: float) -> int:
    """Couleur opaque entre le tissu (Base) et le texte : lisible en clair comme en sombre."""
    ink = pal.color(QPalette.ColorRole.WindowText)
    ink.setAlphaF(amount * ink.alphaF())
    return style.composite(ink, pal.color(QPalette.ColorRole.Base)).rgba()


@dataclass(frozen=True)
class Theme:
    fabric: int         # Base
    text: int           # WindowText
    ring: int           # texte fondu dans le tissu (Mid est invisible en sombre sur macOS)
    ring_inner: int     # idem, plus soutenu
    dark: bool

    @classmethod
    def from_palette(cls, pal: QPalette) -> "Theme":
        fabric = pal.color(QPalette.ColorRole.Base)
        return cls(fabric.rgba(), pal.color(QPalette.ColorRole.WindowText).rgba(),
                   _blend(pal, 0.34), _blend(pal, 0.52),
                   fabric.lightnessF() < 0.5)

    @property
    def key(self) -> tuple:
        return (self.fabric, self.text, self.ring, self.ring_inner)


def _c(rgba: int) -> QColor:
    return QColor.fromRgba(rgba)


# --- couleurs de fil ------------------------------------------------------------------------------
_LIGHTNESS_OFFSETS = (0.0, 0.07, -0.05, 0.12, -0.08, 0.04)


def fit_lightness(hue: float, sat: float, target: float, fabric: QColor) -> QColor:
    """Couleur de teinte `hue` dont la luminosité, la plus proche de `target`, tient >= MIN_CONTRAST."""
    best, best_ratio = None, -1.0
    for step in sorted(range(5, 96), key=lambda s: abs(s / 100 - target)):
        c = QColor.fromHslF(hue % 1.0, sat, step / 100)
        c = QColor.fromRgb(c.rgb())                     # valeur 8 bits réellement peinte
        ratio = style.contrast_ratio(c, fabric)
        if ratio >= MIN_CONTRAST:
            return c
        if ratio > best_ratio:
            best, best_ratio = c, ratio
    return best


def thread_colors(hue: float, theme: Theme, n: int) -> list[QColor]:
    """Une couleur par bloc : même teinte, légère variation de luminosité, contraste garanti."""
    fabric = _c(theme.fabric)
    base = 0.68 if theme.dark else 0.34
    return [fit_lightness(hue, 0.62, base + _LIGHTNESS_OFFSETS[i % len(_LIGHTNESS_OFFSETS)], fabric)
            for i in range(max(1, n))]


# --- lecture ---------------------------------------------------------------------------------------
def _read_pattern(path: str):
    """Lecture pyembroidery (isolée pour pouvoir être remplacée dans les tests).

    EXP : lecteur maison (codes 0x80 0x02, coupes, codes inconnus traités correctement)."""
    if path.lower().endswith(".exp"):
        from core.formats.exp import exp_to_pattern
        with open(path, "rb") as f:
            return exp_to_pattern(f.read())
    return pyembroidery.read(path)


def read_trace(path: str) -> Trace | None:
    """Tracé complet (blocs, indices de couleur, bornes, fils) ; None si illisible ou vide."""
    try:
        return trace_from_pattern(_read_pattern(path))
    except Exception:  # noqa: BLE001 - fichier illisible : tissu vide, jamais d'exception visible
        return None


def read_blocks(path: str) -> Blocks | None:
    """Tracés par bloc de couleur, sans sauts ni coupes ; None si illisible ou vide."""
    t = read_trace(path)
    return t.blocks if t is not None else None


# --- dessin ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CoverSpec:
    kind: str               # "folder" | "pattern"
    path: str               # chemin absolu du .exp servant de couverture ("" : aucune)
    sha: str
    hue: float
    size: int               # côté logique en pixels
    dpr: float
    stacked: bool           # dossier ayant des sous-dossiers : second tambour derrière
    theme: Theme
    sources: tuple[PreviewSource, ...] = ()     # candidats d'aperçu ordonnés (vide : EXP seul)

    @property
    def key(self) -> tuple:
        return (self.kind, self.sha, round(self.hue, 3), self.size, round(self.dpr, 2),
                self.theme.key, self.stacked, self.sources)

    @property
    def blank_key(self) -> tuple:
        return (self.kind, self.size, round(self.dpr, 2), self.theme.key, self.stacked)


def _alpha(c: QColor, a: float) -> QColor:
    c = QColor.fromRgba(c.rgba())
    c.setAlphaF(a)
    return c


def _weave(p: QPainter, clip: QPainterPath, box: QRectF, theme: Theme) -> None:
    """Trame de tissu très discrète (quadrillage fin à faible opacité)."""
    p.save()
    p.setClipPath(clip)
    p.setPen(QPen(_alpha(_c(theme.text), 0.05), 0.6))
    step = 3.0
    x = box.left()
    while x < box.right():
        p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
        x += step
    y = box.top()
    while y < box.bottom():
        p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        y += step
    p.restore()


def _draw_hoop(p: QPainter, cx: float, cy: float, r: float, s: float, theme: Theme,
               screw: bool) -> QPainterPath:
    """Tambour (deux anneaux concentriques + tissu) ; retourne le tracé du disque de tissu."""
    ring_w, inner_w = 0.042 * s, 0.012 * s
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(_c(theme.ring))
    p.drawEllipse(QPointF(cx, cy), r, r)
    p.setBrush(_c(theme.ring_inner))
    p.drawEllipse(QPointF(cx, cy), r - ring_w, r - ring_w)
    rf = r - ring_w - inner_w
    p.setBrush(_c(theme.fabric))
    p.drawEllipse(QPointF(cx, cy), rf, rf)
    disc = QPainterPath()
    disc.addEllipse(QPointF(cx, cy), rf, rf)
    _weave(p, disc, QRectF(cx - rf, cy - rf, 2 * rf, 2 * rf), theme)
    if screw:                                    # petite vis de tension, en haut
        w, h = 0.12 * s, 0.085 * s
        box = QRectF(cx - w / 2, cy - r - 0.045 * s, w, h)
        p.setPen(QPen(_c(theme.ring_inner), 1.0))
        p.setBrush(_c(theme.ring))
        p.drawRoundedRect(box, 0.02 * s, 0.02 * s)
        p.drawLine(QPointF(cx, box.top() + 1.5), QPointF(cx, box.bottom() - 1.5))
    return disc


def _draw_sign(p: QPainter, cx: float, cy: float, s: float, theme: Theme) -> None:
    """Signe discret « fichier absent » : une petite croix."""
    d = 0.07 * s
    pen = QPen(_alpha(_c(theme.text), 0.45), max(1.5, s / 70))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d))
    p.drawLine(QPointF(cx - d, cy + d), QPointF(cx + d, cy - d))


def _draw_thread(p: QPainter, blocks: Blocks, box: QRectF, fit_radius: float | None,
                 hue: float, theme: Theme, s: float, real: list[QColor] | None = None) -> None:
    pts = [pt for b in blocks for run in b for pt in run]
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
    if fit_radius is not None:           # tambour : le point le plus éloigné tient dans le disque
        mid_x, mid_y = (x0 + x1) / 2, (y0 + y1) / 2
        far = max(math.hypot(x - mid_x, y - mid_y) for x, y in pts)
        scale = fit_radius / max(far, 1e-6)
    else:                                 # carré de tissu : le cadre tient dans le carré
        scale = min(box.width() / w, box.height() / h)
    mx, my = box.center().x(), box.center().y()
    ox, oy = (x0 + x1) / 2, (y0 + y1) / 2
    colors = real if real is not None else thread_colors(hue, theme, len(blocks))
    pen_w = max(0.9, s / 120)
    fabric = _c(theme.fabric)
    for b, color in zip(blocks, colors):
        path = QPainterPath()
        for run in b:
            path.moveTo(mx + (run[0][0] - ox) * scale, my + (run[0][1] - oy) * scale)
            for x, y in run[1:]:
                path.lineTo(mx + (x - ox) * scale, my + (y - oy) * scale)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if real is not None and style.contrast_ratio(color, fabric) < REAL_MIN_CONTRAST:
            under = QPen(_c(theme.ring), pen_w * 2.2)      # fil quasi invisible : sous-trait
            under.setCapStyle(Qt.PenCapStyle.RoundCap)
            under.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(under)
            p.drawPath(path)
        pen = QPen(color, pen_w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPath(path)


def _draw_image(p: QPainter, img: QImage, box: QRectF, fit_radius: float | None) -> None:
    """Image centrée, proportions gardées : dans le disque (diagonale <= diamètre) ou le carré."""
    iw, ih = img.width() / img.devicePixelRatio(), img.height() / img.devicePixelRatio()
    if iw <= 0 or ih <= 0:
        return
    if fit_radius is not None:
        scale = 2 * fit_radius / math.hypot(iw, ih)
    else:
        scale = min(box.width() / iw, box.height() / ih)
    w, h = iw * scale, ih * scale
    c = box.center()
    p.drawImage(QRectF(c.x() - w / 2, c.y() - h / 2, w, h), img)


def _paint(spec: CoverSpec, blocks: Blocks | None, missing: bool,
           real: list[QColor] | None = None, image: QImage | None = None) -> QImage:
    px = max(1, int(round(spec.size * spec.dpr)))
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(spec.dpr)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    try:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        s, theme = float(spec.size), spec.theme
        if spec.kind == "folder":
            r = 0.42 * s
            d = 0.06 * s if spec.stacked else 0.0
            cx, cy = s / 2 - d / 2, 0.54 * s + d / 2
            if spec.stacked:                     # l'empilement encode « contient des sous-dossiers »
                _draw_hoop(p, cx + d, cy - 1.3 * d, r, s, theme, screw=False)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                p.setPen(Qt.PenStyle.NoPen)      # liseré vide : détache les deux tambours
                p.setBrush(_c(theme.fabric))
                p.drawEllipse(QPointF(cx, cy), r + 0.018 * s, r + 0.018 * s)
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            disc = _draw_hoop(p, cx, cy, r, s, theme, screw=True)
            box = disc.boundingRect()
            if blocks or image is not None:
                p.save()
                p.setClipPath(disc)
                if image is not None:
                    _draw_image(p, image, box, box.width() / 2 * 0.9)
                else:
                    _draw_thread(p, blocks, box, box.width() / 2 * 0.86, spec.hue, theme, s, real)
                p.restore()
            elif missing:
                _draw_sign(p, cx, cy, s, theme)
        else:
            m = 0.09 * s
            box = QRectF(m, m, s - 2 * m, s - 2 * m)
            clip = QPainterPath()
            clip.addRoundedRect(box, 0.09 * s, 0.09 * s)
            p.setPen(QPen(_c(theme.ring), 1.2))
            p.setBrush(_c(theme.fabric))
            p.drawPath(clip)
            _weave(p, clip, box, theme)
            if blocks or image is not None:
                inner = box.adjusted(0.1 * s, 0.1 * s, -0.1 * s, -0.1 * s)
                if image is not None:
                    _draw_image(p, image, inner, None)
                else:
                    _draw_thread(p, blocks, inner, None, spec.hue, theme, s, real)
            elif missing:
                _draw_sign(p, box.center().x(), box.center().y(), s, theme)
    finally:
        p.end()
    return img


def blank_cover(spec: CoverSpec, missing: bool = False) -> QImage:
    """Tambour (ou carré de tissu) vide, immédiat ; avec `missing`, un signe discret."""
    return _paint(spec, None, missing)


def read_image(path: str, spec: CoverSpec) -> QImage | None:
    """Décode une image (QImage seulement, utilisable hors thread UI) ; None si refusée.
    Format contrôlé, taille de fichier et dimensions bornées, décodage à l'échelle."""
    try:
        if os.path.getsize(path) > IMAGE_MAX_BYTES:
            return None
        reader = QImageReader(path)
        reader.setAutoTransform(True)
        try:
            reader.setAllocationLimit(256)
        except Exception:  # noqa: BLE001 - absent avant Qt 6.8
            pass
        if not reader.canRead() or bytes(reader.format()).lower() not in IMAGE_FORMATS:
            return None
        size = reader.size()
        if size.isValid():
            if size.width() <= 0 or size.height() <= 0 \
                    or size.width() * size.height() > IMAGE_MAX_PIXELS:
                return None
            px = max(1, int(round(spec.size * spec.dpr)))
            k = min(1.0, px / max(size.width(), size.height()))
            if k < 1.0:
                reader.setScaledSize(QSize(max(1, round(size.width() * k)),
                                           max(1, round(size.height() * k))))
        img = reader.read()
        return None if img.isNull() else img
    except Exception:  # noqa: BLE001
        return None


def _real_colors(trace: Trace, threads: list[int]) -> list[QColor]:
    return [QColor.fromRgb(thread_for(threads, i)) for i in trace.indices]


def _try_source(spec: CoverSpec, src: PreviewSource, exp_trace) -> tuple | None:
    """Résultat (blocks, couleurs, image) d'un candidat, ou None s'il est refusé."""
    if src.kind == "image":
        img = read_image(src.path, spec)
        return (None, None, img) if img is not None else None
    if src.kind == "exp_inf":
        trace, inf = exp_trace(), read_inf(src.path)
        if trace is None or not inf:
            return None
        return trace.blocks, _real_colors(trace, [c.rgb for c in inf]), None
    if src.kind == "color":
        trace = read_trace(src.path)
        if trace is None or not trace.threads:
            return None
        if not src.same_dir:
            ref = exp_trace()
            if ref is None or not within_tolerance(trace.bounds, ref.bounds):
                return None
        return trace.blocks, _real_colors(trace, trace.threads), None
    return None


def render_cover(spec: CoverSpec, cancel: threading.Event | None = None) -> QImage | None:
    """Dessine la couverture. Jamais d'exception : fichier absent/illisible -> tissu vide + signe.
    Essaie les candidats `spec.sources` dans l'ordre, puis retombe sur l'EXP.
    Retourne None si annulé."""
    def cancelled() -> bool:
        return cancel is not None and cancel.is_set()

    if cancelled():
        return None
    cache: list = []

    def exp_trace() -> Trace | None:
        if not cache:
            cache.append(read_trace(spec.path) if spec.path else None)
        return cache[0]

    for src in spec.sources:
        if src.kind == "exp":
            break
        if cancelled():
            return None
        try:
            res = _try_source(spec, src, exp_trace)
        except Exception:  # noqa: BLE001
            res = None
        if res is not None:
            blocks, real, image = res
            if cancelled():
                return None
            return _paint(spec, blocks, False, real, image)
    if cancelled():
        return None
    trace = exp_trace()
    blocks = trace.blocks if trace is not None else None
    if cancelled():
        return None
    return _paint(spec, blocks, missing=blocks is None)


# --- chargement paresseux ------------------------------------------------------------------------------
class CoverLoader(QObject):
    """Cache LRU de QPixmap + file de rendus bornée (2 simultanés) sur le TaskRunner.

    `pixmap(spec)` rend tout de suite (cache ou tambour vide) et met le rendu en file. Les résultats
    d'une génération antérieure à `clear()` sont ignorés ; `set_wanted` écarte de la file les
    tuiles qui ne sont plus visibles.
    """
    ready = Signal()

    def __init__(self, runner: TaskRunner, max_inflight: int = MAX_INFLIGHT,
                 capacity: int = CACHE_SIZE, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._runner = runner
        self._max = max_inflight
        self._capacity = capacity
        self._cache: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._blanks: dict[tuple, QPixmap] = {}
        self._queue: OrderedDict[tuple, CoverSpec] = OrderedDict()
        self._pending: dict[tuple, object] = {}       # clé -> worker (cette génération)
        self._wanted: set[tuple] | None = None
        self._epoch = 0
        self._running = 0
        self._closed = False
        self.render_fn = render_cover               # remplaçable (tests)

    # -- API
    @property
    def cache_size(self) -> int:
        return len(self._cache)

    @property
    def running(self) -> int:
        return self._running

    def cached(self, key: tuple) -> QPixmap | None:
        return self._cache.get(key)

    def pixmap(self, spec: CoverSpec) -> QPixmap:
        pm = self._cache.get(spec.key)
        if pm is not None:
            self._cache.move_to_end(spec.key)
            return pm
        self._enqueue(spec)
        return self._blank(spec)

    def set_wanted(self, keys: set[tuple] | None) -> None:
        self._wanted = None if keys is None else set(keys)
        for k in [k for k in self._queue if self._wanted is not None and k not in self._wanted]:
            del self._queue[k]
            self._pending.pop(k, None)
        self._pump()

    def clear(self) -> None:
        """Palette ou taille changées : vide le cache et la file, invalide les rendus en cours."""
        self._epoch += 1
        self._cache.clear()
        self._blanks.clear()
        self._queue.clear()
        for w in self._pending.values():
            if w is not None:
                w.cancel()
        self._pending.clear()

    def close(self) -> None:
        self._closed = True
        self.clear()

    # -- interne
    def _blank(self, spec: CoverSpec) -> QPixmap:
        pm = self._blanks.get(spec.blank_key)
        if pm is None:
            pm = QPixmap.fromImage(blank_cover(spec))
            self._blanks[spec.blank_key] = pm
        return pm

    def _enqueue(self, spec: CoverSpec) -> None:
        if self._closed or not spec.path:
            return
        key = spec.key
        if key in self._queue or key in self._pending:
            return
        self._queue[key] = spec
        self._pending[key] = None
        self._pump()

    def _pump(self) -> None:
        while not self._closed and self._running < self._max and self._queue:
            key, spec = self._queue.popitem(last=False)
            epoch = self._epoch
            fn = self.render_fn
            worker = self._runner.submit(
                lambda ctx, spec=spec, fn=fn: fn(spec, ctx.cancel),
                on_result=lambda img, k=key, e=epoch: self._on_result(e, k, img),
                on_error=lambda _msg, k=key: self._pending.pop(k, None),
                on_finished=self._on_finished)
            if worker is None:                       # runner arrêté
                self._closed = True
                self._pending.clear()
                return
            self._running += 1
            self._pending[key] = worker

    def _on_result(self, epoch: int, key: tuple, image: QImage | None) -> None:
        if self._closed or epoch != self._epoch:
            return                                    # résultat périmé
        self._pending.pop(key, None)
        if image is None:
            return
        self._cache[key] = QPixmap.fromImage(image)
        while len(self._cache) > self._capacity:
            self._cache.popitem(last=False)
        self.ready.emit()

    def _on_finished(self) -> None:
        self._running = max(0, self._running - 1)
        self._pump()
