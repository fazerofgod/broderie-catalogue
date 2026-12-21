"""Collection partagée du NAS dans l'Explorer : recherche dans l'index local (lecture seule), vignettes et fichiers à la demande. Sans Qt.

Jamais de `explore._get` ici : le NAS passe par `core.nas.transport` (réseau local, ses propres garde-fous).
Tout est écrit sous `cache_root()` seulement.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from core import explore, keychain, source_guard
from core.i18n import tr
from core.indexer import sha256_file
from core.nas import DEFAULT_URL, FILES_DIR, INDEX_DB, INDEX_DIR, MANIFEST, SITE, THUMBS, transport
from core.nas.sync import SyncState, cache_root, local_state, sync
from core.nas.transport import NasAddressRefused, NasUnavailable
from core.textutil import escape_like, fold_text

KEY_URL = "nas_collection_url"
_url: str | None = None
_last: SyncState | None = None    # dernier résultat de synchronisation (pour l'état affiché dans les Réglages)
_token: str | None = None
_token_loaded = False             # le Trousseau est un sous-processus : lu une fois, dans un worker (`_creds`)
_remote: dict[str, dict] = {}      # lignes de la recherche en ligne, par sha256 (pour `entry` sans index local)
_REMOTE_MAX = 2000
_remote_lock = threading.Lock()
_SHA = re.compile(r"[0-9a-f]{64}")


def configure(url: str | None, token: str | None = None) -> None:
    """Adresse de la collection (validée à l'usage par `transport_for`) ; vide : source désactivée.
    `token` (facultatif) évite la lecture du Trousseau."""
    global _url
    _url = (url or "").strip() or None
    if token is not None:
        set_token(token)


def set_token(token: str | None) -> None:
    """Jeton déjà écrit dans le Trousseau (ou effacé) : met le cache à jour."""
    global _token, _token_loaded
    _token, _token_loaded = token or None, True


def _creds() -> tuple[str | None, str | None]:
    """(adresse, jeton) lus une seule fois par appel, pour qu'un changement des Réglages ne s'y mélange pas.
    Peut lire le Trousseau : à appeler depuis un worker."""
    url = _url
    if not _token_loaded:
        set_token(keychain.get_secret(keychain.NAS_TOKEN))
    return url, _token


def has_token() -> bool:
    return _creds()[1] is not None


def effective_url(setting: str | None) -> str:
    """Réglage absent : adresse par défaut ; chaîne vide enregistrée par l'utilisateur : désactivé."""
    return DEFAULT_URL if setting is None else setting


def apply_setting(url: str | None) -> None:
    """Applique le réglage (`None` = adresse par défaut) : retire la protection du volume précédent (sinon elle resterait après un changement
    d'adresse) puis reconfigure la source."""
    global _last
    old = _url
    configure(effective_url(url))
    if old and old != _url:
        if "://" not in old:
            source_guard.unprotect(old)
        _last = None


def start_sync(runner, on_result=None, on_progress=None):
    """Synchronise l'index en tâche de fond ; sans adresse, ne lance rien. Retourne la tâche ou None."""
    if not _url:
        return None

    def work(tc) -> SyncState:
        global _last
        url, token = _creds()
        if not token and (url or "").startswith(("http://", "https://")):     # le manifeste exige le jeton : recherche en ligne seulement
            st = SyncState("public")
            if url == _url and not tc.cancel.is_set():
                _last = st
            return st
        try:
            # le DNS de la validation se fait ici, hors thread principal
            st = sync(transport.transport_for(url, token=token), tc.cancel, tc.progress)
        except NasAddressRefused as exc:
            st = SyncState("error", message=str(exc))
        except NasUnavailable as exc:        # volume non monté
            st = SyncState("offline", message=str(exc))
        if url == _url and not tc.cancel.is_set():     # adresse changée ou tâche annulée : résultat périmé
            _last = st
        return st
    return runner.submit(work, key="nas-sync", on_result=on_result, on_progress=on_progress)


def status_text(st: SyncState | None = None) -> str:
    st = st or _last or local_state()
    try:
        day = datetime.fromisoformat(st.generated_at).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        day = st.generated_at
    if st.status in ("updated", "up_to_date"):
        return tr("À jour : index du {date}, {n} motifs", date=day, n=st.count)
    if st.status == "offline" and st.generated_at:
        return tr("Hors ligne : index du {date}", date=day)
    if st.status == "offline":
        return tr("Hors ligne")
    if st.status == "error":
        return tr("Erreur : {message}", message=st.message)
    if st.status == "denied":
        return st.message
    if st.status == "public" or (_url and _token_loaded and not _token and not _has_index()):
        return tr("Accès public : recherche en ligne, 20 motifs par jour")
    return tr("Jamais synchronisé")


def _has_index() -> bool:
    return (cache_root() / INDEX_DB).is_file()


def available() -> bool:
    return bool(_url)


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect((cache_root() / INDEX_DB).absolute().as_uri() + "?mode=ro", uri=True)   # as_uri échappe # ? %
    con.row_factory = sqlite3.Row            # colonnes lues par nom : index v1 sans exp_*, v2 avec
    return con


def _mm(v) -> float | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else None


def _result(row) -> explore.Result:
    r = dict(row)
    rel, sha, fmt, stitches = r["rel_path"], r["sha256"], r.get("format"), r.get("stitches")
    w, h = _mm(r.get("width_mm")), _mm(r.get("height_mm"))
    folder = rel.rpartition("/")[0]
    parts = [folder, tr("{n} points", n=stitches) if stitches else ""]
    if r.get("exp_convertible") == 0:        # reste visible : seule la conversion EXP est impossible
        parts.append(tr("Non convertible en EXP : {reason}", reason=r.get("exp_error") or "—"))
    info = " · ".join(p for p in parts if p)
    return explore.Result(
        SITE, f"{SITE}:{sha}", r.get("title") or Path(rel).stem, "", f"nas:{sha}", f"nas:{rel}", kind="design",
        tags=tuple((r.get("tags_text") or "").split()), info=info,
        formats=(fmt.lower(),) if isinstance(fmt, str) and fmt else (),
        dims=f"{math.ceil(w)}x{math.ceil(h)}" if w and h else "", description=info)


def _results(rows) -> list[explore.Result]:
    out = []
    for row in rows:
        try:
            out.append(_result(row))
        except Exception:  # noqa: BLE001, S112 - une ligne corrompue ne doit pas faire échouer la recherche
            continue
    return out


def _search_remote(query: str, limit: int) -> list[explore.Result]:
    """Sans index local : recherche en ligne (passerelle publique). Hors ligne ou limite atteinte : aucun résultat."""
    url, token = _creds()
    if not url or not url.startswith(("http://", "https://")):
        return []
    try:
        data = transport.transport_for(url, token=token).get_json("api/search", {"q": query, "limit": min(limit, 50)})
        rows = [r for r in data["results"][:50] if isinstance(r, dict) and isinstance(r.get("rel_path"), str)
                and _SHA.fullmatch(str(r.get("sha256")))]
    except (NasUnavailable, NasAddressRefused, KeyError, TypeError, AttributeError):
        return []
    with _remote_lock:
        for r in rows:
            _remote.pop(r["sha256"], None)
            _remote[r["sha256"]] = r
        while len(_remote) > _REMOTE_MAX:
            del _remote[next(iter(_remote))]
    return _results(rows)


def search(query: str, limit: int = 200, cancel=None) -> list[explore.Result]:
    if not _has_index():
        return _search_remote(query, limit)
    toks = re.findall(r"\w+", fold_text(query))
    con = _connect()
    try:
        if not toks:
            return _results(con.execute("SELECT * FROM pattern ORDER BY mtime_ns DESC, rel_path LIMIT ?", (limit,)))
        try:
            sql = ("SELECT p.* FROM pattern_fts f JOIN pattern p ON p.rel_path = f.rel_path "
                   "WHERE pattern_fts MATCH ? ORDER BY rank LIMIT ?")
            return _results(con.execute(sql, (" AND ".join(f'"{t}"*' for t in toks), limit)))
        except sqlite3.OperationalError:                    # sans table FTS5 : repli LIKE
            like = " AND ".join("(tags_text LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\')" for _ in toks)
            args = [f"%{escape_like(t)}%" for t in toks for _ in range(2)]
            return _results(con.execute(f"SELECT * FROM pattern WHERE {like} ORDER BY rel_path LIMIT ?", (*args, limit)))
    finally:
        con.close()


def entry(sha: str) -> dict | None:
    """Fiche d'un motif de l'index local (pour l'Atelier) : rel_path, sha256, format, dimensions, version de l'index."""
    if not _SHA.fullmatch(sha or ""):
        return None
    if not _has_index():
        r = _remote.get(sha)
        return r and {**{k: r.get(k) for k in ("rel_path", "sha256", "format", "width_mm", "height_mm", "thumb")}, "version": None}
    con = _connect()
    try:
        row = con.execute("SELECT rel_path, sha256, format, width_mm, height_mm, thumb FROM pattern WHERE sha256 = ?",
                          (sha,)).fetchone()
    finally:
        con.close()
    if not row:
        return None
    try:
        version = json.loads((cache_root() / MANIFEST).read_text("utf-8")).get("version")
    except (OSError, ValueError):
        version = None
    return dict(zip(("rel_path", "sha256", "format", "width_mm", "height_mm", "thumb"), row), version=version)


def origin_of(e: dict, sha256: str, parent: str | None = None):
    """Provenance (table pattern_origin) du fichier `sha256` de la collection, copié ou dérivé du motif NAS `e` (`entry`)."""
    from core.repos.origins import Origin
    return Origin(sha256, SITE, parent_sha256=parent, item_key=e["rel_path"], original_path=e["rel_path"],
                  content_sha256=e["sha256"], source_version=None if e["version"] is None else str(e["version"]),
                  width=e["width_mm"], height=e["height_mm"], license_type="unknown", status="downloaded")


def thumbnail(sha: str, cancel=None) -> bytes | None:
    """Vignette en cache, sinon téléchargée une fois ; None si absente ou NAS injoignable."""
    if not _SHA.fullmatch(sha or ""):
        return None
    f = cache_root() / THUMBS / f"{sha}.png"
    if not f.is_file():
        e = entry(sha)
        url, token = _creds()
        if not e or not e["thumb"] or not url:
            return None
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            transport.transport_for(url, token=token).get(f"{INDEX_DIR}/{THUMBS}/{sha}.png", f, cancel, None, 5_000_000)
        except (NasUnavailable, ValueError):
            return None
    try:
        return f.read_bytes()
    except OSError:
        return None


def fetch(result_or_sha, cancel=None) -> Path:
    """Fichier du motif en cache (téléchargé si besoin, empreinte vérifiée). `NasUnavailable` si le NAS est injoignable."""
    sha = result_or_sha if isinstance(result_or_sha, str) else result_or_sha.key.rpartition(":")[2]
    e = entry(sha)
    if not e:
        raise ValueError(tr("Motif absent de l'index du catalogue distant."))
    # chemin d'origine réutilisé : l'ajout à un dossier garde le nom du fichier
    f = cache_root() / "files" / sha / Path(e["rel_path"]).name
    if f.is_file():
        if sha256_file(str(f), cancel) == sha:
            return f
        f.unlink()
    url, token = _creds()
    if not url:
        raise NasUnavailable(tr("Catalogue distant non configuré."))
    f.parent.mkdir(parents=True, exist_ok=True)
    # shortcut: no size cap on the files cache, add LRU eviction if it grows
    transport.transport_for(url, token=token).get(f"{FILES_DIR}/{e['rel_path']}", f, cancel)
    if sha256_file(str(f), cancel) != sha:
        f.unlink(missing_ok=True)
        raise ValueError(tr("Fichier du NAS corrompu : empreinte incorrecte."))
    return f
