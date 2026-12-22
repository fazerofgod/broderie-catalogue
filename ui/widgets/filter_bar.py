"""Barre au-dessus de la grille, une seule rangée, dans cet ordre :
[panneau gauche] [type] [recherche (largeur libre)] [− curseur +] [actualiser] [panneau droit].

Le curseur règle la taille des vignettes ; il suit le zoom de l'état (pincement, ⌘-molette,
⌘+ / ⌘− / ⌘0) dans les deux sens."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy,
                               QSlider, QToolButton, QVBoxLayout, QWidget)

from core.formats.registry import EXTENSIONS
from core import i18n
from core.i18n import tr, trn
from ui import anim, style
from core.repos.tag_families import TagFamilyRepo
from core.tag_names import label as tag_label
from ui.state import (SCOPE_COLLECTION, SCOPE_SIMILAR, TAG_ALL, ZOOM_MAX, ZOOM_MIN, CatalogueState, family_filter,
                      is_family_filter)
from ui.widgets.tag_chips import TagChips
from ui.theme import icons, tokens as tk

SPIN_MS, SPIN_DEG = 33, 12
ZOOM_BTN_STEP = 16      # px de vignette par clic sur − / +
PAGE_TEXT_MIN = 100      # largeur plancher de la recherche avec des outils de page (la page les compacte avant)
SEARCH_LIBRARY, SEARCH_EXPLORE = "library", "explore"
ADD_SITE = "__add_site__"                # donnée de l'élément « Ajouter un nouveau site… » de sites_box
ROW1_H, BTN_H, ZOOM_BTN = 52, 32, 24     # ligne 1 de la barre, boutons et recherche, boutons du groupe de zoom


def plural(n: int) -> str:
    return trn(n, "{n} motif", "{n} motifs")


def spaced(n: int) -> str:
    return f"{n:,}".replace(",", " " if i18n.language() == "fr" else ",")


class SpinButton(QToolButton):
    """Bouton dont l'icône tourne pendant un scan."""

    def __init__(self) -> None:
        super().__init__()
        self._px: QPixmap | None = None
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(SPIN_MS)
        self._timer.timeout.connect(self._tick)

    def set_pixmap(self, px: QPixmap) -> None:
        self._px = px
        self.setIcon(QIcon(px))

    @property
    def spinning(self) -> bool:
        return self._timer.isActive()

    def spin(self, on: bool) -> None:
        if on and anim.enabled() and self._px is not None:
            self._timer.start()
            return
        self._timer.stop()
        self._angle = 0
        if self._px is not None:
            self.setIcon(QIcon(self._px))

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._angle = (self._angle + SPIN_DEG) % 360
        out = QPixmap(self._px.size())
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self._px.width(), self._px.height()
        p.translate(w / 2, h / 2)
        p.rotate(self._angle)
        src = QPixmap(self._px)
        src.setDevicePixelRatio(1.0)
        p.drawPixmap(round(-w / 2), round(-h / 2), src)
        p.end()
        out.setDevicePixelRatio(self._px.devicePixelRatio())
        self.setIcon(QIcon(out))


def framed(size: int = BTN_H) -> QToolButton:
    """Bouton encadré carré (icône seule)."""
    b = QToolButton()
    _frame(b, size)
    return b


def _frame(b: QToolButton, size: int = BTN_H) -> None:
    b.setProperty("role", "framed")
    b.setIconSize(QSize(16, 16))
    b.setFixedSize(size, size)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)


def _duree_items() -> list[tuple[str, str]]:
    """Choix du filtre de durée (codes de ui.state.DUREES)."""
    return [("", tr("Toutes les durées")), ("le15", "≤ 15 min"), ("le30", "≤ 30 min"), ("le60", "≤ 1 h"),
            ("gt60", "> 1 h")]


class FittedComboBox(QComboBox):
    """Liste déroulante dont la largeur suit le texte SÉLECTIONNÉ (pas le plus long élément).

    Bornée à [MIN_W, MAX_W] : au-delà, le texte est élidé et la barre ne déborde pas. La liste déroulante garde,
    elle, la largeur du plus long élément. `fit()` est rappelée à chaque changement de sélection, de contenu, de
    police ou de thème (changement de style)."""
    MIN_W, MAX_W = 90, 200
    CHROME = 8 + 8 + 2 + 20 + 4                 # QSS : marges 8 + 8, bordure 1 + 1, flèche 20, jeu 4

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._fit_w = self.MIN_W
        self._limit = self.MAX_W
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(4)
        self.setMinimumWidth(self.MIN_W)
        self.setMaximumWidth(self.MAX_W)
        self.currentIndexChanged.connect(lambda _i: self.fit())

    @property
    def fitted_width(self) -> int:
        return self._fit_w

    def fit(self) -> None:
        fm = self.fontMetrics()
        self._fit_w = max(self.MIN_W, min(self.MAX_W, fm.horizontalAdvance(self.currentText()) + self.CHROME))
        longest = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        self.view().setMinimumWidth(longest + self.CHROME + 28)      # liste : tous les éléments lisibles
        self.updateGeometry()

    def set_limit(self, px: int) -> None:
        """Place disponible (barre étroite) : la largeur ajustée est plafonnée, le texte est alors élidé."""
        px = max(self.MIN_W, min(self.MAX_W, int(px)))
        if px != self._limit:
            self._limit = px
            self.setMaximumWidth(px)
            self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(min(self._fit_w, self._limit), super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(self.MIN_W, super().minimumSizeHint().height())

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            self.fit()


class _ToolSlot(QWidget):
    """Emplacement d'outils de page : son contenu se compacte tout seul, il ne doit jamais imposer sa largeur."""

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)


class FilterBar(QWidget):
    refresh_requested = Signal()
    spools_search = Signal(str)         # texte saisi dans le contexte « spools » (jamais envoyé au filtre de la grille)
    search_recorded = Signal(str)       # recherche à mémoriser (Entrée, ou texte stable depuis IDLE_MS) ; jamais en « spools »
    scope_changed = Signal(str)         # SEARCH_LIBRARY | SEARCH_EXPLORE
    explore_requested = Signal(str)     # Entrée en portée « Explorer » : texte à chercher sur les sites externes
    site_add_requested = Signal()       # « Ajouter un nouveau site… » (liste des sites) ou bouton d'ajout de site
    site_filter_changed = Signal(object)    # ensemble d'ids de sites (un seul) ou None : tous
    bookmark_clicked = Signal()         # bookmark du champ (portée Explorer) : sauvegarder ou retirer la recherche
    history_requested = Signal()        # chevron du champ vide (portée Explorer) : ouvrir le menu de l'historique
    IDLE_MS = 1500

    def __init__(self, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.setObjectName("FilterBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # largeur = texte sélectionné (élidé au-delà de MAX_W) : laisse la place au champ de recherche
        self.type_box = FittedComboBox()
        self.type_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        style.name(self.type_box, tr("Filtrer par type de fichier"))
        self.texte = QLineEdit()
        self._scope = SEARCH_LIBRARY                            # toujours Collection au lancement ; le choix ne vit que dans la session
        self.texte.setProperty("role", "search")
        self.texte.setToolTip(tr("Rechercher un motif, une note, un nom de fichier ou un tag"))
        self.texte.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.texte.setMinimumWidth(60)
        self.texte.setFixedHeight(BTN_H)
        self.texte.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)   # jamais centré ni décalé
        style.name(self.texte, tr("Rechercher dans les titres, notes, noms de fichiers et tags"))
        self.scope_btn = self._build_scope_btn()                # liste « Collection / Explorer » dans le champ
        self.scope_sep = QFrame(self.texte)                     # filet fin entre la liste de portée et le texte
        self.scope_sep.setProperty("role", "searchsep")
        self.scope_sep.setFixedWidth(1)
        self.bookmark_sep = QFrame(self.texte)                  # même filet entre le bookmark et le texte (Explorer)
        self.bookmark_sep.setProperty("role", "searchsep")
        self.bookmark_sep.setFixedWidth(1)
        self.bookmark_sep.hide()
        self.explore_save_btn = QToolButton(self.texte)         # bookmark : plein jaune si la recherche est sauvegardée
        self.explore_save_btn.setProperty("role", "searchmode")
        self.explore_save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.explore_save_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.explore_save_btn.setToolTip(tr("Sauvegarder la recherche"))
        style.name(self.explore_save_btn, tr("Sauvegarder la recherche"), tr("Ajoute la recherche au bloc « Recherches »"))
        self.explore_save_btn.setEnabled(False)
        self.explore_save_btn.hide()
        self.explore_save_btn.clicked.connect(self.bookmark_clicked)
        self._bookmarked = False
        self.explore_spin = SpinButton()                        # tourne pendant la recherche, dans le champ avant le ×
        self.explore_spin.setParent(self.texte)
        self.explore_spin.setProperty("role", "searchmode")
        self.explore_spin.setFixedSize(22, 22)
        self.explore_spin.setIconSize(QSize(18, 18))
        self.explore_spin.setEnabled(False)
        self.explore_spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style.name(self.explore_spin, tr("Recherche en cours"))
        self.explore_spin.hide()
        self.explore_hist_btn = QToolButton(self.texte)         # chevron : historique des recherches (champ vide, Explorer)
        self.explore_hist_btn.setProperty("role", "searchmode")
        self.explore_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.explore_hist_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.explore_hist_btn.setFixedSize(22, 22)
        self.explore_hist_btn.setToolTip(tr("Historique des recherches"))
        style.name(self.explore_hist_btn, tr("Historique des recherches"))
        self.explore_hist_btn.hide()
        self.explore_hist_btn.clicked.connect(self.history_requested)
        self._clear_act = self.texte.addAction(QIcon(), QLineEdit.ActionPosition.TrailingPosition)
        self._clear_act.setText(tr("Effacer le champ"))
        self._clear_act.setVisible(False)
        self._clear_act.triggered.connect(self.texte.clear)
        for b in self.texte.findChildren(QToolButton):
            if b not in (self.scope_btn, self.explore_save_btn, self.explore_spin, self.explore_hist_btn):
                style.name(b, tr("Effacer le champ"))
        self.refresh_btn = SpinButton()
        _frame(self.refresh_btn)
        self.refresh_btn.setToolTip(tr("Rescanner les dossiers sources (⌘R)"))
        style.name(self.refresh_btn, tr("Rescanner les dossiers sources"))
        self.left_btn = framed()
        self.right_btn = framed()
        self.fav_btn = framed()
        self.fav_btn.setCheckable(True)
        self.fav_btn.setToolTip(tr("Afficher seulement les favoris"))
        style.name(self.fav_btn, tr("Afficher seulement les favoris"))
        self.duree_btn = framed()                     # bouton-icône : la recherche garde sa largeur
        self.duree_btn.setCheckable(True)
        self.duree_btn.setToolTip(tr("Filtrer par durée de broderie"))
        style.name(self.duree_btn, tr("Filtrer par durée de broderie"))
        self._duree_menu = QMenu(self)
        group = QActionGroup(self._duree_menu)
        self._duree_actions = {}
        for code, label in _duree_items():
            a = self._duree_menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(code == "")
            group.addAction(a)
            a.triggered.connect(lambda _on=False, c=code: self.state.set_duree(c))
            self._duree_actions[code] = a
        self.duree_btn.clicked.connect(self._open_duree_menu)
        self.sites_box = FittedComboBox()             # Explorer : remplace la liste des types ; rempli par `set_sites`
        self.sites_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        style.name(self.sites_box, tr("Filtrer par site"))
        self.sites_box.setVisible(False)
        self._sites_prev = 0
        self.sites_box.currentIndexChanged.connect(self._site_chosen)
        self.explore_gear_btn = framed()              # ajout d'un site d'exploration (à droite du zoom, Explorer seulement)
        self.explore_gear_btn.setToolTip(tr("Ajouter un site d'exploration"))
        style.name(self.explore_gear_btn, tr("Ajouter un site d'exploration"))
        self.explore_gear_btn.setVisible(False)
        self.explore_gear_btn.clicked.connect(self.site_add_requested)
        self.nav_pill = QToolButton()                 # « Motifs comme « Rose » (24) ✕ » / collection ouverte : clic = quitter
        self.nav_pill.setProperty("role", "control")
        self.nav_pill.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.nav_pill.setVisible(False)
        style.name(self.nav_pill, tr("Quitter la vue filtrée"))
        self._panel_acts: dict[QToolButton, object] = {}
        self.zoom = QFrame()                          # groupe regroupé : fond field, rayon 10 (QSS « viewswitch »)
        self.zoom.setProperty("role", "viewswitch")
        self.zoom.setFixedHeight(BTN_H)
        zl = QHBoxLayout(self.zoom)
        zl.setContentsMargins(0, 0, 0, 0)
        zl.setSpacing(2)
        self.zoom_out_btn = self._step_button("−", tr("Réduire les vignettes (⌘−)"), tr("Réduire les vignettes"))
        self.zoom_in_btn = self._step_button("+", tr("Agrandir les vignettes (⌘+)"), tr("Agrandir les vignettes"))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(ZOOM_MIN, ZOOM_MAX)
        self.zoom_slider.setMinimumWidth(40)
        self.zoom_slider.setMaximumWidth(110)
        self.zoom_slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.zoom_slider.setToolTip(tr("Taille des vignettes"))
        style.name(self.zoom_slider, tr("Taille des vignettes"))
        for w in (self.zoom_out_btn, self.zoom_slider, self.zoom_in_btn):
            zl.addWidget(w)
        self._t = None
        self._sep1, self._sep2 = self._separator(), self._separator()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._row1 = QWidget()                # ligne 1 : 52 px, padding 0 16 (à gauche : alignement CENTER_CONTENT_X), gap 8
        self._row1.setFixedHeight(ROW1_H)
        lay = QHBoxLayout(self._row1)
        lay.setContentsMargins(style.CENTER_CONTENT_X, 0, 16, 0)
        lay.setSpacing(8)
        lay.addWidget(self.left_btn)
        lay.addWidget(self.refresh_btn)
        self._page_left, self._page_right = self._tool_slot(), self._tool_slot()      # outils des pages « Bobines » et « Atelier »
        self._tools: list[tuple[str, QWidget]] = []                                    # (contexte, outil)
        lay.addWidget(self._page_left)
        lay.addWidget(self.texte, 1)
        lay.addWidget(self._page_right)
        self._gap = QWidget()                 # remplace la recherche masquée : boutons calés à droite
        self._gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._gap.hide()
        lay.addWidget(self._gap, 1)
        lay.addWidget(self.nav_pill)
        lay.addWidget(self.type_box)
        lay.addWidget(self.sites_box)
        lay.addWidget(self.duree_btn)
        lay.addWidget(self.fav_btn)
        lay.addWidget(self._sep1)
        lay.addWidget(self.zoom)
        lay.addWidget(self.explore_gear_btn)
        lay.addWidget(self._sep2)
        lay.addWidget(self.right_btn)
        root.addWidget(self._row1)
        # ligne 2 : compteur, pastilles des filtres actifs, « Tout effacer »
        self._row2 = QWidget()
        self._row2.setMinimumHeight(36)
        self._pills = QHBoxLayout(self._row2)
        self._pills.setContentsMargins(style.CENTER_CONTENT_X, 0, 16, 8)
        self._pills.setSpacing(6)
        self.clear_all_btn = QPushButton(tr("Tout effacer"))
        self.clear_all_btn.setProperty("role", "link")
        self.clear_all_btn.setFlat(True)
        self.clear_all_btn.clicked.connect(self.clear_all)
        self._pills.addStretch(1)
        self._pills.addWidget(self.clear_all_btn)
        self._ctx = "list"
        self._pill_widgets: list[QWidget] = []
        self._pill_key: tuple | None = None
        root.addWidget(self._row2)
        state.filters_changed.connect(self._sync_pills)
        self._sync_pills()

        self._busy = False
        self.texte.textChanged.connect(lambda _v: self._sync_clear())
        self._ctx, self._spool_text = "list", ""
        self._sync_placeholder()
        self._sync_explore_tools()
        self.texte.textChanged.connect(self._text_changed)
        self.texte.textChanged.connect(lambda _v: self._sync_hist())
        self._idle = QTimer(self)
        self._idle.setSingleShot(True)
        self._idle.setInterval(self.IDLE_MS)
        self._idle.timeout.connect(self._record_search)
        self.texte.textChanged.connect(lambda _v: self._idle.start())
        self.texte.returnPressed.connect(self._enter)
        self.tag_chips = TagChips(self.texte)                 # pastilles famille › tag, à gauche du texte
        self.tag_chips.closed.connect(state.set_tag_filter)
        self.texte.installEventFilter(self)
        state.tag_filter_changed.connect(self._sync_tag_chips)
        state.tags_changed.connect(self._sync_tag_chips)
        self._sync_tag_chips()
        self.type_box.currentIndexChanged.connect(self._type_chosen)
        self.refresh_btn.clicked.connect(self.refresh_requested)
        state.reset.connect(self._reset)
        self.fav_btn.toggled.connect(self._fav_toggled)
        state.filters_changed.connect(self._sync_fav)
        state.scope_changed.connect(self._sync_pill)
        state.collection_changed.connect(self._sync_pill)
        self.nav_pill.clicked.connect(self._pill_clicked)
        self.zoom_slider.valueChanged.connect(state.set_zoom)
        self.zoom_out_btn.clicked.connect(lambda: state.set_zoom(self.zoom_slider.value() - ZOOM_BTN_STEP))
        self.zoom_in_btn.clicked.connect(lambda: state.set_zoom(self.zoom_slider.value() + ZOOM_BTN_STEP))
        state.zoom_changed.connect(self._sync_zoom)
        self._sync_zoom(state.zoom)
        self._fill_types({}, 0)

    def _record_search(self) -> None:
        self._idle.stop()
        text = self.texte.text().strip()
        if self._ctx != "spools" and self._scope == SEARCH_LIBRARY and len(text) >= 2:
            self.search_recorded.emit(text)

    def _enter(self) -> None:
        text = self.texte.text().strip()
        if self._ctx != "spools" and self._scope == SEARCH_EXPLORE:
            self._idle.stop()
            if text:
                self.explore_requested.emit(text)
        else:
            self._record_search()

    @property
    def search_scope(self) -> str:
        return self._scope

    SCOPE_ICONS = {SEARCH_LIBRARY: "search", SEARCH_EXPLORE: "compass"}

    def _build_scope_btn(self) -> QToolButton:
        btn = QToolButton(self.texte)
        btn.setProperty("role", "searchmode")
        btn.setIconSize(QSize(16 + 2 + 10, 16))                             # icône + chevron
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)       # icône seule ; libellés dans le menu et l'infobulle
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tr("Choisir où chercher : collection ou autres sites"))
        style.name(btn, tr("Choisir où chercher : collection ou autres sites"))
        menu = QMenu(btn)
        group = QActionGroup(menu)
        self._scope_acts = {}
        for sid, label in ((SEARCH_LIBRARY, tr("Collection")), (SEARCH_EXPLORE, tr("Explorer"))):
            act = menu.addAction(label)
            act.setCheckable(True)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, s=sid: self.set_search_scope(s))
            self._scope_acts[sid] = act
        btn.setMenu(menu)
        return btn

    def _scope_icon(self, name: str) -> QIcon:
        """Icône du champ + petit chevron : le bouton se lit comme un menu déroulant."""
        t, w = self._t, 16 + 2 + 10
        base, chev = icons.pixmap(name, t.text, 16), icons.pixmap("chevron-down", t.text2, 10)
        out = QPixmap(round(w * base.devicePixelRatio()), round(16 * base.devicePixelRatio()))
        out.setDevicePixelRatio(base.devicePixelRatio())
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.drawPixmap(0, 0, base)
        p.drawPixmap(18, 3, chev)
        p.end()
        return QIcon(out)

    def _sync_scope_btn(self) -> None:
        for sid, act in self._scope_acts.items():
            act.setChecked(sid == self._scope)
        label = self._scope_acts[self._scope].text()
        if self._t is not None:
            self.scope_btn.setIcon(self._scope_icon(self.SCOPE_ICONS[self._scope]))
        self.scope_btn.setToolTip(tr("Chercher dans : {label}", label=label))
        self.scope_btn.setAccessibleDescription(label)
        self.scope_btn.setVisible(self._ctx != "spools")
        self.explore_save_btn.setVisible(self._scope == SEARCH_EXPLORE and self._ctx != "spools")
        self.explore_hist_btn.setVisible(self._scope == SEARCH_EXPLORE and self._ctx != "spools" and not self.texte.text())
        self.scope_btn.adjustSize()
        self.scope_btn.move(6, (self.texte.height() - self.scope_btn.height()) // 2)
        if hasattr(self, "tag_chips"):
            self._place_chips()
        if not self.texte.hasFocus():                        # marges changées : le texte repart du bord gauche
            self.texte.setCursorPosition(0)

    def set_search_scope(self, scope: str) -> None:
        """« Bibliothèque » : le texte filtre la grille. « Explorer » : le texte (Entrée) cherche sur les sites externes."""
        if scope not in (SEARCH_LIBRARY, SEARCH_EXPLORE) or scope == self._scope:
            return
        self._scope = scope
        self._sync_placeholder()
        self._sync_explore_tools()
        self.scope_changed.emit(scope)
        text = self.texte.text().strip()
        if scope == SEARCH_EXPLORE:
            self.state.set_texte("")
            if text and self._ctx != "spools":
                self.explore_requested.emit(text)
        elif self._ctx != "spools":
            self.state.set_texte(self.texte.text())

    def _sync_explore_tools(self) -> None:
        """Explorer : prix et sites à la place du cœur-filtre et des types (sans objet sur des résultats distants)."""
        listing, exp = self._ctx == "list", self._scope == SEARCH_EXPLORE
        self.fav_btn.setVisible(listing and not exp)
        self.type_box.setVisible(listing and not exp)
        self._sync_duree_visible()
        self.sites_box.setVisible(listing and exp)
        self.explore_gear_btn.setVisible(listing and exp)
        if not self.refresh_btn.spinning:
            self.refresh_btn.setToolTip(tr("Relancer la recherche") if exp else tr("Rescanner les dossiers sources (⌘R)"))
        self._sync_scope_btn()                              # bookmark : visible en Explorer seulement

    def _sync_hist(self) -> None:
        """Chevron d'historique : champ vide en portée Explorer seulement."""
        self.explore_hist_btn.setVisible(self._scope == SEARCH_EXPLORE and self._ctx != "spools" and not self.texte.text())

    def _sync_clear(self) -> None:
        """× du champ : texte présent et pas de recherche Explorer en cours (le spinner prend sa place)."""
        self._clear_act.setVisible(bool(self.texte.text()) and not self._busy)

    def set_explore_busy(self, on: bool) -> None:
        self._busy = on
        self._sync_clear()
        self.explore_spin.setVisible(on)
        self.explore_spin.spin(on)
        self._place_chips()

    def set_bookmarked(self, on: bool, enabled: bool) -> None:
        """Bookmark du champ : plein et jaune quand la recherche est déjà sauvegardée."""
        self._bookmarked = on
        self.explore_save_btn.setEnabled(enabled)
        tip = tr("Retirer la recherche sauvegardée") if on else tr("Sauvegarder la recherche")
        self.explore_save_btn.setToolTip(tip)
        self.explore_save_btn.setAccessibleName(tip)
        self._bookmark_icon()

    def _bookmark_icon(self) -> None:
        if self._t is not None:
            self.explore_save_btn.setIcon(QIcon(icons.pixmap("bookmark-fill", icons.BOOKMARK_YELLOW if self._t.dark else icons.BOOKMARK_GOLD_DAY, 16)) if self._bookmarked
                                          else icons.icon("bookmark", self._t, 16))

    def set_sites(self, sites: list[tuple[str, str, int]], total: int, current: set | None) -> None:
        """Liste des sites : « Ajouter… », filet, « Tous (N) », puis « Nom (n) » par site activé ; `current` = id filtré."""
        box = self.sites_box
        box.blockSignals(True)
        box.clear()
        box.addItem(tr("Ajouter un nouveau site…"), ADD_SITE)
        box.insertSeparator(1)
        box.addItem(tr("Tous ({n})", n=spaced(total)), "")
        for sid, name, n in sites:
            box.addItem(f"{name} ({spaced(n)})", sid)
        want = next(iter(current)) if current and len(current) == 1 else ""
        box.setCurrentIndex(max(2, box.findData(want)))
        self._sites_prev = box.currentIndex()
        box.blockSignals(False)
        box.fit()

    def _site_chosen(self, i: int) -> None:
        v = self.sites_box.itemData(i)
        if v == ADD_SITE:                                   # action, pas une sélection : l'ancien choix est remis
            self.sites_box.blockSignals(True)
            self.sites_box.setCurrentIndex(self._sites_prev)
            self.sites_box.blockSignals(False)
            self.sites_box.fit()
            self.site_add_requested.emit()
            return
        self._sites_prev = i
        self.site_filter_changed.emit({v} if v else None)

    def _sync_placeholder(self) -> None:
        self._sync_scope_btn()
        if self._ctx == "spools":
            self.texte.setPlaceholderText(tr("Rechercher une bobine…"))
        elif self._scope == SEARCH_EXPLORE:
            self.texte.setPlaceholderText(tr("Explorer d'autres sites…"))
        else:
            self.texte.setPlaceholderText(tr("Rechercher…"))

    def _sync_tag_chips(self) -> None:
        """Niveaux du filtre de tag actif : famille puis tag ; × = un niveau plus haut (la famille : tout)."""
        f, items = self.state.tag_filter, []
        fams = TagFamilyRepo(self.state._ctx.db)
        if isinstance(f, int):
            tag = self.state.tags.get(f)
            fam = fams.get(tag.family_id) if tag is not None and tag.family_id is not None else None
            if fam is not None:
                items.append((tag_label(fam), TAG_ALL))
            if tag is not None:
                items.append((tag_label(tag), family_filter(fam.id) if fam is not None else TAG_ALL))
        elif is_family_filter(f) and f[1] is not None and (fam := fams.get(f[1])) is not None:
            items.append((tag_label(fam), TAG_ALL))
        self.tag_chips.set_items(items)
        self._place_chips()

    def _place_chips(self) -> None:
        """Pastilles juste après l'icône de recherche ; le texte commence après elles."""
        lead = max((b.geometry().right() for b in self.texte.findChildren(
                        QToolButton, options=Qt.FindChildOption.FindDirectChildrenOnly)   # pas le × des pastilles
                    if b.isVisible() and b.x() < self.texte.width() // 2
                    and b not in (self.explore_save_btn, self.explore_spin, self.explore_hist_btn)), default=6)
        sep, h = self.scope_sep, self.texte.height()
        sep.setVisible(self.scope_btn.isVisible())
        if sep.isVisible():                                  # filet à 60 % de la hauteur ; le texte commence après lui
            sep.setGeometry(lead + 3, h * 2 // 10, 1, h * 6 // 10)
            lead = sep.geometry().right()
        bm, bsep = self.explore_save_btn, self.bookmark_sep
        text_at = None                                       # x voulu du début du texte (None : calcul historique)
        bsep.setVisible(bm.isVisible())
        if bm.isVisible():                                   # filet | bookmark | filet, même écart de chaque côté
            bm.adjustSize()
            bm.move(lead + 3, (h - bm.height()) // 2)
            bsep.setGeometry(bm.geometry().right() + 3, h * 2 // 10, 1, h * 6 // 10)
            lead = bsep.geometry().right()
            text_at = lead + 4
        hb = self.explore_hist_btn
        hb.move(self.texte.width() - 6 - hb.width(), (h - hb.height()) // 2)       # champ vide : pas de × à éviter
        sp = self.explore_spin
        sp.move(self.texte.width() - 8 - sp.width(), (h - sp.height()) // 2)    # le × est masqué pendant la recherche
        c = self.tag_chips
        c.move(lead + 2, (h - c.height()) // 2)
        shown = c.layout().count() > 0 and self._ctx != "spools"
        c.setVisible(shown)
        lead_w = lead + 4 if self.scope_btn.isVisible() else 0
        if text_at is not None:                              # retire le padding QSS (8) et la marge interne Qt (2)
            lead_w = max(0, text_at - self.TEXT_INSET)
        self.texte.setTextMargins(lead_w + (c.width() + 4 if shown else 0), 0, sp.width() + 10 if sp.isVisible() else 0, 0)

    def eventFilter(self, obj, e) -> bool:
        if obj is self.texte and e.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._sync_scope_btn()
        return super().eventFilter(obj, e)

    TEXT_INSET = 10           # padding gauche QSS du champ (8) + marge interne de QLineEdit (2)

    TEXT_MIN = 100            # largeur que la liste de types laisse au champ de recherche, quand la barre le permet

    DUREE_MIN = 560           # en dessous : bouton de durée masqué (le filtre actif reste en pastille)
    NARROW = 520              # en dessous : gap 6, ni filets ni curseur de zoom (− / + restent) pour que la rangée tienne

    @staticmethod
    def _tool_slot() -> QWidget:
        w = _ToolSlot()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        h.setSizeConstraint(QHBoxLayout.SizeConstraint.SetNoConstraint)
        w.hide()
        return w

    def set_page_tools(self, left: QWidget | None, right: QWidget | None, ctx: str = "spools") -> None:
        """Monte les outils d'une page de part et d'autre de la recherche ; visibles seulement dans leur contexte (`ctx`)."""
        for slot, w in ((self._page_left, left), (self._page_right, right)):
            if w is not None:
                slot.layout().addWidget(w)
                self._tools.append((ctx, w))
        self._sync_page_tools()

    def _sync_page_tools(self) -> None:
        spools = self._ctx == "spools"
        for c, w in self._tools:
            w.setVisible(c == self._ctx)
        self._page_left.setVisible(spools or self._ctx == "atelier")
        self._page_right.setVisible(spools or self._ctx == "atelier")
        self.left_btn.setVisible(self._ctx != "atelier")      # sur l'Atelier, le bouton de repli vit en haut du rail d'outils
        self.texte.setMinimumWidth(PAGE_TEXT_MIN if spools else 60)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._compact(self.width() < self.NARROW)
        if (self.width() < self.DUREE_MIN) != getattr(self, "_duree_tight", None):
            self._duree_tight = self.width() < self.DUREE_MIN
            self._sync_duree_visible()
        self._fit_type_box()

    def _compact(self, on: bool) -> None:
        if on == getattr(self, "_narrow", None):
            return
        self._narrow = on
        self._row1.layout().setSpacing(6 if on else 8)
        self.zoom_slider.setVisible(not on)
        self._sync_seps()

    def _sync_duree_visible(self) -> None:
        """Bouton de durée : grille seulement, masqué en barre étroite (la pastille garde le filtre actif visible)."""
        tight = getattr(self, "_duree_tight", False)
        self.duree_btn.setVisible(self._ctx == "list" and self._scope != SEARCH_EXPLORE and not tight)

    def _sync_seps(self) -> None:
        wide = not getattr(self, "_narrow", False)
        self._sep1.setVisible(wide and self._ctx == "list")
        self._sep2.setVisible(wide and self._ctx != "spools")   # sans zoom : pas de filet avant le repli

    def _fit_type_box(self) -> None:
        lay = self._row1.layout()
        m = lay.contentsMargins()
        fixed = (sum(w.width() for w in (self.left_btn, self.fav_btn, self.duree_btn, self.refresh_btn, self.right_btn))
                 + self.zoom.sizeHint().width() + (self.nav_pill.sizeHint().width() if self.nav_pill.isVisible() else 0))
        room = self.width() - m.left() - m.right() - lay.spacing() * (lay.count() - 1) - fixed
        self.type_box.set_limit(room - self.TEXT_MIN)
        self.sites_box.set_limit(room - self.TEXT_MIN)

    @staticmethod
    def _separator() -> QFrame:
        f = QFrame()
        f.setProperty("role", "rule")
        f.setFixedSize(1, 20)
        return f

    def _sync_pills(self) -> None:
        """Pastilles des filtres actifs (texte, type, favoris) ; × retire le filtre, « Tout effacer » les retire tous."""
        s = self.state
        items = []
        if s.texte:
            items.append((f"« {s.texte} »", self.texte.clear))
        if s.types:
            items.append((s.types[0].upper(), lambda: self.type_box.setCurrentIndex(0)))
        if s.duree:
            items.append((dict(_duree_items()).get(s.duree, s.duree), lambda: self.state.set_duree("")))
        self._sync_duree()
        if s.favoris:
            items.append((tr("Favoris"), lambda: self.fav_btn.setChecked(False)))
        key = tuple(name for name, _ in items)
        self.clear_all_btn.setVisible(bool(items))
        self._row2.setVisible(bool(items) and self._ctx == "list")      # ligne vide : masquée
        if key == self._pill_key:
            return
        self._pill_key = key
        for w in self._pill_widgets:
            w.deleteLater()
        self._pill_widgets = []
        for i, (name, undo) in enumerate(items):
            chip = QFrame()
            chip.setProperty("role", "chip")
            cl = QHBoxLayout(chip)
            cl.setContentsMargins(10, 0, 2, 0)
            cl.setSpacing(0)
            cl.addWidget(QLabel(name))
            x = QToolButton()
            x.setProperty("role", "chipx")
            x.setText("×")
            x.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            style.name(x, tr("Retirer le filtre : {name}", name=name))
            x.clicked.connect(lambda _c=False, f=undo: f())
            cl.addWidget(x)
            self._pills.insertWidget(i, chip)
            self._pill_widgets.append(chip)

    def paintEvent(self, e) -> None:
        """Fond « header » (bar_b) et filet bas : pas de rôle QSS pour cette barre, donc peints ici."""
        if self._t is None:
            return super().paintEvent(e)
        p = QPainter(self)
        p.fillRect(self.rect(), tk.qcolor(self._t.bar_b))
        p.fillRect(0, self.height() - 1, self.width(), 1, tk.qcolor(self._t.border))
        p.end()

    @staticmethod
    def _step_button(text: str, tip: str, name: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setProperty("role", "zoomstep")
        b.setFixedSize(ZOOM_BTN, ZOOM_BTN)
        b.setAutoRepeat(True)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setToolTip(tip)
        style.name(b, name)
        return b

    def _sync_zoom(self, z: int) -> None:
        """Curseur et boutons −/+ suivent le zoom de l'état (sans reboucler)."""
        self.zoom_slider.blockSignals(True)
        self.zoom_slider.setValue(int(z))
        self.zoom_slider.blockSignals(False)
        self.zoom_out_btn.setEnabled(self.zoom.isEnabled() and z > ZOOM_MIN)
        self.zoom_in_btn.setEnabled(self.zoom.isEnabled() and z < ZOOM_MAX)

    def attach_panel_actions(self, act_left, act_right) -> None:
        """Lie les boutons de panneau aux actions de la fenêtre (icône, infobulle, bascule)."""
        for btn, act, name in ((self.left_btn, act_left, tr("Panneau gauche")), (self.right_btn, act_right, tr("Panneau droit"))):
            self._panel_acts[btn] = act
            style.name(btn, name)
            btn.clicked.connect(lambda _c=False, a=act: a.trigger())
            act.changed.connect(lambda b=btn, a=act: self._mirror(b, a))
            self._mirror(btn, act)

    @staticmethod
    def _mirror(btn: QToolButton, act) -> None:
        btn.setIcon(act.icon())
        btn.setToolTip(act.toolTip())

    def set_tokens(self, t) -> None:
        self._t = t
        self.update()
        self.refresh_btn.set_pixmap(icons.pixmap("refresh", t.text, 16))
        self.explore_spin.set_pixmap(icons.pixmap("refresh", t.accent, 18))
        self.explore_hist_btn.setIcon(icons.icon("chevron-down", t, 14))
        self.explore_gear_btn.setIcon(icons.icon("site-add", t, 16))
        self._bookmark_icon()
        self._sync_scope_btn()
        self._clear_act.setIcon(QIcon(icons.pixmap("x", t.text2, 14)))
        self._fav_icon()
        self.sites_box.fit()
        self.type_box.fit()                       # le thème change police et marges : largeur recalculée

    def set_filters_enabled(self, on: bool) -> None:
        """Filtres : sans effet hors de la grille (vue Dossiers, bibliothèque vide)."""
        for w in (self.type_box, self.duree_btn, self.texte, self.zoom, self.fav_btn):
            w.setEnabled(on)
        self._sync_zoom(self.zoom_slider.value())

    def _fav_icon(self) -> None:
        if self._t is not None:
            on = self.fav_btn.isChecked()
            self.fav_btn.setIcon(icons.icon("heart-fill" if on else "heart", self._t, 16, accent=on))
            self.duree_btn.setIcon(icons.icon("clock", self._t, 16, accent=bool(self.state.duree)))

    def _open_duree_menu(self) -> None:
        self._sync_duree()                            # le clic a basculé l'état coché : il suit le filtre
        self._duree_menu.exec(self.duree_btn.mapToGlobal(self.duree_btn.rect().bottomLeft()))

    def _sync_duree(self) -> None:
        """Bouton et menu de durée suivent l'état (choix, × de la pastille, « Tout effacer »)."""
        on = bool(self.state.duree)
        self.duree_btn.setChecked(on)
        self._duree_actions.get(self.state.duree, self._duree_actions[""]).setChecked(True)
        tip = tr("Filtrer par durée de broderie")
        self.duree_btn.setToolTip(f"{tip} : {self._duree_actions[self.state.duree].text()}" if on else tip)
        self._fav_icon()

    def _sync_pill(self) -> None:
        """Pastille de navigation : « motifs comme X » (✕ = clear_similar) ou collection ouverte (✕ = tout afficher)."""
        s = self.state
        if s.scope == SCOPE_SIMILAR:
            kw = dict(title=s.similar_title, n=len(s.similar_ids))
            text = tr("Motifs comme « {title} » ({n}) ✕", **kw)
            name = tr("Motifs comme « {title} » ({n}), quitter", **kw)
            tip = tr("Revenir à tous les motifs")
        elif s.scope == SCOPE_COLLECTION and s.collection is not None:
            kw = dict(title=s.collection_title())
            text, tip = tr("Collection « {title} » ✕", **kw), tr("Quitter la collection")
            name = tr("Collection « {title} », quitter", **kw)
        else:
            self.nav_pill.setVisible(False)
            return
        self.nav_pill.setText(text)
        self.nav_pill.setToolTip(tip)
        style.name(self.nav_pill, name)
        self.nav_pill.setVisible(self._ctx == "list")
        self._fit_type_box()

    def _pill_clicked(self) -> None:
        if self.state.scope == SCOPE_SIMILAR:
            self.state.clear_similar()
        else:
            self.state.set_collection(None)

    def _fav_toggled(self, on: bool) -> None:
        self._fav_icon()
        self.state.set_favoris(on)

    def _sync_fav(self) -> None:
        """Le filtre peut être remis à zéro ailleurs (clear_filters) : le bouton suit l'état."""
        if self.fav_btn.isChecked() != self.state.favoris:
            self.fav_btn.blockSignals(True)
            self.fav_btn.setChecked(self.state.favoris)
            self.fav_btn.blockSignals(False)
            self._fav_icon()

    def _text_changed(self, v: str) -> None:
        if self._ctx == "spools":
            self._spool_text = v
            self.spools_search.emit(v)
        elif self._scope == SEARCH_LIBRARY:
            self.state.set_texte(v)

    def set_context(self, ctx: str) -> None:
        """Affiche seulement les contrôles utiles à la page : "list", "folders", "empty", "spools", "key" ou "atelier"."""
        spools = ctx == "spools"
        if spools != (self._ctx == "spools"):          # texte propre à chaque contexte (grille / bobines)
            self.texte.blockSignals(True)
            self.texte.setText(self._spool_text if spools else self.state.texte)
            self.texte.blockSignals(False)
            self.texte.setCursorPosition(0)
            self._sync_clear()
        self._ctx = ctx
        self._sync_tag_chips()
        self._sync_pill()
        self._sync_placeholder()
        self._sync_explore_tools()
        self.zoom.setVisible(ctx == "list")
        self._sync_seps()
        self._sync_page_tools()
        self._row2.setVisible(ctx == "list" and bool(self._pill_widgets))
        self.texte.setVisible(ctx in ("list", "spools", "empty"))
        self._gap.setVisible(ctx not in ("list", "spools", "atelier", "empty"))
        self._row1.layout().setStretchFactor(self._page_right, 1 if ctx == "atelier" else 0)    # Atelier : outils de droite calés au bord
        self.refresh_btn.setVisible(ctx not in ("spools", "key", "atelier"))     # rescan des dossiers : sans objet ici

    def set_scanning(self, on: bool) -> None:
        self.refresh_btn.spin(on)
        self.refresh_btn.setEnabled(not on)
        self.refresh_btn.setToolTip(tr("Scan en cours…") if on else tr("Rescanner les dossiers sources (⌘R)"))

    def _fill_types(self, counts: dict[str, int], total: int) -> None:
        """Formats reconnus et présents seulement (plus celui qui est filtré)."""
        cur = self.state.types[0] if self.state.types else ""
        self.type_box.blockSignals(True)
        self.type_box.clear()
        self.type_box.addItem(tr("Tous les types") + (f"  ({spaced(total)})" if total and not cur else ""), "")
        for ext in EXTENSIONS:
            if counts.get(ext) or ext == cur:
                self.type_box.addItem(f"{ext.upper()}  ({spaced(counts.get(ext, 0))})", ext)
        self.type_box.setCurrentIndex(max(0, self.type_box.findData(cur)))
        self.type_box.blockSignals(False)
        self.type_box.fit()

    def _type_chosen(self, _i: int) -> None:
        v = self.type_box.currentData()
        self.state.set_types((v,) if v else ())

    def _reset(self, res) -> None:
        self._fill_types(res.type_counts, res.total)

    def clear_all(self) -> None:
        if self._ctx != "spools":
            self.texte.blockSignals(True)
            self.texte.clear()
            self.texte.blockSignals(False)
            self._clear_act.setVisible(False)
        self.type_box.blockSignals(True)
        self.type_box.setCurrentIndex(0)
        self.type_box.blockSignals(False)
        self.type_box.fit()
        self.state.clear_filters()
