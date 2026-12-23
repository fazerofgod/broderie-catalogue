"""Paramètres et modèle vectoriel du numériseur (sans Qt). Unités : mm, coordonnées de conception (Y vers le bas)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from core.atelier.digitize.swatches import SWATCHES

Pt = tuple[float, float]
Cubic = tuple[Pt, Pt, Pt, Pt]


@dataclass
class DigitizeParams:
    colors: int = 6               # taille de la palette après quantification (2..16)
    min_area_mm2: float = 2.0     # régions plus petites : supprimées ou fusionnées
    smoothing: float = 0.6        # 0..1 -> tolérance RDP / erreur d'ajustement des courbes
    width_mm: float = 100.0       # largeur cible du motif (la hauteur suit le ratio)
    fill_angle: float = 45.0      # degrés
    density_mm: float = 0.4       # écart entre rangées du tatami
    stitch_mm: float = 3.0        # longueur max d'un point (remplissage et contour)
    underlay: bool = True         # sous-couche perpendiculaire clairsemée
    pull_comp_mm: float = 0.2     # rallonge des rangées de chaque côté
    outline: bool = True          # contour au point droit par région
    ignore_background: bool = True  # ignore la couleur dominante du bord (et les pixels transparents)
    kind: str = "fill"            # type de point ZigZag (voir KINDS)
    stitch: dict = field(default_factory=dict)  # réglages modifiés par l'utilisateur : {jeton ZigZag: valeur}

    def __post_init__(self) -> None:
        # projet abîmé ou ancien : jamais sous les minimums de l'interface (division par zéro, rangées sans fin)
        self.width_mm = max(float(self.width_mm), 1.0)
        self.density_mm = max(float(self.density_mm), 0.1)
        self.stitch_mm = max(float(self.stitch_mm), 0.5)


@dataclass(frozen=True)
class Param:
    """Réglage d'un type de point ; `token` est le jeton ZigZag (a, s, l, pc, ul, r, w, cell, spiral)."""
    token: str
    label_fr: str
    default: float | str
    lo: float = 0.0
    hi: float = 0.0
    step: float = 0.0
    unit: str = ""
    choices: tuple | None = None  # (valeur, libellé) ; pour `spiral`, valeur 0/1 (anneaux / spirale)


_STYLE = Param("spiral", "Style", 0, choices=((0, "Anneaux"), (1, "Spirale")))

# Ordre d'affichage ; noms exacts du parseur ZigZag. Défauts = tissu « standard ».
KINDS = ("fill", "satin", "run", "contour", "blanket", "applique", "meander", "ripple", "cross", "tartan", "motif")
# Types affichés dans la section Point mais pas encore générables : jamais dans KINDS (moteur, fichiers, menus).
DISPLAY_ONLY = ("couching", "manual")
TILE_KINDS = ("fill", "satin", "run", "contour", "ripple", "blanket", "applique", "meander", "cross", "tartan", "motif", *DISPLAY_ONLY)
UNAVAILABLE: dict[str, str] = {k: "Pas encore disponible" for k in DISPLAY_ONLY}   # type -> raison

KIND_PARAMS: dict[str, list[Param]] = {
    "fill": [Param("a", "Angle", 0, -90, 90, 1, "°"), Param("s", "Espacement", 0.25, 0.15, 0.8, 0.05, "mm"),
             Param("l", "Longueur de point", 3.0, 1.5, 7, 0.5, "mm"), Param("pc", "Compensation", 0.2, 0, 0.6, 0.05, "mm")],
    "satin": [Param("s", "Densité", 0.4, 0.2, 1.0, 0.05, "mm"), Param("pc", "Compensation", 0.15, 0, 0.6, 0.05, "mm"),
              Param("ul", "Sous-couche", "center", choices=(("none", "Aucune"), ("center", "Centre"),
                                                            ("contour", "Contour"), ("zigzag", "Zigzag")))],
    "run": [Param("l", "Longueur de point", 2.5, 1, 5, 0.5, "mm"),
            Param("r", "Passages", 1, choices=((1, "Simple"), (3, "Triple")))],
    "contour": [_STYLE, Param("s", "Espacement", 0.45, 0.25, 1.5, 0.05, "mm"), Param("l", "Longueur de point", 2.5, 1, 5, 0.5, "mm")],
    "blanket": [Param("s", "Espacement", 2.5, 1, 6, 0.5, "mm"), Param("w", "Dents", 2.5, 0.8, 6, 0.1, "mm")],
    "applique": [Param("w", "Couverture", 3.0, 1.5, 6, 0.1, "mm"), Param("s", "Densité", 0.4, 0.2, 1.0, 0.05, "mm")],
    "meander": [Param("s", "Espacement", 3.0, 1, 8, 0.5, "mm")],
    "ripple": [_STYLE, Param("s", "Espacement", 2.5, 0.5, 6, 0.5, "mm"), Param("l", "Longueur de point", 2.5, 1, 5, 0.5, "mm")],
    "cross": [Param("cell", "Cellule", 2.5, 1, 8, 0.5, "mm")],
    "tartan": [Param("a", "Angle", 0, -90, 90, 1, "°"), Param("s", "Espacement", 0.25, 0.25, 6, 0.25, "mm")],
    # remplissage à motif : copies du motif chaînées en rangées, au point droit (Pattern Fill de ZigZag)
    "motif": [Param("motif", "Motif répété", SWATCHES[0][0], choices=SWATCHES),
              Param("layout", "Disposition", "brick", choices=(("grid", "Grille"), ("brick", "Briques"), ("brickcol", "Briques en colonnes"),
                                                               ("hex", "Hexagones"), ("hexcol", "Hexagones en colonnes")))],
}

# Seul le remplissage reçoit les réglages globaux (boîtes d'import et de lettrage) : jeton ZigZag -> champ de DigitizeParams.
FILL_GLOBALS = {"a": "fill_angle", "s": "density_mm", "l": "stitch_mm", "pc": "pull_comp_mm"}


def default_of(params: DigitizeParams, p: Param):
    """Valeur réellement envoyée à ZigZag quand le jeton n'est pas modifié (affichage et comparaison des réglages)."""
    return getattr(params, FILL_GLOBALS[p.token]) if params.kind == "fill" and p.token in FILL_GLOBALS else p.default


@dataclass
class Region:
    """Une forme colorée : contour extérieur en premier, puis les trous."""
    rgb: int
    contours: list[list[Pt]]
    beziers: list[list[Cubic]]


@dataclass
class VectorSource:
    """Stocké dans StitchObject.source ; sert au bouton « Convertir »."""
    image_path: str
    params: DigitizeParams
    regions: list[Region]


@dataclass
class LetteringSource:
    """Stocké dans StitchObject.source : texte, police et contours (mm, centrés, Y vers le bas) pour réouvrir le lettrage."""
    text: str
    font: str
    height_mm: float              # hauteur des capitales
    align: str                    # "left" | "center" | "right"
    arc_mm: float                 # rayon de l'arc, 0 = ligne droite
    rgb: int
    params: DigitizeParams
    rings: list[list[Pt]]         # contours de toutes les lettres, règle pair-impair


class OpenRing(list):
    """Polyligne ouverte (trait) : même type qu'un contour, mais écrit sans `Z` et jamais remplie."""


def _bbox(pts: list[Pt]) -> tuple[float, float, float, float]:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def flatten_open(b: list[Cubic], tol: float) -> list[Pt]:
    """Polyligne d'une suite de cubiques, point final compris, pas ~ `tol` mm."""
    out: list[Pt] = []
    for p0, p1, p2, p3 in b:
        n = max(2, math.ceil((math.dist(p0, p1) + math.dist(p1, p2) + math.dist(p2, p3)) / tol))
        for i in range(n):
            u = i / n
            a, c, d, e = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3
            out.append((a * p0[0] + c * p1[0] + d * p2[0] + e * p3[0], a * p0[1] + c * p1[1] + d * p2[1] + e * p3[1]))
    if b:
        out.append(tuple(b[-1][3]))
    return out


@dataclass
class PathSource:
    """Objet tracé (formes, traits, résultat Pathfinder) : cubiques en mm, centrées sur l'origine, Y vers le bas ; un seul fil."""
    subpaths: list[list[Cubic]]
    closed: list[bool]            # un indicateur par sous-tracé
    rgb: int
    params: DigitizeParams

    def rings(self, tol: float = 0.3) -> list[list[Pt]]:
        """Polylignes aplaties ; fermées sans point final dupliqué, ouvertes en `OpenRing`."""
        out = []
        for b, c in zip(self.subpaths, self.closed):
            pts = flatten_open(b, tol)
            if c and len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-9:
                pts.pop()
            out.append(pts if c else OpenRing(pts))
        return [r for r in out if len(r) >= (3 if not isinstance(r, OpenRing) else 2)]

    def centred(self) -> tuple["PathSource", tuple[float, float]]:
        """Copie recentrée sur le milieu de sa boîte englobante, et ce décalage (mm) à reporter sur dx/dy (×10)."""
        pts = [p for b in self.subpaths for cu in b for p in cu]
        if not pts:
            return self, (0.0, 0.0)
        x0, y0, x1, y1 = _bbox(pts)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        sub = [[tuple((x - cx, y - cy) for x, y in cu) for cu in b] for b in self.subpaths]
        return replace(self, subpaths=sub), (cx, cy)
