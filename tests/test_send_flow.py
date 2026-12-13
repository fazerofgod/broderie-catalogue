"""Flux d'envoi refondu : rapport lisible, explications d'erreurs, explorateur de la clé, Réessayer."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from core import contract as c
from core import key_files as kf
from core import send_report as sr
from core import transfer as t
from core.key_client import DongleError, DongleNotFound, KeyClient
from tests.test_ui_send import exp_ids, ok, open_dialog, quiet, sim  # noqa: F401 - fixtures partagées
from ui.widgets.key_files_view import NewRole
from ui.widgets.send_dialog import COL_WARN


def _src(title="Fleur"):
    return t.SendSource(title=title, path=f"/tmp/{title}.exp", sha256="0" * 64, format="exp")


def _res(status, code=None, message="", warnings=()):
    return t.TransferResult(_src(), "FLEUR.EXP", status, message=message, code=code, warnings=list(warnings))


# --- core.send_report ------------------------------------------------------------------------------
def test_http_400_is_explained_in_plain_words():
    for code in ("http_400", c.E_BAD_REQUEST):
        text = sr.explanation(_res(t.ST_FAILED, code, "Erreur renvoyée par la clé (HTTP 400)."))
        assert "refusé la requête" in text and "nom de fichier" in text and "versions incompatibles" in text
    assert "HTTP 418" in sr.explanation(_res(t.ST_FAILED, "http_418", "Erreur renvoyée par la clé (HTTP 418)."))
    assert sr.explanation(_res(t.ST_OK, None, "Envoyé.")) == ""
    assert sr.explanation(_res(t.ST_FAILED, None, "Connexion interrompue.")) == "Connexion interrompue."


def test_headline_tones_and_retryable():
    ok_rep = t.TransferReport(results=[_res(t.ST_OK)])
    assert sr.headline(ok_rep) == ("1 motif envoyé sur la clé", sr.OK) and not sr.retryable(ok_rep)
    mixed = t.TransferReport(results=[_res(t.ST_OK), _res(t.ST_FAILED, "http_400")])
    assert sr.headline(mixed) == ("1 sur 2 motifs envoyés", sr.WARN)
    assert [r.status for r in sr.retryable(mixed)] == [t.ST_FAILED] and "Réessayer" in sr.subline(mixed)
    assert sr.headline(t.TransferReport(results=[_res(t.ST_FAILED)]))[1] == sr.ERROR
    assert sr.headline(t.TransferReport(problems=["Carte absente."])) == ("Envoi impossible", sr.ERROR)
    warned = t.TransferReport(results=[_res(t.ST_OK, warnings=["INF refusé"])])
    assert sr.headline(warned)[1] == sr.WARN and sr.rows(warned)[0].tone == sr.WARN
    tech = sr.technical(mixed)
    assert "code=http_400" in tech and "statut=failed" in tech


def test_client_keeps_http_status_without_json_body():
    class Resp:
        status_code = 400
        headers = {}

        def json(self):
            raise ValueError("pas de JSON")          # page d'erreur brute du serveur HTTP de l'ESP32
    err = KeyClient._error(Resp())
    assert err.code == "http_400" and err.status == 400 and "HTTP 400" in err.message


# --- core.key_files ----------------------------------------------------------------------------------
def test_key_files_kinds_order_presence():
    files = [c.RemoteFile(n, 1, None) for n in ("b.BMP", "A.INF", "a.EXP", "Z.txt")]
    assert [f.name for f in kf.ordered(files)] == ["a.EXP", "A.INF", "b.BMP", "Z.txt"]
    assert kf.kind_of("x.exp") == "Motif (EXP)" and kf.kind_of("x.INF") == "Couleurs (INF)"
    assert kf.kind_of("x.txt") == "TXT" and kf.kind_of("sans") == "—"
    assert kf.presence(files, ["A.EXP", "NOPE.EXP"]) == (["A.EXP"], ["NOPE.EXP"])


def test_key_files_delete_is_tolerant():
    class Client:
        def __init__(self, exc=None):
            self.exc = exc

        def delete(self, name):
            if self.exc:
                raise self.exc

        def files(self):
            return [c.RemoteFile("A.EXP", 1, None)]
    assert [f.name for f in kf.delete(Client(DongleNotFound("absent")), "X.EXP")] == ["A.EXP"]   # déjà absent
    with pytest.raises(DongleError, match="ne permet pas de supprimer"):
        kf.delete(Client(DongleError("non", status=405)), "X.EXP")


# --- dialogue d'envoi ----------------------------------------------------------------------------------
def test_hoop_note_shown_once(qtbot, sim):
    dlg = open_dialog(qtbot, sim, exp_ids(sim, 2))
    for it in dlg.plan:
        it.warnings.append(f"Plus grand que le cerceau ({t.hoop_note()})")
    dlg._fill()
    cells = [dlg.table.item(r, COL_WARN).text() for r in range(dlg.table.rowCount())]
    assert all("Plus grand que le cerceau" in x and t.hoop_note() not in x for x in cells)
    assert dlg.hoop_note.isVisibleTo(dlg) and not dlg.table.isColumnHidden(COL_WARN)
    dlg.reject()


def test_failure_report_explains_and_retry_resends_only_failures(qtbot, dwin, ctx, key):
    key.config.rssi = -80
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 2))
    assert "Prête" in dlg.state_label.text() and "Mo libres" in dlg.state_label.text()
    assert "signal faible : rapprochez la clé" in dlg.state_label.text()
    dlg.warn_box.setChecked(True)
    dlg.confirm_box.setChecked(True)
    assert "✓ Prêt : 2 motifs" in dlg.block_label.text()
    key.config.fault = "checksum"                            # la clé reçoit un fichier abîmé
    assert dlg.start_send()
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=15000)
    assert dlg.pages.currentWidget() is dlg.report_page
    assert dlg.banner.property("tone") == sr.ERROR and "Aucun motif envoyé" in dlg.banner_title.text()
    assert "abîmé" in dlg.results.item(0, 3).text() and "Échec" in dlg.results.cellWidget(0, 0).text()
    assert dlg.retry_btn.isVisible()
    key.config.fault = "none"
    assert dlg.retry()
    assert dlg.pages.currentWidget() is dlg.send_page and dlg.report is None
    qtbot.waitUntil(ok(lambda: dlg._loaded and dlg.send_btn.isEnabled()), timeout=8000)
    assert len(dlg.selected_plan()) == 2
    dlg.start_send()
    qtbot.waitUntil(ok(lambda: dlg.report is not None), timeout=15000)
    assert dlg.report.ok == 2 and dlg.banner.property("tone") in (sr.OK, sr.WARN)
    qtbot.waitUntil(ok(lambda: "Vérifié sur la clé" in dlg.verify_label.text()), timeout=8000)
    assert dlg.verify_label.property("tone") == "ok"
    dlg._verified(dlg.report, (["A.EXP"], ["B.EXP"]))           # fichier annoncé envoyé mais absent
    assert "B.EXP" in dlg.verify_label.text() and dlg.verify_label.property("tone") == "error"
    dlg.details_btn.setChecked(True)
    assert dlg.copy_btn.isVisible()
    dlg.copy_btn.click()
    assert "statut=ok" in QApplication.clipboard().text()
    seen = []
    dlg.files_requested.connect(seen.append)
    dlg.report_files_btn.click()
    assert seen and len(seen[0]) == 2 and all(n.upper().endswith(".EXP") for n in seen[0])
    dlg.accept()


def test_send_dialog_without_key_offers_configuration(qtbot, dwin):
    dlg = open_dialog(qtbot, dwin, exp_ids(dwin, 1), enabled=False)
    asked = []
    dlg.configure_requested.connect(lambda: asked.append(1))
    assert dlg.files_btn.text() == "Configurer le lien…"
    dlg.files_btn.click()
    assert asked == [1] and "Envoi bloqué" in dlg.block_label.text()
    dlg.reject()


# --- explorateur de la clé ---------------------------------------------------------------------------
def test_explorer_states_and_highlight(qtbot, dwin, ctx, key):
    kd = dwin.open_key_files()
    assert kd.views.currentIndex() == 1 and "Aucune clé configurée" in kd.empty_title.text()
    assert dwin.center.currentWidget() is kd and dwin.state.scope == "key_files"
    assert kd.retry_btn.isHidden() and not kd.config_btn.isHidden()
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    KeyClient(key.url).upload("FLEUR.EXP", b"E" * 100)
    kd = dwin.open_key_files(["FLEUR.EXP", "ABSENT.EXP"])
    qtbot.waitUntil(ok(lambda: kd.grid.count() == 1), timeout=5000)
    assert kd.grid.item(0).text() == "FLEUR.EXP" and kd.grid.item(0).data(NewRole)
    assert "Absent de la clé : ABSENT.EXP" in kd.status.text() and kd.status.property("tone") == "warn"
    assert "127.0.0.1" in kd.link_label.text()
    key.stop()                                                # clé injoignable : état explicite + Réessayer
    kd.grid.clear()
    kd.refresh()
    qtbot.waitUntil(ok(lambda: kd.views.currentIndex() == 1), timeout=10000)
    assert "injoignable" in kd.empty_title.text() and not kd.retry_btn.isHidden()


def test_machine_card_click_opens_explorer_when_linked(qtbot, dwin, ctx, key):
    card = dwin.machine_card
    asked = []
    card.files_requested.connect(lambda: asked.append("files"))
    card.configure_requested.connect(lambda: asked.append("configure"))
    qtbot.mouseClick(card, Qt.MouseButton.LeftButton)
    assert asked == ["configure"]                             # pas de clé : réglage du lien
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.link.state.configured), timeout=8000)
    qtbot.mouseClick(card, Qt.MouseButton.LeftButton)
    assert asked == ["configure", "files"] and "contenu de la clé" in card.toolTip()


# --- upload_files / forget_key / éjection avant envoi ----------------------------------------------
def test_upload_files_sends_refuses_and_conflicts(key, tmp_path):
    from core.key_client import DongleConflict
    good, bad, big = tmp_path / "Rose.EXP", tmp_path / "bad name!.exp", tmp_path / "Big.EXP"
    good.write_bytes(b"E" * 100)
    bad.write_bytes(b"E")
    big.write_bytes(b"E" * 5000)
    cl = KeyClient(key.url)
    try:
        sent, refused = kf.upload_files(cl, [good, bad, big], max_size=1000)
        assert sent == ["Rose.EXP"] and [n for n, _ in refused] == ["bad name!.exp", "Big.EXP"]
        with pytest.raises(DongleConflict):
            kf.upload_files(cl, [good])
        assert kf.upload_files(cl, [good], overwrite=True) == (["Rose.EXP"], [])
    finally:
        cl.close()


def test_forget_key_clears_unless_sending(ctx, monkeypatch):
    from ui.context import KEY_HOSTNAME, KEY_MODE, KEY_URL
    ctx.use_network("http://127.0.0.1:9")
    ctx.settings.set(KEY_HOSTNAME, "bernina.local")
    monkeypatch.setattr(type(ctx), "sending", property(lambda self: True))
    assert ctx.forget_key() is False and ctx.settings.get(KEY_URL) == "http://127.0.0.1:9"
    monkeypatch.undo()
    assert ctx.forget_key() is True
    assert [ctx.settings.get(k) for k in (KEY_URL, KEY_HOSTNAME, KEY_MODE)] == [None, None, None]
    assert ctx.dongle.url is None


def test_send_ejects_mounted_card_only_on_real_darwin(qtbot, key, ctx, tmp_path, monkeypatch):
    from core import key_setup
    from tests.helpers_send import make_pattern, source_for
    calls = []
    monkeypatch.setattr(key_setup, "eject_if_mounted", lambda *a, **k: calls.append(1) or False)
    monkeypatch.setattr("sys.platform", "darwin")
    make_pattern(tmp_path / "Rose.exp", 1)
    ctx.use_network(key.url)
    qtbot.waitUntil(lambda: ctx.dongle.state.kind == "online", timeout=8000)
    plan = t.build_plan([source_for(tmp_path / "Rose.exp")], [])
    plan[0].confirmed = True
    assert ctx.sender.start(plan) and ctx.sender.wait()
    assert calls == [1]
    monkeypatch.setattr(key_setup, "eject_if_mounted", lambda *a, **k: 1 / 0)    # une erreur ne bloque jamais
    plan = t.build_plan([source_for(tmp_path / "Rose.exp")], [])
    plan[0].confirmed = True
    assert ctx.sender.start(plan) and ctx.sender.wait()


def test_upload_files_refuses_directories_and_unreadable(tmp_path):
    class Cl:
        def upload(self, name, path, overwrite=False, **kw):
            raise OSError(13, "Permission denied")
    d = tmp_path / "Dossier.EXP"
    d.mkdir()
    f = tmp_path / "Lock.EXP"
    f.write_bytes(b"E")
    sent, refused = kf.upload_files(Cl(), [d, f, tmp_path / "Absent.EXP"])
    assert sent == [] and dict(refused)["Dossier.EXP"] == "Ce n'est pas un fichier."
    assert "Permission denied" in dict(refused)["Lock.EXP"] and "Absent.EXP" in dict(refused)


def test_eject_if_mounted_swallows_oserror(monkeypatch):
    from core import key_setup
    monkeypatch.setattr(key_setup, "find_key_volumes", lambda run=None: ["/Volumes/X"])
    monkeypatch.setattr(key_setup, "eject", lambda v, run: (_ for _ in ()).throw(OSError("busy")))
    assert key_setup.eject_if_mounted() is False


def test_upload_once_retries_busy_only_once(monkeypatch):
    from core.key_client import DongleConflict
    from ui.widgets import key_files_view as kfd
    monkeypatch.setattr(kfd.time, "sleep", lambda s: None)
    calls = []

    def fake(code):
        def up(client, paths, overwrite, max_size, **kw):
            calls.append(1)
            if len(calls) == 1 or code == "always":
                raise DongleConflict("x", code=c.E_IN_PROGRESS, status=409, retry_after=0.1)
            return ["A.EXP"], []
        return up
    monkeypatch.setattr(kf, "upload_files", fake("once"))
    assert kfd.KeyFilesView._upload_once(None, [], False, None) == (["A.EXP"], []) and len(calls) == 2
    calls.clear()
    monkeypatch.setattr(kf, "upload_files", fake("always"))
    with pytest.raises(DongleConflict):
        kfd.KeyFilesView._upload_once(None, [], False, None)
    assert len(calls) == 2


def test_forget_key_leaves_simulation_and_clears_fields(qtbot, ctx):
    from ui.widgets.key_widget import KeyConnectionWidget
    from ui.widgets.wifi_widget import WifiWidget
    ctx.use_network("http://127.0.0.1:9")
    kw, ww = KeyConnectionWidget(ctx), WifiWidget(ctx)
    qtbot.addWidget(kw), qtbot.addWidget(ww)
    kw.ip_edit.setText("127.0.0.1:9")
    ww.hostname.setText("autre")
    ctx.link.set_fake(True)
    assert ctx.forget_key()
    assert ctx.link.fake is False
    assert kw.ip_edit.text() == "" and ww.hostname.text() != "autre"
