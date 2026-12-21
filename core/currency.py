"""Prix étrangers affichés en euros : taux de référence quotidiens de la BCE, gardés en cache. La conversion se fait à
l'affichage ; le prix lu sur le site reste stocké tel quel (filtre de prix et cache des recherches inchangés)."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from core import paths

ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
ECB_HOST = "www.ecb.europa.eu"
MAX_AGE = 12 * 3600                                     # la BCE publie un taux par jour ouvré
# shortcut: « $ » = dollar US (un site canadien ou australien qui affiche « $ » est mal converti), à revoir si un tel site est ajouté
_SYMBOL_CODE = {"$": "USD", "£": "GBP"}
_PRICE = re.compile(r"([$£])(\d+\.\d{2})|(\d+\.\d{2}) ([A-Z]{3})")    # formes produites par `norm_price`
_RATE = re.compile(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"]([0-9.]+)['\"]")
_memo: dict[Path, dict[str, float]] = {}                # par fichier : dossier de test ou de démonstration distinct


def _file() -> Path:
    return paths.cache_dir() / "fx_rates.json"


def parse_ecb(xml: bytes) -> dict[str, float]:
    """`eurofxref-daily.xml` : {code: unités pour 1 €} ; taux nul ou illisible ignoré."""
    out = {}
    for code, rate in _RATE.findall(xml.decode("utf-8", errors="replace")):
        try:
            if float(rate) > 0:
                out[code] = float(rate)
        except ValueError:
            pass
    return out


def rates() -> dict[str, float]:
    f = _file()
    if f not in _memo:
        try:
            data = json.loads(f.read_text())["rates"]
            _memo[f] = {str(k): float(v) for k, v in data.items() if float(v) > 0}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            _memo[f] = {}
    return _memo[f]


def stale() -> bool:
    try:
        return time.time() - _file().stat().st_mtime > MAX_AGE
    except OSError:
        return True


def refresh(cancel=None) -> dict[str, float]:
    """Fil de travail : taux du jour (réseau, hôte BCE seul) ; en échec, les taux déjà en cache restent."""
    from core import explore
    try:
        got = parse_ecb(explore._get(explore._new_session(), ECB_URL, "BCE", max_bytes=64 * 1024, cancel=cancel,
                                     host=ECB_HOST, throttle=False))
    except explore.ExploreError:
        got = {}
    if not got:
        return rates()
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"rates": got}))
    os.replace(tmp, f)
    _memo[f] = got
    return got


def to_eur(price: str) -> str:
    """« $1.40 » → « ≈ 1,31 € » ; euro, gratuit, prix sans devise ou taux inconnu : inchangé."""
    m = _PRICE.fullmatch(price or "")
    rate = rates().get(_SYMBOL_CODE.get(m[1]) or m[4]) if m else None
    if not rate:
        return price
    return "≈ " + f"{float(m[2] or m[3]) / rate:.2f}".replace(".", ",") + " €"
