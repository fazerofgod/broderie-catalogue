"""Entrée « Modèles importés » du panneau Tags : au-dessus de « Sans tag », filtre sur la provenance (pattern_origin)."""
from core.models import Filtres
from core.repos import MotifRepo
from core.repos.origins import Origin, OriginRepo
from tests.test_cards import cwin, lib, ok  # noqa: F401  (fixtures de la fenêtre)
from ui.state import TAG_IMPORTED
from ui.widgets.tags_panel import KEY_IMPORTED, label_imported, label_none


def _sha(ctx, title, fmt):
    return ctx.db.connection().execute("SELECT sha256 FROM pattern WHERE title=? AND format=?", (title, fmt)).fetchone()[0]


def test_imported_entry_above_untagged_filters_on_origin(qtbot, cwin):  # noqa: F811
    ctx = cwin._ctx
    origins = OriginRepo(ctx.db)
    origins.record(Origin(_sha(ctx, "rose", "pes"), "nas"))             # une variante suffit (chef : l'EXP)
    origins.record(Origin(_sha(ctx, "tulipe", "pes"), "manual"))        # import local sans provenance : exclu
    assert MotifRepo(ctx.db).count(Filtres(importes=True, inclure_illisibles=False)) == 1
    tp = cwin.tags_panel
    tp.refresh()
    labels = tp.visible_labels()
    i = next(k for k, s in enumerate(labels) if s.startswith(label_imported()))
    assert label_imported() == "Modèles importés" and labels[i].endswith("(1)")
    assert labels[i + 1].startswith(label_none())                        # juste au-dessus de « Sans tag »
    tp.select_key(KEY_IMPORTED)
    assert cwin.state.tag_filter == TAG_IMPORTED
    qtbot.waitUntil(ok(lambda: not cwin.state.query_pending and cwin.state.total == 1), timeout=5000)
    assert [m.title for m in cwin.grid.motifs.rows] == ["rose"]
    qtbot.waitUntil(ok(lambda: cwin.head_title.text() == "Modèles importés"), timeout=2000)
