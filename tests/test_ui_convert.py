"""« Convertir en EXP » de bout en bout : job en arrière-plan, bannière en process, états de vignettes (spinner, %,
tampon, erreur), annulation, refus, rescan, regroupement « -EXP », lien de la bulle d'alertes."""
from __future__ import annotations

import hashlib
import threading

import pytest
from PySide6.QtCore import QRect

from core import alerts, grouping
from core.analyzer import Analyzer
from core.convert_job import ConversionReport, ConversionResult
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo
from tests.helpers_send import make_pattern
from tests.test_convert_job import make_design
from tests.test_ui_alerts import cell_pos, inf_bytes, move_to, ok, pick, row_motif
from ui import anim, convert_service as cs, dialogs, state as st
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.theme import tokens as tk
from ui.widgets import convert_banner as cb
from ui.widgets.grid import CONVERT_DONE, CONVERT_ERROR, CONVERT_QUEUED, CONVERT_RUNNING

FILT = dict(inclure_illisibles=False)
NAMES = ("etoile.pes", "fleur.jef", "rose.pes", "orph.pes")


def sha(path) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


@pytest.fixture
def corpus(ctx, tmp_path):
    """4 motifs sans EXP (dont `orph` avec un .inf orphelin : la cible s'appellera `orph-EXP`) + 1 EXP."""
    root = tmp_path / "conv"
    make_design(root / "etoile.pes", scale=0.2)
    make_design(root / "fleur.jef", scale=0.2, colors=(0x112233, 0xAA5500))
    make_design(root / "rose.pes", scale=0.25)
    make_design(root / "orph.pes", scale=0.3)
    (root / "orph.inf").write_bytes(inf_bytes(2))
    make_pattern(root / "deja.exp", seed=9, n=60)
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    ctx.settings.set(KEY_GROUPING, GROUPING_VERSION)
    return root


@pytest.fixture
def cwin(qtbot, ctx, corpus):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: w.state.total == 5 and not w.state.query_pending), timeout=8000)
    return w


def goto_convert(qtbot, w, total=4):
    pick(w, w.library.convert_item)
    qtbot.waitUntil(ok(lambda: w.state.scope == st.SCOPE_CONVERT and w.state.total == total
                       and not w.state.query_pending), timeout=8000)


class FakeRun:
    """Faux `run_conversions` pilotable : s'arrête à 60 % de chaque motif jusqu'à `step()` ; `fail` : rangs en échec."""

    def __init__(self) -> None:
        self.sem = threading.Semaphore(0)
        self.fail: set[int] = set()
        self.calls = 0

    def step(self, n: int = 1) -> None:
        for _ in range(n):
            self.sem.release()

    def __call__(self, tasks, cancel=None, progress=None) -> ConversionReport:
        self.calls += 1
        rep, n = ConversionReport(), max(1, len(tasks))
        for i, t in enumerate(tasks):
            if t.skip_reason is not None:
                rep.results.append(ConversionResult(t.card_id, False, error=t.skip_reason, source_path=t.source_path,
                                                    skipped=True))
                progress(i, 1.0, (i + 1) / n, "Ignoré")
                continue
            if cancel is not None and cancel.is_set():
                rep.cancelled = True
                rep.results.append(ConversionResult(t.card_id, False, error="Annulé.", source_path=t.source_path,
                                                    skipped=True))
                continue
            progress(i, 0.05, (i + 0.05) / n, "Préparation")
            progress(i, 0.6, (i + 0.6) / n, "Conversion")
            while not self.sem.acquire(timeout=0.02):
                if cancel is not None and cancel.is_set():
                    break
            if cancel is not None and cancel.is_set():
                rep.cancelled = True
                rep.results.append(ConversionResult(t.card_id, False, error="Annulé : aucun fichier n'a été conservé.",
                                                    source_path=t.source_path, skipped=True))
                continue
            if i in self.fail:
                progress(i, 1.0, (i + 1) / n, "Échec")
                rep.results.append(ConversionResult(t.card_id, False, error="Conversion refusée : test.",
                                                    source_path=t.source_path))
            else:
                progress(i, 1.0, (i + 1) / n, "Terminé")
                rep.results.append(ConversionResult(t.card_id, True, source_path=t.source_path))
        return rep


@pytest.fixture
def fake(monkeypatch):
    f = FakeRun()
    monkeypatch.setattr(cs, "run_conversions", f)
    return f


def kinds(w):
    return {m.title: (c.kind if (c := w.grid.convert_state(m.id)) else None) for m in w.grid.motifs.rows}


def wait_done(qtbot, w, timeout=20000):
    qtbot.waitUntil(ok(lambda: w.convert.last is not None and not w.convert.running), timeout=timeout)
    qtbot.waitUntil(ok(lambda: not w._ctx.indexing.running), timeout=timeout)


# --- bannière seule ------------------------------------------------------------------------------------------
def test_banner_bar_is_monotone_and_states_switch(qapp):
    b = cb.ConvertBanner()
    b.set_ids([1, 2, 3])
    assert not b.content_hidden and not b.bar_visible
    b.set_running(True)
    assert b.running and b.content_hidden and b.bar_visible and b.progress_fraction == 0.0
    b.set_process(0, 3, "etoile.pes", 0.5)
    assert b.run_label.text() == "Conversion 1/3 · etoile.pes" and b.progress_target == 0.5
    b.set_process(1, 3, "fleur.jef", 0.3)                       # jamais en arrière
    assert b.progress_target == 0.5
    b.set_ids([1])                                              # n'interrompt pas le process
    assert b.running and b.content_hidden
    b.show_summary("28 motifs convertis · 2 ignorés", "a.pes : ignoré - raison")
    assert b.summary_active and not b.running and b.content_hidden and b.details_btn.isHidden() is False
    assert b.run_label.text() == "28 motifs convertis · 2 ignorés" and "raison" in b.run_label.toolTip()
    got = []
    b.summary_dismissed.connect(lambda: got.append(1))
    b.cancel_btn.click()                                        # « OK »
    assert got == [1] and not b.content_hidden and b.label.text() == cb.banner_text(1)


# --- process complet avec faux moteur ----------------------------------------------------------------------------
def test_click_runs_job_with_progress_states_and_summary(qtbot, cwin, fake):
    w, ban = cwin, cwin.convert_banner
    fake.fail = {2}
    goto_convert(qtbot, w)
    assert ban.isVisible() and not ban.content_hidden and ban.button.text() == "Convertir 4 motifs"
    overall: list[float] = []
    w.convert.progress.connect(lambda i, t, o, n: overall.append(o))
    ban.button.click()
    assert ban.running and ban.content_hidden and ban.bar_visible and ban.pages.currentWidget() is ban.run_page
    assert w.convert.running and set(kinds(w).values()) == {CONVERT_QUEUED}
    qtbot.waitUntil(ok(lambda: CONVERT_RUNNING in kinds(w).values()), timeout=5000)
    running = next(m for m in w.grid.motifs.rows if w.grid.convert_state(m.id).kind == CONVERT_RUNNING)
    qtbot.waitUntil(ok(lambda: w.grid.convert_state(running.id).fraction == 0.6), timeout=5000)
    assert ban.run_label.text().startswith("Conversion 1/4 · ") and ban.run_label.text().endswith(
        (".pes", ".jef")) and ban.progress_target == pytest.approx(0.15)
    assert sorted(kinds(w).values()) == sorted([CONVERT_QUEUED] * 3 + [CONVERT_RUNNING])
    fake.step(4)
    wait_done(qtbot, w)
    # tampons : 3 réussis, 1 échec avec sa raison en infobulle
    done = [m for m in w.convert.last.report.results if m.ok]
    assert len(done) == 3
    summary = w.convert.last
    assert (summary.converted, summary.failed, summary.skipped) == (3, 1, 0)
    assert overall == sorted(overall) and overall[-1] == 1.0
    assert ban.summary_active and ban.run_label.text() == "3 motifs convertis · 1 échec"
    assert "test" in ban.run_label.toolTip() and ban.content_hidden


def test_tile_states_are_exposed_and_painted(qtbot, cwin, monkeypatch):
    g = cwin.grid
    a, b, c = (row_motif(cwin, n) for n in ("etoile", "fleur", "rose"))
    g.set_convert_state(a.id, CONVERT_QUEUED)
    g.set_convert_state(b.id, CONVERT_RUNNING, 0.42)
    g.set_convert_state(c.id, CONVERT_ERROR, 1.0, "Format illisible")
    assert g.convert_state(b.id).kind == CONVERT_RUNNING and g.convert_state(b.id).fraction == 0.42
    assert g.convert_state(c.id).tip == "Format illisible" and g.convert_state(row_motif(cwin, "orph").id) is None
    img = g.viewport().grab().toImage()

    def count(m, rgb, tol=50):
        r = g.delegate.paper_rect(g.visualRect(g.motifs.index(g.motifs.row_of(m.id))))
        want = tuple(int(rgb[i:i + 2], 16) for i in (1, 3, 5))
        n = 0
        for x in range(r.left(), r.right(), 2):
            for y in range(r.top(), r.bottom(), 2):
                px = img.pixelColor(x, y)
                if all(abs(v - w_) <= tol for v, w_ in zip((px.red(), px.green(), px.blue()), want)):
                    n += 1
        return n

    assert count(b, tk.JOUR.success, 30) > 5                     # spinner et texte verts
    assert count(c, tk.JOUR.danger, 30) > 30                     # pastille d'erreur rouge
    assert count(row_motif(cwin, "orph"), tk.JOUR.success, 30) == 0
    g.set_convert_state(b.id, CONVERT_DONE, 1.0)
    assert g.delegate.convert[b.id].stamp == 1.0                 # animation coupée en offscreen : tampon posé
    g.clear_convert_states()
    assert not g.delegate.convert


def test_stamp_animates_scale_rotation_opacity_when_animations_are_on(qtbot, cwin, monkeypatch):
    monkeypatch.setattr(anim, "_enabled", True)
    g = cwin.grid
    m = row_motif(cwin, "etoile")
    g.set_convert_state(m.id, CONVERT_RUNNING, 0.9)
    assert g._spin_timer.isActive()                              # spinner animé tant qu'un motif est en cours
    g.set_convert_state(m.id, CONVERT_DONE, 1.0)
    cv = g.convert_state(m.id)
    assert cv.stamp <= 0.2 and not g._spin_timer.isActive()      # départ : grosse pastille quasi transparente
    seen = []
    qtbot.waitUntil(ok(lambda: seen.append(cv.stamp) or cv.stamp == 1.0), timeout=2000)
    assert max(seen) > 0.5 and cv.stamp == 1.0                   # arrive à 1 (OutQuint ne dépasse pas)
    g.clear_convert_states()


def test_refused_during_indexing_and_during_a_running_job(qtbot, cwin, fake):
    w = cwin
    ids = [row_motif(w, "etoile").id]
    w._ctx.indexing.start()
    w.convert_units(ids)                                         # indexation en cours : refus
    assert not w.convert.running and "analyse" in w.toast.label.text().lower() and fake.calls == 0
    qtbot.waitUntil(ok(lambda: not w._ctx.indexing.running), timeout=15000)
    w.convert_units(ids)
    assert w.convert.running and not w.act_reindex.isEnabled()
    qtbot.waitUntil(ok(lambda: w.grid.convert_state(ids[0]) is not None), timeout=5000)
    w.convert_units([row_motif(w, "fleur").id])                  # une seule conversion à la fois
    assert "déjà en cours" in w.toast.label.text()
    assert w.reanalyse() is False and "conversion" in w.toast.label.text().lower()
    fake.step()
    wait_done(qtbot, w)
    assert w.act_reindex.isEnabled()


def test_cancel_keeps_nothing_pending_and_skips_rescan(qtbot, cwin, fake):
    w, ban = cwin, cwin.convert_banner
    goto_convert(qtbot, w)
    ban.button.click()
    qtbot.waitUntil(ok(lambda: CONVERT_RUNNING in kinds(w).values()), timeout=5000)
    ban.cancel_btn.click()                                       # « Annuler »
    assert not ban.cancel_btn.isEnabled() and "annulation" in ban.run_label.text()
    qtbot.waitUntil(ok(lambda: w.convert.last is not None and not w.convert.running), timeout=10000)
    s = w.convert.last
    assert s.cancelled and s.converted == 0 and s.not_done == 4 and "annulé" in s.text
    assert set(kinds(w).values()) == {None}                      # plus d'état « en file »
    assert not w._ctx.indexing.running                           # rien converti : pas de rescan
    assert ban.summary_active and "annulé" in ban.run_label.text()


def test_skipped_tasks_are_reported_with_their_reason(qtbot, cwin):
    w = cwin
    deja = row_motif(w, "deja")
    w.convert_units([deja.id])                                   # a déjà un EXP : ignoré par le plan
    wait_done(qtbot, w)
    s = w.convert.last
    assert (s.converted, s.skipped) == (0, 1) and s.text == "0 motif converti · 1 ignoré"
    assert "déjà un EXP" in s.details and "deja" in s.details.lower()
    assert w.grid.convert_state(deja.id) is None or w.grid.convert_state(deja.id).kind == CONVERT_ERROR


def test_bubble_link_converts_one_unit_from_any_scope(qtbot, cwin, fake):
    w = cwin
    g, bub = w.grid, w.grid.bubble
    assert w.state.scope == st.SCOPE_ALL and not w.convert_banner.isVisible()
    target = row_motif(w, "rose")
    says: list[str] = []
    real_say = w.toast.say
    w.toast.say = lambda text, *a, **k: (says.append(text), real_say(text, *a, **k))
    bub.set_content(target.id, (alerts._no_exp(False),))      # plus d'alerte NO_EXP en base : on injecte la bulle
    with qtbot.waitSignal(w.convert_requested, timeout=2000) as sig:
        bub.links[0].linkActivated.emit("convert")
    assert sig.args == [[target.id]]
    qtbot.waitUntil(ok(lambda: g.convert_state(target.id) is not None
                       and g.convert_state(target.id).kind == CONVERT_RUNNING), timeout=5000)
    assert [t for t, k in kinds(w).items() if k] == ["rose"]     # seule cette vignette est concernée
    fake.step()
    wait_done(qtbot, w)
    assert "1 motif converti" in says                           # bannière masquée dans cette vue : toast


# --- bout en bout, moteur réel -------------------------------------------------------------------------------------
def test_end_to_end_real_conversion_then_rescan(qtbot, cwin, corpus):
    w, ban = cwin, cwin.convert_banner
    before = {n: sha(corpus / n) for n in NAMES + ("orph.inf",)}
    goto_convert(qtbot, w)
    ban.button.click()
    assert ban.running and ban.content_hidden
    wait_done(qtbot, w)
    s = w.convert.last
    assert (s.converted, s.skipped, s.failed) == (4, 0, 0) and s.text == "4 motifs convertis"
    # trio à côté de chaque original ; l'.inf orphelin impose « orph-EXP » ; originaux intacts
    for stem in ("etoile", "fleur", "rose", "orph-EXP"):
        for ext in (".EXP", ".INF", ".BMP"):
            assert (corpus / f"{stem}{ext}").is_file(), (stem, ext)
    assert before == {n: sha(corpus / n) for n in NAMES + ("orph.inf",)}
    # rescan lancé puis terminé : tampons effacés, « À convertir » vidé, compteurs et alertes à jour
    qtbot.waitUntil(ok(lambda: w.state.total == 0 and not w.state.query_pending), timeout=15000)
    assert not w.grid.delegate.convert
    qtbot.waitUntil(lambda: w.library.convert_item.text(1) == "0" and w.library.alerts_item.text(1) == "0", timeout=3000)
    repo = MotifRepo(w._ctx.db)
    assert repo.count(Filtres(to_convert=True, **FILT)) == 0 and repo.count(Filtres(alerts_only=True, **FILT)) == 0
    assert ban.summary_active and ban.isVisible() and ban.run_label.text() == "4 motifs convertis"
    ban.dismiss_summary()                                        # plus rien à convertir : la bannière disparaît
    assert not ban.isVisible()
    # « Tous les motifs » : une carte par design, l'EXP regroupé (« orph-EXP » rejoint « orph »)
    pick(w, w.library.all_item)
    qtbot.waitUntil(ok(lambda: w.state.scope == st.SCOPE_ALL and w.state.total == 5
                       and not w.state.query_pending), timeout=8000)
    rows = {m.title: m for m in w.grid.motifs.rows}
    # la carte « orph » est menée par son EXP : titre dérivé du nom de fichier « orph-EXP »
    assert sorted(rows) == ["deja", "etoile", "fleur", "orph-EXP", "rose"]
    for n in ("etoile", "fleur", "rose", "orph-EXP"):
        assert rows[n].unit_has_exp and "exp" in rows[n].formats, n
    assert {"pes"} <= set(rows["orph-EXP"].formats) and {"pes"} <= set(rows["etoile"].formats)


def test_refresh_clears_stamps_and_updates_banner_count(qtbot, cwin, fake):
    w, ban = cwin, cwin.convert_banner
    goto_convert(qtbot, w)
    ban.button.click()
    fake.step(4)
    wait_done(qtbot, w)                                          # le faux moteur n'écrit rien : rescan à vide
    qtbot.waitUntil(ok(lambda: not w.grid.delegate.convert and not w.state.query_pending), timeout=10000)
    assert ban.summary_active and ban.ids and len(ban.ids) == 4  # rien n'a changé sur disque : 4 restent
    ban.dismiss_summary()
    assert ban.isVisible() and not ban.content_hidden and ban.button.text() == "Convertir 4 motifs"


def test_banner_soft_transition_and_bar_animation_when_animations_are_on(qtbot, monkeypatch):
    monkeypatch.setattr(anim, "_enabled", True)
    b = cb.ConvertBanner()
    qtbot.addWidget(b)
    b.set_ids([1, 2])
    b.show()
    b.set_running(True)
    assert b.pages.currentWidget() is b.idle_page               # fondu en cours : l'ancien contenu s'efface d'abord
    qtbot.waitUntil(lambda: b.pages.currentWidget() is b.run_page and b.graphicsEffect() is None, timeout=2000)
    b.set_process(0, 2, "a.pes", 0.5)
    assert b.progress_target == 0.5 and b.progress_fraction < 0.5          # la barre glisse vers sa cible
    qtbot.waitUntil(lambda: b.progress_fraction == pytest.approx(0.5), timeout=2000)
    b.grab()                                                    # dessin avec barre : sans erreur
    b.show_summary("2 motifs convertis")
    qtbot.waitUntil(lambda: not b.bar_visible and b.summary_active, timeout=2000)
    b.dismiss_summary()
    qtbot.waitUntil(lambda: b.pages.currentWidget() is b.idle_page, timeout=2000)


# --- « Convertir puis envoyer » : JEF -> confirmation -> conversion -> indexation -> fenêtre d'envoi ---------------
def sim_ready(qtbot, w):
    w._ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: w._ctx.link.state.can_send), timeout=8000)


def send_flow(qtbot, w, monkeypatch):
    """Sélectionne `fleur` (JEF), lance l'envoi ; renvoie (confirmations vues, ouvertures, toasts)."""
    asked, opened, toasts = [], [], []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a[1:]) or True)
    monkeypatch.setattr(w, "open_send", lambda: opened.append(list(w.state.selection)))
    say = w.toast.say
    monkeypatch.setattr(w.toast, "say", lambda t, *a, **k: (toasts.append(t), say(t, *a, **k))[1])
    fid = row_motif(w, "fleur").id
    w.state.set_selection([fid])
    assert w.act_send.text() == "Convertir puis envoyer" and w.properties.send_btn.text() == "Convertir puis envoyer"
    w.send_selection()
    return fid, asked, opened, toasts


def test_send_jef_converts_without_confirmation_then_opens_send_dialog(qtbot, cwin, monkeypatch):
    w = cwin
    sim_ready(qtbot, w)
    fid, asked, opened, toasts = send_flow(qtbot, w, monkeypatch)
    assert not asked and "Conversion au format de la machine… Les coupes de fil deviendront des sauts." in toasts
    assert w.convert.running and not opened                      # la fenêtre attend la fin de l'indexation
    wait_done(qtbot, w)
    qtbot.waitUntil(ok(lambda: opened), timeout=10000)
    assert opened and opened[0] and w._send_after_convert is None


def test_index_bar_indeterminate_then_determinate(qtbot, cwin):
    w = cwin
    w._index_progress(0, 0, "")
    assert w.index_bar.maximum() == 0                            # total inconnu : indéterminée
    w._index_progress(3, 10, "")
    assert (w.index_bar.minimum(), w.index_bar.maximum(), w.index_bar.value()) == (0, 10, 3)


def test_send_jef_conversion_failure_never_opens_send_dialog(qtbot, cwin, fake, monkeypatch):
    w = cwin
    fake.fail = {0}
    sim_ready(qtbot, w)
    _fid, _asked, opened, _t = send_flow(qtbot, w, monkeypatch)
    fake.step()
    wait_done(qtbot, w)
    assert not opened and w._send_after_convert is None          # zéro converti : pas d'envoi


def test_send_jef_refused_while_indexing(qtbot, cwin, fake, monkeypatch):
    w = cwin
    sim_ready(qtbot, w)
    w._ctx.indexing.start()
    _fid, _asked, opened, _t = send_flow(qtbot, w, monkeypatch)
    assert "analyse" in w.toast.label.text().lower() and not opened and w._send_after_convert is None
    qtbot.waitUntil(ok(lambda: not w._ctx.indexing.running), timeout=15000)
