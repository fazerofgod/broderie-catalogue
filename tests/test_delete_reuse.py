"""Suppression puis réutilisation des id : vignette périmée, compagnons et origine oubliés, double ajout de dessin."""
from __future__ import annotations

import threading

import pytest
from PIL import Image, ImageDraw
from PySide6.QtCore import QFile

from core import art_import
from core.art_import import ArtError
from core.repos import MotifRepo
from tests.helpers_send import make_pattern
from tests.test_delete_motifs import lib  # noqa: F401  (fixture)
from ui import delete_motifs
from ui.thumbs import ThumbLoader
from ui.workers import TaskRunner


def test_trash_takes_companions_and_forgets_origin(lib, monkeypatch):  # noqa: F811
    root, repo, db = lib
    (root / "tulipe.inf").write_bytes(b"x")
    c = db.connection()
    sha = c.execute("SELECT sha256 FROM pattern WHERE title='tulipe'").fetchone()[0]
    c.execute("INSERT INTO pattern_origin(sha256, site) VALUES(?, 'x')", (sha,))
    c.commit()
    trashed = []
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: trashed.append(p) or True))
    uid = next(m.id for m in repo.query() if m.title == "tulipe")
    delete_motifs.trash_units(repo, [uid])
    assert str(root / "tulipe.inf") in trashed and len(trashed) == len(set(trashed))
    assert c.execute("SELECT count(*) FROM pattern_origin WHERE sha256=?", (sha,)).fetchone()[0] == 0


def test_loader_drop_forgets_reused_id(ctx):
    loader = ThumbLoader(ctx)
    loader._cache[(7, 64)] = None
    loader._cache[(8, 64)] = None
    loader._light[7] = True
    loader._fails[(7, 64)] = 1
    loader._inflight.add((7, 64))
    loader.drop([7])
    assert list(loader._cache) == [(8, 64)] and not loader._light and not loader._fails and not loader._inflight


def test_runner_is_running(qapp):
    r = TaskRunner(max_threads=1)
    gate = threading.Event()
    r.submit(lambda tc: gate.wait(3), key="k")
    assert r.is_running("k") and not r.is_running("autre")
    gate.set()
    r.shutdown(3000)


def test_import_art_cancelled_after_write_leaves_no_trio(tmp_path, monkeypatch):
    cancel = threading.Event()
    real = art_import.vectorize_to_trio

    def vectorize(*a, **k):
        out = real(*a, **k)
        cancel.set()                                    # second envoi arrivé pendant l'écriture
        return out

    monkeypatch.setattr(art_import, "vectorize_to_trio", vectorize)
    img = Image.new("RGB", (64, 64), "white")
    ImageDraw.Draw(img).ellipse((8, 8, 56, 56), fill="black")
    import io
    buf = io.BytesIO()
    img.save(buf, "PNG")
    with pytest.raises(ArtError):
        art_import.import_art(buf.getvalue(), tmp_path / "lib", "Rose", originals=tmp_path / "o", cancel=cancel)
    assert not list((tmp_path / "lib").glob("*"))
