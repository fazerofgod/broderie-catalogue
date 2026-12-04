"""Tags automatiques : service d'arrière-plan, pastilles de Propriétés, arbre de familles, Paramètres.

Faux encodeur injecté (`ctx.autotag.encoder`) : aucun modèle réel, aucune boîte modale réelle."""
import threading

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QToolButton

from core import autotag_job, grouping, vision
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo, TagRepo
from core.repos.tag_families import TagFamilyRepo
from ui import dialogs
from ui.state import CatalogueState, TAG_ALL, TAG_NONE, TAG_PENDING, family_filter
from ui.widgets.general_settings import GeneralSettings
from ui.widgets.properties import PropertiesPanel
from ui.widgets.tag_chip import AutoChip
from ui.widgets.tag_tree import family_key
from ui.widgets.tags_panel import TagsPanel


def ok(cond):
    return lambda: bool(cond())


class FakeEncoder:
    """Vecteur du libellé « rabbit » pour tout motif ; peut bloquer jusqu'à `gate.set()`."""

    def __init__(self, gate: threading.Event | None = None):
        voc = vision.load_vocabulary()
        self.vec = voc.vectors[[l.key for l in voc.labels].index("rabbit")]
        self.gate, self.calls = gate, 0

    def embed(self, image):
        self.calls += 1
        if self.gate is not None:
            self.gate.wait(10)
        return self.vec


@pytest.fixture(autouse=True)
def quiet_dialogs(monkeypatch):
    calls = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: calls.append(("notify", a[1:])))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: calls.append(("confirm", a[1:])) or True)
    monkeypatch.setattr(dialogs, "question", lambda *a, **k: calls.append(("question", a[1:])) or True)
    return calls


@pytest.fixture
def indexed(ctx, demo_corpus):
    """Catalogue de démonstration indexé SANS tags automatiques (réglage coupé pour la mise en place)."""
    ctx.autotag.set_enabled(False)
    ctx.folders.add(demo_corpus)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    ctx.autotag.encoder = FakeEncoder()
    return ctx


@pytest.fixture
def tagged(indexed):
    """Idem, avec les tags automatiques posés (faux encodeur)."""
    autotag_job.run(indexed.db, None, None, encoder=indexed.autotag.encoder)
    return indexed


def wait_idle(qtbot, ctx, timeout=30000):
    qtbot.waitUntil(ok(lambda: not ctx.autotag.running and not ctx.indexing.running), timeout=timeout)


def pid_of(db, title):
    return db.connection().execute("SELECT id FROM pattern WHERE title=? AND lead_id IS NULL", (title,)).fetchone()[0]


# --- service ---------------------------------------------------------------------------------
def test_service_runs_after_indexing_and_reports_progress(qtbot, ctx, demo_corpus):
    ctx.autotag.encoder = FakeEncoder()
    ctx.folders.add(demo_corpus)
    seen = []
    ctx.autotag.progress.connect(lambda d, t: seen.append((d, t)))
    started = []
    ctx.autotag.started.connect(lambda: started.append(1))
    assert ctx.autotag.enabled                              # activé par défaut
    with qtbot.waitSignal(ctx.autotag.finished, timeout=60000) as sig:
        assert ctx.indexing.start()
    res = sig.args[0]
    assert started == [1] and res.processed > 20 and not res.cancelled and seen and seen[-1][0] == seen[-1][1]
    assert any(t.name == "Lapin" for t in TagRepo(ctx.db).list())
    assert not ctx.autotag.running


def test_service_not_started_after_indexing_when_disabled(qtbot, ctx, demo_corpus):
    ctx.autotag.set_enabled(False)
    ctx.autotag.encoder = FakeEncoder()
    ctx.folders.add(demo_corpus)
    with qtbot.waitSignal(ctx.indexing.finished, timeout=60000):
        ctx.indexing.start()
    qtbot.wait(100)
    assert not ctx.autotag.running and ctx.autotag.last_result is None
    assert TagRepo(ctx.db).list() == []


def test_service_single_run_blockers_and_manual_start(qtbot, indexed):
    gate = threading.Event()
    indexed.autotag.encoder = FakeEncoder(gate)
    svc = indexed.autotag
    svc.add_blocker(lambda: True)                           # ex. conversion en cours
    assert svc.start() is False and not svc.running
    svc._blockers.clear()
    assert svc.start() is True and svc.running
    assert svc.start() is False                             # une seule exécution
    gate.set()
    qtbot.waitUntil(ok(lambda: not svc.running), timeout=30000)
    assert svc.last_result.processed > 20


def test_service_is_cancellable_and_resumes(qtbot, indexed):
    gate = threading.Event()
    indexed.autotag.encoder = FakeEncoder(gate)
    svc = indexed.autotag
    with qtbot.waitSignal(svc.finished, timeout=30000) as sig:
        svc.start()
        qtbot.waitUntil(ok(lambda: indexed.autotag.encoder.calls >= 1), timeout=10000)
        svc.cancel()
        gate.set()
    assert sig.args[0].cancelled
    done = sig.args[0].processed
    with qtbot.waitSignal(svc.finished, timeout=30000) as sig2:
        assert svc.start()
    assert not sig2.args[0].cancelled and sig2.args[0].total >= 1 and done < 40


def test_new_indexing_interrupts_the_analysis_then_it_resumes(qtbot, indexed):
    gate = threading.Event()
    indexed.autotag.encoder = FakeEncoder(gate)
    indexed.autotag.set_enabled(True)
    svc = indexed.autotag
    assert svc.start()
    qtbot.waitUntil(ok(lambda: indexed.autotag.encoder.calls >= 1), timeout=10000)
    results = []
    svc.finished.connect(results.append)
    assert indexed.indexing.start()
    qtbot.waitUntil(ok(lambda: results and results[0].cancelled), timeout=30000)
    gate.set()
    wait_idle(qtbot, indexed)
    assert results[-1].cancelled is False                   # relancée seule après l'indexation


def test_service_refuses_while_indexing(qtbot, indexed):
    assert indexed.indexing.start()
    assert indexed.autotag.start() is False
    wait_idle(qtbot, indexed)


def test_missing_model_falls_back_to_name_tags_with_one_notice(qtbot, indexed, monkeypatch):
    monkeypatch.setattr(vision, "available", lambda *a: False)
    indexed.autotag.encoder = None
    notices = []
    indexed.autotag.notice.connect(notices.append)
    with qtbot.waitSignal(indexed.autotag.finished, timeout=30000) as sig:
        assert indexed.autotag.start()
    assert not sig.args[0].vision_available and len(notices) == 1 and "introuvable" in notices[0]
    names = {a.tag.name for a in TagRepo(indexed.db).auto_tags(pid_of(indexed.db, "B alphabet aout"))}
    assert names == {"Lettre B", "Alphabet"}
    with qtbot.waitSignal(indexed.autotag.finished, timeout=30000):
        assert indexed.autotag.start(reclassify=True)
    assert len(notices) == 1                                # message montré une seule fois


def test_sensitivity_reaches_the_job(qtbot, indexed):
    assert vision.thresholds(None) == (vision.MIN_SCORE, vision.MIN_MARGIN)
    assert vision.thresholds("prudente")[0] > vision.MIN_SCORE > vision.thresholds("large")[0]
    indexed.autotag.set_sensitivity("prudente")
    assert indexed.autotag.sensitivity == "prudente"
    indexed.autotag.set_sensitivity("n'importe quoi")
    assert indexed.autotag.sensitivity == "prudente"
    # la sensibilité large propose au moins autant que la prudente (mêmes empreintes)
    autotag_job.run(indexed.db, None, None, encoder=indexed.autotag.encoder, sensitivity="large")
    n_large = TagRepo(indexed.db).pending_count()
    TagRepo(indexed.db).clear_auto()
    autotag_job.run(indexed.db, None, None, encoder=indexed.autotag.encoder, reclassify=True, sensitivity="prudente")
    assert TagRepo(indexed.db).pending_count() <= n_large


# --- repos ------------------------------------------------------------------------------------
def test_repo_pending_counts_confirm_all_and_clear(tagged):
    db, repo = tagged.db, TagRepo(tagged.db)
    pid = pid_of(db, "A alphabet aout")
    assert repo.pending_units() > 5 and repo.pending_count() >= repo.pending_units()
    assert repo.auto_only_ids() and {a.tag.name for a in repo.auto_tags_unit(pid)} >= {"Lettre A", "Lapin"}
    assert repo.confirm_all(pid) >= 2
    assert repo.auto_tags_unit(pid) == [] and repo.auto_tags(pid) == []
    n = repo.pending_count()
    assert repo.clear_auto() >= n > 0
    assert repo.pending_count() == 0 and repo.pending_units() == 0
    assert {t.name for t in repo.list()} >= {"Lettre A", "Lapin"}      # confirmés : conservés
    assert not any(t.name == "Lettre B" for t in repo.list())          # tags créés par l'analyse, sans pose : supprimés


# --- Propriétés -------------------------------------------------------------------------------
@pytest.fixture
def props(qtbot, tagged):
    state = CatalogueState(tagged)
    pp = PropertiesPanel(tagged, state)
    qtbot.addWidget(pp)
    pp.resize(360, 700)
    pp.show()
    return pp, state


def show(pp, pid):
    """Affiche le motif et retourne ses pastilles automatiques par id d'étiquette."""
    pp.show_selection([pid])
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)       # pastilles remplacées
    return {c.tag_id: c for c in pp.chips_one[0].findChildren(AutoChip)}


def test_properties_auto_chips_are_distinct_with_tooltips_and_actions(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    state.set_selection([pid])
    chips = show(pp, pid)
    names = {c.label.text(): c for c in chips.values()}
    assert "✦ Lettre A" in names and "✦ Lapin" in names
    assert "d'après le nom du fichier" in names["✦ Lettre A"].toolTip()
    assert "(vision, " in names["✦ Lapin"].toolTip() and "%" in names["✦ Lapin"].toolTip()
    assert names["✦ Lapin"].property("auto") is True
    assert names["✦ Lapin"].confirm_btn.accessibleName() and names["✦ Lapin"].reject_btn.accessibleName()
    assert not names["✦ Lapin"].hot
    names["✦ Lapin"].set_hot(True)
    assert names["✦ Lapin"].hot
    assert pp.confirm_all_btn.isVisibleTo(pp)


def test_properties_confirm_makes_the_tag_manual_and_a_normal_chip(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    lapin = next(t for t in state.tags.list() if t.name == "Lapin")
    chips = show(pp, pid)
    chips[lapin.id].confirm_btn.click()
    assert lapin.id not in show(pp, pid)                       # plus une pastille automatique…
    assert any(t.name == "Lapin" for t in state.motifs.get(pid).tags)       # …mais le tag est toujours là
    assert all(a.tag.id != lapin.id for a in state.tags.auto_tags_unit(pid))
    row = tagged.db.connection().execute("SELECT source, confidence FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                                         (pid, lapin.id)).fetchone()
    assert row["source"] == "manual" and row["confidence"] is None


def test_properties_reject_removes_the_tag_and_it_never_comes_back(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    lapin = next(t for t in state.tags.list() if t.name == "Lapin")
    chips = show(pp, pid)
    chips[lapin.id].reject_btn.click()
    assert lapin.id not in show(pp, pid)
    assert all(t.name != "Lapin" for t in state.motifs.get(pid).tags)
    autotag_job.run(tagged.db, None, None, encoder=tagged.autotag.encoder, reclassify=True)      # relance
    assert all(t.name != "Lapin" for t in state.motifs.get(pid).tags)
    assert lapin.id not in show(pp, pid)


def test_properties_confirm_all_and_manual_tags_unchanged(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    pp.show_selection([pid])
    assert pp.add_tag_text("Fait main")                          # tag manuel : chip classique
    pp.show_selection([pid])
    manual = [c for c in pp.chips_one[0].findChildren(QToolButton) if c.accessibleName() == "Retirer le mot-clé Fait main"]
    assert manual
    pp.confirm_all_btn.click()
    assert show(pp, pid) == {} and not pp.confirm_all_btn.isVisibleTo(pp)
    assert {"Fait main", "Lapin", "Lettre A"} <= {t.name for t in state.motifs.get(pid).tags}


# --- arbre de familles ------------------------------------------------------------------------
@pytest.fixture
def panel(qtbot, tagged):
    state = CatalogueState(tagged)
    p = TagsPanel(tagged, state)
    qtbot.addWidget(p)
    p.resize(280, 600)
    p.show()
    return p


def top_texts(p):
    return [p.tree.topLevelItem(i).text(0) for i in range(p.tree.topLevelItemCount())]


def fam_id(p, name):
    return next(f.id for f in TagFamilyRepo(p._ctx.db).list() if f.name == name)


def tag_id(p, name):
    return next(t.id for t in p._state.tags.list() if t.name == name)


def test_tree_shows_special_entries_then_seeded_families(panel):
    texts = top_texts(panel)
    assert texts[0] == "Toutes" and texts[1].startswith("Sans étiquette")
    assert texts[2].startswith("✦ À valider  (")
    assert any(t.startswith("Animaux  (") for t in texts) and any(t.startswith("Pièces  (") for t in texts)
    assert len([t for t in texts if "  (" in t]) >= 14           # compteurs sur chaque nœud
    animaux = panel.tree.find(family_key(fam_id(panel, "Animaux")))
    assert animaux.childCount() >= 1 and animaux.icon(0).isNull() is False
    assert any(animaux.child(i).text(0).startswith("✦ Lapin") for i in range(animaux.childCount()))   # pose auto seule


def test_tree_family_crud_color_and_builtin_protection(panel, quiet_dialogs):
    fam = panel.create_family("Mes motifs", "#336699")
    assert fam is not None and any(t.startswith("Mes motifs  (") for t in top_texts(panel))
    assert panel.create_family("mes MOTIFS") is None             # doublon refusé, message
    assert quiet_dialogs[-1][0] == "notify"
    assert panel.rename_family_interactive(fam.id, "Mes broderies")
    assert TagFamilyRepo(panel._ctx.db).get(fam.id).name == "Mes broderies"
    assert panel.color_family_interactive(fam.id, "#112233")
    assert TagFamilyRepo(panel._ctx.db).get(fam.id).color == "#112233"
    t = panel.create("Chat perso", fam.id)
    assert panel._state.tags.get(t.id).family_id == fam.id
    assert panel.delete_family_interactive(fam.id)
    assert panel._state.tags.get(t.id).family_id is None         # passe en « Sans famille »
    assert any(x.startswith("Sans famille") for x in top_texts(panel))
    animaux = fam_id(panel, "Animaux")
    assert panel.delete_family_interactive(animaux) is False     # famille d'origine
    assert quiet_dialogs[-1][0] == "notify" and TagFamilyRepo(panel._ctx.db).get(animaux) is not None
    assert panel.rename_family_interactive(animaux, "Bêtes")     # mais renommable


def test_tree_double_click_and_buttons_act_on_the_current_family(panel):
    fam = panel.create_family("Brouillon")
    panel.select_family(fam.id)
    assert panel.rename_btn.isEnabled() and panel.delete_btn.isEnabled()
    assert panel.rename_interactive(None, "Brouillons")
    assert TagFamilyRepo(panel._ctx.db).get(fam.id).name == "Brouillons"
    assert panel.delete_interactive()
    assert TagFamilyRepo(panel._ctx.db).get(fam.id) is None


def test_tree_move_tag_by_drop_and_by_menu_and_in_batch(panel):
    fam = panel.create_family("Rangement")
    a, b = tag_id(panel, "Lapin"), tag_id(panel, "Alphabet")
    assert panel.handle_drop([a], family_key(fam.id), "on")      # glisser un tag sur une famille
    assert panel._state.tags.get(a).family_id == fam.id
    menu = panel.build_menu([b])
    move = next(act for act in menu.actions() if act.text().startswith("Déplacer vers"))
    sub = {x.text(): x for x in move.menu().actions()}
    assert "Rangement" in sub and "Sans famille" in sub and "Nouvelle famille…" in sub
    sub["Rangement"].trigger()
    assert panel._state.tags.get(b).family_id == fam.id
    assert panel.move_tags([a, b], None) == 2                    # lot
    assert panel._state.tags.get(a).family_id is None and panel._state.tags.get(b).family_id is None
    assert panel.handle_drop([a, b], family_key(None), "on") is False     # déjà sans famille : rien à faire


def test_tree_real_qt_drop_event_moves_the_tag(qtbot, panel):
    from PySide6.QtCore import QMimeData, QPoint, QPointF
    from PySide6.QtGui import QDropEvent
    fam = fam_id(panel, "Nature")
    a = tag_id(panel, "Lapin")
    panel.select_tag(a)
    panel.tree.scrollToItem(panel.tree.find(family_key(fam)))
    target = panel.tree.find(family_key(fam))
    pos = panel.tree.visualItemRect(target).center()
    ev = QDropEvent(QPointF(pos), Qt.DropAction.MoveAction, QMimeData(), Qt.MouseButton.LeftButton,
                    Qt.KeyboardModifier.NoModifier)
    seen = []
    panel.tree.drop_requested.connect(lambda d, t, w: seen.append((d, t, w)))
    panel.tree.dropEvent(ev)       # source hors de l'arbre : ignoré (jamais d'effet sans source interne)
    assert seen == [] and panel._state.tags.get(a).family_id != fam


def test_tree_merge_tags_with_confirmation(panel, quiet_dialogs):
    db = panel._ctx.db
    p1, p2 = pid_of(db, "A alphabet aout"), pid_of(db, "B alphabet aout")
    repo = panel._state.tags
    c1 = panel.create("chat")
    c2 = panel.create("Félin")
    repo.assign(c1.id, [p1])
    repo.assign(c2.id, [p2])
    quiet_dialogs.clear()
    assert panel.handle_drop([c1.id], c2.id, "on")               # glisser un tag sur un autre
    kind, args = quiet_dialogs[0]
    assert kind == "confirm" and "Fusionner" in args[0] + args[1] and "“chat”" in args[1] and "“Félin”" in args[1]
    assert repo.get(c1.id) is None
    assert {p1, p2} <= {m.id for m in MotifRepo(db).query(Filtres(tags_tous=(c2.id,)), "titre", 0, 50)}


def test_tree_merge_declined_and_menu_merge(panel, monkeypatch):
    repo = panel._state.tags
    x, y = panel.create("Alpha"), panel.create("Beta")
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: False)
    assert panel.merge_interactive([x.id], y.id) is False and repo.get(x.id) is not None
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(panel, "_choose_tag", lambda exclude: y.id)
    menu = panel.build_menu([x.id])
    next(a for a in menu.actions() if a.text() == "Fusionner dans…").trigger()
    assert repo.get(x.id) is None and repo.get(y.id) is not None


def test_tree_rename_color_and_delete_tag_still_work(panel):
    t = panel.create("Brodé")
    assert panel.rename_interactive(t.id, "Brodé main") and panel._state.tags.get(t.id).name == "Brodé main"
    assert panel.color_interactive(t.id, "#445566") and panel._state.tags.get(t.id).color == "#445566"
    assert panel.delete_interactive(t.id) and panel._state.tags.get(t.id) is None


def test_tree_reorder_family_by_drop_and_menu(panel):
    repo = TagFamilyRepo(panel._ctx.db)
    first, last = repo.list()[0], repo.list()[-1]
    assert panel.handle_drop([family_key(last.id)], family_key(first.id), "above")
    assert repo.list()[0].id == last.id
    panel.move_family(last.id, 1)
    assert repo.list()[1].id == last.id
    assert panel.handle_drop([family_key(first.id)], family_key(last.id), "below")
    ids = [f.id for f in repo.list()]
    assert ids.index(first.id) == ids.index(last.id) + 1


def test_tree_family_click_filters_with_tags_un(qtbot, panel):
    state = panel._state
    animaux = fam_id(panel, "Animaux")
    panel.select_family(animaux)
    assert state.tag_filter == family_filter(animaux)
    f = state.build_filtres()
    ids = tuple(t.id for t in state.tags.list() if t.family_id == animaux)
    assert set(f.tags_un) == set(ids) and f.tags_tous == () and not f.sans_tag
    n = MotifRepo(panel._ctx.db).count(f)
    assert 0 < n <= MotifRepo(panel._ctx.db).count(Filtres())
    panel.select_tag(tag_id(panel, "Lapin"))
    assert state.tag_filter == tag_id(panel, "Lapin") and state.build_filtres().tags_tous
    empty = panel.create_family("Vide")
    panel.select_family(empty.id)
    assert MotifRepo(panel._ctx.db).count(state.build_filtres()) == 0     # famille vide : aucun motif
    state.set_tag_filter(TAG_ALL)
    assert state.build_filtres().tags_un == ()


def test_tree_search_filters_families_and_tags(panel):
    panel.search.setText("lapin")
    labels = panel.visible_labels()
    assert any("Lapin" in l for l in labels) and not any(l.startswith("Pièces") for l in labels)
    assert any(l.startswith("Animaux") for l in labels)
    panel.search.setText("pieces")                                 # insensible aux accents : famille entière
    assert any(l.startswith("Pièces") for l in panel.visible_labels())
    panel.search.setText("zzzz")
    rest = [l for l in panel.visible_labels() if not l.startswith(("Toutes", "Sans étiquette", "✦ À valider"))]
    assert rest == []
    panel.search.setText("")
    assert any(l.startswith("Animaux") for l in panel.visible_labels())


def test_tree_pending_entry_filters_motifs_with_unconfirmed_auto_tags(qtbot, panel):
    state, db = panel._state, panel._ctx.db
    panel.select_key("pending")
    assert state.tag_filter == TAG_PENDING and state.build_filtres().a_valider
    total = MotifRepo(db).count(state.build_filtres())
    assert total == TagRepo(db).pending_units() > 0
    repo = TagRepo(db)
    for r in db.connection().execute("SELECT id FROM pattern WHERE lead_id IS NULL").fetchall():
        repo.confirm_all(r["id"])
    assert MotifRepo(db).count(state.build_filtres()) == 0
    state.notify_tags()
    assert state.tag_filter == TAG_ALL                              # l'entrée a disparu : retour à « Toutes »
    assert not any("À valider" in t for t in top_texts(panel))
    assert not any(panel.tree.find(t.id).text(0).startswith("✦") for t in state.tags.list())


def test_tree_marks_tags_that_only_exist_through_auto_poses(panel):
    lapin = tag_id(panel, "Lapin")
    assert panel.tree.find(lapin).text(0).startswith("✦ Lapin")
    pid = pid_of(panel._ctx.db, "A alphabet aout")
    panel._state.tags.assign(lapin, [pid])                          # une pose manuelle suffit à retirer la marque
    panel._state.notify_tags()
    assert not panel.tree.find(lapin).text(0).startswith("✦")


def test_tree_shows_analysis_progress_and_notice(qtbot, panel):
    svc = panel._ctx.autotag
    svc.started.emit()
    assert panel.status.isVisibleTo(panel) and panel.cancel_btn.isVisibleTo(panel)
    svc.progress.emit(3, 10)
    assert "3 / 10" in panel.status.text()
    svc.finished.emit(None)
    assert not panel.status.isVisibleTo(panel)
    svc.notice.emit("Modèle introuvable")
    assert "introuvable" in panel.status.text()


# --- Paramètres -------------------------------------------------------------------------------
@pytest.fixture
def settings(qtbot, tagged):
    g = GeneralSettings(tagged)
    qtbot.addWidget(g)
    g.resize(640, 700)
    g.show()
    return g


def test_settings_switch_sensitivity_and_counter(qtbot, settings, tagged):
    n = TagRepo(tagged.db).pending_count()
    assert settings.autotag_count.text() == f"{n} tags à valider"
    assert settings.autotag_switch.isChecked() is False             # la fixture a coupé le réglage
    settings.autotag_switch.setChecked(True)
    assert tagged.autotag.enabled is True
    wait_idle(qtbot, tagged)                                        # l'activation relance l'analyse restante
    settings.autotag_switch.setChecked(False)
    assert tagged.settings.get("autotag_enabled") is False and not settings.autotag_run_btn.isEnabled()
    for key in ("prudente", "large", "normale"):
        settings.sens_radios[key].click()
        assert tagged.autotag.sensitivity == key and tagged.settings.get("autotag_sensitivity") == key
    from core.settings import GLOBAL_KEYS
    assert {"autotag_enabled", "autotag_sensitivity"} <= GLOBAL_KEYS


def test_settings_rerun_reclassifies_with_current_sensitivity(qtbot, settings, tagged):
    tagged.autotag.set_enabled(True)
    settings.refresh_autotags()
    TagRepo(tagged.db).clear_auto()
    settings.sens_radios["large"].click()
    calls = []
    tagged.autotag.finished.connect(calls.append)
    assert settings.rerun_autotags()
    assert not settings.autotag_run_btn.isEnabled()                 # pendant l'analyse
    qtbot.waitUntil(ok(lambda: calls), timeout=30000)
    qtbot.waitUntil(ok(lambda: settings.autotag_run_btn.isEnabled()), timeout=5000)
    assert calls[0].processed > 20 and TagRepo(tagged.db).pending_count() > 0
    assert settings.autotag_count.text().endswith("à valider")


def test_settings_clear_unconfirmed_asks_for_confirmation(qtbot, settings, tagged, monkeypatch):
    repo = TagRepo(tagged.db)
    pid = pid_of(tagged.db, "A alphabet aout")
    repo.confirm_all(pid)
    n = repo.pending_count()
    assert n > 0
    seen = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: seen.append(a[1:]) or False)
    assert settings.clear_autotags() is False and repo.pending_count() == n     # refusé : rien ne change
    assert str(n) in seen[0][1]
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    changed = []
    tagged.autotag.changed.connect(lambda: changed.append(1))
    assert settings.clear_autotags() is True and changed
    assert repo.pending_count() == 0 and settings.autotag_count.text() == "0 tag à valider"
    assert not settings.autotag_clear_btn.isEnabled()
    assert any(t.name == "Lettre A" for t in repo.list())           # confirmés : conservés


def test_autotag_progress_and_result_reach_status_bar_and_toast(qtbot, dwin, ctx, monkeypatch):
    """Câblage MainWindow : progression dans la barre d'état, toast du nombre de tags ajoutés."""
    from types import SimpleNamespace
    said = []
    monkeypatch.setattr(dwin.toast, "say", lambda m, *a, **k: said.append(m))
    ctx.autotag.started.emit()
    assert dwin.index_label.text() == "Tags automatiques…"
    ctx.autotag.progress.emit(3, 10)
    assert dwin.index_label.text() == "Tags automatiques : 3 / 10"
    ctx.autotag.finished.emit(SimpleNamespace(tags_added=2, cancelled=False))
    assert dwin.index_label.text() == "" and said[-1].startswith("2 tags automatiques ajoutés")
    ctx.autotag.notice.emit("Modèle absent")
    assert said[-1] == "Modèle absent"
