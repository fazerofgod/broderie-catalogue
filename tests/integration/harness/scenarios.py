"""Scénarios d'intégration (exécutés un par sous-processus, voir __main__.py). Chaque fonction : f(work: Path, live: bool),
lève AssertionError (FAIL) ou Skip (SKIP avec la raison exacte)."""
from __future__ import annotations

import hashlib
import http.client
import importlib.util
import json
import os
import shutil
import socket
import sys
import threading
import time
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
LIVE_URL = "https://valoomedia.tail3e30bd.ts.net"
TOKEN = "tok-secret-123"


class Skip(Exception):
    pass


def guard_network(allow: bool) -> None:
    """Hors scénario live : seules les connexions loopback sont possibles."""
    if allow:
        return
    ok = {"127.0.0.1", "localhost", "::1", "", None}
    real_c, real_g = socket.socket.connect, socket.getaddrinfo

    def connect(self, addr):
        if isinstance(addr, tuple) and addr and addr[0] not in ok:
            raise OSError("harness : réseau interdit")
        return real_c(self, addr)

    def gai(host, *a, **k):
        if host not in ok:
            raise socket.gaierror("harness : résolution interdite")
        return real_g(host, *a, **k)
    socket.socket.connect, socket.getaddrinfo = connect, gai


def _sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _load(name: str, path: Path):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def _pattern(path: Path, seed: int = 1) -> Path:
    from tests.helpers_send import make_pattern
    make_pattern(path, seed)
    return path


def _http(port: int, method: str, path: str, headers=None) -> tuple[int, bytes]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        c.request(method, path, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def _gateway(work: Path, **kw):
    """Base NAS jetable + index (avec vignettes) + passerelle sur 127.0.0.1:0. Retourne (srv, port, shas)."""
    files = work / "nas" / "embroidery_files"
    for i, n in enumerate(("rose", "chat_noir", "fleur"), 1):
        _pattern(files / "Animaux" / f"{n}.exp", i)
    (files / "settings").mkdir(exist_ok=True)
    (files / "settings" / "tokens.txt").write_text(hashlib.sha256(TOKEN.encode()).hexdigest() + "\n")
    (files / "settings" / "secret.txt").write_text("SECRET")
    idx = _load("index_nas_collection", REPO / "scripts" / "index_nas_collection.py")
    idx.build_index(files, files / "settings" / "embroidery_index", thumbs=True)
    gw = _load("nas_gateway", REPO / "scripts" / "nas_gateway.py")
    kw.setdefault("burst", 1000)
    kw.setdefault("rate", 1000)
    srv = gw.make_server(str(work / "nas"), str(files / "settings" / "tokens.txt"), port=0, **kw)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    shas = {p.relative_to(files).as_posix(): _sha(p) for p in (files / "Animaux").glob("*.exp")}
    return srv, srv.server_address[1], shas


def _stop(srv) -> None:
    srv.shutdown()
    srv.server_close()


# --- 1 ---------------------------------------------------------------------------------------------------------
def db_migrations(work, live):
    from core.db import Database, list_migrations, migrate, user_version
    p = work / "t.sqlite3"
    db = Database(p)
    try:
        c = db.connection()
        latest = list_migrations()[-1][0]
        assert user_version(c) == latest, f"schéma {user_version(c)} != {latest}"
        assert migrate(c, p) == latest and migrate(c, p) == latest, "migration non idempotente"
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "integrity_check"
        assert c.execute("PRAGMA foreign_key_check").fetchall() == [], "foreign_key_check"
    finally:
        db.close_all()


# --- 2 ---------------------------------------------------------------------------------------------------------
def indexer(work, live):
    from core.analyzer import Analyzer
    from core.db import Database
    from core.indexer import Indexer
    from core.repositories import SourceFolderRepo
    src = work / "src"
    good = [_pattern(src / "a.exp", 1), _pattern(src / unicodedata.normalize("NFD", "été.exp"), 2), _pattern(src / "c.exp", 3)]
    (src / "vide.exp").write_bytes(b"")
    (src / "corrompu.pes").write_bytes(os.urandom(400))
    before = {p.name: (p.stat().st_mtime_ns, _sha(p)) for p in src.iterdir()}
    db = Database(work / "t.sqlite3")
    try:
        SourceFolderRepo(db).add(src)
        r1 = Indexer(db).scan()
        c = db.connection()
        n = c.execute("select count(*) from pattern").fetchone()[0]
        assert r1.files_seen == 5, f"files_seen={r1.files_seen} (5 attendus)"
        assert n >= len(good), f"{n} motifs indexés, au moins {len(good)} attendus"
        an = Analyzer(db).run()
        assert an.errors >= 2, f"fichiers vide/corrompu non signalés par l'analyse (errors={an.errors}, 2 attendus)"
        r2 = Indexer(db).scan()
        assert r2.files_hashed == 0 and r2.new_patterns == 0, f"rescan : hashed={r2.files_hashed} new={r2.new_patterns}"
    finally:
        db.close_all()
    after = {p.name: (p.stat().st_mtime_ns, _sha(p)) for p in src.iterdir()}
    assert before == after, "fichiers sources modifiés"


# --- 3 ---------------------------------------------------------------------------------------------------------
def convert_exp(work, live):
    import pyembroidery
    from core.convert import convert_to_exp, verify_conversion
    from core.formats.reader import read_design
    for ext in ("pes", "dst", "jef"):
        p = work / f"m.{ext}"
        pat = pyembroidery.EmbPattern()
        for i in range(60):
            pat.add_stitch_absolute(pyembroidery.STITCH, 100 * (i % 7) - 300, 10 * i - 300)
        pat.add_command(pyembroidery.END)
        pyembroidery.write(pat, str(p))
        res = convert_to_exp(p)
        assert res.ok, f"{ext} : conversion échouée : {res.error}"
        errs = verify_conversion(pyembroidery.read(str(p)), res.data)
        assert not errs, f"{ext} : verify_conversion : {errs}"
        out = work / f"m_{ext}.exp"
        out.write_bytes(res.data)
        d = read_design(str(out))
        assert d.ok and d.stitch_count > 0, f"{ext} : relecture EXP : {d.error}"


# --- 4 ---------------------------------------------------------------------------------------------------------
def export_trio(work, live):
    import pyembroidery
    from core.atelier.io import export_many
    from core.inf import read_inf
    pat = pyembroidery.read(str(_pattern(work / "src" / "m.exp", 2)))
    out = work / "out"
    out.mkdir()
    written, errors = export_many(pat, str(out), "motif", ["exp"])
    assert not errors, f"erreurs d'export : {errors}"
    names = sorted(Path(w).suffix.lower() for w in written)
    assert names == [".bmp", ".exp", ".inf"], f"fichiers écrits : {names}"
    for w in written:
        assert Path(w).stat().st_size > 0, f"{w} vide"
    bmp = out / "motif.bmp"
    assert bmp.stat().st_size == 11078, f"BMP {bmp.stat().st_size} octets (11078 attendus)"
    info = read_inf(out / "motif.inf")
    assert info.threads, f"INF sans fil : {getattr(info, 'warnings', '')}"


# --- 5 ---------------------------------------------------------------------------------------------------------
def nas_gateway(work, live):
    srv, port, shas = _gateway(work, public_quota=2)
    try:
        s, b = _http(port, "GET", "/api/search?q=rose")
        assert s == 200, f"search {s}"
        res = json.loads(b)["results"]
        assert 1 <= len(res) <= 50, f"{len(res)} résultats"
        assert {"rel_path", "sha256"} <= set(res[0]), f"clés : {sorted(res[0])}"
        s, b = _http(port, "GET", "/api/search?q=a&limit=9999")
        assert s == 200 and len(json.loads(b)["results"]) <= 50, "limite 50 non respectée"
        thumb = next((work / "nas" / "embroidery_files" / "settings" / "embroidery_index" / "thumbs").glob("*.png"), None)
        assert thumb, "aucune vignette générée par l'index"
        s, _ = _http(port, "GET", f"/embroidery_files/settings/embroidery_index/thumbs/{thumb.name}")
        assert s == 200, f"vignette publique : {s}"
        f = "/embroidery_files/Animaux/rose.exp"
        got = [_http(port, "GET", f)[0] for _ in range(3)]
        assert got == [200, 200, 429], f"fichier public (quota 2) : {got}"
        man = "/embroidery_files/settings/embroidery_index/manifest.json"
        s, _ = _http(port, "GET", man)
        assert s == 401, f"manifest sans jeton : {s}"
        s, b = _http(port, "GET", man, {"Authorization": f"Bearer {TOKEN}"})
        assert s == 200 and "sha256" in json.loads(b), f"manifest avec jeton : {s}"
        s, _ = _http(port, "GET", "/embroidery_files/settings/tokens.txt", {"Authorization": f"Bearer {TOKEN}"})
        assert s == 404, f"tokens.txt : {s}"
        s, _ = _http(port, "GET", "/embroidery_files/settings/tokens.txt")
        assert s in (401, 404), f"tokens.txt sans jeton : {s}"
        s, _ = _http(port, "POST", "/api/search?q=rose")
        assert s == 405, f"POST : {s}"
    finally:
        _stop(srv)


# --- 6 ---------------------------------------------------------------------------------------------------------
def nas_client(work, live):
    from core import explore_nas as N
    from core.nas import transport
    from core.nas.sync import sync
    srv, port, shas = _gateway(work)
    url = f"http://127.0.0.1:{port}"
    try:
        N.configure(url)
        N.set_token(None)                                   # pas de lecture du Trousseau
        res = N.search("rose")
        assert res, "recherche en ligne sans jeton : aucun résultat"
        p = N.fetch(res[0])
        assert p.is_file() and _sha(p) == res[0].key.rpartition(":")[2], "fetch : empreinte incorrecte"
        N.set_token(TOKEN)
        st = sync(transport.transport_for(url, token=TOKEN))
        assert st.status == "updated", f"sync : {st.status} {st.message}"
        assert N._has_index(), "index local absent après sync"
        loc = N.search("chat")
        assert loc and all(r.key for r in loc), "recherche locale vide après sync"
        assert N.search("rose"), "recherche locale 'rose' vide"
    finally:
        _stop(srv)


# --- 7 ---------------------------------------------------------------------------------------------------------
def key_send(work, live):
    import pyembroidery
    from core import transfer as t
    from core.atelier.io import export_many
    from core.key_client import KeyClient
    from emulation_key.config import SimConfig
    from emulation_key.fake_key import FakeKey
    from tests.helpers_send import source_for
    (work / "src").mkdir()
    srcs = []
    for i in range(1, 4):
        pat = pyembroidery.read(str(_pattern(work / "tmp" / f"m{i}.exp", i)))
        w, e = export_many(pat, str(work / "src"), f"Motif {i}", ["exp"])
        assert not e, e
        srcs.append(source_for(Path(w[0])))
    key = FakeKey(work / "sd", SimConfig())
    key.start()

    def sd():
        return sorted(p.relative_to(work / "sd").as_posix() for p in (work / "sd").rglob("*") if p.is_file())

    def send(sources):
        cl = KeyClient(key.url)
        try:
            plan = t.build_plan(sources, [f.name for f in cl.files()])
            for it in plan:
                it.confirmed = True
            return t.send_batch(cl, plan, wait=lambda d: False, simulated=True, target="simulation")
        finally:
            cl.close()
    try:
        rep = send(srcs[:1])
        assert [r.status for r in rep.results] == ["ok"], rep.text()
        rep = send(srcs)
        after = sd()
        exps = [n for n in after if n.upper().endswith(".EXP")]
        assert len(exps) == 3, f"3 EXP attendus sur la carte : {after}"
        for ext in (".INF", ".BMP"):
            assert sum(n.upper().endswith(ext) for n in after) == 3, f"compagnons {ext} manquants : {after}"
        rep = send(srcs)                                    # renvoi : aucun doublon
        assert sd() == after, f"renvoi non idempotent : {sorted(set(sd()) ^ set(after))} ; {rep.summary()}"
    finally:
        key.stop()


# --- 8 ---------------------------------------------------------------------------------------------------------
def task_runner(work, live):
    from PySide6.QtCore import QCoreApplication
    from ui.workers import TaskRunner
    app = QCoreApplication.instance() or QCoreApplication([])
    runner = TaskRunner()

    def pump(cond, limit=10.0):
        end = time.monotonic() + limit
        while not cond() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        assert cond(), "condition non atteinte (attente 10 s)"

    ev: dict[str, list] = {"ok": [], "err": [], "fin": []}
    runner.submit(lambda tc: 42, key="ok", on_result=ev["ok"].append, on_finished=lambda: ev["fin"].append("ok"))
    pump(lambda: ev["ok"] and ev["fin"])
    assert ev["ok"] == [42], ev

    def boom(tc):
        raise ValueError("boum")
    runner.submit(boom, key="err", on_error=ev["err"].append, on_finished=lambda: ev["fin"].append("err"))
    pump(lambda: ev["err"] and len(ev["fin"]) == 2)
    assert "boum" in ev["err"][0], ev

    started, done = threading.Event(), []

    def loop(tc):
        started.set()
        while not tc.cancelled:
            time.sleep(0.01)
        return "annulé"
    runner.submit(loop, key="long", on_result=done.append, on_finished=lambda: ev["fin"].append("long"))
    pump(started.is_set)
    assert runner.is_running("long"), "is_running faux pendant l'exécution"
    runner.cancel_all()
    pump(lambda: "long" in ev["fin"])
    assert not runner.is_running("long"), "is_running vrai après la fin"
    assert runner.shutdown(5000), "threads du pool encore actifs"
    assert runner.active_count == 0 and runner.pool.activeThreadCount() == 0, "tâche résiduelle"


# --- 9 ---------------------------------------------------------------------------------------------------------
def explore_offline(work, live):
    """MOCKÉ : session Explorer remplacée par une session qui lève, socket externe interdit (guard_network)."""
    from core import explore

    class Offline:
        headers: dict = {}

        def get(self, *a, **k):
            raise OSError("réseau coupé (mock)")
        request = head = post = get

        def close(self):
            pass
    explore._new_session = lambda: Offline()
    out = explore.search("rose")
    assert isinstance(out, tuple) and len(out) == 2, f"retour inattendu : {type(out)}"
    results, errors = out
    assert list(results) == [], f"résultats sans réseau : {results}"


# --- 10 --------------------------------------------------------------------------------------------------------
def live_nas(work, live):
    if not live:
        raise Skip("réseau désactivé (--live absent)")
    import requests
    r = requests.get(f"{LIVE_URL}/api/search", params={"q": "rose"}, timeout=20)
    assert r.status_code == 200, f"search {r.status_code}"
    assert r.json().get("results"), "aucun résultat pour 'rose'"
    r = requests.get(f"{LIVE_URL}/embroidery_files/settings/embroidery_index/manifest.json", timeout=20)
    assert r.status_code == 401, f"manifest sans jeton : {r.status_code} (401 attendu)"


SCENARIOS = {f.__name__: f for f in (db_migrations, indexer, convert_exp, export_trio, nas_gateway, nas_client,
                                     key_send, task_runner, explore_offline, live_nas)}
