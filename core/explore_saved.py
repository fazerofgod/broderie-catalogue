"""Résultats des recherches sauvegardées (bookmark), gardés sur disque pour être réaffichés sans réseau. Sans Qt."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from core import explore
from core.textutil import fold_text


KEY_DAYS = "explore_history_days"        # fenêtre glissante de l'historique (jours, depuis la dernière utilisation)
DEFAULT_DAYS = 7


def _path(query: str) -> Path:
    return explore._root() / "saved" / (hashlib.sha1(fold_text(query.strip()).encode("utf-8")).hexdigest() + ".json")


def _read(p: Path) -> dict | None:
    """Entrée brute normalisée ; les fichiers de l'ancienne version (sans saved/used_at) comptent comme sauvegardés, date = mtime."""
    try:
        d = json.loads(p.read_text("utf-8"))
        if not isinstance(d, dict) or not isinstance(d["results"], list):
            return None
        d.setdefault("saved", True)
        d["saved"] = bool(d["saved"])
        d["used_at"] = float(d.get("used_at") or p.stat().st_mtime)
        d["query"] = str(d.get("query") or "")
        return d
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write(query: str, results: list, saved: bool, used_at: float) -> None:
    p = _path(query)
    data = {"query": query.strip(), "saved": saved, "used_at": used_at, "saved_at": used_at, "results": results}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        explore._write_atomic(p, [json.dumps(data, ensure_ascii=False).encode("utf-8")])
    except OSError:
        pass                                    # le cache est facultatif


def record(query: str, results, saved: bool | None = None) -> None:
    """Crée ou met à jour l'entrée de `query` (casse et accents ignorés) ; `saved` None garde l'état (nouvelle : False) ; used_at = maintenant."""
    old = _read(_path(query))
    keep = old["saved"] if old else False
    _write(query, [explore.result_to_dict(r) for r in results], keep if saved is None else saved, time.time())


def save(query: str, results) -> None:
    """Entrée sauvegardée (bookmark) avec ces résultats."""
    record(query, results, saved=True)


def touch(query: str) -> None:
    """used_at = maintenant (sans toucher aux résultats) ; sans effet si l'entrée n'existe pas."""
    d = _read(_path(query))
    if d:
        _write(d["query"], d["results"], d["saved"], time.time())


def set_saved(query: str, saved: bool) -> None:
    """Bascule sauvegardée / historique ; used_at = maintenant. Sans effet si l'entrée n'existe pas."""
    d = _read(_path(query))
    if d:
        _write(d["query"], d["results"], saved, time.time())


def _entries() -> list[dict]:
    root = explore._root() / "saved"
    out = []
    for p in root.glob("*.json") if root.is_dir() else ():
        d = _read(p)
        if d:
            d["_path"] = p
            out.append(d)
    return out


def history() -> list[str]:
    """Textes des recherches non sauvegardées, la plus récemment utilisée d'abord."""
    return [d["query"] for d in sorted((d for d in _entries() if not d["saved"]), key=lambda d: d["used_at"], reverse=True)]


def purge(older_than_days: float, now: float | None = None) -> list[str]:
    """Supprime les entrées non sauvegardées dont used_at dépasse la fenêtre ; rend leurs requêtes."""
    limit = (time.time() if now is None else now) - older_than_days * 86400
    gone = []
    for d in _entries():
        if not d["saved"] and d["used_at"] < limit:
            try:
                d["_path"].unlink()
                gone.append(d["query"])
            except OSError:
                pass
    return gone


def load(query: str) -> tuple[list, float] | None:
    """(résultats, date d'utilisation) ; None si absent ou illisible."""
    d = _read(_path(query))
    if d is None:
        return None
    try:
        return [r for r in (explore.result_from_dict(x) for x in d["results"]) if r is not None], d["used_at"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def delete_search_and_cache(query: str) -> None:
    try:
        _path(query).unlink()
    except OSError:
        pass


remove = delete_search_and_cache            # ancien nom
