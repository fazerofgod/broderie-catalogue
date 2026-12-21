"""Entrées/sorties de l'Atelier : ouverture d'un fichier en document, export d'une page."""
from __future__ import annotations

import io
import os

import pyembroidery as pe

from core.atelier.document import AtelierDoc, Page, StitchObject, color_runs, flatten, new_doc
from core.formats.exp import exp_to_pattern
from core.i18n import tr
from core.palettes import PaletteEntry, default_rgb, name_for_rgb

EMB_FORMATS = ("exp", "pes", "dst", "jef", "vp3")
MULTI_FORMATS = ("pes", "dst", "exp", "jef", "vp3", "xxx", "svg")      # « Exporter en plusieurs formats »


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
    # encodage complet puis remplacement atomique : un échec ne laisse jamais un fichier tronqué
    _write_atomic(path, _encode(pat, fmt))


def _encode(pat: pe.EmbPattern, fmt: str) -> bytes:
    if fmt == "exp":
        from core.bernina_export import build_exp
        return build_exp(pat).data
    buf = io.BytesIO()
    getattr(pe, f"write_{fmt}")(pat, buf)
    return buf.getvalue()


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".part"            # open() et non mkstemp : droits usuels (umask), pas 0600
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_companions(page: Page, exp_path: str, hat: bool = False, opts: dict | None = None) -> list[str]:
    """INF (fils de l'Atelier) + BMP à côté de l'EXP déjà écrit `exp_path`, même radical ; retourne les chemins écrits."""
    return _write_inf_bmp(flatten(page, hat, opts), exp_path)


def _write_inf_bmp(pat: pe.EmbPattern, exp_path: str) -> list[str]:
    from core.bernina_export import prepare_trio
    threads = [PaletteEntry(rgb, name_for_rgb(rgb)) for rgb, _runs in color_runs(pat)]
    payload = prepare_trio(exp_path, threads).payload
    out = []
    for ext in (".INF", ".BMP"):
        dest = os.path.splitext(exp_path)[0] + ext
        _write_atomic(dest, payload[ext])
        out.append(dest)
    return out


def export_many(pat: pe.EmbPattern, folder: str, stem: str, formats: list[str]) -> tuple[list[str], dict[str, str]]:
    """Écrit `pat` (déjà aplati) dans chaque format de `formats`, même radical (« stem (2) » si un des fichiers existe) ;
    EXP : trio EXP + INF + BMP. Retourne (fichiers écrits, {format: erreur}) ; un échec n'arrête pas les autres formats."""
    exts = {f: (".exp", ".inf", ".bmp") if f == "exp" else (f".{f}",) for f in formats}
    names = {n.casefold() for n in os.listdir(folder)}
    n, name = 1, stem
    while any(f"{name}{e}".casefold() in names for es in exts.values() for e in es):
        n += 1
        name = f"{stem} ({n})"
    written: list[str] = []
    errors: dict[str, str] = {}
    for fmt in formats:
        path = os.path.join(folder, f"{name}.{fmt}")
        try:
            _write_atomic(path, _encode(pat, fmt))
            written.append(path)
            if fmt == "exp":
                written += _write_inf_bmp(pat, path)
        except Exception as exc:  # noqa: BLE001 - l'erreur est rapportée par format
            errors[fmt] = str(exc)
    return written, errors
