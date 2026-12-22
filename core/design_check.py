"""Brique 3 : contrôler un motif avant envoi à la BERNINA B 570 QE (sans Qt).

Principe
- Entrée : un `Design` (unités 0,1 mm). Les segments cousus sont les couples de points consécutifs d'un MÊME run ;
  jamais entre deux runs (saut, coupe, changement de couleur).
- Métriques : dimensions, compteurs, carte de densité (mm de fil par mm², grille de 1 mm alignée sur le minimum de la
  boîte), pénétrations (points par mm²), répartition des longueurs de points.
- Densité : chaque segment est découpé en n = max(1, ceil(longueur / 0,2 mm)) morceaux égaux ; chaque morceau verse sa
  longueur dans la cellule de son milieu ; toutes les couches s'additionnent. `density_peak` = maximum de la moyenne
  glissante 3×3 mm (somme / 9) ; une grille plus petite que 3 est complétée par des zéros. La position d'une fenêtre est
  celle de son centre.

Seuils (CheckLimits) : INDICATIFS, calibrés sur 2219 fichiers EXP réels de l'utilisateur (percentiles de ce corpus).
Ce ne sont JAMAIS des limites documentées par BERNINA : ils servent à repérer un motif inhabituel, pas à garantir
ou interdire quoi que ce soit.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass, replace
from typing import Any, Sequence

import numpy as np

from core.i18n import tr, trn
from core.machine import Hoop, MachineProfile, check_dims

# --- niveaux ---------------------------------------------------------------------------------------------------
INFO, WARNING, STRONG, ERROR = "info", "warning", "strong", "error"
LEVELS = (INFO, WARNING, STRONG, ERROR)             # du moins grave au plus grave
_RANK = {lv: i for i, lv in enumerate(LEVELS)}
OK = "ok"

# --- cadres ----------------------------------------------------------------------------------------------------
# Largeur × hauteur, grand côté VERTICAL : sur 630 motifs réels exigeant le grand ovale, 573 sont en portrait.
# Compatibilité du cadre Midi (265×165) avec la B 570 QE : À CONFIRMER auprès de BERNINA.
BERNINA_HOOPS: tuple[Hoop, ...] = (
    Hoop("Small", 50, 72),
    Hoop("Medium", 100, 130),
    Hoop("Large Oval", 145, 255),
    Hoop("Midi", 165, 265),
    Hoop("Mega", 150, 400),
)

# --- bornes de calcul ------------------------------------------------------------------------------------------
MAX_GRID_SIDE_MM = 1000          # côté maximal de la grille de densité (un dessin plus grand est aberrant)
MAX_GRID_CELLS = 1_000_000
_PIECE_BUDGET = 500_000          # morceaux traités par paquet (borne la mémoire)
_PIECE_MM = 0.2
_SHORT_U = 3.0                   # 0,3 mm en unités de 0,1 mm
_LONG_U = 70.0                   # 7 mm


class DesignTooLargeError(ValueError):
    """Dessin trop grand pour la grille de densité."""


@dataclass(frozen=True)
class CheckLimits:
    """Seuils INDICATIFS (corpus de 2219 EXP existants), pas des limites BERNINA. Comparaisons strictes (>)."""
    density_warn: float = 20.0            # ~8 % du corpus au-dessus
    density_strong: float = 26.0          # ~1 %
    penetrations_warn: int = 31           # p95
    penetrations_strong: int = 38         # p99
    short_warn_pct: float = 2.0           # p95 (segments < 0,3 mm)
    short_strong_pct: float = 5.0         # p99
    longest_warn_mm: float = 12.0
    long_warn_pct: float = 2.0            # part des segments > 7 mm
    colors_info: int = 34                 # p99
    points_info: int = 72938              # maximum observé, pas une limite


@dataclass(frozen=True)
class DesignMetrics:
    width_mm: float = 0.0
    height_mm: float = 0.0
    points: int = 0
    colors: int = 0
    trims: int = 0
    jumps: int = 0
    segments: int = 0
    density_peak: float = 0.0                       # mm de fil / mm², moyenne glissante 3×3
    density_peak_pos: tuple[float, float] | None = None   # mm, relatif au centre du dessin
    density_median: float = 0.0                     # cellules non nulles
    penetration_max: int = 0                        # points par mm²
    penetration_pos: tuple[float, float] | None = None
    short_pct: float = 0.0                          # segments < 0,3 mm
    longest_mm: float = 0.0
    long_pct: float = 0.0                           # segments > 7 mm
    invalid_points: int = 0                         # coordonnées non finies (ignorées)
    grid_too_large: bool = False                    # densité/pénétrations non calculées

    def to_dict(self) -> dict[str, Any]:
        return _clean({k: getattr(self, k) for k in self.__dataclass_fields__})


@dataclass(frozen=True)
class Issue:
    code: str
    level: str
    message: str
    value: float | None = None
    limit: float | None = None
    position: tuple[float, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        return _clean({k: getattr(self, k) for k in self.__dataclass_fields__})


@dataclass(frozen=True)
class CheckReport:
    metrics: DesignMetrics
    issues: tuple[Issue, ...] = ()
    hoop: str | None = None

    @property
    def level(self) -> str:
        if not self.issues:
            return OK
        return max((i.level for i in self.issues), key=_RANK.__getitem__)

    @property
    def ok_to_send(self) -> bool:
        return all(i.level != ERROR for i in self.issues)

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "ok_to_send": self.ok_to_send, "hoop": self.hoop,
                "metrics": self.metrics.to_dict(), "issues": [i.to_dict() for i in self.issues]}


def _clean(v: Any) -> Any:
    """Prépare pour JSON : tuples -> listes, valeurs non finies -> None."""
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (tuple, list)):
        return [_clean(x) for x in v]
    if isinstance(v, (float, np.floating)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, np.integer):
        return int(v)
    return v


# --- géométrie -------------------------------------------------------------------------------------------------
@dataclass
class _Geo:
    pts: np.ndarray            # (N, 2) en unités de 0,1 mm, tous les points des runs
    seg_a: np.ndarray          # indices de départ des segments (dans pts)
    finite: np.ndarray         # (N,) bool


def _extract(design: Any) -> _Geo:
    chunks: list[np.ndarray] = []
    starts: list[np.ndarray] = []
    total = 0
    for blk in getattr(design, "blocks", None) or []:
        for run in blk.runs:
            if not len(run):
                continue
            try:
                a = np.asarray(run, dtype=np.float64).reshape(-1, 2)
            except (ValueError, TypeError):
                continue
            s = np.zeros(len(a), dtype=bool)
            s[0] = True
            chunks.append(a)
            starts.append(s)
            total += len(a)
    if not total:
        return _Geo(np.zeros((0, 2)), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=bool))
    pts = np.concatenate(chunks)
    first = np.concatenate(starts)
    finite = np.isfinite(pts).all(axis=1)
    idx = np.arange(total - 1)
    seg = ~first[1:]                                 # le point i+1 continue le run du point i
    seg &= finite[:-1] & finite[1:]
    return _Geo(pts, idx[seg], finite)


def _grid_shape(w_mm: float, h_mm: float) -> tuple[int, int]:
    if w_mm > MAX_GRID_SIDE_MM or h_mm > MAX_GRID_SIDE_MM:
        raise DesignTooLargeError(tr("Dessin de {w} × {h} mm : trop grand pour la carte de densité (maximum {max} mm par côté).",
                                     w=f"{w_mm:.0f}", h=f"{h_mm:.0f}", max=MAX_GRID_SIDE_MM))
    nx, ny = int(math.floor(w_mm)) + 1, int(math.floor(h_mm)) + 1
    if nx * ny > MAX_GRID_CELLS:
        raise DesignTooLargeError(tr("Dessin trop grand pour la carte de densité."))
    return nx, ny


def _density(geo: _Geo, minx: float, miny: float, nx: int, ny: int) -> np.ndarray:
    """Grille (ny, nx) de mm de fil par cellule de 1 mm² (minx, miny en 0,1 mm : bords de cellule exacts)."""
    grid = np.zeros(nx * ny)
    a = geo.seg_a
    if not len(a):
        return grid.reshape(ny, nx)
    p0, p1 = geo.pts[a], geo.pts[a + 1]
    d = p1 - p0
    lu = np.hypot(d[:, 0], d[:, 1])                           # unités de 0,1 mm
    n = np.maximum(1, np.ceil(lu / (_PIECE_MM * 10.0))).astype(np.int64)
    cum = np.cumsum(n)
    m = len(a)
    start = 0
    while start < m:
        base = int(cum[start - 1]) if start else 0
        end = max(int(np.searchsorted(cum, base + _PIECE_BUDGET, side="right")), start + 1)
        end = min(end, m)
        nn = n[start:end]
        total = int(nn.sum())
        idx = np.repeat(np.arange(end - start), nn)
        first = np.cumsum(nn) - nn
        k = np.arange(total) - np.repeat(first, nn)
        t = (k + 0.5) / nn[idx]
        x = p0[start:end, 0][idx] + d[start:end, 0][idx] * t
        y = p0[start:end, 1][idx] + d[start:end, 1][idx] * t
        w = (lu[start:end][idx] / nn[idx]) / 10.0
        ix = np.clip(np.floor((x - minx) / 10.0).astype(np.int64), 0, nx - 1)
        iy = np.clip(np.floor((y - miny) / 10.0).astype(np.int64), 0, ny - 1)
        grid += np.bincount(iy * nx + ix, weights=w, minlength=nx * ny)
        start = end
    return grid.reshape(ny, nx)


def _window_peak(grid: np.ndarray) -> tuple[float, int, int]:
    """Maximum de la moyenne 3×3 (grille complétée par des zéros si < 3) et indice de coin de la fenêtre."""
    h, w = grid.shape
    if h < 3 or w < 3:
        g = np.zeros((max(h, 3), max(w, 3)))
        g[:h, :w] = grid
        grid, h, w = g, g.shape[0], g.shape[1]
    s = np.zeros((h - 2, w - 2))
    for dy in range(3):
        for dx in range(3):
            s += grid[dy:dy + h - 2, dx:dx + w - 2]
    s /= 9.0
    iy, ix = np.unravel_index(int(np.argmax(s)), s.shape)
    return float(s[iy, ix]), int(ix), int(iy)


@dataclass
class _Analysis:
    metrics: DesignMetrics
    grid: np.ndarray
    origin: tuple[float, float]
    too_large: str | None = None


def _analyse(design: Any) -> _Analysis:
    geo = _extract(design)
    fin = geo.pts[geo.finite]
    invalid = int(len(geo.pts) - len(fin))
    blocks = getattr(design, "blocks", None) or []
    base = dict(points=int(len(geo.pts)), colors=sum(1 for b in blocks if not b.empty),
                trims=int(getattr(design, "trim_count", 0)), jumps=int(getattr(design, "jump_count", 0)),
                invalid_points=invalid)
    if not len(fin):
        return _Analysis(DesignMetrics(**base), np.zeros((0, 0)), (0.0, 0.0))

    minx, miny = fin.min(axis=0) / 10.0
    maxx, maxy = fin.max(axis=0) / 10.0
    minx, miny, maxx, maxy = float(minx), float(miny), float(maxx), float(maxy)
    w_mm, h_mm = maxx - minx, maxy - miny
    # statistiques de longueur (unités de 0,1 mm, seuils exacts)
    a = geo.seg_a
    nseg = int(len(a))
    if nseg:
        d = geo.pts[a + 1] - geo.pts[a]
        lu = np.hypot(d[:, 0], d[:, 1])
        base.update(short_pct=float((lu < _SHORT_U).sum()) * 100.0 / nseg,
                    long_pct=float((lu > _LONG_U).sum()) * 100.0 / nseg,
                    longest_mm=float(lu.max()) / 10.0)
    base.update(segments=nseg, width_mm=w_mm, height_mm=h_mm)

    try:
        nx, ny = _grid_shape(w_mm, h_mm)
    except DesignTooLargeError as exc:
        return _Analysis(DesignMetrics(**base, grid_too_large=True), np.zeros((0, 0)), (minx, miny), str(exc))

    ux, uy = (float(v) for v in fin.min(axis=0))        # 0,1 mm : division après soustraction, bords exacts
    grid = _density(geo, ux, uy, nx, ny)
    cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
    peak, px, py = _window_peak(grid)
    nz = grid[grid > 0]
    # pénétrations : points par cellule
    ix = np.clip(np.floor((fin[:, 0] - ux) / 10.0).astype(np.int64), 0, nx - 1)
    iy = np.clip(np.floor((fin[:, 1] - uy) / 10.0).astype(np.int64), 0, ny - 1)
    pen = np.bincount(iy * nx + ix, minlength=nx * ny)
    k = int(np.argmax(pen))
    pyi, pxi = divmod(k, nx)
    metrics = DesignMetrics(
        **base, density_peak=peak,
        density_peak_pos=(minx + px + 1.5 - cx, miny + py + 1.5 - cy),
        density_median=float(np.median(nz)) if len(nz) else 0.0,
        penetration_max=int(pen[k]), penetration_pos=(minx + pxi + 0.5 - cx, miny + pyi + 0.5 - cy))
    return _Analysis(metrics, grid, (minx, miny))


def compute_metrics(design: Any) -> DesignMetrics:
    """Métriques d'un dessin. Lève `DesignTooLargeError` si la grille dépasse la borne (voir check_design)."""
    an = _analyse(design)
    if an.too_large:
        raise DesignTooLargeError(an.too_large)
    return an.metrics


# Valeurs par défaut des réglages « Temps de broderie » (Réglages › Machine).
SPEED_SPM = 600        # points par minute
TRIM_S = 7             # secondes par coupe
COLOR_CHANGE_S = 30    # secondes par changement de couleur
# shortcut: seuils de ralentissement prudents, non mesurés sur la Bernina ; à calibrer avec des durées réelles
LONG_MM = (4.0, 7.0)               # longueur d'un point (mm) : ≤ 4 / ≤ 7 / au-delà
LONG_WEIGHTS = (1.0, 1.3, 1.6)     # poids correspondants (la machine ralentit sur les points longs)
JUMP_WEIGHT = 3                    # un saut compte comme 3 points

_TIMING_KEYS = (("embroidery_speed_spm", "spm", 100, 1500),
                ("embroidery_color_change_s", "color_change_s", 0, 600),
                ("embroidery_trim_s", "trim_s", 0, 600))


@dataclass(frozen=True)
class Timing:
    """Réglages du temps de broderie."""
    spm: float = SPEED_SPM
    color_change_s: float = COLOR_CHANGE_S
    trim_s: float = TRIM_S


_timing = Timing()      # posé au démarrage et à chaque changement de réglage (comme la langue, core.i18n)


def timing_from(settings: Any) -> Timing:
    """Réglages lus et bornés ; une valeur illisible reprend la valeur par défaut."""
    out = {}
    for key, field_name, lo, hi in _TIMING_KEYS:
        try:
            v = float(settings.get(key))
        except (TypeError, ValueError):
            continue
        if math.isfinite(v):
            out[field_name] = min(hi, max(lo, v))
    return Timing(**out)


def set_timing(t: Timing) -> None:
    global _timing
    _timing = t


def current_timing() -> Timing:
    return _timing


def weighted_stitches(design: Any) -> float:
    """Points équivalents : chaque point pondéré selon sa longueur (LONG_MM / LONG_WEIGHTS), plus les sauts."""
    total = 0.0
    lo, hi = LONG_MM[0] * 10, LONG_MM[1] * 10            # en 0,1 mm
    w0, w1, w2 = LONG_WEIGHTS
    for blk in design.blocks:
        for run in blk.runs:
            if not run:
                continue
            total += w0                                    # premier point du run : pas de longueur
            px, py = run[0]
            for x, y in run[1:]:
                d = math.hypot(x - px, y - py)
                total += w0 if d <= lo else w1 if d <= hi else w2
                px, py = x, y
    return total + JUMP_WEIGHT * int(getattr(design, "jump_count", 0) or 0)


def estimate_seconds(stitches: float, trims: int, color_changes: int, timing: Timing | None = None) -> int:
    """Durée de broderie estimée, en secondes (`stitches` : points ou points équivalents)."""
    t = timing or _timing
    return round(stitches * 60 / t.spm + trims * t.trim_s + color_changes * t.color_change_s)


def duration_sql(alias: str = "p") -> tuple[str, list]:
    """(expression SQL de la durée en secondes de `alias`, paramètres) selon les réglages courants."""
    t = _timing
    a = alias
    sql = (f"(COALESCE({a}.weighted_stitches, {a}.stitch_count) * 60.0 / ? + COALESCE({a}.trim_count, 0) * ? "
           f"+ COALESCE({a}.color_changes, 0) * ?)")
    return sql, [t.spm, t.trim_s, t.color_change_s]


def format_duration(seconds: int) -> str:
    """« 1 h 05 min » ou « 12 min » (arrondi à la minute, 1 min minimum)."""
    m = max(1, round(seconds / 60))
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min"


def density_grid(design: Any) -> tuple[np.ndarray, tuple[float, float]]:
    """(grille (lignes Y, colonnes X) en mm de fil/mm², origine (x, y) en mm de la cellule [0, 0])."""
    an = _analyse(design)
    if an.too_large:
        raise DesignTooLargeError(an.too_large)
    return an.grid, an.origin


# --- règles ----------------------------------------------------------------------------------------------------
def _normalise_hoops(hoops: Sequence[Any] | None) -> tuple[Hoop, ...]:
    if not hoops:
        return BERNINA_HOOPS
    out = []
    for h in hoops:
        out.append(h if isinstance(h, Hoop) else Hoop(f"{h[0]:g}x{h[1]:g}", float(h[0]), float(h[1])))
    return tuple(out)


def _tiered(issues: list[Issue], value: float, warn: float, strong: float, codes: tuple[str, str],
            text: str, unit: str, advice: str, pos: tuple[float, float] | None = None) -> None:
    if value > strong:
        issues.append(Issue(codes[1], STRONG, tr("{label} : valeur très élevée, {value} {unit} (seuil indicatif {threshold}). {advice}",
                                                 label=tr(text), value=f"{value:.1f}", unit=unit, threshold=f"{strong:g}",
                                                 advice=tr(advice)), value, strong, pos))
    elif value > warn:
        issues.append(Issue(codes[0], WARNING, tr("{label} : valeur élevée, {value} {unit} (seuil indicatif {threshold}). {advice}",
                                                  label=tr(text), value=f"{value:.1f}", unit=unit, threshold=f"{warn:g}",
                                                  advice=tr(advice)), value, warn, pos))


def _rules(m: DesignMetrics, lim: CheckLimits) -> list[Issue]:
    out: list[Issue] = []
    _tiered(out, m.density_peak, lim.density_warn, lim.density_strong, ("density_high", "density_strong"),
            "Densité maximale", "mm/mm²", "Réduire la densité ou le nombre de couches à cet endroit.",
            m.density_peak_pos)
    _tiered(out, m.penetration_max, lim.penetrations_warn, lim.penetrations_strong,
            ("penetrations_high", "penetrations_strong"), "Nombre de pénétrations", "points/mm²",
            "Risque de perforer le tissu : espacer les points.", m.penetration_pos)
    _tiered(out, m.short_pct, lim.short_warn_pct, lim.short_strong_pct, ("short_high", "short_strong"),
            "Part de points courts (< 0,3 mm)", "%", "Supprimer les points parasites ou fusionner les doublons.")
    if m.longest_mm > lim.longest_warn_mm:
        out.append(Issue("long_stitch", WARNING,
                         tr("Point très long : {value} mm (seuil indicatif {threshold} mm). "
                            "Risque d'accroche : ajouter des points intermédiaires.",
                            value=f"{m.longest_mm:.1f}", threshold=f"{lim.longest_warn_mm:g}"), m.longest_mm,
                         lim.longest_warn_mm))
    if m.long_pct > lim.long_warn_pct:
        out.append(Issue("long_share", WARNING,
                         tr("Part de points > 7 mm : {value} % (seuil indicatif {threshold} %). "
                            "Ces points longs peuvent accrocher : les raccourcir.",
                            value=f"{m.long_pct:.1f}", threshold=f"{lim.long_warn_pct:g}"), m.long_pct, lim.long_warn_pct))
    if m.colors > lim.colors_info:
        out.append(Issue("many_colors", INFO, tr("{n} couleurs (seuil indicatif {threshold}) : beaucoup de changements de fil, à vérifier.",
                            n=m.colors, threshold=lim.colors_info), m.colors, lim.colors_info))
    if m.points > lim.points_info:
        out.append(Issue("many_points", INFO, tr("{n} points : au-delà du maximum observé ({threshold}), ce n'est pas une limite machine documentée.",
                            n=m.points, threshold=lim.points_info), m.points,
                         lim.points_info))
    if m.invalid_points:
        out.append(Issue("invalid_coords", ERROR, trn(m.invalid_points,
                                         "{n} point à coordonnées invalides (non finies) : fichier corrompu, ne pas l'envoyer.",
                                         "{n} points à coordonnées invalides (non finies) : fichier corrompu, ne pas l'envoyer."),
                         m.invalid_points, 0))
    return out


def check_design(design: Any, hoops: Sequence[Any] | None = None, limits: CheckLimits | None = None,
                 inf_colors: int | None = None) -> CheckReport:
    """Contrôle complet. Ne lève jamais d'exception pour un dessin invalide."""
    lim = limits or CheckLimits()
    try:
        return _check(design, _normalise_hoops(hoops), lim, inf_colors)
    except Exception as exc:  # noqa: BLE001 - jamais d'exception vers l'appelant
        return CheckReport(DesignMetrics(), (Issue("internal_error", ERROR,
                           tr("Contrôle impossible ({kind}) : fichier non analysable.", kind=type(exc).__name__)),))


def _check(design: Any, hoops: tuple[Hoop, ...], lim: CheckLimits, inf_colors: int | None) -> CheckReport:
    issues: list[Issue] = []
    err = getattr(design, "error", None)
    if err:
        issues.append(Issue("design_error", ERROR, tr("Fichier illisible : {reason}", reason=err)))
        return CheckReport(DesignMetrics(), tuple(issues))
    an = _analyse(design)
    m = an.metrics
    hoop: str | None = None
    if m.points == 0:
        issues.append(Issue("no_points", ERROR, tr("Aucun point cousu : rien à broder."), 0, 1))
    elif m.points == m.invalid_points:
        issues += _rules(m, lim)                    # aucune coordonnée valide : pas de cadre à évaluer
    else:
        if an.too_large:
            issues.append(Issue("grid_too_large", ERROR, tr("{reason} Fichier aberrant : ne pas l'envoyer.", reason=an.too_large)))
        issues += _rules(m, lim)
        prof = MachineProfile("contrôle", hoops, (), lim.points_info)
        dims = check_dims(m.width_mm, m.height_mm, prof)
        hoop = dims.hoop
        if dims.level == "error":
            big = max(hoops, key=lambda h: h.area)
            issues.append(Issue("hoop_too_big", ERROR,
                                tr("Dessin de {w} × {h} mm hors de tous les cadres (maximum {mw} × {mh} mm) : réduire le dessin.",
                                   w=f"{m.width_mm:.1f}", h=f"{m.height_mm:.1f}", mw=f"{big.width_mm:g}", mh=f"{big.height_mm:g}"),
                                max(m.width_mm, m.height_mm), max(big.width_mm, big.height_mm)))
        elif dims.issues:
            issues.append(Issue("hoop_rotated", INFO, tr("{detail} Cadre retenu : {hoop}.", detail=dims.issues[0], hoop=hoop)))
    if inf_colors is not None and inf_colors != len(design.blocks):
        issues.append(Issue("inf_mismatch", ERROR,
                            tr("Le fichier .inf compte {colors} pour {blocks} dans le motif : régénérer le .inf.",
                               colors=trn(inf_colors, "{n} couleur", "{n} couleurs"),
                               blocks=trn(len(design.blocks), "{n} bloc", "{n} blocs")),
                            inf_colors, len(design.blocks)))
    issues.sort(key=lambda i: -_RANK[i.level])
    return CheckReport(m, tuple(issues), hoop)


# --- ligne de commande -----------------------------------------------------------------------------------------
def _parse_hoop(text: str) -> Hoop:
    try:
        w, h = text.lower().replace("×", "x").split("x")
        hp = Hoop(f"{float(w):g}x{float(h):g}", float(w), float(h))
        if not (hp.width_mm > 0 and hp.height_mm > 0 and math.isfinite(hp.area)):
            raise ValueError
        return hp
    except ValueError:
        raise argparse.ArgumentTypeError(f"cadre invalide « {text} » (attendu : LARGEURxHAUTEUR en mm)") from None


def _companion_inf(path: str) -> str | None:
    stem, ext = os.path.splitext(path)
    if ext.lower() != ".exp":
        return None
    for e in (".inf", ".INF", ".Inf"):
        if os.path.isfile(stem + e):
            return stem + e
    return None


def _check_file(path: str, hoops: Sequence[Hoop] | None) -> CheckReport:
    from core.formats.reader import read_design
    design = read_design(path)
    inf_n: int | None = None
    extra: Issue | None = None
    inf = _companion_inf(path)
    if inf:
        try:
            from core.palettes import parse_inf
            with open(inf, "rb") as f:
                inf_n = len(parse_inf(f.read()))
        except Exception as exc:  # noqa: BLE001
            extra = Issue("inf_unreadable", WARNING, tr(".inf compagnon illisible ({kind}) : régénérer le .inf.", kind=type(exc).__name__))
    rep = check_design(design, hoops, None, inf_n)
    if extra:
        issues = sorted(rep.issues + (extra,), key=lambda i: -_RANK[i.level])
        rep = replace(rep, issues=tuple(issues))
    return rep


def _format_text(path: str, rep: CheckReport) -> str:
    m = rep.metrics
    lines = [f"{path} : {rep.level.upper()}" + ("" if rep.ok_to_send else " (ne pas envoyer)")]
    lines.append(f"  {m.width_mm:.1f} × {m.height_mm:.1f} mm, {m.points} points, {m.colors} couleurs, "
                 f"cadre {rep.hoop or '-'}, densité max {m.density_peak:.1f}, pénétrations max {m.penetration_max}")
    for i in rep.issues:
        lines.append(f"  [{i.level}] {i.message}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m core.design_check",
                                 description="Contrôle de motifs avant envoi à la BERNINA B 570 QE "
                                             "(seuils indicatifs, pas des limites BERNINA).")
    ap.add_argument("files", nargs="+", metavar="FICHIER")
    ap.add_argument("--hoop", action="append", type=_parse_hoop, metavar="LxH",
                    help="cadre personnalisé en mm (répétable), ex. 255x145 ; remplace les cadres par défaut")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    args = ap.parse_args(argv)
    code = 0
    missing = False
    results: list[dict[str, Any]] = []
    for path in args.files:
        if not os.path.isfile(path):
            missing = True
            if args.json:
                results.append({"file": path, "error": "introuvable"})
            else:
                print(f"{path} : fichier introuvable", file=sys.stderr)
            continue
        rep = _check_file(path, args.hoop)
        if not rep.ok_to_send:
            code = max(code, 1)
        if args.json:
            results.append({"file": path, **rep.to_dict()})
        else:
            print(_format_text(path, rep))
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 2 if missing else code


if __name__ == "__main__":
    sys.exit(main())
