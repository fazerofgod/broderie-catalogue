"""Prix étrangers affichés en euros (taux BCE en cache) ; aucun accès réseau (FakeSession)."""
from __future__ import annotations

import json
import os
import time

from core import currency, explore
from tests.test_explore import FakeSession

ECB = b"""<?xml version="1.0" encoding="UTF-8"?><gesmes:Envelope><Cube><Cube time='2026-12-18'>
<Cube currency='USD' rate='1.0704'/><Cube currency='GBP' rate='0.83648'/><Cube currency='CAD' rate='1.5'/>
<Cube currency='BAD' rate='0'/></Cube></Cube></gesmes:Envelope>"""


def _seed(rates):
    currency._file().parent.mkdir(parents=True, exist_ok=True)
    currency._file().write_text(json.dumps({"rates": rates}))


def test_parse_ecb():
    assert currency.parse_ecb(ECB) == {"USD": 1.0704, "GBP": 0.83648, "CAD": 1.5}
    assert currency.parse_ecb(b"<html>maintenance</html>") == {}


def test_to_eur():
    _seed({"USD": 1.0704, "GBP": 0.8, "CAD": 1.5})
    assert currency.to_eur("$1.40") == "≈ 1,31 €"
    assert currency.to_eur("£4.00") == "≈ 5,00 €"
    assert currency.to_eur("3.00 CAD") == "≈ 2,00 €"
    for same in ("4,99 €", "0", "", "1.40", "2.00 JPY"):     # euro, gratuit, inconnu, sans devise, taux absent
        assert currency.to_eur(same) == same


def test_sans_taux_prix_inchange():
    assert currency.to_eur("$1.40") == "$1.40"
    assert currency.stale()


def test_refresh_ecrit_le_cache(monkeypatch):
    sess = FakeSession({"eurofxref-daily.xml": ECB})
    monkeypatch.setattr(explore, "_new_session", lambda: sess)
    assert currency.refresh() == {"USD": 1.0704, "GBP": 0.83648, "CAD": 1.5}
    assert not currency.stale() and currency.to_eur("$10.00") == "≈ 9,34 €"


def test_refresh_en_echec_garde_les_anciens_taux(monkeypatch):
    _seed({"USD": 2.0})
    old = time.time() - currency.MAX_AGE - 60
    os.utime(currency._file(), (old, old))
    monkeypatch.setattr(explore, "_new_session", lambda: FakeSession({}))              # 404
    assert currency.refresh() == {"USD": 2.0} and currency.to_eur("$4.00") == "≈ 2,00 €"
