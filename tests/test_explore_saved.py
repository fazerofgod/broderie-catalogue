"""Historique et cache d'Explorer (core.explore_saved) : record, history, purge, compatibilité, suppression."""
import json
import os
import time

from core import explore, explore_saved as es
from tests.test_explore_view import RES


def test_record_history_order_and_saved_flag(data_dir):
    es.record("un", [RES])
    time.sleep(0.01)
    es.record("deux", [RES])
    assert es.history() == ["deux", "un"]
    es.touch("un")
    assert es.history() == ["un", "deux"]
    es.set_saved("un", True)
    assert es.history() == ["deux"]
    es.record("un", [RES])                       # garde saved
    assert es.history() == ["deux"] and es.load("un")[0][0].key == RES.key
    es.set_saved("un", False)                    # retour à l'historique, cache gardé
    assert es.history() == ["un", "deux"] and es.load("un") is not None
    es.set_saved("absent", True)
    assert es.load("absent") is None


def test_purge_window_and_saved_kept(data_dir):
    es.record("vieux", [RES])
    es.record("garde", [RES], saved=True)
    es.record("neuf", [RES])
    future = time.time() + 8 * 86400
    assert set(es.purge(7, now=future)) == {"vieux", "garde", "neuf"} - {"garde"}
    assert es.load("vieux") is None and es.load("garde") is not None
    assert es.purge(7) == []


def test_old_entries_are_saved_with_mtime(data_dir):
    p = es._path("ancien")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"query": "ancien", "saved_at": 1.0, "results": [explore.result_to_dict(RES)]}), "utf-8")
    os.utime(p, (1000, 1000))
    assert es.history() == [] and es.purge(7, now=time.time()) == []
    assert es.load("ancien")[1] == 1000.0


def test_delete(data_dir):
    es.record("x", [RES], saved=True)
    es.delete_search_and_cache("x")
    es.delete_search_and_cache("x")
    assert es.load("x") is None
