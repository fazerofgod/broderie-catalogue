"""Temps de broderie par motif : points équivalents, réglages, tri/filtre, affichage."""
import dataclasses

import pytest

from core import design_check as dc
from core.design_check import Timing, estimate_seconds, set_timing, timing_from, weighted_stitches
from tests.test_design_check import line, mk


@pytest.fixture(autouse=True)
def _default_timing():
    set_timing(Timing())
    yield
    set_timing(Timing())


class _S(dict):
    """Réglages minimaux : seule `get` est utilisée."""


def test_short_stitches_weight_one():
    d = mk(line(0, 0, 10, 0, step=1.0))
    assert weighted_stitches(d) == pytest.approx(d.stitch_count + dc.JUMP_WEIGHT * d.jump_count)


def test_long_stitches_weigh_more():
    d = mk([(0, 0), (5, 0), (10, 0)], [(0, 20), (10, 20), (20, 20)])
    expected = (1 + 2 * 1.3) + (1 + 2 * 1.6) + dc.JUMP_WEIGHT * d.jump_count
    assert weighted_stitches(d) == pytest.approx(expected)


def test_estimate_defaults_unchanged():
    assert estimate_seconds(12000, 0, 0) == 1200
    assert estimate_seconds(600, 2, 1) == 60 + 14 + 30


def test_estimate_custom_timing():
    assert estimate_seconds(1000, 1, 1, Timing(1000, 60, 10)) == 60 + 10 + 60


def test_set_timing_is_default():
    set_timing(Timing(300))
    assert estimate_seconds(300, 0, 0) == 60
    assert dc.current_timing().spm == 300


def test_timing_from_clamps():
    t = timing_from(_S(embroidery_speed_spm=0, embroidery_color_change_s=-5, embroidery_trim_s="x"))
    assert t == Timing(100, 0, 7)
    assert timing_from(_S(embroidery_speed_spm=9999)).spm == 1500
    assert timing_from(_S()) == Timing()
    assert timing_from(_S(embroidery_speed_spm=None, embroidery_trim_s=float("nan"))) == Timing()


def test_duration_sql_params_follow_timing():
    set_timing(Timing(1200, 20, 5))
    sql, args = dc.duration_sql("q")
    assert "q.weighted_stitches" in sql and "q.stitch_count" in sql
    assert args == [1200, 5, 20]


# --- catalogue -------------------------------------------------------------------------------------------------
from core.analyzer import ANALYZER_VERSION, Analyzer   # noqa: E402
from core.db import list_migrations, user_version      # noqa: E402
from core.repos import MotifRepo                       # noqa: E402
from tests.test_engine import index_all, write_design  # noqa: E402


def test_migration_020(db):
    c = db.connection()
    assert user_version(c) == len(list_migrations())
    assert "weighted_stitches" in [r[1] for r in c.execute("PRAGMA table_info(pattern)")]


def test_analyzer_stores_weighted(db, tmp_path):
    write_design(tmp_path / "s" / "a.pes", n=60)
    index_all(db, tmp_path / "s")
    r = db.connection().execute("SELECT id, stitch_count, weighted_stitches FROM pattern").fetchone()
    assert r["weighted_stitches"] is not None and r["weighted_stitches"] >= r["stitch_count"]
    assert MotifRepo(db).get(r["id"]).weighted_stitches == r["weighted_stitches"]


def test_analyzer_version_triggers_reanalysis(db, tmp_path):
    write_design(tmp_path / "s" / "a.pes", n=60)
    index_all(db, tmp_path / "s")
    assert ANALYZER_VERSION >= 2 and Analyzer(db).pending_count() == 0
    db.connection().execute("UPDATE pattern SET analyzed_version=1, weighted_stitches=NULL")
    assert Analyzer(db).pending_count() == 1
    Analyzer(db).run()
    assert db.connection().execute("SELECT weighted_stitches FROM pattern").fetchone()[0] is not None


# --- tri et filtre ---------------------------------------------------------------------------------------------
from core.models import Filtres   # noqa: E402


@pytest.fixture
def three(db, tmp_path):
    """a : 10 min, b : 30 min (équivalents), c : durée inconnue."""
    for n, name in enumerate("abc"):
        write_design(tmp_path / "s" / f"{name}.pes", n=60 + n)      # contenus distincts : pas de fusion
    index_all(db, tmp_path / "s")
    c = db.connection()
    c.execute("UPDATE pattern SET trim_count=0, color_changes=0")
    c.execute("UPDATE pattern SET stitch_count=6000, weighted_stitches=6000 WHERE title='a'")
    c.execute("UPDATE pattern SET stitch_count=6000, weighted_stitches=18000 WHERE title='b'")
    c.execute("UPDATE pattern SET stitch_count=NULL, weighted_stitches=NULL WHERE title='c'")
    return MotifRepo(db)


def titles(repo, tri="titre", desc=False, **kw):
    return [m.title for m in repo.query(Filtres(**kw), tri=tri, desc=desc)]


def test_sort_by_duration(three):
    assert titles(three, "duree") == ["a", "b", "c"]
    assert titles(three, "duree", desc=True) == ["b", "a", "c"]


def test_null_weighted_falls_back(three, db):
    db.connection().execute("UPDATE pattern SET weighted_stitches=NULL WHERE title='b'")
    db.connection().execute("UPDATE pattern SET stitch_count=3000, weighted_stitches=NULL WHERE title='a'")
    assert titles(three, "duree") == ["a", "b", "c"]      # a : 5 min, b : 10 min (stitch_count)


def test_filter_duration_rounded_edge(three, db):
    db.connection().execute("UPDATE pattern SET weighted_stitches=9050 WHERE title='a'")    # 905 s ≈ 15 min
    db.connection().execute("UPDATE pattern SET weighted_stitches=9400 WHERE title='b'")    # 940 s ≈ 16 min
    assert titles(three, duree_max_min=15) == ["a"]
    assert three.count(Filtres(duree_max_min=15)) == 1


def test_filter_over(three):
    assert titles(three, duree_min_min=20) == ["b"]
    assert titles(three, duree_min_min=60) == []
    assert "c" not in titles(three, duree_max_min=600)


def test_filter_follows_timing(three):
    assert titles(three, duree_max_min=15) == ["a"]
    set_timing(Timing(1200))
    assert titles(three, duree_max_min=15) == ["a", "b"]


# --- réglages ----------------------------------------------------------------------------------------------------
from core.settings import GLOBAL_KEYS                     # noqa: E402


def test_timing_keys_are_global():
    assert {"embroidery_speed_spm", "embroidery_color_change_s", "embroidery_trim_s"} <= GLOBAL_KEYS


def test_timing_options_writes_and_applies(qtbot, ctx):
    from ui.widgets.settings.machine import TimingOptions
    w = TimingOptions(ctx)
    qtbot.addWidget(w)
    assert (w.speed_spin.value(), w.change_spin.value(), w.trim_spin.value()) == (600, 30, 7)
    with qtbot.waitSignal(w.changed, timeout=1000):
        w.speed_spin.setValue(800)
    assert ctx.settings.get("embroidery_speed_spm") == 800
    assert dc.current_timing().spm == 800
    assert (w.speed_spin.minimum(), w.speed_spin.maximum()) == (100, 1500)
    assert (w.trim_spin.minimum(), w.trim_spin.maximum()) == (0, 600)


def test_timing_options_reset(qtbot, ctx):
    from ui.widgets.settings.machine import TimingOptions
    ctx.settings.set("embroidery_trim_s", 20)
    w = TimingOptions(ctx)
    qtbot.addWidget(w)
    assert w.trim_spin.value() == 20
    w.speed_spin.setValue(900)
    w.reset()
    assert (w.speed_spin.value(), w.change_spin.value(), w.trim_spin.value()) == (600, 30, 7)
    assert dc.current_timing() == Timing()


# --- affichage ---------------------------------------------------------------------------------------------------
from core.models import Motif   # noqa: E402


def _m(**kw):
    return Motif(id=1, sha256="", title="t", format="exp", **{"trim_count": 0, "color_changes": 0, **kw})


def test_duration_text():
    from ui.widgets.cards import duration_text
    assert duration_text(_m(stitch_count=27000)) == "≈ 45 min"
    assert duration_text(_m(stitch_count=27000, weighted_stitches=12000)) == "≈ 20 min"
    assert duration_text(_m(stitch_count=None)) == ""
    assert duration_text(_m(stitch_count=100, trim_count=None)) == ""


def test_review_uses_weighted():
    from tests.test_send_review import item
    from core.send_review import build_review
    rd = build_review(item(bytes([80, 0]) * 20))      # points de 8 mm : pondérés 1,6
    d = rd.design
    assert rd.seconds == estimate_seconds(weighted_stitches(d), d.trim_count, d.color_changes)
    assert rd.seconds > estimate_seconds(d.stitch_count, d.trim_count, d.color_changes) or rd.seconds == 0


def test_sheet_uses_weighted_and_timing(ctx, demo_corpus):
    from core import spools
    from core.analyzer import Analyzer
    from core.indexer import Indexer
    from ui import workshop_sheet as ws
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    m = next(x for x in MotifRepo(ctx.db).query(Filtres(inclure_illisibles=False), "titre", 0, 50)
             if x.format == "exp" and x.weighted_stitches)
    set_timing(Timing(300))
    d = ws.prepare_sheet(ctx.db, spools.get_store(), m.id)
    assert d.seconds == estimate_seconds(m.weighted_stitches, m.trim_count, m.color_changes)
    assert d.rows[0].seconds == round(d.rows[0].stitches * 60 / 300)


# --- interface : filtre et tri -------------------------------------------------------------------------------------
from tests.test_cards import cwin, lib, ok   # noqa: E402,F401  (fixtures de la fenêtre)


def test_state_duree_to_filtres(ctx):
    from ui.state import CatalogueState
    s = CatalogueState(ctx)
    assert s.duree == "" and s.build_filtres().duree_max_min is None and not s.has_filters
    s.set_duree("le30")
    assert s.build_filtres().duree_max_min == 30 and s.build_filtres().duree_min_min is None and s.has_filters
    s.set_duree("gt60")
    assert s.build_filtres().duree_min_min == 60 and s.build_filtres().duree_max_min is None
    s.clear_filters()
    assert s.duree == "" and s.build_filtres().duree_min_min is None


def test_filter_bar_duree_button_and_pill(qtbot, cwin):
    fb = cwin.filter_bar
    assert fb.duree_btn.isVisible() and not fb.duree_btn.isChecked()
    assert [a.text() for a in fb._duree_menu.actions()][0] == "Toutes les durées"
    fb._duree_actions["le30"].trigger()
    assert cwin.state.duree == "le30" and fb.duree_btn.isChecked()
    qtbot.waitUntil(ok(lambda: not cwin.state.query_pending), timeout=5000)
    assert "≤ 30 min" in fb._pill_key and "≤ 30 min" in fb.duree_btn.toolTip()
    fb.clear_all()
    assert cwin.state.duree == "" and not fb.duree_btn.isChecked() and fb._duree_actions[""].isChecked()


def test_sort_entry_present():
    from ui.widgets.view_menu import CRITERIA, criterion_label
    assert "duree" in CRITERIA and criterion_label("duree") == "Durée"


def card_actions(win) -> dict:
    """Cases « Afficher sur les cartes » du menu « Trier et afficher » (après son dernier titre de section)."""
    m = win.view_btn.view_menu
    m.aboutToShow.emit()
    acts = m.actions()
    start = next(i for i, a in enumerate(acts) if a.text() == "Afficher sur les cartes")
    return {a.text(): a for a in acts[start + 1:]}


def test_card_fields_in_view_menu_toggle_card_info(qtbot, cwin):
    assert cwin.view_btn.isVisible() and cwin._card_fields() == {"formats", "dims", "duree"}   # tout affiché par défaut
    rows = cwin.grid.motifs.rows
    rows[0] = dataclasses.replace(rows[0], stitch_count=6000, weighted_stitches=None)   # ≈ 10 min, sans attendre l'analyse
    acts = card_actions(cwin)
    assert set(acts) == {"Formats", "Dimensions", "Durée"} and all(a.isChecked() for a in acts.values())
    cell = cwin.grid.visualRect(cwin.grid.motifs.index(0, 0))
    text = cell.adjusted(0, cwin.grid.delegate.paper_rect(cell).bottom() - cell.top() + 1, 0, 0)   # sous la vignette : titre et badges

    def shot() -> bytes:                                                   # la vignette elle-même peut arriver entre deux prises
        img = cwin.grid.viewport().grab(text).toImage()                    # gardée en vie : constBits pointe dedans
        return bytes(img.constBits())

    full = shot()
    for label, key in (("Durée", "duree"), ("Formats", "formats")):
        acts[label].setChecked(False)
        assert key not in cwin._card_fields() and key not in cwin._ctx.settings.get("catalogue_card_fields")
        assert shot() != full                                              # la carte ne dessine plus ce champ
        acts[label].setChecked(True)
    assert shot() == full
    acts["Formats"].setChecked(False)                                     # sans badges, les dimensions ont la ligne
    no_badges = shot()
    acts["Dimensions"].setChecked(False)
    assert shot() != no_badges and cwin._card_fields() == {"duree"}
