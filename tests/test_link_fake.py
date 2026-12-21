"""Lien machine (ui/link.py) : barres de signal, états, mode simulation « fake », file d'envoi de bout en bout."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QLabel

from core import contract as c
from core import paths, transfer
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.key_client import KeyClient
from tests.helpers_send import make_pattern
from ui import link as lk, send_queue as sq
from ui.dongle_service import DongleState
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow

MO = 1024 * 1024


def ok(cond):
    return lambda: bool(cond())


# --- barres de signal, textes ------------------------------------------------------------------------
@pytest.mark.parametrize("rssi,bars", [
    (None, None),                       # signal non mesuré : jamais inventé
    (0, 4), (-40, 4), (-55, 4),
    (-56, 3), (-60, 3), (-67, 3),
    (-68, 2), (-72, 2), (-75, 2),
    (-76, 1), (-90, 1), (-119, 1)])
def test_signal_bars_thresholds(rssi, bars):
    assert lk.signal_bars(rssi) == bars


def test_signal_text_and_space_text():
    assert [lk.signal_text(b) for b in (4, 3, 2, 1)] == ["Signal excellent", "Bon signal", "Signal moyen", "Signal faible"]
    assert lk.signal_text(None) == "" and lk.signal_text(0) == ""
    assert lk.space_text(58 * MO) == "58 Mo libres" and lk.space_text(0) == "0 Mo libres"
    assert lk.space_text(1024 * MO) == "1,0 Go libres" and lk.space_text(3 * 1024 * MO // 2) == "1,5 Go libres"


# --- from_dongle : un LinkState par état technique ----------------------------------------------------------
def status(present=True, free=58 * MO, total=64 * MO, rssi=-60):
    return c.KeyStatus(api=1, online=True, mode=c.MODE_USB, network="sta", ip="192.168.1.20",
                       sd=c.SdInfo(present, total if present else 0, free if present else 0),
                       max_upload=4_194_304, rssi=rssi)


def test_from_dongle_unconfigured():
    st = lk.from_dongle(DongleState("unconfigured", "Non configurée"))
    assert (st.kind, st.label, st.configured, st.can_send) == (lk.NONE, "Non reliée", False, False)
    assert st.bars is None and st.free is None and st.summary == "Non reliée" and st.short == "Non reliée"


def test_from_dongle_unknown_is_connecting():
    st = lk.from_dongle(DongleState("unknown", "Connexion…", mode="reseau"))
    assert (st.kind, st.label, st.configured, st.can_send) == (lk.CONNECTING, "Connexion…", True, False)


def test_from_dongle_online_with_status():
    st = lk.from_dongle(DongleState("online", "En ligne", mode="reseau", status=status()))
    assert (st.kind, st.label, st.can_send, st.simulated) == (lk.READY, "Connectée", True, False)
    assert (st.rssi, st.bars, st.free, st.total) == (-60, 3, 58 * MO, 64 * MO)
    assert st.summary == "Connectée · 58 Mo libres" and st.short == "Connectée · 58 Mo"


def test_from_dongle_online_without_signal_measure_has_no_bars():
    st = lk.from_dongle(DongleState("online", "En ligne", status=status(rssi=None)))
    assert st.kind == lk.READY and st.rssi is None and st.bars is None and st.free == 58 * MO


def test_from_dongle_online_without_status_yet():
    st = lk.from_dongle(DongleState("online", "En ligne"))
    assert st.kind == lk.READY and st.free is None and st.summary == "Connectée"


def test_from_dongle_busy_keeps_space_and_blocks_sending():
    st = lk.from_dongle(DongleState("busy", "Occupée", status=status(free=10 * MO)))
    assert (st.kind, st.label, st.can_send) == (lk.BUSY, "Transfert en cours", False)
    assert st.summary == "Transfert en cours · 10 Mo libres"


def test_from_dongle_offline_and_unknown_kinds_fall_back_to_offline():
    for kind in ("offline", "n'importe quoi"):
        st = lk.from_dongle(DongleState(kind, "Injoignable", detail="timeout"))
        assert (st.kind, st.label, st.detail, st.can_send) == (lk.OFFLINE, "Hors ligne", "timeout", False)
        assert st.free is None and st.bars is None


def test_from_dongle_missing_sd_card_is_an_error_state():
    for kind in ("online", "busy"):
        st = lk.from_dongle(DongleState(kind, "x", status=status(present=False)))
        assert (st.kind, st.label, st.can_send) == (lk.ERROR, "Carte SD absente", False)
        assert st.free is None and st.total is None and st.summary == "Carte SD absente"


def test_from_dongle_simulated_flag_and_bars_with_signal():
    st = lk.from_dongle(DongleState("online", "En ligne", simulated=True, status=status(rssi=-52)))
    assert st.simulated and st.bars == 4


def test_send_block_reason_for_every_state():
    ready = lk.LinkState(lk.READY, "Connectée")
    assert lk.send_block_reason(ready) is None
    assert lk.send_block_reason(lk.LinkState(lk.NONE)) == "machine non reliée"
    assert lk.send_block_reason(lk.LinkState(lk.CONNECTING)) == "connexion en cours"
    assert lk.send_block_reason(lk.LinkState(lk.BUSY)) == "transfert en cours"
    assert lk.send_block_reason(lk.LinkState(lk.ERROR)) == "carte SD absente"
    assert lk.send_block_reason(lk.LinkState(lk.OFFLINE)) == "hors ligne"


def test_key_status_rssi_is_optional_and_sanitised():
    base = {"api": 1, "online": True, "mode": "usb_msc", "network": "sta", "ip": "1.2.3.4",
            "sd": {"present": True, "total": 8, "free": 4}}
    assert c.KeyStatus.from_json(base).rssi is None
    assert c.KeyStatus.from_json({**base, "rssi": -61}).rssi == -61
    for bad in (5, 0 + 1, -200, "fort", True, 3.5, None):
        assert c.KeyStatus.from_json({**base, "rssi": bad}).rssi is None, bad


def test_simulated_key_reports_rssi_only_when_configured(key):
    cl = KeyClient(key.url)
    try:
        assert key.config.rssi is None and cl.status().rssi is None
        key.reconfigure(rssi=-48)
        assert cl.status().rssi == -48
    finally:
        cl.close()


# --- set_fake ------------------------------------------------------------------------------------------------------
def test_set_fake_never_touches_the_saved_real_connection(qtbot, ctx):
    ctx.settings.set("dongle_mode", "reseau")
    ctx.settings.set("dongle_url", "http://192.168.1.50")
    seen = []
    ctx.link.fake_changed.connect(seen.append)
    assert ctx.link.fake is False
    assert ctx.link.set_fake(True) is True
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    assert ctx.link.fake and ctx.dongle.simulated and seen == [True]
    assert ctx.settings.get("fake_mode") is True
    assert ctx.settings.get("dongle_mode") == "reseau" and ctx.settings.get("dongle_url") == "http://192.168.1.50"
    assert ctx.link.state.simulated and ctx.link.state.kind == lk.READY
    assert ctx.link.state.free == ctx.link.state.total == 64 * MO
    assert ctx.link.state.bars == 4 and ctx.link.state.rssi == -52          # valeurs par défaut du mode fake
    assert ctx.link.set_fake(False) is True
    assert ctx.link.fake is False and seen == [True, False] and ctx.settings.get("fake_mode") is False
    assert ctx.settings.get("dongle_mode") == "reseau" and ctx.settings.get("dongle_url") == "http://192.168.1.50"
    assert ctx.dongle.url == "http://192.168.1.50" and not ctx.dongle.simulated      # connexion réelle rétablie
    qtbot.waitUntil(ok(lambda: not ctx.simulator.running), timeout=5000)


def test_set_fake_is_idempotent_and_can_skip_persistence(qtbot, ctx):
    assert ctx.link.set_fake(True, persist=False)
    qtbot.waitUntil(ok(lambda: ctx.simulator.running), timeout=5000)
    assert ctx.settings.get("fake_mode") is None                       # pas écrit
    assert ctx.link.set_fake(True)                                     # déjà actif : rien ne change
    assert ctx.settings.get("fake_mode") is True and ctx.link.fake
    assert ctx.link.set_fake(False, reopen=False)
    assert not ctx.link.fake and ctx.dongle.url is None


def test_fake_values_do_not_override_the_users_simulator_settings(qtbot, ctx):
    ctx.simulator.config.update(latency_s=0.5, rate_bps=0, rssi=-70)
    ctx.save_simulator_config()
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    assert ctx.simulator.config["latency_s"] == 0.5 and ctx.link.state.rssi == -70 and ctx.link.state.bars == 2


def test_restore_uses_saved_fake_mode_or_the_session_flag(qtbot, ctx):
    ctx.settings.set("fake_mode", True)
    ctx.link.restore()
    qtbot.waitUntil(ok(lambda: ctx.link.fake and ctx.dongle.state.kind == "online"), timeout=8000)
    ctx.link.set_fake(False, reopen=False)
    ctx.settings.set("fake_mode", False)
    ctx.link.restore(force_fake=True)                                   # --fake : pour la session seulement
    qtbot.waitUntil(ok(lambda: ctx.link.fake), timeout=5000)
    assert ctx.settings.get("fake_mode") is False


def test_legacy_simulation_mode_becomes_fake_mode(qtbot, ctx):
    ctx.settings.set("dongle_mode", "simulation")
    ctx.restore_connection()
    qtbot.waitUntil(ok(lambda: ctx.link.fake and ctx.dongle.state.kind == "online"), timeout=8000)
    assert ctx.settings.get("dongle_mode") is None and ctx.settings.get("fake_mode") is True


def test_link_changed_is_emitted_only_when_the_state_changes(qtbot, ctx):
    states = []
    ctx.link.changed.connect(states.append)
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == lk.READY), timeout=8000)
    n = len(states)
    qtbot.wait(450)                                                    # plusieurs sondages identiques (poll 100 ms)
    assert len(states) == n and states[-1].kind == lk.READY


# --- envoi : refus du changement de mode, file, historique, carte SD simulée -----------------------------------------------
@pytest.fixture
def lib(ctx, tmp_path):
    root = tmp_path / "motifs_envoi"
    for i, name in enumerate(("alpha", "beta", "gamma")):
        make_pattern(root / f"{name}.exp", seed=i + 1, n=60)
    make_pattern(root / "delta.pes", seed=9, n=60)                     # carte sans EXP
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    return root


@pytest.fixture
def swin(qtbot, ctx, lib):
    """Fenêtre principale en mode simulation, catalogue de 4 cartes."""
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION), timeout=8000)
    qtbot.waitUntil(ok(lambda: w.state.total == 4 and not w.state.query_pending), timeout=8000)
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == lk.READY), timeout=8000)
    return w


def select(w, titles):
    sel = w.grid.selectionModel()
    sel.clearSelection()
    ids = []
    for m in w.grid.motifs.rows:
        if m.title in titles:
            sel.select(w.grid.motifs.index(w.grid.motifs.row_of(m.id)), QItemSelectionModel.SelectionFlag.Select)
            ids.append(m.id)
    return ids


def sd_files():
    root = paths.simulator_sd_dir()
    return sorted(p.name for p in root.rglob("*") if p.is_file()) if root.exists() else []


def sd_exps():
    return [n for n in sd_files() if n.endswith(".EXP")]        # INF et BMP générés à l'envoi exclus


def send_action(w):
    return next(a for a in w.build_grid_menu().actions() if a.text().startswith("Envoyer vers ma machine"))


def test_full_flow_selection_menu_queue_history_and_simulated_sd(qtbot, ctx, swin):
    ctx.settings.set("send_colors_step", False)                        # envoi direct : pas d'étape « couleurs »
    (pid,) = select(swin, {"alpha"})
    qtbot.waitUntil(ok(lambda: swin.state.selection == [pid]), timeout=3000)
    assert sd_files() == []                                            # carte SD simulée vide au départ
    menu = swin.build_grid_menu()
    texts = [a.text() for a in menu.actions()]
    assert "Voir la source" in texts and "Envoyer vers ma machine" in texts
    act = send_action(swin)
    assert act.isEnabled()
    act.trigger()                                                      # menu -> send_selection -> file (envoi direct)
    assert len(ctx.queue.jobs) == 1 and ctx.queue.jobs[0].simulated
    assert swin.right.current_id == "activity"                         # l'onglet Activité suit l'envoi
    job = ctx.queue.jobs[0]
    qtbot.waitUntil(ok(lambda: job.status == sq.DONE), timeout=15000)
    assert not ctx.sending and ctx.queue.pending == 0
    assert job.done == job.total and job.total > 0
    # historique : un envoi simulé réussi pour ce motif
    recs = ctx.history.for_pattern(pid)
    assert len(recs) == 1 and recs[0].status == "ok" and recs[0].simulated is True
    assert recs[0].target == "simulation"
    # fichier arrivé sur la carte SD simulée, sous le nom de la machine
    name = job.plan[0].machine_name
    assert name.upper().endswith(".EXP") and sd_exps() == [name]
    assert (paths.simulator_sd_dir() / name).stat().st_size == job.plan[0].size > 0
    qtbot.waitUntil(ok(lambda: swin.properties._pid == pid), timeout=3000)
    swin.activity.refresh_history()
    assert swin.activity.history_rows and "simulation" in swin.activity.history_rows[0].findChild(QLabel).text()


def test_menu_reports_why_sending_is_unavailable(qtbot, ctx, swin):
    select(swin, {"delta"})                                            # carte sans EXP : l'envoi passe par la conversion
    qtbot.waitUntil(ok(lambda: len(swin.state.selection) == 1), timeout=3000)
    act = next(a for a in swin.build_grid_menu().actions() if a.text().startswith("Convertir puis envoyer"))
    assert act.text() == "Convertir puis envoyer" and act.isEnabled()
    ctx.link.set_fake(False, reopen=False)
    qtbot.waitUntil(ok(lambda: ctx.link.state.kind == lk.NONE), timeout=5000)
    select(swin, {"alpha"})
    qtbot.waitUntil(ok(lambda: len(swin.state.selection) == 1 and swin.state.selection[0] != 0), timeout=3000)
    act = send_action(swin)
    assert act.text() == "Envoyer vers ma machine (machine non reliée)" and not act.isEnabled()
    select(swin, set())
    qtbot.waitUntil(ok(lambda: swin.state.selection == []), timeout=3000)
    assert not any(a.text().startswith("Envoyer") for a in swin.build_grid_menu().actions())


def slow_plan(ctx, swin, titles):
    motifs = [m for m in swin.grid.motifs.rows if m.title in titles]
    sources = [transfer.source_from_motif(swin.state.motifs.get(m.id)) for m in motifs]
    return transfer.build_plan(sources)


def test_set_fake_is_refused_while_sending_and_accepted_afterwards(qtbot, ctx, swin):
    ctx.simulator.reconfigure(latency_s=0.5)
    plan = slow_plan(ctx, swin, {"alpha", "beta", "gamma"})
    job = ctx.queue.enqueue("trois motifs", plan, {id(it): transfer.RENAME for it in plan})
    qtbot.waitUntil(ok(lambda: ctx.sending), timeout=5000)
    assert ctx.link.set_fake(False) is False                           # refusé pendant l'envoi
    assert ctx.link.fake and ctx.settings.get("fake_mode") is True      # ni mode ni réglage modifiés
    swin._toggle_fake(False)                                           # même refus par l'interface
    assert swin.act_fake.isChecked() and ctx.link.fake
    assert swin.library_switcher.button.sim
    ctx.use_later()                                                    # ni via l'ancienne API
    assert ctx.link.fake and ctx.simulator.running
    qtbot.waitUntil(ok(lambda: job.status == sq.DONE), timeout=30000)
    assert sorted(sd_exps()) == sorted(it.machine_name for it in plan)
    assert ctx.link.set_fake(False, reopen=False) is True
    assert not ctx.link.fake


def test_cancel_a_waiting_job_and_the_running_one(qtbot, ctx, swin):
    ctx.simulator.reconfigure(latency_s=0.5)
    plan1 = slow_plan(ctx, swin, {"alpha", "beta", "gamma"})
    plan2 = slow_plan(ctx, swin, {"alpha"})
    job1 = ctx.queue.enqueue("premier", plan1, {id(it): transfer.RENAME for it in plan1})
    job2 = ctx.queue.enqueue("second", plan2, {id(it): transfer.RENAME for it in plan2})
    qtbot.waitUntil(ok(lambda: job1.status == sq.SENDING), timeout=5000)
    assert job2.status == sq.WAITING and ctx.queue.pending == 2
    ctx.queue.cancel(job2)                                             # en attente : annulé tout de suite
    assert job2.status == sq.CANCELLED and job2.detail == "Annulé" and ctx.queue.pending == 1
    finished = []
    ctx.queue.job_finished.connect(finished.append)
    ctx.queue.cancel(job1)                                             # en cours : le service d'envoi est interrompu
    qtbot.waitUntil(ok(lambda: job1.status == sq.CANCELLED), timeout=15000)
    assert not ctx.sending and ctx.queue.pending == 0 and job1 in finished
    assert len(sd_exps()) < len(plan1)                                # pas tout le lot
    assert not any(j.status == sq.SENDING for j in ctx.queue.jobs)
    # la file reste utilisable ensuite
    ctx.simulator.reconfigure(latency_s=0.0)
    job3 = ctx.queue.enqueue("troisième", plan2, {id(it): transfer.RENAME for it in plan2})
    qtbot.waitUntil(ok(lambda: job3.status == sq.DONE), timeout=15000)


def test_cancel_all_cancels_waiting_and_running_jobs(qtbot, ctx, swin):
    ctx.simulator.reconfigure(latency_s=0.5)
    plan = slow_plan(ctx, swin, {"alpha", "beta"})
    jobs = [ctx.queue.enqueue(f"lot {i}", plan, {id(it): transfer.RENAME for it in plan}) for i in range(3)]
    qtbot.waitUntil(ok(lambda: jobs[0].status == sq.SENDING), timeout=5000)
    ctx.queue.cancel_all()
    qtbot.waitUntil(ok(lambda: all(j.status == sq.CANCELLED for j in jobs)), timeout=15000)
    assert ctx.queue.pending == 0 and not ctx.sending
    ctx.queue.clear_finished()
    assert ctx.queue.jobs == []


def test_a_job_queued_behind_a_running_one_is_sent_not_interrupted(qtbot, ctx, swin):
    """DEFAUT CONNU (ui/send_service.py, `_on_finished`) : le rappel « finished » de la 1re tâche arrive après
    que la file a lancé la 2e et ferme SON envoi (running=False, dongle.resume()) : la 2e tâche est alors
    marquée « Interrompu » alors qu'elle s'exécute encore. Ce test doit passer une fois le rappel lié à son lot."""
    ctx.simulator.reconfigure(latency_s=0.3)
    plan = slow_plan(ctx, swin, {"alpha", "beta"})
    first = ctx.queue.enqueue("premier", plan, {id(it): transfer.RENAME for it in plan})
    qtbot.waitUntil(ok(lambda: first.status == sq.SENDING), timeout=5000)
    plan2 = slow_plan(ctx, swin, {"gamma"})
    second = ctx.queue.enqueue("second", plan2, {id(it): transfer.RENAME for it in plan2})
    assert second.status == sq.WAITING
    qtbot.waitUntil(ok(lambda: first.status == sq.DONE), timeout=30000)
    qtbot.waitUntil(ok(lambda: second.status in (sq.DONE, sq.FAILED, sq.CANCELLED)), timeout=30000)
    assert second.status == sq.DONE, (second.status, second.detail)
    assert sorted(sd_exps()) == sorted(it.machine_name for it in plan + plan2)


# --- corrections issues de la relecture QA --------------------------------------------------------
def test_late_simulator_start_does_not_replace_the_real_connection(qtbot, ctx):
    ctx.settings.set("dongle_mode", "reseau")
    ctx.settings.set("dongle_url", "http://127.0.0.1:9")
    ctx.link.restore()
    ctx.link.set_fake(True)
    ctx.link.set_fake(False)                       # quitté avant la fin du démarrage du simulateur
    qtbot.wait(800)
    assert not ctx.link.fake and not ctx.dongle.simulated
    assert ctx.dongle.url == "http://127.0.0.1:9" and not ctx.simulator.running


def test_cancel_all_stops_the_current_job_and_the_waiting_ones(qtbot, swin, ctx):
    ctx.simulator.config.update(rate_bps=1024)
    ctx.save_simulator_config()
    ctx.link.set_fake(True)
    qtbot.waitUntil(ok(lambda: ctx.link.state.can_send), timeout=8000)
    for m in swin.grid.motifs.rows[:3]:
        src = transfer.source_from_motif(swin.state.motifs.get(m.id))
        plan = transfer.build_plan([src])
        for it in plan:
            it.confirmed = True
        ctx.queue.enqueue(m.title, plan, {id(it): transfer.RENAME for it in plan})
    ctx.queue.cancel_all()
    qtbot.waitUntil(ok(lambda: not ctx.queue.pending and not ctx.sending), timeout=8000)
    assert sq.SENDING not in {j.status for j in ctx.queue.jobs}
    assert all(j.status == sq.CANCELLED for j in ctx.queue.jobs[1:])


def test_cancelled_scan_still_groups_the_existing_catalogue(qtbot, swin, ctx):
    from core.indexer import ScanResult
    ctx.settings.set(KEY_GROUPING, 0)
    res = ScanResult()
    res.cancelled = True
    swin._index_finished(res)
    qtbot.waitUntil(ok(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION), timeout=8000)
