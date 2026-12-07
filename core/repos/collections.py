"""Collections et projets : regroupements nommés de motifs (tables collection, collection_item)."""
from __future__ import annotations

import dataclasses
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core.db import Database, immediate
from core.i18n import tr
from core.models import Filtres
from core.repos.motifs import MotifRepo
from core.repositories import RepoError

KINDS = ("collection", "project")


@dataclass(frozen=True)
class Collection:
    id: int
    name: str
    kind: str
    count: int = 0              # unités visibles (hors fusionnées, vides, manquantes)


class CollectionRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def create(self, name: str, kind: str = "collection") -> Collection:
        name = name.strip()
        if not name:
            raise RepoError(tr("Le nom ne peut pas être vide."))
        if kind not in KINDS:
            raise RepoError("Type invalide.")
        try:
            cur = self._c().execute("INSERT INTO collection(name, kind) VALUES(?,?)", (name, kind))
        except sqlite3.IntegrityError as exc:
            raise RepoError(tr("« {name} » existe déjà.", name=name)) from exc
        return Collection(int(cur.lastrowid), name, kind)

    def rename(self, collection_id: int, name: str) -> None:
        name = name.strip()
        if not name:
            raise RepoError(tr("Le nom ne peut pas être vide."))
        try:
            self._c().execute("UPDATE collection SET name=? WHERE id=?", (name, collection_id))
        except sqlite3.IntegrityError as exc:
            raise RepoError(tr("« {name} » existe déjà.", name=name)) from exc

    def delete(self, collection_id: int) -> None:
        self._c().execute("DELETE FROM collection WHERE id=?", (collection_id,))

    def list(self, kind: str | None = None) -> list[Collection]:
        rows = self._c().execute("SELECT id, name, kind FROM collection WHERE (? IS NULL OR kind=?) "
                                 "ORDER BY name COLLATE NOCASE", (kind, kind)).fetchall()
        return [Collection(r["id"], r["name"], r["kind"], self.count(r["id"])) for r in rows]

    def count(self, collection_id: int) -> int:
        where, args = MotifRepo._where(Filtres(collection_id=collection_id))
        return int(self._c().execute(f"SELECT COUNT(*) FROM pattern p{where}", args).fetchone()[0])

    def add(self, collection_id: int, ids: Iterable[int]) -> int:
        n = 0
        with immediate(self._c()) as c:
            for pid in dict.fromkeys(ids):
                n += c.execute("INSERT OR IGNORE INTO collection_item(collection_id, pattern_id) "
                               "SELECT ?, id FROM pattern WHERE id=?", (collection_id, pid)).rowcount
        return n

    def remove(self, collection_id: int, ids: Iterable[int]) -> int:
        with immediate(self._c()) as c:
            return sum(c.execute("DELETE FROM collection_item WHERE collection_id=? AND pattern_id=?",
                                 (collection_id, i)).rowcount for i in ids)

    def collections_of(self, pattern_id: int) -> list[Collection]:
        rows = self._c().execute(
            "SELECT c.id, c.name, c.kind FROM collection c JOIN collection_item ci ON ci.collection_id=c.id "
            "WHERE ci.pattern_id IN (SELECT id FROM pattern WHERE unit_id=(SELECT unit_id FROM pattern WHERE id=?)) "
            "GROUP BY c.id ORDER BY c.name COLLATE NOCASE", (pattern_id,)).fetchall()
        return [Collection(r["id"], r["name"], r["kind"]) for r in rows]
