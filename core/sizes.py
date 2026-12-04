"""Tailles d'un même dessin (jetons de taille dans les noms), sans Qt ni base.

`parse_size(stem)` extrait le jeton de taille d'un nom de fichier ; `family_key(rel_path)` donne la
clé commune aux tailles d'un même dessin (dir_key + radical sans jeton de taille, jetons retirés aussi
des segments de dossier). Le regroupement lui-même (dimensions, cerceaux) est dans `core.grouping`.

Jetons reconnus : cerceaux en pouces (liste blanche, chiffres collés tolérés : `BB026X10` = `BB02` +
`6X10`), hauteur seule `h93mm`, taille réelle `52x83` (mm) ou `10 x 10` (avec espaces : cm), mots
`lg/sml/med/mini…` (spéculatif : le regroupement ne le confirme que si un frère porte un autre mot).
"""
from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass

from core.variants import dir_key, norm_name, stem_of

# Cerceaux en pouces (largeur, hauteur) ; la liste blanche est la seule source de jetons « pouces ».
HOOPS_IN: tuple[tuple[int, int], ...] = (
    (4, 4), (5, 5), (5, 7), (6, 6), (6, 10), (7, 12), (8, 8), (8, 10), (8, 12), (9, 9), (10, 10),
    (10, 16), (4, 8), (5, 12))
HOOP_LABELS = frozenset(f"{w}X{h}" for w, h in HOOPS_IN)
MM_PER_IN = 25.4

# Mots de taille (classe unique) -> forme normalisée, dans l'ordre croissant.
WORD_CANON = {"mini": "mini", "small": "small", "sml": "small", "med": "medium", "medium": "medium",
              "large": "large", "lg": "large"}
WORD_RANK = {"mini": 0, "small": 1, "medium": 2, "large": 3}
# Radicaux sans valeur d'identité : jamais de famille.
GENERIC = frozenset({"exp", "cis", "ith", "single", "triple", "a", "b", "c", "d", "1thread", "thread"})

KINDS = ("hoop_in", "mm", "h_mm", "word")
_SEP = " -_."


@dataclass(frozen=True)
class SizeInfo:
    stem_clean: str                  # nom normalisé sans jeton de taille (peut être vide)
    label: str | None = None         # « 5X7 », « 52x83 », « h93mm », « large »…
    w_mm: float | None = None        # taille nominale (cerceau, ou dimension annoncée)
    h_mm: float | None = None
    kind: str | None = None          # 'hoop_in' | 'mm' | 'h_mm' | 'word'


_INCH = re.compile(r"(?<![0-9])(\d+)[xX](\d+)(?![0-9])")          # sans espaces : cerceau ou mm
_SPACED = re.compile(r"(?<![0-9])(\d{1,3})\s+[xX]\s+(\d{1,3})(?![0-9])")   # « 10 x 10 » : cm
_HEIGHT = re.compile(r"(?<![A-Za-z0-9])[hH](\d{2,3})\s?mm(?![A-Za-z0-9])")
_WORD_TOKEN = re.compile(r"(?<![a-z])(mini|small|sml|medium|med|large|lg)(?![a-z])")
_WORD_GLUED = re.compile(r"(?<=[a-z0-9]{3})(small|sml|medium|med|large|lg|mini)$")


def hoop_mm(label: str) -> tuple[float, float]:
    w, h = label.upper().split("X")
    return int(w) * MM_PER_IN, int(h) * MM_PER_IN


def _hoop_span(text: str):
    """Premier jeton cerceau (liste blanche) : (début, fin, label). Le plus long suffixe de la partie
    gauche qui forme un cerceau connu gagne (`026X10` -> `6X10`, `015x7` -> `5x7`)."""
    for m in _INCH.finditer(text):
        left, right = m.group(1), m.group(2)
        for i in range(len(left)):
            cand = f"{left[i:]}X{right}"
            if cand in HOOP_LABELS:
                return m.start(1) + i, m.end(), cand
    return None


def _mm_span(text: str):
    """Taille réelle sans espaces `52x83` (2-3 chiffres, sans zéro initial, hors cerceau)."""
    for m in _INCH.finditer(text):
        left, right = m.group(1), m.group(2)
        if (2 <= len(left) <= 3 and 2 <= len(right) <= 3 and left[0] != "0" and right[0] != "0"
                and 20 <= int(left) <= 999 and 20 <= int(right) <= 999):
            return m.start(), m.end(), f"{int(left)}x{int(right)}", float(left), float(right)
    return None


def _cut(text: str, spans: list[tuple[int, int]]) -> str:
    """Retire les plages ; les deux côtés sont recollés par un espace (« 4X4FLOWER » -> « flower »)."""
    out, pos = [], 0
    for a, b in sorted(spans):
        out.append(text[pos:a].strip(_SEP))
        pos = b
    out.append(text[pos:].strip(_SEP))
    return " ".join(p for p in out if p)


def _norm_clean(text: str) -> str:
    return " ".join(norm_name(text).split()).strip(_SEP)


def _sizes_in(text: str):
    """(texte normalisé, plages à retirer, label, w, h, kind) pour jetons chiffrés ; kind None sinon."""
    t = norm_name(text)
    spans: list[tuple[int, int]] = []
    best: tuple | None = None
    hp = _hoop_span(t)
    if hp:
        spans.append((hp[0], hp[1]))
        best = (hp[2], *hoop_mm(hp[2]), "hoop_in")
    else:
        sp = _SPACED.search(t)
        mm = None if sp else _mm_span(t)
        if sp:
            spans.append(sp.span())
            a, b = float(sp.group(1)), float(sp.group(2))
            k = 10 if max(a, b) <= 40 else 1            # petits nombres : cm ; sinon mm
            best = (f"{int(a)}x{int(b)}", a * k, b * k, "mm")
        elif mm:
            spans.append((mm[0], mm[1]))
            best = (mm[2], mm[3], mm[4], "mm")
    for h in _HEIGHT.finditer(t):
        if any(h.start() < b and a < h.end() for a, b in spans):
            continue
        spans.append(h.span())
        if best is None:
            best = (f"h{int(h.group(1))}mm", None, float(h.group(1)), "h_mm")
    return t, spans, best


def strip_dir_sizes(segment: str) -> str:
    """Segment de dossier sans jeton de taille (pouces, mm, hauteur) ; jamais de mots (`LARGESANTA`)."""
    t, spans, best = _sizes_in(segment)
    return _cut(t, spans) if best else t


def parse_size(stem: str, words: bool = True) -> SizeInfo:
    """Jeton de taille d'un nom sans extension. `words=False` ignore les mots (spéculatifs)."""
    t, spans, best = _sizes_in(stem)
    if best:
        label, w, h, kind = best
        return SizeInfo(_cut(t, spans), label, w, h, kind)
    if words:
        m = _WORD_TOKEN.search(t) or _WORD_GLUED.search(t)
        if m:
            word = WORD_CANON[m.group(1)]
            return SizeInfo(_cut(t, [m.span(1)]), word, None, None, "word")
    return SizeInfo(_norm_clean(stem))


def is_generic(radical: str) -> bool:
    """Radical vide ou composé uniquement de mots génériques/chiffres (`cis`, `a`, `01`)."""
    toks = [x for x in re.split(r"[\s\-_.]+", radical) if x]
    return all(x in GENERIC or x.isdigit() for x in toks)


def family_key(rel_path: str, words: bool = False) -> str | None:
    """Clé commune aux tailles d'un même dessin : dossier (jetons de taille retirés) + radical.
    None si le radical est vide/générique. `words=True` retire aussi un mot de taille du radical."""
    info = parse_size(stem_of(rel_path), words=words)
    if is_generic(info.stem_clean):
        return None
    segs = [strip_dir_sizes(s) for s in posixpath.dirname(rel_path).split("/") if s]
    return f"{dir_key('/'.join(s for s in segs if s))}/{info.stem_clean}"
