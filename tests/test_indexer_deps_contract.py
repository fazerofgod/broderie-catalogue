import os
import threading

import pytest

from core import contract as c
from core import deps
from core.indexer import Indexer
from core.repositories import SourceFolderRepo


def mk(root, rel, data=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


@pytest.fixture
def setup(db, tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    f = SourceFolderRepo(db).add(root)
    return root, f, Indexer(db, batch_size=2)


def count(db, sql):
    return db.connection().execute(sql).fetchone()[0]


def test_scan_filters_and_idempotent(db, setup):
    root, f, ix = setup
    mk(root, "a.exp", b"1"); mk(root, "B.EXP", b"2"); mk(root, "sub/c.Exp", b"3")
    mk(root, "._a.exp"); mk(root, ".hidden.exp"); mk(root, ".git/d.exp"); mk(root, "e.txt")
    calls = []
    r = ix.scan(lambda d, t, p: calls.append((d, t, p)))
    assert r.files_seen == 3 and r.new_patterns == 3 and r.errors == 0
    assert calls[-1][:2] == (3, 3)
    assert count(db, "SELECT count(*) FROM pattern_file") == 3
    assert count(db, "SELECT count(*) FROM pattern WHERE stitch_count IS NULL") == 3
    r2 = ix.scan()
    assert r2.files_hashed == 0 and r2.new_patterns == 0
    assert count(db, "SELECT count(*) FROM pattern_file") == 3
    assert count(db, "SELECT last_scan FROM source_folder") is not None


def test_duplicates_share_pattern(db, setup):
    root, f, ix = setup
    mk(root, "a.exp", b"same"); mk(root, "b.exp", b"same")
    ix.scan()
    assert count(db, "SELECT count(*) FROM pattern") == 1
    assert count(db, "SELECT count(*) FROM pattern_file") == 2


def test_missing_and_return(db, setup):
    root, f, ix = setup
    p = mk(root, "a.exp"); mk(root, "b.exp", b"y")
    ix.scan()
    p.unlink()
    r = ix.scan()
    assert r.marked_missing == 1
    assert count(db, "SELECT count(*) FROM pattern_file WHERE missing_since IS NOT NULL") == 1
    mk(root, "a.exp")
    os.utime(root / "a.exp", ns=(1, 1))
    ix.scan()
    assert count(db, "SELECT count(*) FROM pattern_file WHERE missing_since IS NOT NULL") == 0


def test_inaccessible_folder_never_marks_missing(db, setup, tmp_path):
    root, f, ix = setup
    mk(root, "a.exp")
    ix.scan()
    moved = tmp_path / "moved"
    root.rename(moved)
    r = ix.scan()
    assert r.inaccessible == [f.path] and r.marked_missing == 0
    assert count(db, "SELECT count(*) FROM pattern_file WHERE missing_since IS NOT NULL") == 0


def test_cancel(db, setup):
    root, f, ix = setup
    for i in range(6):
        mk(root, f"{i}.exp", bytes([i]))
    ev = threading.Event()
    r = ix.scan(lambda d, t, p: ev.set() if d == 2 else None, ev)
    assert r.cancelled and r.files_seen == 2
    assert count(db, "SELECT count(*) FROM pattern_file") == 2
    assert r.marked_missing == 0


def test_file_error_does_not_stop(db, setup, monkeypatch):
    root, f, ix = setup
    mk(root, "a.exp", b"1"); mk(root, "b.exp", b"2")
    import core.indexer as m
    real = m.sha256_file
    def bad(path, cancel=None):
        if path.endswith("a.exp"):
            raise OSError("illisible")
        return real(path, cancel)
    monkeypatch.setattr(m, "sha256_file", bad)
    r = ix.scan()
    assert r.errors == 1 and r.new_patterns == 1


def test_deps_check():
    st = deps.check()
    assert all(s.installed and s.version for s in st)
    bad = deps.check([("nopkg", "no_such_module_xyz")])
    assert not bad[0].installed and deps.missing([("nopkg", "no_such_module_xyz")]) == ["nopkg"]


def test_deps_install_frozen_disabled(monkeypatch):
    monkeypatch.setattr("sys.frozen", True, raising=False)
    with pytest.raises(RuntimeError, match="désactivée"):
        deps.install(["x"])


def test_deps_install_uses_pip(monkeypatch):
    seen = {}
    class P:
        stdout = iter(["ligne1\n", "ligne2\n"])
        returncode = 0
        def wait(self, timeout=None): return 0
        def terminate(self): pass
        def kill(self): pass
    class Out(list):
        def close(self): pass
    def popen(cmd, **kw):
        seen["cmd"] = cmd
        p = P(); p.stdout = type("S", (), {"__iter__": lambda s: iter(["l1\n", "l2\n"]), "close": lambda s: None})()
        return p
    monkeypatch.setattr("core.deps.subprocess.Popen", popen)
    lines = []
    assert deps.install(["foo"], lines.append) == 0
    import sys
    assert seen["cmd"][:5] == [sys.executable, "-m", "pip", "install", "foo"]
    assert lines == ["l1", "l2"]


@pytest.mark.parametrize("name,ok", [
    ("A.EXP", True), ("a-b_1.exp", True), ("x" * 32 + ".Exp", True),
    ("x" * 33 + ".exp", False), ("_a.exp", False), ("-a.exp", False), ("a.txt", False),
    ("a b.exp", False), ("../a.exp", False), ("a/b.exp", False), ("é.exp", False),
    ("CON.EXP", False), ("nul.exp", False), ("com1.exp", False), ("LPT9.exp", False),
    ("COM0.exp", True), ("a.exp\n", False), ("", False)])
def test_names(name, ok):
    assert c.is_valid_name(name) is ok


def test_wifi_validation():
    assert c.validate_wifi("net", "", "bernina") is None
    assert c.validate_wifi("net", "12345678", "bernina.local") is None
    assert c.validate_wifi("", "", "b")
    assert c.validate_wifi("é" * 17, "", "b")  # 34 octets
    assert c.validate_wifi("n", "short", "b")
    assert c.validate_wifi("n", "é" * 8, "b")
    assert c.validate_wifi("n", "x" * 64, "b")
    assert c.validate_wifi("n", "", "-bad")
    assert c.validate_wifi("n", "", "a_b")
    assert c.validate_wifi("n", "", ".local")
