"""Provenance : pastille « Ajouté » des résultats de l'Explorer déjà dans la collection, tag « Modèle importé »."""
from __future__ import annotations

import sqlite3

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QStyleOptionViewItem

from core import explore
from core.db import migrate
from core.models import Filtres, Motif
from core.nas import SITE
from core.repos import MotifRepo, TagRepo
from core.repos.origins import IMPORTED_TAG, Origin, OriginRepo, tag_imported
from tests.test_cards import lib  # noqa: F401  (fixture)
from ui.theme import tokens as tk
from ui.widgets.grid import MotifDelegate, MotifRole


def _cards(ctx):
    return MotifRepo(ctx.db).query(Filtres(inclure_illisibles=False), limit=100)


def _tag_names(ctx, motif_id: int) -> set[str]:
    return {r[0] for r in ctx.db.connection().execute(
        "SELECT t.name FROM pattern_tag pt JOIN tag t ON t.id=pt.tag_id WHERE pt.pattern_id=?", (motif_id,))}


def test_added_keys_per_source(ctx, lib):  # noqa: F811
    a, b, c, d = _cards(ctx)[:4]
    repo = OriginRepo(ctx.db)
    assert repo.added_keys() == frozenset()
    repo.record(Origin(a.sha256, "bunnycup", item_key="bunnycup:rose"))          # site web
    repo.record(Origin(b.sha256, "openclipart", item_key="openclipart:42"))      # dessin
    repo.record(Origin(c.sha256, SITE, item_key="a/b.pes", content_sha256="f" * 64))   # NAS : clé = empreinte
    repo.record(Origin(d.sha256, "manual"))                                      # pas un ajout
    assert repo.added_keys() == {"bunnycup:rose", "openclipart:42", f"{SITE}:{'f' * 64}"}


def test_deleted_pattern_is_no_longer_added(ctx, lib):  # noqa: F811
    m = _cards(ctx)[0]
    repo = OriginRepo(ctx.db)
    repo.record(Origin(m.sha256, "bunnycup", item_key="bunnycup:rose"))
    assert repo.added_keys() == {"bunnycup:rose"}
    MotifRepo(ctx.db).remove_units([m.id], exclude=True)
    assert repo.added_keys() == frozenset()


def test_record_tags_imported_and_keeps_other_tags(ctx, lib):  # noqa: F811
    a, b = _cards(ctx)[:2]
    tags = TagRepo(ctx.db)
    tags.assign(tags.ensure("animaux").id, [a.id])
    repo = OriginRepo(ctx.db)
    assert repo.record(Origin(a.sha256, "external")) and repo.record(Origin(b.sha256, "manual"))
    assert _tag_names(ctx, a.id) == {"animaux", IMPORTED_TAG}
    assert IMPORTED_TAG not in _tag_names(ctx, b.id)
    row = ctx.db.connection().execute("SELECT source, rejected FROM pattern_tag WHERE pattern_id=? AND tag_id="
                                      "(SELECT id FROM tag WHERE name=?)", (a.id, IMPORTED_TAG)).fetchone()
    assert tuple(row) == ("manual", 0)
    assert tags.ensure(IMPORTED_TAG).name == IMPORTED_TAG                        # un seul tag, retrouvé par son nom
    assert sum(t.name == IMPORTED_TAG for t in tags.list()) == 1


def test_removed_by_hand_not_readded_until_new_import(ctx, lib):  # noqa: F811
    a = _cards(ctx)[0]
    tags = TagRepo(ctx.db)
    OriginRepo(ctx.db).record(Origin(a.sha256, "external"))
    tags.unassign(tags.ensure(IMPORTED_TAG).id, [a.id])
    assert IMPORTED_TAG not in _tag_names(ctx, a.id)
    assert not OriginRepo(ctx.db).record(Origin(a.sha256, "external"))           # même fichier : première provenance gardée
    assert IMPORTED_TAG not in _tag_names(ctx, a.id)


def test_migration_019_backfills_idempotent(ctx, lib, tmp_path):  # noqa: F811
    a, b, c = _cards(ctx)[:3]
    conn = ctx.db.connection()
    for m, site in ((a, "nas_shared"), (b, "manual")):                           # lignes posées sans passer par `record`
        conn.execute("INSERT INTO pattern_origin(sha256, site) VALUES(?,?)", (m.sha256, site))
    conn.commit()
    tag_imported(conn)
    tag_imported(conn)
    conn.commit()
    assert IMPORTED_TAG in _tag_names(ctx, a.id)
    assert not {IMPORTED_TAG} & (_tag_names(ctx, b.id) | _tag_names(ctx, c.id))
    assert conn.execute("SELECT count(*) FROM pattern_tag WHERE tag_id=(SELECT id FROM tag WHERE name=?)",
                        (IMPORTED_TAG,)).fetchone()[0] == 1


def test_migration_019_creates_no_tag_without_import(tmp_path):
    c = sqlite3.connect(tmp_path / "m.sqlite3")
    c.row_factory = sqlite3.Row
    assert migrate(c) >= 19
    assert c.execute("SELECT count(*) FROM tag").fetchone()[0] == 0
    c.close()


class _Loader:
    def is_light(self, _i): return False
    def peek(self, *_a): return False, None
    def bucket_for(self, *_a): return 256
    def best(self, *_a): return None


def _render(delegate, m: Motif, t: tk.Tokens) -> QImage:
    delegate.set_tokens(t)
    img = QImage(220, 300, QImage.Format.Format_ARGB32)
    img.fill(QColor(t.left_b))
    opt = QStyleOptionViewItem()
    opt.rect = QRect(0, 0, 220, 300)
    delegate.cell_w = 220
    p = QPainter(img)
    delegate.paint(p, opt, type("I", (), {"data": lambda self, role: m if role == MotifRole else None})())
    p.end()
    return img


@pytest.mark.parametrize("t", [tk.JOUR, tk.NUIT], ids=["jour", "nuit"])
def test_paint_added_badge_only_in_explorer(qapp, ctx, t):
    from ui.state import CatalogueState
    d = MotifDelegate(_Loader(), CatalogueState(ctx))
    res = explore.Result("bunnycup", "bunnycup:rose", "Rose", "https://x/rose", "")
    base = dict(id=1, sha256="a" * 64, title="Rose", format="pes")
    plain = _render(d, Motif(**base), t)                      # collection : aucune pastille ni teinte
    assert plain.pixelColor(110, 290) == QColor(t.surface_raised)
    d.result_of, d.fields, d.card_lines = (lambda _i: res), (lambda: set()), (lambda: (True, False))
    d.added = lambda r: False
    not_added = _render(d, Motif(**base), t)
    d.added = lambda r: r.key == "bunnycup:rose"
    added = _render(d, Motif(**base), t)
    assert added != not_added and added.copy(0, 120, 110, 100) != not_added.copy(0, 120, 110, 100)   # pastille bas gauche


def test_tag_applied_when_origin_recorded_before_indexing(db, tmp_path):
    import hashlib
    from core.indexer import Indexer
    root = tmp_path / "m"
    root.mkdir()
    (root / "A.exp").write_bytes(b"EXP-A" * 20)
    (root / "B.exp").write_bytes(b"EXP-B" * 20)
    sha_a = hashlib.sha256((root / "A.exp").read_bytes()).hexdigest()
    conn = db.connection()
    conn.execute("INSERT INTO source_folder(path) VALUES(?)", (str(root),))
    conn.commit()
    OriginRepo(db).record(Origin(sha_a, "external"))              # provenance posée AVANT l'indexation
    Indexer(db).scan()
    names = lambda t: {r[0] for r in conn.execute(
        "SELECT t.name FROM pattern_tag pt JOIN tag t ON t.id=pt.tag_id JOIN pattern p ON p.id=pt.pattern_id "
        "WHERE p.title=?", (t,))}
    assert names("A") == {IMPORTED_TAG} and names("B") == set()   # B : sans provenance, pas de tag
    tags = TagRepo(db)
    pid = conn.execute("SELECT id FROM pattern WHERE title='A'").fetchone()[0]
    tags.unassign(tags.ensure(IMPORTED_TAG).id, [pid])
    (root / "A.exp").touch()
    Indexer(db).scan()                                            # nouveau scan : retrait manuel respecté
    assert names("A") == set()
