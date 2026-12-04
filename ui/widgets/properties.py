"""Onglet Propriétés : fiche d'un motif (avec ses variantes) ou édition groupée."""
from __future__ import annotations

import os
import subprocess
import sys

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCompleter, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from core import palettes
from core.models import CouleurFil, Motif, Tag
from core.repos import InfRepo, TagError
from core.repos.families import FamilyRepo
from ui import dialogs, style
from ui.state import CatalogueState
from ui.theme import tokens as tk
from ui.widgets.flow import FlowLayout
from ui.widgets.cards import NO_EXP, dims_text, ordered_formats
from ui.widgets.inf_section import InfSection
from ui.widgets.tag_chip import AutoChip
from ui.widgets.size_widgets import SizeSendButton, SizesList
from ui.widgets.variants_list import VariantsList

NOTES_DEBOUNCE_MS = 700
PAGE_NONE, PAGE_ONE, PAGE_MANY = 0, 1, 2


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
        ol.addWidget(self._section("Mots-clés"))
        self.chips_one = self._chips_box()
        ol.addWidget(self.chips_one[0])
        self.confirm_all_btn = QPushButton("Tout confirmer")
        self.confirm_all_btn.setToolTip("Garder tous les mots-clés ajoutés automatiquement à ce motif")
        style.name(self.confirm_all_btn, "Confirmer tous les mots-clés automatiques")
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
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Couleur", "Nuancier"])
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, hh.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, hh.ResizeMode.ResizeToContents)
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
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.image, "Image compagne du motif")
        ol.addWidget(self.image)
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
        ml.addWidget(self._section("Mots-clés de la sélection"))
        self.chips_many = self._chips_box()
        ml.addWidget(self.chips_many[0])
        self.m_hint = _label("Un mot-clé partiel n'est porté que par une partie des motifs.", "secondary")
        ml.addWidget(self.m_hint)
        self.add_row_many = self._add_row("Ajouter à tous")
        ml.addLayout(self.add_row_many[0])
        ml.addStretch(1)

        for w in (none, one, many):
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
        self._completers: list[QCompleter] = []
        self.show_selection([])

    # --- briques ---------------------------------------------------------------------------------
    @staticmethod
    def _section(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setProperty("role", "caption")
        lab.setContentsMargins(0, 8, 0, 0)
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
        edit = QLineEdit()
        edit.setPlaceholderText("Ajouter un mot-clé…")
        edit.setMinimumWidth(80)
        style.name(edit, "Nouveau mot-clé à ajouter")
        comp = QCompleter([], edit)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        edit.setCompleter(comp)
        btn = QPushButton(label)
        style.name(btn, label)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        edit.returnPressed.connect(btn.click)
        btn.clicked.connect(lambda: self.add_tag_text(edit.text(), edit))
        return row, edit, btn, comp

    def set_tokens(self, t) -> None:
        self._tokens = t
        self.variants.set_tokens(t)
        self.inf.set_tokens(t)

    def set_send_state(self, reason: str | None) -> None:
        """Bouton d'envoi actif, ou raison lisible du blocage."""
        self.send_btn.setEnabled(reason is None)
        self.send_split.set_state(reason)
        self.m_send.setEnabled(reason is None)
        self.send_btn.setToolTip("Envoyer ce motif vers la machine (⌘↩)" if reason is None else reason)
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
        extra = f"  (+{len(existing) - 1} autre(s) emplacement(s))" if len(existing) > 1 else ""
        self.current_path = full
        self.f_file.set_full_text(os.path.basename(full) + extra, full)
        self.finder_btn.setEnabled(bool(full) and os.path.exists(full))
        self.f_name.setText(m.title)
        self.f_size.setText(dims_text(m) or "—")
        self.f_points.setText(f"{m.stitch_count:,}".replace(",", " ") if m.stitch_count is not None else "—")
        self.f_colors.setText(str(m.color_count) if m.color_count is not None else "—")
        variants = self._state.motifs.variants(m.id)
        self._load_sizes(m)
        self.f_format.setText(", ".join(f.upper() for f in ordered_formats(m)) +
                              ("" if m.has_exp else f"  ({NO_EXP.lower()}, à convertir)"))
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
        self._load_image(m)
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
        approx = bool(self.colors) and not any(c.reliable for c in self.colors)
        self.approx.setVisible(approx)
        self.reset_btn.setVisible(any(c.manual for c in self.colors))
        self.table.resizeRowsToContents()
        h = self.table.horizontalHeader().height() + sum(self.table.rowHeight(i) for i in range(len(self.colors))) + 4
        self.table.setFixedHeight(h)                  # hauteur ajustée au contenu : pas de défilement interne
        self.table.setVisible(bool(self.colors))

    def _load_image(self, m: Motif) -> None:
        self.image.clear()
        self.image.setVisible(False)
        row = self._ctx.db.connection().execute(
            "SELECT cf.rel_path AS rel, sf.path AS root FROM companion_file cf JOIN source_folder sf "
            "ON sf.id=cf.folder_id WHERE cf.pattern_id=? AND cf.kind='image' "
            "ORDER BY cf.is_primary DESC, cf.id LIMIT 1", (m.id,)).fetchone()
        if row is None:
            return
        path = os.path.join(row["root"], *row["rel"].split("/"))
        rd = QImageReader(path)
        rd.setAutoTransform(True)
        sz = rd.size()
        if not sz.isValid():
            return
        sz.scale(QSize(230, 180), Qt.AspectRatioMode.KeepAspectRatio)
        rd.setScaledSize(sz)
        img = rd.read()
        if not img.isNull():
            self.image.setPixmap(QPixmap.fromImage(img))
            self.image.setToolTip(os.path.basename(path))
            self.image.setVisible(True)

    def _load_many(self) -> None:
        motifs = [self._state.motifs.get(i) for i in self._ids]
        motifs = [m for m in motifs if m is not None]
        n = len(motifs)
        self.m_title.setText(f"{n} motifs")
        counts: dict[int, tuple[Tag, int]] = {}
        for m in motifs:
            for t in m.tags:
                counts[t.id] = (t, counts.get(t.id, (t, 0))[1] + 1)
        self._fill_chips(self.chips_many, sorted(counts.values(), key=lambda x: x[0].name.casefold()), n)
        self.m_hint.setVisible(any(c < n for _t, c in counts.values()))
        all_fav = bool(motifs) and all(m.favorite for m in motifs)
        self.m_fav.setText("Retirer les favoris" if all_fav else "Ajouter aux favoris")

    # --- chips ----------------------------------------------------------------------------------------
    def _fill_chips(self, box, items: list[tuple[Tag, int]], total: int, autos: dict | None = None) -> None:
        host, flow = box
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
            x = QToolButton()
            x.setText("×")
            x.setProperty("role", "chipx")
            x.setMinimumSize(24, 24)
            style.name(x, f"Retirer le mot-clé {tag.name}")
            x.setToolTip("Retirer ce mot-clé" + (" de toute la sélection" if total > 1 else ""))
            x.clicked.connect(lambda _c=False, tid=tag.id: self.remove_tag(tid))
            cl.addWidget(x)
            style.name(chip, f"Mot-clé {text}")
            flow.addWidget(chip)
        host.updateGeometry()

    def _refresh_completers(self) -> None:
        names = [t.name for t in self._state.tags.list()]
        for comp in (self.add_row_one[3], self.add_row_many[3]):
            from PySide6.QtCore import QStringListModel
            comp.setModel(QStringListModel(names, comp))

    def _tags_changed(self) -> None:
        self.show_selection(self._state.selection)

    # --- actions ----------------------------------------------------------------------------------------
    def add_tag_text(self, text: str, edit: QLineEdit | None = None) -> bool:
        text = text.strip()
        if not text or not self._ids:
            return False
        repo = self._state.tags
        existing = next((t for t in repo.list() if t.name.casefold() == text.casefold()), None)
        try:
            tag = existing or repo.create(text)
            repo.assign(tag.id, self._ids)
        except TagError as exc:
            dialogs.notify(self, "Mot-clé", str(exc))
            return False
        if edit is not None:
            edit.clear()
        self._state.notify_tags()
        return True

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

    def reset_colors(self) -> None:
        if self._cid is not None:
            self._state.motifs.clear_manual_colors(self._vid or self._cid)
            self._state.art_changed.emit()
            self._state.data_changed.emit()
            m = self.shown_motif()
            if m:
                self._load_colors(m)
