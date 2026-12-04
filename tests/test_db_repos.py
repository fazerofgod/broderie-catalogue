import os
import sqlite3
import threading

import pytest

from core import paths
from core.db import Database, DbError, list_migrations, split_statements, user_version
from core.repositories import RepoError, SettingsRepo, SourceFolderRepo


def test_migration_creates_schema(db):
    conn = db.connection()
    assert user_version(conn) == len(list_migrations()) >= 7
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"source_folder", "pattern", "pattern_file", "tag", "pattern_tag", "color_block",
            "companion_file", "send_history", "setting", "variant_file"} <= names
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_split_statements():
    assert split_statements("CREATE TABLE a(x);\nINSERT INTO a VALUES(';');") == [
        "CREATE TABLE a(x);", "INSERT INTO a VALUES(';');"]


def test_future_version_refused(tmp_path):
    p = tmp_path / "f.sqlite3"
    c = sqlite3.connect(p)
    c.execute("PRAGMA user_version=99")
    c.execute("CREATE TABLE x(a)")
    c.commit()
    c.close()
    with pytest.raises(DbError, match="plus récente"):
        Database(p)


def test_backup_before_migration_of_existing_db(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    (mig / "001.sql").write_text("CREATE TABLE a(x);")
    p = tmp_path / "d.sqlite3"
    d = Database(p, migrations=mig)
    d.connection().execute("INSERT INTO a VALUES(1)")
    d.close_all()
    assert not list(tmp_path.glob("d.sqlite3.bak-*"))  # base neuve : pas de sauvegarde
    (mig / "002.sql").write_text("ALTER TABLE a ADD COLUMN y;")
    d = Database(p, migrations=mig)
    assert user_version(d.connection()) == 2
    bak = tmp_path / "d.sqlite3.bak-v1"
    assert bak.exists()
    assert sqlite3.connect(bak).execute("SELECT x FROM a").fetchone() == (1,)
    d.close_all()


def test_failed_migration_rolls_back(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    (mig / "001.sql").write_text("CREATE TABLE a(x);\nCREATE TABLE a(x);")
    with pytest.raises(DbError):
        Database(tmp_path / "e.sqlite3", migrations=mig)
    c = sqlite3.connect(tmp_path / "e.sqlite3")
    assert c.execute("PRAGMA user_version").fetchone()[0] == 0
    assert c.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0


def test_one_connection_per_thread(db):
    main = db.connection()
    assert db.connection() is main
    other = []
    t = threading.Thread(target=lambda: other.append(db.connection()))
    t.start(); t.join()
    assert other[0] is not main


def test_constraints_and_cascade(db):
    c = db.connection()
    c.execute("INSERT INTO pattern(sha256,title) VALUES('a','t')")
    c.execute("INSERT INTO color_block(pattern_id,idx,origin,rgb,thread_brand,thread_ref,layout_sig,stitch_count) VALUES(1,0,'default',255,NULL,NULL,NULL,NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO color_block(pattern_id,idx,origin,rgb,thread_brand,thread_ref,layout_sig,stitch_count) VALUES(1,1,'bad',0,NULL,NULL,NULL,NULL)")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO color_block(pattern_id,idx,origin,rgb,thread_brand,thread_ref,layout_sig,stitch_count) VALUES(1,1,'manual',16777216,NULL,NULL,NULL,NULL)")
    c.execute("INSERT INTO send_history(pattern_id,pattern_sha256,remote_name,target,started_at,status)"
              " VALUES(1,'a','A.EXP','sim','now','ok')")
    c.execute("INSERT INTO tag(name) VALUES('Fleur')")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO tag(name) VALUES('fleur')")
    c.execute("DELETE FROM pattern WHERE id=1")
    assert c.execute("SELECT count(*) FROM color_block").fetchone()[0] == 0
    assert c.execute("SELECT pattern_id FROM send_history").fetchone()[0] is None


def test_settings(db):
    s = SettingsRepo(db)
    assert s.get("x", 5) == 5
    s.set("x", {"a": [1, "é"]})
    s.set("x", 2)
    assert s.get("x") == 2
    for bad in ("wifi_password", "API_Token", "myPASSWORDx"):
        with pytest.raises(RepoError):
            s.set(bad, "s")


def test_source_folders(db, tmp_path):
    r = SourceFolderRepo(db)
    a = tmp_path / "a"; a.mkdir()
    (a / "sub").mkdir()
    b = tmp_path / "ab"; b.mkdir()
    f = r.add(a)
    assert [x.path for x in r.list()] == [f.path]
    with pytest.raises(RepoError, match="déjà"):
        r.add(a)
    with pytest.raises(RepoError):
        r.add(a / "sub")
    with pytest.raises(RepoError):
        r.add(tmp_path)
    r.add(b)  # préfixe de nom, pas imbriqué
    with pytest.raises(RepoError, match="introuvable"):
        r.add(tmp_path / "nope")
    r.remove(f.id)
    assert len(r.list()) == 1


def test_paths_env_and_bootstrap(data_dir, tmp_path):
    assert paths.data_dir() == data_dir
    assert paths.db_path().name == "catalogue.sqlite3"
    custom = tmp_path / "custom"
    paths.set_custom_data_dir(custom)
    assert paths.data_dir() == custom
    assert (data_dir / "bootstrap.json").exists()
    assert paths.thumbs_dir() == data_dir / "cache" / "thumbs"      # cache hors des données
    paths.set_custom_data_dir(None)
    assert paths.data_dir() == data_dir
    assert paths.DEFAULT_SOURCE == os.path.expanduser("~/Documents/Broderie")


def test_meipass(monkeypatch, tmp_path):
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path), raising=False)
    assert paths.resource_path("x") == tmp_path / "x"
