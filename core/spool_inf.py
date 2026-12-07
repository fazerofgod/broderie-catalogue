"""INF BERNINA depuis les bobines attribuées aux blocs de couleur (sans Qt).

Format produit : celui de `core.bernina_export.build_inf` (mesuré sur 47 trios réels, en-tête
1 / 8 / taille du fichier - 8 / n) et NON celui de `palettes.build_inf` (taille complète, réservé aux
données de démonstration). Une entrée par bloc de l'EXP (blocs vides compris), dans l'ordre de couture.

Texte d'une entrée : marque de la bobine, puis son nom. La référence est écrite dans le champ numérique
(uint16) si elle est un entier 1..65535 ; sinon (« A123 », « 0020-B »...) elle est préfixée au nom
(« A123 Rouge vif ») pour ne pas être perdue. Une référence numérique à zéros de tête (« 0020 ») est écrite
en entier (20) dans le champ numérique ET gardée textuellement en préfixe du nom (« 0020 Noir »), car 20
perdrait l'information ; `read_inf` relit alors ref=20 et name « 0020 Noir ». Un bloc sans attribution garde sa couleur actuelle
(INF compagnon si cohérent, sinon couleurs fiables du motif, sinon palette par défaut approximative).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Sequence

from core.bernina_export import (BerninaExportError, ExpBuild, MAX_TEXT_BYTES, _parse_inf_strict,
                                 _resolve_colors, build_inf)
from core.formats.design import Design
from core.formats.exp import parse_exp
from core.formats.reader import read_design
from core.inf import OK, read_inf
from core.i18n import tr
from core.palettes import PaletteEntry


def entry_for_spool(spool) -> PaletteEntry:
    """Entrée INF d'une bobine (voir l'en-tête du module pour la référence non numérique)."""
    ref = (spool.ref or "").strip()
    name = (spool.name or "").strip()
    numeric = ref.isascii() and ref.isdecimal() and 0 < int(ref) <= 0xFFFF
    if ref and (not numeric or ref != str(int(ref))):       # non numérique, ou zéros de tête significatifs
        name = f"{ref} {name}".strip()
    return PaletteEntry(spool.rgb, name or None, (spool.brand or "").strip() or None,
                        ref if numeric else None)


def _as_design(source) -> Design:
    if isinstance(source, Design):
        return source
    if isinstance(source, (str, os.PathLike)):
        d = read_design(source)
        if not d.ok:
            raise BerninaExportError(tr("Motif illisible : {reason}", reason=d.error))
        return d
    block_count = getattr(source, "block_count", None)
    if block_count is not None:
        from core.formats.design import Block
        return Design(blocks=[Block() for _ in range(int(block_count))])
    raise BerninaExportError(tr("Source de motif non reconnue."))


def fallback_entries(design: Design, companion_inf: str | os.PathLike | None = None,
                     warnings: list[str] | None = None) -> list[PaletteEntry]:
    """Couleurs ACTUELLES, une par bloc : .INF compagnon s'il correspond aux blocs, sinon couleurs fiables
    du dessin, sinon palette par défaut (même règle que `bernina_export`). Avertissements ajoutés à `warnings`."""
    warns = warnings if warnings is not None else []
    stitches = tuple(tuple(p for run in b.runs for p in run) for b in design.blocks)
    build = ExpBuild(b"", tuple(range(len(design.blocks))), stitches)
    entries, _src = _resolve_colors(build, design, None, str(companion_inf) if companion_inf else None, warns)
    return entries


def _coerce_fallback(fallback, count: int) -> list[PaletteEntry | None]:
    out: list[PaletteEntry | None] = [None] * count
    for i, v in enumerate(list(fallback or [])[:count]):
        if v is None:
            continue
        if isinstance(v, PaletteEntry):
            out[i] = v
        elif isinstance(v, int):
            out[i] = PaletteEntry(v & 0xFFFFFF)
        else:                                            # ThreadColor / InfThread : rgb, name, brand, ref
            out[i] = PaletteEntry(v.rgb, getattr(v, "name", None), getattr(v, "brand", None),
                                  getattr(v, "ref", None))
    return out


def entries_for(design_or_card, assignments: Mapping[int, object] | None,
                fallback_colors: Sequence | None = None) -> list[PaletteEntry]:
    """Entrées INF : bobine attribuée, sinon `fallback_colors[i]`, sinon couleur du dessin / défaut."""
    design = _as_design(design_or_card)
    n = len(design.blocks)
    if n == 0:
        raise BerninaExportError(tr("INF impossible : aucun bloc de couleur."))
    base = _coerce_fallback(fallback_colors, n)
    if any(e is None for e in base):
        auto = fallback_entries(design) if design.bounds is not None else None
        from core import palettes
        for i in range(n):
            if base[i] is None:
                base[i] = auto[i] if auto else PaletteEntry(palettes.default_rgb(i),
                                                            palettes.name_for_rgb(palettes.default_rgb(i)))
    out: list[PaletteEntry] = []
    for i in range(n):
        sp = (assignments or {}).get(i)
        out.append(entry_for_spool(sp) if sp is not None else base[i])           # type: ignore[arg-type]
    return out


def build_inf_for(design_or_card, assignments: Mapping[int, object] | None,
                  fallback_colors: Sequence | None = None) -> bytes:
    """INF binaire BERNINA : une entrée par bloc de `design_or_card` (`Design`, chemin d'un motif ou objet
    avec `block_count`). `assignments` : {index de bloc: Spool} (index inconnus ignorés) ; `fallback_colors` :
    couleurs actuelles par bloc (PaletteEntry, ThreadColor, InfThread ou entier RGB ; manquantes : couleurs
    du dessin). Relu par `read_inf` et contrôlé strictement avant retour ; `BerninaExportError` sinon."""
    design = _as_design(design_or_card)
    entries = entries_for(design, assignments, fallback_colors)
    data = build_inf(entries)
    verify_inf(data, entries)
    return data


def verify_inf(data: bytes, entries: Sequence[PaletteEntry]) -> None:
    """Relit `data` (strict + `read_inf`) et vérifie nombre, couleurs et textes ; lève BerninaExportError."""
    parsed, probs = _parse_inf_strict(data)
    if probs:
        raise BerninaExportError(tr("INF produit non conforme : {detail}", detail=" ; ".join(probs)))
    info = read_inf(data)
    if info.status != OK or info.color_count != len(entries):
        raise BerninaExportError(tr("INF produit non conforme : relecture incohérente."))
    for i, (want, got, thr) in enumerate(zip(entries, parsed, info.threads), 1):
        if got.rgb != want.rgb or thr.rgb != want.rgb:
            raise BerninaExportError(tr("INF produit non conforme : couleur {i} différente.", i=i))
        for field in ("brand", "name"):
            w = (getattr(want, field) or "").encode("cp1252", "replace")[:MAX_TEXT_BYTES].decode("cp1252")
            if (getattr(got, field) or "").strip() != w.strip():
                raise BerninaExportError(tr("INF produit non conforme : {field} de l'entrée {i} différent.", field=field, i=i))
