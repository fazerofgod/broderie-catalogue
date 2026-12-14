"""Éditeur de tags : suggestions, clavier, création dans « Personnalisés », famille du dictionnaire."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from core import autotags
from core.repos.tag_families import TagFamilyRepo
from core.textutil import fold_text
from core.repos.terms import TAG_TERMS
from ui import dialogs
from ui.state import CatalogueState
from ui.widgets.properties import PropertiesPanel


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)


@pytest.fixture
def env(qtbot, ctx, demo_corpus):
    from core import grouping
    from core.analyzer import Analyzer
    from core.indexer import Indexer
    ctx.autotag.set_enabled(False)
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    state = CatalogueState(ctx)
    pp = PropertiesPanel(ctx, state)
    qtbot.addWidget(pp)
    pp.resize(360, 700)
    pp.show()
    pid = ctx.db.connection().execute("SELECT id FROM pattern WHERE lead_id IS NULL LIMIT 1").fetchone()[0]
    state.set_selection([pid])
    return pp, state, ctx, pid


def names(ed, text):
    return [r[1] for r in ed.suggestions(text)]


def test_accent_case_insensitive_and_dictionary_family(env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    fr = next(f for f, _fam in autotags.dictionary() if fold_text(f) == "etoile" or "étoile" in f.lower())
    assert fr in names(ed, fold_text(fr).upper())


def test_used_first_with_count_then_dictionary_then_create(env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    T = lambda i, n, c: type("T", (), {"id": i, "name": n, "count": c, "family_id": None})()
    ed.set_data([T(1, "Aa", 3), T(2, "Ab", 5), T(3, "Ad", 0)], [("Ac", "F")], {}, [])
    rows = ed.suggestions("a")
    assert [r[1] for r in rows] == ["Ab", "Aa", "Ad", "Ac", "a"]
    assert rows[0][0] == "Ab  (5)" and rows[-1][3] == "create"


def test_create_line_only_for_unknown(env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    assert ed.suggestions("qzxwv")[0][3] == "create"
    fr = autotags.dictionary()[0][0]
    assert all(r[3] != "create" for r in ed.suggestions(fr))


def test_enter_on_create_uses_personnalises(qtbot, env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    ed.setFocus()
    QTest.keyClicks(ed, "qzxwv")
    assert ed.popup.isVisible() and ed.popup.currentRow() == 0
    QTest.keyClick(ed, Qt.Key.Key_Return)
    tag = next(t for t in state.motifs.get(pid).tags if t.name == "qzxwv")
    assert TagFamilyRepo(ctx.db).get(tag.family_id).name == "Personnalisés"
    assert ed.text() == ""


def test_dictionary_choice_goes_in_its_family(env):
    pp, state, ctx, pid = env
    fr, fam = autotags.dictionary()[0]
    ed = pp.add_row_one[1]
    ed.chosen.emit(fr, fam)
    tag = next(t for t in state.motifs.get(pid).tags if t.name == fr)
    assert TagFamilyRepo(ctx.db).get(tag.family_id).name == fam


def test_backspace_on_empty_removes_last_manual(env):
    pp, state, ctx, pid = env
    assert pp.add_tag_text("Un") and pp.add_tag_text("Deux")
    ed = pp.add_row_one[1]
    ed.clear()
    QTest.keyClick(ed, Qt.Key.Key_Backspace)
    # « dernier » = dernière chip affichée (ordre alphabétique)
    assert {t.name for t in state.motifs.get(pid).tags} == {"Deux"}


def test_escape_closes_popup(qtbot, env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    QTest.keyClicks(ed, "qzx")
    assert ed.popup.isVisible()
    QTest.keyClick(ed, Qt.Key.Key_Escape)
    assert not ed.popup.isVisible() and ed.text() == "qzx"


def test_popup_is_opaque_below_the_field_with_fixed_rows_and_bounded_height(qtbot, env):
    """Régression : les lignes se superposaient sans fond (QSS global `QListWidget { background: transparent }`)."""
    from PySide6.QtWidgets import QApplication
    from ui.theme import tokens as tk
    from ui.theme.apply import apply_theme
    from ui.widgets.tag_editor import ROW_H, SHADOW_M, VISIBLE_ROWS
    pp, state, ctx, pid = env
    for t in (tk.JOUR, tk.NUIT):
        apply_theme(QApplication.instance(), t)
        ed = pp.add_row_one[1]
        ed.clear()
        ed.setFocus()
        ed.set_data([type("T", (), {"id": i, "name": f"Lettre {i}", "count": 66 - i, "family_id": None})()
                     for i in range(1, 30)], [], {}, [])
        QTest.keyClicks(ed, "lettre")
        pop = ed.popup
        assert pop.isVisible() and pop.count() == 13                       # 12 suggestions + « Créer »
        assert all(pop.item(i).sizeHint().height() == ROW_H for i in range(pop.count()))   # hauteur de ligne fixe
        assert pop.list.height() <= VISIBLE_ROWS * ROW_H + 2 * pop.list.frameWidth()        # lignes visibles bornées
        below = ed.mapToGlobal(ed.rect().bottomLeft()).y()
        assert pop.panel.mapToGlobal(pop.panel.rect().topLeft()).y() >= below           # s'ouvre vers le bas, sous le champ
        img = pop.grab().toImage()
        c = img.pixelColor(SHADOW_M + 2, img.height() // 2)                  # marge intérieure du panneau (hors lignes)
        assert c.alpha() == 255 and c.name() == tk.qcolor(t.right_b).name()               # fond opaque aux couleurs du thème
        sel = pop.list.visualItemRect(pop.item(0)).center()
        pc = img.pixelColor(pop.list.mapTo(pop, sel).x() + 60, pop.list.mapTo(pop, sel).y())
        assert pc.name() == tk.qcolor(t.selection).name()                                 # ligne courante lisible
        QTest.keyClick(ed, Qt.Key.Key_Escape)
        assert not pop.isVisible()
        ed.clearFocus()


def test_alias_suggestion_shows_existing_tag_without_create(env):
    pp, state, ctx, pid = env
    ed = pp.add_row_one[1]
    lapin = state.tags.ensure("Lapin")
    state.tags.set_aliases(lapin.id, ["bunny"])
    state.tags.assign(lapin.id, [pid])
    ed.set_data(state.tags.list(), [], {}, [], TAG_TERMS.all_terms(ctx.db.connection()))
    rows = ed.suggestions("bunny")
    assert [r[3] for r in rows] == ["used"]
    assert rows[0][0] == "Lapin  (1)  — alias : bunny" and rows[0][1] == "Lapin"
    assert ed.suggestions("lapin")[0][0] == "Lapin  (1)"            # trouvé par son libellé : pas d'indication
