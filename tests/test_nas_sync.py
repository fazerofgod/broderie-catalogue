import hashlib
import json
import threading

from core.nas import INDEX_DB, INDEX_DIR, MANIFEST
from core.nas.sync import cache_root, local_state, sync
from core.nas.transport import NasDenied, NasUnavailable


class Fake:
    def __init__(self, db=b"DB1", gen="2026-01-01", sha=None):
        self.down, self.gets = False, []
        self.publish(db, gen, sha)

    def publish(self, db, gen, sha=None):
        m = {"sha256": sha or hashlib.sha256(db).hexdigest(), "version": 1, "generated_at": gen, "count": 3}
        self.files = {f"{INDEX_DIR}/{MANIFEST}": json.dumps(m).encode(), f"{INDEX_DIR}/{INDEX_DB}": db}

    def read_bytes(self, rel, limit=0):
        if self.down:
            raise NasUnavailable("down")
        return self.files[rel]

    def get(self, rel, dest, cancel=None, progress=None, limit=0):
        if self.down:
            raise NasUnavailable("down")
        self.gets.append(rel)
        dest.write_bytes(self.files[rel])


def test_cycle():
    t = Fake()
    assert local_state().status == "never"
    s = sync(t)
    assert (s.status, s.count, s.generated_at) == ("updated", 3, "2026-01-01")
    assert (cache_root() / INDEX_DB).read_bytes() == b"DB1" and (cache_root() / MANIFEST).is_file()
    t.gets.clear()
    assert sync(t).status == "up_to_date" and not t.gets
    t.publish(b"DB2", "2026-02-02")
    assert sync(t).status == "updated" and (cache_root() / INDEX_DB).read_bytes() == b"DB2"
    assert local_state().generated_at == "2026-02-02"


def test_sha_incorrect_garde_l_ancien():
    t = Fake()
    sync(t)
    t.publish(b"DB2", "2026-02-02", sha="0" * 64)
    s = sync(t)
    assert s.status == "error" and s.generated_at == "2026-01-01"
    assert (cache_root() / INDEX_DB).read_bytes() == b"DB1"
    assert not list(cache_root().glob("*.new"))


def test_offline():
    t = Fake()
    t.down = True
    assert sync(t).status == "never"
    t.down = False
    sync(t)
    t.down = True
    s = sync(t)
    assert (s.status, s.generated_at) == ("offline", "2026-01-01")


def test_annulation():
    t = Fake()
    ev = threading.Event()
    ev.set()

    def get(rel, dest, cancel=None, progress=None, limit=0):
        raise InterruptedError
    t.get = get
    assert sync(t, ev).status == "never"
    assert not (cache_root() / INDEX_DB).exists()


def test_denied_garde_l_ancien():
    t = Fake()
    sync(t)
    t.publish(b"DB2", "2026-02-02")

    def deny(rel, limit=0):
        raise NasDenied("refusé")
    t.read_bytes = deny
    s = sync(t)
    assert (s.status, s.message, s.generated_at) == ("denied", "refusé", "2026-01-01")


def test_taille_de_l_index_plafonnee():
    t = Fake()
    limits = []
    get = t.get
    t.get = lambda rel, dest, cancel=None, progress=None, limit=0: (limits.append(limit), get(rel, dest))[1]
    sync(t)
    assert limits == [2 << 30]
