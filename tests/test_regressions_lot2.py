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
    tabs = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
    assert "Wi-Fi" in tabs and isinstance(dlg.wifi, WifiWidget)
    assert dlg.tabs.widget(tabs.index("Wi-Fi")).isAncestorOf(dlg.wifi)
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
