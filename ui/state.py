"""État unique du catalogue : filtres, sélection, zoom, dossier, tag ; requêtes hors thread UI.

Navigation EXCLUSIVE : une seule entrée du panneau gauche est active. Un filtre de tag (tag, famille, « Sans tag »,
« À valider ») s'applique toujours à TOUS les motifs (portée « tous », aucun dossier) ; choisir une portée
(bibliothèque, dossier) efface le filtre de tag."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from PySide6.QtCore import QObject, QTimer, Signal

from core.models import Dossier, Filtres, Motif
from core.repos import MotifRepo, TagRepo

PAGE = 300                    # motifs chargés par requête (fetchMore)
RECENT_LIMIT = 200
DEBOUNCE_MS = 200
KEY_ZOOM = "grid_zoom"
ZOOM_MIN, ZOOM_MAX, ZOOM_DEFAULT = 96, 360, 160     # côté de vignette (px), zoom continu
ZOOM_STEP = 1.18                                    # un cran (Cmd +/-, Cmd-molette)
LEGACY_ZOOM = (96, 128, 160, 200, 256, 320)         # anciens réglages : index 0 à 5
TAG_ALL, TAG_NONE = "all", "none"
TAG_PENDING = "pending"                             # motifs ayant au moins un tag automatique non confirmé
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
    query_started = Signal()
    query_failed = Signal(str)
    filters_changed = Signal()          # un critère a changé (avant débounce)
    scope_changed = Signal()            # dossier / portée / dossiers (⌘-clic)
    tag_filter_changed = Signal()
    selection_changed = Signal(list)    # ids sélectionnés, dans l'ordre
    zoom_changed = Signal(int)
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
        self.tag_filter: object = TAG_ALL           # TAG_ALL | TAG_NONE | TAG_PENDING | id de tag | ('family', id)
        self._selection: list[int] = []
        self._zoom = self._saved_zoom(ctx.settings.get(KEY_ZOOM, ZOOM_DEFAULT))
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
        return Filtres(titre=self.titre, types=self.types, texte=self.texte, dossiers=dirs,
                       tags_tous=(tid,) if isinstance(tid, int) else (),
                       tags_un=self._family_tag_ids(tid[1]) if is_family_filter(tid) else (),
                       sans_tag=tid == TAG_NONE, a_valider=tid == TAG_PENDING,
                       favoris=self.favoris or self.scope == SCOPE_FAVORITES,
                       alerts_only=self.scope == SCOPE_ALERTS, to_convert=self.scope == SCOPE_CONVERT,
                       fix_only=self.scope == SCOPE_FIX,
                       inclure_illisibles=False)

    def _family_tag_ids(self, family_id: int | None) -> tuple[int, ...]:
        """Tags d'une famille ; (-1,) si elle est vide : le filtre ne doit alors rien afficher."""
        rows = self._ctx.db.connection().execute("SELECT id FROM tag WHERE family_id IS ?", (family_id,)).fetchall()
        return tuple(r[0] for r in rows) or (-1,)

    @property
    def has_filters(self) -> bool:
        return bool(self.titre.strip() or self.texte.strip() or self.types or self.favoris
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
            scope_moved = True
        self.tag_filter_changed.emit()
        if scope_moved:
            self.scope_changed.emit()
        self._changed()

    def _drop_tag_filter(self) -> bool:
        had = self.tag_filter != TAG_ALL
        self.tag_filter = TAG_ALL
        return had

    def set_scope(self, kind: str, folder: Dossier | None = None) -> None:
        """Choisir une portée efface le filtre de tag, même si la portée est inchangée (clic sur « Tous les motifs »)."""
        had_tag = self._drop_tag_filter()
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
    def _order(self) -> tuple[str, bool]:
        return ("ajout", True) if self.scope == SCOPE_RECENT else ("titre", False)

    def reload(self, keep: bool = False) -> None:
        """(Ré)exécute la requête de la page 0 ; les réponses périmées sont ignorées."""
        self.debounce.stop()
        self._serial += 1
        serial = self._serial
        limit = max(PAGE, self.loaded) if keep else PAGE
        self._more_pending = False
        self._on_all = None
        f, (tri, desc) = self.build_filtres(), self._order()
        cap = RECENT_LIMIT if self.scope == SCOPE_RECENT else None
        db = self._ctx.db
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

    def notify_tags(self) -> None:
        self.tags_changed.emit()
        self.reload(keep=True)
