"""Surveillance des dossiers sources : primitives sans Qt (énumération, instantanés, comparaison).

- `is_relevant(nom)` : motif (extensions connues) ou compagnon (.inf, images) ; fichiers cachés exclus ;
- `list_dirs(racines, cap)` : dossiers (racines + sous-dossiers non cachés, liens non suivis) ; s'arrête dès que
  `cap` est dépassé (limite de descripteurs de fichiers de QFileSystemWatcher : repli sur le balayage) ;
- `snapshot_dir(dossier)` : {nom: (taille, mtime_ns)} des fichiers pertinents ;
- `dir_mtimes(racines)` : {dossier: mtime_ns}, balayage léger (aucun fichier statué) ;
- `diff(ancien, nouveau)` : (ajoutés, supprimés, modifiés) entre deux instantanés d'un dossier."""
from __future__ import annotations

import os
import threading

from core.formats.registry import extension_of, is_pattern_name
from core.variants import kind_of_ext

MAX_SCAN_DIRS = 50_000          # garde-fou du balayage de mtimes


def is_pattern(name: str) -> bool:
    return is_pattern_name(name)


def is_relevant(name: str) -> bool:
    base = name.rsplit("/", 1)[-1]
    if not base or base.startswith("."):
        return False
    return is_pattern_name(base) or kind_of_ext(extension_of(base)) is not None


def default_cap() -> int:
    """Nombre maximal de dossiers surveillés par QFileSystemWatcher (un descripteur chacun, 256 par défaut sur macOS)."""
    try:
        import resource
        soft = resource.getrlimit(resource.RLIMIT_NOFILE)[0]
        if soft < 0 or soft > 1_000_000:
            soft = 4096
    except (ImportError, OSError, ValueError):
        soft = 256
    return max(32, min(300, soft // 3))


def list_dirs(roots: list[str], cap: int) -> tuple[list[str], bool]:
    """(dossiers, tronqué). Tronqué : plus de `cap` dossiers (la liste est alors partielle)."""
    out: list[str] = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, _files in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
            out.append(dirpath)
            if len(out) > cap:
                return out[:cap], True
    return out, False


def snapshot_dir(path: str) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    try:
        with os.scandir(path) as it:
            for e in it:
                if not is_relevant(e.name):
                    continue
                try:
                    if e.is_file():
                        st = e.stat()
                        snap[e.name] = (st.st_size, st.st_mtime_ns)
                except OSError:
                    continue
    except OSError:
        return {}
    return snap


def dir_mtimes(roots: list[str], cancel: threading.Event | None = None) -> dict[str, int]:
    out: dict[str, int] = {}
    for root in roots:
        stack = [root]
        while stack and len(out) < MAX_SCAN_DIRS:
            if cancel is not None and cancel.is_set():
                return out
            d = stack.pop()
            try:
                out[d] = os.stat(d).st_mtime_ns
                with os.scandir(d) as it:
                    stack += [e.path for e in it if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)]
            except OSError:
                continue
    return out


def diff(old: dict, new: dict) -> tuple[list[str], list[str], list[str]]:
    added = sorted(n for n in new if n not in old)
    removed = sorted(n for n in old if n not in new)
    changed = sorted(n for n in new if n in old and new[n] != old[n])
    return added, removed, changed
