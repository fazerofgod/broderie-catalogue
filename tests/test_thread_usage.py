"""core.thread_usage : niveaux de consommation de fil par couleur."""
from core import spools
from core import thread_usage as tu
from tests.helpers_send import make_pattern


def sp(id_="a", length=100.0, used=0.0):
    return spools.Spool(id_, length_m=length, used_m=used)


def test_thresholds_50_and_100():
    s = sp(length=10)                       # restant 10 m
    assert tu.usage_rows({0: 4.9}, {0: s}, [0])[0].level == tu.OK
    assert tu.usage_rows({1: 5.0}, {1: s}, [1])[0].level == tu.LOW
    assert tu.usage_rows({2: 10.0}, {2: s}, [2])[0].level == tu.SHORT
    r = tu.usage_rows({0: 1.42}, {0: sp(length=37.37)}, [0])[0]
    assert r.cm == 142 and r.text == "142 cm · 3,8 % du restant"


def test_unknown_stock_and_length():
    rows = tu.usage_rows({0: 1.42}, {0: sp(length=None)}, [0, 1])
    assert (rows[0].level, rows[0].pct, rows[0].text) == (tu.UNKNOWN_STOCK, None, "142 cm · restant inconnu")
    assert (rows[1].level, rows[1].cm, rows[1].text) == (tu.UNKNOWN_LEN, None, "longueur inconnue")
    assert tu.usage_rows({0: 1.0}, {}, [0])[0].level == tu.UNKNOWN_STOCK     # sans bobine


def test_level_follows_displayed_percentage():
    r = tu.usage_rows({0: 9.9996}, {0: sp(length=10)}, [0])[0]       # 99,996 % affiché « 100,0 % »
    assert r.text.endswith("100,0 % du restant") and r.level == tu.SHORT
    r = tu.usage_rows({0: 4.9996}, {0: sp(length=10)}, [0])[0]       # 49,996 % affiché « 50,0 % »
    assert r.text.endswith("50,0 % du restant") and r.level == tu.LOW


def test_shared_spool_is_cumulated():
    s = sp(length=10)
    a, b = tu.usage_rows({0: 3.0, 1: 3.0}, {0: s, 1: s}, [0, 1])
    assert a.level == b.level == tu.LOW and a.pct == b.pct == 60.0
    assert a.cm == 300 and a.text == "300 cm · 60,0 % du restant"


def test_remaining_zero_is_short():
    r = tu.usage_rows({0: 1.0}, {0: sp(length=10, used=10)}, [0])[0]
    assert r.level == tu.SHORT and r.pct is None


def test_thread_lengths_reads_file(tmp_path):
    make_pattern(tmp_path / "a.exp", 1)
    out = tu.thread_lengths(str(tmp_path / "a.exp"))
    assert out and all(v > 0 for v in out.values())
    assert tu.thread_lengths(str(tmp_path / "absent.exp")) == {}


def test_thread_lengths_scale(tmp_path):
    make_pattern(tmp_path / "a.exp", 1)
    base = tu.thread_lengths(str(tmp_path / "a.exp"))
    half = tu.thread_lengths(str(tmp_path / "a.exp"), 0.5)
    assert half.keys() == base.keys() and all(abs(half[k] - base[k] / 2) < 1e-9 for k in base)


def test_stock_notices_short_low_ok():
    s = sp("a", length=10)                  # restant 10 m
    by = {0: s, 1: sp("b", length=100), 2: sp("c", length=10)}
    rows = tu.usage_rows({0: 12.0, 1: 5.0, 2: 6.0}, by, [0, 1, 2])
    notes = tu.stock_notices(rows, by)
    assert len(notes) == 2                  # b (5 %) : aucune remarque
    assert notes[0].startswith("Fil insuffisant sur") and "1200 cm nécessaires, 1000 cm restants" in notes[0]
    assert notes[1].startswith("Fil juste sur") and "600 cm" in notes[1]
    assert tu.stock_notices(tu.usage_rows({}, by, [0]), by) == []


# --- estimation sans bobine attribuée -------------------------------------------------------------
def _store(tmp_path, *specs):
    st = spools.SpoolStore(tmp_path / "s.json")
    for rgb, length in specs:
        st.add(rgb=rgb, name=f"B{rgb:06X}", length_m=length, merge=False)
    return st


def test_all_notices_assigned_spool(tmp_path):
    st = _store(tmp_path)
    s = sp("a", length=1.0)
    out = tu.all_notices({0: 2.0}, {0: s}, {0: 0xFF0000}, st)
    assert len(out) == 1 and out[0].startswith("Fil insuffisant sur") and "peut-être" not in out[0]


def test_all_notices_estimates_nearest_spool(tmp_path):
    st = _store(tmp_path, (0xFF0000, 1.0), (0x0000FF, 100.0))
    out = tu.all_notices({0: 2.0}, {}, {0: 0xFE0000}, st)
    assert len(out) == 1 and "peut-être insuffisant" in out[0] and "(bobine la plus proche)" in out[0]
    assert "~200 cm nécessaires, 100 cm restants" in out[0]


def test_all_notices_no_false_positive(tmp_path):
    assert tu.all_notices({0: 2.0}, {}, {0: 0xFF0000}, _store(tmp_path)) == []                 # inventaire vide
    far = _store(tmp_path, (0x0000FF, 0.1))
    assert tu.all_notices({0: 2.0}, {}, {0: 0xFF0000}, far) == []                              # ΔE trop grand
    unknown = spools.SpoolStore(tmp_path / "u.json")
    unknown.add(rgb=0xFF0000, name="x", length_m=None, merge=False)
    assert tu.all_notices({0: 2.0}, {}, {0: 0xFF0000}, unknown) == []                          # stock inconnu


def test_all_notices_assigned_block_not_estimated(tmp_path):
    st = _store(tmp_path, (0xFF0000, 0.1))
    ok_spool = sp("a", length=100.0)
    assert tu.all_notices({0: 2.0}, {0: ok_spool}, {0: 0xFF0000}, st) == []
