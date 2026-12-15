"""Gestionnaire de bobines : page centrale « Bobines » (collection commune à toutes les bibliothèques)."""
from __future__ import annotations

import colorsys

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QSizePolicy, QSlider, QStackedWidget, QStyle,
                               QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from core.i18n import tr, trn
from core import nuancier, spools
from core.repos.spool_map import remap_everywhere, spool_usage
from core.spools import SpoolError
from ui import dialogs, style
from ui.theme import icons, tokens as tk
from ui.widgets.hover_fx import LIFT, HoverFx, paint_shadow
from ui.widgets.color_model import hex_rgb, tokens_for
from ui.widgets.nuancier.drawer import KEY_TEXTURE
from ui.widgets.nuancier.swatch import TEXTURE_OPACITY, texture
from ui.widgets.filter_bar import FilterBar
from ui.widgets.quick_add import FitCombo, QuickAdd
from ui.widgets.spool_dialogs import InfImportDialog, ReplaceDialog, SpoolEditDialog

KEY_SORT = "spool_sort"
KEY_VIEW = "spool_view"
VIEW_SQUARES, VIEW_RECTS = "squares", "rects"          # « Carrés » (comme le nuancier) / « Rectangles » (cartes)
SORT_BRAND, SORT_NAME, SORT_HUE = "brand", "name", "hue"
SEARCH_MIN = 140                                         # largeur minimale du champ de recherche de l'en-tête
HEADER_BTN = 32                                          # boutons de repli de FilterBar
CAPS = {3: (130, 56), 4: (130, 56), 5: (56, 50)}         # niveaux de compaction : plafonds (marque, tri) en px


def sorts() -> tuple:
    return ((SORT_BRAND, tr("Marque")), (SORT_NAME, tr("Nom")), (SORT_HUE, tr("Teinte")))


ALL_BRANDS = "__all__"
NO_BRAND = "__none__"
ROLE_ID = Qt.ItemDataRole.UserRole
CARD = QSize(230, 92)
KEY_SQ = "spool_square_size"
SQ_MIN, SQ_MAX, SQ_DEFAULT, SQ_STEP = 72, 168, 104, 8      # côté de la pastille carrée (px), réglable par le curseur


def square_cell(side: int) -> QSize:
    """Cellule de la vue Carrés : pastille + référence + nom sur 2 lignes."""
    return QSize(side + 24, side + 80)


SQUARE = square_cell(SQ_DEFAULT)


def wrap_lines(text: str, fm, width: int, max_lines: int = 2) -> list[str]:
    """Retour à la ligne par mots ; au-delà de `max_lines`, la dernière ligne est élidée (nom complet en infobulle)."""
    lines: list[str] = []
    words = text.split()
    cur, i = "", 0
    while i < len(words):
        trial = f"{cur} {words[i]}".strip()
        if fm.horizontalAdvance(trial) <= width or not cur:
            cur, i = trial, i + 1
        elif len(lines) == max_lines - 1:
            break
        else:
            lines.append(cur)
            cur = ""
    rest = " ".join(([cur] if cur else []) + words[i:])
    if rest:
        lines.append(fm.elidedText(rest, Qt.TextElideMode.ElideRight, width))
    return lines


def title_text() -> str:
    return tr("Bobines")


ROW_GAP = 4                       # espacement de la rangée d'actions (dense : rien ne doit être rogné)


def empty_text() -> str:
    return tr("Aucune bobine. Ajoutez vos bobines ou importez-les depuis vos fichiers .INF ou un fichier JSON.")


def pick_json_open(parent: QWidget | None) -> str | None:
    f, _ = QFileDialog.getOpenFileName(parent, tr("Importer une liste de bobines"), "",
                                       tr("Liste de bobines (*.json);;Tous les fichiers (*)"))
    return f or None


def hue_key(rgb: int) -> tuple:
    """Teinte (gris à part, en fin de liste), puis luminosité : un arc-en-ciel lisible."""
    r, g, b = ((rgb >> 16) & 255) / 255, ((rgb >> 8) & 255) / 255, (rgb & 255) / 255
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return (1, v, 0) if s < 0.12 else (0, round(h, 3), v)


def sort_spools(items: list[spools.Spool], mode: str) -> list[spools.Spool]:
    """Favorites toujours en tête ; le reste selon `mode` (l'ordre de départ est celui de `store.list`)."""
    if mode == SORT_NAME:
        key = lambda s: (not s.favorite, (s.name or s.label).casefold(), s.id)          # noqa: E731
    elif mode == SORT_HUE:
        key = lambda s: (not s.favorite, hue_key(s.rgb), s.id)                          # noqa: E731
    else:
        return sorted(items, key=lambda s: not s.favorite)          # tri stable : celui du dépôt
    return sorted(items, key=key)


class CardDelegate(QStyledItemDelegate):
    def __init__(self, view: QListWidget) -> None:
        super().__init__(view)
        self.spools: dict[str, spools.Spool] = {}
        self.textured = True                # réglage partagé avec le nuancier (KEY_TEXTURE)
        self.mode = VIEW_RECTS
        self.sq = SQ_DEFAULT                # côté des pastilles carrées
        self.hover = HoverFx(view)

    def sizeHint(self, option, index) -> QSize:
        return square_cell(self.sq) if self.mode == VIEW_SQUARES else CARD

    def paint(self, p: QPainter, option, index) -> None:
        sp = self.spools.get(index.data(ROLE_ID))
        if sp is None:
            return
        if self.mode == VIEW_SQUARES:
            self._paint_square(p, option, index, sp)
            return
        t = tokens_for(option.widget)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hp = self.hover.p(index.row())
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        paint_shadow(p, r.translated(0, -LIFT * hp), 10, t, hp)
        r.translate(0, -LIFT * hp)
        p.setPen(tk.qcolor(t.accent) if selected else Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.soft) if selected else tk.mix(t.field, t.hover, hp))
        p.drawRoundedRect(r, 10, 10)
        sw = QRectF(r.x() + 10, r.y() + (r.height() - 62) / 2, 62, 62)
        p.setPen(tk.qcolor(t.control_border))
        p.setBrush(tk.qcolor(hex_rgb(sp.rgb)))
        p.drawRoundedRect(sw, 12, 12)
        if self.textured and not texture().isNull():
            path = QPainterPath()
            path.addRoundedRect(sw, 12, 12)
            p.save()
            p.setClipPath(path)
            p.setOpacity(TEXTURE_OPACITY)
            p.drawTiledPixmap(sw, texture())
            p.restore()
        x = sw.right() + 12
        w = int(r.right() - x - 8)
        fm = option.fontMetrics
        head = " ".join(v for v in (sp.brand, sp.ref) if v)
        title = sp.name or head or sp.hex
        sub = head if sp.name else ""
        bold = QFont(option.font)
        bold.setWeight(QFont.Weight.DemiBold)
        small = QFont(option.font)
        small.setPointSizeF(11.0)
        lines = [(title, bold, t.text), (sub, small, t.text2), (sp.hex, small, t.text2)]
        lines = [ln for ln in lines if ln[0]]
        y = r.y() + (r.height() - 17 * len(lines)) / 2
        for text, font, color in lines:
            p.setFont(font)
            p.setPen(tk.qcolor(color))
            p.drawText(QRectF(x, y, w - (14 if sp.favorite and text is title else 0), 17),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, w - (14 if sp.favorite else 0)))
            y += 17
        if sp.favorite:
            p.drawPixmap(int(r.right() - 22), int(r.y() + 8), icons.pixmap("heart-fill", t.heart, 14))
        p.restore()


    def _paint_square(self, p: QPainter, option, index, sp: spools.Spool) -> None:
        """Pastille carrée façon nuancier : grand carré de couleur, référence dessous, nom en petit."""
        t = tokens_for(option.widget)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hp = self.hover.p(index.row())
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        paint_shadow(p, r.translated(0, -LIFT * hp), 10, t, hp)
        r.translate(0, -LIFT * hp)
        p.setPen(tk.qcolor(t.accent) if selected else Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.soft) if selected else tk.mix(t.field, t.hover, hp))
        p.drawRoundedRect(r, 10, 10)
        side = self.sq
        sw = QRectF(r.x() + (r.width() - side) / 2, r.y() + 8, side, side)
        p.setPen(tk.qcolor(t.control_border))
        p.setBrush(tk.qcolor(hex_rgb(sp.rgb)))
        p.drawRoundedRect(sw, 10, 10)
        if self.textured and not texture().isNull():
            path = QPainterPath()
            path.addRoundedRect(sw, 10, 10)
            p.save()
            p.setClipPath(path)
            p.setOpacity(TEXTURE_OPACITY)
            p.drawTiledPixmap(sw, texture())
            p.restore()
        if sp.favorite:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.alpha(t.field, 0.85))
            p.drawEllipse(QRectF(sw.right() - 22, sw.y() + 4, 18, 18))
            p.drawPixmap(int(sw.right() - 20), int(sw.y() + 6), icons.pixmap("heart-fill", t.heart, 14))
        fm = option.fontMetrics
        bold = QFont(option.font)
        bold.setWeight(QFont.Weight.DemiBold)
        small = QFont(option.font)
        small.setPointSizeF(11.0)
        line1 = sp.ref or sp.name or sp.hex
        line2 = sp.name if sp.ref else sp.brand
        y, w = sw.bottom() + 5, int(r.width() - 8)
        p.setFont(bold)
        p.setPen(tk.qcolor(t.text))
        p.drawText(QRectF(r.x() + 4, y, w, 17), Qt.AlignmentFlag.AlignCenter,
                   QFontMetrics(bold).elidedText(line1, Qt.TextElideMode.ElideRight, w))
        y += 17
        p.setFont(small)
        p.setPen(tk.qcolor(t.text2))
        for ln in wrap_lines(line2, QFontMetrics(small), w) if line2 else []:      # nom entier : 2 lignes max
            p.drawText(QRectF(r.x() + 4, y, w, 15), Qt.AlignmentFlag.AlignCenter, ln)
            y += 15
        p.restore()


class SpoolManager(QWidget):
    changed = Signal()                  # la collection ou des attributions ont changé (compteur de la barre latérale)
    message = Signal(str)               # retour utilisateur bref (toast)
    open_chart_requested = Signal()     # « Ajouter une bobine… » : ouvre le tiroir nuancier (« Nuancier »)
    spool_selected = Signal(object)     # id de la bobine sélectionnée (sélection unique), sinon None

    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.setObjectName("SpoolManager")
        # --- barre de recherche / filtres --------------------------------------------------------
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher une bobine (marque, référence, nom, #hex)…"))
        self.search.setClearButtonEnabled(True)
        style.name(self.search, tr("Rechercher une bobine"))
        for b in self.search.findChildren(QToolButton):
            style.name(b, tr("Effacer le champ"))
        self.brand_box = FitCombo(16 + 20 + 2)       # largeur = libellé courant, jamais rogné
        style.name(self.brand_box, tr("Filtrer par marque"))
        self.sort_box = FitCombo(16 + 20 + 2)
        for key, label in sorts():
            self.sort_box.addItem(label, key)
        saved = ctx.settings.get(KEY_SORT, SORT_BRAND)
        self.sort_box.setCurrentIndex(max(0, self.sort_box.findData(saved)))
        self._sort_named()
        self.search.hide()                  # la recherche vit dans l'en-tête de la fenêtre (FilterBar.set_context)
        self.texture_btn = QToolButton()
        self.texture_btn.setText(tr("Texture"))
        self.texture_btn.setCheckable(True)
        self.texture_btn.setProperty("role", "framed")
        self.texture_btn.setFixedHeight(30)
        style.name(self.texture_btn, tr("Afficher la texture des fils"))
        self.texture_btn.toggled.connect(self._texture_toggled)
        self.add_btn = QPushButton(tr("Ajouter une bobine…"))
        self.add_btn.setProperty("role", "primary")
        self.add_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)      # jamais rognée par la rangée
        self._add_form: int | None = None              # 0 complète, 1 courte (icône + « Ajouter »), 2 icône seule
        self._tokens = None
        style.name(self.add_btn, tr("Ajouter une bobine"))
        self.import_btn = self._icon_menu_btn("import", tr("Importer des bobines (.INF, JSON)…"))
        self.import_menu = QMenu(self.import_btn)
        self.act_import_inf = self.import_menu.addAction(tr("Depuis mes fichiers .INF…"), self.import_inf)
        self.act_import_json = self.import_menu.addAction(tr("Depuis un fichier JSON…"), self.import_json)
        self.import_btn.setMenu(self.import_menu)
        self.export_btn = self._icon_menu_btn("export", tr("Exporter mes bobines…"))
        self.export_menu = QMenu(self.export_btn)
        self.act_export_all = self.export_menu.addAction(tr("Exporter toute la collection en JSON…"),
                                                         lambda: self.export_json(False))
        self.act_export_sel = self.export_menu.addAction(tr("Exporter la sélection en JSON…"),
                                                         lambda: self.export_json(True))
        self.export_btn.setMenu(self.export_menu)
        # outils de la page : montés dans l'en-tête de la fenêtre (FilterBar.set_page_tools), de part et d'autre de la recherche
        self.header_left, self.header_right = QWidget(), QWidget()
        for grp, ws in ((self.header_left, (self.brand_box, self.sort_box, self.texture_btn)),):
            gl = QHBoxLayout(grp)
            gl.setContentsMargins(0, 0, 0, 0)
            gl.setSpacing(ROW_GAP)
            for w in ws:
                gl.addWidget(w)
        self.quick = QuickAdd()             # ajout rapide : [Marque ▾│code│+], à droite du titre
        self.quick_brand, self.quick_code, self.quick_plus = self.quick.brand, self.quick.code, self.quick.plus
        self.quick_msg = QLabel("", self)   # retour bref, flottant sous le contrôle (hors mise en page)
        self.quick_msg.setProperty("role", "quickmsg")
        self.quick_msg.hide()
        self.quick_msg.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        rl = QHBoxLayout(self.header_right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(ROW_GAP)
        self.view_seg = QWidget()           # sélecteur de vue (segmenté), à droite, à côté d'Exporter
        self.view_seg.setLayout(QHBoxLayout())
        self.view_seg.layout().setContentsMargins(0, 0, 0, 0)
        self.view_seg.layout().setSpacing(0)
        self.size_ctl = QWidget()           # taille des carrés : près du sélecteur, visible en vue Carrés seulement
        self.view_group = QWidget()
        vg = QHBoxLayout(self.view_group)
        vg.setContentsMargins(0, 0, 0, 0)
        vg.setSpacing(ROW_GAP)
        vg.addWidget(self.view_seg)
        vg.addWidget(self.size_ctl)
        self.more_btn = self._icon_menu_btn("more", tr("Plus d'actions"))     # remplace import / export / vue / texture si étroit
        self.more_menu = QMenu(self.more_btn)
        self.more_menu.addAction(self.act_import_inf)
        self.more_menu.addAction(self.act_import_json)
        self.more_menu.addSeparator()
        self.more_menu.addAction(self.act_export_all)
        self.more_menu.addAction(self.act_export_sel)
        self.more_menu.addSeparator()
        self.act_texture = self.more_menu.addAction(tr("Texture"), lambda: self.texture_btn.setChecked(not self.texture_btn.isChecked()))
        self.act_texture.setCheckable(True)
        self.view_acts = {m: self.more_menu.addAction(label, lambda _c=False, m=m: self.view_btns[m].click())
                          for m, label in ((VIEW_SQUARES, tr("Vue carrés")), (VIEW_RECTS, tr("Vue rectangles")))}
        for a in self.view_acts.values():
            a.setCheckable(True)
        self.more_menu.aboutToShow.connect(self._sync_more_menu)
        self.more_btn.setMenu(self.more_menu)
        self.more_btn.hide()
        for w in (self.add_btn, self.import_btn, self.export_btn, self.view_group, self.more_btn):
            rl.addWidget(w)
        self._level, self._total = 0, 0
        self._installed = False
        # --- sélecteur de vue (segmenté) -----------------------------------------------------------------
        self.view_buttons = QButtonGroup(self)
        self.view_buttons.setExclusive(True)
        self.view_btns: dict[str, QToolButton] = {}
        for mode, icon, label, seg in ((VIEW_SQUARES, "grid", tr("Carrés"), "left"), (VIEW_RECTS, "rows", tr("Rectangles"), "right")):
            b = QToolButton()
            b.setCheckable(True)
            b.setProperty("role", "framed")
            b.setProperty("seg", seg)
            b.setProperty("icon_name", icon)
            b.setFixedSize(30, 28)
            b.setToolTip(tr("Vue {label}", label=label.lower()))
            style.name(b, tr("Vue {label}", label=label.lower()))
            self.view_buttons.addButton(b)
            self.view_btns[mode] = b
            b.clicked.connect(lambda _c=False, m=mode: self._set_view(m))
            self.view_seg.layout().addWidget(b)
        # --- taille des carrés : même composant que le zoom des vignettes de la grille (− / curseur / +) --------
        sl = QHBoxLayout(self.size_ctl)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(2)
        self.size_out = FilterBar._step_button("−", tr("Réduire les carrés"), tr("Réduire les carrés"))
        self.size_in = FilterBar._step_button("+", tr("Agrandir les carrés"), tr("Agrandir les carrés"))
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(SQ_MIN, SQ_MAX)
        self.size_slider.setMinimumWidth(40)
        self.size_slider.setMaximumWidth(110)
        self.size_slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.size_slider.setToolTip(tr("Taille des carrés"))
        style.name(self.size_slider, tr("Taille des carrés"))
        for w in (self.size_out, self.size_slider, self.size_in):
            sl.addWidget(w)
        self.size_out.clicked.connect(lambda: self.size_slider.setValue(self.size_slider.value() - SQ_STEP))
        self.size_in.clicked.connect(lambda: self.size_slider.setValue(self.size_slider.value() + SQ_STEP))
        self.size_slider.valueChanged.connect(self._set_square)
        # --- grille de pastilles -------------------------------------------------------------------
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setGridSize(CARD)          # ajusté par _set_view
        self.list.setSpacing(0)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.delegate = CardDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        style.name(self.list, tr("Liste des bobines"), tr("Double-clic pour modifier, Suppr pour supprimer"))
        # --- états vides ---------------------------------------------------------------------------
        self.empty = QWidget()
        el = QVBoxLayout(self.empty)
        el.addStretch(1)
        self.empty_label = QLabel(empty_text())
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setProperty("role", "section")
        el.addWidget(self.empty_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.empty_add = QPushButton(tr("Ajouter une bobine…"))
        self.empty_add.setProperty("role", "primary")
        self.empty_inf = QPushButton(tr("Importer depuis mes fichiers .INF…"))
        self.empty_json = QPushButton(tr("Importer un fichier JSON…"))
        for b in (self.empty_add, self.empty_inf, self.empty_json):
            row.addWidget(b)
        row.addStretch(1)
        el.addLayout(row)
        el.addStretch(1)
        self.nomatch = QLabel(tr("Aucune bobine ne correspond à ces critères."))
        self.nomatch.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.nomatch.setProperty("role", "section")
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list)        # 0
        self.stack.addWidget(self.empty)       # 1 : collection vide
        self.stack.addWidget(self.nomatch)     # 2 : filtre sans résultat
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(8)
        self.title = QLabel(title_text())
        self.title.setProperty("role", "title")
        sub = style.secondary_label(tr("Collection commune à toutes vos bibliothèques. Les bobines servent à choisir "
                                       "les couleurs des motifs au moment de l'envoi vers la machine."))
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.quick)          # « Ajout rapide » aligné à droite du titre
        lay.addLayout(head)
        lay.addWidget(sub)
        lay.addWidget(self.stack, 1)
        # --- liens -----------------------------------------------------------------------------------
        self.search.textChanged.connect(lambda _t: self.refresh())
        self.brand_box.currentIndexChanged.connect(lambda _i: self.refresh())
        for cb in (self.brand_box, self.sort_box, self.quick_brand):
            cb.fitted.connect(self._relayout_top)
        self.sort_box.currentIndexChanged.connect(self._sort_chosen)
        self.sort_box.currentIndexChanged.connect(lambda _i: self._sort_named())
        self.add_btn.clicked.connect(lambda: self._add_clicked())
        self.empty_add.clicked.connect(lambda: self._add_clicked())
        self.empty_inf.clicked.connect(lambda: self.import_inf())
        self.empty_json.clicked.connect(lambda: self.import_json())
        self.quick.submitted.connect(self.quick_add)
        self.quick_code.textEdited.connect(lambda _t: self._say_quick(""))
        self.quick_brand.activated.connect(lambda _i: setattr(self, "_quick_picked", True))
        self.list.itemDoubleClicked.connect(lambda it: self.edit_spool(it.data(ROLE_ID)))
        self.list.itemSelectionChanged.connect(self._sync_buttons)
        self.list.itemSelectionChanged.connect(self._emit_selection)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self._shown_ids: list[str] = []
        self._importing = False
        self._quick_picked = False          # marque d'ajout rapide choisie à la main (sinon : réglage)
        self._fill_quick_brands()
        self.set_tokens(tokens_for(self))
        self.sync_texture()
        sq = ctx.settings.get(KEY_SQ, SQ_DEFAULT)
        self.size_slider.blockSignals(True)
        self.size_slider.setValue(max(SQ_MIN, min(SQ_MAX, int(sq) if isinstance(sq, (int, float)) else SQ_DEFAULT)))
        self.size_slider.blockSignals(False)
        self.delegate.sq = self.size_slider.value()
        saved_view = ctx.settings.get(KEY_VIEW, VIEW_RECTS)
        self._set_view(saved_view if saved_view in self.view_btns else VIEW_RECTS, save=False)
        self.refresh()

    @staticmethod
    def _icon_menu_btn(icon: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setProperty("icon_name", icon)
        b.setProperty("role", "framed")
        b.setFixedSize(30, 30)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setToolTip(tip)
        style.name(b, tip)
        return b

    # --- accès ----------------------------------------------------------------------------------------
    @property
    def store(self) -> spools.SpoolStore:
        return spools.get_store()

    def _db(self):
        return getattr(self._ctx, "db", None)

    def _warn_skipped(self, skipped: list[str], what: str) -> None:
        if skipped:
            dialogs.notify(self, tr("Bibliothèques indisponibles"),
                           tr("{what} n'a pas pu être fait dans : {libraries}.", what=what, libraries=", ".join(skipped)),
                           tr("Ces bibliothèques sont absentes ou verrouillées ; leurs attributions ne sont pas modifiées."))

    def selected_ids(self) -> list[str]:
        return [it.data(ROLE_ID) for it in self.list.selectedItems()]

    # --- affichage -------------------------------------------------------------------------------------
    def set_search(self, text: str) -> None:
        self.search.setText(text)

    def refresh(self) -> None:
        store = self.store
        total = len(store)
        brand_key = self.brand_box.currentData()
        self.brand_box.blockSignals(True)
        self.brand_box.clear()
        self.brand_box.addItem(tr("Toutes les marques"), ALL_BRANDS)
        for b in store.brands():
            self.brand_box.addItem(b, b)
        if any(not s.brand for s in store.list()):
            self.brand_box.addItem(tr("Sans marque"), NO_BRAND)
        i = self.brand_box.findData(brand_key)
        self.brand_box.setCurrentIndex(i if i >= 0 else 0)
        self.brand_box.blockSignals(False)
        self.brand_box.fit()
        key = self.brand_box.currentData()
        brand = None if key in (ALL_BRANDS, None) else ("" if key == NO_BRAND else key)
        items = sort_spools(store.list(self.search.text() or None, brand), self.sort_box.currentData())
        keep = set(self.selected_ids())
        self.list.blockSignals(True)
        self.list.clear()
        self.delegate.spools = {s.id: s for s in items}
        for s in items:
            it = QListWidgetItem()
            it.setData(ROLE_ID, s.id)
            it.setSizeHint(self._cell())
            it.setToolTip("\n".join(x for x in (s.label, s.hex, s.note) if x))
            head = " ".join(v for v in (s.brand, s.ref, s.name) if v)
            it.setData(Qt.ItemDataRole.AccessibleTextRole,
                       ", ".join(v for v in (head, s.hex, "favorite" if s.favorite else "") if v))
            if s.note:
                it.setData(Qt.ItemDataRole.AccessibleDescriptionRole, s.note)
            self.list.addItem(it)
            if s.id in keep:
                it.setSelected(True)
        if items and not self.list.selectedItems() and not self._importing:      # jamais « rien » : première ajoutée
            first = store.first_added(items)
            self.list.item(self._shown_index(items, first.id)).setSelected(True)
        self.list.blockSignals(False)
        self._shown_ids = [s.id for s in items]
        self.stack.setCurrentIndex(1 if total == 0 else (0 if items else 2))
        self._update_title(total)
        self._total = total                   # collection vide : les boutons de l'état vide suffisent
        self._sync_header_visibility()
        if self._importing:
            self._sync_buttons()
            return
        self._emit_selection()
        self.act_export_all.setEnabled(total > 0)
        self._sync_buttons()

    def _update_title(self, total: int | None = None) -> None:
        """« Bobines (N) » : N = taille de la collection (pas des résultats filtrés)."""
        n = len(self.store) if total is None else total
        self.title.setText(f"{title_text()} ({n})" + (tr(" · import en cours…") if self._importing else ""))
        style.name(self.title, tr("{title}, {n}", title=title_text(), n=n))

    def _cell(self) -> QSize:
        return square_cell(self.delegate.sq) if self.delegate.mode == VIEW_SQUARES else CARD

    def _set_square(self, side: int) -> None:
        self.delegate.sq = int(side)
        self.size_out.setEnabled(side > SQ_MIN)
        self.size_in.setEnabled(side < SQ_MAX)
        self._ctx.settings.set(KEY_SQ, int(side))
        if self.delegate.mode == VIEW_SQUARES:
            self._set_view(VIEW_SQUARES, save=False)

    def view_mode(self) -> str:
        return self.delegate.mode

    def _set_view(self, mode: str, save: bool = True) -> None:
        """Carrés / Rectangles : même liste, mêmes données (sélection, menu, double-clic inchangés)."""
        self.delegate.mode = mode
        self.view_btns[mode].setChecked(True)
        self._sync_size_ctl()
        self._relayout_top()
        cell = self._cell()
        self.list.setGridSize(cell)
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(cell)
        self.list.doItemsLayout()
        self.list.viewport().update()
        if save:
            self._ctx.settings.set(KEY_VIEW, mode)

    @staticmethod
    def _shown_index(items: list[spools.Spool], spool_id: str) -> int:
        return next(i for i, s in enumerate(items) if s.id == spool_id)

    def _emit_selection(self) -> None:
        ids = self.selected_ids()
        self.spool_selected.emit(ids[0] if len(ids) == 1 else None)

    def select_spool(self, spool_id: str) -> bool:
        """Sélectionne (seule) la carte de la bobine ; lève le filtre de marque si elle est masquée."""
        if spool_id not in self._shown_ids and self.brand_box.currentIndex() > 0:
            self.brand_box.setCurrentIndex(0)           # refresh() via le signal
        if spool_id not in self._shown_ids:
            return False
        self.list.clearSelection()
        it = self.list.item(self._shown_ids.index(spool_id))
        it.setSelected(True)
        self.list.scrollToItem(it)
        return True

    def _fill_quick_brands(self) -> None:
        cur = self.quick_brand.currentData() if self._quick_picked else None
        want = cur or nuancier.default_brand(self._ctx.settings.get(nuancier.KEY_DEFAULT_BRAND))
        self.quick.set_brands([name for name, _p in nuancier.available_brands()], want)

    def _say_quick(self, text: str, error: bool = False) -> None:
        """Retour bref sous le contrôle d'ajout rapide ; effacé à la saisie suivante."""
        self.quick_msg.setText(text)
        if not text:
            self.quick_msg.hide()
            return
        self.quick_msg.setProperty("error", "true" if error else "false")
        self.quick_msg.style().unpolish(self.quick_msg)
        self.quick_msg.style().polish(self.quick_msg)
        self.quick_msg.setToolTip(text)
        self.quick_msg.adjustSize()
        self._place_quick_msg()
        self.quick_msg.show()
        self.quick_msg.raise_()

    def _place_quick_msg(self) -> None:
        if not self.quick_msg.text():
            return
        g = self.quick.mapTo(self, self.quick.rect().bottomRight())
        self.quick_msg.move(max(0, g.x() - self.quick_msg.width() - 5), g.y() + 2)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout_top()
        self._place_quick_msg()

    def _sort_named(self) -> None:
        label = self.sort_box.currentText().lower()
        self.sort_box.setToolTip(tr("Trier par {label}", label=label))
        style.name(self.sort_box, tr("Trier par {label}", label=label))

    def _set_add_form(self, form: int) -> None:
        fm = self.add_btn.fontMetrics()
        text = (tr("Ajouter une bobine…"), tr("Ajouter"), "")[form]
        self.add_btn.setText(text)
        self.add_btn.setFixedWidth(fm.horizontalAdvance(text) + (40, 60, 34)[form])
        self.add_btn.setToolTip(tr("Ajouter une bobine…") if form else "")
        self._add_form = form
        self._sync_add_icon()

    def _sync_add_icon(self) -> None:
        if self._tokens is not None and self._add_form:
            self.add_btn.setIcon(QIcon(icons.pixmap("plus", self._tokens.selection_text, 14)))      # sur fond primaire
        else:
            self.add_btn.setIcon(QIcon())

    def _sync_size_ctl(self) -> None:
        """Taille des carrés : en vue Carrés seulement, et pas quand l'en-tête est compacté."""
        self.size_ctl.setVisible(self.view_mode() == VIEW_SQUARES and self._level < 3)

    def _sync_header_visibility(self) -> None:
        has, wide = self._total > 0, self._level < 5
        for w in (self.brand_box, self.sort_box, self.quick, self.add_btn):
            w.setVisible(has)
        self.texture_btn.setVisible(has and wide)
        for w in (self.import_btn, self.export_btn, self.view_group):
            w.setVisible(wide)
        self.more_btn.setVisible(not wide)
        self._sync_size_ctl()

    def _sync_more_menu(self) -> None:
        self.act_texture.setChecked(self.texture_btn.isChecked())
        self.act_texture.setVisible(self._total > 0)
        for m, a in self.view_acts.items():
            a.setChecked(self.view_mode() == m)

    def _relayout_top(self) -> None:
        """Compacte l'en-tête (c'est lui qui s'adapte, jamais les panneaux) : « Ajouter une bobine… » en forme courte
        puis en icône, marque et tri plafonnés (niveau 3), curseur de taille retiré (4), enfin Texture / Importer / Exporter / vue
        regroupés dans un menu « … ». La recherche garde SEARCH_MIN px tant que possible, PAGE_TEXT_MIN au pire."""
        if getattr(self, "_relaying", False) or not hasattr(self, "more_btn"):
            return
        self._relaying = True
        try:
            fm = self.add_btn.fontMetrics()
            adds = (fm.horizontalAdvance(tr("Ajouter une bobine…")) + 40, fm.horizontalAdvance(tr("Ajouter")) + 60, 34)
            fb = self.window().findChild(FilterBar) if self._installed else None
            total_w = (fb.width() if fb is not None else self.width()) or 10_000
            gap = 6 if total_w < 520 else 8
            fixed = style.CENTER_CONTENT_X + 16 + 2 * HEADER_BTN + 4 * gap

            def tools(level: int, form: int) -> int:
                caps = CAPS.get(level, (None, None))
                wb = self.brand_box.natural_width() if caps[0] is None else min(self.brand_box.natural_width(), caps[0])
                ws = self.sort_box.natural_width() if caps[1] is None else min(self.sort_box.natural_width(), caps[1])
                left = [wb, ws] + ([57] if level < 5 else [])
                if level < 5:
                    view = self.view_seg.sizeHint().width()
                    if level < 4 and self.view_mode() == VIEW_SQUARES:
                        view += ROW_GAP + self.size_ctl.sizeHint().width()
                    right = [adds[form], 30, 30, view]
                else:
                    right = [adds[2], 30]
                return sum(left) + sum(right) + ROW_GAP * (len(left) + len(right) - 2)

            def find():
                for level, form in ((0, 0), (0, 1), (0, 2), (3, 2), (4, 2)):
                    if fixed + tools(level, form) + SEARCH_MIN <= total_w:
                        return level, form
                return 5, 2

            level, form = find()
            caps = CAPS.get(level, (None, None))
            self.brand_box.set_cap(caps[0])
            self.sort_box.set_cap(caps[1])
            if level != self._level:
                self._level = level
                self._sync_header_visibility()
            if form != self._add_form:
                self._set_add_form(form)
        finally:
            self._relaying = False

    def quick_add(self) -> None:
        """Entrée / « + » : ajoute la couleur du nuancier de la marque ; le focus reste au champ."""
        code, brand = self.quick_code.text().strip(), self.quick_brand.currentData() or ""
        if not code:
            return
        color = nuancier.find_color(brand, code)
        if color is None:
            self.quick.shake()
            self._say_quick(tr("Code inconnu"), error=True)
            return
        known = self.store.find_duplicate(brand, color["code"])
        if known is None:
            try:
                known = self.store.add(rgb=spools.parse_color(color["hex"]), brand=brand, ref=color["code"],
                                       name=color["name"], qty=1)
            except SpoolError as exc:
                self.quick.shake()
                self._say_quick(str(exc), error=True)
                return
            self.message.emit(tr("{brand} {code} ajoutée à vos bobines", brand=brand, code=color['code']))
            self._say_quick("")
            self.quick.success()
            self._changed()
        else:
            self._say_quick(tr("Déjà dans vos bobines"))
        self.quick_code.clear()
        self.quick_code.setFocus()
        self.select_spool(known.id)

    def _sync_buttons(self) -> None:
        total = len(self.store)
        self.export_btn.setEnabled(total > 0)
        self.act_export_sel.setEnabled(bool(self.list.selectedItems()))

    def sync_texture(self) -> None:
        """Relit le réglage partagé avec le nuancier (le volet n'émet pas de signal pour la texture)."""
        on = bool(self._ctx.settings.get(KEY_TEXTURE, True))
        self.texture_btn.blockSignals(True)
        self.texture_btn.setChecked(on)
        self.texture_btn.blockSignals(False)
        self.act_texture.setChecked(on)
        self.delegate.textured = on
        self.list.viewport().update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._fill_quick_brands()
        self.sync_texture()
        if not self._installed:             # branche les outils sur l'en-tête de la fenêtre (une seule fois)
            fb = self.window().findChild(FilterBar)
            if fb is not None:
                fb.set_page_tools(self.header_left, self.header_right)
                self._installed = True
        self._relayout_top()

    def _texture_toggled(self, on: bool) -> None:
        self._ctx.settings.set(KEY_TEXTURE, on)
        self.delegate.textured = on
        self.list.viewport().update()
        self._emit_selection()                  # la fiche de la bobine suit le réglage de texture

    def _sort_chosen(self, _i: int) -> None:
        self._ctx.settings.set(KEY_SORT, self.sort_box.currentData())
        self.refresh()

    def _changed(self) -> None:
        self.refresh()
        self.changed.emit()

    def set_tokens(self, t) -> None:
        for b in (self.import_btn, self.export_btn, self.more_btn):
            b.setIcon(icons.icon(b.property("icon_name"), t, 18))
        for b in self.view_btns.values():
            b.setIcon(icons.icon(b.property("icon_name"), t, 16))
        self._tokens = t
        self._sync_add_icon()
        for i in range(self.sort_box.count()):
            self.sort_box.setItemIcon(i, icons.icon("sort", t, 16))
        self.sort_box.fit()
        self.brand_box.fit()
        self.quick.set_tokens(t)
        self.list.viewport().update()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.list.hasFocus() and self.selected_ids():
            self.delete_spools(self.selected_ids())
            return
        super().keyPressEvent(e)

    # --- ajout / modification --------------------------------------------------------------------------
    def _add_clicked(self) -> None:
        """« Ajouter une bobine… » : ouvre le tiroir (« Nuancier »), la fenêtre principale le montre."""
        self.open_chart_requested.emit()

    def edit_spool(self, spool_id: str | None) -> spools.Spool | None:
        sp = self.store.get(spool_id)
        if sp is None:
            return None
        dlg = SpoolEditDialog(self.store.brands(), sp, self)
        if dlg.exec() != SpoolEditDialog.DialogCode.Accepted:
            return None
        try:
            new = self.store.update(sp.id, **dlg.values())
        except SpoolError as exc:
            dialogs.notify(self, tr("Bobine non modifiée"), str(exc))
            return None
        self.message.emit(tr("Bobine modifiée"))
        self._changed()
        return new

    def toggle_favorite(self, ids: list[str]) -> None:
        sps = [s for s in (self.store.get(i) for i in ids) if s]
        if not sps:
            return
        on = not all(s.favorite for s in sps)
        for s in sps:
            self.store.update(s.id, favorite=on)
        self._changed()

    # --- suppression -----------------------------------------------------------------------------------
    def delete_spools(self, ids: list[str]) -> int:
        """Supprime (avec confirmation) ; une bobine utilisée par des motifs peut être remplacée par une autre
        (attributions reportées avec `remap_spool`). Retourne le nombre de bobines supprimées."""
        store, db = self.store, self._db()
        sps = [s for s in (store.get(i) for i in dict.fromkeys(ids)) if s]
        if not sps:
            return 0
        used, skipped = spool_usage([s.id for s in sps], db)        # TOUTES les bibliothèques
        plain = [s for s in sps if not used[s.id].patterns]
        busy = [s for s in sps if used[s.id].patterns]
        if plain:
            text = (tr("Supprimer la bobine « {label} » ?", label=plain[0].label) if len(plain) == 1
                    else tr("Supprimer {n} bobines ?", n=len(plain)))
            if not dialogs.confirm(self, tr("Supprimer"), text, tr("Cette action est définitive."), tr("Supprimer")):
                return 0
        gone = {s.id for s in sps}
        removed = remapped = 0
        for s in plain:
            removed += bool(store.delete(s.id))
        for s in busy:
            others = [o for o in store.list() if o.id not in gone]
            dlg = ReplaceDialog(s, others, used[s.id].patterns, self, used[s.id].libraries)
            if dlg.exec() != ReplaceDialog.DialogCode.Accepted:
                continue
            new_id = dlg.replacement()
            if new_id:
                n, skip = remap_everywhere({s.id: new_id}, db)
                remapped += n
                skipped += [x for x in skip if x not in skipped]
            removed += bool(store.delete(s.id))
        if removed:
            self.message.emit(trn(removed, "{n} bobine supprimée", "{n} bobines supprimées")
                              + (tr(" · {mapped}", mapped=trn(remapped, "{n} attribution reportée", "{n} attributions reportées"))
                                 if remapped else ""))
            self._changed()
        self._warn_skipped(skipped, tr("La vérification ou le report des attributions"))
        return removed

    # --- import / export ---------------------------------------------------------------------------------
    def import_inf(self) -> spools.ImportReport | None:
        db = getattr(self._ctx, "db", None)
        if db is None:
            self.message.emit(tr("Aucune bibliothèque active : rien à importer"))
            return None
        colors = spools.collect_inf_colors(db)
        if not colors:
            self.message.emit(tr("Aucune couleur nommée trouvée dans les fichiers .INF de cette bibliothèque"))
            return None
        dlg = InfImportDialog(colors, self.store, self)
        if dlg.exec() != InfImportDialog.DialogCode.Accepted:
            return None
        chosen = dlg.selected()
        return self._run_import(lambda: self.store.import_from_inf(db, only=chosen), tr("Import .INF"), True)

    def import_json(self, path: str | None = None) -> spools.ImportReport | None:
        path = path or pick_json_open(self)
        if not path:
            return None
        return self._run_import(lambda: self.store.import_json(path), tr("Import JSON"), True)

    def _run_import(self, job, label: str, detail: bool) -> spools.ImportReport | None:
        """Exécute l'import en tâche de fond (l'interface reste réactive, indicateur « Import en cours… »).
        Sans exécuteur (contexte réduit) : import synchrone, rapport retourné."""
        runner = getattr(self._ctx, "runner", None)
        if runner is None:
            rep = job()
            self._import_done(rep, label, detail)
            return rep
        if self._importing:
            self.message.emit(tr("Un import est déjà en cours"))
            return None
        self._set_importing(True)
        w = runner.submit(lambda _tc: job(), on_result=lambda rep: self._import_done(rep, label, detail),
                          on_error=lambda *a: self._import_failed(label, str(a[-1]) if a else ""))
        if w is None:                                       # exécuteur fermé (arrêt de l'application)
            self._set_importing(False)
        return None

    def _set_importing(self, on: bool) -> None:
        self._importing = on
        for w in (self.import_btn, self.empty_inf, self.empty_json):
            w.setEnabled(not on)
        self.setCursor(Qt.CursorShape.BusyCursor if on else Qt.CursorShape.ArrowCursor)
        if on:
            self._update_title()
        else:
            self.refresh()

    def _import_failed(self, label: str, text: str) -> None:
        self._set_importing(False)
        self.message.emit(tr("{label} impossible", label=label))
        dialogs.notify(self, label, tr("{label} impossible.", label=label), text)

    def _import_done(self, rep: spools.ImportReport, label: str, detail: bool) -> None:
        if self._importing:
            self._set_importing(False)
        self.message.emit(tr("{label} : {summary}", label=label, summary=rep.summary()))
        if detail and (rep.errors or rep.color_conflicts):
            extra = ([tr("{ignored} : la couleur d'une bobine existante n'est jamais modifiée par un import.",
                         ignored=trn(rep.color_conflicts, "{n} couleur différente ignorée",
                                     "{n} couleurs différentes ignorées"))] if rep.color_conflicts else [])
            dialogs.notify(self, label, rep.summary(), "\n".join(extra + rep.errors[:12]))
        self._changed()

    def export_json(self, selection_only: bool = False, path: str | None = None) -> int | None:
        ids = self.selected_ids() if selection_only else None
        if selection_only and not ids:
            return None
        path = path or dialogs.pick_save_file(self, tr("Exporter les bobines"), "bobines.json",
                                              tr("Liste de bobines (*.json)"), "json")
        if not path:
            return None
        try:
            n = self.store.export_json(path, ids)
        except SpoolError as exc:
            dialogs.notify(self, tr("Export impossible"), str(exc))
            return None
        self.message.emit(trn(n, "{n} bobine exportée", "{n} bobines exportées"))
        return n

    # --- menu contextuel ---------------------------------------------------------------------------------
    def _context_menu(self, pos) -> None:
        self.build_menu().exec(self.list.viewport().mapToGlobal(pos))

    def build_menu(self) -> QMenu:
        ids = self.selected_ids()
        menu = QMenu(self)
        if ids:
            menu.addAction(tr("Modifier…"), lambda: self.edit_spool(ids[0])).setEnabled(len(ids) == 1)
            sps = [s for s in (self.store.get(i) for i in ids) if s]
            menu.addAction(tr("Retirer des favorites") if sps and all(s.favorite for s in sps) else tr("Marquer comme favorite"),
                           lambda: self.toggle_favorite(ids))
            menu.addAction(tr("Exporter la sélection en JSON…"), lambda: self.export_json(True))
            menu.addSeparator()
            menu.addAction(tr("Supprimer…"), lambda: self.delete_spools(ids))
        else:
            menu.addAction(tr("Ajouter une bobine…"), self._add_clicked)
        return menu
