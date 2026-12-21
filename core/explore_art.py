"""Sources de dessins de l'Explorer (icônes, cliparts, collections de musées) : registre central des adresses et
lecteurs, licences. Adresses vérifiées le 2026-12-19 (voir docs/superpowers/specs/2026-12-19-sources-dessins-design.md)."""
from __future__ import annotations

import html
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from core import explore
from core.explore import ExploreError, Result
from core.explore_sources.art import API_KEYS, ART_SOURCES, available
from core.explore_titles import clean_title
from core.i18n import tr
from core.version import current_version

LICENSE_TYPES = ("cc0", "public_domain", "attribution", "restricted", "unknown")


def license_type(text: str) -> str:
    """Famille d'une licence affichée : cc0 | public_domain | attribution | restricted | unknown. NC et ND restent
    « attribution » (choix de l'utilisateur : tout garder, licence affichée) ; seul « tous droits réservés » est restreint."""
    t = (text or "").lower()
    if re.search(r"\bcc0\b|cc-zero|creative commons zero", t):
        return "cc0"
    if re.search(r"public domain|domaine public|\bpd\b|pdm|unlicense", t):
        return "public_domain"
    if re.search(r"all rights reserved|tous droits réservés|copyrighted|non-free|fair use", t):
        return "restricted"
    if re.search(r"\bcc[ -]by|creative commons|\bmit\b|apache|\bbsd\b|\bisc\b|\bofl\b|\bgpl|\blgpl|mpl|pixabay", t):
        return "attribution"
    return "unknown"


MET_MAX_OBJECTS = 24              # v1.1 ignore isPublicDomain/classification : une fiche lue par objet, bornée
# Catégories retenues (dessin au trait probable) ; le reste (photos, verre, sculpture…) n'est pas vectorisable.
MET_KINDS = ("print", "drawing", "ornament", "pattern", "textile", "embroider", "sampler", "book", "illustration",
             "engraving", "etching", "woodcut", "lace")
SI_KINDS = MET_KINDS + ("wallcovering", "sidewall", "edge", "border", "design")


def _strip_html(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def commons_url(query: str, limit: int) -> str:
    return ART_SOURCES["commons"]["search"] + "?" + urlencode({
        "action": "query", "generator": "search", "gsrsearch": f"{query} filemime:image/svg+xml", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|mime|size|extmetadata",
        "iiextmetadatafilter": "LicenseShortName|Artist", "iiurlwidth": 256, "format": "json", "formatversion": 2})


class Busy(Exception):
    """Réponse « réessayez plus tard » transmise en HTTP 200 (Commons : cirrussearch-too-busy-error)."""


def parse_commons(data: dict) -> list[Result]:
    if isinstance(data.get("error"), dict):
        raise Busy(str(data["error"].get("code") or "error"))
    out = []
    for p in sorted((data.get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 0)):
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        lic = _strip_html((meta.get("LicenseShortName") or {}).get("value", ""))
        url, page = str(info.get("url") or ""), str(info.get("descriptionurl") or "")
        if not url.startswith("https://") or not page.startswith("https://") or license_type(lic) == "restricted":
            continue
        title = re.sub(r"^File:|\.svg$", "", str(p.get("title") or ""), flags=re.IGNORECASE)
        w, h = info.get("width"), info.get("height")
        out.append(Result("commons", f"commons:{p.get('pageid')}", clean_title(title), page,
                          str(info.get("thumburl") or ""), url.split("?", 1)[0], lic or tr("Licence à vérifier"), "image",
                          info=f"SVG · {w}×{h} px" if w and h else "SVG", formats=("SVG",),
                          author=_strip_html((meta.get("Artist") or {}).get("value", ""))[:80]))
    return out


def openclipart_url(query: str) -> str:
    return ART_SOURCES["openclipart"]["search"] + "?" + urlencode({"mode": "search", "query": query})


_OC_CARD = re.compile(r'<div class="artwork"\s[^>]*?data-ocal-clip-id="(\d+)"\s[^>]*?data-ocal-clip-link="([\w-]*)"'
                      r'[^>]*>(.*?)(?=<div class="artwork"\s|\Z)', re.DOTALL)


def parse_openclipart(data: dict) -> list[Result]:
    """Flux JSON de la page de recherche (`{"success", "html"}`) : un fragment HTML par dessin. CC0 (domaine public)."""
    # shortcut: regex sur le fragment HTML du flux ; à revoir si Openclipart change ses cartes
    if not isinstance(data, dict) or not data.get("success"):
        return []
    src = ART_SOURCES["openclipart"]
    out = []
    for cid, slug, body in _OC_CARD.findall(str(data.get("html") or "")):
        alt = re.search(r'<img\b[^>]*\balt="([^"]*)"', body)
        title = clean_title(html.unescape(alt.group(1)) if alt and alt.group(1) else slug.replace("-", " ")) or cid
        out.append(Result("openclipart", f"openclipart:{cid}", title, src["page"].format(id=cid, slug=slug),
                          src["thumb"].format(id=cid), src["download"].format(id=cid), "CC0 1.0", "image",
                          info="SVG", formats=("SVG",)))
    return out


def met_search_url(query: str) -> str:
    # departmentId=9 (Drawings and Prints) : seul filtre respecté par v1.1 (vérifié le 2026-12-20) ; sinon photos modernes en tête
    return ART_SOURCES["met"]["search"] + "?" + urlencode({"q": query, "hasImages": "true", "departmentId": 9,
                                                          "limit": MET_MAX_OBJECTS, "offset": 0})


def parse_met_ids(data: dict) -> list[int]:
    return [int(i) for i in (data.get("objectIDs") or [])[:MET_MAX_OBJECTS] if str(i).isdigit()]


def parse_met_object(o: dict) -> Result | None:
    """Fiche Met gardée seulement si : domaine public, image, catégorie de dessin au trait probable."""
    kind = f"{o.get('classification') or ''} {o.get('objectName') or ''}".lower()
    img, small = str(o.get("primaryImage") or ""), str(o.get("primaryImageSmall") or "")
    page = str(o.get("objectURL") or "")
    if (o.get("isPublicDomain") is not True or not small.startswith("https://") or not page.startswith("https://")
            or not any(k in kind for k in MET_KINDS)):
        return None
    tags = tuple(str(t.get("term")) for t in (o.get("tags") or []) if isinstance(t, dict) and t.get("term"))
    return Result("met", f"met:{o.get('objectID')}", clean_title(str(o.get("title") or "")) or str(o.get("objectID")), page,
                  small, img if img.startswith("https://") else small, "Public domain (CC0)", "image",
                  tags=tags, info=" · ".join(x for x in (o.get("classification"), o.get("medium")) if x)[:120],
                  author=str(o.get("artistDisplayName") or "")[:80])


def smithsonian_url(query: str, key: str, rows: int = 30) -> str:
    return ART_SOURCES["smithsonian"]["search"] + "?" + urlencode({
        "q": f"{query} AND online_visual_material:true", "rows": rows, "api_key": key})


def parse_smithsonian(data: dict) -> list[Result]:
    """Open Access : seulement les images CC0 d'objets de type dessin, estampe, dentelle, papier peint, textile…"""
    out = []
    for r in ((data.get("response") or {}).get("rows") or []) if isinstance(data, dict) else []:
        c = r.get("content") or {}
        dn = c.get("descriptiveNonRepeating") or {}
        kinds = " ".join(str(x.get("content") or "") for x in (c.get("freetext") or {}).get("objectType") or []).lower()
        media = next((m for m in (dn.get("online_media") or {}).get("media") or []
                      if m.get("type") == "Images" and (m.get("usage") or {}).get("access") == "CC0"
                      and str(m.get("content") or "").startswith("https://")), None)
        page = str(dn.get("record_link") or "")
        if media is None or not page.startswith("https://") or not any(k in kinds for k in SI_KINDS):
            continue
        img = str(media["content"])
        out.append(Result("smithsonian", f"smithsonian:{r.get('id')}", clean_title(str(r.get("title") or "")) or str(r.get("id")),
                          page, img + "&max=400", img, "CC0", "image", info=kinds[:80]))
    return out


def pixabay_url(query: str, key: str, per_page: int = 60) -> str:
    return ART_SOURCES["pixabay"]["search"] + "?" + urlencode({
        "key": key, "q": query[:100], "image_type": "vector", "safesearch": "true", "per_page": max(3, min(per_page, 200))})


def parse_pixabay(data: dict) -> list[Result]:
    """Résultats Pixabay (Content License, attribution demandée) : aperçu raster ≤ 1280 px, retenu ensuite seulement
    si sa vignette ressemble à un dessin au trait (`vectorURL` exige un accès complet, jamais supposé)."""
    out = []
    for h in (data.get("hits") or []) if isinstance(data, dict) else []:
        page, big = str(h.get("pageURL") or ""), str(h.get("largeImageURL") or h.get("webformatURL") or "")
        if not page.startswith("https://") or not big.startswith("https://"):
            continue
        tags = tuple(t.strip() for t in str(h.get("tags") or "").split(",") if t.strip())
        title = clean_title(tags[0] if tags else "") or str(h.get("id"))
        title = title[:1].upper() + title[1:]                  # mots-clés en minuscules
        out.append(Result("pixabay", f"pixabay:{h.get('id')}", title, page, str(h.get("previewURL") or big), big,
                          "Pixabay Content License", "image", tags=tags, author=str(h.get("user") or "")[:80],
                          info=f"{h.get('imageWidth')}×{h.get('imageHeight')} px"))
    return out


# --- dessin au trait ? (filtre des images raster, sur la vignette) -------------------------------------------
LINE_ART_SIDE = 128
LINE_ART_MIN_BG = 0.35            # part minimale du fond (couleur dominante du bord)
LINE_ART_COLORS = 8               # couleurs principales…
LINE_ART_COVER = 0.90             # … qui doivent couvrir au moins cette part des pixels


def is_line_art(data: bytes) -> bool:
    """Vignette raster qui ressemble à un dessin au trait : fond uni dominant et peu de couleurs. Illisible : False."""
    import io

    import numpy as np
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.thumbnail((LINE_ART_SIDE, LINE_ART_SIDE))
            img = im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):   # format illisible : on ne garde pas
        return False
    a = np.asarray(img)
    rgb = (a[..., :3] // 32).astype(np.int32)                  # 8 niveaux par canal : tolère le bruit JPEG
    rgb[a[..., 3] < 128] = -1                                  # transparent = fond
    keys = rgb[..., 0] * 64 + rgb[..., 1] * 8 + rgb[..., 2]
    border = np.concatenate([keys[0], keys[-1], keys[:, 0], keys[:, -1]])
    vals, counts = np.unique(border, return_counts=True)
    bg = vals[counts.argmax()]
    if (keys == bg).mean() < LINE_ART_MIN_BG:
        return False
    _v, c = np.unique(keys, return_counts=True)
    return np.sort(c)[::-1][:LINE_ART_COLORS].sum() / keys.size >= LINE_ART_COVER


# --- recherche (fil de travail) : une nouvelle tentative, coupe-circuit léger --------------------------------
RETRY_DELAY_S = 1.0
TRIP_AFTER = 3                    # échecs de suite avant de mettre la source de côté…
TRIP_FOR_S = 600.0                # … pendant 10 minutes
MET_WORKERS = 4
_fails: dict[str, tuple[int, float]] = {}           # source -> (échecs de suite, mise de côté jusqu'à)
_fails_lock = threading.Lock()


def _ua() -> dict:
    """Wikimedia et les musées demandent un User-Agent identifiable (sans donnée personnelle)."""
    return {"User-Agent": f"BroderieCatalogue/{current_version()} (desktop app)"}


def _json(sess, url: str, src: str, cancel):
    data = explore._get(sess, url, src, max_bytes=explore.MAX_PAGE_BYTES, cancel=cancel, headers=_ua())
    try:
        return json.loads(data)
    except ValueError as exc:
        raise ExploreError(tr("{site} : réponse illisible.", site=ART_SOURCES[src]["name"])) from exc


def _met(query: str, sess, cancel, limit: int) -> list[Result]:
    ids = parse_met_ids(_json(sess, met_search_url(query), "met", cancel))

    def one(oid: int):
        if cancel is not None and cancel.is_set():
            return None
        try:                                            # une fiche manquante n'arrête pas les autres
            return parse_met_object(_json(explore._new_session(), ART_SOURCES["met"]["object"].format(id=oid), "met", cancel))
        except ExploreError:
            return None
    with ThreadPoolExecutor(MET_WORKERS) as ex:        # une session par fil (curl_cffi n'est pas partagé)
        return [r for r in ex.map(one, ids) if r][:limit]


def _once(src: str, query: str, sess, cancel, limit: int) -> list[Result]:
    if src == "commons":
        return parse_commons(_json(sess, commons_url(query, min(limit, 50)), src, cancel))[:limit]
    if src == "openclipart":
        return parse_openclipart(_json(sess, openclipart_url(query), src, cancel))[:limit]
    if src == "met":
        return _met(query, sess, cancel, limit)
    if src == "pixabay":
        return parse_pixabay(_json(sess, pixabay_url(query, API_KEYS.get(src, ""), limit), src, cancel))[:limit]
    if src == "smithsonian":
        return parse_smithsonian(_json(sess, smithsonian_url(query, API_KEYS.get(src, ""), min(limit, 100)), src, cancel))[:limit]
    return []


def search(src: str, query: str, sess, cancel, limit: int) -> list[Result]:
    """Recherche sur une source de dessins : une nouvelle tentative après 1 s sur « trop occupé » (Commons, HTTP 200)
    ou réponse 403/429/503 ; après 3 échecs de suite, la source est mise de côté 10 minutes."""
    name = ART_SOURCES[src]["name"]
    if not query.strip() or not available(src):
        return []
    now = explore._clock()
    with _fails_lock:
        until = _fails.get(src, (0, 0.0))[1]
    if until > now:
        raise ExploreError(tr("{site} : momentanément indisponible.", site=name))
    try:
        try:
            out = _once(src, query, sess, cancel, limit)
        except (Busy, explore.Blocked):
            explore._sleep(RETRY_DELAY_S)
            out = _once(src, query, sess, cancel, limit)
    except Busy as exc:
        _failed(src, now)
        raise ExploreError(tr("{site} : service surchargé, réessayez plus tard.", site=name)) from exc
    except ExploreError:
        _failed(src, now)
        raise
    with _fails_lock:
        _fails.pop(src, None)
    return out


def _failed(src: str, now: float) -> None:
    with _fails_lock:
        n = _fails.get(src, (0, 0.0))[0] + 1
        _fails[src] = (0, now + TRIP_FOR_S) if n >= TRIP_AFTER else (n, 0.0)
