"""Renommage et redémarrage à distance : client, simulateur, logique key_files, page « Relais Wi-Fi USB »."""
import pytest

from core import contract as c, key_files as kf
from core.key_client import (DongleConflict, DongleError, DongleInvalid, DongleNotFound, DongleTimeout,
                             KeyClient)
from ui import dialogs
from ui.widgets.key_files_view import KeyFilesView, PAGE_LIST


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture
def cl(key):
    client = KeyClient(key.url)
    yield client
    client.close()


def _put(cl, *names):
    for n in names:
        cl.upload(n, n.encode() * 3)


def _names(cl):
    return sorted(f.name for f in cl.files())


# --- client / simulateur --------------------------------------------------------------------------------
def test_rename_ok_and_features(cl):
    _put(cl, "FLEUR.EXP")
    r = cl.rename("FLEUR.EXP", "ROSE.EXP")
    assert (r.name, r.size) == ("ROSE.EXP", len(b"FLEUR.EXP") * 3) and len(r.sha256) == 64
    assert _names(cl) == ["ROSE.EXP"]
    assert {"rename", "reboot"} <= set(cl.status().features)


def test_rename_not_found_case_insensitive(cl):
    with pytest.raises(DongleNotFound):
        cl.rename("ABSENT.EXP", "X.EXP")
    _put(cl, "FLEUR.EXP")
    assert cl.rename("fleur.exp", "ROSE.EXP").name == "ROSE.EXP"


def test_rename_exists_then_overwrite(cl):
    _put(cl, "A.EXP", "B.EXP")
    with pytest.raises(DongleConflict) as e:
        cl.rename("A.EXP", "b.exp")
    assert e.value.code == c.E_EXISTS and _names(cl) == ["A.EXP", "B.EXP"]
    cl.rename("A.EXP", "B.EXP", overwrite=True)
    assert _names(cl) == ["B.EXP"]


def test_rename_case_only_allowed(cl):
    _put(cl, "FLEUR.EXP")
    cl.rename("FLEUR.EXP", "Fleur.EXP")
    assert _names(cl) == ["Fleur.EXP"]


def test_rename_invalid_name_client_and_server(cl):
    _put(cl, "A.EXP")
    with pytest.raises(DongleInvalid):
        cl.rename("A.EXP", "bad name.EXP")
    import requests
    r = requests.post(cl.base_url + "/rename", params={"from": "A.EXP", "to": "CON.EXP"})
    assert r.status_code == 422 and r.json()["error"]["code"] == c.E_INVALID_NAME


def test_rename_refused_with_origin(cl):
    import requests
    r = requests.post(cl.base_url + "/rename", params={"from": "A.EXP", "to": "B.EXP"},
                      headers={"Origin": "http://evil"})
    assert r.status_code == 403


def test_reboot_202(cl):
    assert cl.reboot() is None


def test_features_tolerant():
    base = {"api": 1}
    assert c.KeyStatus.from_json(base).features == ()
    assert c.KeyStatus.from_json({**base, "features": "rename"}).features == ()
    assert c.KeyStatus.from_json({**base, "features": ["rename", 3, "reboot"]}).features == ("rename", "reboot")


# --- core.key_files -------------------------------------------------------------------------------------
def test_rename_companions_and_extension_kept(cl):
    _put(cl, "FLEUR.EXP", "FLEUR.INF", "FLEUR.BMP", "AUTRE.EXP")
    files, final, done, warns = kf.rename(cl, "FLEUR.EXP", "ROSE")
    assert (final, done, warns) == ("ROSE.EXP", [".INF", ".BMP"], [])
    assert [f.name for f in files] == ["AUTRE.EXP", "ROSE.EXP", "ROSE.INF", "ROSE.BMP"]


def test_rename_without_companions(cl):
    _put(cl, "FLEUR.EXP")
    assert kf.rename(cl, "FLEUR.EXP", "ROSE.EXP")[2:] == ([], [])


def test_rename_companion_failure_is_warning(cl):
    _put(cl, "FLEUR.EXP", "FLEUR.INF", "ROSE.INF")
    _, final, done, warns = kf.rename(cl, "FLEUR.EXP", "ROSE")
    assert final == "ROSE.EXP" and done == [] and len(warns) == 1 and "FLEUR.INF" in warns[0]
    assert "ROSE.EXP" in _names(cl)


def test_rename_validates_before_any_call():
    class Boom:
        def __getattr__(self, n):
            raise AssertionError("aucun appel attendu")
    with pytest.raises(DongleInvalid):
        kf.rename(Boom(), "A.EXP", "mauvais nom!")


def test_listing_retries_once(monkeypatch):
    monkeypatch.setattr(kf.time, "sleep", lambda s: None)

    class Flaky:
        def __init__(self, fails):
            self.fails, self.calls = fails, 0

        def files(self):
            self.calls += 1
            if self.calls <= self.fails:
                raise DongleTimeout("lent")
            return [c.RemoteFile("A.EXP", 1, "")]
    f = Flaky(1)
    assert [x.name for x in kf.listing(f)] == ["A.EXP"] and f.calls == 2
    g = Flaky(2)
    with pytest.raises(DongleTimeout):
        kf.listing(g)
    assert g.calls == 2


# --- page « Relais Wi-Fi USB » ------------------------------------------------------------------------------
def _open(qtbot, ctx, key):
    ctx.use_network(key.url)
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=8000)
    v = KeyFilesView(ctx)
    qtbot.addWidget(v)
    qtbot.waitUntil(ok(lambda: v.views.currentIndex() == PAGE_LIST and "Lecture" not in v.status.text()
                       and v.refresh_btn.isEnabled()), timeout=8000)
    return v


def _select(qtbot, v, name):
    v.grid.clearSelection()
    next(v.grid.item(r) for r in range(v.grid.count()) if v.grid.item(r).text() == name).setSelected(True)
    qtbot.waitUntil(ok(lambda: v.selected_name() == name))


def test_view_rename(qtbot, ctx, key, cl, monkeypatch):
    _put(cl, "FLEUR.EXP", "FLEUR.INF")
    v = _open(qtbot, ctx, key)
    assert not v.rename_btn.isEnabled()
    _select(qtbot, v, "FLEUR.EXP")
    assert v.rename_btn.isEnabled()
    asked = []
    monkeypatch.setattr(dialogs, "ask_text", lambda *a: asked.append(a[-1]) or "ROSE")
    assert v.rename_selected()
    qtbot.waitUntil(ok(lambda: "renommé" in v.status.text()), timeout=8000)
    assert asked == ["FLEUR"]
    assert v.status.text() == "✓ FLEUR.EXP renommé en ROSE.EXP (+ INF)"
    assert _names(cl) == ["ROSE.EXP", "ROSE.INF"]


def test_view_rename_conflict_confirms_overwrite(qtbot, ctx, key, cl, monkeypatch):
    _put(cl, "A.EXP", "B.EXP")
    v = _open(qtbot, ctx, key)
    _select(qtbot, v, "A.EXP")
    monkeypatch.setattr(dialogs, "ask_text", lambda *a: "B")
    asked = []
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: asked.append(a) or True)
    v.rename_selected()
    qtbot.waitUntil(ok(lambda: "renommé" in v.status.text()), timeout=8000)
    assert asked and _names(cl) == ["B.EXP"]


def test_view_reboot(qtbot, ctx, key, monkeypatch):
    v = _open(qtbot, ctx, key)
    monkeypatch.setattr(dialogs, "confirm", lambda *a, **k: True)
    assert v.reboot_key()
    qtbot.waitUntil(ok(lambda: v._reboot_timer.isActive()), timeout=8000)
    assert "Redémarrage" in v.status.text()
    v._reboot_timer.stop()


def test_view_buttons_disabled_without_features(qtbot, ctx, key, cl):
    _put(cl, "A.EXP")
    v = _open(qtbot, ctx, key)
    _select(qtbot, v, "A.EXP")
    assert v.rename_btn.isEnabled() and v.reboot_btn.isEnabled()
    v.simulated = False
    st = ctx.dongle.state.status
    object.__setattr__(st, "features", ())
    v._sync_buttons()
    assert not v.rename_btn.isEnabled() and not v.reboot_btn.isEnabled()
    assert "Mettez à jour" in v.rename_btn.toolTip() and "Mettez à jour" in v.reboot_btn.toolTip()
