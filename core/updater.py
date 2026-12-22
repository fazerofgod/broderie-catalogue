"""Mises à jour via les GitHub Releases du dépôt public (sans jeton, sans Qt).

Flux : `check` (API, ETag, au plus 1×/24 h côté service) → `download` (streaming, reprise, SHA-256
obligatoire) → `install` (monte le .dmg, vérifie la signature, prépare la nouvelle app à côté de
l'ancienne, lance un script détaché qui attend la fin du processus, échange, retire la quarantaine,
relance). L'app n'est pas notariée : la confiance repose sur HTTPS + SHA-256 publié dans la release +
signature de code intacte + même identifiant de bundle. Aucune donnée personnelle n'est envoyée.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

import requests

from core import paths, update_helper, version as appversion
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("updater")

REPO = "fazerofgod/broderie-catalogue"
API_URL = f"https://api.github.com/repos/{REPO}/releases"
USER_AGENT = "BroderieCatalogue-Updater"
CHECK_INTERVAL_S = 24 * 3600
MAX_DMG_BYTES = 1_500_000_000          # au-delà : refusé (l'app figée fait quelques centaines de Mo)
MAX_SUMS_BYTES = 64_000
MAX_NOTES_CHARS = 6000
SUMS_NAME = "SHA256SUMS.txt"
LABEL_ARM, LABEL_INTEL = "Apple Silicon", "Intel"
def dev_message() -> str:
    return tr("Mise à jour disponible : relancez le build ou faites git pull.")


_SHA_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_SUMS_BLOCK_RE = re.compile(r"^[ \t]*Empreintes SHA-256[ \t]*:.*", re.M | re.S)   # ajouté en fin de notes par publish_release.sh
_ALLOWED_HOSTS = ("github.com", "githubusercontent.com")


class UpdateError(Exception):
    """Erreur de mise à jour (message utilisateur en français)."""


class UpdateCancelled(UpdateError):
    pass


class UpdateNotWritable(UpdateError):
    """Le dossier de l'app n'est pas inscriptible : `dmg_path` peut être ouvert pour installer à la main."""

    def __init__(self, message: str, dmg_path: Path | None = None) -> None:
        super().__init__(message)
        self.dmg_path = dmg_path


@dataclass(frozen=True)
class UpdateInfo:
    version: str                  # « 1.2.0 » (sans « v »)
    tag: str                      # « v1.2.0 »
    prerelease: bool
    notes: str                    # texte brut (markdown simplifié)
    html_url: str
    published_at: str = ""
    asset_name: str | None = None     # .dmg de l'architecture courante
    asset_url: str | None = None
    asset_size: int = 0
    sha256: str | None = None
    notes_md: str = ""            # notes en markdown brut (section du CHANGELOG de la version)
    source_url: str = ""          # archive des sources (asset « -source.tar.gz », à défaut tarball_url)
    source_sha256: str | None = None  # empreinte de l'asset « -source.tar.gz » (mise à jour en mode sources)

    @property
    def downloadable(self) -> bool:
        return bool(self.asset_url and self.asset_name)


# --- architecture ----------------------------------------------------------------------------------
def arch_label(machine: str | None = None) -> str:
    """« Apple Silicon » pour arm64, « Intel » pour x86_64. Se base sur l'architecture du PROCESSUS
    (`platform.machine`), pas du Mac : l'app Intel tournant sous Rosetta reçoit bien la version Intel."""
    m = (machine or platform.machine() or "").lower()
    return LABEL_ARM if m in ("arm64", "aarch64") else LABEL_INTEL


def dmg_name(app_name: str, label: str, version: str | None = None) -> str:
    """Nom de l'image publiée (packaging/build_app.sh) : « App v0.6.0 (Intel).dmg » ; sans version : ancien nom."""
    return f"{app_name} v{version} ({label}).dmg" if version else f"{app_name} ({label}).dmg"


def release_asset_name(label: str, version: str, app_name: str = "BroderieCatalogue") -> str:
    """Nom de l'asset sur GitHub, sans espace (GitHub les remplace) : « BroderieCatalogue-v0.6.0-arm64.dmg ».
    Même convention dans packaging/publish_release.sh."""
    return f"{app_name}-v{version}-{'arm64' if label == LABEL_ARM else 'x86_64'}.dmg"


def _asset_names(app_name: str, label: str, version: str) -> set[str]:
    """Noms acceptés (minuscules) : nouveau, anciens avec espaces (versionné ou non) et leur forme « pointée »."""
    old = {dmg_name(app_name, label, version), dmg_name(app_name, label)}
    dotted = {re.sub(r"\.+", ".", re.sub(r"[ ()]+", ".", n)) for n in old}
    return {n.lower() for n in {release_asset_name(label, version), *old, *dotted}}


# --- texte -----------------------------------------------------------------------------------------
def markdown_to_text(md: str, limit: int = MAX_NOTES_CHARS) -> str:
    """Notes de version : markdown → texte brut lisible (titres, gras, liens, code, listes)."""
    out: list[str] = []
    in_code = False
    for raw in (md or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if not in_code:
            line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
            line = re.sub(r"^\s*[-*+]\s+", "• ", line)
            line = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", line)
            line = re.sub(r"\[([^\]]+)\]\(([^)]*)\)", r"\1 (\2)", line)
            line = re.sub(r"(\*\*|__)(.+?)\1", r"\2", line)
            line = re.sub(r"(?<![\w*])[*_]([^*_\n]+)[*_](?![\w*])", r"\1", line)
            line = re.sub(r"`([^`]*)`", r"\1", line)
            line = re.sub(r"<[^>]+>", "", line)
        out.append(line)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()
    return text[:limit].rstrip() + ("…" if len(text) > limit else "")


def display_notes(md: str) -> str:
    """Notes montrées à l'utilisateur : seulement les nouveautés, sans le bloc « Empreintes SHA-256 » ni ligne
    d'empreinte isolée (la vérification du téléchargement lit, elle, les notes brutes)."""
    md = _SUMS_BLOCK_RE.sub("", md or "")
    return "\n".join(line for line in md.splitlines() if not _SHA_RE.search(line)).strip()


def parse_sums(text: str, filename: str | None = None, label: str | None = None) -> str | None:
    """Empreinte SHA-256 d'un fichier dans un texte « <hex64>  nom » (SHA256SUMS.txt) ou dans des notes
    (ligne contenant le nom du fichier, à défaut la plateforme). None si introuvable."""
    best = None
    for line in (text or "").splitlines():
        m = _SHA_RE.search(line)
        if not m:
            continue
        low = line.lower()
        if filename and filename.lower() in low:
            return m.group(1).lower()
        if label and f"({label})".lower() in low and best is None:
            best = m.group(1).lower()
    return best


# --- réseau ----------------------------------------------------------------------------------------
def _headers(extra: dict | None = None) -> dict:
    h = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    h.update(extra or {})
    return h


def _trusted(url: str) -> bool:
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in _ALLOWED_HOSTS)


def _release_page(url) -> str:
    """Page de la release : https://github.com uniquement (sinon vide, jamais ouverte)."""
    u = urlparse(str(url or ""))
    return str(url) if u.scheme == "https" and (u.hostname or "").lower() == "github.com" else ""


def _new_session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def default_cache_file() -> Path:
    return paths.cache_dir() / "updater" / "releases.json"


def updates_dir() -> Path:
    """Téléchargements en cours / terminés (cache régénérable)."""
    return paths.cache_dir() / "updates"


def _read_cache(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(path: Path, etag: str, body: list) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"etag": etag, "releases": body}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _fetch_releases(session, timeout: float, cache_file: Path | None) -> list:
    cached = _read_cache(cache_file) if cache_file else {}
    etag = cached.get("etag") if isinstance(cached.get("releases"), list) else None
    extra = {"If-None-Match": etag} if etag else {}
    try:
        r = session.get(API_URL, params={"per_page": 30}, headers=_headers(extra), timeout=timeout)
    except requests.RequestException as exc:
        raise UpdateError(tr("Serveur de mises à jour injoignable ({error}).", error=type(exc).__name__)) from exc
    if r.status_code == 304 and etag:
        return cached["releases"]
    if r.status_code in (403, 429):
        raise UpdateError(tr("Limite de requêtes du serveur atteinte : réessayez plus tard."))
    if r.status_code != 200:
        raise UpdateError(tr("Réponse inattendue du serveur de mises à jour (HTTP {status}).", status=r.status_code))
    try:
        data = r.json()
    except ValueError as exc:
        raise UpdateError(tr("Réponse illisible du serveur de mises à jour.")) from exc
    if not isinstance(data, list):
        raise UpdateError(tr("Réponse illisible du serveur de mises à jour."))
    new_etag = r.headers.get("ETag") if getattr(r, "headers", None) else None
    if cache_file and new_etag:
        _write_cache(cache_file, new_etag, data)
    return data


def _fetch_sums(session, url: str, timeout: float) -> str | None:
    if not _trusted(url):
        return None
    try:
        # redirections suivies à la main : un hôte non reconnu n'est jamais contacté
        r = _get_trusted(session, url, headers=_headers({"Accept": "application/octet-stream"}), timeout=timeout,
                         stream=True)
        if r.status_code != 200:
            return None
        raw = b""
        for chunk in r.iter_content(8192):
            raw += chunk
            if len(raw) > MAX_SUMS_BYTES:
                return None
        return raw.decode("utf-8", "replace")
    except (requests.RequestException, UpdateError):
        return None


def pick_release(releases: list, channel: str = "stable") -> dict | None:
    """Release la plus récente (par version) : jamais un brouillon ; « stable » exclut les pré-versions ;
    le tag doit être vX.Y.Z (éventuellement -pré-version)."""
    best, best_v = None, None
    for rel in releases:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        tag = str(rel.get("tag_name") or "")
        v = appversion.parse(tag) if re.match(r"^v\d", tag) else None
        if v is None:
            continue
        pre = bool(rel.get("prerelease")) or v.prerelease
        if pre and channel != "beta":
            continue
        if best_v is None or v > best_v:
            best, best_v = rel, v
    return best


def check(current: str, channel: str = "stable", timeout: float = 10.0, *, session=None,
          cache_file: Path | None = None, app_name: str = "Broderie Catalogue",
          machine: str | None = None) -> UpdateInfo | None:
    """Release plus récente que `current`, ou None. Lève `UpdateError` si le serveur est injoignable."""
    sess = session or _new_session()
    cache = cache_file if cache_file is not None else default_cache_file()
    rel = pick_release(_fetch_releases(sess, timeout, cache), channel)
    if rel is None:
        return None
    v = appversion.parse(str(rel["tag_name"]))
    if v is None or not appversion.is_newer(str(v), current):
        return None
    notes_md = str(rel.get("body") or "")
    label = arch_label(machine)
    want = _asset_names(app_name, label, str(v))
    asset = sums = src = None
    src_name = f"BroderieCatalogue-v{v}-source.tar.gz".lower()
    for a in rel.get("assets") or []:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "")
        if name.lower() in want and asset is None:
            asset = a
        elif name == SUMS_NAME:
            sums = a
        elif name.lower() == src_name:
            src = a
    sha = src_sha = None
    sums_text = ""
    if sums is not None and (asset is not None or src is not None):
        sums_text = _fetch_sums(sess, str(sums.get("browser_download_url") or ""), timeout) or ""
    if asset is not None:
        sha = parse_sums(sums_text, asset["name"]) or parse_sums(notes_md, asset["name"], label)
    if src is not None:
        src_sha = parse_sums(sums_text, src["name"]) or parse_sums(notes_md, src["name"])
    url = str(asset.get("browser_download_url") or "") if asset else ""
    if asset is not None and not _trusted(url):
        log.warning("Adresse de téléchargement refusée (hôte non reconnu)")
        asset, url = None, ""
    source = str(src.get("browser_download_url") or "") if src else str(rel.get("tarball_url") or "")
    return UpdateInfo(
        version=str(v), tag=str(rel["tag_name"]), prerelease=bool(rel.get("prerelease")) or v.prerelease,
        notes=markdown_to_text(display_notes(notes_md)), html_url=_release_page(rel.get("html_url")),
        published_at=str(rel.get("published_at") or ""),
        asset_name=str(asset["name"]) if asset else None, asset_url=url or None,
        asset_size=int(asset.get("size") or 0) if asset else 0, sha256=sha,
        notes_md=display_notes(notes_md), source_url=source if _trusted(source) else "",
        source_sha256=src_sha if src is not None and _trusted(source) else None)


def is_due(last_check: float | None, now: float | None = None, interval: float = CHECK_INTERVAL_S) -> bool:
    """Vrai si la dernière vérification date de plus de 24 h (ou n'a jamais eu lieu)."""
    try:
        last = float(last_check or 0)
    except (TypeError, ValueError):
        return True
    now = time.time() if now is None else now
    return last <= 0 or now - last >= interval or last > now + 3600     # horloge reculée : on revérifie


# --- téléchargement ----------------------------------------------------------------------------------
def sha256_of(path: Path, cancel=None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            if cancel is not None and cancel.is_set():
                raise UpdateCancelled(tr("Annulé."))
            h.update(chunk)
    return h.hexdigest()


def _safe_name(name: str | None) -> str:
    base = os.path.basename(name or "")
    if not base or base in (".", "..") or not base.lower().endswith((".dmg", ".tar.gz")):
        raise UpdateError(tr("Nom de fichier de mise à jour invalide."))
    return base


def _get_trusted(sess, url: str, **kw):
    """GET qui suit les redirections à la main (5 max) : chaque hôte est vérifié AVANT d'être contacté."""
    for _ in range(6):
        r = sess.get(url, allow_redirects=False, **kw)
        loc = r.headers.get("Location") if r.status_code in (301, 302, 303, 307, 308) else None
        if not loc:
            return r
        r.close()
        url = urljoin(url, loc)
        if not _trusted(url):
            raise UpdateError(tr("Redirection vers un hôte non reconnu : téléchargement refusé."))
    raise UpdateError(tr("Trop de redirections : téléchargement refusé."))


def download(info: UpdateInfo, dest_dir: str | os.PathLike, progress: Callable[[int, int], None] | None = None,
             cancel=None, *, session=None, timeout: float = 30.0, max_bytes: int = MAX_DMG_BYTES) -> Path:
    """Télécharge le .dmg (streaming, reprise d'un `.part`) et vérifie le SHA-256 publié (obligatoire :
    sans empreinte, refus). Retourne le chemin du .dmg vérifié ; le fichier partiel est détruit si
    l'empreinte ne correspond pas."""
    if not info.downloadable:
        raise UpdateError(tr("Aucun fichier de mise à jour pour cette architecture dans la release."))
    if not info.sha256 or not re.fullmatch(r"[0-9a-fA-F]{64}", info.sha256):
        raise UpdateError(tr("Empreinte SHA-256 absente de la release : téléchargement refusé."))
    if not _trusted(info.asset_url or ""):
        raise UpdateError(tr("Adresse de téléchargement non reconnue."))
    if info.asset_size and info.asset_size > max_bytes:
        raise UpdateError(tr("Fichier de mise à jour trop volumineux : refusé."))
    expected = info.sha256.lower()
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / _safe_name(info.asset_name)
    if final.is_file() and sha256_of(final, cancel) == expected:
        if progress:
            progress(final.stat().st_size, final.stat().st_size)
        return final
    part = final.with_name(final.name + ".part")
    have = part.stat().st_size if part.is_file() else 0
    if have > max_bytes or (info.asset_size and have > info.asset_size):
        part.unlink(missing_ok=True)
        have = 0
    sess = session or _new_session()
    headers = _headers({"Accept": "application/octet-stream"})
    if have:
        headers["Range"] = f"bytes={have}-"
    try:
        with _get_trusted(sess, info.asset_url, headers=headers, stream=True, timeout=timeout) as r:
            if not _trusted(getattr(r, "url", info.asset_url) or info.asset_url):
                raise UpdateError(tr("Redirection vers un hôte non reconnu : téléchargement refusé."))
            if r.status_code == 416 and have:           # partiel déjà complet ou périmé : on repart de zéro
                part.unlink(missing_ok=True)
                raise UpdateError(tr("Reprise impossible : relancez le téléchargement."))
            if r.status_code not in (200, 206):
                raise UpdateError(tr("Téléchargement refusé par le serveur (HTTP {status}).", status=r.status_code))
            if r.status_code == 200:
                have = 0                                # le serveur ignore la reprise
            length = int(v) if (v := r.headers.get("Content-Length") or "").isdigit() else 0  # illisible = inconnu
            total = have + length if length else info.asset_size
            if total and total > max_bytes:
                raise UpdateError(tr("Fichier de mise à jour trop volumineux : refusé."))
            done = have
            with open(part, "ab" if have else "wb") as f:
                for chunk in r.iter_content(256 * 1024):
                    if cancel is not None and cancel.is_set():
                        raise UpdateCancelled(tr("Téléchargement annulé."))
                    if not chunk:
                        continue
                    done += len(chunk)
                    if done > max_bytes:
                        raise UpdateError(tr("Fichier de mise à jour trop volumineux : refusé."))
                    f.write(chunk)
                    if progress:
                        progress(done, total or done)
    except requests.RequestException as exc:
        raise UpdateError(tr("Téléchargement interrompu ({error}) : il reprendra où il s'est arrêté.",
                            error=type(exc).__name__)) from exc
    except OSError as exc:
        raise UpdateError(tr("Écriture impossible : {error}", error=exc.strerror or exc)) from exc
    if sha256_of(part, cancel) != expected:
        part.unlink(missing_ok=True)
        raise UpdateError(tr("Empreinte SHA-256 incorrecte : le fichier téléchargé est refusé et supprimé."))
    os.replace(part, final)
    return final


# --- installation ------------------------------------------------------------------------------------
def _run(cmd: list[str], timeout: float = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _is_frozen() -> bool:
    return appversion.is_frozen()


INSTALL_SCRIPT = r'''#!/bin/bash
# Installeur détaché (généré par core/updater.py). Arguments : PID APP NEW OLD DMG RELAUNCH SCRIPTDIR LOG [FAIL]
PID="$1"; APP="$2"; NEW="$3"; OLD="$4"; DMG="$5"; RELAUNCH="$6"; SDIR="$7"; LOG="$8"; FAIL="${9:-}"
OPEN="${BC_OPEN:-/usr/bin/open}"; CODESIGN="${BC_CODESIGN:-/usr/bin/codesign}"
exec >>"$LOG" 2>&1
fail() { echo "$1"; [ -n "$FAIL" ] && printf '%s\n' "$1" > "$FAIL"; }   # relu au lancement suivant
echo "== $(date '+%F %T') mise à jour de $APP"
back_to_old() {
  [ -d "$OLD" ] && { rm -rf "$APP"; mv "$OLD" "$APP"; }
  rm -rf "$NEW"
  [ "$RELAUNCH" = "1" ] && "$OPEN" "$APP"
  rm -rf "$SDIR"; exit 1
}
for _ in $(seq 1 480); do kill -0 "$PID" 2>/dev/null || break; sleep 0.25; done
if kill -0 "$PID" 2>/dev/null; then fail "L'app ne s'est pas fermée : abandon."; rm -rf "$NEW"; [ "$RELAUNCH" = "1" ] && "$OPEN" "$APP"; rm -rf "$SDIR"; exit 1; fi
rm -rf "$OLD"
mv "$APP" "$OLD" || { fail "Impossible de déplacer l'ancienne version."; rm -rf "$NEW"; [ "$RELAUNCH" = "1" ] && "$OPEN" "$APP"; rm -rf "$SDIR"; exit 1; }
mv "$NEW" "$APP" || { fail "Impossible de placer la nouvelle version."; back_to_old; }
xattr -dr com.apple.quarantine "$APP" 2>/dev/null
"$CODESIGN" --verify --deep --strict "$APP" || { fail "Signature invalide après installation : retour arrière."; back_to_old; }
rm -rf "$OLD"
[ -n "$DMG" ] && rm -f "$DMG"
echo "Installation terminée."
[ "$RELAUNCH" = "1" ] && "$OPEN" "$APP"
rm -rf "$SDIR"
exit 0
'''


@dataclass(frozen=True)
class InstallPlan:
    script: Path
    staged: Path
    old: Path
    pid: int


def _find_app(mount: Path, preferred: str) -> Path:
    cand = mount / preferred
    if cand.is_dir():
        return cand
    apps = [p for p in mount.iterdir() if p.suffix == ".app" and p.is_dir()]
    if len(apps) == 1:
        return apps[0]
    raise UpdateError(tr("L'image disque ne contient pas l'application attendue."))


def _bundle_id(app: Path) -> str:
    try:
        return str(plistlib.loads((app / "Contents" / "Info.plist").read_bytes()).get("CFBundleIdentifier") or "")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""


def open_dmg(dmg_path: str | os.PathLike) -> None:
    """Ouvre l'image disque dans le Finder (installation manuelle)."""
    subprocess.Popen(["open", str(dmg_path)])


def install(dmg_path: str | os.PathLike, app_path: str | os.PathLike | None = None, *,
            relaunch: bool = True, pid: int | None = None, spawn: bool = True) -> InstallPlan:
    """Prépare le remplacement de l'app puis lance le script détaché (il attend la fin du processus `pid`,
    par défaut le nôtre). L'appelant doit ensuite QUITTER l'application.

    Refus propres : mode développement (message `dev_message()`), dossier non inscriptible
    (`UpdateNotWritable`, avec `dmg_path` à ouvrir), signature invalide, mauvais identifiant de bundle."""
    dmg = Path(dmg_path)
    app = Path(app_path) if app_path is not None else appversion.app_bundle_path()
    if not _is_frozen() or app is None:
        raise UpdateError(dev_message())
    if not dmg.is_file():
        raise UpdateError(tr("Fichier de mise à jour introuvable : relancez le téléchargement."))
    parent = app.parent
    if not (os.access(parent, os.W_OK | os.X_OK) and os.access(app, os.W_OK)):
        raise UpdateNotWritable(
            tr("Impossible de remplacer l'application dans « {folder} » (droits insuffisants). "
               "Ouvrez l'image disque et lancez « Installer Broderie Catalogue.command ».", folder=parent), dmg)
    pid = os.getpid() if pid is None else pid
    mnt = Path(tempfile.mkdtemp(prefix="broderie-update-mnt-"))
    staged = parent / f".{app.stem}.update-{pid}.app"
    mounted = False
    try:
        r = _run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-quiet",
                  "-mountpoint", str(mnt), str(dmg)])
        if r.returncode != 0:
            raise UpdateError(tr("Impossible d'ouvrir l'image disque téléchargée (fichier corrompu ?)."))
        mounted = True
        src = _find_app(mnt, app.name)
        if _run(["codesign", "--verify", "--deep", "--strict", str(src)]).returncode != 0:
            raise UpdateError(tr("Signature de la nouvelle version invalide : mise à jour refusée."))
        mine = _bundle_id(app)
        if mine and _bundle_id(src) != mine:
            raise UpdateError(tr("L'application contenue dans l'image n'est pas la bonne : mise à jour refusée."))
        shutil.rmtree(staged, ignore_errors=True)
        if _run(["ditto", str(src), str(staged)], timeout=900).returncode != 0:
            raise UpdateError(tr("La copie de la nouvelle version a échoué (espace disque ?)."))
        _run(["xattr", "-dr", "com.apple.quarantine", str(staged)])
        if _run(["codesign", "--verify", "--deep", "--strict", str(staged)]).returncode != 0:
            raise UpdateError(tr("La copie de la nouvelle version est incomplète : mise à jour refusée."))
    except (UpdateError, OSError, subprocess.SubprocessError) as exc:
        shutil.rmtree(staged, ignore_errors=True)
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(tr("Installation impossible : {error}",
                            error=getattr(exc, "strerror", None) or type(exc).__name__)) from exc
    finally:
        if mounted:
            _run(["hdiutil", "detach", "-quiet", str(mnt)])
        try:
            mnt.rmdir()
        except OSError:
            pass
    sdir = Path(tempfile.mkdtemp(prefix="broderie-update-"))
    os.chmod(sdir, 0o700)
    script = sdir / "install.sh"
    script.write_text(INSTALL_SCRIPT, encoding="utf-8")
    os.chmod(script, 0o700)
    old = parent / f"{app.name}.old"
    plan = InstallPlan(script, staged, old, pid)
    if spawn:
        try:
            log_file = paths.logs_dir() / "update-install.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            log_file = sdir / "install.log"
        subprocess.Popen(
            ["/bin/bash", str(script), str(pid), str(app), str(staged), str(old), str(dmg),
             "1" if relaunch else "0", str(sdir), str(log_file), str(failure_file())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True)
    return plan


# --- mode sources ------------------------------------------------------------------------------------
GIT, ARCHIVE = "git", "archive"


def source_root() -> Path:
    return Path(__file__).resolve().parent.parent


def source_mode(root: Path | None = None) -> str:
    """« git » (checkout : avance rapide sur le tag) ou « archive » (sources extraites d'une release)."""
    return GIT if ((root or source_root()) / ".git").exists() else ARCHIVE


def failure_file() -> Path:
    return updates_dir() / "last-failure.txt"


def pop_failure() -> str | None:
    """Raison d'un échec d'installation survenu après la fermeture (script détaché) ; lue une seule fois."""
    f = failure_file()
    try:
        text = f.read_text(encoding="utf-8").strip()
        f.unlink()
    except OSError:
        return None
    return text or None


def download_source(info: UpdateInfo, dest_dir: str | os.PathLike, progress: Callable[[int, int], None] | None = None,
                    cancel=None, **kw) -> Path:
    """Archive « -source.tar.gz » de la release : mêmes garde-fous que le .dmg (SHA-256 obligatoire)."""
    name = os.path.basename(urlparse(info.source_url or "").path)
    if not name.endswith(".tar.gz"):
        raise UpdateError(tr("Aucune archive des sources dans la release."))
    return download(replace(info, asset_name=name, asset_url=info.source_url, sha256=info.source_sha256,
                            asset_size=0), dest_dir, progress, cancel, **kw)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return _run(["git", "-C", str(root), *args], timeout=180)


def _git_plan(info: UpdateInfo, root: Path) -> dict:
    """Vérifie AVANT la fermeture que `git merge --ff-only` sur le tag passera : rien de local n'est perdu."""
    if shutil.which("git") is None:
        raise UpdateError(tr("git est introuvable : mise à jour automatique impossible."))
    st = _git(root, "status", "--porcelain", "--untracked-files=no")
    if st.returncode != 0:
        raise UpdateError(tr("Dépôt git illisible : mise à jour automatique impossible."))
    if st.stdout.strip():
        raise UpdateError(tr("Le dossier des sources contient des modifications non enregistrées : mise à jour "
                             "refusée pour ne rien perdre. Enregistrez-les (git commit ou git stash) puis réessayez."))
    if _git(root, "fetch", "--quiet", "--no-tags", "origin", f"refs/tags/{info.tag}").returncode != 0:
        raise UpdateError(tr("Impossible de récupérer la version {tag} depuis le dépôt git (réseau ou accès).",
                             tag=info.tag))
    ref = _git(root, "rev-parse", "FETCH_HEAD^{commit}").stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40,64}", ref):
        raise UpdateError(tr("Impossible de récupérer la version {tag} depuis le dépôt git (réseau ou accès).",
                             tag=info.tag))
    if _git(root, "merge-base", "--is-ancestor", "HEAD", ref).returncode != 0:
        raise UpdateError(tr("La branche actuelle a divergé de la version {tag} : fusionnez-la à la main "
                             "(git merge).", tag=info.tag))
    return {"mode": GIT, "ref": ref}


def _extract(archive: Path, root: Path, version: str) -> tuple[Path, Path]:
    """Extrait l'archive dans `root/.update-staging-*` (même volume) et vérifie qu'elle est la bonne version."""
    if not hasattr(tarfile, "data_filter"):
        raise UpdateError(tr("Python trop ancien pour extraire l'archive en sécurité : mettez Python à jour."))
    staging = Path(tempfile.mkdtemp(prefix=update_helper.STAGING_PREFIX, dir=root))
    try:
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(staging, filter="data")       # refuse chemins absolus, « .. » et liens sortants
        tops = list(staging.iterdir())
        top = tops[0] if len(tops) == 1 and tops[0].is_dir() else None
        conf = top / "packaging" / "app.conf" if top else None
        m = appversion._CONF_RE.search(conf.read_text(encoding="utf-8")) if conf and conf.is_file() else None
        if not (top and (top / "main.py").is_file() and (top / "core").is_dir() and m and m.group(1) == version):
            raise UpdateError(tr("L'archive des sources est incomplète ou n'est pas la version {version} : "
                                 "mise à jour refusée.", version=version))
        for name in os.listdir(top):                     # un dossier déplacé doit être inscriptible (son « .. »)
            dst = root / name
            if dst.is_dir() and not dst.is_symlink() and not os.access(dst, os.W_OK):
                raise UpdateError(tr("Impossible de modifier le dossier des sources « {folder} » (droits "
                                     "insuffisants).", folder=dst))
    except (UpdateError, tarfile.TarError, OSError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(tr("Extraction de l'archive impossible : {error}",
                            error=getattr(exc, "strerror", None) or type(exc).__name__)) from exc
    return staging, top


def install_source(info: UpdateInfo, archive: str | os.PathLike | None = None, root: str | os.PathLike | None = None,
                   *, relaunch: list[str] | tuple = (), pid: int | None = None, spawn: bool = True) -> dict:
    """Mode sources. Vérifie tout AVANT la fermeture (dépôt git propre et avance rapide possible, ou archive
    intègre extraite à côté), puis lance `core/update_helper.py` détaché : il attend la fin de `pid`, remplace
    (retour arrière en cas d'échec) et relance `relaunch`. L'appelant doit ensuite QUITTER l'application.
    Jamais touchés : données et réglages (~/Library), .venv, .git, fichiers locaux absents de l'archive."""
    root = Path(root) if root is not None else source_root()
    if not os.access(root, os.W_OK | os.X_OK):
        raise UpdateError(tr("Impossible de modifier le dossier des sources « {folder} » (droits insuffisants).",
                             folder=root))
    pid = os.getpid() if pid is None else pid
    if source_mode(root) == GIT:
        plan = _git_plan(info, root)
    else:
        if archive is None or not Path(archive).is_file():
            raise UpdateError(tr("Fichier de mise à jour introuvable : relancez le téléchargement."))
        staging, top = _extract(Path(archive), root, info.version)
        plan = {"mode": ARCHIVE, "staging": str(staging), "staged": str(top), "archive": str(archive),
                "backup": str(root / f".update-backup-{pid}")}
    try:
        sdir = Path(tempfile.mkdtemp(prefix="broderie-update-"))
        os.chmod(sdir, 0o700)
        helper = sdir / "update_helper.py"
        shutil.copyfile(Path(update_helper.__file__), helper)
        failure_file().parent.mkdir(parents=True, exist_ok=True)
        try:
            log_file = paths.logs_dir() / "update-install.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            log_file = sdir / "install.log"
        plan.update(pid=pid, root=str(root), relaunch=list(relaunch), log=str(log_file), fail=str(failure_file()),
                    sdir=str(sdir))
        (sdir / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        if spawn:
            subprocess.Popen([sys.executable, "-I", str(helper), str(sdir / "plan.json")],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True)
    except OSError as exc:
        if plan.get("staging"):
            shutil.rmtree(plan["staging"], ignore_errors=True)
        raise UpdateError(tr("Installation impossible : {error}", error=exc.strerror or type(exc).__name__)) from exc
    return plan
