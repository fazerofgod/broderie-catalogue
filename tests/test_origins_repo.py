"""core.repos.origins : une ligne par empreinte, première provenance gardée, recherche par contenu téléchargé."""
from __future__ import annotations

from core.db import Database
from core.repos.origins import Origin, OriginRepo


def test_insert_duplicate_ignored_and_lookup_by_content(tmp_path):
    db = Database(tmp_path / "c.db")
    repo = OriginRepo(db)
    first = Origin("a" * 64, "commons", item_key="commons:1", page_url="https://commons.wikimedia.org/wiki/File:R.svg",
                   license="CC BY-SA 3.0", license_type="attribution", author="Alice", content_sha256="c" * 64,
                   width=100, height=80, status="vectorized")
    assert repo.record(first) is True
    assert repo.record(Origin("a" * 64, "manual")) is False                 # doublon : la première provenance reste
    got = repo.get("a" * 64)
    assert (got.site, got.license, got.author, got.status) == ("commons", "CC BY-SA 3.0", "Alice", "vectorized")
    assert got.fetched_at and got.parent_sha256 is None
    repo.record(Origin("b" * 64, "manual", parent_sha256="a" * 64))           # copie modifiée : parent immédiat
    assert repo.get("b" * 64).parent_sha256 == "a" * 64
    assert [o.sha256 for o in repo.by_content("c" * 64)] == ["a" * 64] and repo.by_content("z" * 64) == []
    assert repo.get("z" * 64) is None


def test_known_contents_follow_the_collection(tmp_path):
    db = Database(tmp_path / "c.db")
    repo = OriginRepo(db)
    repo.record(Origin("a" * 64, "iconify", content_sha256="c" * 64))
    assert repo.known_contents() == frozenset()                               # fichier pas (ou plus) dans la collection
    db.connection().execute("INSERT INTO pattern(sha256, title) VALUES(?, 'Rose')", ("a" * 64,))
    assert repo.known_contents() == frozenset({"c" * 64})
