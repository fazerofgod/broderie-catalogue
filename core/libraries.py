"""Bibliothèques = catalogues séparés (comme Eagle) : registre dans bootstrap.json, sans Qt.

Chaque bibliothèque a son dossier de données (`catalogue.sqlite3`, dossiers sources, tags, favoris,
notes, historique) et son cache de vignettes. Format du registre (bootstrap.json) :

    {"libraries": [{"id", "name", "icon", "data_dir"}], "active": "<id>", "data_dir": "<miroir>"}

`data_dir` (miroir du dossier de la bibliothèque active, absent si c'est le dossier de base) reste
écrit pour les anciennes versions. Ancien format (`data_dir` seul) : migré automatiquement en une
bibliothèque « Ma bibliothèque ». Les bibliothèques créées sont des dossiers `<nom>.broderielib` :
l'extension les rend reconnaissables (et ouvrables plus tard) tout en restant un simple dossier
visible dans le Finder. Retirer une bibliothèque ne supprime jamais ses fichiers.
"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from core import cache, paths
from core.db import Database
from core.i18n import tr
from core.logging_setup import get_logger
from core.repositories import is_within, normalize_path, same_folder

log = get_logger("libraries")

EXTENSION = ".broderielib"
DEFAULT_NAME = "Ma bibliothèque"
DEMO_ID = "demo"
_lock = threading.RLock()


class LibraryError(Exception):
    """Erreur de gestion des bibliothèques (message utilisateur en français)."""


@dataclass(frozen=True)
class Library:
    id: str
    name: str
    icon: str | None      # nom d'icône du thème ou chemin d'image ; None : icône par défaut
    data_dir: Path

    @property
    def available(self) -> bool:
        try:
            return self.data_dir.is_dir()
        except OSError:
            return False

    @property
    def db_path(self) -> Path:
        return self.data_dir / "catalogue.sqlite3"


def _lib(e: dict) -> Library:
    return Library(str(e["id"]), str(e.get("name") or DEFAULT_NAME), e.get("icon") or None,
                   Path(e["data_dir"]))


def demo_library() -> Library:
    return Library(DEMO_ID, tr("Démonstration"), None, paths.base_dir() / paths.DEMO_DIR_NAME)


def default_parent_dir() -> Path:
    """Dossier proposé pour créer de nouvelles bibliothèques."""
    return paths.base_dir() / "Bibliothèques"


def _new_id() -> str:
    return "lib" + uuid.uuid4().hex[:10]


def _entries(boot: dict) -> list[dict]:
    libs = boot.get("libraries")
    if not isinstance(libs, list):
        return []
    seen: set[str] = set()
    out = []
    for e in libs:
        if isinstance(e, dict) and e.get("id") and e.get("data_dir") and str(e["id"]) not in seen:
            seen.add(str(e["id"]))
            out.append(e)
    return out


def _finish(boot: dict) -> dict:
    """Active valide + miroir `data_dir` cohérent."""
    entries = boot["libraries"]
    if entries and boot.get("active") not in {e["id"] for e in entries}:
        boot["active"] = entries[0]["id"]
    act = next((e for e in entries if e["id"] == boot.get("active")), None)
    if act is not None and not same_folder(act["data_dir"], str(paths.base_dir())):
        boot["data_dir"] = act["data_dir"]
    else:
        boot.pop("data_dir", None)
    return boot


def _save(boot: dict) -> None:
    paths.write_bootstrap(_finish(boot))


def _try_save(boot: dict) -> None:
    """Écriture du registre au démarrage : un profil non inscriptible ne doit pas lever ici (le
    démarrage rapporte lui-même l'emplacement inutilisable)."""
    try:
        _save(boot)
    except OSError as exc:
        log.warning("Registre des bibliothèques non enregistré (%s)", type(exc).__name__)


def ensure_registry() -> list[Library]:
    """Lit le registre, le crée ou le migre (ancien format) si besoin. Jamais d'exception pour un
    dossier de bibliothèque absent ; ne s'applique pas en démonstration."""
    if paths.demo_active():
        return [demo_library()]
    with _lock:
        boot = paths.read_bootstrap()
        entries = _entries(boot)
        if entries:
            if len(entries) != len(boot.get("libraries", [])) or boot.get("active") not in \
                    {e["id"] for e in entries}:
                boot["libraries"] = entries
                _try_save(boot)
            return [_lib(e) for e in entries]
        legacy = boot.get("data_dir")
        entry = {"id": _new_id(), "name": DEFAULT_NAME, "icon": None,
                 "data_dir": str(Path(legacy).expanduser()) if legacy else str(paths.base_dir())}
        boot["libraries"] = [entry]
        boot["active"] = entry["id"]
        _try_save(boot)
        try:
            cache.adopt_flat_thumbs(entry["id"])
        except OSError:
            pass
        log.info("Registre des bibliothèques créé (migration)")
        return [_lib(entry)]


def list_libraries() -> list[Library]:
    return ensure_registry()


def get(library_id: str) -> Library | None:
    return next((l for l in ensure_registry() if l.id == library_id), None)


def active_id() -> str | None:
    if paths.demo_active():
        return DEMO_ID
    libs = ensure_registry()
    boot = paths.read_bootstrap()
    return boot["active"] if boot.get("active") in {l.id for l in libs} else (libs[0].id if libs else None)


def get_active() -> Library | None:
    aid = active_id()
    return get(aid) if aid else None


def _no_demo() -> None:
    if paths.demo_active():
        raise LibraryError(tr("Le mode démonstration n'a pas de gestion de bibliothèques."))


def _require(boot: dict, library_id: str) -> dict:
    e = next((e for e in _entries(boot) if e["id"] == library_id), None)
    if e is None:
        raise LibraryError(tr("Bibliothèque introuvable."))
    return e


def _check_name(name: str, boot: dict, ignore_id: str | None = None) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise LibraryError(tr("Le nom de la bibliothèque est vide."))
    low = name.casefold()
    if any(str(e.get("name", "")).casefold() == low and e["id"] != ignore_id for e in _entries(boot)):
        raise LibraryError(tr("Une bibliothèque s'appelle déjà « {name} ».", name=name))
    return name


def _dir_name(name: str) -> str:
    safe = re.sub(r"[\x00-\x1f/\\:]+", "-", name).strip(" .-") or "Bibliotheque"
    return safe[:80] + EXTENSION


def set_active(library_id: str) -> Library:
    """Marque la bibliothèque active dans le registre (l'ouverture est faite par AppContext)."""
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        e = _require(boot, library_id)
        boot["active"] = library_id
        _save(boot)
        return _lib(e)


# --- dossiers sources de TOUTES les bibliothèques (garde des sources, chevauchements) ----------------
_src_cache: dict[str, tuple[tuple, list[str]]] = {}      # id -> (signature des fichiers de la base, sources)
_src_lock = threading.Lock()


def invalidate_sources_cache() -> None:
    """Oublie les sources lues (changement de bibliothèque, ajout ou retrait de dossier)."""
    with _src_lock:
        _src_cache.clear()


def _db_signature(db_path: Path) -> tuple:
    sig = []
    for suffix in ("", "-wal"):
        try:
            st = os.stat(str(db_path) + suffix)
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


def read_sources(db_path: Path) -> list[str]:
    """Dossiers sources d'une base, en LECTURE SEULE ; base absente, illisible ou verrouillée : liste vide."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.5)
    except sqlite3.Error:
        return []
    try:
        return [str(r[0]) for r in conn.execute("SELECT path FROM source_folder")]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def library_sources(lib: Library) -> list[str]:
    """Sources d'une bibliothèque (cache validé par la signature de sa base) ; jamais d'exception."""
    try:
        if not lib.available or not lib.db_path.is_file():
            return []
        sig = _db_signature(lib.db_path)
        with _src_lock:
            hit = _src_cache.get(lib.id)
            if hit is not None and hit[0] == sig:
                return list(hit[1])
        found = read_sources(lib.db_path)
        with _src_lock:
            _src_cache[lib.id] = (sig, found)
        return list(found)
    except Exception:  # noqa: BLE001 - une bibliothèque illisible est ignorée
        return []


def all_source_folders() -> list[str]:
    """Dossiers sources de toutes les bibliothèques disponibles du registre (lecture seule)."""
    try:
        libs = list_libraries()
    except Exception:  # noqa: BLE001
        return []
    out: list[str] = []
    for lib in libs:
        out.extend(library_sources(lib))
    return out


def check_data_dir_location(path: str | Path, extra_sources: list[str] | None = None) -> None:
    """LibraryError si `path` est DANS ou CONTIENT un dossier source d'une bibliothèque, ou touche un
    dossier protégé par la garde des sources."""
    from core import source_guard
    norm = normalize_path(path)
    for src in [*all_source_folders(), *(extra_sources or [])]:
        if is_within(norm, src):
            raise LibraryError(tr("Cet emplacement est dans le dossier source « {path} ».", path=src))
        if is_within(src, norm):
            raise LibraryError(tr("Cet emplacement contient le dossier source « {path} ».", path=src))
    root = source_guard.protecting_root(norm)
    if root is not None:
        raise LibraryError(tr("Cet emplacement est dans le dossier source « {path} ».", path=root))


def create(name: str, parent_dir: str | Path | None = None, icon: str | None = None) -> Library:
    """Crée `<parent_dir>/<nom>.broderielib/` avec sa base migrée, et l'enregistre (sans l'activer)."""
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        name = _check_name(name, boot)
        parent = Path(normalize_path(parent_dir if parent_dir is not None else default_parent_dir()))
        base = _dir_name(name)
        target, n = parent / base, 1
        while target.exists():
            n += 1
            target = parent / f"{base[:-len(EXTENSION)]} {n}{EXTENSION}"
        check_data_dir_location(target)                  # jamais dans (ni autour d')une source
        created_parent = not parent.exists()
        made_target = False
        try:
            target.mkdir(parents=True)
            made_target = True                           # seul ce dossier-là peut être supprimé en cas d'échec
            Database(target / "catalogue.sqlite3").close_all()      # crée et migre la base
        except Exception as exc:  # noqa: BLE001
            if made_target:
                shutil.rmtree(target, ignore_errors=True)
            if created_parent:
                try:
                    parent.rmdir()
                except OSError:
                    pass
            raise LibraryError(tr("Impossible de créer la bibliothèque : {reason}", reason=getattr(exc, 'message', None) or exc))
        entry = {"id": _new_id(), "name": name, "icon": icon or None, "data_dir": str(target)}
        boot["libraries"] = [*_entries(boot), entry]
        _save(boot)
        return _lib(entry)


def add_existing(data_dir: str | Path, name: str | None = None) -> Library:
    """Enregistre un dossier de bibliothèque existant (contenant `catalogue.sqlite3`)."""
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        path = Path(normalize_path(data_dir))
        if not (path / "catalogue.sqlite3").is_file():
            raise LibraryError(tr("Ce dossier ne contient pas de bibliothèque."))
        if any(same_folder(e["data_dir"], str(path)) for e in _entries(boot)):
            raise LibraryError(tr("Cette bibliothèque est déjà dans la liste."))
        check_data_dir_location(path, read_sources(path / "catalogue.sqlite3"))
        label = name or (path.name[:-len(EXTENSION)] if path.name.endswith(EXTENSION) else path.name)
        entry = {"id": _new_id(), "name": _check_name(label, boot), "icon": None, "data_dir": str(path)}
        boot["libraries"] = [*_entries(boot), entry]
        _save(boot)
        return _lib(entry)


def rename(library_id: str, name: str) -> Library:
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        e = _require(boot, library_id)
        e["name"] = _check_name(name, boot, ignore_id=library_id)
        boot["libraries"] = _entries(boot)
        _save(boot)
        return _lib(e)


def set_icon(library_id: str, icon: str | None) -> Library:
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        e = _require(boot, library_id)
        e["icon"] = icon or None
        boot["libraries"] = _entries(boot)
        _save(boot)
        return _lib(e)


def remove(library_id: str, switch_to: str | None = None) -> None:
    """Retire du registre SANS supprimer les fichiers de données (seul le cache de vignettes,
    régénérable, est supprimé). Refus : dernière bibliothèque ; bibliothèque active sans `switch_to`."""
    _no_demo()
    with _lock:
        ensure_registry()
        boot = paths.read_bootstrap()
        _require(boot, library_id)
        entries = _entries(boot)
        if len(entries) <= 1:
            raise LibraryError(tr("Impossible de retirer la dernière bibliothèque."))
        if library_id == active_id():
            if switch_to is None:
                raise LibraryError(tr("Choisissez d'abord une autre bibliothèque : celle-ci est ouverte."))
            if switch_to == library_id:
                raise LibraryError(tr("La bibliothèque de remplacement doit être différente."))
            _require(boot, switch_to)
            boot["active"] = switch_to
        boot["libraries"] = [e for e in entries if e["id"] != library_id]
        _save(boot)
    cache.remove_library_cache(library_id)


def validate() -> dict[str, bool]:
    """Disponibilité de chaque bibliothèque (dossier présent) ; ne lève jamais d'exception."""
    try:
        return {l.id: l.available for l in ensure_registry()}
    except Exception:  # noqa: BLE001
        return {}


def startup_library() -> Library | None:
    """Bibliothèque à ouvrir au démarrage : l'active si disponible, sinon la première disponible
    (devenue active). S'il n'y en a aucune de disponible : l'active (indisponible), ou None."""
    if paths.demo_active():
        return demo_library()
    libs = ensure_registry()
    active = get_active()
    if active is not None and active.available:
        return active
    for l in libs:
        if l.available:
            try:
                return set_active(l.id)
            except (LibraryError, OSError):
                return l
    return active
