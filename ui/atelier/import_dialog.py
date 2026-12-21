"""Import d'une image ou d'un SVG dans l'Atelier : réglages de numérisation et aperçu des points en direct.

Le calcul (core.atelier.digitize) tourne dans un worker du TaskRunner ; chaque changement de réglage relance le
calcul après 300 ms et les résultats périmés sont ignorés (clé de tâche)."""
from __future__ import annotations

import io
import os
from dataclasses import replace

from PIL import Image
from pyembroidery import EmbPattern
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QSpinBox, QVBoxLayout, QWidget)

from core.atelier.digitize import DigitizeParams, VectorSource, stitch, vectorize
from core.atelier.document import Page, StitchObject, color_runs, metrics
from core.i18n import tr
from ui import popin, style

IMAGE_EXTS = ("png", "jpg", "jpeg", "bmp", "gif", "tif", "tiff", "webp")
SVG_SIDE = 1000                  # plus grand côté de la rastérisation d'un SVG, en pixels
DEBOUNCE_MS = 300
PREVIEW_SIDE = 700               # l'image source affichée est réduite à ce côté


def rasterize_svg(path: str, side: int = SVG_SIDE) -> Image.Image:
    """SVG -> image RGBA sur fond transparent, plus grand côté = `side`."""
    r = QSvgRenderer(path)
    if not r.isValid():
        raise ValueError(tr("Fichier SVG illisible."))
    size = r.defaultSize()
    if size.isEmpty():
        size = QSize(side, side)
    k = side / max(size.width(), size.height())
    img = QImage(max(1, round(size.width() * k)), max(1, round(size.height() * k)), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    r.render(p)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")


def load_image(path: str) -> Image.Image:
    """Image ou SVG du disque ; ValueError / OSError si illisible."""
    if path.lower().endswith(".svg"):
        return rasterize_svg(path)
    with Image.open(path) as f:
        return f.copy()


def _qimage(img: Image.Image) -> QImage:
    img = img.copy()
    img.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    rgba = img.convert("RGBA")
    return QImage(rgba.tobytes(), rgba.width, rgba.height, 4 * rgba.width, QImage.Format.Format_RGBA8888).copy()


class Preview(QWidget):
    """Affiche, ajusté au cadre, soit une image (`set_image`), soit les points d'un motif (`set_pattern`)."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self._image: QImage | None = None
        self._paths: list[tuple[int, QPainterPath]] = []
        self.setMinimumSize(280, 280)
        style.name(self, name)

    def sizeHint(self) -> QSize:
        return QSize(340, 340)

    def set_image(self, img: QImage) -> None:
        self._image = img
        self.update()

    def set_pattern(self, pat) -> None:
        self._paths = []
        for rgb, runs in color_runs(pat):
            path = QPainterPath()
            for run in runs:
                path.moveTo(*run[0])
                for x, y in run[1:]:
                    path.lineTo(x, y)
            self._paths.append((rgb, path))
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), self.palette().base())
        box = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        if self._image is not None:
            s = min(box.width() / self._image.width(), box.height() / self._image.height())
            w, h = self._image.width() * s, self._image.height() * s
            p.drawImage(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), self._image)
        else:
            rects = [path.boundingRect() for _c, path in self._paths if not path.isEmpty()]
            if rects:
                r = rects[0]
                for o in rects[1:]:
                    r = r.united(o)
                s = min(box.width() / max(r.width(), 1), box.height() / max(r.height(), 1))
                p.translate(box.center() - QPointF(r.center().x() * s, r.center().y() * s))
                p.scale(s, s)
                for rgb, path in self._paths:
                    pen = QPen(QColor.fromRgb(rgb), 1.2)
                    pen.setCosmetic(True)
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    p.setPen(pen)
                    p.drawPath(path)
        p.end()


def _spin(cls, lo, hi, value, step=None, suffix="", decimals=None, name=""):
    w = cls()
    w.setRange(lo, hi)
    if decimals is not None:
        w.setDecimals(decimals)
    if step is not None:
        w.setSingleStep(step)
    w.setSuffix(suffix)
    w.setValue(value)
    w.setKeyboardTracking(False)
    style.name(w, name)
    return w


class ImportDialog(QDialog):
    """Réglages + aperçu. `result_pair` = (VectorSource, EmbPattern) une fois accepté.
    `apply` : rouvert depuis « Convert », le bouton s'appelle « Appliquer »."""

    def __init__(self, runner, path: str, params: DigitizeParams | None = None, apply: bool = False,
                 parent: QWidget | None = None, opts: dict | None = None) -> None:
        super().__init__(parent)
        self.opts = opts                          # réglages du document transmis à ZigZag (page.stitch_opts())
        self.setWindowTitle(tr("Appliquer la vectorisation") if apply else tr("Importer une image"))
        self.runner, self.path = runner, path
        self.image = load_image(path)
        self.result_pair: tuple[VectorSource, object] | None = None
        self._latest: tuple[VectorSource, object] | None = None
        self._key = f"atelier-import-{id(self)}"
        p = params or DigitizeParams()
        self.colors = _spin(QSpinBox, 2, 16, p.colors, name=tr("Nombre de couleurs"))
        self.min_area = _spin(QDoubleSpinBox, 0, 200, p.min_area_mm2, 0.5, " mm²", 1, tr("Surface minimale d'une région"))
        self.smoothing = QSlider(Qt.Orientation.Horizontal)
        self.smoothing.setRange(0, 100)
        self.smoothing.setValue(round(p.smoothing * 100))
        style.name(self.smoothing, tr("Lissage des contours"))
        self.width_mm = _spin(QDoubleSpinBox, 1, 10000, p.width_mm, 5, " mm", 1, tr("Largeur du motif"))
        self.height_label = QLabel()
        style.name(self.height_label, tr("Hauteur résultante"))
        self.angle = _spin(QDoubleSpinBox, 0, 180, p.fill_angle, 5, "°", 0, tr("Angle du remplissage"))
        self.density = _spin(QDoubleSpinBox, 0.1, 3, p.density_mm, 0.05, " mm", 2, tr("Densité du remplissage"))
        self.stitch_len = _spin(QDoubleSpinBox, 0.5, 12, p.stitch_mm, 0.5, " mm", 1, tr("Longueur de point"))
        self.pull = _spin(QDoubleSpinBox, 0, 2, p.pull_comp_mm, 0.05, " mm", 2, tr("Compensation de tirage"))
        self.underlay = QCheckBox(tr("Sous-couche"))
        self.underlay.setChecked(p.underlay)
        self.outline = QCheckBox(tr("Contour"))
        self.outline.setChecked(p.outline)
        self.ignore_bg = QCheckBox(tr("Ignorer le fond"))
        self.ignore_bg.setChecked(p.ignore_background)
        for c in (self.underlay, self.outline, self.ignore_bg):
            style.name(c, c.text())
        form = QFormLayout()
        for label, w in ((tr("Couleurs"), self.colors), (tr("Surface min."), self.min_area),
                         (tr("Lissage"), self.smoothing), (tr("Largeur"), self.width_mm), (tr("Hauteur"), self.height_label),
                         (tr("Angle"), self.angle), (tr("Densité"), self.density), (tr("Longueur de point"), self.stitch_len),
                         (tr("Compensation"), self.pull), ("", self.underlay), ("", self.outline), ("", self.ignore_bg)):
            form.addRow(label, w)
        self.src_view, self.out_view = Preview(tr("Image source")), Preview(tr("Aperçu des points"))
        self.src_view.set_image(_qimage(self.image))
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, tr("Résultat de la numérisation"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.ok_btn = QPushButton(tr("Appliquer") if apply else tr("Créer"))
        self.ok_btn.setProperty("role", "primary")
        self.ok_btn.setEnabled(False)
        for b in (self.cancel_btn, self.ok_btn):
            b.setAutoDefault(False)
            style.name(b, b.text())
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)
        views = QHBoxLayout()
        for title, v in ((tr("Image source"), self.src_view), (tr("Aperçu des points"), self.out_view)):
            col = QVBoxLayout()
            col.addWidget(QLabel(title))
            col.addWidget(v, 1)
            views.addLayout(col, 1)
        right = QVBoxLayout()
        right.addLayout(views, 1)
        right.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.ok_btn)
        right.addLayout(buttons)
        lay = QHBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(right, 1)
        self.setMinimumWidth(900)               # la hauteur suit le formulaire et les aperçus (popin)
        self._job = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._compute)
        for s in (self.colors.valueChanged, self.min_area.valueChanged, self.smoothing.valueChanged,
                  self.width_mm.valueChanged, self.angle.valueChanged, self.density.valueChanged,
                  self.stitch_len.valueChanged, self.pull.valueChanged, self.underlay.toggled, self.outline.toggled,
                  self.ignore_bg.toggled):
            s.connect(self._changed)
        self._sync_height()
        popin.embed(self)
        self._compute()

    def params(self) -> DigitizeParams:
        return DigitizeParams(colors=self.colors.value(), min_area_mm2=self.min_area.value(),
                              smoothing=self.smoothing.value() / 100, width_mm=self.width_mm.value(),
                              fill_angle=self.angle.value(), density_mm=self.density.value(),
                              stitch_mm=self.stitch_len.value(), underlay=self.underlay.isChecked(),
                              pull_comp_mm=self.pull.value(), outline=self.outline.isChecked(),
                              ignore_background=self.ignore_bg.isChecked())

    def _sync_height(self, pat=None) -> None:
        if pat is not None:
            h = metrics(Page("", [StitchObject(pat, "")]))["height_mm"]
        else:
            h = self.width_mm.value() * self.image.height / max(1, self.image.width)
        self.height_label.setText(f"{h:.1f} mm")

    def _changed(self, *_a) -> None:
        self.ok_btn.setEnabled(False)
        self._latest = None
        self._sync_height()
        self._timer.start()

    def _compute(self) -> None:
        self._timer.stop()
        params, img, path, opts = self.params(), self.image, self.path, self.opts
        self.status.setText(tr("Calcul en cours…"))

        def job(_ctx):
            src = replace(vectorize(img, params), image_path=path)
            return src, stitch(src, opts)

        self._job = self.runner.submit(job, key=self._key, on_result=self._done, on_error=self._failed)

    def _done(self, pair) -> None:
        if self._timer.isActive():                # réglage modifié depuis : résultat périmé
            return
        src, pat = pair
        self._latest = pair
        self.out_view.set_pattern(pat)
        m = metrics(Page("", [StitchObject(pat, "")]))
        self._sync_height(pat)
        self.status.setText(tr("{n} points · {c} couleurs · {w} × {h} mm", n=m["stitches"], c=m["colors"],
                               w=f"{m['width_mm']:.1f}", h=f"{m['height_mm']:.1f}"))
        self.ok_btn.setEnabled(True)

    def _failed(self, text: str) -> None:
        if self._timer.isActive():
            return
        self.out_view.set_pattern(EmbPattern())
        self.status.setText(tr("Numérisation impossible : {err}", err=text))

    def done(self, code: int) -> None:
        if self._job is not None:
            self._job.cancel()
        super().done(code)

    def _accept(self) -> None:
        if self._latest is not None:
            self.result_pair = self._latest
            self.accept()


def default_name(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]
