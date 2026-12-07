"""Journal de broderie (table embroidery_log) : motifs réellement brodés, avec tissu, cerceau, photo et fil utilisé."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from core.db import Database
from core.textutil import escape_like, fold_text


@dataclass(frozen=True)
class EmbroideryEntry:
    id: int
    pattern_id: int | None
    sha256: str
    title: str
    embroidered_at: str
    fabric: str
    hoop: str
    photo_path: str
    notes: str
    metres: dict = field(default_factory=dict)      # détail du fil déduit (voir core.embroidery)
    created_at: str = ""


def _entry(r: sqlite3.Row) -> EmbroideryEntry:
    try:
        metres = json.loads(r["metres_json"] or "{}")
    except ValueError:
        metres = {}
    return EmbroideryEntry(r["id"], r["pattern_id"], r["sha256"] or "", r["title"] or "", r["embroidered_at"] or "",
                           r["fabric"] or "", r["hoop"] or "", r["photo_path"] or "", r["notes"] or "",
                           metres if isinstance(metres, dict) else {}, r["created_at"] or "")


class EmbroideryLogRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def add(self, pattern_id: int | None, sha256: str, title: str, embroidered_at: str, fabric: str = "",
            hoop: str = "", photo_path: str = "", notes: str = "", metres: dict | None = None) -> EmbroideryEntry:
        cur = self._c().execute(
            "INSERT INTO embroidery_log(pattern_id, sha256, title, embroidered_at, fabric, hoop, photo_path, notes,"
            " metres_json) VALUES(?,?,?,?,?,?,?,?,?)",
            (pattern_id, sha256, title, embroidered_at, fabric, hoop, photo_path, notes,
             json.dumps(metres or {}, ensure_ascii=False)))
        return self.get(int(cur.lastrowid))

    def get(self, entry_id: int) -> EmbroideryEntry | None:
        r = self._c().execute("SELECT * FROM embroidery_log WHERE id=?", (entry_id,)).fetchone()
        return _entry(r) if r else None

    def recent(self, limit: int = 50, text: str = "") -> list[EmbroideryEntry]:
        """Dernières broderies ; `text` filtre (sans casse ni accents) sur titre, tissu, cerceau et notes."""
        where, args = "", []
        if text.strip():
            like = f"%{escape_like(fold_text(text.strip()), chr(92))}%"
            where = ("WHERE " + " OR ".join(f"fold(COALESCE({c}, '')) LIKE ? ESCAPE '\\'"
                                            for c in ("title", "fabric", "hoop", "notes")) + " ")
            args = [like] * 4
        rows = self._c().execute(f"SELECT * FROM embroidery_log {where}ORDER BY embroidered_at DESC, id DESC LIMIT ?",
                                 (*args, limit)).fetchall()
        return [_entry(r) for r in rows]

    def for_pattern(self, pattern_id: int) -> list[EmbroideryEntry]:
        rows = self._c().execute("SELECT * FROM embroidery_log WHERE pattern_id=? ORDER BY embroidered_at DESC, id DESC",
                                 (pattern_id,)).fetchall()
        return [_entry(r) for r in rows]

    def delete(self, entry_id: int) -> EmbroideryEntry | None:
        """Supprime l'entrée et la renvoie (pour annuler) ; None si absente. Ne touche à aucun fichier."""
        e = self.get(entry_id)
        if e is not None:
            self._c().execute("DELETE FROM embroidery_log WHERE id=?", (entry_id,))
        return e
