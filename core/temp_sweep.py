"""Purge au démarrage des temporaires laissés par un arrêt brutal (kill -9, coupure de courant).

Ne touche que des noms exacts de l'application, dans ses propres dossiers, assez anciens, et dont le
processus d'origine (pid dans le nom) n'existe plus. Jamais de lien symbolique, jamais de dossier source.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from core import backup, paths
from core.logging_setup import get_logger

log = get_logger("temp_sweep")

AGE_S = 6 * 3600
UPDATER_AGE_S = 7 * 86400                       # `.part` de mise à jour : téléchargement reprenable
# `[.]nom.<pid>.<fil>.tmp|part` (stores, réglages, NAS) ou `.nom.<fil>.<pid>.tmp` (sauvegarde) : le fil a ≥ 8 chiffres.
_PID_TMP = re.compile(r"^.+\.(\d+)\.(\d+)\.(?:tmp|part)$")
_MKSTEMP = re.compile(r"^tmp[A-Za-z0-9_]{8}\.part$")          # core/explore._write_atomic (sans pid)
_UPDATER = re.compile(r"^.+\.(?:dmg|zip|pkg)\.part$")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:                              # PermissionError : le processus existe
        return True
    return True


def _limit(name: str) -> int | None:
    """Âge minimal de purge si `name` est un temporaire de l'application dont le propriétaire est mort."""
    if _UPDATER.match(name):
        return UPDATER_AGE_S
    if _MKSTEMP.match(name):
        return AGE_S
    m = _PID_TMP.match(name)
    if not m:
        return None
    a, b = m.groups()
    pid = a if len(b) >= 8 > len(a) else b if len(a) >= 8 > len(b) else None
    if pid is None or _alive(int(pid)):
        return None
    return AGE_S


def default_dirs() -> list[Path]:
    """Dossiers de l'application (non récursif) : données, sauvegardes, cache et ses sous-dossiers sur 2 niveaux."""
    out = [paths.data_dir(), backup.default_backup_dir(), paths.cache_dir()]
    for d in list(out[2:]):
        for sub in sorted(d.glob("*")) if d.is_dir() else ():
            if sub.is_dir() and not sub.is_symlink():
                out.append(sub)
                out += [s for s in sorted(sub.glob("*")) if s.is_dir() and not s.is_symlink()]
    return out


def sweep(dirs, now: float | None = None) -> list[Path]:
    """Supprime les temporaires orphelins de `dirs` (non récursif) ; renvoie ceux effectivement supprimés."""
    now = time.time() if now is None else now
    removed: list[Path] = []
    for d in dirs:
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                lim = _limit(e.name)
                if lim is None or e.is_symlink() or not e.is_file(follow_symlinks=False):
                    continue
                if now - e.stat(follow_symlinks=False).st_mtime < lim:
                    continue
                p = Path(e.path)
                p.unlink()
                removed.append(p)
                log.info("Temporaire orphelin supprimé : %s", p.name)
            except OSError as exc:               # droits, course avec un autre processus : on laisse en place
                log.debug("Temporaire orphelin conservé (%s) : %s", type(exc).__name__, e.name)
    return removed
