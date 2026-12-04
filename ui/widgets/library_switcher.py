"""Sélecteur de bibliothèque (tête de la barre latérale) et son popup, façon Eagle.

Un bouton « icône + nom + chevron » ouvre un popup : recherche, liste des bibliothèques (icône, nom,
chemin, coche sur l'active, menu « … ») puis actions globales (créer, ouvrir, vider le cache, fusionner).
La poignée ⠿ à gauche de chaque ligne est purement décorative : le registre (core/libraries.py) n'a pas
d'ordre modifiable, les bibliothèques restent dans l'ordre de leur création.
"""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialog, QDialogButtonBox, QFrame,
                               QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from core import cache, libraries, paths
from core.libraries import Library, LibraryError
from core.repositories import same_folder
from ui import anim, dialogs, style
from ui.theme import icons, tokens as tk
from ui.widgets.properties import reveal

POPUP_W = 420                 # largeur de la carte (hors marge d'ombre)
SHADOW_MARGIN = 18
MAX_LIST_H = 300
ICON_PX = 34
ICON_SHAPES = ("library", "folder", "heart", "star", "flower", "spool", "sparkle", "palette")
DEFAULT_SHAPE, DEFAULT_COLOR = "library", "bleu"
BAD_NAME_CHARS = '/\\:*?"<>|'
ICON_DIR_NAME = "library_icons"


# --- outils purs ----------------------------------------------------------------------------------
def fold(text: str) -> str:
    """Minuscules sans accents : la recherche ignore casse et diacritiques."""
    nfd = unicodedata.normalize("NFD", text or "")
    return "".join(c for c in nfd if not unicodedata.combining(c)).casefold()


def match_score(lib: Library, query: str) -> int:
    """4 : préfixe du nom ; 3 : début d'un mot du nom ; 2 : sous-chaîne du nom ; 1 : chemin ; 0 : aucun."""
    q = fold(query).strip()
    if not q:
        return 0
    name = fold(lib.name)
    if name.startswith(q):
        return 4
    if any(w.startswith(q) for w in re.split(r"[\s\-_.]+", name) if w):
        return 3
    if q in name:
        return 2
    return 1 if q in fold(str(lib.data_dir)) else 0


def best_match(libs: list[Library], query: str) -> Library | None:
    """Meilleur résultat seul (à score égal : le premier de la liste) ; None s'il n'y en a aucun."""
    best, best_score = None, 0
    for lib in libs:
        sc = match_score(lib, query)
        if sc > best_score:
            best, best_score = lib, sc
    return best


def validate_name(name: str) -> str | None:
    """Message d'erreur si le nom ne convient pas à une bibliothèque, sinon None."""
    name = " ".join((name or "").split())
    if not name:
        return "Le nom de la bibliothèque ne peut pas être vide."
    if any(c in BAD_NAME_CHARS or ord(c) < 32 for c in name):
        return f"Le nom ne peut pas contenir les caractères suivants : {' '.join(BAD_NAME_CHARS)}"
    return None


def documents_dir() -> Path:
    """Dossier proposé par défaut pour créer ou ouvrir une bibliothèque : ~/Documents."""
    d = Path.home() / "Documents"
    return d if d.is_dir() else Path.home()


def ask_name(parent, title: str, label: str, initial: str = "") -> str | None:
    """Modale « nom » : redemande tant que le nom est vide ou contient un caractère interdit."""
    while True:
        text = dialogs.ask_text(parent, title, label, initial)
        if text is None:
            return None
        err = validate_name(text)
        if err is None:
            return " ".join(text.split())
        dialogs.notify(parent, "Nom invalide", err)
        initial = text


def parse_icon(value: str | None) -> tuple[str, str, str]:
    """('shape', forme, couleur) pour « forme:couleur » ; ('image', chemin, '') pour un fichier."""
    if value and ":" in value and not os.path.isabs(value):
        shape, color = value.split(":", 1)
        if shape in icons.SHAPES and color in tk.LIBRARY_COLORS:
            return "shape", shape, color
    if value and os.path.isabs(value):
        return "image", value, ""
    return "shape", DEFAULT_SHAPE, DEFAULT_COLOR


def _dpr() -> float:
    scr = QGuiApplication.primaryScreen()
    return scr.devicePixelRatio() if scr else 1.0


def library_pixmap(icon: str | None, size: int = ICON_PX, dpr: float | None = None) -> QPixmap:
    """Pastille carrée arrondie : couleur + glyphe SVG maison, ou image choisie (rognée au centre)."""
    dpr = dpr or _dpr()
    px = round(size * dpr)
    out = QPixmap(px, px)
    out.fill(Qt.GlobalColor.transparent)
    kind, a, b = parse_icon(icon)
    p = QPainter(out)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), px * 0.26, px * 0.26)
    img = QImage(a) if kind == "image" else QImage()
    if kind == "image" and not img.isNull():
        p.setClipPath(clip)
        side = min(img.width(), img.height())
        crop = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
        p.drawImage(QRectF(0, 0, px, px), crop)
    else:
        if kind == "image":                      # fichier disparu : retour à l'icône par défaut
            a, b = DEFAULT_SHAPE, DEFAULT_COLOR
        p.fillPath(clip, tk.qcolor(tk.LIBRARY_COLORS[b]))
        g = round(px * 0.58)
        glyph = icons.pixmap(a, tk.ON_COLOR, g, 1.0)
        p.drawPixmap((px - g) // 2, (px - g) // 2, glyph)
    p.end()
    out.setDevicePixelRatio(dpr)
    return out


def _dots_pixmap(color: str, dpr: float | None = None) -> QPixmap:
    """Poignée ⠿ (deux colonnes de trois points), décorative."""
    dpr = dpr or _dpr()
    w, h = 10, 16
    px = QPixmap(round(w * dpr), round(h * dpr))
    px.fill(Qt.GlobalColor.transparent)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(dpr, dpr)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(tk.qcolor(color))
    for cx in (2.5, 7.5):
        for cy in (3, 8, 13):
            p.drawEllipse(QRectF(cx - 1.1, cy - 1.1, 2.2, 2.2))
    p.end()
    px.setDevicePixelRatio(dpr)
    return px


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def merge_report_text(report, src_name: str, dst_name: str) -> tuple[str, str]:
    """(titre, détail) du rapport de fusion."""
    lines = []
    n_add, n_skip = len(report.added_folders), len(report.skipped_folders)
    lines.append(f"Dossiers ajoutés : {n_add}")
    lines += [f"  • {p}" for p in report.added_folders[:8]]
    if n_add > 8:
        lines.append(f"  … et {n_add - 8} autre(s)")
    lines.append(f"Dossiers ignorés : {n_skip}")
    lines += [f"  • {p} ({why})" for p, why in report.skipped_folders[:8]]
    a = report.applied
    lines.append(f"Données reprises : {a.get('favorites', 0)} favori(s), {a.get('notes', 0)} note(s), "
                 f"{a.get('tags', 0)} étiquette(s) sur {report.matched_patterns} motif(s) déjà connu(s).")
    if report.pending_patterns:
        lines.append(f"{report.pending_patterns} motif(s) attendent l'indexation des nouveaux dossiers : "
                     "leurs favoris, notes et étiquettes seront appliqués à la fin de l'indexation.")
    return f"« {src_name} » a été fusionnée dans « {dst_name} ».", "\n".join(lines)


# --- dialogues (fonctions de module : remplaçables en test) -----------------------------------------
class IconPickerDialog(QDialog):
    """Choix d'une forme et d'une couleur, d'une image, ou retrait de l'icône."""

    def __init__(self, lib: Library, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Icône de « {lib.name} »")
        self.result_value: tuple[str, str | None] | None = None
        kind, a, b = parse_icon(lib.icon)
        self._shape, self._color = (a, b) if kind == "shape" else (DEFAULT_SHAPE, DEFAULT_COLOR)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        style.name(self.preview, "Aperçu de l'icône")
        self._shape_btns: dict[str, QToolButton] = {}
        self._color_btns: dict[str, QToolButton] = {}
        shapes, colors = QHBoxLayout(), QHBoxLayout()
        for s in ICON_SHAPES:
            btn = self._choice(self._shape_btns, s, f"Forme : {s}")
            btn.clicked.connect(lambda _c=False, v=s: self._pick_shape(v))
            shapes.addWidget(btn)
        for c in tk.LIBRARY_COLORS:
            btn = self._choice(self._color_btns, c, f"Couleur : {c}")
            btn.clicked.connect(lambda _c=False, v=c: self._pick_color(v))
            colors.addWidget(btn)
        self.image_btn = QToolButton()
        self.image_btn.setText("Choisir une image…")
        self.image_btn.setProperty("role", "control")
        self.image_btn.clicked.connect(self._choose_image)
        self.remove_btn = QToolButton()
        self.remove_btn.setText("Retirer l'icône")
        self.remove_btn.setProperty("role", "control")
        self.remove_btn.clicked.connect(lambda: self._finish(("none", None)))
        extra = QHBoxLayout()
        extra.addWidget(self.image_btn)
        extra.addWidget(self.remove_btn)
        extra.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Appliquer")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        self.buttons.accepted.connect(lambda: self._finish(("set", f"{self._shape}:{self._color}")))
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(self.preview)
        lay.addWidget(style.secondary_label("Forme"))
        lay.addLayout(shapes)
        lay.addWidget(style.secondary_label("Couleur"))
        lay.addLayout(colors)
        lay.addLayout(extra)
        lay.addWidget(self.buttons)
        self._sync()

    @staticmethod
    def _choice(store: dict, key: str, accessible: str) -> QToolButton:
        b = QToolButton()
        b.setCheckable(True)
        b.setAutoExclusive(False)
        b.setFixedSize(36, 36)
        b.setIconSize(QSize(24, 24))
        b.setToolTip(accessible.split(": ")[1].capitalize())
        style.name(b, accessible)
        store[key] = b
        return b

    def _pick_shape(self, v: str) -> None:
        self._shape = v
        self._sync()

    def _pick_color(self, v: str) -> None:
        self._color = v
        self._sync()

    def _sync(self) -> None:
        self.preview.setPixmap(library_pixmap(f"{self._shape}:{self._color}", 56))
        for s, b in self._shape_btns.items():
            b.setChecked(s == self._shape)
            b.setIcon(QIcon(library_pixmap(f"{s}:{self._color}", 24)))
        for c, b in self._color_btns.items():
            b.setChecked(c == self._color)
            b.setIcon(QIcon(library_pixmap(f"{self._shape}:{c}", 24)))

    def _choose_image(self) -> None:
        path = dialogs.pick_image(self, "Choisir une image", str(documents_dir()))
        if path:
            self._finish(("image", path))

    def _finish(self, value: tuple[str, str | None]) -> None:
        self.result_value = value
        self.accept()


def pick_icon(parent, lib: Library) -> tuple[str, str | None] | None:
    """('set', 'forme:couleur') | ('image', chemin) | ('none', None) ; None si annulé."""
    dlg = IconPickerDialog(lib, parent)
    return dlg.result_value if dlg.exec() == QDialog.DialogCode.Accepted else None


class MergeDialog(QDialog):
    """Source -> cible parmi les bibliothèques ; explique ce qui est copié."""

    def __init__(self, libs: list[Library], active_id: str | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fusionner des bibliothèques")
        self.setMinimumWidth(460)
        self._libs = libs
        self.source = QComboBox()
        self.target = QComboBox()
        style.name(self.source, "Bibliothèque source")
        style.name(self.target, "Bibliothèque cible")
        for box in (self.source, self.target):
            for lib in libs:
                box.addItem(lib.name + ("" if lib.available else " (introuvable)"), lib.id)
        others = [l for l in libs if l.id != active_id]
        self.source.setCurrentIndex(self.source.findData((others or libs)[0].id))
        self.target.setCurrentIndex(self.target.findData(active_id) if active_id else 0)
        self.error = style.secondary_label("")
        self.error.setProperty("role", "warning")
        info = style.secondary_label(
            "La source est fusionnée dans la cible : sont copiés ses dossiers sources, ses favoris, "
            "ses étiquettes et ses notes. L'historique d'envoi n'est pas copié. La source est ensuite "
            "retirée de la liste ; ses fichiers ne sont pas supprimés.")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Fusionner…")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(info)
        for text, box in (("Source (sera fusionnée puis retirée) :", self.source), ("Cible :", self.target)):
            lay.addWidget(QLabel(text))
            lay.addWidget(box)
        lay.addWidget(self.error)
        lay.addWidget(self.buttons)
        self.source.currentIndexChanged.connect(self._check)
        self.target.currentIndexChanged.connect(self._check)
        self._check()

    def _check(self) -> None:
        s, t = self.source.currentData(), self.target.currentData()
        by_id = {l.id: l for l in self._libs}
        msg = ""
        if s == t:
            msg = "La source et la cible doivent être différentes."
        elif not by_id[s].available or not by_id[t].available:
            msg = "Une des deux bibliothèques est introuvable."
        self.error.setText(msg)
        self.ok_btn.setEnabled(not msg)

    def choice(self) -> tuple[str, str]:
        return self.source.currentData(), self.target.currentData()


def pick_merge(parent, libs: list[Library], active_id: str | None) -> tuple[str, str] | None:
    dlg = MergeDialog(libs, active_id, parent)
    return dlg.choice() if dlg.exec() == QDialog.DialogCode.Accepted else None


def pick_replacement(parent, candidates: list[Library]) -> str | None:
    """Bibliothèque à ouvrir à la place de celle qu'on retire : la seule possible, sinon on demande."""
    if len(candidates) == 1:
        return candidates[0].id
    i = dialogs.pick_item(parent, "Retirer la bibliothèque ouverte",
                          "Cette bibliothèque est ouverte. Laquelle ouvrir à la place ?",
                          [c.name for c in candidates])
    return candidates[i].id if i is not None else None


# --- bouton principal -----------------------------------------------------------------------------
class _SwitchButton(QAbstractButton):
    """« [icône] Nom ⌄ » dessiné à la main (survol et focus issus des jetons)."""

    def __init__(self) -> None:
        super().__init__()
        self._t: tk.Tokens = tk.JOUR
        self._icon: str | None = None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._hover = False

    def set_state(self, name: str, icon: str | None, t: tk.Tokens) -> None:
        self._icon, self._t = icon, t
        self.setText(name)
        style.name(self, f"Bibliothèque active : {name}", "Ouvre la liste des bibliothèques")
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(160, ICON_PX + 8)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, ICON_PX + 8)

    def enterEvent(self, e) -> None:
        self._hover = True
        self.update()

    def leaveEvent(self, e) -> None:
        self._hover = False
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._t
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.isDown() or self._hover or self.hasFocus():
            p.setBrush(tk.qcolor(t.soft if self.isDown() else t.hover))
            p.setPen(tk.qcolor(t.focus) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(r, 9, 9)
        side = ICON_PX - 6
        p.drawPixmap(8, (self.height() - side) // 2, library_pixmap(self._icon, side))
        chev = icons.pixmap("chevron-down", t.text2, 14)
        cx = self.width() - 8 - 14
        p.drawPixmap(cx, (self.height() - 14) // 2, chev)
        f = self.font()
        f.setBold(True)
        p.setFont(f)
        p.setPen(tk.qcolor(t.text))
        x = 8 + side + 8
        text = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, max(10, cx - 6 - x))
        p.drawText(QRectF(x, 0, cx - 6 - x, self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), text)


# --- popup ----------------------------------------------------------------------------------------
class _ElidedLabel(QLabel):
    """Chemin élidé au milieu (le texte complet reste en infobulle)."""

    def __init__(self) -> None:
        super().__init__()
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setProperty("role", "secondary")

    def set_full(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle,
                                                   max(20, self.width())))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._elide()


class _LibRow(QFrame):
    chosen = Signal(str)
    hovered = Signal(object)

    def __init__(self, lib: Library, active: bool, t: tk.Tokens, popup: "LibraryPopup") -> None:
        super().__init__()
        self.lib, self.is_active = lib, active
        self.setProperty("role", "librow")
        self.setProperty("current", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self, f"Bibliothèque {lib.name}" + (", active" if active else "")
                   + ("" if lib.available else ", introuvable"))
        handle = QLabel()
        handle.setPixmap(_dots_pixmap(t.disabled))
        handle.setFixedWidth(12)
        self.icon_label = QLabel()
        self.icon_label.setPixmap(library_pixmap(lib.icon, ICON_PX))
        self.icon_label.setFixedSize(ICON_PX, ICON_PX)
        self.name_label = QLabel(lib.name)
        self.name_label.setProperty("role", "strong")
        self.path_label = _ElidedLabel()
        self.path_label.set_full(str(lib.data_dir))
        self.status_label = QLabel("introuvable")
        self.status_label.setProperty("role", "danger")
        self.status_label.setVisible(not lib.available)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        top.addWidget(self.name_label)
        top.addWidget(self.status_label)
        top.addStretch(1)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addLayout(top)
        texts.addWidget(self.path_label)
        self.check = QLabel()
        self.check.setFixedSize(18, 18)
        if active:
            self.check.setPixmap(icons.pixmap("check", t.accent, 16))
        self.more = QToolButton()
        self.more.setIcon(icons.icon("more", t, 16))
        self.more.setIconSize(QSize(16, 16))
        self.more.setFixedSize(26, 26)
        self.more.setToolTip("Options de la bibliothèque")
        style.name(self.more, f"Options de la bibliothèque {lib.name}")
        self.more.clicked.connect(lambda: popup.show_row_menu(lib, self.more))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(10)
        for w in (handle, self.icon_label):
            lay.addWidget(w)
        lay.addLayout(texts, 1)
        lay.addWidget(self.check)
        lay.addWidget(self.more)
        if not lib.available:
            for w in (self.icon_label, self.name_label, self.path_label):
                w.setEnabled(False)
        self.setMouseTracking(True)

    def set_current(self, on: bool) -> None:
        if bool(self.property("current")) != on:
            self.setProperty("current", on)
            _repolish(self)

    def enterEvent(self, e) -> None:
        self.hovered.emit(self)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.chosen.emit(self.lib.id)
        super().mouseReleaseEvent(e)


class LibraryPopup(QFrame):
    """Popup ancré sous le bouton : recherche, liste, actions."""
    closed = Signal()

    def __init__(self, sw: "LibrarySwitcher") -> None:
        super().__init__(sw, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self._sw = sw
        self._t = sw.tokens
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setObjectName("LibraryPopup")
        style.name(self, "Bibliothèques")
        self._rows: list[_LibRow] = []
        self._current = -1
        outer = QVBoxLayout(self)
        outer.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN - 6, SHADOW_MARGIN, SHADOW_MARGIN + 6)
        self.panel = QFrame()
        self.panel.setProperty("role", "popup")
        self.panel.setFixedWidth(POPUP_W)
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(30)
        shadow.setOffset(0, 6)
        shadow.setColor(tk.alpha(tk.SHADOW, 0.35 if self._t.dark else 0.22))
        self.panel.setGraphicsEffect(shadow)
        outer.addWidget(self.panel)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        # recherche
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher…")
        style.name(self.search, "Rechercher une bibliothèque")
        self.search.addAction(icons.icon("search", self._t, 16), QLineEdit.ActionPosition.LeadingPosition)
        self.clear_action = self.search.addAction(icons.icon("x", self._t, 14),
                                                  QLineEdit.ActionPosition.TrailingPosition)
        self.clear_action.setToolTip("Effacer la recherche")
        self.clear_action.setVisible(False)
        self.clear_action.triggered.connect(self.clear_search)
        self.search.textChanged.connect(self._query_changed)
        self.search.installEventFilter(self)
        lay.addWidget(self.search)
        lay.addWidget(self._sep())
        # liste
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(2)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.list_host)
        lay.addWidget(self.scroll)
        self.no_result = style.secondary_label("Aucune bibliothèque ne correspond.")
        self.no_result.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_result.setVisible(False)
        lay.addWidget(self.no_result)
        lay.addWidget(self._sep())
        # actions globales
        self.actions: dict[str, QToolButton] = {}
        for key, icon, text, slot in (
                ("create", "plus", "Créer une bibliothèque…", sw.create_library_flow),
                ("open", "folder-open", "Changer de bibliothèque…", sw.open_existing_flow),
                ("cache", "refresh", "Vider le cache et recharger", sw.empty_cache),
                ("merge", "merge", "Fusionner des bibliothèques…", sw.merge_flow)):
            b = QToolButton()
            b.setProperty("role", "popaction")
            b.setText(text)
            b.setIcon(icons.icon(icon, self._t, 18))
            b.setIconSize(QSize(18, 18))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, f=slot: self.run_later(f))
            lay.addWidget(b)
            self.actions[key] = b
        self.rebuild()

    def _sep(self) -> QFrame:
        f = QFrame()
        f.setProperty("role", "popsep")
        f.setFixedHeight(1)
        return f

    # --- liste ----------------------------------------------------------------------------------
    def rebuild(self) -> None:
        for r in self._rows:
            self.list_lay.removeWidget(r)
            r.deleteLater()
        self._rows = []
        active = self._sw.active_id()
        for lib in libraries.list_libraries():
            row = _LibRow(lib, lib.id == active, self._t, self)
            row.chosen.connect(self.choose)
            row.hovered.connect(lambda r: self._set_current(self._rows.index(r)))
            self.list_lay.addWidget(row)
            self._rows.append(row)
        self.list_lay.addStretch(1)
        self._apply_query()
        shown = [r for r in self._rows if not r.isHidden()]
        self.list_host.adjustSize()
        h = sum(r.sizeHint().height() for r in shown) + 2 * max(0, len(shown) - 1)
        self.scroll.setFixedHeight(max(1, min(h, MAX_LIST_H)))
        self.scroll.setVisible(bool(shown))
        self.no_result.setVisible(not shown)

    def rows(self) -> list[_LibRow]:
        """Lignes visibles (une seule quand une recherche est active)."""
        return [r for r in self._rows if not r.isHidden()]

    def _query_changed(self, text: str) -> None:
        self.clear_action.setVisible(bool(text))
        self._apply_query()
        shown = self.rows()
        self.scroll.setVisible(bool(shown))
        self.no_result.setVisible(not shown)
        h = sum(r.sizeHint().height() for r in shown) + 2 * max(0, len(shown) - 1)
        self.scroll.setFixedHeight(max(1, min(h, MAX_LIST_H)))
        self.adjustSize()

    def _apply_query(self) -> None:
        q = self.search.text()
        if q.strip():
            best = best_match([r.lib for r in self._rows], q)
            for r in self._rows:
                r.setVisible(best is not None and r.lib.id == best.id)
        else:
            for r in self._rows:
                r.setVisible(True)
        shown = self.rows()
        if q.strip():
            self._set_current(self._rows.index(shown[0]) if shown else -1)
        else:
            act = next((i for i, r in enumerate(self._rows) if r.is_active), 0 if self._rows else -1)
            self._set_current(act)

    def clear_search(self) -> None:
        self.search.clear()
        self.search.setFocus()

    def _set_current(self, idx: int) -> None:
        self._current = idx
        for i, r in enumerate(self._rows):
            r.set_current(i == idx)
        if 0 <= idx < len(self._rows):
            self.scroll.ensureWidgetVisible(self._rows[idx])

    def current_library(self) -> Library | None:
        return self._rows[self._current].lib if 0 <= self._current < len(self._rows) else None

    def move_current(self, step: int) -> None:
        shown = [i for i, r in enumerate(self._rows) if not r.isHidden()]
        if not shown:
            return
        pos = shown.index(self._current) if self._current in shown else (-1 if step > 0 else len(shown))
        self._set_current(shown[max(0, min(len(shown) - 1, pos + step))])

    def activate_current(self) -> None:
        lib = self.current_library()
        if lib is not None:
            self.choose(lib.id)

    def eventFilter(self, obj, e) -> bool:
        if obj is self.search and e.type() == QEvent.Type.KeyPress:
            k = e.key()
            if k == Qt.Key.Key_Escape:
                self.close()
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.activate_current()
                return True
            if k in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not self.search.text():
                self.move_current(-1 if k == Qt.Key.Key_Up else 1)
                return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    # --- actions --------------------------------------------------------------------------------
    def choose(self, library_id: str) -> None:
        """Ouvre la bibliothèque ; un refus du moteur (indexation en cours, dossier absent…) s'affiche."""
        self.close()
        self._sw.switch_to(library_id)

    def run_later(self, fn) -> None:
        """Ferme le popup puis lance l'action (qui peut ouvrir une modale) hors de ses événements."""
        self.close()
        QTimer.singleShot(0, fn)

    def build_row_menu(self, lib: Library) -> QMenu:
        menu = QMenu(self._sw)
        sw = self._sw
        for text, fn in (("Changer l'icône…", sw.change_icon), ("Afficher dans le Finder", sw.reveal_library),
                         ("Renommer…", sw.rename_library)):
            menu.addAction(text, lambda _c=False, f=fn: self.run_later(lambda: f(lib.id)))
        menu.addSeparator()
        rm = menu.addAction("Retirer de la liste…", lambda _c=False: self.run_later(lambda: sw.remove_flow(lib.id)))
        only = len(libraries.list_libraries()) <= 1
        rm.setEnabled(not only)
        rm.setToolTip("Impossible : c'est la seule bibliothèque" if only else "")
        menu.setToolTipsVisible(True)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        return menu

    def show_row_menu(self, lib: Library, anchor: QWidget) -> None:
        self.build_row_menu(lib).popup(anchor.mapToGlobal(QPoint(0, anchor.height())))

    # --- cycle de vie ---------------------------------------------------------------------------
    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.search.setFocus()
        if anim.enabled():
            self.setWindowOpacity(0.0)
            anim.value(self, 0.0, 1.0, self.setWindowOpacity, ms=anim.NORMAL)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.closed.emit()


# --- widget de tête de barre latérale ---------------------------------------------------------------
class LibrarySwitcher(QWidget):
    """Bouton de la bibliothèque active + popup + actions (créer, ouvrir, renommer, fusionner…)."""

    def __init__(self, ctx, say=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._say = say or (lambda _t: None)
        self.tokens: tk.Tokens = tk.JOUR
        self.popup: LibraryPopup | None = None
        self.button = _SwitchButton()
        self.button.setToolTip("Changer la bibliothèque")
        self.button.clicked.connect(self.toggle_popup)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.addWidget(self.button)
        ctx.library_changed.connect(lambda _i: self.refresh())
        ctx.database_changed.connect(self.refresh)
        self.refresh()

    # --- état -----------------------------------------------------------------------------------
    def set_tokens(self, t: tk.Tokens) -> None:
        self.tokens = t
        self.refresh()

    def active_library(self) -> Library | None:
        """Bibliothèque active, relue du registre (nom et icône à jour après un renommage)."""
        cur = self._ctx.library
        if cur is None:
            return None
        try:
            return libraries.get(cur.id) or cur
        except Exception:  # noqa: BLE001 - registre illisible : on garde la copie du contexte
            return cur

    def active_id(self) -> str | None:
        lib = self.active_library()
        return lib.id if lib else None

    def refresh(self) -> None:
        lib = self.active_library()
        self.button.set_state(lib.name if lib else "Aucune bibliothèque", lib.icon if lib else None,
                              self.tokens)

    def say(self, text: str) -> None:
        self._say(text)

    def _win(self):
        return self.window()

    # --- popup ----------------------------------------------------------------------------------
    def toggle_popup(self) -> None:
        if self.popup is not None:
            self.popup.close()
        else:
            self.open_popup()

    def open_popup(self) -> LibraryPopup:
        if self.popup is not None:
            return self.popup
        pop = LibraryPopup(self)
        self.popup = pop
        pop.closed.connect(lambda p=pop: self._popup_closed(p))
        pop.adjustSize()
        gp = self.button.mapToGlobal(QPoint(0, self.button.height()))
        x, y = gp.x() - SHADOW_MARGIN, gp.y() - (SHADOW_MARGIN - 6) + 4
        scr = QGuiApplication.screenAt(gp) or QGuiApplication.primaryScreen()
        if scr is not None:
            geo = scr.availableGeometry()
            x = max(geo.left(), min(x, geo.right() - pop.width()))
            y = max(geo.top(), min(y, geo.bottom() - pop.height()))
        pop.move(x, y)
        pop.show()
        return pop

    def _popup_closed(self, pop: LibraryPopup) -> None:
        if self.popup is pop:
            self.popup = None
        pop.deleteLater()

    # --- actions --------------------------------------------------------------------------------
    def switch_to(self, library_id: str) -> bool:
        err = self._ctx.switch_library(library_id)
        if err:
            self.say(err)
            return False
        self.refresh()
        return True

    def create_library_flow(self) -> Library | None:
        """Nom (modale validée) puis dossier (~/Documents par défaut) ; la nouvelle bibliothèque s'ouvre."""
        win = self._win()
        name = ask_name(win, "Créer une bibliothèque", "Nom de la bibliothèque :")
        if name is None:
            return None
        parent_dir = dialogs.pick_dir(win, "Choisir l'emplacement de la bibliothèque", str(documents_dir()))
        if not parent_dir:
            return None
        try:
            lib = self._ctx.create_library(name, parent_dir, activate=True)
        except LibraryError as exc:
            dialogs.notify(win, "Bibliothèque non créée", str(exc))
            return None
        self.refresh()
        self.say(f"Bibliothèque « {lib.name} » créée")
        return lib

    def open_existing_flow(self) -> bool:
        """Choisit un dossier `.broderielib` (ou de données) existant, l'ajoute à la liste et l'ouvre."""
        win = self._win()
        path = dialogs.pick_dir(win, "Choisir un dossier de bibliothèque (.broderielib)",
                                str(documents_dir()))
        if not path:
            return False
        lib = next((l for l in libraries.list_libraries() if same_folder(str(l.data_dir), path)), None)
        if lib is None:
            try:
                lib = libraries.add_existing(path)
            except LibraryError as exc:
                dialogs.notify(win, "Bibliothèque non ajoutée", str(exc))
                return False
        if not self.switch_to(lib.id):
            return False
        self.say(f"Bibliothèque « {lib.name} » ouverte")
        return True

    def empty_cache(self) -> tuple[int, int] | None:
        res = self._ctx.empty_cache_and_reload()
        if res is None:
            return None
        n, size = res
        self.say(f"Cache vidé : {n} vignette{'s' if n > 1 else ''} ({cache.human_size(size)})")
        return res

    def merge_flow(self) -> bool:
        win = self._win()
        libs = libraries.list_libraries()
        if len(libs) < 2:
            self.say("Il faut au moins deux bibliothèques pour fusionner.")
            return False
        pair = pick_merge(win, libs, self.active_id())
        if pair is None:
            return False
        by_id = {l.id: l for l in libs}
        src, dst = by_id[pair[0]], by_id[pair[1]]
        if not dialogs.confirm(win, "Fusionner les bibliothèques", f"Fusionner « {src.name} » dans « {dst.name} » ?",
                               "Les dossiers sources, favoris, étiquettes et notes de la source sont copiés dans "
                               "la cible, puis la source est retirée de la liste. Aucun fichier n'est supprimé.",
                               "Fusionner", "Annuler"):
            return False
        res = self._ctx.merge_libraries(src.id, dst.id)
        if isinstance(res, str):
            dialogs.notify(win, "Fusion impossible", res)
            return False
        self.refresh()
        title, detail = merge_report_text(res, src.name, dst.name)
        dialogs.notify(win, "Fusion terminée", title, detail)
        return True

    def rename_library(self, library_id: str) -> bool:
        win = self._win()
        lib = libraries.get(library_id)
        if lib is None:
            return False
        name = ask_name(win, "Renommer la bibliothèque", "Nouveau nom :", lib.name)
        if name is None or name == lib.name:
            return False
        try:
            libraries.rename(library_id, name)
        except LibraryError as exc:
            dialogs.notify(win, "Renommage impossible", str(exc))
            return False
        self.refresh()
        return True

    def change_icon(self, library_id: str) -> bool:
        win = self._win()
        lib = libraries.get(library_id)
        if lib is None:
            return False
        res = pick_icon(win, lib)
        if res is None:
            return False
        kind, value = res
        if kind == "image":
            value = self._store_image(library_id, value)
            if value is None:
                self.say("Image illisible : choisissez un fichier PNG ou JPG.")
                return False
        elif kind == "none":
            value = None
        try:
            libraries.set_icon(library_id, value)
        except LibraryError as exc:
            dialogs.notify(win, "Icône non modifiée", str(exc))
            return False
        if value is None or kind != "image":
            self._drop_stored_image(lib.icon)
        self.refresh()
        return True

    def _store_image(self, library_id: str, src: str) -> str | None:
        """Copie réduite (128 px, PNG) dans le dossier de l'application : survit au déplacement de l'original."""
        img = QImage(src)
        if img.isNull():
            return None
        side = min(img.width(), img.height())
        img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
        img = img.scaled(128, 128, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        d = paths.base_dir() / ICON_DIR_NAME
        try:
            d.mkdir(parents=True, exist_ok=True)
            dest = d / f"{library_id}.png"
            return str(dest) if img.save(str(dest), "PNG") else None
        except OSError:
            return None

    @staticmethod
    def _drop_stored_image(icon: str | None) -> None:
        kind, a, _b = parse_icon(icon)
        if kind == "image" and Path(a).parent == paths.base_dir() / ICON_DIR_NAME:
            try:
                Path(a).unlink()
            except OSError:
                pass

    def reveal_library(self, library_id: str) -> bool:
        lib = libraries.get(library_id)
        if lib is None or not reveal(str(lib.data_dir)):
            self.say("Dossier de la bibliothèque introuvable")
            return False
        return True

    def remove_flow(self, library_id: str) -> bool:
        """Retrait de la liste (jamais des fichiers), après un « Êtes-vous sûr ? » Oui / Non."""
        win = self._win()
        libs = libraries.list_libraries()
        lib = next((l for l in libs if l.id == library_id), None)
        if lib is None:
            return False
        if len(libs) <= 1:
            self.say("Impossible de retirer la seule bibliothèque.")
            return False
        if not dialogs.confirm(
                win, "Retirer la bibliothèque", "Êtes-vous sûr ?",
                f"« {lib.name} » sera retirée de la liste. Ses fichiers ne sont pas supprimés : vous pourrez "
                "la rajouter avec « Changer de bibliothèque… ».", "Oui", "Non"):
            return False
        switch_to = None
        if library_id == self.active_id():
            others = [l for l in libs if l.id != library_id]
            candidates = [l for l in others if l.available] or []
            if not candidates:
                self.say("Aucune autre bibliothèque n'est disponible pour prendre la place de celle-ci.")
                return False
            switch_to = pick_replacement(win, candidates)
            if switch_to is None:
                return False
        err = self._ctx.remove_library(library_id, switch_to)
        if err:
            self.say(err)
            return False
        self._drop_stored_image(lib.icon)
        self.refresh()
        self.say(f"« {lib.name} » retirée de la liste")
        return True
