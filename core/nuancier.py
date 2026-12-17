"""Nuanciers de marque (lecture seule, sans Qt) : un fichier JSON « broderie-nuancier » par marque.

Les nuanciers embarqués (`data/nuanciers/brands/*.json`) sont générés par `scripts/build_nuancier.py` ; l'app ne lit
jamais les CSV source.
Les nuanciers utilisables vivent dans `core.paths.nuanciers_dir()` (copie installée ou marque importée).
"""
from __future__ import annotations

import colorsys
import json
import re
from functools import lru_cache
from pathlib import Path

from core import paths, spools
from core.i18n import tr
from core.logging_setup import get_logger
from core.textutil import fold_text

log = get_logger("nuancier")

FORMAT_NAME = "broderie-nuancier"
FORMAT_VERSION = 1
MAX_BYTES = 5_000_000
MAX_COLORS = 5000

def hue_groups() -> list:
    return [("rouges", tr("Rouges")), ("roses", tr("Roses")), ("oranges", tr("Oranges")), ("jaunes", tr("Jaunes")),
            ("verts", tr("Verts")), ("bleus", tr("Bleus")), ("violets", tr("Violets")), ("bruns", tr("Bruns")),
            ("neutres", tr("Gris & neutres"))]


_KEYS = {"rouges", "roses", "oranges", "jaunes", "verts", "bleus", "violets", "bruns", "neutres"}


class NuancierError(Exception):
    """Nuancier invalide (message en français)."""


def hue_group(rgb: tuple[int, int, int]) -> str:
    """Famille de teinte (clé de hue_groups()) d'une couleur (r, g, b) 0..255, via HSV."""
    h, s, v = colorsys.rgb_to_hsv(*(c / 255 for c in rgb))
    h *= 360
    if v < 0.15 or s < 0.12:
        return "neutres"
    if h < 50 and s > 0.25 and v < 0.62:
        return "bruns"
    if 300 <= h < 345:
        return "roses"
    if h >= 345 or h < 15:
        return "roses" if s < 0.6 and v > 0.7 else "rouges"
    if h < 45:
        return "roses" if s < 0.35 and v > 0.8 else "oranges"
    if h < 62:
        return "jaunes"
    if h < 165:
        return "verts"
    return "bleus" if h < 255 else "violets"
    return "violets"


def _text(v: object, what: str) -> str:
    if not isinstance(v, str) or not v.strip() or len(v) > spools.MAX_TEXT:
        raise NuancierError(tr("{what} invalide.", what=what))
    return v.strip()


def load_brand(path: str | Path) -> dict:
    """Lit et valide un nuancier ; renvoie le dict normalisé. Lève NuancierError."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
    except OSError as exc:
        raise NuancierError(tr("Fichier illisible : {reason}", reason=exc.strerror or exc)) from exc
    if len(raw) > MAX_BYTES:
        raise NuancierError(tr("Fichier trop volumineux."))
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise NuancierError(tr("JSON illisible.")) from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT_NAME:
        raise NuancierError(tr("Format non reconnu (« {name} » attendu).", name=FORMAT_NAME))
    ver = data.get("version", FORMAT_VERSION)
    if not isinstance(ver, int) or ver > FORMAT_VERSION:
        raise NuancierError(tr("Version {ver} non prise en charge.", ver=ver))
    items = data.get("colors")
    if not isinstance(items, list) or len(items) > MAX_COLORS:
        raise NuancierError(tr("Liste de couleurs absente ou trop longue (max {max}).", max=MAX_COLORS))
    defaults = data.get("spool_defaults")
    out = {"format": FORMAT_NAME, "version": FORMAT_VERSION, "brand": _text(data.get("brand"), tr("Marque")),
           "line": str(data.get("line") or "")[:spools.MAX_TEXT], "unit": str(data.get("unit") or "m")[:8],
           "spool_defaults": defaults if isinstance(defaults, dict) else {}, "colors": []}
    for n, c in enumerate(items, 1):
        if not isinstance(c, dict):
            raise NuancierError(tr("Couleur {n} invalide.", n=n))
        rgb = spools.parse_color(c.get("hex"))
        if rgb is None:
            raise NuancierError(tr("Couleur {n} : hex illisible.", n=n))
        tup = [(rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255]
        group = c.get("hue_group")
        cmyk = c.get("cmyk")
        dmc = c.get("dmc_equivalent")
        out["colors"].append({
            "code": _text(c.get("code"), tr("Code (couleur {n})", n=n)), "name": _text(c.get("name"), tr("Nom (couleur {n})", n=n)),
            "hex": spools.hex_of(rgb), "rgb": tup, "cmyk": cmyk if isinstance(cmyk, list) else [],
            "hue_group": group if group in _KEYS else hue_group(tuple(tup)),
            "dmc_equivalent": str(dmc)[:spools.MAX_TEXT] if dmc else None,
            "spool": c["spool"] if isinstance(c.get("spool"), dict) else None,
            "details": c["details"] if isinstance(c.get("details"), dict) else {}})
    return out


def slug_of(brand: str) -> str:
    """Nom de fichier d'une marque : « DMC Pearl Cotton » -> « dmc-pearl-cotton »."""
    return re.sub(r"[^a-z0-9]+", "-", fold_text(brand)).strip("-") or "marque"


def user_dir() -> Path:
    return paths.nuanciers_dir()


def bundled_brands() -> list[Path]:
    """Nuanciers embarqués, un JSON par marque (les sources CSV ne sont pas embarquées)."""
    return sorted(paths.resource_path("data", "nuanciers", "brands").glob("*.json"))


def bundled_default() -> Path:
    return paths.resource_path("data", "nuanciers", "brands", "madeira.json")


def available_brands() -> list[tuple[str, Path]]:
    """[(marque, fichier)] du dossier utilisateur, trié par marque ; les fichiers invalides sont ignorés."""
    files = sorted(user_dir().glob("*.json"))
    if files:                                    # collection déjà créée : ajoute les marques embarquées arrivées depuis
        have = {p.name for p in files}
        for src in bundled_brands():
            if src.name not in have:
                try:
                    files.append(_write(load_brand(src)))
                except NuancierError as exc:
                    log.warning("Marque embarquée non installée (%s) : %s", src.name, exc)
    found = []
    for p in files:
        try:
            found.append((load_brand(p)["brand"], p))
        except NuancierError as exc:
            log.warning("Nuancier ignoré (%s) : %s", p.name, exc)
    return sorted(found, key=lambda t: fold_text(t[0]))


def _write(brand: dict) -> Path:
    dest = user_dir() / f"{slug_of(brand['brand'])}.json"
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".tmp")
        tmp.write_text(json.dumps(brand, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(dest)
    except OSError as exc:
        raise NuancierError(tr("Écriture impossible : {reason}", reason=exc.strerror or exc)) from exc
    return dest


def install_default() -> Path:
    """Copie (validées) toutes les marques embarquées dans le dossier utilisateur ; renvoie Madeira (par défaut)."""
    dests = {p.name: _write(load_brand(p)) for p in bundled_brands()}
    return dests[bundled_default().name]


def import_brand(src: str | Path) -> Path:
    """Valide `src` puis l'installe (normalisé) dans le dossier utilisateur ; remplace la même marque."""
    return _write(load_brand(src))


def spool_of(brand: dict, color: dict) -> dict:
    """Conditionnement d'une couleur : `spool_defaults` de la marque surchargé par `color['spool']`."""
    return {**brand.get("spool_defaults", {}), **(color.get("spool") or {})}


def spool_rows(brand: dict, color: dict) -> list[tuple[str, str]]:
    """Lignes affichables Fibre / Brins / Conditionnement ; « Non renseigné » si la marque ne le précise pas."""
    sp = spool_of(brand, color)
    m = sp.get("length_m")
    vals = (sp.get("fiber"), sp.get("plies"), f"{m:g} m" if isinstance(m, (int, float)) else None)
    return [(k, str(v) if v not in (None, "") else tr("Non renseigné"))
            for k, v in zip((tr("Fibre"), tr("Brins"), tr("Conditionnement")), vals)]


def similar(brand: dict, color: dict, k: int = 6) -> list[dict]:
    """Les `k` couleurs de la marque les plus proches (ΔE2000), sans la couleur elle-même."""
    ref = spools.rgb_to_lab(spools.parse_color(color["hex"]))
    scored = [(spools.delta_e2000(ref, spools.rgb_to_lab(spools.parse_color(c["hex"]))), c)
              for c in brand["colors"] if c["code"] != color["code"]]
    scored.sort(key=lambda t: t[0])
    return [c for _, c in scored[:max(0, k)]]


_CACHE: dict[Path, tuple[int, dict]] = {}


def loaded_brands() -> list[dict]:
    """Nuanciers valides chargés, en cache (invalidé par la date de modification du fichier)."""
    out = []
    for _, p in available_brands():
        try:
            m = p.stat().st_mtime_ns
            if p not in _CACHE or _CACHE[p][0] != m:
                _CACHE[p] = (m, load_brand(p))
            out.append(_CACHE[p][1])
        except (OSError, NuancierError):
            continue
    return out


def equivalents(rgb: int, exclude_brand: str | None = None, k: int = 1, max_de: float = 10.0
                ) -> list[tuple[str, dict, float]]:
    """Meilleure(s) correspondance(s) par marque : [(marque, couleur, ΔE2000)] triées, ΔE <= `max_de`."""
    ref = spools.rgb_to_lab(rgb)
    skip = fold_text(exclude_brand or "")
    found = []
    for b in loaded_brands():
        if skip and fold_text(b["brand"]) == skip:
            continue
        scored = sorted(((spools.delta_e2000(ref, spools.rgb_to_lab(spools.parse_color(c["hex"]))), c)
                         for c in b["colors"]), key=lambda t: t[0])
        found += [(b["brand"], c, de) for de, c in scored[:max(1, k)] if de <= max_de]
    return sorted(found, key=lambda t: t[2])


KEY_DEFAULT_BRAND = "spool_default_brand"      # réglage global : marque de l'ajout rapide par code
FALLBACK_BRAND = "Madeira"


def default_brand(saved: object = None) -> str:
    """Marque de l'ajout rapide : le réglage s'il désigne une marque installée, sinon Madeira, sinon la première."""
    names = [b for b, _ in available_brands()]
    by_key = {fold_text(n): n for n in names}
    for want in (saved, FALLBACK_BRAND):
        if isinstance(want, str) and fold_text(want) in by_key:
            return by_key[fold_text(want)]
    return names[0] if names else ""


def find_entry(brand: str, code: str) -> tuple[dict, dict] | None:
    """(nuancier, couleur) de la marque pour `code` (casse/accents ignorés ; zéros de tête tolérés si numérique)."""
    key, want = fold_text(brand or ""), fold_text(code or "").strip()
    if not (key and want):
        return None
    for b in loaded_brands():
        if fold_text(b["brand"]) != key:
            continue
        for c in b["colors"]:
            if fold_text(c["code"]) == want:
                return b, c
        if want.isdigit():
            return next(((b, c) for c in b["colors"] if fold_text(c["code"]).isdigit()
                         and int(fold_text(c["code"])) == int(want)), None)
    return None


def find_color(brand: str, code: str) -> dict | None:
    """Couleur du nuancier de `brand` portant le code `code` (voir `find_entry`), sinon None."""
    hit = find_entry(brand, code)
    return hit[1] if hit else None


def default_length_m(brand: str, ref: str = "") -> float | None:
    """Longueur (m) d'une bobine neuve selon le nuancier de la marque (couleur `ref`, sinon défauts)."""
    key = fold_text(brand or "")
    if not key:
        return None
    for b in loaded_brands():
        if fold_text(b["brand"]) == key:
            color = next((c for c in b["colors"] if fold_text(c["code"]) == fold_text(ref or "")), {})
            m = spool_of(b, color).get("length_m")
            return float(m) if isinstance(m, (int, float)) and m > 0 else None
    return None


BROTHER = "Brother"


@lru_cache(maxsize=1)
def brand_table() -> dict[str, list[tuple[str, str, int, tuple]]]:
    """{marque: [(référence, nom, rgb, lab)]} : nuanciers + Brother (pyembroidery), lus au premier appel."""
    out: dict[str, list] = {}

    def add(brand: str, rows) -> None:
        out[brand] = [(c, n, rgb, spools.rgb_to_lab(rgb)) for c, n, rgb in rows]
    try:
        from pyembroidery.EmbThreadPec import get_thread_set
        add(BROTHER, [(str(t.catalog_number), t.description or "", t.color & 0xFFFFFF) for t in get_thread_set() if t])
    except Exception:  # noqa: BLE001 - pyembroidery absent ou changé : pas de Brother
        pass
    for b in loaded_brands() or [load_brand(p) for p in bundled_brands()]:   # pas encore installés : embarqués
        add(b["brand"], [(c["code"], c["name"], spools.parse_color(c["hex"])) for c in b["colors"]])
    return out


def nearest_in_brand(rgb: int, brand: str) -> tuple[str, str, str, float] | None:
    """(code, nom, hex « #RRGGBB », ΔE2000) du fil de `brand` le plus proche de `rgb` ; None si marque inconnue ou vide."""
    rows = brand_table().get(brand)
    if not rows:
        return None
    target = spools.rgb_to_lab(rgb)
    d, r = min(((spools.delta_e2000(target, r[3]), r) for r in rows), key=lambda t: t[0])
    return r[0], r[1], f"#{r[2]:06X}", d
