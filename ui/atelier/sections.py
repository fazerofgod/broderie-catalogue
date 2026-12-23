"""Sections repliables de l'Atelier : Outils (Calques, Points, Transformation, Document) et Séquence (séquence, Pages).

Les sections Objets et Transformation sont les widgets de panels.py ; ce module contient le conteneur, les sections
Points, Fils et Document, et les petits outils partagés (compteurs de points, curseur d'attente, pastilles)."""
from __future__ import annotations

import weakref
from contextlib import contextmanager

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPalette, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton, QScrollArea, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolButton, QVBoxLayout, QWidget)

from core import hoops, nuancier, spools
from core.formats.registry import machine_format
from core.atelier import colors, scale, transform, zigzag
from core.atelier.digitize import LetteringSource, PathSource, VectorSource
from core.atelier.digitize.params import KIND_PARAMS, TILE_KINDS, UNAVAILABLE, default_of
from core.atelier.document import cached_pileup, color_runs, metrics, thread_pileup
from core import i18n
from core.i18n import tr, trn
from ui import style
from ui.theme import icons
from ui.theme import tokens as tk
from ui.widgets.sidebar import SidebarSection

COUNT_ROLE = Qt.ItemDataRole.UserRole + 1       # nombre de points affiché à droite d'une ligne
DELTA_MAX = 10.0                                # ΔE au-delà duquel une bobine n'est plus « le même fil »


# --- outils partagés -----------------------------------------------------------------------------
def fmt_count(n: int) -> str:
    """Nombre avec séparateur de milliers (espace fine en français, virgule en anglais)."""
    return f"{n:,}" if i18n.language() == "en" else f"{n:,}".replace(",", "\u202f")


_BLOCKS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()      # objet -> (clé, décompte) : color_runs coûte cher sur 5 000 points


def block_counts(obj) -> list[tuple[int, int]]:
    """[(rgb, nombre de points)] par bloc de couleur de l'objet."""
    st = obj.pattern.stitches
    key = (len(st), tuple(int(t.color) for t in obj.pattern.threadlist))
    hit = _BLOCKS.get(obj)
    if hit is None or hit[0] is not st or hit[1] != key:
        hit = _BLOCKS[obj] = (st, key, [(rgb, sum(len(r) for r in runs)) for rgb, runs in color_runs(obj.pattern)])
    return list(hit[2])


def sequence_rows(doc, only_visible: bool = True) -> list[tuple[int, int, list]]:
    """[(rgb, points, [(objet, bloc), …])] dans l'ordre de couture : blocs voisins de même fil de deux objets fondus, comme à l'export."""
    if doc is None:
        return []
    objs = transform.cap_order(doc.page.objects) if doc.settings.hat else doc.page.objects
    out: list[tuple[int, int, list]] = []
    last = None
    for o in objs:
        if only_visible and not o.visible:
            continue
        for b, (rgb, n) in enumerate(block_counts(o)):
            if not n:
                continue
            if b == 0 and out and rgb == last:
                out[-1] = (rgb, out[-1][1] + n, out[-1][2] + [(o, b)])
            else:
                out.append((rgb, n, [(o, b)]))
            last = rgb
    return out


def stitch_count(obj) -> int:
    return sum(n for _rgb, n in block_counts(obj))


def kind_of(obj) -> str | None:
    """Type de point ZigZag de la source vectorielle ou du lettrage ; None pour un fichier de points."""
    return getattr(getattr(obj.source, "params", None), "kind", None) if isinstance(obj.source, (VectorSource, LetteringSource, PathSource)) else None


def swatch(rgb: int) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor.fromRgb(rgb))
    return QIcon(pm)


@contextmanager
def busy():
    """Curseur d'attente pendant une régénération de points."""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def choose_cloth(parent: QWidget, rgb: int) -> int | None:
    """Sélecteur de couleur du fond d'aperçu (remplaçable en test) ; None si annulé."""
    c = QColorDialog.getColor(QColor.fromRgb(rgb), parent, tr("Aperçu sur"))
    return c.rgb() & 0xFFFFFF if c.isValid() else None


def moved(objs: list, sel: list, mode: str) -> list:
    """Ordre de couture après déplacement de `sel` : « earlier » / « later » d'un cran, « first » / « last » aux extrémités."""
    def chosen(o) -> bool:
        return any(o is s for s in sel)
    if mode in ("first", "last"):
        pick, rest = [o for o in objs if chosen(o)], [o for o in objs if not chosen(o)]
        return pick + rest if mode == "first" else rest + pick
    out = list(objs)
    idx = range(1, len(out)) if mode == "earlier" else range(len(out) - 2, -1, -1)
    step = -1 if mode == "earlier" else 1
    for i in idx:
        if chosen(out[i]) and not chosen(out[i + step]):
            out[i], out[i + step] = out[i + step], out[i]
    return out


def hint(text: str) -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setProperty("role", "secondary")
    return lb


def _form() -> QFormLayout:
    f = QFormLayout()
    f.setContentsMargins(0, 0, 0, 0)
    f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return f


def _combo() -> QComboBox:
    cb = QComboBox()                                  # largeur minimale courte : le texte long est tronqué, pas de défilement horizontal
    cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(8)
    return cb


ROW_PAD = 8                  # marge verticale d'une ligne de liste (px)


class CountDelegate(QStyledItemDelegate):
    """Ligne de liste habituelle + nombre de points aligné à droite."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.color = tk.JOUR.text2

    def sizeHint(self, option, index) -> QSize:
        """Hauteur selon le nombre de lignes de texte (fil : nom, puis référence de la marque), avec une marge régulière."""
        sh = super().sizeHint(option, index)
        lines = str(index.data() or "").count("\n") + 1
        return QSize(sh.width(), max(sh.height(), lines * option.fontMetrics.lineSpacing() + 2 * ROW_PAD))

    def paint(self, p, option, index) -> None:
        count = index.data(COUNT_ROLE)
        if count is None:
            return super().paint(p, option, index)
        text = fmt_count(count)
        w = option.fontMetrics.horizontalAdvance(text) + 10
        opt = QStyleOptionViewItem(option)
        opt.rect = QRect(option.rect.x(), option.rect.y(), option.rect.width() - w, option.rect.height())
        super().paint(p, opt, index)
        p.save()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        p.setPen(option.palette.color(QPalette.ColorRole.HighlightedText) if selected else QColor.fromString(self.color))
        p.drawText(QRect(option.rect.right() - w, option.rect.y(), w - 4, option.rect.height()),
                   int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), text)
        p.restore()


# --- conteneur -----------------------------------------------------------------------------------
class SectionsTab(QScrollArea):
    """Onglet « Outils » : sections repliables empilées dans une zone défilante verticalement ; état mémorisé par section."""

    def __init__(self, page, specs: list[tuple[str, str, QWidget, bool]]) -> None:
        super().__init__()
        self.page = page
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setObjectName("AtelierInspector")
        host = QWidget()
        host.setObjectName("AtelierInspectorHost")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(style.PANEL_X, style.PANEL_GAP, style.PANEL_X, style.PANEL_GAP)
        lay.setSpacing(style.PANEL_GAP)                              # blocs encadrés, espacés (hauteur = contenu)
        self.sections: dict[str, SidebarSection] = {}
        saved = page.prefs["sections"]
        for i, (sid, title, body, default) in enumerate(specs):
            sec = SidebarSection(sid, title, body)
            sec.more.hide()                                          # pas de menu « Options du bloc » ici
            if i == 0:                                               # sauf le ≡ de l'inspecteur : replier / déplier / réinitialiser
                sec.more.clicked.disconnect()
                sec.more.clicked.connect(self._menu)
                sec.more.setToolTip(tr("Panneaux"))
                style.name(sec.more, tr("Menu des panneaux"))
                sec.more.show()
            sec.header.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            sec.set_first(i == 0)
            sec.as_card()
            sec.set_open(bool(saved.get(sid, default)), animate=False)
            sec.open_changed.connect(self._toggled)
            body.section = sec
            self.sections[sid] = sec
            lay.addWidget(sec)
        lay.addStretch(1)
        self.setWidget(host)

    def _toggled(self, sid: str, on: bool) -> None:
        self.page._save_pref("sections", {**self.page.prefs["sections"], sid: on})
        if on:
            self.sections[sid].body.refresh()              # une section repliée ne se met pas à jour (Fils : calcul coûteux)

    def set_all_open(self, on: bool) -> None:
        for s in self.sections.values():
            s.set_open(on, animate=False)

    def _menu(self) -> None:
        menu = QMenu(self)
        menu.addAction(tr("Tout replier"), lambda: self.set_all_open(False))
        menu.addAction(tr("Tout déplier"), lambda: self.set_all_open(True))
        menu.addAction(tr("Réinitialiser les panneaux"), self.page.panels.reset_panels)
        more = next(iter(self.sections.values())).more
        menu.exec(more.mapToGlobal(more.rect().bottomLeft()))

    def bodies(self) -> list[QWidget]:
        return [s.body for s in self.sections.values()]

    def refresh(self) -> None:
        for b in self.bodies():
            b.refresh()

    def open_section(self, sid: str) -> None:
        sec = self.sections[sid]
        sec.set_open(True, animate=False)
        self.widget().layout().activate()
        self.ensureWidgetVisible(sec, 0, 20)

    def set_tokens(self, t) -> None:
        for s in self.sections.values():
            s.set_tokens(t)
        for b in self.bodies():
            if hasattr(b, "set_tokens"):
                b.set_tokens(t)


# --- Points --------------------------------------------------------------------------------------
TILE_ICON = 24              # pictogramme des tuiles (px)
KIND_NAMES = {"fill": "Remplissage", "satin": "Satin", "run": "Point droit", "contour": "Contour", "blanket": "Point de feston",
              "applique": "Appliqué", "meander": "Méandre", "ripple": "Ondulation", "cross": "Point de croix",
              "tartan": "Tartan", "motif": "Remplissage à motif", "couching": "Couching", "manual": "Manuel"}
KIND_TIPS = {
    "fill": "Remplissage : rangées de points parallèles (tatami) pour couvrir une surface.",
    "satin": "Satin : points longs serrés d'un bord à l'autre, pour les formes étroites et les lettres.",
    "run": "Point droit : une ligne de petits points, pour les contours fins et les détails.",
    "contour": "Contour : lignes qui suivent la forme vers l'intérieur (anneaux ou spirale).",
    "blanket": "Feston : point de feston le long du bord, pour les bordures et l'appliqué.",
    "applique": "Appliqué : ligne de placement, de fixation puis satin de couverture autour du tissu.",
    "meander": "Méandre : remplissage en serpentin, léger et souple.",
    "ripple": "Ondulation : lignes concentriques (anneaux ou spirale), effet vague.",
    "cross": "Point de croix : croix régulières sur une grille.",
    "tartan": "Tartan : deux séries de lignes croisées, effet écossais.",
    "motif": "Remplissage à motif : surface remplie d'un petit dessin répété (cœurs, vagues, fleurs…), au point droit.",
    "couching": "Couching : un fil posé en surface et fixé par de petits points.",
    "manual": "Manuel : points placés un à un.",
}


def _wrap(fm: QFontMetrics, text: str, max_w: int = 100) -> str:
    """Libellé de tuile coupé en deux lignes au dernier espace s'il dépasse `max_w` px."""
    return text if fm.horizontalAdvance(text) <= max_w or " " not in text else text.rsplit(" ", 1)[0] + "\n" + text.rsplit(" ", 1)[1]


class _Tiles(QWidget):
    """Tuiles de types de point disposées en grille : autant de colonnes que la largeur en permet (jamais de défilement horizontal)."""

    GAP = 4

    def __init__(self, buttons: list[QToolButton], tile_w: int) -> None:
        super().__init__()
        self.buttons, self.tile_w, self.cols = buttons, tile_w, 3
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(self.GAP)
        self._place()

    def _place(self) -> None:
        for i, b in enumerate(self.buttons):
            self.grid.addWidget(b, i // self.cols, i % self.cols)

    def minimumSizeHint(self) -> QSize:                      # une colonne au plus étroit (libellés entiers) ; le reste suit la largeur
        return QSize(self.tile_w, self.grid.minimumSize().height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        cols = max(1, (self.width() + self.GAP) // (self.tile_w + self.GAP))
        if cols != self.cols:
            self.cols = cols
            self._place()
            self.updateGeometry()


class PointsSection(QWidget):
    """Type de point des objets sélectionnés (numérisation ou lettrage) et ses réglages."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self.section = page, None
        self._t = tk.JOUR
        self._sig = None                                    # (type, jetons) du formulaire affiché
        self.tiles: dict[str, QToolButton] = {}
        font = QFont(self.font())
        font.setPointSizeF(style.TILE_PT)                            # libellé sous le pictogramme
        fm = QFontMetrics(font)
        labels = {k: _wrap(fm, tr(KIND_NAMES[k])) for k in TILE_KINDS}                 # libellé long : sur deux lignes
        tile_w = max(fm.horizontalAdvance(line) for t in labels.values() for line in t.split("\n")) + 32   # + bordure et marges QSS du QToolButton
        for k in TILE_KINDS:
            b = QToolButton()
            b.setCheckable(True)
            b.setProperty("role", "control")
            b.setFont(font)
            b.setProperty("tile", True)                              # taille du libellé dans la QSS globale (TILE_PT) : `* {font-size}` ignorerait setFont
            b.setText(labels[k])
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(TILE_ICON, TILE_ICON))
            b.setFixedSize(tile_w, TILE_ICON + fm.height() * 2 + 16)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            style.name(b, tr(KIND_NAMES[k]), tr(KIND_TIPS[k]))
            b.clicked.connect(lambda _c=False, kind=k: self._set_kind(kind))
            self.tiles[k] = b
        grid = _Tiles(list(self.tiles.values()), tile_w)
        self.note = hint("")
        self.form_host = QWidget()
        self.form = _form()
        self.form_host.setLayout(self.form)
        self.density_label = QLabel()
        self.density_label.setProperty("role", "warning")
        self.density_label.setWordWrap(True)
        self.reset_btn = QPushButton(tr("Valeurs par défaut"))
        self.reset_btn.setProperty("role", "link")
        self.reset_btn.setToolTip(tr("Rétablit les réglages par défaut du type de point"))
        self.reset_btn.clicked.connect(self._reset)
        self.fields: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.addWidget(grid)
        lay.addWidget(self.note)
        lay.addWidget(self.density_label)
        lay.addWidget(self.form_host)
        lay.addWidget(self.reset_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.set_tokens(self._t)
        self.refresh()

    def set_tokens(self, t) -> None:
        self._t = t
        for k, b in self.tiles.items():
            b.setIcon(icons.icon(f"stitch-{k}" if f"stitch-{k}" in icons.SHAPES else "stitch-points", t, TILE_ICON))

    def targets(self) -> list:
        return [o for o in self.page.selected() if kind_of(o) is not None]

    def refresh(self) -> None:
        sel, objs = self.page.selected(), self.targets()
        kinds = {kind_of(o) for o in objs}
        cur = next(iter(kinds)) if len(kinds) == 1 else None
        engine = zigzag.available()
        self.note.setText(tr("Sélectionnez un objet") if not sel else
                          tr("Fichier de points : type non modifiable, aucune forme vectorielle") if not objs else
                          tr("Types différents") if cur is None else "")
        self.note.setVisible(bool(self.note.text()))
        for k, b in self.tiles.items():
            why = tr(UNAVAILABLE[k]) if k in UNAVAILABLE else (tr("Nécessite le moteur ZigZag") if k != "fill" and not engine else "")
            b.setEnabled(bool(objs) and not why)
            b.setToolTip(tr(KIND_TIPS[k]) + (f"\n{why}" if why else ""))
            with QSignalBlocker(b):
                b.setChecked(k == cur)
        self._build_form(cur if objs else None, objs)
        for w in self.fields.values():                      # les jetons ne sont lus que par ZigZag
            w.setEnabled(engine)
            w.setToolTip("" if engine else tr("Nécessite le moteur ZigZag"))
        area = sum(cached_pileup(o, thread_pileup) for o in objs)
        self.density_label.setText("ⓘ " + tr("Le fil s'accumule sur {a} mm²", a=f"{area:.2f}"))
        self.density_label.setVisible(area > 0)
        self.reset_btn.setVisible(cur is not None)
        self.reset_btn.setEnabled(any(o.source.params.stitch for o in objs))

    # --- formulaire généré -----------------------------------------------------------------------
    def _build_form(self, kind: str | None, objs: list) -> None:
        sig = kind
        if sig != self._sig:                                # reconstruit seulement si le type change (le focus reste en place)
            self._sig = sig
            while self.form.rowCount():
                self.form.removeRow(0)
            self.fields = {}
            for p in KIND_PARAMS.get(kind, []):
                w = self._field(p)
                self.fields[p.token] = w
                self.form.addRow(tr(p.label_fr), w)
        self.form_host.setVisible(kind is not None)
        for p in KIND_PARAMS.get(kind, []):
            self._fill(p, self.fields[p.token], objs)

    def _field(self, p) -> QWidget:
        if p.choices:
            cb = _combo()
            cb.activated.connect(lambda _i, tok=p.token: self._commit(tok, self.fields[tok].currentData()))
            style.name(cb, tr(p.label_fr))
            return cb
        sp = QDoubleSpinBox()
        sp.setDecimals(0 if p.step >= 1 else 2 if p.step < 0.1 else 1)
        sp.setSingleStep(p.step)
        sp.setSuffix(f" {p.unit}" if p.unit else "")
        sp.setKeyboardTracking(False)
        sp.setSpecialValueText("—")
        sp.editingFinished.connect(lambda tok=p.token: self._commit(tok, self.fields[tok].value()))
        style.name(sp, tr(p.label_fr))
        return sp

    def _fill(self, p, w: QWidget, objs: list) -> None:
        vals = {o.source.params.stitch.get(p.token, default_of(o.source.params, p)) for o in objs}
        mixed = len(vals) > 1
        with QSignalBlocker(w):
            if isinstance(w, QComboBox):
                w.clear()
                if mixed:
                    w.addItem("—", None)
                for value, label in p.choices:
                    w.addItem(tr(label), value)
                w.setCurrentIndex(0 if mixed else max(0, w.findData(next(iter(vals)))))
            else:
                w.setRange(p.lo - p.step if mixed else p.lo, p.hi)    # valeur minimale = « — » (valeurs différentes)
                w.setValue(w.minimum() if mixed else float(next(iter(vals))))

    def _commit(self, token: str, value) -> None:
        objs = self.targets()
        p = next((p for p in KIND_PARAMS[kind_of(objs[0])] if p.token == token), None) if objs else None
        w = self.fields.get(token)
        if p is None or value is None or (isinstance(w, QDoubleSpinBox) and w.minimum() < p.lo and value <= w.minimum()):
            return self.refresh()                           # valeur « — » (réglages différents) : rien à appliquer
        if all(_same(o.source.params.stitch.get(token, default_of(o.source.params, p)), value) for o in objs):
            return
        self._apply(tr("Réglage de point"), objs, lambda o: o.source.params.stitch.__setitem__(token, value))

    def _set_kind(self, kind: str) -> None:
        objs = self.targets()
        if not objs or kind in UNAVAILABLE:
            return self.refresh()

        def mutate(o) -> None:
            o.source.params.kind = kind
            o.source.params.stitch = {}
        self._apply(tr("Type de point"), objs, mutate)

    def _reset(self) -> None:
        self._apply(tr("Réglage de point"), self.targets(), lambda o: o.source.params.stitch.clear())

    def _apply(self, label: str, objs: list, mutate, after=None) -> None:
        """Modifie les paramètres de chaque objet puis régénère ses points : une seule entrée d'historique."""
        opts = {**self.page.stitch_opts(), "strict": True}      # pas de repli silencieux sur le moteur interne

        def work(copies: list) -> list:
            errs = []
            for c in copies:
                try:
                    mutate(c)
                    scale.restitch(c, opts)
                    errs.append(None)
                except Exception as exc:  # noqa: BLE001 - un objet qui ne se régénère pas garde ses points et ses réglages
                    errs.append(str(exc))
            return errs
        self.page.recompute(label, objs, work, after=after)


def _same(a, b) -> bool:
    return abs(a - b) < 1e-9 if isinstance(a, (int, float)) and isinstance(b, (int, float)) else a == b


def default_brand_of(page) -> str:
    """Marque par défaut des réglages de l'application (Madeira si la page n'a pas de contexte)."""
    ctx = getattr(page, "ctx", None)
    return nuancier.default_brand(ctx.settings.get(nuancier.KEY_DEFAULT_BRAND) if ctx is not None else None)


# --- Fils ----------------------------------------------------------------------------------------
def recolor(page, parent, rgb: int, refs: list) -> None:
    """Sélecteur de fil puis changement du fil de `refs` [(objet, bloc), …] en une seule action annulable."""
    from ui.atelier import panels                          # import tardif : panels importe ce module
    new = panels.choose_color(parent, rgb)
    if new is not None:
        with page.edit(tr("Couleur")):
            for obj, block in refs:
                page.change_color(obj, block, new)


class _ThreadList(QListWidget):
    """Liste de fils : `picked(item, sur_la_pastille)` au relâchement du clic gauche."""
    picked = Signal(object, bool)

    def mouseReleaseEvent(self, e) -> None:
        super().mouseReleaseEvent(e)
        it = self.itemAt(e.position().toPoint())
        if it is not None and e.button() == Qt.MouseButton.LeftButton:
            swatch_w = self.iconSize().width() + 2 * ROW_PAD
            self.picked.emit(it, e.position().toPoint().x() - self.visualItemRect(it).left() < swatch_w)


class ThreadsSection(QWidget):
    """Fils de la page : chaque fil une fois, clic = recolorer, regroupement des couleurs (la séquence est dans sequence.py)."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self.section = page, None
        self.list = _ThreadList()
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSizeAdjustPolicy(QListWidget.SizeAdjustPolicy.AdjustToContents)
        self.list.setIconSize(QSize(14, 14))
        self.list.setSpacing(2)
        self.delegate = CountDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        style.name(self.list, tr("Fils de la page"), tr("Cliquer sur un fil pour sélectionner ses objets, sur sa pastille pour en changer la couleur"))
        self.empty = hint(tr("Aucun fil"))
        self.note = hint(tr("Ce fichier n'embarque pas de palette : les couleurs affichées sont des couleurs de substitution."))
        self.regroup_btn = QPushButton(tr("Regrouper les couleurs"))
        style.name(self.regroup_btn, self.regroup_btn.text())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.addWidget(self.note)
        lay.addWidget(self.empty)
        lay.addWidget(self.list)
        lay.addWidget(self.regroup_btn)
        self.list.picked.connect(self._clicked)
        self.regroup_btn.clicked.connect(self._regroup)
        self.set_tokens(tk.JOUR)
        self.refresh()

    def set_tokens(self, t) -> None:
        self.delegate.color = t.text2

    def rows(self) -> list[tuple[int, int, list]]:
        """[(rgb, points, [(objet, bloc), …])], un par fil."""
        by: dict[int, tuple[int, int, list]] = {}
        for rgb, n, refs in sequence_rows(self.page.doc):
            _r, cn, crefs = by.get(rgb, (rgb, 0, []))
            by[rgb] = (rgb, cn + n, crefs + refs)
        return list(by.values())

    @staticmethod
    def thread_name(rgb: int) -> tuple[str, str]:
        """(libellé, détail) : bobine la plus proche de la collection, sinon le code hexadécimal."""
        hexa = f"#{rgb:06X}"
        from ui.atelier.thread_picker import CHOSEN            # fil choisi dans un nuancier : son nom prime
        if rgb in CHOSEN and CHOSEN[rgb] != tr("Couleur personnalisée"):
            return CHOSEN[rgb], f"{hexa} · {CHOSEN[rgb]}"
        try:
            near = spools.nearest(rgb, 1)
        except Exception:  # noqa: BLE001 - collection illisible : on garde l'hexadécimal
            near = []
        if near and near[0][1] <= DELTA_MAX:
            s, delta = near[0]
            label = f"{s.name or s.brand} {s.ref}".strip()
            if label:
                return label, f"{hexa} · {s.brand} {s.ref} {s.name} · ΔE {delta:.1f}".replace("  ", " ")
        return hexa, hexa

    def refresh(self) -> None:
        if self.section is not None and not self.section.is_open:
            return
        self.list.clear()
        doc = self.page.doc
        rows = self.rows()
        brand = default_brand_of(self.page)
        for rgb, n, refs in rows:
            name, detail = self.thread_name(rgb)
            nobj = len({id(o) for o, _b in refs})
            text = f"{name} · {trn(nobj, '{n} objet', '{n} objets')}"
            near = nuancier.nearest_in_brand(rgb, brand) if brand else None
            if near:                                           # fil le plus proche dans la marque par défaut
                text += f"\n{brand} {near[0]} · {near[1]}"
                detail += f"\n{brand} {near[0]} {near[1]} {near[2]} · ΔE {near[3]:.1f}"
            it = QListWidgetItem(swatch(rgb), text)
            it.setToolTip(detail + "\n" + trn(nobj, "Sélectionner {n} objet brodé avec ce fil", "Sélectionner {n} objets brodés avec ce fil"))
            it.setData(Qt.ItemDataRole.UserRole, (rgb, refs))
            it.setData(COUNT_ROLE, n)
            self.list.addItem(it)
        n = self.list.count()           # hauteur exacte du contenu : ni vide ni défilement interne
        self.list.setFixedHeight(sum(self.list.sizeHintForRow(i) for i in range(n)) + (n + 1) * self.list.spacing() + 2 * self.list.frameWidth())
        self.list.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.note.setVisible(bool(rows) and doc is not None and doc.substitute_colors)
        hat = doc is not None and doc.settings.hat
        self.regroup_btn.setEnabled(bool(rows) and not hat)
        self.regroup_btn.setToolTip(tr("Désactivé avec l'ordre casquette : l'ordre est calculé") if hat else
                                    tr("Réordonne les objets pour limiter les changements de fil (sans inverser deux objets qui se recouvrent), "
                                       "puis fusionne les blocs voisins de même fil"))

    def _clicked(self, it: QListWidgetItem, on_swatch: bool = False) -> None:
        """Ligne : sélectionne les objets du fil ; pastille : change le fil partout."""
        rgb, refs = it.data(Qt.ItemDataRole.UserRole)
        if on_swatch:
            recolor(self.page, self, rgb, refs)
        else:
            self.page.select(list({id(o): o for o, _b in refs}.values()))

    def _regroup(self) -> None:
        page = self.page
        doc = page.doc
        if doc is None or doc.settings.hat:
            return
        before = metrics(doc.page)["color_changes"]

        def fn() -> int:
            doc.page.objects[:] = transform.fewest_changes(doc.page.objects)
            colors.regroup(doc.page)
            return metrics(doc.page)["color_changes"]
        after = page.apply_edit(tr("Regroupement des couleurs"), fn)
        page.message.emit(tr("Changements de couleur : {a} avant, {b} après", a=before, b=after))


# --- Document ------------------------------------------------------------------------------------
FABRICS = (("standard", "Standard (sergé, jean, écussons)"), ("light-woven", "Tissé léger (chemises, coton patchwork)"),
           ("thin-cap", "Casquette fine (non structurée)"), ("structured-cap", "Casquette structurée (devant renforcé)"),
           ("knit", "Maille (bonnet, jersey, polaire)"), ("performance-knit", "Maille technique (polo, sport)"),
           ("pile", "Éponge et poil long"), ("leather", "Cuir et vinyle"))
CONNECT_DEFAULT = 2.0


class DocumentSection(QWidget):
    """Réglages du modèle : tissu, cadre, chevauchements, ordre casquette, liaison des sauts, fond d'aperçu."""

    def __init__(self, page) -> None:
        super().__init__()
        self.page, self.section = page, None
        self.fabric_box, self.hoop_box = _combo(), _combo()
        for fid, label in FABRICS:
            self.fabric_box.addItem(tr(label), fid)
        self.overlaps = QCheckBox(tr("Supprimer les chevauchements"))
        self.hat = QCheckBox(tr("Ordre casquette"))
        self.connect_check = QCheckBox(tr("Relier les sauts jusqu'à"))
        self.connect_spin = QDoubleSpinBox()
        self.connect_spin.setRange(0, 20)
        self.connect_spin.setDecimals(1)
        self.connect_spin.setSingleStep(0.5)
        self.connect_spin.setSuffix(" mm")
        self.connect_spin.setValue(CONNECT_DEFAULT)
        self.connect_spin.setKeyboardTracking(False)
        self.min_spin = QDoubleSpinBox()
        self.min_spin.setRange(0.1, 1.0)
        self.min_spin.setDecimals(1)
        self.min_spin.setSingleStep(0.1)
        self.min_spin.setSuffix(" mm")
        self.min_spin.setKeyboardTracking(False)
        self.over_sewn = QCheckBox(tr("Broder sur le remplissage"))
        self.cloth_btn = QPushButton()
        self.machine_label = QLabel()
        self.settings_btn = QPushButton(tr("Réglages…"))
        self.settings_btn.setProperty("role", "link")
        self.settings_btn.setToolTip(tr("Ouvre les Réglages de l'application pour changer de machine"))
        self.settings_btn.clicked.connect(lambda: page.settings_requested.emit())
        self.cloth_reset = QPushButton(tr("Par défaut"))
        self.cloth_reset.setProperty("role", "link")
        tips = {
            self.fabric_box: tr("Tissu de la pièce : règle les densités, sous-couches et compensations.\nAffecte : génération des points."),
            self.hoop_box: tr("Cadre de la page : zone de travail et contrôle de dépassement.\nAffecte : affichage seulement, les points ne changent pas."),
            self.overlaps: tr("Dans un même objet : ne pas remplir sous les zones recouvertes. Entre objets : non disponible "
                              "(calcul de page entière requis).\nAffecte : génération des points."),
            self.hat: tr("Coud du centre vers l'extérieur puis de bas en haut, en évitant les changements de couleur ; fige l'ordre des objets.\n"
                         "Affecte : ordre de couture."),
            self.connect_check: tr("Remplace la coupe par un point de liaison quand la fin d'un tracé et le début du suivant sont à moins de "
                                   "cette distance, à l'intérieur d'un objet.\nAffecte : génération des points."),
            self.min_spin: tr("Aucun point plus court que cette longueur (machines qui sautent les points courts)"),
            self.over_sewn: tr("Les déplacements du fil d'une partie à l'autre sont brodés par-dessus le remplissage déjà en place (« Sew over fill » de ZigZag)"),
            self.cloth_btn: tr("Couleur du tissu dans l'aperçu.\nAffecte : affichage seulement."),
        }
        self._tips = tips
        for w, tip in tips.items():
            w.setToolTip(tip)
        self.connect_spin.setToolTip(tips[self.connect_check])
        style.name(self.fabric_box, tr("Tissu"), tips[self.fabric_box])
        style.name(self.hoop_box, tr("Cadre"), tips[self.hoop_box])
        style.name(self.connect_spin, tr("Distance de liaison des sauts"))
        style.name(self.min_spin, tr("Point min."), tips[self.min_spin])
        style.name(self.cloth_btn, tr("Aperçu sur"), tips[self.cloth_btn])
        style.name(self.cloth_reset, tr("Aperçu sur : par défaut"))
        cloth_row = QHBoxLayout()
        cloth_row.addWidget(self.cloth_btn, 1)
        cloth_row.addWidget(self.cloth_reset)
        machine_row = QHBoxLayout()
        machine_row.addWidget(self.machine_label, 1)
        machine_row.addWidget(self.settings_btn)
        form = _form()
        form.addRow(tr("Machine"), machine_row)
        form.addRow(tr("Tissu"), self.fabric_box)
        form.addRow(tr("Cadre"), self.hoop_box)
        form.addRow(tr("Point min."), self.min_spin)
        form.addRow(tr("Aperçu sur"), cloth_row)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(style.PANEL_X, 0, style.PANEL_X, 0)
        lay.addLayout(form)
        for w in (self.overlaps, self.hat, self.connect_check, self.connect_spin, self.over_sewn):
            lay.addWidget(w)
        self.fabric_box.activated.connect(lambda _i: self._set("fabric", self.fabric_box.currentData()))
        self.hoop_box.activated.connect(self._hoop)
        self.overlaps.toggled.connect(lambda on: self._set("overlaps", on))
        self.hat.toggled.connect(lambda on: self._set("hat", on))
        self.connect_check.toggled.connect(self._connect_toggled)
        self.connect_spin.editingFinished.connect(self._connect_value)
        self.min_spin.editingFinished.connect(self._min_value)
        self.over_sewn.toggled.connect(lambda on: self._set("over_sewn", on))
        self.cloth_btn.clicked.connect(self._pick_cloth)
        self.cloth_reset.clicked.connect(lambda: self._set("cloth", None))
        self.refresh()

    def _set(self, name: str, value) -> None:
        with busy():
            self.page.set_doc_setting(name, value)
        self.refresh()                                       # réglage refusé ou inchangé : le widget revient à la valeur du document

    def _hoop(self, _i: int) -> None:
        w, h = self.hoop_box.currentData()
        self.page.set_hoop(w, h)

    def _connect_toggled(self, on: bool) -> None:
        if on and self.connect_spin.value() <= 0:
            self.connect_spin.setValue(CONNECT_DEFAULT)
        self._set("connect_mm", self.connect_spin.value() if on else 0.0)

    def _min_value(self) -> None:
        v, cur = round(self.min_spin.value(), 1), self.page.doc.settings.min_stitch_mm if self.page.doc is not None else None
        if not (cur is None and v == 0.1):                   # « 0,1 » affiché pour « aucun réglage » : pas de saisie
            self._set("min_stitch_mm", v)

    def _connect_value(self) -> None:
        if self.connect_check.isChecked():
            self._set("connect_mm", self.connect_spin.value())

    def _pick_cloth(self) -> None:
        cur = self.page.doc.settings.cloth if self.page.doc is not None else None
        rgb = choose_cloth(self, 0xFFFFFF if cur is None else cur)
        if rgb is not None:
            self._set("cloth", rgb)

    def refresh(self) -> None:
        doc = self.page.doc
        s = doc.settings if doc is not None else None
        ctx = self.page.ctx
        self.machine_label.setText(machine_format(ctx.settings).upper() if ctx is not None else "—")
        for w in (self.fabric_box, self.overlaps, self.hat, self.connect_check, self.connect_spin, self.cloth_btn,
                  self.cloth_reset, self.hoop_box, self.min_spin, self.over_sewn):
            w.setEnabled(doc is not None)
        with QSignalBlocker(self.hoop_box):
            self.hoop_box.clear()
            cur = doc.hoop_mm if doc else (200.0, 200.0)
            for info in hoops.catalogue():
                h = info.hoop
                self.hoop_box.addItem(f"{h.name} ({h.width_mm:g} × {h.height_mm:g} mm)", (h.width_mm, h.height_mm))
            i = self.hoop_box.findData(cur)
            if i < 0:                                           # cadre propre au document (ex. choisi à l'ouverture)
                self.hoop_box.addItem(tr("Personnalisé") + f" ({cur[0]:g} × {cur[1]:g} mm)", cur)
                i = self.hoop_box.count() - 1
            self.hoop_box.setCurrentIndex(i)
        if s is None:
            return
        with QSignalBlocker(self.fabric_box), QSignalBlocker(self.overlaps), QSignalBlocker(self.hat), \
                QSignalBlocker(self.connect_check), QSignalBlocker(self.connect_spin), QSignalBlocker(self.min_spin), \
                QSignalBlocker(self.over_sewn):
            self.min_spin.setValue(0.1 if s.min_stitch_mm is None else s.min_stitch_mm)
            self.over_sewn.setChecked(s.over_sewn)
            i = self.fabric_box.findData(s.fabric)
            if i < 0:                                           # préréglage inconnu (fichier d'une autre version) : montré tel quel
                self.fabric_box.addItem(s.fabric, s.fabric)
                i = self.fabric_box.count() - 1
            self.fabric_box.setCurrentIndex(i)
            self.overlaps.setChecked(s.overlaps)
            self.hat.setChecked(s.hat)
            self.connect_check.setChecked(s.connect_mm > 0)
            if s.connect_mm > 0:
                self.connect_spin.setValue(s.connect_mm)
        self.connect_spin.setEnabled(s.connect_mm > 0 and zigzag.available())
        self.cloth_reset.setEnabled(s.cloth is not None)
        if not zigzag.available():                              # tissu, chevauchements et liaison des sauts passent par ZigZag
            for w in (self.fabric_box, self.overlaps, self.connect_check, self.connect_spin, self.min_spin, self.over_sewn):
                w.setEnabled(False)
                w.setToolTip(tr("Nécessite le moteur ZigZag"))
        else:
            for w in (self.fabric_box, self.overlaps, self.connect_check, self.min_spin, self.over_sewn):
                w.setToolTip(self._tips[w])
            self.connect_spin.setToolTip(self._tips[self.connect_check])
        if s.cloth is None:
            self.cloth_btn.setText(tr("Par défaut"))
            self.cloth_btn.setIcon(QIcon())
        else:
            self.cloth_btn.setText(f"#{s.cloth:06X}")
            self.cloth_btn.setIcon(swatch(s.cloth))
