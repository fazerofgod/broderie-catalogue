"""Étiquettes automatiques à partir du NOM de fichier et des résultats de reconnaissance visuelle (pur).

- `tokenize(name)` : jetons « utiles » du nom (index, tailles, suffixes éditeur, mots vides retirés).
- `suggest(name, vision_results)` : propositions `AutoTag` ; nom et vision concordants -> confiance relevée.
Aucun tag n'est créé à partir d'un jeton inconnu : seuls les mots du dictionnaire (libellés de
`assets/models/siglip/labels.json` + dictionnaire maison ci-dessous) produisent une étiquette.
"""
from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from core.sizes import parse_size
from core.textutil import fold_text

SOURCE_NAME = "auto_name"
SOURCE_VISION = "auto_vision"
FAMILY_PIECES = "Pièces"
FAMILY_LETTERS = "Lettres et monogrammes"
CONF_NAME = 0.90
CONF_LETTER = 0.95
CONF_BOTH = 0.97
CONF_VISION_MAX = 0.85


@dataclass(frozen=True)
class AutoTag:
    name_fr: str
    family: str
    source: str            # 'auto_name' | 'auto_vision'
    confidence: float


# --- prétraitement du nom ---------------------------------------------------------------------
_LOWER_UPPER_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")     # frontière camelCase (avant normalisation en minuscules)
_INDEX_RE = re.compile(r"^\s*\d+\s*[-_ ]\s*")
_EXT_RE = re.compile(r"\.(?:exp|jef|pes|pec|hus|dst|vp3|vip|xxx|sew|shv|pcs|jpx|tap|10o|u01|art|csd)$", re.I)
_SPLIT_RE = re.compile(r"[-_ .()\[\],;+&]+")
_UP, _LO = "A-ZÀ-ÖØ-ÞŒŸ", "a-zß-öø-ÿœ"          # latin étendu : « FéeClochette », « ÉtoileNoël »
_CAMEL_RE = re.compile(rf"[{_UP}]+(?=[{_UP}][{_LO}])|[{_UP}]?[{_LO}]+|[{_UP}]+|\d+")
_EDITOR_TOKENS = frozenset({"cis", "ith", "exp", "rw"})
_REV_RE = re.compile(r"^rev\d*$")
STOPWORDS = frozenset(fold_text(w) for w in (
    "the and for with from des les une dans sur pour avec aux par chez est pas new old big little "
    "design designs embroidery broderie motif file copie copy"
).split())
_LETTER_CONTEXT = frozenset({"alphabet", "lettre", "lettres", "letter", "letters", "monogram",
                             "monogramme", "abc", "font", "police"})


def _raw_tokens(name: str) -> list[str]:
    """Jetons bruts (casse conservée) après retrait de l'extension, de l'index de tête et des tailles."""
    s = _EXT_RE.sub("", (name or "").strip())
    s = _INDEX_RE.sub("", s)
    s = parse_size(_LOWER_UPPER_RE.sub(" ", s), words=False).stem_clean     # jetons de taille : core.sizes
    out: list[str] = []
    for chunk in _SPLIT_RE.split(s):
        if not chunk:
            continue
        out.extend(_CAMEL_RE.findall(chunk))
    return [t for t in out if not (fold_text(t) in _EDITOR_TOKENS or _REV_RE.match(fold_text(t)))]


def tokenize(name: str) -> list[str]:
    """Jetons utiles : minuscules, sans accents, hors mots vides, nombres et jetons de < 3 caractères."""
    toks = []
    for t in _raw_tokens(name):
        f = fold_text(t)
        if len(f) < 3 or f.isdigit() or f in STOPWORDS or not f.isalpha():
            continue
        toks.append(f)
    return toks


# --- dictionnaire ------------------------------------------------------------------------------
# (jeton replié) -> (concept, libellé FR, famille). Le concept sert à dédupliquer et à concorder
# avec les libellés visuels (clé anglaise de labels.json).
_HOUSE: dict[str, tuple[str, str, str]] = {}


def _h(words: str, concept: str, fr: str, family: str) -> None:
    for w in words.split():
        _HOUSE[fold_text(w)] = (concept, fr, family)


_h("elf elfe elfes elves", "elf", "Elfe", "Personnages")
_h("girl girls fille filles fillette", "girl", "Fille", "Personnages")
_h("boy boys garcon garcons", "boy", "Garçon", "Personnages")
_h("santa claus clause", "santa claus", "Père Noël", "Fêtes")
_h("xmas christmas noel", "christmas", "Noël", "Fêtes")
_h("easter paques", "easter", "Pâques", "Fêtes")
_h("bunny bunnies rabbit rabbits lapin lapins lapine", "rabbit", "Lapin", "Animaux")
_h("sock socks chaussette chaussettes", "sock", "Chaussette", "Vêtements et accessoires")
_h("dino dinos dinossaur dinosaur dinosaure dinosaurs", "dinosaur", "Dinosaure", "Animaux")
_h("papillon papillons butterfly butterflies", "butterfly", "Papillon", "Animaux")
_h("oiseau oiseaux bird birds", "bird", "Oiseau", "Animaux")
_h("sapin sapins", "christmas tree", "Sapin de Noël", "Fêtes")
_h("legs leg jambes jambe", "piece-legs", "Jambes", FAMILY_PIECES)
_h("arms arm bras", "piece-arms", "Bras", FAMILY_PIECES)
_h("body corps", "piece-body", "Corps", FAMILY_PIECES)
_h("head tete", "piece-head", "Tête", FAMILY_PIECES)
_h("hat chapeau", "piece-hat", "Chapeau", FAMILY_PIECES)
_h("frill collerette", "piece-frill", "Collerette", FAMILY_PIECES)
# Mots du vocabulaire trop ambigus dans un nom de fichier (broderie) : jamais proposés par le nom.
_AMBIGUOUS = frozenset({"cross", "croix", "key", "cle", "frame", "cadre", "bat", "wave", "sun", "bow"})
#: Libellés dont le nom FR proposé diffère de celui de labels.json (cohérence nom/vision).
_FR_OVERRIDE = {"girl": "Fille"}


def labels_path() -> Path:
    from core import vision
    return vision.model_dir() / "labels.json"


@functools.lru_cache(maxsize=1)
def _vocab() -> tuple[dict[str, tuple[str, str, str]], dict[str, tuple[str, str]]]:
    """(dictionnaire jeton/expression replié -> (concept, fr, famille), clé visuelle -> (fr, famille))."""
    words: dict[str, tuple[str, str, str]] = {}
    by_key: dict[str, tuple[str, str]] = {}
    try:
        labels = json.loads(labels_path().read_text(encoding="utf-8"))["labels"]
    except (OSError, ValueError, KeyError):
        labels = []
    for lab in labels:
        key, fr, fam = lab["key"], _FR_OVERRIDE.get(lab["key"], lab["fr"]), lab["family"]
        by_key[key] = (fr, fam)
        for form in (key, lab["fr"]):
            f = fold_text(form).replace("-", " ")
            if f in _AMBIGUOUS or f in STOPWORDS:
                continue
            words.setdefault(f, (key, fr, fam))
    for w, v in _HOUSE.items():
        words[w] = v
    return words, by_key


def _variants(tok: str) -> list[str]:
    """Singulier probable : butterflies -> butterfly, oiseaux -> oiseau, socks -> sock."""
    out = [tok]
    if tok.endswith("ies") and len(tok) > 4:
        out.append(tok[:-3] + "y")
    if tok.endswith("es") and len(tok) > 4:
        out.append(tok[:-2])
    if tok.endswith(("s", "x")) and len(tok) > 3:
        out.append(tok[:-1])
    return out


def _lookup(words: dict, tok: str):
    for v in _variants(tok):
        if v in words:
            return words[v]
    return None


def name_tags(name: str) -> list[AutoTag]:
    """Étiquettes déduites du nom seul."""
    words, _ = _vocab()
    raw = [fold_text(t) for t in _raw_tokens(name)]
    found: dict[str, AutoTag] = {}

    def add(fr: str, fam: str, conf: float, concept: str) -> None:
        found.setdefault(concept, AutoTag(fr, fam, SOURCE_NAME, conf))

    # Règle lettres : radical d'une seule lettre A-Z (« A.exp », « B alphabet aout »).
    sig = [t for t in raw if not t.isdigit()]
    if sig and len(sig[0]) == 1 and sig[0].isalpha() and sig[0].isascii():
        rest = sig[1:]
        if not rest or any(t in _LETTER_CONTEXT for t in rest):
            add(f"Lettre {sig[0].upper()}", FAMILY_LETTERS, CONF_LETTER, "letter-" + sig[0])

    toks = tokenize(name)
    i = 0
    while i < len(toks):
        if i + 1 < len(toks):                       # expressions de deux mots (santa claus, teddy bear)
            hit = _lookup(words, toks[i] + " " + toks[i + 1])
            if hit:
                add(hit[1], hit[2], CONF_NAME, hit[0])
                i += 2
                continue
        hit = _lookup(words, toks[i])
        if hit:
            add(hit[1], hit[2], CONF_NAME, hit[0])
        i += 1
    return list(found.values())


def vision_confidence(score: float) -> float:
    """Cosinus image/texte -> confiance [0.3 ; 0.85] (0,08 -> 0,40 ; 0,12 -> 0,60 ; 0,15 -> 0,75)."""
    return round(max(0.3, min(CONF_VISION_MAX, 0.40 + 5.0 * (float(score) - 0.08))), 3)


def suggest(name: str, vision_results: Iterable[Sequence] | None = None) -> list[AutoTag]:
    """Fusionne nom + vision. `vision_results` : `(key, fr, family, score)` (sortie de `vision.classify`).

    - nom et vision concordants (même étiquette) : source `auto_name`, confiance `CONF_BOTH` ;
    - dans une famille où le nom a déjà proposé une étiquette, une étiquette visuelle différente est écartée.
    """
    _, by_key = _vocab()
    out: dict[str, AutoTag] = {}
    name_fams = set()
    for t in name_tags(name):
        out[fold_text(t.name_fr)] = t
        name_fams.add(t.family)
    for res in vision_results or ():
        key, fr, fam, score = res[0], res[1], res[2], res[3]
        fr, fam = by_key.get(key, (fr, fam))
        k = fold_text(fr)
        if k in out:
            cur = out[k]
            if cur.source == SOURCE_NAME:
                out[k] = AutoTag(cur.name_fr, cur.family, SOURCE_NAME, max(CONF_BOTH, cur.confidence))
            continue
        if fam in name_fams:
            continue
        out[k] = AutoTag(fr, fam, SOURCE_VISION, vision_confidence(score))
    return sorted(out.values(), key=lambda t: (-t.confidence, t.name_fr))
