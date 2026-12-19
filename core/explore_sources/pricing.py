"""Gratuit ou payant : seule règle de l'Explorer (filtre de prix, badge de fiche, sous-titre des bookmarks). Sans Qt."""
from __future__ import annotations

FREE, PAID = "free", "paid"


def pricing(price: str, site_type: str) -> str:
    """Prix normalisé (`norm_price` : « 0 » gratuit, « » inconnu) d'abord ; inconnu : type du site (inconnu : gratuit)."""
    if price == "0":
        return FREE
    if price:
        return PAID
    return PAID if site_type == PAID else FREE
