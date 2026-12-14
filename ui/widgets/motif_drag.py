"""Glisser-déposer de motifs vers le bloc Machine : type MIME dédié, vignette de glissement, lancement du QDrag."""
from __future__ import annotations

import json
from collections.abc import Iterable

from PySide6.QtCore import QMimeData, QObject, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QDrag, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QWidget

from ui.theme import tokens as tk

MIME = "application/x-broderie-motifs"      # JSON : liste d'identifiants de motif (ceux de la sélection globale)
TILE = 72                                    # côté (px logiques) d'une vignette du pixmap de glissement
MAX_TILES = 3                                # vignettes empilées au plus ; le compteur donne le total
STEP = 9                                     # décalage entre vignettes empilées


def encode(ids: Iterable[int]) -> QMimeData:
    mime = QMimeData()
    mime.setData(MIME, json.dumps([int(i) for i in dict.fromkeys(ids)]).encode("utf-8"))
    return mime


def decode(mime: QMimeData | None) -> list[int]:
    """Identifiants portés par `mime` ; liste vide si le type est absent ou le contenu invalide."""
    if mime is None or not mime.hasFormat(MIME):
        return []
    try:
        raw = json.loads(bytes(mime.data(MIME)).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return []
    if not isinstance(raw, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in raw):
        return []
    return list(dict.fromkeys(raw))


def tokens_for(w: QWidget) -> tk.Tokens:
    """Jeu de jetons (jour/nuit) déduit de la palette du widget, pour les vues sans accès au thème."""
    return tk.for_palette(w.palette())


def tile_pixmaps(view, indexes, limit: int = MAX_TILES) -> list[QPixmap]:
    """Rendu actuel des tuiles (la première est celle du dessus) : exactement ce que l'utilisateur voit."""
    out = []
    for idx in list(indexes)[:limit]:
        rect = view.visualRect(idx).intersected(view.viewport().rect())
        if not rect.isEmpty():
            out.append(view.viewport().grab(rect))
    return out


def drag_pixmap(tiles: list[QPixmap], count: int, t: tk.Tokens, dpr: float = 1.0) -> QPixmap:
    """Vignette(s) réduite(s) empilée(s) ; pastille de compteur si plusieurs motifs."""
    tiles = tiles[:MAX_TILES]
    n = max(len(tiles), 1)
    side = TILE + STEP * (n - 1)
    top = 10 if count > 1 else 0                 # place de la pastille au-dessus des vignettes
    px = QPixmap(round(side * dpr), round((side + top) * dpr))
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    for k, tile in enumerate(reversed(tiles) if tiles else [None]):
        off = STEP * (len(tiles) - 1 - k) if tiles else 0
        box = QRectF(off, top + off, TILE, TILE)
        path = QPainterPath()
        path.addRoundedRect(box, 8, 8)
        p.save()
        p.setClipPath(path)
        p.fillRect(box, tk.qcolor(t.paper))
        if tile is not None and not tile.isNull():
            tw, th = tile.width() / tile.devicePixelRatio(), tile.height() / tile.devicePixelRatio()
            k_ = min(TILE / tw, TILE / th)
            w, h = tw * k_, th * k_
            p.drawPixmap(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), tile,
                         QRectF(0, 0, tile.width(), tile.height()))
        p.restore()
        p.setPen(tk.qcolor(t.border))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 8, 8)
    if count > 1:
        text = str(count)
        f = QFont(p.font())
        f.setPointSizeF(10.0)
        f.setBold(True)
        p.setFont(f)
        w = max(20, p.fontMetrics().horizontalAdvance(text) + 12)
        badge = QRectF(side - w, 0, w, 20)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.accent))
        p.drawRoundedRect(badge, 10, 10)
        p.setPen(tk.qcolor(t.paper))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return px


class _Notifier(QObject):
    started = Signal()
    ended = Signal()


_notifier: _Notifier | None = None


def notifier() -> _Notifier:
    """Signaux début/fin de glissement de motifs (créé à la demande : pas de QObject avant QApplication)."""
    global _notifier
    if _notifier is None:
        _notifier = _Notifier()
    return _notifier


def _exec(drag: QDrag) -> Qt.DropAction:
    """Boucle de glissement système (isolée pour que les tests ne lancent jamais de boucle modale)."""
    return drag.exec(Qt.DropAction.CopyAction, Qt.DropAction.CopyAction)


def start_drag(view, mime: QMimeData, indexes, count: int) -> Qt.DropAction | None:
    """Lance le glissement depuis `view` (QAbstractItemView) ; None s'il n'y a rien à glisser."""
    if count <= 0:
        return None
    dpr = view.devicePixelRatioF()
    px = drag_pixmap(tile_pixmaps(view, indexes), count, tokens_for(view), dpr)
    drag = QDrag(view)
    drag.setMimeData(mime)
    drag.setPixmap(px)
    size = px.deviceIndependentSize().toSize()
    drag.setHotSpot(QPoint(size.width() // 2, size.height() // 2))
    note = notifier()
    note.started.emit()
    try:
        return _exec(drag)
    finally:
        note.ended.emit()
