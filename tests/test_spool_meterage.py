"""Métrage des bobines : lecture tolérante, consume, consumption_m, déduction à l'envoi, équivalents."""
import json
from types import SimpleNamespace

import pytest

from core import nuancier, spools
from core import transfer as t
from ui.send_service import SendService


def exp(*blocks):
    """EXP synthétique : chaque bloc = n points de 1 mm en x ; changement de couleur entre les blocs."""
    out = b""
    for i, n in enumerate(blocks):
        out += b"\x80\x01\x00\x00" * (i > 0) + bytes([10, 0]) * n
    return out


@pytest.fixture
def store(tmp_path):
    return spools.SpoolStore(tmp_path / "spools.json")


def test_old_json_without_meterage(tmp_path):
    p = tmp_path / "spools.json"
    p.write_text(json.dumps({"version": 1, "spools": [{"id": "a", "hex": "#112233", "brand": "X", "qty": 2}]}))
    s = spools.SpoolStore(p).get("a")
    assert (s.qty, s.length_m, s.used_m, s.remaining_m) == (2, None, 0.0, None)


def test_update_validates_and_remaining(store):
    s = store.add(rgb="#112233", brand="Autre", ref="1", qty=2, length_m=10)
    s = store.update(s.id, used_m=4, length_m=-5)
    assert s.length_m == 0.0 and s.used_m == 4
    s = store.update(s.id, length_m=10)
    assert s.remaining_m == 16


def test_prefill_length_from_nuancier(store):
    nuancier.install_default()
    assert store.add(rgb="#EAE8BF", brand="Madeira", ref="0101").length_m == 8


def test_consume_next_spool_floor_and_unknown_length(store):
    s = store.add(rgb="#112233", brand="Z", ref="1", qty=3, length_m=10)
    r = store.consume(s.id, 25)
    assert (r.qty, r.used_m) == (1, 5)
    r = store.consume(s.id, 20)                          # dernière bobine : plafonné
    assert (r.qty, r.used_m, r.remaining_m) == (1, 10, 0)
    u = store.add(rgb="#445566", brand="Z", ref="2", qty=2)
    r = store.consume(u.id, 7)
    assert (r.qty, r.used_m, r.remaining_m) == (2, 7, None)
    assert store.consume("inconnu", 1) is None


def test_consumption_m_only_assigned_block():
    r = spools.consumption_m(exp(100, 50), {0: "a"})
    assert list(r) == ["a"] and r["a"] == pytest.approx(0.099 * spools.THREAD_FACTOR, rel=0.02)
    assert spools.consumption_m(exp(100), None) == {}


def _service(store, plan, simulated):
    svc = SendService(SimpleNamespace(db=None))
    svc._plan, svc.simulated = plan, simulated
    return svc


def _item(data, sid):
    it = t.PlanItem(SimpleNamespace(pattern_id=1, sha256=""), data=data, kind="convert")
    it.spool_assignments = {0: sid}
    return it


def test_deduct_real_send_ok_only(store):
    s = store.add(rgb="#112233", brand="Z", ref="1", length_m=10, qty=2)
    ok_, skipped = _item(exp(1000), s.id), _item(exp(1000), s.id)
    rep = t.TransferReport(results=[t.TransferResult(None, "a", t.ST_OK), t.TransferResult(None, "b", t.ST_SKIPPED)])
    msg = _service(store, [ok_, skipped], False)._deduct(rep, store)
    assert msg.startswith("Fil déduit : Z 1 −") and "m" in msg
    assert store.get(s.id).used_m == pytest.approx(0.999 * 1.2, rel=0.01)   # le résultat ignoré n'est pas compté


def test_simulated_send_deducts_nothing(store, monkeypatch):
    s = store.add(rgb="#112233", brand="Z", ref="1", length_m=10)
    monkeypatch.setattr(spools, "get_store", lambda: store)
    svc = _service(store, [_item(exp(100), s.id)], True)
    svc._ctx.dongle = SimpleNamespace(resume=lambda: None)
    svc._running = True
    svc._on_result(t.TransferReport(simulated=True, results=[t.TransferResult(None, "a", t.ST_OK)]))
    assert store.get(s.id).used_m == 0 and svc.last_deduction == ""


def test_equivalents_dmc_for_madeira_color():
    nuancier.install_default()
    r = nuancier.equivalents(0xEAE8BF, exclude_brand="Madeira", k=1, max_de=10)
    assert r and all(b != "Madeira" for b, _, _ in r) and any(b.startswith("DMC") for b, _, _ in r)
    assert [d for *_, d in r] == sorted(d for *_, d in r)
