"""Liste de courses : arrondis, à choisir, tri, CSV."""
import math

import pytest

from core import embroidery, shopping, spools
from core.repos import SpoolMapRepo
from tests.helpers_send import make_pattern
from tests.test_embroidery import add_pattern


def test_shopping_rows_and_csv(db, tmp_path):
    store = spools.SpoolStore(tmp_path / "sp.json")
    f = tmp_path / "s" / "a.exp"
    make_pattern(f, seed=2, n=200)
    pid = add_pattern(db, f, title="Rose")
    a = store.add(rgb="#112233", brand="Madeira", ref="1147", qty=1, length_m=0.3)
    store.update(a.id, used_m=0.1)                                      # restant 0,2 m
    SpoolMapRepo(db).set_assignments(pid, {0: a.id})                    # bloc 1 sans bobine
    need = embroidery.spool_needs(db, store, pid)[a.id]
    rows = shopping.shopping_list(db, store, [pid, pid])
    first, second = rows
    assert not first["to_choose"] and first["ref"] == "1147" and first["patterns"] == ["Rose"]
    assert first["needed_m"] == need and first["available_m"] == pytest.approx(0.2)
    assert first["missing_m"] == pytest.approx(need - 0.2)
    assert first["spools_to_buy"] == math.ceil(round((need - 0.2) / 0.3, 6)) >= 2
    assert second["to_choose"] and second["available_m"] is None and second["needed_m"] > 0
    csv = shopping.to_csv(rows)
    assert csv.startswith("﻿brand;ref;") and "Madeira;1147" in csv and ";oui;" in csv and "Rose" in csv


def test_enough_stock_sorted_last(db, tmp_path):
    store = spools.SpoolStore(tmp_path / "sp.json")
    f = tmp_path / "s" / "b.exp"
    make_pattern(f, seed=1, n=60)
    pid = add_pattern(db, f)
    a = store.add(rgb="#112233", brand="A", ref="1", qty=1, length_m=100)
    b = store.add(rgb="#445566", brand="B", ref="2", qty=1, length_m=0.01)
    SpoolMapRepo(db).set_assignments(pid, {0: a.id, 1: b.id})
    rows = shopping.shopping_list(db, store, [pid])
    assert [r["ref"] for r in rows] == ["2", "1"] and rows[1]["missing_m"] == 0 and rows[1]["spools_to_buy"] == 0
