"""Journaux et rapport de diagnostic (sans Qt) : aucun motif, aucun mot de passe, dossier personnel masqué (~)."""
from __future__ import annotations

import os
import platform
import re
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime
from importlib import metadata
from pathlib import Path

from core.textutil import plural
from core import libraries, paths
from core.logging_setup import get_logger, redact
from core.settings import GLOBAL_KEYS, GlobalSettings

log = get_logger("diagnostics")

MAX_LOG_BYTES = 300_000          # par fichier de journal (la fin du fichier est conservée)
MAX_TOTAL_LOG_BYTES = 1_000_000  # total des journaux dans l'archive
MAX_ERRORS = 40                  # « dernières erreurs » listées dans le rapport
# Réglages jamais exportés : adresses/noms de machine, géométrie de fenêtre, données volumineuses ou privées.
_HIDDEN = re.compile(r"(url|host|password|passwd|token|secret|geometry|splits|panels|image|order|rows|"
                     r"blocks|shortcuts|hoops_custom|hoop_templates|simulator)", re.I)
_MAX_VALUE = 120


def logs_dir() -> Path:
    d = paths.logs_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return d


def open_logs() -> bool:
    """Ouvre le dossier des journaux dans le Finder (non bloquant). False si impossible."""
    cmd = ["open", str(logs_dir())] if sys.platform == "darwin" else ["xdg-open", str(logs_dir())]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def anonymize(text: str) -> str:
    """Remplace le dossier personnel par « ~ », masque les secrets (même filtre que les journaux)."""
    home = os.path.expanduser("~")
    if home and home not in ("/", "~"):
        text = text.replace(home, "~")
        try:
            text = text.replace(os.path.realpath(home), "~")
        except OSError:
            pass
    user = os.path.basename(home.rstrip("/")) if home else ""
    if len(user) >= 3:
        text = re.sub(rf"(?<![\w.-])/Users/{re.escape(user)}(?![\w.-])", "~", text)
    return redact(text)


def _version(pkg: str) -> str:
    try:
        return metadata.version(pkg)
    except Exception:  # noqa: BLE001 - paquet absent
        return "absent"


def _app_version() -> str:
    try:
        from core import version          # module d'un autre lot : facultatif
        for name in ("APP_VERSION", "__version__", "VERSION", "version"):
            v = getattr(version, name, None)
            if isinstance(v, str) and v:
                return v
            if callable(v):
                return str(v())
    except Exception:  # noqa: BLE001
        pass
    return "inconnue"


def _library_lines() -> list[str]:
    try:
        libs = libraries.list_libraries()
    except Exception as exc:  # noqa: BLE001
        return [f"  (registre illisible : {type(exc).__name__})"]
    active = None
    try:
        active = libraries.active_id()
    except Exception:  # noqa: BLE001
        pass
    out = []
    for lib in libs:
        n: object = "indisponible"
        if lib.available and lib.db_path.is_file():
            try:
                con = sqlite3.connect(f"file:{lib.db_path}?mode=ro", uri=True, timeout=1.0)
                try:
                    n = con.execute("SELECT count(*) FROM pattern").fetchone()[0]
                    srcs = con.execute("SELECT count(*) FROM source_folder").fetchone()[0]
                    n = f"{plural(n, 'motif', 'motifs')}, {plural(srcs, 'dossier', 'dossiers')} source"
                finally:
                    con.close()
            except sqlite3.Error:
                n = "base illisible"
        out.append(f"  - {lib.name}{' (active)' if lib.id == active else ''} : {n}")
    return out or ["  (aucune)"]


def _settings_lines(gs: GlobalSettings) -> list[str]:
    out = []
    for key in sorted(GLOBAL_KEYS):
        if _HIDDEN.search(key) or not gs.has(key):
            continue
        v = gs.get(key)
        if isinstance(v, (dict, list)):
            text = f"({type(v).__name__} de {len(v)} élément(s))"
        else:
            text = str(v)
        out.append(f"  {key} = {anonymize(text)[:_MAX_VALUE]}")
    return out or ["  (valeurs par défaut)"]


def _key_state(gs: GlobalSettings) -> list[str]:
    mode = gs.get("dongle_mode")
    return [f"  mode de connexion : {mode or 'non configuré'}",
            f"  adresse enregistrée : {'oui' if gs.get('dongle_url') else 'non'}",
            f"  mode simulation : {'oui' if gs.get('fake_mode') else 'non'}",
            "  (adresse et mot de passe Wi-Fi jamais inclus)"]


def _log_files() -> list[Path]:
    d = paths.logs_dir()
    try:
        files = [p for p in d.iterdir() if p.is_file() and p.name.startswith("app.log")]
    except OSError:
        return []
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def _tail(path: Path, limit: int) -> str:
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > limit:
                f.seek(size - limit)
            data = f.read(limit)
    except OSError:
        return ""
    text = data.decode("utf-8", "replace")
    if size > limit:
        text = text.split("\n", 1)[-1]              # première ligne probablement coupée
    return text


def _last_errors(files: list[Path]) -> list[str]:
    found: list[str] = []
    for f in files:                                 # du plus récent au plus ancien
        lines = [ln for ln in _tail(f, MAX_TOTAL_LOG_BYTES).splitlines() if " ERROR " in ln or " CRITICAL " in ln]
        found += lines[::-1]                         # plus récentes d'abord
        if len(found) >= MAX_ERRORS:
            break
    return [anonymize(ln)[:400] for ln in found[:MAX_ERRORS]]


def build_report(settings: GlobalSettings | None = None) -> str:
    gs = settings or GlobalSettings(paths.global_settings_path())
    files = _log_files()
    errors = _last_errors(files)
    mac = platform.mac_ver()[0]
    try:
        import PySide6
        pyside = PySide6.__version__
    except Exception:  # noqa: BLE001
        pyside = "absent"
    lines = [
        "Rapport de diagnostic — Broderie Catalogue",
        f"Généré le : {datetime.now():%Y-%m-%d %H:%M:%S}",
        "",
        f"Version de l'application : {_app_version()}",
        f"macOS : {mac or platform.system()} ({platform.release()})",
        f"Architecture : {platform.machine()}",
        f"Python : {platform.python_version()}   PySide6 : {pyside}   onnxruntime : {_version('onnxruntime')}",
        "",
        "Bibliothèques (noms et effectifs ; aucun chemin) :",
        *_library_lines(),
        "",
        "Réglages globaux (non sensibles) :",
        *_settings_lines(gs),
        "",
        "Clé / machine :",
        *_key_state(gs),
        "",
        f"Dernières erreurs ({len(errors)}) :",
        *([f"  {e}" for e in errors] or ["  (aucune)"]),
        "",
    ]
    return "\n".join(lines)


def export_report(dest, settings: GlobalSettings | None = None) -> Path:
    """Écrit un .zip (rapport.txt + journaux récents bornés). `dest` : fichier .zip ou dossier existant
    (nom horodaté). Retourne le chemin écrit. Ne contient aucune donnée de motif ni mot de passe."""
    dest = Path(dest).expanduser()
    if dest.is_dir():
        dest = dest / f"Diagnostic-BroderieCatalogue-{datetime.now():%Y%m%d-%H%M%S}.zip"
    elif dest.suffix.lower() != ".zip":
        dest = dest.with_name(dest.name + ".zip")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    budget = MAX_TOTAL_LOG_BYTES
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("rapport.txt", build_report(settings))
            for f in _log_files():
                if budget <= 0:
                    break
                text = anonymize(_tail(f, min(MAX_LOG_BYTES, budget)))
                budget -= len(text.encode("utf-8"))
                z.writestr(f"journaux/{f.name}", text)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    log.info("Rapport de diagnostic exporté")
    return dest
