"""Fenêtre principale : barre latérale à blocs (gauche), grille (centre), panneau à onglets (droite)."""
from __future__ import annotations

import base64
import dataclasses

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QLabel, QMainWindow, QMenu, QProgressBar, QPushButton,
                               QSizePolicy, QSplitter, QStackedWidget, QStatusBar, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

from core import grouping, transfer
from core.indexer import ScanResult
from core.models import Filtres
from core.repos.families import FamilyRepo
from ui import catalogue_query as cq
from ui import anim, dialogs, link as lk, send_queue as sq, share, style
from ui.actions import Actions
from ui.context import AppContext
from ui.dongle_service import DongleState
from ui.onboarding.wizard import OnboardingWizard
from ui.settings import SettingsDialog
from ui.widgets.key_files_dialog import KeyFilesDialog
from ui.widgets.send_dialog import KEY_HOOPS, KEY_LONG, SendDialog
from ui.state import (CatalogueState, SCOPE_ALL, SCOPE_CONVERT, SCOPE_FAVORITES, SCOPE_FOLDER, SCOPE_RECENT,
                      ZOOM_DEFAULT)
from ui.theme import icons
from ui.theme.controller import AUTO, JOUR, NUIT, ThemeController
from ui import convert_service as cs
from ui.thumbs import ThumbLoader
from ui.widgets.activity_panel import ActivityPanel
from ui.widgets.convert_banner import ConvertBanner
from ui.widgets.empty_state import DropOverlay, EmptyState
from ui.widgets.favorites_panel import FavoritesPanel
from ui.widgets.filter_bar import FilterBar, plural
from ui.widgets.folder_view import FolderView
from ui.widgets.folders_tree import DossiersTree, LibraryList
from ui.widgets.grid import MotifGrid
from ui.widgets.indexing_widget import summarize
from ui.widgets.library_switcher import LibrarySwitcher
from ui.widgets.machine_card import MachineCard
from ui.widgets.machine_dock import MachineOverlay
from ui.widgets.preview_dialog import PreviewDialog
from ui.widgets.size_widgets import size_block_reason, size_menu_text
from ui.widgets.properties import PropertiesPanel, reveal
from ui.widgets.right_panel import PanelTab, RightPanel
from ui.widgets.sidebar import BLOCKS, Sidebar, SidebarSection
from ui.widgets.tags_panel import TagsPanel
from ui.widgets.toast import Toast

KEY_VIEW = "view_mode"                    # réglage persisté : « folders » ou « list » (grille, défaut)
KEY_GEOMETRY = "window_geometry"
KEY_SPLIT = "window_splits"
KEY_PANELS = "window_panels"               # {"left": bool, "right": bool, "tab": str}
KEY_PINNED = "machine_pinned"              # bloc Machine épinglé en overlay (réglage global)
KEY_GROUPING = "grouping_version"
GROUPING_VERSION = 3                       # relance le regroupement des variantes au prochain démarrage
SEND_LABEL = "Envoyer vers ma machine"
VIEW_FOLDERS, VIEW_LIST = "folders", "list"
PAGE_EMPTY, PAGE_LIST, PAGE_FOLDERS = 0, 1, 2
FLAT_SCOPES = ("favorites", "recent", "alerts", "to_convert")      # portées toujours en grille plate
MIN_SIZE = (820, 560)
LEFT_W = (180, 220, 340)                  # min / défaut / max
RIGHT_W = (240, 290, 420)


class MainWindow(QMainWindow):

    settings_requested = Signal()
    wizard_requested = Signal()
    # Demande de conversion en EXP (ids d'unités : cartes ou familles de tailles). Émise par le lien de la bulle
    # d'alertes et par la bannière « À convertir » ; `convert_units` lance le job (ui.convert_service).
    convert_requested = Signal(list)

    def __init__(self, ctx: AppContext, theme: ThemeController | None = None) -> None:
        super().__init__()
        self._ctx = ctx
        self.theme = theme or ThemeController(ctx.settings, parent=self)
        self.state = CatalogueState(ctx, parent=self)
        self.loader = ThumbLoader(ctx, parent=self)
        self.actions_io = Actions(ctx, self.state, self.loader.store, self, parent=self)
        self._scope = cq.Scope()
        self._has_folders = False
        self.preview_dialog: PreviewDialog | None = None
        self.setWindowTitle("Broderie Catalogue")
        self.setUnifiedTitleAndToolBarOnMac(True)
        self.setMinimumSize(*MIN_SIZE)
        self.resize(1280, 800)

        self._build_left()
        self._build_center()
        self._build_dock()
        self.properties = PropertiesPanel(ctx, self.state)
        self.favorites = FavoritesPanel(ctx, self.state, self.loader)
        self.activity = ActivityPanel(ctx)
        self.right = RightPanel([PanelTab("properties", "Propriétés", self.properties),
                                 PanelTab("favorites", "Favoris", self.favorites),
                                 PanelTab("activity", "Activité", self.activity)])
        self.right.setMinimumWidth(RIGHT_W[0])
        self.right.setMaximumWidth(RIGHT_W[2])
        self._build_actions()
        self._build_toolbar()
        self._build_status_bar()
        self._build_menus()

        self.split = QSplitter()
        self.split.addWidget(self.left_panel)
        self.split.addWidget(self.center_host)
        self.split.addWidget(self.right)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setChildrenCollapsible(False)
        self.setCentralWidget(self.split)
        self.split.setSizes([LEFT_W[1], 1280 - LEFT_W[1] - RIGHT_W[1], RIGHT_W[1]])

        st = self.state
        st.reset.connect(self._on_results)
        st.query_started.connect(self._update_empty)
        st.selection_changed.connect(self._selection_changed)
        st.scope_changed.connect(self._scope_changed)
        st.filters_changed.connect(self._update_empty)
        st.data_changed.connect(self._data_changed)
        st.art_changed.connect(self.loader.clear)
        st.data_changed.connect(self._refresh_library)
        self.grid.preview_requested.connect(self.open_preview)
        self.grid.favorite_requested.connect(lambda mid: self.toggle_favorite([mid]))
        self.grid.convert_requested.connect(self.convert_requested)
        self.convert_banner.convert_requested.connect(self.convert_requested)
        self.convert_requested.connect(self.convert_units)
        self._index_pending = False             # indexation différée jusqu'à la fin d'une conversion
        self.convert = cs.ConvertService(ctx, parent=self)
        self.convert.started.connect(self._convert_started)
        self.convert.tile.connect(self._convert_tile)
        self.convert.progress.connect(self._convert_progress)
        self.convert.finished.connect(self._convert_finished)
        self.convert.failed.connect(self._convert_failed)
        self.convert_banner.cancel_requested.connect(self.convert.cancel)
        self.convert_banner.summary_dismissed.connect(self._update_banner)
        self.grid.context_requested.connect(self._grid_menu)
        self.actions_io.progress.connect(self._io_progress)
        self.actions_io.busy_changed.connect(self._io_busy)
        self.actions_io.message.connect(self._io_message)
        ctx.indexing.started.connect(self._index_started)
        ctx.indexing.progress.connect(self._index_progress)
        ctx.indexing.finished.connect(self._index_finished)
        ctx.indexing.failed.connect(self._index_failed)
        ctx.autotag.started.connect(self._autotag_started)
        ctx.autotag.progress.connect(self._autotag_progress)
        ctx.autotag.finished.connect(self._autotag_finished)
        ctx.autotag.failed.connect(lambda msg: self._autotag_done(f"Tags automatiques : {msg}"))
        ctx.autotag.notice.connect(lambda msg: self.toast.say(msg))
        ctx.autotag.card_started.connect(self.grid.set_autotag_tile)
        ctx.database_changed.connect(lambda: self.grid.set_autotag_tile(None))
        for sig in (ctx.autotag.card_done, ctx.autotag.finished, ctx.autotag.failed, ctx.autotag.started):
            sig.connect(lambda *_a: self.grid.set_autotag_tile(None))
        ctx.dongle.state_changed.connect(self._on_dongle)
        ctx.link.changed.connect(self._on_link)
        ctx.link.fake_changed.connect(self._on_fake)
        ctx.queue.changed.connect(lambda: self.right.set_badge("activity", ctx.queue.pending))
        ctx.queue.job_finished.connect(self._job_finished)
        self.favorites.chosen.connect(self._favorite_chosen)
        self.favorites.preview_requested.connect(self.open_preview)
        self.favorites.context_requested.connect(lambda _mid, pos: self._grid_menu(pos))
        self.right.tab_changed.connect(lambda _t: self._save_panels())
        self.properties.send_requested.connect(lambda: self.open_send())
        ctx.sender.running_changed.connect(self._update_send_actions)
        self.send_dialog: SendDialog | None = None
        self._forced_size: dict[int, int] = {}      # sélection -> carte (taille) imposée le temps d'un envoi
        self.key_files_dialog: KeyFilesDialog | None = None
        ctx.database_changed.connect(self.reload)
        self.theme.changed.connect(self._retheme)
        self.settings_requested.connect(lambda: self.open_settings())
        self.wizard_requested.connect(self.run_onboarding)
        self.settings_dialog: SettingsDialog | None = None
        self.wizard: OnboardingWizard | None = None
        self.startup_dialog = None
        self._retheme()
        self._on_dongle(ctx.dongle.state)
        self._on_fake(ctx.link.fake)
        self._restore_geometry()
        self.reload()
        self.loader.maintain()
        self._regroup_if_needed()
        self.grid.setFocus()

    # --- fenêtres secondaires ---------------------------------------------------------------
    def open_settings(self, tab: str | None = None) -> None:
        if self.settings_dialog is None:
            dlg = SettingsDialog(self._ctx, self, theme=self.theme, sidebar=self.left_panel)
            dlg.general.machine_image_changed.connect(self.machine_card.refresh_art)
            dlg.wizard_requested.connect(lambda: (dlg.accept(), self.run_onboarding()))
            dlg.finished.connect(lambda _r: setattr(self, "settings_dialog", None))
            self.settings_dialog = dlg
        if tab:
            self.settings_dialog.show_tab(tab)
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def run_onboarding(self) -> None:
        if self.wizard is None:
            wiz = OnboardingWizard(self._ctx, self)
            wiz.finished.connect(lambda _r: setattr(self, "wizard", None))
            wiz.finished.connect(wiz.deleteLater)
            self.wizard = wiz
        self.wizard.show()
        self.wizard.raise_()

    # --- construction : gauche ------------------------------------------------------------------
    def _build_left(self) -> None:
        ctx = self._ctx
        self.machine_card = MachineCard(ctx)
        self.machine_card.configure_requested.connect(lambda: self.open_settings("link"))
        self.machine_card.files_requested.connect(lambda: self.open_key_files())
        self.machine_card.retry_requested.connect(ctx.dongle.check_now)
        self.machine_card.fake_requested.connect(lambda on: ctx.link.set_fake(on))
        self.library_switcher = LibrarySwitcher(ctx, say=lambda text: self.toast.say(text))
        self.library = LibraryList(ctx, self.state)
        self.sidebar = DossiersTree(ctx, self.state)
        self.sidebar.add_requested.connect(self.add_folder)
        self.sidebar.remove_requested.connect(self.remove_folder)
        self.sidebar.reveal_requested.connect(reveal)
        self.sidebar.itemSelectionChanged.connect(self._update_folder_actions)
        self.tags_panel = TagsPanel(ctx, self.state)
        self.add_btn = QToolButton()
        self.add_btn.setFixedSize(22, 22)
        self.add_btn.setIconSize(QSize(14, 14))
        self.add_btn.setToolTip("Ajouter un dossier source (⌘O)")
        style.name(self.add_btn, "Ajouter un dossier source")
        self.add_btn.clicked.connect(lambda: self.add_folder())

        self.left_panel = Sidebar(ctx.settings)
        self.left_panel.setMinimumWidth(LEFT_W[0])
        self.left_panel.setMaximumWidth(LEFT_W[2])
        self.left_panel.set_header(self.library_switcher)
        machine_host = QWidget()
        ml = QVBoxLayout(machine_host)
        ml.setContentsMargins(6, 0, 6, 0)
        ml.addWidget(self.machine_card)
        self.pin_btn = QToolButton()
        self.pin_btn.setCheckable(True)
        self.pin_btn.setFixedSize(22, 22)
        self.pin_btn.setIconSize(QSize(14, 14))
        self._sync_pin_texts(False)
        bodies = {"machine": (machine_host, 0, (self.pin_btn,)), "library": (self._inset(self.library), 0, ()),
                  "folders": (self._inset(self.sidebar), 3, (self.add_btn,)),
                  "tags": (self.tags_panel, 2, (self.tags_panel.add_btn, self.tags_panel.rename_btn,
                                                self.tags_panel.delete_btn))}
        for sid, title in BLOCKS:
            body, stretch, acts = bodies[sid]
            self.left_panel.add(SidebarSection(sid, title, body, stretch, acts))
        self.left_panel.sections["machine"].extra_menu = self.machine_card.build_menu
        self.machine_card.drop_check = self._machine_drop_reason
        self.machine_card.motifs_dropped.connect(self._machine_dropped)

    # --- bloc Machine : épinglage en overlay ----------------------------------------------------------------
    def _build_dock(self) -> None:
        self._pinned = False
        self._machine_temp = False                  # bloc masqué affiché le temps d'un dépôt
        self.machine_overlay = MachineOverlay(self.center)
        self.pin_btn.toggled.connect(lambda on: self.set_machine_pinned(on))
        self.left_panel.blocks_changed.connect(lambda: self.machine_overlay.sync(self._pinned))
        if self._ctx.settings.get(KEY_PINNED, False) is True:
            self.set_machine_pinned(True, animate=False, persist=False)

    def _sync_pin_texts(self, on: bool) -> None:
        tip = "Désépingler : remettre le bloc Machine dans la barre latérale" if on \
            else "Épingler le bloc Machine au-dessus du contenu"
        self.pin_btn.setToolTip(tip)
        style.name(self.pin_btn, "Épingler le bloc Machine", "activé" if on else "désactivé")
        if hasattr(self, "theme"):
            self.pin_btn.setIcon(icons.icon("pin", self.theme.tokens, 14, accent=on))

    @property
    def machine_pinned(self) -> bool:
        return self._pinned

    def set_machine_pinned(self, on: bool, animate: bool = True, persist: bool = True) -> None:
        """Épingle le bloc Machine en overlay flottant (coin bas gauche du contenu) ou le redocke dans la sidebar."""
        on = bool(on)
        if self.pin_btn.isChecked() != on:
            self.pin_btn.blockSignals(True)
            self.pin_btn.setChecked(on)
            self.pin_btn.blockSignals(False)
        if on != self._pinned:
            self._pinned = on
            if on:
                self.machine_overlay.adopt(self.left_panel.take("machine"))
            else:
                self.machine_overlay.release()
                self.left_panel.put_back("machine")
                if animate:
                    anim.fade_in(self.left_panel.sections["machine"], anim.NORMAL)
            self.machine_overlay.sync(on, animate)
            if persist:
                self._ctx.settings.set(KEY_PINNED, on)
        self._sync_pin_texts(on)
        if hasattr(self, "key_status"):             # absente quand l'état épinglé est restauré au démarrage
            self._sync_key_status()

    @staticmethod
    def _inset(w: QWidget) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(6, 0, 4, 0)
        lay.addWidget(w)
        return host

    # --- construction : centre ------------------------------------------------------------------
    def _build_center(self) -> None:
        self.center = QStackedWidget()
        self.center.setObjectName("CenterPanel")
        self.center_host = QWidget()
        host = QVBoxLayout(self.center_host)
        host.setContentsMargins(0, 0, 0, 0)
        host.setSpacing(0)
        # page 0 : pas de dossier
        empty = self.empty_state = EmptyState()
        self.empty_label = empty.label
        self.empty_btn = empty.button
        self.empty_btn.clicked.connect(lambda: self._empty_action())
        # page 1 : grille
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        self.filter_bar = FilterBar(self.state)
        self.filter_bar.refresh_requested.connect(lambda: self.reanalyse())
        host.addWidget(self.filter_bar)
        self.convert_banner = ConvertBanner()           # visible seulement dans la vue « À convertir »
        self.convert_banner.setVisible(False)
        host.addWidget(self.convert_banner)
        host.addWidget(self.center, 1)
        self.grid = MotifGrid(self.state, self.loader)
        self.toast = Toast(self.center)
        self.message = QWidget()
        ml = QVBoxLayout(self.message)
        ml.addStretch(1)
        self.message_label = QLabel()
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setProperty("role", "section")
        style.name(self.message_label, "Message de la grille")
        self.message_btn = QPushButton("Effacer les filtres")
        self.message_btn.clicked.connect(self.filter_bar.clear_all)
        ml.addWidget(self.message_label)
        ml.addWidget(self.message_btn, 0, Qt.AlignmentFlag.AlignCenter)
        ml.addStretch(1)
        self.grid_stack = QStackedWidget()
        self.grid_stack.addWidget(self.grid)
        self.grid_stack.addWidget(self.message)
        pl.addWidget(self.grid_stack, 1)
        self.center.addWidget(empty)
        self.center.addWidget(page)
        self.folder_view = FolderView(self._ctx)
        self.folder_view.index_requested.connect(self.request_index)
        self.folder_view.location_changed.connect(self._update_view_actions)
        self.folder_view.selection_changed.connect(self.state.set_selection)
        self.folder_view.preview_requested.connect(self.open_preview)
        self.folder_view.context_requested.connect(self._grid_menu)
        self.center.addWidget(self.folder_view)            # index 2 : vue par dossiers
        self.drop_overlay = DropOverlay(self.center_host)
        self.setAcceptDrops(True)
        self.center.currentChanged.connect(lambda _i: self._update_view_actions())
        self.center.currentChanged.connect(lambda i: self.filter_bar.set_filters_enabled(i == PAGE_LIST))
        self.filter_bar.set_filters_enabled(self.center.currentIndex() == PAGE_LIST)

    # --- actions -------------------------------------------------------------------------------------
    def _act(self, text: str, slot=None, keys=None, icon: str | None = None, checkable=False) -> QAction:
        a = QAction(text, self)
        a.setCheckable(checkable)
        if keys:
            seqs = [QKeySequence(k) for k in ([keys] if isinstance(keys, str) else keys)]
            a.setShortcuts(seqs)
        if icon:
            a.setProperty("iconname", icon)
        if slot:
            a.triggered.connect(slot)
        return a

    def _build_actions(self) -> None:
        self.act_add = self._act("Ajouter un dossier", lambda: self.add_folder(), "Ctrl+O", "folder-plus")
        self.act_remove = self._act("Retirer le dossier", lambda: self.remove_folder(), None, "folder-minus")
        self.act_reindex = self._act("Rescanner les dossiers", lambda: self.reanalyse(), "Ctrl+R", "refresh")
        self.act_reindex_all = self._act("Tout réanalyser", lambda: self.reanalyse(force=True), "Ctrl+Alt+R")
        self.act_zoom_out = self._act("Zoom arrière", lambda: self.state.zoom_by(-1), "Ctrl+-", "zoom-out")
        self.act_zoom_in = self._act("Zoom avant", lambda: self.state.zoom_by(1), ["Ctrl+=", "Ctrl++"], "zoom-in")
        self.act_zoom_reset = self._act("Taille par défaut", lambda: self.state.set_zoom(ZOOM_DEFAULT), "Ctrl+0")
        self.act_usb = self._act("Copier sur clé USB", lambda: self.actions_io.copy_to_volume(),
                                 "Ctrl+Shift+U", "usb")
        self.act_pdf = self._act("Enregistrer en PDF", lambda: self.actions_io.save_pdf(), "Ctrl+Shift+S", "pdf")
        self.act_print = self._act("Imprimer le catalogue", lambda: self.actions_io.print_catalogue(),
                                   "Ctrl+P", "printer")
        self.act_send = self._act(SEND_LABEL, lambda: self.send_selection(),
                                  ["Ctrl+Return", "Ctrl+Enter"], "send")
        self.act_send.setEnabled(False)
        self.act_key_files = self._act("Fichiers sur la clé…", lambda: self.open_key_files())
        self.act_reveal = self._act("Voir la source", lambda: self.reveal_selection(), "Ctrl+Shift+O", "reveal")
        self.act_reveal.setEnabled(False)
        self.act_fav = self._act("Ajouter aux favoris", lambda: self.toggle_favorite(), "Ctrl+D", "heart")
        self.act_fav.setEnabled(False)
        self.act_clear = self._act("Effacer les filtres", lambda: self.filter_bar.clear_all(), "Ctrl+Shift+F")
        self.act_find = self._act("Rechercher", lambda: self.focus_search(), "Ctrl+F")
        self.act_select_all = self._act("Tout sélectionner dans la grille", lambda: self.grid.select_all(),
                                        "Ctrl+A")
        self.act_preview = self._act("Grand aperçu", lambda: self._preview_current())
        self.act_preview.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self.act_preview.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.grid.addAction(self.act_preview)
        self.act_left = self._act("Panneau gauche", lambda c: self.set_left_shown(c), "Ctrl+Alt+S", None, True)
        self.act_left.setChecked(True)
        self.act_right = self._act("Panneau droit", lambda c: self.set_right_shown(c), "Ctrl+Alt+I",
                                   None, True)
        self.act_right.setChecked(True)
        self.filter_bar.attach_panel_actions(self.act_left, self.act_right)
        self.tab_actions = []
        for i, tab in enumerate(self.right.tabs, 1):
            self.tab_actions.append(self._act(f"Onglet {tab.title}", lambda _c=False, t=tab.id: self.show_tab(t),
                                              f"Ctrl+Alt+{i}"))
        self.act_settings = self._act("Paramètres…", lambda: self.open_settings(), "Ctrl+,", "settings")
        self.act_settings.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.act_wizard = self._act("Relancer l'assistant…", self.wizard_requested)
        self.act_fake = self._act("Mode simulation", lambda c: self._toggle_fake(c), None, None, True)
        self.act_startup = self._act("État de l'application…", lambda: self.show_startup(force=True))
        self.act_quit = self._act("Quitter", self.close, "Ctrl+Q")
        self.act_quit.setMenuRole(QAction.MenuRole.QuitRole)
        self.act_view_folders = self._act("Dossiers", None, "Ctrl+1", None, True)
        self.act_view_list = self._act("Grille", None, "Ctrl+2", None, True)
        self.act_parent = self._act("Dossier parent", lambda: self.folder_view.go_parent(), "Ctrl+Up")
        self.act_parent.setEnabled(False)
        self.view_group = QActionGroup(self)
        self.view_group.setExclusive(True)
        for act, mode in ((self.act_view_folders, VIEW_FOLDERS), (self.act_view_list, VIEW_LIST)):
            self.view_group.addAction(act)
            act.triggered.connect(lambda _c=False, m=mode: self._choose_view(m))
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for mode, text in ((AUTO, "Thème automatique"), (JOUR, "Thème Jour"), (NUIT, "Thème Nuit")):
            a = self._act(text, None, None, None, True)
            self.theme_group.addAction(a)
            a.triggered.connect(lambda _c=False, m=mode: self.theme.set_mode(m))
            self.theme_actions[mode] = a
        self.act_reindex.setEnabled(True)
        self.act_reindex_all.setEnabled(True)
        self._update_folder_actions()

    def _build_toolbar(self) -> None:
        tb = QToolBar("Barre supérieure")
        tb.setObjectName("MainToolbar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.addToolBar(tb)
        tb.setIconSize(QSize(16, 16))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.title_label = QLabel("Broderie Catalogue")
        self.title_label.setProperty("role", "strong")
        self.title_label.setContentsMargins(6, 0, 6, 0)
        tb.addWidget(self.title_label)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tb.addWidget(spacer)
        self.fake_pill = QLabel("Simulation")
        self.fake_pill.setProperty("role", "badge")
        self.fake_pill.setToolTip("Machine et clé fictives : rien n'est envoyé à une vraie machine")
        style.name(self.fake_pill, "Mode simulation actif")
        self.fake_pill_act = tb.addWidget(self.fake_pill)
        tb.addAction(self.act_settings)
        self.act_settings.setToolTip("Paramètres (⌘,)")
        self.toolbar = tb

    def _build_status_bar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        sb.setSizeGripEnabled(False)
        self.count_label = QLabel()
        self.count_label.setMargin(4)
        style.name(self.count_label, "Nombre de motifs")
        self.index_label = QLabel()
        style.name(self.index_label, "État de l'indexation")
        self.index_label.setMargin(4)
        self.index_bar = QProgressBar()
        self.index_bar.setMaximumWidth(220)
        style.name(self.index_bar, "Progression de l'indexation en arrière-plan")
        self.index_cancel = QPushButton("Annuler")
        style.name(self.index_cancel, "Annuler l'indexation")
        self.index_cancel.clicked.connect(self._cancel_background)
        self.key_status = QLabel()
        style.name(self.key_status, "État de la clé")
        self.key_status.setContentsMargins(8, 0, 12, 0)
        for w in (self.count_label, self.index_label, self.index_bar, self.index_cancel):
            sb.addWidget(w)
        sb.addPermanentWidget(self.key_status)
        self._set_index_visible(False)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("Fichier")
        for a in (self.act_add, self.act_remove, self.act_reindex, self.act_reindex_all):
            m.addAction(a)
        m.addSeparator()
        for a in (self.act_usb, self.act_pdf, self.act_print):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.act_startup)
        m.addAction(self.act_wizard)
        m.addAction(self.act_settings)
        m.addAction(self.act_quit)
        mo = mb.addMenu("Motif")
        for a in (self.act_preview, self.act_reveal, self.act_send, self.act_fav, self.act_key_files, self.act_fake):
            mo.addAction(a)
        e = mb.addMenu("Édition")
        e.addAction(self.act_find)
        e.addAction(self.act_clear)
        e.addAction(self.act_select_all)
        v = mb.addMenu("Présentation")
        v.addAction(self.act_view_list)
        v.addAction(self.act_view_folders)
        v.addAction(self.act_parent)
        v.addSeparator()
        for a in (self.act_zoom_in, self.act_zoom_out, self.act_zoom_reset, self.act_preview):
            v.addAction(a)
        v.addSeparator()
        v.addAction(self.act_left)
        v.addAction(self.act_right)
        for a in self.tab_actions:
            v.addAction(a)
        v.addSeparator()
        for a in self.theme_actions.values():
            v.addAction(a)

    # --- thème ----------------------------------------------------------------------------------------
    def _retheme(self, *_a) -> None:
        t = self.theme.tokens
        for a in (self.act_add, self.act_remove, self.act_reindex, self.act_zoom_out, self.act_zoom_in, self.act_usb,
                  self.act_pdf, self.act_print, self.act_settings):
            a.setIcon(icons.icon(a.property("iconname"), t, 18))
        self._sync_panel_buttons()
        self.add_btn.setIcon(icons.icon("plus", t, 14))
        self._sync_pin_texts(self._pinned)
        self.machine_overlay.set_tokens(t)
        self.library_switcher.set_tokens(t)
        self.empty_state.set_tokens(t)
        self.drop_overlay.set_tokens(t)
        for w in (self.left_panel, self.machine_card, self.library, self.sidebar, self.tags_panel, self.filter_bar,
                  self.convert_banner, self.right):
            w.set_tokens(t)
        self._rebuild_tree()
        self.grid.delegate.set_tokens(t)
        self.grid.viewport().update()
        self._sync_theme_controls()

    def _rebuild_tree(self) -> None:
        self.sidebar.rebuild()
        self.library.rebuild(self.sidebar.total)

    def _refresh_library(self) -> None:
        self.library.rebuild(self.sidebar.total)

    def _sync_theme_controls(self) -> None:
        mode = self.theme.mode
        for m, a in self.theme_actions.items():
            a.blockSignals(True)
            a.setChecked(m == mode)
            a.blockSignals(False)

    # --- géométrie ------------------------------------------------------------------------------------
    def _restore_geometry(self) -> None:
        raw = self._ctx.settings.get(KEY_GEOMETRY)
        if isinstance(raw, str):
            self.restoreGeometry(QByteArray(base64.b64decode(raw)))
        sizes = self._ctx.settings.get(KEY_SPLIT)
        if isinstance(sizes, list) and len(sizes) == 3 and all(isinstance(x, int) for x in sizes):
            self.split.setSizes(sizes)
        self._restore_panels()
        self.left_panel.blocks_changed.connect(self._sync_key_status)
        self.left_panel.sections["machine"].open_changed.connect(lambda *_a: self._sync_key_status())
        self._sync_key_status()

    def save_geometry(self) -> None:
        self._ctx.settings.set(KEY_GEOMETRY, base64.b64encode(bytes(self.saveGeometry())).decode("ascii"))
        if not self.left_panel.isHidden() and not self.right.isHidden():
            self._ctx.settings.set(KEY_SPLIT, self.split.sizes())
        self._save_panels()
        self.state.flush_zoom()

    # --- panneaux -------------------------------------------------------------------------------------
    def _save_panels(self) -> None:
        self._ctx.settings.set(KEY_PANELS, {"left": not self.left_panel.isHidden(),
                                            "right": not self.right.isHidden(), "tab": self.right.current_id})

    def _restore_panels(self) -> None:
        raw = self._ctx.settings.get(KEY_PANELS, {})
        raw = raw if isinstance(raw, dict) else {}
        for act, panel, key in ((self.act_left, self.left_panel, "left"), (self.act_right, self.right, "right")):
            on = bool(raw.get(key, True))
            panel.setVisible(on)
            act.setChecked(on)
        self.right.show_tab(str(raw.get("tab", "properties")))
        self._sync_panel_buttons()

    def _sync_panel_buttons(self) -> None:
        """Icône et infobulle des boutons de repli selon l'état réel des panneaux."""
        t = self.theme.tokens
        for act, panel, side, name, keys in ((self.act_left, self.left_panel, "left", "gauche", "⌥⌘S"),
                                             (self.act_right, self.right, "right", "droit", "⌥⌘I")):
            on = not panel.isHidden()
            act.setIcon(icons.icon(f"sidebar-{side}-{'open' if on else 'closed'}", t, 16))
            act.setToolTip(f"{'Replier' if on else 'Ouvrir'} le panneau {name} ({keys})")

    def set_left_shown(self, on: bool) -> None:
        self.left_panel.setVisible(on)
        self.act_left.setChecked(on)
        self._sync_key_status()
        self._sync_panel_buttons()
        self._save_panels()

    def set_right_shown(self, on: bool) -> None:
        self.right.setVisible(on)
        self.act_right.setChecked(on)
        self._sync_panel_buttons()
        self._save_panels()

    def show_tab(self, tab_id: str) -> None:
        if self.right.isHidden():
            self.set_right_shown(True)
        self.right.show_tab(tab_id)

    # --- données ---------------------------------------------------------------------------------------
    def reload(self) -> None:
        """Reconstruit l'arbre et relance la requête depuis la base."""
        self._has_folders = any(f.enabled for f in self._ctx.folders.list())
        self._rebuild_tree()
        self.tags_panel.refresh()
        self.favorites.schedule()
        self.state.reload()
        self._refresh_page()

    def _regroup_if_needed(self) -> None:
        """Après une mise à jour : regroupe une fois les variantes du catalogue existant (hors thread UI)."""
        ctx = self._ctx
        if ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION or ctx.indexing.running:
            return
        db = ctx.db

        def done(n: int) -> None:
            if ctx.db is db:
                ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)
                if n:
                    self.reload()

        ctx.runner.submit(lambda c: grouping.apply(db, c.cancel), key="regroup", on_result=done)

    def _scope_changed(self) -> None:
        s = self.state
        if s.scope == SCOPE_FOLDER and s.selected_dir is not None:
            self._scope = cq.Scope("folder", s.selected_dir.source_id)
        else:
            self._scope = cq.Scope(s.scope if s.scope != SCOPE_FOLDER else "all")
        self._update_banner()
        self._refresh_page()
        self._update_folder_actions()

    def _update_banner(self) -> None:
        """Bannière « À convertir » : visible dans cette vue seulement, avec les unités du scope (pas la page)."""
        ids: list[int] = []
        ban = self.convert_banner
        if self.state.scope == SCOPE_CONVERT:
            ids = self.state.motifs.unit_ids(Filtres(to_convert=True, inclure_illisibles=False))
        elif ban.summary_active:
            ban.dismiss_summary()
        ban.set_ids(ids)
        ban.setVisible(self.state.scope == SCOPE_CONVERT and (bool(ids) or ban.running or ban.summary_active))

    # --- conversion en EXP ---------------------------------------------------------------------------------
    def convert_units(self, ids: list[int]) -> None:
        """Convertit en EXP les unités `ids` (bannière « À convertir » ou lien de la bulle d'alertes) : une seule
        conversion à la fois, jamais pendant une indexation ; refus annoncé par un toast."""
        if not ids:
            return
        reason = self.convert.start(list(ids))
        if reason:
            self.toast.say(reason)

    def _convert_started(self, n: int) -> None:
        self.convert_banner.set_running(True)
        self._update_banner()
        for a in (self.act_reindex, self.act_reindex_all):
            a.setEnabled(False)

    def _convert_tile(self, uid: int, kind: str, fraction: float, tip: str) -> None:
        if kind == cs.CLEAR:
            self.grid.drop_convert_state(uid)
        else:
            self.grid.set_convert_state(uid, kind, fraction, tip)

    def _convert_progress(self, index: int, total: int, overall: float, name: str) -> None:
        self.convert_banner.set_process(index, total, name, overall)

    def _convert_finished(self, summary: cs.ConvertSummary) -> None:
        """Synthèse dans la bannière (toast si elle n'est pas visible), puis rescan : au rafraîchissement les
        tampons disparaissent et les modèles convertis quittent « À convertir »."""
        ban = self.convert_banner
        ban.show_summary(summary.text, summary.details)
        self._update_banner()
        if not ban.isVisible():
            self.toast.say(summary.text)
        for a in (self.act_reindex, self.act_reindex_all):
            a.setEnabled(not self._ctx.indexing.running)
        pending, self._index_pending = self._index_pending, False
        if (summary.converted or pending) and self._ctx.db is self.convert.db:
            self._ctx.indexing.start()

    def _convert_failed(self, text: str) -> None:
        self.convert_banner.set_running(False)
        self._update_banner()
        for a in (self.act_reindex, self.act_reindex_all):
            a.setEnabled(not self._ctx.indexing.running)
        self.toast.say(text)
        if self._index_pending:                  # indexation différée : lancée malgré l'échec de la conversion
            self._index_pending = False
            self._ctx.indexing.start()

    def _on_results(self, res) -> None:
        self._update_banner()
        self._update_counts()
        self._update_empty()
        self._refresh_page()

    def _selection_changed(self, ids: list[int]) -> None:
        self._update_counts()
        self._update_send_actions()
        self.act_usb.setToolTip("Copier la sélection sur une clé USB" if ids else
                                "Copier le résultat filtré sur une clé USB")

    def _selected_motifs(self) -> list:
        """Motifs sélectionnés : lus dans la grille si possible (aucune requête par motif)."""
        rows = {m.id: m for m in self.grid.motifs.rows}
        out = [rows.get(i) or self.state.motifs.get(i) for i in self.state.selection]
        return [m for m in out if m is not None]

    def send_block(self, motifs: list) -> str | None:
        """Pourquoi l'envoi est indisponible pour ces motifs ; None s'il est possible."""
        if not motifs:
            return "aucun motif sélectionné"
        with_exp = any(m.unit_has_exp for m in motifs)
        if self._ctx.sending and with_exp and not self._ctx.link.fake:
            return "envoi en cours"
        if self._ctx.sending and with_exp:
            return None                      # simulation : l'envoi s'ajoute à la file
        return lk.send_block_reason(self._ctx.link.state, with_exp)

    def _update_send_actions(self, *_a) -> None:
        motifs = self._selected_motifs()
        reason = self.send_block(motifs)
        self.act_send.setEnabled(reason is None)
        self.act_reveal.setEnabled(len(motifs) == 1)
        self.act_fav.setEnabled(bool(motifs))
        self.act_fav.setText("Retirer des favoris" if motifs and all(m.favorite for m in motifs)
                             else "Ajouter aux favoris")
        self.properties.set_send_state(reason)
        self.act_key_files.setEnabled(self._ctx.dongle.url is not None and not self._ctx.sending)
        if self.preview_dialog is not None:
            self.preview_dialog.set_send_state(self.send_block([self._preview_card(self.preview_dialog.motif)]))

    # --- actions sur la sélection ---------------------------------------------------------------------
    def chosen_variant(self, card_id: int) -> int | None:
        """Variante choisie dans Propriétés pour CETTE carte (sélection d'une seule carte), sinon None."""
        p = self.properties
        if p.selected_variant_id is not None and p.selected_card_id == card_id and self.state.selection == [card_id]:
            return p.selected_variant_id
        return None

    def chosen_size(self, sel_id: int) -> int | None:
        """Carte (taille) choisie dans « Tailles » de Propriétés pour CETTE sélection (un seul motif), sinon None."""
        p = self.properties
        if p.selected_size_id is not None and p.selected_card_id == sel_id and self.state.selection == [sel_id]:
            return p.selected_size_id
        return None

    def _send_target(self, sel_id: int) -> int:
        """Motif à envoyer pour un élément de la sélection (représentante d'une unité, ou carte).

        Taille : celle imposée (menu « Envoyer en »), sinon celle choisie dans Propriétés, sinon l'élément lui-même
        (donc la représentante pour une famille : comportement documenté en sélection multiple). Puis la variante
        EXP choisie dans Propriétés si elle appartient à cette taille, sinon la carte (plan sibling/convert)."""
        card = self._forced_size.get(sel_id) or self.chosen_size(sel_id) or sel_id
        vid = self.chosen_variant(sel_id) if card == (self.chosen_size(sel_id) or sel_id) else None
        v = self.state.motifs.get(vid) if vid is not None else None
        return vid if v is not None and v.format == "exp" else card

    def send_size(self, sel_id: int, card_id: int) -> None:
        """Envoie la taille `card_id` de l'unité `sel_id` par le flux habituel (simulation directe ou dialogue)."""
        self._forced_size = {sel_id: card_id}
        try:
            self.send_selection()
        finally:
            self._forced_size = {}

    def reveal_selection(self) -> bool:
        motifs = self._selected_motifs()
        if not motifs:
            return False
        return self.reveal_motif(self.chosen_variant(motifs[0].id) or self.chosen_size(motifs[0].id) or motifs[0].id)

    def reveal_motif(self, motif_id: int) -> bool:
        m = self.state.motifs.get(motif_id)
        path = next((p.abs_path for p in m.paths if not p.missing), "") if m is not None else ""
        if reveal(path):
            return True
        self.toast.say("Fichier introuvable sur le disque")
        return False

    def toggle_favorite(self, ids: list[int] | None = None) -> None:
        """Bascule le favori de la sélection, ou des unités `ids` (cœur d'une vignette : sélection inchangée)."""
        if ids is None:
            motifs = self._selected_motifs()
        else:
            rows = {m.id: m for m in self.grid.motifs.rows}
            motifs = [m for m in (rows.get(i) or self.state.motifs.get(i) for i in ids) if m is not None]
        if motifs:
            on = not all(m.favorite for m in motifs)
            self.state.set_favorite([m.id for m in motifs], on)
            self.toast.say("Ajouté aux favoris" if on else "Retiré des favoris")

    def _favorite_chosen(self, motif_id: int) -> None:
        self.state.set_selection([motif_id])
        row = self.grid.motifs.row_of(motif_id)
        if row >= 0:
            self.grid.scrollTo(self.grid.motifs.index(row))

    def send_selection(self) -> None:
        """Envoi direct en simulation sans point à trancher, sinon dialogue (toujours pour une vraie clé)."""
        motifs = self._selected_motifs()
        reason = self.send_block(motifs)
        if reason is not None:
            self.toast.say(f"Envoi indisponible : {reason}")
            return
        if self._ctx.link.fake and self._quick_send(motifs):
            return
        self.open_send()

    def _quick_send(self, motifs: list) -> bool:
        sources = [transfer.source_from_motif(m) for m in
                   (self.state.motifs.get(self._send_target(m.id)) for m in motifs) if m]
        sources = [x for x in sources if x is not None]
        if not sources or len(sources) != len(motifs):
            return False
        profile = transfer.profile_from_settings(self._ctx.settings.get(KEY_HOOPS))
        plan = transfer.build_plan(sources, [], bool(self._ctx.settings.get(KEY_LONG, False)), profile)
        if any(not it.sendable or it.needs_choice or it.needs_confirmation for it in plan):
            return False                     # avertissement ou choix : le dialogue les montre
        title = motifs[0].title if len(motifs) == 1 else plural(len(motifs))
        self._ctx.queue.enqueue(title, plan, {id(it): transfer.RENAME for it in plan},
                                bool(self._ctx.settings.get(KEY_LONG, False)))
        self.toast.say(f"« {title} » ajouté à la file d'envoi")
        self.show_tab("activity")
        return True

    def _job_finished(self, job: sq.Job) -> None:
        text = {sq.DONE: f"« {job.title} » envoyé", sq.FAILED: f"Échec de l'envoi : {job.detail}",
                sq.CANCELLED: f"« {job.title} » : envoi annulé"}.get(job.status, job.detail)
        n = len(job.warnings or [])
        if n and job.status == sq.DONE:
            text += f" · {n} avertissement{'s' if n > 1 else ''}"
        self.toast.say(text + (" (simulation)" if job.simulated else ""))
        self.properties.refresh_history()
        self._update_send_actions()

    def open_send(self) -> SendDialog | None:
        """Dialogue d'envoi pour la sélection (multi-sélection possible)."""
        if self._ctx.sending:
            return None
        from core.repos import MotifRepo
        repo = MotifRepo(self._ctx.db)
        sources, missing = [], []
        for i in self.state.selection:
            m = repo.get(self._send_target(i) if len(self.state.selection) == 1 else i)
            if m is None:
                continue
            src = transfer.source_from_motif(m)
            (sources.append(src) if src else missing.append(m.title))
        if not sources:
            dialogs.notify(self, "Envoi impossible", "Aucun fichier disponible pour la sélection.")
            return None
        dlg = SendDialog(self._ctx, sources, missing, self)
        dlg.finished.connect(lambda _r: (setattr(self, "send_dialog", None), self.properties.refresh_history(),
                                         self._update_send_actions()))
        self.send_dialog = dlg
        dlg.show()
        return dlg

    # --- dépôt de motifs sur le bloc Machine -----------------------------------------------------------------
    def _motifs_of(self, ids: list[int]) -> list:
        rows = {m.id: m for m in self.grid.motifs.rows}
        return [m for m in (rows.get(i) or self.state.motifs.get(i) for i in ids) if m is not None]

    def _machine_drop_reason(self, ids: list[int]) -> str | None:
        """Pourquoi ces motifs ne peuvent pas être envoyés ; None si le dépôt est acceptable."""
        return self.send_block(self._motifs_of(ids))

    def _machine_dropped(self, ids: list[int]) -> None:
        """Dépôt accepté : met le bloc en avant, sélectionne les motifs puis ouvre le flux d'envoi validé."""
        reason = self._machine_drop_reason(ids)
        if reason is not None:
            self.toast.say(f"Envoi indisponible : {reason}")
            return
        self.focus_machine()
        self.state.set_selection(ids)
        # hors de la boucle de glissement : la boîte de dialogue s'ouvre une fois le dépôt terminé
        QTimer.singleShot(0, self._send_after_drop)

    def focus_machine(self) -> None:
        """Rend le bloc Machine visible (déplie, affiche s'il est masqué) et le fait pulser."""
        lp = self.left_panel
        sec = lp.sections["machine"]
        if not lp.is_shown("machine"):
            lp.reveal("machine")
            self._machine_temp = True
            self.machine_overlay.sync(self._pinned)
        sec.set_open(True)
        self.machine_card.pulse()

    def _send_after_drop(self) -> None:
        # toujours le dialogue (choix de taille, avertissements, confirmation), même en simulation
        dlg = self.open_send()
        if dlg is None:
            self.toast.say("Envoi indisponible : un envoi est déjà en cours")
        if self._machine_temp:
            self._machine_temp = False
            if dlg is not None:
                dlg.finished.connect(lambda _r: self.left_panel.conceal("machine"))
            else:
                self.left_panel.conceal("machine")

    def open_key_files(self) -> KeyFilesDialog:
        dlg = KeyFilesDialog(self._ctx, self)
        dlg.show()
        self.key_files_dialog = dlg
        return dlg

    def _data_changed(self) -> None:
        self.grid.viewport().update()
        self._update_send_actions()

    def _update_counts(self) -> None:
        n, sel = self.state.total, len(self.state.selection)
        text = plural(n)
        if sel:
            text += f", {sel} sélectionné" + ("s" if sel > 1 else "")
        self.count_label.setText(text)

    def _update_empty(self, *_a) -> None:
        s = self.state
        if s.query_pending:
            return
        if s.total > 0:
            self.grid_stack.setCurrentIndex(0)
            return
        if self._ctx.indexing.running:
            self.message_label.setText("Analyse en cours… les motifs apparaîtront au fur et à mesure.")
            self.message_btn.setVisible(False)
        elif s.has_filters:
            self.message_label.setText("Aucun motif ne correspond à ces filtres.")
            self.message_btn.setVisible(True)
        else:
            self.message_label.setText("Aucun motif dans cette sélection.")
            self.message_btn.setVisible(False)
        self.grid_stack.setCurrentIndex(1)

    # --- mode d'affichage -------------------------------------------------------------------------------
    def view_preference(self) -> str:
        v = self._ctx.settings.get(KEY_VIEW, VIEW_LIST)
        return v if v in (VIEW_FOLDERS, VIEW_LIST) else VIEW_LIST

    def effective_view(self) -> str:
        """Favoris et Récents : grille plate toujours (la préférence est conservée)."""
        if self._scope.kind in FLAT_SCOPES:
            return VIEW_LIST
        return self.view_preference()

    def _choose_view(self, mode: str) -> None:
        self._ctx.settings.set(KEY_VIEW, mode)
        self._refresh_page()

    def _sync_view_actions(self) -> None:
        forced = self._scope.kind in FLAT_SCOPES
        self.act_view_folders.setEnabled(not forced)
        eff = self.effective_view()
        for act, mode in ((self.act_view_folders, VIEW_FOLDERS), (self.act_view_list, VIEW_LIST)):
            act.blockSignals(True)
            act.setChecked(eff == mode)
            act.blockSignals(False)

    def _update_view_actions(self) -> None:
        self.act_parent.setEnabled(self.center.currentIndex() == PAGE_FOLDERS
                                   and self.folder_view.can_go_parent)

    def _refresh_page(self) -> None:
        self._sync_view_actions()
        if not self._ctx.has_library or not self._has_folders:
            self.empty_state.set_mode(self._ctx.has_library)
            self.center.setCurrentIndex(PAGE_EMPTY)
            return
        if self.effective_view() == VIEW_FOLDERS:
            self.folder_view.set_scope(self._scope)
            self.center.setCurrentIndex(PAGE_FOLDERS)
            self._update_view_actions()
            return
        self.center.setCurrentIndex(PAGE_LIST)

    # --- dossiers -----------------------------------------------------------------------------------------
    def _current_source_id(self) -> int | None:
        return self.sidebar.current_source_id()

    def _update_folder_actions(self) -> None:
        self.act_remove.setEnabled(self._current_source_id() is not None)

    def reanalyse(self, force: bool = False) -> bool:
        """Rescan + réanalyse des motifs concernés ; Alt (ou « Tout réanalyser ») : tout réanalyser."""
        from PySide6.QtGui import QGuiApplication
        if self.convert.running:
            self.toast.say("Une conversion est en cours : attendez sa fin avant de rescanner")
            return False
        if QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            force = True
        return self._ctx.indexing.start(force=force)

    def request_index(self, announce: bool = True) -> bool:
        """Lance l'indexation ; pendant une conversion elle est DIFFÉRÉE (dossiers ajoutés, glisser-déposer,
        page vide) et démarre automatiquement à la fin de la conversion (`_convert_finished`)."""
        if self.convert.running:
            self._index_pending = True
            if announce:
                self.toast.say("Conversion en cours : l'indexation démarrera à sa fin")
            return False
        return self._ctx.indexing.start()

    def add_folder(self, path: str | None = None) -> bool:
        if path is None:
            path = dialogs.pick_dir(self, "Ajouter un dossier de motifs")
        if not path:
            return False
        err = self._ctx.add_source(path)
        if err:
            dialogs.notify(self, "Dossier non ajouté", err)
            return False
        self.reload()
        self.request_index()
        return True

    def _empty_action(self) -> None:
        """Bouton de la page vide : créer une bibliothèque (aucune) ou ajouter un dossier source."""
        if self._ctx.has_library:
            self.add_folder()
        else:
            self.library_switcher.create_library_flow()

    def add_folders(self, paths: list[str], ignored: int = 0) -> int:
        """Ajoute plusieurs dossiers (glisser-déposer) par le même chemin que `add_folder`
        (`ctx.add_source` : refus de chevauchement), avec UN rapport et UNE indexation. Retourne le
        nombre de dossiers ajoutés. Sans bibliothèque, en crée d'abord une (nom puis emplacement)."""
        if not paths:
            self.toast.say("Seuls les dossiers peuvent être déposés : "
                           f"{ignored} fichier{'s' if ignored > 1 else ''} ignoré{'s' if ignored > 1 else ''}")
            return 0
        if not self._ctx.has_library and self.library_switcher.create_library_flow() is None:
            return 0
        added, errors = 0, []
        for p in paths:
            err = self._ctx.add_source(p)
            if err:
                errors.append(f"{p} : {err}")
            else:
                added += 1
        if added:
            self.reload()
            self.request_index(announce=False)           # différée pendant une conversion : annoncée dans le toast final
        note = f" · {ignored} fichier{'s' if ignored > 1 else ''} ignoré{'s' if ignored > 1 else ''}" if ignored else ""
        if added and self._index_pending:
            note += " · indexation après la conversion"
        if errors:
            dialogs.notify(self, "Dossiers non ajoutés" if not added else "Certains dossiers non ajoutés",
                           "\n".join(errors))
        if added:
            self.toast.say(f"{added} dossier{'s' if added > 1 else ''} ajouté{'s' if added > 1 else ''}" + note)
        return added

    # --- glisser-déposer de dossiers depuis le Finder --------------------------------------------------
    @staticmethod
    def dropped_paths(mime) -> tuple[list[str], int]:
        """(dossiers locaux, nombre d'éléments ignorés) d'un QMimeData ; les .exp isolés sont ignorés."""
        import os
        dirs, ignored = [], 0
        for url in mime.urls() if mime.hasUrls() else []:
            if not url.isLocalFile():
                ignored += 1
                continue
            path = url.toLocalFile()
            if os.path.isdir(path):
                dirs.append(path)
            else:
                ignored += 1
        return dirs, ignored

    def dragEnterEvent(self, e) -> None:
        if self.dropped_paths(e.mimeData())[0]:
            e.acceptProposedAction()
            self.drop_overlay.show_over(self.center_host)
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        if self.dropped_paths(e.mimeData())[0]:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e) -> None:
        self.drop_overlay.hide()

    def dropEvent(self, e) -> None:
        self.drop_overlay.hide()
        dirs, ignored = self.dropped_paths(e.mimeData())
        e.acceptProposedAction()
        self.add_folders(dirs, ignored)

    def remove_folder(self, source_id: int | None = None) -> bool:
        sid = source_id if source_id is not None else self._current_source_id()
        src = self._ctx.folders.get(sid) if sid is not None else None
        if src is None:
            return False
        if not dialogs.confirm(
                self, "Retirer le dossier du catalogue",
                f"Retirer « {src.path} » du catalogue ?",
                "Seul le catalogue est modifié : les fichiers ne sont pas supprimés de votre disque.",
                "Retirer du catalogue"):
            return False
        self._ctx.folders.remove(src.id)
        self.reload()
        return True

    # --- recherche, aperçu, menus --------------------------------------------------------------------------
    def focus_search(self) -> None:
        self.filter_bar.texte.setFocus()
        self.filter_bar.texte.selectAll()

    def _preview_current(self) -> None:
        cur = self.grid.currentIndex()
        ids = self.state.selection
        mid = self.grid.motifs.motif_at(cur.row()).id if cur.isValid() else (ids[0] if ids else None)
        if mid is not None:
            self.open_preview(mid)

    def open_preview(self, motif_id: int) -> None:
        card = self.state.motifs.get(self.chosen_size(motif_id) or motif_id)   # taille choisie dans Propriétés
        if card is None:
            return
        m = card
        vid = self.chosen_variant(motif_id)
        v = self.state.motifs.get(vid) if vid is not None else None
        if v is not None and v.previewable:
            m = dataclasses.replace(v, formats=card.formats)      # la variante, avec les formats de sa carte
        if self.preview_dialog is not None and self.preview_dialog.isVisible():
            dlg = self.preview_dialog
            dlg.show_motif(m)
        else:
            dlg = PreviewDialog(self._ctx, self.loader.store, m, self, neighbour=self._neighbour)
            dlg.reveal_requested.connect(self.reveal_motif)
            dlg.send_requested.connect(self._send_one)
            dlg.size_changed.connect(lambda cid: dlg.set_send_state(
                self.send_block([self._preview_card(dlg.motif)])))
            self.preview_dialog = dlg
        dlg.set_send_state(self.send_block([card]))
        dlg.show()
        dlg.raise_()

    def _preview_card(self, m):
        """Carte d'un motif d'aperçu (celui-ci si c'est un chef, sinon son chef)."""
        return m if m.lead_id is None else (self.state.motifs.get(m.lead_id) or m)

    def _neighbour(self, motif_id: int, step: int):
        """Motif voisin dans la grille ; la sélection suit l'aperçu."""
        # taille ou variante affichée : on navigue entre unités de la grille (représentante de la famille)
        row = self.grid.motifs.row_of(self.state.motifs.unit_of(motif_id))
        if row < 0:
            row = self.grid.motifs.row_of(motif_id)
        m = self.grid.motifs.motif_at(row + step) if row >= 0 else None
        if m is not None:
            idx = self.grid.motifs.index(row + step)
            self.grid.selectionModel().setCurrentIndex(idx, self.grid.selectionModel().SelectionFlag.ClearAndSelect)
            self.grid.scrollTo(idx)
            self.preview_dialog.set_send_state(self.send_block([m]))
        return m

    def _send_one(self, motif_id: int) -> None:
        """Envoie la taille affichée dans l'aperçu (la sélection suit : représentante si la grille la contient)."""
        card = self.state.motifs.card_of(motif_id)
        unit = self.state.motifs.unit_of(card)
        sel = unit if self.grid.motifs.row_of(unit) >= 0 else card
        self.state.set_selection([sel])
        self.send_size(sel, card)

    def build_grid_menu(self, pos=None) -> QMenu:
        """Menu clic droit commun (grille, favoris, vue Dossiers) ; `pos` : point écran du clic."""
        menu = QMenu(self)
        motifs = self._selected_motifs()
        if motifs:
            menu.addAction(self.act_preview)
            menu.addAction(self.act_reveal)
            reason = self.send_block(motifs)
            send = menu.addAction(SEND_LABEL + (f" ({reason})" if reason else ""), self.send_selection)
            send.setEnabled(reason is None)
            sizes = FamilyRepo(self._ctx.db).sizes_of(self.state.motifs.unit_of(motifs[0].id)) \
                if len(motifs) == 1 else []
            if len(sizes) > 1:                       # « Envoyer en ▸ » : une entrée par taille de la famille
                sub = menu.addMenu("Envoyer en")
                sub.setToolTipsVisible(True)
                for s in sizes:
                    why = size_block_reason(s)
                    a = sub.addAction(size_menu_text(s), lambda _c=False, sid=motifs[0].id, cid=s.card_id:
                                      self.send_size(sid, cid))
                    a.setEnabled(reason is None and why is None)
                    a.setToolTip(reason or why or "")
            menu.addSeparator()
            menu.addAction(self.act_fav)
            menu.addAction(self.act_usb)
            share.build_share_menu(menu, self._ctx, [m.id for m in motifs], self.toast.say,
                                   parent=self, anchor_global=pos)
            menu.addSeparator()
        menu.addAction(self.act_select_all)
        return menu

    def _grid_menu(self, pos) -> None:
        self.build_grid_menu(pos).exec(pos)

    # --- démarrage ----------------------------------------------------------------------------------------
    def show_startup(self, force: bool = False) -> None:
        """Écran d'état au lancement ; `force` : demandé depuis le menu."""
        from ui import startup
        if force:
            self._startup_open(startup.StartupDialog(self._ctx, startup.run_checks(startup.snapshot(self._ctx)), self))
            self.startup_dialog.show()
        else:
            startup.start(self._ctx, self, on_dialog=self._startup_open)

    def _startup_open(self, dlg) -> None:
        self.startup_dialog = dlg
        dlg.settings_requested.connect(lambda: self.open_settings("folders"))

    def _toggle_fake(self, on: bool) -> None:
        if not self._ctx.link.set_fake(on):
            self._on_fake(self._ctx.link.fake)
            self.toast.say("Envoi en cours : attendez sa fin pour changer de mode")

    def _on_fake(self, on: bool) -> None:
        self.act_fake.setChecked(on)
        self.fake_pill_act.setVisible(on)

    # --- indexation / actions longues ---------------------------------------------------------------------
    def _set_index_visible(self, on: bool) -> None:
        for w in (self.index_bar, self.index_cancel):
            w.setVisible(on)
        self.index_label.setVisible(on or bool(self.index_label.text()))

    def _cancel_background(self) -> None:
        if self.actions_io.busy:
            self.actions_io.cancel()
        else:
            self._ctx.indexing.cancel()

    def _index_started(self) -> None:
        self.filter_bar.set_scanning(True)
        self.index_label.setText("Indexation en cours…")
        self.index_bar.setRange(0, 0)
        self._set_index_visible(True)
        self.act_reindex.setEnabled(False)
        self.act_reindex_all.setEnabled(False)
        self.folder_view.empty_btn.setEnabled(False)
        self._update_empty()

    # Tags automatiques : texte seul dans la barre d'état (la barre et « Annuler » restent à
    # l'indexation ; l'analyse s'annule depuis le panneau Étiquettes).
    def _autotag_started(self) -> None:
        self.index_label.setText("Tags automatiques…")
        self.index_label.setVisible(True)

    def _autotag_progress(self, done: int, total: int) -> None:
        self.index_label.setText(f"Tags automatiques : {done} / {total}")
        self.index_label.setVisible(True)

    def _autotag_finished(self, res) -> None:
        n = getattr(res, "tags_added", 0)
        self._autotag_done("")
        if n and not getattr(res, "cancelled", False):
            self.toast.say(f"{n} tag{'s' if n > 1 else ''} automatique{'s' if n > 1 else ''} "
                           f"ajouté{'s' if n > 1 else ''} · à valider dans Étiquettes")

    def _autotag_done(self, text: str) -> None:
        self.index_label.setText(text)
        self.index_label.setVisible(bool(text))

    def _index_progress(self, done: int, total: int, _path: str) -> None:
        self.index_bar.setRange(0, max(total, 1))
        self.index_bar.setValue(done)
        phase = self._ctx.indexing.phase or "Indexation"
        self.index_label.setText(f"{phase} : {done} / {total}")

    def _index_finished(self, res: ScanResult) -> None:
        self.filter_bar.set_scanning(False)
        if res.cancelled:
            self._regroup_if_needed()            # le scan s'est arrêté avant le regroupement
        else:
            self._ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)
        self.grid.clear_convert_states()         # rafraîchissement : tampons et pastilles disparaissent
        self.properties.refresh_notes()
        self.index_label.setText(summarize(res))
        self.toast.say("Scan annulé" if res.cancelled else "Scan terminé")
        self._set_index_visible(False)
        self.act_reindex.setEnabled(True)
        self.act_reindex_all.setEnabled(True)
        self.folder_view.empty_btn.setEnabled(True)
        self.reload()

    def _index_failed(self, text: str) -> None:
        self.filter_bar.set_scanning(False)
        self.toast.say(text)
        self.index_label.setText(text)
        self._set_index_visible(False)
        self.act_reindex.setEnabled(True)
        self.act_reindex_all.setEnabled(True)
        self.folder_view.empty_btn.setEnabled(True)
        self._update_empty()

    def _io_busy(self, on: bool) -> None:
        for a in (self.act_usb, self.act_pdf, self.act_print):
            a.setEnabled(not on)
        if on:
            self.index_bar.setRange(0, 0)
            self._set_index_visible(True)
        elif not self._ctx.indexing.running:
            self._set_index_visible(False)

    def _io_progress(self, done: int, total: int, text: str) -> None:
        self.index_bar.setRange(0, max(total, 1))
        self.index_bar.setValue(done)
        self.index_label.setText(f"{done} / {total}  {text}")

    def _io_message(self, text: str) -> None:
        self.index_label.setText(text)
        self.index_label.setVisible(True)

    # --- clé -------------------------------------------------------------------------------------------------
    def _on_dongle(self, st: DongleState) -> None:
        self.key_status.setText(f"Machine : {self._ctx.link.state.summary}" + (" (simulation)" if st.simulated else ""))
        self._update_send_actions()

    def _sync_key_status(self) -> None:
        """L'état du lien n'est rappelé en bas que si le bloc Machine (sidebar ou overlay) n'est pas visible."""
        sec = self.left_panel.sections["machine"]
        docked_visible = self._pinned or not self.left_panel.isHidden()      # l'overlay flotte même sans sidebar
        seen = docked_visible and not sec.isHidden() and sec.is_open
        self.key_status.setVisible(not seen)

    def _on_link(self, _state: lk.LinkState) -> None:
        self._on_dongle(self._ctx.dongle.state)

    def closeEvent(self, event) -> None:
        if self._ctx.sending:
            if not dialogs.confirm(self, "Envoi en cours",
                                   "Un envoi vers la clé est en cours. Quitter l'annulera.",
                                   "Le fichier en cours sera vérifié sur la clé avant de quitter.",
                                   "Annuler l'envoi et quitter", "Continuer l'envoi"):
                event.ignore()
                return
            self._ctx.queue.cancel_all()         # l'envoi en cours et ceux qui attendent
            self._ctx.sender.wait(10000)
        self.properties.flush()
        self.actions_io.cancel()
        try:
            self.save_geometry()
        except Exception:  # noqa: BLE001 - base fermée (arrêt) : sans gravité
            pass
        event.accept()
