"""État unique du catalogue : filtres, sélection, zoom, dossier, tag ; requêtes hors thread UI.

Navigation EXCLUSIVE : une seule entrée du panneau gauche est active. Un filtre de tag (tag, famille, « Sans tag »,
« À valider ») s'applique toujours à TOUS les motifs (portée « tous », aucun dossier) ; choisir une portée
(bibliothèque, dossier) efface le filtre de tag.
Deux autres entrées de navigation, exclusives elles aussi : une collection (`set_collection`) et « motifs comme X »
(`set_similar`, ordre de la grille = classement de similarité). Elles occupent la portée (SCOPE_COLLECTION /
SCOPE_SIMILAR : aucune entrée de la bibliothèque ni aucun dossier n'est alors sélectionné) ; choisir une portée, un
dossier ou un tag les efface."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PySide6.QtCore import QObject, QTimer, Signal

from core.models import Dossier, Filtres, Motif
from core.repos import MotifRepo, TagRepo, TRIS

PAGE = 300                    # motifs chargés par requête (fetchMore)
RECENT_LIMIT = 200
DEBOUNCE_MS = 200
KEY_ZOOM = "grid_zoom"
KEY_SORT = "grid_sort"                              # "mode" croissant, "mode:desc" décroissant
DEFAULT_SORT = ("titre", False)
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 96, 360, 160     # côté de vignette (px), zoom continu
ZOOM_STEP = 1.18                                    # un cran (Cmd +/-, Cmd-molette)
LEGACY_ZOOM = (96, 128, 160, 200, 256, 320)         # anciens réglages : index 0 à 5
TAG_ALL, TAG_NONE = "all", "none"
# Filtre de durée de broderie : code -> (minutes min exclues, minutes max incluses), arrondies comme l'affichage
DUREES = {"le15": (None, 15), "le30": (None, 30), "le60": (None, 60), "gt60": (60, None)}
TAG_PENDING = "pending"                             # motifs ayant au moins un tag automatique non confirmé
TAG_IMPORTED = "imported"                           # « Modèles importés » : provenance Explorer, NAS ou import
TAG_EMPTY = "empty"                                 # vignettes vides (peu de points), retirées des autres vues
TAG_FAMILY = "family"                               # ("family", id) : AU MOINS un tag de la famille ; id None : sans famille


def family_filter(family_id: int | None) -> tuple:
    return (TAG_FAMILY, family_id)


def is_family_filter(value: object) -> bool:
    return isinstance(value, tuple) and len(value) == 2 and value[0] == TAG_FAMILY


def is_classify_filter(value: object) -> bool:
    """Entrées de classement : « Sans tag » et « À valider »."""
    return value in (TAG_NONE, TAG_PENDING)


SCOPE_ALL, SCOPE_FAVORITES, SCOPE_RECENT, SCOPE_FOLDER = "all", "favorites", "recent", "folder"
SCOPE_ALERTS, SCOPE_CONVERT = "alerts", "to_convert"      # unités en alerte / sans aucun EXP (core.alerts)
SCOPE_FIX = "fix"                                         # motifs hors cadre, corrigés ou non (core.corrections)
SCOPE_SPOOLS = "spools"                                   # gestionnaire de bobines (page centrale, pas une requête)
SCOPE_COLLECTION, SCOPE_SIMILAR = "collection", "similar"   # collection / projet ; « motifs comme X » (portées de navigation)
SCOPE_ATELIER = "atelier"                              # éditeur de broderie (page centrale)
SCOPE_KEYFILES = "key_files"                              # « Relais Wi-Fi USB » : contenu de la clé (page centrale)


@dataclass(frozen=True)
class QueryResult:
    serial: int
    motifs: list[Motif]
    total: int
    type_counts: dict[str, int]
    offset: int = 0
    keep: bool = False


class CatalogueState(QObject):
    reset = Signal(object)              # QueryResult : nouveau jeu de résultats (page 0)
    appended = Signal(object)           # QueryResult : page suivante
    patched = Signal(object)            # list[Motif] : mode Explore, lignes mises à jour sur place (sans recharger le modèle)
    query_started = Signal()
    query_failed = Signal(str)
    filters_changed = Signal()          # un critère a changé (avant débounce)
    scope_changed = Signal()            # dossier / portée / dossiers (⌘-clic)
    tag_filter_changed = Signal()
    collections_changed = Signal()      # collections créées / renommées / supprimées / contenu modifié (panneau à rafraîchir)
    collection_changed = Signal()       # collection active ou « motifs comme X » posé / retiré par set_* (sinon : scope_changed)
    selection_changed = Signal(list)    # ids sélectionnés, dans l'ordre
    zoom_changed = Signal(int)
    sort_changed = Signal()             # tri choisi par l'utilisateur (la grille est rechargée)
    tags_changed = Signal()             # CRUD tags ou affectations
    data_changed = Signal()             # motifs modifiés (favori, notes, couleurs)
    art_changed = Signal()              # couleurs modifiées : vignettes à redessiner
    orientation_changed = Signal(list)  # ids de cartes dont l'orientation a changé : vignettes à pivoter sur place

    def __init__(self, ctx, debounce_ms: int = DEBOUNCE_MS, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.titre = ""
        self.texte = ""
        self.types: tuple[str, ...] = ()
        self.favoris = False
        self.scope = SCOPE_ALL
        self.selected_dir: Dossier | None = None
        self.multi_dirs: tuple[Dossier, ...] = ()
        self.duree = ""                             # filtre de durée : "" | clé de DUREES
        self.tag_filter: object = TAG_ALL           # TAG_ALL | TAG_NONE | TAG_PENDING | id de tag | ('family', id)
        self.collection: int | None = None          # id de la collection ouverte (portée SCOPE_COLLECTION)
        self.similar_to: int | None = None          # motif de référence de « motifs comme X » (portée SCOPE_SIMILAR)
        self.similar_ids: tuple[int, ...] = ()      # unités classées, la plus proche d'abord
        self.similar_title = ""
        self._selection: list[int] = []
        self.explore = False                        # mode « Explore » : la grille montre des résultats externes (ids < 0)
        self._zoom = self._saved_zoom(ctx.settings.get(KEY_ZOOM, ZOOM_DEFAULT))
        self._sort = self._saved_sort(ctx.settings.get(KEY_SORT, ""))
        self._zoom_save = QTimer(self)          # le pincement émet beaucoup : une seule écriture à la fin
        self._zoom_save.setSingleShot(True)
        self._zoom_save.setInterval(250)
        self._zoom_save.timeout.connect(self.flush_zoom)
        self.total = 0
        self.loaded = 0
        self.type_counts: dict[str, int] = {}
        self._serial = 0
        self._more_pending = False
        self._on_all = None
        self.query_pending = False
        self.queries_run = 0
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(debounce_ms)
        self.debounce.timeout.connect(self.reload)
        sig = getattr(ctx, "orientation_changed", None)
        if sig is not None:
            sig.connect(self.orientation_changed)       # relais : les vues ne connaissent que l'état

    # --- dépôts (suivent un changement de base) --------------------------------------------
    @property
    def motifs(self) -> MotifRepo:
        return MotifRepo(self._ctx.db)

    @property
    def tags(self) -> TagRepo:
        return TagRepo(self._ctx.db)

    # --- critères ---------------------------------------------------------------------------
    def build_filtres(self) -> Filtres:
        if self.multi_dirs:
            dirs = self.multi_dirs
        elif self.scope == SCOPE_FOLDER and self.selected_dir is not None:
            dirs = (self.selected_dir,)
        else:
            dirs = ()
        tid = self.tag_filter
        dmin, dmax = DUREES.get(self.duree, (None, None))
        return Filtres(titre=self.titre, types=self.types, texte=self.texte, dossiers=dirs,
                       duree_min_min=dmin, duree_max_min=dmax,
                       tags_tous=(tid,) if isinstance(tid, int) else (),
                       tags_un=self._family_tag_ids(tid[1]) if is_family_filter(tid) else (),
                       sans_tag=tid == TAG_NONE, a_valider=tid == TAG_PENDING, importes=tid == TAG_IMPORTED, seulement_vides=tid == TAG_EMPTY,
                       favoris=self.favoris or self.scope == SCOPE_FAVORITES,
                       alerts_only=self.scope == SCOPE_ALERTS, to_convert=self.scope == SCOPE_CONVERT,
                       fix_only=self.scope == SCOPE_FIX,
                       collection_id=self.collection if self.scope == SCOPE_COLLECTION else None,
                       only_ids=(self.similar_ids or (-1,)) if self.scope == SCOPE_SIMILAR else (),   # (-1,) : rien
                       inclure_illisibles=False)

    def _family_tag_ids(self, family_id: int | None) -> tuple[int, ...]:
        """Tags d'une famille ; (-1,) si elle est vide : le filtre ne doit alors rien afficher."""
        rows = self._ctx.db.connection().execute("SELECT id FROM tag WHERE family_id IS ?", (family_id,)).fetchall()
        return tuple(r[0] for r in rows) or (-1,)

    @property
    def has_filters(self) -> bool:
        return bool(self.titre.strip() or self.texte.strip() or self.types or self.favoris or self.duree
                    or self.tag_filter != TAG_ALL)

    def set_titre(self, v: str) -> None:
        if v != self.titre:
            self.titre = v
            self._changed()

    def set_texte(self, v: str) -> None:
        if v != self.texte:
            self.texte = v
            self._changed()

    def set_types(self, types: Iterable[str]) -> None:
        t = tuple(types)
        if t != self.types:
            self.types = t
            self._changed()

    def set_duree(self, code: str) -> None:
        code = code if code in DUREES else ""
        if code != self.duree:
            self.duree = code
            self._changed()

    def set_favoris(self, on: bool) -> None:
        if on != self.favoris:
            self.favoris = on
            self._changed()

    def set_tag_filter(self, value: object) -> None:
        """Filtre de tag. Un filtre actif remplace la portée : « tous les motifs », sans dossier (navigation exclusive)."""
        if value == self.tag_filter:
            return
        self.tag_filter = value
        scope_moved = False
        if value != TAG_ALL and (self.scope, self.selected_dir, self.multi_dirs) != (SCOPE_ALL, None, ()):
            self.scope, self.selected_dir, self.multi_dirs = SCOPE_ALL, None, ()
            self._drop_nav_fields()
            scope_moved = True
        self.tag_filter_changed.emit()
        if scope_moved:
            self.scope_changed.emit()
        self._changed()

    def _drop_tag_filter(self) -> bool:
        had = self.tag_filter != TAG_ALL
        self.tag_filter = TAG_ALL
        return had

    def _drop_nav_fields(self) -> None:
        self.collection = self.similar_to = None
        self.similar_ids, self.similar_title = (), ""

    def _enter_nav(self, scope: str, collection: int | None = None, similar: tuple | None = None) -> None:
        """Entre dans une collection ou un « motifs comme X » : remplace tag, dossiers et portée (navigation exclusive)."""
        had_tag = self._drop_tag_filter()
        self.selected_dir, self.multi_dirs, self.scope = None, (), scope
        self._drop_nav_fields()
        self.collection = collection
        if similar is not None:
            self.similar_to, self.similar_ids, self.similar_title = similar
        if had_tag:
            self.tag_filter_changed.emit()
        self.scope_changed.emit()
        self.collection_changed.emit()
        self._changed()

    def set_collection(self, collection_id: int | None) -> None:
        """Affiche une collection / un projet ; None : retour à « Tous les motifs » si une collection est ouverte."""
        if collection_id is None:
            if self.scope == SCOPE_COLLECTION:
                self.set_scope(SCOPE_ALL)
        elif (self.scope, self.collection) != (SCOPE_COLLECTION, collection_id) or self.tag_filter != TAG_ALL:
            self._enter_nav(SCOPE_COLLECTION, collection=collection_id)

    def collection_title(self) -> str:
        r = self._ctx.db.connection().execute("SELECT name FROM collection WHERE id=?", (self.collection,)).fetchone()
        return r["name"] if r else ""

    def set_similar(self, pattern_id: int, ids: Iterable[int], title: str = "") -> None:
        """« Motifs comme X » : ces unités seulement, dans l'ordre donné (jusqu'à PAGE : une seule page est triée)."""
        self._enter_nav(SCOPE_SIMILAR, similar=(pattern_id, tuple(dict.fromkeys(ids)), title))

    def clear_similar(self) -> None:
        if self.scope == SCOPE_SIMILAR:
            self.set_scope(SCOPE_ALL)

    def set_scope(self, kind: str, folder: Dossier | None = None) -> None:
        """Choisir une portée efface le filtre de tag, même si la portée est inchangée (clic sur « Tous les motifs »)."""
        had_tag = self._drop_tag_filter()
        if kind not in (SCOPE_COLLECTION, SCOPE_SIMILAR):
            self._drop_nav_fields()
        moved = (kind, folder) != (self.scope, self.selected_dir)
        if moved:
            self.scope, self.selected_dir = kind, folder
        if had_tag:
            self.tag_filter_changed.emit()
        if moved:
            self.scope_changed.emit()
        if moved or had_tag:
            self._changed()

    def set_multi_dirs(self, dirs: Iterable[Dossier]) -> None:
        d = tuple(dirs)
        had_tag = self._drop_tag_filter() if d else False
        if d != self.multi_dirs:
            self.multi_dirs = d
            if had_tag:
                self.tag_filter_changed.emit()
            self.scope_changed.emit()
            self._changed()
        elif had_tag:
            self.tag_filter_changed.emit()
            self._changed()

    def clear_filters(self) -> None:
        """Remet à zéro les filtres du panneau central et le filtre de tag (pas la portée)."""
        self.titre = self.texte = ""
        self.types = ()
        self.favoris = False
        self.duree = ""
        had_tag = self.tag_filter != TAG_ALL
        self.tag_filter = TAG_ALL
        if had_tag:
            self.tag_filter_changed.emit()
        self.filters_changed.emit()
        self.reload()

    def _changed(self) -> None:
        self.filters_changed.emit()
        self.debounce.start()

    # --- sélection --------------------------------------------------------------------------
    @property
    def selection(self) -> list[int]:
        return list(self._selection)

    @property
    def real_selection(self) -> list[int]:
        """Sélection sans les résultats du mode Explore (ids négatifs, absents de la base)."""
        return [i for i in self._selection if i > 0]

    def set_selection(self, ids: Iterable[int]) -> None:
        new = list(dict.fromkeys(ids))
        if new != self._selection:
            self._selection = new
            self.selection_changed.emit(list(new))

    # --- zoom -------------------------------------------------------------------------------
    @property
    def zoom(self) -> int:
        return self._zoom

    @staticmethod
    def _saved_zoom(z) -> int:
        if not isinstance(z, int) or isinstance(z, bool):
            return ZOOM_DEFAULT
        if 0 <= z < len(LEGACY_ZOOM):
            return LEGACY_ZOOM[z]
        return max(ZOOM_MIN, min(ZOOM_MAX, z))

    @property
    def tile_size(self) -> int:
        return self._zoom

    def set_zoom(self, px: float) -> None:
        z = max(ZOOM_MIN, min(ZOOM_MAX, round(px)))
        if z != self._zoom:
            self._zoom = z
            self._zoom_save.start()
            self.zoom_changed.emit(z)

    def zoom_by(self, steps: float) -> None:
        self.set_zoom(self._zoom * ZOOM_STEP ** steps)

    def flush_zoom(self) -> None:
        self._zoom_save.stop()
        self._ctx.settings.set(KEY_ZOOM, self._zoom)

    # --- requêtes ---------------------------------------------------------------------------
    @staticmethod
    def _saved_sort(raw) -> tuple[str, bool]:
        mode, _, d = str(raw).partition(":")
        return (mode, d == "desc") if mode in TRIS else DEFAULT_SORT

    @property
    def sort(self) -> tuple[str, bool]:
        return self._sort

    @property
    def sort_locked(self) -> bool:
        """Récents (ajout décroissant) et « motifs comme X » (similarité) gardent leur ordre propre."""
        return self.scope in (SCOPE_RECENT, SCOPE_SIMILAR)

    def set_sort(self, mode: str, desc: bool = False) -> None:
        if mode not in TRIS or (mode, desc) == self._sort:
            return
        self._sort = (mode, desc)
        self._ctx.settings.set(KEY_SORT, mode + (":desc" if desc else ""))
        self.sort_changed.emit()
        self.reload()

    def _order(self) -> tuple[str, bool]:
        return ("ajout", True) if self.scope == SCOPE_RECENT else self._sort

    def set_explore(self, on: bool) -> None:
        """Entre dans le mode Explore (grille vidée, les requêtes de la bibliothèque sont suspendues) ou en sort
        (la requête normale est relancée)."""
        if on == self.explore:
            return
        self.explore = on
        if on:
            self.show_rows([])
        else:
            self.reload()

    def show_rows(self, rows: list[Motif]) -> None:
        """Mode Explore : remplace le contenu de la grille par ces lignes synthétiques (une seule page)."""
        self.debounce.stop()
        self._serial += 1
        self._more_pending = False
        self.query_pending = False
        self.total = self.loaded = len(rows)
        self.type_counts = {}
        self.reset.emit(QueryResult(self._serial, list(rows), len(rows), {}))

    def patch_rows(self, rows: list[Motif]) -> None:
        """Mode Explore, recherche en flux : remplace les lignes qui changent et ajoute / retire celles du bout (pas de reset)."""
        self.total = self.loaded = len(rows)
        self.patched.emit(list(rows))

    def reload(self, keep: bool = False) -> None:
        """(Ré)exécute la requête de la page 0 ; les réponses périmées sont ignorées."""
        self.debounce.stop()
        if self.explore:                                # la grille montre des résultats externes : base non requise
            return
        self._serial += 1
        serial = self._serial
        limit = max(PAGE, self.loaded) if keep else PAGE
        self._more_pending = False
        self._on_all = None
        f, (tri, desc) = self.build_filtres(), self._order()
        cap = RECENT_LIMIT if self.scope == SCOPE_RECENT else None
        db = self._ctx.db
        rank = {i: n for n, i in enumerate(self.similar_ids)} if self.scope == SCOPE_SIMILAR else {}
        self.queries_run += 1
        self.query_pending = True
        self.query_started.emit()

        def job(ctx) -> QueryResult:
            repo = MotifRepo(db)
            total = repo.count(f)
            counts = repo.counts_by_type(f)
            if cap is not None:
                total = min(total, cap)
            rows = repo.query(f, tri, 0, min(limit, total), desc) if total else []
            if rank:
                rows.sort(key=lambda m: rank.get(m.id, len(rank)))
            return QueryResult(serial, rows, total, counts, 0, keep)

        self._ctx.runner.submit(job, key="catalogue-query", on_result=self._on_reset,
                                on_error=self.query_failed.emit)

    def _on_reset(self, res: QueryResult) -> None:
        if res.serial != self._serial:
            return
        self.query_pending = False
        self.total, self.loaded, self.type_counts = res.total, len(res.motifs), res.type_counts
        self.reset.emit(res)

    @property
    def can_fetch_more(self) -> bool:
        return self.loaded < self.total and not self._more_pending

    def fetch_more(self) -> None:
        if not self.can_fetch_more:
            return
        self._more_pending = True
        serial, offset = self._serial, self.loaded
        f, (tri, desc) = self.build_filtres(), self._order()
        total, db = self.total, self._ctx.db

        def job(ctx) -> QueryResult:
            rows = MotifRepo(db).query(f, tri, offset, min(PAGE, total - offset), desc)
            return QueryResult(serial, rows, total, {}, offset)

        self._ctx.runner.submit(job, key="catalogue-page", on_result=self._on_page,
                                on_error=lambda m: self._page_failed(m))

    def load_all(self, done) -> None:
        """Charge toutes les pages restantes puis appelle `done()` (sélectionner tout, export)."""
        self._on_all = done
        if self.loaded >= self.total and not self._more_pending:
            self._finish_all()
        else:
            self.fetch_more()

    def _finish_all(self) -> None:
        cb, self._on_all = self._on_all, None
        if cb:
            cb()

    def _page_failed(self, msg: str) -> None:
        self._more_pending = False
        self.query_failed.emit(msg)

    def _on_page(self, res: QueryResult) -> None:
        self._more_pending = False
        if res.serial != self._serial or res.offset != self.loaded:
            return
        self.loaded += len(res.motifs)
        if not res.motifs:
            self.total = self.loaded
        self.appended.emit(res)
        if self._on_all is not None:
            if self.loaded >= self.total:
                self._finish_all()
            else:
                self.fetch_more()

    # --- écritures (courtes, thread UI) ---------------------------------------------------
    def set_favorite(self, ids: Iterable[int], value: bool) -> None:
        self.motifs.set_favorite(list(ids), value)
        self.data_changed.emit()
        self.reload(keep=True)

    def notify_collections(self) -> None:
        """Collection modifiée : panneau rafraîchi ; la grille est rechargée si une collection est ouverte."""
        self.collections_changed.emit()
        if self.scope == SCOPE_COLLECTION:
            self.reload(keep=True)

    def notify_tags(self) -> None:
        self.tags_changed.emit()
        self.reload(keep=True)
