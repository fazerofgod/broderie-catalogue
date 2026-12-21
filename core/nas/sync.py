"""Synchronisation de l'index de la collection NAS vers le cache local (lecture seule côté NAS). Sans Qt."""
from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from core import paths
from core.indexer import sha256_file
from core.nas import INDEX_DB, INDEX_DIR, MANIFEST
from core.nas.transport import NasDenied, NasUnavailable

MAX_INDEX = 2 << 30      # plafond du téléchargement de l'index


@dataclass(frozen=True)
class SyncState:
    status: str  # updated | up_to_date | offline | never | error | denied
    generated_at: str = ""
    count: int = 0
    version: int = 0
    message: str = ""


def cache_root() -> Path:
    d = paths.cache_dir() / "nas"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _valid(m) -> bool:
    return (isinstance(m, dict) and isinstance(m.get("sha256"), str) and isinstance(m.get("version"), int)
            and isinstance(m.get("generated_at"), str) and isinstance(m.get("count"), int))


def _local_manifest() -> dict | None:
    try:
        m = json.loads((cache_root() / MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return m if _valid(m) and (cache_root() / INDEX_DB).is_file() else None


def _state(status: str, m: dict | None, message: str = "") -> SyncState:
    if not m:
        return SyncState("never" if status == "offline" else status, message=message)
    return SyncState(status, m["generated_at"], m["count"], m["version"], message)


def local_state() -> SyncState:
    m = _local_manifest()
    return _state("up_to_date", m) if m else SyncState("never")


def sync(transport, cancel: threading.Event | None = None, progress=None) -> SyncState:
    """Met le cache à jour ; ne lève jamais pour un problème réseau (état « offline »)."""
    local = _local_manifest()
    try:
        raw = transport.read_bytes(f"{INDEX_DIR}/{MANIFEST}")
        try:
            remote = json.loads(raw)
        except ValueError:
            remote = None
        if not _valid(remote):
            return _state("error", local, "manifest invalide")
        if local and local["sha256"] == remote["sha256"]:
            return _state("up_to_date", local)
        root = cache_root()
        tmp = root / (INDEX_DB + ".new")
        try:
            # shortcut: l'index entier est retéléchargé à chaque changement (pas de delta), à revoir si > ~100 Mo.
            transport.get(f"{INDEX_DIR}/{INDEX_DB}", tmp, cancel, progress, MAX_INDEX)
            if sha256_file(str(tmp), cancel) != remote["sha256"]:
                return _state("error", local, "empreinte de l'index incorrecte")
            os.replace(tmp, root / INDEX_DB)
        finally:
            tmp.unlink(missing_ok=True)
        mtmp = root / (MANIFEST + ".new")
        mtmp.write_text(json.dumps(remote), "utf-8")
        os.replace(mtmp, root / MANIFEST)
        return _state("updated", remote)
    except InterruptedError:
        return local_state()
    except NasDenied as exc:
        return _state("denied", local, str(exc))
    except NasUnavailable as exc:
        return _state("offline", local, str(exc))
