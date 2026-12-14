"""Utilitaires de texte : repli casse/accents, échappement LIKE, normalisation des espaces."""
from __future__ import annotations

import re
import unicodedata

_SPACES = re.compile(r"\s+")


def fold_text(value: object) -> str:
    """Forme de comparaison : NFKD sans diacritiques, casefold (« Été » == « ete »)."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.casefold()


def fold_filename(value: object) -> str:
    """`fold_text` du dernier segment d'un chemin relatif POSIX."""
    return fold_text(str(value).rsplit("/", 1)[-1])


def escape_like(value: str, escape: str = "\\") -> str:
    """Échappe %, _ et le caractère d'échappement pour un LIKE ... ESCAPE '\\'."""
    return (value.replace(escape, escape + escape)
            .replace("%", escape + "%").replace("_", escape + "_"))


def normalize_spaces(value: str) -> str:
    """Espaces multiples (y compris insécables) réduits à un seul, bords retirés."""
    return _SPACES.sub(" ", value).strip()


def plural(n: int, one: str, many: str) -> str:
    """« 0 motif », « 1 motif », « 2 motifs » (français : zéro prend le singulier)."""
    return f"{n} {one if n in (0, 1) else many}"


def term_key(value: str) -> str:
    """Clé unique d'un nom de tag/famille (libellé, alias) : espaces normalisés puis `fold_text`."""
    return fold_text(normalize_spaces(value))
