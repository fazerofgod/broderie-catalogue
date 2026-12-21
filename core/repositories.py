"""Dépôts de données : réglages et dossiers sources."""
from __future__ import annotations

import json
import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.i18n import tr
from core.db import Database

_FORBIDDEN_KEYS = ("password", "token")


class RepoError(Exception):
    """Erreur de dépôt (message utilisateur en français)."""


class SettingsRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _check(key: str) -> None:
        low = key.lower()
        if any(f in low for f in _FORBIDDEN_KEYS):
            raise RepoError(tr("Les mots de passe et jetons ne peuvent pas être enregistrés dans les réglages."))

    def get(self, key: str, default: Any = None) -> Any:
        row = self._db.connection().execute(
            "SELECT value_json FROM setting WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value_json"])
        except ValueError:
            return default

    def set(self, key: str, value: Any) -> None:
        self._check(key)
        payload = json.dumps(value, ensure_ascii=False)
        self._db.connection().execute(
            "INSERT INTO setting(key,value_json) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, payload))


@dataclass(frozen=True)
class SourceFolder:
    id: int
    path: str
    enabled: bool
    last_scan: str | None
    is_primary: bool = False        # reçoit `_external/` (core/external_import.py)


def normalize_path(path: str | os.PathLike) -> str:
    return os.path.normpath(os.path.realpath(os.path.expanduser(str(path))))


def _nfc(path: str) -> str:
    return unicodedata.normalize("NFC", path)


def same_folder(a: str, b: str) -> bool:
    """Même dossier : comparaison NFC (macOS accepte NFC et NFD) ou os.path.samefile (casse)."""
    if _nfc(a) == _nfc(b):
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def is_within(child: str, parent: str) -> bool:
    """`child` est `parent` ou en dépend, malgré les différences de casse ou de normalisation."""
    p = Path(child)
    return any(same_folder(str(q), parent) for q in (p, *p.parents))


_is_within = is_within


class SourceFolderRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @staticmethod
    def _row(r) -> SourceFolder:
        return SourceFolder(r["id"], r["path"], bool(r["enabled"]), r["last_scan"], bool(r["is_primary"]))

    def add(self, path: str | os.PathLike) -> SourceFolder:
        norm = normalize_path(path)
        if not Path(norm).is_dir():
            raise RepoError(tr("Le dossier « {path} » est introuvable.", path=norm))
        for f in self.list():
            if same_folder(f.path, norm):
                raise RepoError(tr("Ce dossier est déjà dans la liste."))
            if _is_within(norm, f.path):
                raise RepoError(tr("Ce dossier est déjà inclus dans « {path} ».", path=f.path))
            if _is_within(f.path, norm):
                raise RepoError(tr("Ce dossier contient déjà « {path} » : retirez-le d'abord.", path=f.path))
        conn = self._db.connection()
        cur = conn.execute("INSERT INTO source_folder(path) VALUES(?)", (norm,))
        self._ensure_primary()
        return self.get(int(cur.lastrowid))

    def list(self) -> list[SourceFolder]:
        rows = self._db.connection().execute(
            "SELECT * FROM source_folder ORDER BY path").fetchall()
        return [self._row(r) for r in rows]

    def get(self, folder_id: int) -> SourceFolder | None:
        r = self._db.connection().execute(
            "SELECT * FROM source_folder WHERE id=?", (folder_id,)).fetchone()
        return self._row(r) if r else None

    def remove(self, folder_id: int) -> None:
        self._db.connection().execute("DELETE FROM source_folder WHERE id=?", (folder_id,))
        self._ensure_primary()

    def _ensure_primary(self) -> None:
        """Sans collection principale, la plus ancienne (plus petit id, hors démonstration) le devient."""
        self._db.connection().execute(
            "UPDATE source_folder SET is_primary=1 WHERE id=(SELECT MIN(id) FROM source_folder WHERE synthetic=0) "
            "AND NOT EXISTS (SELECT 1 FROM source_folder WHERE is_primary=1)")

    def set_enabled(self, folder_id: int, enabled: bool) -> None:
        self._db.connection().execute(
            "UPDATE source_folder SET enabled=? WHERE id=?", (int(enabled), folder_id))
