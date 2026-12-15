"""Entrées/sorties de l'Atelier : ouverture d'un fichier en document, export d'une page."""
from __future__ import annotations

import os

import pyembroidery as pe

from core.atelier.document import AtelierDoc, Page, StitchObject, flatten, new_doc
from core.formats.exp import exp_to_pattern

EMB_FORMATS = ("exp", "pes", "dst", "jef", "vp3")


def open_path(path: str) -> AtelierDoc:
    """Lit un fichier, le centre sur l'origine ; ValueError si illisible (le choix du cadre revient à l'UI)."""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        if ext == "exp":
            with open(path, "rb") as f:
                pat = exp_to_pattern(f.read())
        else:
            pat = pe.read(path)
    except Exception as exc:  # noqa: BLE001 - toute panne de lecture devient ValueError
        raise ValueError(f"Fichier illisible : {exc}") from exc
    if pat is None or pat.count_stitch_commands(pe.STITCH) == 0:
        raise ValueError("Fichier illisible : aucun point.")
    pat.move_center_to_origin()
    stem = os.path.splitext(os.path.basename(path))[0]
    doc = new_doc(stem)
    doc.pages[0].objects.append(StitchObject(pat, stem))
    doc.path = path
    return doc


def export(page: Page, path: str, fmt: str) -> None:
    """Écrit la page aplatie dans `path` ; EXP via l'encodeur contrôlé de l'application."""
    if fmt not in EMB_FORMATS:
        raise ValueError(f"Format inconnu : {fmt}")
    pat = flatten(page)
    if pat.count_stitch_commands(pe.STITCH) == 0:
        raise ValueError("Rien à exporter : aucun point.")
    if fmt == "exp":
        from core.bernina_export import build_exp
        with open(path, "wb") as f:
            f.write(build_exp(pat).data)
    else:
        getattr(pe, f"write_{fmt}")(pat, path)
