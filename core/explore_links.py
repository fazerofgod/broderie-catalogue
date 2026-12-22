"""Vérification des liens Explorer (sans Qt) : HEAD puis GET plafonné, statut par lien."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urldefrag, urljoin, urlparse


from core import explore

OK, REDIRECT, LOGIN, SOFT404 = "ok", "redirect", "login", "soft404"
DEAD, BLOCKED, TIMEOUT, REFUSED = "dead", "blocked", "timeout", "refused"

MAX_BODY = 65_536
_LOGIN = re.compile(r"login|signin|sign-in|connexion|account|compte", re.I)
_SOFT404 = re.compile(r"\b404\b|page introuvable|not found|n'existe plus|page non trouvée", re.I)
_CAPTCHA = re.compile(r"captcha|challenge-platform", re.I)


def absolute(href: str, base_url: str) -> str:
    """URL https absolue sans fragment ; "" pour tout le reste (javascript:, mailto:, http:…)."""
    href = (href or "").strip()
    if not href:
        return ""
    url = urldefrag(urljoin(base_url, href))[0].strip()
    u = urlparse(url)
    return url if u.scheme == "https" and u.hostname else ""


def _bare(h: str) -> str:
    h = (h or "").lower()
    return h[4:] if h.startswith("www.") else h


def _same_host(url: str, host: str) -> bool:
    u = urlparse(url)
    h, want = _bare(u.hostname), _bare(host)
    return u.scheme == "https" and explore._public_host(h) and (h == want or h.endswith("." + want))


def _ua(sess) -> dict:
    return {} if explore.is_cffi(sess) else {"User-Agent": explore.USER_AGENT}      # curl_cffi : UA de son empreinte


def _body(sess, url, timeout, host) -> str:
    """Début de page (64 Ko max) ; "" si illisible ou si une redirection sort du site."""
    try:
        r = explore._open(lambda u, **kw: explore._pinned_get(sess, "get", u, headers=_ua(sess), stream=True, timeout=timeout, **kw),
                          url, lambda u: _same_host(u, host), "")
    except (*explore.NET_ERRORS, explore.ExploreError):
        return ""
    try:
        buf = b""
        for chunk in r.iter_content(8192):
            buf += chunk
            if len(buf) >= MAX_BODY:
                break
        return buf[:MAX_BODY].decode("utf-8", "replace")
    except explore.NET_ERRORS:
        return ""
    finally:
        r.close()


def classify(url: str, *, host: str, session=None, cancel=None, timeout: float = 8.0) -> str:
    if not _same_host(url, host):
        return REFUSED
    sess = session or explore._new_session()
    hdr = _ua(sess)
    throttle = getattr(explore, "_throttle", None)
    if throttle:
        throttle(url)                       # prend une URL, pas un hôte
    resp = body = None
    try:
        try:
            resp = explore._open(lambda u, **kw: explore._pinned_get(sess, "head", u, headers=hdr, timeout=timeout, **kw), url,
                                 lambda u: _same_host(u, host), "")
            if resp.status_code in (405, 501):
                resp.close()
                resp = None
        except (*explore.NET_TIMEOUT, *explore.NET_CONN):
            raise
        except explore.NET_ERRORS:
            resp = None
        if resp is None:                    # repli GET en flux, plafonné
            resp = explore._open(lambda u, **kw: explore._pinned_get(sess, "get", u, headers=hdr, stream=True, timeout=timeout, **kw), url,
                                 lambda u: _same_host(u, host), "")
            buf = b""
            for chunk in resp.iter_content(8192):
                buf += chunk
                if len(buf) >= MAX_BODY:
                    break
            body = buf[:MAX_BODY].decode("utf-8", "replace")
        final = resp.url or url
        if not _same_host(final, host):
            return REFUSED
        code, heads = resp.status_code, {k.lower(): v for k, v in (resp.headers or {}).items()}
        hist = bool(getattr(resp, "history", None)) or final != url
        if body is None and 200 <= code < 300 and "text/html" in heads.get("content-type", "").lower():
            body = _body(sess, final, timeout, host)      # soft-404 : il faut le corps
    except explore.ExploreError:
        return REFUSED                      # redirection hors du site ou trop longue
    except explore.NET_TIMEOUT:
        return TIMEOUT
    except explore.NET_CONN:
        return DEAD
    except explore.NET_ERRORS:
        return DEAD
    finally:
        if resp is not None:
            resp.close()
    # shortcut: cf-ray seul ne bloque qu'une réponse en erreur (présent aussi sur les 200), à revoir si faux négatifs
    if code in (403, 429) or "cf-mitigated" in heads or (code >= 400 and "cf-ray" in heads) \
            or (body and _CAPTCHA.search(body)):
        return BLOCKED
    if code >= 400:
        return DEAD
    if not 200 <= code < 300:
        return DEAD
    fp, op = urlparse(final).path or "/", urlparse(url).path or "/"
    if _LOGIN.search(fp):
        return LOGIN
    title = re.search(r"<title[^>]*>(.*?)</title>", body or "", re.I | re.S)
    if (body and _SOFT404.search(title.group(1) if title else body)) or (fp == "/" and op != "/"):
        return SOFT404
    return REDIRECT if hist and fp != op else OK


def verify(urls: list[str], *, host: str, session=None, cancel=None, workers: int = 4,
           limit: int = 8) -> dict[str, str]:
    todo = list(dict.fromkeys(urls))[:limit]

    def one(u):
        if cancel is not None and cancel.is_set():
            return u, None
        return u, classify(u, host=host, session=session, cancel=cancel)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        return {u: s for u, s in ex.map(one, todo) if s is not None}


def label(status: str) -> str:
    from core.i18n import tr
    return {
        OK: tr("Lien valide"), REDIRECT: tr("Redirigé"), LOGIN: tr("Connexion requise"),
        SOFT404: tr("Page introuvable"), DEAD: tr("Lien mort"),
        BLOCKED: tr("Non vérifiable (protection anti-robot)"), TIMEOUT: tr("Délai dépassé"),
        REFUSED: tr("Lien refusé"),
    }.get(status, status)
