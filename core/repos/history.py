"""Historique des envois vers la clé (table send_history) : running -> ok | failed | cancelled | unknown."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from core.db import Database

STATUSES = ("running", "ok", "failed", "cancelled", "unknown")


@dataclass(frozen=True)
class SendRecord:
    id: int
    pattern_id: int | None
    pattern_sha256: str
    remote_name: str
    target: str
    simulated: bool
    started_at: str
    finished_at: str | None
    status: str
    error_code: str | None


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rec(r: sqlite3.Row) -> SendRecord:
    return SendRecord(r["id"], r["pattern_id"], r["pattern_sha256"], r["remote_name"], r["target"],
                      bool(r["simulated"]), r["started_at"], r["finished_at"], r["status"], r["error_code"])


class HistoryRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def start(self, pattern_id: int | None, sha256: str, remote_name: str, target: str,
              simulated: bool) -> int:
        """`target` : libellé sans secret (« simulation » ou nom d'hôte) ; jamais d'URL avec jeton."""
        cur = self._c().execute(
            "INSERT INTO send_history(pattern_id, pattern_sha256, remote_name, target, simulated,"
            " started_at, status) VALUES(?,?,?,?,?,?, 'running')",
            (pattern_id, sha256, remote_name, target, 1 if simulated else 0, _now()))
        return int(cur.lastrowid)

    def finish(self, record_id: int, status: str, error_code: str | None = None) -> None:
        if status not in STATUSES or status == "running":
            raise ValueError(f"Statut final invalide : {status}")
        self._c().execute(
            "UPDATE send_history SET status=?, finished_at=?, error_code=? WHERE id=?",
            (status, _now(), error_code, record_id))

    def mark_orphans_unknown(self) -> int:
        """Au démarrage : tout envoi encore « running » (arrêt brutal) devient « unknown »."""
        cur = self._c().execute(
            "UPDATE send_history SET status='unknown', finished_at=?, error_code=COALESCE(error_code,'interrupted')"
            " WHERE status='running'", (_now(),))
        return cur.rowcount

    def get(self, record_id: int) -> SendRecord | None:
        r = self._c().execute("SELECT * FROM send_history WHERE id=?", (record_id,)).fetchone()
        return _rec(r) if r else None

    def for_pattern(self, pattern_id: int, limit: int = 20) -> list[SendRecord]:
        rows = self._c().execute(
            "SELECT * FROM send_history WHERE pattern_id=? ORDER BY started_at DESC, id DESC LIMIT ?",
            (pattern_id, limit)).fetchall()
        return [_rec(r) for r in rows]

    def recent(self, limit: int = 30) -> list[SendRecord]:
        rows = self._c().execute("SELECT * FROM send_history ORDER BY started_at DESC, id DESC LIMIT ?",
                                 (limit,)).fetchall()
        return [_rec(r) for r in rows]

    def last_ok(self, pattern_id: int) -> SendRecord | None:
        r = self._c().execute(
            "SELECT * FROM send_history WHERE pattern_id=? AND status='ok' "
            "ORDER BY started_at DESC, id DESC LIMIT 1", (pattern_id,)).fetchone()
        return _rec(r) if r else None
