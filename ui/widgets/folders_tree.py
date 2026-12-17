"""Bibliothèque (Tous, Favoris, Récents, Alertes, À convertir) et arbre des dossiers sources (⌘-clic : plusieurs dossiers)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush
from PySide6.QtWidgets import QAbstractItemView, QFrame, QMenu, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem

from core.i18n import tr
from core.models import Dossier, Filtres
from core.repos import MotifRepo
from core.repos.motifs import empty_sql
from ui import anim, style
from core import spools
from ui.state import (CatalogueState, TAG_ALL, SCOPE_ALERTS, SCOPE_ALL, SCOPE_CONVERT, SCOPE_FAVORITES, SCOPE_FIX,
                      SCOPE_ATELIER, SCOPE_FOLDER, SCOPE_KEYFILES, SCOPE_RECENT, SCOPE_SPOOLS)
from ui.theme import icons, tokens as tk
from ui.widgets.active_bar import ActiveBarTree
from ui.widgets import motif_drag
from ui.widgets.sidebar import ordered

ROLE_SCOPE = Qt.ItemDataRole.UserRole
ROLE_DIR = Qt.ItemDataRole.UserRole + 1
SEP_HEIGHT = 11                 # ligne-filet : 1 px de trait, 6 px de vide de part et d'autre (pilule de 26 px dans 28 px comprise)
ROW_HEIGHT = 28                 # ligne de 28 px = pilule de 26 px (active_bar.ROW_GAP) : la barre tient en 800 px de haut
# cartes affichées : au moins une variante lisible
_READABLE = ("SELECT unit_id FROM pattern WHERE parse_error IS NULL AND format<>'vip' "
             "AND NOT " + empty_sql("unit_id"))          # comme la grille : vignettes vides non comptées


def build_counts(db) -> dict[tuple[int, str], set[int]]:
    """Unités (cartes ou familles de tailles ; ensembles d'ids) par (source, dossier relatif), récursif ; « » = racine."""
    out: dict[tuple[int, str], set[int]] = {}
    for r in db.connection().execute(
            "SELECT p.unit_id AS cid, f.folder_id, f.rel_path FROM pattern_file f JOIN pattern p ON "
            "p.id=f.pattern_id WHERE f.missing_since IS NULL AND f.folder_id IN "
            f"(SELECT id FROM source_folder WHERE enabled=1) AND p.unit_id IN ({_READABLE})"):
        parts = r["rel_path"].split("/")[:-1]
        for i in range(len(parts) + 1):
            out.setdefault((r["folder_id"], "/".join(parts[:i])), set()).add(r["cid"])
    return out


class _Tree(ActiveBarTree):
    """Style commun : deux colonnes (nom, compteur), sans cadre ni case."""
    content_changed = Signal()              # nombre de lignes visibles modifié (reconstruction, dépliage)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.header().setStretchLastSection(False)
        self.header().setMinimumSectionSize(10)
        self.header().setSectionResizeMode(0, self.header().ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, self.header().ResizeMode.ResizeToContents)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setIndentation(11)
        self.setIconSize(QSize(15, 15))
        self.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setUniformRowHeights(True)
        self._items: list[QTreeWidgetItem] = []
        self._building = False
        self.itemExpanded.connect(lambda _it: self.content_changed.emit())
        self.itemCollapsed.connect(lambda _it: self.content_changed.emit())

    def content_height(self) -> int:
        """Hauteur exacte de toutes les lignes visibles (nœuds dépliés compris), sans défilement."""
        def rows(it) -> int:
            if it.isHidden():
                return 0
            h = it.sizeHint(0).height()
            return (h if h > 0 else ROW_HEIGHT) + (sum(rows(it.child(i)) for i in range(it.childCount()))
                                                   if it.isExpanded() else 0)
        n = sum(rows(self.topLevelItem(i)) for i in range(self.topLevelItemCount()))
        return max(0, n) + 2 * self.frameWidth()

    def minimumSizeHint(self) -> QSize:
        return QSize(0, ROW_HEIGHT)

    def set_tokens(self, t) -> None:
        self.tokens = t

    def _mk(self, parent, text: str, scope, count: int | None, icon: str,
            dossier: Dossier | None = None) -> QTreeWidgetItem:
        it = QTreeWidgetItem(parent, [text, "" if count is None else str(count)])
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)      # jamais de case
        it.setData(0, ROLE_SCOPE, scope)
        it.setData(0, ROLE_DIR, dossier)
        it.setSizeHint(0, QSize(0, ROW_HEIGHT))
        small = it.font(1)
        small.setPointSizeF(11.0)
        small = style.tabular(small)
        it.setFont(1, small)
        it.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if self.tokens is not None:
            it.setIcon(0, icons.icon(icon, self.tokens, 15))
            it.setForeground(1, tk.qcolor(self.tokens.text2))
        self._items.append(it)
        return it


KEY_ROWS = "library_rows"
SCOPE_KEY = "key_setup"                     # entrée d'action (pas un filtre) : visible tant qu'aucune clé n'est reliée
_ACTIONS = (SCOPE_KEY,)
_UNORDERED = (SCOPE_KEY, SCOPE_KEYFILES, SCOPE_ATELIER)     # « Relais Wi-Fi USB » (page, visible si une clé est configurée) suit « Bobines »
ROW_DEFS = ((SCOPE_ALL, "Tous les motifs"), (SCOPE_SPOOLS, "Bobines"), (SCOPE_FAVORITES, "Favoris"),
            (SCOPE_RECENT, "Récents"), (SCOPE_ALERTS, "Alertes"), (SCOPE_CONVERT, "À convertir"), (SCOPE_FIX, "Corrections"))


class _SepDelegate(QStyledItemDelegate):
    """Le QSS impose une hauteur minimale aux lignes ; les filets gardent la hauteur de leur sizeHint."""
    def sizeHint(self, option, index) -> QSize:
        sz = super().sizeHint(option, index)
        return QSize(sz.width(), SEP_HEIGHT) if not index.data(ROLE_SCOPE) else sz


class LibraryList(_Tree):
    """Tous, Favoris, Récents, Alertes (unités en alerte), À convertir (unités sans aucun EXP), Corrections (hors cadre), Bobines.
    En dernier, « Configurer ma clé Bernina » tant qu'aucune clé réelle n'est reliée."""
    setup_requested = Signal()
    motifs_dropped_on_key = Signal(list)     # ids de motifs déposés sur « Relais Wi-Fi USB » (clé détectée)
    motifs_dropped_on_atelier = Signal(list)  # ids de motifs déposés sur « Atelier (Beta) »

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self._saved_flags: dict[QTreeWidgetItem, Qt.ItemFlag] | None = None
        self._applied: tuple | None = None          # dernier jeu de compteurs affiché (évite de reconstruire pour rien)
        self.setAcceptDrops(True)
        self.key_item: QTreeWidgetItem | None = None
        self.keyfiles_item: QTreeWidgetItem | None = None
        self.atelier_item: QTreeWidgetItem | None = None
        self._key_shown = self._keyfiles_shown = False
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setUniformRowHeights(False)                  # les filets sont plus bas que les lignes
        self.setItemDelegate(_SepDelegate(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(self.content_height())
        style.name(self, tr("Bibliothèque"), tr("Tous les motifs, favoris, récents, alertes, motifs à convertir ou bobines"))
        self.itemSelectionChanged.connect(self._chosen)
        state.scope_changed.connect(self.sync)
        state.tag_filter_changed.connect(self.sync)
        ctx.dongle.state_changed.connect(self._key_changed)

    def drawRow(self, painter, option, index) -> None:
        if not index.data(ROLE_SCOPE):                   # filet : ni survol ni sélection
            if self.tokens is not None:
                r = option.rect
                painter.fillRect(10, r.center().y(), max(0, self.viewport().width() - 20), 1, tk.qcolor(self.tokens.border))
            return
        super().drawRow(painter, option, index)

    def rebuild(self, total: int) -> None:
        """Compteurs calculés hors thread UI (requêtes SQL) ; l'arbre est reconstruit au retour. Un appel plus récent
        rend le résultat précédent périmé (clé de tâche)."""
        db = self._ctx.db
        if not self._items:                 # 1re construction : structure tout de suite (compteurs à 0), chiffres au retour
            self._apply(total, 0, 0, 0, 0)

        def job(_tc) -> tuple[int, int, int, int]:
            fav = db.connection().execute(
                "SELECT count(DISTINCT p.unit_id) FROM pattern p WHERE p.favorite=1 AND "
                f"p.unit_id IN ({_READABLE}) AND EXISTS (SELECT 1 FROM pattern_file f JOIN source_folder s ON "
                "s.id=f.folder_id WHERE f.pattern_id=p.id AND f.missing_since IS NULL AND s.enabled=1)").fetchone()[0]
            repo = MotifRepo(db)            # mêmes critères que la grille : compteur = nombre de vignettes
            return (fav, repo.count(Filtres(alerts_only=True, inclure_illisibles=False)),
                    repo.count(Filtres(to_convert=True, inclure_illisibles=False)),
                    repo.count(Filtres(fix_only=True, inclure_illisibles=False)))

        self._ctx.runner.submit(job, key=f"library-counts-{id(self)}",
                                on_result=lambda r: self._apply(total, *r))

    def _apply(self, total: int, fav: int, n_alerts: int, n_convert: int, n_fix: int) -> None:
        key = (total, fav, n_alerts, n_convert, n_fix, len(spools.get_store()), self.tokens, tr("Tous les motifs"))
        if key == self._applied and self._items:        # rien de changé (thème, langue, compteurs) : on garde les lignes
            return
        self._applied = key
        self._building = True
        self.clear()
        self._items = []
        self.all_item = self._mk(self, tr("Tous les motifs"), (SCOPE_ALL, None), total, "grid")
        self.fav_item = self._mk(self, tr("Favoris"), (SCOPE_FAVORITES, None), fav, "heart")
        self.recent_item = self._mk(self, tr("Récents"), (SCOPE_RECENT, None), None, "clock")
        self.alerts_item = self._mk(self, tr("Alertes"), (SCOPE_ALERTS, None), n_alerts, "alert")
        self.convert_item = self._mk(self, tr("À convertir"), (SCOPE_CONVERT, None), n_convert, "convert")
        self.fix_item = self._mk(self, tr("Corrections"), (SCOPE_FIX, None), n_fix, "fix")
        self.fix_item.setToolTip(0, tr("Motifs qui ne tiennent dans aucun cadre : réduire, retirer un point parasite, ajouter un cadre"))
        self.spools_item = self._mk(self, tr("Bobines"), (SCOPE_SPOOLS, None), len(spools.get_store()), "spool")
        self.spools_item.setToolTip(0, tr("Bobines : collection commune à toutes les bibliothèques"))
        self.atelier_item = self._mk(None, tr("Atelier (Beta)"), (SCOPE_ATELIER, None), None, "edit")
        self.atelier_item.setToolTip(0, tr("Atelier : ouvrir, assembler et exporter des broderies")
                                      + "\n" + tr("Déposer ici des motifs pour les ouvrir dans l'Atelier"))
        self.key_item = self._mk(None, tr("Configurer ma clé Bernina"), (SCOPE_KEY, None), None, "usb")
        self.key_item.setToolTip(0, tr("Installer le logiciel de la clé, lui donner votre Wi-Fi et la relier à l'app"))
        self.keyfiles_item = self._mk(None, tr("Relais Wi-Fi USB"), (SCOPE_KEYFILES, None), None, "usb")
        self.keyfiles_item.setToolTip(0, tr("Relais Wi-Fi USB : voir, envoyer ou supprimer les fichiers de la clé")
                                      + "\n" + tr("Déposer ici des motifs pour les envoyer sur la clé"))
        self._show_link_state()
        self._building = False
        self.set_row_order(self._ctx.settings.get(KEY_ROWS))
        self.setFixedHeight(self.content_height())         # liste courte : hauteur exacte, jamais de défilement
        self.content_changed.emit()
        self.sync()

    # --- dépôt de motifs sur « Atelier (Beta) » (ouverture) et « Relais Wi-Fi USB » (envoi vers la clé) -----------
    def _key_online(self) -> bool:
        return self._ctx.dongle.state.kind in ("online", "busy")

    def set_drag_mode(self, on: bool) -> None:
        """Pendant un glissement de motifs : grise toutes les entrées sauf « Atelier (Beta) » et, si la clé est détectée,
        « Relais Wi-Fi USB » ; flags d'origine restaurés."""
        if on == (self._saved_flags is not None):
            return
        if not on:
            for it, fl in self._saved_flags.items():
                if it.treeWidget() is self:
                    it.setFlags(fl)
            self._saved_flags = None
            self.set_dimmed(())
            self.set_drop_hover(None)
            return
        self._saved_flags = {}
        keep = {self.atelier_item, self.keyfiles_item if self._key_online() else None}
        for i in range(self.topLevelItemCount()):
            it = self.topLevelItem(i)
            if it not in keep and it.flags() & Qt.ItemFlag.ItemIsEnabled:
                self._saved_flags[it] = it.flags()
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        self.set_dimmed(self._saved_flags)

    def _drop_target(self, e) -> QTreeWidgetItem | None:
        """Entrée qui accepte ce dépôt de motifs : Atelier ; Relais seulement si la clé est détectée."""
        if not motif_drag.decode(e.mimeData()):
            return None
        it = self.itemAt(e.position().toPoint())
        if it is None or it is not self.atelier_item and not (it is self.keyfiles_item and self._key_online()):
            return None
        return it

    def _hover_drop(self, item: QTreeWidgetItem | None) -> None:
        """Surligne l'entrée survolée (une seule à la fois) ; None efface."""
        self.set_drop_hover(item)

    def dragEnterEvent(self, e) -> None:
        self.dragMoveEvent(e)

    def dragMoveEvent(self, e) -> None:
        it = self._drop_target(e)
        self._hover_drop(it)
        e.acceptProposedAction() if it is not None else e.ignore()

    def dragLeaveEvent(self, e) -> None:
        self._hover_drop(None)
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:
        self._hover_drop(None)
        it = self._drop_target(e)
        if it is None:
            e.ignore()
            return
        e.acceptProposedAction()
        (self.motifs_dropped_on_atelier if it is self.atelier_item else self.motifs_dropped_on_key).emit(
            motif_drag.decode(e.mimeData()))

    def row_order(self) -> list[str]:
        return [d[0] for d in (self.topLevelItem(i).data(0, ROLE_SCOPE) for i in range(self.topLevelItemCount()))
                if d and d[0] not in _UNORDERED]

    def set_row_order(self, scopes) -> None:
        """Réordonne les lignes (mêmes objets, sélection conservée) ; ids inconnus ignorés, manquants à la suite."""
        by = {it.data(0, ROLE_SCOPE)[0]: it for it in map(self.topLevelItem, range(self.topLevelItemCount()))
              if it.data(0, ROLE_SCOPE) and it.data(0, ROLE_SCOPE)[0] not in _UNORDERED}
        if not by:
            return
        cur, self._building = self.currentItem(), True
        while self.topLevelItemCount():
            self.takeTopLevelItem(0)                      # le filet précédent est jeté, un neuf est posé ci-dessous
        order = ordered(scopes, [s for s, _t in ROW_DEFS])
        self._keyfiles_shown = self.keyfiles_item is not None and not self._key_wanted()
        for k, sc in enumerate(order):
            self.addTopLevelItem(by[sc])
            if sc == SCOPE_SPOOLS and self._keyfiles_shown:
                self.addTopLevelItem(self.keyfiles_item)
            if sc == SCOPE_SPOOLS:
                self.addTopLevelItem(self.atelier_item)
            if sc == SCOPE_SPOOLS and k < len(order) - 1:
                sep = QTreeWidgetItem(self, [""])         # filet non sélectionnable : Bobines n'est pas un filtre du catalogue
                sep.setFlags(Qt.ItemFlag.NoItemFlags)
                sep.setSizeHint(0, QSize(0, SEP_HEIGHT))
        self._key_shown = self.key_item is not None and self._key_wanted()
        if self._key_shown:
            sep = QTreeWidgetItem(self, [""])
            sep.setFlags(Qt.ItemFlag.NoItemFlags)
            sep.setSizeHint(0, QSize(0, SEP_HEIGHT))
            self.addTopLevelItem(self.key_item)
        if cur is not None:
            self.setCurrentItem(cur)
        self._building = False

    def sync(self) -> None:
        """Reflète la portée active sans rien déclencher. Un filtre de tag actif prend la place de la portée :
        aucune entrée n'est alors sélectionnée (navigation exclusive du panneau gauche)."""
        self._building = True
        self.clearSelection()
        if not self._state.multi_dirs and self._state.tag_filter == TAG_ALL:
            for it in self._items:
                if it.data(0, ROLE_SCOPE)[0] == self._state.scope and it.treeWidget() is self:   # entrée masquée : rien
                    self.setCurrentItem(it)
        elif self._state.tag_filter != TAG_ALL:
            self.setCurrentItem(None)
        self._building = False

    def _key_wanted(self) -> bool:
        from ui.context import KEY_URL
        return not self._ctx.settings.get(KEY_URL)

    def _show_link_state(self) -> None:
        """Colonne 1 de « Relais Wi-Fi USB » : Connecté / Non connecté (simulation incluse). Texte à 11 pt : au plus
        étroit (180 px) c'est le nom qui s'abrège (info-bulle), l'état reste lisible."""
        if self.keyfiles_item is not None:
            on = self._ctx.dongle.state.kind in ("online", "busy")
            self.keyfiles_item.setText(1, tr("Connecté") if on else tr("Non connecté"))

    def _key_changed(self, *_a) -> None:
        self._show_link_state()
        if self.key_item is not None and (self._key_wanted() != self._key_shown
                                          or (not self._key_wanted()) != self._keyfiles_shown):
            self.set_row_order(self.row_order())
            self.setFixedHeight(self.content_height())
            self.content_changed.emit()
            self.sync()

    def _chosen(self) -> None:
        sel = self.selectedItems()
        if not self._building and sel and sel[0].data(0, ROLE_SCOPE)[0] in _ACTIONS:
            self.sync()                                   # action, pas un filtre : la portée active reste sélectionnée
            self.setup_requested.emit()
            return
        if not self._building and sel:
            self._state.set_multi_dirs(())
            self._state.set_scope(*sel[0].data(0, ROLE_SCOPE))


class DossiersTree(_Tree):
    remove_requested = Signal(int)          # id de source
    add_requested = Signal()
    reveal_requested = Signal(str)          # chemin du dossier

    def __init__(self, ctx, state: CatalogueState, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state = ctx, state
        self.setAnimated(True)
        self.setExpandsOnDoubleClick(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        style.name(self, tr("Dossiers"), tr("Arbre des dossiers ; Commande-clic pour en afficher plusieurs"))
        self.itemSelectionChanged.connect(self._chosen)
        state.scope_changed.connect(self.sync)
        state.tag_filter_changed.connect(self.sync)
        self.total = 0

    def rebuild(self, on_done=None) -> None:
        """Reconstruit l'arbre depuis la base en conservant sélection et dépliages. Les compteurs (SQL) sont lus hors
        thread UI ; `on_done` est appelé après la reconstruction. Un appel plus récent périme le précédent."""
        db = self._ctx.db

        def done(counts) -> None:
            self._apply(counts)
            if on_done is not None:
                on_done()

        self._ctx.runner.submit(lambda _tc: build_counts(db), key=f"folders-counts-{id(self)}", on_result=done)

    def _apply(self, counts: dict) -> None:
        self.setAnimated(anim.enabled())
        expanded = {it.data(0, ROLE_DIR) for it in self._items if it.isExpanded()}
        first = not self._items
        self._building = True
        self.clear()
        self._items = []
        self.total = len(set().union(*(v for (_s, rel), v in counts.items() if not rel))) if counts else 0
        subdirs: dict[tuple[int, str], set[str]] = {}
        for (sid, rel) in counts:
            if rel:
                subdirs.setdefault((sid, rel.rsplit("/", 1)[0] if "/" in rel else ""), set()).add(rel)

        def add_dir(parent, sid: int, rel: str, name: str, path: str) -> QTreeWidgetItem:
            d = Dossier(sid, rel)
            it = self._mk(parent, name, (SCOPE_FOLDER, d), len(counts.get((sid, rel), ())), "folder", d)
            it.setToolTip(0, path)
            for sub in sorted(subdirs.get((sid, rel), ()), key=str.casefold):
                leaf = sub.rsplit("/", 1)[-1]
                add_dir(it, sid, sub, leaf, f"{path}/{leaf}")
            if d in expanded:
                it.setExpanded(True)
            return it

        sources = [f for f in self._ctx.folders.list() if f.enabled]
        for src in sources:
            root = add_dir(self, src.id, "", src.path.rstrip("/").rsplit("/", 1)[-1] or src.path, src.path)
            if first and len(sources) == 1:
                root.setExpanded(True)
        self._building = False
        alive = {it.data(0, ROLE_DIR) for it in self._items}
        if any(d not in alive for d in self._state.multi_dirs):
            self._state.set_multi_dirs(d for d in self._state.multi_dirs if d in alive)
        if self._state.scope == SCOPE_FOLDER and self._state.selected_dir not in alive:
            self._state.set_scope(SCOPE_ALL)
        self.sync()
        self.content_changed.emit()

    def sync(self) -> None:
        wanted = set(self._state.multi_dirs)
        if not wanted and self._state.scope == SCOPE_FOLDER:
            wanted = {self._state.selected_dir}
        if self._state.tag_filter != TAG_ALL:            # un tag est actif : aucun dossier sélectionné
            wanted = set()
        if {it.data(0, ROLE_DIR) for it in self.selectedItems()} == wanted:
            return
        self._building = True
        self.clearSelection()
        for it in self._items:
            if it.data(0, ROLE_DIR) in wanted:
                it.setSelected(True)
        self._building = False

    def _chosen(self) -> None:
        if self._building:
            return
        dirs = [it.data(0, ROLE_DIR) for it in self._items if it.isSelected()]
        if not dirs:
            if self._state.multi_dirs or self._state.scope == SCOPE_FOLDER:
                self._state.set_multi_dirs(())
                self._state.set_scope(SCOPE_ALL)
            return
        self._state.set_multi_dirs(dirs if len(dirs) > 1 else ())
        self._state.set_scope(SCOPE_FOLDER, dirs[0])

    def current_source_id(self) -> int | None:
        sel = self.selectedItems()
        return sel[0].data(0, ROLE_DIR).source_id if len(sel) == 1 else None

    def source_id_of(self, it: QTreeWidgetItem | None) -> int | None:
        d = it.data(0, ROLE_DIR) if it else None
        return d.source_id if d is not None and d.rel == "" else None

    def build_menu(self, it: QTreeWidgetItem | None) -> QMenu:
        menu = QMenu(self)
        if it is not None:
            menu.addAction(tr("Afficher dans le Finder"), lambda: self.reveal_requested.emit(it.toolTip(0)))
            menu.addSeparator()
        menu.addAction(tr("Ajouter un dossier…"), self.add_requested.emit)
        sid = self.source_id_of(it)
        if sid is not None:
            menu.addAction(tr("Retirer le dossier du catalogue…"), lambda: self.remove_requested.emit(sid))
        return menu

    def _menu(self, pos) -> None:
        self.build_menu(self.itemAt(pos)).exec(self.viewport().mapToGlobal(pos))
