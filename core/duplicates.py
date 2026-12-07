"""Doublons de contenu (mêmes points sous des noms / sha différents) et fusion non destructive (sans Qt).

La fusion copie les métadonnées vers le motif conservé et masque l'autre (table pattern_merge) : aucun fichier ni
ligne `pattern` n'est supprimé, `unmerge` rend le motif visible (les métadonnées déjà copiées restent)."""
from __future__ import annotations

import hashlib
from array import array
from typing import Callable, Iterable

from core import embroidery
from core.db import immediate
from core.formats.reader import read_design
from core.repos.merges import MergeRepo
from core.repos.motifs import _UNIT, empty_sql

_CANDIDATES = (
    f"SELECT p.id, p.stitch_count, p.color_count, ROUND(p.width_mm,1) AS w, ROUND(p.height_mm,1) AS h FROM pattern p "
    f"WHERE {_UNIT} AND p.stitch_count IS NOT NULL AND p.color_count IS NOT NULL AND p.width_mm IS NOT NULL "
    f"AND p.height_mm IS NOT NULL AND p.parse_error IS NULL AND NOT {empty_sql('p.id')}")


def fingerprint(path: str) -> str | None:
    """Empreinte des points : déplacements relatifs entiers + séparateurs de couleur, indépendante de la position,
    des en-têtes et du format. None si illisible."""
    d = read_design(path)
    if not d.ok:
        return None
    h = hashlib.sha1()
    prev = None
    for blk in d.blocks:
        if blk.empty:
            continue
        buf = array("i", [1 << 30])                         # changement de couleur
        for run in blk.runs:
            for x, y in run:
                cur = (round(x), round(y))
                if prev is not None:
                    buf.extend((cur[0] - prev[0], cur[1] - prev[1]))
                prev = cur
        h.update(buf.tobytes())
    return h.hexdigest()


def find_duplicates(db, progress: Callable[[int, int], None] | None = None, cancel=None) -> list[list[int]]:
    """Groupes d'ids d'unité de même contenu (≥ 2). `cancel` : objet avec `is_set()` ; `progress(fait, total)`."""
    buckets: dict[tuple, list[int]] = {}
    for r in db.connection().execute(_CANDIDATES):
        buckets.setdefault((r["stitch_count"], r["color_count"], r["w"], r["h"]), []).append(r["id"])
    todo = [ids for ids in buckets.values() if len(ids) > 1]
    total, done = sum(len(g) for g in todo), 0
    groups: list[list[int]] = []
    for ids in todo:
        by_fp: dict[str, list[int]] = {}
        for pid in ids:
            if cancel is not None and cancel.is_set():
                return sorted(groups)
            path = embroidery.pattern_path(db, pid)
            fp = fingerprint(path) if path else None
            if fp:
                by_fp.setdefault(fp, []).append(pid)
            done += 1
            if progress:
                progress(done, total)
        groups += [sorted(g) for g in by_fp.values() if len(g) > 1]
    return sorted(groups)


def _unit_rows(c, unit_id: int) -> list[int]:
    return [r[0] for r in c.execute("SELECT id FROM pattern WHERE unit_id=?", (unit_id,))]


def merge(db, kept_id: int, merged_ids: Iterable[int]) -> list[str]:
    """Transfère tags, favori, notes, historique d'envoi, journal, bobines, orientation, correction, collections et
    file vers `kept_id`, puis masque les fusionnés. Retourne les sha masqués."""
    c = db.connection()
    merged = [m for m in dict.fromkeys(merged_ids) if m != kept_id]
    with immediate(c):
        kept_rows = _unit_rows(c, kept_id)
        for mid in merged:
            rows = _unit_rows(c, mid)
            if not rows:
                continue
            marks = ",".join("?" * len(rows))
            for tid, *rest in c.execute(f"SELECT tag_id, source, confidence, rejected FROM pattern_tag "
                                        f"WHERE pattern_id IN ({marks})", rows).fetchall():
                c.execute("INSERT OR IGNORE INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                          "VALUES(?,?,?,?,?)", (kept_id, tid, *rest))
            if c.execute(f"SELECT 1 FROM pattern WHERE id IN ({marks}) AND favorite=1", rows).fetchone():
                c.execute("UPDATE pattern SET favorite=1 WHERE id=?", (kept_id,))
            kn = c.execute("SELECT notes FROM pattern WHERE id=?", (kept_id,)).fetchone()[0].strip()
            mn = c.execute("SELECT notes FROM pattern WHERE id=?", (mid,)).fetchone()[0].strip()
            if mn and mn not in kn:
                c.execute("UPDATE pattern SET notes=? WHERE id=?", ("\n".join(x for x in (kn, mn) if x), kept_id))
            for t in ("send_history", "embroidery_log"):
                c.execute(f"UPDATE {t} SET pattern_id=? WHERE pattern_id IN ({marks})", (kept_id, *rows))
            c.execute("INSERT OR IGNORE INTO pattern_spool(pattern_id, block_index, spool_id) "
                      "SELECT ?, block_index, spool_id FROM pattern_spool WHERE pattern_id=?", (kept_id, mid))
            c.execute("INSERT OR IGNORE INTO pattern_orientation(pattern_id, quarter_turns, source, score) "
                      "SELECT ?, quarter_turns, source, score FROM pattern_orientation WHERE pattern_id=?",
                      (kept_id, mid))
            c.execute("INSERT OR IGNORE INTO pattern_fix(pattern_id, scale, quarter_turns, trim, width_mm, height_mm) "
                      "SELECT ?, scale, quarter_turns, trim, width_mm, height_mm FROM pattern_fix WHERE pattern_id=?",
                      (kept_id, mid))
            for cid, in c.execute(f"SELECT collection_id FROM collection_item WHERE pattern_id IN ({marks})",
                                  rows).fetchall():
                c.execute("INSERT OR IGNORE INTO collection_item(collection_id, pattern_id) VALUES(?,?)",
                          (cid, kept_id))
            q = c.execute(f"SELECT MIN(position) FROM work_queue WHERE pattern_id IN ({marks})", rows).fetchone()[0]
            if q is not None:
                c.execute("INSERT OR IGNORE INTO work_queue(pattern_id, position) VALUES(?,?)", (kept_id, q))
                c.execute(f"DELETE FROM work_queue WHERE pattern_id IN ({marks})", rows)
        return MergeRepo(db).merge(kept_id, merged)


def unmerge(db, merged_sha: str) -> bool:
    return MergeRepo(db).unmerge(merged_sha)
