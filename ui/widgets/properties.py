"""Onglet Propriétés : fiche d'un motif (avec ses variantes) ou édition groupée."""
from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QDesktopServices, QGuiApplication, QIcon, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
                               QMenu, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from core.textutil import plural
from core import palettes, spools
from core.color_parts import parts
from core.formats.reader import read_design
from core.preview.store import ThumbStore
from core.formats.registry import machine_format
from core.textutil import fold_text
from core.models import CouleurFil, Motif, Tag
from core.repos import InfRepo, TagError
from core.repos.families import FamilyRepo
from core.repos.spool_map import SpoolMapRepo
from ui import dialogs, style
from ui.state import CatalogueState
from ui.thumbs import companion_image, render_image
from ui.theme import tokens as tk
from ui.widgets.flow import FlowLayout
from ui.widgets.cards import NO_EXP, dims_text, ordered_formats
from ui.widgets.inf_section import InfSection
from ui.widgets.tag_chip import AutoChip
from ui.widgets.tag_editor import TagInput
from ui.widgets.spool_sheet import SpoolSheet
from ui.widgets.size_widgets import SizeSendButton, SizesList
from ui.widgets.variants_list import VariantsList

NOTES_DEBOUNCE_MS = 700
PAGE_NONE, PAGE_ONE, PAGE_MANY, PAGE_SPOOL = 0, 1, 2, 3
MAX_SUGGESTIONS = 8
PREVIEW_H = 200                 # hauteur fixe de l'aperçu (placeholder compris) : pas de saut de mise en page
PREVIEW_SRC = 480               # côté du rendu demandé (réduit ensuite à la largeur utile, nette en Retina)
THREAD_TIP = "Estimation : longueur cousue × 1,2 (fil de dessus)"


def thread_lengths(path: str) -> dict[int, float]:
    """{index de bloc: mètres de fil de dessus estimés}. Lecture + analyse du fichier : thread de travail.
    Les lignes du tableau « Couleurs » sont des `CouleurFil.idx` = `ColorPart.index` (même index de bloc) ;
    un bloc vide (sans point) n'est pas listé ici : sa ligne affiche « — »."""
    d = read_design(path)
    return {p.index: p.length_mm / 1000 * spools.THREAD_FACTOR for p in parts(d)} if d.ok else {}


def thread_text(metres: float) -> str:
    return "< 0,1 m" if metres < 0.1 else f"{metres:.1f}".replace(".", ",") + " m"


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

    def __init__(self) -> None:
        super().__init__()
        self._src: QPixmap | None = None
        self.setProperty("role", "preview")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(PREVIEW_H)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_source(self, pm: QPixmap | None) -> None:
        self._src = pm
        self._refit()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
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


def history_text(records) -> str:
    """« Envoyé le 03/12/2026 à 10:15 (simulation) » pour le dernier envoi réussi, sinon issues douteuses."""
    from datetime import datetime, timezone
    if not records:
        return ""

    def when(r):
        try:
            d = datetime.strptime(r.started_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone()
            return d.strftime("le %d/%m/%Y à %H:%M")
        except ValueError:
            return r.started_at
    lines = []
    for r in records:
        if r.status == "ok":
            lines.append(f"Envoyé {when(r)}" + (" (simulation)" if r.simulated else "") + f" sous {r.remote_name}")
        elif r.status == "unknown":
            lines.append(f"Envoi {when(r)} : résultat incertain" + (" (simulation)" if r.simulated else ""))
    return "\n".join(lines[:3])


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
        self.setAccessibleName(f"Fichier : {text}")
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
    variant_selected = Signal(int)          # id de la variante choisie (clic ou ↑/↓ dans « Variantes »)
    size_selected = Signal(int)             # id de la carte (taille) choisie (clic ou ↑/↓ dans « Tailles »)

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self._pid: int | None = None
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
        hint = _label("Sélectionnez un motif pour voir ses propriétés.", "secondary")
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
        self.f_warning = _label("", "warning")
        ol.addWidget(self.f_name)
        self.preview = PreviewLabel()               # aperçu juste sous le titre, avant les caractéristiques
        style.name(self.preview, "Aperçu du motif")
        ol.addWidget(self.preview)
        for w in (self.f_name, self.f_format, self.f_warning):       # jamais plus large que le panneau
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for cap, w in (("Fichier", self.f_file), ("Taille", self.f_size), ("Points", self.f_points),
                       ("Couleurs", self.f_colors), ("Formats", self.f_format)):
            ol.addLayout(self._row(cap, w))
        ol.addWidget(self.f_warning)
        self.send_split = SizeSendButton("Envoyer vers ma machine")   # « Envoyer · 6X10 ▾ » si plusieurs tailles
        self.send_btn = self.send_split.main
        self.send_btn.clicked.connect(self.send_requested)
        self.send_split.size_send_requested.connect(self._send_size)
        ol.addWidget(self.send_split)
        self.send_note = _label("", "secondary")
        ol.addWidget(self.send_note)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.finder_btn = QPushButton("Voir la source")
        style.name(self.finder_btn, "Voir la source dans le Finder")
        self.finder_btn.clicked.connect(self.reveal_in_finder)
        self.fav_btn = QPushButton("Ajouter aux favoris")
        style.name(self.fav_btn, "Basculer le favori")
        self.fav_btn.clicked.connect(self._toggle_fav)
        row.addWidget(self.finder_btn, 1)
        row.addWidget(self.fav_btn, 1)
        ol.addLayout(row)
        self.pdf_btn = QPushButton("Afficher document PDF")
        style.name(self.pdf_btn, "Ouvrir le document PDF du dossier du motif")
        self.pdf_btn.clicked.connect(lambda: open_document(self._pdfs[0]) if self._pdfs else None)
        self.pdf_btn.hide()
        self._pdfs: list[str] = []
        ol.addWidget(self.pdf_btn)
        self.sizes_title = self._section("Tailles")
        self.sizes_list = SizesList()
        self.sizes_list.size_selected.connect(self._on_size_selected)
        ol.addWidget(self.sizes_title)
        ol.addWidget(self.sizes_list)
        self.sizes_title.setVisible(False)
        self.sizes_list.setVisible(False)
        self.variants_title = self._section("Variantes")
        ol.addWidget(self.variants_title)
        self.variants = VariantsList()
        self.variants.reveal_requested.connect(reveal)
        self.variants.variant_selected.connect(self._on_variant_selected)
        ol.addWidget(self.variants)
        self.inf = InfSection()                     # « Fils (.INF) » : suit la variante choisie, sinon le chef
        ol.addWidget(self.inf)
        ol.addWidget(self._section("Notes"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("Notes sur ce motif…")
        self.notes.setMinimumHeight(80)
        self.notes.setMaximumHeight(140)
        style.name(self.notes, "Notes du motif")
        self.notes.textChanged.connect(self._notes_edited)
        ol.addWidget(self.notes)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(NOTES_DEBOUNCE_MS)
        self.timer.timeout.connect(self.flush)
        ol.addWidget(self._section("Tags"))
        self.chips_one = self._chips_box()
        ol.addWidget(self.chips_one[0])
        self.confirm_all_btn = QPushButton("Tout confirmer")
        self.confirm_all_btn.setToolTip("Garder tous les tags ajoutés automatiquement à ce motif")
        style.name(self.confirm_all_btn, "Confirmer tous les tags automatiques")
        self.confirm_all_btn.clicked.connect(self.confirm_all_auto)
        self.confirm_all_btn.hide()
        car = QHBoxLayout()
        car.addWidget(self.confirm_all_btn)
        car.addStretch(1)
        ol.addLayout(car)
        self.add_row_one = self._add_row()
        ol.addLayout(self.add_row_one[0])
        ol.addWidget(self._section("Couleurs"))
        self.approx = _label("Couleurs approximatives : le fichier ne fournit pas de palette fiable. "
                             "Double-cliquez une couleur pour la corriger.", "secondary")
        ol.addWidget(self.approx)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Couleur", "Nuancier", "Fil ≈"])
        self.table.horizontalHeaderItem(2).setToolTip(THREAD_TIP)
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
        style.name(self.table, "Couleurs du motif", "Double-clic pour corriger une couleur")
        self.table.cellDoubleClicked.connect(self._edit_color)
        ol.addWidget(self.table)
        self.reset_btn = QPushButton("Réinitialiser les couleurs")
        style.name(self.reset_btn, "Réinitialiser les couleurs corrigées")
        self.reset_btn.clicked.connect(self.reset_colors)
        ol.addWidget(self.reset_btn)
        self.history_label = _label("", "secondary")
        style.name(self.history_label, "Historique des envois de ce motif")
        ol.addWidget(self.history_label)
        ol.addStretch(1)

        # --- sélection multiple
        many = QWidget()
        ml = QVBoxLayout(many)
        ml.setContentsMargins(0, 0, 0, 0)
        self.m_title = _label("", "section")
        ml.addWidget(self.m_title)
        self.m_fav = QPushButton("Ajouter aux favoris")
        style.name(self.m_fav, "Basculer le favori pour la sélection")
        self.m_fav.clicked.connect(self._toggle_fav_many)
        ml.addWidget(self.m_fav)
        self.m_send = QPushButton("Envoyer la sélection vers ma machine")
        self.m_send.setProperty("role", "primary")
        style.name(self.m_send, "Envoyer la sélection vers ma machine")
        self.m_send.clicked.connect(self.send_requested)
        ml.addWidget(self.m_send)
        ml.addWidget(self._section("Tags de la sélection"))
        self.chips_many = self._chips_box()
        ml.addWidget(self.chips_many[0])
        self.m_hint = _label("Un tag partiel n'est porté que par une partie des motifs.", "secondary")
        ml.addWidget(self.m_hint)
        self.sugg_title = self._section("Suggestions")
        self.sugg_box = self._chips_box()
        ml.addWidget(self.sugg_title)
        ml.addWidget(self.sugg_box[0])
        self.sugg_title.hide()
        self.sugg_box[0].hide()
        self.add_row_many = self._add_row("Ajouter à tous")
        ml.addLayout(self.add_row_many[0])
        ml.addStretch(1)

        self.spool_sheet = SpoolSheet(ctx)            # vue « Couleurs » : fiche d'une bobine du stock
        for w in (none, one, many, self.spool_sheet):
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

    def _add_row(self, label: str = "Ajouter"):
        row = QHBoxLayout()
        edit = TagInput()
        edit.setPlaceholderText("Ajouter un tag…")
        edit.setMinimumWidth(80)
        style.name(edit, "Nouveau tag à ajouter")
        btn = QPushButton(label)
        style.name(btn, label)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        btn.clicked.connect(lambda: self.add_tag_text(edit.text(), edit))
        return row, edit, btn

    def set_tokens(self, t) -> None:
        self._tokens = t
        self.variants.set_tokens(t)
        self.inf.set_tokens(t)
        self.spool_sheet.set_tokens(t)

    def set_send_state(self, reason: str | None, convert: bool = False) -> None:
        """Bouton d'envoi actif, ou raison lisible du blocage ; `convert` : « Convertir puis envoyer »."""
        self.send_btn.setEnabled(reason is None)
        self.send_split.set_state(reason, convert)
        self.m_send.setEnabled(reason is None)
        self.send_btn.setToolTip(("Convertir en EXP puis envoyer ce motif (⌘↩)" if convert else
                                  "Envoyer ce motif vers la machine (⌘↩)") if reason is None else reason)
        self.send_note.setText("" if reason is None else f"Envoi indisponible : {reason}.")
        self.send_note.setVisible(reason is not None and bool(self._ids))

    # --- sélection ---------------------------------------------------------------------------------
    def show_selection(self, ids: list[int]) -> None:
        self.flush()
        self._ids = list(ids)
        new_pid = ids[0] if len(ids) == 1 else None
        if new_pid != self._pid:
            self._vid = None
            self._sid = None
            self.variants.select(None)
        self._pid = new_pid
        if not ids:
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

    def _show_variant(self, v: Motif) -> None:
        """Fiche (fichier, dimensions, points, couleurs, nuancier) de la variante choisie."""
        existing = [p for p in v.paths if not p.missing]
        full = existing[0].abs_path if existing else (v.paths[0].abs_path if v.paths else "")
        self.current_path = full
        self.f_file.set_full_text(os.path.basename(full), full)
        self.finder_btn.setEnabled(bool(full) and os.path.exists(full))
        self._sync_pdf(full)
        self.f_size.setText(dims_text(v) or "—")
        self.f_points.setText(f"{v.stitch_count:,}".replace(",", " ") if v.stitch_count is not None else "—")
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
        extra = f"  (+{plural(len(existing) - 1, 'autre emplacement', 'autres emplacements')})" if len(existing) > 1 else ""
        self.current_path = full
        self.f_file.set_full_text(os.path.basename(full) + extra, full)
        self.finder_btn.setEnabled(bool(full) and os.path.exists(full))
        self._sync_pdf(full)
        self.f_name.setText(m.title)
        self.f_size.setText(dims_text(m) or "—")
        self.f_points.setText(f"{m.stitch_count:,}".replace(",", " ") if m.stitch_count is not None else "—")
        self.f_colors.setText(str(m.color_count) if m.color_count is not None else "—")
        variants = self._state.motifs.variants(m.id)
        self._load_sizes(m)
        mf = machine_format(self._ctx.settings)
        fmts = sorted(ordered_formats(m), key=lambda f: f != mf)
        self.f_format.setText(", ".join(f.upper() + (" (machine)" if f == mf != "exp" else "") for f in fmts) +
                              ("" if m.has_exp else f" · {NO_EXP}"))
        self.variants_title.setText(f"Variantes ({len(variants)})")
        self.variants.show_variants(variants, {v.id: self._state.motifs.colors(v.id) for v in variants})
        if self._vid is not None and self._vid not in {v.id for v in variants}:
            self._vid = None
            self.variants.select(None)
        warn = m.parse_error or m.parse_warning or ""
        if m.showable and not m.previewable:
            warn = ""                          # la carte s'affiche grâce à une variante ou une image
        elif not m.previewable and not m.parse_error:
            warn = "Aperçu indisponible pour ce format."
        self.f_warning.setText("Avertissement : " + warn if warn else "")
        self.f_warning.setVisible(bool(warn))
        self.fav_btn.setText("Retirer le favori" if m.favorite else "Favori")
        self.notes.blockSignals(True)
        self.notes.setPlainText(m.notes)
        self.notes.blockSignals(False)
        self._dirty = False
        self._loaded_notes = m.notes
        autos = {a.tag.id: a for a in self._state.tags.auto_tags_unit(m.id)}
        self._fill_chips(self.chips_one, [(t, len(self._ids)) for t in m.tags], 1, autos)
        self.confirm_all_btn.setVisible(bool(autos))
        self._load_colors(m)
        self._refresh_inf(m, variants)
        self._load_preview(m)
        self.refresh_history()
        if self._vid is not None and self._vid != m.id:      # la variante choisie reste affichée après rechargement
            self._show_variant(self.shown_motif())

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
        self.sizes_title.setText(f"Tailles ({len(sizes)})")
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
                        note = f"variante {v.format.upper()}"
                        break
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            info = None
        self.inf.show_info(info, "Pas de fichier .INF — couleurs issues " + self._origin_text(), note)

    def _origin_text(self) -> str:
        origins = {c.origin for c in self.colors}
        if not origins or origins == {"default"}:
            return "de la palette par défaut"
        if origins == {"manual"}:
            return "de vos corrections"
        origin = next(o for o in sorted(origins, key=palettes.origin_rank) if o not in ("default",))
        return "de la palette par défaut" if origin == "default" else f"du fichier {origin.upper()}"

    def refresh_history(self) -> None:
        m = self.current_motif()
        try:
            recs = self._ctx.history.for_pattern(m.id, 10) if m is not None else []
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            recs = []
        text = history_text(recs)
        self.history_label.setText(text)
        self.history_label.setVisible(bool(text))

    def _load_colors(self, m: Motif) -> None:
        self.colors = self._state.motifs.colors(m.id)
        self.table.setRowCount(len(self.colors))
        for r, c in enumerate(self.colors):
            it = QTableWidgetItem(dot(c.rgb), f"{c.name or c.hex}" + (" (corrigée)" if c.manual else ""))
            it.setToolTip(f"{c.hex} — double-clic pour corriger")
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

    def _fill_thread(self, key: tuple[int, str], lengths: dict[int, float]) -> None:
        """Ligne ↔ bloc : `CouleurFil.idx` = `ColorPart.index`. Bobine associée : stock en infobulle, ⚠ si insuffisant."""
        store = spools.get_store()
        try:
            assigned = SpoolMapRepo(self._ctx.db).get_assignments(key[0], store)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            assigned = {}
        for r, c in enumerate(self.colors):
            it = self.table.item(r, 2)
            if it is None:
                continue
            need = lengths.get(c.idx)
            if need is None:
                it.setText("—")
                continue
            text, tip = thread_text(need), THREAD_TIP
            sp = store.get(assigned[c.idx]) if c.idx in assigned else None
            if sp is not None:
                rem = sp.remaining_m
                tip += f"\nBobine {sp.label} : " + ("stock inconnu" if rem is None else
                                                  "stock " + (f"{rem:.0f}" if rem >= 10 else f"{rem:.1f}".replace(".", ",")) + " m")
                if rem is not None and need > rem:
                    text = "⚠ " + text
                    tip += " (insuffisant)"
                    if self._tokens is not None:
                        it.setForeground(QBrush(tk.qcolor(self._tokens.warning)))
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
        self.m_title.setText(f"{n} motifs")
        counts: dict[int, tuple[Tag, int]] = {}
        for m in motifs:
            for t in m.tags:
                counts[t.id] = (t, counts.get(t.id, (t, 0))[1] + 1)
        self._many_counts, self._many_n = {tid: c for tid, (_t, c) in counts.items()}, n
        self._fill_chips(self.chips_many, sorted(counts.values(), key=lambda x: x[0].name.casefold()), n)
        self.m_hint.setVisible(any(c < n for _t, c in counts.values()))
        all_fav = bool(motifs) and all(m.favorite for m in motifs)
        self.m_fav.setText("Retirer les favoris" if all_fav else "Ajouter aux favoris")

    # --- chips ----------------------------------------------------------------------------------------
    def _fill_chips(self, box, items: list[tuple[Tag, int]], total: int, autos: dict | None = None) -> None:
        host, flow = box
        self._manual = [t.id for t, _c in items if not (autos and t.id in autos)]
        while flow.count():
            it = flow.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for tag, count in items:
            partial = count < total
            if autos and tag.id in autos:                 # tag ajouté automatiquement : pastille distincte
                a = autos[tag.id]
                ac = AutoChip(tag, a.source, a.confidence)
                ac.confirm_requested.connect(self.confirm_auto)
                ac.reject_requested.connect(self.reject_auto)
                flow.addWidget(ac)
                continue
            chip = QFrame()
            chip.setProperty("role", "chip")
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(8, 1, 2, 1)
            cl.setSpacing(2)
            text = f"{tag.name} ({count}/{total})" if partial else tag.name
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
                style.name(plus, f"Ajouter le tag {tag.name} à tous les motifs sélectionnés")
                plus.setToolTip("Ajouter à tous les motifs sélectionnés")
                plus.clicked.connect(lambda _c=False, tid=tag.id: self.complete_tag(tid))
                cl.addWidget(plus)
            x = QToolButton()
            x.setText("×")
            x.setProperty("role", "chipx")
            x.setMinimumSize(24, 24)
            style.name(x, f"Retirer le tag {tag.name}")
            x.setToolTip("Retirer ce tag" + (" de toute la sélection" if total > 1 else ""))
            x.clicked.connect(lambda _c=False, tid=tag.id: self.remove_tag(tid))
            cl.addWidget(x)
            style.name(chip, f"Tag {text}")
            flow.addWidget(chip)
        host.updateGeometry()

    def _refresh_completers(self) -> None:
        from core import autotags
        from core.repos.tag_families import TagFamilyRepo
        fams = {f.id: f.name for f in TagFamilyRepo(self._ctx.db).list()}
        tags, dico = self._state.tags.list(), autotags.dictionary()
        for row in (self.add_row_one, self.add_row_many):
            row[1].set_data(tags, dico, fams, self._manual)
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
            for tid, _c in sorted(auto.items(), key=lambda kv: (-kv[1], fold_text(names[kv[0]].name) if kv[0] in names else "")):
                if tid in names and have.get(tid, 0) < n:
                    picked.append(names[tid])
            for t in sorted(tags, key=lambda t: (-t.count, fold_text(t.name))):
                if t.count > 0 and have.get(t.id, 0) < n and t not in picked:
                    picked.append(t)
        for t in picked[:MAX_SUGGESTIONS]:
            b = QToolButton()
            b.setText(t.name)
            b.setProperty("role", "suggest")
            b.setToolTip("Ajouter à tous les motifs sélectionnés")
            style.name(b, f"Suggestion : ajouter le tag {t.name} à tous les motifs sélectionnés")
            b.clicked.connect(lambda _c=False, name=t.name: self.add_tag_text(name, None, None))
            flow.addWidget(b)
        self.sugg_title.setVisible(bool(picked))
        host.setVisible(bool(picked))
        host.updateGeometry()

    def complete_tag(self, tag_id: int) -> None:
        """Pose le tag sur tous les motifs sélectionnés (ceux qui l'ont déjà : inchangés)."""
        if self._ids:
            self._state.tags.assign(tag_id, self._ids)
            self._state.notify_tags()

    def _tags_changed(self) -> None:
        self.show_selection(self._state.selection)

    # --- actions ----------------------------------------------------------------------------------------
    def add_tag_text(self, text: str, edit: QLineEdit | None = None, family: str | None = None) -> bool:
        text = text.strip()
        if not text or not self._ids:
            return False
        repo = self._state.tags
        key = fold_text(text)
        existing = next((t for t in repo.list() if fold_text(t.name) == key), None)
        try:
            tag = existing or repo.create(text, family_id=self._family_id(family or "Personnalisés"))
            repo.assign(tag.id, self._ids)
        except TagError as exc:
            dialogs.notify(self, "Tag", str(exc))
            return False
        if edit is not None:
            edit.clear()
        self._state.notify_tags()
        return True

    def _family_id(self, name: str) -> int:
        """Famille par nom, créée à la demande."""
        from core.repos.tag_families import TagFamilyRepo
        fams = TagFamilyRepo(self._ctx.db)
        return (fams.by_name(name) or fams.create(name)).id

    def remove_last_manual(self) -> None:
        if self._manual:
            self.remove_tag(self._manual[-1])

    def confirm_auto(self, tag_id: int) -> None:
        """Un tag automatique devient un tag posé à la main."""
        if self._ids:
            for i in self._ids:
                self._state.tags.confirm(i, tag_id)
            self._state.notify_tags()

    def reject_auto(self, tag_id: int) -> None:
        """Retire un tag automatique : conservé comme rejeté, il ne sera jamais réappliqué."""
        self.remove_tag(tag_id)

    def confirm_all_auto(self) -> None:
        if self._ids:
            n = sum(self._state.tags.confirm_all(i) for i in self._ids)
            if n:
                self._state.notify_tags()

    def remove_tag(self, tag_id: int) -> None:
        if self._ids:
            self._state.tags.unassign(tag_id, self._ids)
            self._state.notify_tags()

    def _toggle_fav(self) -> None:
        m = self.current_motif()
        if m is not None:
            self._state.set_favorite([m.id], not m.favorite)
            self._load_one()

    def _toggle_fav_many(self) -> None:
        motifs = [m for m in (self._state.motifs.get(i) for i in self._ids) if m]
        all_fav = bool(motifs) and all(m.favorite for m in motifs)
        self._state.set_favorite(self._ids, not all_fav)
        self._load_many()

    def _sync_pdf(self, path: str) -> None:
        """Bouton « Afficher document PDF » : visible seulement si un PDF est dans le dossier du fichier ;
        plusieurs PDF -> menu (celui du même nom en premier)."""
        self._pdfs = pdfs_near(path)
        self.pdf_btn.setVisible(bool(self._pdfs))
        self.pdf_btn.setText("Afficher document PDF" + (f" ({len(self._pdfs)})" if len(self._pdfs) > 1 else ""))
        old = self.pdf_btn.menu()
        menu = None
        if len(self._pdfs) > 1:
            menu = QMenu(self.pdf_btn)
            for f in self._pdfs:
                menu.addAction(os.path.basename(f), lambda f=f: open_document(f))
        self.pdf_btn.setMenu(menu)
        if old is not None:
            old.deleteLater()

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
