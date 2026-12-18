"""Explorer : export et import des sites personnalisés, de leurs méthodes et des réglages (fichier JSON)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from urllib.parse import urlparse

from core import explore, explore_extract
from core.i18n import tr

EXPORT_FORMAT = "broderie-explore-sites"
MAX_IMPORT_SITES = 200
EXPORT_VERSIONS = (1, 2)
MAX_SAVED = 100


def export_sites(sites, methods, *, settings: dict | None = None, saved_searches=None, lists=None) -> dict:
    """Export v2 : sites perso, méthodes, réglages Explorer, recherches sauvegardées (textes seuls) et abonnements."""
    out = [{k: s[k] for k in ("id", "name", "url", "type", "enabled", "method_id", "via_browser", "render") if k in s}
           for s in explore.normalize_sites(sites) if s["id"].startswith(explore.CUSTOM_PREFIX)]
    used = {s["method_id"] for s in out}
    return {"format": EXPORT_FORMAT, "version": 2, "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "sites": out, "methods": {k: v for k, v in (methods or {}).items() if k in used},
            "settings": dict(settings or {}), "saved_searches": list(saved_searches or []),
            "lists": [{"name": x["name"], "url": x["url"], "enabled": x.get("enabled", True)} for x in lists or []]}


def _check_export(data) -> None:
    if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
        raise ValueError(tr("Ce fichier n'est pas un export de sites Explorer."))
    if data.get("version") not in EXPORT_VERSIONS:
        raise ValueError(tr("Version d'export non prise en charge."))


def valid_entries(data) -> tuple[list[dict], dict]:
    """Sites d'un export (format vérifié), un à un validés : (entrées, méthodes valides par id recalculé).
    Entrée : id, name, url, type, enabled, via_browser, method_id ("" si règle absente ou invalide)."""
    _check_export(data)
    src_methods = data.get("methods") if isinstance(data.get("methods"), dict) else {}
    entries, meths = [], {}
    for s in data.get("sites") if isinstance(data.get("sites"), list) else []:
        if len(entries) >= MAX_IMPORT_SITES:
            break
        if not isinstance(s, dict) or not isinstance(s.get("id"), str):
            continue
        name, url = str(s.get("name") or "").strip()[:80], str(s.get("url") or "").strip()
        if not name or not url.startswith("https://") or "{q}" not in url or s.get("type") not in ("free", "paid") \
                or not explore._public_host(urlparse(url).hostname):
            continue
        m = src_methods.get(str(s.get("method_id") or ""))
        rule = {k: v for k, v in m["rule"].items() if k in explore._RULE_KEYS} if isinstance(m, dict) and isinstance(m.get("rule"), dict) else None
        mid = ""
        if explore.valid_rule(rule):
            mid = "m:" + explore_extract.fingerprint(rule)      # recalculé : l'id du fichier n'est pas fiable
            meths.setdefault(mid, {"fingerprint": mid[2:], "rule": rule, "created_at": str(m.get("created_at") or "")})
        entries.append({"id": s["id"], "name": name, "url": url, "type": s["type"], "enabled": bool(s.get("enabled", True)),
                        "method_id": mid, **({"via_browser": True} if s.get("via_browser") is True else {}),
                        **({"render": True} if s.get("render") is True else {})})
    return entries, meths


def import_sites(data, sites, methods) -> tuple[list[dict], dict, int]:
    """Fusionne un export (v1 ou v2) : sites perso seulement, fusion par URL, règles validées. Retourne (sites, méthodes, ajoutés)."""
    entries, found = valid_entries(data)
    cur, meths = explore.normalize_sites(sites), dict(methods or {})
    urls, added = {s["url"] for s in cur if s["url"]}, 0
    for e in entries:
        if len(cur) >= MAX_IMPORT_SITES:
            break
        if not e["id"].startswith(explore.CUSTOM_PREFIX) or e["url"] in urls:
            continue
        if e["method_id"]:
            meths.setdefault(e["method_id"], found[e["method_id"]])
        cur.append({**{k: e[k] for k in ("name", "url", "enabled", "type", "method_id")}, "id": explore.custom_id(e["name"], e["url"]),
                    **({"via_browser": True} if e.get("via_browser") else {}), **({"render": True} if e.get("render") else {})})
        urls.add(e["url"])
        added += 1
    return explore.normalize_sites(cur), meths, added


def import_extras(data) -> dict:
    """Réglages, recherches sauvegardées et abonnements d'un export, validés champ par champ (v1 : rien).
    Clés inconnues et valeurs invalides ignorées ; le dossier de téléchargement doit exister ici."""
    _check_export(data)
    raw = data.get("settings") if isinstance(data.get("settings"), dict) else {}
    st = {}
    f = raw.get("explore_card_fields")
    if isinstance(f, list):
        st["explore_card_fields"] = [k for k in explore.CARD_FIELDS if k in f]
    if isinstance(raw.get("explore_group"), bool):
        st["explore_group"] = raw["explore_group"]
    d = raw.get("explore_download_dir")
    if isinstance(d, str) and os.path.isabs(d) and os.path.isdir(d):
        st["explore_download_dir"] = d
    saved = [t.strip() for t in data.get("saved_searches") if isinstance(t, str) and t.strip() and len(t) <= 200] \
        if isinstance(data.get("saved_searches"), list) else []
    lists = []
    for x in data.get("lists") if isinstance(data.get("lists"), list) else []:
        url = str(x.get("url") or "").strip() if isinstance(x, dict) else ""
        if url.startswith("https://") and explore._public_host(urlparse(url).hostname):
            lists.append({"name": str(x.get("name") or "").strip()[:80], "url": url, "enabled": x.get("enabled") is not False})
    return {"settings": st, "saved_searches": saved[:MAX_SAVED], "lists": lists[:20]}
