"""État des fichiers .INF compagnons (lecture seule, sans Qt). Écrit par `core.analyzer`."""
from __future__ import annotations

import sqlite3
from typing import Iterable

from core.db import Database
from core.inf import INVALID, OK, PARTIAL, InfInfo

_SEVERITY = {OK: 0, PARTIAL: 1, INVALID: 2}
_CHUNK = 500


class InfRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def inf_info(self, pattern_id: int) -> InfInfo | None:
        """Lecture complète du .inf du motif ; None si le motif n'a pas de .inf (« absent »)."""
        r = self._c.execute(
            "SELECT inf_status, inf_format, inf_detail, inf_threads_json FROM companion_file "
            "WHERE pattern_id=? AND inf_status IS NOT NULL ORDER BY id LIMIT 1",
            (pattern_id,)).fetchone()
        return None if r is None else InfInfo.from_row(*tuple(r))

    def inf_status_by_pattern(self, pattern_ids: Iterable[int]) -> dict[int, str]:
        """{motif: 'ok'|'partial'|'invalid'} ; les motifs sans .inf sont absents du résultat."""
        ids = list(dict.fromkeys(pattern_ids))
        out: dict[int, str] = {}
        for i in range(0, len(ids), _CHUNK):
            part = ids[i:i + _CHUNK]
            rows = self._c.execute(
                "SELECT pattern_id, inf_status FROM companion_file WHERE inf_status IS NOT NULL "
                f"AND pattern_id IN ({','.join('?' * len(part))}) ORDER BY id DESC", part)
            for r in rows:
                out[r["pattern_id"]] = r["inf_status"]
        return out

    def inf_status_by_card(self, card_ids: Iterable[int]) -> dict[int, str]:
        """{carte: pire état parmi les variantes ayant un .inf} (invalid > partial > ok) ;
        les cartes dont aucune variante n'a de .inf sont absentes."""
        ids = list(dict.fromkeys(card_ids))
        out: dict[int, str] = {}
        for i in range(0, len(ids), _CHUNK):
            part = ids[i:i + _CHUNK]
            rows = self._c.execute(
                "SELECT q.card_id AS card, cf.inf_status AS st FROM pattern q JOIN companion_file cf "
                "ON cf.pattern_id=q.id WHERE cf.inf_status IS NOT NULL "
                f"AND q.card_id IN ({','.join('?' * len(part))})", part)
            for r in rows:
                cur = out.get(r["card"])
                if cur is None or _SEVERITY[r["st"]] > _SEVERITY[cur]:
                    out[r["card"]] = r["st"]
        return out
