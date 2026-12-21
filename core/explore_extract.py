"""Explorer : extraction déclarative (API de plateforme, JSON-LD, JSON embarqué, cartes HTML), normalisation et empreinte
des méthodes (sans Qt).

Une règle est une donnée, jamais du code : {"kind": "jsonld"} | {"kind": "woo"} | {"kind": "shopify"} | {"kind": "wp"} |
{"kind": "embedded"} | {"kind": "cards", "container", "link", "img", "title", "price"} (sélecteurs `tag.classe.classe`).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import quote_plus, urljoin, urlparse


from core import explore, explore_titles
from core.explore import ExploreError, Result
from core.i18n import tr

KNOWN_FORMATS = ("pes", "dst", "exp", "jef", "vp3", "xxx", "hus", "vip", "sew", "pec", "art")
_SEL = re.compile(r"^[a-z0-9]+(\.[\w-]+)*$")
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_AUTOCLOSE = {"li", "p", "tr", "td", "th", "dt", "dd", "option"}      # `<li>a<li>b` : le second ferme le premier
_LISTS = {"ul", "ol", "table", "select", "dl"}
_MAX_DEPTH = 200
_PRICE_RE = re.compile(r"[$€£]\s*\d[\d.,]*|\d[\d.,]*\s*(?:[$€£]|eur\b|usd\b|gbp\b)", re.I)
_SYMBOLS = {"EUR": "€", "USD": "$", "GBP": "£"}


# --- arbre HTML léger ----------------------------------------------------------------------------------
class Node:
    __slots__ = ("tag", "attrs", "kids", "parent", "depth")

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.kids: list = []                       # Node | str, dans l'ordre du document
        self.depth = parent.depth + 1 if parent else 0

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()

    def text(self) -> str:
        out = [k if isinstance(k, str) else k.text() for k in self.kids]
        return " ".join("".join(out).split())


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = self.cur = Node("#root", {}, None)

    def _add(self, tag, attrs):
        if tag in _AUTOCLOSE:                      # remonte jusqu'au même tag (sans franchir une liste/table)
            n = self.cur
            while n.parent and n.tag != tag and n.tag not in _LISTS:
                n = n.parent
            if n.tag == tag and n.parent:
                self.cur = n.parent
        n = Node(tag, {k: v or "" for k, v in attrs}, self.cur)
        self.cur.kids.append(n)
        return n

    def handle_starttag(self, tag, attrs):
        n = self._add(tag, attrs)
        if tag not in _VOID and n.depth < _MAX_DEPTH:
            self.cur = n

    def handle_startendtag(self, tag, attrs):
        self._add(tag, attrs)

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:                     # balise fermante sans ouvrante : ignorée
            self.cur = n.parent

    def handle_data(self, data):
        if self.cur.tag not in ("script", "style"):
            self.cur.kids.append(data)


def parse_tree(page: str) -> Node:
    t = _Tree()
    t.feed(page or "")
    t.close()
    return t.root


def _elements(node: Node):
    for k in node.kids:
        if not isinstance(k, str):
            yield k
            yield from _elements(k)


def select_all(node: Node, sel: str) -> list[Node]:
    """Descendants de `node` correspondant à `tag.classe.classe` ; sélecteur invalide : rien."""
    if not _SEL.fullmatch(sel or ""):
        return []
    tag, *cls = sel.split(".")
    return [n for n in _elements(node) if n.tag == tag and set(cls) <= set(n.classes)]


def select(node: Node, sel: str) -> Node | None:
    r = select_all(node, sel)
    return r[0] if r else None


# --- normaliseurs --------------------------------------------------------------------------------------
def norm_price(text, currency: str = "") -> str:
    """« 4,99 € », « $5.00 » ; « 0 » si gratuit ; « » si aucun prix."""
    t = str(text or "").strip()
    if re.search(r"\b(?:gratuit|free)\b", t, re.I):
        return "0"
    m = re.search(r"\d+(?:[.,\s]\d+)*", t)
    if not m:
        return ""
    s = re.sub(r"\s", "", m.group(0))
    k = max(s.rfind("."), s.rfind(","))
    if k >= 0 and len(s) - k - 1 in (1, 2):         # dernier séparateur = décimal ; sinon milliers
        s = re.sub(r"[.,]", "", s[:k]) + "." + s[k + 1:]
    else:
        s = re.sub(r"[.,]", "", s)
    try:
        v = float(s)
    except ValueError:
        return ""
    if v == 0:
        return "0"
    sym = next((c for c in "€$£" if c in t), "") or _SYMBOLS.get(str(currency).upper(), "") or \
        (currency if currency in ("€", "$", "£") else "")
    if not sym:
        code = re.search(r"\b(eur|usd|gbp)\b", t, re.I)
        sym = _SYMBOLS.get(code.group(1).upper(), "") if code else ""
    if not sym and currency and currency not in ("€", "$", "£"):
        return f"{v:.2f} {currency}"
    if sym == "€":
        return f"{v:.2f}".replace(".", ",") + " €"
    return f"{sym}{v:.2f}"


_UNIT = r"(mm|cm|in(?:ch(?:es)?)?|[\"”″])"
_DIMS_RE = re.compile(rf"(\d+(?:[.,]\d+)?)\s*{_UNIT}?\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*{_UNIT}?", re.I)


def norm_dims(text) -> str:
    """« WxH » en mm (cm, mm, pouces) ; « » sans unité ou sans dimensions."""
    # shortcut: une dimension sans unité est ignorée (ambiguë), à revoir si des sites courants n'en mettent pas
    m = _DIMS_RE.search(str(text or ""))
    if not m:
        return ""
    unit = (m.group(4) or m.group(2) or "").lower()
    f = 25.4 if unit.startswith("in") or unit in ('"', "”", "″") else 10 if unit == "cm" else 1 if unit == "mm" else 0
    if not f:
        return ""
    w, h = (float(x.replace(",", ".")) * f for x in (m.group(1), m.group(3)))
    return f"{int(w + .5)}x{int(h + .5)}"


def dims_mm(result) -> tuple[float, float] | None:
    """Largeur, hauteur en mm du champ `dims` (« WxH » de `norm_dims`) ; None si inconnu."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", result.dims or "")
    return (float(m.group(1)), float(m.group(2))) if m else None


def norm_formats(text_or_iter) -> tuple:
    src = text_or_iter if isinstance(text_or_iter, str) else " ".join(map(str, text_or_iter or ()))
    out: list[str] = []
    for w in re.findall(r"[a-z0-9]+", src.lower()):
        if w in KNOWN_FORMATS and w not in out:
            out.append(w)
    return tuple(out)


# --- résultats -----------------------------------------------------------------------------------------
def _https(url: str, base: str = "") -> str:
    if not str(url or "").strip():                  # vide : pas « la page de base » (urljoin(base, "") == base)
        return ""
    u = urljoin(base, html.unescape(str(url or "")).strip())
    return u if urlparse(u).scheme == "https" and urlparse(u).hostname else ""


def _plain(s) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(s or ""))).split())


THUMB_W = 400                                       # largeur visée pour une vignette de grille


def medium(url: str, width: int = THUMB_W) -> str:
    """Variante moyenne d'une image Shopify (`&width=400`, `_400x`) ; toute autre URL est rendue telle quelle."""
    u = urlparse(url or "")
    if not ((u.hostname or "").endswith("cdn.shopify.com") or "/cdn/shop/" in u.path):
        return url
    sized = re.search(r"_(\d+)x(\d*)(?=\.\w+$)", u.path)
    if sized:
        return url if int(sized.group(1)) <= width else u._replace(path=u.path[:sized.start()] + f"_{width}x" + u.path[sized.end():]).geturl()
    return url if "width=" in u.query else u._replace(query=(u.query + "&" if u.query else "") + f"width={width}").geturl()


def _result(source, title, page_url, thumb, **kw) -> Result | None:
    if not title or not page_url:
        return None
    thumb = medium(thumb)
    return Result(source, f"{source}:{hashlib.sha1(page_url.encode()).hexdigest()[:12]}", explore_titles.clean_title(title)[:120], page_url, thumb,
                  kind="design", **kw)


def parse_woo(data, source: str, *, free_only: bool, host: str = "") -> list[Result]:
    """`host` (sinon l'hôte connu de la source) : les liens d'un autre site sont ignorés."""
    host = host or explore.site_host(source)
    out = []
    for p in data if isinstance(data, list) else []:
        pr = p.get("prices") or {}
        free = str(pr.get("price")) == "0"
        link = _https(p.get("permalink"))
        if not link or (host and _host(link) != host.lower()) or (free_only and not free):
            continue
        imgs = p.get("images") or []
        tags = tuple(html.unescape(str(t.get("name") or "")) for t in (p.get("tags") or []) + (p.get("categories") or [])
                     if isinstance(t, dict) and t.get("name"))
        try:
            amount = int(pr.get("price")) / 10 ** int(pr.get("currency_minor_unit", 2))
            price = norm_price(f"{amount:.2f}", pr.get("currency_symbol") or pr.get("currency_code") or "")
        except (TypeError, ValueError):
            price = ""
        r = _result(source, html.unescape(str(p.get("name") or "")).strip(), link,
                    (imgs[0].get("thumbnail") or "") if imgs else "", price=price,
                    description=_plain(p.get("short_description"))[:300],
                    license=tr("Gratuit avec compte (voir la page)") if free_only else "",
                    images=tuple(i["src"] for i in imgs if i.get("src")), tags=tags)
        if r:
            out.append(r)
    return out


def _img_url(v) -> str:
    if isinstance(v, list):
        return _img_url(v[0]) if v else ""
    return str(v.get("url") or v.get("contentUrl") or "") if isinstance(v, dict) else str(v or "")


def parse_jsonld(page: str, base_url: str, source: str) -> list[Result]:
    out, seen = [], set()

    def walk(n):
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            t = n.get("@type")
            t = t if isinstance(t, list) else [t]
            if "@graph" in n:
                walk(n["@graph"])
            if "ItemList" in t:
                walk(n.get("itemListElement"))
            elif "Product" in t or "ListItem" in t:
                item = n["item"] if isinstance(n.get("item"), dict) else n
                off = item.get("offers")
                off = off[0] if isinstance(off, list) and off else off if isinstance(off, dict) else {}
                url = _https(item.get("url") or off.get("url") or n.get("url"), base_url)
                if url in seen or (url and _host(url) != _host(base_url)):      # comme `_apply_cards` : même site
                    return
                price = off.get("price", off.get("lowPrice", ""))
                r = _result(source, _plain(item.get("name") or n.get("name")), url,
                            _https(_img_url(item.get("image") or n.get("image")), base_url),
                            price=norm_price(price, off.get("priceCurrency") or "") if price != "" else "",
                            description=_plain(item.get("description"))[:300])
                if r:
                    seen.add(url)
                    out.append(r)

    for m in re.finditer(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page or "", re.S | re.I):
        try:
            walk(json.loads(html.unescape(m.group(1)) if "&quot;" in m.group(1) else m.group(1)))
        except ValueError:
            continue
    return out


def parse_og(page: str) -> dict:
    out = {}
    for m in re.finditer(r"<meta\b[^>]*>", page or "", re.I):
        a = {k.lower(): v for k, v in re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', m.group(0))}
        k = a.get("property") or a.get("name") or ""
        if k in ("og:title", "og:image", "twitter:image", "og:description", "product:price:amount", "product:price:currency"):
            out.setdefault(k, html.unescape(a.get("content", "")))
    return out


# --- cartes --------------------------------------------------------------------------------------------
def _sel_of(n: Node) -> str:
    cls = [c for c in n.classes if re.fullmatch(r"[\w-]+", c)]
    return ".".join([n.tag] + cls[:2]) if _SEL.fullmatch(".".join([n.tag] + cls[:2])) else ""


def _srcset_best(ss: str) -> str:
    """Vignette d'un srcset (« a.jpg 300w, b.jpg 2x ») : en `w`, la plus petite d'au moins `THUMB_W` (sinon la plus grande) ;
    en `x` ou sans descripteur : la plus grande / la dernière."""
    cands = []
    for part in (ss or "").split(","):
        bits = part.split()
        if not bits or bits[0].startswith("data:"):
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([wx])", bits[1]) if len(bits) > 1 else None
        cands.append((float(m.group(1)) if m else 0.0, m.group(2) if m else "", bits[0]))
    enough = [c for c in cands if c[1] == "w" and c[0] >= THUMB_W]
    if enough:
        return min(enough, key=lambda c: c[0])[2]
    best, best_w = "", -1.0
    for w, _u, url in cands:
        if w >= best_w:
            best, best_w = url, w
    return best


PLACEHOLDER = re.compile(r"placeholder|loading|spinner|blank|spacer|1x1|pixel|lazy\.(?:gif|png|svg)", re.I)
_IMG_ATTR = re.compile(r"https?://\S+\.(?:jpe?g|png|webp|avif)(?:\?\S*)?", re.I)


def _attr_img(n: Node | None) -> str:
    """URL de vignette d'un `img` : attributs de chargement différé, puis `src` ; les images d'attente (`loading.gif`,
    `*-placeholder.webp`) sont écartées. `name="https://…jpg"` : directive de chargement différé de certains sites."""
    if n is None:
        return ""
    for k in ("data-src", "data-lazy-src", "data-original"):
        v = n.attrs.get(k, "").strip()
        if v and not v.startswith("data:") and not PLACEHOLDER.search(v):
            return v
    best = _srcset_best(n.attrs.get("data-srcset") or n.attrs.get("srcset", ""))
    if best and not PLACEHOLDER.search(best):        # taille de vignette plutôt que `src` (souvent l'image géante, ex. Next.js w=3840)
        return best
    v = n.attrs.get("src", "").strip()
    if v and not v.startswith("data:") and not PLACEHOLDER.search(v):
        return v
    if _IMG_ATTR.fullmatch(n.attrs.get("name", "").strip()):
        return n.attrs["name"].strip()
    return ""


_BG_URL = re.compile(r"background(?:-image)?\s*:[^;]*url\(\s*['\"]?([^'\")]+)", re.I)


def _card_image(c: Node, im: Node | None) -> str:
    """Image d'une carte : l'élément `img` de la règle, puis tout autre `img` / `source` (picture, lazy-load, <noscript>),
    enfin un `background-image` en style en ligne."""
    for n in [im, *select_all(c, "img"), *select_all(c, "source")]:
        u = _attr_img(n)
        if u:
            return u
    for n in [c, *_elements(c)]:
        m = _BG_URL.search(n.attrs.get("style", "")) if "style" in n.attrs else None
        if m and not m.group(1).startswith("data:"):
            return m.group(1)
    return ""


def _host(u: str) -> str:
    return (urlparse(u).hostname or "").lower()


def _links(m: Node, base: str) -> list[Node]:
    return [a for a in select_all(m, "a") if a.attrs.get("href") and _https(a.attrs["href"], base)
            and _host(_https(a.attrs["href"], base)) == _host(base)]


def _title_sel(m: Node) -> str:
    h = next((n for n in _elements(m) if re.fullmatch(r"h[1-6]", n.tag) and n.text()), None) or \
        next((n for n in _elements(m) if n.text() and re.search(r"title|name", " ".join(n.classes), re.I)), None)
    return _sel_of(h) if h else ""


def _price_sel(m: Node) -> str:
    els = [n for n in _elements(m) if n.tag not in ("a", "img") and _sel_of(n)]
    n = next((n for n in els if re.search(r"price|amount", " ".join(n.classes), re.I) and n.text()), None) or \
        next((n for n in els if len(n.text()) < 30 and _PRICE_RE.search(n.text())
              and not any(isinstance(k, Node) and _PRICE_RE.search(k.text()) for k in n.kids)), None)
    return _sel_of(n) if n else ""


_LINK_LABELS = {"open", "view", "buy", "details", "more", "shop", "voir", "ouvrir", "download", "free", "see more"}
_BARE_TAGS = {"div", "span", "section", "a", "p"}
_NAV_SIG = re.compile(r"nav|menu|header|footer|banner|breadcrumb|carousel|slider|sidebar|drawer|modal|popup|promo", re.I)


def _detect_cards(root: Node, base: str) -> dict | None:
    best, best_score = None, 0.0
    for parent in [root, *_elements(root)]:
        groups: dict[str, list[Node]] = {}
        for k in parent.kids:
            if not isinstance(k, str) and _sel_of(k):
                groups.setdefault(_sel_of(k), []).append(k)
        for sig, ms in groups.items():
            if sig in _BARE_TAGS or _NAV_SIG.search(sig):       # `div` seul, menu, bandeau : pas des cartes
                continue
            ok = [m for m in ms if _links(m, base) and select(m, "img")]
            if len(ok) < 3:
                continue
            first = ok[0]
            ts, ps = _title_sel(first), _price_sel(first)
            cov = (1 + sum(bool(ts and select(m, ts)) for m in ok) / len(ok) + sum(bool(ps and select(m, ps)) for m in ok) / len(ok)) / 3
            if len(ok) * cov > best_score:
                a = _links(first, base)[0]
                link = "a" if a is select(first, "a") else (_sel_of(a) if a.classes and _sel_of(a) else "a")
                best, best_score = {"kind": "cards", "container": sig, "link": link, "img": "img", "title": ts, "price": ps}, len(ok) * cov
    return best


# --- JSON embarqué (Next.js, Nuxt, application/json) ----------------------------------------------------
_E_TITLE = ("title", "name", "productname", "product_name", "label")
_E_URL = ("url", "href", "permalink", "link", "path", "producturl", "pageurl", "canonicalurl")
_E_IMG = ("image", "imageurl", "image_url", "thumbnail", "thumbnailurl", "thumb", "img", "featuredimage", "featured_image",
          "imagesrc", "images", "media", "photo", "picture", "cover", "src")
_E_PRICE = ("price", "saleprice", "minprice", "amount")
_E_IMG_SUB = ("url", "src", "contentUrl", "original", "large", "medium", "thumbnail", "sourceUrl")


def _json_blobs(page: str):
    for m in re.finditer(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', page or "", re.S | re.I):
        try:
            yield json.loads(m.group(1))
        except ValueError:
            continue
    dec = json.JSONDecoder()
    for m in re.finditer(r"window\.(__\w+__)\s*=\s*(?=[\[{])", page or ""):       # `window.__NUXT__ = {…}` (forme appel de fonction ignorée)
        try:
            yield dec.raw_decode(page, m.end())[0]
        except ValueError:
            continue


def _json_arrays(node, depth: int = 0):
    if depth > 14:
        return
    if isinstance(node, list):
        if sum(isinstance(x, dict) for x in node) >= 2:
            yield node
        for x in node:
            yield from _json_arrays(x, depth + 1)
    elif isinstance(node, dict):
        for v in node.values():
            yield from _json_arrays(v, depth + 1)


def _img_any(v, depth: int = 0) -> str:
    if isinstance(v, str):
        return v
    if depth > 3:
        return ""
    if isinstance(v, list):
        return next((u for u in (_img_any(x, depth + 1) for x in v) if u), "")
    if isinstance(v, dict):
        return next((u for u in (_img_any(v.get(k), depth + 1) for k in _E_IMG_SUB) if u), "")
    return ""


def _pick(d: dict, keys, pred=None):
    for k in keys:
        v = d.get(k)
        if v not in (None, "", [], {}) and (pred is None or pred(v)):
            return v
    return None


def parse_embedded_json(page: str, base_url: str, source: str, limit: int = 60) -> list[Result]:
    """Plus grand tableau d'objets {titre, url, image} trouvé dans les JSON embarqués de la page (Next.js `__NEXT_DATA__`,
    `window.__X__ = {…}`, `<script type="application/json">`). Les URL sans chemin (simple `slug`) sont ignorées :
    shortcut: pas de reconstruction d'URL depuis un slug, trop souvent fausse."""
    best: list[Result] = []
    for blob in _json_blobs(page):
        for arr in _json_arrays(blob):
            out, seen = [], set()
            for it in arr:
                if not isinstance(it, dict):
                    continue
                d = {str(k).lower(): v for k, v in it.items()}
                title = _pick(d, _E_TITLE, lambda v: isinstance(v, str))
                url = _https(_pick(d, _E_URL, lambda v: isinstance(v, str)) or "", base_url)
                img = _https(_img_any(_pick(d, _E_IMG)), base_url)
                if not (title and url and img) or url in seen or url == base_url or explore._bare(_host(url)) != explore._bare(_host(base_url)):
                    continue
                pr = _pick(d, _E_PRICE, lambda v: isinstance(v, (str, int, float)) and not isinstance(v, bool))
                r = _result(source, _plain(title), url, img, price=norm_price(pr) if pr is not None else "", images=(img,))
                if r:
                    seen.add(url)
                    out.append(r)
            if len(out) > len(best):
                best = out
    return best[:limit]


# --- API de plateforme (Shopify, WordPress) -------------------------------------------------------------
def _api_json(url: str, source: str, host: str, session, cancel):
    try:
        return json.loads(explore._get(session or explore._new_session(), url, source, max_bytes=explore.MAX_PAGE_BYTES,
                                       cancel=cancel, host=host))
    except ValueError as exc:
        raise ExploreError(tr("{site} : réponse illisible.", site=source)) from exc


def _shop_currency(netloc: str, source: str, host: str, session, cancel) -> str:
    """Devise de la boutique (`/cart.js`) quand la page n'a pas été lue : `suggest.json` donne des montants nus."""
    try:
        cur = _api_json(f"https://{netloc}/cart.js", source, host, session, cancel).get("currency")
    except (ExploreError, AttributeError):
        return ""
    return cur if isinstance(cur, str) and re.fullmatch(r"[A-Z]{3}", cur) else ""


def parse_shopify_suggest(data, base_url: str, source: str, currency: str = "") -> list[Result]:
    """`/search/suggest.json` : produits {title, url, image, price, body, tags} ; l'image est rendue en taille moyenne."""
    prods = ((((data or {}).get("resources") or {}).get("results") or {}).get("products") or []) if isinstance(data, dict) else []
    out = []
    for p in prods:
        if not isinstance(p, dict):
            continue
        url = _https(str(p.get("url") or "").split("?")[0], base_url)
        if not url or _host(url) != _host(base_url):
            continue
        img = _https(p.get("image") or "", base_url)
        price = p.get("price")
        r = _result(source, _plain(p.get("title")), url, img, images=(img,) if img else (),
                    price=norm_price(price, currency) if price not in (None, "") else "",
                    description=_plain(p.get("body"))[:300],
                    tags=tuple(str(t) for t in (p.get("tags") or []) if isinstance(t, str) and ":" not in t)[:8])
        if r:
            out.append(r)
    return out


def parse_wp_posts(data, base_url: str, source: str) -> list[Result]:
    """`/wp-json/wp/v2/posts?_embed` : image mise en avant en taille moyenne (`medium_large`, `large`, sinon l'originale)."""
    out = []
    for p in data if isinstance(data, list) else []:
        if not isinstance(p, dict):
            continue
        url = _https(p.get("link"), base_url)
        if not url or _host(url) != _host(base_url):
            continue
        media = ((p.get("_embedded") or {}).get("wp:featuredmedia") or [{}])[0]
        sizes = ((media.get("media_details") or {}).get("sizes") or {}) if isinstance(media, dict) else {}
        img = next((sizes[k].get("source_url") for k in ("medium_large", "large", "medium") if isinstance(sizes.get(k), dict)
                    and sizes[k].get("source_url")), "") or (media.get("source_url") if isinstance(media, dict) else "")
        img = _https(img, base_url)
        r = _result(source, _plain((p.get("title") or {}).get("rendered") if isinstance(p.get("title"), dict) else ""), url, img,
                    images=(img,) if img else (), description=_plain((p.get("excerpt") or {}).get("rendered") if isinstance(p.get("excerpt"), dict) else "")[:300])
        if r and img:
            out.append(r)
    return out


def detect(page: str, base_url: str) -> list[dict]:
    """Règles applicables, par priorité : API de plateforme (shopify, woo), jsonld, embedded, cards, wp (API en dernier)."""
    rules = []
    if "cdn.shopify.com/s/files" in page or "/cdn/shop/" in page:        # boutique Shopify (pas un simple bouton d'achat intégré)
        rules.append({"kind": "shopify"})
    if "wp-json" in page and "woocommerce" in page.lower():
        rules.append({"kind": "woo"})
    if parse_jsonld(page, base_url, "probe"):
        rules.append({"kind": "jsonld"})
    if len(parse_embedded_json(page, base_url, "probe")) >= MIN_AUTO:
        rules.append({"kind": "embedded"})
    cards = _detect_cards(parse_tree(page), base_url)
    if cards:
        rules.append(cards)
    if "wp-json" in page:
        rules.append({"kind": "wp"})
    return rules


MIN_AUTO = 3                                        # résultats minimum pour retenir (et mémoriser) une règle devinée
_AUTO_KINDS = ("cards", "embedded")                 # règles heuristiques : seuil MIN_AUTO ; les autres : au moins 1


def first_match(rules, page, base_url, source, *, query="", session=None, cancel=None, limit=40):
    """Première règle de `rules` qui donne des résultats -> (règle, résultats) ; (None, []) sinon. Une API qui échoue est sautée."""
    for rule in rules:
        try:
            res = apply(rule, page, base_url, source, query=query, session=session, cancel=cancel, limit=limit)
        except ExploreError:
            continue
        if rule.get("kind") in _AUTO_KINDS:
            res = [r for r in res if r.thumb_url]           # une règle devinée sans vignette réelle : pas une grille de motifs
        if len(res) >= (MIN_AUTO if rule.get("kind") in _AUTO_KINDS else 1):
            return rule, res
    return None, []


valid_rule = explore.valid_rule                     # une seule grammaire de règles (import et extraction)


def _apply_cards(rule, page, base, source, limit) -> list[Result]:
    if not valid_rule(rule):
        return []
    root, out, seen = parse_tree(page), [], set()
    for c in select_all(root, rule["container"]):
        a = select(c, rule.get("link") or "a")
        url = _https(a.attrs.get("href", ""), base) if a else ""
        if not url or _host(url) != _host(base) or url in seen:
            continue
        im = select(c, rule.get("img") or "img")
        t = select(c, rule["title"]) if rule.get("title") else None
        alt = im.attrs.get("alt", "").strip() if im else ""
        label = a.text()
        title = (t.text() if t else "") or (alt if len(alt) >= 3 and (len(label) <= 5 or label.lower() in _LINK_LABELS) else "") \
            or label or alt
        p = select(c, rule["price"]) if rule.get("price") else None
        txt = c.text()
        thumb = _https(_card_image(c, im), base)
        if thumb.partition("#")[0] == base.partition("#")[0]:       # « image » qui est la page elle-même (ancre) : pas une vignette
            thumb = ""
        r = _result(source, title, url, thumb, price=norm_price(p.text()) if p else "", formats=norm_formats(txt),
                    dims=norm_dims(txt), images=(thumb,) if thumb else ())
        if r:
            seen.add(url)
            out.append(r)
            if len(out) >= limit:
                break
    return out


def apply(rule: dict, page: str, base_url: str, source: str, *, query: str = "", session=None, cancel=None,
          limit: int = 40) -> list[Result]:
    kind = (rule or {}).get("kind")
    if kind == "jsonld":
        return parse_jsonld(page, base_url, source)[:limit]
    if kind == "woo":
        u = urlparse(base_url)
        api = f"https://{u.netloc}/wp-json/wc/store/v1/products?search={quote_plus(query)}&per_page={limit}"
        data = _api_json(api, source, (u.hostname or "").lower(), session, cancel)
        return parse_woo(data, source, free_only=False, host=(u.hostname or ""))[:limit]
    if kind == "shopify":
        u = urlparse(base_url)
        api = (f"https://{u.netloc}/search/suggest.json?q={quote_plus(query)}&resources[type]=product"
               f"&resources[limit]={min(limit, 10)}")           # Shopify plafonne `suggest` à 10 produits
        host = (u.hostname or "").lower()
        data = _api_json(api, source, host, session, cancel)
        cur = re.search(r'Shopify\.currency\s*=\s*\{"active":"([A-Z]{3})"', page or "")
        return parse_shopify_suggest(data, base_url, source,
                                     cur.group(1) if cur else _shop_currency(u.netloc, source, host, session, cancel))[:limit]
    if kind == "wp":
        u = urlparse(base_url)
        api = (f"https://{u.netloc}/wp-json/wp/v2/posts?search={quote_plus(query)}&per_page={min(limit, 20)}"
               "&_embed=wp:featuredmedia&_fields=link,title,excerpt,_links,_embedded")
        return parse_wp_posts(_api_json(api, source, (u.hostname or "").lower(), session, cancel), base_url, source)[:limit]
    if kind == "embedded":
        return parse_embedded_json(page, base_url, source, limit)
    if kind == "cards":
        return _apply_cards(rule, page, base_url, source, limit)
    return []


# --- empreinte et méthodes -----------------------------------------------------------------------------
def fingerprint(rule: dict) -> str:
    return hashlib.sha1(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:12]


def match_or_create(methods: dict, rule: dict) -> tuple[dict, str]:
    mid = "m:" + fingerprint(rule)
    new = dict(methods or {})
    new.setdefault(mid, {"fingerprint": mid[2:], "rule": rule,
                         "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return new, mid


# --- diagnostic ----------------------------------------------------------------------------------------
def _coverage(res: list[Result]) -> dict:
    return {"title": sum(bool(r.title) for r in res), "image": sum(bool(r.thumb_url) for r in res),
            "price": sum(bool(r.price) for r in res), "formats": sum(bool(r.formats) for r in res),
            "dims": sum(bool(r.dims) for r in res), "description": sum(bool(r.description) for r in res),
            "link": sum(bool(r.page_url) for r in res)}


def probe(url_template: str, query: str, *, host: str = "", session=None, cancel=None) -> dict:
    """Teste un site : règle trouvée, résultats, couverture. `render` : la page n'a donné ses résultats qu'une fois rendue
    par le navigateur intégré (adresse à fragment `#…{q}`, ou page vide en lecture statique)."""
    out = {"rule": None, "method_fp": "", "results": [], "coverage": _coverage([]), "total": 0, "error": ""}
    url = url_template.replace("{q}", quote_plus(query))
    sess = session or explore._new_session()
    kw = dict(query=query, session=sess, cancel=cancel)
    try:
        u = urlparse(url)
        home = f"{u.scheme}://{u.netloc}/"
        rendered = explore.fragment_search(url_template)
        if rendered:
            page = explore._render_html(url, "probe", host, cancel).decode("utf-8", errors="replace")
        else:
            try:                                      # cookies de session ; un échec ici n'est pas fatal
                if not (explore.browser_fetch and explore.needs_browser(home)):
                    explore._get(sess, home, "probe", max_bytes=explore.MAX_PAGE_BYTES, cancel=cancel, host=host)
            except ExploreError:
                pass
            page = explore._get_html(sess, url, "probe", cancel=cancel, host=host,
                                     headers={"Referer": home}).decode("utf-8", errors="replace")
        rules = detect(page, url)
        if not rules and explore.browser_fetch and not explore.needs_browser(url) and explore._CHALLENGE_BODY.search(page):
            page = explore._browser_get(url, "probe", host, cancel).decode("utf-8", errors="replace")      # défi en HTTP 200
            rules = detect(page, url)
        if not rules and explore._CHALLENGE_BODY.search(page):
            raise explore.Blocked(tr("Site protégé par un anti-robot : ses résultats s'ouvriront dans le navigateur."))
        rule, res = first_match(rules, page, url, "probe", **kw)
        if not res and not rendered and explore.browser_fetch and explore._trusted(url, "probe", host):
            try:                                      # résultats produits par JavaScript ; échec = on garde le constat statique
                page = explore._render_html(url, "probe", host, cancel).decode("utf-8", errors="replace")
                rule, res = first_match(detect(page, url), page, url, "probe", **kw)
                rendered = bool(res)
            except ExploreError:
                pass
        if res:
            out.update(rule=rule, method_fp=fingerprint(rule), results=res, coverage=_coverage(res), total=len(res), render=rendered)
    except explore.Blocked as exc:
        out.update(blocked=True, error=str(exc))
    except (ExploreError, *explore.NET_ERRORS) as exc:
        out["error"] = str(exc)
    out["via_browser"] = bool(explore.browser_fetch and explore.needs_browser(url))     # le navigateur intégré a été nécessaire
    return out
