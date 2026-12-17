"""Fiche motif affichée par l'écran de la clé (POST /screen/info) : charge utile ASCII bornée (sans Qt)."""
from __future__ import annotations

import unicodedata

from core import spool_inf, spools
from core.color_parts import parts

MAX_COLORS, MAX_TITLE, MAX_BRAND, MAX_REF, MAX_NAME = 8, 24, 12, 10, 20
_SPECIAL = str.maketrans({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss", "ø": "o", "Ø": "O", "đ": "d",
                          "ł": "l", "Ł": "L", "–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
                          "€": "EUR", " ": " ", " ": " "})


def ascii_text(text, limit: int) -> str:
    """Texte translittéré en ASCII imprimable (accents retirés, reste inconnu -> « ? »), tronqué à `limit`."""
    s = unicodedata.normalize("NFKD", str(text or "").translate(_SPECIAL))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in " ".join(s.split()) if ch.isprintable())
    return s[:limit].strip()


def info_payload(title: str, design_or_path, assignments, store, scale: float = 1.0,
                 fallback_colors=None) -> dict:
    """{"title", "colors"} : au plus 8 couleurs dans l'ordre de couture. `assignments` : {bloc: id ou Spool} ;
    marque / référence / nom de la bobine attribuée, sinon `fallback_colors` (entrées de l'INF envoyé), sinon le dessin ; longueur = fil estimé (m)."""
    design = spool_inf._as_design(design_or_path)
    spool_by_block = {}
    for i, sp in (assignments or {}).items():
        sp = store.get(sp) if isinstance(sp, str) and store is not None else sp
        if sp is not None and not isinstance(sp, str):
            spool_by_block[i] = sp
    entries = spool_inf.entries_for(design, spool_by_block, fallback_colors)
    colors = []
    for p in parts(design)[:MAX_COLORS]:
        sp, e = spool_by_block.get(p.index), entries[p.index]
        rgb, brand, ref, name = (sp.rgb, sp.brand, sp.ref, sp.name) if sp is not None else (
            e.rgb, e.brand, e.ref, e.name)
        m = round(p.length_mm * scale / 1000 * spools.THREAD_FACTOR, 1)
        colors.append({"rgb": f"#{rgb & 0xFFFFFF:06X}", "brand": ascii_text(brand, MAX_BRAND),
                       "ref": ascii_text(ref, MAX_REF), "name": ascii_text(name, MAX_NAME),
                       "length_m": min(max(m, 0.0), 9999.0)})
    return {"title": ascii_text(title, MAX_TITLE), "colors": colors}
