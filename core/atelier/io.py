"""Entrées/sorties de l'Atelier : ouverture d'un fichier en document, export d'une page."""
from __future__ import annotations

import io
import os

import pyembroidery as pe

from core.atelier.document import AtelierDoc, Page, StitchObject, flatten, new_doc
from core.formats.exp import exp_to_pattern
from core.i18n import tr
from core.palettes import default_rgb

EMB_FORMATS = ("exp", "pes", "dst", "jef", "vp3")


def library_colors(db, path: str) -> dict[int, int]:
    """{bloc: rgb} du catalogue (les couleurs des vignettes, corrections comprises) pour le fichier `path` ; {} s'il n'est pas indexé."""
    from core.repos import MotifRepo
    for cand in dict.fromkeys((path, os.path.realpath(path))):
        row = db.connection().execute(
            "SELECT f.pattern_id FROM pattern_file f JOIN source_folder s ON s.id=f.folder_id WHERE f.missing_since IS NULL "
            "AND rtrim(s.path, '/') || '/' || f.rel_path = ?", (cand,)).fetchone()
        if row:
            return {c.idx: c.rgb for c in MotifRepo(db).colors(row[0])}
    return {}


def split_blocks(pat: pe.EmbPattern, stem: str, palette: dict[int, int] | None = None) -> list[StitchObject]:
    """Un objet par bloc de couleur (comme ZigZag). Fil du bloc : le catalogue (si ses couleurs couvrent tous les blocs), sinon
    celui du fichier, sinon la couleur par défaut du catalogue (EXP, DST : formats sans couleurs)."""
    groups: list[list] = [[]]
    for s in pat.stitches:
        c = s[2] & pe.COMMAND_MASK
        if c == pe.COLOR_CHANGE:
            groups.append([])
        elif c != pe.END:
            groups[-1].append(list(s))
    full = bool(palette) and all(i in palette for i in range(len(groups)))
    objs = []
    for i, g in enumerate(groups):
        if not any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in g):
            continue
        part = pe.EmbPattern()
        part.stitches = g
        t = pe.EmbThread()
        t.color = palette[i] if full else int(pat.threadlist[i].color) & 0xFFFFFF if i < len(pat.threadlist) else default_rgb(i)
        part.threadlist.append(t)
        objs.append(StitchObject(part, f"{len(objs) + 1} · {stem}"))
    if len(objs) == 1:
        objs[0].name = stem
    return objs


def open_path(path: str, palette: dict[int, int] | None = None) -> AtelierDoc:
    """Lit un fichier, le centre sur l'origine, un objet par bloc de couleur ; ValueError si illisible (le choix du cadre revient à l'UI).
    `palette` : couleurs du catalogue par bloc (`library_colors`)."""
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        if ext == "exp":
            with open(path, "rb") as f:
                pat = exp_to_pattern(f.read())
        else:
            pat = pe.read(path)
    except Exception as exc:  # noqa: BLE001 - toute panne de lecture devient ValueError
        raise ValueError(tr("Fichier illisible : {error}", error=exc)) from exc
    if pat is None or pat.count_stitch_commands(pe.STITCH) == 0:
        raise ValueError(tr("Fichier illisible : aucun point."))
    pat.move_center_to_origin()
    stem = os.path.splitext(os.path.basename(path))[0]
    doc = new_doc(stem)
    doc.pages[0].objects.extend(split_blocks(pat, stem, palette))
    doc.path = path
    doc.substitute_colors = ext in ("exp", "dst") and not palette
    return doc


def export(page: Page, path: str, fmt: str, hat: bool = False, opts: dict | None = None) -> None:
    """Écrit la page aplatie dans `path` ; EXP via l'encodeur contrôlé de l'application."""
    if fmt not in EMB_FORMATS:
        raise ValueError(tr("Format inconnu : {fmt}", fmt=fmt))
    pat = flatten(page, hat, opts)
    if pat.count_stitch_commands(pe.STITCH) == 0:
        raise ValueError(tr("Rien à exporter : aucun point."))
    if fmt == "exp":
        from core.bernina_export import build_exp
        data = build_exp(pat).data
    else:
        buf = io.BytesIO()
        getattr(pe, f"write_{fmt}")(pat, buf)
        data = buf.getvalue()
    # encodage complet puis remplacement atomique : un échec ne laisse jamais un fichier tronqué
    tmp = path + ".part"            # open() et non mkstemp : droits usuels (umask), pas 0600
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
