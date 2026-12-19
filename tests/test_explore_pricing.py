"""Règle de prix unique de l'Explorer (filtre, badge de fiche, bookmarks)."""
from core.explore_sources.pricing import pricing


def test_pricing_rule():
    assert pricing("0", "paid") == "free"
    assert pricing("4,99 €", "free") == "paid"
    assert pricing("", "paid") == "paid"
    assert pricing("", "free") == "free"
    assert pricing("", "") == "free"          # site inconnu (retiré depuis)
