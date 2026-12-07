"""Aperçu : éditeur de couleurs intégré, consommation de fil, cascade aux motifs similaires ; Propriétés : Fil ≈."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from core import spools
from core.repos.spool_map import SpoolMapRepo
from ui import dialogs
from ui.widgets import color_step as cs
from ui.widgets.preview_dialog import PreviewDialog

from tests.test_ui_properties_extras import env, ok  # noqa: F401  (fixture partagée)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)
    cs._LENGTHS.clear()


def open_colors(qtbot, env, title="trio_a"):
    ctx, state, pp, pid = env
    p = pid(title)
    dlg = PreviewDialog(ctx, ctx.thumb_store, state.motifs.get(p))
    qtbot.addWidget(dlg)
    assert dlg.show_colors()
    return ctx, dlg, p, pid


def uses(page):
    return [page.parts.item(i).data(cs.ROLE_USE) for i in range(page.parts.count())]


def test_switch_to_colors_and_back_in_same_dialog(qtbot, env):
    ctx, dlg, p, _ = open_colors(qtbot, env)
    tops = {w for w in QApplication.topLevelWidgets() if w.isVisible()}
    assert dlg.pages.currentWidget() is dlg.colors_host and dlg.colors_page.parts.count() == 2
    assert not dlg.colors_page.next_btn.isVisibleTo(dlg) or not dlg.colors_page.next_btn.isVisible()
    assert all(not w.isVisibleTo(dlg.colors_page) for w in (dlg.colors_page.cancel_btn, dlg.colors_page.prev_btn,
                                                           dlg.colors_page.skip_btn, dlg.colors_page.always_box))
    assert {w for w in QApplication.topLevelWidgets() if w.isVisible()} == tops     # pas de nouvelle fenêtre
    dlg.back_btn.click()
    assert dlg.pages.currentIndex() == 0


def test_assign_updates_consumption_text(qtbot, env):
    ctx, dlg, p, _ = open_colors(qtbot, env)
    page = dlg.colors_page
    qtbot.waitUntil(ok(lambda: all(uses(page))), timeout=5000)
    assert "restant inconnu" in uses(page)[0]
    sp = spools.get_store().add(rgb="#ff0000", name="Rouge", length_m=0.3)
    page.assign_spool(0, sp.id)
    assert "% du restant" in uses(page)[0] and "restant inconnu" in uses(page)[1]
    assert page.parts.item(0).data(cs.ROLE_LEVEL) in ("low", "short")
    assert SpoolMapRepo(ctx.db).get_assignments(p) == {0: sp.id}      # persisté pour l'envoi


def test_unknown_length_fallback(qtbot, env, monkeypatch):
    monkeypatch.setattr(cs, "thread_lengths", lambda path: {})
    ctx, dlg, p, _ = open_colors(qtbot, env)
    qtbot.waitUntil(ok(lambda: "longueur inconnue" in uses(dlg.colors_page)), timeout=5000)


def test_length_error_shows_unknown_but_is_not_cached(qtbot, env, monkeypatch):
    def boom(path):
        raise OSError("fichier verrouillé")
    monkeypatch.setattr(cs, "thread_lengths", boom)
    ctx, dlg, p, _ = open_colors(qtbot, env)
    qtbot.waitUntil(ok(lambda: "longueur inconnue" in uses(dlg.colors_page)), timeout=5000)
    assert cs._LENGTHS == {}                                  # échec passager : réessayé au prochain affichage


def test_spool_picker_filter(qtbot, env):
    ctx, dlg, p, _ = open_colors(qtbot, env)
    st = spools.get_store()
    a, b = st.add(rgb="#ff0000", name="Rouge vif", brand="Madeira"), st.add(rgb="#0000ff", name="Bleu", brand="Isacord")
    pk = dlg.colors_page.picker
    pk.refresh()
    pk.search.setText("isacord")
    ids = [r[0] for r in pk.rows() if r[0]]
    assert b.id in ids and a.id not in ids
    pk.search.setText("")
    assert a.id in [r[0] for r in pk.rows()]


def test_cascade_apply_and_undo(qtbot, env):
    ctx, dlg, p, pid = open_colors(qtbot, env)
    others = [pid("trio_b"), pid("trio_c")]
    repo = SpoolMapRepo(ctx.db)
    old = spools.get_store().add(rgb="#00ff00", name="Vert", length_m=50)
    repo.set_assignments(others[0], {1: old.id})
    sp = spools.get_store().add(rgb="#ff0000", name="Rouge", length_m=50)
    assert not dlg.cascade_bar.isVisibleTo(dlg)
    dlg.colors_page.assign_spool(0, sp.id)
    qtbot.waitUntil(ok(lambda: dlg.cascade_bar.isVisibleTo(dlg)), timeout=5000)
    assert "2 motifs similaires" in dlg.cascade_label.text()
    dlg.cascade_btn.click()
    assert dlg.pages.currentWidget() is dlg.cascade_page and dlg.cascade_list.count() == 2
    dlg.cascade_list.item(1).setCheckState(Qt.CheckState.Unchecked)       # décoche la seconde cible
    checked = dlg.cascade_list.item(0).data(Qt.ItemDataRole.UserRole)
    dlg.cascade_apply_btn.click()
    assert dlg.pages.currentWidget() is dlg.colors_host
    assert repo.get_assignments(checked) == {0: sp.id}
    assert "appliquées à 1 motif" in dlg.cascade_label.text() and dlg.cascade_btn.text() == "Annuler"
    dlg.cascade_btn.click()
    assert repo.get_assignments(others[0]) == {1: old.id} and repo.get_assignments(others[1]) == {}
    assert dlg.cascade_btn.text() == "Appliquer ces couleurs…"


def test_cascade_cancel_changes_nothing(qtbot, env):
    ctx, dlg, p, pid = open_colors(qtbot, env)
    sp = spools.get_store().add(rgb="#ff0000", name="Rouge", length_m=50)
    dlg.colors_page.assign_spool(0, sp.id)
    qtbot.waitUntil(ok(lambda: dlg.cascade_bar.isVisibleTo(dlg)), timeout=5000)
    dlg.cascade_btn.click()
    dlg.cascade_cancel_btn.click()
    assert dlg.pages.currentWidget() is dlg.colors_host
    assert SpoolMapRepo(ctx.db).get_assignments(pid("trio_b")) == {}


# --- Propriétés : Fil ≈ avec niveaux ---------------------------------------------------------------
def fill(env, rem, assign=True):
    ctx, state, pp, pid = env
    p = pid("deux")                                 # bloc 0 ≈ 1,2 m
    pp.show_selection([p])
    if assign:
        sp = spools.get_store().add(rgb="#ff0000", name=f"Rouge{rem}", length_m=rem) if rem is not None else \
            spools.get_store().add(rgb="#ff0000", name="RougeNone")
        SpoolMapRepo(ctx.db).set_assignment(p, state.motifs.colors(p)[0].idx, sp.id)
    key = (p, state.motifs.get(p).sha256)
    pp._thread_key = key
    pp._fill_thread(key, {c.idx: 1.2 for c in pp.colors})
    return pp.table.item(0, 2)


def test_fill_thread_levels(qtbot, env):
    it = fill(env, 1.0)                              # 120 % du restant
    assert it.text() == "⚠ 1,2 m" and "insuffisant" in it.toolTip() and "% du restant" in it.toolTip()
    it = fill(env, 2.0)                              # 60 % : faible
    assert it.text() == "⚠ 1,2 m" and "stock faible" in it.toolTip()
    it = fill(env, 100.0)                            # 1,2 % : sans alerte
    assert it.text() == "1,2 m" and "alerte" not in it.toolTip() and "insuffisant" not in it.toolTip()
    it = fill(env, None)                             # stock inconnu
    assert it.text() == "1,2 m" and "restant inconnu" in it.toolTip()
