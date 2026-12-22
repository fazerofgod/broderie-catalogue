"""Listes de sources : abonnements à des fichiers d'export (https, hôte public) dont les sites s'ajoutent à Explorer.

Sans Qt. Les sites d'une liste restent dans un cache disque par liste ; ils ne sont jamais fusionnés dans
`explore_sites`. `effective_sites` est l'unique point de lecture de la liste complète."""
from __future__ import annotations

import contextlib
import hashlib
import json
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse


from core import explore, explore_sites_io
from core.explore import ExploreError
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger(__name__)

KEY_LISTS = "explore_lists"                     # [{id, name, url, enabled, fetched_at, etag?, error?}]
KEY_OVERRIDES = "explore_list_overrides"        # {id de site de liste: activé} : survit aux mises à jour
KEY_HISTORY, KEY_SAVED = "search_history", "search_history_external"   # mêmes clés que ui/widgets/search_history.py
MAX_BYTES = 2_000_000
MAX_LISTS = 20
REFRESH_S = 24 * 3600


# --- abonnements ------------------------------------------------------------------------------------------
def get_lists(settings) -> list[dict]:
    """Abonnements sains (id, nom, https + hôte public) ; le reste est ignoré."""
    out, seen = [], set()
    for x in settings.get(KEY_LISTS, None) or []:
        if not isinstance(x, dict) or not str(x.get("id") or "") or x["id"] in seen or not valid_url(str(x.get("url") or "")):
            continue
        seen.add(x["id"])
        out.append({"id": str(x["id"]), "name": str(x.get("name") or "")[:80] or str(x["url"]), "url": str(x["url"]),
                    "enabled": x.get("enabled") is not False, "fetched_at": float(x.get("fetched_at") or 0),
                    "etag": str(x.get("etag") or ""), "error": str(x.get("error") or "")})
    return out[:MAX_LISTS]


def valid_url(url: str) -> bool:
    return url.startswith("https://") and explore._public_host(urlparse(url).hostname)


def add_list(settings, url: str, name: str = "") -> dict | None:
    """Ajoute un abonnement (None si l'adresse est refusée ou déjà abonnée). Le contenu se charge par `refresh_all`."""
    url, cur = url.strip(), get_lists(settings)
    if not valid_url(url) or any(url_key(x["url"]) == url_key(url) for x in cur) or len(cur) >= MAX_LISTS:
        return None
    new = {"id": uuid.uuid4().hex[:10], "name": name.strip()[:80] or urlparse(url).hostname, "url": url, "enabled": True,
           "fetched_at": 0.0, "etag": "", "error": ""}
    settings.set(KEY_LISTS, cur + [new])
    return new


def remove_list(settings, list_id: str) -> None:
    settings.set(KEY_LISTS, [x for x in get_lists(settings) if x["id"] != list_id])
    try:
        _cache_path(list_id).unlink()
    except OSError:
        pass
    register(settings)


def set_enabled(settings, list_id: str, on: bool) -> None:
    settings.set(KEY_LISTS, [{**x, "enabled": on} if x["id"] == list_id else x for x in get_lists(settings)])
    register(settings)


def register(settings) -> None:
    explore.register_sites(effective_sites(settings))


# --- liste effective ----------------------------------------------------------------------------------------
def url_key(url: str) -> str:
    """Adresse de recherche normalisée pour dédoublonner : schéma et hôte en minuscules, sans fragment ni « / » final."""
    u = urlparse(url.strip())
    return u._replace(scheme=u.scheme.lower(), netloc=u.netloc.lower(), path=u.path.rstrip("/"), fragment="").geturl()


def _cache_path(list_id: str) -> Path:
    return explore._root() / "lists" / (hashlib.sha1(list_id.encode("utf-8")).hexdigest() + ".json")


def _load_cache(list_id: str) -> dict:
    try:
        d = json.loads(_cache_path(list_id).read_text("utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def list_sites(lst: dict) -> list[dict]:
    """Sites en cache d'une liste, déjà identifiés (`list:<id>:<sha>`), activés par défaut."""
    out = []
    for s in _load_cache(lst["id"]).get("sites") or []:
        if isinstance(s, dict):
            out.append({**s, "enabled": True, "origin": lst["name"]})
    return [s for s in explore.normalize_sites(out) if s["id"].startswith(explore.LIST_PREFIX)]


def effective_sites(settings) -> list[dict]:
    """Intégrés + personnalisés + sites des listes actives (dans l'ordre des listes), dédoublonnés par adresse de recherche
    normalisée : première occurrence gardée. L'état coché d'un site de liste vient de `explore_list_overrides`."""
    out = explore.normalize_sites(settings.get(explore.KEY_SITES, []))
    seen = {url_key(s["url"]) for s in out if s["url"]}
    ov = settings.get(KEY_OVERRIDES, None)
    ov = ov if isinstance(ov, dict) else {}
    for lst in get_lists(settings):
        if not lst["enabled"]:
            continue
        for s in list_sites(lst):
            k = url_key(s["url"])
            if k not in seen:
                seen.add(k)
                out.append({**s, "enabled": ov.get(s["id"], True) is not False})
    return out


def effective_methods(settings) -> dict:
    """Méthodes de l'utilisateur + celles des listes actives (l'utilisateur prime en cas d'id identique)."""
    out = {}
    for lst in get_lists(settings):
        if lst["enabled"]:
            m = _load_cache(lst["id"]).get("methods")
            out.update({k: v for k, v in m.items() if explore.valid_rule(v.get("rule"))} if isinstance(m, dict) else {})
    return {**out, **(settings.get("explore_methods", None) or {})}


def set_site_enabled(settings, site_id: str, on: bool) -> None:
    ov = settings.get(KEY_OVERRIDES, None)
    settings.set(KEY_OVERRIDES, {**(ov if isinstance(ov, dict) else {}), site_id: bool(on)})
    register(settings)


# --- réseau -------------------------------------------------------------------------------------------------
def fetch(url: str, etag: str = "", session=None) -> tuple[bytes, str] | None:
    """(contenu, etag) ; None si 304 (inchangé). https + hôte public pour l'URL et chaque redirection, 2 Mo au plus."""
    label = tr("Liste de sources")
    if not valid_url(url):
        raise ExploreError(tr("{site} : adresse non autorisée.", site=label))
    sess = session or explore._new_session()
    headers = explore._headers(sess, {"Accept": "application/json", **({"If-None-Match": etag} if etag else {})})
    try:
        with contextlib.closing(explore._open(lambda u, **kw: explore._pinned_get(sess, "get", u, headers=headers, stream=True, timeout=explore.TIMEOUT, **kw),
                                              url, valid_url, label)) as r:
            if r.status_code == 304:
                return None
            if r.status_code != 200:
                raise ExploreError(tr("{site} : réponse inattendue du serveur (HTTP {status}).", site=label, status=r.status_code))
            if int(r.headers.get("Content-Length") or 0) > MAX_BYTES:
                raise ExploreError(tr("{site} : fichier trop volumineux, refusé.", site=label))
            buf = bytearray()
            for chunk in r.iter_content(64 * 1024):
                buf += chunk
                if len(buf) > MAX_BYTES:
                    raise ExploreError(tr("{site} : fichier trop volumineux, refusé.", site=label))
            return bytes(buf), str(r.headers.get("ETag") or "")
    except explore.NET_ERRORS as exc:
        raise ExploreError(tr("{site} : site injoignable ({error}).", site=label, error=type(exc).__name__)) from exc


def _write_cache(lst: dict, body: bytes) -> int:
    """Valide le contenu (même validateur que l'import) et l'enregistre ; retourne le nombre de sites."""
    try:
        entries, meths = explore_sites_io.valid_entries(json.loads(body))
    except ValueError as exc:
        raise ExploreError(str(exc) or tr("Fichier illisible.")) from exc
    sites, seen = [], set()
    for e in entries:
        k = url_key(e["url"])
        if k not in seen:
            seen.add(k)
            sites.append({"id": f"{explore.LIST_PREFIX}{lst['id']}:{hashlib.sha1(k.encode('utf-8')).hexdigest()[:10]}",
                          **{f: e[f] for f in ("name", "url", "type", "method_id")},
                          **{f: True for f in ("via_browser", "render") if e.get(f)}})
    data = json.dumps({"sites": sites, "methods": meths}, ensure_ascii=False).encode("utf-8")
    try:
        p = _cache_path(lst["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        explore._write_atomic(p, [data])
    except OSError as exc:
        raise ExploreError(str(exc)) from exc
    return len(sites)


def refresh_list(lst: dict, session=None, now: float | None = None) -> dict:
    """Met à jour une liste : renvoie l'abonnement à jour (jamais d'exception). En cas d'erreur, le cache précédent reste
    en place et le message est mémorisé ; sur 304, seule la date change."""
    now = time.time() if now is None else now
    try:
        got = fetch(lst["url"], lst.get("etag", "") if _load_cache(lst["id"]) else "", session)
        if got is not None:
            _write_cache(lst, got[0])
            lst = {**lst, "etag": got[1]}
        return {**lst, "fetched_at": now, "error": ""}
    except ExploreError as exc:
        return {**lst, "error": str(exc)}
    except Exception as exc:                            # liste en panne : jamais de plantage
        log.warning("liste %s : %r", lst.get("url"), exc)
        return {**lst, "error": tr("{site} : source indisponible ({error}).", site=tr("Liste de sources"), error=type(exc).__name__)}


def refresh_all(settings, *, force: bool = False, session=None, now: float | None = None) -> bool:
    """Met à jour les listes actives dues (toutes avec `force`). Fusionne l'état par id à la fin (l'utilisateur a pu
    ajouter ou retirer une liste entre-temps). Retourne vrai si quelque chose a été relu."""
    now = time.time() if now is None else now
    due = [x for x in get_lists(settings) if x["enabled"] and (force or now - x["fetched_at"] >= REFRESH_S)]
    done = {x["id"]: refresh_list(x, session, now) for x in due}
    if done:
        settings.set(KEY_LISTS, [{**x, **{k: done[x["id"]][k] for k in ("fetched_at", "etag", "error")}} if x["id"] in done else x
                                 for x in get_lists(settings)])
        register(settings)
    return bool(done)


def count_sites(lst: dict) -> int:
    return len(list_sites(lst))


# --- export / import complet --------------------------------------------------------------------------------
def build_export(settings) -> dict:
    st = {k: settings.get(k, None) for k in ("explore_card_fields", "explore_group", "explore_download_dir")}
    saved = settings.get(KEY_SAVED, None)
    return explore_sites_io.export_sites(settings.get(explore.KEY_SITES, []) or [], settings.get("explore_methods", {}) or {},
                                settings={k: v for k, v in st.items() if v is not None},
                                saved_searches=[t for t in saved if isinstance(t, str)] if isinstance(saved, list) else [],
                                lists=get_lists(settings))


def apply_import(settings, data) -> dict:
    """Applique un export v1/v2 : sites, méthodes, réglages, recherches sauvegardées (sans doublon) et abonnements (par URL).
    Retourne les compteurs {sites, saved, lists}. Lève ValueError si le fichier n'est pas un export."""
    from core.textutil import fold_text
    sites, methods, added = explore_sites_io.import_sites(data, settings.get(explore.KEY_SITES, []) or [], settings.get("explore_methods", {}) or {})
    extras = explore_sites_io.import_extras(data)
    settings.set("explore_methods", methods)
    explore.save_sites(settings, sites)
    for k, v in extras["settings"].items():
        settings.set(k, v)
    saved = 0
    for key in (KEY_HISTORY, KEY_SAVED):
        cur = [t for t in settings.get(key, None) or [] if isinstance(t, str)]
        known = {fold_text(t) for t in cur}
        new = []
        for t in extras["saved_searches"]:
            if fold_text(t) not in known:
                known.add(fold_text(t))
                new.append(t)
        settings.set(key, cur + new)
        saved = max(saved, len(new))
    n_lists = 0
    for x in extras["lists"]:
        if add_list(settings, x["url"], x["name"]) is not None:
            n_lists += 1
    register(settings)
    return {"sites": added, "saved": saved, "lists": n_lists}
