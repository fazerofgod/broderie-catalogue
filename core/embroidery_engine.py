"""Analyse déterministe d'un fichier de broderie (lecture, vérification EXP, métadonnées, étiquettes). Sans Qt.

Partagé par l'application et par l'indexeur du NAS (scripts/index_nas_collection.py) : aucun LLM, aucune étape manuelle.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from core import inf, palettes, tag_names
from core.autotags import name_tags
from core.convert import convert_to_exp
from core.formats.reader import read_design
from core.formats.registry import extension_of
from core.textutil import fold_text

_SPLIT = re.compile(r"[\W_]+")
_FINDER = palettes.CompanionFinder()
_GREY = 0x808080
ENGINE_VERSION = 2  # à incrémenter quand les résultats d'analyse/conversion changent (relance les échecs EXP de l'indexeur NAS)


@dataclass
class FileAnalysis:
    rel_path: str
    format: str = ""
    width_mm: float | None = None
    height_mm: float | None = None
    stitches: int = 0
    colors: int = 0
    palette: list[str] | None = None
    exp_convertible: bool = False
    exp_error: str | None = None
    tags: tuple[str, ...] = ()
    title: str = ""
    error: str | None = None          # illisible
    thumb_png: bytes | None = None


def tags_for(rel_path: str, design=None) -> tuple[str, ...]:
    """Dossiers, noms FR/EN du vocabulaire trouvés dans le nom, format et classe de taille (repliés, triés)."""
    rel = unicodedata.normalize("NFC", rel_path)  # le chemin disque reste tel quel : seule la recherche est normalisée
    out = {extension_of(rel)}
    for seg in rel.split("/")[:-1]:
        out.add(fold_text(seg).strip())
        out.update(t for t in _SPLIT.split(fold_text(seg)) if len(t) > 1 and not t.isdigit())
    for t in name_tags(Path(rel).stem):
        out.update(v for v in (tag_names.vocab(t.name_fr) or (t.name_fr,)) if v)
    if design is not None and design.width_mm is not None:
        side = max(design.width_mm, design.height_mm)
        out.update(("petit", "small") if side < 60 else ("moyen", "medium") if side <= 150 else ("grand", "large"))
    return tuple(sorted({f for t in out if (f := fold_text(t).strip())}))


def _rgbs(design, path: str) -> list[int]:
    """Couleur par bloc ; un nuancier compagnon (.inf/.edr/.col) de même nom prime, comme dans l'Analyzer."""
    rgbs = [c.rgb if c else _GREY for c in design.colors] or [_GREY]
    comp = _FINDER.find(path).palettes
    nonempty = [i for i, b in enumerate(design.blocks) if not b.empty]
    for ext in palettes.PALETTE_EXTENSIONS:
        if ext not in comp:
            continue
        try:
            entries = inf.read_inf(comp[ext]).entries() if ext == "inf" else palettes.read_palette_file(comp[ext])
        except palettes.PaletteError:
            continue
        mapping = palettes.match_palette(entries, len(design.blocks), nonempty)
        if mapping:
            for i, e in mapping.items():
                if i < len(rgbs):
                    rgbs[i] = e.rgb
            break
    return rgbs


def analyze(path: str, rel_path: str, with_thumb: bool = False) -> FileAnalysis:
    d = read_design(path)
    fmt, title = extension_of(rel_path), Path(rel_path).stem
    if d.error:
        return FileAnalysis(rel_path, fmt, title=title, error=d.error)
    rgbs = _rgbs(d, path)
    palette = [f"#{rgbs[i] if i < len(rgbs) else rgbs[-1]:06x}" for i, b in enumerate(d.blocks) if not b.empty]
    # un .exp natif est la cible de la conversion : convertible d'office
    conv = None if fmt == "exp" else convert_to_exp(path)
    err = conv.error if conv is not None and not conv.ok else None
    thumb = None
    if with_thumb:
        try:
            # Pillow est optionnel côté NAS
            from core.preview.renderer import render_design
            img = render_design(d, rgbs, size=256)
            if img is not None:
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                thumb = buf.getvalue()
        except Exception:  # noqa: BLE001, S110 - une vignette ratée n'exclut pas le motif
            pass
    return FileAnalysis(rel_path, fmt, d.width_mm, d.height_mm, d.stitch_count, d.color_count, palette,
                        err is None, err, tags_for(rel_path, d), title, None, thumb)
