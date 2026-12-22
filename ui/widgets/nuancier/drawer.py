"""Nuancier : volet en surimpression sur la colonne centrale (voile, glisse depuis le bas) et
tirette-carte au bas de la colonne. Liste en lignes ou grille de vignettes (même modèle), puces de teinte,
carte de détail, colonnes séparées par un QSplitter. Séquence d'ajout au stock : une seule poignée d'animation."""
from __future__ import annotations

from ui.theme.tokens import RADIUS_L
from ui.qt_safe import tolerant

from pathlib import Path

import shiboken6
from statistics import median
from typing import Callable

from PySide6.QtCore import (QAbstractListModel, QEasingCurve, QEvent, QModelIndex, QPoint, QPointF, QRectF, QSize,
                            Qt, Signal)
from PySide6.QtGui import QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QLineEdit, QListView,
                               QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout,
                               QWidget)

from core import nuancier, spools
from core.i18n import tr, trn
from core.nuancier import NuancierError
from core.textutil import fold_text
from ui import anim, popin, style
from ui.theme import icons, tokens as tk
from ui.widgets.empty_state import EmptyState
from ui.widgets.flow import FlowLayout
from ui.widgets.nuancier.detail import DetailPanel
from ui.widgets.nuancier.grid import (GAP as GRID_GAP, ROW, Fx, GridDelegate, GridView, badge_state, header_size,
                                      paint_header, paint_pill, paint_swatch)
from ui.widgets.nuancier.sheet import ColorSheetDialog
from ui.widgets.nuancier.split import NuancierSplit
from ui.widgets.toast import Toast

KEY_BRAND, KEY_TEXTURE, KEY_VIEW, KEY_SPLIT = "nuancier_brand", "nuancier_texture", "nuancier_view", "nuancier_split"
ADD_BRAND = "__add__"


def empty_title() -> str:
    return tr("Pas de collection de couleurs disponible, créer ?")


def title_text() -> str:
    return tr("Nuancier")


GAP = 12                    # bande de voile visible au-dessus du volet
RADIUS = RADIUS_L                 # volet : coins hauts
VEIL = 0.45
TAB_PEEK, TAB_LIFT = 40, 4                     # carte-tirette : partie visible, soulèvement au survol
ROW_H, SW = 44, 30
NARROW_INNER = 260                              # ligne plus étroite : pas de HEX, colonne du code réduite
ADD_MS, DEL_MS = 1100, 160                     # durée totale de la séquence d'ajout / de retrait
FLIGHT_AT, FLIGHT_END = 80, 500                # pastille volante : vol de 80 à 500 ms (arc de 48 px)
BADGE_AT = 500                                 # badge « ×n » et fond flash dès 500 ms
ENTER = QEasingCurve.Type.OutQuint             # la plus proche de cubic-bezier(0.23, 1, 0.32, 1)


def ease(ms: float, a: float, b: float, curve=ENTER) -> float:
    """Avancement d'une étape [a, b] (ms) de la séquence, courbe appliquée, borné à [0, 1]."""
    p = min(1.0, max(0.0, (ms - a) / (b - a)))
    return QEasingCurve(curve).valueForProgress(p)


def _arc(a: QPointF, b: QPointF, k: float) -> QPointF:
    """Point d'une courbe quadratique de a à b dont le sommet est 48 px au-dessus du milieu."""
    mid = (a + b) / 2
    c = QPointF(mid.x(), mid.y() - 96)
    u = 1 - k
    return QPointF(u * u * a.x() + 2 * u * k * c.x() + k * k * b.x(), u * u * a.y() + 2 * u * k * c.y() + k * k * b.y())


class _Model(QAbstractListModel):
    """Lignes affichées : ("h", clé, libellé, nombre) pour un en-tête de groupe, ("c", code) pour une couleur."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple] = []
        self.colors: dict[str, dict] = {}
        self.qty: dict[str, int] = {}

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.rows[index.row()]
        if role == ROW:
            return row
        if role == Qt.ItemDataRole.DisplayRole:
            return row[2] if row[0] == "h" else f"{row[1]} {self.colors[row[1]]['name']}"
        return None

    def flags(self, index) -> Qt.ItemFlag:
        if self.rows[index.row()][0] == "h":
            return Qt.ItemFlag.NoItemFlags                    # en-tête : ni survol ni sélection
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def set_rows(self, rows: list[tuple]) -> None:
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def refresh(self) -> None:
        if self.rows:
            self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1))


class _Delegate(QStyledItemDelegate):
    """Liste : une ligne par couleur (pastille, code, nom, HEX, badge « ×n »)."""

    def __init__(self, view: QListView, fx: Fx) -> None:
        super().__init__(view)
        self.view, self.fx = view, fx
        self.t = tk.JOUR
        self.textured = True

    def sizeHint(self, option, index) -> QSize:
        w = self.view.viewport().width()
        if index.data(ROW)[0] == "h":
            return header_size(index, w)
        return QSize(max(0, (w - 3 * GRID_GAP) // 2 - 1), ROW_H)       # toujours 2 colonnes (nom élidé, HEX masqué si étroit)

    def swatch_rect(self, r: QRectF) -> QRectF:
        inner = QRectF(r).adjusted(4, 2, -4, -2)
        return QRectF(inner.left() + 8, inner.center().y() - SW / 2, SW, SW)

    def paint(self, p: QPainter, option, index) -> None:
        row, t = index.data(ROW), self.t
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if row[0] == "h":
            paint_header(p, option, index, t, f"{row[2]} · {row[3]}")
            p.restore()
            return
        model, code = index.model(), row[1]
        c = model.colors[code]
        inner = QRectF(option.rect).adjusted(4, 2, -4, -2)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        fl = self.fx.flash.get(code)
        if fl is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.mix(t.success_soft, t.left_a, fl))
            p.drawRoundedRect(inner, 12, 12)
        if sel or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(tk.qcolor(t.soft if sel else t.hover))
            p.drawRoundedRect(inner, 12, 12)
        sw = self.swatch_rect(option.rect)
        paint_swatch(p, sw, c["hex"], self.textured, t, 7)
        bold = QFont(option.font)
        bold.setWeight(QFont.Weight.DemiBold)
        small = QFont(option.font)
        small.setPointSizeF(max(8.0, small.pointSizeF() - 1))
        right = inner.right() - 12
        p.setFont(small)
        p.setPen(tk.qcolor(t.text2))
        narrow = inner.width() < NARROW_INNER
        if not narrow:
            hex_w = p.fontMetrics().horizontalAdvance("#MMMMMM")
            p.drawText(QRectF(right - hex_w, inner.top(), hex_w, inner.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, c["hex"])
            right -= hex_w + 8
        cw = 46 if narrow else 56
        qty, scale = badge_state(self.fx, model, code)
        if qty:
            p.setFont(bold)
            txt = f"×{qty}"
            bw = p.fontMetrics().horizontalAdvance(txt) + 14
            paint_pill(p, QRectF(right - bw, inner.center().y() - 9, bw, 18), txt, t, scale)
            right -= bw + 8
        x = sw.right() + 10
        p.setFont(bold)
        p.setPen(tk.qcolor(t.accent if sel else t.text))
        p.drawText(QRectF(x, inner.top(), cw, inner.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   row[1])
        p.setFont(option.font)
        p.setPen(tk.qcolor(t.text))
        name = p.fontMetrics().elidedText(c["name"], Qt.TextElideMode.ElideRight, max(0, int(right - x - cw)))
        p.drawText(QRectF(x + cw, inner.top(), max(0, right - x - cw), inner.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        p.restore()


class _Panel(QWidget):
    """Volet : fond arrondi en haut (coins de 20 px), bas coupé par le bord de la colonne."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.t = tk.JOUR

    def mousePressEvent(self, e) -> None:
        e.accept()                                            # ne remonte pas au voile (qui se fermerait)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, RADIUS * 2), RADIUS, RADIUS)
        p.setPen(QPen(tk.qcolor(self.t.border), 1.0))
        p.setBrush(tk.qcolor(self.t.left_a))
        p.drawPath(path)


class _Overlay(QWidget):
    """Calque transparent au-dessus du volet : la pastille volante est peinte ici, pas déplacée comme sous-widget."""

    def __init__(self, owner: "NuancierDrawer") -> None:
        super().__init__(owner)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e) -> None:
        if self.owner._flight is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = self.owner._flight
        p.setOpacity(f["alpha"])
        p.translate(f["pos"])
        p.scale(f["scale"], f["scale"])
        path = QPainterPath()
        path.addRoundedRect(QRectF(-11, -11, 22, 22), 6, 6)           # pastille 22 px, en teinte de la couleur
        p.fillPath(path, tk.qcolor(f["hex"]))
        p.end()


class _Veil(QWidget):
    """Voile peint sous le drawer ; il capte la souris : rien de ce qu'il recouvre n'est cliquable ni survolable
    (un clic dessus ferme le tiroir, via le filtre du drawer, sans atteindre le bouton dessous)."""

    def __init__(self, owner: "NuancierDrawer", host: QWidget) -> None:
        super().__init__(host)
        self.owner = owner
        self.hide()

    def mousePressEvent(self, e) -> None:
        e.accept()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), tk.alpha(self.owner._t.shadow, VEIL * self.owner._p))
        p.end()


class NuancierDrawer(QWidget):
    """Voile + volet, enfant de `host` (colonne centrale), sous l'en-tête `header`. Hors de tout layout."""
    changed = Signal()                  # le stock a changé
    message = Signal(str)               # retour utilisateur bref (toast)

    def __init__(self, ctx, host: QWidget, header: QWidget) -> None:
        super().__init__(host)
        self._ctx = ctx
        self._host, self._header = host, header
        self._root = host                               # parent réel du volet (span_window : racine de la fenêtre)
        self.setObjectName("NuancierDrawer")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.brand: dict | None = None
        self.tiles: dict[str, int] = {}                 # codes affichés -> ligne du modèle
        self._colors: dict[str, dict] = {}
        self._groups: list[tuple[str, int, QToolButton]] = []     # clé, ligne d'en-tête, puce
        self._by_group: dict[str, list[str]] = {}
        self._header_row: dict[str, int] = {}
        self._selected: str | None = None
        self._prev_brand = -1
        self._open = False
        self._available = True                          # False : tiroir et tirette masqués (hors page « Couleurs »)
        self._p = 0.0                                   # progression d'ouverture (0 fermé, 1 ouvert)
        self._anim = None
        self._t = tk.JOUR
        self._fx = Fx()                                 # retouches transitoires partagées avec les délégués
        self._motion = None                             # poignée unique de la séquence d'ajout / retrait
        self._flight: dict | None = None                # pastille volante en cours (None hors vol)
        self._lift, self._lift_anim = 0.0, None         # soulèvement de la tirette au survol
        self._none_act: Callable[[], None] = lambda: None
        self.textured = bool(ctx.settings.get(KEY_TEXTURE, True))

        # --- tirette-carte (pleine largeur, dépasse du bas de la colonne) --------------------------------
        self.tab = QToolButton(host)
        self.tab.setProperty("role", "drawertab")
        self.tab.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self.tab, title_text(), tr("Ouvrir le nuancier de couleurs"))
        shadow = QGraphicsDropShadowEffect(self.tab)
        shadow.setBlurRadius(18)
        shadow.setOffset(0, -3)
        shadow.setColor(tk.alpha(self._t.shadow, 0.35 if self._t.dark else 0.20))
        self._tab_shadow = shadow
        self.tab.setGraphicsEffect(shadow)
        self.tab.clicked.connect(lambda: self.set_open(True))
        self.tab.installEventFilter(self)
        self._tab_icon = QLabel(self.tab)
        self._tab_title = QLabel(title_text(), self.tab)
        self._tab_title.setProperty("role", "tabTitle")
        self._tab_count = QLabel(self.tab)
        self._tab_count.setProperty("role", "secondary")
        self._tab_chev = QLabel(self.tab)
        for w in (self._tab_icon, self._tab_title, self._tab_count, self._tab_chev):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        # --- volet ---------------------------------------------------------------------------------
        self.panel = _Panel(self)
        self._veil = _Veil(self, host)
        self._side_veils: list[_Veil] = []              # voiles des panneaux latéraux (veil_also)
        self.title_icon = QLabel()
        self.title = QLabel(title_text())
        self.title.setProperty("role", "drawerTitle")
        self.close_btn = QToolButton()
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(self.close_btn, tr("Fermer le nuancier"))
        self.close_btn.clicked.connect(lambda: self.set_open(False))
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.title_icon)
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.close_btn)

        # --- page vide -----------------------------------------------------------------------------
        self.empty = EmptyState(("palette", "spool", "palette"), "no-spools")
        self.empty.title.setText(empty_title())
        self.empty.title.setWordWrap(False)  # titre long : le retour à la ligne centré le rognait
        self.empty.subtitle.hide()
        self.empty.label.hide()
        self.empty.button.setText(tr("Créer"))
        style.name(self.empty.button, tr("Créer la collection de couleurs"))
        self.empty.button.clicked.connect(self.create_default)

        # --- page principale -----------------------------------------------------------------------
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Rechercher un numéro ou un nom"))
        self.search.setClearButtonEnabled(True)
        self._search_icon = self.search.addAction(QIcon(), QLineEdit.ActionPosition.LeadingPosition)
        style.name(self.search, tr("Rechercher une couleur du nuancier"))
        for b in self.search.findChildren(QToolButton):
            style.name(b, tr("Effacer le champ"))
        self.search.textChanged.connect(self._apply_filter)
        self.brand_box = QComboBox()
        self.brand_box.setMaximumWidth(240)               # la recherche garde la place (texte d'aide lisible)
        self.brand_box.setMaxVisibleItems(14)            # une vingtaine de marques : liste déroulante défilante
        style.name(self.brand_box, tr("Marque du nuancier"))
        self.brand_box.currentIndexChanged.connect(self._brand_picked)
        self.stock_btn = QToolButton()
        self.stock_btn.setText(tr("Dans mon stock"))
        self.stock_btn.setCheckable(True)
        self.stock_btn.setProperty("role", "framed")
        self.stock_btn.setFixedHeight(30)
        style.name(self.stock_btn, tr("Afficher seulement les couleurs de mes bobines"))
        self.stock_btn.toggled.connect(self._apply_filter)
        self.texture_btn = QToolButton()
        self.texture_btn.setText(tr("Texture"))
        self.texture_btn.setCheckable(True)
        self.texture_btn.setChecked(self.textured)
        self.texture_btn.setProperty("role", "framed")
        self.texture_btn.setFixedHeight(30)
        style.name(self.texture_btn, tr("Afficher la texture des fils"))
        self.texture_btn.toggled.connect(self._texture_toggled)
        for b in (self.stock_btn, self.texture_btn):
            b.setMinimumWidth(b.sizeHint().width() + 20)
        self._seg = QFrame()                             # commutateur Liste / Grille
        self._seg.setProperty("role", "viewswitch")
        self._seg.setFixedHeight(30)
        self._seg_list, self._seg_grid = QToolButton(self._seg), QToolButton(self._seg)
        for b, name, label in ((self._seg_list, "list", tr("Affichage en liste")),
                               (self._seg_grid, "grid", tr("Affichage en grille"))):
            b.setProperty("role", "viewbtn")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedSize(30, 26)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            style.name(b, label)
        self._seg_list.clicked.connect(lambda: self._set_view("list"))
        self._seg_grid.clicked.connect(lambda: self._set_view("grid"))
        segl = QHBoxLayout(self._seg)
        segl.setContentsMargins(1, 1, 1, 1)
        segl.setSpacing(2)
        segl.addWidget(self._seg_list)
        segl.addWidget(self._seg_grid)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(self.search, 1)
        head.addWidget(self.brand_box)
        head.addWidget(self.stock_btn)
        head.addWidget(self.texture_btn)
        head.addWidget(self._seg)

        self.anchor_box = QWidget()                       # puces de teinte : à la ligne, jamais de défilement
        self.anchor_row = FlowLayout(self.anchor_box, 6)

        self.model = _Model()
        self.view = GridView()                            # même flux que la grille : 2 colonnes alignées
        self.view.setObjectName("NuancierList")
        self.view.setModel(self.model)
        self.delegate = _Delegate(self.view, self._fx)
        self.delegate.textured = self.textured
        self.view.setItemDelegate(self.delegate)
        style.name(self.view, tr("Couleurs du nuancier"))
        self.view.selectionModel().currentChanged.connect(self._row_picked)
        self.grid = GridView()
        self.grid.setModel(self.model)
        self.grid_delegate = GridDelegate(self.grid, self._fx)
        self.grid_delegate.textured = self.textured
        self.grid.setItemDelegate(self.grid_delegate)
        style.name(self.grid, tr("Couleurs du nuancier en grille"))
        self.grid.selectionModel().currentChanged.connect(self._row_picked)
        self.lists = QStackedWidget()
        self.lists.addWidget(self.view)
        self.lists.addWidget(self.grid)
        self.none = QWidget()                             # « aucun résultat » : en tête, centré, marge de 32 px
        nl = QVBoxLayout(self.none)
        nl.setContentsMargins(0, 32, 0, 0)
        nl.setSpacing(8)
        nl.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.none_msg = QLabel()
        self.none_msg.setProperty("role", "emptyText")
        self.none_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.none_msg.setWordWrap(True)
        self.none_btn = QPushButton()
        self.none_btn.setProperty("role", "link")
        style.name(self.none_btn, tr("Aucun lien"))
        self.none_btn.clicked.connect(lambda: self._none_act())
        nl.addWidget(self.none_msg)
        nl.addWidget(self.none_btn, 0, Qt.AlignmentFlag.AlignCenter)
        self.none.hide()
        left = QWidget()
        left.setMinimumWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        ll.addWidget(self.none)
        ll.addWidget(self.lists, 1)
        self.detail = DetailPanel(ctx)
        self.detail.setMinimumWidth(300)
        self.detail.stock_changed.connect(self._stock_changed)
        self.detail.copied.connect(lambda code: self.message.emit(tr("Référence {code} copiée", code=code)))
        self.detail.sheet_requested.connect(lambda: self.open_sheet().exec())
        self.cols = NuancierSplit(first_min=340, second_min=300, ratio=0.6)
        self.cols.saved = ctx.settings.get(KEY_SPLIT)
        self.cols.addWidget(left)
        self.cols.addWidget(self.detail)
        self.cols.layout_saved.connect(lambda sizes: ctx.settings.set(KEY_SPLIT, sizes))
        split_page = QWidget()
        sl = QVBoxLayout(split_page)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(16)
        sl.addLayout(head)
        sl.addWidget(self.anchor_box)
        sl.addWidget(self.cols, 1)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(split_page)
        self.split_page = split_page
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(24, 20, 24, 20)
        pl.setSpacing(16)
        pl.addLayout(top)
        pl.addWidget(self.stack, 1)
        self.toast = Toast(self.panel)                  # le toast principal serait caché sous le volet
        self._fx_layer = _Overlay(self)                 # en dernier : au-dessus du volet

        host.installEventFilter(self)
        header.installEventFilter(self)
        self.hide()
        self._layout()
        self.set_tokens(tk.JOUR)
        self._set_view(ctx.settings.get(KEY_VIEW, "grid"), save=False)   # grille par défaut
        self.reload(ctx.settings.get(KEY_BRAND))
        self._refresh_tab()

    # --- ouverture --------------------------------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self._open

    def span_window(self, root: QWidget) -> None:
        """Ancre le volet à `root` (ancêtre de la colonne, pas un QSplitter qui l'adopterait) : il s'étend jusqu'à son bord droit et recouvre le panneau droit."""
        self._root = root
        self.setParent(root)
        self.tab.setParent(root)                          # tirette fermée : même largeur que le volet ouvert
        root.installEventFilter(self)
        self._layout()

    def veil_also(self, *hosts: QWidget) -> None:
        """Étend le voile à des widgets hors colonne centrale (panneaux latéraux), qu'il couvre entièrement."""
        for h in hosts:
            self._side_veils.append(_Veil(self, h))
            h.installEventFilter(self)

    def _all_veils(self) -> list[_Veil]:
        return [self._veil, *self._side_veils]

    def set_open(self, on: bool) -> None:
        """Ouvre/ferme (glissement + voile en fondu ; instantané sans animation). Jamais mémorisé : démarre fermé."""
        if bool(on) and not self._available:
            return
        if bool(on) == self._open:
            return
        self._open = bool(on)
        anim.stop(self._anim)
        if on:
            anim.stop(self._lift_anim)
            self._lift = 0.0
        self._finish_motion()
        self._layout()
        app = QApplication.instance()
        if on:
            self.tab.hide()
            self._veil.show()
            self.show()
            for v in self._side_veils:
                v.setGeometry(v.parentWidget().rect())
                v.show()
                v.raise_()
            self.raise_()
            self.setFocus()
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
        self._anim = anim.value(self, self._p, 1.0 if on else 0.0, self._set_progress,
                                None if on else self._closed, anim.NORMAL)

    def _closed(self) -> None:
        if not self._open:
            self.hide()
            for v in self._all_veils():
                v.hide()
            self._lift = 0.0
            self._layout()
            if self._available:
                self.tab.show()
                self.tab.raise_()
                popin.raise_layers()                      # la tirette (enfant de la fenêtre) reste sous une popin

    def set_available(self, on: bool) -> None:
        """Le tiroir n'existe que sur la page « Bobines » : sinon fermé sans animation, tirette comprise."""
        self._available = bool(on)
        if on:
            self._layout()
            return
        if self._open:
            self._open = False
            QApplication.instance().removeEventFilter(self)
        anim.stop(self._anim)
        self._anim = None
        self._p = 0.0
        self._finish_motion()
        self.hide()
        for v in self._all_veils():
            v.hide()
        self.tab.hide()

    def _set_progress(self, v: float) -> None:
        self._p = float(v)
        self._place_panel()
        for v in self._all_veils():
            v.update()

    def _mappable(self) -> bool:
        """mapTo(r) exige que r soit un ancêtre VIVANT : sinon Qt remonte jusqu'à un parent nul et plante (SIGSEGV).
        Cas réels : animation de survol, rafraîchissement du stock ou filtre d'événements pendant la fermeture."""
        r = self._root
        return all(w is not None and shiboken6.isValid(w) for w in (self, r, self._host, self._header, self.tab)) \
            and all(w is r or r.isAncestorOf(w) for w in (self._host, self._header))

    def _layout(self) -> None:
        if not self._mappable():
            return
        h, r = self._host, self._root
        x = h.mapTo(r, QPoint(0, 0)).x()
        y = self._header.mapTo(r, QPoint(0, self._header.height())).y()
        self.setGeometry(x, y, max(0, r.width() - x), max(0, h.mapTo(r, QPoint(0, h.height())).y() - y))
        self._veil.setGeometry(h.rect())                   # toute la colonne, barre de recherche comprise
        self._place_panel()
        self._place_tab()
        if not self._open and self._p == 0.0 and self._available:
            self.tab.show()
            self.tab.raise_()
            popin.raise_layers()

    def _place_panel(self) -> None:
        h = max(0, self.height() - GAP)
        self.panel.setGeometry(0, GAP + round((1 - self._p) * h), self.width(), h)
        self.setMask(QRegion(self.panel.geometry()))      # le drawer ne couvre que le volet : le reste laisse passer les clics

    def _place_tab(self) -> None:
        """Carte de 40 px posée sur le bas de la colonne, aussi large que le volet ouvert (jusqu'au bord droit
        de la fenêtre après span_window) ; coins bas carrés (QSS), elle semble sortir du bord."""
        if not self._mappable():
            return
        h, r = self._host, self._root
        x = h.mapTo(r, QPoint(0, 0)).x()
        bottom = h.mapTo(r, QPoint(0, h.height())).y()
        lift = round(self._lift)
        self.tab.setGeometry(x, bottom - TAB_PEEK - lift, max(0, r.width() - x), TAB_PEEK + lift)
        w, cy = self.tab.width(), TAB_PEEK // 2
        self._tab_icon.setGeometry(style.CENTER_CONTENT_X, cy - 10, 20, 20)
        self._tab_title.adjustSize()
        self._tab_title.move(style.CENTER_CONTENT_X + 20 + 8, cy - self._tab_title.height() // 2)
        self._tab_chev.setGeometry(w - 24 - 16, cy - 8, 16, 16)
        self._tab_count.adjustSize()
        self._tab_count.move(self._tab_chev.x() - 12 - self._tab_count.width(), cy - self._tab_count.height() // 2)

    def _refresh_tab(self) -> None:
        items = spools.get_store().list()
        n, c = sum(s.qty for s in items), len(items)
        txt = tr("{colors} · {spools}", colors=trn(c, "{n} couleur", "{n} couleurs"),
                 spools=trn(n, "{n} bobine", "{n} bobines")) if c else ""
        self._tab_count.setText(txt)
        style.name(self.tab, title_text(), txt)
        self._place_tab()

    def _lift_to(self, v: float) -> None:
        anim.stop(self._lift_anim)
        self._lift_anim = anim.value(self, self._lift, v, self._set_lift, None, 160, QEasingCurve.Type.OutCubic)

    def _set_lift(self, v: float) -> None:
        self._lift = float(v)
        self._place_tab()

    @tolerant
    def eventFilter(self, obj, e) -> bool:
        if obj is self.tab:
            if e.type() == QEvent.Type.Enter:
                self._lift_to(TAB_LIFT)
            elif e.type() == QEvent.Type.Leave:
                self._lift_to(0)
        elif (e.type() == QEvent.Type.Resize and obj in (self._host, self._header, self._root)
              or e.type() == QEvent.Type.Move and obj is self._host):
            self._layout()
        elif e.type() == QEvent.Type.Resize and any(v.parentWidget() is obj for v in self._side_veils):
            for v in self._side_veils:
                if v.parentWidget() is obj:
                    v.setGeometry(obj.rect())
        elif self._open and e.type() == QEvent.Type.MouseButtonPress and self._outside(e):
            self.set_open(False)
            return True                                   # clic consommé : fermer ne déclenche jamais le bouton dessous
        return False

    def _outside(self, e) -> bool:
        """Clic hors volet/tirette, dans la même fenêtre, sans popup actif (QMenu, liste de combo...)."""
        if QApplication.activePopupWidget() is not None or not self.isVisible() or popin.active() is not None:
            return False                                  # popin ouverte (même fenêtre) : ses clics lui appartiennent
        g = e.globalPosition().toPoint()
        w = QApplication.widgetAt(g)
        if w is None or w.window() is not self.window():
            return False                                  # autre fenêtre / dialogue
        return not (self.panel.isAncestorOf(w) or w is self.panel or w is self.tab or self.tab.isAncestorOf(w))

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fx_layer.setGeometry(self.rect())

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.set_open(False)
        else:
            super().keyPressEvent(e)

    # --- marques ----------------------------------------------------------------------------------------
    def reload(self, select: str | None = None) -> None:
        """Relit les marques installées (triées) ; `select` = nom de marque ou chemin, sinon Madeira."""
        brands = nuancier.available_brands()
        box = self.brand_box
        box.blockSignals(True)
        box.clear()
        for name, path in brands:
            box.addItem(name, str(path))
        box.insertSeparator(box.count())
        box.addItem(tr("Ajouter une marque (.json)…"), ADD_BRAND)
        i = next((k for k in range(len(brands)) if select in (box.itemText(k), box.itemData(k))), None)
        if i is None:
            i = next((k for k, (name, _) in enumerate(brands) if name == "Madeira"), 0)
        box.setCurrentIndex(i)
        box.blockSignals(False)
        self._prev_brand = i
        if not brands:
            self.brand = None
            self.stack.setCurrentWidget(self.empty)
            return
        self._load(box.itemData(i))

    def _load(self, path: str) -> bool:
        try:
            brand = nuancier.load_brand(Path(path))
        except NuancierError as e:
            self.message.emit(str(e))
            return False
        self.brand = brand
        self._ctx.settings.set(KEY_BRAND, brand["brand"])
        self._build(brand)
        self.stack.setCurrentWidget(self.split_page)
        return True

    def _brand_picked(self, i: int) -> None:
        data = self.brand_box.itemData(i)
        if data == ADD_BRAND:
            self._import_brand()
        elif data is not None and i != self._prev_brand:
            if self._load(data):
                self._prev_brand = i
            else:
                self._restore_brand()

    def _restore_brand(self) -> None:
        self.brand_box.blockSignals(True)
        self.brand_box.setCurrentIndex(self._prev_brand)
        self.brand_box.blockSignals(False)

    def _import_brand(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, tr("Ajouter une marque"), "",
                                            tr("Nuancier (*.json);;Tous les fichiers (*)"))
        if not f:
            return self._restore_brand()
        try:
            dest = nuancier.import_brand(f)
        except NuancierError as e:
            self.message.emit(str(e))
            return self._restore_brand()
        self.reload(str(dest))
        self.message.emit(tr("Marque « {name} » ajoutée.", name=self.brand["brand"] if self.brand else dest.stem))

    def create_default(self) -> None:
        try:
            dest = nuancier.install_default()
        except NuancierError as e:
            self.message.emit(str(e))
            return
        self.reload(str(dest))

    # --- construction de la liste -------------------------------------------------------------------------
    def _build(self, brand: dict) -> None:
        while self.anchor_row.count():
            it = self.anchor_row.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._groups, self._by_group = [], {}
        self._colors = {c["code"]: c for c in brand["colors"]}
        self.model.colors = self._colors
        for c in brand["colors"]:
            self._by_group.setdefault(c["hue_group"], []).append(c["code"])
        for key, label in nuancier.hue_groups():
            codes = self._by_group.get(key)
            if not codes:
                continue
            a = QToolButton()
            a.setProperty("role", "huechip")
            a.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            a.setFixedHeight(28)
            a.setCursor(Qt.CursorShape.PointingHandCursor)
            a.setProperty("label", label)
            a.setProperty("dot", self._median_hex(codes))
            style.name(a, tr("Aller au groupe {label}", label=label))
            a.clicked.connect(lambda _=False, k=key: self.scroll_to(self._header_row[k]))
            self.anchor_row.addWidget(a)
            self._groups.append((key, 0, a))
        self._selected = None
        self.refresh_stock(rebuild=False)
        self._apply_filter()
        first = next(iter(self.tiles), None)
        if first:
            self.select(first)

    def _median_hex(self, codes: list[str]) -> str:
        rgb = [int(median(self._colors[c]["rgb"][i] for c in codes)) for i in range(3)]
        return "#%02x%02x%02x" % tuple(rgb)

    def _style_chips(self) -> None:
        t = self._t
        for key, _row, a in self._groups:
            shown = sum(1 for _ in self._visible_in(key))
            a.setText(f"{a.property('label')}  {shown}".replace("&", "&&"))   # « & » serait lu comme mnémonique
            px = QPixmap(12, 12)
            px.fill(Qt.GlobalColor.transparent)
            p = QPainter(px)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(tk.alpha(t.text2, 0.5), 1.0))
            p.setBrush(tk.qcolor(a.property("dot")))
            p.drawEllipse(QRectF(0.5, 0.5, 11, 11))
            p.end()
            a.setIcon(QIcon(px))
            a.setIconSize(QSize(12, 12))

    def _match(self, code: str, q: str) -> bool:
        c = self._colors[code]
        if self.stock_btn.isChecked() and not self.model.qty.get(code):
            return False
        return not q or q in fold_text(code) or q in fold_text(c["name"])

    def _visible_in(self, key: str):
        q = fold_text(self.search.text()).strip()
        return (c for c in self._by_group.get(key, ()) if self._match(c, q))

    def _apply_filter(self, *_a) -> None:
        rows: list[tuple] = []
        self.tiles, self._header_row = {}, {}
        groups = []
        for key, _r, chip in self._groups:
            codes = list(self._visible_in(key))
            if codes:
                self._header_row[key] = len(rows)
                rows.append(("h", key, dict(nuancier.hue_groups())[key], len(codes)))
                for c in codes:
                    self.tiles[c] = len(rows)
                    rows.append(("c", c))
            chip.setVisible(bool(codes))
            groups.append((key, self._header_row.get(key, 0), chip))
        self._groups = groups
        self.model.set_rows(rows)
        self._update_none()
        self._style_chips()
        self._sync_view()

    def _update_none(self) -> None:
        """Aucun résultat : message et lien selon la cause (recherche, ou stock vide pour cette marque)."""
        q = self.search.text().strip()
        self.none.setVisible(not self.model.rows)
        if self.model.rows:
            return
        if q:
            msg, link, act = tr("Aucune couleur ne correspond à « {q} »", q=q), tr("Effacer la recherche"), self.search.clear
        elif self.stock_btn.isChecked():
            msg, link = tr("Votre stock ne contient pas encore de couleur de cette marque."), tr("Voir tout le nuancier")

            def act() -> None:
                self.stock_btn.setChecked(False)
        else:
            msg, link, act = tr("Aucune couleur à afficher."), "", lambda: None
        self.none_msg.setText(msg)
        self.none_btn.setText(link)
        self.none_btn.setVisible(bool(link))
        style.name(self.none_btn, link or tr("Aucun lien"))
        self._none_act = act

    def _sync_view(self) -> None:
        """Remet en surbrillance la couleur sélectionnée dans les deux vues si elle est affichée."""
        row = self.tiles.get(self._selected)
        for view in (self.view, self.grid):
            sm = view.selectionModel()
            sm.blockSignals(True)
            if row is None:
                sm.clearSelection()
            else:
                sm.setCurrentIndex(self.model.index(row), sm.SelectionFlag.ClearAndSelect)
            sm.blockSignals(False)

    def _view(self) -> QListView:
        return self.grid if self.lists.currentWidget() is self.grid else self.view

    def _set_view(self, mode: str, save: bool = True) -> None:
        """Liste ou grille : même modèle, même sélection ; le choix est mémorisé (`nuancier_view`)."""
        grid_on = mode == "grid"
        self.lists.setCurrentWidget(self.grid if grid_on else self.view)
        self._seg_list.setChecked(not grid_on)
        self._seg_grid.setChecked(grid_on)
        self._seg_list.setIcon(icons.icon("list", self._t, 16, accent=not grid_on))
        self._seg_grid.setIcon(icons.icon("grid", self._t, 16, accent=grid_on))
        self._sync_view()
        row = self.tiles.get(self._selected)
        if row is not None:
            self._view().scrollTo(self.model.index(row))
        if save:
            self._ctx.settings.set(KEY_VIEW, "grid" if grid_on else "list")

    def scroll_to(self, row: int) -> None:
        view = self._view()
        bar = view.verticalScrollBar()
        anim.value(self, bar.value(), view.visualRect(self.model.index(row)).y() + bar.value(),
                   lambda v: bar.setValue(int(v)))

    # --- sélection, stock, texture ---------------------------------------------------------------------
    def _row_picked(self, cur: QModelIndex, _prev) -> None:
        if cur.isValid():
            self.select(self.model.rows[cur.row()][1])

    def select(self, code: str) -> None:
        if code not in self._colors or self.brand is None:
            return
        self._finish_motion()
        self._selected = code
        self._sync_view()
        row = self.tiles.get(code)
        if row is not None:
            self._view().scrollTo(self.model.index(row))
        self.detail.show_color(self.brand, self._colors[code], self.textured)

    def refresh_stock(self, rebuild: bool = True) -> None:
        """Relit le stock (badges, filtre « Dans mon stock », détail et onglet) ; n'émet rien."""
        self._refresh_tab()
        if self.brand is None:
            return
        self.model.qty = {s.ref: s.qty for s in spools.get_store().list() if s.brand == self.brand["brand"]}
        self.detail.refresh_stock()
        if rebuild:
            if self.stock_btn.isChecked():
                self._apply_filter()
            else:
                self.model.refresh()

    def _stock_changed(self, code: str, text: str) -> None:
        old = self.model.qty.get(code, 0)
        self._finish_motion()                           # un nouveau changement interrompt le précédent
        self.refresh_stock()
        new = self.model.qty.get(code, 0)
        if new and not old:
            self._start_add(code)
        elif old and not new:
            self._start_remove(code, old)
        self.changed.emit()
        self.message.emit(text)

    def _texture_toggled(self, on: bool) -> None:
        self.textured = on
        self._ctx.settings.set(KEY_TEXTURE, on)
        self.delegate.textured = on
        self.grid_delegate.textured = on
        self.view.viewport().update()
        self.grid.viewport().update()
        self.detail.big.set_texture(on)

    def open_sheet(self) -> ColorSheetDialog:
        """Fiche complète de la couleur sélectionnée (le dialogue est renvoyé non lancé)."""
        return ColorSheetDialog(self.brand, self._colors[self._selected], self.textured, self.window())

    # --- séquence d'ajout / retrait (une seule poignée ; hors écran ou animations réduites : état final) -------
    def _repaint(self) -> None:
        self.view.viewport().update()
        self.grid.viewport().update()
        self._fx_layer.update()

    def _start_add(self, code: str) -> None:
        self.detail.set_morph(1.0, 0.0, 0.0)           # « Ajouter… », fond de sélection
        self._motion = anim.value(self, 0.0, 1.0, lambda v: self._add_tick(code, v * ADD_MS), self._finish_motion,
                                  ADD_MS, QEasingCurve.Type.Linear)

    def _add_tick(self, code: str, ms: float) -> None:
        e = ease
        self.detail.set_morph(1.0 - e(ms, 0, 100), e(ms, 0, 180), e(ms, 60, 280))
        self._flight = None
        if FLIGHT_AT <= ms < FLIGHT_END:
            geom = self._flight_geom(code)
            if geom is not None:
                a, b = geom
                k = ease(ms, FLIGHT_AT, FLIGHT_END, QEasingCurve.Type.InOutCubic)
                self._flight = {"pos": _arc(a, b, k), "scale": 1 - 0.4 * k, "alpha": 1 - ease(ms, 440, FLIGHT_END,
                                                                                            QEasingCurve.Type.Linear),
                                "hex": self._colors[code]["hex"]}
        qty = self.model.qty.get(code, 0)
        self._fx.badge[code] = (qty, 0.0 if ms < BADGE_AT else 0.6 + 0.4 * e(ms, BADGE_AT, BADGE_AT + 200))
        if ms >= BADGE_AT:
            self._fx.flash[code] = e(ms, BADGE_AT, ADD_MS)
        self._repaint()

    def _start_remove(self, code: str, old: int) -> None:
        self.detail.set_morph(0.0, 1.0, 1.0)
        self._motion = anim.value(self, 0.0, 1.0, lambda v: self._del_tick(code, old, v * DEL_MS), self._finish_motion,
                                  DEL_MS, QEasingCurve.Type.Linear)

    def _del_tick(self, code: str, old: int, ms: float) -> None:
        self._fx.badge[code] = (old, 1.0 - ease(ms, 0, DEL_MS))     # pas de vol : le badge se réduit à zéro
        self._repaint()

    def _flight_geom(self, code: str) -> tuple[QPointF, QPointF] | None:
        """Départ : aperçu de la carte ; arrivée : pastille de la ligne ou de la vignette, si visible."""
        row = self.tiles.get(code)
        if row is None:
            return None
        view = self._view()
        r = view.visualRect(self.model.index(row))
        sw = self._delegate_now().swatch_rect(QRectF(r))
        if not view.viewport().rect().contains(sw.center().toPoint()):
            return None
        if not (shiboken6.isValid(self) and shiboken6.isValid(view) and self.isAncestorOf(self.detail.big)
                and self.isAncestorOf(view.viewport())):
            return None                                   # vol déclenché par un timer après fermeture
        src = self.detail.big.mapTo(self, self.detail.big.rect().center())
        dst = view.viewport().mapTo(self, sw.center().toPoint())
        return QPointF(src), QPointF(dst)

    def _delegate_now(self):
        return self.grid_delegate if self.lists.currentWidget() is self.grid else self.delegate

    def _finish_motion(self) -> None:
        """Arrête la séquence et pose l'état final (sans vol, badge et fond normaux, bouton « Dans mon stock »)."""
        anim.stop(self._motion)
        self._motion = None
        self._flight = None
        self._fx.badge.clear()
        self._fx.flash.clear()
        self.detail.set_morph(0.0, 1.0, 1.0)
        self._repaint()

    # --- thème -------------------------------------------------------------------------------------------
    def set_tokens(self, t: tk.Tokens) -> None:
        self._t = self.panel.t = self.delegate.t = self.grid_delegate.t = t
        if hasattr(self, "_tab_shadow"):
            self._tab_shadow.setColor(tk.alpha(t.shadow, 0.35 if t.dark else 0.20))
        self.cols.handle(1).t = t                       # poignée du séparateur (peinte à la main)
        self.empty.set_tokens(t)
        self.detail.set_tokens(t)
        self.title_icon.setPixmap(icons.pixmap("nuancier", t.accent, 22))
        self._tab_icon.setPixmap(icons.pixmap("nuancier", t.accent, 20))
        self._tab_chev.setPixmap(icons.pixmap("chevron-up", t.text2, 16))
        self.close_btn.setIcon(icons.icon("x", t, 16))
        self._search_icon.setIcon(icons.icon("search", t, 16))
        if self.lists.currentWidget() is not None:
            self._set_view("grid" if self.lists.currentWidget() is self.grid else "list", save=False)
        self._style_chips()
        self._place_tab()
        self.panel.update()
        self.view.viewport().update()
        self.grid.viewport().update()
