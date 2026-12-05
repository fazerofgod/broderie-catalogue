"""Chemins de l'application (base de données, cache, journaux, ressources)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

APP_NAME = "BroderieCatalogue"
ENV_DATA_DIR = "BRODERIE_DATA_DIR"
ENV_CACHE_DIR = "BRODERIE_CACHE_DIR"
DEFAULT_SOURCE = os.path.expanduser("~/Documents/Broderie")    # prérempli par l'assistant s'il existe
BOOTSTRAP_FILE = "bootstrap.json"

# Emplacement forcé pour la session en cours (réglage personnalisé inutilisable) : le réglage
# enregistré dans bootstrap.json n'est pas modifié.
_session_override: Path | None = None
_demo = False
DEMO_DIR_NAME = "demo"


def base_dir() -> Path:
    """Dossier de base fixe (contient bootstrap.json)."""
    env = os.environ.get(ENV_DATA_DIR)
    if env:
        return Path(env).expanduser()
    return Path.home() / "Library" / "Application Support" / APP_NAME


def bootstrap_path() -> Path:
    return base_dir() / BOOTSTRAP_FILE


def read_bootstrap() -> dict:
    try:
        data = json.loads(bootstrap_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_bootstrap(data: dict) -> None:
    base_dir().mkdir(parents=True, exist_ok=True)
    tmp = bootstrap_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, bootstrap_path())


def set_custom_data_dir(path: str | os.PathLike | None) -> None:
    """Mémorise (ou efface avec None) l'emplacement des données de la bibliothèque active.
    La clé `data_dir` reste écrite comme miroir (compatibilité avec les anciennes versions)."""
    global _session_override
    _session_override = None          # un choix explicite remplace l'éventuel repli de session
    data = read_bootstrap()
    if path is None:
        data.pop("data_dir", None)
    else:
        data["data_dir"] = str(Path(path).expanduser())
    entry = _active_entry(data)
    if entry is not None:
        entry["data_dir"] = data.get("data_dir") or str(base_dir())
    write_bootstrap(data)


def _active_entry(boot: dict | None = None) -> dict | None:
    """Entrée du registre de bibliothèques (bootstrap.json) correspondant à la bibliothèque active."""
    boot = read_bootstrap() if boot is None else boot
    libs = boot.get("libraries")
    if not isinstance(libs, list):
        return None
    valid = [e for e in libs if isinstance(e, dict) and e.get("id") and e.get("data_dir")]
    for e in valid:
        if e["id"] == boot.get("active"):
            return e
    return valid[0] if valid else None


def active_library_id() -> str | None:
    """Identifiant de la bibliothèque active ; None en démonstration, en repli de session ou avant
    la création du registre."""
    if _demo or _session_override is not None:
        return None
    entry = _active_entry()
    return str(entry["id"]) if entry else None


def custom_data_dir() -> Path | None:
    """Emplacement personnalisé enregistré (même s'il est ignoré pour la session)."""
    custom = read_bootstrap().get("data_dir")
    return Path(custom) if custom else None


def use_default_for_session() -> None:
    """Utilise l'emplacement par défaut pour cette session, sans effacer le réglage."""
    global _session_override
    _session_override = base_dir()


def session_override_active() -> bool:
    return _session_override is not None


def clear_session_override() -> None:
    global _session_override
    _session_override = None


def enable_demo() -> None:
    """Profil de données « demo » séparé (jamais le vrai catalogue, bootstrap ignoré)."""
    global _demo
    _demo = True


def demo_active() -> bool:
    return _demo


def data_dir() -> Path:
    """Dossier effectif de la base et du cache."""
    if _demo:
        return base_dir() / DEMO_DIR_NAME
    if _session_override is not None:
        return _session_override
    boot = read_bootstrap()
    entry = _active_entry(boot)
    custom = entry["data_dir"] if entry else boot.get("data_dir")
    return Path(custom) if custom else base_dir()


def global_settings_path() -> Path:
    """Réglages globaux (communs à toutes les bibliothèques) : JSON dans le dossier de base ; en
    démonstration, dans le profil demo (jamais dans le vrai profil)."""
    return (base_dir() / DEMO_DIR_NAME if _demo else base_dir()) / "settings.json"


def spools_path() -> Path:
    """Collection de bobines (« Couleurs »), commune à toutes les bibliothèques : JSON dans le dossier de
    base, mêmes règles d'isolement que `global_settings_path` (BRODERIE_DATA_DIR, profil demo)."""
    return (base_dir() / DEMO_DIR_NAME if _demo else base_dir()) / "spools.json"


def nuanciers_dir() -> Path:
    """Nuanciers de marque (JSON, un fichier par marque), communs à toutes les bibliothèques ; mêmes règles
    d'isolement que `spools_path`."""
    return (base_dir() / DEMO_DIR_NAME if _demo else base_dir()) / "nuanciers"


def db_path() -> Path:
    return data_dir() / "catalogue.sqlite3"


def cache_base_dir() -> Path:
    """Racine du cache applicatif (jamais sous les données) : variable d'environnement, sinon
    dérivée de BRODERIE_DATA_DIR (tests), sinon ~/Library/Caches/BroderieCatalogue."""
    env = os.environ.get(ENV_CACHE_DIR)
    if env:
        return Path(env).expanduser()
    if os.environ.get(ENV_DATA_DIR):
        return base_dir() / "cache"
    return Path.home() / "Library" / "Caches" / APP_NAME


def cache_dir() -> Path:
    """Dossier de cache effectif ; sous-dossier distinct en démonstration."""
    return cache_base_dir() / DEMO_DIR_NAME if _demo else cache_base_dir()


def library_thumbs_dir(library_id: str) -> Path:
    return cache_dir() / "thumbs" / library_id


def thumbs_dir() -> Path:
    """Vignettes de la bibliothèque active (un sous-dossier par bibliothèque) ; dossier commun
    `thumbs` sans bibliothèque (démonstration, repli de session, registre absent)."""
    lib = active_library_id()
    return library_thumbs_dir(lib) if lib else cache_dir() / "thumbs"


def converted_dir() -> Path:
    """Fichiers EXP convertis (cache régénérable, jamais dans un dossier source)."""
    return cache_dir() / "converted"


def legacy_thumbs_dir() -> Path:
    """Ancien emplacement des vignettes (dans les données), abandonné."""
    return data_dir() / "thumbs"


def simulator_sd_dir() -> Path:
    return data_dir() / "simulator_sd"


def logs_dir() -> Path:
    return data_dir() / "logs"


def ensure_dirs() -> None:
    for d in (data_dir(), cache_dir(), thumbs_dir(), simulator_sd_dir(), logs_dir()):
        d.mkdir(parents=True, exist_ok=True)


def resource_root() -> Path:
    """Racine des ressources (compatible PyInstaller)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)


def migrations_dir() -> Path:
    return resource_path("data", "migrations")
