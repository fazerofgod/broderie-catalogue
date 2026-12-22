"""Fenêtre principale : barre latérale à blocs (gauche), grille (centre), panneau à onglets (droite)."""
from __future__ import annotations

import base64
import dataclasses
import functools
import os

from PySide6.QtCore import QByteArray, QEvent, QSignalBlocker, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMainWindow, QMenu, QProgressBar, QPushButton,
                               QSizePolicy, QSplitter, QStackedWidget, QStatusBar, QToolButton,
                               QVBoxLayout, QWidget, QWidgetAction)

from ui.widgets.active_bar import DIM_OPACITY
from core import explore, explore_lists, explore_nas, explore_saved, grouping, hoops, machine, temp_sweep, transfer, version as appversion
from core.formats.registry import EXTENSIONS, FORMATS, is_pattern_name, machine_format
from core.i18n import tr, trn
from core.indexer import ScanResult
from core.models import Filtres
from core.tag_names import display_name
from core.textutil import fold_text
from core.repos.families import FamilyRepo
from ui import catalogue_query as cq
from ui import anim, delete_motifs, dialogs, link as lk, mac_titlebar, popin, send_queue as sq, share, style
from ui import actions as out_actions, catalogue_actions, workflow_actions
from ui.actions import Actions
from ui.context import KEY_URL, AppContext
from ui.dongle_service import DongleState
from ui.onboarding.wizard import OnboardingWizard
from ui.backup_service import BackupService
from ui.settings import SettingsDialog
from ui.update_service import UpdateService
from ui.atelier import menus as atelier_menus
from ui.atelier.page import AtelierPage
from ui.widgets.key_files_view import KeyFilesView
from ui.widgets.key_tab import KeyTab
from ui.widgets.send_dialog import KEY_COLORS_STEP, KEY_LONG, SendDialog
from ui.state import (CatalogueState, SCOPE_ALL, SCOPE_CONVERT, SCOPE_FAVORITES, SCOPE_FIX, SCOPE_FOLDER,
                      SCOPE_ATELIER, SCOPE_KEYFILES, SCOPE_RECENT, SCOPE_SPOOLS, SCOPE_ALERTS, SCOPE_COLLECTION, SCOPE_SIMILAR, ZOOM_DEFAULT,
                      TAG_IMPORTED, is_classify_filter)
from ui.theme import icons
from ui.widgets.quick_add import FitCombo, IconCombo
from ui.theme.controller import AUTO, JOUR, NUIT, ThemeController
from ui import convert_service as cs
from ui.widgets import alert_bubble, motif_drag, tooltip
from ui.thumbs import ThumbLoader
from ui.widgets.activity_panel import ActivityPanel
from ui.widgets.collections_panel import CollectionsPanel
from ui.widgets.search_history import SearchHistoryPanel
from ui.widgets.classify_panel import MODE_PENDING, ClassifyPanel
from ui.widgets.convert_banner import ConvertBanner
from ui.widgets.history_menu import HistoryMenu
from ui.widgets.search_banner import SearchBanner
from ui.widgets.empty_state import DropOverlay, EmptyState
from ui.widgets.favorites_panel import FavoritesPanel
from ui.explore_actions import ExploreActions
from ui.explore_hover import ExploreHover
from ui.explore_search import EXPLORE_FIELDS, ExploreSearch
from ui.widgets.filter_bar import ROW1_H, SEARCH_EXPLORE, SEARCH_LIBRARY, FilterBar, SpinButton, framed, plural
from ui.widgets.folder_view import FolderView
from ui.widgets.folders_tree import KEY_ROWS, DossiersTree, LibraryList
from ui.widgets.grid import CARD_FIELDS, MotifGrid
from ui.widgets.indexing_widget import summarize
from ui.widgets.library_switcher import LibrarySwitcher
from ui.widgets.machine_card import MachineCard
from ui.widgets.machine_dock import MachineOverlay
from ui.widgets.preview_dialog import PreviewDialog
from ui.widgets.stitch_player import open_playback
from ui.widgets.size_widgets import convert_send, size_block_reason, size_menu_text
from ui.widgets.properties import PAGE_SPOOL, PropertiesPanel, reveal
from ui.widgets.right_panel import PanelTab, RightPanel
from ui.widgets.sidebar import BLOCKS, KEY_ORDER, Sidebar, SidebarSection
from ui.widgets.nuancier import NuancierDrawer
from ui.widgets.reorder_dialog import ReorderDialog
from ui.widgets.shortcuts_help import ShortcutsHelp
from ui.widgets.spool_manager import SpoolManager
from ui.widgets.tags_panel import TagsPanel
from ui.undo_commands import FavoriteCmd
from ui.widgets.toast import Toast

KEY_VIEW = "view_mode"                    # réglage persisté : « folders » ou « list » (grille, défaut)
KEY_GEOMETRY = "window_geometry"
KEY_SPLIT = "window_splits"
KEY_PANELS = "window_panels"               # {"left": bool, "right": bool, "tab": str}
KEY_GROUPING = "grouping_version"
GROUPING_VERSION = 4                       # relance le regroupement des variantes au prochain démarrage


def send_label() -> str:
    return tr("Envoyer vers la machine")


def queue_add() -> str:
    return tr("Ajouter à la file À broder")


def queue_remove() -> str:
    return tr("Retirer de la file À broder")


VIEW_FOLDERS, VIEW_LIST = "folders", "list"
PAGE_EMPTY, PAGE_LIST, PAGE_FOLDERS, PAGE_SPOOLS, PAGE_KEY, PAGE_ATELIER = 0, 1, 2, 3, 4, 5
FLAT_SCOPES = ("favorites", "recent", "alerts", "to_convert", "fix", "spools", "collection", "similar")      # portées toujours en grille plate
MIN_SIZE = (820, 560)
LEFT_W = (180, 232, 340)                  # min / défaut / max
RIGHT_W = (240, 304, 420)


class _FixBanner(QFrame):
    """Bannière de la vue « Corrections » : nombre de motifs hors cadre et bouton « Corriger… »."""
    clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("ConvertBanner")                # même habillage que la bannière « À convertir »
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.button = QPushButton(tr("Corriger…"))
        self.button.clicked.connect(self.clicked)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(style.SP_XL, style.SP_M, style.SP_L, style.SP_M)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.button)
        style.name(self.label, tr("Motifs hors cadre"))

    def set_count(self, n: int) -> None:
        self.label.setText(trn(n, "{n} motif ne tient dans aucun cadre · Sélectionnez-en un puis « Corriger… »",
                               "{n} motifs ne tiennent dans aucun cadre · Sélectionnez-en un puis « Corriger… »"))


class _UpdateBanner(QFrame):
    """Bannière « Version X disponible » sous la barre de filtres ; « × » la masque pour la session."""
    open_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("ConvertBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.label = QLabel()
        self.link = QPushButton(tr("Voir les nouveautés"))
        self.link.setProperty("role", "link")
        self.link.setFlat(True)
        self.link.clicked.connect(lambda: self.open_requested.emit())
        self.close_btn = QToolButton()
        self.close_btn.setText("×")
        self.close_btn.setAutoRaise(True)
        style.name(self.close_btn, tr("Masquer la bannière de mise à jour"))
        self.close_btn.setToolTip(tr("Masquer la bannière de mise à jour"))
        self.close_btn.clicked.connect(self._dismiss)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(style.SP_XL, style.SP_S, style.SP_M, style.SP_S)
        lay.addWidget(self.label)
        lay.addWidget(self.link)
        lay.addStretch(1)
        lay.addWidget(self.close_btn)
        self._dismissed: str | None = None            # dernière version masquée (session)
        self._version = ""
        self.hide()

    def announce(self, version: str) -> None:
        self._version = version
        self.label.setText(tr("Version {version} disponible", version=version))
        if self._dismissed is None or appversion.is_newer(version, self._dismissed):
            self.show()

    def _dismiss(self) -> None:
        self._dismissed = self._version
        self.hide()


class MainWindow(QMainWindow):

    _titlebar = None                                     # moniteur AppKit du double-clic sur la barre de titre native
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
        self._sync_hoops()
        ctx.library_changed.connect(self._on_library_changed)
        self._has_folders = False
        self.preview_dialog: PreviewDialog | None = None
        self.correction_dialog = None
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
        self.key_tab = KeyTab(ctx)
        self.key_tab.open_requested.connect(lambda: self.open_key_files())
        self.key_tab.wifi_requested.connect(lambda: self.open_settings("wifi"))
        self.key_tab.changed.connect(self.key_view.refresh)
        self.classify = ClassifyPanel(ctx, self.state)       # remplace les onglets dans « Sans tag » et « À valider »
        self._classify_wait = False                          # sélectionner une vignette aux prochains résultats
        self._classify_target: int | None = None             # id à sélectionner (None : la première)
        self.right = RightPanel([PanelTab("properties", tr("Détails"), self.properties),
                                 PanelTab("favorites", tr("Favoris"), self.favorites),
                                 PanelTab("key", tr("Clé USB"), self.key_tab),
                                 PanelTab("activity", tr("Activité"), self.activity)])
        self.right.set_overlay(self.classify)
        self.right.set_alt(self.atelier.panels)              # panneaux de l'Atelier : remplacent les onglets sur cette page
        self._in_relay = False
        self.right.setMinimumWidth(RIGHT_W[0])
        self.right.setMaximumWidth(RIGHT_W[2])
        self._right_narrow = False
        self.atelier.panels.strip_changed.connect(lambda _on: self._sync_right_width())
        self._build_actions()
        self._build_status_bar()
        self._build_menus()

        self.split = QSplitter()
        self.split.addWidget(self.left_panel)
        self.split.addWidget(self.center_host)
        self.split.addWidget(self.right)
        # voile du Nuancier sur tout le fond : panneaux latéraux et séparateurs compris
        self.nuancier.veil_also(self.left_panel, self.split.handle(1), self.split.handle(2), self.right)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setChildrenCollapsible(False)
        self.setCentralWidget(self.split)
        self.nuancier.span_window(self)               # le tiroir recouvre aussi le panneau droit
        self.split.setSizes([LEFT_W[1], 1280 - LEFT_W[1] - RIGHT_W[1], RIGHT_W[1]])

        st = self.state
        st.reset.connect(self._on_results)
        st.query_started.connect(self._update_empty)
        st.selection_changed.connect(self._selection_changed)
        st.scope_changed.connect(self._scope_changed)
        st.tag_filter_changed.connect(self._tag_filter_changed)
        self.classify.advance_requested.connect(self._classify_advance)
        self.classify.skip_requested.connect(self._skip_to_next)
        self.classify.back_requested.connect(self._leave_classify)
        st.filters_changed.connect(self._update_empty)
        self.favorites.set_remote(self.explore_actions)
        for attr, fn in (("result_of", self.explore.result_of), ("site_type_of", self.explore.site_type)):
            if hasattr(self.properties, attr):          # lot G : fiche détaillée de la ligne Explorer
                setattr(self.properties, attr, fn)
        if hasattr(self.properties, "detail_ready"):
            self.properties.detail_ready.connect(self.explore.replace_result)
            self.properties.image_ready.connect(self.explore.set_thumb)
        self.properties.explore_sheet.select_by_url = self._select_explore_url     # « Designs similaires » déjà affichés
        st.data_changed.connect(self._data_changed)
        st.art_changed.connect(self.loader.clear)
        st.data_changed.connect(self._refresh_library)
        self.grid.preview_requested.connect(self._open_or_fix)
        self.grid.fix_requested.connect(self.open_correction)
        self.fix_banner.clicked.connect(self._fix_selected)
        ctx.sender.thread_deducted.connect(self._thread_deducted)
        self.grid.favorite_requested.connect(lambda mid: self._grid_heart(mid))
        self.grid.convert_requested.connect(self.convert_requested)
        self.convert_banner.convert_requested.connect(self.convert_requested)
        self.convert_requested.connect(self.convert_units)
        self._index_snapshot: tuple | None = None   # dossiers vus par la passe d'indexation en cours
        self._index_pending = False             # indexation différée jusqu'à la fin d'une conversion
        self._send_after_convert: list[int] | None = None   # « Convertir puis envoyer » : motifs à envoyer ensuite
        self.convert = cs.ConvertService(ctx, parent=self)
        self.convert.started.connect(self._convert_started)
        self.convert.tile.connect(self._convert_tile)
        self.convert.progress.connect(self._convert_progress)
        self.convert.finished.connect(self._convert_finished)
        self.convert.failed.connect(self._convert_failed)
        self.convert_banner.cancel_requested.connect(self.convert.cancel)
        ctx.notifier.attach_convert(self.convert)
        anim.follow(ctx.settings)                           # Réglages › Interface › Animations
        tooltip.follow(ctx.settings); alert_bubble.follow(ctx.settings)  # Réglages › Interface › Infobulles, alertes
        self.update_service = UpdateService(ctx.runner, ctx.settings, self, busy=ctx._busy_message)
        self.backup_service = BackupService(ctx.runner, ctx.settings, self, busy=ctx._busy_message)
        self.update_service.available.connect(self._update_available)
        self.update_service.up_to_date.connect(self._up_to_date)
        self.update_service.failed.connect(self._update_check_failed)
        self.update_service.restart_required.connect(self._close_for_update)   # fermeture propre : le script relance
        self._background_started = False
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
        ctx.autotag.failed.connect(self._autotag_failed)
        ctx.autotag.notice.connect(self._say)
        ctx.autotag.card_started.connect(self.grid.set_autotag_tile)
        ctx.database_changed.connect(self._clear_autotag_tile)
        for sig in (ctx.autotag.card_done, ctx.autotag.finished, ctx.autotag.failed, ctx.autotag.started):
            sig.connect(self._clear_autotag_tile)
        ctx.dongle.state_changed.connect(self._on_dongle)
        ctx.dongle.relocated.connect(self._key_relocated)
        ctx.key_update.announced.connect(self._say)
        ctx.key_update.requested.connect(self.open_key_update)
        ctx.link.changed.connect(self._on_link)
        ctx.link.fake_changed.connect(self._on_fake)
        ctx.queue.changed.connect(self._sync_activity_badge)
        ctx.queue.job_finished.connect(self._job_finished)
        self.favorites.chosen.connect(self._favorite_chosen)
        self.favorites.preview_requested.connect(self.open_preview)
        self.favorites.context_requested.connect(lambda _mid, pos: self._grid_menu(pos))
        self.right.tab_changed.connect(lambda _t: self._save_panels())
        self.properties.send_requested.connect(lambda: self.open_send())
        self.properties.open_atelier_requested.connect(self.open_in_atelier)
        self.properties.revectorize_requested.connect(self.revectorize)
        self.activity.send_queue_requested.connect(self._send_queue)
        workflow_actions.bus.queue_changed.connect(self._update_send_actions)
        self.properties.preview_requested.connect(self.open_preview)
        self.properties.playback_requested.connect(lambda mid: open_playback(self, next(
            (p.abs_path for p in self.state.motifs.get(mid).paths if not p.missing), "")))
        self.properties.notes_saved.connect(self.grid.motifs.patch_notes)
        self.properties.skip_requested.connect(self._skip_to_next)
        sheet = self.properties.spool_sheet                  # fiche bobine : modifie le stock, la carte suit
        sheet.changed.connect(self.spool_manager._changed)
        sheet.message.connect(lambda text: self.toast.say(text))
        self.spool_manager.spool_selected.connect(lambda _i: self._sync_spool_sheet())
        self.spool_manager.changed.connect(self._sync_spool_sheet)
        st.tags_changed.connect(self._sync_spool_sheet)
        self._sync_spool_sheet()
        ctx.sender.running_changed.connect(self._update_send_actions)
        self.send_dialog: SendDialog | None = None
        self._forced_size: dict[int, int] = {}      # sélection -> carte (taille) imposée le temps d'un envoi
        self._key_highlight: list[str] = []         # motifs à mettre en évidence à la prochaine ouverture de la clé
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
        self._first_select = True              # 1er motif sélectionné au lancement, dès que la grille en a un
        self.reload()
        self.loader.maintain()
        self._regroup_if_needed()
        self.grid.setFocus()
        popin.install(self)                    # dialogues ouverts depuis la fenêtre : popins intégrées

    # --- fenêtres secondaires ---------------------------------------------------------------
    def reorganize(self) -> ReorderDialog:
        """Dialogue d'ordre des blocs et des lignes de la bibliothèque ; OK mémorise et applique (non exécuté ici)."""
        dlg = ReorderDialog(self.left_panel.order(), self.library.row_order(), self)
        dlg.accepted.connect(lambda: self._apply_order(dlg.block_ids(), dlg.row_ids()))
        return dlg

    def _apply_order(self, blocks: list[str], rows: list[str]) -> None:
        self._ctx.settings.set(KEY_ORDER, blocks)
        self._ctx.settings.set(KEY_ROWS, rows)
        self.left_panel.apply_order(blocks)
        self.library.set_row_order(rows)

    def apply_shortcuts(self) -> None:
        """Pose sur chaque action les raccourcis du registre (défauts ou personnalisés ; vide = aucun)."""
        for aid, act in self.shortcut_actions.items():
            act.setShortcuts([QKeySequence(q) for q in self._ctx.shortcuts.sequences(aid)])

    def show_shortcuts_help(self) -> ShortcutsHelp:
        """Aide-mémoire (⌘/) : fenêtre non modale en lecture seule, une seule à la fois."""
        dlg = getattr(self, "shortcuts_dialog", None)
        if dlg is None:
            dlg = ShortcutsHelp(self._ctx.shortcuts, self)
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dlg.destroyed.connect(lambda _o=None: setattr(self, "shortcuts_dialog", None))
            self.shortcuts_dialog = dlg
        dlg.show()
        dlg.raise_()
        return dlg

    # Connexions sur `ctx` (partagé, plus durable que la fenêtre) : méthodes liées seulement, déconnectées par Qt
    # à la destruction de la fenêtre (une lambda capturant `self` ne le serait jamais).
    def _on_library_changed(self, *_a) -> None:
        self._sync_hoops()

    def _autotag_failed(self, msg: str) -> None:
        self._autotag_done(tr("Tags automatiques : {msg}", msg=msg))

    def _say(self, text: str) -> None:
        self.toast.say(text)

    def _clear_autotag_tile(self, *_a) -> None:
        self.grid.set_autotag_tile(None)

    def _key_relocated(self, host: str) -> None:
        self.toast.say(tr("Clé retrouvée à la nouvelle adresse {host}", host=host))

    def _sync_activity_badge(self) -> None:
        self.right.set_badge("activity", self._ctx.queue.pending)

    def start_background_services(self) -> None:
        """Après l'affichage (lancé par main.py) : surveillance des dossiers, vérification de mise à jour et
        sauvegarde planifiée. Hors tests : aucun réseau ni écriture disque au simple affichage de la fenêtre."""
        self._background_started = True
        self._ctx.watch.start()
        self.update_service.check_if_due(0)              # à chaque lancement, en tâche de fond
        self._ctx.runner.submit(lambda _tc: temp_sweep.sweep(temp_sweep.default_dirs()), on_error=lambda *_a: None)  # temporaires d'un arrêt brutal
        self.backup_service.check_if_due("startup")
        explore_nas.start_sync(self._ctx.runner)         # silencieux : hors ligne, la recherche lit l'index local
        failure = self.update_service.pop_install_failure()     # échec survenu après la fermeture (script détaché)
        if failure:
            dialogs.notify(self, tr("Mise à jour"), tr("La mise à jour n'a pas pu être installée : la version "
                                                        "précédente a été conservée."), failure)

    def _update_available(self, info) -> None:
        self.update_banner.announce(info.version)
        self.toast.say(tr("Version {version} disponible", version=info.version))
        self._manual_update_check = False
        self.show_update_dialog(info)

    def show_update_dialog(self, info=None):
        """Fiche de mise à jour (non modale, une seule à la fois)."""
        dlg = getattr(self, "update_dialog", None)
        info = info or self.update_service.info
        if dlg is not None and info is not None and dlg.info.version != info.version:
            dlg.close()                                  # fiche d'une autre version : on la remplace
            dlg = None
        if dlg is None and info is not None:
            from ui.widgets.update_dialog import UpdateDialog
            dlg = UpdateDialog(self.update_service, info, self.theme.tokens, self)
            dlg.destroyed.connect(lambda _o=None, d=dlg: getattr(self, "update_dialog", None) is d
                                  and setattr(self, "update_dialog", None))
            self.update_dialog = dlg
        if dlg is not None:
            dlg.show()
            dlg.raise_()
        return dlg

    def _check_updates_manually(self) -> None:
        self._manual_update_check = self.update_service.check_now()
        if not self._manual_update_check:
            self.toast.say(tr("Vérification déjà en cours…"))

    def _up_to_date(self) -> None:
        if getattr(self, "_manual_update_check", False):
            self._manual_update_check = False
            dialogs.notify(self, tr("Mises à jour"),
                           tr("Vous utilisez la dernière version ({version}).", version=self.update_service.current_version))

    def _update_check_failed(self, text: str) -> None:
        if getattr(self, "_manual_update_check", False):
            self._manual_update_check = False
            self.toast.say(text)

    _BLOCKED = object()      # `_front_dialog` : un envoi est en cours, rien d'autre ne s'ouvre

    def _front_dialog(self, kind: str):
        """Jamais deux fenêtres non modales superposées (envoi, explorateur, aperçu, réglages). Ferme les autres
        visibles ; renvoie la fenêtre déjà ouverte du même type à réutiliser (ramenée devant), sinon None.
        Envoi en cours : le ramène devant et renvoie `_BLOCKED`."""
        dlgs = {"send": self.send_dialog,
                "preview": self.preview_dialog, "settings": self.settings_dialog}
        sd = dlgs["send"]
        if sd is not None and sd.isVisible() and getattr(sd, "_sending", False):
            sd.raise_()
            sd.activateWindow()
            return self._BLOCKED
        same = None
        for k, d in dlgs.items():
            if d is None or not d.isVisible():
                continue
            if k == kind and kind != "send":      # un nouvel envoi remplace l'ancien
                same = d
            else:
                d.close()
        if same is not None:
            same.raise_()
            same.activateWindow()
            popin.raise_layers()
        return same

    def _timing_changed(self) -> None:
        """Réglages du temps de broderie modifiés : durées des cartes, tri, filtre et panneau à jour."""
        self.state.reload(keep=True)
        self.properties.show_selection(self.state.selection)

    def open_settings(self, tab: str | None = None) -> None:
        if self._front_dialog("settings") is self._BLOCKED:
            return
        if self.settings_dialog is None:
            dlg = SettingsDialog(self._ctx, self, theme=self.theme, sidebar=self.left_panel,
                                 update=self.update_service, backup=self.backup_service)
            dlg.general.machine_image_changed.connect(self.machine_card.refresh_art)
            dlg.general.timing_changed.connect(self._timing_changed)
            dlg.wizard_requested.connect(lambda: (dlg.accept(), self.run_onboarding()))
            dlg.key_files_requested.connect(lambda: self.open_key_files())
            dlg.finished.connect(lambda _r: setattr(self, "settings_dialog", None))
            dlg.finished.connect(dlg.deleteLater)        # sinon chaque ouverture laisse un dialogue (et ses connexions sur ctx)
            self.settings_dialog = dlg
        if tab:
            self.settings_dialog.show_tab(tab)
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def run_onboarding(self) -> None:
        if self.wizard is None:
            wiz = OnboardingWizard(self._ctx, self)
            wiz.scan_requested.connect(self._onboarding_scan)
            wiz.finished.connect(lambda _r: setattr(self, "wizard", None))
            wiz.finished.connect(wiz.deleteLater)
            self.wizard = wiz
        self.wizard.show()
        self.wizard.raise_()

    def _onboarding_scan(self) -> None:
        """Dossiers modifiés dans l'assistant : scan dès sa fermeture (différé si conversion/indexation)."""
        self.reload()
        idx = self._ctx.indexing
        if idx.running and self._index_snapshot == self._folders_snapshot():
            return                               # la passe en cours couvre déjà ces dossiers : pas de second scan
        if idx.running:                          # relancée une fois la passe en cours terminée
            def later(*_a) -> None:
                idx.finished.disconnect(later)
                idx.failed.disconnect(later)
                QTimer.singleShot(0, lambda: self.request_index(announce=False))
            idx.finished.connect(later)
            idx.failed.connect(later)
            return
        if self.request_index(announce=False):
            self.toast.say(tr("Analyse des dossiers en cours…"))
        elif self._index_pending:
            self.toast.say(tr("Conversion en cours : l'analyse démarrera à sa fin"))

    # --- construction : gauche ------------------------------------------------------------------
    def _build_left(self) -> None:
        ctx = self._ctx
        self.machine_card = MachineCard(ctx)
        self.machine_card.configure_requested.connect(lambda: self.open_settings("link"))
        self.machine_card.setup_requested.connect(self.open_key_setup)
        self.machine_card.files_requested.connect(lambda: self.open_key_files())
        self.machine_card.retry_requested.connect(ctx.dongle.check_now)
        self.machine_card.fake_requested.connect(lambda on: ctx.link.set_fake(on))
        self.library_switcher = LibrarySwitcher(ctx, say=lambda text: self.toast.say(text))
        self.library_switcher.settings_requested.connect(lambda: self.open_settings())
        self.library = LibraryList(ctx, self.state)
        self.library.setup_requested.connect(self.open_key_setup)
        self.sidebar = DossiersTree(ctx, self.state)         # jamais affiché : porte le total et la source courante
        self.sidebar.add_requested.connect(self.add_folder)
        self.sidebar.remove_requested.connect(self.remove_folder)
        self.sidebar.reveal_requested.connect(reveal)
        self.sidebar.itemSelectionChanged.connect(self._update_folder_actions)
        self.tags_panel = TagsPanel(ctx, self.state)
        self.collections_panel = CollectionsPanel(ctx, self.state)
        self.collections_panel.message.connect(lambda text: self.toast.say(text))
        self.search_history = SearchHistoryPanel(ctx)

        self.left_panel = Sidebar(ctx.settings)
        self.left_panel.setMinimumWidth(LEFT_W[0])
        self.left_panel.setMaximumWidth(LEFT_W[2])
        self.left_panel.set_header(self.library_switcher)
        machine_host = QWidget()
        ml = QVBoxLayout(machine_host)
        ml.setContentsMargins(style.SP_S, 0, style.SP_S, 0)
        ml.addWidget(self.machine_card)
        self.key_setup_btn = QPushButton(tr("Nouvelle clé…"))   # court : le long libellé était coupé à LEFT_W[0]
        style.name(self.key_setup_btn, tr("Configurer une nouvelle clé : logiciel, Wi-Fi et liaison"))
        self.key_setup_btn.clicked.connect(self.open_key_setup)
        ml.addWidget(self.key_setup_btn)
        ctx.dongle.state_changed.connect(self._sync_key_setup_btn)
        self._sync_key_setup_btn()
        bodies = {"machine": (machine_host, 0, ()), "library": (self._inset(self.library), 0, ()),
                  "tags": (self.tags_panel, 2, (self.tags_panel.search_btn, self.tags_panel.add_btn,
                                                self.tags_panel.rename_btn)),
                  "collections": (self.collections_panel, 1, (self.collections_panel.search_btn,
                                                               self.collections_panel.add_btn,
                                                               self.collections_panel.edit_btn)),
                  "searches": (self.search_history, 1, ())}
        for sid, title in BLOCKS:
            body, stretch, acts = bodies[sid]
            sec = SidebarSection(sid, title, body, stretch, acts)
            sec.reorder_requested.connect(lambda: self.reorganize().exec())
            self.left_panel.add(sec)
        secs = self.left_panel.sections
        secs["tags"].extra_menu = self.tags_panel.block_menu
        secs["collections"].extra_menu = self.collections_panel.block_menu
        for sid, src in (("library", self.library), ("tags", self.tags_panel),
                         ("collections", self.collections_panel), ("searches", self.search_history)):
            secs[sid].measure = src.content_height
            src.content_changed.connect(secs[sid].content_changed)
        self.tags_panel.filter_activated.connect(self._tag_activated)
        self._ext_seen = self.search_history.has_external()       # bloc « Recherches » : seulement après une recherche externe
        if not self._ext_seen:
            self.left_panel.set_shown("searches", False)
        self.search_history.content_changed.connect(self._sync_searches_block)
        self.left_panel.request_fit()
        self.left_panel.sections["machine"].extra_menu = self.machine_card.build_menu
        self.machine_card.drop_check = self._machine_drop_reason
        self.machine_card.motifs_dropped.connect(self._machine_dropped)
        self.library.motifs_dropped_on_key.connect(self._key_dropped)
        self.library.motifs_dropped_on_atelier.connect(self._atelier_dropped)
        self._drag_ui: dict | None = None            # état du panneau gauche à restaurer en fin de glissement
        note = motif_drag.notifier()
        note.started.connect(self._drag_started)
        note.ended.connect(self._drag_ended)

    def _tag_activated(self) -> None:
        """Clic sur un tag / famille / entrée de classement : la zone centrale montre la grille filtrée.
        L'état a déjà basculé sur « tous les motifs » (navigation exclusive, voir `CatalogueState.set_tag_filter`)."""
        if self.effective_view() == VIEW_FOLDERS:           # vue Dossiers -> Grille (comme ⌘2, préférence mémorisée)
            self._choose_view(VIEW_LIST)
        else:
            self._refresh_page()

    def _sync_searches_block(self) -> None:
        ext = self.search_history.has_external()
        if ext != self._ext_seen:
            self._ext_seen = ext
            self.left_panel.set_shown("searches", ext)

    def grid_columns(self) -> int:
        return self.grid.columns()

    def _explore_menu_btn(self, tip: str) -> QToolButton:
        b = QToolButton()
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setToolTip(tip)
        b.setIconSize(QSize(16, 16))
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        style.name(b, tip)
        return b

    def _explore_icons(self, t) -> None:
        self.explore_fields_btn.setIcon(icons.icon("list", t, 16))      # les autres icônes vivent dans la barre de filtres
        self.card_fields_btn.setIcon(icons.icon("list", t, 16))

    def _explore_fields(self) -> set:
        raw = self._ctx.settings.get("explore_card_fields", ["price", "formats", "dims"])
        return {f for f in raw if f in EXPLORE_FIELDS} if isinstance(raw, list) else set()

    def _rebuild_fields_menu(self) -> None:
        m = self.explore_fields_menu
        m.clear()
        for key, label in (("price", tr("Prix")), ("site", tr("Site")), ("formats", tr("Formats")),
                           ("dims", tr("Dimensions")), ("desc", tr("Descriptif"))):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(key in self._explore_fields())
            a.toggled.connect(lambda on, k=key: self._set_explore_field(k, on))

    def _card_fields(self) -> set:
        raw = self._ctx.settings.get("catalogue_card_fields", list(CARD_FIELDS))
        return {f for f in raw if f in CARD_FIELDS} if isinstance(raw, list) else set(CARD_FIELDS)

    def _rebuild_card_fields_menu(self) -> None:
        m = self.card_fields_menu
        m.clear()
        for key, label in (("formats", tr("Formats")), ("dims", tr("Dimensions")), ("duree", tr("Durée"))):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(key in self._card_fields())
            a.toggled.connect(lambda on, k=key: self._set_card_field(k, on))

    def _set_card_field(self, key: str, on: bool) -> None:
        cur = self._card_fields() - {key} | ({key} if on else set())
        self._ctx.settings.set("catalogue_card_fields", [k for k in CARD_FIELDS if k in cur])
        self.grid.viewport().update()

    def _set_explore_field(self, key: str, on: bool) -> None:
        cur = self._explore_fields() - {key} | ({key} if on else set())
        self._ctx.settings.set("explore_card_fields", [k for k in EXPLORE_FIELDS if k in cur])
        self.explore.refresh_layout()                   # la hauteur de carte dépend des champs cochés
        self.grid.viewport().update()

    def _sync_sites_box(self) -> None:
        """Liste des sites (comptes après le filtre de prix) ; les sites supprimés ou désactivés ne sont plus filtrables."""
        sites = [x for x in self.explore.active_sites() if x["enabled"]]          # clé présente si exigée
        cur = self.explore.site_filter
        if cur is not None and not cur <= {x["id"] for x in sites}:
            cur = cur & {x["id"] for x in sites} or None                  # filtre vide : tous (jamais une grille vide muette)
            self.explore.set_site_filter(cur)
        counts = self.explore.site_counts()
        self.filter_bar.set_sites([(x["id"], x["name"] + (" · " + tr("liste {name}", name=x["origin"]) if x.get("origin") else ""),
                                     counts.get(x["id"], 0)) for x in sites], sum(counts.values()), cur)

    def _sync_pick_boxes(self) -> None:
        """Listes « Format » et « Cerceau » (cerceaux possédés, relus à chaque fois) calées sur le filtre courant."""
        e = self.explore
        for box, all_, items, cur in ((self.format_box, tr("Tous les formats"), [(x.upper(), x) for x in FORMATS], e.format_filter),
                                      (self.hoop_box, tr("Tous les cerceaux"), [(h.name, h.name) for h in hoops.owned(self._ctx.settings)],
                                       e.hoop_filter)):
            with QSignalBlocker(box):
                box.clear()
                box.addItem(all_, None)
                for label, data in items:
                    box.addItem(label, data)
                box.setCurrentIndex(max(box.findData(cur), 0))
            box.fit()

    def _price_chosen(self, mode: str) -> None:
        self.explore.set_price_filter(mode)
        self.price_btns[mode].setChecked(True)
        self._sync_sites_box()                          # les comptes suivent le filtre de prix

    def _refresh_clicked(self) -> None:
        """Actualiser : en Explorer, relance la recherche ; sinon, rescan des dossiers."""
        if not self.state.explore:
            self.reanalyse()
        elif self.explore.query.strip():
            self.explore.refresh(self.explore.query)        # sauvegardée : grille gardée, nouveautés ajoutées

    def _add_explore_site(self) -> None:
        from ui.explore_site_dialog import ExploreSiteDialog          # lot E : import tardif
        dlg = ExploreSiteDialog(self._ctx, parent=self)
        dlg.saved.connect(self._explore_site_saved)
        dlg.exec()

    def _explore_site_saved(self, _site=None) -> None:
        self._sync_sites_box()
        if self.state.explore and self.explore.query.strip():
            self.explore.run(self.explore.query)

    def _grid_link(self, mid: int) -> None:
        r = self.explore.result_of(mid)
        if r is not None:
            self.explore_actions.open_page(r)

    def _save_search(self) -> None:
        """Bouton « Sauvegarder la recherche » : seule façon d'alimenter le bloc « Recherches » depuis Explorer.
        Un bookmark vole du bouton vers le bloc (260 ms) puis la recherche est enregistrée ; sans animation : tout de suite."""
        query = self.explore.query
        if not query.strip() or getattr(self, "_fly", None) is not None:
            return
        if self.search_history.has(query):              # déjà sauvegardée : le second clic la renvoie dans l'historique (cache gardé)
            explore_saved.set_saved(query, False)
            self.search_history.remove(query, notify=False)
            self._sync_bookmark()
            self.toast.say(tr("Recherche retirée"))
            return

        def commit() -> None:
            self.search_history.record(query, external=True)
            explore_saved.save(query, self.explore._found_list)       # résultats gardés : relecture sans réseau
            self._sync_bookmark()
            self.toast.say(tr("Recherche sauvegardée"))

        btn = self.explore_save_btn
        if not anim.enabled() or not btn.isVisible():
            commit()
            return
        sec = self.left_panel.sections["searches"]
        target = sec if sec.isVisible() else self.left_panel            # bloc encore masqué : haut du panneau gauche
        size = 20
        end = QRect(target.mapTo(self, QPoint(12, 6)), QSize(size, size))
        lab = QLabel(self)
        lab.setPixmap(icons.pixmap("bookmark", self.theme.tokens.accent, size))
        lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lab.setGeometry(QRect(btn.mapTo(self, btn.rect().center()) - QPoint(size // 2, size // 2), QSize(size, size)))
        lab.show()
        lab.raise_()
        self._fly = lab

        def done() -> None:
            self._fly = None
            lab.deleteLater()
            commit()

        anim.geometry(lab, end, on_done=done, ms=260)

    def _sync_explore(self) -> None:
        e = self.explore
        self.filter_bar.set_explore_busy(e.busy)
        self.explore_group_box.setEnabled(not e.busy)       # « Par source » : à la fin de la recherche seulement
        self._sync_search_banner()
        self._sync_bookmark()
        self._sync_sites_box()
        self.explore_group_box.setCurrentIndex(1 if e.grouped else 0)
        with QSignalBlocker(self.price_group):
            self.price_btns[e.price_filter].setChecked(True)
        self._sync_pick_boxes()
        self.explore_group_box.setToolTip(tr("Regrouper les résultats") + " : " + self.explore_group_box.currentText().lower())
        self.explore_group_box.fit()
        self._update_counts()
        self._update_empty()

    def delete_search_and_cache(self, query: str) -> None:
        """Suppression unique d'une recherche : cache disque, entrée sauvegardée du bloc « Recherches », puis bookmark resynchronisé."""
        explore_saved.delete_search_and_cache(query)
        if self.search_history.has(query):
            self.search_history.remove(query, notify=False)     # déjà retirée quand l'appel vient du signal `removed`
        self._sync_bookmark()

    def _sync_bookmark(self) -> None:
        """Bookmark : plein seulement si le TEXTE du champ est une recherche sauvegardée (contour dès qu'il s'en écarte) ;
        actif s'il correspond à la recherche affichée ou à une sauvegardée (à retirer)."""
        t = self.filter_bar.texte.text().strip()
        saved = bool(t) and self.search_history.has(t)
        shown = bool(t) and fold_text(t) == fold_text(self.explore.query.strip())
        self.filter_bar.set_bookmarked(saved, bool(t) and (shown or saved) and not self.explore.busy)

    def _sync_search_banner(self) -> None:
        e, b = self.explore, self.search_banner
        if not (e.busy and not e.silent and self.state.explore):
            b.finish()
            return
        b.begin()
        names = explore.source_names()
        act = []
        if e.last_site is not None:
            sid, n = e.last_site
            name = names.get(sid, sid)
            act.append(tr("{site} : aucun résultat lisible", site=name) if sid in e.unreadable else f"{name} +{n}")
        act += [tr("{site} via navigateur…", site=names.get(sid, sid)) for sid in e.pending_sites]
        b.set_state(e.query, e.sites_done, e.sites_explored, " · ".join(act), e.recent_pixmaps)

    def _show_history(self) -> None:
        """Chevron du champ vide : historique des recherches (non sauvegardées, récentes d'abord) ; choisir = cache puis actualisation."""
        menu = HistoryMenu(explore_saved.history(), self)
        menu.chosen.connect(self._history_picked)
        menu.removed.connect(self.delete_search_and_cache)
        menu.cleared.connect(lambda: [self.delete_search_and_cache(q) for q in explore_saved.history()])
        self._history_menu = menu
        menu.popup_under(self.filter_bar.texte)

    def _history_picked(self, text: str) -> None:
        self.filter_bar.texte.setText(text)
        self.filter_bar.texte.setCursorPosition(0)
        self.explore.open_saved(text)

    def _explore_requested(self, text: str) -> None:
        if self.effective_view() == VIEW_FOLDERS:
            self._choose_view(VIEW_LIST)
        self.explore.run(text)

    def _scope_chosen(self, scope: str) -> None:
        if scope == SEARCH_LIBRARY:
            self.explore.leave()
            self._refresh_page()                          # sans dossier source : retour à la page vide
            return
        if self.effective_view() == VIEW_FOLDERS:
            self._choose_view(VIEW_LIST)
        self.explore.enter()
        self._refresh_page()                              # Explorer n'a pas besoin de dossier source

    def _grid_heart(self, mid: int) -> None:
        """Cœur d'une vignette : favori local, ou favori distant (lien) en mode Explorer."""
        r = self.explore.result_of(mid) if self.state.explore else None
        if r is not None:
            self.explore_actions.toggle_favorite(r)
        elif not self.state.explore:
            self.toggle_favorite([mid])

    def _leave_explore(self) -> None:
        if self.state.explore:
            self.filter_bar.set_search_scope(SEARCH_LIBRARY)

    def _search_picked(self, text: str) -> None:
        """Clic sur une recherche passée : champ rempli (la recherche suit), grille affichée si on était en vue Dossiers."""
        if self.effective_view() == VIEW_FOLDERS:
            self._choose_view(VIEW_LIST)
        saved = self.search_history.has(text)            # recherche sauvegardée d'Explorer : résultats du cache, sans réseau
        if saved and self.filter_bar.search_scope != SEARCH_EXPLORE:
            self.filter_bar.texte.clear()                # sinon le changement de portée lancerait la recherche
            self.filter_bar.set_search_scope(SEARCH_EXPLORE)
        self.filter_bar.texte.setText(text)
        self.filter_bar.texte.setCursorPosition(0)       # le champ repart du bord gauche
        if saved:
            self.explore.open_saved(text)

    # --- mode classement (« Sans tag », « À valider ») --------------------------------------------------------
    @property
    def classify_mode(self) -> str | None:
        f = self.state.tag_filter
        return f if is_classify_filter(f) else None

    def _tag_filter_changed(self) -> None:
        """Entrer dans une entrée de classement : panneau droit de classement (sans onglets), première vignette
        sélectionnée dès l'arrivée des résultats. En sortir : onglets rétablis."""
        mode = self.classify_mode
        if mode is not None:
            self.state.set_selection([])
        self.classify.set_mode(mode)
        self.right.set_overlay_active(mode is not None)
        self._classify_wait, self._classify_target = mode is not None, None
        self.act_validate.setEnabled(mode is not None)
        self.act_skip.setEnabled(mode == MODE_PENDING)
        self.act_validate.setText(tr("Tout valider") if mode == MODE_PENDING else tr("Valider et suivant"))
        self._update_empty()

    def _classify_after_results(self) -> None:
        s = self.state
        if not self._classify_wait or self.classify_mode is None or s.debounce.isActive() or s.query_pending:
            return
        self._classify_wait = False
        rows = self.grid.motifs.rows
        if not rows:
            s.set_selection([])
            return
        row = self.grid.motifs.row_of(self._classify_target) if self._classify_target is not None else -1
        self._classify_select(max(0, row))

    def _select_explore_url(self, url: str) -> bool:
        """Sélectionne la carte Explorer dont la page vaut `url` ; False si elle n'est pas dans la grille."""
        from core.explore_detail import normalize_url
        want = normalize_url(url)
        mid = next((m for m, r in self.explore.results.items() if r.page_url and normalize_url(r.page_url) == want), None)
        row = next((i for i in range(len(self.grid.motifs.rows)) if (m := self.grid.motifs.motif_at(i)) and m.id == mid), None)
        if mid is None or row is None:
            return False
        self._classify_select(row)
        return True

    def _classify_select(self, row: int) -> None:
        """Sélectionne la vignette `row` et la fait défiler dans la vue, en douceur."""
        m = self.grid.motifs.motif_at(row)
        if m is None:
            return
        self.state.set_selection([m.id])
        idx = self.grid.motifs.index(row)
        bar = self.grid.verticalScrollBar()
        before = bar.value()
        self.grid.scrollTo(idx, self.grid.ScrollHint.EnsureVisible)
        after = bar.value()
        if after != before and anim.enabled():
            bar.setValue(before)
            anim.value(self.grid, before, after, lambda v: bar.setValue(round(v)), ms=anim.NORMAL)

    def _classify_advance(self, motif_id: int) -> None:
        """Motif classé : la liste est relue (il la quitte) puis le suivant est sélectionné (sinon le précédent)."""
        m = self.grid.motifs
        i, nxt = m.row_of(motif_id), None
        if i >= 0:
            nxt = m.rows[i + 1].id if i + 1 < len(m.rows) else (m.rows[i - 1].id if i > 0 else None)
        self._classify_wait, self._classify_target = True, nxt
        self.state.notify_tags()

    def _skip_to_next(self, motif_id: int) -> None:
        """« Passer » : sélectionne le motif suivant de la grille (le dernier reste sélectionné)."""
        m = self.grid.motifs
        i = m.row_of(motif_id)
        if 0 <= i and i + 1 < len(m.rows):
            self._classify_select(i + 1)

    def skip_classify(self) -> bool:
        """Raccourci « Passer » du mode « À valider »."""
        return self.classify_mode == MODE_PENDING and self.classify.skip()

    def _leave_classify(self) -> None:
        """« Retour à la bibliothèque » (liste vide) : portée « Tous les motifs », filtre de tag effacé."""
        self.state.set_scope(SCOPE_ALL)

    def validate_classify(self) -> bool:
        """⌥↩ : « Tout valider » / « Valider et suivant » du panneau de classement."""
        return self.classify_mode is not None and self.classify.validate()

    # --- bloc Machine : épinglage en overlay ----------------------------------------------------------------
    def _build_dock(self) -> None:
        self._pinned = False
        self._machine_temp = False                  # bloc masqué affiché le temps d'un dépôt
        self.machine_overlay = MachineOverlay(self.center)
        self.toast.avoid(self.machine_overlay)              # le toast reste au-dessus du bloc épinglé
        self.left_panel.blocks_changed.connect(lambda: self.machine_overlay.sync(self._pinned))

    @property
    def machine_pinned(self) -> bool:
        return self._pinned

    @staticmethod
    def _inset(w: QWidget) -> QWidget:
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(style.SP_S, 0, style.SP_XS, 0)
        lay.addWidget(w)
        return host

    # --- construction : centre ------------------------------------------------------------------
    def _build_center(self) -> None:
        self.center = QStackedWidget()
        self.center.setObjectName("CenterPanel")
        self.center_host = QWidget()
        outer = QHBoxLayout(self.center_host)          # [rail d'outils de l'Atelier | colonne centrale]
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.atelier_rail = QWidget()                   # rempli après la création de l'Atelier ; visible sur sa page seulement
        self.atelier_rail.setObjectName("AtelierRail")          # fond de la barre + liseret droit (QSS)
        self.atelier_rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.atelier_rail)
        host = QVBoxLayout()
        host.setSpacing(0)
        outer.addLayout(host, 1)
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
        self.grid_head = QWidget()                      # en-tête de grille (docké au-dessus de toute grille) : bibliothèque, titre de la portée, sélection
        hl = QHBoxLayout(self.grid_head)
        hl.setContentsMargins(style.SP_3XL, style.SP_XXL, style.SP_3XL, style.SP_XS)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.head_library = QLabel()
        self.head_library.setProperty("role", "secondary")
        self.head_title = QLabel()
        self.head_title.setProperty("role", "pageTitle")
        self.head_title.setMinimumWidth(40)
        self.head_title.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)   # rétrécit jusqu'à 40 px
        titles.addWidget(self.head_library)
        self.sort_box = IconCombo(16 + 20 + 2)         # icône seule fermée ; « Trier par » : « mode » ou « mode:desc » dans itemData
        for label, key in self._sort_entries():
            self.sort_box.addItem(label, key)
        self._sync_sort_box()
        style.name(self.sort_box, tr("Trier les motifs"))
        self.sort_box.activated.connect(self._sort_chosen)
        self.state.sort_changed.connect(self._sync_sort_box)
        self.title_row = QHBoxLayout()                  # titre et outils Explorer sur une même ligne, centrés verticalement
        self.title_row.setContentsMargins(0, 0, 0, 0)
        self.title_row.setSpacing(style.SP_L)
        self.title_row.addWidget(self.head_title, 0, Qt.AlignmentFlag.AlignVCenter)
        self.title_row.addStretch(1)
        titles.addLayout(self.title_row)
        hl.addLayout(titles, 1)
        side = QVBoxLayout()                            # à droite : tri au-dessus de « N sélectionné(s) »
        side.setSpacing(style.SP_XS)
        side.addStretch(1)
        sp = self.sort_box.sizePolicy()
        sp.setRetainSizeWhenHidden(True)               # Explorer : la hauteur de l'en-tête ne change pas
        self.sort_box.setSizePolicy(sp)
        self.card_fields_btn = self._explore_menu_btn(tr("Informations affichées sur les vignettes"))
        self.card_fields_btn.setProperty("role", "headpick")
        self.card_fields_btn.setFixedWidth(16 + 2 + 16)                 # comme le bouton « Champs » de l'Explorer
        self.card_fields_menu = QMenu(self.card_fields_btn)
        self.card_fields_btn.setMenu(self.card_fields_menu)
        self.card_fields_menu.aboutToShow.connect(self._rebuild_card_fields_menu)
        sort_row = QHBoxLayout()                        # affichage des vignettes, puis tri
        sort_row.setSpacing(style.SP_XS)
        sort_row.addStretch(1)
        sort_row.addWidget(self.card_fields_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        sort_row.addWidget(self.sort_box, 0, Qt.AlignmentFlag.AlignVCenter)
        side.addLayout(sort_row)
        self.explore_group_box = IconCombo(16 + 2)             # icône seule fermée, sans chevron (rôle « headpick ») ; libellés dans la liste
        self.explore_group_box.setProperty("role", "headpick")
        self.explore_group_box.addItem(tr("Mélangés"), False)
        self.explore_group_box.addItem(tr("Par source"), True)
        style.name(self.explore_group_box, tr("Regrouper les résultats"), tr("Regrouper les résultats"))
        self.explore_group_box.setToolTip(tr("Regrouper les résultats"))
        self._group_icons()
        self.explore_fields_btn = self._explore_menu_btn(tr("Champs affichés sur les vignettes"))
        self.explore_fields_btn.setProperty("role", "headpick")
        self.explore_fields_menu = QMenu(self.explore_fields_btn)
        self.explore_fields_btn.setMenu(self.explore_fields_menu)
        self.explore_fields_menu.aboutToShow.connect(self._rebuild_fields_menu)      # coches à jour à chaque ouverture
        self.explore_fields_btn.setVisible(False)
        self.price_seg = QFrame()                       # Tous | Gratuit | Payant (rôles QSS « viewswitch » / « viewbtn »)
        self.price_seg.setProperty("role", "viewswitch")
        style.name(self.price_seg, tr("Filtrer par prix"))
        seg = QHBoxLayout(self.price_seg)
        seg.setContentsMargins(1, 1, 1, 1)
        seg.setSpacing(style.SP_XXS)
        self.price_group = QButtonGroup(self.price_seg)
        self.price_group.setExclusive(True)
        self.price_btns: dict[str, QToolButton] = {}
        for key, label in (("all", tr("Tous")), ("free", tr("Gratuit")), ("paid", tr("Payant"))):
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setProperty("role", "viewbtn")
            b.setProperty("seglabel", True)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.setToolTip(tr("Filtrer par prix") + " : " + label.lower())
            style.name(b, label)
            b.clicked.connect(lambda _c=False, k=key: self._price_chosen(k))
            self.price_group.addButton(b)
            seg.addWidget(b)
            self.price_btns[key] = b
        self.price_btns["all"].setChecked(True)
        self.format_box, self.hoop_box = FitCombo(), FitCombo()        # filtres côté client, comme le prix
        for box, label, handler in ((self.format_box, tr("Format"), lambda: self.explore.set_format_filter(self.format_box.currentData())),
                                    (self.hoop_box, tr("Cerceau"), lambda: self.explore.set_hoop_filter(self.hoop_box.currentData()))):
            box.setProperty("role", "headpick")
            style.name(box, label, label)
            box.setToolTip(label)
            box.activated.connect(lambda _i, h=handler: h())
        # À droite du titre : prix, format, cerceau, affichage, champs (visibles en Explorer seulement)
        for w_ in (self.price_seg, self.format_box, self.hoop_box, self.explore_group_box, self.explore_fields_btn):
            self.title_row.addWidget(w_, 0, Qt.AlignmentFlag.AlignVCenter)
            w_.setVisible(False)
        self.explore_fields_btn.setFixedWidth(16 + 2 + 16)               # icône + padding + liseré : Qt réserve sinon 3 px pour l'indicateur de menu
        self.price_seg.setFixedHeight(30)                   # même hauteur que les deux sélecteurs (QSS « headpick »)
        self.head_title.setMinimumHeight(max(self.head_title.sizeHint().height(), self.explore_fields_btn.sizeHint().height()))  # hauteur d'en-tête stable
        hl.addLayout(side)
        self.filter_bar = FilterBar(self.state)
        self.explore_spin, self.explore_save_btn = self.filter_bar.explore_spin, self.filter_bar.explore_save_btn
        self.explore_gear_btn = self.filter_bar.explore_gear_btn        # ces trois boutons vivent dans la barre de filtres
        self.filter_bar.refresh_requested.connect(self._refresh_clicked)
        self.filter_bar.search_recorded.connect(self.search_history.record)
        self.filter_bar.texte.textChanged.connect(lambda _t: self._sync_bookmark())      # contour dès que le texte quitte la recherche sauvegardée
        self.filter_bar.history_requested.connect(self._show_history)
        self.search_history.chosen.connect(self._search_picked)
        self.search_history.removed.connect(self.delete_search_and_cache)     # × du bloc « Recherches » : suppression totale
        self.explore = ExploreSearch(self._ctx, self.state, self.loader, self)
        self.explore.message.connect(lambda text: self.toast.say(text))
        self.explore.columns = self.grid_columns
        self.explore.visible_rows = lambda: self.grid.visible_rows()
        self.explore.is_saved = self.search_history.has
        self.explore.changed.connect(self._sync_explore)
        self.filter_bar.bookmark_clicked.connect(self._save_search)
        self.filter_bar.site_add_requested.connect(self._add_explore_site)
        self.filter_bar.site_filter_changed.connect(self.explore.set_site_filter)
        self.search_history.content_changed.connect(self._sync_bookmark)
        self.explore_group_box.activated.connect(lambda i: self.explore.set_grouped(bool(self.explore_group_box.itemData(i))))
        self.state.zoom_changed.connect(lambda _z: QTimer.singleShot(0, self.explore.relayout))
        self.filter_bar.explore_requested.connect(self._explore_requested)
        self.filter_bar.scope_changed.connect(self._scope_chosen)
        self.explore_actions = ExploreActions(self._ctx, self)
        self.explore_actions.message.connect(lambda text: self.toast.say(text))
        self.explore_actions.atelier_requested.connect(self._open_nas_in_atelier)
        for sig in (self.state.scope_changed, self.state.tag_filter_changed, self.state.collection_changed):
            sig.connect(self._leave_explore)               # toute navigation dans la bibliothèque quitte « Explorer »
        host.addWidget(self.filter_bar)
        self.update_banner = _UpdateBanner()            # nouvelle version (refermable pour la session)
        self.update_banner.open_requested.connect(lambda: self.show_update_dialog())
        host.addWidget(self.update_banner)
        self.search_banner = SearchBanner()             # recherche Explorer en cours : avancement, sites en attente, « Annuler »
        self.search_banner.cancel_requested.connect(self.explore.cancel_search)
        self.explore.progress.connect(self._sync_search_banner)
        host.addWidget(self.search_banner)
        self.convert_banner = ConvertBanner()           # visible seulement dans la vue « À convertir »
        self.convert_banner.setVisible(False)
        host.addWidget(self.convert_banner)
        self.fix_banner = _FixBanner()                  # visible seulement dans la vue « Corrections »
        self.fix_banner.setVisible(False)
        host.addWidget(self.fix_banner)
        host.addWidget(self.center, 1)
        self.grid = MotifGrid(self.state, self.loader)
        self.toast = Toast(self.center)
        self.grid.delegate.chip_of = self.explore.chip_of
        d = self.grid.delegate
        d.result_of, d.fields = self.explore.result_of, self._explore_fields
        d.card_fields = self._card_fields
        d.bookmarked = lambda mid: (lambda r: r is not None and self.explore_actions.is_favorite(r.key))(self.explore.result_of(mid))
        d.added = self.explore_actions.is_added
        self.explore.changed.connect(self.explore_actions.invalidate_added)
        self.explore_actions.collection_changed.connect(self.grid.viewport().update)
        d.is_paid = lambda mid: (lambda r: r is not None and self.explore.site_type(r.source) == "paid")(self.explore.result_of(mid))
        self.grid.link_requested.connect(self._grid_link)
        self.explore_actions.favorites_changed.connect(self.grid.viewport().update)
        self.explore.result_replaced.connect(lambda _mid: self.grid.viewport().update())
        self.explore.fields = self._explore_fields
        d.card_lines = lambda: self.explore.card_lines
        self._sync_sites_box()
        self._rebuild_fields_menu()
        self.explore_hover = ExploreHover(self.grid, self.state, self.explore, self.explore_actions, self._ctx.runner)
        self.message = QWidget()
        ml = QVBoxLayout(self.message)
        ml.addStretch(1)
        self.message_label = QLabel()
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setProperty("role", "section")
        style.name(self.message_label, tr("Message de la grille"))
        self.message_btn = QPushButton(tr("Effacer les filtres"))
        self.message_btn.clicked.connect(self.filter_bar.clear_all)
        ml.addWidget(self.message_label)
        ml.addWidget(self.message_btn, 0, Qt.AlignmentFlag.AlignCenter)
        ml.addStretch(1)
        self.grid_stack = QStackedWidget()
        self.grid_stack.addWidget(self.grid)
        self.grid_stack.addWidget(self.message)
        pl.addWidget(self.grid_head)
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
        self.nuancier = NuancierDrawer(self._ctx, self.center_host, self.filter_bar)
        self.toast.avoid(self.nuancier.tab)                 # le toast se pose au-dessus de la tirette « Mes bobines »
        self.spool_manager = SpoolManager(self._ctx)       # index 3 : gestionnaire de bobines (entrée « Couleurs »)
        self.spool_manager.message.connect(lambda text: self.toast.say(text))
        self.spool_manager.changed.connect(self._spools_changed)
        self.spool_manager.changed.connect(self.nuancier.refresh_stock)
        self.nuancier.changed.connect(self._spools_changed)
        self.nuancier.changed.connect(self.spool_manager.refresh)
        self.nuancier.message.connect(lambda text: (self.nuancier.toast if self.nuancier.is_open else self.toast).say(text))
        self.center.addWidget(self.spool_manager)
        self.key_view = KeyFilesView(self._ctx, loader=self.loader)            # index 4 : « Relais Wi-Fi USB » (contenu de la clé)
        self.key_view.configure_requested.connect(lambda: self.open_settings("link"))
        self.key_view.setup_requested.connect(self.open_key_setup)
        self.key_view.pattern_selected.connect(self._key_pattern_selected)
        self.key_view.settings_tab_requested.connect(lambda: self.show_tab("key"))
        self.key_view.secure_send_requested.connect(lambda ids: (self.state.set_selection(ids), self.send_selection()))
        self.center.addWidget(self.key_view)
        self.atelier = AtelierPage(ctx=self._ctx)
        self.center.addWidget(self.atelier)                                    # index 5 : « Atelier » (éditeur de broderie)
        self.atelier.install_tools(self.filter_bar)
        rail = QVBoxLayout(self.atelier_rail)
        rail.setContentsMargins(0, 0, 1, 0)             # 1 px : le liseret droit du rail reste visible sous la barre
        rail.setSpacing(0)
        top = QHBoxLayout()                             # même ligne et même x que le bouton de repli de la barre du haut
        top.setContentsMargins(style.CENTER_CONTENT_X, 0, 0, 0)
        self.rail_left_btn = framed()
        top.addWidget(self.rail_left_btn, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        top_w = QWidget()
        top_w.setFixedHeight(ROW1_H)
        top_w.setLayout(top)
        rail.addWidget(top_w)
        self.rail_gap = QWidget()                       # descend les outils au niveau de la zone de travail (_align_rail)
        rail.addWidget(self.rail_gap)
        rail.addWidget(self.atelier.toolbar, 1)        # ré-parente la barre d'outils hors de la page
        self.atelier.installEventFilter(self)           # bannières ou onglets qui changent : la zone de travail bouge
        self._fit_anim = None                            # mouvement d'ajustement en cours (anim.geometry)
        self._fit_restore = None                         # géométrie d'avant l'ajustement à l'écran (double-clic sur l'en-tête)
        for bar in (self.filter_bar, self.library_switcher):
            bar.installEventFilter(self)                 # bandes d'en-tête : double-clic dans le vide = ajuster à l'écran
        self.atelier.message.connect(lambda text: self.toast.say(text))
        self.atelier.motifs_dropped.connect(self._atelier_dropped)    # motifs glissés sur la page ouverte
        self.atelier.send_requested.connect(self.open_send)       # « Envoyer » de l'Atelier ; ⌘↩ y est routé (send_selection)
        self.atelier.changed.connect(self._update_send_actions)
        self.atelier.settings_requested.connect(lambda: self.open_settings())
        self.state.scope_changed.connect(self._update_send_actions)
        self.atelier.status_changed.connect(lambda _t: self.state.scope == SCOPE_ATELIER and self._update_counts())
        self.drop_overlay = DropOverlay(self.center_host)
        self.setAcceptDrops(True)
        self.center.currentChanged.connect(lambda _i: self._update_view_actions())
        ctxs = {PAGE_EMPTY: "empty", PAGE_LIST: "list", PAGE_FOLDERS: "folders", PAGE_SPOOLS: "spools",
                PAGE_KEY: "key", PAGE_ATELIER: "atelier"}
        self.center.currentChanged.connect(lambda i: self.filter_bar.set_context(ctxs[i]))
        self.center.currentChanged.connect(lambda i: self.atelier_rail.setVisible(i == PAGE_ATELIER))
        self.atelier_rail.setVisible(self.center.currentIndex() == PAGE_ATELIER)
        self.filter_bar.set_context(ctxs[self.center.currentIndex()])
        self.filter_bar.spools_search.connect(self.spool_manager.set_search)
        self.spool_manager.open_chart_requested.connect(self.open_nuancier)
        # le tiroir (barre repliée comprise) n'existe que sur la page « Couleurs »
        self.center.currentChanged.connect(lambda i: self.nuancier.set_available(i == PAGE_SPOOLS))
        self.nuancier.set_available(self.center.currentIndex() == PAGE_SPOOLS)

    def _align_rail(self) -> None:
        """Premier outil du rail à la hauteur du haut de la zone de travail (règle du haut) de l'Atelier."""
        top = self.atelier.top_ruler.mapTo(self.center_host, QPoint(0, 0)).y()
        pad = self.atelier.toolbar.layout().contentsMargins().top()
        self.rail_gap.setFixedHeight(max(0, top - ROW1_H - pad))

    def eventFilter(self, obj, e) -> bool:                                  # noqa: N802
        if obj is self.atelier and e.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            QTimer.singleShot(0, self._align_rail)       # après la mise en page des onglets et de la règle
        if e.type() == QEvent.Type.MouseButtonDblClick and obj in (self.filter_bar, self.library_switcher) \
                and e.button() == Qt.MouseButton.LeftButton and self._header_blank(obj, e.position().toPoint()):
            self.toggle_fit_screen()
            return True
        return super().eventFilter(obj, e)

    @staticmethod
    def _header_blank(bar: QWidget, pos: QPoint) -> bool:
        """Le point de l'en-tête est-il dans le vide (ni bouton, ni champ, ni menu, ni onglet) ?"""
        from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QMenuBar, QSlider
        w = bar.childAt(pos)
        while w is not None and w is not bar:
            if isinstance(w, (QAbstractButton, QLineEdit, QComboBox, QMenuBar, QSlider, QAbstractSpinBox)):
                return False
            w = w.parentWidget()
        return True

    def showEvent(self, e) -> None:                                         # noqa: N802
        super().showEvent(e)
        if self._titlebar is None:                       # fenêtre native créée : double-clic sur le titre = ajuster à l'écran
            self._titlebar = mac_titlebar.install(self, self.toggle_fit_screen)
            if self._titlebar is not None:
                self.destroyed.connect(functools.partial(mac_titlebar.remove, self._titlebar))   # sans référence à self

    def toggle_fit_screen(self) -> None:
        """Ajuste la fenêtre à la zone utile de son écran (sans Dock ni barre des menus) ; au second appel, si elle y
        est encore, restaure la taille et la position d'avant. Plein écran ou agrandie : le comportement Qt habituel."""
        if self.isFullScreen():
            return
        screen = self.screen() or self.windowHandle().screen()
        area = screen.availableGeometry()
        frame, inner = self.frameGeometry(), self.geometry()
        near = all(abs(a - b) <= 4 for a, b in zip(frame.getCoords(), area.getCoords()))   # macOS applique en différé
        restore, fitted = self._fit_restore or (None, None)
        moving = self._fit_anim is not None
        anim.stop(self._fit_anim)                                   # double-clic pendant le mouvement : on repart d'ici
        self._fit_anim = None
        if restore is not None and (moving or near or self.isMaximized() or inner == fitted):   # toujours ajustée
            self.setWindowState(Qt.WindowState.WindowNoState)
            self._fit_restore = None
            self._fit_anim = anim.geometry(self, restore, self._fit_done)
            return
        if self.isMaximized():                                     # agrandie par le système : comportement habituel
            self.showNormal()
            return
        dl, dt = inner.left() - frame.left(), inner.top() - frame.top()        # bordure et barre de titre système
        dr, db = frame.right() - inner.right(), frame.bottom() - inner.bottom()
        target = area.adjusted(dl, dt, -dr, -db)                                # zone cliente qui remplit l'écran utile
        self._fit_restore = (inner, target)

        def done() -> None:
            self._fit_done()
            if self._fit_restore is not None:
                self._fit_restore = (inner, self.geometry())        # la taille obtenue peut différer (écran trop petit)
        self._fit_anim = anim.geometry(self, target, done)

    def _fit_done(self) -> None:
        self._fit_anim = None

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

    def _zoom(self, steps: int) -> None:
        """Zoom du menu : la vue de l'Atelier quand elle est affichée (0 : ajuster au cadre), sinon la grille."""
        if self.center.currentIndex() == PAGE_ATELIER:
            self.atelier.fit() if steps == 0 else self.atelier.zoom_by(steps)
        elif steps == 0:
            self.state.set_zoom(ZOOM_DEFAULT)
        else:
            self.state.zoom_by(steps)

    def open_in_atelier(self) -> None:
        """Ouvre dans l'Atelier le fichier du motif sélectionné."""
        path = self._atelier_path(self._selected_motifs())
        if path:
            self.state.set_scope(SCOPE_ATELIER)
            self.atelier.open_path(path)

    def revectorize(self, original: str) -> None:
        """Original gardé d'un dessin vectorisé automatiquement : fenêtre de numérisation de l'Atelier (réglages fins)."""
        if os.path.isfile(original):
            self.state.set_scope(SCOPE_ATELIER)
            self.atelier.import_path(original)

    @staticmethod
    def _atelier_path(motifs: list) -> str:
        """Fichier lisible du motif quand un seul est sélectionné, sinon ""."""
        if len(motifs) != 1:
            return ""
        return next((p.abs_path for p in motifs[0].paths if not p.missing and os.path.isfile(p.abs_path)), "")

    def _build_actions(self) -> None:
        self.act_open_atelier = self._act(tr("Ouvrir dans l'Atelier"), lambda: self.open_in_atelier(), None, "edit")
        self.act_add = self._act(tr("Ajouter un dossier"), lambda: self.add_folder(), "Ctrl+O", "folder-plus")
        self.act_import_art = self._act(tr("Importer des dessins…"), lambda: self.import_drawings(), None)
        self.act_import_ext = self._act(tr("Importer des motifs…"), lambda: self.import_external(), None)
        self.act_remove = self._act(tr("Retirer le dossier"), lambda: self.remove_folder(), None, "folder-minus")
        self.act_reindex = self._act(tr("Rescanner les dossiers"), lambda: self.reanalyse(), "Ctrl+R", "refresh")
        self.act_reindex_all = self._act(tr("Tout rescanner"), lambda: self.reanalyse(force=True), "Ctrl+Alt+R")
        self.act_zoom_out = self._act(tr("Zoom arrière"), lambda: self._zoom(-1), "Ctrl+-", "zoom-out")
        self.act_zoom_in = self._act(tr("Zoom avant"), lambda: self._zoom(1), ["Ctrl+=", "Ctrl++"], "zoom-in")
        self.act_zoom_reset = self._act(tr("Taille par défaut"), lambda: self._zoom(0), "Ctrl+0")
        self.act_usb = self._act(tr("Copier sur clé USB"), lambda: self.actions_io.copy_to_volume(),
                                 "Ctrl+Shift+U", "usb")
        self.act_pdf = self._act(tr("Enregistrer en PDF"), lambda: self.actions_io.save_pdf(), "Ctrl+Shift+E", "pdf")
        self.act_print = self._act(tr("Imprimer le catalogue"), lambda: self.actions_io.print_catalogue(),
                                   "Ctrl+P", "printer")
        self.act_send = self._act(send_label(), lambda: self.send_selection(),
                                  ["Ctrl+Return", "Ctrl+Enter"], "send")
        self.act_send.setEnabled(False)
        self.act_queue = self._act(queue_add(), lambda: self.toggle_queue(), None, None)
        self.act_queue.setEnabled(False)
        self._queue_remove = False                # état : la sélection est déjà dans la file (bascule de `toggle_queue`)
        self.act_embroidered = self._act(tr("Marquer comme brodé…"), lambda: self.mark_embroidered())
        self.act_embroidered.setEnabled(False)
        self.act_similar = self._act(tr("Motifs comme celui-ci"), lambda: self.show_similar())
        self.act_similar.setEnabled(False)
        self.act_shopping = self._act(tr("Liste de courses de fils…"), lambda: self.open_shopping())
        self.act_shopping.setEnabled(False)
        self.act_workshop = self._act(tr("Fiche atelier PDF…"), lambda: self.save_workshop())
        self.act_workshop.setEnabled(False)
        self.act_duplicates = self._act(tr("Rechercher les doublons…"), lambda: self.open_duplicates())
        self.act_key_files = self._act(tr("Relais Wi-Fi USB"), lambda: self.open_key_files())
        self.act_reveal = self._act(tr("Voir la source"), lambda: self.reveal_selection(), "Ctrl+Shift+O", "reveal")
        self.act_reveal.setEnabled(False)
        self.act_validate = self._act(tr("Valider et suivant"), lambda: self.validate_classify(),
                                      ["Alt+Return", "Alt+Enter"])        # ⌥↩ (⌘↩ reste « Envoyer »)
        self.act_validate.setEnabled(False)
        self.act_skip = self._act(tr("Passer"), lambda: self.skip_classify(), ["Alt+Shift+Return", "Alt+Shift+Enter"])
        self.act_skip.setEnabled(False)
        self.act_fav = self._act(tr("Ajouter aux favoris"), lambda: self.toggle_favorite(), "Ctrl+D", "heart")
        self.act_fav.setEnabled(False)
        self.act_clear = self._act(tr("Effacer les filtres"), lambda: self.filter_bar.clear_all(), "Ctrl+Shift+F")
        self.act_find = self._act(tr("Rechercher"), lambda: self.focus_search(), "Ctrl+F")
        self.act_select_all = self._act(tr("Tout sélectionner dans la grille"), lambda: self.grid.select_all(),
                                        "Ctrl+A")
        self.act_preview = self._act(tr("Grand aperçu"), lambda: self._preview_current())
        self.act_preview.setShortcut(QKeySequence(Qt.Key.Key_Space))
        self.act_preview.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.grid.addAction(self.act_preview)
        self.act_delete = self._act(tr("Retirer du catalogue"), lambda: self.delete_selection(), "Ctrl+Backspace")
        self.act_delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)     # jamais dans un champ de saisie
        self.act_delete.setEnabled(False)
        self.grid.addAction(self.act_delete)
        self.act_trash = self._act(tr("Mettre à la corbeille…"), lambda: self.trash_selection())     # sans raccourci : jamais annulable
        self.act_trash.setEnabled(False)
        self.act_left = self._act(tr("Panneau gauche"), lambda c: self.set_left_shown(c), "Meta+Ctrl+S", None, True)
        self.act_left.setChecked(True)
        self.act_right = self._act(tr("Panneau droit"), lambda c: self.set_right_shown(c), "Ctrl+Alt+I",
                                   None, True)
        self.act_right.setChecked(True)
        self.filter_bar.attach_panel_actions(self.act_left, self.act_right)
        style.name(self.rail_left_btn, tr("Panneau gauche"))
        self.rail_left_btn.clicked.connect(lambda _c=False: self.act_left.trigger())
        self.act_left.changed.connect(lambda: FilterBar._mirror(self.rail_left_btn, self.act_left))
        FilterBar._mirror(self.rail_left_btn, self.act_left)
        self.tab_actions = []
        for i, tab in enumerate(self.right.tabs, 1):
            self.tab_actions.append(self._act(tr("Onglet {title}", title=tab.title), lambda _c=False, t=tab.id: self.show_tab(t),
                                              f"Ctrl+Alt+{i}"))
        self.act_settings = self._act(tr("Paramètres…"), lambda: self.open_settings(), "Ctrl+,", "settings")
        self.act_settings.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.act_wizard = self._act(tr("Relancer l'assistant…"), self.wizard_requested)
        self.act_shortcuts_help = self._act(tr("Aide-mémoire des raccourcis"), lambda: self.show_shortcuts_help(), "Ctrl+/")
        self.act_fake = self._act(tr("Mode simulation"), lambda c: self._toggle_fake(c), None, None, True)
        self.act_startup = self._act(tr("État de l'application…"), lambda: self.show_startup(force=True))
        self.act_quit = self._act(tr("Quitter"), self.close, "Ctrl+Q")
        self.act_copy = self._act(tr("Copier"), lambda: self.copy_selection_files(), "Ctrl+C")
        self.act_minimize = self._act(tr("Placer dans le Dock"), lambda: self.showMinimized(), "Ctrl+M")
        self.act_quit.setMenuRole(QAction.MenuRole.QuitRole)
        self.act_view_folders = self._act(tr("Dossiers"), None, "Ctrl+1", None, True)
        self.act_view_list = self._act(tr("Grille"), None, "Ctrl+2", None, True)
        self.act_parent = self._act(tr("Dossier parent"), lambda: self.folder_view.go_parent(), "Ctrl+Up")
        self.act_parent.setEnabled(False)
        self.view_group = QActionGroup(self)
        self.view_group.setExclusive(True)
        for act, mode in ((self.act_view_folders, VIEW_FOLDERS), (self.act_view_list, VIEW_LIST)):
            self.view_group.addAction(act)
            act.triggered.connect(lambda _c=False, m=mode: self._choose_view(m))
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for mode, text in ((JOUR, tr("Atelier de jour")), (NUIT, tr("Atelier feutré")), (AUTO, tr("Système"))):
            a = self._act(text, None, None, None, True)
            self.theme_group.addAction(a)
            a.triggered.connect(lambda _c=False, m=mode: self.theme.set_mode(m))
            self.theme_actions[mode] = a
        self.act_reindex.setEnabled(True)
        self.act_reindex_all.setEnabled(True)
        self._update_folder_actions()
        # id du registre (core.shortcuts) -> action ; les raccourcis personnalisés remplacent ceux ci-dessus
        self.shortcut_actions: dict[str, QAction] = {
            "add": self.act_add, "reindex": self.act_reindex, "reindex_all": self.act_reindex_all,
            "reveal": self.act_reveal, "usb": self.act_usb, "pdf": self.act_pdf, "print": self.act_print,
            "view_folders": self.act_view_folders, "view_list": self.act_view_list, "parent": self.act_parent,
            "zoom_out": self.act_zoom_out, "zoom_in": self.act_zoom_in, "zoom_reset": self.act_zoom_reset,
            "preview": self.act_preview, "find": self.act_find, "clear": self.act_clear,
            "select_all": self.act_select_all, "fav": self.act_fav, "validate": self.act_validate,
            "skip": self.act_skip, "delete": self.act_delete,
            "send": self.act_send, "left": self.act_left, "right": self.act_right,
            "settings": self.act_settings, "shortcuts_help": self.act_shortcuts_help, "quit": self.act_quit,
            **{f"tab_{i}": a for i, a in enumerate(self.tab_actions, 1)}}
        self.apply_shortcuts()
        self._ctx.shortcuts_changed.connect(self.apply_shortcuts)
        self._ctx.explore_lists_changed.connect(self._sync_sites_box)

    def _build_status_bar(self) -> None:
        sb = QStatusBar()
        self.setStatusBar(sb)
        sb.setSizeGripEnabled(False)
        self.count_label = QLabel()
        self.count_label.setContentsMargins(style.SP_XS, style.SP_XS, style.SP_XS, style.SP_XS)
        style.name(self.count_label, tr("Nombre de motifs"))
        self.index_spin = SpinButton()                  # spinner pendant l'indexation (tourne si les animations sont permises)
        self.index_spin.setFixedSize(18, 18)
        self.index_spin.setIconSize(QSize(14, 14))
        self.index_spin.setEnabled(False)               # simple témoin : ni clic ni focus
        self.index_spin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        style.name(self.index_spin, tr("État de l'analyse"))
        self.idle_state = QWidget()                     # coche + « Bibliothèque à jour » quand rien ne tourne
        il = QHBoxLayout(self.idle_state)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(style.SP_S)
        self.idle_icon = QLabel()
        self.idle_text = QLabel(tr("Bibliothèque à jour"))
        il.addWidget(self.idle_icon)
        il.addWidget(self.idle_text)
        self.index_label = QLabel()
        style.name(self.index_label, tr("État de l'analyse"))
        self.index_label.setMargin(4)
        self.index_bar = QProgressBar()
        self.index_bar.setMaximumWidth(220)
        style.name(self.index_bar, tr("Progression de l'analyse en arrière-plan"))
        self.index_cancel = QPushButton(tr("Annuler"))
        self.index_cancel.setProperty("role", "link")
        self.index_cancel.setFlat(True)
        style.name(self.index_cancel, tr("Annuler l'analyse"))
        self.index_cancel.clicked.connect(self._cancel_background)
        self.key_status = QLabel()
        style.name(self.key_status, tr("État de la clé"))
        self.key_status.setContentsMargins(style.SP_M, 0, style.SP_L, 0)
        for w in (self.count_label, self.index_label, self.key_status):
            w.setFont(style.tabular(w.font()))          # chiffres tabulaires : le texte ne « danse » pas
        sb.setFixedHeight(28)
        row = QWidget()                                       # toutes les infos de la barre, centrées
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(style.SP_L)
        rl.addStretch(1)
        for w in (self.count_label, self.idle_state, self.index_spin, self.index_label, self.index_bar,
                  self.index_cancel, self.key_status):
            rl.addWidget(w)
        rl.addStretch(1)
        sb.addWidget(row, 1)
        self._set_index_visible(False)

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu(tr("Fichier"))
        for a in (self.act_add, self.act_remove, self.act_reindex, self.act_reindex_all):
            m.addAction(a)
        m.addAction(self.act_import_ext)
        m.addAction(self.act_import_art)
        m.addSeparator()
        for a in (self.act_usb, self.act_pdf, self.act_print):
            m.addAction(a)
        m.addSeparator()
        m.addAction(self.act_settings)
        m.addAction(self.act_quit)
        mo = self.menu_motif = mb.addMenu(tr("Motif"))
        for a in (self.act_preview, self.act_reveal, self.act_send, self.act_queue, self.act_embroidered):
            mo.addAction(a)
        mo.addSeparator()
        mo.addAction(self.act_similar)
        self._collections_anchor = mo.addSeparator()        # « Ajouter à une collection » est inséré avant (dynamique)
        for a in (self.act_shopping, self.act_workshop):
            mo.addAction(a)
        mo.addSeparator()
        for a in (self.act_fav, self.act_validate, self.act_skip, self.act_key_files, self.act_fake):
            mo.addAction(a)
        mo.addSeparator()
        mo.addAction(self.act_duplicates)
        self._collections_tmp: tuple[QMenu, list] | None = None
        mo.aboutToShow.connect(self._fill_collections_menu)
        e = mb.addMenu(tr("Édition"))
        self.act_undo, self.act_redo = QAction(self), QAction(self)       # masquées sur l'Atelier (pile et ⌘Z propres)
        for a, key, slot in ((self.act_undo, QKeySequence.StandardKey.Undo, self._ctx.undo.undo),
                             (self.act_redo, QKeySequence.StandardKey.Redo, self._ctx.undo.redo)):
            a.setShortcut(key)
            a.triggered.connect(slot)
            e.addAction(a)
        self._ctx.undo.canUndoChanged.connect(self._sync_undo_actions)
        self._ctx.undo.canRedoChanged.connect(self._sync_undo_actions)
        self._ctx.undo.undoTextChanged.connect(self._sync_undo_actions)
        self._ctx.undo.redoTextChanged.connect(self._sync_undo_actions)
        self._sync_undo_actions()
        e.addSeparator()
        e.addAction(self.act_copy)
        e.addSeparator()
        for a in (self.act_find, self.act_clear, self.act_select_all):
            e.addAction(a)
        v = mb.addMenu(tr("Présentation"))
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
        w = mb.addMenu(tr("Fenêtre"))
        w.addAction(self.act_minimize)
        w.addAction(self._act(tr("Réduire/agrandir"), lambda: self.showNormal() if self.isMaximized() else self.showMaximized()))
        h = mb.addMenu(tr("Aide"))
        h.addAction(self.act_wizard)
        h.addAction(self.act_startup)
        h.addAction(self.act_shortcuts_help)
        self.act_check_updates = self._act(tr("Vérifier les mises à jour…"), self._check_updates_manually)     # possédée par la fenêtre : réutilisée par le menu Atelier
        h.addAction(self.act_check_updates)
        self.act_check_updates.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        self._catalog_menus = mb.findChildren(QMenu, options=Qt.FindChildOption.FindDirectChildrenOnly)
        self._atelier_menus = atelier_menus.build(mb, self.atelier.cmd, self)       # jeu de menus propre à l'Atelier
        atelier_menus.build(self.atelier.actions.menubar, self.atelier.cmd, self, head=False)    # mêmes actions, barre intégrée à la page

        def walk(menu: QMenu):
            for a in menu.actions():
                yield a
                if a.menu() is not None:
                    yield from walk(a.menu())
        self._atelier_actions = {a for m in self._atelier_menus for a in walk(m)}     # actions du catalogue réutilisées par l'Atelier
        self.center.currentChanged.connect(self._sync_atelier_menus)
        self._sync_atelier_menus()

    def _sync_undo_actions(self, *_a) -> None:
        """« Annuler « Retirer 3 motifs » » : libellé de la commande en tête de pile."""
        u = self._ctx.undo
        self.act_undo.setEnabled(u.canUndo())
        self.act_redo.setEnabled(u.canRedo())
        self.act_undo.setText(tr("Annuler « {what} »", what=u.undoText()) if u.canUndo() else tr("Annuler la dernière action"))
        self.act_redo.setText(tr("Rétablir « {what} »", what=u.redoText()) if u.canRedo() else tr("Rétablir l'action annulée"))

    def _sync_atelier_menus(self, *_a) -> None:
        """Bascule entre les menus du catalogue et ceux de l'Atelier ; les actions du catalogue non réutilisées sont masquées
        (sinon leurs raccourcis, ex. Ctrl+O ou Ctrl+F, resteraient actifs)."""
        on = self.center.currentIndex() == PAGE_ATELIER
        for m in self._catalog_menus:
            m.menuAction().setVisible(not on)
            for a in m.actions():
                if a not in self._atelier_actions:
                    a.setVisible(not on)
        for m in self._atelier_menus:
            m.menuAction().setVisible(on)

    # --- thème ----------------------------------------------------------------------------------------
    def _retheme(self, *_a) -> None:
        t = self.theme.tokens
        for a in (self.act_add, self.act_remove, self.act_reindex, self.act_zoom_out, self.act_zoom_in, self.act_usb, self.act_open_atelier,
                  self.act_pdf, self.act_print, self.act_settings):
            a.setIcon(icons.icon(a.property("iconname"), t, 18))
        for a, name in ((self.act_preview, "eye"), (self.act_reveal, "reveal"), (self.act_queue, "list"),      # menu clic droit
                        (self.act_embroidered, "check"), (self.act_fav, "heart"), (self.act_similar, "grid"),
                        (self.act_shopping, "spool"), (self.act_workshop, "pdf"), (self.act_delete, "minus"),
                        (self.act_select_all, "tool-select")):
            a.setIcon(icons.icon(name, t, 18))
        self.act_trash.setIcon(self._menu_icon("trash", danger=True))
        self._sync_panel_buttons()
        self._sort_icons()
        self._group_icons()
        self.sort_box.fit()
        self.machine_overlay.set_tokens(t)
        self.library_switcher.set_tokens(t)
        self.spool_manager.set_tokens(t)
        self.atelier.set_tokens(t)
        self.nuancier.set_tokens(t)
        self.empty_state.set_tokens(t)
        self.drop_overlay.set_tokens(t)
        for w in (self.left_panel, self.machine_card, self.library, self.sidebar, self.tags_panel, self.collections_panel,
                  self.search_history, self.filter_bar, self.convert_banner, self.search_banner, self.right):
            w.set_tokens(t)
        self.index_spin.set_pixmap(icons.pixmap("refresh", t.text2, 14))
        self._explore_icons(t)
        self.idle_icon.setPixmap(icons.pixmap("check", t.success, 14))
        self._rebuild_tree()
        self.grid.delegate.set_tokens(t)
        self.key_view.delegate.set_tokens(t)
        self.grid.viewport().update()
        self._sync_theme_controls()

    def _rebuild_tree(self) -> None:
        self.sidebar.rebuild(self._refresh_library)      # le total de « Tous les motifs » n'est connu qu'après le calcul
        self._refresh_library()                          # en attendant : structure de la bibliothèque, total précédent

    def _refresh_library(self) -> None:
        self.library.rebuild(self.sidebar.total)
        self.library_switcher.set_count(self.sidebar.total)     # même nombre que « Tous les motifs »

    def _spools_changed(self) -> None:
        """Collection modifiée : compteur « Bobines » de la barre latérale et libellé d'état."""
        self._refresh_library()
        self._update_counts()

    def show_spools(self) -> None:
        """Affiche le gestionnaire de bobines (entrée « Bobines » de la bibliothèque)."""
        self.state.set_multi_dirs(())
        self.state.set_scope(SCOPE_SPOOLS)
        self.spool_manager.refresh()
        self.raise_()
        self.activateWindow()

    def _sync_spools_count(self) -> None:
        """Compteur de « Bobines » (barre latérale) relu dans la collection : rattrape toute modification sans signal."""
        it = getattr(self.library, "spools_item", None)
        if it is not None:
            it.setText(1, str(len(self.spool_manager.store)))

    def open_nuancier(self) -> None:
        """Ouvre le tiroir « Nuancier » : toujours depuis la page « Bobines » (bascule de scope si besoin)."""
        if self.center.currentIndex() != PAGE_SPOOLS:
            self.show_spools()
        self.nuancier.set_open(True)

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
        self._sync_right_tabs()
        self.right.show_tab(str(raw.get("tab", "properties")) if self.right.is_tab_visible(str(raw.get("tab"))) else "properties")
        self._sync_panel_buttons()

    def _sync_panel_buttons(self) -> None:
        """Icône et infobulle des boutons de repli selon l'état réel des panneaux."""
        t = self.theme.tokens
        for act, panel, side, keys in ((self.act_left, self.left_panel, "left", "⌃⌘S"),
                                       (self.act_right, self.right, "right", "⌥⌘I")):
            on = not panel.isHidden()
            act.setIcon(icons.icon(f"sidebar-{side}-{'open' if on else 'closed'}", t, 16))
            act.setToolTip({("left", True): tr("Replier le panneau gauche ({keys})", keys=keys),
                            ("left", False): tr("Ouvrir le panneau gauche ({keys})", keys=keys),
                            ("right", True): tr("Replier le panneau droit ({keys})", keys=keys),
                            ("right", False): tr("Ouvrir le panneau droit ({keys})", keys=keys)}[(side, on)])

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
        if self.right.overlay_on or not self.right.is_tab_visible(tab_id):      # classement : pas d'onglets            # onglet masqué (Activité en « Couleurs ») : ignoré
            return
        if self.right.isHidden():
            self.set_right_shown(True)
        self.right.show_tab(tab_id)

    # --- données ---------------------------------------------------------------------------------------
    def reload(self) -> None:
        """Reconstruit l'arbre et relance la requête depuis la base."""
        self.explore_actions.invalidate_added()          # suppression, dossier retiré : la pastille « Ajouté » suit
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

    def _sync_spool_sheet(self) -> None:
        """Propriétés : fiche de la bobine sélectionnée en « Bobines » (ou état vide) ; partout ailleurs, les
        Propriétés du motif sélectionné (ou l'invite « Sélectionnez un motif… »), jamais une fiche bobine."""
        s, p = self.state, self.properties
        if s.scope == SCOPE_SPOOLS:
            ids = self.spool_manager.selected_ids()
            p.show_spool(ids[0] if len(ids) == 1 else None)
        elif p.stack.currentIndex() == PAGE_SPOOL:
            p.show_selection(s.selection)

    def _sync_right_tabs(self) -> None:
        """Visibilité des onglets : « Couleurs » et page Relais sans envoi (Activité) ni motifs (Favoris) ;
        « Clé USB » seulement si la clé est détectée (toujours sur la page Relais)."""
        sc = self.state.scope
        bare = sc in (SCOPE_SPOOLS, SCOPE_KEYFILES)
        vis = {"activity": not bare, "favorites": not bare,
               "key": sc == SCOPE_KEYFILES or self._ctx.dongle.state.kind in ("online", "busy")}
        for tid, on in vis.items():
            self.right.set_tab_visible(tid, on)
        self.right.set_alt_active(sc == SCOPE_ATELIER)
        self._sync_right_width()
        for act, tab in zip(self.tab_actions, self.right.tabs):
            act.setEnabled(vis.get(tab.id, True) and sc != SCOPE_ATELIER)

    def _sync_right_width(self) -> None:
        """Panneau droit réduit à la colonne d'icônes de l'Atelier (mode « » ») ou à sa largeur normale."""
        on = self.right.alt_on and self.atelier.panels.strip_on
        w = self.atelier.panels.rail.width() if on else RIGHT_W[1]
        self.right.setMinimumWidth(w if on else RIGHT_W[0])
        self.right.setMaximumWidth(w if on else RIGHT_W[2])
        if on != self._right_narrow:                          # largeur recalée seulement au changement de mode (le réglage manuel est gardé)
            self._right_narrow = on
            sz = self.split.sizes()
            sz[1], sz[2] = sz[1] + sz[2] - w, w
            self.split.setSizes(sz)

    def _key_pattern_selected(self, pattern_id: int) -> None:
        self.state.set_selection([pattern_id])
        self.show_tab("properties")

    def _scope_changed(self) -> None:
        s = self.state
        in_relay = s.scope == SCOPE_KEYFILES
        self._sync_right_tabs()
        if in_relay and not self._in_relay:
            self.show_tab("key")                             # arrivée sur la page Relais
        self._in_relay = in_relay
        if s.scope == SCOPE_FOLDER and s.selected_dir is not None:
            self._scope = cq.Scope("folder", s.selected_dir.source_id)
        else:
            self._scope = cq.Scope(s.scope if s.scope != SCOPE_FOLDER else "all")
        self._update_banner()
        self._refresh_page()
        self._update_folder_actions()
        self._sync_spool_sheet()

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
        n_fix = len(self.state.motifs.unit_ids(Filtres(fix_only=True, inclure_illisibles=False))) \
            if self.state.scope == SCOPE_FIX else 0
        self.fix_banner.set_count(n_fix)
        self.fix_banner.setVisible(n_fix > 0)

    # --- corrections (motifs hors cadre) ---------------------------------------------------------------------
    def _sync_hoops(self) -> None:
        """Cadres actifs = « Mes cerceaux » (core.hoops : possédés, personnalisés, gabarits hérités)."""
        hoops.apply(self._ctx.settings)

    def _fixable(self, motif_id: int) -> bool:
        from core import corrections
        m = self.state.motifs.get(self._send_target(motif_id))
        if m is None:
            return False
        if corrections.get(self._ctx.db.connection(), m.id) is not None:
            return True
        return m.width_mm is not None and m.height_mm is not None and \
            machine._fit(m.width_mm, m.height_mm, machine.active())[0] is None

    def _can_fix(self, motifs: list) -> bool:
        return len(motifs) == 1 and self._fixable(motifs[0].id)

    def _fix_selected(self) -> None:
        sel = self.state.selection
        if sel:
            self.open_correction(sel[0])

    def _open_or_fix(self, motif_id: int) -> None:
        if self.state.scope == SCOPE_FIX and self._fixable(motif_id):
            self.open_correction(motif_id)
        else:
            self.open_preview(motif_id)

    def open_correction(self, motif_id: int):
        """Dialogue « Corriger… » du motif (ou de la taille choisie) ; None s'il n'est pas hors cadre."""
        from ui.widgets.correction_dialog import CorrectionDialog
        if not self._fixable(motif_id):
            return None
        m = self.state.motifs.get(self._send_target(motif_id))
        dlg = CorrectionDialog(self._ctx, m, self)
        dlg.applied.connect(self._correction_applied)
        self.correction_dialog = dlg
        dlg.show()
        return dlg

    def _correction_applied(self, message: str) -> None:
        self.reload()
        self._update_banner()
        self.toast.say(message)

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
            if not self._ctx.indexing.start():
                self._send_after_convert = None
        else:
            self._send_after_convert = None      # rien converti : pas d'envoi

    def _convert_failed(self, text: str) -> None:
        self.convert_banner.set_running(False)
        self._update_banner()
        for a in (self.act_reindex, self.act_reindex_all):
            a.setEnabled(not self._ctx.indexing.running)
        self.toast.say(text)
        self._send_after_convert = None
        if self._index_pending:                  # indexation différée : lancée malgré l'échec de la conversion
            self._index_pending = False
            self._ctx.indexing.start()

    def _on_results(self, res) -> None:
        self._update_banner()
        self._update_counts()
        self._update_empty()
        self._refresh_page()
        self._classify_after_results()
        self._select_first_once()

    def _select_first_once(self) -> None:
        s = self.state
        if not self._first_select or s.debounce.isActive() or s.query_pending:
            return
        if s.scope != SCOPE_ALL or s.has_filters or s.selection or self.classify_mode is not None:
            self._first_select = False
        elif self.grid.motifs.rows:               # grille vide : le drapeau reste armé, le scan la remplira
            self._first_select = False
            self._classify_select(0)

    def _selection_changed(self, ids: list[int]) -> None:
        self._first_select = False
        self._sync_spool_sheet()
        self._update_counts()
        self._update_send_actions()
        self.act_usb.setToolTip(tr("Copier la sélection sur une clé USB") if ids else
                                tr("Copier le résultat filtré sur une clé USB"))

    def _selected_units(self) -> tuple[list[int], list[int]]:
        """Unités de la sélection et leurs id de motifs (relus avant la suppression : SQLite réutilise ces id)."""
        units = list(dict.fromkeys(self.state.motifs.unit_of(m.id) for m in self._selected_motifs()))
        return units, self.state.motifs.pattern_ids(units)

    def _after_removal(self, gone: list[int]) -> None:
        loader = getattr(self._ctx, "thumb_loader", None)
        if loader is not None:
            loader.drop(gone)
        self.state.set_selection([])
        self.reload()

    def delete_selection(self) -> bool:
        """« Retirer du catalogue » : sans alerte, annulable (Annuler/Rétablir ou bouton du message)."""
        units, gone = self._selected_units()
        return bool(delete_motifs.remove_selection(self.state.motifs, self._ctx.undo, units,
                                                   lambda: self._after_removal(gone), self.toast.say))

    def trash_selection(self) -> bool:
        """« Mettre à la corbeille… » : confirmation, jamais annulable."""
        units, gone = self._selected_units()
        if not delete_motifs.trash_selection(self, self.state.motifs, units, self.toast.say):
            return False
        self._after_removal(gone)
        return True

    def _selected_motifs(self) -> list:
        """Motifs sélectionnés : lus dans la grille si possible (aucune requête par motif)."""
        rows = {m.id: m for m in self.grid.motifs.rows}
        out = [rows.get(i) or self.state.motifs.get(i) for i in self.state.selection]
        return [m for m in out if m is not None]

    def send_block(self, motifs: list) -> str | None:
        """Pourquoi l'envoi est indisponible pour ces motifs ; None s'il est possible."""
        if not motifs:
            return tr("aucun motif sélectionné")
        if self._ctx.sending and not self._ctx.link.fake:
            return tr("envoi en cours")
        if self._ctx.sending:
            return None                      # simulation : l'envoi s'ajoute à la file
        return lk.send_block_reason(self._ctx.link.state)

    @staticmethod
    def needs_convert(motifs: list) -> bool:
        """Un motif au moins n'a pas d'EXP : l'envoi passe d'abord par une conversion."""
        return any(not m.unit_has_exp for m in motifs)

    def _update_send_actions(self, *_a) -> None:
        if self.state.scope == SCOPE_ATELIER:                # ⌘↩ envoie la page de l'Atelier
            self.act_send.setEnabled(self.atelier.can_send())
            return
        motifs = self._selected_motifs()
        reason = self.send_block(motifs)
        self.act_send.setEnabled(reason is None)
        self.act_reveal.setEnabled(len(motifs) == 1)
        self.act_fav.setEnabled(bool(motifs))
        self.act_delete.setEnabled(bool(motifs))
        self.act_trash.setEnabled(bool(motifs))
        self.act_fav.setText(tr("Retirer des favoris") if motifs and all(m.favorite for m in motifs)
                             else tr("Ajouter aux favoris"))
        convert = self.needs_convert(motifs)
        self.act_send.setText(convert_send() if convert else send_label())
        self.act_queue.setEnabled(bool(motifs))
        self._queue_remove = bool(motifs and all(workflow_actions.in_queue(self._ctx, m.id) for m in motifs))
        self.act_queue.setText(queue_remove() if self._queue_remove else queue_add())
        for a in (self.act_embroidered, self.act_shopping, self.act_workshop):
            a.setEnabled(bool(motifs))
        self.act_similar.setEnabled(len(motifs) == 1)
        self.properties.set_send_state(reason, convert)
        self.act_key_files.setEnabled(self._ctx.dongle.url is not None and not self._ctx.sending)
        if self.preview_dialog is not None:
            card = self._preview_card(self.preview_dialog.motif)
            self.preview_dialog.set_send_state(self.send_block([card]), self.needs_convert([card]))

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
        card = self.chosen_size(motifs[0].id) or motifs[0].id
        vid = self.chosen_variant(motifs[0].id)
        if vid is None:                  # sans choix explicite : la variante au format par défaut de la machine
            mf = machine_format(self._ctx.settings)
            vid = next((v.id for v in self.state.motifs.variants(card) if v.format == mf), None)
        return self.reveal_motif(vid or card)

    def copy_selection_files(self) -> None:
        """⌘C : copie les fichiers des motifs sélectionnés dans le presse-papiers (même résolution que « Partager »)."""
        motifs = self._selected_motifs()
        if motifs:
            share.ShareController(self._ctx, [m.id for m in motifs], self.toast.say, self).copy_files()

    def reveal_motif(self, motif_id: int) -> bool:
        m = self.state.motifs.get(motif_id)
        path = next((p.abs_path for p in m.paths if not p.missing), "") if m is not None else ""
        if reveal(path):
            return True
        self.toast.say(tr("Fichier introuvable sur le disque"))
        return False

    def _favorite_refreshed(self) -> None:
        self.state.data_changed.emit()
        self.state.reload(keep=True)

    def toggle_favorite(self, ids: list[int] | None = None) -> None:
        """Bascule le favori de la sélection, ou des unités `ids` (cœur d'une vignette : sélection inchangée)."""
        if ids is None:
            motifs = self._selected_motifs()
        else:
            rows = {m.id: m for m in self.grid.motifs.rows}
            motifs = [m for m in (rows.get(i) or self.state.motifs.get(i) for i in ids) if m is not None]
        if motifs:
            on = not all(m.favorite for m in motifs)
            self._ctx.undo.push(FavoriteCmd(self.state.motifs, [m.id for m in motifs], on, self._favorite_refreshed))
            self.toast.say(tr("Ajouté aux favoris") if on else tr("Retiré des favoris"))

    def _favorite_chosen(self, motif_id: int) -> None:
        self.state.set_selection([motif_id])
        row = self.grid.motifs.row_of(motif_id)
        if row >= 0:
            self.grid.scrollTo(self.grid.motifs.index(row))

    def send_selection(self) -> None:
        """Envoi direct en simulation sans point à trancher, sinon dialogue (toujours pour une vraie clé)."""
        if self.state.scope == SCOPE_ATELIER:
            self.atelier.send_to_machine()
            return
        motifs = self._selected_motifs()
        reason = self.send_block(motifs)
        if reason is not None:
            self.toast.say(tr("Envoi indisponible : {reason}", reason=reason))
            return
        if self._convert_before_send(motifs):
            return
        if self._ctx.link.fake and self._quick_send(motifs):
            return
        self.open_send()

    def _convert_before_send(self, motifs: list) -> bool:
        """Motifs sans EXP : lance la conversion sans confirmation (annoncée par un toast) ; l'envoi reprend à la fin de l'indexation qui la suit
        (`_resume_send`). True si l'envoi est suspendu ou abandonné, False si tout a déjà un EXP."""
        todo = [m.id for m in motifs if not m.unit_has_exp]
        if not todo:
            return False
        self._send_after_convert = [m.id for m in motifs]
        reason = self.convert.start(todo)
        if reason:                               # indexation ou conversion en cours, rien à convertir…
            self._send_after_convert = None
            self.toast.say(reason)
        else:
            self.toast.say(tr("Conversion au format de la machine… Les coupes de fil deviendront des sauts."))
        return True

    def _resume_send(self) -> None:
        """Fin de l'indexation qui suit la conversion : resélectionne les motifs et ouvre la fenêtre d'envoi."""
        if not self._send_after_convert:
            return
        if self.state.query_pending:             # la grille se recharge : son `reset` effacerait la sélection
            self.state.reset.connect(lambda _r: QTimer.singleShot(0, self._resume_send),
                                     Qt.ConnectionType.SingleShotConnection)
            return
        ids, self._send_after_convert = self._send_after_convert, None
        self.state.set_selection([self.state.motifs.unit_of(i) for i in ids])   # le regroupement a pu changer les unités
        motifs = self._selected_motifs()
        if self.needs_convert(motifs):
            self.toast.say(tr("Envoi annulé : la conversion n'a pas produit de fichier EXP pour tous les motifs"))
        elif (reason := self.send_block(motifs)) is not None:
            self.toast.say(tr("Envoi indisponible : {reason}", reason=reason))
        else:
            self.open_send()

    def _quick_send(self, motifs: list) -> bool:
        sources = [transfer.source_from_motif(m) for m in
                   (self.state.motifs.get(self._send_target(m.id)) for m in motifs) if m]
        sources = [x for x in sources if x is not None]
        transfer.attach_fixes(self._ctx.db.connection(), sources)
        transfer.attach_threads(self._ctx.db, sources)
        if not sources or len(sources) != len(motifs):
            return False
        profile = hoops.profile(self._ctx.settings)
        plan = transfer.build_plan(sources, [], bool(self._ctx.settings.get(KEY_LONG, False)), profile)
        if any(not it.sendable or it.needs_choice or it.needs_confirmation for it in plan):
            return False                     # avertissement ou choix : le dialogue les montre
        # Étape « Définition des couleurs » : proposée (réglage global, activé par défaut) ou couleurs / rotation
        # déjà mémorisées pour un motif -> le dialogue d'envoi les montre ; l'envoi direct reste identique à l'original.
        if self._ctx.settings.get(KEY_COLORS_STEP, True) or self._has_saved_customization(sources):
            return False
        title = motifs[0].title if len(motifs) == 1 else plural(len(motifs))
        self._ctx.queue.enqueue(title, plan, {id(it): transfer.RENAME for it in plan},
                                bool(self._ctx.settings.get(KEY_LONG, False)))
        self.toast.say(tr("« {title} » ajouté à la file d'envoi", title=title))
        self.show_tab("activity")
        return True

    def _has_saved_customization(self, sources: list) -> bool:
        from core.repos.spool_map import SpoolMapRepo
        repo = SpoolMapRepo(self._ctx.db)
        try:
            for s in sources:
                if s.pattern_id is None:
                    continue
                ori = repo.get_orientation(s.pattern_id)
                if (ori is not None and ori.quarter_turns % 4) or repo.get_assignments(s.pattern_id):
                    return True
        except Exception:                                # noqa: BLE001 - dans le doute : le dialogue décide
            return True
        return False

    def _job_finished(self, job: sq.Job) -> None:
        text = {sq.DONE: tr("« {title} » envoyé", title=job.title),
                sq.FAILED: tr("Échec de l'envoi : {detail}", detail=job.detail),
                sq.CANCELLED: tr("« {title} » : envoi annulé", title=job.title)}.get(job.status, job.detail)
        n = len(job.warnings or [])
        if n and job.status == sq.DONE:
            text += " · " + trn(n, "{n} avertissement", "{n} avertissements")
        self.toast.say(text + (" " + tr("(simulation)") if job.simulated else ""))
        self.activity.refresh_history()
        self._update_send_actions()

    def open_send(self, ids: list[int] | None = None) -> SendDialog | None:
        """Dialogue d'envoi pour la sélection (multi-sélection possible) ou, si `ids` est donné, pour ces motifs
        dans cet ordre (file « À broder »)."""
        if self._ctx.sending or self._front_dialog("send") is self._BLOCKED:
            return None
        from core.repos import MotifRepo
        repo = MotifRepo(self._ctx.db)
        sources, missing = [], []
        explicit = ids is not None
        ids = list(ids) if explicit else list(self.state.selection)
        for i in ids:
            m = repo.get(i if explicit or len(ids) != 1 else self._send_target(i))
            if m is None:
                continue
            src = transfer.source_from_motif(m)
            (sources.append(src) if src else missing.append(m.title))
        if not sources:
            dialogs.notify(self, tr("Envoi impossible"), tr("Aucun fichier disponible pour la sélection."))
            return None
        transfer.attach_fixes(self._ctx.db.connection(), sources)
        transfer.attach_threads(self._ctx.db, sources)
        dlg = SendDialog(self._ctx, sources, missing, self)
        dlg.manage_spools_requested.connect(lambda: dialogs.replace_modal(dlg, self.show_spools))
        dlg.files_requested.connect(lambda names: dialogs.replace_modal(dlg, lambda: self.open_key_files(names)))
        dlg.configure_requested.connect(lambda: dialogs.replace_modal(dlg, lambda: self.open_settings("key")))
        dlg.finished.connect(lambda _r: (setattr(self, "send_dialog", None), self.activity.refresh_history(),
                                         self._update_send_actions()))
        self.send_dialog = dlg
        dlg.show()
        return dlg

    def _thread_deducted(self, text: str) -> None:
        """Fil déduit (marquage « brodé » ou annulation) : toast, puis stocks et compteurs de bobines relus."""
        self.toast.say(text)
        self.spool_manager.refresh()
        self._sync_spools_count()
        self._sync_spool_sheet()

    def _send_queue(self, ids: list[int]) -> None:
        """« Tout envoyer… » du panneau Activité : dialogue d'envoi sur la file « À broder », dans son ordre."""
        if ids:
            self.show_tab("activity")
            self.open_send(ids)

    # --- flux broderie, sorties et catalogue (actions de la sélection) -----------------------------------------
    def _selected_ids(self) -> list[int]:
        return [m.id for m in self._selected_motifs()]

    def toggle_queue(self) -> None:
        ids = self._selected_ids()
        if not ids:
            return
        if self._queue_remove:
            n = workflow_actions.remove_from_queue(self._ctx, ids)
            self.toast.say(tr("{motifs} de la file À broder",
                              motifs=trn(n, "{n} motif retiré", "{n} motifs retirés")))
        else:
            n = workflow_actions.add_to_queue(self._ctx, ids)
            self.toast.say(tr("{motifs} à la file À broder", motifs=trn(n, "{n} motif ajouté", "{n} motifs ajoutés"))
                           if n else tr("Déjà dans la file À broder"))
        self._update_send_actions()

    def mark_embroidered(self) -> None:
        workflow_actions.open_mark_embroidered(self, self._ctx, self._selected_ids())

    def show_similar(self) -> None:
        motifs = self._selected_motifs()
        if len(motifs) == 1:
            catalogue_actions.show_similar(self._ctx, self.state, motifs[0].id, motifs[0].title, say=self.toast.say)

    def open_shopping(self) -> None:
        ids = self._selected_ids()
        if ids:
            out_actions.open_shopping_list(self, self._ctx, ids)

    def save_workshop(self) -> None:
        motifs = self._selected_motifs()
        if motifs:
            out_actions.save_workshop_sheet(self._ctx, self, motifs, on_done=self._workshop_done)

    def _workshop_done(self, ok: bool, msg: str) -> None:
        if msg:
            self.toast.say(msg)
        if ok:
            self.properties.refresh_pdfs()          # la fiche apparaît dans « Afficher document PDF »

    def open_duplicates(self):
        dlg = catalogue_actions.open_duplicates(self, self._ctx, self.state)
        dlg.changed.connect(self._rebuild_tree)               # compteurs de la bibliothèque et des dossiers
        return dlg

    def _fill_collections_menu(self) -> None:
        """Menu « Motif » : « Ajouter à une collection » reflète la sélection et les collections à l'ouverture."""
        mo = self.menu_motif
        if self._collections_tmp is not None:
            for a in self._collections_tmp[1]:
                mo.removeAction(a)
        tmp = QMenu(self)
        catalogue_actions.collections_menu(tmp, self._ctx, self.state, self._selected_ids(), say=self.toast.say)
        acts = tmp.actions()
        for a in acts:
            mo.insertAction(self._collections_anchor, a)
        self._collections_tmp = (tmp, acts)

    # --- dépôt de motifs sur le bloc Machine -----------------------------------------------------------------
    def _motifs_of(self, ids: list[int]) -> list:
        rows = {m.id: m for m in self.grid.motifs.rows}
        return [m for m in (rows.get(i) or self.state.motifs.get(i) for i in ids) if m is not None]

    def _machine_drop_reason(self, ids: list[int]) -> str | None:
        """Pourquoi ces motifs ne peuvent pas être envoyés ; None si le dépôt est acceptable."""
        return self.send_block(self._motifs_of(ids))

    def _drag_started(self) -> None:
        """Glissement de motifs : seules les cibles possibles restent actives (Machine, Relais, Collections)."""
        lp, secs = self.left_panel, self.left_panel.sections
        sec = secs["machine"]
        self._drag_ui = {"open": sec.is_open, "revealed": not lp.is_shown("machine")}
        if self._drag_ui["revealed"]:
            lp.reveal("machine")
            self.machine_overlay.sync(self._pinned)
        sec.set_open(True)
        secs["tags"].setEnabled(False)
        fx = QGraphicsOpacityEffect(secs["tags"])          # incompatible avec le dépôt : nettement atténué
        fx.setOpacity(DIM_OPACITY)
        secs["tags"].setGraphicsEffect(fx)
        self.library.set_drag_mode(True)

    def _drag_ended(self) -> None:
        st, self._drag_ui = self._drag_ui, None
        if st is None:
            return
        secs = self.left_panel.sections
        secs["tags"].setEnabled(True)
        secs["tags"].setGraphicsEffect(None)
        self.library.set_drag_mode(False)
        if st.get("dropped"):
            return                                   # dépôt sur la machine : `focus_machine` a déjà tout réglé
        if st["revealed"]:
            self.left_panel.conceal("machine")
        secs["machine"].set_open(st["open"])

    def _key_dropped(self, ids: list[int]) -> None:
        """Motifs déposés sur « Relais Wi-Fi USB » : page Relais puis flux d'envoi, hors de la boucle de glissement."""
        reason = self._machine_drop_reason(ids)
        if reason is not None:
            self.toast.say(tr("Envoi indisponible : {reason}", reason=reason))
            return
        QTimer.singleShot(0, lambda: (self.open_key_files(), self.state.set_selection(ids), self.send_selection()))

    def _atelier_dropped(self, ids: list[int]) -> None:
        """Motifs déposés sur « Atelier (Beta) » : un onglet par fichier lisible, hors de la boucle de glissement."""
        paths = [p for p in (self._atelier_path([m]) for m in self._motifs_of(ids)) if p]
        if not paths:
            self.toast.say(tr("Aucun fichier lisible à ouvrir dans l'Atelier"))
            return
        QTimer.singleShot(0, lambda: self._open_paths_in_atelier(paths))

    def _open_nas_in_atelier(self, path: str, origin: dict) -> None:
        self.state.set_scope(SCOPE_ATELIER)
        self.atelier.open_path(path, origin)

    def _open_paths_in_atelier(self, paths: list[str]) -> None:
        self.state.set_scope(SCOPE_ATELIER)
        for p in paths:
            self.atelier.open_path(p)

    def _open_atelier_for(self, motif_id: int) -> None:
        """Bouton « Ouvrir dans l'Atelier » de l'aperçu : ouvre le motif puis ferme l'aperçu."""
        path = self._atelier_path(self._motifs_of([motif_id]))
        if path:
            self._open_paths_in_atelier([path])
            if self.preview_dialog is not None:
                self.preview_dialog.close()

    def _machine_dropped(self, ids: list[int]) -> None:
        """Dépôt accepté : met le bloc en avant, sélectionne les motifs puis ouvre le flux d'envoi validé."""
        reason = self._machine_drop_reason(ids)
        if reason is not None:
            self.toast.say(tr("Envoi indisponible : {reason}", reason=reason))
            return
        if self._drag_ui is not None:
            self._drag_ui["dropped"] = True
            if self._drag_ui["revealed"] and not self._machine_temp:
                self._machine_temp = True            # bloc masqué révélé par le glissement : recaché après le dialogue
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
        converting = self._convert_before_send(self._selected_motifs())
        dlg = None if converting else self.open_send()
        if dlg is None and not converting:
            self.toast.say(tr("Envoi indisponible : un envoi est déjà en cours"))
        if self._machine_temp:
            self._machine_temp = False
            if dlg is not None:
                dlg.finished.connect(lambda _r: self.left_panel.conceal("machine"))
            else:
                self.left_panel.conceal("machine")

    def open_key_setup(self) -> None:
        from ui.onboarding.key_setup_wizard import open_key_setup
        open_key_setup(self._ctx)

    def open_key_update(self) -> None:
        """« Mettre à jour » : par le Wi-Fi si la clé sait le faire, sinon une fois par USB (assistant)."""
        if self._ctx.key_update.can_ota:
            from ui.widgets.key_update_dialog import KeyUpdateDialog
            self._key_update_dlg = KeyUpdateDialog(self._ctx, self)
            self._key_update_dlg.open()
            self._key_update_dlg.start()
            return
        dialogs.notify(self, tr("Mettre à jour la clé"),
                       tr("Débranchez la clé, maintenez le bouton BOOT en la rebranchant, relâchez après 2 s ; l'app "
                          "installe alors le logiciel. Les mises à jour suivantes se feront par le Wi-Fi."))
        from ui.onboarding.key_setup_wizard import open_key_setup
        open_key_setup(self._ctx, install=True)

    def _sync_key_setup_btn(self, *_a) -> None:
        """Bouton du bloc Machine tant qu'aucune clé réelle n'est reliée (le menu du bloc le propose toujours)."""
        self.key_setup_btn.setVisible(not self._ctx.settings.get(KEY_URL))
        if hasattr(self, "left_panel"):
            self.left_panel.request_fit()

    def open_key_files(self, highlight: list[str] | None = None) -> KeyFilesView:
        """Page « Relais Wi-Fi USB » ; `highlight` : motifs qui viennent d'être envoyés (présence vérifiée)."""
        sd = self.send_dialog
        if sd is not None and sd.isVisible() and getattr(sd, "_sending", False):
            sd.raise_()                                     # envoi en cours : il reste devant
            return self.key_view
        self._key_highlight = list(highlight or [])
        if self.state.scope == SCOPE_KEYFILES:
            self._refresh_page()
        else:
            self.state.set_multi_dirs(())
            self.state.set_scope(SCOPE_KEYFILES)
        self.raise_()
        self.activateWindow()
        return self.key_view

    def _data_changed(self) -> None:
        self.grid.viewport().update()
        self._update_send_actions()

    def _scope_title(self) -> str:
        """Titre de la portée courante : tag, collection, dossier ou entrée de la bibliothèque (infos déjà connues)."""
        s = self.state
        if isinstance(s.tag_filter, int) and (tag := s.tags.get(s.tag_filter)) is not None:
            return display_name(tag.name)
        if s.tag_filter == TAG_IMPORTED:
            return tr("Modèles importés")
        if s.scope == SCOPE_COLLECTION:
            return s.collection_title() or tr("Tous les motifs")
        if s.scope == SCOPE_SIMILAR:
            return s.similar_title or tr("Motifs comme celui-ci")
        if s.scope == SCOPE_FOLDER and s.selected_dir is not None:
            return s.selected_dir.name or tr("Tous les motifs")
        return {SCOPE_FAVORITES: tr("Favoris"), SCOPE_RECENT: tr("Récents"), SCOPE_ALERTS: tr("Alertes"),
                SCOPE_CONVERT: tr("À convertir"), SCOPE_FIX: tr("Corrections"),
                SCOPE_ATELIER: tr("Atelier")}.get(s.scope, tr("Tous les motifs"))

    @staticmethod
    def _sort_entries() -> tuple:
        return ((tr("Date d'ajout (plus récents d'abord)"), "ajout:desc"),
                (tr("Date d'ajout (plus anciens d'abord)"), "ajout"),
                (tr("Nom A → Z"), "titre"), (tr("Nom Z → A"), "titre:desc"),
                (tr("Genre (tags)"), "genre"), (tr("Format"), "format"),
                (tr("Nombre de points"), "points:desc"), (tr("Largeur"), "largeur:desc"),
                (tr("Hauteur"), "hauteur:desc"), (tr("Surface"), "surface:desc"),
                (tr("Nombre de couleurs"), "couleurs:desc"), (tr("Durée (plus courts d'abord)"), "duree"))

    def _sync_sort_box(self) -> None:
        box = self.sort_box
        mode, desc = self.state.sort
        i = box.findData(mode + (":desc" if desc else ""))
        if i < 0:                                      # ex. « format » décroissant : sens non proposé, on garde le mode
            i = next((k for k in range(box.count()) if box.itemData(k).partition(":")[0] == mode), 0)
        box.blockSignals(True)
        box.setCurrentIndex(i)
        box.blockSignals(False)
        self._sort_icons()
        box.fit()
        tip = tr("Trier par {label} · {sens}", label=box.currentText().lower(), sens=tr("décroissant") if desc else tr("croissant"))
        box.setToolTip(tip)
        box.setAccessibleDescription(tip)

    def _group_icons(self) -> None:
        theme = getattr(self, "theme", None)
        if theme is not None:
            for i, name in enumerate(("grid", "rows")):
                self.explore_group_box.setItemIcon(i, icons.icon(name, theme.tokens, 16))
            self.explore_group_box.fit()

    def _sort_icons(self) -> None:
        """Flèche = sens du tri (bas : décroissant) ; le tri actif suit l'état, pas la clé de l'entrée."""
        theme = getattr(self, "theme", None)
        if theme is None:
            return
        box, (mode, desc) = self.sort_box, self.state.sort
        for i in range(box.count()):
            d = self.state._saved_sort(box.itemData(i))[1]
            if box.itemData(i).partition(":")[0] == mode and i == box.currentIndex():
                d = desc
            box.setItemIcon(i, icons.icon("arrow-down" if d else "arrow-up", theme.tokens, 16))

    def _sort_chosen(self, i: int) -> None:
        """Choisir le tri déjà actif en inverse le sens (croissant / décroissant)."""
        mode, desc = self.state._saved_sort(self.sort_box.itemData(i))
        self.state.set_sort(mode, (not desc) if (mode, desc) == self.state.sort else desc)

    def _sync_head(self) -> None:
        sp = self.sort_box.sizePolicy()
        sp.setRetainSizeWhenHidden(not self.state.explore)       # Explorer : le groupe d'outils va jusqu'à la marge droite
        self.sort_box.setSizePolicy(sp)
        self.sort_box.setVisible(not self.state.sort_locked and not self.state.explore)   # Récents / similaires : ordre imposé
        self.explore_fields_btn.setVisible(self.state.explore)
        self.card_fields_btn.setVisible(not self.state.explore)
        self.explore_group_box.setVisible(self.state.explore)
        for w_ in (self.price_seg, self.format_box, self.hoop_box):
            w_.setVisible(self.state.explore)
        if self.state.explore:
            self._sync_pick_boxes()
        if hasattr(self.favorites, "set_explore"):          # lot H : onglet Favoris selon le mode
            self.favorites.set_explore(self.state.explore)
        lib = getattr(self, "library_switcher", None)
        cur = lib.active_library() if lib is not None else None
        self.head_library.setText("" if self.state.explore else cur.name if cur is not None else "")
        n_exp = sum(1 for r in self.explore.results.values() if r.kind != "link") if self.state.explore and hasattr(self, "explore") else 0
        self.head_title.setText((tr("Explorer") + (f" ({n_exp})" if n_exp else "")) if self.state.explore else self._scope_title())

    def _update_counts(self) -> None:
        self._sync_head()
        if self.state.scope == SCOPE_ATELIER:
            self.count_label.setText("")                # la page Atelier a sa propre barre d'état
            return
        if self.state.scope == SCOPE_KEYFILES:
            self.count_label.setText("")
            return
        if self.state.scope == SCOPE_SPOOLS:
            n = len(self.spool_manager.store)
            self.count_label.setText(style.nbsp(trn(n, "{n} bobine", "{n} bobines")))
            return
        n, sel = self.state.total, len(self.state.selection)
        if self.state.explore:                       # résultats externes : sites explorés, pas le contenu de la bibliothèque
            e = self.explore
            text = tr("Recherche en cours…") if e.busy else trn(e.sites_explored, "{n} site exploré", "{n} sites explorés")
            self.count_label.setText(style.nbsp(text))
            return
        text = plural(n)
        if sel:
            text += ", " + trn(sel, "{n} sélectionné", "{n} sélectionnés")
        self.count_label.setText(style.nbsp(text))

    def _update_empty(self, *_a) -> None:
        s = self.state
        if s.query_pending:
            return
        if s.total > 0:
            self.grid_stack.setCurrentIndex(0)
            return
        self.message_btn.setText(tr("Effacer les filtres"))
        if s.explore:
            self.message_label.setText(tr("Recherche en cours…") if self.explore.busy else
                                      tr("Tapez une recherche puis appuyez sur Entrée pour explorer d'autres sites."))
            self.message_btn.setVisible(False)
        elif self._ctx.indexing.running:
            self.message_label.setText(tr("Analyse en cours… les motifs apparaîtront au fur et à mesure."))
            self.message_btn.setVisible(False)
        elif self.classify_mode is not None and not s.texte.strip() and not s.titre.strip() and not s.types:
            self.message_label.setText(tr("Tout est classé"))           # liste de classement vide : retour proposé
            self.message_btn.setText(tr("Retour à la bibliothèque"))
            self.message_btn.setVisible(True)
        elif s.has_filters:
            self.message_label.setText(tr("Aucun motif ne correspond à ces filtres."))
            self.message_btn.setVisible(True)
        else:
            self.message_label.setText(tr("Aucun motif dans cette sélection."))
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
        self._update_counts()
        if self.state.scope == SCOPE_ATELIER:               # éditeur : indépendant du catalogue
            self.center.setCurrentIndex(PAGE_ATELIER)
            return
        if self.state.scope == SCOPE_SPOOLS:               # collection globale : indépendante des dossiers
            self.spool_manager.refresh()
            self._sync_spools_count()
            self.center.setCurrentIndex(PAGE_SPOOLS)
            return
        if self.state.scope == SCOPE_KEYFILES:              # contenu de la clé : relu à chaque arrivée sur la page
            if self.center.currentIndex() != PAGE_KEY or self._key_highlight:
                self.key_view.highlight, self._key_highlight = self._key_highlight, []
                self.key_view.refresh()
            self.center.setCurrentIndex(PAGE_KEY)
            return
        if (not self._ctx.has_library or not self._has_folders) and not self.state.explore:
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
        """Rescan + réanalyse des motifs concernés ; Alt (ou « Tout rescanner ») : tout rescanner."""
        from PySide6.QtGui import QGuiApplication
        if self.convert.running:
            self.toast.say(tr("Une conversion est en cours : attendez sa fin avant de rescanner"))
            return False
        if QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier:
            force = True
        ok = self._ctx.indexing.start(force=force)
        if ok:                                  # puis une passe de reconnaissance des vignettes (une seule)
            self._ctx.autotag.start_full_pass(reason="refresh")
        return ok

    def request_index(self, announce: bool = True) -> bool:
        """Lance l'indexation ; pendant une conversion elle est DIFFÉRÉE (dossiers ajoutés, glisser-déposer,
        page vide) et démarre automatiquement à la fin de la conversion (`_convert_finished`)."""
        if self.convert.running:
            self._index_pending = True
            if announce:
                self.toast.say(tr("Conversion en cours : l'analyse démarrera à sa fin"))
            return False
        return self._ctx.indexing.start()

    def import_drawings(self, paths: list[str] | None = None) -> None:
        """SVG, PNG, JPEG, WebP, GIF ou EPS : vectorisés automatiquement et rangés dans le dossier des téléchargements."""
        if paths is None:
            paths = dialogs.pick_files(self, tr("Importer des dessins"),
                                       tr("Dessins") + " (*.svg *.png *.jpg *.jpeg *.webp *.gif *.eps)")
        self.explore_actions.import_files(paths)

    def import_external(self, paths: list[str] | None = None) -> None:
        """Fichiers de motif de n'importe où : copiés dans `_external/` de la collection principale (originaux intacts)."""
        if paths is None:
            paths = dialogs.pick_files(self, tr("Importer des motifs"),
                                       tr("Motifs") + " (" + " ".join(f"*.{e}" for e in EXTENSIONS) + ")")
        self.explore_actions.import_external(paths)

    def add_folder(self, path: str | None = None) -> bool:
        if path is None:
            path = dialogs.pick_dir(self, tr("Ajouter un dossier de motifs"))
        if not path:
            return False
        err = self._ctx.add_source(path)
        if err:
            dialogs.notify(self, tr("Dossier non ajouté"), err)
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
            self.toast.say(tr("Seuls les dossiers peuvent être déposés : {files}",
                              files=trn(ignored, "{n} fichier ignoré", "{n} fichiers ignorés")))
            return 0
        if not self._ctx.has_library and self.library_switcher.create_library_flow() is None:
            return 0
        added, errors = 0, []
        for p in paths:
            err = self._ctx.add_source(p)
            if err:
                errors.append(tr("{path} : {error}", path=p, error=err))
            else:
                added += 1
        if added:
            self.reload()
            self.request_index(announce=False)           # différée pendant une conversion : annoncée dans le toast final
        note = " · " + trn(ignored, "{n} fichier ignoré", "{n} fichiers ignorés") if ignored else ""
        if added and self._index_pending:
            note += " · " + tr("analyse après la conversion")
        if errors:
            dialogs.notify(self, tr("Dossiers non ajoutés") if not added else tr("Certains dossiers non ajoutés"),
                           "\n".join(errors))
        if added:
            self.toast.say(trn(added, "{n} dossier ajouté", "{n} dossiers ajoutés") + note)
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

    @staticmethod
    def dropped_files(mime) -> list[str]:
        """Fichiers de motif locaux d'un QMimeData (importés dans `_external/`)."""
        import os
        return [p for p in (u.toLocalFile() for u in mime.urls() if u.isLocalFile() and mime.hasUrls())
                if os.path.isfile(p) and is_pattern_name(os.path.basename(p))]

    def dragEnterEvent(self, e) -> None:
        if self.dropped_paths(e.mimeData())[0] or self.dropped_files(e.mimeData()):
            e.acceptProposedAction()
            self.drop_overlay.show_over(self.center_host)
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:
        if self.dropped_paths(e.mimeData())[0] or self.dropped_files(e.mimeData()):
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e) -> None:
        self.drop_overlay.hide()

    def dropEvent(self, e) -> None:
        self.drop_overlay.hide()
        dirs, ignored = self.dropped_paths(e.mimeData())
        files = self.dropped_files(e.mimeData())
        e.acceptProposedAction()
        if files:
            self.import_external(files)
        if dirs or not files:
            self.add_folders(dirs, max(0, ignored - len(files)))

    def remove_folder(self, source_id: int | None = None) -> bool:
        sid = source_id if source_id is not None else self._current_source_id()
        src = self._ctx.folders.get(sid) if sid is not None else None
        if src is None:
            return False
        if not dialogs.confirm(
                self, tr("Retirer le dossier du catalogue"),
                tr("Retirer « {path} » du catalogue ?", path=src.path),
                tr("Seul le catalogue est modifié : les fichiers ne sont pas supprimés de votre disque."),
                tr("Retirer du catalogue")):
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
        cur = self._front_dialog("preview")
        if cur is self._BLOCKED:
            return
        if cur is not None:
            dlg = cur
            dlg.show_motif(m)
        else:
            if self.preview_dialog is not None:       # ancien aperçu caché, remplacé : orphelin
                self.preview_dialog.deleteLater()
            dlg = PreviewDialog(self._ctx, self.loader.store, m, self, neighbour=self._neighbour)
            dlg.reveal_requested.connect(self.reveal_motif)
            dlg.open_atelier_requested.connect(self._open_atelier_for)
            dlg.send_requested.connect(lambda mid: dialogs.replace_modal(dlg, lambda: self._send_one(mid)))
            dlg.size_changed.connect(lambda cid: dlg.set_send_state(
                self.send_block([self._preview_card(dlg.motif)]), self.needs_convert([self._preview_card(dlg.motif)])))
            self.preview_dialog = dlg
        dlg.set_send_state(self.send_block([card]), self.needs_convert([card]))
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
            self.preview_dialog.set_send_state(self.send_block([m]), self.needs_convert([m]))
        return m

    def _send_one(self, motif_id: int) -> None:
        """Envoie la taille affichée dans l'aperçu (la sélection suit : représentante si la grille la contient)."""
        card = self.state.motifs.card_of(motif_id)
        unit = self.state.motifs.unit_of(card)
        sel = unit if self.grid.motifs.row_of(unit) >= 0 else card
        self.state.set_selection([sel])
        self.send_size(sel, card)

    def build_grid_menu(self, pos=None) -> QMenu:
        """Menu clic droit commun (grille, favoris, vue Dossiers) ; `pos` : point écran du clic.
        Groupes par usage, chacun sous un petit titre : Broder, Ranger, Préparer, Partager ; suppressions tout en bas."""
        menu = QMenu(self)
        motifs = self._selected_motifs()
        if motifs:
            ic = self._menu_icon
            menu.addAction(self.act_preview)
            if self._atelier_path(motifs):
                menu.addAction(self.act_open_atelier)
            menu.addAction(self.act_reveal)
            self._menu_section(menu, tr("Broder"))
            if self._can_fix(motifs):
                menu.addAction(ic("fix"), tr("Corriger…"), lambda: self._fix_selected())
            reason = self.send_block(motifs)
            send = menu.addAction(ic("send"), (convert_send() if self.needs_convert(motifs) else send_label())
                                  + (f" ({reason})" if reason else ""), self.send_selection)
            send.setEnabled(reason is None)
            sizes = FamilyRepo(self._ctx.db).sizes_of(self.state.motifs.unit_of(motifs[0].id)) \
                if len(motifs) == 1 else []
            if len(sizes) > 1:                       # « Envoyer en ▸ » : une entrée par taille de la famille
                sub = menu.addMenu(ic("machine"), tr("Envoyer en"))
                sub.setToolTipsVisible(True)
                for s in sizes:
                    why = size_block_reason(s)
                    a = sub.addAction(size_menu_text(s), lambda _c=False, sid=motifs[0].id, cid=s.card_id:
                                      self.send_size(sid, cid))
                    a.setEnabled(reason is None and why is None)
                    a.setToolTip(reason or why or "")
            menu.addAction(self.act_queue)
            menu.addAction(self.act_embroidered)
            self._menu_section(menu, tr("Ranger"))
            menu.addAction(self.act_fav)
            catalogue_actions.collections_menu(menu, self._ctx, self.state, [m.id for m in motifs],
                                               say=self.toast.say).menuAction().setIcon(ic("folder-plus"))
            menu.addAction(self.act_similar)
            self._menu_section(menu, tr("Préparer"))
            menu.addAction(self.act_shopping)
            menu.addAction(self.act_workshop)
            self._menu_section(menu, tr("Partager"))
            menu.addAction(self.act_usb)
            share.build_share_menu(menu, self._ctx, [m.id for m in motifs], self.toast.say,
                                   parent=self, anchor_global=pos, title=tr("Autres partages")).menuAction().setIcon(ic("export"))
            menu.addSeparator()
            menu.addAction(self.act_delete)
            menu.addAction(self.act_trash)
            menu.addSeparator()
        menu.addAction(self.act_select_all)
        return menu

    def _menu_section(self, menu: QMenu, title: str) -> None:
        """Titre de groupe du menu contextuel (petites capitales grises, filet au-dessus), jamais cliquable."""
        lab = QLabel(title.upper())
        lab.setProperty("role", "menuSection")
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(lab)
        wa.setText(title)                            # lu par VoiceOver et les tests
        wa.setEnabled(False)                         # sauté au clavier
        menu.addAction(wa)

    def _menu_icon(self, name: str, danger: bool = False) -> QIcon:
        t = self.theme.tokens
        if not danger:
            return icons.icon(name, t, 18)
        ic = QIcon(icons.pixmap(name, t.danger, 18))          # suppression définitive : icône rouge
        ic.addPixmap(icons.pixmap(name, t.disabled, 18), QIcon.Mode.Disabled)
        return ic

    def _grid_menu(self, pos) -> None:
        if self.state.explore:                       # résultats externes : menu propre (ajouter, favori, page du site)
            r = next((x for x in map(self.explore.result_of, self.grid.selected_ids()) if x), None)
            if r is not None:
                self.explore_actions.build_menu(r, self.explore.query, self).exec(pos)
            return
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
            self.toast.say(tr("Envoi en cours : attendez sa fin pour changer de mode"))

    def _on_fake(self, on: bool) -> None:
        self.act_fake.setChecked(on)

    # --- indexation / actions longues ---------------------------------------------------------------------
    def _set_index_visible(self, on: bool) -> None:
        for w in (self.index_spin, self.index_bar, self.index_cancel):
            w.setVisible(on)
        self.index_spin.spin(on)
        self.index_label.setVisible(on or bool(self.index_label.text()))
        self.idle_state.setVisible(not self.index_label.isVisibleTo(self) and not on)

    def _cancel_background(self) -> None:
        if self.actions_io.busy:
            self.actions_io.cancel()
        else:
            self._ctx.indexing.cancel()

    def _folders_snapshot(self) -> tuple:
        return tuple(sorted(repr(f) for f in self._ctx.folders.list()))

    def _index_started(self) -> None:
        self._index_snapshot = self._folders_snapshot()   # dossiers couverts par la passe qui démarre
        self.filter_bar.set_scanning(True)
        self.index_label.setText(style.nbsp(tr("Analyse de vos motifs…")))
        self.index_bar.setRange(0, 0)
        self._set_index_visible(True)
        self.act_reindex.setEnabled(False)
        self.act_reindex_all.setEnabled(False)
        self.folder_view.empty_btn.setEnabled(False)
        self._update_empty()

    # Tags automatiques : texte seul dans la barre d'état (la barre et « Annuler » restent à
    # l'indexation ; l'analyse s'annule depuis le panneau Tags).
    def _autotag_started(self) -> None:
        self.index_label.setText(style.nbsp(tr("Tags automatiques…")))
        self.index_label.setVisible(True)

    def _autotag_progress(self, done: int, total: int) -> None:
        self.index_label.setText(style.nbsp(tr("Tags automatiques : {done} / {total}", done=done, total=total)))
        self.index_label.setVisible(True)

    def _autotag_finished(self, res) -> None:
        n = getattr(res, "tags_added", 0)
        self._autotag_done("")
        if n and not getattr(res, "cancelled", False):
            msg = trn(n, "{n} tag automatique ajouté", "{n} tags automatiques ajoutés")
            names = [display_name(n) for n in getattr(res, "new_tags", [])]
            fams = [display_name(n) for n in getattr(res, "new_families", [])]
            if names:
                msg += " · " + tr("{what} : {names}", what=trn(len(names), "{n} nouveau tag", "{n} nouveaux tags"),
                                  names=", ".join(names[:5]) + (" …" if len(names) > 5 else ""))
                if fams:
                    msg += " (+" + tr("{what} : {names}", what=trn(len(fams), "{n} catégorie", "{n} catégories"),
                                      names=", ".join(fams[:5]) + (" …" if len(fams) > 5 else "")) + ")"
            self.toast.say(msg + " · " + tr("à valider dans Tags"))

    def _autotag_done(self, text: str) -> None:
        self.index_label.setText(style.nbsp(text))
        self.index_label.setVisible(bool(text))
        self.idle_state.setVisible(not text and not self.index_bar.isVisibleTo(self))

    def _index_progress(self, done: int, total: int, _path: str) -> None:
        self.index_bar.setRange(0, max(total, 0))    # total inconnu (0) : reste indéterminée
        self.index_bar.setValue(done)
        phase = self._ctx.indexing.phase or tr("Analyse de vos motifs")
        self.index_label.setText(style.nbsp(tr("{phase} : {done} / {total}", phase=phase, done=done, total=total)))

    def _index_finished(self, res: ScanResult) -> None:
        self.filter_bar.set_scanning(False)
        if res.cancelled:
            self._regroup_if_needed()            # le scan s'est arrêté avant le regroupement
        else:
            self._ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)
        self.grid.clear_convert_states()         # rafraîchissement : tampons et pastilles disparaissent
        self.properties.refresh_notes()
        self.index_label.setText(style.nbsp(summarize(res)))
        self.toast.say(tr("Scan annulé") if res.cancelled else tr("Scan terminé"))
        self._set_index_visible(False)
        self.act_reindex.setEnabled(True)
        self.act_reindex_all.setEnabled(True)
        self.folder_view.empty_btn.setEnabled(True)
        self.reload()
        if res.cancelled:
            self._send_after_convert = None
        elif self._send_after_convert:
            QTimer.singleShot(0, self._resume_send)

    def _index_failed(self, text: str) -> None:
        self.filter_bar.set_scanning(False)
        self.toast.say(text)
        self._send_after_convert = None
        self.index_label.setText(style.nbsp(text))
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
        self.index_label.setText(style.nbsp(f"{done} / {total}  {text}"))

    def _io_message(self, text: str) -> None:
        self.index_label.setText(style.nbsp(text))
        self.index_label.setVisible(True)

    # --- clé -------------------------------------------------------------------------------------------------
    def _on_dongle(self, st: DongleState) -> None:
        self.key_status.setText(style.nbsp(tr("Machine : {summary}", summary=self._ctx.link.state.summary)
                                            + (" " + tr("(simulation)") if st.simulated else "")))
        self._update_send_actions()
        self._sync_right_tabs()

    def _sync_key_status(self) -> None:
        """L'état du lien n'est rappelé en bas que si le bloc Machine (sidebar ou overlay) n'est pas visible."""
        sec = self.left_panel.sections["machine"]
        docked_visible = self._pinned or not self.left_panel.isHidden()      # l'overlay flotte même sans sidebar
        seen = docked_visible and not sec.isHidden() and sec.is_open
        self.key_status.setVisible(not seen)

    def _on_link(self, _state: lk.LinkState) -> None:
        self._on_dongle(self._ctx.dongle.state)

    def _close_for_update(self) -> None:
        self._updating = True                   # le script d'installation attend la fin du processus
        self.close()

    def closeEvent(self, event) -> None:
        if getattr(self, "_replacing", False):      # remplacée par une nouvelle fenêtre (changement de langue) : rien à faire
            event.accept()
            return
        if self._ctx.sending:
            if not dialogs.confirm(self, tr("Envoi en cours"),
                                   tr("Un envoi vers la clé est en cours. Quitter l'annulera."),
                                   tr("Le fichier en cours sera vérifié sur la clé avant de quitter."),
                                   tr("Annuler l'envoi et quitter"), tr("Continuer l'envoi")):
                event.ignore()
                return
            self._ctx.queue.cancel_all()         # l'envoi en cours et ceux qui attendent
            self._ctx.sender.wait(10000)
        if not self.atelier.confirm_close_all():      # modèles de l'Atelier non enregistrés : Annuler garde l'application ouverte
            event.ignore()
            return
        self.properties.flush()
        self.actions_io.cancel()
        if self._background_started and not getattr(self, "_updating", False):
            self.backup_service.check_if_due("close")        # sauvegarde planifiée « à la fermeture »
        try:
            self.save_geometry()
        except Exception:  # noqa: BLE001 - base fermée (arrêt) : sans gravité
            pass
        event.accept()
