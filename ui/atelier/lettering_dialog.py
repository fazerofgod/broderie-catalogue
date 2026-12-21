"""Lettrage de l'Atelier : texte -> contours (Qt) -> remplissage tatami (core.atelier.digitize), aperçu en direct.

Les contours se calculent ici (QPainterPath, thread principal, rapide) ; le remplissage tourne dans un worker du
TaskRunner, relancé 200 ms après chaque réglage ; les résultats périmés sont ignorés."""
from __future__ import annotations

import math

from pyembroidery import EmbPattern
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPainterPath, QPixmap, QTransform
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFontComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from core.atelier.digitize import DigitizeParams, LetteringSource, stitch_polygons
from core.atelier.document import Page, StitchObject, metrics
from core.i18n import tr
from ui import popin, style
from ui.atelier import panels
from ui.atelier.import_dialog import Preview, _spin

DEBOUNCE_MS = 200
FONT_PX = 200                      # taille de travail des contours ; ramenée à la hauteur demandée
ALIGNS = ("left", "center", "right")
DEFAULT_RGB = 0x203060


_fonts_done = False


def register_zigzag_fonts() -> None:
    """Ajoute les polices fournies avec ZigZag (OFL) à la base Qt, une seule fois ; sans effet si le moteur est absent."""
    global _fonts_done
    if _fonts_done:
        return
    _fonts_done = True
    try:
        from core import zigzag_bin
        d = zigzag_bin.fonts_dir()
    except ImportError:
        return
    for f in sorted(d.glob("*.[to]tf")) if d else ():
        QFontDatabase.addApplicationFont(str(f))


def outlines(text: str, family: str, height_mm: float, align: str = "center", arc_mm: float = 0.0) -> list[list[tuple[float, float]]]:
    """Contours (mm, Y vers le bas, centrés) du texte ; `height_mm` = hauteur des capitales ; arc_mm > 0 : lettres posées sur un cercle."""
    font = QFont()
    font.setFamily(family)
    font.setPixelSize(FONT_PX)
    fm = QFontMetricsF(font)
    k = height_mm / max(fm.capHeight(), 1.0)                 # pixels de travail -> mm
    lines = text.split("\n")
    widths = [fm.horizontalAdvance(ln) for ln in lines]
    block = max(widths)
    path = QPainterPath()
    for i, (ln, w) in enumerate(zip(lines, widths)):
        x0 = {"left": 0.0, "center": (block - w) / 2, "right": block - w}[align]
        if arc_mm <= 0:
            path.addText(x0, i * fm.lineSpacing(), font, ln)
            continue
        r = arc_mm / k - i * fm.lineSpacing()                   # lignes suivantes : arcs concentriques vers l'intérieur
        r = max(r, fm.lineSpacing() / 2)                        # trop de lignes pour le rayon : les dernières se tassent au centre
        u = x0
        for ch in ln:
            adv = fm.horizontalAdvance(ch)
            if not ch.isspace():
                th = (u + adv / 2 - block / 2) / r             # angle depuis le haut, sens horaire
                g = QPainterPath()
                g.addText(-adv / 2, 0, font, ch)
                tf = QTransform().translate(r * math.sin(th), -r * math.cos(th)).rotateRadians(th)
                path.addPath(tf.map(g))
            u += adv
    rings = []
    for poly in path.simplified().toSubpathPolygons():          # simplified : fusionne les recouvrements d'une même lettre
        pts = [(q.x() * k, q.y() * k) for q in poly]
        if pts and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 3:
            rings.append(pts)
    if not rings:
        return []
    xs = [x for r in rings for x, _ in r]
    ys = [y for r in rings for _, y in r]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return [[(x - cx, y - cy) for x, y in r] for r in rings]


class LetteringDialog(QDialog):
    """`result_pair` = (LetteringSource, EmbPattern) une fois accepté ; `apply` : rouvert sur un objet existant."""

    def __init__(self, runner, source: LetteringSource | None = None, apply: bool = False,
                 parent: QWidget | None = None, opts: dict | None = None) -> None:
        super().__init__(parent)
        self.opts = opts                          # réglages du document transmis à ZigZag (page.stitch_opts())
        self.setWindowTitle(tr("Modifier le lettrage") if apply else tr("Lettrage"))
        self.runner = runner
        self.result_pair: tuple[LetteringSource, EmbPattern] | None = None
        self._latest: tuple[LetteringSource, EmbPattern] | None = None
        self._key = f"atelier-lettering-{id(self)}"
        self._job = None
        s = source
        p = s.params if s else DigitizeParams(fill_angle=45.0, density_mm=0.4, stitch_mm=3.0, underlay=True,
                                              pull_comp_mm=0.2, outline=False)
        self.rgb = s.rgb if s else DEFAULT_RGB
        self.text = QPlainTextEdit(s.text if s else "")
        self.text.setPlaceholderText(tr("Votre texte"))
        self.text.setFixedHeight(70)
        style.name(self.text, tr("Texte du lettrage"))
        register_zigzag_fonts()
        self.font_box = QFontComboBox()
        if s:
            f = QFont()
            f.setFamily(s.font)
            self.font_box.setCurrentFont(f)
        style.name(self.font_box, tr("Police"))
        self.height_mm = _spin(QDoubleSpinBox, 0.1, 3000, s.height_mm if s else 20.0, 1, " mm", 1, tr("Hauteur des capitales"))
        self.align_box = QComboBox()
        for key, label in zip(ALIGNS, (tr("Gauche"), tr("Centre"), tr("Droite"))):
            self.align_box.addItem(label, key)
        self.align_box.setCurrentIndex(ALIGNS.index(s.align) if s else 1)
        style.name(self.align_box, tr("Alignement"))
        self.arc = _spin(QDoubleSpinBox, 0, 10000, s.arc_mm if s else 0.0, 5, " mm", 1, tr("Rayon de l'arc, 0 pour une ligne droite"))
        self.angle = _spin(QDoubleSpinBox, 0, 180, p.fill_angle, 5, "°", 0, tr("Angle du remplissage"))
        self.density = _spin(QDoubleSpinBox, 0.1, 3, p.density_mm, 0.05, " mm", 2, tr("Densité du remplissage"))
        self.color_btn = QPushButton(tr("Couleur du fil"))
        self.color_btn.setAutoDefault(False)
        style.name(self.color_btn, self.color_btn.text())
        self._sync_color()
        form = QFormLayout()
        for label, w in ((tr("Texte"), self.text), (tr("Police"), self.font_box), (tr("Hauteur"), self.height_mm),
                         (tr("Alignement"), self.align_box), (tr("Arc"), self.arc), (tr("Angle"), self.angle),
                         (tr("Densité"), self.density), (tr("Fil"), self.color_btn)):
            form.addRow(label, w)
        self.view = Preview(tr("Aperçu des points"))
        self.status = QLabel()
        self.status.setWordWrap(True)
        style.name(self.status, tr("Résultat du lettrage"))
        self.cancel_btn = QPushButton(tr("Annuler"))
        self.ok_btn = QPushButton(tr("Appliquer") if apply else tr("Créer"))
        self.ok_btn.setProperty("role", "primary")
        self.ok_btn.setEnabled(False)
        for b in (self.cancel_btn, self.ok_btn):
            b.setAutoDefault(False)
            style.name(b, b.text())
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self._accept)
        self.color_btn.clicked.connect(self._pick_color)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.ok_btn)
        right = QVBoxLayout()
        right.addWidget(self.view, 1)
        right.addWidget(self.status)
        right.addLayout(buttons)
        lay = QHBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(right, 1)
        self.setMinimumWidth(780)               # la hauteur suit le formulaire (popin)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._compute)
        for sig in (self.text.textChanged, self.font_box.currentFontChanged, self.height_mm.valueChanged,
                    self.align_box.currentIndexChanged, self.arc.valueChanged, self.angle.valueChanged,
                    self.density.valueChanged):
            sig.connect(self._changed)
        popin.embed(self)
        self._compute()

    def _sync_color(self) -> None:
        pm = QPixmap(14, 14)
        pm.fill(QColor.fromRgb(self.rgb))
        self.color_btn.setIcon(pm)

    def _pick_color(self) -> None:
        rgb = panels.choose_color(self, self.rgb)
        if rgb is not None:
            self.rgb = rgb
            self._sync_color()
            self._changed()

    def params(self) -> DigitizeParams:
        return DigitizeParams(fill_angle=self.angle.value(), density_mm=self.density.value(), stitch_mm=3.0,
                              underlay=True, pull_comp_mm=0.2, outline=False)

    def _changed(self, *_a) -> None:
        self.ok_btn.setEnabled(False)
        self._latest = None
        self._timer.start()

    def _compute(self) -> None:
        self._timer.stop()
        text = self.text.toPlainText().rstrip("\n")
        if not text.strip():
            self.view.set_pattern(EmbPattern())
            self.status.setText(tr("Saisissez un texte."))
            return
        src = LetteringSource(text, self.font_box.currentFont().family(), self.height_mm.value(),
                              self.align_box.currentData(), self.arc.value(), self.rgb, self.params(),
                              outlines(text, self.font_box.currentFont().family(), self.height_mm.value(),
                                       self.align_box.currentData(), self.arc.value()))
        self.status.setText(tr("Calcul en cours…"))
        self._job = self.runner.submit(lambda _ctx: (src, stitch_polygons(src.rings, src.params, src.rgb, self.opts)),
                                       key=self._key, on_result=self._done, on_error=self._failed)

    def _done(self, pair) -> None:
        if self._timer.isActive():                # réglage modifié depuis : résultat périmé
            return
        self._latest = pair
        self.view.set_pattern(pair[1])
        m = metrics(Page("", [StitchObject(pair[1], "")]))
        self.status.setText(tr("{n} points · {w} × {h} mm", n=m["stitches"], w=f"{m['width_mm']:.1f}",
                               h=f"{m['height_mm']:.1f}"))
        self.ok_btn.setEnabled(True)

    def _failed(self, text: str) -> None:
        if self._timer.isActive():
            return
        self.view.set_pattern(EmbPattern())
        self.status.setText(tr("Lettrage impossible : {err}", err=text))

    def done(self, code: int) -> None:
        if self._job is not None:
            self._job.cancel()
        super().done(code)

    def _accept(self) -> None:
        if self._latest is not None:
            self.result_pair = self._latest
            self.accept()
