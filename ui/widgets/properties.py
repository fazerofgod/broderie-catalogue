"""Onglet Propriétés : fiche d'un motif (avec ses variantes) ou édition groupée."""
from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QDateTime, QLocale, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QCursor, QDesktopServices, QGuiApplication, QIcon, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QTableWidget,
                               QMenu, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from core import i18n, palettes, spools
from core.design_check import estimate_seconds, format_duration
from core.i18n import tr, trn
from core.thread_usage import LOW, SHORT, thread_lengths, usage_rows   # thread_lengths : ré-export
from core.preview.store import ThumbStore
from core.formats.registry import machine_format
from core.tag_names import label
from core.textutil import fold_text
from core.models import CouleurFil, Motif, Tag
from core.repos import InfRepo, TagError
from core.repos.families import FamilyRepo
from core.repos.origins import Origin, OriginRepo
from core.repos.spool_map import SpoolMapRepo
from ui import anim, dialogs, style
from ui.orientation_service import OrientationService
from ui.state import CatalogueState
from ui.undo_commands import FavoriteCmd, push_tag
from ui.thumbs import companion_image, render_image
from ui.theme import icons, tokens as tk
from ui.widgets.flow import FlowLayout
from ui.widgets.cards import no_exp_text, dims_text, ordered_formats
from ui.widgets.inf_section import InfSection
from ui.widgets.tag_chip import ClassifyChip, source_tip
from ui.widgets.tag_editor import TagInput
from ui.widgets.explore_props import ExploreSheet
from ui.widgets.spool_sheet import SpoolSheet
from ui.widgets.size_widgets import SizeSendButton, SizesList
from ui.widgets.variants_list import VariantsList

NOTES_DEBOUNCE_MS = 700
PAGE_NONE, PAGE_ONE, PAGE_MANY, PAGE_SPOOL, PAGE_EXPLORE = 0, 1, 2, 3, 4
MAX_SUGGESTIONS = 8
PREVIEW_H = 200                 # hauteur fixe de l'aperçu (placeholder compris) : pas de saut de mise en page
PREVIEW_SRC = 480               # côté du rendu demandé (réduit ensuite à la largeur utile, nette en Retina)


def thread_tip() -> str:
    return tr("Estimation : longueur cousue × 1,2 (fil de dessus)")


def thread_text(metres: float) -> str:
    if metres < 0.1:
        return tr("< 0,1 m")
    return f"{metres:.1f}".replace(".", ",") + " m" if i18n.language() == "fr" else f"{metres:.1f} m"


def added_text(m: Motif) -> str:
    """Date d'ajout (UTC en base) au format court local ; « — » si absente."""
    d = QDateTime.fromString(m.created_at, Qt.DateFormat.ISODate)
    return QLocale().toString(d.toLocalTime().date(), QLocale.FormatType.ShortFormat) if d.isValid() else "—"


def origin_html(o: Origin) -> str:
    """« Wikimedia Commons · CC BY-SA 3.0 · Auteur · Page » (lien https seulement) ; licence inconnue : « à vérifier »."""
    from core import explore
    from html import escape
    src = tr("Import manuel") if o.site == "manual" else explore.source_names().get(o.site, o.site)
    parts = [escape(src), escape(o.license or tr("Licence à vérifier")), *([escape(o.author)] if o.author else [])]
    if o.page_url.startswith("https://"):
        parts.append(f'<a href="{escape(o.page_url, quote=True)}">{escape(tr("Page"))}</a>')
    return " · ".join(parts)


def _points(n: int | None) -> str:
    """Nombre de points : séparateur de milliers selon la langue (espace en français, virgule en anglais)."""
    return "—" if n is None else f"{n:,}".replace(",", " " if i18n.language() == "fr" else ",")


def preview_job(db, store, m: Motif, side: int):
    """Thread de travail : image compagnon (déjà redressée par l'EXIF) sinon rendu du motif tourné selon
    l'orientation enregistrée. Retourne un QImage ou None."""
    row = db.connection().execute(
        "SELECT cf.rel_path AS rel, sf.path AS root FROM companion_file cf JOIN source_folder sf "
        "ON sf.id=cf.folder_id WHERE cf.pattern_id=? AND cf.kind='image' "
        "ORDER BY cf.is_primary DESC, cf.id LIMIT 1", (m.id,)).fetchone()
    if row is not None:
        img = companion_image(os.path.join(row["root"], *row["rel"].split("/")), side)
        if img is not None:
            return img
    img = render_image(db, store, m, side)
    if img is None or m.preview_image is not None:      # photo d'aperçu compagnon : jamais tournée
        return img
    turns = SpoolMapRepo(db).turns_for([(m.id, m.lead_id or m.id, m.family_id)]).get(m.id, 0)
    return img.transformed(QTransform().rotate(90 * turns), Qt.TransformationMode.SmoothTransformation) if turns else img


class PreviewLabel(QLabel):
    """Aperçu à hauteur fixe : image réduite à la largeur utile, ratio conservé ; vide pendant le chargement."""

    turn_requested = Signal(int)            # -1 : quart de tour à gauche, +1 : à droite
    preview_requested = Signal()            # double-clic : aperçu agrandi

    def __init__(self) -> None:
        super().__init__()
        self._src: QPixmap | None = None
        self.setProperty("role", "preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(PREVIEW_H)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tr("Double-clic : aperçu"))
        self.turn_left_btn, self.turn_right_btn = QToolButton(self), QToolButton(self)
        for b, step, tip in ((self.turn_left_btn, -1, tr("Pivoter à gauche")), (self.turn_right_btn, 1, tr("Pivoter à droite"))):
            b.setAutoRaise(True)
            b.setFixedSize(28, 28)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.ArrowCursor)
            b.setProperty("role", "overlay")
            b.setToolTip(tip)
            style.name(b, tip)
            b.clicked.connect(lambda _c=False, s=step: self.turn_requested.emit(s))
            b.hide()

    def set_tokens(self, t) -> None:
        for b, name in ((self.turn_left_btn, "rotate-left"), (self.turn_right_btn, "rotate-right")):
            b.setIcon(icons.icon(name, t, 18))

    def set_source(self, pm: QPixmap | None) -> None:
        self._src = pm
        if pm is None:
            self._set_tools(False)
        self._refit()

    def _set_tools(self, on: bool) -> None:
        for b in (self.turn_left_btn, self.turn_right_btn):
            b.setVisible(on)

    def _place_tools(self) -> None:
        x, y = self.width() - 6, self.height() - 6
        self.turn_right_btn.move(x - 28, y - 28)
        self.turn_left_btn.move(x - 28 - 4 - 28, y - 28)

    def enterEvent(self, e) -> None:
        super().enterEvent(e)
        self._set_tools(self._src is not None and not self._src.isNull())

    def leaveEvent(self, e) -> None:
        super().leaveEvent(e)
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):   # les boutons enfants provoquent des « leave »
            self._set_tools(False)

    def mouseDoubleClickEvent(self, e) -> None:
        self.preview_requested.emit()
        e.accept()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._place_tools()
        self._refit()

    def _refit(self) -> None:
        if self._src is None or self._src.isNull():
            self.clear()
            return
        dpr = self.devicePixelRatioF()
        pm = self._src.scaled(round(self.width() * dpr), round(self.height() * dpr),
                              Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        self.setPixmap(pm)


def pdfs_near(path: str) -> list[str]:
    """PDF du dossier du fichier (même nom d'abord, puis alphabétique) ; [] si dossier illisible."""
    folder = os.path.dirname(path) if path else ""
    if not folder or not os.path.isdir(folder):
        return []
    try:
        names = [e.name for e in os.scandir(folder)
                 if e.name.lower().endswith(".pdf") and not e.name.startswith(".") and e.is_file()]
    except OSError:
        return []
    stem = os.path.splitext(os.path.basename(path))[0].casefold()
    names.sort(key=lambda n: (os.path.splitext(n)[0].casefold() != stem, n.casefold()))
    return [os.path.join(folder, n) for n in names]


def open_document(path: str) -> bool:
    """Ouvre un document avec l'application par défaut du système (Aperçu, Acrobat…)."""
    return bool(path) and os.path.isfile(path) and QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def reveal(path: str) -> bool:
    """Ouvre le dossier parent dans le Finder, fichier sélectionné (dossier seul hors macOS)."""
    if not path or not os.path.exists(path):
        return False
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
    return True


BRAND_BY_ORIGIN = {"jef": "Janome", "sew": "Janome", "pes": "Brother", "pec": "Brother", "hus": "Husqvarna",
                   "shv": "Husqvarna", "vp3": "Pfaff"}


def nuancier_text(c: CouleurFil) -> str:
    """Nuancier : celui du fichier si présent, sinon la marque du format (Brother/Janome…)."""
    if c.brand and c.brand.casefold() != c.origin.casefold():
        return c.brand + (f" {c.ref}" if c.ref else "")
    brand = BRAND_BY_ORIGIN.get(c.origin)
    return (brand + (f" {c.ref}" if c.ref else "")) if brand else "—"


def dot(rgb: int, size: int = 14) -> QIcon:
    dpr = max(2.0, QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 2.0)
    px = QPixmap(round(size * dpr), round(size * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(dpr / 2, dpr / 2)
    p.setBrush(tk.qcolor(f"#{rgb & 0xFFFFFF:06x}"))
    p.setPen(tk.qcolor(tk.GRID_TEXT2))
    p.drawEllipse(2, 2, size * 2 - 4, size * 2 - 4)
    p.end()
    px.setDevicePixelRatio(dpr)
    return QIcon(px)


class PageStack(QWidget):
    """Comme QStackedWidget mais seule la page visible compte dans la taille (pas de défilement inutile)."""

    def __init__(self) -> None:
        super().__init__()
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages: list[QWidget] = []
        self._cur = -1

    def addWidget(self, w: QWidget) -> None:
        self._pages.append(w)
        self._lay.addWidget(w)
        w.setVisible(False)

    def widget(self, i: int) -> QWidget:
        return self._pages[i]

    def count(self) -> int:
        return len(self._pages)

    def currentIndex(self) -> int:
        return self._cur

    def setCurrentIndex(self, i: int) -> None:
        self._cur = i
        for k, w in enumerate(self._pages):
            w.setVisible(k == i)


class ElidedLabel(QLabel):
    """Texte long (chemin) raccourci au milieu : ne force jamais la largeur du panneau."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def set_full_text(self, text: str, tooltip: str = "") -> None:
        self._full = text
        self.setToolTip(tooltip or text)
        self.setAccessibleName(tr("Fichier : {name}", name=text))
        self._refit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._refit()

    def _refit(self) -> None:
        shown = self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, max(20, self.width() - 2))
        if shown != self.text():
            super().setText(shown)

    def minimumSizeHint(self):
        return QSize(20, self.fontMetrics().height())


def _label(text="", role: str | None = None, wrap=True) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    if role:
        lab.setProperty("role", role)
    lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lab


class PropertiesPanel(QWidget):
    send_requested = Signal()
    open_atelier_requested = Signal()       # « Ouvrir dans l'Atelier » (motif affiché)
    skip_requested = Signal(int)            # « Passer » : sélectionner le motif suivant de la grille
    variant_selected = Signal(int)          # id de la variante choisie (clic ou ↑/↓ dans « Variantes »)
    preview_requested = Signal(int)         # id du motif dont l'aperçu agrandi est demandé (double-clic sur l'image)
    playback_requested = Signal(int)        # id du motif à rejouer point par point
    revectorize_requested = Signal(str)     # original d'un dessin vectorisé automatiquement : réglages dans l'Atelier
    notes_saved = Signal(int, str)          # id du motif, note enregistrée (bulle de la vignette)
    size_selected = Signal(int)             # id de la carte (taille) choisie (clic ou ↑/↓ dans « Tailles »)
    detail_ready = Signal(int, object)      # fiche d'un résultat d'exploration complétée (id synthétique, Result)
    image_ready = Signal(int, object)       # image chargée par la fiche d'exploration (id synthétique, QPixmap)

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self.result_of = None                   # id synthétique (< 0) -> Result d'exploration | None (câblé par la fenêtre)
        self.site_type_of = None                # source -> "free" | "paid" (câblé par la fenêtre ; défaut « free »)
        self._pid: int | None = None
        self._validated: dict[int, tuple[str, float | None, list[int]]] = {}   # tags validés pendant la session sur ce motif
        self._pulse: int | None = None
        self._vid: int | None = None            # variante choisie (None = chef de carte)
        self._sid: int | None = None            # taille choisie (carte de la famille ; None = carte sélectionnée)
        self._ids: list[int] = []
        self._dirty = False
        self._tokens = None
        self.colors: list[CouleurFil] = []
        self._thread_cache: dict[tuple[int, str], dict[int, float]] = {}     # (id, sha) -> mètres par bloc
        self._thread_key: tuple[int, str] | None = None
        self._preview_key: tuple[int, str] | None = None
        self._preview_token = 0
        self._many_counts: dict[int, int] = {}
        self._many_n = 0

        self.stack = PageStack()

        # --- aucune sélection
        none = QWidget()
        nl = QVBoxLayout(none)
        hint = _label(tr("Sélectionnez un motif pour voir ses propriétés."), "secondary")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nl.addSpacing(24)
        nl.addWidget(hint)
        nl.addStretch(1)

        # --- un motif
        one = QWidget()
        ol = QVBoxLayout(one)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(6)
        self.f_file, self.f_name, self.f_size = ElidedLabel(), _label("", "title"), _label()
        self.f_points, self.f_colors, self.f_format = _label(), _label(), _label()
        self.f_added = _label()
        self.f_jumps, self.f_trims, self.f_time = _label(), _label(), _label()
        self.f_warning = _label("", "warning")
        ol.addWidget(self.f_name)
        self.preview = PreviewLabel()               # aperçu juste sous le titre, avant les caractéristiques
        style.name(self.preview, tr("Aperçu du motif"))
        self.preview.turn_requested.connect(self._turn_preview)
        self.preview.preview_requested.connect(self._open_preview)
        ol.addWidget(self.preview)
        for w in (self.f_name, self.f_format, self.f_warning):       # jamais plus large que le panneau
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for cap, w in ((tr("Fichier"), self.f_file), (tr("Taille"), self.f_size), (tr("Points"), self.f_points),
                       (tr("Couleurs"), self.f_colors), (tr("Sauts"), self.f_jumps), (tr("Coupes"), self.f_trims),
                       (tr("Temps estimé"), self.f_time), (tr("Ajouté le"), self.f_added), (tr("Formats"), self.f_format)):
            ol.addLayout(self._row(cap, w))
        self.f_origin = _label()                    # dessin vectorisé automatiquement : source, licence, auteur
        self.f_origin.setTextFormat(Qt.TextFormat.RichText)
        self.f_origin.setOpenExternalLinks(True)
        self.origin_box = QWidget()
        origin_row = self._row(tr("Source"), self.f_origin)
        origin_row.setContentsMargins(0, 0, 0, 0)
        self.revector_btn = QPushButton(tr("Revectoriser dans l'Atelier"))
        self.revector_btn.setProperty("role", "link")
        self.revector_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self.revector_btn, tr("Régler la vectorisation de ce dessin dans l'Atelier"))
        self.revector_btn.clicked.connect(lambda: self._original and self.revectorize_requested.emit(self._original))
        self._original = ""
        origin_col = QVBoxLayout()
        origin_col.setContentsMargins(0, 0, 0, 0)
        origin_col.addLayout(origin_row)
        rv = QHBoxLayout()
        rv.addSpacing(68)
        rv.addWidget(self.revector_btn)
        rv.addStretch(1)
        origin_col.addLayout(rv)
        self.origin_box.setLayout(origin_col)
        self.origin_box.hide()
        ol.addWidget(self.origin_box)
        self.formats_btn = QPushButton(tr("Tout voir"))           # formats : replié sur le format par défaut
        self.formats_btn.setProperty("role", "link")
        self.formats_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self.formats_btn, tr("Afficher ou replier la liste complète des formats"))
        self.formats_btn.clicked.connect(self._toggle_formats)
        self._fmt_text = ("", "")                              # (replié, complet)
        self._formats_full = False                             # liste complète des formats affichée ?
        fr = QHBoxLayout()
        fr.addSpacing(68)
        fr.addWidget(self.formats_btn)
        fr.addStretch(1)
        ol.addLayout(fr)
        ol.addWidget(self.f_warning)
        self.send_split = SizeSendButton(tr("Envoyer vers la machine"))   # « Envoyer · 6X10 ▾ » si plusieurs tailles
        self.send_btn = self.send_split.main
        self.send_btn.clicked.connect(self.send_requested)
        self.send_split.size_send_requested.connect(self._send_size)
        ol.addWidget(self.send_split)
        self.atelier_btn = QPushButton(tr("Ouvrir dans l'Atelier"))
        style.name(self.atelier_btn, tr("Ouvrir ce motif dans l'Atelier"))
        self.atelier_btn.clicked.connect(self.open_atelier_requested)
        ol.addWidget(self.atelier_btn)
        self.send_note = _label("", "secondary")
        ol.addWidget(self.send_note)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.finder_btn = QPushButton(tr("Voir la source"))
        style.name(self.finder_btn, tr("Voir la source dans le Finder"))
        self.finder_btn.clicked.connect(self.reveal_in_finder)
        self.fav_btn = QPushButton(tr("Ajouter aux favoris"))
        style.name(self.fav_btn, tr("Basculer le favori"))
        self.fav_btn.clicked.connect(self._toggle_fav)
        row.addWidget(self.finder_btn, 1)
        row.addWidget(self.fav_btn, 1)
        ol.addLayout(row)
        self.playback_btn = QPushButton(tr("Lecture point par point"))
        style.name(self.playback_btn, tr("Rejouer la broderie point par point"))
        self.playback_btn.clicked.connect(self._open_playback)
        ol.addWidget(self.playback_btn)
        self.pdf_btn = QPushButton(tr("Afficher document PDF"))
        style.name(self.pdf_btn, tr("Ouvrir le document PDF du dossier du motif"))
        self.pdf_btn.clicked.connect(lambda: open_document(self._pdfs[0]) if self._pdfs else None)
        self.pdf_btn.hide()
        self.pdf_arrow = QPushButton("▾")            # bouton partagé : plusieurs PDF (notice, fiche atelier…)
        self.pdf_arrow.setProperty("split", "arrow")
        self.pdf_arrow.setFixedWidth(30)
        self.pdf_arrow.setAutoDefault(False)
        style.name(self.pdf_arrow, tr("Choisir le PDF à ouvrir"))
        self.pdf_arrow.clicked.connect(self._pdf_menu)
        self.pdf_arrow.hide()
        self._pdfs: list[str] = []
        self._sheet: str | None = None
        pdf_row = QHBoxLayout()
        pdf_row.setSpacing(0)
        pdf_row.addWidget(self.pdf_btn, 1)
        pdf_row.addWidget(self.pdf_arrow)
        ol.addLayout(pdf_row)
        ol.addWidget(self._section(tr("Tags")))
        self.chips_one = self._chips_box()
        ol.addWidget(self.chips_one[0])
        self.confirm_all_btn = QPushButton(tr("Tout confirmer"))
        self.confirm_all_btn.setToolTip(tr("Garder tous les tags ajoutés automatiquement à ce motif"))
        style.name(self.confirm_all_btn, tr("Confirmer tous les tags automatiques"))
        self.confirm_all_btn.clicked.connect(self.confirm_all_auto)
        self.confirm_all_btn.hide()
        car = QHBoxLayout()
        car.addWidget(self.confirm_all_btn)
        car.addStretch(1)
        ol.addLayout(car)
        self.skip_btn = QPushButton(tr("Passer"))
        self.skip_btn.setToolTip(tr("Laisser ce motif tel quel et passer au suivant"))
        style.name(self.skip_btn, tr("Passer au motif suivant"))
        self.skip_btn.clicked.connect(lambda: self._ids and self.skip_requested.emit(self._ids[0]))
        self.skip_btn.hide()
        sk = QHBoxLayout()
        sk.addWidget(self.skip_btn)
        sk.addStretch(1)
        ol.addLayout(sk)
        self.add_row_one = self._add_row()
        ol.addLayout(self.add_row_one[0])
        self.sizes_title = self._section(tr("Tailles"))
        self.sizes_list = SizesList()
        self.sizes_list.size_selected.connect(self._on_size_selected)
        ol.addWidget(self.sizes_title)
        ol.addWidget(self.sizes_list)
        self.sizes_title.setVisible(False)
        self.sizes_list.setVisible(False)
        self.variants_title = self._section(tr("Variantes"))
        ol.addWidget(self.variants_title)
        self.variants = VariantsList()
        self.variants.reveal_requested.connect(reveal)
        self.variants.variant_selected.connect(self._on_variant_selected)
        ol.addWidget(self.variants)
        self.inf = InfSection()                     # « Fils (.INF) » : suit la variante choisie, sinon le chef
        ol.addWidget(self.inf)
        ol.addWidget(self._section(tr("Notes")))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText(tr("Notes sur ce motif…"))
        self.notes.setMinimumHeight(80)
        self.notes.setMaximumHeight(140)
        style.name(self.notes, tr("Notes du motif"))
        self.notes.textChanged.connect(self._notes_edited)
        ol.addWidget(self.notes)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(NOTES_DEBOUNCE_MS)
        self.timer.timeout.connect(self.flush)
        ol.addWidget(self._section(tr("Couleurs")))
        self.approx = _label(tr("Couleurs approximatives : le fichier ne fournit pas de palette fiable. "
                             "Double-cliquez une couleur pour la corriger."), "secondary")
        ol.addWidget(self.approx)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Couleur"), tr("Nuancier"), tr("Fil ≈")])
        self.table.horizontalHeaderItem(2).setToolTip(thread_tip())
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, hh.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, hh.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, hh.ResizeMode.ResizeToContents)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        style.name(self.table, tr("Couleurs du motif"), tr("Double-clic pour corriger une couleur"))
        self.table.cellDoubleClicked.connect(self._edit_color)
        ol.addWidget(self.table)
        self.reset_btn = QPushButton(tr("Réinitialiser les couleurs"))
        style.name(self.reset_btn, tr("Réinitialiser les couleurs corrigées"))
        self.reset_btn.clicked.connect(self.reset_colors)
        ol.addWidget(self.reset_btn)
        ol.addStretch(1)

        # --- sélection multiple
        many = QWidget()
        ml = QVBoxLayout(many)
        ml.setContentsMargins(0, 0, 0, 0)
        self.m_title = _label("", "section")
        ml.addWidget(self.m_title)
        self.m_fav = QPushButton(tr("Ajouter aux favoris"))
        style.name(self.m_fav, tr("Basculer le favori pour la sélection"))
        self.m_fav.clicked.connect(self._toggle_fav_many)
        ml.addWidget(self.m_fav)
        self.m_send = QPushButton(tr("Envoyer la sélection vers ma machine"))
        self.m_send.setProperty("role", "primary")
        style.name(self.m_send, tr("Envoyer la sélection vers ma machine"))
        self.m_send.clicked.connect(self.send_requested)
        ml.addWidget(self.m_send)
        ml.addWidget(self._section(tr("Tags de la sélection")))
        self.chips_many = self._chips_box()
        ml.addWidget(self.chips_many[0])
        self.m_hint = _label(tr("Un tag partiel n'est porté que par une partie des motifs."), "secondary")
        ml.addWidget(self.m_hint)
        self.sugg_title = self._section(tr("Suggestions"))
        self.sugg_box = self._chips_box()
        ml.addWidget(self.sugg_title)
        ml.addWidget(self.sugg_box[0])
        self.sugg_title.hide()
        self.sugg_box[0].hide()
        self.add_row_many = self._add_row(tr("Ajouter à tous"))
        ml.addLayout(self.add_row_many[0])
        ml.addStretch(1)

        self.spool_sheet = SpoolSheet(ctx)            # vue « Couleurs » : fiche d'une bobine du stock
        self.explore_sheet = ExploreSheet(ctx)        # fiche d'un résultat d'exploration (id synthétique négatif)
        self.explore_sheet.detail_ready.connect(self.detail_ready)
        self.explore_sheet.image_ready.connect(self.image_ready)
        for w in (none, one, many, self.spool_sheet, self.explore_sheet):
            self.stack.addWidget(w)
        inner = QWidget()
        il = QVBoxLayout(inner)
        il.setContentsMargins(14, 10, 12, 12)
        il.addWidget(self.stack)
        il.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(inner)
        self.body = self.scroll
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.body, 1)
        state.selection_changed.connect(self.show_selection)
        state.tags_changed.connect(self._tags_changed)
        sig = getattr(ctx, "orientation_changed", None)
        if sig is not None:
            sig.connect(lambda _ids: self._reload_preview())
        sig = getattr(ctx, "assignments_changed", None)
        if sig is not None:
            sig.connect(self._assignments_changed)
        self._manual: list[int] = []                 # tags manuels de la dernière liste de chips
        for row in (self.add_row_one, self.add_row_many):
            row[1].chosen.connect(lambda n, f, e=row[1]: self.add_tag_text(n, e, f))
            row[1].remove_last.connect(self.remove_last_manual)
        self.show_selection([])

    # --- briques ---------------------------------------------------------------------------------
    @staticmethod
    def _section(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setProperty("role", "caption")
        lab.setProperty("block", "true")                 # filet `border` au-dessus (QSS) : sépare les blocs
        lab.setContentsMargins(0, 8, 0, 4)
        return lab

    @staticmethod
    def _row(cap: str, w: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        c = QLabel(cap)
        c.setProperty("role", "secondary")
        c.setMinimumWidth(64)
        c.setAlignment(Qt.AlignmentFlag.AlignTop)
        row.addWidget(c)
        row.addWidget(w, 1)
        return row

    def _chips_box(self):
        host = QWidget()
        flow = FlowLayout(host)
        return host, flow

    def _add_row(self, label: str | None = None):
        label = label or tr("Ajouter")
        row = QHBoxLayout()
        edit = TagInput()
        edit.setPlaceholderText(tr("Ajouter un tag…"))
        edit.setMinimumWidth(80)
        style.name(edit, tr("Nouveau tag à ajouter"))
        btn = QPushButton(label)
        style.name(btn, label)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        btn.clicked.connect(lambda: self.add_tag_text(edit.text(), edit))
        return row, edit, btn

    def set_tokens(self, t) -> None:
        self._tokens = t
        self.atelier_btn.setIcon(icons.icon("edit", t, 18))
        self.preview.set_tokens(t)
        self.variants.set_tokens(t)
        self.inf.set_tokens(t)
        self.spool_sheet.set_tokens(t)
        self.explore_sheet.set_tokens(t)

    def set_send_state(self, reason: str | None, convert: bool = False) -> None:
        """Bouton d'envoi actif, ou raison lisible du blocage ; `convert` : « Convertir puis envoyer »."""
        self.send_btn.setEnabled(reason is None)
        self.send_split.set_state(reason, convert)
        self.m_send.setEnabled(reason is None)
        self.send_btn.setToolTip((tr("Convertir au format de la machine puis envoyer ce motif (⌘↩)") if convert else
                                  tr("Envoyer ce motif vers la machine (⌘↩)")) if reason is None else reason)
        self.send_note.setText("" if reason is None else tr("Envoi indisponible : {reason}.", reason=reason))
        self.send_note.setVisible(reason is not None and bool(self._ids))

    # --- sélection ---------------------------------------------------------------------------------
    def show_selection(self, ids: list[int]) -> None:
        self.flush()
        self._ids = list(ids)
        new_pid = ids[0] if len(ids) == 1 else None
        if new_pid != self._pid:
            self._validated = {}
            self._vid = None
            self._sid = None
            self.variants.select(None)
        self._pid = new_pid
        r = self.result_of(ids[0]) if new_pid is not None and new_pid < 0 and self.result_of else None
        if r is not None:
            self.stack.setCurrentIndex(PAGE_EXPLORE)
            self.explore_sheet.show_result(ids[0], r, (self.site_type_of(r.source) if self.site_type_of else "free") or "free")
        elif not ids:
            self.stack.setCurrentIndex(PAGE_NONE)
        elif len(ids) == 1:
            self.stack.setCurrentIndex(PAGE_ONE)
            self._load_one()
        else:
            self.stack.setCurrentIndex(PAGE_MANY)
            self._load_many()
        self._refresh_completers()

    def show_spool(self, spool_id: str | None) -> None:
        """Fiche d'une bobine (None : état vide ou invite) ; `show_selection` rend la main aux motifs."""
        self.flush()
        self.spool_sheet.show_spool(spool_id)
        self.stack.setCurrentIndex(PAGE_SPOOL)

    @property
    def _cid(self) -> int | None:
        """Carte dont la fiche est affichée : la taille choisie, sinon le motif sélectionné."""
        return self._sid if self._sid is not None else self._pid

    def _open_preview(self) -> None:
        m = self.current_motif()
        if m is not None:
            self.preview_requested.emit(m.id)

    def _open_playback(self) -> None:
        m = self.shown_motif()
        if m is not None:
            self.playback_requested.emit(m.id)

    def _turn_preview(self, step: int) -> None:
        """Quart de tour de l'aperçu, mémorisé pour toutes les tailles (comme dans la fenêtre d'aperçu)."""
        m = self.current_motif()
        if m is None or m.preview_image is not None:          # photo compagnon : jamais tournée
            return
        orient = OrientationService(self._ctx)
        card = m.lead_id or m.id
        cur = orient.get(card)
        orient.save(orient.card_ids(card), ((cur.quarter_turns if cur else 0) + step) % 4, "manual")

    def current_motif(self) -> Motif | None:
        """Carte affichée (la taille choisie dans « Tailles », sinon le motif sélectionné)."""
        return self._state.motifs.get(self._cid) if self._cid is not None else None

    @property
    def selected_card_id(self) -> int | None:
        """Carte affichée (sélection d'UN motif) ; None si aucune ou sélection multiple."""
        return self._pid

    @property
    def selected_size_id(self) -> int | None:
        """Id de la carte (taille) choisie dans « Tailles » ; None tant que la liste n'a pas servi."""
        return self._sid

    @property
    def selected_variant_id(self) -> int | None:
        """Id de la variante choisie dans la liste, None tant que seul le chef de carte est affiché."""
        return self._vid

    def shown_motif(self) -> Motif | None:
        """Motif dont la fiche est affichée : la variante choisie, sinon le chef de carte."""
        if self._vid is not None:
            v = self._state.motifs.get(self._vid)
            if v is not None:
                return v
        return self.current_motif()

    def _on_size_selected(self, cid: int) -> None:
        """Une autre taille de la famille : la fiche, les variantes, les fils et l'envoi suivent."""
        if cid == self._cid:
            return
        self.flush()                              # notes de la taille quittée (elles lui sont propres)
        self._sid = cid
        self._vid = None
        self.variants.select(None)
        self._load_one()
        self.size_selected.emit(cid)

    def _send_size(self, cid: int) -> None:
        """Menu ▾ du bouton Envoyer : la taille choisie devient la taille affichée, puis envoi comme le clic principal."""
        self._on_size_selected(cid)
        self.send_requested.emit()

    def _on_variant_selected(self, vid: int) -> None:
        self._vid = vid
        v = self.shown_motif()
        if v is not None:
            self._show_variant(v)
        row = next((r for r in self.variants.rows if r.motif.id == vid), None)
        if row is not None and not row.toggle.isChecked():
            row.toggle.setChecked(True)
        self.variant_selected.emit(vid)

    def _set_stats(self, m: Motif) -> None:
        """Sauts, coupes, temps estimé ; « — » tant que le motif n'a pas été ré-analysé."""
        self.f_jumps.setText(_points(m.jump_count))
        self.f_trims.setText(_points(m.trim_count))
        ok = None not in (m.stitch_count, m.trim_count, m.color_changes)
        self.f_time.setText("≈ " + format_duration(estimate_seconds(m.stitch_count, m.trim_count, m.color_changes))
                            if ok else "—")

    def _show_variant(self, v: Motif) -> None:
        """Fiche (fichier, dimensions, points, couleurs, nuancier) de la variante choisie."""
        existing = [p for p in v.paths if not p.missing]
        full = existing[0].abs_path if existing else (v.paths[0].abs_path if v.paths else "")
        self.current_path = full
        self.f_file.set_full_text(os.path.basename(full), full)
        self.finder_btn.setEnabled(bool(full) and os.path.exists(full))
        self.playback_btn.setEnabled(self.finder_btn.isEnabled())
        self.atelier_btn.setEnabled(self.finder_btn.isEnabled())
        self._sync_pdf(full, v.id)
        self.f_size.setText(dims_text(v) or "—")
        self.f_points.setText(_points(v.stitch_count))
        self._set_stats(v)
        self.f_colors.setText(str(v.color_count) if v.color_count is not None else "—")
        self._load_colors(v)
        self._refresh_inf(v)

    def _load_one(self) -> None:
        m = self.current_motif()
        if m is None:
            self.stack.setCurrentIndex(PAGE_NONE)
            return
        existing = [p for p in m.paths if not p.missing]
        full = existing[0].abs_path if existing else (m.paths[0].abs_path if m.paths else "")
        extra = (trn(len(existing) - 1, "  (+{n} autre emplacement)", "  (+{n} autres emplacements)")
                 if len(existing) > 1 else "")
        self.current_path = full
        self.f_file.set_full_text(os.path.basename(full) + extra, full)
        self.finder_btn.setEnabled(bool(full) and os.path.exists(full))
        self.playback_btn.setEnabled(self.finder_btn.isEnabled())
        self.atelier_btn.setEnabled(self.finder_btn.isEnabled())
        self._sync_pdf(full, m.id)
        self.f_name.setText(m.title)
        self.f_added.setText(added_text(m))
        origin = OriginRepo(self._ctx.db).get(m.sha256)
        self.f_origin.setText(origin_html(origin) if origin else "")
        self.origin_box.setVisible(origin is not None)
        self._original = origin.original_path if origin and os.path.isfile(origin.original_path) else ""
        self.revector_btn.setVisible(bool(self._original))
        self.f_size.setText(dims_text(m) or "—")
        self.f_points.setText(_points(m.stitch_count))
        self._set_stats(m)
        self.f_colors.setText(str(m.color_count) if m.color_count is not None else "—")
        variants = self._state.motifs.variants(m.id)
        self._load_sizes(m)
        mf = machine_format(self._ctx.settings)
        fmts = sorted(ordered_formats(m), key=lambda f: f != mf)
        no_exp = "" if m.has_exp else f" · {no_exp_text()}"
        self._fmt_text = ((fmts[0].upper() if fmts else "") + no_exp,
                          ", ".join(f.upper() + (tr(" (machine)") if f == mf != "exp" else "") for f in fmts) + no_exp)
        self._set_formats(False, len(fmts) > 1)
        self.variants_title.setText(tr("Variantes ({n})", n=len(variants)))
        self.variants.show_variants(variants, {v.id: self._state.motifs.colors(v.id) for v in variants})
        if self._vid is not None and self._vid not in {v.id for v in variants}:
            self._vid = None
            self.variants.select(None)
        warn = tr(m.parse_error or m.parse_warning or "")
        if m.showable and not m.previewable:
            warn = ""                          # la carte s'affiche grâce à une variante ou une image
        elif not m.previewable and not m.parse_error:
            warn = tr("Aperçu indisponible pour ce format.")
        self.f_warning.setText(tr("Avertissement : {text}", text=warn) if warn else "")
        self.f_warning.setVisible(bool(warn))
        self.fav_btn.setText(tr("Retirer le favori") if m.favorite else tr("Favori"))
        self.notes.blockSignals(True)
        self.notes.setPlainText(m.notes)
        self.notes.blockSignals(False)
        self._dirty = False
        self._loaded_notes = m.notes
        autos = {a.tag.id: a for a in self._state.tags.auto_tags_unit(m.id)}
        self._fill_chips(self.chips_one, [(t, len(self._ids)) for t in m.tags], 1, autos)
        self.confirm_all_btn.setVisible(bool(autos))
        self.skip_btn.setVisible(bool(autos))
        self._load_colors(m)
        self._refresh_inf(m, variants)
        self._load_preview(m)
        if self._vid is not None and self._vid != m.id:      # la variante choisie reste affichée après rechargement
            self._show_variant(self.shown_motif())

    def _set_formats(self, full: bool, multi: bool) -> None:
        self._formats_full = full
        self.f_format.setText(self._fmt_text[full])
        self.formats_btn.setText(tr("Replier") if full else tr("Tout voir"))
        self.formats_btn.setVisible(multi)

    def _toggle_formats(self) -> None:
        self._set_formats(not self._formats_full, True)

    def _load_sizes(self, m: Motif) -> None:
        """Section « Tailles (n) » et bouton d'envoi scindé : visibles seulement si la famille a plusieurs tailles."""
        try:
            sizes = FamilyRepo(self._ctx.db).sizes_of(self._state.motifs.unit_of(self._pid))
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            sizes = []
        if len(sizes) > 1 and self._sid is not None and self._sid not in {s.card_id for s in sizes}:
            self._sid = None
        multi = len(sizes) > 1
        self.sizes_title.setVisible(multi)
        self.sizes_list.setVisible(multi)
        self.sizes_title.setText(tr("Tailles ({n})", n=len(sizes)))
        self.sizes_list.show_sizes(sizes if multi else [], m.id)
        self.send_split.set_sizes(sizes if multi else [], m.id)

    def _refresh_inf(self, m: Motif, variants: list[Motif] | None = None) -> None:
        """« Fils (.INF) » de la variante choisie ; sans choix, du chef (à défaut, de la première variante qui en a un)."""
        note = ""
        try:
            repo = InfRepo(self._ctx.db)
            info = repo.inf_info(m.id)
            if info is None and self._vid is None:
                for v in sorted(variants if variants is not None else self._state.motifs.variants(m.id),
                                key=lambda x: (x.format != "exp", x.id)):
                    if v.id != m.id and (info := repo.inf_info(v.id)) is not None:
                        note = tr("variante {fmt}", fmt=v.format.upper())
                        break
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            info = None
        self.inf.show_info(info, tr("Pas de fichier .INF — couleurs issues {origin}", origin=self._origin_text()), note)

    def _origin_text(self) -> str:
        origins = {c.origin for c in self.colors}
        if not origins or origins == {"default"}:
            return tr("de la palette par défaut")
        if origins == {"manual"}:
            return tr("de vos corrections")
        origin = next(o for o in sorted(origins, key=palettes.origin_rank) if o not in ("default",))
        return tr("de la palette par défaut") if origin == "default" else tr("du fichier {origin}", origin=origin.upper())

    def _load_colors(self, m: Motif) -> None:
        self.colors = self._state.motifs.colors(m.id)
        self.table.setRowCount(len(self.colors))
        for r, c in enumerate(self.colors):
            it = QTableWidgetItem(dot(c.rgb), f"{tr(c.name) if c.name else c.hex}" + (tr(" (corrigée)") if c.manual else ""))
            it.setToolTip(tr("{hex} — double-clic pour corriger", hex=c.hex))
            self.table.setItem(r, 0, it)
            self.table.setItem(r, 1, QTableWidgetItem(nuancier_text(c)))
            self.table.setItem(r, 2, QTableWidgetItem("…"))             # rempli hors thread UI (`_request_thread`)
        approx = bool(self.colors) and not any(c.reliable for c in self.colors)
        self.approx.setVisible(approx)
        self.reset_btn.setVisible(any(c.manual for c in self.colors))
        self.table.resizeRowsToContents()
        h = self.table.horizontalHeader().height() + sum(self.table.rowHeight(i) for i in range(len(self.colors))) + 4
        self.table.setFixedHeight(h)                  # hauteur ajustée au contenu : pas de défilement interne
        self.table.setVisible(bool(self.colors))
        self._request_thread(m)

    def _request_thread(self, m: Motif) -> None:
        """Colonne « Fil ≈ » : valeurs en cache (id, sha) ou calcul en tâche de fond ; résultat périmé ignoré."""
        key = (m.id, m.sha256)
        self._thread_key = key
        if key in self._thread_cache:
            self._fill_thread(key, self._thread_cache[key])
            return
        path = next((p.abs_path for p in m.paths if not p.missing and os.path.isfile(p.abs_path)), "")
        runner = getattr(self._ctx, "runner", None)
        if not path or runner is None:
            self._fill_thread(key, {})
            return
        runner.submit(lambda _c, p=path: thread_lengths(p), key="props-thread",
                      on_result=lambda res, k=key: self._thread_done(k, res),
                      on_error=lambda _e, k=key: self._thread_done(k, {}, cache=False))

    def _thread_done(self, key: tuple[int, str], lengths: dict[int, float], cache: bool = True) -> None:
        if key != self._thread_key:
            return                                    # la sélection a changé pendant le calcul
        if cache and lengths:
            if len(self._thread_cache) >= 64:
                self._thread_cache.pop(next(iter(self._thread_cache)))
            self._thread_cache[key] = lengths
        self._fill_thread(key, lengths)

    def _assignments_changed(self, ids) -> None:
        """Bobines attribuées ailleurs (cascade de l'aperçu) : relit la feuille de fil du motif affiché."""
        key = self._thread_key
        lengths = self._thread_cache.get(key) if key is not None else None
        if lengths and key[0] in ids:
            self._fill_thread(key, lengths)

    def _fill_thread(self, key: tuple[int, str], lengths: dict[int, float]) -> None:
        """Ligne ↔ bloc : `CouleurFil.idx` = `ColorPart.index`. Bobine associée : stock en infobulle, ⚠ si insuffisant."""
        store = spools.get_store()
        try:
            assigned = SpoolMapRepo(self._ctx.db).get_assignments(key[0], store)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            assigned = {}
        by_idx = {c.idx: store.get(assigned[c.idx]) for c in self.colors if c.idx in assigned}
        by_idx = {i: sp for i, sp in by_idx.items() if sp is not None}
        usage = {u.index: u for u in usage_rows(lengths, by_idx, [c.idx for c in self.colors if c.idx in lengths])}
        for r, c in enumerate(self.colors):
            it = self.table.item(r, 2)
            if it is None:
                continue
            need = lengths.get(c.idx)
            if need is None:
                it.setText("—")
                continue
            text, tip = thread_text(need), thread_tip()
            sp, u = by_idx.get(c.idx), usage[c.idx]
            if sp is not None:
                rem = sp.remaining_m
                if rem is None:
                    tip += tr("\nBobine {label} : stock inconnu", label=sp.label)
                else:
                    stock = f"{rem:.0f}" if rem >= 10 else f"{rem:.1f}".replace(".", "," if i18n.language() == "fr" else ".")
                    tip += tr("\nBobine {label} : stock {m} m", label=sp.label, m=stock)
                tip += f"\n{u.text}" + (tr(" (insuffisant)") if u.level == SHORT else tr(" (stock faible)") if u.level == LOW else "")
                if u.level in (LOW, SHORT):
                    text = "⚠ " + text
                    if self._tokens is not None:
                        it.setForeground(QBrush(tk.qcolor(self._tokens.danger if u.level == SHORT else self._tokens.warning)))
            it.setText(text)
            it.setToolTip(tip)

    def _load_preview(self, m: Motif, force: bool = False) -> None:
        """Aperçu sous le titre : placeholder de hauteur fixe, image préparée hors thread UI."""
        key = (m.id, m.sha256)
        if not force and key == self._preview_key:
            return                                    # déjà affiché (simple rechargement de la fiche)
        self._preview_key = key
        self._preview_token += 1
        token = self._preview_token
        self.preview.set_source(None)
        self.preview.setToolTip("")
        runner = getattr(self._ctx, "runner", None)
        self.preview.setVisible(m.showable and runner is not None)
        if not self.preview.isVisibleTo(self):
            return
        store = getattr(self._ctx, "thumb_store", None) or getattr(self, "_store", None)
        if store is None:                             # panneau sans ThumbLoader (tests, usage isolé)
            store = self._store = ThumbStore(max_bytes=self._ctx.cache_limit_bytes())
        db = self._ctx.db
        runner.submit(lambda _c: preview_job(db, store, m, PREVIEW_SRC), key="props-preview",
                      on_result=lambda img, t=token: self._preview_done(t, img),
                      on_error=lambda _e, t=token: self._preview_done(t, None))

    def _preview_done(self, token: int, img) -> None:
        if token != self._preview_token:
            return                                    # autre sélection entre-temps
        if img is None:
            self._preview_key = None
            self.preview.setVisible(False)
            return
        self.preview.set_source(QPixmap.fromImage(img))

    def _reload_preview(self) -> None:
        m = self.current_motif() if self.stack.currentIndex() == PAGE_ONE else None
        if m is not None:
            self._load_preview(m, force=True)

    def _load_many(self) -> None:
        motifs = [self._state.motifs.get(i) for i in self._ids]
        motifs = [m for m in motifs if m is not None]
        n = len(motifs)
        self.m_title.setText(trn(n, "{n} motif", "{n} motifs"))
        counts: dict[int, tuple[Tag, int]] = {}
        for m in motifs:
            for t in m.tags:
                counts[t.id] = (t, counts.get(t.id, (t, 0))[1] + 1)
        self._many_counts, self._many_n = {tid: c for tid, (_t, c) in counts.items()}, n
        self._fill_chips(self.chips_many, sorted(counts.values(), key=lambda x: x[0].name.casefold()), n)
        self.m_hint.setVisible(any(c < n for _t, c in counts.values()))
        all_fav = bool(motifs) and all(m.favorite for m in motifs)
        self.m_fav.setText(tr("Retirer les favoris") if all_fav else tr("Ajouter aux favoris"))

    # --- chips ----------------------------------------------------------------------------------------
    def _fill_chips(self, box, items: list[tuple[Tag, int]], total: int, autos: dict | None = None) -> None:
        host, flow = box
        self._manual = [t.id for t, _c in items if not (autos and t.id in autos)]
        pulse, self._pulse = self._pulse, None
        if autos is not None:                         # validations de la session : seulement les tags encore posés
            self._validated = {k: v for k, v in self._validated.items() if any(t.id == k for t, _c in items)}
        while flow.count():
            it = flow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for tag, count in items:
            partial = count < total
            if autos is not None and (tag.id in autos or tag.id in self._validated):
                a = autos.get(tag.id)             # proposé (pointillé, clic = valider) ou validé cette session
                chip = (ClassifyChip(tag, "proposed", tip=source_tip(a.source, a.confidence), removable=False)
                        if a else ClassifyChip(tag, "ok", removable=False, toggle=True))
                chip.clicked.connect(self.confirm_auto if a else self.unconfirm_auto)
                flow.addWidget(chip)
                if not a and tag.id == pulse:     # le ✓ apparaît en fondu
                    QTimer.singleShot(0, lambda c=chip: anim.fade_in(c, anim.NORMAL))
                continue
            chip = QFrame()
            chip.setProperty("role", "chip")
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(8, 1, 2, 1)
            cl.setSpacing(2)
            shown = label(tag)
            text = f"{shown} ({count}/{total})" if partial else shown
            lab = QLabel(text)
            cl.addWidget(lab)
            if tag.color:
                sw = QLabel()
                sw.setPixmap(dot(int(tag.color[1:], 16), 10).pixmap(10, 10))
                cl.insertWidget(0, sw)
            if partial and total > 1:                     # « + » : compléter les motifs qui ne l'ont pas
                plus = QToolButton()
                plus.setText("+")
                plus.setProperty("role", "chipok")
                plus.setMinimumSize(24, 24)
                style.name(plus, tr("Ajouter le tag {name} à tous les motifs sélectionnés", name=shown))
                plus.setToolTip(tr("Ajouter à tous les motifs sélectionnés"))
                plus.clicked.connect(lambda _c=False, tid=tag.id: self.complete_tag(tid))
                cl.addWidget(plus)
            x = QToolButton()
            x.setText("×")
            x.setProperty("role", "chipx")
            x.setMinimumSize(24, 24)
            style.name(x, tr("Retirer le tag {name}", name=shown))
            x.setToolTip(tr("Retirer ce tag de toute la sélection") if total > 1 else tr("Retirer ce tag"))
            x.clicked.connect(lambda _c=False, tid=tag.id: self.remove_tag(tid))
            cl.addWidget(x)
            style.name(chip, tr("Tag {text}", text=text))
            flow.addWidget(chip)
        host.updateGeometry()

    def _refresh_completers(self) -> None:
        from core import autotags
        from core.repos.tag_families import TagFamilyRepo
        from core.repos.terms import TAG_TERMS
        fams = {f.id: label(f) for f in TagFamilyRepo(self._ctx.db).list()}
        tags, dico = self._state.tags.list(), autotags.dictionary()
        terms = TAG_TERMS.all_terms(self._ctx.db.connection())
        for row in (self.add_row_one, self.add_row_many):
            row[1].set_data(tags, dico, fams, self._manual, terms)
        self._fill_suggestions(tags)

    def _fill_suggestions(self, tags: list[Tag]) -> None:
        """Multi-sélection : tags auto de la sélection qui manquent à certains motifs, puis tags les plus
        fréquents de la bibliothèque absents d'au moins un motif ; 8 au plus, rangée masquée si vide."""
        host, flow = self.sugg_box
        while flow.count():
            it = flow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        names, n = {t.id: t for t in tags}, self._many_n
        picked: list[Tag] = []
        if len(self._ids) > 1 and n:
            try:
                auto = self._state.tags.auto_counts(self._ids)
            except Exception:  # noqa: BLE001 - base fermée : sans gravité
                auto = {}
            have = self._many_counts
            for tid, _c in sorted(auto.items(), key=lambda kv: (-kv[1], fold_text(label(names[kv[0]])) if kv[0] in names else "")):
                if tid in names and have.get(tid, 0) < n:
                    picked.append(names[tid])
            for t in sorted(tags, key=lambda t: (-t.count, fold_text(label(t)))):
                if t.count > 0 and have.get(t.id, 0) < n and t not in picked:
                    picked.append(t)
        for t in picked[:MAX_SUGGESTIONS]:
            b = QToolButton()
            b.setText(label(t))
            b.setProperty("role", "suggest")
            b.setToolTip(tr("Ajouter à tous les motifs sélectionnés"))
            style.name(b, tr("Suggestion : ajouter le tag {name} à tous les motifs sélectionnés", name=label(t)))
            b.clicked.connect(lambda _c=False, name=t.name: self.add_tag_text(name, None, None))
            flow.addWidget(b)
        self.sugg_title.setVisible(bool(picked))
        host.setVisible(bool(picked))
        host.updateGeometry()

    def complete_tag(self, tag_id: int) -> None:
        """Pose le tag sur tous les motifs sélectionnés (ceux qui l'ont déjà : inchangés)."""
        if self._ids:
            push_tag(self._ctx.undo, self._state.tags, tag_id, self._ids, self._state.notify_tags, True)

    def _tags_changed(self) -> None:
        self.show_selection(self._state.selection)

    # --- actions ----------------------------------------------------------------------------------------
    def add_tag_text(self, text: str, edit: QLineEdit | None = None, family: str | None = None) -> bool:
        text = text.strip()
        if not text or not self._ids:
            return False
        repo = self._state.tags
        try:
            tag = repo.ensure(text, family_id=self._family_id(family or "Personnalisés"))
            push_tag(self._ctx.undo, repo, tag.id, self._ids, self._state.notify_tags, True)
        except TagError as exc:
            dialogs.notify(self, tr("Tag"), str(exc))
            return False
        if edit is not None:
            edit.clear()
        return True

    def _family_id(self, name: str) -> int:
        """Famille par nom, créée à la demande."""
        from core.repos.tag_families import TagFamilyRepo
        return TagFamilyRepo(self._ctx.db).ensure(name).id

    def remove_last_manual(self) -> None:
        if self._manual:
            self.remove_tag(self._manual[-1])

    def confirm_auto(self, tag_id: int) -> None:
        """Un tag automatique devient un tag posé à la main."""
        if self._ids:
            if len(self._ids) == 1:                   # mémorisé pour pouvoir dévalider pendant la session
                a = next((a for a in self._state.tags.auto_tags_unit(self._ids[0]) if a.tag.id == tag_id), None)
                if a:
                    self._validated[tag_id] = (a.source, a.confidence,
                                               self._state.tags.confirmable_ids(self._ids[0], tag_id))
                    self._pulse = tag_id
            for i in self._ids:
                self._state.tags.confirm(i, tag_id)
            self._state.notify_tags()

    def unconfirm_auto(self, tag_id: int) -> None:
        """Dévalide un tag validé pendant la session : il redevient proposé (source et confiance d'origine)."""
        prev = self._validated.pop(tag_id, None)
        if prev and self._ids:
            for i in self._ids:
                self._state.tags.unconfirm(i, tag_id, prev[0], prev[1], prev[2])
            self._state.notify_tags()

    def reject_auto(self, tag_id: int) -> None:
        """Retire un tag automatique : conservé comme rejeté, il ne sera jamais réappliqué."""
        self.remove_tag(tag_id)

    def confirm_all_auto(self) -> None:
        if self._ids:
            if len(self._ids) == 1:
                self._validated.update({a.tag.id: (a.source, a.confidence,
                                                   self._state.tags.confirmable_ids(self._ids[0], a.tag.id))
                                        for a in self._state.tags.auto_tags_unit(self._ids[0])})
            n = sum(self._state.tags.confirm_all(i) for i in self._ids)
            if n:
                self._state.notify_tags()

    def remove_tag(self, tag_id: int) -> None:
        if self._ids:
            push_tag(self._ctx.undo, self._state.tags, tag_id, self._ids, self._state.notify_tags, False)

    def _toggle_fav(self) -> None:
        m = self.current_motif()
        if m is not None:
            self._push_favorite([m.id], not m.favorite)
            self._load_one()

    def _toggle_fav_many(self) -> None:
        motifs = [m for m in (self._state.motifs.get(i) for i in self._ids) if m]
        all_fav = bool(motifs) and all(m.favorite for m in motifs)
        self._push_favorite(self._ids, not all_fav)
        self._load_many()

    def _push_favorite(self, ids: list[int], value: bool) -> None:
        def refresh() -> None:
            self._state.data_changed.emit()
            self._state.reload(keep=True)
        self._ctx.undo.push(FavoriteCmd(self._state.motifs, ids, value, refresh))

    def _sync_pdf(self, path: str, motif_id=None) -> None:
        """Bouton « Afficher document PDF » : PDF du dossier du fichier (même nom d'abord) puis dernière fiche
        atelier du motif. Un seul PDF : le bouton l'ouvre ; plusieurs : bouton partagé (clic = le premier,
        ▾ = choisir)."""
        from ui.workshop_sheet import sheet_for
        self._pdfs = pdfs_near(path)
        self._sheet = sheet_for(self._ctx.settings, motif_id) if motif_id is not None else None
        if self._sheet and not any(os.path.samefile(self._sheet, f) for f in self._pdfs if os.path.exists(f)):
            self._pdfs.append(self._sheet)
        multi = len(self._pdfs) > 1
        self.pdf_btn.setVisible(bool(self._pdfs))
        self.pdf_arrow.setVisible(multi)
        self.pdf_btn.setText(tr("Afficher document PDF") + (f" ({len(self._pdfs)})" if multi else ""))
        if self.pdf_btn.property("split") != ("main" if multi else None):
            self.pdf_btn.setProperty("split", "main" if multi else None)
            self.pdf_btn.style().unpolish(self.pdf_btn)
            self.pdf_btn.style().polish(self.pdf_btn)

    def pdf_menu_entries(self) -> list[tuple[str, str]]:
        """(libellé, chemin) du menu du bouton partagé ; la fiche atelier est nommée comme telle."""
        return [(tr("Fiche atelier : {name}", name=os.path.basename(f)) if f == self._sheet else os.path.basename(f), f)
                for f in self._pdfs]

    def _pdf_menu(self) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for text, f in self.pdf_menu_entries():
            menu.addAction(text, lambda f=f: open_document(f))
        menu.popup(self.pdf_arrow.mapToGlobal(QPoint(self.pdf_arrow.width() - menu.sizeHint().width(),
                                                     self.pdf_arrow.height())))

    def refresh_pdfs(self) -> None:
        """Après une fiche atelier : recalcule le bouton PDF de la fiche affichée."""
        if self._cid is not None and getattr(self, "current_path", None) is not None:
            self._sync_pdf(self.current_path, self._cid)

    def reveal_in_finder(self) -> None:
        reveal(getattr(self, "current_path", ""))

    # --- notes ------------------------------------------------------------------------------------------
    def _notes_edited(self) -> None:
        if self._cid is not None:
            self._dirty = True
            self.timer.start()

    def flush(self) -> None:
        """Enregistre immédiatement les notes en attente (changement de sélection, fermeture).

        Si la base a changé depuis le chargement (fusion de notes par un scan), les deux textes sont
        conservés : la note éditée puis, à la suite, celle de la base si elle n'y figure pas déjà.
        """
        self.timer.stop()
        if self._dirty and self._cid is not None:
            self._dirty = False
            text = self.notes.toPlainText().strip()
            cur = self._state.motifs.get(self._cid)
            db_notes = cur.notes if cur is not None else ""
            if db_notes != getattr(self, "_loaded_notes", "") and db_notes and db_notes not in text:
                text = (text + "\n" + db_notes).strip() if text else db_notes
            self._state.motifs.set_notes(self._cid, text)
            self._loaded_notes = text
            self.notes_saved.emit(self._cid, text)
            self._state.data_changed.emit()

    def refresh_notes(self) -> None:
        """Après un scan : recharge la note affichée si l'utilisateur n'est pas en train de l'éditer."""
        if self._cid is None or self._dirty:
            return
        m = self.current_motif()
        if m is not None and m.notes != self.notes.toPlainText().strip():
            self.notes.blockSignals(True)
            self.notes.setPlainText(m.notes)
            self.notes.blockSignals(False)
            self._loaded_notes = m.notes

    # --- couleurs ----------------------------------------------------------------------------------------
    def _edit_color(self, row: int, _col: int) -> None:
        if self._cid is None or not 0 <= row < len(self.colors):
            return
        c = self.colors[row]
        picked = dialogs.pick_color(self, c.hex)
        if picked is None:
            return
        self.set_color(row, int(picked[1:], 16))

    def set_color(self, row: int, rgb: int) -> None:
        c = self.colors[row]
        self._state.motifs.set_manual_color(self._vid or self._cid, c.idx, rgb)
        self._state.art_changed.emit()
        self._state.data_changed.emit()
        m = self.shown_motif()
        if m:
            self._load_colors(m)
        self._reload_preview()

    def reset_colors(self) -> None:
        if self._cid is not None:
            self._state.motifs.clear_manual_colors(self._vid or self._cid)
            self._state.art_changed.emit()
            self._state.data_changed.emit()
            m = self.shown_motif()
            if m:
                self._load_colors(m)
            self._reload_preview()
