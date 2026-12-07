"""Corrections d'un motif « hors cadre » (sans Qt) : propositions, application à l'EXP ENVOYÉ, stockage.

Rien n'est jamais écrit dans les dossiers sources : la correction est enregistrée en base (`pattern_fix`) et
appliquée en mémoire à l'EXP envoyé (`apply_to_exp`, vérifié par relecture), comme la rotation.
"""
from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

from core.i18n import tr, trn
from core import machine
from core.formats.design import Design
from core.formats.exp import exp_to_pattern, parse_exp
from core.rotate import RotationError, _rotate_pattern, expected_size_mm

MARGIN_MM = 2.0
TOLERANCE_MM = 1.0
_STRAY_MAX_POINTS = 3
_STRAY_MAX_SHARE = 0.01


class CorrectionError(Exception):
    """Correction impossible ou résultat non conforme (message en français)."""


@dataclass
class Fix:
    kind: str                                   # 'scale' | 'trim' | 'hoop'
    title: str
    detail: str = ""
    scale: float = 1.0
    quarter_turns: int = 0
    trim: bool = False
    hoop: tuple[int, int] | None = None         # kind 'hoop' : taille minimale à ajouter (appliquée côté UI)
    size_mm: tuple[float, float] = (0.0, 0.0)   # dimensions après correction
    warning: str | None = None

    @property
    def applicable(self) -> bool:
        return self.kind != "hoop"


# --- détection des points parasites -------------------------------------------------------------------------------
def _box(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def find_strays(design: Design) -> set[tuple[float, float]]:
    """Points de runs de ≤3 points (≤1 % des points au total) situés hors de la boîte des autres runs."""
    runs = [r for b in design.blocks for r in b.runs if r]
    small = [r for r in runs if len(r) <= _STRAY_MAX_POINTS]
    rest = [p for r in runs if len(r) > _STRAY_MAX_POINTS for p in r]
    if not small or not rest or sum(map(len, small)) > _STRAY_MAX_SHARE * design.stitch_count:
        return set()
    x0, y0, x1, y1 = _box(rest)
    return {p for r in small for p in r if not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1)}


def _size_without(design: Design, strays) -> tuple[float, float]:
    pts = [p for b in design.blocks for r in b.runs for p in r if p not in strays]
    x0, y0, x1, y1 = _box(pts)
    return (x1 - x0) / 10.0, (y1 - y0) / 10.0


# --- propositions -----------------------------------------------------------------------------------------------------
def propose(width_mm: float, height_mm: float, profile: machine.MachineProfile | None = None,
            design: Design | None = None) -> list[Fix]:
    """Corrections possibles pour un motif qui ne tient dans aucun cadre ([] s'il tient déjà)."""
    profile = profile or machine.active()
    if machine._fit(width_mm, height_mm, profile)[0] is not None:
        return []
    out: list[Fix] = []
    if design is not None and design.ok and design.bounds is not None:
        strays = find_strays(design)
        if strays:
            w, h = _size_without(design, strays)
            hp, rot = machine._fit(w, h, profile)
            if hp is not None:
                n = len(strays)
                out.append(Fix("trim", trn(n, "Retirer {n} point isolé", "Retirer {n} points isolés"),
                               trn(n, "Retire {n} point isolé qui gonfle l'encombrement ; motif recentré.",
                                   "Retire {n} points isolés qui gonflent l'encombrement ; motif recentré."),
                               trim=True, size_mm=(w, h)))
    best: tuple[float, machine.Hoop, bool] | None = None
    for hp in profile.hoops:
        for rot, (hw, hh) in ((False, (hp.width_mm, hp.height_mm)), (True, (hp.height_mm, hp.width_mm))):
            f = min((hw - MARGIN_MM) / width_mm, (hh - MARGIN_MM) / height_mm)
            if f > 0 and (best is None or f > best[0]):
                best = (f, hp, rot)
    if best is not None:
        f = math.floor(min(best[0], 1.0) * 100 + 1e-9) / 100
        if 0 < f < 1:
            _, hp, rot = best
            pct = round(f * 100)
            warn = tr("Même nombre de points sur une surface réduite : densité +{pct} %.", pct=round((1 / f ** 2 - 1) * 100))
            if f < 0.8:
                warn += " " + tr("Réduction forte : risque de points trop serrés et de casse du fil ; testez sur une chute.")
            size = (height_mm * f, width_mm * f) if rot else (width_mm * f, height_mm * f)
            out.append(Fix("scale", (tr("Réduire à {pct} % — cadre {hoop} (tourné de 90°)", pct=pct, hoop=hp.name) if rot
                                    else tr("Réduire à {pct} % — cadre {hoop}", pct=pct, hoop=hp.name)),
                           tr("Taille finale {w} × {h} mm.", w=f"{size[0]:.1f}", h=f"{size[1]:.1f}"), scale=f, quarter_turns=int(rot),
                           size_mm=size, warning=warn))
    need = (math.ceil(width_mm), math.ceil(height_mm))
    out.append(Fix("hoop", tr("Vous avez un cadre d'au moins {w}×{h} mm ? Ajoutez-le à vos cadres", w=need[0], h=need[1]),
                   tr("Ajoutez ce cadre dans les Réglages : le motif n'est alors plus hors cadre."), hoop=need,
                   size_mm=(width_mm, height_mm)))
    return out


# --- application ------------------------------------------------------------------------------------------------------
def apply_to_exp(raw: bytes, fix: Fix) -> bytes:
    """EXP corrigé (octets), vérifié par relecture : dimensions attendues ±1 mm, nombre de points attendu."""
    import pyembroidery as pe
    from core.bernina_export import BerninaExportError, build_exp
    if not fix.applicable:
        raise CorrectionError(tr("Cette correction ne modifie pas le fichier."))
    src = parse_exp(raw)
    if not src.ok or src.bounds is None or src.stitch_count <= 0:
        raise CorrectionError(tr("Motif illisible ou vide."))
    pat = exp_to_pattern(raw)
    expected = src.stitch_count
    if fix.trim:
        strays = find_strays(src)
        expected -= sum(1 for x, y, c in pat.stitches if (c & pe.COMMAND_MASK) == pe.STITCH and (x, y) in strays)
        pat.stitches = [s for s in pat.stitches
                        if not ((s[2] & pe.COMMAND_MASK) in (pe.STITCH, pe.JUMP) and (s[0], s[1]) in strays)]
        ref_w, ref_h = _size_without(src, strays)
    else:
        ref_w, ref_h = src.width_mm, src.height_mm
    if fix.scale != 1.0:
        for s in pat.stitches:
            s[0], s[1] = round(s[0] * fix.scale), round(s[1] * fix.scale)
    q = fix.quarter_turns % 4
    try:
        if q:
            _rotate_pattern(pat, q)
        data = build_exp(pat).data
    except (RotationError, BerninaExportError) as exc:
        raise CorrectionError(str(exc)) from exc
    back = parse_exp(data)
    if not back.ok or back.warnings:
        raise CorrectionError(tr("Contrôle de l'EXP corrigé : {detail}", detail=back.error or " ".join(back.warnings)))
    if back.stitch_count != expected:
        raise CorrectionError(tr("Contrôle de l'EXP corrigé : {got} points au lieu de {expected}.", got=back.stitch_count, expected=expected))
    ew, eh = expected_size_mm(ref_w * fix.scale, ref_h * fix.scale, q)
    if abs(back.width_mm - ew) > TOLERANCE_MM or abs(back.height_mm - eh) > TOLERANCE_MM:
        raise CorrectionError(tr("Contrôle de l'EXP corrigé : dimensions {w} x {h} mm au lieu de {ew} x {eh} mm.",
                                 w=f"{back.width_mm:.1f}", h=f"{back.height_mm:.1f}", ew=f"{ew:.1f}", eh=f"{eh:.1f}"))
    return data


# --- base (table pattern_fix) ------------------------------------------------------------------------------------------
def get(conn: sqlite3.Connection, pattern_id: int) -> Fix | None:
    r = conn.execute("SELECT scale, quarter_turns, trim, width_mm, height_mm FROM pattern_fix WHERE pattern_id=?",
                     (pattern_id,)).fetchone()
    if r is None:
        return None
    return Fix("trim" if r[2] and r[0] == 1 else "scale", tr("Correction enregistrée"), scale=r[0], quarter_turns=r[1],
               trim=bool(r[2]), size_mm=(r[3] or 0.0, r[4] or 0.0))


def save(conn: sqlite3.Connection, pattern_id: int, fix: Fix) -> None:
    if not fix.applicable:
        raise CorrectionError(tr("Cette correction ne s'enregistre pas."))
    conn.execute("INSERT OR REPLACE INTO pattern_fix(pattern_id, scale, quarter_turns, trim, width_mm, height_mm) "
                 "VALUES (?,?,?,?,?,?)", (pattern_id, fix.scale, fix.quarter_turns % 4, int(fix.trim),
                                          fix.size_mm[0], fix.size_mm[1]))
    conn.commit()


def clear(conn: sqlite3.Connection, pattern_id: int) -> None:
    conn.execute("DELETE FROM pattern_fix WHERE pattern_id=?", (pattern_id,))
    conn.commit()
