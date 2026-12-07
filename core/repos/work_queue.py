"""File de travail : motifs à broder, dans l'ordre (table work_queue)."""
from __future__ import annotations

import sqlite3
from typing import Iterable

from core.db import Database, immediate


class WorkQueueRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def ids(self) -> list[int]:
        return [r[0] for r in self._c().execute("SELECT pattern_id FROM work_queue ORDER BY position, pattern_id")]

    def contains(self, pattern_id: int) -> bool:
        return self._c().execute("SELECT 1 FROM work_queue WHERE pattern_id=?", (pattern_id,)).fetchone() is not None

    def add(self, ids: Iterable[int]) -> int:
        """Ajoute en fin de file (déjà présents ignorés, ids inexistants ignorés) ; retourne le nombre ajouté."""
        n = 0
        with immediate(self._c()) as c:
            pos = c.execute("SELECT COALESCE(MAX(position), 0) FROM work_queue").fetchone()[0]
            for pid in dict.fromkeys(ids):
                if c.execute("SELECT 1 FROM pattern WHERE id=?", (pid,)).fetchone() is None:
                    continue
                pos += 1
                n += c.execute("INSERT OR IGNORE INTO work_queue(pattern_id, position) VALUES(?,?)",
                               (pid, pos)).rowcount
        return n

    def remove(self, ids: Iterable[int]) -> int:
        with immediate(self._c()) as c:
            return sum(c.execute("DELETE FROM work_queue WHERE pattern_id=?", (i,)).rowcount for i in ids)

    def clear(self) -> int:
        with immediate(self._c()) as c:
            return c.execute("DELETE FROM work_queue").rowcount

    def reorder(self, ids: Iterable[int]) -> None:
        """Place `ids` en tête dans cet ordre ; les autres éléments de la file suivent, ordre conservé."""
        first = [i for i in dict.fromkeys(ids) if self.contains(i)]
        rest = [i for i in self.ids() if i not in set(first)]
        with immediate(self._c()) as c:
            for pos, pid in enumerate(first + rest, 1):
                c.execute("UPDATE work_queue SET position=? WHERE pattern_id=?", (pos, pid))
