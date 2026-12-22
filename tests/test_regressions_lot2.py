"""Non-régression du lot 2 : packaging, emplacement des données, indexeur, simulateur, journaux…"""
import importlib.util
import logging
import os
import subprocess
import sys
import unicodedata
from pathlib import Path

import pytest
import requests

from core import deps, discovery, paths
from core import indexer as ix_mod
from core.db import Database
from core.indexer import Indexer
from core.logging_setup import RedactFilter, redact
from core.repositories import RepoError, SettingsRepo, SourceFolderRepo
from emulation_key.sd_store import SdStore

ROOT = Path(__file__).resolve().parent.parent


def ok(cond):
    return lambda: bool(cond())


def sess():
    s = requests.Session()
    s.trust_env = False
    return s


# --- 1. packaging / deps ------------------------------------------------------------------
def test_hidden_imports_declared_and_consumed_as_words():
    out = subprocess.run(
        ["bash", "-c", f'source "{ROOT}/packaging/app.conf"; for m in ${{PY_HIDDEN_IMPORTS:-}}; do echo "$m"; done'],
        capture_output=True, text=True, check=True).stdout.split()
    assert {"pyembroidery", "PIL", "numpy"} <= set(out)
    build = (ROOT / "packaging" / "build_app.sh").read_text(encoding="utf-8")
    assert 'for m in ${PY_HIDDEN_IMPORTS:-}; do args+=(--hidden-import "$m"); done' in build


def test_deps_frozen_detects_by_import_not_metadata(monkeypatch):
    monkeypatch.setattr("sys.frozen", True, raising=False)

    def boom(*a, **k):
        raise AssertionError("métadonnées interrogées en mode frozen")

    monkeypatch.setattr(deps.md, "version", boom)
    st = deps.check()
    assert all(s.installed and s.version is None for s in st)
    assert not deps.check([("nopkg", "no_such_module_xyz")])[0].installed


# --- 2 + 4. changement d'emplacement -------------------------------------------------------
def seed(ctx, corpus):
    ctx.folders.add(corpus)
    ctx.settings.set("marque", "x")
    (paths.thumbs_dir() / "a.png").write_bytes(b"png")
    (paths.simulator_sd_dir() / "A.EXP").write_bytes(b"exp")


def test_change_data_dir_migrates_db_thumbs_sd_and_keeps_old(ctx, corpus, tmp_path):
    seed(ctx, corpus)
    old = paths.data_dir()
    new = tmp_path / "neuf"
    new.mkdir()
    assert ctx.change_data_dir(str(new)) is None
    assert paths.data_dir() == new
    assert paths.read_bootstrap()["data_dir"] == str(new)
    assert not (new / "thumbs").exists()                   # le cache n'est plus copié...
    assert (paths.thumbs_dir() / "a.png").read_bytes() == b"png"   # ...il reste dans le dossier de cache
    assert (new / "simulator_sd" / "A.EXP").read_bytes() == b"exp"
    assert ctx.settings.get("marque") == "x" and len(ctx.folders.list()) == 1
    assert ctx.db.path == new / "catalogue.sqlite3"
    # l'ancien emplacement n'est jamais supprimé
    assert (old / "catalogue.sqlite3").exists() and True
    assert not list(new.glob("*.migrating"))


def test_change_data_dir_failure_rolls_back_everything(ctx, corpus, tmp_path, monkeypatch):
    seed(ctx, corpus)
    before = paths.read_bootstrap()
    new = tmp_path / "neuf"
    new.mkdir()
    import ui.context as uc

    def boom(*a, **k):
        raise OSError("disque plein")

    monkeypatch.setattr(uc.shutil, "copytree", boom)
    err = ctx.change_data_dir(str(new))
    assert err and "disque plein" in err
    assert paths.read_bootstrap() == before and paths.data_dir() != new
    assert list(new.iterdir()) == []                       # rien ne reste sur la cible
    ctx.settings.set("apres", 1)                           # l'ancienne base est toujours active
    assert ctx.settings.get("apres") == 1 and ctx.db.path.parent == paths.data_dir()


def test_change_data_dir_invalid_new_db_never_writes_bootstrap(ctx, tmp_path):
    new = tmp_path / "neuf"
    new.mkdir()
    bad = new / "catalogue.sqlite3"
    bad.write_bytes(b"pas une base sqlite" * 100)
    before = paths.read_bootstrap()
    err = ctx.change_data_dir(str(new), confirm_existing=lambda t: True)
    assert err and paths.read_bootstrap() == before
    assert bad.read_bytes().startswith(b"pas une base")    # base existante non touchée
    assert ctx.db.connection().execute("select 1").fetchone()[0] == 1


def test_change_data_dir_existing_db_needs_confirmation_and_is_used_as_is(ctx, corpus, tmp_path):
    seed(ctx, corpus)
    new = tmp_path / "neuf"
    new.mkdir()
    other = Database(new / "catalogue.sqlite3")
    SettingsRepo(other).set("origine", "autre")
    other.close_all()
    assert ctx.change_data_dir(str(new)) and paths.data_dir() != new            # sans confirmation
    assert ctx.change_data_dir(str(new), lambda t: False) and paths.data_dir() != new
    asked = []
    assert ctx.change_data_dir(str(new), lambda t: asked.append(t) or True) is None
    assert asked == [new] and paths.data_dir() == new
    assert ctx.settings.get("origine") == "autre" and ctx.settings.get("marque") is None
    assert ctx.folders.list() == []                        # telle quelle : rien n'est recopié
    assert not (new / "thumbs" / "a.png").exists()


def test_change_data_dir_refuses_non_empty_target_without_db(ctx, tmp_path):
    new = tmp_path / "neuf"
    (new / "simulator_sd").mkdir(parents=True)
    (new / "simulator_sd" / "x.exp").write_bytes(b"x")
    err = ctx.change_data_dir(str(new))
    assert err and "pas vide" in err and paths.data_dir() != new


# --- 2. main : emplacement personnalisé inutilisable ----------------------------------------
def test_main_unusable_custom_location_dialog_choices(tmp_path):
    import main
    blocker = tmp_path / "fichier"
    blocker.write_text("x")
    paths.set_custom_data_dir(blocker / "sous")
    answers = iter(["retry", "default"])
    messages = []

    def ask(msg):
        messages.append(msg)
        return next(answers)

    assert main.prepare_data_location(ask=ask) is True
    assert len(messages) == 2 and "inutilisable" in messages[0]
    assert paths.data_dir() == paths.base_dir()                     # défaut pour la session
    assert paths.read_bootstrap()["data_dir"] == str(blocker / "sous")   # réglage conservé
    assert paths.db_path().parent == paths.base_dir()
    paths.clear_session_override()
    assert main.prepare_data_location(ask=lambda m: "quit") is False
    assert main.prepare_data_location(ask=lambda m: "quit") is False


def test_main_retry_succeeds_once_location_is_back(tmp_path):
    import main
    target = tmp_path / "disque" / "donnees"
    blocker = tmp_path / "disque"
    blocker.write_text("pas un dossier")
    paths.set_custom_data_dir(target)

    def ask(msg):
        blocker.unlink()                    # le « disque » revient
        return "retry"

    assert main.prepare_data_location(ask=ask) is True
    assert paths.data_dir() == target and paths.db_path().exists()


# --- 3. indexeur : report de métadonnées ---------------------------------------------------
@pytest.fixture
def idx(db, tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    f = SourceFolderRepo(db).add(root)
    return root, f, Indexer(db, batch_size=2)


def put(root, rel, data, bump=0):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + bump * 10_000_000_000))
    return p


def q(db, sql, *a):
    return db.connection().execute(sql, a).fetchall()


def decorate(db, pid):
    c = db.connection()
    c.execute("UPDATE pattern SET favorite=1, stitch_count=10, jump_count=1, trim_count=2, "
              "color_changes=3, width_mm=1.5, height_mm=2.5, parse_error='e', parse_warning='w' WHERE id=?", (pid,))
    c.execute("INSERT OR IGNORE INTO tag(name) VALUES('fleur')")
    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id) SELECT ?, id FROM tag WHERE name='fleur'", (pid,))
    c.execute("INSERT INTO color_block(pattern_id,idx,origin,rgb,thread_brand,thread_ref,layout_sig,stitch_count) VALUES(?,0,'manual',255,'Madeira','1001','SIG-ORIG',50)", (pid,))
    c.execute("INSERT INTO color_block(pattern_id,idx,origin,rgb,thread_brand,thread_ref,layout_sig,stitch_count) VALUES(?,0,'default',16,NULL,NULL,'SIG-DEF',50)", (pid,))
    c.execute("INSERT INTO send_history(pattern_id, pattern_sha256, remote_name, target, started_at, status) "
              "VALUES(?,?,?,?,?,?)", (pid, "x", "A.EXP", "sim", "2026-01-01T00:00:00Z", "ok"))


def pid_of(db, rel):
    return q(db, "SELECT pattern_id FROM pattern_file WHERE rel_path=?", rel)[0][0]


def test_changed_content_updates_sha_in_place_and_carries_metadata(db, idx):
    root, f, ix = idx
    put(root, "a.exp", b"AAA")
    ix.scan()
    pid = pid_of(db, "a.exp")
    decorate(db, pid)
    put(root, "a.exp", b"BBB-nouveau", bump=1)
    r = ix.scan()
    assert r.errors == 0 and pid_of(db, "a.exp") == pid
    row = q(db, "SELECT * FROM pattern")[0]
    assert len(q(db, "SELECT id FROM pattern")) == 1
    import hashlib
    assert row["sha256"] == hashlib.sha256(b"BBB-nouveau").hexdigest()
    assert row["favorite"] == 1
    for col in ("stitch_count", "jump_count", "trim_count", "color_changes", "width_mm",
                "height_mm", "parse_error", "parse_warning"):
        assert row[col] is None
    assert len(q(db, "SELECT * FROM pattern_tag WHERE pattern_id=?", pid)) == 1
    man = q(db, "SELECT * FROM color_block WHERE pattern_id=? AND origin='manual'", pid)
    assert len(man) == 1 and man[0]["layout_sig"] == "SIG-ORIG" and man[0]["rgb"] == 255
    assert q(db, "SELECT * FROM color_block WHERE pattern_id=? AND origin='default'", pid) == []


def test_changed_content_merges_into_known_pattern_with_history(db, idx):
    root, f, ix = idx
    put(root, "a.exp", b"AAA")
    put(root, "b.exp", b"BBB")
    ix.scan()
    a, b = pid_of(db, "a.exp"), pid_of(db, "b.exp")
    decorate(db, a)
    put(root, "a.exp", b"BBB", bump=1)                      # a.exp devient identique à b.exp
    ix.scan()
    assert len(q(db, "SELECT id FROM pattern")) == 1
    assert pid_of(db, "a.exp") == b and pid_of(db, "b.exp") == b
    assert q(db, "SELECT favorite FROM pattern WHERE id=?", b)[0][0] == 1
    assert len(q(db, "SELECT * FROM pattern_tag WHERE pattern_id=?", b)) == 1
    man = q(db, "SELECT * FROM color_block WHERE pattern_id=? AND origin='manual'", b)
    assert len(man) == 1 and man[0]["layout_sig"] == "SIG-ORIG"
    assert q(db, "SELECT pattern_id FROM send_history")[0][0] == b       # historique conservé


def test_changed_content_copies_when_old_still_referenced_elsewhere(db, idx):
    root, f, ix = idx
    put(root, "a.exp", b"AAA")
    put(root, "copie.exp", b"AAA")
    ix.scan()
    old = pid_of(db, "a.exp")
    assert pid_of(db, "copie.exp") == old
    decorate(db, old)
    put(root, "a.exp", b"CCC-neuf", bump=1)
    ix.scan()
    new = pid_of(db, "a.exp")
    assert new != old and pid_of(db, "copie.exp") == old
    assert q(db, "SELECT favorite, stitch_count FROM pattern WHERE id=?", new)[0][:] == (1, None)
    assert len(q(db, "SELECT * FROM pattern_tag WHERE pattern_id=?", new)) == 1
    assert q(db, "SELECT layout_sig FROM color_block WHERE pattern_id=? AND origin='manual'", new)[0][0] == "SIG-ORIG"
    # l'ancien motif est intact
    assert q(db, "SELECT favorite, stitch_count FROM pattern WHERE id=?", old)[0][:] == (1, 10)
    assert len(q(db, "SELECT * FROM color_block WHERE pattern_id=?", old)) == 2
    assert q(db, "SELECT pattern_id FROM send_history")[0][0] == old


# --- 5. BEGIN IMMEDIATE, pas de hachage sous verrou --------------------------------------------
def test_indexer_uses_begin_immediate_and_hashes_outside_transaction(db, idx, monkeypatch):
    root, f, ix = idx
    for i in range(5):
        put(root, f"m{i}.exp", f"x{i}".encode())
    conn = db.connection()
    stmts = []
    conn.set_trace_callback(stmts.append)
    states = []
    real = ix_mod.sha256_file

    def spy(path, cancel=None):
        states.append(conn.in_transaction)
        return real(path, cancel)

    monkeypatch.setattr(ix_mod, "sha256_file", spy)
    r = ix.scan()
    conn.set_trace_callback(None)
    assert r.new_patterns == 5 and len(states) == 5 and not any(states)
    assert any(s.startswith("BEGIN IMMEDIATE") for s in stmts)
    assert not any(s.strip().upper() == "BEGIN" for s in stmts)


# --- 6. doublons de dossiers sources -------------------------------------------------------
def test_source_duplicates_nfc_nfd(db, tmp_path):
    nfc = unicodedata.normalize("NFC", "Écharpe")
    nfd = unicodedata.normalize("NFD", "Écharpe")
    (tmp_path / nfc).mkdir()
    repo = SourceFolderRepo(db)
    f = repo.add(tmp_path / nfc)
    for variant in (tmp_path / nfd, tmp_path / nfd / ".." / nfc):
        with pytest.raises(RepoError):
            repo.add(variant)
    assert len(repo.list()) == 1 and repo.list()[0].path == f.path     # chemin réel conservé


def test_source_duplicates_case_and_nested(db, tmp_path):
    (tmp_path / "Fleurs" / "sous").mkdir(parents=True)
    repo = SourceFolderRepo(db)
    repo.add(tmp_path / "Fleurs")
    if not (tmp_path / "fleurs").exists():
        pytest.skip("système de fichiers sensible à la casse")
    with pytest.raises(RepoError):
        repo.add(tmp_path / "fleurs")
    with pytest.raises(RepoError):
        repo.add(tmp_path / "FLEURS" / "sous")
    assert [x.path for x in repo.list()] == [os.path.realpath(tmp_path / "Fleurs")]


# --- 7. SdStore ---------------------------------------------------------------------------------
def test_sd_overwrite_is_atomic_replace_and_cleans_backup(tmp_path):
    st = SdStore(tmp_path / "sd", 10_000_000)
    st.commit(st.write_tmp("A.EXP", b"v1"), "A.EXP")
    replaced = []
    real = os.replace
    import emulation_key.sd_store as m
    monkey = pytest.MonkeyPatch()
    monkey.setattr(m.os, "replace", lambda a, b: (replaced.append((Path(a).name, Path(b).name)), real(a, b))[1])
    try:
        st.commit(st.write_tmp("A.EXP", b"v2"), "A.EXP")
    finally:
        monkey.undo()
    assert replaced == [(".tmp-a.exp", "A.EXP")]                     # un seul os.replace, sur la cible
    assert (tmp_path / "sd" / "A.EXP").read_bytes() == b"v2"
    assert not [p for p in (tmp_path / "sd").iterdir() if p.name.startswith(".")]


def test_sd_overwrite_failure_keeps_original(tmp_path, monkeypatch):
    st = SdStore(tmp_path / "sd", 10_000_000)
    st.commit(st.write_tmp("A.EXP", b"v1"), "A.EXP")
    tmp = st.write_tmp("A.EXP", b"v2")
    import emulation_key.sd_store as m
    monkeypatch.setattr(m.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        st.commit(tmp, "A.EXP")
    monkeypatch.undo()
    assert (tmp_path / "sd" / "A.EXP").read_bytes() == b"v1"
    assert not (tmp_path / "sd" / ".bak-A.EXP").exists()


def test_sd_recover_restores_orphan_backup_and_drops_obsolete(tmp_path):
    root = tmp_path / "sd"
    st = SdStore(root, 10_000_000)
    (root / ".bak-A.EXP").write_bytes(b"orphelin")                   # crash : original absent
    (root / ".tmp-b.exp").write_bytes(b"partiel")
    (root / "C.EXP").write_bytes(b"nouveau")
    (root / ".bak-C.EXP").write_bytes(b"ancien")                     # crash avant nettoyage
    st.recover()
    assert (root / "A.EXP").read_bytes() == b"orphelin"
    assert (root / "C.EXP").read_bytes() == b"nouveau"
    assert sorted(p.name for p in root.iterdir()) == ["A.EXP", "C.EXP"]


def test_sd_list_and_used_tolerate_vanishing_files(tmp_path, monkeypatch):
    st = SdStore(tmp_path / "sd", 10_000_000)
    st.commit(st.write_tmp("A.EXP", b"aa"), "A.EXP")
    st.commit(st.write_tmp("B.EXP", b"bbb"), "B.EXP")
    real_read, real_stat = Path.read_bytes, Path.stat

    def read(self):
        if self.name == "A.EXP":
            raise FileNotFoundError(self)
        return real_read(self)

    def stat(self, *a, **k):
        if self.name == "A.EXP":
            raise FileNotFoundError(self)
        return real_stat(self, *a, **k)

    monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.setattr(Path, "stat", stat)
    assert [e["name"] for e in st.list()] == ["B.EXP"]
    assert st.used() == 3


# --- 8. Host h / h.local, hostname mémorisé -----------------------------------------------------
def test_host_header_short_and_local_names_accepted(key):
    r = sess().post(f"{key.url}/wifi", json={"ssid": "Maison", "password": "", "hostname": "maclef"})
    assert r.status_code == 202
    for host in ("maclef", "maclef.local", "MACLEF.local:80", "bernina.local"):
        assert sess().get(f"{key.url}/status", headers={"Host": host}).status_code == 200, host
    assert sess().get(f"{key.url}/status", headers={"Host": "autre"}).status_code == 403
    r = sess().post(f"{key.url}/wifi", json={"ssid": "Maison", "password": "", "hostname": "autre.local"},
                    headers={"Host": "maclef"})
    assert r.status_code == 202
    for host in ("autre", "autre.local"):
        assert sess().get(f"{key.url}/status", headers={"Host": host}).status_code == 200, host


def test_host_header_ipv6_brackets():
    from emulation_key.handlers import host_from_header
    assert host_from_header("[::1]:8080") == "::1" and host_from_header("[::1]") == "::1"
    assert host_from_header("Bernina.local:80") == "bernina.local"


def test_discovery_receives_configured_hostname(qtbot, ctx):
    from ui.context import KEY_HOSTNAME
    from ui.widgets.key_widget import KeyConnectionWidget
    seen = {}
    ctx.discover = lambda **kw: seen.update(kw)
    w = KeyConnectionWidget(ctx)
    qtbot.addWidget(w)
    w.start_discovery()
    qtbot.waitUntil(ok(lambda: seen), timeout=3000)
    assert seen["hostname"] == "bernina.local"
    seen.clear()
    ctx.settings.set(KEY_HOSTNAME, "atelier.local")
    w.start_discovery()
    qtbot.waitUntil(ok(lambda: seen), timeout=3000)
    assert seen["hostname"] == "atelier.local"


def test_wifi_send_remembers_hostname(qtbot, ctx):
    from ui.context import KEY_HOSTNAME
    from ui.widgets.wifi_widget import WifiWidget
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: ctx.dongle.state.kind == "online"), timeout=5000)
    w = WifiWidget(ctx)
    qtbot.addWidget(w)
    w.ssid.setText("Maison")
    w.hostname.setText("atelier.local")
    w.send_btn.click()
    qtbot.waitUntil(ok(lambda: w.sent), timeout=8000)
    assert ctx.settings.get(KEY_HOSTNAME) == "atelier.local"
    assert WifiWidget(ctx).hostname.text() == "atelier.local"      # prérempli ensuite


# --- 9. RedactFilter ------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Authorization: Bearer S3CRET-tok.en ok",
    "requête avec Bearer S3CRET-tok.en",
    "{'password': 'S3CRET w/ space', 'ssid': 'x'}",
    '{"password" : "S3CRET w/ space", "ssid": "x"}',
    "token=S3CRET, suite",
    'payload={"wifi_password":   "S3CRET"}',
])
def test_redact_patterns(text):
    out = redact(text)
    assert "S3CRET" not in out and "***" in out


def test_redact_filter_masks_message_args_and_exception_traces():
    records = []

    class H(logging.Handler):
        def emit(self, record):
            records.append(self.format(record))

    lg = logging.getLogger("broderie.test_redact")
    lg.propagate = False
    h = H()
    h.addFilter(RedactFilter())
    lg.addHandler(h)
    try:
        try:
            raise RuntimeError("échec Authorization: Bearer S3CRET-TRACE et {'password': 'S3CRET-TRACE'}")
        except RuntimeError:
            lg.error("Envoi de %s", {"password": "S3CRET-ARG"}, exc_info=True)
    finally:
        lg.removeHandler(h)
    assert len(records) == 1 and "S3CRET" not in records[0]
    assert "Traceback" in records[0] and "RuntimeError" in records[0]


# --- 10. bootstrap.py -----------------------------------------------------------------------------
@pytest.fixture
def boot(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("bootstrap_mod", ROOT / "scripts" / "bootstrap.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "VENV", tmp_path / "venv")
    (tmp_path / "venv").mkdir()
    req = tmp_path / "requirements.txt"
    req.write_text("pkg==1\n")
    return m, req


def test_bootstrap_skips_pip_when_imports_ok_and_requirements_unchanged(boot, monkeypatch):
    m, req = boot
    calls = []
    monkeypatch.setattr(m, "bad_imports", lambda py: [])
    monkeypatch.setattr(m, "pip_install", lambda py, r: calls.append(1) or True)
    assert m.ensure_deps(Path("py"), req) == 0 and calls == [1]       # empreinte absente : 1re fois
    assert m.read_fingerprint() == m.fingerprint(req)
    assert m.ensure_deps(Path("py"), req) == 0 and calls == [1]       # plus de pip
    req.write_text("pkg==2\n")
    assert m.ensure_deps(Path("py"), req) == 0 and calls == [1, 1]    # requirements changé


def test_bootstrap_runs_pip_when_import_missing(boot, monkeypatch):
    m, req = boot
    m.write_fingerprint(m.fingerprint(req))
    state = {"bad": ["numpy (absent)"], "pip": 0}

    def pip(py, r):
        state["pip"] += 1
        state["bad"] = []
        return True

    monkeypatch.setattr(m, "bad_imports", lambda py: list(state["bad"]))
    monkeypatch.setattr(m, "pip_install", pip)
    assert m.ensure_deps(Path("py"), req) == 0 and state["pip"] == 1


def test_bootstrap_pip_failure_with_working_imports_is_only_a_warning(boot, monkeypatch, capsys):
    m, req = boot
    monkeypatch.setattr(m, "bad_imports", lambda py: [])
    monkeypatch.setattr(m, "pip_install", lambda py, r: False)
    assert m.ensure_deps(Path("py"), req) == 0
    assert "Avertissement" in capsys.readouterr().err
    assert m.read_fingerprint() is None                               # on réessaiera au prochain lancement


def test_bootstrap_pip_failure_with_missing_imports_fails(boot, monkeypatch, capsys):
    m, req = boot
    monkeypatch.setattr(m, "bad_imports", lambda py: ["numpy (absent)"])
    monkeypatch.setattr(m, "pip_install", lambda py, r: False)
    assert m.ensure_deps(Path("py"), req) == 2
    assert "numpy" in capsys.readouterr().err


# --- 11. compare_digest sur bytes --------------------------------------------------------------------
def test_non_ascii_authorization_is_401_not_500(key):
    key.reconfigure(token="secret")
    r = sess().get(f"{key.url}/files", headers={"Authorization": "Bearer é€".encode("latin-1", "replace")})
    assert r.status_code == 401
    r = sess().get(f"{key.url}/files", headers={"Authorization": "Bearer secret"})
    assert r.status_code == 200
    assert sess().get(f"{key.url}/files", headers={"Authorization": "Bearer secreT"}).status_code == 401


# --- 12. Wi-Fi dans les réglages, IPv6 ------------------------------------------------------------
def test_settings_has_wifi_tab_sharing_widget_with_wizard(qtbot, ctx):
    from ui.onboarding.page_wifi import WifiPage
    from ui.settings import SettingsDialog
    from ui.widgets.wifi_widget import WifiWidget
    dlg = SettingsDialog(ctx)
    qtbot.addWidget(dlg)
    assert isinstance(dlg.wifi, WifiWidget) and dlg.pages["key"].isAncestorOf(dlg.wifi)    # section « Clé »
    dlg.show_tab("wifi")                                                 # ancien nom d'onglet
    assert dlg.current == "key"
    page = WifiPage(ctx)
    qtbot.addWidget(page)
    assert isinstance(page.widget, WifiWidget) and page.ssid is page.widget.ssid


def test_ipv6_brackets():
    from ui.widgets.key_widget import parse_key_address
    assert parse_key_address("[::1]:8080") == ("http://[::1]:8080", None)
    assert parse_key_address("::1") == ("http://[::1]", None)
    assert parse_key_address("192.168.1.20") == ("http://192.168.1.20", None)
    assert discovery.url_host("fe80::1") == "[fe80::1]" and discovery.url_host("[::1]") == "[::1]"
    assert discovery.url_host("bernina.local") == "bernina.local"


def test_discover_builds_bracketed_ipv6_urls(monkeypatch):
    seen = []
    monkeypatch.setattr(discovery, "probe", lambda host, port=80, timeout=1.0: seen.append(host) or host == "::1")
    assert discovery.discover(known_ip="::1", hostname="x.local", scan_subnet=False) == "http://[::1]"
    assert discovery.discover(known_ip="::1", hostname="x.local", scan_subnet=False, port=8080) == "http://[::1]:8080"
    assert "x.local" in seen


# --- 13. espace libre -------------------------------------------------------------------------------------
def test_free_space_shown_as_soon_as_status_received_including_simulation(qtbot, ctx):
    from ui import link as lk
    from ui.main_window import MainWindow
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    win.show()
    card = win.machine_card
    assert card.state_label.text() == "Non reliée" and ctx.link.state.free is None
    ctx.use_simulation()
    qtbot.waitUntil(ok(lambda: "64 Mo" in card.state_label.text()), timeout=5000)
    assert card.state_label.text() == "Connectée · 64 Mo"            # espace libre dès le premier statut
    assert ctx.link.state.free == ctx.link.state.total == 64 * 1024 * 1024
    assert "64 Mo libres" in ctx.link.state.summary and "(simulation)" in win.key_status.text()
    assert lk.space_text(3 * 1024 * 1024) == "3 Mo libres"
    assert lk.space_text(2 * 1024 ** 3) == "2,0 Go libres"
    ctx.use_later()
    qtbot.waitUntil(ok(lambda: card.state_label.text() == "Non reliée"), timeout=5000)


# --- 5. version, mises à jour (GitHub Releases), publication -----------------------------------
import hashlib  # noqa: E402
import json  # noqa: E402
import plistlib  # noqa: E402
import re  # noqa: E402
import stat  # noqa: E402

from core import updater, version as appver  # noqa: E402


def test_version_single_source_and_semver_comparison(tmp_path, monkeypatch):
    conf = (ROOT / "packaging" / "app.conf").read_text(encoding="utf-8")
    declared = re.search(r'^VERSION="([^"]+)"', conf, re.M).group(1)
    assert re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", declared) and appver.current_version() == declared
    cmp = appver.compare
    assert cmp("1.0", "1.0.0") == 0 and cmp("v1.10.0", "1.9.9") == 1 and cmp("1.2.0-beta.2", "1.2.0") == -1
    assert cmp("1.2.0-beta.10", "1.2.0-beta.2") == 1 and cmp("1.2.0-rc.1", "1.2.0-beta.9") == 1
    assert cmp("1.0.0-alpha", "1.0.0-alpha.1") == -1 and cmp("1.0.0-1", "1.0.0-alpha") == -1
    assert appver.parse("n'importe quoi") is None and appver.is_newer("2.0.0", "1.9.9")
    assert cmp("???", "0.0.1") == -1 and cmp("???", "!!!") == 0
    # application figée : Info.plist du bundle
    app = tmp_path / "X.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": "3.4.5-beta.1"}))
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(app / "Contents" / "MacOS" / "X"))
    assert appver.current_version() == "3.4.5-beta.1" and appver.app_bundle_path() == app.resolve()


def test_build_script_validates_semver_version():
    build = (ROOT / "packaging" / "build_app.sh").read_text(encoding="utf-8")
    assert "X.Y.Z" in build and "CFBundleShortVersionString $VERSION" in build


class FakeResp:
    def __init__(self, status=200, json_data=None, body=b"", headers=None, url="https://github.com/x"):
        self.status_code, self._json, self._body, self.headers, self.url = status, json_data, body, headers or {}, url

    def json(self):
        return self._json

    def close(self):
        pass

    def iter_content(self, n):
        for i in range(0, len(self._body), n):
            yield self._body[i:i + n]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeSession:
    """Session réseau factice : `routes` url -> FakeResp (ou callable(headers) -> FakeResp)."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, headers=None, **kw):
        self.calls.append((url, dict(headers or {})))
        r = self.routes[url]
        return r(headers or {}) if callable(r) else r


DMG_ARM, DMG_INTEL = "Broderie Catalogue (Apple Silicon).dmg", "Broderie Catalogue (Intel).dmg"


def _release(tag, pre=False, draft=False, body="", sums=True):
    base = f"https://github.com/o/r/releases/download/{tag}/"
    assets = [{"name": n, "browser_download_url": base + n.replace(" ", "."), "size": 10} for n in (DMG_ARM, DMG_INTEL)]
    if sums:
        assets.append({"name": "SHA256SUMS.txt", "browser_download_url": base + "SHA256SUMS.txt"})
    return {"tag_name": tag, "prerelease": pre, "draft": draft, "body": body, "html_url": "https://github.com/o/r/x",
            "assets": assets}


def test_updater_check_selects_release_arch_and_hash(tmp_path):
    notes = "## Nouveautés\n- **Gras** et [lien](https://x.y)\n```\ncode\n```\n"
    rels = [_release("v1.3.0", draft=True), _release("v1.2.0-beta.1", pre=True), _release("v1.1.0", body=notes),
            _release("nightly"), _release("v1.0.0")]
    h_arm, h_int = "a" * 64, "b" * 64
    sums = f"{h_arm}  {DMG_ARM}\n{h_int}  {DMG_INTEL}\n".encode()
    routes = {updater.API_URL: FakeResp(json_data=rels, headers={"ETag": '"e1"'}),
              "https://github.com/o/r/releases/download/v1.1.0/SHA256SUMS.txt": FakeResp(body=sums),
              "https://github.com/o/r/releases/download/v1.2.0-beta.1/SHA256SUMS.txt": FakeResp(body=sums)}
    cf = tmp_path / "c.json"
    s = FakeSession(routes)
    info = updater.check("1.0.0", "stable", session=s, cache_file=cf, machine="arm64")
    assert info.version == "1.1.0" and info.tag == "v1.1.0" and not info.prerelease     # ni brouillon ni bêta
    assert info.asset_name == DMG_ARM and info.sha256 == h_arm and info.downloadable
    assert "Gras et lien (https://x.y)" in info.notes and "```" not in info.notes and "code" in info.notes
    assert s.calls[0][1]["User-Agent"] == "BroderieCatalogue-Updater" and "If-None-Match" not in s.calls[0][1]
    # Rosetta / Intel : le processus x86_64 prend l'image Intel
    assert updater.check("1.0.0", session=s, cache_file=cf, machine="x86_64").sha256 == h_int
    assert updater.arch_label("arm64") == "Apple Silicon" and updater.arch_label("x86_64") == "Intel"
    # canal bêta : la pré-version la plus récente ; à jour : None
    assert updater.check("1.0.0", "beta", session=s, cache_file=cf).version == "1.2.0-beta.1"
    assert updater.check("1.1.0", "stable", session=s, cache_file=cf) is None
    assert updater.check("1.2.0-beta.1", "beta", session=s, cache_file=cf) is None
    # ETag : If-None-Match envoyé, 304 -> cache
    routes[updater.API_URL] = lambda h: FakeResp(304) if h.get("If-None-Match") == '"e1"' else FakeResp(500)
    assert updater.check("1.0.0", session=s, cache_file=cf).version == "1.1.0"
    # erreurs réseau/HTTP -> UpdateError
    routes[updater.API_URL] = FakeResp(403)
    with pytest.raises(updater.UpdateError):
        updater.check("1.0.0", session=s, cache_file=tmp_path / "none.json")

    class Boom(FakeSession):
        def get(self, *a, **k):
            raise requests.ConnectionError("hors ligne")
    with pytest.raises(updater.UpdateError):
        updater.check("1.0.0", session=Boom({}), cache_file=tmp_path / "none.json")


def test_updater_accepts_versioned_dmg_name(tmp_path):
    rel = _release("v0.7.0", sums=False)
    rel["assets"][1]["name"] = "Broderie Catalogue v0.7.0 (Intel).dmg"          # nom produit par build_app.sh
    s = FakeSession({updater.API_URL: FakeResp(json_data=[rel])})
    info = updater.check("0.6.0", session=s, cache_file=tmp_path / "c.json", machine="x86_64")
    assert info.asset_name == "Broderie Catalogue v0.7.0 (Intel).dmg"
    assert updater.dmg_name("Broderie Catalogue", "Intel", "0.7.0") == info.asset_name


def test_updater_accepts_release_asset_names(tmp_path):
    assert updater.release_asset_name("Apple Silicon", "0.7.0") == "BroderieCatalogue-v0.7.0-arm64.dmg"
    assert updater.release_asset_name("Intel", "0.7.0") == "BroderieCatalogue-v0.7.0-x86_64.dmg"
    cases = [("BroderieCatalogue-v0.7.0-arm64.dmg", "arm64"), ("broderiecatalogue-V0.7.0-ARM64.dmg", "arm64"),
             ("Broderie.Catalogue.v0.7.0.Apple.Silicon.dmg", "arm64"), ("Broderie.Catalogue.Intel.dmg", "x86_64"),
             ("Broderie Catalogue v0.7.0 (Intel).dmg", "x86_64"), ("BroderieCatalogue-v0.7.0-x86_64.dmg", "x86_64")]
    for name, machine in cases:
        rel = _release("v0.7.0", sums=False)
        rel["assets"] = [{"name": name, "browser_download_url": "https://github.com/o/r/releases/download/v0.7.0/x.dmg",
                          "size": 1}]
        s = FakeSession({updater.API_URL: FakeResp(json_data=[rel])})
        info = updater.check("0.6.0", session=s, cache_file=tmp_path / "c.json", machine=machine)
        assert info.asset_name == name, name
        (tmp_path / "c.json").unlink(missing_ok=True)
    h = "d" * 64
    assert updater.parse_sums(f"{h}  BroderieCatalogue-v0.7.0-arm64.dmg\n", "BroderieCatalogue-v0.7.0-arm64.dmg") == h


def test_updater_hash_from_notes_and_untrusted_url(tmp_path):
    h = "c" * 64
    rel = _release("v2.0.0", body=f"Notes\n\nSHA-256 {DMG_INTEL} : {h}\n", sums=False)
    s = FakeSession({updater.API_URL: FakeResp(json_data=[rel])})
    info = updater.check("1.0.0", session=s, cache_file=tmp_path / "c.json", machine="x86_64")
    assert info.sha256 == h
    assert updater.check("1.0.0", session=s, cache_file=tmp_path / "c.json", machine="arm64").sha256 is None
    rel["assets"][0]["browser_download_url"] = "http://evil.example/x.dmg"
    rel["assets"][1]["browser_download_url"] = "https://evil.example/x.dmg"
    info = updater.check("1.0.0", session=s, cache_file=tmp_path / "c2.json", machine="x86_64")
    assert not info.downloadable                                    # hôte non reconnu : jamais téléchargé
    assert updater.is_due(None, 1e9) and not updater.is_due(1e9 - 3600, 1e9) and updater.is_due(1e9 - 90000, 1e9)


def _info(body, **kw):
    d = dict(version="1.1.0", tag="v1.1.0", prerelease=False, notes="", html_url="", asset_name=DMG_ARM,
             asset_url="https://github.com/o/r/releases/download/v1.1.0/a.dmg", asset_size=len(body),
             sha256=hashlib.sha256(body).hexdigest())
    d.update(kw)
    return updater.UpdateInfo(**d)


def test_updater_download_verifies_hash_resumes_and_limits(tmp_path):
    import threading
    body = bytes(range(256)) * 2000
    info = _info(body)
    seen = []
    s = FakeSession({info.asset_url: FakeResp(body=body, headers={"Content-Length": str(len(body))})})
    out = updater.download(info, tmp_path / "d", lambda d, t: seen.append((d, t)), session=s)
    assert out.read_bytes() == body and seen[-1] == (len(body), len(body)) and not list((tmp_path / "d").glob("*.part"))
    assert updater.download(info, tmp_path / "d", session=FakeSession({})) == out           # déjà vérifié : pas de réseau
    # empreinte fausse : refus + suppression ; empreinte absente : refus sans réseau
    d2 = tmp_path / "d2"
    with pytest.raises(updater.UpdateError, match="SHA-256 incorrecte"):
        updater.download(_info(body, sha256="0" * 64), d2, session=s)
    assert not list(d2.iterdir())
    with pytest.raises(updater.UpdateError, match="absente"):
        updater.download(_info(body, sha256=None), d2, session=FakeSession({}))
    # taille maximale
    with pytest.raises(updater.UpdateError, match="volumineux"):
        updater.download(info, d2, session=s, max_bytes=100)
    # annulation puis reprise (Range) à partir du .part
    d3 = tmp_path / "d3"
    cancel = threading.Event()

    def stop_after_first(done, total):
        cancel.set()
    with pytest.raises(updater.UpdateCancelled):
        updater.download(info, d3, stop_after_first, cancel, session=s)
    part = d3 / (DMG_ARM + ".part")
    have = part.stat().st_size
    assert 0 < have < len(body)

    def ranged(h):
        assert h["Range"] == f"bytes={have}-"
        return FakeResp(206, body=body[have:], headers={"Content-Length": str(len(body) - have)})
    out3 = updater.download(info, d3, session=FakeSession({info.asset_url: ranged}))
    assert out3.read_bytes() == body
    # hôte de redirection non reconnu
    bad = FakeSession({info.asset_url: FakeResp(body=body, url="http://evil.example/x")})
    with pytest.raises(updater.UpdateError, match="non reconnu"):
        updater.download(info, tmp_path / "d4", session=bad)


def test_updater_redirection_verifiee_avant_contact(tmp_path):
    body = b"x" * 10
    info = _info(body)
    evil = "https://evil.example/a.dmg"
    hits = []

    class S(FakeSession):
        def get(self, url, headers=None, **kw):
            hits.append((url, kw.get("allow_redirects")))
            return FakeResp(302, headers={"Location": evil}, url=url) if url == info.asset_url else FakeResp(body=body, url=url)
    with pytest.raises(updater.UpdateError, match="non reconnu"):
        updater.download(info, tmp_path / "d", session=S({}))
    assert hits == [(info.asset_url, False)]          # l'hôte douteux n'est jamais contacté



def test_updater_empreintes_redirection_verifiee_avant_contact():
    sums = "https://github.com/o/r/releases/download/v1/SHA256SUMS"
    hits = []

    class S(FakeSession):
        def get(self, url, headers=None, **kw):
            hits.append(url)
            return FakeResp(302, headers={"Location": "https://evil.example/s"}, url=url)
    assert updater._fetch_sums(S({}), sums, 5) is None
    assert hits == [sums]                               # l'hôte douteux n'est jamais contacté

def _fake_run_factory(version_plist, calls, codesign_ok=True):
    """Remplace `updater._run` : hdiutil attach crée une app factice dans le point de montage."""
    def fake(cmd, timeout=300):
        calls.append(cmd[0])
        if cmd[0] == "hdiutil" and cmd[1] == "attach":
            mnt = Path(cmd[cmd.index("-mountpoint") + 1])
            app = mnt / "Broderie Catalogue.app" / "Contents"
            app.mkdir(parents=True)
            (app / "Info.plist").write_bytes(plistlib.dumps(version_plist))
            (app / "marqueur").write_text("nouvelle")
        if cmd[0] == "codesign":
            return subprocess.CompletedProcess(cmd, 0 if codesign_ok else 1, "", "")
        if cmd[0] in ("hdiutil", "xattr"):
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return subprocess.run(cmd, capture_output=True, text=True)
    return fake


def _installed_app(tmp_path):
    app = tmp_path / "Applications" / "Broderie Catalogue.app"
    (app / "Contents").mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "local.test"}))
    (app / "Contents" / "marqueur").write_text("ancienne")
    dmg = tmp_path / "u.dmg"
    dmg.write_bytes(b"dmg")
    return app, dmg


def test_updater_install_refusals_and_detached_script(tmp_path, monkeypatch):
    app, dmg = _installed_app(tmp_path)
    # développement : refus propre
    monkeypatch.setattr(updater, "_is_frozen", lambda: False)
    with pytest.raises(updater.UpdateError, match="git pull"):
        updater.install(dmg, app)
    monkeypatch.setattr(updater, "_is_frozen", lambda: True)
    # dossier non inscriptible : message clair + dmg à ouvrir
    real_access = os.access
    monkeypatch.setattr(os, "access", lambda p, m, *a, **k: False if Path(p) == app.parent else real_access(p, m, *a, **k))
    with pytest.raises(updater.UpdateNotWritable) as ei:
        updater.install(dmg, app)
    assert ei.value.dmg_path == dmg and "droits" in str(ei.value)
    monkeypatch.setattr(os, "access", real_access)
    # signature invalide ou mauvais bundle : refus, rien de laissé à côté de l'app
    calls = []
    monkeypatch.setattr(updater, "_run", _fake_run_factory({"CFBundleIdentifier": "local.test"}, calls, codesign_ok=False))
    with pytest.raises(updater.UpdateError, match="Signature"):
        updater.install(dmg, app, spawn=False)
    monkeypatch.setattr(updater, "_run", _fake_run_factory({"CFBundleIdentifier": "autre"}, calls))
    with pytest.raises(updater.UpdateError, match="pas la bonne"):
        updater.install(dmg, app, spawn=False)
    assert [p.name for p in app.parent.iterdir()] == [app.name]
    # succès : copie à côté, dmg démonté, script détaché (non lancé ici)
    calls.clear()
    monkeypatch.setattr(updater, "_run", _fake_run_factory({"CFBundleIdentifier": "local.test"}, calls))
    plan = updater.install(dmg, app, pid=999999, spawn=False)
    assert (plan.staged / "Contents" / "marqueur").read_text() == "nouvelle" and plan.staged.parent == app.parent
    assert (app / "Contents" / "marqueur").read_text() == "ancienne"          # l'ancienne reste intacte jusque-là
    assert stat.S_IMODE(plan.script.stat().st_mode) == 0o700 and calls.count("hdiutil") == 2    # attach + detach
    # le script : attend un PID (ici déjà terminé), échange, garde .old jusqu'au succès, relance, nettoie
    fake_open = tmp_path / "fake_open"
    fake_open.write_text('#!/bin/bash\necho "$@" >> "$OPEN_LOG"\n')
    fake_open.chmod(0o755)
    env = dict(os.environ, BC_OPEN=str(fake_open), BC_CODESIGN="/usr/bin/true", OPEN_LOG=str(tmp_path / "open.log"))
    sdir = plan.script.parent
    args = ["/bin/bash", str(plan.script), "999999", str(app), str(plan.staged), str(plan.old), str(dmg), "1",
            str(sdir), str(tmp_path / "inst.log")]
    subprocess.run(args, env=env, check=True, timeout=60)
    assert (app / "Contents" / "marqueur").read_text() == "nouvelle"
    assert not plan.old.exists() and not plan.staged.exists() and not dmg.exists() and not sdir.exists()
    assert (tmp_path / "open.log").read_text().strip() == str(app)


def test_install_script_rolls_back_when_signature_fails(tmp_path):
    app, dmg = _installed_app(tmp_path)
    staged = app.parent / ".new.app"
    (staged / "Contents").mkdir(parents=True)
    (staged / "Contents" / "marqueur").write_text("nouvelle")
    sdir = tmp_path / "sd"
    sdir.mkdir()
    script = sdir / "i.sh"
    script.write_text(updater.INSTALL_SCRIPT)
    fake_open = tmp_path / "o"
    fake_open.write_text("#!/bin/bash\n")
    fake_open.chmod(0o755)
    env = dict(os.environ, BC_OPEN=str(fake_open), BC_CODESIGN="/usr/bin/false")
    r = subprocess.run(["/bin/bash", str(script), "999999", str(app), str(staged), str(app) + ".old", str(dmg), "0",
                        str(sdir), str(tmp_path / "l.log")], env=env, timeout=60)
    assert r.returncode == 1 and (app / "Contents" / "marqueur").read_text() == "ancienne"
    assert not staged.exists() and not Path(str(app) + ".old").exists()


CONF_VERSION = appver._from_conf()
PUB_ARM, PUB_INTEL = (f"Broderie Catalogue v{CONF_VERSION} ({l}).dmg" for l in ("Apple Silicon", "Intel"))
ASSET_ARM, ASSET_INTEL = (updater.release_asset_name(l, CONF_VERSION) for l in (updater.LABEL_ARM, updater.LABEL_INTEL))


def _fake_toolchain(tmp_path, dmg_version=CONF_VERSION, gh_auth=True, visibility="PUBLIC", release="absent", archs="arm64 x86_64"):
    """PATH factice : `gh` (journalise ; visibilité et état de la release paramétrables) et `hdiutil`."""
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True)
    gh = bindir / "gh"
    gh.write_text(f'''#!/bin/bash
echo "gh $*" >> "{tmp_path}/gh.log"
case "$1 $2" in
  "auth status") exit {0 if gh_auth else 1};;
  "repo view") echo {visibility}; exit 0;;
  "release view")
    case "{release}" in absent) exit 1;; draft) echo true;; *) echo false;; esac
    exit 0;;
esac
exit 0
''')
    hd = bindir / "hdiutil"
    hd.write_text(f'''#!/bin/bash
if [ "$1" = attach ]; then
  while [ $# -gt 0 ]; do [ "$1" = -mountpoint ] && mp="$2"; shift; done
  mkdir -p "$mp/Broderie Catalogue.app/Contents"
  cat > "$mp/Broderie Catalogue.app/Contents/Info.plist" <<PLIST
<?xml version="1.0"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd"><plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>{dmg_version}</string><key>CFBundleExecutable</key><string>bc</string></dict></plist>
PLIST
  mkdir -p "$mp/Broderie Catalogue.app/Contents/MacOS"; : > "$mp/Broderie Catalogue.app/Contents/MacOS/bc"
fi
exit 0
''')
    lipo = bindir / "lipo"
    lipo.write_text(f"#!/bin/bash\necho {archs}\n")
    lipo.chmod(0o755)
    for f in (gh, hd):
        f.chmod(0o755)
    dist = tmp_path / "dist"
    dist.mkdir()
    for n in (PUB_ARM, PUB_INTEL):
        (dist / n).write_bytes(n.encode())
    return bindir, dist


def _publish(bindir, dist, *args, stdin="", root=None):
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", PUBLISH_DIST=str(dist))
    if root:
        env["PUBLISH_ROOT"] = str(root)
    return subprocess.run(["bash", str(ROOT / "packaging" / "publish_release.sh"), *args], env=env, input=stdin,
                          capture_output=True, text=True, timeout=120)


_FAST = ("--skip-tests", "--skip-build", "--no-git")


def _gh_log(tmp_path):
    return (tmp_path / "gh.log").read_text().splitlines()


def test_publish_release_with_fake_gh(tmp_path):
    bindir, dist = _fake_toolchain(tmp_path)
    notes = tmp_path / "notes.md"
    notes.write_text("## Quoi de neuf\n- une chose\n")
    # refus de la confirmation : rien n'est créé
    r = _publish(bindir, dist, *_FAST, "--notes-file", str(notes), stdin="n\n")
    assert r.returncode == 1 and "Annulé" in r.stdout and f"v{CONF_VERSION}" in r.stdout and ASSET_ARM in r.stdout
    assert "release create" not in "\n".join(_gh_log(tmp_path))
    assert not list(dist.glob(".publish.*")) and len(list(dist.iterdir())) == 2        # staging nettoyé, dmg intacts
    # confirmation : brouillon -> upload --clobber -> publication
    r = _publish(bindir, dist, *_FAST, "--notes-file", str(notes), stdin="o\n")
    assert r.returncode == 0, r.stderr
    log = [l for l in _gh_log(tmp_path) if l.startswith(("gh release create", "gh release upload", "gh release edit"))]
    assert [l.split()[2] for l in log] == ["create", "upload", "edit"][: len(log)] and len(log) == 3
    assert f"release create v{CONF_VERSION}" in log[0] and "--draft" in log[0] and "--verify-tag" not in log[0]
    assert "--prerelease" not in log[0] and "--notes-file" in log[0]
    assert ASSET_ARM in log[1] and ASSET_INTEL in log[1] and "SHA256SUMS.txt" in log[1] and "--clobber" in log[1]
    assert "--draft=false" in log[2] and "--latest" in log[2]
    assert not list(dist.glob(".publish.*")) and (dist / PUB_ARM).exists()
    # empreintes (noms d'assets) : visibles dans les notes du récapitulatif
    h = hashlib.sha256(PUB_ARM.encode()).hexdigest()
    assert f"{h}  {ASSET_ARM}" in _publish(bindir, dist, *_FAST, "--dry-run", "--notes-file", str(notes)).stdout


def test_publish_release_resume_published_private_dry_run(tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("notes\n")
    # brouillon existant : reprise sans create
    bindir, dist = _fake_toolchain(tmp_path / "a", release="draft")
    r = _publish(bindir, dist, *_FAST, "--yes", "--notes-file", str(notes))
    log = "\n".join(_gh_log(tmp_path / "a"))
    assert r.returncode == 0 and "reprise" in r.stdout and "release create" not in log
    assert "release upload" in log and "--clobber" in log and "--draft=false" in log
    # release publiée : refus
    bindir, dist = _fake_toolchain(tmp_path / "b", release="published")
    r = _publish(bindir, dist, *_FAST, "--yes", "--notes-file", str(notes))
    assert r.returncode == 1 and "publiée" in r.stderr and "release create" not in "\n".join(_gh_log(tmp_path / "b"))
    # dépôt privé : avertissement ; refus à la confirmation, simple avertissement avec --yes
    bindir, dist = _fake_toolchain(tmp_path / "c", visibility="PRIVATE")
    r = _publish(bindir, dist, *_FAST, "--notes-file", str(notes), stdin="n\n")
    assert r.returncode == 1 and "PRIVÉ" in r.stderr and "mise à jour intégrée" in r.stderr
    assert "release create" not in "\n".join(_gh_log(tmp_path / "c"))
    r = _publish(bindir, dist, *_FAST, "--yes", "--notes-file", str(notes))
    assert r.returncode == 0 and "PRIVÉ" in r.stderr and "release create" in "\n".join(_gh_log(tmp_path / "c"))
    # --dry-run : affiche les commandes, n'exécute rien
    bindir, dist = _fake_toolchain(tmp_path / "d")
    r = _publish(bindir, dist, "--dry-run", "--skip-tests", "--no-git", "--notes-file", str(notes))
    log = "\n".join(_gh_log(tmp_path / "d"))
    assert r.returncode == 0 and "(--dry-run) gh release create" in r.stdout and "(--dry-run) bash packaging/build_app.sh --intel" in r.stdout
    assert "release create" not in log and "release upload" not in log and "release edit" not in log


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


def test_publish_release_git_flow_in_temp_repo(tmp_path):
    """Partie git : dépôt temporaire + remote local nu (jamais le vrai dépôt)."""
    bindir, dist = _fake_toolchain(tmp_path)
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "CHANGELOG.md").write_text(f"## [Non publié]\n\n## {CONF_VERSION} — 2030-01-01\n- x\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "init")
    _git(work, "remote", "add", "origin", str(remote))
    args = ("--skip-tests", "--skip-build")
    (work / "a.txt").write_text("modif")                                   # non commité
    r = _publish(bindir, dist, *args, "--yes", root=work)
    assert r.returncode == 1 and "a.txt" in r.stdout and "commitées" in r.stderr
    r = _publish(bindir, dist, *args, root=work, stdin="o\no\n")             # commit « Version X » puis publication
    assert r.returncode == 0, r.stderr
    assert _git(work, "log", "-1", "--format=%s").strip() == f"Version {CONF_VERSION}"
    assert f"refs/tags/v{CONF_VERSION}" in _git(remote, "for-each-ref")
    assert "--verify-tag" in "\n".join(l for l in _gh_log(tmp_path) if "release create" in l)
    # tag existant ne pointant pas sur HEAD : refus
    (work / "b.txt").write_text("autre")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "après")
    r = _publish(bindir, dist, *args, "--yes", root=work)
    assert r.returncode == 1 and "ne pointe pas sur HEAD" in r.stderr


def test_publish_release_guards(tmp_path):
    ok = tmp_path / "ok"
    ok.mkdir()
    (ok / "CHANGELOG.md").write_text(f"## [Non publié]\n\n## {CONF_VERSION} — 2030-01-01\n- x\n")
    bindir, dist = _fake_toolchain(tmp_path / "a", dmg_version="0.0.1")
    r = _publish(bindir, dist, *_FAST, "--yes", root=ok)
    assert r.returncode == 1 and "0.0.1" in r.stderr and "app.conf" in r.stderr           # image à une autre version
    bindir, dist = _fake_toolchain(tmp_path / "b")
    (dist / PUB_INTEL).unlink()
    assert "manquante" in _publish(bindir, dist, *_FAST, "--yes", root=ok).stderr
    bindir, dist = _fake_toolchain(tmp_path / "c", gh_auth=False)
    r = _publish(bindir, dist, *_FAST, "--yes", root=ok)
    assert r.returncode == 1 and "authentifi" in r.stderr
    assert not (tmp_path / "c" / "gh.log").read_text().count("release create")
    assert _publish(bindir, dist, "--bogus").returncode == 2
    r = _publish(bindir, dist, *_FAST, "--yes", "--beta", root=ok)                                   # --beta sur une version stable
    assert r.returncode == 1 and "pré-version" in r.stderr
    with_empty = tmp_path / "root"                                                          # CHANGELOG sans section X.Y.Z
    with_empty.mkdir()
    (with_empty / "CHANGELOG.md").write_text("## [Non publié]\n- x\n")
    bindir, dist = _fake_toolchain(tmp_path / "d")
    r = _publish(bindir, dist, *_FAST, "--yes", root=with_empty)
    assert r.returncode == 1 and "Non publié" in r.stderr and "release create" not in "\n".join(_gh_log(tmp_path / "d"))
    cmd = ROOT / "_PushGit_BroderieCatalogue.command"
    assert os.access(cmd, os.X_OK) and "Appuyez sur Entrée pour fermer" in cmd.read_text(encoding="utf-8")


BUMP = ROOT / "packaging" / "bump_version.sh"
_ENTRY = "### 2030-01-01 · Ajout · x\n- y\n"


def _bump_repo(tmp_path, changelog=None):
    work = tmp_path / "work"
    (work / "packaging").mkdir(parents=True)
    (work / "packaging" / "app.conf").write_text('APP_NAME="Broderie Catalogue"\nVERSION="0.6.0"   # note\n')
    (work / "CHANGELOG.md").write_text(changelog if changelog is not None else f"# J\n\n## [Non publié]\n\n{_ENTRY}\n## 0.6.0 — 2026-12-07\n- a\n")
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "init")
    return work


def _run_bump(work, *args):
    return subprocess.run(["bash", str(BUMP), "--conf", str(work / "packaging" / "app.conf"),
                           "--changelog", str(work / "CHANGELOG.md"), *args], capture_output=True, text=True, timeout=60)


def test_bump_version_validation_and_atomic_write(tmp_path):
    work = _bump_repo(tmp_path)
    conf, cl = work / "packaging" / "app.conf", work / "CHANGELOG.md"
    before = (conf.read_text(), cl.read_text())
    for bad in ("1.2", "abc", "0.6.0", "0.5.9", "0.7.0-beta.1"):             # invalide, identique, inférieure, beta sans --beta
        r = _run_bump(work, "--version", bad)
        assert r.returncode == 1, bad
    assert (conf.read_text(), cl.read_text()) == before and not list(work.glob("**/.app.conf.*"))
    assert _run_bump(work, "--next", "minor").stdout.strip() == "0.7.0"
    r = _run_bump(work, "--minor", "--dry-run")                                 # aperçu : rien n'est écrit
    assert r.returncode == 0 and "0.6.0 -> 0.7.0" in r.stdout and "NEW_VERSION=0.7.0" in r.stdout
    assert (conf.read_text(), cl.read_text()) == before
    r = _run_bump(work, "--version", "0.7.0")
    assert r.returncode == 0, r.stderr
    assert 'VERSION="0.7.0"   # note' in conf.read_text()
    lines = cl.read_text().splitlines()
    i = lines.index("## [Non publié]")
    assert lines[i + 2].startswith("## 0.7.0 — ") and "### 2030-01-01 · Ajout · x" in cl.read_text()
    assert _run_bump(work, "--version", "0.7.1").returncode == 1                 # [Non publié] vide désormais
    assert "aucune entrée" in _run_bump(work, "--patch").stderr


def test_bump_version_requires_section(tmp_path):
    work = _bump_repo(tmp_path, changelog="# J\n\n## 0.6.0 — 2026-12-07\n- a\n")
    assert "Non publié" in _run_bump(work, "--patch").stderr


def test_publish_bump_only_commits_and_dry_run_leaves_tree_untouched(tmp_path):
    bindir, dist = _fake_toolchain(tmp_path)
    work = _bump_repo(tmp_path / "r")
    env_conf = work / "packaging" / "app.conf"
    def pub(*a):
        env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", PUBLISH_DIST=str(dist),
                   PUBLISH_ROOT=str(work), PUBLISH_CONF=str(env_conf))
        return subprocess.run(["bash", str(ROOT / "packaging" / "publish_release.sh"), *a], env=env,
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    status = _git(work, "status", "--porcelain")
    r = pub("--dry-run", "--skip-tests", "--no-git", "--minor", "--yes")
    assert r.returncode == 0, r.stderr
    assert "0.6.0 -> 0.7.0" in r.stdout and "BroderieCatalogue-v0.7.0-arm64.dmg" in r.stdout and "## 0.7.0 — " in r.stdout
    assert _git(work, "status", "--porcelain") == status and 'VERSION="0.6.0"' in env_conf.read_text()
    r = pub("--bump-only", "--minor")
    assert r.returncode == 0, r.stderr
    assert _git(work, "log", "-1", "--format=%s").strip() == "Version 0.7.0" and _git(work, "status", "--porcelain") == ""


def test_publish_source_archive_forbidden_and_arch_check(tmp_path):
    bindir, dist = _fake_toolchain(tmp_path)
    work = _bump_repo(tmp_path / "r", changelog=f"## [Non publié]\n\n## {CONF_VERSION} — 2030-01-01\n- x\n")
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    _git(work, "remote", "add", "origin", str(remote))
    args = ("--skip-tests", "--skip-build", "--yes", "--no-bump")
    r = _publish(bindir, dist, *args, root=work)
    assert r.returncode == 0, r.stderr
    assert "-source.tar.gz" in "\n".join(l for l in _gh_log(tmp_path) if "release upload" in l)
    _git(work, "tag", "-d", f"v{CONF_VERSION}")
    (work / ".env").write_text("SECRET=1")
    _git(work, "add", "-f", ".env")
    _git(work, "commit", "-q", "-m", "oops")
    r = _publish(bindir, dist, *args, "--dry-run", root=work)
    assert r.returncode == 1 and "interdits" in r.stderr and ".env" in r.stderr
    # mauvaise architecture dans l'image Intel
    ok = tmp_path / "ok"
    ok.mkdir()
    (ok / "CHANGELOG.md").write_text(f"## [Non publié]\n\n## {CONF_VERSION} — 2030-01-01\n- x\n")
    bindir2, dist2 = _fake_toolchain(tmp_path / "x", archs="arm64")
    r = _publish(bindir2, dist2, *_FAST, "--yes", "--no-bump", root=ok)
    assert r.returncode == 1 and "x86_64" in r.stderr and "--intel-dmg" in r.stderr


def _preparer(tmp_path, codesign_dv="", with_app=True, running=False):
    apps = tmp_path / "apps"
    (apps / "Broderie Catalogue.app" if with_app else apps).mkdir(parents=True)
    log = tmp_path / "calls.log"
    for name, body in (("xattr", ""), ("codesign", f'[ "$1" = -dv ] && echo "{codesign_dv}" >&2\nexit 0'),
                       ("pgrep", f"exit {0 if running else 1}")):
        f = tmp_path / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >> "{log}"\n{body}\n')
        f.chmod(0o755)
    src = (ROOT / "packaging" / "preparer.command").read_text().replace("__APP_NAME__", "Broderie Catalogue")
    script = tmp_path / "Preparer.command"
    script.write_text(src)
    env = dict(os.environ, BC_XATTR=str(tmp_path / "xattr"), BC_CODESIGN=str(tmp_path / "codesign"),
               BC_PGREP=str(tmp_path / "pgrep"), BC_APPS_DIRS=f"{tmp_path / 'none'}:{apps}")
    r = subprocess.run(["bash", str(script)], env=env, input="\n", capture_output=True, text=True, timeout=30)
    return r, (log.read_text() if log.exists() else "")


def test_preparer_command(tmp_path):
    r, log = _preparer(tmp_path / "a")
    assert r.returncode == 0 and "xattr -cr" in log and "--force --deep --sign -" in log
    assert "--verify --deep --strict" in log
    r, log = _preparer(tmp_path / "b", codesign_dv="Authority=Developer ID Application: X")      # notarisée : pas de re-signature
    assert r.returncode == 0 and "--force" not in log and "--verify" in log
    r, _ = _preparer(tmp_path / "c", with_app=False)
    assert r.returncode == 2 and "Applications" in r.stdout
    r, log = _preparer(tmp_path / "d", running=True)
    assert r.returncode == 3 and "xattr" not in log


def test_publish_scripts_syntax():
    for f in ("publish_release.sh", "bump_version.sh", "build_app.sh", "preparer.command"):
        assert subprocess.run(["bash", "-n", str(ROOT / "packaging" / f)]).returncode == 0
    assert subprocess.run(["bash", "-n", str(ROOT / "_PushGit_BroderieCatalogue.command")]).returncode == 0
