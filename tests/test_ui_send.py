"""Envoi vers Bernina : UI de bout en bout (simulation et réseau), fichiers sur la clé, stockage."""
import time

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtWidgets import QCheckBox, QLabel

from core import contract as c
from core.key_client import KeyClient
from ui import dialogs
from ui.widgets.send_fx import Badge
from ui.widgets.send_dialog import ACT_CONVERT, ACT_INF, ACT_SIBLING, ACT_SKIP, COL_ACTION, COL_NAME, SendDialog


def ok(cond):
    return lambda: bool(cond())


def select_ids(w, ids):
    sel = w.grid.selectionModel()
    sel.clearSelection()
    for i in ids:
        sel.select(w.grid.motifs.index(w.grid.motifs.row_of(i)), QItemSelectionModel.SelectionFlag.Select)


def exp_ids(w, n=2):
    return [m.id for m in w.grid.motifs.rows if m.format == "exp"][:n]


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    calls = []
    monkeypatch.setattr(dialogs, "notify", lambda *a, **k: calls.append(("notify", a[1:])))
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: calls.append(("confirm", a)) or True)
    return calls


@pytest.fixture
def sim(qtbot, dwin, ctx):
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    return dwin


def open_dialog(qtbot, w, ids, enabled=True):
    """`enabled` : l'action d'envoi doit être disponible (lien prêt et carte avec EXP) ; sinon elle doit
    être désactivée avec sa raison, et le dialogue reste ouvrable (il explique le blocage)."""
    select_ids(w, ids)
    qtbot.waitUntil(ok(lambda: w.state.selection == ids), timeout=3000)
    if enabled:
        assert w.act_send.isEnabled() and w.properties.send_btn.isEnabled() or len(ids) > 1
    else:
        assert not w.act_send.isEnabled() and not w.properties.send_btn.isEnabled()
    dlg = w.open_send()
    assert isinstance(dlg, SendDialog)
    qtbot.waitUntil(ok(lambda: dlg._loaded), timeout=8000)
    if dlg.eligible_items():                                # l'étape « couleurs » précède la confirmation
        assert dlg.pages.currentWidget() is dlg.colors_page
        dlg.skip_colors()                                   # « Passer cette étape »
    assert dlg.pages.currentWidget() is dlg.send_page
    return dlg


def test_send_disabled_without_selection_and_shortcut(qtbot, dwin):
    select_ids(dwin, [])
    qtbot.waitUntil(ok(lambda: not dwin.state.selection))
    assert not dwin.act_send.isEnabled()
    assert {s.toString() for s in dwin.act_send.shortcuts()} >= {"Ctrl+Return"}
    motif_act = next(a for a in dwin.menuBar().actions() if a.text() == "Motif")
    motif_menu = motif_act.menu()  # garder l'action : PySide6 6.7 invalide le sous-menu quand elle disparaît
    assert dwin.act_send in motif_menu.actions() and dwin.act_key_files in motif_menu.actions()


def test_simulation_dialog_badge_and_full_send_with_history(qtbot, sim, ctx):
    ids = exp_ids(sim, 2)
    dlg = open_dialog(qtbot, sim, ids)
    assert dlg.badge.text() == "SIMULATION" and dlg.badge.property("role") == "simbadge"
    assert dlg.table.rowCount() == 2 and not dlg.confirm_box.isVisible()
    assert dlg.table.item(0, COL_NAME).text().endswith(".EXP")
    seen = []
    ctx.sender.progress.connect(lambda *a: seen.append(a))
    dlg.warn_box.setChecked(True)
    assert dlg.send_btn.isEnabled()
    assert dlg.start_send()
    assert ctx.sending and ctx.dongle.suspended and not dlg.send_btn.isEnabled()
    ctx.use_later()                                        # bascule interdite pendant l'envoi
    assert ctx.dongle.mode == "simulation"
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=10000)
    assert not ctx.sending and not ctx.dongle.suspended
    assert dlg.report.ok == 2 and "[SIMULATION]" in dlg.report_view.toPlainText()
    assert seen and dlg.pages.currentWidget() is dlg.report_page and dlg.stepper.current() == 3
    assert dlg.banner.property("tone") == "ok" and "2 motifs envoyés" in dlg.banner_title.text()
    assert dlg.results.rowCount() == 2 and "Envoyé" in dlg.results.cellWidget(0, 0).text()
    assert not dlg.report_view.isVisible() and not dlg.retry_btn.isVisible()     # détail replié, rien à refaire
    dlg.details_btn.click()
    assert dlg.report_view.isVisible() and "statut=ok" in dlg.report_view.toPlainText()
    for m_id in ids:
        recs = ctx.history.for_pattern(m_id)
        assert recs and recs[0].status == "ok" and recs[0].simulated
    qtbot.waitUntil(ok(lambda: len(sim.activity.history_rows) == 2), timeout=3000)
    assert "Envoyé" in sim.activity.history_rows[0].findChild(QLabel).text()
    dlg.reject()
    # fichiers sur la clé
    kf = sim.open_key_files()
    # le catalogue de démo a des compagnons .INF/.BMP : ils partent aussi et sont listés sous leur .EXP
    exp_rows = lambda: sum(kf.grid.item(r).text().upper().endswith(".EXP")  # noqa: E731
                           for r in range(kf.grid.count()))
    qtbot.waitUntil(ok(lambda: exp_rows() == 2), timeout=5000)
    assert kf.badge.property("role") == "simbadge"
    kf.grid.item(0).setSelected(True)
    name = kf.selected_name()
    calls = []
    monkey = dialogs.confirm
    dialogs.confirm = lambda *a, **k: calls.append(a) or False        # refus : rien n'est supprimé
    try:
        assert kf.delete_selected() is False and exp_rows() == 2
        dialogs.confirm = lambda *a, **k: True
        assert kf.delete_selected()
        qtbot.waitUntil(ok(lambda: exp_rows() == 1), timeout=5000)
    finally:
        dialogs.confirm = monkey
    assert name and name.upper().endswith(".EXP") and calls


def test_real_mode_requires_machine_not_stitching(qtbot, dwin, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 1))
    assert dlg.badge.text() == "CLÉ PRÊTE" and dlg.badge.property("role") == "realbadge" and not ctx.dongle.simulated
    dlg.warn_box.setChecked(True)
    assert not dlg.send_btn.isEnabled() and "ne brode pas" in dlg.send_btn.toolTip()
    assert dlg.start_send() is False
    dlg.confirm_box.setChecked(True)
    assert dlg.send_btn.isEnabled()
    dlg.start_send()
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=10000)
    assert dlg.report.ok == 1 and not dlg.report.simulated
    rec = ctx.history.for_pattern(exp_ids(dwin, 1)[0])[0]
    assert rec.simulated is False and rec.target == "127.0.0.1"


def test_non_exp_requires_explicit_choice_and_name_edit(qtbot, sim, ctx, monkeypatch):
    from core import transfer
    monkeypatch.setattr(transfer, "CONVERSION_ENABLED", True)
    jef = [m.id for m in sim.grid.motifs.rows if m.format == "jef" and not m.has_exp][:1]
    dlg = open_dialog(qtbot, sim, jef)                      # carte sans EXP : envoi proposé via la conversion
    assert sim.properties.send_btn.text() == "Convertir puis envoyer" and not sim.properties.send_note.isVisible()
    it = dlg.plan[0]
    assert it.needs_choice and not dlg.send_btn.isEnabled()
    assert dlg.block_label.isVisible() and "choisissez une action" in dlg.block_label.text()   # raison près du bouton
    cb = dlg.combo(0, COL_ACTION)
    cb.setCurrentIndex(cb.findData(ACT_CONVERT) if cb.findData(ACT_CONVERT) >= 0 else cb.findData(ACT_SIBLING))
    assert it.kind in ("convert", "sibling")
    dlg.warn_box.setChecked(True)
    dlg.table.item(0, COL_NAME).setText("très belle fleur !")     # invalide : refusé, bouton désactivé
    assert dlg.plan[0].name_error and not dlg.send_btn.isEnabled()
    dlg.table.item(0, COL_NAME).setText("fleur")
    assert dlg.plan[0].machine_name == "FLEUR.EXP" and dlg.send_btn.isEnabled()
    cb = dlg.combo(0, COL_ACTION)
    cb.setCurrentIndex(cb.findData(ACT_SKIP))
    assert not dlg.send_btn.isEnabled()                            # plus rien à envoyer
    dlg.reject()


def test_unconfigured_key_gives_message_no_freeze(qtbot, dwin, ctx):
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 1), enabled=False)
    assert "machine non reliée" in dwin.properties.send_note.text()
    assert "Aucune clé" in dlg.state_label.text() and not dlg.send_btn.isEnabled()
    dlg.reject()


def test_unreachable_key_message(qtbot, dwin, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    key.stop()
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 1))
    assert not dlg.send_btn.isEnabled() and dlg.state_label.text()
    dlg.reject()


def test_poll_not_overlapping_and_resumes(qtbot, sim, ctx):
    ctx.dongle.suspend()
    ctx.dongle.check_now()
    assert not ctx.dongle.in_flight
    ctx.dongle.resume()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"))


def test_close_during_send_asks_inline_and_cancels(qtbot, sim, ctx, quiet):
    ids = exp_ids(sim, 2)
    select_ids(sim, ids)
    qtbot.waitUntil(ok(lambda: sim.state.selection == ids))
    dlg = sim.open_send()
    qtbot.waitUntil(ok(lambda: dlg._loaded), timeout=8000)
    dlg.skip_colors()
    dlg.warn_box.setChecked(True)
    ctx.simulator.reconfigure(latency_s=0.6)               # client lent : le simulateur ralentit l'envoi
    time.sleep(0.2)
    assert dlg.start_send()
    assert dlg.total_bar.maximum() == 0 and "Préparation de l'envoi" in dlg.file_label.text()   # indéterminée
    dlg.reject()                                           # bannière en ligne, aucune popin
    assert dlg.cancel_box.isVisibleTo(dlg) and ctx.sending and not [q for q in quiet if q[0] == "confirm"]
    dlg.cancel_no_btn.click()                              # « Continuer » : l'envoi continue
    assert not dlg.cancel_box.isVisibleTo(dlg) and ctx.sending
    dlg.reject()
    dlg.cancel_yes_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.sending), timeout=10000)


def test_preview_to_send_closes_preview_first(qtbot, sim):
    m = next(m for m in sim.grid.motifs.rows if m.format == "exp")
    sim.open_preview(m.id)
    pv = sim.preview_dialog
    assert pv.isVisible()
    pv.send_requested.emit(m.id)
    qtbot.waitUntil(ok(lambda: sim.send_dialog is not None and sim.send_dialog.isVisible()), timeout=5000)
    assert not pv.isVisible()


def test_send_dialog_links_close_it_first(qtbot, sim, monkeypatch):
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 1))
    opened = []
    monkeypatch.setattr(sim, "open_settings", lambda tab=None: opened.append(tab))
    dlg.configure_requested.emit()
    qtbot.waitUntil(ok(lambda: opened == ["key"]), timeout=3000)
    assert not dlg.isVisible()


def test_machine_panel_is_clickable_and_accessible(qtbot, sim):
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 1))
    got = []
    dlg.files_requested.connect(lambda names: got.append(names))
    qtbot.mouseClick(dlg.machine_panel, Qt.MouseButton.LeftButton)
    qtbot.keyClick(dlg.machine_panel, Qt.Key.Key_Return)
    assert len(got) == 2 and dlg.machine_panel.focusPolicy() == Qt.FocusPolicy.StrongFocus
    assert dlg.machine_panel.accessibleName()
    dlg.reject()


def test_inf_badge_exp_only_and_generate(qtbot, sim):
    first = min((m for m in sim.grid.motifs.rows if m.format == "exp"), key=lambda m: (m.title, m.id))
    dlg = open_dialog(qtbot, sim, [first.id])      # choix par titre : indépendant de l'ordre d'affichage
    it = dlg.plan[0]
    had_inf = it.inf_origin is not None

    def badge():
        return dlg.table.cellWidget(0, COL_ACTION).findChild(Badge).text()

    if it.inf_origin is None:
        assert badge() == ".EXP seul"
        cb = dlg.combo(0, COL_ACTION)
        if it.source.pattern_id is not None:
            cb.setCurrentIndex(cb.findData(ACT_INF))
            assert it.want_inf and it.inf_origin == "generated" and badge() == ".INF généré"
    else:
        assert badge() in (".INF trouvé", ".INF généré")
    box = dlg.table.cellWidget(0, COL_ACTION).findChild(QCheckBox)
    assert box is not None and not box.isChecked()
    box.setChecked(True)
    assert it.exp_only and not it.companions and badge() == ".EXP seul"
    dlg.table.cellWidget(0, COL_ACTION).findChild(QCheckBox).setChecked(False)
    assert not it.exp_only                     # sans INF d'origine : retour au « .EXP seul » (la génération est annulée)
    assert (it.inf_origin is not None and badge().startswith(".INF")) if had_inf else badge() == ".EXP seul"
    dlg.reject()


def test_buttons_never_truncated_at_minimum_size(qtbot, sim):
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 1))
    dlg.resize(dlg.minimumSizeHint())
    qtbot.wait(50)
    for b in (dlg.send_btn, dlg.cancel_btn, dlg.colors_btn, dlg.files_btn):
        assert b.isVisibleTo(dlg) and b.width() >= b.sizeHint().width(), b.text()
    dlg.reject()


def test_steps_and_report_machine_block(qtbot, sim):
    from ui.widgets.send_dialog import _steps
    assert _steps() == ("Cadre et couleurs", "Fichiers", "Envoi", "Sur la machine")
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 1))
    assert dlg.stepper.current() == 1
    dlg.warn_box.setChecked(True)
    assert dlg.start_send() and dlg.stepper.current() == 2
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=10000)
    assert dlg.stepper.current() == 3 and dlg.machine_box.isVisibleTo(dlg) and dlg.check_anim.progress == 1.0
    assert dlg.stepper.labels[2].text().startswith("✓") and "B 570 QE" in dlg.machine_box.findChildren(QLabel)[1].text()
    assert dlg.close_btn.width() >= dlg.close_btn.sizeHint().width()
    dlg.reject()


def test_storage_tab_clear_and_limit(qtbot, ctx, dwin):
    from core import cache
    dwin.loader.store.put("ab" * 32, [1], 64, __import__("PIL.Image", fromlist=["Image"]).new("RGB", (8, 8)))
    ctx.settings.set("marque", "x")
    dwin.open_settings()
    st = dwin.settings_dialog.storage
    assert str(st.path_label.text()).startswith(str(ctx.thumb_store.root))
    qtbot.waitUntil(ok(lambda: st.size_label.text() != "Calcul…"))
    assert [st.limit_box.itemText(i) for i in range(3)] == ["256 Mo", "512 Mo", "1 Go"]
    st.limit_box.setCurrentIndex(2)
    assert ctx.cache_limit_bytes() == 1024 * cache.MB
    st.clear_btn.click()
    qtbot.waitUntil(ok(lambda: "supprimée" in st.status.text() and st.clear_btn.isEnabled()), timeout=5000)
    assert ctx.thumb_store.get("ab" * 32, [1], 64) is None          # (les vignettes visibles se reconstruisent)
    assert ctx.settings.get("marque") == "x"


def test_machine_steps_names_and_inf():
    from ui.widgets.send_dialog import machine_steps
    one = machine_steps([("ROSE01.EXP", "Moyen 130×180")], True)
    assert "Sélectionnez ROSE01.EXP" in one[1] and "fichier .INF" in one[1] and "Moyen 130×180" in one[2]
    many = machine_steps([(f"M{i}.EXP", None) for i in range(5)], False)
    assert "M0.EXP, M1.EXP, M2.EXP et 2 autres" in many[1] and ".EXP seul" in many[1] and len(many) == 4
    assert "cadre indiqué" in many[2]                                   # cadre inconnu : texte générique


def test_machine_steps_hoops():
    from ui.widgets.send_dialog import machine_steps
    same = machine_steps([("A.EXP", "Moyen"), ("B.EXP", "Moyen")], True)[2]
    assert same.startswith("Fixez le cadre Moyen ")
    diff = machine_steps([("ROSE01.EXP", "Moyen"), ("ROSE02.EXP", "Moyen"), ("JARDIN.EXP", "Maxi")], True)[2]
    assert "Cadre Moyen : ROSE01, ROSE02 ; Cadre Maxi : JARDIN" in diff and "…" not in diff
    four = machine_steps([(f"M{i}.EXP", f"H{i}") for i in range(4)], True)[2]
    assert "H2" in four and "H3" not in four and "…" in four
    mixed = machine_steps([("A.EXP", "Moyen"), ("B.EXP", None)], True)[2]
    assert "Cadre Moyen : A" in mixed and "Cadre indiqué : B" in mixed


def test_report_machine_block_shows_name_and_inf_mention(qtbot, sim):
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 1))
    dlg.warn_box.setChecked(True)
    assert dlg.start_send()
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=10000)
    text = " ".join(lb.text() for lb in dlg.machine_box.findChildren(QLabel))
    assert dlg.report.results[0].machine_name in text and (".INF" in text or ".EXP seul" in text)
    dlg.reject()
