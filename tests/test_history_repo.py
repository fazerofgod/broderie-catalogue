"""HistoryRepo : suppression, vidage (sans les envois en cours) et recherche (accents/casse, % et _ littéraux)."""
import pytest

from core.repos import HistoryRepo


@pytest.fixture
def hist(db):
    c = db.connection()
    c.execute("INSERT INTO pattern(id, sha256, title, format) VALUES(1,'a','Étoile du Nord','exp')")
    h = HistoryRepo(db)
    a = h.start(1, "a", "ETOILE.EXP", "simulation", True)
    h.finish(a, "ok")
    b = h.start(None, "b", "100%_pur.exp", "m", False)
    h.finish(b, "failed", "x")
    return h, a, b


def test_recent_filters_on_remote_name_and_pattern_title(hist):
    h, a, b = hist
    assert len(h.recent(30)) == 2
    assert [r.id for r in h.recent(30, "étoile")] == [a]
    assert [r.id for r in h.recent(30, "nord")] == [a]                  # titre du motif
    assert [r.id for r in h.recent(30, "100%_")] == [b]                 # % et _ littéraux
    assert h.recent(30, "%") == [h.get(b)] and h.recent(30, "zzz") == []


def test_delete_and_clear_keep_running(hist):
    h, a, b = hist
    run = h.start(None, "c", "EN_COURS.EXP", "m", False)
    h.delete(a)
    assert h.get(a) is None
    assert h.clear() == 1
    assert [r.id for r in h.recent(30)] == [run]
