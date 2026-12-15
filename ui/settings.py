"""Fenêtre Paramètres : liste des sections à gauche, contenu défilant à droite, recherche dans les réglages.

Sections : Général · Bibliothèques · Machine · Clé · Bobines · Tags · Interface · Avancé · Changelog · À propos
(une page par section dans `ui/widgets/settings/`). `open_settings(tab)` de la fenêtre principale accepte aussi les
anciens noms d'onglets (`LEGACY_TABS`).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QListWidget, QListWidgetItem,
                               QStackedWidget, QVBoxLayout, QWidget)

from core.i18n import tr
from ui import popin
from ui import anim, style
from ui.backup_service import BackupService
from ui.context import AppContext
from ui.theme import icons
from ui.theme.tokens import JOUR
from ui.update_service import UpdateService
from ui.widgets.folders_widget import FoldersWidget
from ui.widgets.general_settings import GeneralSettings
from ui.widgets.indexing_widget import IndexingWidget
from ui.widgets.key_widget import KeyConnectionWidget
from ui.widgets.settings import advanced, general, interface, libraries, machine, search, spools_tags
from ui.widgets.settings import key as key_page
from ui.widgets.settings.base import SettingsPage, search_field
from ui.widgets.settings.changelog import ChangelogPage
from ui.widgets.storage_widget import StorageWidget
from ui.widgets.wifi_widget import WifiWidget

KEY_SECTION = "settings_section"
SECTIONS = ("general", "libraries", "machine", "key", "spools", "tags", "interface", "advanced", "changelog", "about")
# ancien onglet -> (section, réglage à faire défiler)
LEGACY_TABS = {"general": ("general", None), "folders": ("libraries", "folders"), "link": ("key", "link"),
               "wifi": ("key", "wifi"), "storage": ("libraries", None), "assistant": ("advanced", "wizard")}
MIN_W, MIN_H = 680, 460


class SettingsDialog(QDialog):
    wizard_requested = Signal()
    key_files_requested = Signal()          # Clé › « Ouvrir le contenu » : la fenêtre principale affiche la page Relais

    def __init__(self, ctx: AppContext, parent: QWidget | None = None, theme=None, sidebar=None,
                 update: UpdateService | None = None, backup: BackupService | None = None) -> None:
        super().__init__(parent)
        self._ctx, self._theme = ctx, theme
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self.setWindowTitle(tr("Paramètres"))
        self.setMinimumSize(MIN_W, MIN_H)
        self._resize_to_screen(900, 640)
        self.update_service = update or UpdateService(ctx.runner, ctx.settings, self, busy=ctx._busy_message)
        self.backup_service = backup or BackupService(ctx.runner, ctx.settings, self, busy=ctx._busy_message)

        self.general = GeneralSettings(ctx, theme, sidebar)           # fournit les blocs des pages (jamais affiché)
        self.folders = FoldersWidget(ctx)
        self.indexing = IndexingWidget(ctx)
        self.key = KeyConnectionWidget(ctx)
        self.wifi = WifiWidget(ctx)
        self.storage = StorageWidget(ctx)
        pages = [
            general.build(ctx, self.general, self.update_service, theme),
            libraries.build(ctx, self.folders, self.indexing, self.storage, self.backup_service),
            machine.build(ctx, self.general),
            key_page.build(ctx, self.key, self.wifi, self.key_files_requested.emit),
            spools_tags.build_spools(ctx, self.general),
            spools_tags.build_tags(ctx, self.general),
            search.build(ctx),
            interface.build(ctx, self.general, theme),
            advanced.build_advanced(ctx, self.general, self.key, self.wizard_requested.emit),
            ChangelogPage(),
            advanced.build_about(lambda: self.show_section("changelog"), theme),
        ]
        self.pages: dict[str, SettingsPage] = {p.sid: p for p in pages}
        for box_ in self.general.sections.values():          # le titre du groupe de la page remplace le sous-titre
            box_.layout().itemAt(0).widget().hide()
        self.replay_btn = self.pages["advanced"].replay_btn
        self.machine_image_changed = self.general.machine_image_changed

        self.search = search_field(tr("Rechercher un réglage"), tr("Rechercher un réglage"))
        self.search.setProperty("role", "search")
        self.sections = QListWidget()
        self.sections.setObjectName("SettingsSections")
        self.sections.setIconSize(QSize(18, 18))
        self.sections.setFixedWidth(210)
        style.name(self.sections, tr("Sections des réglages"))
        self.stack = QStackedWidget()
        self.empty = style.secondary_label(tr("Aucun réglage ne correspond à cette recherche."))
        self.empty.setVisible(False)
        self._items: dict[str, QListWidgetItem] = {}
        for p in pages:
            it = QListWidgetItem(p.title)
            it.setData(Qt.ItemDataRole.UserRole, p.sid)
            self.sections.addItem(it)
            self._items[p.sid] = it
            self.stack.addWidget(p)
        self._retheme()
        if theme is not None:
            theme.changed.connect(self._retheme)

        left = QVBoxLayout()
        left.setContentsMargins(12, 12, 4, 12)
        left.addWidget(self.search)
        left.addWidget(self.empty)
        left.addWidget(self.sections, 1)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(left)
        lay.addWidget(self.stack, 1)

        self.sections.currentItemChanged.connect(self._item_changed)
        self.search.textChanged.connect(self._search)
        QShortcut(QKeySequence.StandardKey.Find, self, self.search.setFocus)
        saved = ctx.settings.get(KEY_SECTION)
        self.show_section(saved if saved in self.pages else "general", animate=False)

    # --- navigation ---------------------------------------------------------------------------------------
        popin.embed(self)
    @property
    def current(self) -> str:
        return self.stack.currentWidget().sid

    def current_page(self) -> SettingsPage:
        return self.stack.currentWidget()

    def show_section(self, sid: str, entry: str | None = None, animate: bool = True) -> None:
        if sid not in self.pages:
            return
        self.search.clear()
        self._items[sid].setSelected(True)
        self.sections.setCurrentItem(self._items[sid])
        if entry and (e := self.pages[sid].entry(entry)) is not None:
            self.pages[sid].scroll_to(e.frame)

    def show_tab(self, nom: str) -> None:
        """Nouvelle section (« general »…, « general#updates » pour un réglage) ou ancien nom d'onglet
        (« folders », « link », « wifi », « storage », « assistant »)."""
        sid, _, entry = nom.partition("#")
        if sid in LEGACY_TABS and sid not in self.pages:
            sid, entry = LEGACY_TABS[sid][0], entry or LEGACY_TABS[sid][1]
        elif sid in LEGACY_TABS and not entry:
            entry = LEGACY_TABS[sid][1]
        self.show_section(sid, entry or None)

    def _item_changed(self, item, _prev=None) -> None:
        if item is None:
            return
        page = self.pages[item.data(Qt.ItemDataRole.UserRole)]
        self.stack.setCurrentWidget(page)
        self._ctx.settings.set(KEY_SECTION, page.sid)
        page.scroll.verticalScrollBar().setValue(0)
        anim.fade_in(page)
        self._scroll_to_hit(page)

    def _scroll_to_hit(self, page: SettingsPage) -> None:
        text = self.search.text().strip()
        hits = page.matches(text) if text else []
        if hits:
            page.scroll_to(hits[0].frame)

    # --- recherche ----------------------------------------------------------------------------------------
    def _search(self, text: str) -> None:
        text = text.strip()
        first = None
        for sid, page in self.pages.items():
            hits = page.matches(text) if text else []
            page.highlight(hits)
            self._items[sid].setHidden(bool(text) and not hits)
            first = first or (sid if hits else None)
        self.empty.setVisible(bool(text) and first is None)
        if text and first is not None and self._items[self.current].isHidden():
            self.sections.setCurrentItem(self._items[first])
        elif text:
            self._scroll_to_hit(self.current_page())

    # --- divers -------------------------------------------------------------------------------------------
    def _retheme(self, *_a) -> None:
        t = self._theme.tokens if self._theme is not None else JOUR
        for p in self.pages.values():
            self._items[p.sid].setIcon(icons.icon(p.icon, t, 18))

    def showEvent(self, event) -> None:
        self.general.refresh_autotags()                  # les tags ont pu être confirmés ou retirés depuis
        super().showEvent(event)

    def _resize_to_screen(self, w: int, h: int) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w, h = min(w, avail.width() - 40), min(h, avail.height() - 40)
        self.resize(w, h)
