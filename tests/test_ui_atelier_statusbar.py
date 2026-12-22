"""Barre d'état de l'Atelier : une seule ligne, masquage par priorité, zoom en %, problèmes et correction."""
import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QLabel

from tests.test_ui_atelier_lot6 import make_plain, make_vector, n_hist, needs_zigzag
from ui.atelier import page as page_mod, problems
from ui.atelier.page import AtelierPage
from ui.atelier.statusbar import fmt_zoom, pct_from_scale, scale_from_pct


@pytest.fixture
def atelier(qtbot):
    p = AtelierPage()
    qtbot.addWidget(p)
    p.resize(1000, 800)
    p.show()
    page_mod.clipboard.clear()
    return p


def width_of(p, w):
    """Redimensionne la page (la barre suit) et laisse la mise en page se terminer."""
    p.resize(w, 700)
    QApplication.processEvents()
    return p.statusbar


def always(sb):
    return [sb.timeline.prev_btn, sb.timeline.play_btn, sb.timeline.next_btn, sb.timeline.slider, sb.timeline.label,
            sb.view_mode, sb.problems]


@pytest.mark.parametrize("w", [640, 900, 1400])
def test_single_line_at_any_width(atelier, w):
    p = atelier
    p.doc.page.objects.append(make_plain())
    p._reload()
    p.statusbar.say("x" * 300)
    sb = width_of(p, w)
    assert sb.height() == sb.minimumHeight() == sb.maximumHeight() < 2 * sb.zoom.sizeHint().height()     # une seule ligne
    rect = QRect(0, 0, sb.width(), sb.height())
    for wd in always(sb):
        assert wd.isVisibleTo(sb) and rect.contains(wd.geometry()), wd
    shown = QLabel.text(sb.msg)                                           # texte réellement affiché (tronqué)
    assert sb.msg.text() == sb.msg.toolTip() == "x" * 300 and shown.endswith("…")
    assert sb.msg.fontMetrics().horizontalAdvance(shown) <= sb.msg.width()


def test_priority_hiding_order(atelier):
    p = atelier
    p.doc.page.objects.append(make_plain())
    p._reload()
    seen = []
    for w in range(1900, 500, -60):
        sb = width_of(p, w)
        seen.append((sb.stats.text().count("·"), sb.zoom.isVisibleTo(sb), sb.unit.isVisibleTo(sb), sb.timeline.speed.isVisibleTo(sb)))
    stats, zoom, unit, speed = zip(*seen)
    assert list(stats) == sorted(stats, reverse=True)                  # les statistiques raccourcissent par la fin
    # chaque élément ne disparaît qu'après le précédent dans l'ordre : stats, zoom, unité, vitesse
    first_off = [next((i for i, v in enumerate(col) if not v), len(col)) for col in (zoom, unit, speed)]
    assert first_off == sorted(first_off) and first_off[0] <= first_off[1] <= first_off[2]
    assert zoom[0] and unit[0] and speed[0] and not speed[-1]


def test_busy_becomes_indicator_when_short(atelier):
    sb = width_of(atelier, 1900)
    sb.set_busy(True)
    assert sb.busy.text() == "Calcul…"
    sb = width_of(atelier, 700)
    assert sb.busy.text() == "⟳" and sb.busy.toolTip() == "Calcul…"


def test_zoom_helpers():
    ppm = 96 / 25.4
    assert pct_from_scale(scale_from_pct(100, ppm), ppm) == pytest.approx(100)
    assert pct_from_scale(ppm / 10, ppm) == pytest.approx(100)            # 100 % = taille réelle
    assert scale_from_pct(200, 4.0) == pytest.approx(0.8)
    assert fmt_zoom(150) == "150 %" and fmt_zoom(5.25) in ("5,2 %", "5,3 %")


def test_stats_and_unit_sync(atelier):
    p = atelier
    p.doc.page.objects.append(make_plain())
    p._reload()
    sb = width_of(p, 1900)
    assert "mm" in sb.stats.text() and "couleur" in sb.stats.text() and "points" in sb.stats.toolTip()
    p.set_unit("cm")
    assert sb.unit.currentText() == "cm" and "cm" in sb.stats.text()
    sb.unit.setCurrentText("mm")
    sb.unit.textActivated.emit("mm")
    assert p.unit == "mm"


def test_problems_out_of_hoop_and_resolve(atelier):
    p = atelier
    a = make_plain(name="loin", dx=5000.0)
    p.doc.page.objects.append(a)
    p._reload()
    sb = p.statusbar
    sb.refresh_problems(now=True)
    probs = problems.collect(p)
    assert [pb.obj for pb in probs] == [a] and "Hors du cadre" in probs[0].text and probs[0].tip and probs[0].resolve
    assert sb.problems.count == 1
    n = n_hist(p)
    probs[0].resolve()
    assert n_hist(p) == n + 1 and not p.view.item_for(a).out
    assert problems.collect(p) == []


@needs_zigzag
def test_problems_pileup_resolve_only_for_vector(atelier, monkeypatch):
    p = atelier
    v, plain = make_vector(), make_plain()
    p.doc.page.objects += [v, plain]
    p._reload()
    monkeypatch.setattr(problems, "cached_pileup", lambda o: 1.5)
    probs = {pb.obj: pb for pb in problems.collect(p)}
    assert "Fil accumulé sur 1.50 mm²" in probs[v].text and probs[v].tip
    assert probs[plain].resolve is None
    assert probs[v].resolve is not None
    n = n_hist(p)
    before = v.source.params.stitch.get("s")
    probs[v].resolve()
    assert n_hist(p) == n + 1 and v.source.params.stitch.get("s") != before


def test_problems_menu_selects_object(atelier):
    p = atelier
    a = make_plain(dx=5000.0)
    p.doc.page.objects.append(a)
    p._reload()
    p.statusbar.problems._fill()
    acts = [x for x in p.statusbar.problems.menu_.actions() if x.toolTip()]
    acts[0].trigger()
    assert p.selected() == [a]
