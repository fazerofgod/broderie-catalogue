"""Regroupement des formats d'un même design en UNE tuile (moteur pur, sans Qt ni écriture).

`plan(patterns)` calcule, pour chaque motif, son chef (`lead_id`, None = chef) et, pour un chef,
la source de son aperçu (`preview_id` : un membre, None = le chef lui-même ; `preview_image` :
une image compagnon). `load_inputs(db)` lit les entrées en lecture seule ; `apply(db)` écrit en base
(lead_id, preview_id, preview_img_*, family_id/size_*, migrations 004-005, 007) les seules différences retenues par `changes()`.

L'EXP est le format envoyé à la machine : tout EXP est son propre chef.
"""
from __future__ import annotations

import posixpath
import re
import sqlite3
import threading
from dataclasses import dataclass, field, replace
from typing import Iterable, Mapping

from core.db import Database, immediate
from core.formats.design import UNRELIABLE_ORIGINS
from core.machine import PROFILE, check_dims
from core.sizes import WORD_RANK, family_key, is_generic, parse_size
from core.variants import group_key

# Ordre d'aperçu couleur : fiables d'abord (par format), puis formats aux couleurs peu fiables.
COLOR_ORDER = ("vp3", "pes", "jef", "sew", "hus", "shv", "pec", "xxx", "pcs")
NO_COLOR_ORDER = ("dst", "emd", "vip")                  # listés, jamais aperçu couleur
EXP_RELIABLE_ORIGINS = frozenset({"inf", "edr", "col", "manual"})
_NO_COLOR_ORIGINS = frozenset({"exp", "dst", "emd", "vip"})
MIN_TOL_MM, REL_TOL = 2.0, 0.03
IDX_SIM, IDX_ASPECT_TOL = 0.90, 0.12       # famille « idx » : similarité cosinus mini / écart de rapport l/h
_IDX = re.compile(r"^(.*?)[ _-](\d{1,2})$")
SIZE_TOL_MM, SIZE_REL_TOL = 3.0, 0.06      # tolérance dimensions réelles / taille annoncée (familles)

FileRef = tuple[int, str]            # (folder_id, rel_path)
ImageRef = tuple[int, str]           # (folder_id, rel_path) d'un companion_file image


@dataclass(frozen=True)
class PatternIn:
    id: int
    format: str                                  # extension minuscule (« exp », « pes »…)
    files: tuple[FileRef, ...] = ()              # emplacements non manquants, hors sources synthétiques
    width_mm: float | None = None
    height_mm: float | None = None
    parse_error: str | None = None
    color_origins: frozenset[str] = frozenset()  # origines présentes dans color_block
    images: tuple[ImageRef, ...] = ()            # companion_file kind=image (principale d'abord)
    embedding: object = field(default=None, compare=False)   # np.ndarray normalisé (version courante) ou None


@dataclass(frozen=True)
class Assignment:
    lead_id: int | None = None            # None : chef de groupe (ou motif seul)
    preview_id: int | None = None         # chef seulement : membre fournissant l'aperçu (None = le chef)
    preview_image: ImageRef | None = None  # chef seulement : image compagnon (exclusif de preview_id)
    family_id: int | None = None          # famille de tailles : id de la représentante (toute la carte)
    size_label: str | None = None         # « 5X7 », « h93mm », « large »… (membres d'une famille)
    size_area: float | None = None        # mm² réels (sinon nominaux) ; sert au tri des tailles


# --- critères ----------------------------------------------------------------------------------
def _known(p: PatternIn) -> bool:
    return p.width_mm is not None and p.height_mm is not None


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= max(MIN_TOL_MM, REL_TOL * max(a, b))


def dims_state(a: PatternIn, b: PatternIn) -> str:
    """« compat » (connues des deux côtés et à max(2 mm, 3 %)), « incompat » ou « unknown »."""
    if not (_known(a) and _known(b)):
        return "unknown"
    ok = _close(a.width_mm, b.width_mm) and _close(a.height_mm, b.height_mm)  # type: ignore[arg-type]
    return "compat" if ok else "incompat"


def _distance(a: PatternIn, b: PatternIn) -> float:
    if not (_known(a) and _known(b)):
        return float("inf")
    return (abs(a.width_mm - b.width_mm) / max(a.width_mm, b.width_mm, 1e-6)      # type: ignore[operator]
            + abs(a.height_mm - b.height_mm) / max(a.height_mm, b.height_mm, 1e-6))  # type: ignore[operator]


def _keys(p: PatternIn) -> set[tuple[int, str]]:
    return {(fid, group_key(rel)) for fid, rel in p.files}


def _same_dir(a: PatternIn, b: PatternIn) -> bool:
    """Un emplacement de `a` et un de `b` de même clé dans le même dossier physique."""
    dirs_b = {(fid, group_key(rel), posixpath.dirname(rel)) for fid, rel in b.files}
    return any((fid, group_key(rel), posixpath.dirname(rel)) in dirs_b for fid, rel in a.files)


def _accepts(a: PatternIn, b: PatternIn) -> bool:
    """Deux motifs de même clé : même dossier (dimensions compatibles ou inconnues), sinon
    dimensions connues et compatibles des deux côtés."""
    st = dims_state(a, b)
    if st == "compat":
        return True
    return st == "unknown" and _same_dir(a, b)


def _format_rank(fmt: str) -> int:
    if fmt in COLOR_ORDER:
        return COLOR_ORDER.index(fmt)
    if fmt in NO_COLOR_ORDER:
        return len(COLOR_ORDER) + NO_COLOR_ORDER.index(fmt)
    return len(COLOR_ORDER) + len(NO_COLOR_ORDER)


def _lead_rank(p: PatternIn) -> tuple:
    """Meilleur chef d'un groupe sans EXP : format couleur, sans erreur de lecture."""
    return (p.parse_error is not None, _format_rank(p.format), p.id)


def _reliable_colors(p: PatternIn) -> bool:
    return bool(p.color_origins - UNRELIABLE_ORIGINS - _NO_COLOR_ORIGINS - {"default"})


# --- calcul --------------------------------------------------------------------------------------
def plan(patterns: Iterable[PatternIn], cancel: threading.Event | None = None
         ) -> dict[int, Assignment]:
    """Affectation de chaque motif (tous présents dans le résultat). Déterministe."""
    pats = sorted(patterns, key=lambda p: p.id)
    by_id = {p.id: p for p in pats}
    exps = [p for p in pats if p.format == "exp"]
    exp_by_key: dict[tuple[int, str], list[PatternIn]] = {}
    for e in exps:
        for k in _keys(e):
            exp_by_key.setdefault(k, []).append(e)
    members: dict[int, list[PatternIn]] = {e.id: [] for e in exps}      # chef -> membres
    orphans: list[PatternIn] = []
    for p in pats:
        if cancel is not None and cancel.is_set():
            return {}
        if p.format == "exp":
            continue
        cands = {e.id: e for k in _keys(p) for e in exp_by_key.get(k, ())}
        if p.format == "vip":                       # jamais analysé : seulement si EXP unique
            chosen = next(iter(cands.values())) if len(cands) == 1 else None
        else:
            ok = [e for e in cands.values() if _accepts(p, e)]
            chosen = min(ok, key=lambda e: (not _same_dir(p, e), _distance(p, e), e.id)) \
                if ok else None
        if chosen is None:
            orphans.append(p)
        else:
            members[chosen.id].append(p)
    groups: list[tuple[PatternIn, list[PatternIn]]] = [(e, members[e.id]) for e in exps]
    groups += _group_without_exp(orphans)
    out: dict[int, Assignment] = {}
    for lead, mem in groups:
        mem = sorted(mem, key=_lead_rank)
        out[lead.id] = _preview(lead, mem)
        for m in mem:
            out[m.id] = Assignment(lead.id)
    for p in pats:                                   # garde-fou : tout motif a une affectation
        out.setdefault(p.id, Assignment())
    _families(out, by_id)
    assert set(out) == set(by_id)
    return out


# --- familles de tailles (passe 2, sur les chefs de carte) -------------------------------------------
def _nominal(info) -> tuple[float | None, float | None]:
    return info.w_mm, info.h_mm


def _fits_label(p: PatternIn, info) -> bool:
    """Dimensions réelles cohérentes avec la taille annoncée (inconnues : acceptées)."""
    if not _known(p) or info.kind == "word":
        return True
    w, h = sorted((p.width_mm, p.height_mm))                      # type: ignore[type-var]
    tol = lambda n: max(SIZE_TOL_MM, SIZE_REL_TOL * n)           # noqa: E731
    if info.kind == "hoop_in":                                   # doit tenir dans le cerceau annoncé
        nw, nh = sorted((info.w_mm, info.h_mm))                  # type: ignore[type-var]
        return w <= nw + tol(nw) and h <= nh + tol(nh)
    if info.kind == "h_mm":                                      # hauteur annoncée (ou tourné)
        return any(abs(d - info.h_mm) <= tol(info.h_mm) for d in (w, h))   # type: ignore[operator]
    nw, nh = sorted((info.w_mm, info.h_mm))                      # type: ignore[type-var]
    return abs(w - nw) <= tol(nw) and abs(h - nh) <= tol(nh)


def _nominal_area(info) -> float | None:
    if info.kind == "word":
        return float(WORD_RANK[info.label])
    if info.kind == "h_mm":
        return info.h_mm
    return info.w_mm * info.h_mm if info.w_mm and info.h_mm else None


def _real_area(p: PatternIn, info) -> float | None:
    if _known(p):
        return round(p.width_mm * p.height_mm, 2)               # type: ignore[operator]
    if info.kind in ("hoop_in", "mm"):
        return round(info.w_mm * info.h_mm, 2)
    return None


def _order_ok(items: list[tuple[PatternIn, object]]) -> bool:
    """Tailles annoncées croissantes => aires réelles croissantes (aux tolérances près)."""
    for pa, ia in items:
        for pb, ib in items:
            na, nb = _nominal_area(ia), _nominal_area(ib)
            if na is None or nb is None or not na < nb or not (_known(pa) and _known(pb)):
                continue
            if ia.kind == "word":
                continue
            ra, rb = pa.width_mm * pa.height_mm, pb.width_mm * pb.height_mm   # type: ignore[operator]
            if ra > rb * (1 + 2 * SIZE_REL_TOL) + 1.0:
                return False
    return True


def _fits_machine(p: PatternIn) -> bool:
    return _known(p) and check_dims(p.width_mm, p.height_mm, PROFILE).hoop is not None  # type: ignore[arg-type]


def _families(out: dict[int, Assignment], by_id: Mapping[int, PatternIn]) -> None:
    """Regroupe en famille les chefs de carte qui sont des tailles d'un même dessin : même source,
    même clé de famille (dossier, jetons de taille retirés), même nature de jeton, >= 2 tailles
    distinctes, dimensions cohérentes avec les tailles annoncées. Modifie `out` sur place."""
    buckets: dict[tuple, list[tuple[PatternIn, object]]] = {}
    for pid, a in out.items():
        p = by_id[pid]
        if a.lead_id is not None or not p.files:
            continue
        for fid, rel in p.files[:1]:
            info = parse_size(posixpath.splitext(posixpath.basename(rel))[0])
            if info.label is None:
                continue
            key = family_key(rel, words=info.kind == "word")
            if key is None or not _fits_label(p, info):
                continue
            buckets.setdefault((fid, key, "size" if info.kind in ("hoop_in", "mm") else info.kind), []).append((p, info))
    cards: dict[int, list[int]] = {}
    for pid, a in out.items():
        if a.lead_id is not None:
            cards.setdefault(a.lead_id, []).append(pid)
    for items in buckets.values():
        if len({i.label for _, i in items}) < 2 or not _order_ok(items):
            continue
        ranked = sorted(items, key=lambda t: (_real_area(*t) is None, _real_area(*t) or 0.0, t[0].id))
        fitting = [t for t in ranked if _fits_machine(t[0])]
        rep = (fitting or ranked)[-1][0]
        for p, info in items:
            area = _real_area(p, info)
            for mid in (p.id, *cards.get(p.id, ())):
                out[mid] = replace(out[mid], family_id=rep.id, size_label=info.label, size_area=area)
    _idx_families(out, by_id, cards)


def _idx_confirmed(items: list[tuple[PatternIn, int]]) -> list[tuple[PatternIn, int]]:
    """Membres retenus d'un groupe « suffixe d'index » (items triés par index ; chef = premier)."""
    head = items[0]
    if head[1] != 0:      # fichier de base requis : une série `chiffre-1`, `chiffre-2` sans base reste séparée
        return []
    if all(p.embedding is not None for p, _ in items):
        return [t for t in items if float(t[0].embedding @ head[0].embedding) >= IDX_SIM]   # type: ignore[operator]
    if not _known(head[0]):
        return []
    r0 = head[0].width_mm / head[0].height_mm                # type: ignore[operator]
    return [t for t in items if _known(t[0])
            and abs(t[0].width_mm / t[0].height_mm - r0) <= IDX_ASPECT_TOL * r0]   # type: ignore[operator]


def _idx_families(out: dict[int, Assignment], by_id: Mapping[int, PatternIn],
                  cards: Mapping[int, list[int]]) -> None:
    """Famille « idx » : `fleur`, `fleur-2`, `fleur_3` (suffixe d'index 1-2 chiffres, base non
    générique, même dossier source, fichier de base sans suffixe présent) confirmés par l'empreinte
    visuelle (cosinus >= 0,90) ou, sans empreintes, par le rapport l/h à ±12 %. Libellé : dimensions réelles, sinon n°."""
    buckets: dict[tuple, list[tuple[PatternIn, int]]] = {}
    for pid, a in out.items():
        p = by_id[pid]
        if a.lead_id is not None or a.family_id is not None or not p.files:
            continue
        fid, rel = p.files[0]
        stem = parse_size(posixpath.splitext(posixpath.basename(rel))[0], words=False).stem_clean
        m = _IDX.match(stem)
        base, idx = (m.group(1), int(m.group(2))) if m else (stem, 0)
        if not is_generic(base):
            buckets.setdefault((fid, posixpath.dirname(rel).lower(), base), []).append((p, idx))
    for items in buckets.values():
        items = _idx_confirmed(sorted(items, key=lambda t: (t[1], t[0].id)))
        if len(items) < 2 or items[-1][1] == 0:         # au moins un vrai suffixe d'index
            continue
        ranked = sorted(items, key=lambda t: (not _known(t[0]), (t[0].width_mm or 0) * (t[0].height_mm or 0), t[1], t[0].id))
        dims = [f"{round(p.width_mm)}×{round(p.height_mm)} mm" if _known(p) else None for p, _ in ranked]   # type: ignore[arg-type]
        dup = len(set(dims)) < len(dims) or None in dims
        fitting = [t for t in ranked if _fits_machine(t[0])]
        rep = (fitting or ranked)[-1][0]
        order = {t[0].id: n for n, t in enumerate(sorted(items, key=lambda t: (t[1], t[0].id)), 1)}
        for (p, _), d in zip(ranked, dims):
            area = round(p.width_mm * p.height_mm, 2) if _known(p) else None   # type: ignore[operator]
            for mid in (p.id, *cards.get(p.id, ())):
                out[mid] = replace(out[mid], family_id=rep.id, size_area=area,
                                   size_label=f"n°{order[p.id]}" if dup else d)


def _group_without_exp(orphans: list[PatternIn]) -> list[tuple[PatternIn, list[PatternIn]]]:
    """Regroupe entre eux les motifs sans EXP (même clé, dimensions compatibles) ; chef = meilleur
    format couleur. Motifs aux dimensions inconnues (VIP…) : rattachés seulement sans ambiguïté."""
    ordered = sorted(orphans, key=_lead_rank)
    clusters: list[list[PatternIn]] = []            # le premier membre est la graine (meilleur format)
    by_key: dict[tuple[int, str], set[int]] = {}    # clé -> indices des groupes qui la portent

    def put(p: PatternIn, i: int) -> None:
        clusters[i].append(p)
        for k in _keys(p):
            by_key.setdefault(k, set()).add(i)

    def new(p: PatternIn) -> None:
        clusters.append([])
        put(p, len(clusters) - 1)

    def sharing(p: PatternIn) -> list[int]:
        return sorted({i for k in _keys(p) for i in by_key.get(k, ())})

    for p in (q for q in ordered if _known(q)):
        for i in sharing(p):
            if dims_state(p, clusters[i][0]) == "compat":
                put(p, i)
                break
        else:
            new(p)
    for p in (q for q in ordered if not _known(q)):
        near = sharing(p)
        known_near = [i for i in near if _known(clusters[i][0])]
        if p.format == "vip" or known_near:          # dimensions inconnues : unique candidat requis
            pick = near[0] if len(near) == 1 else None
        else:
            same = [i for i in near if _same_dir(p, clusters[i][0])]
            pick = same[0] if len(same) == 1 else None
        if pick is not None:
            put(p, pick)
        else:
            new(p)
    out = []
    for c in clusters:
        lead = min(c, key=_lead_rank)
        out.append((lead, [m for m in c if m.id != lead.id]))
    return out


def _preview(lead: PatternIn, members: list[PatternIn]) -> Assignment:
    """(a) chef EXP à couleurs fiables ; (b) membre couleur ; (c) image compagnon ; (d) le chef."""
    if lead.format == "exp" and lead.color_origins & EXP_RELIABLE_ORIGINS:
        return Assignment()
    pool = [lead, *members] if lead.format != "exp" else list(members)
    colored = [m for m in pool if m.format in COLOR_ORDER and m.parse_error is None]
    if colored:
        best = min(colored, key=lambda m: (not _reliable_colors(m), COLOR_ORDER.index(m.format), m.id))
        return Assignment(preview_id=None if best.id == lead.id else best.id)
    for p in (lead, *members):
        if p.images:
            return Assignment(preview_image=p.images[0])
    return Assignment()


def changes(current: Mapping[int, Assignment], planned: Mapping[int, Assignment]
            ) -> dict[int, Assignment]:
    """Seulement les motifs dont l'affectation diffère (absent de `current` = tout NULL)."""
    empty = Assignment()
    return {pid: a for pid, a in planned.items() if current.get(pid, empty) != a}


# --- lecture en base (lecture seule) -----------------------------------------------------------------
def load_inputs(db: Database, cancel: threading.Event | None = None) -> list[PatternIn]:
    """Entrées du moteur : fichiers non manquants des sources non synthétiques, origines de
    couleur, images compagnons. Uniquement des SELECT (aucune écriture)."""
    c = db.connection()
    files: dict[int, list[FileRef]] = {}
    for r in c.execute(
            "SELECT pf.pattern_id AS pid, pf.folder_id AS fid, pf.rel_path AS rel FROM pattern_file pf "
            "JOIN source_folder sf ON sf.id=pf.folder_id WHERE pf.missing_since IS NULL "
            "AND sf.synthetic=0 ORDER BY pf.pattern_id, pf.folder_id, pf.rel_path"):
        files.setdefault(r["pid"], []).append((r["fid"], r["rel"]))
    if cancel is not None and cancel.is_set():
        return []
    origins: dict[int, set[str]] = {}
    for r in c.execute("SELECT DISTINCT pattern_id AS pid, origin FROM color_block"):
        origins.setdefault(r["pid"], set()).add(r["origin"])
    images: dict[int, list[ImageRef]] = {}
    for r in c.execute("SELECT pattern_id AS pid, folder_id AS fid, rel_path AS rel FROM companion_file "
                       "WHERE kind='image' ORDER BY pattern_id, is_primary DESC, id"):
        images.setdefault(r["pid"], []).append((r["fid"], r["rel"]))
    embs = _embeddings(c)
    return [PatternIn(r["id"], r["format"], tuple(files.get(r["id"], ())), r["width_mm"],
                      r["height_mm"], r["parse_error"], frozenset(origins.get(r["id"], ())),
                      tuple(images.get(r["id"], ())), embs.get(r["id"]))
            for r in c.execute("SELECT id, format, width_mm, height_mm, parse_error FROM pattern "
                               "ORDER BY id")]


def _embeddings(c) -> dict[int, object]:
    """Empreintes visuelles de la version courante (vide si table/modèle absents ou blob invalide)."""
    from core import vision
    out: dict[int, object] = {}
    try:
        for r in c.execute("SELECT pattern_id, embedding FROM pattern_vision WHERE version=?",
                           (vision.EMBED_VERSION,)):
            try:
                out[r["pattern_id"]] = vision.unpack_embedding(r["embedding"])
            except ValueError:
                pass
    except sqlite3.OperationalError as exc:             # table absente : pas d'empreintes ; verrou ou corruption : erreur visible
        if "no such table" in str(exc):
            return {}
        raise
    return out


def plan_from_db(db: Database, cancel: threading.Event | None = None) -> dict[int, Assignment]:
    return plan(load_inputs(db, cancel), cancel)


def current(db: Database) -> dict[int, Assignment]:
    """Affectations enregistrées (chefs sans aperçu particulier omis)."""
    return {r["id"]: Assignment(r["lead_id"], r["preview_id"],
                                None if r["fid"] is None else (r["fid"], r["rel"]),
                                r["family_id"], r["size_label"], r["size_area"])
            for r in db.connection().execute(
                "SELECT id, lead_id, preview_id, preview_img_folder AS fid, preview_img_rel AS rel, "
                "family_id, size_label, size_area FROM pattern "
                "WHERE lead_id IS NOT NULL OR preview_id IS NOT NULL OR preview_img_folder IS NOT NULL "
                "OR family_id IS NOT NULL OR size_label IS NOT NULL OR size_area IS NOT NULL")}


def apply(db: Database, cancel: threading.Event | None = None) -> int:
    """Recalcule le regroupement et écrit les différences (atomique) ; nombre de lignes modifiées."""
    planned = plan_from_db(db, cancel)
    if cancel is not None and cancel.is_set():
        return 0
    diff = changes(current(db), planned)
    if not diff:
        return 0
    with immediate(db.connection()) as c:
        c.executemany(
            "UPDATE pattern SET lead_id=(SELECT id FROM pattern WHERE id=?), "
            "preview_id=(SELECT id FROM pattern WHERE id=?), "
            "preview_img_folder=(SELECT id FROM source_folder WHERE id=?), preview_img_rel=?, "
            "family_id=(SELECT id FROM pattern WHERE id=?), size_label=?, size_area=? WHERE id=?",
            [(a.lead_id, a.preview_id, *(a.preview_image or (None, None)), a.family_id, a.size_label,
              a.size_area, pid) for pid, a in diff.items()])
    return len(diff)
