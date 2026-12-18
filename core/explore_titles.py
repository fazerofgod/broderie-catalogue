"""Explorer : titres de motifs lisibles (nettoyage des titres de sites, formats annoncés). Fonctions pures."""
from __future__ import annotations

import re

_JUNK = re.compile(
    r"(?<![\w])(?:recherche|search|r[ée]sultats?|results?|dessins?|free(?!\s+standing\s+lace)|gratuite?s?|files?|fichiers?|designs?|patterns?|motifs?(?:\s+de\s+broderie(?:\s+machine)?)?|"
    r"machine\s+embroidery|embroider(?:y|ies)|broderie(?:\s+machine)?|machine|digital|(?:instant\s+)?download|instant|"
    r"t[ée]l[ée]chargement|pes|dst|exp|jef|hus|vp3|xxx|vip|sew)(?![\w])", re.I)
_FUNC_WORDS = frozenset("de du des pour for of the le la les en à and et".split())    # mots-outils orphelins en bord de titre
_SEG_SEP = re.compile(r"\s+(?:\||–|—|::)\s+")
_SEG_HYPHEN = re.compile(r"\s+-\s+")
_DIM = r"\d+(?:[.,]\d+)?\s*(?:mm|cm|in(?:ch(?:es)?)?|[\"”″'])?"
_NOISE = re.compile(
    rf"{_DIM}\s*[x×]\s*{_DIM}(?![\w])|"                                 # 4x4, 5x7\", 100 x 150 mm
    r"\b\d+\s*(?:sizes?|tailles?|hoops?|formats?)\b|"                      # 3 Sizes
    r"#\w+|\b[A-Z]{2,}-\d{2,}\b|\b(?:item|ref|sku|n°|no\.?)\s*[:#]?\s*\d+\b|"   # codes produit
    r"[$€£]\s*\d[\d.,]*|\b\d[\d.,]*\s*(?:[$€£]|eur\b|usd\b|gbp\b)|"           # prix
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200d]", re.I)  # emojis
_BRACKETS = re.compile(r"[(\[][^()\[\]]*[)\]]")
MAX_TITLE = 60


_FORMAT_NAMES = {"ZIP", "SVG", "PDF", "PES", "DST", "EXP", "JEF", "HUS", "VP3", "XXX", "VIP", "SEW"}


def known_formats(info: str) -> tuple:
    """« SVG · 256 px » -> ("SVG",) ; info qui n'est pas un format (taille…) : ()."""
    f = info.split("·")[0].strip().upper()
    return (f,) if f in _FORMAT_NAMES else ()


def _clean_segment(seg: str) -> str:
    t = _BRACKETS.sub(lambda m: " " if _JUNK.search(m.group(0)) or _NOISE.search(m.group(0)) or re.search(r"\d", m.group(0))
                      else m.group(0), seg)
    t = _NOISE.sub(" ", t)
    junked = _JUNK.sub(" ", t)
    if junked != t:                                     # parasites retirés : « de Lapin », « results for X » perdent leur mot-outil
        w = junked.split()
        while w and w[0].lower().strip(" -–—:·,.") in _FUNC_WORDS:
            w.pop(0)
        while w and w[-1].lower().strip(" -–—:·,.") in _FUNC_WORDS:
            w.pop()
        junked = " ".join(w)
    t = junked
    t = re.sub(r"\(\s*\)|\[\s*\]", " ", t)
    t = re.sub(r"([-–—:,.!?*~+/·|])(?:\s*\1)+", r"\1", " ".join(t.split()))
    t = " ".join(t.split()).strip(" -|–—:·,.!?*~+/")
    letters = [c for c in t if c.isalpha()]
    if len(letters) > 3 and t == t.upper():             # TOUT EN CAPITALES -> Casse De Titre
        t = " ".join(w.capitalize() for w in t.split())
    return t


def clean_title(title: str) -> str:
    """Rend un titre de site lisible : premier segment utile (« A | Site »), sans codes produit, dimensions, prix, mots
    parasites ni emojis, ~60 caractères ; jamais vide (repli : l'original sans espaces superflus)."""
    orig = " ".join((title or "").split())
    segs = _SEG_SEP.split(orig)
    if len(segs) == 1 and _JUNK.search(orig):
        segs = _SEG_HYPHEN.split(orig)                    # « Rose - Motif de broderie » : tiret = séparateur seulement si parasite
    t = next((c for c in map(_clean_segment, segs) if c), "")
    if len(t) > MAX_TITLE:
        t = (t[:MAX_TITLE + 1].rsplit(" ", 1)[0] if " " in t[:MAX_TITLE + 1] else t[:MAX_TITLE]).strip(" -–—:·,.")
    return t or orig
