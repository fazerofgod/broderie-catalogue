"""Fusions de doublons (table pattern_merge) : le motif fusionné est masqué, rien n'est supprimé."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core.db import Database, immediate
from core.i18n import tr
from core.repositories import RepoError


@dataclass(frozen=True)
class MergeRecord:
    merged_sha: str
    kept_sha: str
    merged_at: str
    merged_id: int | None = None
    merged_title: str = ""
    kept_id: int | None = None
    kept_title: str = ""


class MergeRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def merge(self, kept_id: int, merged_ids: Iterable[int]) -> list[str]:
        """Masque `merged_ids` au profit de `kept_id` (par sha256, survit au rescan) ; retourne les sha masqués."""
        c = self._c()
        kept = c.execute("SELECT sha256 FROM pattern WHERE id=?", (kept_id,)).fetchone()
        if kept is None:
            raise RepoError(tr("Motif conservé introuvable."))
        if c.execute("SELECT 1 FROM pattern_merge WHERE merged_sha=?", (kept["sha256"],)).fetchone():
            raise RepoError(tr("Le motif conservé est lui-même fusionné."))
        done: list[str] = []
        with immediate(c):
            for mid in dict.fromkeys(merged_ids):
                if mid == kept_id:
                    continue
                r = c.execute("SELECT sha256 FROM pattern WHERE id=?", (mid,)).fetchone()
                if r is None or r["sha256"] == kept["sha256"]:
                    continue
                c.execute("INSERT OR REPLACE INTO pattern_merge(merged_sha, kept_sha) VALUES(?,?)",
                          (r["sha256"], kept["sha256"]))
                c.execute("UPDATE pattern_merge SET kept_sha=? WHERE kept_sha=?", (kept["sha256"], r["sha256"]))
                done.append(r["sha256"])
        return done

    def unmerge(self, merged_sha: str) -> bool:
        return self._c().execute("DELETE FROM pattern_merge WHERE merged_sha=?", (merged_sha,)).rowcount > 0

    def list(self) -> list[MergeRecord]:
        rows = self._c().execute(
            "SELECT m.merged_sha, m.kept_sha, m.merged_at, pm.id AS mid, pm.title AS mt, pk.id AS kid, pk.title AS kt "
            "FROM pattern_merge m LEFT JOIN pattern pm ON pm.sha256=m.merged_sha "
            "LEFT JOIN pattern pk ON pk.sha256=m.kept_sha ORDER BY m.merged_at DESC, m.merged_sha").fetchall()
        return [MergeRecord(r["merged_sha"], r["kept_sha"], r["merged_at"], r["mid"], r["mt"] or "",
                            r["kid"], r["kt"] or "") for r in rows]
