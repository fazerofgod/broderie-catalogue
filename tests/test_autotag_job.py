"""Tâche d'étiquetage automatique sur le corpus de démonstration (faux encodeur + un test réel court)."""
import threading
from pathlib import Path

import numpy as np
import pytest

from core import autotag_job, grouping, vision
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.repos import TagRepo
from core.repositories import SourceFolderRepo
from scripts import demo_data


@pytest.fixture
def corpus(db, tmp_path):
    root = tmp_path / "demo"
    demo_data.generate(root)
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    Analyzer(db).run()
    grouping.apply(db)
    return db


class FakeEncoder:
    """Renvoie le vecteur du libellé « rabbit » pour tout motif : rapide et déterministe."""

    def __init__(self):
        voc = vision.load_vocabulary()
        self.vec = voc.vectors[[l.key for l in voc.labels].index("rabbit")]
        self.calls = 0

    def embed(self, image):
        assert image.size[0] <= 224 and image.size[1] <= 224
        self.calls += 1
        return self.vec


def tag_names(db, title):
    r = TagRepo(db)
    pid = db.connection().execute("SELECT id FROM pattern WHERE title=? AND lead_id IS NULL", (title,)).fetchone()[0]
    return pid, {a.tag.name: (a.source, a.confidence) for a in r.auto_tags(pid)}


def test_job_tags_by_name_and_vision_and_stores_embeddings(corpus):
    db, enc, seen = corpus, FakeEncoder(), []
    res = autotag_job.run(db, None, lambda d, t: seen.append((d, t)), encoder=enc)
    n_chiefs = db.connection().execute("SELECT count(*) FROM pattern WHERE lead_id IS NULL").fetchone()[0]
    assert res.total == res.processed == n_chiefs and seen[-1] == (n_chiefs, n_chiefs)
    assert res.embedded == enc.calls > 20 and res.vision_available and not res.cancelled
    pid, tags = tag_names(db, "A alphabet aout")
    assert tags["Lettre A"][0] == "auto_name" and tags["Lapin"][0] == "auto_vision"
    blob = db.connection().execute("SELECT embedding, version FROM pattern_vision WHERE pattern_id=?",
                                   (pid,)).fetchone()
    assert len(blob["embedding"]) == vision.EMBED_DIM * 2 and blob["version"] == vision.EMBED_VERSION


def test_job_reports_new_tags_once(corpus):
    db, enc = corpus, FakeEncoder()
    first = autotag_job.run(db, None, None, encoder=enc)
    assert first.new_tags and "Lapin" in first.new_tags and first.new_tags == sorted(first.new_tags)
    again = autotag_job.run(db, None, None, encoder=enc, reclassify=True)
    assert again.new_tags == [] and again.new_families == []


def test_job_is_idempotent_and_never_reapplies_a_rejected_tag(corpus):
    db, enc = corpus, FakeEncoder()
    autotag_job.run(db, None, None, encoder=enc)
    calls = enc.calls
    again = autotag_job.run(db, None, None, encoder=enc)
    assert again.total == 0 and enc.calls == calls                        # rien à refaire
    pid, tags = tag_names(db, "A alphabet aout")
    repo = TagRepo(db)
    lapin = next(t for t in repo.list() if t.name == "Lapin")
    repo.unassign(lapin.id, [pid])
    autotag_job.run(db, None, None, encoder=enc, reclassify=True)         # re-classe sans ré-inférer
    assert enc.calls == calls and "Lapin" not in tag_names(db, "A alphabet aout")[1]
    n = db.connection().execute("SELECT count(*) FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                                (pid, lapin.id)).fetchone()[0]
    assert n == 1


def test_job_scope_and_cancel(corpus):
    db, enc = corpus, FakeEncoder()
    pid = db.connection().execute("SELECT id FROM pattern WHERE title='marguerite'").fetchone()[0]
    res = autotag_job.run(db, None, None, scope=[pid], encoder=enc)
    assert res.processed == 1 and enc.calls == 1
    stop = threading.Event()
    stop.set()
    res = autotag_job.run(db, stop, None, encoder=enc)
    assert res.cancelled and res.processed == 0


def test_job_without_model_still_applies_name_tags(corpus, monkeypatch):
    monkeypatch.setattr(vision, "available", lambda *a: False)
    res = autotag_job.run(corpus, None, None)
    assert not res.vision_available and res.messages and res.embedded == 0
    _, tags = tag_names(corpus, "B alphabet aout")
    assert set(tags) == {"Lettre B", "Alphabet"} and all(s == "auto_name" for s, _ in tags.values())


def test_job_with_failing_model_does_not_block(corpus):
    class Broken:
        def embed(self, image):
            raise vision.VisionError("Modèle corrompu.")

    res = autotag_job.run(corpus, None, None, encoder=Broken())
    assert not res.vision_available and any("corrompu" in m for m in res.messages)
    assert res.processed == res.total > 0
    assert "Lettre C" in tag_names(corpus, "C alphabet aout")[1]


@pytest.mark.skipif(not vision.available(), reason="modèle SigLIP absent")
def test_job_real_model_short_run(corpus):
    pid = corpus.connection().execute("SELECT id FROM pattern WHERE title='etoile'").fetchone()[0]
    res = autotag_job.run(corpus, None, None, scope=[pid])
    assert res.processed == 1 and res.embedded == 1 and res.vision_available
    emb = corpus.connection().execute("SELECT embedding FROM pattern_vision WHERE pattern_id=?", (pid,)).fetchone()[0]
    assert abs(float(np.linalg.norm(vision.unpack_embedding(emb))) - 1) < 1e-4
    vision.release()


def test_job_marks_cards_without_render_and_releases_model(corpus, monkeypatch):
    db = corpus
    for f in Path(db.connection().execute("SELECT path FROM source_folder").fetchone()[0]).rglob("*"):
        if f.is_file():
            f.write_bytes(b"")                                                    # illisible : aucun rendu possible
    released = []
    monkeypatch.setattr(vision, "release", lambda: released.append(1))
    enc = FakeEncoder()
    first = autotag_job.run(db, None, None, encoder=enc, release=True)
    assert enc.calls == 0 and first.processed > 0 and not released             # encodeur injecté : pas de release
    n = db.connection().execute("SELECT count(*) FROM pattern_vision WHERE length(embedding)=0 "
                                "AND version=?", (vision.EMBED_VERSION,)).fetchone()[0]
    assert n == first.processed
    assert autotag_job.run(db, None, None, encoder=enc).total == 0              # pas relu
    monkeypatch.setattr(vision, "available", lambda *a: False)
    autotag_job.run(db, None, None)
    assert released == [1]


def test_job_does_not_mark_cards_whose_file_is_temporarily_absent(corpus):
    db, enc = corpus, FakeEncoder()
    db.connection().execute("UPDATE source_folder SET path=path || '_absent'")   # volume démonté
    first = autotag_job.run(db, None, None, encoder=enc)
    assert first.processed > 0 and db.connection().execute("SELECT count(*) FROM pattern_vision").fetchone()[0] == 0
