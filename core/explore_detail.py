"""Fiche détaillée d'un motif (page produit) : extraction, cache disque, fusion dans `Result`. Sans Qt."""
from __future__ import annotations

import hashlib
import html
import json
import re
import time
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from core import explore, explore_titles
from core.explore_extract import norm_dims, norm_formats, norm_price, parse_og
from core.explore_links import _same_host, absolute
from core.i18n import tr
from core.nas import SITE

ERROR_TTL_S = 300
MAX_DESC = 1200
MAX_IMAGES = 6
MAX_SPECS, MAX_RELATED, MAX_COLORS = 12, 8, 12
_COLOR_KEY = re.compile(r"colou?rs?|couleurs?", re.I)
_RELATED_MARK = re.compile(r'(?:class|id)=["\'][^"\']*(?:related|similar|upsell|cross-?sell|recommend|also-like|suggest)'
                           r'[^"\']*["\']', re.I)
_SPEC_ROW = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>\s*<td[^>]*>(.*?)</td>|<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", re.S | re.I)
_FILE_EXT = (".pes", ".dst", ".exp", ".jef", ".vp3", ".xxx", ".hus", ".zip")
_clock = time.time                                  # injectable (tests)


def normalize_url(url: str) -> str:
    u = urlparse((url or "").strip())
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
         if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
    path = u.path.rstrip("/") if u.path != "/" else u.path
    return urlunparse((u.scheme.lower(), u.netloc.lower(), path, u.params, urlencode(q), ""))


def cache_path(url: str) -> Path:
    return explore._root() / "details" / (hashlib.sha1(normalize_url(url).encode("utf-8")).hexdigest() + ".json")


def _load(url: str) -> dict | None:
    try:
        d = json.loads(cache_path(url).read_text("utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("fetched_at"), (int, float)) else None
    except (OSError, ValueError):
        return None


def cached(url: str, ttl_h: float = 24) -> tuple[dict | None, bool]:
    """(données, périmées). Absent ou illisible : (None, True)."""
    d = _load(url)
    if d is None:
        return None, True
    ttl = ttl_h * 3600 if d.get("ok") else ERROR_TTL_S
    # `retry_after` : anciennes données OK dont le rafraîchissement a échoué, pas de nouvel essai avant ce délai
    return d, _clock() - d["fetched_at"] > ttl and _clock() >= d.get("retry_after", 0)


def _store(url: str, data: dict) -> None:
    p = cache_path(url)
    p.parent.mkdir(parents=True, exist_ok=True)
    explore._write_atomic(p, [json.dumps(data, ensure_ascii=False).encode("utf-8")])


def _store_quiet(url: str, data: dict) -> None:
    try:
        _store(url, data)
    except OSError:
        pass                                        # shortcut: cache illisible/non inscriptible ignoré, la fiche reste servie


def _text(v) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(v or "")))).strip()


def _imgs(v) -> list[str]:
    if isinstance(v, (list, tuple)):
        return [u for x in v for u in _imgs(x)]
    return [str(v.get("url") or "")] if isinstance(v, dict) else [str(v)] if v else []


def _product(page: str) -> dict:
    """Premier Product JSON-LD de la page ({} sinon)."""
    found: list[dict] = []

    def walk(n):
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            t = n.get("@type")
            if "Product" in (t if isinstance(t, list) else [t]):
                found.append(n)
            walk(n.get("@graph"))

    for m in re.finditer(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            walk(json.loads(m.group(1)))
        except ValueError:
            continue
    return found[0] if found else {}


def _name(v) -> str:
    return _text(v.get("name") if isinstance(v, dict) else v[0] if isinstance(v, list) and v else v)


def _split_colors(v) -> list[str]:
    raw = v if isinstance(v, list) else [v]
    out = [c.strip() for x in raw for c in re.split(r"[,;/|]", _name(x)) if c.strip() and len(c.strip()) <= 30]
    return list(dict.fromkeys(out))[:MAX_COLORS]


def _specs_colors(p: dict, body: str) -> tuple[list[list[str]], list[str]]:
    """Caractéristiques « clé : valeur » (JSON-LD additionalProperty, puis tableaux / listes de définitions) et couleurs."""
    colors = _split_colors(p.get("color")) if p.get("color") else []
    specs: list[list[str]] = []
    pairs = [(a.get("name"), a.get("value")) for a in p.get("additionalProperty") or [] if isinstance(a, dict)]
    pairs += [(m.group(1) or m.group(3), m.group(2) or m.group(4)) for m in _SPEC_ROW.finditer(body)]
    for k, v in pairs:
        k, v = _text(k).rstrip(" :"), _text(v)
        if not k or not v or len(k) > 40 or len(v) > 120:
            continue
        if _COLOR_KEY.fullmatch(k):
            colors += [c for c in _split_colors(v) if c not in colors]
        elif [k, v] not in specs and k.lower() not in {x[0].lower() for x in specs}:
            specs.append([k, v])
    return specs[:MAX_SPECS], colors[:MAX_COLORS]


def _related(body: str, page_url: str, host: str) -> list[dict]:
    """Produits liés : liens avec image d'un bloc « related / similar / upsell… », même hôte que la page, page elle-même exclue."""
    m = _RELATED_MARK.search(body)
    out: list[dict] = []
    if not m:
        return out
    me = normalize_url(page_url)
    for a in re.finditer(r"<a\b[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", body[m.start():m.start() + 40000], re.S | re.I):
        u = absolute(html.unescape(a.group(1)), page_url)
        img = re.search(r"<img\b[^>]*>", a.group(2), re.I)
        if not u or not img or not _same_host(u, host) or normalize_url(u) == me or any(o["url"] == u for o in out):
            continue
        at = {k.lower(): v for k, v in re.findall(r'([\w-]+)\s*=\s*["\']([^"\']*)', img.group(0))}
        src = absolute(html.unescape(at.get("data-src") or at.get("data-lazy-src") or at.get("src") or ""), page_url)
        if src and src.startswith("https://"):
            out.append({"url": u, "image": src, "title": _text(at.get("alt") or at.get("title") or "")[:80]})
        if len(out) >= MAX_RELATED:
            break
    return out


def _parse(page: str, page_url: str, host: str) -> dict:
    p, og = _product(page), parse_og(page)
    off = p.get("offers")
    off = off[0] if isinstance(off, list) and off else off if isinstance(off, dict) else {}
    raw = off.get("price", off.get("lowPrice", ""))
    price = norm_price(raw, off.get("priceCurrency") or "") if raw != "" else \
        norm_price(og.get("product:price:amount", ""), og.get("product:price:currency", ""))
    props = " ".join(f"{a.get('name', '')} {a.get('value', '')}" for a in p.get("additionalProperty") or [] if isinstance(a, dict))
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    visible = _text(body)
    meta = re.search(r'<meta[^>]+name=["\']description["\'][^>]*content="([^"]*)"', page, re.I)
    desc = _text(p.get("description") or og.get("og:description") or (meta.group(1) if meta else ""))
    cat = p.get("category")
    files: list[str] = []
    for h in re.findall(r'href\s*=\s*["\']([^"\']+)["\']', page, re.I):
        u = absolute(html.unescape(h), page_url)
        if u and _same_host(u, host) and urlparse(u).path.lower().endswith(_FILE_EXT) and u not in files:
            files.append(u)
    ld_img = _imgs(p.get("image")) + _imgs(og.get("og:image")) + _imgs(og.get("twitter:image"))
    if not ld_img:                                   # dernier recours : première image « produit » de la page
        m = re.search(r'<img\b[^>]*(?:class|id)=["\'][^"\']*product[^"\']*["\'][^>]*>', body, re.I)
        a = {k.lower(): v for k, v in re.findall(r'([\w-]+)\s*=\s*["\']([^"\']*)', m.group(0))} if m else {}
        ld_img = [html.unescape(a.get("data-src") or a.get("data-lazy-src") or a.get("src") or "")]
    images = list(dict.fromkeys(absolute(u, page_url) for u in ld_img if u))
    specs, colors = _specs_colors(p, body)
    return {"colors": colors, "specs": specs, "related": _related(body, page_url, host),
            "title": _text(p.get("name") or og.get("og:title")), "price": price,
            "formats": list(norm_formats(props) or norm_formats(visible)),
            "dims": norm_dims(props) or norm_dims(visible), "description": desc[:MAX_DESC],
            "author": _name(p.get("brand") or p.get("author")),
            "category": _name(cat) if cat else "", "images": [u for u in images if u][:MAX_IMAGES], "files": files}


def fetch_detail(result, *, site_type: str = "free", host: str = "", session=None, cancel=None,
                 force: bool = False, ttl_h: float = 24) -> dict:
    url = result.page_url
    if result.source == SITE:                       # collection NAS : tout est dans l'index, pas de page à lire ni de cache
        return {"url": "", "fetched_at": _clock(), "ok": True, "error": ""}
    old, stale = cached(url, ttl_h)
    if old is not None and not stale and not force:
        return old
    now = _clock()
    try:
        page_host = host or explore.site_host(result.source)       # jamais déduit de l'URL de la page (SSRF)
        raw = explore._get_html(session or explore._new_session(), url, result.source, cancel=cancel, host=page_host)
        data = {"url": url, "fetched_at": now, "ok": True, "error": "",
                **_parse(raw.decode("utf-8", "replace"), url, page_host)}
    except Exception as exc:                        # réseau, garde-fous, annulation : jamais d'exception pour l'UI
        if cancel is not None and cancel.is_set():
            return {}
        err = str(exc) or type(exc).__name__
        if old is not None and old.get("ok"):
            data = {**old, "error": err, "retry_after": now + ERROR_TTL_S}   # données anciennes > rien, sans retenter à chaque clic
            _store_quiet(url, data)
            return data
        data = {"url": url, "fetched_at": now, "ok": False, "error": err}
    if cancel is not None and cancel.is_set():
        return {}
    _store_quiet(url, data)
    return data


def merge(result, detail: dict, *, site_type: str = "free"):
    """Complète les champs vides de `result` depuis la fiche ; ne remplace jamais une valeur existante."""
    if not detail or not detail.get("ok", True):
        return result
    kw = {k: detail[k] for k in ("price", "dims", "description") if not getattr(result, k) and detail.get(k)}
    if not result.formats and detail.get("formats"):
        kw["formats"] = tuple(detail["formats"])
    if not result.title and detail.get("title"):
        kw["title"] = explore_titles.clean_title(detail["title"])
    if not result.thumb_url and detail.get("images"):
        kw["thumb_url"] = detail["images"][0]
    extra = [u for u in detail.get("images") or () if u not in result.images]
    if extra:
        kw["images"] = tuple(result.images) + tuple(extra)
    if site_type == "free" and not result.download_url and detail.get("files"):
        kw["download_url"] = detail["files"][0]
    return replace(result, **kw) if kw else result


def age_text(fetched_at: float, now: float | None = None) -> str:
    s = max(0, (_clock() if now is None else now) - fetched_at)
    if s < 60:
        return tr("à l'instant")
    if s < 3600:
        return tr("il y a {n} min", n=int(s // 60))
    if s < 86400:
        return tr("il y a {n} h", n=int(s // 3600))
    return tr("il y a {n} j", n=int(s // 86400))


def first_result_report(result, *, host: str, session=None, cancel=None) -> dict:
    """Test d'ajout de site : champs que la fiche du premier résultat permet d'obtenir (jamais d'exception).
    {"ok", "error", "url", "title", "image", "price", "formats", "dims", "description", "tags"}."""
    d = fetch_detail(result, host=host, session=session, cancel=cancel)
    m = merge(result, d)
    tags = tuple(dict.fromkeys([*result.tags, *([d["category"]] if d.get("category") else [])]))
    return {"ok": bool(d.get("ok")), "error": d.get("error", ""), "url": result.page_url,
            "title": explore_titles.clean_title(d.get("title") or result.title) if d.get("ok") else result.title,
            "image": m.thumb_url or (m.images[0] if m.images else ""), "price": m.price, "formats": list(m.formats),
            "dims": m.dims, "description": m.description, "tags": list(tags)}
