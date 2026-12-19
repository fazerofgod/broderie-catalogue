"""Sources de dessins de l'Explorer (icônes, cliparts, collections de musées) : registre central des adresses et
lecteurs, licences. Adresses vérifiées le 2026-12-19 (voir docs/superpowers/specs/2026-12-19-sources-dessins-design.md)."""
from __future__ import annotations

import re

LICENSE_TYPES = ("cc0", "public_domain", "attribution", "restricted", "unknown")


def license_type(text: str) -> str:
    """Famille d'une licence affichée : cc0 | public_domain | attribution | restricted | unknown. NC et ND restent
    « attribution » (choix de l'utilisateur : tout garder, licence affichée) ; seul « tous droits réservés » est restreint."""
    t = (text or "").lower()
    if re.search(r"\bcc0\b|cc-zero|creative commons zero", t):
        return "cc0"
    if re.search(r"public domain|domaine public|\bpd\b|pdm|unlicense", t):
        return "public_domain"
    if re.search(r"all rights reserved|tous droits réservés|copyrighted|non-free|fair use", t):
        return "restricted"
    if re.search(r"\bcc[ -]by|creative commons|\bmit\b|apache|\bbsd\b|\bisc\b|\bofl\b|\bgpl|\blgpl|mpl|pixabay", t):
        return "attribution"
    return "unknown"
