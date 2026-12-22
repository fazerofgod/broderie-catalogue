"""Relecture avant envoi : ce que contient exactement le fichier qui va partir sur la clé (sans Qt)."""
from __future__ import annotations

from dataclasses import dataclass

from core import design_check as dc
from core import transfer as t
from core.formats.design import Design
from core.formats.exp import parse_exp


@dataclass(frozen=True)
class ReviewData:
    exp: bytes
    design: Design
    report: dc.CheckReport
    seconds: int
    stitches: int
    jumps: int
    trims: int


def build_review(item: t.PlanItem, hoops=None) -> ReviewData | None:
    """Analyse les octets réellement envoyés (`item.data` déjà personnalisé, sinon le fichier). None si impossible."""
    data, err = t._load(item)
    if data is None or err:
        return None
    design = parse_exp(data)
    if not design.ok:
        return None
    rep = dc.check_design(design, hoops)
    return ReviewData(data, design, rep, dc.estimate_seconds(dc.weighted_stitches(design), design.trim_count, design.color_changes),
                      design.stitch_count, design.jump_count, design.trim_count)
