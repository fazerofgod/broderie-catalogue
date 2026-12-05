"""Requêtes de lecture du catalogue pour la liste provisoire (bon marché, paginées)."""
from __future__ import annotations

from dataclasses import dataclass

from core import alerts
from core.db import Database

PAGE_SIZE = 100

_VISIBLE = "EXISTS (SELECT 1 FROM pattern_file f WHERE f.pattern_id=p.id AND f.missing_since IS NULL{extra})"


@dataclass(frozen=True)
class Scope:
    kind: str = "all"            # all | favorites | recent | alerts | to_convert | fix | folder
    folder_id: int | None = None


def _where(scope: Scope) -> tuple[str, tuple]:
    if scope.kind == "folder":
        return _VISIBLE.format(extra=" AND f.folder_id=?"), (scope.folder_id,)
    clause = _VISIBLE.format(extra="")
    if scope.kind == "favorites":
        clause += " AND p.favorite=1"
    elif scope.kind == "alerts":
        clause += f" AND {alerts.sql_any()}"
    elif scope.kind == "to_convert":
        clause += f" AND {alerts.SQL_NO_EXP}"
    elif scope.kind == "fix":
        clause += f" AND {alerts.sql_fixable()}"
    return clause, ()


def count(db: Database, scope: Scope = Scope()) -> int:
    where, args = _where(scope)
    row = db.connection().execute(f"SELECT COUNT(*) FROM pattern p WHERE {where}", args).fetchone()
    n = int(row[0])
    return min(n, 200) if scope.kind == "recent" else n


def page(db: Database, scope: Scope = Scope(), number: int = 0,
         size: int | None = None) -> list[tuple[int, str]]:
    size = size or PAGE_SIZE
    where, args = _where(scope)
    order = "p.created_at DESC, p.id DESC" if scope.kind == "recent" else "p.title COLLATE NOCASE, p.id"
    rows = db.connection().execute(
        f"SELECT p.id, p.title FROM pattern p WHERE {where} ORDER BY {order} LIMIT ? OFFSET ?",
        (*args, size, number * size)).fetchall()
    if scope.kind == "recent":
        rows = rows[: max(0, min(size, 200 - number * size))]
    return [(r["id"], r["title"]) for r in rows]
