"""Mode « Explorer » : recherche de motifs gratuits sur d'autres sites et téléchargement dans la bibliothèque (sans Qt).

Sources vérifiées le 2026-12-15 (aucune donnée personnelle). Lecture en 3 niveaux :
1. `curl_cffi` (empreinte TLS/HTTP2 d'un Safari, repli `requests` si absent), 5 s par page ;
2. si une PAGE HTML répond par un défi (`Blocked`), relecture par un vrai moteur Chromium (`browser_fetch`, branché
   par l'interface : ui/web_fetch.py, cookies conservés), sans limite stricte de durée ;
3. un défi interactif (Turnstile, captcha) est résolu PAR L'UTILISATEUR dans une fenêtre visible.
Aucune résolution automatique de captcha, aucun service tiers ; rythme poli (1 requête/s par site perso).
Sans `browser_fetch` (ou si l'utilisateur annule) : `Blocked`, et le site est proposé en lien navigateur.
Les recherches interrogent les sites en parallèle (`search(on_source=…)`, un événement par site).
"""
from __future__ import annotations

import contextlib
import hashlib
import html
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import unicodedata
import zipfile
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

import requests
import requests.adapters
from urllib3 import connection as _uconn2
from urllib3.connectionpool import HTTPConnectionPool as _HTTPPool, HTTPSConnectionPool as _HTTPSPool
from urllib3.exceptions import NameResolutionError as _NameResolutionError
from urllib3.util import connection as _uconn

try:                                    # empreinte TLS/HTTP2 de Safari ; repli sur `requests` si absent
    from curl_cffi import requests as _cffi
    from curl_cffi import CurlOpt as _CurlOpt
except ImportError:                     # pragma: no cover
    _cffi = None

from core import paths
from core.explore_sources.art import ART_SOURCES, available as _art_available
from core.explore_titles import clean_title, known_formats
from core.exporter import unique_name
from core.formats import extension_of, is_pattern_name, read_design
from core.i18n import tr
from core.logging_setup import get_logger
from core.nas import SITE as NAS_SITE
from core.nas.transport import NasUnavailable

log = get_logger("explore")

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/18.2 Safari/605.1.15")
BROWSER_HEADERS = {"User-Agent": USER_AGENT,
                   "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                   "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8", "Accept-Encoding": "gzip, deflate",
                   "Upgrade-Insecure-Requests": "1"}
TIMEOUT = 5                  # secondes (connexion + lecture) par page ; le navigateur de repli n'est pas borné
IMAGE_TIMEOUT = 15           # images : un CDN qui redimensionne à la demande (Next.js) dépasse souvent 5 s la 1re fois
DOWNLOAD_TIMEOUT = 30        # fichiers volumineux (zip, svg) : curl_cffi borne la durée totale de la requête
IMPERSONATE = "safari"
NET_ERRORS = (requests.RequestException,) + ((_cffi.exceptions.RequestException,) if _cffi else ())
NET_TIMEOUT = (requests.Timeout,) + ((_cffi.exceptions.Timeout,) if _cffi else ())
NET_CONN = (requests.ConnectionError,) + ((_cffi.exceptions.ConnectionError,) if _cffi else ())
PAGE_TTL_S = 24 * 3600
MAX_ZIP_BYTES = 60_000_000
MAX_SVG_BYTES = 10_000_000
MAX_PAGE_BYTES = 8_000_000
MAX_UNZIPPED_BYTES = 200_000_000
MAX_ZIP_MEMBERS = 500
SOURCES = ("bunnycup", "archive", "alice", "kara", "iconify", *ART_SOURCES, NAS_SITE)       # + dessins (core/explore_art.py) + collection NAS (core/explore_nas.py)
_HOSTS = {"bunnycup": ("bunnycup.com",), "archive": ("archive.org",), "alice": ("alicebroderie.com",),
          "kara": ("kreationsbykara.com",), "iconify": ("iconify.design",),
          **{k: v["hosts"] for k, v in ART_SOURCES.items()},
          NAS_SITE: ("nas.invalid",)}                        # jamais joignable par `_get` : le NAS passe par core.nas.transport
CRAWL_DELAY = {"kreationsbykara.com": 5.0}          # robots.txt : Crawl-delay: 5
CUSTOM_DELAY = 1.0                                  # politesse par défaut vers un site personnalisé ou lu via le navigateur
_last_request: dict[str, float] = {}
_throttle_lock = threading.Lock()
_clock: Callable[[], float] = time.monotonic        # injectables pour les tests
_sleep: Callable[[float], None] = time.sleep

BUNNY_PAGE = "https://www.bunnycup.com/free-embroidery-designs"
ALICE_PAGE = "https://www.alicebroderie.com/39-motifs-de-broderie-machine-free"
_EXT_ORDER = {"exp": 0, "pes": 1, "dst": 2, "jef": 3, "vp3": 4}


class ExploreError(Exception):
    """Erreur d'exploration (message utilisateur en français)."""


class Blocked(ExploreError):
    """Le site répond par un défi anti-robot (403/429/503, cf-mitigated, captcha) : on ne le contourne pas."""


_CHALLENGE_BODY = re.compile(r"captcha|challenge-platform", re.I)       # mêmes critères que explore_links.classify
_CHALLENGE_TITLE = re.compile(r"<title[^>]*>\s*(?:just a moment|un instant|attention required|vérification)", re.I)


def looks_challenge_page(page: str) -> bool:
    """Page de défi plutôt que contenu : titre « Just a moment… », ou marqueurs de défi sur une page courte (les sites
    protégés gardent `challenge-platform` dans leurs vraies pages : seul, ce marqueur ne suffit donc pas)."""
    page = page or ""
    return bool(_CHALLENGE_TITLE.search(page[:4000])) or (len(page) < 20_000 and bool(_CHALLENGE_BODY.search(page)))


# Lecture via un vrai navigateur (Chromium intégré), branchée par l'interface : `browser_fetch(url, cancel=None) -> html`
# (lève `Blocked` si l'utilisateur annule ou si le défi n'est pas levé). `None` : pas de repli.
browser_fetch: Callable[..., str] | None = None
_BROWSER_HOSTS: set[str] = set()                    # hôtes (sans « www. ») qui exigent le navigateur ; persisté par site


def _bare(host: str) -> str:
    h = (host or "").lower().rstrip(".")
    return h[4:] if h.startswith("www.") else h


def _host_in(host: str, hosts) -> bool:
    h = _bare(host)
    return any(h == x or h.endswith("." + x) for x in tuple(hosts))     # copie : d'autres threads ajoutent des hôtes


def needs_browser(url: str) -> bool:
    return _host_in(urlparse(url or "").hostname or "", _BROWSER_HOSTS)


def looks_blocked(status: int, headers) -> bool:
    h = {k.lower() for k in (headers or {})}
    return status in (403, 429, 503) or "cf-mitigated" in h or (status >= 400 and "cf-ray" in h)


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
    price: str = ""             # prix affiché par le site (« 4,50 € »), vide : inconnu
    formats: tuple = ()         # formats de fichier annoncés (« PES », « DST »…)
    dims: str = ""              # « LxH » en mm
    description: str = ""
    author: str = ""            # auteur du dessin (sources de dessins : licences avec attribution)


_CUSTOM: dict[str, tuple[str, str, str]] = {}       # id de site personnalisé -> (nom saisi, hôte, type) ; rempli par `register_sites`


_BUILTIN_NAMES = {"bunnycup": "Bunnycup", "archive": "Internet Archive", "alice": "Alice Broderie",
                  "kara": "Kreations by Kara", "iconify": "Iconify", **{k: v["name"] for k, v in ART_SOURCES.items()},
                  NAS_SITE: "Catalogue distant"}


def _builtin_names() -> dict[str, str]:
    return {**_BUILTIN_NAMES, NAS_SITE: tr("Catalogue distant")}        # nom propre ailleurs ; celui-ci est traduit


def source_names() -> dict[str, str]:
    return {**_builtin_names(), **{k: v[0] for k, v in _CUSTOM.items()}}


def _public_host(hostname) -> bool:
    """Refuse localhost, noms internes et IP non publiques (SSRF) ; les formes numériques ambiguës (« 127.1 ») aussi."""
    h = (hostname or "").lower().rstrip(".")
    if not h or h == "localhost" or h.endswith((".localhost", ".local", ".internal")):
        return False
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return not re.fullmatch(r"(0x[0-9a-f]+|\d+)", h.rsplit(".", 1)[-1])
    v4 = getattr(ip, "ipv4_mapped", None) or (ipaddress.IPv4Address(ip.packed[-4:]) if ip in ipaddress.ip_network("64:ff9b::/96") else None)
    if v4 is not None or ip in ipaddress.ip_network("fec0::/10"):  # NAT64/IPv4-mappée : juger l'IPv4 ; site-local obsolète
        return v4 is not None and v4.is_global and not v4.is_multicast
    return ip.is_global and not ip.is_multicast


def site_host(source: str) -> str:
    """Hôte connu d'une source (intégrée ou personnalisée enregistrée) ; "" si inconnue."""
    return _HOSTS[source][0] if source in _HOSTS else _CUSTOM[source][1] if source in _CUSTOM else ""


def site_type(source: str) -> str:
    """« free » | « paid » d'une source enregistrée ; "" si inconnue."""
    return "free" if source in _HOSTS else _CUSTOM[source][2] if source in _CUSTOM else ""


def save_sites(settings, sites) -> list[dict]:
    """Normalise, enregistre le réglage et met à jour le registre des sites personnalisés."""
    norm = normalize_sites(sites)
    settings.set(KEY_SITES, norm)
    with _learn_lock:                                   # méthodes apprises (voir `flag_browser_sites`) : enregistrées avec les sites
        staged = dict(_STAGED)
        _STAGED.clear()
    if staged:
        settings.set(KEY_METHODS, {**(settings.get(KEY_METHODS, {}) or {}), **staged})
    from core import explore_lists                      # import tardif : explore_lists importe ce module
    register_sites(explore_lists.effective_sites(settings))     # le registre inclut les sites des listes
    return norm


def register_sites(sites) -> None:
    """Mémorise nom et hôte des sites personnalisés (nécessaire pour les lire, les afficher et fiabiliser leurs images)."""
    global _CUSTOM
    custom = [s for s in normalize_sites(sites) if s["id"].startswith(_SITE_PREFIXES)]
    new = {s["id"]: (s["name"], (urlparse(s["url"]).hostname or "").lower(), s["type"]) for s in custom}
    _CUSTOM = new                                       # remplacement d'un bloc : pas de fenêtre « vide » pour les threads
    _BROWSER_HOSTS.update(_bare(urlparse(s["url"]).hostname or "") for s in custom if s.get("via_browser"))


# Apprentissage : les fils de recherche ne touchent JAMAIS aux réglages. Ils déposent ici ce qu'ils ont appris d'un site
# (`_learn`) ; le fil de l'interface le prend dans `flag_browser_sites` (appelé en fin de recherche), puis `save_sites`
# enregistre sites et méthodes ensemble.
_LEARNED: dict[str, dict] = {}                      # id de site -> {"rule", "replace", "render"}
_STAGED: dict[str, dict] = {}                       # id de méthode -> méthode, en attente de `save_sites`
_learn_lock = threading.Lock()


def _learn(site_id: str, *, rule: dict | None = None, replace: bool = False, render: bool = False) -> None:
    if not (rule or render):
        return
    with _learn_lock:
        cur = _LEARNED.setdefault(site_id, {})
        if rule:
            cur.update(rule=rule, replace=replace)
        if render:
            cur["render"] = True


def flag_browser_sites(sites) -> list[dict] | None:
    """Sites personnalisés à mettre à jour après une recherche, liste normalisée à enregistrer ou None si rien ne change :
    hôte qui a exigé le navigateur (`via_browser`), site lu après rendu JavaScript (`render`), règle devinée (`method_id`,
    la méthode est mise en attente pour `save_sites`). À appeler depuis le fil de l'interface."""
    from core import explore_extract                    # import tardif : explore_extract importe ce module
    cur, changed = normalize_sites(sites), False
    with _learn_lock:
        learned = dict(_LEARNED)
        _LEARNED.clear()
        for s in cur:
            if s["id"].startswith(CUSTOM_PREFIX) and not s.get("via_browser") \
                    and _host_in(urlparse(s["url"]).hostname or "", _BROWSER_HOSTS):
                s["via_browser"], changed = True, True
            info = learned.get(s["id"]) if s["id"].startswith(CUSTOM_PREFIX) else None
            if not info:
                continue
            if info.get("render") and not s.get("render"):
                s["render"], changed = True, True
            rule = info.get("rule")
            if valid_rule(rule) and (info.get("replace") or not s["method_id"]):
                mid = "m:" + explore_extract.fingerprint(rule)
                if s["method_id"] != mid:
                    _STAGED[mid] = {"fingerprint": mid[2:], "rule": rule,
                                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                    s["method_id"], changed = mid, True
    return cur if changed else None


KEY_METHODS = "explore_methods"     # réglage : méthodes d'extraction {id: {"fingerprint", "rule", "created_at"}}
KEY_SITES = "explore_sites"         # réglage : liste de {"id", "name", "url", "enabled"} (sites intégrés + personnalisés)
CUSTOM_PREFIX = "custom:"
LIST_PREFIX = "list:"               # site venu d'une liste de sources (lecture seule, voir core/explore_lists.py)
_SITE_PREFIXES = (CUSTOM_PREFIX, LIST_PREFIX)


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
            out.append({"id": sid, "name": _builtin_names()[sid], "url": "", "enabled": bool(s.get("enabled", True)),
                        "type": "free", "method_id": ""})
        elif sid.startswith(_SITE_PREFIXES) and name and url.startswith("https://") and "{q}" in url \
                and _public_host(urlparse(url).hostname):
            typ = "paid" if s.get("type") == "paid" else "free"
            out.append({"id": sid, "name": name, "url": url, "enabled": bool(s.get("enabled", True)),
                        "type": typ, "method_id": str(s.get("method_id") or ""),
                        **({"via_browser": True} if s.get("via_browser") is True else {}),
                        **({"render": True} if s.get("render") is True else {}),
                        **({"origin": str(s.get("origin") or "")[:80]} if sid.startswith(LIST_PREFIX) else {})})
        else:
            continue
        seen.add(sid)
    return out + [{"id": k, "name": v, "url": "", "enabled": True, "type": "free", "method_id": ""} for k, v in _builtin_names().items() if k not in seen]


def custom_id(name: str, url: str) -> str:
    return CUSTOM_PREFIX + hashlib.sha1(f"{name}\n{url}".encode("utf-8")).hexdigest()[:10]


def _root() -> Path:
    return paths.cache_dir() / "explore"


def art_dir() -> Path:
    """Originaux nettoyés des dessins vectorisés (« Revectoriser dans l'Atelier »), hors des dossiers sources."""
    return _root() / "art"


def _license_see_page() -> str:
    return tr("Licence : voir la page")


# --- réseau --------------------------------------------------------------------------------------------
def _pinned_conn(base):
    """Connexion urllib3 qui résout une seule fois, refuse si une IP n'est pas publique, puis se connecte à l'IP vérifiée
    (le nom reste l'hôte : SNI et certificat inchangés). Chaque redirection repasse ici."""
    class Pinned(base):
        def _new_conn(self):
            ips = _resolve(self._dns_host)
            if not ips:                         # DNS en panne : erreur réseau comme urllib3, pas un refus
                raise _NameResolutionError(self, f"résolution impossible : {self._dns_host}", OSError("résolution"))
            if not all(_public_host(a) for a in ips):
                raise ExploreError(tr("Adresse non autorisée."))
            err = None
            for ip in ips:                              # repli v4/v6 comme `create_connection`
                try:
                    return _uconn.create_connection((ip, self.port), self.timeout, source_address=self.source_address,
                                                    socket_options=self.socket_options)
                except OSError as exc:
                    err = exc
            raise err
    return Pinned


class _PinnedAdapter(requests.adapters.HTTPAdapter):
    def init_poolmanager(self, *a, **kw):
        super().init_poolmanager(*a, **kw)
        self.poolmanager.pool_classes_by_scheme = {
            "http": type("PinnedHTTPPool", (_HTTPPool,), {"ConnectionCls": _pinned_conn(_uconn2.HTTPConnection)}),
            "https": type("PinnedHTTPSPool", (_HTTPSPool,), {"ConnectionCls": _pinned_conn(_uconn2.HTTPSConnection)})}


def _new_session():
    """curl_cffi (empreinte Safari) si installé, sinon `requests`. Une session par fil : curl_cffi n'est pas partagé."""
    if _cffi is not None:
        try:
            return _cffi.Session(impersonate=IMPERSONATE, trust_env=False)
        except Exception as exc:                            # cible inconnue / libcurl absente : repli
            log.warning("curl_cffi indisponible : %r", exc)
    s = requests.Session()
    s.trust_env = False
    for scheme in ("http://", "https://"):
        s.mount(scheme, _PinnedAdapter())               # contrôle d'IP à la connexion (DNS rebinding)
    return s


@contextlib.contextmanager
def _pinned(sess, url: str):
    """curl_cffi : résout une fois, refuse toute IP non publique, puis impose ces IP à libcurl (CURLOPT_RESOLVE) pour cette
    seule requête ; libcurl ne résout donc jamais lui-même (DNS rebinding). Sans effet pour `requests` (voir `_PinnedAdapter`)."""
    if not is_cffi(sess):
        yield
        return
    u = urlparse(url)
    ips = _resolve(u.hostname or "")
    if not ips:                                   # DNS en panne : erreur réseau (« site injoignable »), pas un refus
        raise requests.ConnectionError(f"résolution impossible : {u.hostname}")
    if not all(_public_host(a) for a in ips):
        raise ExploreError(tr("Adresse non autorisée."))
    sess.curl_options[_CurlOpt.RESOLVE] = [f"{u.hostname}:{u.port or (443 if u.scheme == 'https' else 80)}:{','.join(ips)}"]
    try:
        yield
    finally:
        sess.curl_options.pop(_CurlOpt.RESOLVE, None)     # session partagée par le fil : rien ne reste pour la requête suivante


def is_cffi(sess) -> bool:
    return _cffi is not None and isinstance(sess, _cffi.Session)


def _headers(sess, extra: dict | None = None) -> dict:
    """curl_cffi pose ses propres en-têtes (User-Agent cohérent avec l'empreinte TLS) : seuls la langue et `extra`."""
    base = {"Accept-Language": BROWSER_HEADERS["Accept-Language"]} if is_cffi(sess) else BROWSER_HEADERS
    return {**base, **(extra or {})}


def _trusted(url: str, source: str, host: str = "") -> bool:
    """`host` explicite : hôte autorisé pour un site pas encore enregistré (test d'un nouveau site)."""
    u = urlparse(url or "")
    got = (u.hostname or "").lower()
    custom = _CUSTOM.get(source)
    hosts = (host.lower(),) if host else _HOSTS.get(source) or ((custom[1],) if custom and custom[1] else ())
    return u.scheme == "https" and _public_host(got) and any(got == h or got.endswith("." + h) for h in hosts)


def _throttle(url: str) -> None:
    host = (urlparse(url).hostname or "").lower()
    delay = next((d for h, d in CRAWL_DELAY.items() if host == h or host.endswith("." + h)), 0.0)
    if not delay and (_host_in(host, _BROWSER_HOSTS) or _host_in(host, [v[1] for v in _CUSTOM.values()])):
        delay = CUSTOM_DELAY
    if delay:
        with _throttle_lock:                                # réserve le créneau puis dort hors verrou (fils parallèles)
            now = _clock()
            slot = max(now, _last_request.get(host, -delay) + delay)
            _last_request[host] = slot
        if slot > now:
            _sleep(slot - now)


MAX_HOPS = 5
_REDIRECTS = (301, 302, 303, 307, 308)


def _pinned_get(sess, method: str, url: str, **kw):
    """Requête `sess.<method>` avec IP épinglée (anti DNS rebinding sur curl_cffi)."""
    with _pinned(sess, url):
        return getattr(sess, method)(url, **kw)


def _open(call, url: str, allowed, site: str):
    """Suit les redirections à la main (5 max) : chaque `Location` doit passer `allowed` avant d'être suivie.
    `call(url, allow_redirects=False)` renvoie la réponse ; la réponse finale est rendue ouverte."""
    for _ in range(MAX_HOPS + 1):
        r = call(url, allow_redirects=False)
        loc = (getattr(r, "headers", None) or {}).get("Location")
        if r.status_code not in _REDIRECTS or not loc:
            return r
        r.close()
        url = urljoin(url, loc)
        if not allowed(url):
            raise ExploreError(tr("{site} : redirection vers un hôte non reconnu, téléchargement refusé.", site=site))
    raise ExploreError(tr("{site} : trop de redirections.", site=site))


def _resolve(host: str) -> list[str]:
    """Adresses du nom (vide si la résolution échoue : la requête échouera d'elle-même) ; isolé pour les tests."""
    try:
        return [*dict.fromkeys(i[4][0].split("%")[0] for i in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM))]
    except OSError:
        return []


def _get(sess, url: str, source: str, *, max_bytes: int, cancel=None, progress=None, host: str = "",
         headers: dict | None = None, any_public: bool = False, throttle: bool = True, timeout: float | None = None) -> bytes:
    """GET en flux : https + hôte autorisé (URL initiale et chaque redirection), plafond de taille, annulation.
    `any_public` : tout hôte public en https (images servies par un CDN), jamais une adresse privée."""
    site = source_names().get(source, source)
    ok = (lambda u: urlparse(u or "").scheme == "https" and _public_host((urlparse(u).hostname or "").lower())) \
        if any_public else (lambda u: _trusted(u, source, host))
    ok0 = ok
    ok = lambda u: ok0(u) and all(_public_host(a) for a in _resolve(urlparse(u).hostname or ""))  # nom résolu vers une IP privée (SSRF)
    if not ok(url):
        raise ExploreError(tr("{site} : adresse non autorisée.", site=site))
    if throttle:
        _throttle(url)
    try:
        timeout = timeout or (TIMEOUT if max_bytes <= MAX_PAGE_BYTES else DOWNLOAD_TIMEOUT)
        def call(u, **kw):
            with _pinned(sess, u):
                return sess.get(u, headers=_headers(sess, headers), stream=True, timeout=timeout, **kw)
        with contextlib.closing(_open(call, url, ok, site)) as r:
            if looks_blocked(r.status_code, r.headers):
                raise Blocked(tr("{site} : site protégé par un anti-robot.", site=site))
            if r.status_code != 200:
                raise ExploreError(tr("{site} : réponse inattendue du serveur (HTTP {status}).", site=site, status=r.status_code))
            total = int(v) if (v := r.headers.get("Content-Length") or "").isdigit() else 0  # illisible = inconnu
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
    except NET_ERRORS as exc:
        raise ExploreError(tr("{site} : site injoignable ({error}).", site=site, error=type(exc).__name__)) from exc


def _browser_get(url: str, source: str, host: str = "", cancel=None) -> bytes:
    """Relit une page HTML par le navigateur intégré (mêmes garde-fous d'hôte que `_get`) et mémorise l'hôte."""
    site = source_names().get(source, source)
    if browser_fetch is None or not _trusted(url, source, host):
        raise Blocked(tr("{site} : site protégé par un anti-robot.", site=site))
    _BROWSER_HOSTS.add(_bare(urlparse(url).hostname or ""))
    _throttle(url)
    return browser_fetch(url, cancel=cancel).encode("utf-8")


def fragment_search(url_template: str) -> bool:
    """Le `{q}` est dans le fragment (`…#/?pgsearch={q}`) : routage côté navigateur, le serveur ne le voit jamais."""
    return "{q}" in url_template.partition("#")[2]


def _render_html(url: str, source: str, host: str = "", cancel=None) -> bytes:
    """Page lue APRÈS exécution du JavaScript par le navigateur intégré (même garde-fou d'hôte que `_browser_get`).
    N'ajoute pas l'hôte à `_BROWSER_HOSTS` : les autres pages du site restent lues en HTTP direct."""
    site = source_names().get(source, source)
    if browser_fetch is None or not _trusted(url, source, host):
        raise Blocked(tr("{site} : site protégé par un anti-robot.", site=site))
    _enter_browser()
    _throttle(url)
    return browser_fetch(url, cancel=cancel, render=True).encode("utf-8")


_tls = threading.local()        # par fil de recherche : `notify` (signale « en cours ») et `via_browser`


def _enter_browser() -> None:
    _tls.via_browser = True
    notify = getattr(_tls, "notify", None)
    if notify:
        notify()


def _get_html(sess, url: str, source: str, *, cancel=None, host: str = "", headers: dict | None = None) -> bytes:
    """Page HTML : `requests` d'abord ; sur `Blocked` (ou hôte déjà connu comme protégé), une lecture par le navigateur."""
    if browser_fetch is not None and needs_browser(url):
        _enter_browser()
        return _browser_get(url, source, host, cancel)
    try:
        return _get(sess, url, source, max_bytes=MAX_PAGE_BYTES, cancel=cancel, host=host, headers=headers)
    except Blocked:
        if browser_fetch is None:
            raise
        _enter_browser()
        return _browser_get(url, source, host, cancel)


def _get_json(sess, url: str, source: str, cancel=None):
    try:
        return json.loads(_get(sess, url, source, max_bytes=MAX_PAGE_BYTES, cancel=cancel))
    except ValueError as exc:
        raise ExploreError(tr("{site} : réponse illisible.", site=source_names().get(source, source))) from exc


def _get_page(sess, url: str, source: str, cancel=None) -> str:
    """Page HTML mise en cache 24 h sur disque."""
    f = _root() / "pages" / f"{source}.html"
    try:
        if f.is_file() and time.time() - f.stat().st_mtime < PAGE_TTL_S:
            return f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    text = _get_html(sess, url, source, cancel=cancel).decode("utf-8", errors="replace")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(f, [text.encode("utf-8")])        # lu en parallèle par d'autres recherches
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
        title = clean_title(html.unescape(re.sub(r"<[^>]+>", "", h3 or "")).strip() or _split_camel(stem))
        out.append(Result("bunnycup", f"bunnycup:{stem}", title, BUNNY_PAGE, html.unescape(img),
                          urljoin(BUNNY_PAGE, href), tr("Usage personnel (conditions Bunnycup)"),
                          images=(html.unescape(img).split("?", 1)[0],), info="ZIP", formats=known_formats("ZIP")))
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
        title = clean_title(title)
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
        out.append(Result("archive", f"archive:{ident}", clean_title(str(title or ident)), f"https://archive.org/details/{ident}",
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
        out.append(Result("kara", f"kara:{p.get('id')}", clean_title(html.unescape(str(p.get("name") or "")).strip()), p["permalink"],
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
        col = cols.get(prefix) or {}
        lic = (col.get("license") or {}).get("title") or _license_see_page()
        out.append(Result("iconify", f"iconify:{icon}", clean_title(name.replace("-", " ")),
                          f"https://icon-sets.iconify.design/{prefix}/{name}/", svg, svg, lic, "image",
                          tags=(prefix,), info="SVG · 256 px", formats=known_formats("SVG · 256 px"),
                          author=str((col.get("author") or {}).get("name") or "")))
    return out


def parse_generic(page: str, base_url: str, source: str, limit: int = 40) -> list[Result]:
    """Lecture générique d'une page de résultats d'un site personnalisé : chaque `<a href><img></a>` du même site devient
    un résultat (vignette + lien vers la page). Les sites dont les résultats sont produits par JavaScript n'en donnent pas."""
    # shortcut: regex, pas de vrai analyseur HTML ; à remplacer si des sites courants échouent
    host = (urlparse(base_url).hostname or "").lower()
    out, seen = [], set()
    for m in re.finditer(r'<a\s[^>]*?href="([^"#]+)"[^>]*>(.*?)</a>', page, re.S | re.I):
        href, inner = m.groups()
        im = re.search(r'<img\b[^>]*?\s(?:data-src|data-lazy-src|src)="([^"]+)"[^>]*>', inner, re.I)
        if not im:
            continue
        page_url = urljoin(base_url, html.unescape(href))
        thumb = urljoin(base_url, html.unescape(im.group(1)))
        if urlparse(page_url).scheme != "https" or (urlparse(page_url).hostname or "").lower() != host \
                or page_url == base_url or page_url in seen or re.search(r"logo|icon|sprite|avatar|\.svg|\.gif|placeholder|loading|spacer", thumb, re.I):
            continue
        seen.add(page_url)
        alt = re.search(r'\b(?:alt|title)="([^"]+)"', im.group(0), re.I)
        title = html.unescape(alt.group(1) if alt else re.sub(r"<[^>]+>", " ", inner)).strip()
        title = clean_title(" ".join(title.split()) or unquote(page_url.rstrip("/").rsplit("/", 1)[-1]))
        out.append(Result(source, f"{source}:{page_url}", title[:120], page_url, thumb, "", _license_see_page(),
                          images=(thumb,)))
        if len(out) >= limit:
            break
    return out


def _search_custom(site: dict, query: str, sess, cancel, limit: int, methods: dict | None = None) -> list[Result]:
    """Chaîne, au premier résultat : 1. méthode du site ; 2. API de plateforme (Shopify, WooCommerce, WordPress) ;
    3. JSON-LD puis JSON embarqué ; 4. cartes HTML devinées (≥ 3 résultats, mémorisées) ; 5. même chose sur la page rendue
    par le navigateur intégré (site `render`, adresse à fragment, ou page statique vide) ; 6. lecture générique des
    `<a><img>`. Sans résultat : liste vide (le lien navigateur est géré par `search`). Ce qui est appris (règle, `render`)
    est déposé par `_learn`, jamais écrit ici (fil de travail)."""
    try:
        from core import explore_extract as ex          # import tardif : module absent = étapes sautées
    except ImportError:
        ex = None
    sid, tmpl = site["id"], site["url"]
    url = tmpl.replace("{q}", quote(query.strip()))
    render = bool(site.get("render")) or fragment_search(tmpl)
    pages: dict[bool, str] = {}

    def page_of(rendered: bool) -> str:
        if rendered not in pages:
            raw = _render_html(url, sid, cancel=cancel) if rendered else _get_html(sess, url, sid, cancel=cancel)
            pages[rendered] = raw.decode("utf-8", errors="replace")
        return pages[rendered]

    def relevant(res: list[Result]) -> list[Result]:
        """Adresse à fragment : si aucun titre ne contient un mot de la requête, la page n'a pas tenu compte de la requête
        (décor du site, ou règle apprise sur une page statique) : rien."""
        if res and fragment_search(tmpl) and not any(w in _norm(r.title) for r in res for w in _words(query)):
            return []
        return res

    found: list[Result] = []
    if ex:
        kw = dict(query=query, session=sess, cancel=cancel, limit=limit)
        method = (methods or {}).get(site.get("method_id") or "")
        rule = method.get("rule") if isinstance(method, dict) else None
        if valid_rule(rule):
            try:                                        # règle d'API : pas besoin de la page
                found = relevant(ex.apply(rule, "" if rule["kind"] in ("shopify", "woo", "wp") else page_of(render), url, sid, **kw))
            except ExploreError:
                if rule["kind"] not in ("shopify", "woo", "wp"):
                    raise
        for rendered in ((render,) if render or browser_fetch is None else (False, True)):
            if found:
                break
            try:
                page = page_of(rendered)
            except ExploreError:
                if rendered == render:                  # lecture principale : l'erreur remonte ; repli rendu : on garde le constat statique
                    raise
                break
            got_rule, found = ex.first_match(ex.detect(page, url), page, url, sid, **kw)
            found = relevant(found)
            if found:
                _learn(sid, rule=got_rule if len(found) >= ex.MIN_AUTO else None, replace=bool(rule), render=rendered and not render)
    if found or fragment_search(tmpl):                  # fragment : la page statique/rendue sans résultat n'est que du décor
        return found[:limit]
    return parse_generic(page_of(render), url, sid, limit)


def _nas_off(src: str) -> bool:
    """Collection NAS non configurée ou jamais synchronisée : aucune requête, aucune erreur."""
    from core import explore_nas                        # import tardif : explore_nas importe ce module
    return src == NAS_SITE and not explore_nas.available()


def _search_source(src: str, query: str, sess, cancel, limit: int) -> list[Result]:
    if src in ART_SOURCES:
        from core import explore_art                    # import tardif : explore_art importe ce module
        return explore_art.search(src, query, sess, cancel, limit)
    if src == NAS_SITE:
        from core import explore_nas
        return [] if _nas_off(src) else explore_nas.search(query, limit, cancel)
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


@dataclass
class SourceEvent:
    """Arrivée d'un site, transmise à `on_source` depuis un fil de travail (jamais le fil de l'interface).
    `pending` : le site passe par le navigateur (sans limite de durée), `results` est vide. Sinon l'événement est
    final pour ce site : `results` (déjà dédoublonnés, au plus `limit`), `error` (message) ou `link_url` (page de
    recherche à ouvrir dans le navigateur : site sans résultat lisible, protégé ou navigateur annulé)."""
    site_id: str
    results: list = field(default_factory=list)
    error: str | None = None
    link_url: str | None = None
    via_browser: bool = False
    pending: bool = False


MAX_WORKERS = 6


def search(query: str, *, sources: tuple[str, ...] | None = None, session=None, cancel=None,
           limit: int = 60, sites: list[dict] | None = None, methods: dict | None = None,
           on_source: Callable[[SourceEvent], None] | None = None, with_links: bool = False):
    """Recherche en parallèle : un futur par site (6 fils au plus, une session par futur). `on_source(SourceEvent)`
    est appelé à chaque arrivée. Retour `(results, errors)`, ou `(results, errors, links)` si `with_links` (`links` :
    événements finaux portant un `link_url`). Les résultats s'ajoutent dans l'ordre d'arrivée des sites (sans
    entrelacement) ; `limit` s'applique PAR SITE. `sites` (réglage normalisé) remplace `sources` : sites intégrés
    actifs et sites personnalisés actifs (lecture générique) ; sans résultat lisible : un `link_url`, pas de Result.
    `cancel` : on cesse d'attendre (un site lu par le navigateur n'est pas attendu), les résultats déjà arrivés sont rendus."""
    tasks: list[tuple[str, Callable, str | None]] = []          # (id, fn(sess) -> résultats, URL du lien si site perso)
    customs = []
    if sites is not None:
        register_sites(sites)
        on = [s for s in normalize_sites(sites) if s["enabled"]]
        sources = tuple(s["id"] for s in on if s["id"] in SOURCES and _art_available(s["id"]) and not _nas_off(s["id"]))   # clé manquante / NAS non configuré : aucune requête
        customs = [s for s in on if s["id"].startswith(_SITE_PREFIXES)] if query.strip() else []
    for src in (sources if sites is not None else sources or SOURCES):
        if src in SOURCES:
            tasks.append((src, lambda sess, src=src: _search_source(src, query, sess, cancel, limit), None))
    for site in customs:
        tasks.append((site["id"], lambda sess, site=site: _search_custom(site, query, sess, cancel, limit, methods),
                      site["url"].replace("{q}", quote(query.strip()))))
    done: list[SourceEvent] = []
    seen: set = set()
    lock = threading.Lock()

    def emit(ev: SourceEvent, final: bool = True) -> None:
        with lock:
            if final:
                ev.results = [r for r in ev.results[:limit] if r.key not in seen and not seen.add(r.key)]
                done.append(ev)
        if on_source is not None:
            try:
                on_source(ev)
            except Exception:                               # un rappel défaillant ne casse pas la recherche
                log.exception("on_source")

    def run(sid: str, fn: Callable, link: str | None) -> None:
        if cancel is not None and cancel.is_set():
            return
        _tls.via_browser, _tls.notify = False, lambda: emit(SourceEvent(sid, via_browser=True, pending=True), False)
        ev = SourceEvent(sid)
        try:
            ev.results = fn(session or _new_session())
        except Blocked as exc:
            ev.error = None if link else str(exc)
            ev.link_url = link
        except ExploreError as exc:
            ev.error = str(exc)
        except Exception as exc:                            # une source en panne ne casse pas les autres
            log.warning("source %s : %r", sid, exc)
            name = source_names().get(sid, sid)
            ev.error = tr("{site} : source indisponible ({error}).", site=name, error=type(exc).__name__)
        if cancel is not None and cancel.is_set():
            return
        if link and not ev.results and not ev.error:        # page illisible (ex. résultats en JavaScript)
            ev.link_url = link
        ev.via_browser = bool(_tls.via_browser)
        emit(ev)

    pool = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="explore")
    pending = {pool.submit(run, *t) for t in tasks}
    try:
        while pending:
            if cancel is not None and cancel.is_set():
                break
            _, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    with lock:
        events = list(done)
    out = [r for ev in events for r in ev.results]
    errors = [ev.error for ev in events if ev.error]
    return (out, errors, [ev for ev in events if ev.link_url]) if with_links else (out, errors)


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
            if target.exists() and len(parts) > 1:      # homonyme : variantes rangées par dossier (4x4/rose.pes, 5x7/rose.pes)
                target = out_dir / (re.sub(r"[^\w.-]+", "_", parts[-2]) + "_" + base)
            n = 2
            while target.exists():
                target = out_dir / f"{Path(base).stem} ({n}){Path(base).suffix}"
                n += 1
            if target.resolve().parent != out_dir.resolve():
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
    if result.source == NAS_SITE:                       # hors `_get` / `_trusted` : transport du NAS, empreinte vérifiée
        from core import explore_nas
        try:
            return [explore_nas.fetch(result, cancel)]
        except (NasUnavailable, ValueError) as exc:
            raise ExploreError(tr("Catalogue distant : {error}", error=exc)) from exc
    if result.source not in SOURCES and not _custom_free(result):
        raise ExploreError(tr("Source inconnue."))
    if not result.download_url:
        raise ExploreError(tr("Ce motif ne se télécharge que depuis le site : ouvrez sa page."))
    base = Path(dest_dir) if dest_dir is not None else _root() / "files"
    out_dir = base / hashlib.sha1(result.key.encode("utf-8")).hexdigest()[:16]
    image = result.kind == "image"
    cached = sorted((p for p in out_dir.glob("*") if p.is_file() and (image or is_pattern_name(p.name))),
                    key=_sort_key) if out_dir.is_dir() else []
    if cached:
        return cached
    sess = session or _new_session()
    site = source_names()[result.source]
    url = _archive_url(result, sess, cancel) if result.source == "archive" else result.download_url
    data = _get(sess, url, result.source, max_bytes=MAX_SVG_BYTES if image else MAX_ZIP_BYTES,
                cancel=cancel, progress=progress)
    # extrait dans un dossier de travail puis renommé d'un coup : le cache n'est jamais partiel (arrêt brutal,
    # deux téléchargements simultanés du même motif)
    # shortcut: un arrêt brutal laisse un dossier `.part-*` orphelin dans `base` ; à purger si cela s'accumule
    work: Path | None = None
    try:
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".part-", dir=base))
        if image:
            from core.art_import import sniff           # import tardif : art_import importe ce module
            name = re.sub(r"[^\w.-]+", "_", result.title)[:60] or "image"
            f = work / f"{name}.{sniff(data) or 'bin'}"
            _write_atomic(f, [data])
            files = [f]
        elif zipfile.is_zipfile(io.BytesIO(data)):
            files = _extract_zip(data, work, site)
        else:
            leaf = os.path.basename(unquote(urlparse(url).path).replace("\\", "/"))  # %2F décodé : jamais de chemin
            files = []
            if is_pattern_name(leaf) and leaf not in ("", ".", ".."):
                _write_atomic(work / leaf, [data])
                files = [work / leaf]
        if files:
            try:
                os.rename(work, out_dir)
            except OSError:
                if not out_dir.is_dir():                # sinon : un téléchargement concurrent a fini le premier
                    raise
            files = [out_dir / p.name for p in files]
    except OSError as exc:
        raise ExploreError(tr("Écriture impossible : {error}", error=exc.strerror or exc)) from exc
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)     # sans effet après un renommage réussi
    if not files:
        raise ExploreError(tr("{site} : aucun fichier de broderie exploitable.", site=site))
    return sorted(files, key=_sort_key)


def big_image_url(result: Result) -> str:
    """Image du site en grand : Bunnycup réduit ses vignettes par `?width=…` (retiré), les autres : la vignette."""
    return result.thumb_url.split("?", 1)[0] if result.source == "bunnycup" else result.thumb_url


THUMB_CACHE_MAX = 200 * 1024 * 1024                 # cache disque des images : plafond (LRU par date de modification)
_thumb_puts = 0


def _thumb_dir() -> Path:
    return _root() / "thumbs"


def _thumb_file(url: str) -> Path:
    return _thumb_dir() / hashlib.sha1(url.encode("utf-8")).hexdigest()


def _thumb_evict() -> None:
    try:
        files = [(p, p.stat()) for p in _thumb_dir().iterdir() if p.suffix != ".part"]
        total = sum(st.st_size for _p, st in files)
        for p, st in sorted(files, key=lambda x: x[1].st_mtime):
            if total <= THUMB_CACHE_MAX * 0.8:
                break
            p.unlink(missing_ok=True)
            total -= st.st_size
    except OSError:
        pass


def _thumb_session():
    """Session du fil courant, gardée entre deux images : connexions persistantes vers le même hôte."""
    sess = getattr(_tls, "thumb_sess", None)
    if sess is None or getattr(_tls, "thumb_factory", None) is not _new_session:     # fabrique changée (tests) : on repart
        sess = _tls.thumb_sess = _new_session()
        _tls.thumb_factory = _new_session
    return sess


def thumbnail(url: str, source: str, *, session=None, cancel=None) -> bytes:
    """Image d'un résultat (vignette ou grande image) : https, hôte public (CDN compris), 5 Mo. Pas de politesse (images,
    pas des pages) ; cache disque par URL (200 Mo max) ; session réutilisée par fil."""
    global _thumb_puts
    if (url or "").startswith("nas:"):                  # vignette locale du NAS : jamais de réseau public
        from core import explore_nas
        return explore_nas.thumbnail(url[4:], cancel) or b""
    u = urlparse(url or "")
    if u.scheme == "https" and _public_host((u.hostname or "").lower()):
        f = _thumb_file(url)
        try:
            data = f.read_bytes()
            os.utime(f)                                 # LRU : le plus récemment servi survit
            return data
        except OSError:
            pass
    data = _get(session or _thumb_session(), url, source, max_bytes=5_000_000, cancel=cancel, any_public=True, throttle=False,
                timeout=IMAGE_TIMEOUT)
    try:
        f = _thumb_file(url)
        f.parent.mkdir(parents=True, exist_ok=True)
        _write_atomic(f, [data])
        _thumb_puts += 1
        if _thumb_puts % 32 == 0:
            _thumb_evict()
    except OSError:
        pass                                            # shortcut: cache disque facultatif
    return data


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
    """Fichier servi directement (sinon : ouvrir la page du site) : motif, ou dessin d'une source intégrée (vectorisé à
    l'ajout, voir core/art_import.py)."""
    if result.kind == "image":
        return bool(result.download_url) and result.source in SOURCES
    return bool(result.download_url) and result.kind == "design" and (result.source in SOURCES or _custom_free(result))


def _custom_free(result: Result) -> bool:
    """Site perso déclaré gratuit, fichier https sur son hôte, en .zip ou format de motif."""
    c = _CUSTOM.get(result.source)
    leaf = os.path.basename(unquote(urlparse(result.download_url).path).replace("\\", "/"))
    return bool(c and c[2] == "free" and result.download_url and _trusted(result.download_url, result.source)
                and (leaf.lower().endswith(".zip") or is_pattern_name(leaf)))


def result_to_dict(result: Result) -> dict:
    return asdict(result)


def result_from_dict(d) -> Result | None:
    """Résultat relu d'un réglage ; None si la donnée est inutilisable (https exigé pour la page)."""
    try:
        r = Result(**{k: (tuple(map(str, v)) if k in ("images", "tags", "formats") else str(v))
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


def add_to_folder(result: Result, folder: str, *, stem: str | None = None, session=None, cancel=None) -> list[str]:
    """Télécharge (mêmes garde-fous que `fetch`) puis copie les fichiers de motif dans `folder` sans écraser ;
    `stem` : radical imposé (`_external/`), l'extension du fichier téléchargé est gardée."""
    files = fetch(result, session=session, cancel=cancel)
    os.makedirs(folder, exist_ok=True)
    out: list[str] = []
    for f in files:
        name = stem + os.path.splitext(f.name)[1] if stem else f.name
        dest = os.path.join(folder, unique_name(folder, name, set()))
        shutil.copyfile(f, dest)
        out.append(dest)
    return out


# --- règles d'extraction des sites (export/import : core/explore_sites_io.py) ---------------------------
_SEL = re.compile(r"^[a-z0-9]+(\.[\w-]+)*$")
_RULE_KEYS = ("kind", "container", "link", "img", "title", "price")
RULE_KINDS = ("jsonld", "woo", "shopify", "wp", "embedded", "cards")


def valid_rule(rule) -> bool:
    """Règle déclarative sûre : `kind` connu, sélecteurs simples `tag.classe` uniquement (jamais de code)."""
    if not isinstance(rule, dict) or rule.get("kind") not in RULE_KINDS:
        return False
    if rule["kind"] == "cards" and not _SEL.fullmatch(str(rule.get("container", ""))):
        return False
    return all(isinstance(v, str) and (v == "" or _SEL.fullmatch(v)) for k, v in rule.items() if k != "kind")


CARD_FIELDS = ("price", "site", "formats", "dims", "desc")       # champs cochables des vignettes
