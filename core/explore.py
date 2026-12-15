"""Mode « Explorer » : recherche de motifs gratuits sur d'autres sites et téléchargement dans la bibliothèque (sans Qt).

Sources vérifiées le 2026-12-15 (User-Agent générique, aucune donnée personnelle). Volontairement exclus
(Cloudflare 403 / 429 / NXDOMAIN) : embroideres, royal-present, embroiderydesigns, creativefabrica, urbanthreads,
breizhmama. Ne pas tenter de contourner leur protection anti-robots.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import os
import re
import shutil
import tempfile
import time
import unicodedata
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

import requests

from core import paths
from core.exporter import unique_name
from core.formats import extension_of, is_pattern_name, read_design
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("explore")

USER_AGENT = "BroderieCatalogue-Explore/1.0"
TIMEOUT = 15
PAGE_TTL_S = 24 * 3600
MAX_ZIP_BYTES = 60_000_000
MAX_SVG_BYTES = 10_000_000
MAX_PAGE_BYTES = 8_000_000
MAX_UNZIPPED_BYTES = 200_000_000
MAX_ZIP_MEMBERS = 500
SOURCES = ("bunnycup", "archive", "alice", "kara", "iconify")
_HOSTS = {"bunnycup": ("bunnycup.com",), "archive": ("archive.org",), "alice": ("alicebroderie.com",),
          "kara": ("kreationsbykara.com",), "iconify": ("iconify.design",)}
CRAWL_DELAY = {"kreationsbykara.com": 5.0}          # robots.txt : Crawl-delay: 5
_last_request: dict[str, float] = {}
_clock: Callable[[], float] = time.monotonic        # injectables pour les tests
_sleep: Callable[[float], None] = time.sleep

BUNNY_PAGE = "https://www.bunnycup.com/free-embroidery-designs"
ALICE_PAGE = "https://www.alicebroderie.com/39-motifs-de-broderie-machine-free"
_EXT_ORDER = {"exp": 0, "pes": 1, "dst": 2, "jef": 3, "vp3": 4}


class ExploreError(Exception):
    """Erreur d'exploration (message utilisateur en français)."""


@dataclass(frozen=True)
class Result:
    source: str
    key: str
    title: str
    page_url: str
    thumb_url: str
    download_url: str = ""
    license: str = ""
    kind: str = "design"
    images: tuple = ()          # galerie (URL https des images du site), vide : la vignette seule
    tags: tuple = ()            # mots-clés fournis par le site
    info: str = ""              # dimensions / format / taille de fichier quand le site les donne


def source_names() -> dict[str, str]:
    return {"bunnycup": "Bunnycup", "archive": "Internet Archive", "alice": "Alice Broderie",
            "kara": "Kreations by Kara", "iconify": "Iconify"}


KEY_SITES = "explore_sites"         # réglage : liste de {"id", "name", "url", "enabled"} (sites intégrés + personnalisés)
CUSTOM_PREFIX = "custom:"


def normalize_sites(raw) -> list[dict]:
    """Liste de sites saine : intégrés toujours présents (activables/désactivables), personnalisés valides
    (nom + URL https contenant `{q}`) ; le reste est ignoré."""
    out, seen = [], set()
    for s in raw if isinstance(raw, list) else []:
        sid = str(s.get("id") or "") if isinstance(s, dict) else ""
        if not sid or sid in seen:
            continue
        name, url = str(s.get("name") or "").strip(), str(s.get("url") or "").strip()
        if sid in SOURCES:
            out.append({"id": sid, "name": source_names()[sid], "url": "", "enabled": bool(s.get("enabled", True))})
        elif sid.startswith(CUSTOM_PREFIX) and name and url.startswith("https://") and "{q}" in url:
            out.append({"id": sid, "name": name, "url": url, "enabled": bool(s.get("enabled", True))})
        else:
            continue
        seen.add(sid)
    return out + [{"id": k, "name": v, "url": "", "enabled": True} for k, v in source_names().items() if k not in seen]


def custom_id(name: str, url: str) -> str:
    return CUSTOM_PREFIX + hashlib.sha1(f"{name}\n{url}".encode("utf-8")).hexdigest()[:10]


def _root() -> Path:
    return paths.cache_dir() / "explore"


def _license_see_page() -> str:
    return tr("Licence : voir la page")


# --- réseau --------------------------------------------------------------------------------------------
def _new_session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    return s


def _trusted(url: str, source: str) -> bool:
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in _HOSTS[source])


def _throttle(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    delay = next((d for h, d in CRAWL_DELAY.items() if host == h or host.endswith("." + h)), 0.0)
    if delay:
        wait = _last_request.get(host, -delay) + delay - _clock()
        if wait > 0:
            _sleep(wait)
        _last_request[host] = _clock()


def _get(sess, url: str, source: str, *, max_bytes: int, cancel=None, progress=None) -> bytes:
    """GET en flux : https + hôte autorisé (URL initiale et finale), plafond de taille, annulation."""
    site = source_names()[source]
    if not _trusted(url, source):
        raise ExploreError(tr("{site} : adresse non autorisée.", site=site))
    _throttle(url)
    try:
        with sess.get(url, headers={"User-Agent": USER_AGENT}, stream=True, timeout=TIMEOUT) as r:
            if not _trusted(getattr(r, "url", url) or url, source):
                raise ExploreError(tr("{site} : redirection vers un hôte non reconnu, téléchargement refusé.", site=site))
            if r.status_code != 200:
                raise ExploreError(tr("{site} : réponse inattendue du serveur (HTTP {status}).", site=site, status=r.status_code))
            total = int(r.headers.get("Content-Length") or 0)
            if total > max_bytes:
                raise ExploreError(tr("{site} : fichier trop volumineux, refusé.", site=site))
            buf = bytearray()
            for chunk in r.iter_content(64 * 1024):
                if cancel is not None and cancel.is_set():
                    raise ExploreError(tr("Téléchargement annulé."))
                buf += chunk
                if len(buf) > max_bytes:
                    raise ExploreError(tr("{site} : fichier trop volumineux, refusé.", site=site))
                if progress:
                    progress(len(buf), total or len(buf))
            return bytes(buf)
    except requests.RequestException as exc:
        raise ExploreError(tr("{site} : site injoignable ({error}).", site=site, error=type(exc).__name__)) from exc


def _get_json(sess, url: str, source: str, cancel=None):
    try:
        return json.loads(_get(sess, url, source, max_bytes=MAX_PAGE_BYTES, cancel=cancel))
    except ValueError as exc:
        raise ExploreError(tr("{site} : réponse illisible.", site=source_names()[source])) from exc


def _get_page(sess, url: str, source: str, cancel=None) -> str:
    """Page HTML mise en cache 24 h sur disque."""
    f = _root() / "pages" / f"{source}.html"
    try:
        if f.is_file() and time.time() - f.stat().st_mtime < PAGE_TTL_S:
            return f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    text = _get(sess, url, source, max_bytes=MAX_PAGE_BYTES, cancel=cancel).decode("utf-8", errors="replace")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")
    except OSError:
        log.warning("cache de page non écrit : %s", f)
    return text


# --- recherche -----------------------------------------------------------------------------------------
def _norm(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _words(query: str) -> list[str]:
    return re.findall(r"\w+", _norm(query))


def _split_camel(s: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Za-z])", " ", s)


def _matches(words: list[str], *texts: str) -> bool:
    hay = _norm(" ".join(texts))
    return all(w in hay for w in words)


def parse_bunnycup(page: str) -> list[Result]:
    # shortcut: regex sur le HTML de Bunnycup, à revoir si le site change
    out, seen = [], set()
    rx = re.compile(r'<a\s+href="(/designs/free/([^"/]+)\.zip)"[^>]*>\s*<img[^>]*?src="([^"]+)"[^>]*>'
                    r'(?:\s*<h3[^>]*>(.*?)</h3>)?', re.S | re.I)
    for m in rx.finditer(page):
        href, stem, img, h3 = m.groups()
        if stem in seen:
            continue
        seen.add(stem)
        title = html.unescape(re.sub(r"<[^>]+>", "", h3 or "")).strip() or _split_camel(stem)
        out.append(Result("bunnycup", f"bunnycup:{stem}", title, BUNNY_PAGE, html.unescape(img),
                          urljoin(BUNNY_PAGE, href), tr("Usage personnel (conditions Bunnycup)"),
                          images=(html.unescape(img).split("?", 1)[0],), info="ZIP"))
    return out


def parse_alice(page: str) -> list[Result]:
    # shortcut: regex sur le HTML d'Alice Broderie, à revoir si le site change
    out, seen = [], set()
    for art in page.split("<article")[1:]:
        u = re.search(r'href="(https://www\.alicebroderie\.com/(\d+)-[^"]+\.html)"', art)
        if not u or u.group(2) in seen:
            continue
        seen.add(u.group(2))
        img = re.search(r'<img\b[^>]*?\ssrc="([^"]+)"', art)
        t = re.search(r'<img\b[^>]*?\stitle="([^"]*)"', art)
        title = html.unescape(t.group(1)).strip() if t else _split_camel(unquote(u.group(1).rsplit("/", 1)[-1][:-5]))
        title = re.sub(r"^motif de broderie machine\s+", "", title, flags=re.I)
        out.append(Result("alice", f"alice:{u.group(2)}", title[:1].upper() + title[1:], u.group(1),
                          html.unescape(img.group(1)) if img else "", "", tr("Gratuit avec compte (voir la page)"),
                          images=(html.unescape(img.group(1)),) if img else ()))
    return out


def _cc_label(url: str) -> str:
    m = re.search(r"creativecommons\.org/(licenses|publicdomain)/([^/]+)(?:/([\d.]+))?", url or "")
    if not m:
        return _license_see_page()
    if m.group(1) == "publicdomain":
        return "CC0 1.0" if m.group(2) == "zero" else "Domaine public"
    return f"CC {m.group(2).upper()} {m.group(3) or ''}".strip()


def _size_text(n: int) -> str:
    return "" if n <= 0 else f"{n / 1_000_000:.1f} Mo" if n >= 100_000 else f"{max(1, round(n / 1000))} Ko"


def parse_archive(data: dict) -> list[Result]:
    out = []
    for d in (data.get("response") or {}).get("docs") or []:
        ident = str(d.get("identifier") or "")
        if not ident:
            continue
        title = d.get("title")
        title = title[0] if isinstance(title, list) and title else title
        lic = d.get("licenseurl")
        lic = lic[0] if isinstance(lic, list) and lic else lic
        subj = d.get("subject")
        subj = [subj] if isinstance(subj, str) else subj if isinstance(subj, list) else []
        size = int(d["item_size"]) if str(d.get("item_size") or "").isdigit() else 0
        out.append(Result("archive", f"archive:{ident}", str(title or ident), f"https://archive.org/details/{ident}",
                          f"https://archive.org/services/img/{ident}",
                          f"https://archive.org/metadata/{ident}/files", _cc_label(str(lic or "")),
                          tags=tuple(str(x) for x in subj), info=_size_text(size)))
    return out


def parse_kara(data: list) -> list[Result]:
    out = []
    for p in data if isinstance(data, list) else []:
        if str((p.get("prices") or {}).get("price")) != "0" or not p.get("permalink"):
            continue
        imgs = p.get("images") or []
        tags = tuple(html.unescape(str(t.get("name") or "")) for t in (p.get("tags") or []) + (p.get("categories") or [])
                     if isinstance(t, dict) and t.get("name"))
        out.append(Result("kara", f"kara:{p.get('id')}", html.unescape(str(p.get("name") or "")).strip(), p["permalink"],
                          (imgs[0].get("thumbnail") or "") if imgs else "", "", tr("Gratuit avec compte (voir la page)"),
                          images=tuple(i["src"] for i in imgs if i.get("src")), tags=tags))
    return out


def parse_iconify(data: dict) -> list[Result]:
    cols = data.get("collections") or {}
    out = []
    for icon in data.get("icons") or []:
        prefix, _, name = str(icon).partition(":")
        if not name:
            continue
        svg = f"https://api.iconify.design/{prefix}/{name}.svg?height=256"
        lic = ((cols.get(prefix) or {}).get("license") or {}).get("title") or _license_see_page()
        out.append(Result("iconify", f"iconify:{icon}", name.replace("-", " "),
                          f"https://icon-sets.iconify.design/{prefix}/{name}/", svg, svg, lic, "image",
                          tags=(prefix,), info="SVG · 256 px"))
    return out


def _search_source(src: str, query: str, sess, cancel, limit: int) -> list[Result]:
    words = _words(query)
    if src == "bunnycup":
        return [r for r in parse_bunnycup(_get_page(sess, BUNNY_PAGE, src, cancel))
                if _matches(words, r.title, _split_camel(r.key.split(":", 1)[1]))]
    if src == "alice":
        return [r for r in parse_alice(_get_page(sess, ALICE_PAGE, src, cancel)) if _matches(words, r.title)]
    if src == "archive":
        q = "collection:thingiverse AND embroidery" + (f" AND ({' AND '.join(words)})" if words else "")
        qs = urlencode({"q": q, "fl[]": ["identifier", "title", "licenseurl", "subject", "item_size"], "rows": limit, "output": "json"}, doseq=True)
        return parse_archive(_get_json(sess, f"https://archive.org/advancedsearch.php?{qs}", src, cancel))
    if src == "kara":
        qs = urlencode({"search": " ".join(words), "per_page": 50} if words else {"per_page": 50})
        return parse_kara(_get_json(sess, f"https://kreationsbykara.com/wp-json/wc/store/v1/products?{qs}", src, cancel))
    if src == "iconify":
        if not words:
            return []
        qs = urlencode({"query": " ".join(words), "limit": limit})
        return parse_iconify(_get_json(sess, f"https://api.iconify.design/search?{qs}", src, cancel))
    return []


def search(query: str, *, sources: tuple[str, ...] | None = None, session=None, cancel=None,
           limit: int = 60, sites: list[dict] | None = None) -> tuple[list[Result], list[str]]:
    """Résultats entrelacés entre sources (max `limit`) + messages d'erreur par source.
    `sites` (réglage normalisé) remplace `sources` : sites intégrés actifs, et un lien de recherche par site
    personnalisé actif (leurs pages ne sont pas analysées : on les ouvre dans le navigateur)."""
    sess = session or _new_session()
    lists, errors, links = [], [], []
    if sites is not None:
        on = [s for s in normalize_sites(sites) if s["enabled"]]
        sources = tuple(s["id"] for s in on if s["id"] in SOURCES)
        if query.strip():
            links = [[Result(s["id"], f"{s['id']}:{query}", tr("Chercher « {q} » sur {site}", q=query, site=s["name"]),
                              s["url"].replace("{q}", quote(query.strip())), "", "", _license_see_page(), "link")]
                      for s in on if s["id"].startswith(CUSTOM_PREFIX)]
    for src in (sources if sites is not None else sources or SOURCES):
        if src not in SOURCES:
            continue
        if cancel is not None and cancel.is_set():
            break
        try:
            lists.append(_search_source(src, query, sess, cancel, limit))
        except ExploreError as exc:
            errors.append(str(exc))
        except Exception as exc:                            # une source en panne ne casse pas les autres
            log.warning("source %s : %r", src, exc)
            errors.append(tr("{site} : source indisponible ({error}).", site=source_names()[src], error=type(exc).__name__))
    lists += links
    out, seen = [], set()
    for i in range(max((len(x) for x in lists), default=0)):
        for lst in lists:
            if i < len(lst) and lst[i].key not in seen and len(out) < limit:
                seen.add(lst[i].key)
                out.append(lst[i])
    return out, errors


# --- téléchargement ------------------------------------------------------------------------------------
def _sort_key(p: Path):
    return (_EXT_ORDER.get(extension_of(p.name), 99), p.name.lower())


def _write_atomic(dest: Path, data_iter) -> None:
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            for chunk in data_iter:
                f.write(chunk)
        os.replace(tmp, dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _extract_zip(data: bytes, out_dir: Path, site: str) -> list[Path]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ExploreError(tr("{site} : archive corrompue.", site=site)) from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_MEMBERS or sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
            raise ExploreError(tr("{site} : archive trop volumineuse, refusée.", site=site))
        left, written = MAX_UNZIPPED_BYTES, []
        for info in infos:
            name = info.filename.replace("\\", "/")
            parts = name.split("/")
            if (info.is_dir() or ".." in parts or name.startswith("/") or ":" in parts[0]
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                continue
            base = parts[-1]
            if not is_pattern_name(base):
                continue
            target = out_dir / base
            if target.exists() or target.resolve().parent != out_dir.resolve():
                continue
            with zf.open(info) as src:
                def chunks():
                    nonlocal left
                    while chunk := src.read(64 * 1024):
                        left -= len(chunk)
                        if left < 0:
                            raise ExploreError(tr("{site} : archive trop volumineuse, refusée.", site=site))
                        yield chunk
                _write_atomic(target, chunks())
            written.append(target)
    return written


def _archive_url(result: Result, sess, cancel) -> str:
    ident = result.key.split(":", 1)[1]
    files = _get_json(sess, result.download_url, "archive", cancel).get("result") or []
    for f in files:
        n = str(f.get("name") or "")
        if n.lower().endswith(".zip") or is_pattern_name(n):
            return f"https://archive.org/download/{quote(ident)}/{quote(n)}"
    raise ExploreError(tr("{site} : aucun fichier de broderie dans cet élément.", site=source_names()["archive"]))


def fetch(result: Result, dest_dir: Path | None = None, *, session=None, cancel=None, progress=None) -> list[Path]:
    """Télécharge et extrait les fichiers de motif ; mis en cache (2e appel sans réseau)."""
    if result.source not in SOURCES:
        raise ExploreError(tr("Source inconnue."))
    if not result.download_url:
        raise ExploreError(tr("Ce motif ne se télécharge que depuis le site : ouvrez sa page."))
    base = Path(dest_dir) if dest_dir is not None else _root() / "files"
    out_dir = base / hashlib.sha1(result.key.encode("utf-8")).hexdigest()[:16]
    cached = sorted((p for p in out_dir.glob("*") if p.is_file() and (is_pattern_name(p.name) or p.suffix == ".svg")),
                    key=_sort_key) if out_dir.is_dir() else []
    if cached:
        return cached
    sess = session or _new_session()
    site = source_names()[result.source]
    url = _archive_url(result, sess, cancel) if result.source == "archive" else result.download_url
    image = result.kind == "image"
    data = _get(sess, url, result.source, max_bytes=MAX_SVG_BYTES if image else MAX_ZIP_BYTES,
                cancel=cancel, progress=progress)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        if image:
            name = re.sub(r"[^\w.-]+", "_", result.title)[:60] or "image"
            f = out_dir / f"{name}.svg"
            _write_atomic(f, [data])
            files = [f]
        elif zipfile.is_zipfile(io.BytesIO(data)):
            files = _extract_zip(data, out_dir, site)
        else:
            leaf = unquote(urlparse(url).path.rsplit("/", 1)[-1])
            files = []
            if is_pattern_name(leaf) and ".." not in leaf:
                _write_atomic(out_dir / leaf, [data])
                files = [out_dir / leaf]
    except OSError as exc:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise ExploreError(tr("Écriture impossible : {error}", error=exc.strerror or exc)) from exc
    except ExploreError:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    if not files:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise ExploreError(tr("{site} : aucun fichier de broderie exploitable.", site=site))
    return sorted(files, key=_sort_key)


def big_image_url(result: Result) -> str:
    """Image du site en grand : Bunnycup réduit ses vignettes par `?width=…` (retiré), les autres : la vignette."""
    return result.thumb_url.split("?", 1)[0] if result.source == "bunnycup" else result.thumb_url


def thumbnail(url: str, source: str, *, session=None, cancel=None) -> bytes:
    """Image d'un résultat (vignette ou grande image) : mêmes garde-fous que `fetch` (https, hôte du site, 5 Mo)."""
    return _get(session or _new_session(), url, source, max_bytes=5_000_000, cancel=cancel)


def details(paths_: list[Path]) -> dict:
    """Caractéristiques du premier motif lisible + formats présents + tailles (suffixe « _5x7 »)."""
    paths_ = [Path(p) for p in paths_]
    out: dict = {"formats": sorted({extension_of(p.name).upper() for p in paths_ if extension_of(p.name)}), "sizes": []}
    suffixed = {p.stem.lower(): m for p in paths_ if (m := re.search(r"_(\d+x\d+)$", p.stem, re.I))}
    bases = {s[:m.start()] for s, m in suffixed.items()}
    sizes = sorted({m.group(1).lower() for m in suffixed.values()})
    if bases & {p.stem.lower() for p in paths_} and sizes:       # « X.exp » + « X_5x7.exp » : la taille d'origine compte
        sizes.insert(0, tr("Taille d'origine"))
    if len(sizes) >= 2:
        out["sizes"] = sizes
    for p in paths_:
        d = read_design(p)
        if d.ok:
            out.update(stitch_count=d.stitch_count, jump_count=d.jump_count, trim_count=d.trim_count,
                       color_changes=d.color_changes, color_count=d.color_count, width_mm=d.width_mm,
                       height_mm=d.height_mm, colors=list(d.colors))
            break
    return out


# --- ajout à la collection / favoris distants -----------------------------------------------------------
def can_download(result: Result) -> bool:
    """Fichier de motif servi directement (sinon : ouvrir la page du site). Les images (Iconify) ne sont pas des motifs."""
    return bool(result.download_url) and result.kind == "design" and result.source in SOURCES


def result_to_dict(result: Result) -> dict:
    return asdict(result)


def result_from_dict(d) -> Result | None:
    """Résultat relu d'un réglage ; None si la donnée est inutilisable (https exigé pour la page)."""
    try:
        r = Result(**{k: (tuple(map(str, v)) if k in ("images", "tags") else str(v))
                      for k, v in d.items() if k in Result.__dataclass_fields__})
    except (AttributeError, TypeError, ValueError):
        return None
    return r if r.key and r.page_url.startswith("https://") else None


def auto_tags(result: Result, query: str = "") -> list[str]:
    """Tags posés à l'ajout : mots-clés du site, nom du site, mots de la recherche (sans doublon, 12 max)."""
    out: list[str] = []
    for t in (*result.tags, source_names().get(result.source, ""), *_words(query)):
        t = " ".join(str(t).split())
        if 2 <= len(t) <= 40 and _norm(t) not in {_norm(x) for x in out}:
            out.append(t)
    return out[:12]


def add_to_folder(result: Result, folder: str, *, session=None, cancel=None) -> list[str]:
    """Télécharge (mêmes garde-fous que `fetch`) puis copie les fichiers de motif dans `folder` sans écraser."""
    files = fetch(result, session=session, cancel=cancel)
    os.makedirs(folder, exist_ok=True)
    out: list[str] = []
    for f in files:
        dest = os.path.join(folder, unique_name(folder, f.name, set()))
        shutil.copyfile(f, dest)
        out.append(dest)
    return out
