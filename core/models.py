"""Modèles de données du catalogue (dataclasses, sans Qt)."""
from __future__ import annotations

from dataclasses import dataclass, field

from core.formats.design import UNRELIABLE_ORIGINS


@dataclass(frozen=True)
class Tag:
    id: int
    name: str
    color: str | None = None        # « #RRGGBB » ou None
    count: int = 0                  # nombre de motifs (0 hors `TagRepo.list`)
    family_id: int | None = None    # famille d'étiquettes (None : sans famille)
    label_fr: str | None = None     # libellé français (None : absent) ; voir `tag_names.label`
    label_en: str | None = None


@dataclass(frozen=True)
class CheminMotif:
    """Un emplacement d'un motif (un même contenu peut exister à plusieurs endroits)."""
    folder_id: int
    rel_path: str
    abs_path: str
    missing: bool = False


@dataclass(frozen=True)
class CouleurFil:
    idx: int                        # index du bloc de couleur (blocs vides inclus)
    rgb: int
    name: str | None = None
    brand: str | None = None        # nuancier ; affichage « — » si None (`nuancier`)
    ref: str | None = None
    origin: str = "default"         # manual, inf, edr, col, vp3, pes, jef, hus, …, default
    stitches: int | None = None

    @property
    def nuancier(self) -> str:
        return self.brand or "—"

    @property
    def hex(self) -> str:
        return f"#{self.rgb & 0xFFFFFF:06X}"

    @property
    def manual(self) -> bool:
        return self.origin == "manual"

    @property
    def reliable(self) -> bool:
        return self.origin not in UNRELIABLE_ORIGINS


@dataclass(frozen=True)
class Dossier:
    """Dossier du catalogue : source + chemin relatif POSIX (« » = racine de la source)."""
    source_id: int
    rel: str = ""

    @property
    def name(self) -> str:
        return self.rel.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Motif:
    id: int
    sha256: str
    title: str
    format: str
    favorite: bool = False
    notes: str = ""
    stitch_count: int | None = None
    jump_count: int | None = None
    trim_count: int | None = None
    color_changes: int | None = None
    color_count: int | None = None
    weighted_stitches: float | None = None   # points équivalents (temps de broderie, design_check)
    width_mm: float | None = None
    height_mm: float | None = None
    parse_error: str | None = None
    parse_warning: str | None = None
    analyzed_version: int = 0
    created_at: str = ""
    paths: tuple[CheminMotif, ...] = ()
    tags: tuple[Tag, ...] = ()
    lead_id: int | None = None              # chef de la carte (None : ce motif est le chef)
    preview_id: int | None = None           # variante fournissant l'aperçu (None : ce motif)
    preview_image: str | None = None        # image compagnon servant d'aperçu (chemin absolu)
    formats: tuple[str, ...] = ()           # formats de la carte, le sien d'abord
    file_size: int | None = None            # octets (premier emplacement présent)
    inf_status: str | None = None           # pire état .INF de la carte : ok | partial | invalid ; None = aucun .inf
    # Famille de tailles (migration 007) : renseigné sur la représentante d'une famille seulement.
    family_id: int | None = None            # id de la représentante (None : hors famille)
    size_label: str | None = None           # taille de CETTE carte (« 6X10 »)
    size_labels: tuple[str, ...] = ()       # toutes les tailles de la famille, par aire croissante
    unit_formats: tuple[str, ...] = ()      # union des formats de la famille (EXP d'abord) ; () hors famille
    exp_twin_path: str | None = None        # unité sans EXP propre : .exp homonyme présent ailleurs (chemin absolu)
    alerts: tuple = ()                      # core.alerts.Alert de l'unité (représentante seulement) ; recalculées
    quarter_turns: int = 0                  # orientation mémorisée (quarts de tour horaires, 0..3) : affichage seulement
    match_kind: str = "text"                # recherche générale : 'text' (nom/notes/tags) | 'vision' (empreinte visuelle)
    match_score: float | None = None        # cosinus image/libellé d'un résultat 'vision' (None pour 'text')

    @property
    def n_sizes(self) -> int:
        """Nombre de tailles de l'unité de grille (1 hors famille)."""
        return max(1, len(self.size_labels))

    @property
    def unit_has_exp(self) -> bool:
        """Un EXP existe quelque part dans l'unité (famille entière si elle existe), ou un jumeau .exp homonyme."""
        return "exp" in self.unit_formats or self.has_exp or self.exp_twin_path is not None

    @property
    def analyzed(self) -> bool:
        return self.analyzed_version > 0

    @property
    def previewable(self) -> bool:
        return self.format != "vip" and self.parse_error is None

    @property
    def showable(self) -> bool:
        """La carte a un aperçu : le sien ou celui d'une de ses variantes."""
        return self.previewable or self.preview_id is not None or self.preview_image is not None

    @property
    def has_exp(self) -> bool:
        """Un EXP existe dans la carte : seul format accepté par la clé."""
        return self.format == "exp" or "exp" in self.formats


@dataclass(frozen=True)
class Filtres:
    """Critères combinés en ET. Un critère vide est ignoré."""
    titre: str = ""                         # sous-chaîne du titre
    types: tuple[str, ...] = ()             # formats (« jef », « pes »…), OU entre eux
    texte: str = ""                         # mots (ET) dans notes + titre + nom de fichier + tags
    dossiers: tuple[Dossier, ...] = ()      # récursif ; OU entre eux
    tags_tous: tuple[int, ...] = ()         # le motif porte TOUS ces tags
    tags_un: tuple[int, ...] = ()           # le motif porte AU MOINS un de ces tags
    sans_tag: bool = False                  # le motif n'a aucun tag
    a_valider: bool = False                 # le motif porte au moins un tag automatique non confirmé
    importes: bool = False                  # une variante vient de l'Explorer, du NAS ou d'un import (pattern_origin)
    favoris: bool = False
    duree_max_min: int | None = None        # durée de broderie estimée (minutes arrondies) ≤ N
    duree_min_min: int | None = None        # durée de broderie estimée (minutes arrondies) > N
    seulement_vides: bool = False           # unités vides (< EMPTY_MAX points) : seules affichées ; sinon toujours masquées
    alerts_only: bool = False               # unités en alerte (core.alerts)
    to_convert: bool = False                # unités sans aucune variante EXP présente
    fix_only: bool = False                  # unités hors cadre, corrigées ou non (section « Corrections »)
    collection_id: int | None = None        # unités de cette collection / ce projet
    work_queue_only: bool = False           # unités de la file de travail
    only_ids: tuple[int, ...] = ()          # ces unités seulement (ids d'unité, ordre libre)
    inclure_manquants: bool = False         # motifs dont tous les fichiers ont disparu
    inclure_illisibles: bool = True         # False : masque les cartes dont aucune variante n'est lisible
    extra: dict = field(default_factory=dict, compare=False)
