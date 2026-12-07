"""Cache applicatif des vignettes (sans Qt) : limite configurable, nettoyage, migration."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from core import i18n, paths, source_guard
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("cache")

MB = 1024 * 1024
LIMITS_MB = (256, 512, 1024)
DEFAULT_LIMIT_MB = 256
KEY_LIMIT = "thumb_cache_limit_mb"


def normalize_limit(value) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT_MB
    return v if v in LIMITS_MB else DEFAULT_LIMIT_MB


def limit_bytes(settings) -> int:
    return normalize_limit(settings.get(KEY_LIMIT, DEFAULT_LIMIT_MB)) * MB


def migrate_legacy_thumbs() -> int:
    """Anciennes vignettes (data/thumbs) : supprimées seulement si c'est bien NOTRE dossier `thumbs`
    (jamais un dossier source), et seulement les fichiers de vignettes qu'on a écrits."""
    old = paths.legacy_thumbs_dir()
    if old.name != "thumbs" or not old.is_dir() or old.is_symlink():
        return 0
    if source_guard.is_protected(old):
        return 0
    if os.path.realpath(old) == os.path.realpath(paths.thumbs_dir()):
        return 0
    removed = 0
    for f in list(old.glob("*/*.png")) + list(old.glob("*/.*.tmp")):
        try:
            f.unlink()
            removed += 1
        except OSError:
            pass
    for d in list(old.iterdir()):
        try:
            if d.is_dir() and not d.is_symlink():
                d.rmdir()
        except OSError:
            pass
    try:
        old.rmdir()
    except OSError:
        pass
    if removed:
        log.info("Anciennes vignettes nettoyées")
    return removed


def adopt_flat_thumbs(library_id: str) -> int:
    """Migration : les anciennes vignettes communes (`thumbs/<xx>/…`, xx hexadécimal) deviennent le
    cache de la bibliothèque migrée (`thumbs/<id>/<xx>/…`). Ne déplace que ces sous-dossiers."""
    root = paths.cache_dir() / "thumbs"
    if not root.is_dir() or root.is_symlink() or source_guard.is_protected(root):
        return 0
    dest = paths.library_thumbs_dir(library_id)
    moved = 0
    for d in list(root.iterdir()):
        if len(d.name) != 2 or d.is_symlink() or not d.is_dir():
            continue
        try:
            int(d.name, 16)
            dest.mkdir(parents=True, exist_ok=True)
            if not (dest / d.name).exists():
                os.replace(d, dest / d.name)
                moved += 1
        except (ValueError, OSError):
            pass
    return moved


_LIB_ID = re.compile(r"lib[0-9a-f]{10}|demo")      # core.libraries._new_id (+ bibliothèque de démonstration)


def remove_library_cache(library_id: str) -> None:
    """Supprime le cache de vignettes d'une bibliothèque (régénérable) ; jamais autre chose."""
    if not isinstance(library_id, str) or not _LIB_ID.fullmatch(library_id):
        return                                  # identifiant invalide (« .. », séparateur…) : rien n'est supprimé
    d = paths.library_thumbs_dir(library_id)
    if d.is_dir() and not d.is_symlink() and not source_guard.is_protected(d):
        shutil.rmtree(d, ignore_errors=True)


def clear_thumbs(root: Path | None = None) -> tuple[int, int]:
    """Vide le cache de vignettes de la bibliothèque active (ou de `root`) ; (fichiers, octets).
    Sans Qt : l'appelant se charge du rechargement."""
    from core.preview.store import ThumbStore
    return ThumbStore(root if root is not None else paths.thumbs_dir()).clear()


def human_size(n: int) -> str:
    for label, div in (("{n} Go", 1 << 30), ("{n} Mo", 1 << 20), ("{n} Ko", 1 << 10)):
        if n >= div:
            s = f"{n / div:.1f}"
            return tr(label, n=s.replace(".", ",") if i18n.language() == "fr" else s)
    return tr("{n} o", n=n)
