"""Tags automatiques : service d'arrière-plan, pastilles de Propriétés, arbre de familles, Paramètres.

Faux encodeur injecté (`ctx.autotag.encoder`) : aucun modèle réel, aucune boîte modale réelle."""
import threading

import pytest
from PySide6.QtWidgets import QMenu
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QToolButton

from core import autotag_job, grouping, vision
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.repos import MotifRepo, TagRepo
from core.repos.tag_families import TagFamilyRepo
from ui import dialogs
from ui.state import CatalogueState, TAG_ALL, TAG_EMPTY, TAG_NONE, TAG_PENDING, family_filter
from ui.widgets.general_settings import GeneralSettings
from ui.widgets.properties import PropertiesPanel
from ui.widgets.tag_chip import ClassifyChip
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


@pytest.fixture
def run_spy(monkeypatch):
    """Enregistre chaque exécution du moteur (`reclassify`) tout en l'exécutant réellement."""
    calls, real = [], autotag_job.run

    def spy(*a, **k):
        calls.append(bool(k.get("reclassify")))
        return real(*a, **k)

    monkeypatch.setattr(autotag_job, "run", spy)
    return calls


def test_full_pass_queues_during_indexing_and_is_deduplicated(qtbot, indexed, run_spy):
    """Refresh : UNE seule passe après l'indexation, en reclassify (pas de seconde passe automatique)."""
    svc = indexed.autotag
    svc.set_enabled(True)
    assert indexed.indexing.start(force=True)
    assert svc.start_full_pass(reason="refresh") is True and svc.full_pass_pending and not svc.running
    wait_idle(qtbot, indexed)
    qtbot.wait(150)
    assert run_spy == [True] and not svc.full_pass_pending
    res = svc.last_result
    assert res.processed > 20 and not res.cancelled
    n = indexed.db.connection().execute("SELECT count(*) FROM pattern_vision WHERE length(embedding)>0").fetchone()[0]
    assert n > 20                                           # empreintes manquantes calculées par la passe


def test_full_pass_idle_runs_reclassify_replaces_running_pass_and_respects_switch(qtbot, indexed, run_spy):
    svc = indexed.autotag
    assert svc.start_full_pass() is False and run_spy == []        # interrupteur coupé : refusée, rien en file
    assert not svc.full_pass_pending
    svc.set_enabled(True)
    with qtbot.waitSignal(svc.finished, timeout=30000):
        assert svc.start_full_pass() is True                       # inactif : part tout de suite
    assert run_spy == [True]
    indexed.db.connection().execute("DELETE FROM pattern_vision")      # à ré-encoder : l'analyse simple bloque sur la porte
    gate = threading.Event()
    indexed.autotag.encoder = FakeEncoder(gate)
    assert svc.start()                                             # analyse simple en cours...
    qtbot.waitUntil(ok(lambda: indexed.autotag.encoder.calls >= 1), timeout=10000)
    assert svc.start_full_pass() is True                           # ...remplacée par la passe complète
    gate.set()
    wait_idle(qtbot, indexed)
    qtbot.wait(150)
    assert run_spy == [True, False, True] and not svc.full_pass_pending


def test_full_pass_dropped_when_indexing_is_cancelled(qtbot, indexed, run_spy):
    svc = indexed.autotag
    svc.set_enabled(True)
    svc._full_pending = True
    svc._after_indexing(type("R", (), {"cancelled": True})())
    assert not svc.full_pass_pending and run_spy == []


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
    return {c.tag_id: c for c in pp.chips_one[0].findChildren(ClassifyChip) if c.state == "proposed"}


def test_properties_auto_chips_are_distinct_with_tooltips(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    state.set_selection([pid])
    chips = show(pp, pid)
    names = {c.label.text(): c for c in chips.values()}
    assert "Lettre A" in names and "Lapin" in names                 # plus de préfixe décoratif
    assert "d'après le nom du fichier" in names["Lettre A"].toolTip()
    assert "(vision, " in names["Lapin"].toolTip() and "%" in names["Lapin"].toolTip()
    assert names["Lapin"].property("state") == "proposed" and not names["Lapin"].x_btn.isVisibleTo(pp)
    assert pp.confirm_all_btn.isVisibleTo(pp)


def validated(pp):
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return {c.tag_id: c for c in pp.chips_one[0].findChildren(ClassifyChip) if c.state == "ok"}


def test_properties_click_validates_then_reclick_unvalidates(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    lapin = next(t for t in state.tags.list() if t.name == "Lapin")
    state.set_selection([pid])
    conn = tagged.db.connection()
    before = tuple(conn.execute("SELECT source, confidence FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                                (pid, lapin.id)).fetchone())
    show(pp, pid)[lapin.id].clicked.emit(lapin.id)
    assert lapin.id not in show(pp, pid)                       # plus proposée…
    chip = validated(pp)[lapin.id]                             # …mais pastille pleine « ✓ » cliquable
    assert chip.label.text() == "✓ Lapin"
    assert conn.execute("SELECT source FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                        (pid, lapin.id)).fetchone()[0] == "manual"
    chip.clicked.emit(lapin.id)                                # re-clic : dévalidé
    assert lapin.id in show(pp, pid) and lapin.id not in validated(pp)
    assert tuple(conn.execute("SELECT source, confidence FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                              (pid, lapin.id)).fetchone()) == before


def test_properties_validation_is_forgotten_on_another_motif(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    lapin = next(t for t in state.tags.list() if t.name == "Lapin")
    state.set_selection([pid])
    show(pp, pid)[lapin.id].clicked.emit(lapin.id)
    pp.show_selection([])
    pp.show_selection([pid])
    assert lapin.id not in validated(pp)                       # tag manuel ordinaire hors session


def test_properties_confirm_all_and_manual_tags_unchanged(props, tagged):
    pp, state = props
    pid = pid_of(tagged.db, "A alphabet aout")
    pp.show_selection([pid])
    assert pp.add_tag_text("Fait main")                          # tag manuel : chip classique
    pp.show_selection([pid])
    manual = [c for c in pp.chips_one[0].findChildren(QToolButton) if c.accessibleName() == "Retirer le tag Fait main"]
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


def test_panneau_detruit_ne_reagit_plus_aux_tags_auto(tagged, monkeypatch):
    import shiboken6
    state = CatalogueState(tagged)
    appels = []
    monkeypatch.setattr(state, "notify_tags", lambda: appels.append(1))
    p = TagsPanel(tagged, state)                        # hors qtbot.addWidget : on le détruit nous-mêmes
    shiboken6.delete(p)
    tagged.autotag.changed.emit()
    assert appels == []                                 # un lambda resterait connecté après la destruction


def top_texts(p):
    return [p.tree.topLevelItem(i).text(0) for i in range(p.tree.topLevelItemCount())]


def fam_id(p, name):
    return next(f.id for f in TagFamilyRepo(p._ctx.db).list() if f.name == name)


def tag_id(p, name):
    return next(t.id for t in p._state.tags.list() if t.name == name)


def test_deleting_several_tags_asks_once_and_notifies_once(panel, quiet_dialogs):
    ids = [panel._state.tags.create(n).id for n in ("kw1", "kw2", "kw3")]
    calls = []
    panel._state.tags_changed.connect(lambda: calls.append(1))
    quiet_dialogs.clear()
    assert panel.delete_many_interactive(ids)
    confirms = [c for c in quiet_dialogs if c[0] == "confirm"]
    assert len(confirms) == 1 and confirms[0][1][1] == "Supprimer 3 tags ?" and len(calls) == 1
    assert not {t.id for t in panel._state.tags.list()} & set(ids)


def test_tag_counts_follow_the_search_and_tag_filter_intersects_it(panel):
    st, repo = panel._state, MotifRepo(panel._ctx.db)
    def narrowed(t):                                  # (titre d'un motif du tag, résultats restants) si la recherche en écarte
        for m in repo.query(Filtres(tags_tous=(t.id,), inclure_illisibles=False), limit=5):
            n = repo.count(Filtres(texte=m.title, tags_tous=(t.id,), inclure_illisibles=False))
            if 1 <= n < t.count:
                return m.title, n
    tag, (title, want) = next((t, r) for t in st.tags.list() if t.count >= 2 and (r := narrowed(t)))
    st.set_texte(title)
    panel._text_moved()
    assert panel.tree.find(tag.id).text(0) == f"{tag.name}  ({want})"
    st.set_tag_filter(tag.id)
    assert st.texte == title and repo.count(st.build_filtres()) == want      # tag ∩ recherche
    st.set_texte("")
    panel._text_moved()
    assert panel.tree.find(tag.id).text(0) == f"{tag.name}  ({tag.count})"


def test_tree_shows_special_entries_then_seeded_families(panel):
    panel.empty_btn.setChecked(True)                               # familles d'origine vides incluses
    texts = top_texts(panel)
    assert "Toutes" not in texts                                   # plus d'entrée « Toutes »
    assert texts[-2].startswith("Sans tag  (") and texts[-1].startswith("À valider  (")   # sous les familles
    assert texts[-3].startswith("Modèles importés  (")                                     # au-dessus de « Sans tag »
    assert texts[-4] == ""                                                                  # filet de séparation
    assert any(t.startswith("Animaux  (") for t in texts) and any(t.startswith("Pièces  (") for t in texts)
    assert len([t for t in texts if "  (" in t]) >= 14           # compteurs sur chaque nœud
    animaux = panel.tree.find(family_key(fam_id(panel, "Animaux")))
    assert animaux.childCount() >= 1 and animaux.icon(0).isNull() is False
    assert any(animaux.child(i).text(0).startswith("Lapin") and animaux.child(i).font(0).italic() for i in range(animaux.childCount()))   # pose auto seule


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
    assert panel.rename_btn.isEnabled()
    assert not hasattr(panel, "delete_btn") and not hasattr(panel, "family_btn")     # via clic droit / menu « … »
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
    assert kind == "confirm" and "Fusionner" in args[0] + args[1] and "“Chat”" in args[1] and "“Félin”" in args[1]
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
    panel.empty_btn.setChecked(True)
    panel.search.setText("lapin")
    labels = panel.visible_labels()
    assert any("Lapin" in l for l in labels) and not any(l.startswith("Pièces") for l in labels)
    assert any(l.startswith("Animaux") for l in labels)
    panel.search.setText("pieces")                                 # insensible aux accents : famille entière
    assert any(l.startswith("Pièces") for l in panel.visible_labels())
    panel.search.setText("zzzz")
    rest = [l for l in panel.visible_labels() if not l.startswith(("Modèles importés", "Sans tag", "À valider"))]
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
    assert state.tag_filter == TAG_PENDING                          # reste ouverte (« Tout est classé » + retour proposé)
    assert any(t.startswith("À valider  (0)") for t in top_texts(panel))
    state.set_scope("all")                                          # retour à la bibliothèque : l'entrée disparaît
    assert state.tag_filter == TAG_ALL and not any("À valider" in t for t in top_texts(panel))
    assert not any(panel.tree.find(t.id).font(0).italic() for t in state.tags.list())


def test_tree_empty_entry_lists_near_empty_motifs_last(panel):
    state, db = panel._state, panel._ctx.db
    assert not any(t.startswith("Vignette vide") for t in top_texts(panel))      # aucun vide : pas d'entrée
    before = MotifRepo(db).count(state.build_filtres())
    pid = db.connection().execute("SELECT id FROM pattern WHERE lead_id IS NULL LIMIT 1").fetchone()["id"]
    db.connection().execute("UPDATE pattern SET stitch_count = 5 WHERE id = ? OR lead_id = ?", (pid, pid))
    state.notify_tags()
    assert top_texts(panel)[-1].startswith("Vignette vide  (1)")                 # sous « Sans tag » / « À valider »
    assert MotifRepo(db).count(state.build_filtres()) == before - 1             # retiré de la grille principale
    panel.select_key("empty")
    assert state.tag_filter == TAG_EMPTY and state.build_filtres().seulement_vides
    assert MotifRepo(db).count(state.build_filtres()) == 1


def test_tree_marks_tags_that_only_exist_through_auto_poses(panel):
    lapin = tag_id(panel, "Lapin")
    assert panel.tree.find(lapin).text(0).startswith("Lapin") and panel.tree.find(lapin).font(0).italic()
    pid = pid_of(panel._ctx.db, "A alphabet aout")
    panel._state.tags.assign(lapin, [pid])                          # une pose manuelle suffit à retirer la marque
    panel._state.notify_tags()
    assert not panel.tree.find(lapin).font(0).italic()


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
    assert dwin.index_label.text().replace("\u00a0", " ").replace("\u202f", " ") == "Tags automatiques…"
    ctx.autotag.progress.emit(3, 10)
    assert dwin.index_label.text().replace("\u00a0", " ").replace("\u202f", " ") == "Tags automatiques : 3 / 10"
    ctx.autotag.finished.emit(SimpleNamespace(tags_added=2, cancelled=False))
    assert dwin.index_label.text() == "" and said[-1].startswith("2 tags automatiques ajoutés")
    ctx.autotag.finished.emit(SimpleNamespace(tags_added=2, cancelled=False, new_tags=["a", "b"],
                                              new_families=["Noël"]))
    assert "2 nouveaux tags : a, b (+1 catégorie : Noël)" in said[-1]
    ctx.autotag.notice.emit("Modèle absent")
    assert said[-1] == "Modèle absent"


def test_tree_hides_empty_tags_and_families_unless_toggled(panel):
    repo, fams = panel._state.tags, TagFamilyRepo(panel._ctx.db)
    pid = panel._ctx.db.connection().execute("SELECT id FROM pattern LIMIT 1").fetchone()[0]
    fam = fams.create("Zzfam")
    used, unused = repo.create("Zzutilise", family_id=fam.id), repo.create("Zzinutile", family_id=fam.id)
    repo.assign(used.id, [pid])
    fams.create("Zzvide")
    panel._state.notify_tags()
    labels = " | ".join(panel.visible_labels())
    assert "Zzutilise" in labels and "Zzinutile" not in labels and "Zzvide" not in labels
    panel.empty_btn.setChecked(True)
    labels = " | ".join(panel.visible_labels())
    assert "Zzinutile" in labels and "Zzvide" in labels
    panel.empty_btn.setChecked(False)
    repo.unassign(used.id, [pid])
    panel._state.notify_tags()
    labels = " | ".join(panel.visible_labels())
    assert "Zzutilise" not in labels and "Zzfam" not in labels


def test_search_magnifier_toggles_field_below_header(panel):
    assert panel.search_open is False and panel.search_row.isHidden()
    panel.search_btn.click()
    assert panel.search_open and not panel.search_row.isHidden()
    panel.search.setText("lapin")
    assert panel.visible_labels() != []
    panel.search.setText("zzzz")
    assert all(not t for t in panel.visible_labels()[3:])
    panel.search_btn.click()                                       # loupe : efface et masque
    assert not panel.search_open and panel.search.text() == "" and panel.search_row.isHidden()
    panel.set_search_open(True)
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    panel.search.setText("a")
    QTest.keyClick(panel.search, Qt.Key.Key_Escape)                # Échap : efface et masque
    assert not panel.search_open and panel.search.text() == "" and not panel.search_btn.isChecked()
    menu = panel.build_menu([])
    assert {a.text() for a in menu.actions()} >= {"Nouveau tag…", "Nouvelle famille…"}
    blk = QMenu()
    panel.block_menu(blk)
    assert {"Supprimer…", "Nouvelle famille…"} <= {a.text() for a in blk.actions()}


def test_tree_height_is_content_height(panel):
    from ui.widgets.tag_tree import ROW_HEIGHT
    n = sum(1 + (node.childCount() if node.isExpanded() else 0) for node in
            (panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())) if not node.isHidden())
    assert panel.tree.content_height() == n * ROW_HEIGHT + 2 * panel.tree.frameWidth()
    assert panel.content_height() >= panel.tree.content_height()


def test_share_heights_rule():
    from ui.widgets.sidebar import share_heights
    assert share_heights([100, 400], [112, 112], 600) == [100, 400]          # tout tient : hauteur de contenu
    assert share_heights([100, 900], [112, 112], 600) == [100, 500]          # le court garde son contenu, le long le reste
    assert share_heights([900, 900], [112, 112], 600) == [300, 300]          # tous deux dépassent : partage équilibré


# --- navigation exclusive et mode classement ----------------------------------------------------
def _settled(w):
    return lambda: not w.state.query_pending and not w.state.debounce.isActive()


def _auto(name, family="Animaux", conf=0.9):
    from types import SimpleNamespace
    return SimpleNamespace(name_fr=name, family=family, source="auto_vision", confidence=conf)


def test_navigation_is_exclusive_between_library_folders_and_tags(qtbot, dwin):
    st, tp = dwin.state, dwin.tags_panel
    tag = tp.create("Exclusif")
    assert dwin.library.selectedItems() == [dwin.library.all_item] and tp.tree.selectedItems() == []
    tp.select_tag(tag.id)                                           # un tag : plus rien de sélectionné ailleurs
    assert st.tag_filter == tag.id and st.scope == "all"
    assert dwin.library.selectedItems() == [] and dwin.sidebar.selectedItems() == []
    assert [tp.tree.key_of(i) for i in tp.tree.selectedItems()] == [tag.id]
    dwin.library.setCurrentItem(dwin.library.all_item)              # « Tous les motifs » : même portée, filtre effacé
    assert st.tag_filter == TAG_ALL and tp.tree.selectedItems() == []
    assert dwin.library.selectedItems() == [dwin.library.all_item]
    tp.select_family(next(f.id for f in TagFamilyRepo(dwin._ctx.db).list()))   # famille : idem
    assert is_family(st.tag_filter) and dwin.library.selectedItems() == []
    root = dwin.sidebar.topLevelItem(0)                            # un dossier : le filtre de tag est effacé
    root.setSelected(True)
    assert st.tag_filter == TAG_ALL and st.scope == "folder" and tp.tree.selectedItems() == []
    tp.select_key("none")                                           # classement : le dossier est désélectionné
    assert st.scope == "all" and st.selected_dir is None and dwin.sidebar.selectedItems() == []
    dwin.library.setCurrentItem(dwin.library.fav_item)
    assert st.tag_filter == TAG_ALL and tp.tree.selectedItems() == [] and dwin.library.selectedItems()


def is_family(v):
    from ui.state import is_family_filter
    return is_family_filter(v)


def test_none_entry_sits_below_families_and_no_all_entry(dwin):
    tp = dwin.tags_panel
    dwin.state.tags.create("Zeta")
    tp.refresh()
    labels = tp.visible_labels()
    assert "Toutes" not in labels and labels[-1].startswith("Sans tag")
    assert tp.tree.topLevelItem(tp.tree.topLevelItemCount() - 2).data(0, 256) == "imported"  # « Modèles importés »
    assert tp.tree.topLevelItem(tp.tree.topLevelItemCount() - 3).data(0, 256) == "sep"      # filet discret
    from ui.widgets.sidebar import BLOCKS
    assert dict(BLOCKS)["tags"] == "Tags"


def test_classify_none_selects_first_thumb_fixed_bar_and_next_after_validation(qtbot, dwin):
    st, tp, cp = dwin.state, dwin.tags_panel, dwin.classify
    tp.select_key("none")
    qtbot.waitUntil(ok(lambda: _settled(dwin)() and dwin.grid.motifs.rows and len(st.selection) == 1), timeout=8000)
    first = dwin.grid.motifs.rows[0].id
    assert st.selection == [first] and dwin.right.overlay_on and not dwin.right.strip.isVisibleTo(dwin.right)
    assert dwin.right.stack.currentWidget() is cp and cp.mode == TAG_NONE
    assert cp.action_btn.text() == "Valider et suivant" and cp.counter.text() == "32 restants"
    assert not cp.action_btn.isEnabled() and "⌥↩" in cp.action_btn.toolTip()
    # rien d'autre que nom / visuel / détails / validation : pas de notes, couleurs, envoi, historique
    assert not hasattr(cp, "notes") and not hasattr(cp, "table") and not hasattr(cp, "send_btn")
    assert cp.sugg_buttons.keys() == {"Typographie", "Forme géométrique", "Motif décoratif", "Ornements"}
    fam = TagFamilyRepo(dwin._ctx.db).by_name("Style")
    assert fam is not None and {t.name for t in st.tags.list() if t.family_id == fam.id} >= set(cp.sugg_buttons)
    bar_y = cp.action_btn.mapTo(cp, cp.action_btn.rect().topLeft()).y()
    cp.sugg_buttons["Typographie"].click()                          # un clic : tag posé, motif encore dans la liste
    assert cp.can_validate and cp.action_btn.isEnabled() and dwin.grid.motifs.row_of(first) == 0
    assert cp.action_btn.mapTo(cp, cp.action_btn.rect().topLeft()).y() == bar_y            # même endroit
    assert [t.name for t in st.motifs.get(first).tags] == ["Typographie"]
    second = dwin.grid.motifs.rows[1].id
    assert dwin.validate_classify()                                 # ⌥↩ : le motif quitte « Sans tag », le suivant est pris
    qtbot.waitUntil(ok(lambda: st.total == 31 and _settled(dwin)() and st.selection == [second]), timeout=8000)
    assert dwin.grid.motifs.row_of(first) == -1 and cp.counter.text() == "31 restants"
    assert dwin.act_validate.shortcuts()[0].toString() == "Alt+Return"
    assert any(dwin.act_validate in m.actions() for m in dwin.menuBar().findChildren(QMenu))     # menu « Motif »


def test_classify_none_all_done_shows_message_and_back(qtbot, dwin):
    st, tp = dwin.state, dwin.tags_panel
    repo = st.tags
    t = repo.create("Tout")
    repo.assign(t.id, [m.id for m in st.motifs.query(Filtres(), "titre", 0, 100)])
    tp.select_key("none")
    qtbot.waitUntil(ok(lambda: _settled(dwin)() and st.total == 0), timeout=8000)
    assert dwin.message_label.text() == "Tout est classé" and dwin.message_btn.text() == "Retour à la bibliothèque"
    assert dwin.grid_stack.currentIndex() == 1 and dwin.classify.stack.currentIndex() == 2
    dwin.message_btn.click()
    qtbot.waitUntil(ok(lambda: st.tag_filter == TAG_ALL and not dwin.right.overlay_on), timeout=8000)
    assert dwin.right.strip.isVisibleTo(dwin.right) and dwin.library.selectedItems() == [dwin.library.all_item]


def test_classify_pending_grouped_chips_confirm_reject_and_validate_all(qtbot, dwin):
    st, tp, cp = dwin.state, dwin.tags_panel, dwin.classify
    rows = st.motifs.query(Filtres(), "titre", 0, 100)
    p1, p2 = rows[0].id, rows[1].id
    st.tags.apply_auto(p1, [_auto("Lapin"), _auto("Renard"), _auto("Rose", "Plantes et fleurs")])
    st.tags.apply_auto(p2, [_auto("Chat")])
    st.notify_tags()
    tp.select_key("pending")
    qtbot.waitUntil(ok(lambda: _settled(dwin)() and st.total == 2 and st.selection == [p1]), timeout=8000)
    assert cp.mode == TAG_PENDING and cp.action_btn.text() == "Tout valider" and cp.counter.text() == "2 restants"
    assert cp.group_titles == ["Animaux", "Plantes et fleurs"] and len(cp.chips) == 3
    assert all(c.state == "proposed" for c in cp.chips)
    lapin = next(c for c in cp.chips if c.tag_id == next(t.id for t in st.tags.list() if t.name == "Lapin"))
    lapin.clicked.emit(lapin.tag_id)                                # clic = validé (manuel), chip « validé »
    assert {c.label.text() for c in cp.chips if c.state == "ok"} == {"✓ Lapin"}
    assert st.motifs.get(p1) and any(t.name == "Lapin" for t in st.motifs.get(p1).tags)
    assert all(a.tag.name != "Lapin" for a in st.tags.auto_tags_unit(p1))
    renard = next(c for c in cp.chips if c.label.text().endswith("Renard"))
    renard.removed.emit(renard.tag_id)                              # × = rejeté, ne revient jamais
    assert all(not c.label.text().endswith("Renard") for c in cp.chips)
    assert st.tags.pending_units() == 2 and dwin.grid.motifs.row_of(p1) == 0                # grille intacte pour l'instant
    assert cp.add_tag("Fait main") and any(c.label.text() == "✓ Fait main" for c in cp.chips)
    assert dwin.validate_classify()                                 # « Tout valider » : Rose confirmé, p1 quitte la liste
    qtbot.waitUntil(ok(lambda: st.total == 1 and _settled(dwin)() and st.selection == [p2]), timeout=8000)
    assert all(a.tag.name != "Rose" for a in st.tags.auto_tags_unit(p1))
    assert {t.name for t in st.motifs.get(p1).tags} >= {"Lapin", "Rose", "Fait main"}
    assert not any(t.name == "Renard" for t in st.motifs.get(p1).tags)
    assert dwin.validate_classify()
    qtbot.waitUntil(ok(lambda: st.total == 0 and _settled(dwin)()), timeout=8000)
    assert dwin.classify.stack.currentIndex() == 2 and dwin.classify.counter.text() == "Tout est classé"


def _pending_two(qtbot, dwin, first_tags):
    """p1 avec `first_tags`, p2 avec « Chat » seul ; entrée « À valider » ouverte sur p1."""
    st = dwin.state
    rows = st.motifs.query(Filtres(), "titre", 0, 100)
    p1, p2 = rows[0].id, rows[1].id
    st.tags.apply_auto(p1, first_tags)
    st.tags.apply_auto(p2, [_auto("Chat")])
    st.notify_tags()
    dwin.tags_panel.select_key("pending")
    qtbot.waitUntil(ok(lambda: _settled(dwin)() and st.total == 2 and st.selection == [p1]), timeout=8000)
    return p1, p2


def test_classify_pending_single_tag_click_validates_and_moves_on(qtbot, dwin):
    st, cp = dwin.state, dwin.classify
    p1, p2 = _pending_two(qtbot, dwin, [_auto("Lapin")])
    cp.chips[0].clicked.emit(cp.chips[0].tag_id)                    # seul tag proposé : clic = valider + suivant
    qtbot.waitUntil(ok(lambda: st.total == 1 and _settled(dwin)() and st.selection == [p2]), timeout=8000)
    assert st.tags.pending_units() == 1 and {t.name for t in st.motifs.get(p1).tags} == {"Lapin"}
    lapin = next(t for t in st.tags.list() if t.name == "Lapin")
    fam = tuple(t.id for t in st.tags.list() if t.family_id == lapin.family_id)           # sa famille (Animaux)
    assert lapin.family_id is not None and p1 in [m.id for m in st.motifs.query(Filtres(tags_un=fam), "titre", 0, 10)]


def test_classify_pending_several_tags_click_keeps_current_behaviour(qtbot, dwin):
    st, cp = dwin.state, dwin.classify
    p1, _p2 = _pending_two(qtbot, dwin, [_auto("Lapin"), _auto("Renard")])
    cp.chips[0].clicked.emit(cp.chips[0].tag_id)
    assert st.selection == [p1] and st.tags.pending_units() == 2    # le motif reste, l'autre tag attend
    assert sum(c.state == "ok" for c in cp.chips) == 1 and sum(c.state == "proposed" for c in cp.chips) == 1


def test_classify_pending_skip_keeps_motif_and_selects_next(qtbot, dwin):
    st, cp = dwin.state, dwin.classify
    p1, p2 = _pending_two(qtbot, dwin, [_auto("Lapin"), _auto("Renard")])
    assert cp.skip_btn.isVisibleTo(cp)
    cp.skip_btn.click()
    qtbot.waitUntil(ok(lambda: _settled(dwin)() and st.selection == [p2]), timeout=8000)
    assert st.total == 2 and st.tags.pending_units() == 2 and dwin.grid.motifs.row_of(p1) >= 0


def test_properties_skip_button_under_confirm_all_selects_next(qtbot, dwin):
    st, pp = dwin.state, dwin.properties
    rows = st.motifs.query(Filtres(), "titre", 0, 100)
    p1 = rows[0].id
    st.tags.apply_auto(p1, [_auto("Lapin")])
    st.notify_tags()
    qtbot.waitUntil(ok(_settled(dwin)), timeout=8000)
    st.set_selection([p1])
    assert pp.skip_btn.isVisibleTo(pp) and pp.skip_btn.y() > pp.confirm_all_btn.y()
    pp.skip_btn.click()
    assert st.selection == [dwin.grid.motifs.rows[1].id] and st.tags.pending_units() == 1


def test_classify_panel_has_no_tabs_in_other_entries_tabs_unchanged(qtbot, dwin):
    tp = dwin.tags_panel
    tag = tp.create("Normal")
    tp.select_tag(tag.id)
    assert not dwin.right.overlay_on and dwin.right.strip.isVisibleTo(dwin.right)
    assert not dwin.act_validate.isEnabled()
    tp.select_key("none")
    assert dwin.right.overlay_on and dwin.act_validate.isEnabled()
    dwin.show_tab("favorites")                                      # raccourcis d'onglets ignorés en classement
    assert dwin.right.stack.currentWidget() is dwin.classify
    tp.select_tag(tag.id)
    assert dwin.right.stack.currentWidget() is dwin.properties and dwin.right.current_id == "properties"


def test_preview_background_is_paper_in_night(dwin):
    """Aperçu (classement, Propriétés) : fond papier clair dans les deux thèmes (traits sombres lisibles en nuit)."""
    from PySide6.QtWidgets import QApplication
    from ui.theme import controller as tc, tokens as tk
    for mode, t in ((tc.NUIT, tk.NUIT), (tc.JOUR, tk.JOUR)):
        dwin.theme.set_mode(mode)
        assert f'QLabel[role="preview"] {{ background: {t.paper};' in QApplication.instance().styleSheet()
        assert dwin.classify.preview.property("role") == dwin.properties.preview.property("role") == "preview"


def test_settings_destroyed_ignores_autotag_signals(qtbot, tagged):
    """Panneau des Paramètres fermé puis un motif ajouté : l'analyse ne doit plus toucher ses boutons détruits."""
    from shiboken6 import delete
    g = GeneralSettings(tagged)
    delete(g)
    a = tagged.autotag
    a.changed.emit(); a.started.emit(); a.failed.emit(""); a.finished.emit(None); a.card_started.emit(1)
