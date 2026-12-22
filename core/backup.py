"""Sauvegarde / restauration des données utilisateur (sans Qt).

Archive ZIP « Broderie Catalogue – sauvegarde AAAA-MM-JJ.broderiebackup » :

    manifest.json                      format, version de l'app, date, contenu, SHA-256 de chaque entrée
    settings.json                      réglages globaux
    spools.json                        bobines
    bootstrap.json                     registre des bibliothèques (chemins absolus réécrits : « ~/… » ou nom)
    libraries/<id>/catalogue.sqlite3   copie COHÉRENTE (API de sauvegarde sqlite3, base ouverte possible)
    libraries/<id>/icon.<ext>          icône personnalisée éventuelle

Jamais : cache de vignettes, fichiers de motifs (sources). Les noms d'entrées ne servent jamais de
chemins de destination (anti « zip-slip ») : seules des entrées de la liste blanche sont lues.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping

from core import libraries as libmod, paths, version as appversion
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("backup")

EXTENSION = ".broderiebackup"
FORMAT = "broderie-backup"
FORMAT_VERSION = 1
NAME_PREFIX = "Broderie Catalogue – sauvegarde"
MANIFEST = "manifest.json"
MAX_MANIFEST_BYTES = 2_000_000
MAX_ENTRY_BYTES = 50 * 1024 ** 3
DEFAULT_KEEP = 8
FREQUENCIES = {"off": 0, "daily": 86400, "weekly": 7 * 86400, "monthly": 30 * 86400}
DEFAULT_FREQUENCY = "weekly"
_AUTO_RE = re.compile(re.escape(NAME_PREFIX) + r" \d{4}-\d{2}-\d{2}(?: \d+)?" + re.escape(EXTENSION) + "$")
_LIB_ENTRY_RE = re.compile(r"^libraries/([A-Za-z0-9_-]{1,64})/(catalogue\.sqlite3|icon\.(?:png|jpg|jpeg|gif|webp))$")
_ICON_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


class BackupError(Exception):
    """Erreur de sauvegarde/restauration (message utilisateur en français)."""


class BackupCorrupt(BackupError):
    """Archive illisible, incomplète ou altérée."""


@dataclass(frozen=True)
class BackupLibrary:
    id: str
    name: str
    icon: str | None            # icône nommée « forme:couleur » ou None (l'image éventuelle : `has_icon_file`)
    has_db: bool
    has_icon_file: bool = False


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    app_version: str
    created: str                # ISO 8601
    format_version: int
    has_settings: bool
    has_spools: bool
    libraries: tuple[BackupLibrary, ...]
    size: int                   # taille de l'archive (octets)
    verified: bool              # empreintes de toutes les entrées vérifiées


@dataclass
class RestoreReport:
    safety_backup: Path | None = None
    settings_restored: bool = False
    spools_added: int = 0
    spools_existing: int = 0
    spools_replaced: bool = False
    libraries: list[tuple[str, str, str]] = field(default_factory=list)   # (nom, action, id résultant)
    errors: list[str] = field(default_factory=list)
    restart_required: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors


# --- noms, planification, rotation -------------------------------------------------------------------
def default_backup_dir() -> Path:
    return Path.home() / "Documents" / "Broderie Catalogue" / "Sauvegardes"


def backup_filename(day: datetime | None = None, label: str = "sauvegarde") -> str:
    d = (day or datetime.now()).strftime("%Y-%m-%d")
    return f"Broderie Catalogue – {label} {d}{EXTENSION}"


def _unique(directory: Path, name: str) -> Path:
    target, n = directory / name, 1
    stem = name[:-len(EXTENSION)]
    while target.exists():
        n += 1
        target = directory / f"{stem} {n}{EXTENSION}"
    return target


def list_backups(directory: str | os.PathLike) -> list[Path]:
    """Sauvegardes automatiques (nom normalisé) du dossier, de la plus récente à la plus ancienne."""
    try:
        files = [p for p in Path(directory).iterdir() if p.is_file() and _AUTO_RE.match(p.name)]
    except OSError:
        return []
    return sorted(files, key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def rotate(directory: str | os.PathLike, keep: int = DEFAULT_KEEP) -> list[Path]:
    """Ne garde que les `keep` sauvegardes automatiques les plus récentes ; retourne les supprimées.
    Les autres fichiers du dossier (dont les sauvegardes « avant restauration ») ne sont jamais touchés."""
    keep = max(1, int(keep or DEFAULT_KEEP))
    removed = []
    for p in list_backups(directory)[keep:]:
        try:
            p.unlink()
            removed.append(p)
        except OSError:
            pass
    return removed


def frequency_seconds(value: object) -> int:
    return FREQUENCIES.get(str(value or DEFAULT_FREQUENCY), FREQUENCIES[DEFAULT_FREQUENCY])


def is_due(frequency: object, last: float | None, now: float | None = None) -> bool:
    """Sauvegarde planifiée due ? (« off » : jamais ; sans dernière date : oui)."""
    span = frequency_seconds(frequency)
    if span <= 0:
        return False
    now = time.time() if now is None else now
    try:
        last = float(last or 0)
    except (TypeError, ValueError):
        last = 0
    return last <= 0 or now - last >= span or last > now + 3600


# --- outils ------------------------------------------------------------------------------------------
def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _redact_path(p: str) -> str:
    """Chemin absolu → « ~/… » s'il est dans le dossier personnel, sinon le seul nom du dossier."""
    try:
        home = str(Path.home())
        if p == home or p.startswith(home + os.sep):
            return "~" + p[len(home):]
    except (RuntimeError, OSError):
        pass
    return Path(p).name


def copy_database(src: Path, dst: Path) -> None:
    """Copie cohérente d'une base SQLite éventuellement ouverte ailleurs (API `backup`) puis contrôle."""
    s = sqlite3.connect(str(src), timeout=30)
    try:
        d = sqlite3.connect(str(dst))
        try:
            s.backup(d)
            row = d.execute("PRAGMA quick_check").fetchone()
            if not row or row[0] != "ok":
                raise BackupError(tr("La base de données est endommagée : sauvegarde impossible."))
            d.execute("PRAGMA journal_mode=DELETE")
        finally:
            d.close()
    except sqlite3.Error as exc:
        raise BackupError(tr("Copie de la base impossible ({error}).", error=type(exc).__name__)) from exc
    finally:
        s.close()


def _icon_file(lib: libmod.Library) -> Path | None:
    if lib.icon and os.path.isabs(lib.icon):
        p = Path(lib.icon)
        if p.is_file() and p.suffix.lower() in _ICON_EXT and p.stat().st_size < 20_000_000:
            return p
    return None


# --- création ----------------------------------------------------------------------------------------
def create_backup(dest: str | os.PathLike | None = None, *, label: str = "sauvegarde",
                  cancel=None, progress: Callable[[str], None] | None = None) -> Path:
    """Crée l'archive. `dest` : fichier (.broderiebackup) ou dossier (nom normalisé ; défaut : dossier de
    sauvegarde par défaut). Écriture atomique ; retourne le chemin final."""
    if paths.demo_active():
        raise BackupError(tr("Pas de sauvegarde en mode démonstration."))
    target = Path(dest) if dest is not None else default_backup_dir()
    if target.suffix != EXTENSION:
        target.mkdir(parents=True, exist_ok=True)
        target = _unique(target, backup_filename(label=label))
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
    say = progress or (lambda _t: None)
    work = Path(tempfile.mkdtemp(prefix="broderie-backup-"))
    tmp_zip = target.with_name(f".{target.name}.{threading.get_ident()}.{os.getpid()}.tmp")  # fil dans le nom : deux sauvegardes simultanées ne se heurtent pas
    entries: dict[str, dict] = {}
    try:
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            def put_file(name: str, path: Path) -> None:
                z.write(path, name)
                entries[name] = {"sha256": _sha(path), "size": path.stat().st_size}

            def put_bytes(name: str, data: bytes) -> None:
                z.writestr(name, data)
                entries[name] = {"sha256": _sha_bytes(data), "size": len(data)}

            def check_cancel() -> None:
                if cancel is not None and cancel.is_set():
                    raise BackupError(tr("Sauvegarde annulée."))

            say(tr("Réglages et bobines"))
            has_settings = has_spools = False
            sp = paths.global_settings_path()
            if sp.is_file():
                put_bytes("settings.json", sp.read_bytes())
                has_settings = True
            sps = paths.spools_path()
            if sps.is_file():
                put_bytes("spools.json", sps.read_bytes())
                has_spools = True
            libs = libmod.list_libraries()
            boot = paths.read_bootstrap()
            reg = []
            man_libs = []
            for lib in libs:
                check_cancel()
                has_db = has_icon = False
                if lib.available and lib.db_path.is_file():
                    say(tr("Bibliothèque « {name} »", name=lib.name))
                    copy = work / f"{lib.id}.sqlite3"
                    copy_database(lib.db_path, copy)
                    put_file(f"libraries/{lib.id}/catalogue.sqlite3", copy)
                    copy.unlink(missing_ok=True)
                    has_db = True
                    icon = _icon_file(lib)
                    if icon is not None:
                        put_file(f"libraries/{lib.id}/icon{icon.suffix.lower()}", icon)
                        has_icon = True
                named_icon = None if (lib.icon and os.path.isabs(lib.icon)) else lib.icon
                reg.append({"id": lib.id, "name": lib.name, "icon": named_icon,
                            "data_dir": _redact_path(str(lib.data_dir))})
                man_libs.append({"id": lib.id, "name": lib.name, "icon": named_icon,
                                 "has_db": has_db, "has_icon_file": has_icon})
            put_bytes("bootstrap.json", json.dumps(
                {"libraries": reg, "active": boot.get("active")}, ensure_ascii=False, indent=2).encode("utf-8"))
            manifest = {
                "format": FORMAT, "format_version": FORMAT_VERSION, "app_version": appversion.current_version(),
                "created": datetime.now().astimezone().isoformat(timespec="seconds"),
                "contents": {"settings": has_settings, "spools": has_spools, "libraries": man_libs},
                "files": entries,
            }
            z.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        os.replace(tmp_zip, target)
    except BackupError:
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        raise BackupError(tr("Sauvegarde impossible : {error}",
                             error=getattr(exc, "strerror", None) or type(exc).__name__)) from exc
    finally:
        tmp_zip.unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
    log.info("Sauvegarde créée (%d entrées)", len(entries))
    return target


def _drop_orphan_tmp(directory: Path) -> None:
    """Archives « .<nom>.<fil>.<pid>.tmp » laissées par une sauvegarde interrompue (processus terminé)."""
    for f in directory.glob(".*.tmp") if directory.is_dir() else ():
        try:
            pid = int(f.name.rsplit(".", 2)[-2])
            os.kill(pid, 0)                     # processus encore vivant : sauvegarde en cours, on n'y touche pas
        except ProcessLookupError:
            f.unlink(missing_ok=True)
        except (ValueError, PermissionError, OSError):
            continue


def auto_backup(directory: str | os.PathLike | None = None, keep: int = DEFAULT_KEEP, *,
                cancel=None) -> Path:
    """Sauvegarde planifiée : crée dans `directory` puis applique la rotation."""
    d = Path(directory) if directory else default_backup_dir()
    _drop_orphan_tmp(d)
    out = create_backup(d, cancel=cancel)
    rotate(d, keep)
    return out


# --- lecture / vérification ---------------------------------------------------------------------------
def _read_manifest(z: zipfile.ZipFile) -> dict:
    try:
        zi = z.getinfo(MANIFEST)
    except KeyError:
        raise BackupCorrupt(tr("Ce fichier n'est pas une sauvegarde de Broderie Catalogue (manifeste absent)."))
    if zi.file_size > MAX_MANIFEST_BYTES:
        raise BackupCorrupt(tr("Manifeste de sauvegarde invalide."))
    try:
        m = json.loads(z.read(zi).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, RuntimeError) as exc:
        raise BackupCorrupt(tr("Manifeste de sauvegarde illisible.")) from exc
    if not isinstance(m, dict) or m.get("format") != FORMAT or not isinstance(m.get("files"), dict) \
            or not isinstance(m.get("contents"), dict):
        raise BackupCorrupt(tr("Ce fichier n'est pas une sauvegarde de Broderie Catalogue."))
    fv = m.get("format_version")
    if not isinstance(fv, int) or fv > FORMAT_VERSION:
        raise BackupError(tr("Cette sauvegarde vient d'une version plus récente de l'application : mettez-la à jour."))
    return m


def _verify_entries(z: zipfile.ZipFile, manifest: dict) -> None:
    for name, meta in manifest["files"].items():
        ok_name = name in ("settings.json", "spools.json", "bootstrap.json") or _LIB_ENTRY_RE.match(name)
        if not ok_name or not isinstance(meta, dict):
            raise BackupCorrupt(tr("Sauvegarde invalide (entrée inattendue)."))
        try:
            zi = z.getinfo(name)
        except KeyError:
            raise BackupCorrupt(tr("Sauvegarde incomplète : « {name} » manque.", name=name))
        if zi.file_size != meta.get("size") or zi.file_size > MAX_ENTRY_BYTES:
            raise BackupCorrupt(tr("Sauvegarde altérée : taille de « {name} » incorrecte.", name=name))
        h = hashlib.sha256()
        try:
            with z.open(zi) as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except (zipfile.BadZipFile, OSError, RuntimeError, EOFError) as exc:
            raise BackupCorrupt(tr("Sauvegarde corrompue ({name}).", name=name)) from exc
        if h.hexdigest() != meta.get("sha256"):
            raise BackupCorrupt(tr("Sauvegarde altérée : empreinte de « {name} » incorrecte.", name=name))


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except FileNotFoundError:
        raise BackupError(tr("Fichier de sauvegarde introuvable."))
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupCorrupt(tr("Ce fichier n'est pas une sauvegarde valide (archive illisible).")) from exc


def inspect_backup(path: str | os.PathLike, verify: bool = True) -> BackupInfo:
    """Lit le manifeste (et, par défaut, vérifie toutes les empreintes). Lève `BackupCorrupt`/`BackupError`."""
    p = Path(path)
    with _open(p) as z:
        m = _read_manifest(z)
        if verify:
            _verify_entries(z, m)
        c = m["contents"]
        libs = []
        for e in c.get("libraries") or []:
            if isinstance(e, dict) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(e.get("id", ""))):
                libs.append(BackupLibrary(str(e["id"]), str(e.get("name") or libmod.DEFAULT_NAME),
                                          e.get("icon") if isinstance(e.get("icon"), str) else None,
                                          bool(e.get("has_db")), bool(e.get("has_icon_file"))))
        try:
            size = p.stat().st_size
        except OSError:
            size = 0
        return BackupInfo(p, str(m.get("app_version") or ""), str(m.get("created") or ""), m["format_version"],
                          bool(c.get("settings")), bool(c.get("spools")), tuple(libs), size, bool(verify))


# --- restauration -------------------------------------------------------------------------------------
def _extract(z: zipfile.ZipFile, name: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with z.open(name) as src, open(dest, "wb") as out:
        shutil.copyfileobj(src, out, 1 << 20)


def _unique_name(base: str, taken: set[str]) -> str:
    low = {t.casefold() for t in taken}
    name, n = base, 1
    while name.casefold() in low:
        n += 1
        name = f"{base} ({n})"
    return name


def _json_dict(data: bytes) -> dict:
    try:
        d = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise BackupCorrupt(tr("Réglages de la sauvegarde illisibles.")) from exc
    if not isinstance(d, dict):
        raise BackupCorrupt(tr("Réglages de la sauvegarde invalides."))
    return d


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.restore.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def restore_backup(path: str | os.PathLike, mode: str = "replace",
                   libraries: Mapping[str, str] | Iterable[str] | None = None, *,
                   settings: bool = True, spools: bool = True,
                   safety_dir: str | os.PathLike | None = None,
                   confirm: Callable[[str, str], bool] | None = None,
                   parent_dir: str | os.PathLike | None = None,
                   progress: Callable[[str], None] | None = None) -> RestoreReport:
    """Restaure une sauvegarde.

    mode « replace » : réglages globaux et bobines REMPLACÉS ; « merge » : réglages ajoutés seulement s'ils
    manquent, bobines fusionnées par marque + référence (les existantes priment).
    `libraries` : None = toutes les bibliothèques de l'archive ; itérable d'identifiants = ceux-ci ;
    mapping id → « new » (défaut : crée une NOUVELLE bibliothèque, jamais destructif) | « replace »
    (remplace la base de la bibliothèque de même id : exige `confirm("replace", nom) -> True`, refusé pour
    la bibliothèque active) | « skip ».
    Avant toute étape destructive, l'état courant est sauvegardé dans `safety_dir` (échec = abandon).
    L'archive est entièrement vérifiée (empreintes) avant la moindre écriture.
    `restart_required` indique qu'un redémarrage est nécessaire (réglages globaux remplacés)."""
    if mode not in ("replace", "merge"):
        raise BackupError(tr("Mode de restauration inconnu."))
    if paths.demo_active():
        raise BackupError(tr("Pas de restauration en mode démonstration."))
    say = progress or (lambda _t: None)
    info = inspect_backup(path, verify=True)
    wanted = {b.id: b for b in info.libraries if b.has_db}
    if libraries is None:
        actions = {i: "new" for i in wanted}
    elif isinstance(libraries, Mapping):
        actions = {str(i): str(a) for i, a in libraries.items()}
    else:
        actions = {str(i): "new" for i in libraries}
    actions = {i: a for i, a in actions.items() if i in wanted and a != "skip"}
    for a in actions.values():
        if a not in ("new", "replace"):
            raise BackupError(tr("Action de bibliothèque inconnue : {action}.", action=a))
    rep = RestoreReport()
    current = {l.id: l for l in libmod.list_libraries()}
    active = libmod.active_id()
    approved: dict[str, str] = {}
    for lid, act in actions.items():
        b = wanted[lid]
        if act == "replace" and lid in current:
            if lid == active:
                rep.errors.append(tr("« {name} » est la bibliothèque ouverte : ouvrez-en une autre, "
                                     "ou restaurez-la comme nouvelle bibliothèque.", name=b.name))
                continue
            if confirm is None or not confirm("replace", b.name):
                rep.errors.append(tr("Remplacement de « {name} » non confirmé : ignoré.", name=b.name))
                continue
            approved[lid] = "replace"
        else:
            approved[lid] = "new"
    destructive = (settings and info.has_settings and mode == "replace") or \
                  (spools and info.has_spools and mode == "replace") or "replace" in approved.values()
    if destructive:
        say(tr("Sauvegarde de l'état actuel"))
        try:
            rep.safety_backup = create_backup(safety_dir if safety_dir else default_backup_dir(),
                                              label="sauvegarde avant restauration")
        except BackupError as exc:
            raise BackupError(tr("Restauration annulée : la sauvegarde de sécurité a échoué ({error}).", error=exc)) from exc
    work = Path(tempfile.mkdtemp(prefix="broderie-restore-"))
    try:
        with _open(Path(path)) as z:
            if settings and info.has_settings:
                say(tr("Réglages"))
                data = _json_dict(z.read("settings.json"))
                if mode == "replace":
                    from core.settings import MIGRATION_MARKER
                    data[MIGRATION_MARKER] = True
                    _atomic_write_bytes(paths.global_settings_path(),
                                        json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))
                    rep.restart_required = True
                else:
                    cur_p = paths.global_settings_path()
                    try:
                        cur = json.loads(cur_p.read_text(encoding="utf-8"))
                        cur = cur if isinstance(cur, dict) else {}
                    except (OSError, ValueError):
                        cur = {}
                    added = {k: v for k, v in data.items() if k not in cur}
                    if added:
                        cur.update(added)
                        _atomic_write_bytes(cur_p, json.dumps(cur, ensure_ascii=False, indent=2).encode("utf-8"))
                        rep.restart_required = True
                rep.settings_restored = True
            if spools and info.has_spools:
                say(tr("Bobines"))
                _restore_spools(z, work, mode, rep)
            for lid, act in approved.items():
                say(tr("Bibliothèque « {name} »", name=wanted[lid].name))
                try:
                    _restore_library(z, wanted[lid], act, work, rep, parent_dir)
                except (BackupError, libmod.LibraryError, OSError, sqlite3.Error) as exc:
                    rep.errors.append(tr("« {name} » : {error}", name=wanted[lid].name,
                                         error=getattr(exc, "strerror", None) or exc))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    log.info("Restauration terminée (mode %s, %d erreur(s))", mode, len(rep.errors))
    return rep


def _restore_spools(z: zipfile.ZipFile, work: Path, mode: str, rep: RestoreReport) -> None:
    from core import spools as sp
    src = work / "spools.json"
    _extract(z, "spools.json", src)
    if mode == "replace":
        _atomic_write_bytes(paths.spools_path(), src.read_bytes())
        rep.spools_replaced = True
        return
    incoming = sp.SpoolStore(src)
    store = sp.get_store()
    for s in incoming.list():
        if store.find_duplicate(s.brand, s.ref, s.rgb, s.name) is not None:
            rep.spools_existing += 1
            continue
        try:
            new = store.add(rgb=s.rgb, brand=s.brand, ref=s.ref, name=s.name, note=s.note, favorite=s.favorite,
                            qty=s.qty, length_m=s.length_m, merge=False)
            if s.used_m:
                store.update(new.id, used_m=s.used_m)
            rep.spools_added += 1
        except sp.SpoolError as exc:
            rep.errors.append(tr("Bobine {label} : {error}", label=s.label, error=exc))
            break


def _restore_library(z: zipfile.ZipFile, b: BackupLibrary, action: str, work: Path, rep: RestoreReport,
                     parent_dir: str | os.PathLike | None) -> None:
    db_tmp = work / f"{b.id}.sqlite3"
    _extract(z, f"libraries/{b.id}/catalogue.sqlite3", db_tmp)
    chk = sqlite3.connect(str(db_tmp))
    try:
        ok = chk.execute("PRAGMA quick_check").fetchone()
    finally:
        chk.close()
    if not ok or ok[0] != "ok":
        raise BackupCorrupt(tr("base de données de la sauvegarde endommagée"))
    icon_name = next((n for n in z.namelist()
                      if n.startswith(f"libraries/{b.id}/icon.") and _LIB_ENTRY_RE.match(n)), None)
    if action == "replace":
        lib = libmod.get(b.id)
        if lib is None or not lib.data_dir.is_dir():
            raise BackupError(tr("dossier de la bibliothèque introuvable : restaurez-la comme nouvelle"))
        final = lib.db_path
        stage = final.with_name(final.name + ".restore.tmp")
        try:
            shutil.copyfile(db_tmp, stage)
            os.replace(stage, final)
        except BaseException:
            stage.unlink(missing_ok=True)
            raise
        # après le remplacement seulement : si la copie échoue, l'ancienne base garde son WAL
        for suffix in ("-wal", "-shm"):
            Path(str(final) + suffix).unlink(missing_ok=True)       # sinon pairé à tort à la nouvelle base
        libmod.invalidate_sources_cache()
        rep.libraries.append((lib.name, "replace", lib.id))
        return
    taken = {l.name for l in libmod.list_libraries()}
    name = _unique_name(b.name, taken)
    parent = Path(parent_dir) if parent_dir is not None else libmod.default_parent_dir()
    parent.mkdir(parents=True, exist_ok=True)
    base = libmod._dir_name(name)
    target, n = parent / base, 1
    while target.exists():
        n += 1
        target = parent / f"{base[:-len(libmod.EXTENSION)]} {n}{libmod.EXTENSION}"
    target.mkdir(parents=True)
    try:
        shutil.copyfile(db_tmp, target / "catalogue.sqlite3")
        lib = libmod.add_existing(target, name)
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
    icon = b.icon
    if icon_name:
        dest_dir = paths.base_dir() / "library_icons"
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{lib.id}{Path(icon_name).suffix}"
            _extract(z, icon_name, dest)
            icon = str(dest)
        except OSError:
            pass
    if icon:
        try:
            libmod.set_icon(lib.id, icon)
        except libmod.LibraryError:
            pass
    rep.libraries.append((lib.name, "new", lib.id))
