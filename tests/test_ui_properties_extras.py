"""Propriétés : suggestions de tags en multi-sélection, « Fil ≈ » par couleur, aperçu sous le titre."""
import itertools
import threading

import pyembroidery
import pytest
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QPointF
from PySide6.QtGui import QEnterEvent
from PySide6.QtWidgets import QToolButton

from core import grouping, spools
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.repos.spool_map import SpoolMapRepo
from ui import dialogs
from ui.state import CatalogueState
from ui.widgets import properties as props_mod
from ui.widgets.properties import PAGE_ONE, PropertiesPanel

_SALT = itertools.count(1)


def ok(cond):
    return lambda: bool(cond())


def write_two_colors(path, steps1=100, steps2=50):
    """Bloc 1 : steps1 × 10 mm à l'horizontale ; bloc 2 : steps2 × 10 mm à la verticale (≈ 1 m et 0,5 m)."""
    pat = pyembroidery.EmbPattern()
    for i in range(steps1 + 1):
        pat.add_stitch_absolute(pyembroidery.STITCH, i * 100 + next(_SALT) % 3, 0)
    pat.add_command(pyembroidery.COLOR_CHANGE)
    for i in range(1, steps2 + 1):
        pat.add_stitch_absolute(pyembroidery.STITCH, steps1 * 100, i * 100)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: None)


@pytest.fixture
def env(qtbot, ctx, tmp_path):
    root = tmp_path / "motifs_extras"
    root.mkdir()
    write_two_colors(root / "deux.exp")
    for n in "abc":
        write_two_colors(root / f"trio_{n}.exp", 30, 20)
    write_two_colors(root / "photo.exp", 40, 10)
    img = Image.new("RGB", (40, 20), (200, 30, 30))          # paysage ; EXIF 6 => affichée en portrait
    exif = Image.Exif()
    exif[0x0112] = 6
    img.save(root / "photo.jpg", exif=exif)
    ctx.autotag.set_enabled(False)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    state = CatalogueState(ctx)
    pp = PropertiesPanel(ctx, state)
    qtbot.addWidget(pp)
    pp.resize(360, 900)
    pp.show()

    def pid(title):
        return ctx.db.connection().execute("SELECT id FROM pattern WHERE title=? AND lead_id IS NULL",
                                           (title,)).fetchone()[0]
    return ctx, state, pp, pid


def pixmap_ok(pp):
    pm = pp.preview.pixmap()
    return pm is not None and not pm.isNull()


# --- 1. suggestions / chip partielle ---------------------------------------------------------------
def test_many_suggestion_tags_whole_selection_without_duplicates(qtbot, env):
    ctx, state, pp, pid = env
    ids = [pid(f"trio_{n}") for n in "abc"]
    tag = state.tags.create("Fleurs")
    state.tags.assign(tag.id, ids[:1])
    pp.show_selection(ids)
    btns = pp.sugg_box[0].findChildren(QToolButton)
    assert [b.text() for b in btns] == ["Fleurs"] and not pp.sugg_box[0].isHidden()
    assert btns[0].toolTip() == "Ajouter à tous les motifs sélectionnés"
    btns[0].click()
    n = ctx.db.connection().execute("SELECT count(*) FROM pattern_tag WHERE tag_id=?", (tag.id,)).fetchone()[0]
    assert n == 3
    assert next(t for t in state.tags.list() if t.id == tag.id).count == 3
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert pp.sugg_box[0].isHidden()                         # plus rien à suggérer : rangée masquée


def test_partial_chip_plus_completes_selection(qtbot, env):
    ctx, state, pp, pid = env
    ids = [pid(f"trio_{n}") for n in "abc"]
    tag = state.tags.create("Rose")
    state.tags.assign(tag.id, ids[:2])
    pp.show_selection(ids)
    plus = [b for b in pp.chips_many[0].findChildren(QToolButton) if b.text() == "+"]
    assert len(plus) == 1
    plus[0].click()
    assert all(tag.id in {t.id for t in state.motifs.get(i).tags} for i in ids)
    assert ctx.db.connection().execute("SELECT count(*) FROM pattern_tag WHERE tag_id=?", (tag.id,)).fetchone()[0] == 3


# --- 2. Fil ≈ --------------------------------------------------------------------------------------
def test_thread_column_values_off_thread_and_stock_warning(qtbot, env, monkeypatch):
    ctx, state, pp, pid = env
    threads = []
    real = props_mod.thread_lengths
    monkeypatch.setattr(props_mod, "thread_lengths",
                        lambda p: (threads.append(threading.current_thread() is threading.main_thread()), real(p))[1])
    p = pid("deux")
    sp = spools.get_store().add(rgb="#ff0000", name="Rouge", length_m=0.5)
    SpoolMapRepo(ctx.db).set_assignment(p, state.motifs.colors(p)[0].idx, sp.id)
    pp.show_selection([p])
    assert pp.table.columnCount() == 3 and pp.table.item(0, 2).text() == "…"
    qtbot.waitUntil(ok(lambda: pp.table.item(0, 2).text() != "…"), timeout=5000)
    assert threads == [False]
    assert pp.table.horizontalHeaderItem(2).toolTip().startswith("Estimation")
    assert pp.table.item(0, 2).text() == "⚠ 1,2 m" and "stock 0,5 m" in pp.table.item(0, 2).toolTip()
    assert pp.table.item(1, 2).text() == "0,6 m"
    pp.show_selection([p])                                   # cache (id, sha) : aucun nouveau calcul
    assert pp.table.item(1, 2).text() == "0,6 m" and threads == [False]


def test_stale_thread_result_ignored(qtbot, env):
    ctx, state, pp, pid = env
    pp.show_selection([pid("deux")])
    qtbot.waitUntil(ok(lambda: pp.table.item(0, 2).text() != "…"), timeout=5000)
    before = [pp.table.item(r, 2).text() for r in range(pp.table.rowCount())]
    pp._thread_done((-1, "autre"), {0: 99.0, 1: 99.0})
    assert [pp.table.item(r, 2).text() for r in range(pp.table.rowCount())] == before


def test_thread_text_format():
    assert props_mod.thread_text(0.04) == "< 0,1 m" and props_mod.thread_text(3.4) == "3,4 m"


# --- 3. aperçu ---------------------------------------------------------------------------------------
def test_preview_between_title_and_file_row(qtbot, env):
    ctx, state, pp, pid = env
    lay = pp.stack.widget(PAGE_ONE).layout()
    pos_title = next(i for i in range(lay.count()) if lay.itemAt(i).widget() is pp.f_name)
    pos_prev = next(i for i in range(lay.count()) if lay.itemAt(i).widget() is pp.preview)
    pos_file = next(i for i in range(lay.count()) if lay.itemAt(i).layout() and lay.itemAt(i).layout().indexOf(pp.f_file) >= 0)
    assert pos_title < pos_prev < pos_file
    assert not hasattr(pp, "image")                          # ancien aperçu du bas supprimé


def test_companion_exif_orientation_is_upright(qtbot, env):
    ctx, state, pp, pid = env
    pp.show_selection([pid("photo")])
    assert pp.preview.height() == props_mod.PREVIEW_H        # placeholder de hauteur fixe
    qtbot.waitUntil(ok(lambda: pixmap_ok(pp)), timeout=5000)
    pm = pp.preview.pixmap()
    assert pm.height() > pm.width()                          # 40×20 + EXIF 6 => portrait


def test_pattern_without_image_is_rendered_with_saved_orientation(qtbot, env):
    ctx, state, pp, pid = env
    p = pid("deux")
    pp.show_selection([p])
    qtbot.waitUntil(ok(lambda: pixmap_ok(pp)), timeout=8000)
    pm = pp.preview.pixmap()
    assert pm.width() > pm.height()                          # 1 m × 0,5 m : paysage
    SpoolMapRepo(ctx.db).set_orientation(p, 1)
    ctx.orientation_changed.emit([p])
    qtbot.waitUntil(ok(lambda: pixmap_ok(pp) and pp.preview.pixmap().height() > pp.preview.pixmap().width()),
                    timeout=8000)


def test_stale_preview_ignored(qtbot, env):
    ctx, state, pp, pid = env
    pp.show_selection([pid("deux")])
    old = pp._preview_token
    pp.show_selection([pid("photo")])
    pp._preview_done(old, None)                              # résultat de la sélection précédente
    assert not pp.preview.isHidden()


# --- 4. aperçu du panneau : pivot au survol, double-clic, cohérence avec la fenêtre d'aperçu -------------------
def test_preview_hover_shows_turn_buttons_and_double_click_requests_preview(qtbot, env):
    ctx, state, pp, pid = env
    p = pid("deux")
    pp.show_selection([p])
    qtbot.waitUntil(ok(lambda: pixmap_ok(pp)), timeout=8000)
    lbl = pp.preview
    assert lbl.turn_left_btn.isHidden() and lbl.turn_right_btn.isHidden()
    pt = QPointF(5, 5)
    QCoreApplication.sendEvent(lbl, QEnterEvent(pt, pt, pt))
    assert not lbl.turn_left_btn.isHidden() and not lbl.turn_right_btn.isHidden()
    got = []
    pp.preview_requested.connect(got.append)
    lbl.preview_requested.emit()
    assert got == [p]


def test_turn_from_panel_updates_service_and_open_preview_dialog(qtbot, env):
    from ui.orientation_service import OrientationService
    from ui.widgets.preview_dialog import PreviewDialog
    ctx, state, pp, pid = env
    p = pid("deux")
    pp.show_selection([p])
    qtbot.waitUntil(ok(lambda: pixmap_ok(pp)), timeout=8000)
    dlg = PreviewDialog(ctx, ctx.thumb_store, state.motifs.get(p))
    qtbot.addWidget(dlg)
    seen = []
    ctx.orientation_changed.connect(seen.append)
    pp.preview.turn_right_btn.click()
    assert OrientationService(ctx).get(p).quarter_turns == 1
    assert seen and dlg._qt == 1
    pp.preview.turn_left_btn.click()
    pp.preview.turn_left_btn.click()
    assert OrientationService(ctx).get(p).quarter_turns == 3 and dlg._qt == 3
    dlg.done(0)
    pp.preview.turn_right_btn.click()                        # fenêtre fermée : plus suivie, pas d'erreur
    assert dlg._qt == 3


def test_formats_hidden_toggle_for_a_single_format(qtbot, env):
    ctx, state, pp, pid = env
    state.set_selection([pid("deux")])
    pp.show_selection([pid("deux")])
    assert pp.f_format.text() == "EXP" and not pp.formats_btn.isVisibleTo(pp)        # un seul format : pas de bouton


def test_fiche_shows_jumps_trims_time(qtbot, env):
    ctx, state, pp, pid = env
    pp.show_selection([pid("deux")])
    assert pp.f_jumps.text() != "—" and pp.f_trims.text() != "—" and pp.f_time.text().startswith("≈ ")


def test_playback_button_emits_signal(qtbot, env):
    ctx, state, pp, pid = env
    p = pid("deux")
    pp.show_selection([p])
    got = []
    pp.playback_requested.connect(got.append)
    assert pp.playback_btn.isEnabled()
    pp.playback_btn.click()
    assert got == [p]
