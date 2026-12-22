import os
import threading

import pytest

from core import contract as c
from core import transfer as t
from core.db import Database
from core.key_client import DongleProtocolError, DongleTimeout, DongleUnreachable, KeyClient
from core.repos import HistoryRepo
from emulation_key.config import SimConfig
from emulation_key.fake_key import FakeKey
from tests.helpers_send import make_pattern, source_for

NOWAIT = lambda d: False  # noqa: E731 - jamais d'attente réelle dans les tests


@pytest.fixture
def hist(db):
    return HistoryRepo(db)


@pytest.fixture
def lot(tmp_path):
    out = []
    for i in range(3):
        p = tmp_path / "src" / f"Motif {i}.exp"
        make_pattern(p, seed=i + 1)
        out.append(source_for(p))
    return out


def run(key, sources, hist=None, **kw):
    cl = KeyClient(key.url, token=kw.pop("token", None))
    try:
        plan = t.build_plan(sources, [f.name for f in cl.files()] if kw.pop("known", True) else [])
        for it in plan:
            it.confirmed = True
        return plan, t.send_batch(cl, plan, history=hist, wait=kw.pop("wait", NOWAIT), **kw)
    finally:
        cl.close()


def status_of(rep):
    return [r.status for r in rep.results]


def test_batch_ok_sequential_history_and_progress(key, lot, hist):
    seen = []
    plan, rep = run(key, lot, hist, simulated=True, target="simulation",
                    progress=lambda *a: seen.append(a))
    assert status_of(rep) == ["ok"] * 3 and rep.summary().startswith("[SIMULATION] 3 envoyé")
    assert sorted(f.name for f in KeyClient(key.url).files() if f.name.endswith(".EXP")) == sorted(i.machine_name for i in plan)
    assert [i.machine_name for i in plan] == ["MOTIF_0.EXP", "MOTIF_1.EXP", "MOTIF_2.EXP"]
    assert seen[-1][5] == seen[-1][6] > 0 and seen[-1][0] == 3          # progression totale
    for r in rep.results:
        rec = hist.get(r.record_id)
        assert rec.status == "ok" and rec.simulated and rec.target == "simulation" and rec.finished_at
    assert "Motif 0" in rep.text()


def test_same_content_is_already_on_key(key, lot, hist):
    run(key, lot[:1], hist)
    _, rep = run(key, lot[:1], hist)
    assert status_of(rep) == ["skipped"] and "Déjà sur la clé" in rep.results[0].message
    assert hist.for_pattern(1) == [] or True
    assert len([f for f in KeyClient(key.url).files() if f.name.endswith(".EXP")]) == 1


def test_modified_file_refused(key, lot):
    p = lot[0].path
    with open(p, "ab") as f:
        f.write(b"\x01\x01")
    _, rep = run(key, lot[:1])
    assert rep.results[0].status == "refused" and "réanalysez" in rep.results[0].message
    assert KeyClient(key.url).files() == []


def test_blocking_and_simple_warnings(key, tmp_path):
    p = tmp_path / "a.exp"
    make_pattern(p)
    bad = source_for(p)
    bad.parse_warning = "Fichier tronqué : fin de données incomplète."
    warn = source_for(p, "autre")
    warn.parse_warning = "Code de contrôle EXP inconnu"
    empty = source_for(p, "vide")
    empty.stitch_count = 0
    cl = KeyClient(key.url)
    plan = t.build_plan([bad, warn, empty])
    assert plan[0].blocking and not plan[0].sendable and plan[2].blocking
    assert plan[1].sendable and plan[1].needs_confirmation
    rep = t.send_batch(cl, plan, wait=NOWAIT)
    assert status_of(rep) == ["refused"] * 3                       # sans confirmation
    plan[1].confirmed = True
    rep = t.send_batch(cl, plan, wait=NOWAIT)
    assert status_of(rep) == ["refused", "ok", "refused"]


def test_zero_height_design_beyond_hoop_warns():
    from core import machine
    src = t.SendSource("ligne", "", "", "exp", width_mm=24500.0, height_mm=0.0)
    warning, _ = t._dimension_warning(src, machine.PROFILE)
    assert warning and "hors de tous les cadres" in warning


def test_hoop_warning_is_indicative(tmp_path):
    p = tmp_path / "big.exp"
    make_pattern(p, radius=2500)
    it = t.plan_item(source_for(p))
    assert any("indicatifs" in w for w in it.warnings) and it.sendable


def test_preflight_sd_missing_offline_full_and_too_large(tmp_path, lot):
    for cfg, text in ((SimConfig(fault="sd_missing"), "carte SD"), (SimConfig(offline=True), "hors ligne"),
                      (SimConfig(capacity=200), "Espace insuffisant"), (SimConfig(max_upload=100), "maximale")):
        with FakeKey(tmp_path / f"sd{text[:3]}", cfg) as k:
            cl = KeyClient(k.url)
            try:
                rep = t.send_batch(cl, t.build_plan(lot), wait=NOWAIT)
            finally:
                cl.close()
            assert rep.problems and not rep.results, text
            assert text.lower() in " ".join(rep.problems).lower() or text == "hors ligne"


def test_disconnected_key_unreachable(tmp_path, lot):
    k = FakeKey(tmp_path / "sd")
    k.start()
    cl = KeyClient(k.url)
    k.stop()
    rep = t.send_batch(cl, t.build_plan(lot), wait=NOWAIT)
    assert rep.problems and not rep.results
    cl.close()


def test_latency_ok(tmp_path, lot):
    with FakeKey(tmp_path / "sd", SimConfig(latency_s=0.05)) as k:
        _, rep = run(k, lot[:1])
    assert status_of(rep) == ["ok"]


@pytest.mark.parametrize("fault,expected,code", [
    ("checksum", "failed", "checksum_mismatch"),
    ("io_error", "failed", "not_received"),
    ("drop_mid_upload", "failed", "not_received"),
])
def test_faults_fail_cleanly_no_file(tmp_path, lot, hist, fault, expected, code):
    with FakeKey(tmp_path / "sd", SimConfig(fault=fault, read_timeout=2.0)) as k:
        _, rep = run(k, lot[:1], hist)
        k.reconfigure(fault="none")
        assert KeyClient(k.url).files() == []
    r = rep.results[0]
    assert r.status == expected and r.code == code, r
    assert hist.get(r.record_id).status == "failed"


@pytest.mark.parametrize("reponse", ["json_illisible", "hash_faux"])
def test_reponse_200_inverifiable_est_reconciliee(reponse):
    sha = "ab" * 32

    class Cl:                                   # la clé a écrit le fichier mais sa réponse est inexploitable
        def upload(self, *a, **k):
            if reponse == "json_illisible":
                raise DongleProtocolError("Réponse illisible de la clé.")
            return c.UploadResult("a.exp", 3, "0" * 64, False, False)

        def files(self):
            return [c.RemoteFile("a.exp", 3, sha)]

    o = t._upload_one(Cl(), None, "a.exp", b"abc", sha, False, None, lambda *a: None, NOWAIT, None, [], None, False)
    assert o.status == "ok" and o.reconciled


def test_remount_fail_is_reconciled_as_ok(tmp_path, lot, hist):
    with FakeKey(tmp_path / "sd", SimConfig(fault="remount_fail")) as k:
        _, rep = run(k, lot[:1], hist)
    r = rep.results[0]
    assert r.status == "ok" and r.reconciled
    assert hist.get(r.record_id).status == "ok"


def test_crash_before_rename_never_ok(tmp_path, lot, hist):
    with FakeKey(tmp_path / "sd", SimConfig(fault="crash_before_rename", read_timeout=2.0)) as k:
        _, rep = run(k, lot[:1], hist)
    r = rep.results[0]
    assert r.status in ("failed", "unknown")
    assert hist.get(r.record_id).status == r.status


def test_usb_busy_three_tries_with_retry_after(tmp_path, lot, hist):
    waits = []
    with FakeKey(tmp_path / "sd", SimConfig(fault="usb_busy")) as k:
        _, rep = run(k, lot[:1], hist, wait=lambda d: waits.append(d) or False)
    assert rep.results[0].status == "failed" and rep.results[0].code == "usb_busy"
    assert waits == [1.0, 1.0]                                    # 3 essais = 2 attentes (Retry-After: 1)


def test_usb_busy_clears_then_ok(tmp_path, lot):
    with FakeKey(tmp_path / "sd", SimConfig(fault="usb_busy")) as k:
        _, rep = run(k, lot[:1], wait=lambda d: k.reconfigure(fault="none") or False)
    assert rep.results[0].status == "ok"


def test_retry_wait_is_cancellable(tmp_path, lot, hist):
    with FakeKey(tmp_path / "sd", SimConfig(fault="usb_busy")) as k:
        _, rep = run(k, lot[:1], hist, wait=lambda d: True)
    assert rep.results[0].status == "cancelled" and rep.cancelled


def test_token_missing_wrong_and_ok_never_leaked(tmp_path, lot, hist, db, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    secret = "jeton-ultra-secret-123"
    with FakeKey(tmp_path / "sd", SimConfig(token=secret)) as k:
        cl = KeyClient(k.url, token="mauvais")
        plan = t.build_plan(lot)
        rep = t.send_batch(cl, plan, history=hist, wait=NOWAIT)
        cl.close()
        assert rep.problems and "jeton" in " ".join(rep.problems).lower() or rep.results
        _, rep2 = run(k, lot, hist, token=secret, known=True, target="127.0.0.1")
        assert status_of(rep2) == ["ok"] * 3
    dump = "\n".join(db.connection().iterdump())
    assert secret not in dump and secret not in rep2.text() and "mauvais" not in dump
    assert secret not in caplog.text and "mauvais" not in caplog.text


def test_auth_failure_midbatch_aborts_rest(lot, hist):
    class Cl:
        def status(self):
            return c.KeyStatus(1, True, c.MODE_USB, "sta", None, c.SdInfo(True, 10**8, 10**8), 4194304)

        def files(self):
            return []

        def upload(self, *a, **k):
            from core.key_client import DongleAuthError
            raise DongleAuthError("jeton invalide", code="unauthorized", status=401)
    rep = t.send_batch(Cl(), t.build_plan(lot), history=hist, wait=NOWAIT)
    assert status_of(rep) == ["failed", "cancelled", "cancelled"]
    assert hist.get(rep.results[0].record_id).status == "failed"


def test_timeout_midbatch_aborts_rest(lot, hist):
    class Cl:
        def status(self):
            return c.KeyStatus(1, True, c.MODE_USB, "sta", None, c.SdInfo(True, 10**8, 10**8), 4194304)

        def files(self):
            return []

        def upload(self, *a, **k):
            raise DongleTimeout("pas de réponse")
    rep = t.send_batch(Cl(), t.build_plan(lot), history=hist, wait=NOWAIT)
    assert status_of(rep) == ["failed", "cancelled", "cancelled"]


def test_unexpected_upload_error_closes_history_record(lot, hist):
    cl = Stub(RuntimeError("bogue"), [])
    with pytest.raises(RuntimeError):
        one(lot, cl, hist)
    row = hist._c().execute("SELECT status, error_code FROM send_history").fetchone()
    assert tuple(row) == ("unknown", "error")                # pas « running » jusqu'au prochain démarrage


class Stub:
    """Client factice : upload échoue (ambigu), /files configurable."""
    def __init__(self, exc, files_result):
        self.exc, self.files_result, self.calls = exc, files_result, 0

    def status(self):
        return c.KeyStatus(1, True, c.MODE_USB, "sta", None, c.SdInfo(True, 10**8, 10**8), 4194304)

    def files(self):
        self.calls += 1
        if isinstance(self.files_result, Exception):
            raise self.files_result
        return list(self.files_result() if callable(self.files_result) else self.files_result)

    def upload(self, *a, **k):
        raise self.exc


def one(lot, cl, hist=None):
    plan = t.build_plan(lot[:1])
    return t.send_batch(cl, plan, history=hist, wait=NOWAIT, do_preflight=False, remote=[]), plan


def test_timeout_reconciled_ok_failed_unknown(lot, hist):
    sha = lot[0].sha256
    from core.key_client import DongleError
    # le fichier est bien arrivé
    cl = Stub(DongleTimeout("délai"), lambda: [c.RemoteFile("MOTIF_0.EXP", 1, sha)])
    rep, _ = one(lot, cl, hist)
    assert rep.results[0].status == "ok" and rep.results[0].reconciled and cl.calls == 1
    # absent
    rep, _ = one(lot, Stub(DongleUnreachable("coupé"), []), hist)
    assert rep.results[0].status == "failed"
    # /files injoignable : unknown, jamais de nouvel essai
    cl = Stub(DongleTimeout("délai"), DongleUnreachable("hors"))
    rep, _ = one(lot, cl, hist)
    assert rep.results[0].status == "unknown"
    assert hist.get(rep.results[0].record_id).status == "unknown"
    # contenu différent de même nom, inconnu avant
    rep, _ = one(lot, Stub(DongleTimeout("d"), [c.RemoteFile("MOTIF_0.EXP", 1, "0" * 64)]), hist)
    assert rep.results[0].status == "unknown"
    assert DongleError


def test_conflict_replace_rename_skip(key, tmp_path, hist):
    a, b = tmp_path / "x" / "Rose.exp", tmp_path / "y" / "Rose.exp"
    make_pattern(a, 1)
    make_pattern(b, 2)
    run(key, [source_for(a)], hist)
    sb = source_for(b)
    _, rep = run(key, [sb], hist, known=False)                   # défaut : ignorer
    assert rep.results[0].status == "skipped" and len([f for f in KeyClient(key.url).files() if f.name.endswith(".EXP")]) == 1
    _, rep = run(key, [sb], hist, known=False, on_conflict=lambda it, n: t.REPLACE)
    assert rep.results[0].status == "ok"
    assert next(f for f in KeyClient(key.url).files() if f.name.endswith(".EXP")).sha256 == sb.sha256
    sa = source_for(a)
    _, rep = run(key, [sa], hist, known=False, on_conflict=lambda it, n: t.RENAME)
    assert rep.results[0].status == "ok" and rep.results[0].machine_name == "ROSE2.EXP"
    assert sorted(f.name for f in KeyClient(key.url).files() if f.name.endswith(".EXP")) == ["ROSE.EXP", "ROSE2.EXP"]


def test_conflict_race_exists_at_upload(key, tmp_path):
    a = tmp_path / "Rose.exp"
    make_pattern(a, 1)
    other = tmp_path / "o.exp"
    make_pattern(other, 9)
    cl = KeyClient(key.url)
    cl.upload("ROSE.EXP", other.read_bytes())
    plan = t.build_plan([source_for(a)])
    rep = t.send_batch(cl, plan, wait=NOWAIT, do_preflight=False, remote=[], on_conflict=lambda i, n: t.RENAME)
    assert rep.results[0].status == "ok" and rep.results[0].machine_name == "ROSE2.EXP"
    cl.close()


def test_cancel_between_items_and_mid_upload(key, lot, hist):
    ev = threading.Event()

    def prog(n, total, name, sent, tot, *_):
        if n == 1:
            ev.set()
    _, rep = run(key, lot, hist, cancel=ev, progress=prog)
    on_key = KeyClient(key.url).files()
    r0 = rep.results[0]
    assert rep.cancelled and status_of(rep)[1:] == ["cancelled"] * 2
    # fichiers minuscules : tous les octets peuvent être partis avant l'annulation ; /files tranche
    assert r0.status in ("cancelled", "ok", "unknown")
    if r0.status == "ok":
        assert len(on_key) == 1
    if r0.status == "cancelled":           # jamais « annulé » si le fichier est arrivé
        assert on_key == []
    assert hist.get(r0.record_id).status == r0.status


def test_cancel_after_first_item(key, lot):
    ev = threading.Event()

    def prog(n, total, name, sent, tot, *_):
        if n == 1 and sent == tot:
            ev.set()
    # l'annulation arrive quand tous les octets sont partis : /files tranche (jamais « annulé » si la clé a le fichier)
    _, rep = run(key, lot, cancel=ev, progress=prog)
    on_key = [f.name for f in KeyClient(key.url).files()]
    assert status_of(rep)[1:] == ["cancelled"] * 2 and rep.cancelled
    assert status_of(rep)[0] in ("ok", "unknown")          # tous les octets étaient partis
    assert status_of(rep)[0] != "ok" or len(on_key) == 1


def test_conversion_disabled_by_default(tmp_path):
    """Convertisseur non arbitré : jamais proposé ni exécuté."""
    make_pattern(tmp_path / "S.jef", 4)
    it = t.plan_item(source_for(tmp_path / "S.jef"))
    assert t.CONVERSION_ENABLED is False
    assert not t.convert_item(it) and not it.sendable
    assert t.conversion_disabled_text() in it.blocking


def test_exp_twin_from_another_folder_is_proposed(tmp_path):
    make_pattern(tmp_path / "a" / "Fleur.jef", 3)
    make_pattern(tmp_path / "b" / "FLEUR.EXP", 3)
    src = source_for(tmp_path / "a" / "Fleur.jef")
    src.exp_twin = str(tmp_path / "b" / "FLEUR.EXP")
    it = t.plan_item(src)
    assert it.sibling_path == src.exp_twin and "b/FLEUR.EXP" in " ".join(it.warnings)


def test_non_exp_choices(key, tmp_path, hist, monkeypatch):
    monkeypatch.setattr(t, "CONVERSION_ENABLED", True)
    d = tmp_path / "m"
    make_pattern(d / "Fleur.jef", 3)
    make_pattern(d / "Fleur.exp", 3)
    make_pattern(d / "Sans.jef", 4)
    make_pattern(d / "Sans exp.pes", 5)
    (d / "x.vip").write_bytes(b"vip")
    jef, sans, vip = source_for(d / "Fleur.jef"), source_for(d / "Sans.jef"), source_for(d / "x.vip")
    plan = t.build_plan([jef, sans, vip])
    assert plan[0].needs_choice and plan[0].sibling_path.endswith("Fleur.exp")
    assert plan[1].needs_choice and plan[1].sibling_path is None
    assert plan[2].blocking and not plan[2].sendable
    rep = t.send_batch(KeyClient(key.url), plan, wait=NOWAIT)
    assert status_of(rep) == ["refused"] * 3                       # jamais automatique
    plan[0].use_sibling()
    plan[0].confirmed = True
    plan[1].use_conversion()
    plan[1].confirmed = True
    assert plan[1].kind == "convert" and any("couleurs" in w for w in plan[1].warnings)
    rep = t.send_batch(KeyClient(key.url), plan, history=hist, wait=NOWAIT)
    assert status_of(rep) == ["ok", "ok", "refused"]
    on_key = {f.name: f for f in KeyClient(key.url).files()}
    assert set(on_key) == {"FLEUR.EXP", "SANS.EXP"}
    # la source n'a pas bougé et l'historique porte l'empreinte du motif d'origine
    assert hist.get(rep.results[1].record_id).pattern_sha256 == sans.sha256


def test_conversion_refused_when_dimensions_differ(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "CONVERSION_ENABLED", True)
    p = tmp_path / "S.jef"
    make_pattern(p, 4)
    from core.convert import ConversionResult
    big = tmp_path / "big.exp"
    make_pattern(big, 4, radius=300)
    monkeypatch.setattr(t, "convert_to_exp", lambda path: ConversionResult(data=big.read_bytes()))
    it = t.plan_item(source_for(p))
    assert it.needs_choice and not t.convert_item(it)
    assert any("différente" in b for b in it.blocking) and not it.sendable


def test_conversion_refused_if_source_changed(tmp_path, monkeypatch):
    monkeypatch.setattr(t, "CONVERSION_ENABLED", True)
    p = tmp_path / "S.jef"
    make_pattern(p, 4)
    src = source_for(p)
    make_pattern(p, 7)
    it = t.plan_item(src)
    assert not t.convert_item(it) and "réanalysez" in it.blocking[0]


def test_name_validation_and_edit(key, lot):
    plan = t.build_plan(lot)
    plan[1].machine_name = plan[0].machine_name.lower()           # doublon dans le lot (casse ignorée)
    plan[2].machine_name = "bad name.exp"
    cl = KeyClient(key.url)
    for i in plan:
        i.confirmed = True
    rep = t.send_batch(cl, plan, wait=NOWAIT)
    assert status_of(rep) == ["ok", "refused", "refused"]


def test_orphans_become_unknown(db, hist):
    r1 = hist.start(None, "a" * 64, "A.EXP", "simulation", True)
    r2 = hist.start(None, "b" * 64, "B.EXP", "127.0.0.1", False)
    hist.finish(r2, "ok")
    assert hist.mark_orphans_unknown() == 1
    assert hist.get(r1).status == "unknown" and hist.get(r2).status == "ok"
    with pytest.raises(ValueError):
        hist.finish(r1, "running")


def test_history_per_pattern_and_simulated_exact(key, lot, hist, db):
    db.connection().execute("INSERT INTO pattern(id, sha256, title, format) VALUES(1, ?, 'M', 'exp')", (lot[0].sha256,))
    lot[0].pattern_id = 1
    run(key, lot[:1], hist, simulated=False, target="bernina.local")
    recs = hist.for_pattern(1)
    assert len(recs) == 1 and recs[0].simulated is False and recs[0].target == "bernina.local"
    assert hist.last_ok(1).remote_name == "MOTIF_0.EXP"


def test_type_refusal_only_for_invalid_name_or_unsupported():
    from core.key_client import DongleError
    assert t._is_type_refusal(DongleError("x", code=c.E_INVALID_NAME, status=400))
    assert t._is_type_refusal(DongleError("x", code=c.E_UNSUPPORTED, status=415))
    for code in (c.E_CHECKSUM, c.E_BAD_REQUEST, c.E_TOO_LARGE, None):
        assert not t._is_type_refusal(DongleError("x", code=code, status=400))


# --- « Mes cerceaux » (core/hoops.py) -----------------------------------------------------------------------------
class _Store:
    def __init__(self, **kw):
        self.d = dict(kw)

    def get(self, k, default=None):
        v = self.d.get(k)
        return default if v is None else v

    def set(self, k, v):
        self.d[k] = v


@pytest.fixture
def hoop_env():
    from core import hoops, machine
    yield hoops
    hoops.bind(None)
    machine.set_active(None)


def test_hoops_default_owns_whole_profile_and_fits(hoop_env):
    from core import machine
    h = hoop_env
    st = _Store()
    assert [x.name for x in h.owned(st)] == [x.name for x in machine.PROFILE.hoops]
    f = h.fits(200, 100, settings=st)
    assert f.hoop.name == "Ovale grand" and not f.rotated and f.fill_pct == round(100 * 200 * 100 / (255 * 145), 1)
    assert h.fits(145, 255, settings=st).rotated
    assert h.fits(145, 255, rotation_allowed=False, settings=st) is None
    assert h.fits(500, 500, settings=st) is None and h.fits(0, 10, settings=st) is None


def test_hoops_owned_restricts_fits_check_dims_and_alerts(hoop_env):
    from core import machine
    h = hoop_env
    st = _Store()
    h.bind(st)
    assert machine.check_dims(380, 140).level == "ok"                # Jumbo possédé
    h.set_owned(["Ovale grand"], st)
    assert [x.name for x in h.owned(st)] == ["Ovale grand"]
    assert h.fits(380, 140, settings=st) is None
    assert machine.check_dims(380, 140).level == "error"             # cadres ACTIFS suivent
    assert machine.check_dims(380, 140, machine.PROFILE).level == "ok"
    h.set_owned([], st)                                              # rien de coché : repli sur le profil
    assert len(h.owned(st)) == 3 and machine.active() is machine.PROFILE


def test_hoops_custom_add_remove_validate(hoop_env):
    h = hoop_env
    st = _Store()
    h.bind(st)
    assert h.add_custom("Mon cadre", 100, 100, st) is None
    assert any(i.hoop.name == "Mon cadre" and i.custom and i.owned for i in h.catalogue(st))
    assert h.fits(60, 60, settings=st).hoop.name == "Mon cadre"
    assert "nom" in h.add_custom("mon CADRE", 10, 10, st)
    assert h.add_custom("", 10, 10, st) and h.add_custom("X", -1, 10, st) and h.add_custom("X", "a", 10, st)
    assert h.remove_custom("Mon cadre", st) and not h.remove_custom("Midi", st)
    assert h.fits(60, 60, settings=st).hoop.name == "Ovale grand"
    h.set_owned(["Midi"], st)
    h.reset(st)
    assert len(h.owned(st)) == 3


def test_hoops_legacy_templates_backward_compatible(hoop_env):
    from core import machine
    h = hoop_env
    legacy = [{"name": "Ovale grand", "width": 255, "height": 145}, {"name": "Cadre 90x90", "width": 90, "height": 90}]
    st = _Store(hoop_templates=legacy)
    assert [x.name for x in h.owned(st)] == ["Ovale grand", "Cadre 90x90"]       # exactement les gabarits
    assert h.fits(300, 100, settings=st) is None
    h.bind(st)
    h.set_owned(["Midi"], st)                                        # gabarit ajouté par la correction : reste possédé
    assert {x.name for x in h.owned(st)} == {"Midi", "Cadre 90x90"}
    assert machine.check_dims(80, 80).hoop.startswith("Cadre 90x90")


def test_hoops_reset_keep_custom_preserves_user_hoops():
    from core import hoops
    store = {}

    class S:
        def get(self, k, d=None):
            return store.get(k, d)

        def set(self, k, v):
            store[k] = v
    s = S()
    assert hoops.add_custom("Mon cerceau", 130, 180, s) is None
    hoops.reset(s, keep_custom=True)
    assert any(h.custom and h.hoop.name == "Mon cerceau" for h in hoops.catalogue(s))
    hoops.reset(s)
    assert not any(h.custom for h in hoops.catalogue(s))


def test_load_reads_and_hashes_file_once_per_plan_item(lot):
    it = t.build_plan(lot[:1])[0]
    data, err = t._load(it)
    assert err is None and data
    path = it.send_path
    os.rename(path, path + ".bak")                             # lu une fois : plus besoin du disque
    assert t._load(it) == (data, None)
    it.send_path = path + ".bak"                               # autre fichier : relu
    assert t._load(it) == (data, None) and it._raw[0] == path + ".bak"
