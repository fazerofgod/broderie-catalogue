"""Noms de fichiers pour la machine (sans Qt) : ASCII, 8.3 MAJUSCULES par défaut, extension .EXP.

Déterministe : mêmes entrées, même nom. Unicité insensible à la casse contre les fichiers déjà
présents sur la clé et contre le lot en cours (suffixes numériques sans dépasser la longueur).
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Iterable

from core.i18n import tr
from core import contract

SHORT_LEN = 8
LONG_LEN = 32
EXT = ".EXP"
EMPTY_STEM = "MOTIF"
_SPECIAL = {"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss", "ẞ": "SS", "ø": "o", "Ø": "O",
            "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "TH", "ł": "l", "Ł": "L",
            "ı": "i", "ĳ": "ij", "Ĳ": "IJ"}
_BAD = re.compile(r"[^A-Za-z0-9_-]+")


def transliterate(text: str) -> str:
    """Translittération ASCII (œ→oe, ß→ss, accents retirés par NFKD ; émoji et symboles supprimés)."""
    text = "".join(_SPECIAL.get(ch, ch) for ch in unicodedata.normalize("NFC", text or ""))
    text = unicodedata.normalize("NFKD", text)
    return text.encode("ascii", "ignore").decode("ascii")


def _stem_of(title: str) -> str:
    base = os.path.basename((title or "").replace("\\", "/"))
    if base.lower().endswith(".exp"):
        base = base[:-4]
    return base


def clean_stem(title: str, long: bool = False) -> str:
    """Radical valide (sans extension, sans unicité) : [A-Za-z0-9_-], commence par une lettre/chiffre,
    longueur bornée, jamais vide, jamais un nom réservé DOS."""
    limit = LONG_LEN if long else SHORT_LEN
    stem = _BAD.sub("_", transliterate(_stem_of(title))).strip("_-")
    stem = re.sub(r"_{2,}", "_", stem)
    if not long:
        stem = stem.upper()
    stem = stem[:limit].rstrip("_-") or EMPTY_STEM
    if stem.upper() in contract.RESERVED_DOS:
        stem = (stem[:limit - 1] + "0") if len(stem) >= limit else stem + "0"
    return stem


def _taken_keys(names: Iterable[str]) -> set[str]:
    out = set()
    for n in names:
        n = os.path.basename(n or "")
        out.add(n.casefold())
        if "." not in n:
            out.add((n + EXT).casefold())
    return out


def machine_name(title: str, existing: Iterable[str] = (), batch: Iterable[str] = (),
                 long: bool = False) -> str:
    """Nom machine unique (casse ignorée) parmi `existing` (/files) et `batch` (lot en cours)."""
    limit = LONG_LEN if long else SHORT_LEN
    taken = _taken_keys(existing) | _taken_keys(batch)
    stem = clean_stem(title, long)
    cand, n = stem, 1
    while f"{cand}{EXT}".casefold() in taken:
        n += 1
        suffix = str(n)
        cand = stem[:limit - len(suffix)].rstrip("_-") + suffix
        if len(cand) > limit:       # n très grand : ne peut pas dépasser la limite
            raise ValueError(tr("Aucun nom libre."))
    return cand + EXT


def check_name(name: str, long: bool = False) -> str | None:
    """None si `name` est utilisable tel quel (contrat de la clé + longueur du mode choisi)."""
    msg = contract.validate_name(name)
    if msg:
        return msg
    stem = name.rsplit(".", 1)[0]
    if not long and len(stem) > SHORT_LEN:
        return tr("Nom trop long : {max} caractères au plus avant .EXP (format 8.3).", max=SHORT_LEN)
    return None


def check_unique(name: str, existing: Iterable[str] = (), batch: Iterable[str] = ()) -> str | None:
    key = name.casefold()
    if key in {n.casefold() for n in existing}:
        return tr("Ce nom existe déjà sur la clé.")
    if key in {n.casefold() for n in batch}:
        return tr("Ce nom est déjà utilisé dans ce lot.")
    return None


def normalize_user_name(name: str, long: bool = False) -> str:
    """Nom saisi par l'utilisateur : ajoute .EXP si absent et passe en MAJUSCULES en mode 8.3."""
    name = (name or "").strip()
    stem = name[:-4] if name.lower().endswith(".exp") else name
    return (stem if long else stem.upper()) + EXT


def find_same_content(remote_files, sha256: str):
    """Fichier déjà présent sur la clé avec le même contenu (sha), sinon None."""
    sha = (sha256 or "").lower()
    for f in remote_files:
        if sha and (f.sha256 or "").lower() == sha:
            return f
    return None
