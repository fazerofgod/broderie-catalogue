import os
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWizard

from core import contract as c
from core import deps, indexer, paths
from core.logging_setup import setup_logging
from ui.onboarding.wizard import (PAGE_DEPS, PAGE_FOLDERS, PAGE_KEY, PAGE_SUMMARY, PAGE_WIFI,
                                  OnboardingWizard)
from ui.widgets.key_widget import parse_key_address

SENTINEL = "S3ntinelPwd-9f3a7c1e"


def ok(cond):
    return lambda: bool(cond() if callable(cond) else cond)


@pytest.fixture
def wizard(qtbot, ctx):
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    return w


def statuses(missing=()):
    return [deps.DepStatus(p, m, p not in missing, None if p in missing else "1.0")
            for p, m in deps.DEPENDENCIES]


def slow_hash(monkeypatch, delay=0.05):
    real = indexer.sha256_file

    def slow(path, cancel=None):
        time.sleep(delay)
        if cancel is not None and cancel.is_set():
            raise InterruptedError
        return real(path, cancel)

    monkeypatch.setattr(indexer, "sha256_file", slow)


# --- page 1 : dépendances ---------------------------------------------------------
def test_deps_table_and_install(qtbot, ctx, monkeypatch):
    ctx.settings.set(deps.KEY_AUTO_INSTALL, False)          # installation manuelle (bouton)
    state = {"missing": ["numpy"]}
    monkeypatch.setattr(deps, "check", lambda *a: statuses(state["missing"]))
    monkeypatch.setattr(deps, "is_frozen", lambda: False)

    def fake_install(packages, callback=None, cancel=None):
        callback("Collecting " + packages[0])
        state["missing"] = []
        return 0

    monkeypatch.setattr(deps, "install", fake_install)
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    page = w.page(PAGE_DEPS)
    qtbot.waitUntil(ok(lambda: page.table.rowCount() == 5), timeout=3000)
    states = {page.table.item(r, 0).text(): page.table.item(r, 2).text() for r in range(5)}
    assert states["numpy"] == "Manquant" and states["requests"] == "Installé"
    assert page.table.item(0, 1).text() == "1.0"
    qtbot.waitUntil(page.install_btn.isEnabled, timeout=3000)
    qtbot.mouseClick(page.install_btn, qtbot_left())
    qtbot.waitUntil(ok(lambda: "Installation terminée." in page.journal.toPlainText()), timeout=3000)
    assert "Collecting numpy" in page.journal.toPlainText()
    qtbot.waitUntil(ok(lambda: page.table.item(1, 2).text() == "Installé"
                       and all(page.table.item(r, 2).text() == "Installé" for r in range(5))),
                    timeout=3000)
    assert not page.install_btn.isEnabled()


def qtbot_left():
    from PySide6.QtCore import Qt
    return Qt.MouseButton.LeftButton


def test_deps_install_can_be_cancelled(qtbot, ctx, monkeypatch):
    ctx.settings.set(deps.KEY_AUTO_INSTALL, False)
    monkeypatch.setattr(deps, "check", lambda *a: statuses(["numpy"]))
    monkeypatch.setattr(deps, "is_frozen", lambda: False)
    started = threading.Event()

    def fake_install(packages, callback=None, cancel=None):
        started.set()
        while not cancel.is_set():
            time.sleep(0.01)
        return -1

    monkeypatch.setattr(deps, "install", fake_install)
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    page = w.page(PAGE_DEPS)
    qtbot.waitUntil(page.install_btn.isEnabled, timeout=3000)
    page.install_missing()
    assert started.wait(3)
    assert page.cancel_btn.isVisibleTo(page) and page.bar.isVisibleTo(page)
    page.cancel_btn.click()
    qtbot.waitUntil(ok(lambda: "Installation annulée." in page.journal.toPlainText()), timeout=3000)
    assert not page.cancel_btn.isVisibleTo(page)


def test_deps_frozen_says_integrated_and_never_installs(qtbot, ctx, monkeypatch):
    monkeypatch.setattr(deps, "is_frozen", lambda: True)
    monkeypatch.setattr(deps, "check", lambda *a: statuses(["numpy"]))
    monkeypatch.setattr(deps, "install", lambda *a, **k: pytest.fail("pip appelé"))
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    page = w.page(PAGE_DEPS)
    qtbot.waitUntil(ok(lambda: page.table.rowCount() == 5), timeout=3000)
    assert "intégrés" in page.info.text()
    assert not page.install_btn.isVisibleTo(page)
    page.install_missing()                      # sans effet en .app
    assert not ctx.deps.running


# --- page 2 : dossiers, données, indexation -----------------------------------------
def test_default_source_prefilled_only_if_it_exists(qtbot, ctx, corpus, monkeypatch):
    monkeypatch.setattr(paths, "DEFAULT_SOURCE", str(corpus))
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    w.next()
    page = w.page(PAGE_FOLDERS)
    assert [page.folders.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(page.folders.list.count())] == \
        [os.path.realpath(corpus)]


def test_default_source_absent_means_empty_list(wizard):
    wizard.next()
    assert wizard.page(PAGE_FOLDERS).folders.list.count() == 0


def test_add_remove_and_refusals(wizard, corpus, tmp_path):
    f = wizard.page(PAGE_FOLDERS).folders
    assert f.add_folder(str(corpus)) is True
    assert f.list.count() == 1
    it = f.list.item(0)
    assert it.text() == corpus.name and it.toolTip() == it.data(Qt.ItemDataRole.UserRole) == os.path.realpath(corpus)
    assert f.add_folder(str(corpus / "sous")) is False          # déjà inclus
    assert "inclus" in f.feedback.text()
    assert f.add_folder(str(tmp_path / "introuvable")) is False
    assert f.add_folder(str(paths.data_dir())) is False          # chevauche les données
    f.list.setCurrentRow(0)
    f.remove_btn.click()
    assert f.list.count() == 0 and f._ctx.folders.list() == []


def test_data_dir_inside_source_is_refused(wizard, corpus):
    f = wizard.page(PAGE_FOLDERS).folders
    f.add_folder(str(corpus))
    before = paths.data_dir()
    assert f.set_data_dir(str(corpus / "sous")) is False
    assert "dossier source" in f.feedback.text()
    assert paths.data_dir() == before


def test_data_dir_change_reopens_db_and_carries_folders(qtbot, wizard, ctx, corpus, tmp_path):
    f = wizard.page(PAGE_FOLDERS).folders
    f.add_folder(str(corpus))
    old_conn = ctx.db.connection()
    old = paths.data_dir()
    new = tmp_path / "ailleurs"
    new.mkdir()
    signals = []
    ctx.database_changed.connect(lambda: signals.append(1))
    assert f.set_data_dir(str(new)) is True
    assert paths.data_dir() == new.resolve() or paths.data_dir() == new
    assert ctx.db.path.parent == new and ctx.db.path.exists()
    assert signals == [1]
    with pytest.raises(sqlite3.ProgrammingError):
        old_conn.execute("select 1")                              # ancienne base fermée
    assert [x.path for x in ctx.folders.list()] == [os.path.realpath(corpus)]
    assert f.data_label.text() == paths.data_dir().name and f.data_label.toolTip() == str(paths.data_dir())
    asked = []
    f.confirm_existing = lambda target: asked.append(target) or True    # base par défaut déjà présente
    assert f.set_data_dir(None) is True
    assert paths.data_dir() == old and asked == [old]


def test_indexing_with_progress_and_results(qtbot, wizard, ctx, corpus):
    page = wizard.page(PAGE_FOLDERS)
    page.folders.add_folder(str(corpus))
    page.indexing.start_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)
    assert ctx.indexing.last_result.new_patterns == 12
    assert "terminée" in page.indexing.status.text()
    assert ctx.db.connection().execute("select count(*) from pattern").fetchone()[0] == 12


def test_indexing_without_folder_explains(qtbot, wizard, ctx):
    page = wizard.page(PAGE_FOLDERS)
    page.indexing.start_btn.click()
    qtbot.waitUntil(ok(lambda: "Aucun dossier" in page.indexing.status.text()), timeout=2000)
    assert not ctx.indexing.running


def test_indexing_cancel(qtbot, wizard, ctx, corpus, monkeypatch):
    slow_hash(monkeypatch, 0.1)
    page = wizard.page(PAGE_FOLDERS)
    page.folders.add_folder(str(corpus))
    page.indexing.start_btn.click()
    qtbot.waitUntil(ok(lambda: page.indexing.cancel_btn.isVisibleTo(page)), timeout=3000)
    qtbot.wait(300)                                 # laisse le scan hacher quelques fichiers
    page.indexing.cancel_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=5000)
    assert ctx.indexing.last_result.cancelled
    assert "annulée" in page.indexing.status.text()
    assert page.indexing.start_btn.isEnabled()


def test_indexing_survives_wizard_close_and_shows_in_main_window(qtbot, ctx, corpus, monkeypatch):
    from ui.main_window import MainWindow
    slow_hash(monkeypatch, 0.05)
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    win.show()
    win.run_onboarding()
    wiz = win.wizard
    wiz.next()
    page = wiz.page(PAGE_FOLDERS)
    page.folders.add_folder(str(corpus))
    page.indexing.start_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.indexing.running), timeout=3000)
    assert wiz.button(QWizard.WizardButton.NextButton).text() == "Continuer en arrière-plan"
    wiz.reject()                                    # fermeture de l'assistant
    assert ctx.indexing.running                     # l'indexation continue
    qtbot.waitUntil(ok(lambda: win.index_bar.isVisibleTo(win)), timeout=3000)
    assert "Analyse de vos motifs" in win.index_label.text()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running), timeout=15000)
    assert ctx.indexing.last_result.new_patterns == 12
    qtbot.waitUntil(lambda: win.library.all_item.text(1) == "12", timeout=3000)     # compteurs calculés hors thread UI
    assert not ctx.settings.get("onboarding_done")  # fermé avant la fin


def test_next_button_text_resets_outside_indexing(wizard):
    assert wizard.button(QWizard.WizardButton.NextButton).text() == "Continuer"


# --- page 3 : clé ---------------------------------------------------------------------
def test_parse_key_address():
    assert parse_key_address("192.168.1.20") == ("http://192.168.1.20", None)
    assert parse_key_address("http://192.168.1.20:8080/") == ("http://192.168.1.20:8080", None)
    assert parse_key_address("bernina.local") == ("http://bernina.local", None)
    assert parse_key_address("")[0] is None
    assert parse_key_address("8.8.8.8")[1]
    assert parse_key_address("exemple.com")[1]
    assert parse_key_address("192.168.1.20/status")[1]
    assert parse_key_address("ftp://192.168.1.20")[1]


def go_key(wizard):
    wizard.setCurrentId(PAGE_KEY)
    return wizard.page(PAGE_KEY).key_widget


def test_simulation_starts_fakekey_and_applies_settings(qtbot, wizard, ctx):
    kw = go_key(wizard)
    kw.radios["sim"].setChecked(True)
    kw.sim_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    assert ctx.simulator.running and ctx.dongle.simulated
    assert "simulation" in kw.indicator.text
    assert ctx.settings.get("fake_mode") is True and ctx.link.fake     # le mode simulation n'écrit plus dongle_mode
    assert ctx.settings.get("dongle_mode") is None
    assert "Aucune vraie clé" in kw.sim_status.text()
    assert ctx.simulator._key.root == paths.simulator_sd_dir()
    # réglages à chaud
    kw.sim_panel.latency.setValue(2.5)
    kw.sim_panel.capacity.setValue(8)
    kw.sim_panel.fault.setCurrentIndex(kw.sim_panel.fault.findData("sd_missing"))
    qtbot.waitUntil(ok(lambda: ctx.simulator._key.config.fault == "sd_missing"), timeout=3000)
    cfg = ctx.simulator._key.config
    assert cfg.latency_s == 2.5 and cfg.capacity == 8 * 1024 * 1024
    assert ctx.settings.get("simulator")["latency_s"] == 2.5
    kw.sim_panel.latency.setValue(0)
    # panne : clé hors ligne
    kw.sim_panel.online.setChecked(False)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "offline"), timeout=5000)
    assert "Hors ligne" in kw.indicator.text
    kw.sim_panel.online.setChecked(True)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    # arrêt
    kw.sim_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.simulator.running), timeout=5000)
    assert ctx.dongle.mode is None and not ctx.link.fake and ctx.settings.get("fake_mode") is False


def test_later_stops_simulation(qtbot, wizard, ctx):
    kw = go_key(wizard)
    kw.sim_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    kw.radios["later"].setChecked(True)
    kw.later_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.simulator.running), timeout=5000)
    assert ctx.dongle.state.kind == "unconfigured" and ctx.dongle.mode is None
    assert wizard.page(PAGE_KEY).isComplete()        # « Plus tard » ne bloque pas


def test_manual_ip_test_success_and_failure(qtbot, wizard, ctx, key):
    kw = go_key(wizard)
    kw.ip_edit.setText("8.8.8.8")
    kw.test_btn.click()
    assert "réseau local" in kw.test_status.text()
    kw.ip_edit.setText(f"127.0.0.1:{key.port + 1 if key.port < 65000 else 1}")
    kw.test_btn.click()
    qtbot.waitUntil(ok(lambda: kw.test_status.text().startswith("Échec")), timeout=6000)
    assert ctx.dongle.mode is None
    kw.ip_edit.setText(f"127.0.0.1:{key.port}")
    kw.test_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.mode == "reseau"), timeout=6000)
    assert "joignable" in kw.test_status.text()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    assert not ctx.dongle.simulated
    assert ctx.settings.get("dongle_url") == f"http://127.0.0.1:{key.port}"


def test_auto_discovery_cancellable(qtbot, wizard, ctx):
    gate = threading.Event()

    def blocking(known_ip=None, cancel=None, progress=None, **kw):
        progress("Test de bernina.local…")
        while not cancel.is_set() and not gate.is_set():
            time.sleep(0.01)
        return None

    ctx.discover = blocking
    kw = go_key(wizard)
    kw.find_btn.click()
    assert not kw.find_btn.isEnabled() and kw.find_cancel.isVisibleTo(kw)
    qtbot.waitUntil(ok(lambda: "bernina.local" in kw.find_status.text()), timeout=3000)
    kw.find_cancel.click()
    qtbot.waitUntil(kw.find_btn.isEnabled, timeout=3000)
    assert "annulée" in kw.find_status.text()
    assert ctx.dongle.mode is None


def test_auto_discovery_found(qtbot, wizard, ctx, key):
    ctx.discover = lambda **kw: key.url
    kw = go_key(wizard)
    kw.find_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.mode == "reseau"), timeout=3000)
    assert "Clé trouvée" in kw.find_status.text()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)


def test_auto_discovery_nothing_found(qtbot, wizard, monkeypatch):
    from core import key_setup
    monkeypatch.setattr(key_setup, "serial_ports", lambda: [])          # aucune vraie clé branchée
    monkeypatch.setattr(key_setup, "find_key_volumes", lambda: [])
    kw = go_key(wizard)
    kw.find_btn.click()
    qtbot.waitUntil(ok(lambda: "Aucune clé trouvée" in kw.find_status.text()), timeout=3000)


# --- page 4 : Wi-Fi ---------------------------------------------------------------------
def start_sim(qtbot, ctx):
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)


def all_bytes(root: Path) -> bytes:
    return b"".join(p.read_bytes() for p in root.rglob("*") if p.is_file())


def test_wifi_validation_and_password_toggle(qtbot, wizard):
    wizard.setCurrentId(PAGE_WIFI)
    w = wizard.page(PAGE_WIFI)
    assert w.password.echoMode() == w.password.EchoMode.Password
    w.show_pw.setChecked(True)
    assert w.password.echoMode() == w.password.EchoMode.Normal
    w.show_pw.setChecked(False)
    assert w.hostname.text() == "bernina.local"
    assert "2,4 GHz" in w.warnings.text() and "en clair" in w.warnings.text()
    assert not w.send_btn.isEnabled()                     # pas de clé connectée
    assert w.no_key.isVisibleTo(w)
    assert wizard.page(PAGE_WIFI).isComplete()            # étape facultative


def test_wifi_invalid_fields_block_send(qtbot, wizard, ctx):
    start_sim(qtbot, ctx)
    w = wizard.page(PAGE_WIFI)
    wizard.setCurrentId(PAGE_WIFI)
    w.ssid.setText("Maison")
    w.password.setText("court")
    assert not w.send_btn.isEnabled() and "8 à 63" in w.validation.text()
    w.password.setText("longpassword")
    w.hostname.setText("mauvais nom!")
    assert not w.send_btn.isEnabled() and "hôte" in w.validation.text()
    w.hostname.setText("bernina.local")
    assert w.send_btn.isEnabled()


def test_wifi_sentinel_never_persisted_or_logged(qtbot, wizard, ctx, data_dir):
    setup_logging(console=False)
    start_sim(qtbot, ctx)
    w = wizard.page(PAGE_WIFI)
    wizard.setCurrentId(PAGE_WIFI)
    assert w.sim_note.isVisibleTo(w) and "rien n'est réellement configuré" in w.sim_note.text()
    w.ssid.setText("MaisonWifi")
    w.password.setText(SENTINEL)
    w.send_btn.click()
    qtbot.waitUntil(ok(lambda: w.sent), timeout=8000)
    assert w.password.text() == ""                        # vidé après succès
    assert "aucune vraie clé" in w.result.text()
    assert ctx.simulator.last_wifi() == {"ssid": "MaisonWifi", "hostname": "bernina.local"}
    assert ctx.dongle.state.kind in ("online", "unknown")
    import logging
    for h in logging.getLogger("broderie").handlers:
        h.flush()
    blob = all_bytes(data_dir)
    assert SENTINEL.encode() not in blob
    assert b"MaisonWifi" not in all_bytes(data_dir / "logs")
    ctx.shutdown()
    assert SENTINEL.encode() not in all_bytes(data_dir)   # y compris après checkpoint WAL
    with pytest.raises(Exception):
        ctx.settings.set("wifi_password", SENTINEL)


def test_wifi_failure_keeps_fields_and_reports(qtbot, wizard, ctx):
    start_sim(qtbot, ctx)
    ctx.simulator.reconfigure(offline=True)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "offline"), timeout=5000)
    w = wizard.page(PAGE_WIFI)
    wizard.setCurrentId(PAGE_WIFI)
    w.ssid.setText("MaisonWifi")
    w.password.setText(SENTINEL)
    w.send_btn.click()
    qtbot.waitUntil(ok(lambda: w.result.text().startswith("Échec")), timeout=8000)
    assert not w.sent and w.password.text() == SENTINEL
    assert SENTINEL not in w.result.text()


# --- parcours complet -----------------------------------------------------------------------
def test_full_journey_marks_onboarding_done(qtbot, ctx, corpus, monkeypatch):
    monkeypatch.setattr(paths, "DEFAULT_SOURCE", str(corpus))
    w = OnboardingWizard(ctx)
    qtbot.addWidget(w)
    w.show()
    assert w.currentId() == PAGE_DEPS
    assert not ctx.settings.get("onboarding_done")
    w.next()
    folders = w.page(PAGE_FOLDERS)
    folders.indexing.start_btn.click()
    qtbot.waitUntil(ok(lambda: not ctx.indexing.running and ctx.indexing.last_result), timeout=10000)
    w.next()
    kw = w.page(PAGE_KEY).key_widget
    kw.sim_btn.click()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    w.next()
    wifi = w.page(PAGE_WIFI)
    wifi.ssid.setText("MaisonWifi")
    wifi.password.setText(SENTINEL)
    wifi.send_btn.click()
    qtbot.waitUntil(ok(lambda: wifi.sent), timeout=8000)
    w.next()
    assert w.currentId() == PAGE_SUMMARY
    text = w.page(PAGE_SUMMARY).text.text()
    assert "Dossiers sources : 1" in text and "12 nouveaux motifs" in text
    assert "simulation" in text and "simulée" in text
    assert SENTINEL not in text
    with qtbot.waitSignal(w.finished):
        w.button(QWizard.WizardButton.FinishButton).click()
    assert ctx.settings.get("onboarding_done") is True


def test_closing_early_leaves_wizard_for_next_launch(qtbot, wizard, ctx):
    wizard.next()
    wizard.reject()
    assert not ctx.settings.get("onboarding_done")


def test_cancel_button_left_of_stretch_and_hidden_on_last_page(wizard):
    wizard.show()
    cancel, back, nxt = (wizard.button(b) for b in (QWizard.WizardButton.CancelButton,
                         QWizard.WizardButton.BackButton, QWizard.WizardButton.NextButton))
    assert cancel.x() < back.x() < nxt.x()
    wizard.setCurrentId(PAGE_SUMMARY)
    assert not cancel.isVisible() and wizard.button(QWizard.WizardButton.FinishButton).isVisible()
