"""Accès SQLite : migrations versionnées, une connexion par thread."""
from __future__ import annotations

import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from core import paths, textutil
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("db")
_MIG_RE = re.compile(r"^(\d{3,})\.sql$")


class DbError(Exception):
    """Erreur de base de données (message en français)."""


def split_statements(sql: str) -> list[str]:
    """Découpe un script SQL en instructions (sans executescript)."""
    out: list[str] = []
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            if stmt:
                out.append(stmt)
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def list_migrations(directory: Path | None = None) -> list[tuple[int, Path]]:
    d = directory or paths.migrations_dir()
    found = []
    for p in d.iterdir():
        m = _MIG_RE.match(p.name)
        if m:
            found.append((int(m.group(1)), p))
    return sorted(found)


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    register_functions(conn)
    return conn


def register_functions(conn: sqlite3.Connection) -> None:
    """Fonctions SQL de recherche insensible à la casse et aux accents."""
    conn.create_function("fold", 1, textutil.fold_text, deterministic=True)
    conn.create_function("fold_name", 1, textutil.fold_filename, deterministic=True)


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transaction BEGIN IMMEDIATE (COMMIT en sortie, ROLLBACK sur exception).

    Si une transaction est déjà ouverte sur la connexion, elle est simplement réutilisée.
    """
    if conn.in_transaction:
        yield conn
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _has_tables(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is not None


def _backup(conn: sqlite3.Connection, path: Path, version: int) -> Path:
    dest = path.with_name(f"{path.name}.bak-v{version}")
    target = sqlite3.connect(str(dest))
    try:
        conn.backup(target)
    finally:
        target.close()
    return dest


def _migrate_terms(conn: sqlite3.Connection) -> None:
    from core import tag_names          # import paresseux : tag_names dépend des repos, qui dépendent de db
    tag_names.migrate_terms(conn)


def _tag_imported(conn: sqlite3.Connection) -> None:
    from core.repos.origins import tag_imported
    tag_imported(conn)


#: Étapes Python d'une migration, exécutées après son SQL, dans la même transaction.
_PY_STEPS = {14: _migrate_terms, 19: _tag_imported}


def migrate(conn: sqlite3.Connection, path: Path | None = None,
            directory: Path | None = None) -> int:
    """Applique les migrations manquantes ; retourne la version finale."""
    register_functions(conn)
    migrations = list_migrations(directory)
    latest = migrations[-1][0] if migrations else 0
    current = user_version(conn)
    if current > latest:
        raise DbError(
            tr("La base de données a été créée par une version plus récente de l'application "
               "(schéma {current}, supporté {latest}). Mettez l'application à jour.", current=current, latest=latest))
    pending = [(v, p) for v, p in migrations if v > current]
    if not pending:
        return current
    if path is not None and (current > 0 or _has_tables(conn)):
        _backup(conn, path, current)
        log.info("Sauvegarde de la base avant migration (v%d)", current)
    for version, mig in pending:
        statements = split_statements(mig.read_text(encoding="utf-8"))
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Revérifie sous verrou (autre processus ayant migré entre-temps).
            if user_version(conn) >= version:
                conn.execute("ROLLBACK")
                continue
            for stmt in statements:
                conn.execute(stmt)
            if version in _PY_STEPS:
                _PY_STEPS[version](conn)
            conn.execute(f"PRAGMA user_version={int(version)}")
            conn.execute("COMMIT")
        except Exception as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise DbError(tr("Échec de la migration {name} : {reason}", name=mig.name, reason=exc)) from exc
        log.info("Migration %s appliquée", mig.name)
    return user_version(conn)


class Database:
    """Fournit une connexion par thread vers une même base."""

    def __init__(self, path: Path | str | None = None,
                 migrations: Path | None = None) -> None:
        self.path = Path(path) if path is not None else paths.db_path()
        self._migrations = migrations
        self._local = threading.local()
        self._lock = threading.Lock()
        self._all: list[sqlite3.Connection] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self.connection()
        migrate(conn, self.path, self._migrations)

    def connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = _connect(self.path)
            self._local.conn = conn
            with self._lock:
                self._all.append(conn)
        return conn

    def close_thread(self) -> None:
        """Ferme la connexion du thread appelant (sans en ouvrir une) : fin d'un job sur une base abandonnée."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        self._local.conn = None
        with self._lock:
            if conn in self._all:
                self._all.remove(conn)
        try:
            conn.close()
        except sqlite3.Error:
            pass

    def close_all(self) -> None:
        """Ferme toutes les connexions (à appeler hors threads actifs)."""
        with self._lock:
            conns, self._all = self._all, []
        for c in conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()
