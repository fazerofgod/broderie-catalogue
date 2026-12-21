import threading

import pytest

from core import explore_nas, keychain, settings, source_guard
from core.nas.sync import SyncState


@pytest.fixture(autouse=True)
def _no_keychain(monkeypatch):
    monkeypatch.setattr(keychain, "get_secret", lambda a: None)
    monkeypatch.setattr(explore_nas, "_token_loaded", False)


class _Runner:
    def __init__(self):
        self.calls = []

    def submit(self, fn, **kw):
        self.calls.append(kw.get("key"))


def test_cle_globale():
    assert settings.is_global(explore_nas.KEY_URL)


def test_apply_setting_reconfigure_et_retire_la_protection(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    try:
        explore_nas.apply_setting(str(a))
        source_guard.protect(a)
        explore_nas.apply_setting(str(b))
        assert not source_guard.is_protected(a)
        assert explore_nas._url == str(b)
        explore_nas.apply_setting("")
        assert explore_nas._url is None
    finally:
        explore_nas.configure(None)
        source_guard.unprotect_all()


def test_demarrage_sans_adresse_ne_lance_rien():
    explore_nas.configure(None)
    r = _Runner()
    assert explore_nas.start_sync(r) is None and r.calls == []


def test_demarrage_avec_adresse_lance_la_synchro():
    explore_nas.configure("/tmp")
    try:
        r = _Runner()
        explore_nas.start_sync(r)
        assert r.calls == ["nas-sync"]
    finally:
        explore_nas.configure(None)


def test_texte_d_etat():
    t = explore_nas.status_text
    assert t(SyncState("never")) == "Jamais synchronisé"
    assert t(SyncState("updated", "2026-12-20T03:00:00+00:00", 42, 1)).startswith("À jour : index du 20/12/2026")
    assert "42 motifs" in t(SyncState("up_to_date", "2026-12-20T03:00:00", 42, 1))
    assert t(SyncState("offline", "2026-12-20T03:00:00", 1, 1)).startswith("Hors ligne : index du 20/12/2026")
    assert t(SyncState("offline")) == "Hors ligne"
    assert t(SyncState("error", message="boom")) == "Erreur : boom"
    assert t(SyncState("denied", message="Accès refusé par le NAS : x")) == "Accès refusé par le NAS : x"


def test_jeton_lu_une_fois_du_trousseau(monkeypatch):
    calls = []
    monkeypatch.setattr(keychain, "get_secret", lambda a: calls.append(a) or "tok")
    assert explore_nas.has_token() and explore_nas._creds()[1] == "tok" and calls == [keychain.NAS_TOKEN]
    explore_nas.set_token(None)
    assert not explore_nas.has_token() and len(calls) == 1


class _Now:
    def submit(self, fn, **kw):
        class TC:
            cancel = threading.Event()
            progress = None
        return fn(TC)


def test_synchro_envoie_le_jeton_et_ignore_un_resultat_perime(monkeypatch):
    seen = []
    monkeypatch.setattr("core.nas.transport.transport_for", lambda url, session=None, token=None: seen.append((url, token)))
    monkeypatch.setattr(explore_nas, "sync", lambda *a: SyncState("updated", count=1))
    monkeypatch.setattr(explore_nas, "_last", None)
    try:
        explore_nas.configure("/Volumes/x", token="tok")
        explore_nas.start_sync(_Now())
        assert seen == [("/Volumes/x", "tok")] and explore_nas._last.status == "updated"
        explore_nas._last = None
        monkeypatch.setattr(explore_nas, "sync", lambda *a: explore_nas.configure("/autre") or SyncState("updated"))
        explore_nas.start_sync(_Now())
        assert explore_nas._last is None                      # l'adresse a changé pendant la synchro
    finally:
        explore_nas.configure(None)


def test_reglage_absent_adresse_par_defaut_vide_desactive():
    from core.nas import DEFAULT_URL
    try:
        explore_nas.apply_setting(None)
        assert explore_nas._url == DEFAULT_URL
        explore_nas.apply_setting("")
        assert explore_nas._url is None
    finally:
        explore_nas.configure(None)


def test_sans_jeton_mode_public_sans_manifeste(monkeypatch):
    monkeypatch.setattr(explore_nas, "sync", lambda *a: pytest.fail("manifeste"))
    monkeypatch.setattr(explore_nas, "_last", None)
    try:
        explore_nas.configure("https://x.ts.net")
        explore_nas.set_token(None)
        st = explore_nas.start_sync(_Now())
        assert st.status == "public" and explore_nas._last.status == "public"
        assert "Accès public" in explore_nas.status_text(st) and "20 motifs" in explore_nas.status_text(st)
    finally:
        explore_nas.configure(None)
