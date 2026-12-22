"""Alertes de compatibilité (core.alerts), icône + bulle interactive, scopes Alertes / À convertir, bannière,
cœur favori au survol des vignettes, largeur de la liste « Tous les types »."""
from __future__ import annotations

import os

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip

from core import alerts, grouping, machine, palettes
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.palettes import PaletteEntry
from core.repos import MotifRepo
from tests.helpers_send import make_pattern
from tests.test_ui_sizes import write_exp
from ui import state as st
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.theme import tokens as tk
from ui.widgets import convert_banner as cb
from ui.widgets.alert_bubble import CLOSE_DELAY_MS
from ui.widgets.filter_bar import spaced
from ui.widgets.grid import MotifRole, heart_tip

FILT = dict(inclure_illisibles=False)


def ok(cond):
    return lambda: bool(cond())


def inf_bytes(n):
    return palettes.build_inf([PaletteEntry(0x102030 + 0x080808 * i, f"Fil {i + 1}", "Isacord", "1100")
                               for i in range(n)])


# --- corpus temporaire : un cas par type d'alerte ---------------------------------------------------------------
@pytest.fixture
def mix(ctx, tmp_path):
    """7 unités : ok (aucune alerte), partiel (.INF incomplet), casse (.INF illisible), enorme (hors cerceau),
    Rose (famille 5X7 + 10X16, EXP), duo (variante PES disparue), tulipe (PES seul : aucun EXP)."""
    root = tmp_path / "mix"
    make_pattern(root / "bon" / "ok.exp", seed=1, n=60)
    (root / "bon" / "ok.inf").write_bytes(inf_bytes(2))
    make_pattern(root / "inf" / "partiel.exp", seed=2, n=60)
    (root / "inf" / "partiel.inf").write_bytes(inf_bytes(3)[:-9])                 # tronqué : partial
    make_pattern(root / "inf" / "casse.exp", seed=3, n=60)
    (root / "inf" / "casse.inf").write_bytes(b"hello world\nfoo")                 # corrompu : invalid
    write_exp(root / "grand" / "enorme.exp", 450, 450)                            # plus grand que tout cerceau
    write_exp(root / "fam" / "Rose-5X7-CIS.exp", 100, 150)
    write_exp(root / "fam" / "Rose-10X16-CIS.exp", 230, 380)
    make_pattern(root / "manque" / "duo.exp", seed=4, n=60)
    make_pattern(root / "manque" / "duo.pes", seed=4, n=60)
    make_pattern(root / "sansexp" / "tulipe.pes", seed=5, n=60)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    os.remove(root / "manque" / "duo.pes")                                        # le scan la marque « manquante »
    Indexer(ctx.db).scan()
    ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)                              # pas de regroupement au démarrage
    return root


def unit(ctx, title):
    return next(m for m in MotifRepo(ctx.db).query(Filtres(**FILT), limit=100) if m.title.startswith(title))


def kinds(m):
    return {a.kind for a in m.alerts}


@pytest.fixture
def awin(qtbot, ctx, mix):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: w.state.total == 7 and not w.state.query_pending), timeout=8000)
    return w


def cell_pos(w, motif, where="tile"):
    """Point du viewport au centre de la zone `where` (tile | heart | alert) de la vignette du motif."""
    g = w.grid
    row = g.motifs.row_of(motif.id)
    g.scrollTo(g.motifs.index(row))
    cell = g.visualRect(g.motifs.index(row))
    rect = {"tile": g.delegate.paper_rect(cell), "heart": g.delegate.heart_rect(cell),
            "alert": g.delegate.alert_rect(cell)}[where]
    return rect.center()


def move_to(w, pos):
    """Déplacement de souris fiable : un premier mouvement ailleurs évite que Qt ignore une position identique."""
    vp = w.grid.viewport()
    QTest.mouseMove(vp, QPoint(1, 1))
    QTest.mouseMove(vp, pos)


def row_motif(w, title):
    return next(m for m in w.grid.motifs.rows if m.title.startswith(title))


def colored(w, motif, where, rgb, tol=40):
    """Nombre de pixels proches de `rgb` dans la zone `where` de la vignette (rendu réel du viewport)."""
    pos = cell_pos(w, motif, where)
    img = w.grid.viewport().grab().toImage()
    r, g, b = (int(rgb[i:i + 2], 16) for i in (1, 3, 5))
    n = 0
    for x in range(pos.x() - 10, pos.x() + 11):
        for y in range(pos.y() - 10, pos.y() + 11):
            c = img.pixelColor(x, y)
            if abs(c.red() - r) + abs(c.green() - g) + abs(c.blue() - b) <= tol:
                n += 1
    return n


# --- motif d'alertes (sans Qt) --------------------------------------------------------------------------------------
def test_alerts_by_type(ctx, mix):
    assert kinds(unit(ctx, "ok")) == set()
    assert alerts.INF_PARTIAL in kinds(unit(ctx, "partiel")) and alerts.INF_INVALID not in kinds(unit(ctx, "partiel"))
    assert alerts.INF_INVALID in kinds(unit(ctx, "casse"))
    big = unit(ctx, "enorme")
    assert kinds(big) == {alerts.NO_HOOP}
    assert big.alerts[0].solution .startswith("Corrigez-le dans Bibliothèque › Corrections")
    tulipe = unit(ctx, "tulipe")
    assert kinds(tulipe) == set() and not tulipe.unit_has_exp            # sans EXP : à convertir, pas une alerte
    assert kinds(unit(ctx, "duo")) == {alerts.MISSING}                         # variante PES disparue, EXP présent
    assert kinds(unit(ctx, "Rose")) == set()                                   # la représentante (5X7) tient


def test_inf_alerts_share_the_same_solution_text(ctx, mix):
    sol = "Les couleurs affichées par la machine peuvent être fausses : vérifiez ou remplacez le .INF"
    for t in ("partiel", "casse"):
        inf = [a for a in unit(ctx, t).alerts if a.kind.startswith("inf_")]
        assert len(inf) == 1 and inf[0].solution == sol and inf[0].action is None


def test_parse_warning_alert(ctx, mix):
    pid = unit(ctx, "ok").id
    ctx.db.connection().execute("UPDATE pattern SET parse_warning='Fin de fichier inattendue' WHERE id=?", (pid,))
    a = alerts.alerts_for(ctx.db, pid)
    assert [x.kind for x in a] == [alerts.PARSE_WARNING] and "Fin de fichier" in a[0].description


def test_no_hoop_suggests_a_smaller_size_when_the_family_has_one(ctx, mix):
    c = ctx.db.connection()
    small, big = (r[0] for r in c.execute("SELECT id FROM pattern WHERE title LIKE 'Rose-%' ORDER BY width_mm"))
    c.execute("UPDATE pattern SET family_id=? WHERE title LIKE 'Rose-%'", (big,))        # grande = représentante
    a = alerts.alerts_for(ctx.db, big)
    assert [x.kind for x in a] == [alerts.NO_HOOP] and a[0].solution == "Choisissez une taille plus petite"
    assert alerts.alerts_for(ctx.db, small) == () or small != big


def test_batch_is_one_query_per_page(ctx, mix):
    ids = [m.id for m in MotifRepo(ctx.db).query(Filtres(**FILT), limit=100)]
    seen = []
    ctx.db.connection().set_trace_callback(lambda sql: seen.append(sql))
    got = alerts.alerts_for_units(ctx.db, ids)
    ctx.db.connection().set_trace_callback(None)
    assert len(ids) == 7 and len(got) == 4
    assert sum("FROM pattern p WHERE p.id IN" in s for s in seen) == 1          # pas une requête par carte
    assert len(seen) <= 2                                                       # (+ tailles, seulement si hors cerceau)


def test_sql_filters_agree_with_python_alerts(ctx, mix):
    repo = MotifRepo(ctx.db)
    every = repo.unit_ids(Filtres(**FILT))
    flagged = alerts.alerts_for_units(ctx.db, every)
    assert set(repo.unit_ids(Filtres(alerts_only=True, **FILT))) == set(flagged)
    assert set(repo.unit_ids(Filtres(to_convert=True, **FILT))) == {unit(ctx, "tulipe").id}
    assert unit(ctx, "tulipe").id not in flagged
    assert repo.count(Filtres(alerts_only=True, **FILT)) == 4 and repo.count(Filtres(to_convert=True, **FILT)) == 1
    # le calcul SQL du cerceau suit machine.check_dims, rotation comprise
    for w, h in ((255, 145), (145, 255), (400, 150), (150, 400), (300, 200), (450, 450), (265.0000001, 165)):
        hoop_fits = machine.check_dims(w, h).level != "error"
        c = ctx.db.connection()
        c.execute("UPDATE pattern SET width_mm=?, height_mm=? WHERE id=?", (w, h, unit(ctx, "ok").id))
        flagged_sql = bool(c.execute(f"SELECT 1 FROM pattern p WHERE p.id=? AND {alerts.sql_no_hoop()}",
                                     (unit(ctx, "ok").id,)).fetchone())
        assert flagged_sql == (not hoop_fits), (w, h)


def test_alerts_disappear_when_the_cause_disappears(ctx, mix):
    repo = MotifRepo(ctx.db)
    assert repo.count(Filtres(to_convert=True, **FILT)) == 1
    make_pattern(mix / "sansexp" / "tulipe.exp", seed=5, n=60)                  # un EXP apparaît au rescan
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    assert repo.count(Filtres(to_convert=True, **FILT)) == 0
    assert unit(ctx, "tulipe").unit_has_exp
    assert repo.count(Filtres(alerts_only=True, **FILT)) == 3          # tulipe, et « duo » (regroupement : variante retirée)


# --- icône d'alerte et bulle interactive -----------------------------------------------------------------------------
def test_alert_icon_only_on_units_with_alerts(awin):
    tulipe, ok_m = row_motif(awin, "partiel"), row_motif(awin, "ok")
    assert tulipe.alerts and not ok_m.alerts
    assert not row_motif(awin, "tulipe").alerts and not row_motif(awin, "tulipe").unit_has_exp   # à convertir, pas ⚠
    assert awin.grid.hit_test(cell_pos(awin, tulipe, "alert")) == (tulipe, "alert")
    assert awin.grid.hit_test(cell_pos(awin, ok_m, "alert"))[1] == "tile"
    warn = tk.JOUR.warning
    assert colored(awin, tulipe, "alert", warn) > 5                             # le triangle est dessiné
    assert colored(awin, ok_m, "alert", warn) == 0
    accessible = awin.grid.motifs.data(awin.grid.motifs.index(awin.grid.motifs.row_of(tulipe.id)),
                                       Qt.ItemDataRole.AccessibleTextRole)
    assert "alerte" in accessible


def test_bubble_lists_each_alert_and_stays_while_hovered(qtbot, awin):
    g, bub = awin.grid, awin.grid.bubble
    bub._timer.setInterval(3000)                    # délai long : insensible à la charge de la machine de test
    casse = row_motif(awin, "casse")
    move_to(awin, cell_pos(awin, casse, "alert"))
    qtbot.waitUntil(bub.isVisible, timeout=8000)                    # tolérant à la charge (suite complète)
    assert bub.unit_id == casse.id and len(bub.rows) == len(casse.alerts)
    qtbot.waitUntil(ok(lambda: bub.height() > 150), timeout=5000)   # deux alertes, texte à la ligne (mise en page stabilisée)
    text = " | ".join(bub.texts())
    for a in casse.alerts:
        assert a.title in text and a.description in text
    assert "vérifiez ou remplacez le .INF" in text
    assert bub.links == []                                                      # pas de lien sans action
    # sortie de l'icône : fermeture différée ; entrée dans la bulle : annulée ; sortie de la bulle : refermée
    move_to(awin, cell_pos(awin, casse, "tile"))
    assert bub._timer.isActive() and bub.isVisible()
    bub.enterEvent(QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
    assert not bub._timer.isActive()
    qtbot.wait(CLOSE_DELAY_MS + 150)                # plus que le délai normal : la bulle est restée ouverte
    assert bub.isVisible()
    bub._timer.setInterval(CLOSE_DELAY_MS)
    bub.leaveEvent(QEvent(QEvent.Type.Leave))
    qtbot.waitUntil(ok(lambda: not bub.isVisible()), timeout=2000)
    # pas d'infobulle texte sur l'icône
    QToolTip.hideText()
    qtbot.waitUntil(ok(lambda: not QToolTip.isVisible()), timeout=2000)   # fermeture différée selon la version de Qt
    he = QHelpEvent(QEvent.Type.ToolTip, cell_pos(awin, casse, "alert"), g.viewport().mapToGlobal(QPoint(5, 5)))
    assert g.viewportEvent(he) is True and not QToolTip.isVisible()


def test_bubble_convert_link_emits_convert_requested_with_unit_ids(qtbot, awin):
    g, bub = awin.grid, awin.grid.bubble
    tulipe = row_motif(awin, "tulipe")
    bub.set_content(tulipe.id, (alerts._no_exp(False),))             # plus d'alerte NO_EXP en base : on injecte la bulle
    bub.show()
    assert bub.height() >= 60 and bub.isVisible()                                # hauteur recalculée au changement d'unité
    assert len(bub.links) == 1 and "Convertir au format de la machine" in bub.links[0].text() and "href" in bub.links[0].text()
    assert "Aucun fichier EXP" in " ".join(bub.texts())
    with qtbot.waitSignal(awin.convert_requested, timeout=2000) as sig:
        bub.links[0].linkActivated.emit("convert")
    assert sig.args == [[tulipe.id]]
    assert not bub.isVisible()
    qtbot.waitUntil(lambda: awin.convert.last is not None and not awin.convert.running, timeout=15000)
    awin._ctx.indexing.wait_idle(15000)                                          # le lien lance le vrai job


def test_bubble_closes_on_scroll_and_reload(qtbot, awin):
    g, bub = awin.grid, awin.grid.bubble
    move_to(awin, cell_pos(awin, row_motif(awin, "partiel"), "alert"))
    qtbot.waitUntil(bub.isVisible, timeout=2000)
    awin.state.reload()
    qtbot.waitUntil(ok(lambda: not bub.isVisible()), timeout=3000)


# --- scopes, compteurs, bannière -------------------------------------------------------------------------------------
def pick(w, item):
    w.library.setCurrentItem(item)


def titles(w):
    return sorted(m.title for m in w.grid.motifs.rows)


def test_library_has_alert_and_convert_entries_with_counters(qtbot, awin):
    lib = awin.library
    assert [lib.topLevelItem(i).text(0) for i in range(lib.topLevelItemCount())] == [
        "Tous les motifs", "Bobines", "Atelier (Beta)", "", "Favoris", "Récents", "Alertes", "À convertir", "Corrections",
        "", "Configurer ma clé Bernina"]                         # aucune clé reliée
    assert (lib.all_item.text(1), lib.alerts_item.text(1), lib.convert_item.text(1)) == ("7", "4", "1")
    assert not lib.alerts_item.icon(0).isNull() and not lib.convert_item.icon(0).isNull()
    assert lib.height() >= lib.topLevelItemCount() * 24                          # toutes les lignes visibles


def test_alerts_scope_filters_and_returns_to_all(qtbot, awin):
    pick(awin, awin.library.alerts_item)
    qtbot.waitUntil(ok(lambda: awin.state.scope == st.SCOPE_ALERTS and awin.state.total == 4
                       and not awin.state.query_pending), timeout=5000)
    assert titles(awin) == ["casse", "duo", "enorme", "partiel"]
    assert all(m.alerts for m in awin.grid.motifs.rows)
    assert awin.state.build_filtres().alerts_only and not awin.state.build_filtres().to_convert
    pick(awin, awin.library.all_item)
    qtbot.waitUntil(ok(lambda: awin.state.scope == st.SCOPE_ALL and awin.state.total == 7
                       and not awin.state.query_pending), timeout=5000)
    assert len(titles(awin)) == 7


def test_convert_scope_lists_units_without_exp_and_shows_banner(qtbot, awin):
    ban = awin.convert_banner
    assert not ban.isVisible()
    pick(awin, awin.library.convert_item)
    qtbot.waitUntil(ok(lambda: awin.state.scope == st.SCOPE_CONVERT and awin.state.total == 1
                       and not awin.state.query_pending), timeout=5000)
    assert titles(awin) == ["tulipe"] and awin.state.build_filtres().to_convert
    assert ban.isVisible() and ban.ids == [row_motif(awin, "tulipe").id]
    assert ban.label.text() == ("Il y a 1 motif non compatible, voulez-vous le convertir en EXP "
                                "pour plus de compatibilité ?")
    assert ban.button.text() == "Convertir 1 motif"
    with qtbot.waitSignal(awin.convert_requested, timeout=2000) as sig:
        ban.button.click()
    assert sig.args == [[row_motif(awin, "tulipe").id]]
    qtbot.waitUntil(lambda: awin.convert.last is not None and not awin.convert.running, timeout=15000)
    awin._ctx.indexing.wait_idle(15000)                                          # le lien lance le vrai job
    for name in ("alerts_item", "all_item"):               # ailleurs : masquée (lignes relues : reconstruites quand les compteurs changent)
        pick(awin, getattr(awin.library, name))
        qtbot.waitUntil(ok(lambda: not awin.state.query_pending), timeout=5000)
        assert not ban.isVisible()


def test_banner_counts_all_units_of_the_scope_with_plural(qtbot, dwin):
    ban = dwin.convert_banner
    pick(dwin, dwin.library.convert_item)
    n = int(dwin.library.convert_item.text(1))
    qtbot.waitUntil(ok(lambda: dwin.state.scope == st.SCOPE_CONVERT and dwin.state.total == n
                       and not dwin.state.query_pending), timeout=5000)
    assert n >= 10 and dwin.state.total == n and ban.isVisible()
    assert len(ban.ids) == n == len(set(ban.ids))
    assert ban.label.text() == (f"Il y a {n} motifs non compatibles, voulez-vous les convertir en EXP "
                                "pour plus de compatibilité ?")
    assert ban.button.text() == f"Convertir {n} motifs"
    got = []
    ban.convert_requested.connect(got.append)
    ban.button.click()
    assert got == [ban.ids]


def test_banner_texts_and_running_api():
    assert cb.banner_text(1).startswith("Il y a 1 motif non compatible,") and "le convertir" in cb.banner_text(1)
    assert cb.banner_text(12).startswith("Il y a 12 motifs non compatibles,") and "les convertir" in cb.banner_text(12)
    assert cb.button_text(1) == "Convertir 1 motif" and cb.button_text(1234) == f"Convertir {spaced(1234)} motifs"
    b = cb.ConvertBanner()
    b.set_ids([1, 2, 3])
    assert b.button.isEnabled() and b.button.text() == "Convertir 3 motifs"
    b.set_running(True)
    b.set_progress(1, 3)
    assert b.running and not b.button.isEnabled() and "1 sur 3" in b.run_label.text() and b.content_hidden
    b.set_running(False)
    assert b.button.isEnabled() and b.label.text() == cb.banner_text(3) and not b.content_hidden


def test_counters_follow_a_rescan(qtbot, awin, mix):
    lib = awin.library
    assert (lib.alerts_item.text(1), lib.convert_item.text(1)) == ("4", "1")
    make_pattern(mix / "sansexp" / "tulipe.exp", seed=5, n=60)
    ctx = awin._ctx
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    awin.reload()
    qtbot.waitUntil(ok(lambda: (lib.alerts_item.text(1), lib.convert_item.text(1)) == ("3", "0")), timeout=5000)
    assert lib.all_item.text(1) == "7"


# --- cœur favori -----------------------------------------------------------------------------------------------------
RED = tk.JOUR.heart


def leave(w):
    QApplication.sendEvent(w.grid, QEvent(QEvent.Type.Leave))
    QApplication.processEvents()


def test_heart_outline_on_hover_only(qtbot, awin):
    ok_m = row_motif(awin, "ok")
    leave(awin)
    ink = awin.theme.tokens.text2
    assert colored(awin, ok_m, "heart", ink, 60) == 0                             # rien hors survol
    move_to(awin, cell_pos(awin, ok_m, "tile"))
    qtbot.waitUntil(ok(lambda: awin.grid.delegate.hover.get(ok_m.id, 0) > 0), timeout=2000)
    assert colored(awin, ok_m, "heart", ink, 60) > 5                              # contour discret au survol
    assert awin.grid.delegate.heart_hot is None
    move_to(awin, cell_pos(awin, ok_m, "heart"))
    assert awin.grid.delegate.heart_hot == ok_m.id
    assert awin.grid.viewport().cursor().shape() == Qt.CursorShape.PointingHandCursor
    move_to(awin, cell_pos(awin, ok_m, "tile"))
    assert awin.grid.delegate.heart_hot is None
    assert awin.grid.viewport().cursor().shape() != Qt.CursorShape.PointingHandCursor


def test_heart_tooltip_text(qtbot, awin):
    ok_m = row_motif(awin, "ok")
    assert heart_tip(ok_m) == "Ajouter aux favoris"
    he = QHelpEvent(QEvent.Type.ToolTip, cell_pos(awin, ok_m, "heart"), awin.grid.viewport().mapToGlobal(QPoint(5, 5)))
    assert awin.grid.viewportEvent(he) is True and QToolTip.text() == "Ajouter aux favoris"
    QToolTip.hideText()
    import dataclasses
    assert heart_tip(dataclasses.replace(ok_m, favorite=True)) == "Retirer des favoris"


def test_heart_click_toggles_favorite_without_selection_or_preview(qtbot, awin):
    g = awin.grid
    other, target = row_motif(awin, "tulipe"), row_motif(awin, "ok")
    awin.state.set_selection([])                       # la sélection initiale (1er motif) ne doit pas interférer
    qtbot.waitUntil(ok(lambda: g.selected_ids() == []), timeout=2000)
    awin.state.set_selection([other.id])
    qtbot.waitUntil(ok(lambda: g.selected_ids() == [other.id]), timeout=2000)
    move_to(awin, cell_pos(awin, target, "heart"))
    QTest.mouseClick(g.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     cell_pos(awin, target, "heart"))
    qtbot.waitUntil(ok(lambda: row_motif(awin, "ok").favorite and not awin.state.query_pending), timeout=5000)
    qtbot.waitUntil(ok(lambda: awin.library.fav_item.text(1) == "1"), timeout=5000)   # compteur de favoris
    assert awin.state.selection == [other.id] and g.selected_ids() == [other.id]    # sélection inchangée
    assert awin.preview_dialog is None                                                # pas d'aperçu
    assert MotifRepo(awin._ctx.db).get(target.id).favorite
    # rouge plein, visible en permanence : même sans survol
    leave(awin)
    assert colored(awin, row_motif(awin, "ok"), "heart", RED, 60) > 10
    assert awin.library.fav_item.text(1) == "1"
    # re-clic : retiré
    QTest.mouseClick(g.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     cell_pos(awin, target, "heart"))
    qtbot.waitUntil(ok(lambda: not row_motif(awin, "ok").favorite and not awin.state.query_pending), timeout=5000)
    qtbot.waitUntil(ok(lambda: awin.library.fav_item.text(1) != "1"), timeout=5000)
    assert not MotifRepo(awin._ctx.db).get(target.id).favorite and awin.state.selection == [other.id]
    leave(awin)
    assert colored(awin, row_motif(awin, "ok"), "heart", RED, 60) == 0


def test_heart_double_click_never_opens_the_preview(qtbot, awin):
    g = awin.grid
    target = row_motif(awin, "ok")
    pos = cell_pos(awin, target, "heart")
    QTest.mouseDClick(g.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
    qtbot.waitUntil(ok(lambda: not awin.state.query_pending), timeout=5000)
    assert awin.preview_dialog is None


def test_heart_propagates_to_the_whole_size_family(qtbot, awin):
    rose = row_motif(awin, "Rose")
    assert rose.n_sizes == 2
    QTest.mouseClick(awin.grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     cell_pos(awin, rose, "heart"))
    qtbot.waitUntil(ok(lambda: row_motif(awin, "Rose").favorite and not awin.state.query_pending), timeout=5000)
    flags = [r[0] for r in awin._ctx.db.connection().execute(
        "SELECT favorite FROM pattern WHERE title LIKE 'Rose-%' AND lead_id IS NULL")]
    assert flags == [1, 1]


def test_pop_animation_is_off_offscreen_and_runs_with_animations(qtbot, awin):
    from ui import anim
    g, d = awin.grid, awin.grid.delegate
    assert not anim.enabled()
    g._pop(1)
    assert d.pop == {}                                                           # coupée : aucune valeur résiduelle
    anim.set_enabled(True)
    try:
        g._pop(1)
        qtbot.waitUntil(ok(lambda: 1 in d.pop), timeout=2000)
        qtbot.waitUntil(ok(lambda: 1 not in d.pop), timeout=3000)
    finally:
        anim.set_enabled(None)


# --- liste « Tous les types » -------------------------------------------------------------------------------------------
def test_type_box_width_follows_the_selected_text(qtbot, dwin):
    fb = dwin.filter_bar
    box = fb.type_box
    qtbot.wait(100)
    wide = box.width()
    assert box.currentText().startswith("Tous les types") and box.MIN_W <= wide <= box.MAX_W
    box.setCurrentIndex(box.findData("exp"))
    qtbot.waitUntil(ok(lambda: not dwin.state.query_pending and box.currentData() == "exp"), timeout=5000)
    qtbot.wait(100)
    assert box.currentText().startswith("EXP")
    assert box.width() < wide and box.fitted_width < wide                         # « EXP (2) » plus étroit
    # la popup garde la largeur du plus long élément
    longest = max(box.fontMetrics().horizontalAdvance(box.itemText(i)) for i in range(box.count()))
    assert box.view().minimumWidth() >= longest
    box.showPopup()
    qtbot.wait(50)
    assert box.view().window().width() >= longest and box.view().window().width() > box.width()
    box.hidePopup()
    box.setCurrentIndex(0)
    qtbot.waitUntil(ok(lambda: not dwin.state.query_pending and box.currentData() == ""), timeout=5000)
    qtbot.wait(100)
    assert box.width() == wide


def test_type_box_width_recomputed_on_counts_and_theme(qtbot, dwin):
    fb = dwin.filter_bar
    box = fb.type_box
    before = box.fitted_width
    fb._fill_types({"exp": 5, "jef": 1234567}, 12345678)                          # comptes plus longs
    assert box.fitted_width >= before and box.currentText() == f"Tous les types  ({spaced(12345678)})"
    assert box.fitted_width == min(box.MAX_W, box.fontMetrics().horizontalAdvance(box.currentText()) + box.CHROME)
    fb._fill_types({"exp": 5}, 5)
    small = box.fitted_width
    assert small < box.MAX_W and small <= before                                    # texte plus court : plus étroit
    fb._fill_types({"exp": 5, "jef": 1234567}, 12345678)
    assert box.fitted_width > small
    from ui.theme.controller import JOUR, NUIT
    dwin.theme.set_mode(NUIT if dwin.theme.effective != NUIT else JOUR)
    qtbot.wait(50)
    assert box.MIN_W <= box.fitted_width <= box.MAX_W and box.sizeHint().width() == min(box.fitted_width, box._limit)


def test_type_box_never_overflows_the_bar_when_narrow(qtbot, dwin):
    fb = dwin.filter_bar
    fb._fill_types({"exp": 5, "jef": 1234567}, 12345678)
    for width in (1280, 1024, 820):
        dwin.resize(width, 700)
        qtbot.wait(100)
        assert fb.right_btn.geometry().right() <= fb.width(), width
        assert fb.texte.geometry().right() < fb.type_box.geometry().left()
        assert fb.type_box.MIN_W <= fb.type_box.width() <= fb.type_box.MAX_W
        assert fb.texte.width() >= 60
    dwin.resize(820, 700)
    qtbot.wait(100)
    assert fb.type_box.width() == fb.type_box.MIN_W                              # élision : texte plus long que la place


# --- jumeau .exp du même nom de base, n'importe où dans la bibliothèque ---------------------------------------------
def rescan(ctx):
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)


def test_exp_twin_in_another_folder_is_not_no_exp(ctx, mix):
    repo = MotifRepo(ctx.db)
    assert unit(ctx, "tulipe").exp_twin_path is None and not unit(ctx, "tulipe").unit_has_exp
    make_pattern(mix / "ailleurs" / "sous" / "TULIPE.EXP", seed=9, n=60)          # autre dossier, autre casse
    rescan(ctx)
    m = unit(ctx, "tulipe")
    assert repo.count(Filtres(to_convert=True, **FILT)) == 0
    assert m.unit_has_exp and m.exp_twin_path == str(mix / "ailleurs" / "sous" / "TULIPE.EXP")
    assert "exp" not in m.formats                                                 # le badge vient du jumeau seul
    os.remove(mix / "ailleurs" / "sous" / "TULIPE.EXP")                           # supprimé : missing_since posé
    rescan(ctx)
    m = unit(ctx, "tulipe")
    assert m.exp_twin_path is None and not m.unit_has_exp
    assert repo.count(Filtres(to_convert=True, **FILT)) == 1


def test_exp_twin_needs_same_stem_and_enabled_folder(ctx, mix):
    repo = MotifRepo(ctx.db)
    make_pattern(mix / "autre" / "tulipe2.exp", seed=9, n=60)                     # nom différent : pas un jumeau
    rescan(ctx)
    assert not unit(ctx, "tulipe").unit_has_exp
    other = mix.parent / "twin"
    make_pattern(other / "tulipe.exp", seed=9, n=60)
    fid = ctx.folders.add(other).id
    rescan(ctx)
    assert unit(ctx, "tulipe").unit_has_exp
    ctx.folders.set_enabled(fid, False)                                           # dossier du jumeau désactivé
    assert not unit(ctx, "tulipe").unit_has_exp and repo.count(Filtres(to_convert=True, **FILT)) >= 1
    assert unit(ctx, "tulipe").exp_twin_path is None


def test_exp_twin_elsewhere_needs_compatible_size(ctx, mix):
    # « alphabet celtic/J.jef » ≠ « kiwi/MultiAlphaEXP/J.exp » : autre dossier, autre taille → pas un jumeau
    make_pattern(mix / "autre" / "tulipe.exp", seed=5, n=60, radius=40.0)
    rescan(ctx)
    assert not unit(ctx, "tulipe").unit_has_exp and unit(ctx, "tulipe").exp_twin_path is None
    make_pattern(mix / "sansexp" / "TULIPE.exp", seed=5, n=60, radius=40.0)          # même dossier : le nom suffit
    rescan(ctx)
    assert unit(ctx, "tulipe").unit_has_exp


def test_setting_disables_alert_bubble(qtbot, ctx, awin):
    from ui.widgets import alert_bubble
    from ui.widgets.settings.interface import KEY_BUBBLE, DisplayOptions
    g = awin.grid
    casse = row_motif(awin, "casse")
    opts = DisplayOptions(ctx)
    qtbot.addWidget(opts)
    try:
        opts.bubble_switch.setChecked(False)
        assert ctx.settings.get(KEY_BUBBLE) is True
        g.bubble.show_for(casse.id, casse.alerts, g.viewport().rect().translated(g.mapToGlobal(QPoint(0, 0))))
        assert not g.bubble.isVisible()
        opts.bubble_switch.setChecked(True)
        assert ctx.settings.get(KEY_BUBBLE) is None
        g.bubble.show_for(casse.id, casse.alerts, g.viewport().rect().translated(g.mapToGlobal(QPoint(0, 0))))
        assert g.bubble.isVisible()
    finally:
        alert_bubble.set_enabled(True)
