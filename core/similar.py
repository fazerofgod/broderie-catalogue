"""Motifs « similaires » d'un motif : mêmes dossier, famille de tailles ou radical proche (sans Qt)."""
from __future__ import annotations

import json
import posixpath
import threading

import numpy as np

from core import sizes, variants, vision
from core.models import Filtres
from core.repos.motifs import MotifRepo, empty_sql
from core.textutil import escape_like

MIN_PREFIX = 4


def _radical(rel: str) -> str:
    info = sizes.parse_size(variants.stem_of(rel), words=False)
    return "" if sizes.is_generic(info.stem_clean) else variants.norm_name(info.stem_clean)


def _prefix(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


_SQL = ("SELECT p.id, p.color_count, pf.folder_id, pf.rel_path FROM pattern p "
        "JOIN pattern_file pf ON pf.pattern_id=p.id AND pf.missing_since IS NULL "
        "WHERE p.lead_id IS NULL AND NOT " + empty_sql("p.id"))


def similar_in_folder(db, pattern_id: int, *, same_colors: bool = True) -> list[int]:
    con = db.connection()
    me = con.execute(_SQL + " AND p.id=?", (pattern_id,)).fetchall()
    out: set[int] = set()
    for m in me:
        folder, d = m["folder_id"], posixpath.dirname(m["rel_path"])
        if d:                                   # même dossier direct : ni autre dossier ni sous-dossier
            q, args = " AND pf.rel_path LIKE ? ESCAPE '\\' AND pf.rel_path NOT LIKE ? ESCAPE '\\'", (
                escape_like(d) + "/%", escape_like(d) + "/%/%")
        else:                                   # racine du dossier suivi
            q, args = " AND pf.rel_path NOT LIKE '%/%'", ()
        rows = con.execute(_SQL + " AND pf.folder_id=?" + q, (folder, *args)).fetchall()
        fam, rad = sizes.family_key(m["rel_path"]), _radical(m["rel_path"])
        for r in rows:
            if (r["id"] == pattern_id or posixpath.dirname(r["rel_path"]) != d
                    or (same_colors and (not r["color_count"] or r["color_count"] != m["color_count"]))):
                continue
            if (fam is not None and sizes.family_key(r["rel_path"]) == fam) or (
                    rad and _prefix(rad, _radical(r["rel_path"])) >= MIN_PREFIX):
                out.add(r["id"])
    return sorted(out)


# --- toute la bibliothèque ----------------------------------------------------------------------------------
_cache: dict[str, tuple[tuple, list[int], np.ndarray]] = {}      # base -> (empreinte du contenu, ids, matrice)
_lock = threading.Lock()


def _matrix(db) -> tuple[list[int], np.ndarray]:
    c = db.connection()
    fp = tuple(c.execute("SELECT count(*), coalesce(max(computed_at),''), total(pattern_id) FROM pattern_vision "
                         "WHERE version=?", (vision.EMBED_VERSION,)).fetchone())
    with _lock:
        hit = _cache.get(str(db.path))
        if hit and hit[0] == fp:
            return hit[1], hit[2]
    from core.grouping import _embeddings
    emb = _embeddings(c)
    ids = sorted(emb)
    mat = np.stack([emb[i] for i in ids]) if ids else np.zeros((0, vision.EMBED_DIM), np.float32)
    with _lock:
        _cache[str(db.path)] = (fp, ids, mat)
    return ids, mat


def _heuristic(db, unit: int, visible: set[int]) -> dict[int, float]:
    c = db.connection()
    me = c.execute("SELECT width_mm w, height_mm h, color_count n FROM pattern WHERE id=?", (unit,)).fetchone()
    rel = c.execute("SELECT rel_path FROM pattern_file WHERE pattern_id=? ORDER BY missing_since IS NOT NULL, rel_path",
                    (unit,)).fetchone()
    rad = _radical(rel[0]) if rel else ""
    near = lambda a, b: bool(a and b) and abs(a - b) <= 0.1 * max(a, b)      # noqa: E731
    out: dict[int, float] = {}
    for r in c.execute("SELECT p.id, p.width_mm w, p.height_mm h, p.color_count n, (SELECT rel_path FROM pattern_file "
                       "WHERE pattern_id=p.id ORDER BY missing_since IS NOT NULL, rel_path LIMIT 1) rel FROM pattern p "
                       "WHERE p.id IN (SELECT value FROM json_each(?))", (json.dumps(sorted(visible)),)):
        name = bool(rad and r["rel"] and _prefix(rad, _radical(r["rel"])) >= MIN_PREFIX)
        dims = near(me["w"], r["w"]) and near(me["h"], r["h"])
        cols = bool(me["n"]) and me["n"] == r["n"]
        if name or (dims and cols):
            out[r["id"]] = 3 * name + 2 * dims + cols
    return out


def similar_in_library(db, pattern_id: int, limit: int = 60) -> list[int]:
    """Ids d'unités visibles proches de `pattern_id`, du plus ressemblant au moins : cosinus des empreintes
    visuelles si le motif en a, sinon heuristique (radical du nom, dimensions ±10 %, nombre de couleurs).
    Exclut le motif, sa carte/unité, les fusionnés, vides et manquants."""
    c = db.connection()
    row = c.execute("SELECT unit_id FROM pattern WHERE id=?", (pattern_id,)).fetchone()
    if row is None:
        return []
    unit = row["unit_id"]
    where, args = MotifRepo._where(Filtres())
    visible = {r[0] for r in c.execute(f"SELECT p.id FROM pattern p{where}", args)} - {unit}
    ids, mat = _matrix(db)
    unit_of = dict(c.execute("SELECT id, unit_id FROM pattern WHERE id IN (SELECT value FROM json_each(?))",
                             (json.dumps(ids),)).fetchall()) if ids else {}
    mine = [k for k, i in enumerate(ids) if unit_of.get(i) == unit]
    if mine:
        best = (mat @ mat[mine].T).max(axis=1)
        score: dict[int, float] = {}
        for k, i in enumerate(ids):
            u = unit_of.get(i)
            if u in visible and (u not in score or best[k] > score[u]):
                score[u] = float(best[k])
    else:
        score = {u: s for u, s in _heuristic(db, unit, visible).items()}
    return [u for u, _ in sorted(score.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]
