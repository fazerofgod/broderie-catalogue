"""Cartes de motif : un design = UNE carte (chef + variantes), regroupement, état des variantes, aperçus."""
from __future__ import annotations

import pytest
from PIL import Image

from core import grouping
from core.analyzer import Analyzer
from core.indexer import Indexer
from core.models import Filtres
from core.preview.store import ThumbStore
from core.repos import MotifRepo, TagRepo
from tests.helpers_send import make_pattern
from ui import thumbs
from ui.main_window import GROUPING_VERSION, KEY_GROUPING, MainWindow
from ui.widgets.cards import ordered_formats


def ok(cond):
    return lambda: bool(cond())


@pytest.fixture
def lib(ctx, tmp_path):
    """Petite bibliothèque indexée et regroupée.

    rose        : .exp + .pes + .jef (même dossier, même nom)  -> 1 carte, chef EXP
    tulipe      : .pes seul                                    -> 1 carte
    duo         : .pes lisible + .jef illisible                -> 1 carte lisible (chef PES)
    ruban       : .dst + ruban.png (image compagnon)           -> 1 carte, aperçu = l'image
    cassé       : .jef illisible seul                          -> carte masquée dans la grille
    """
    root = tmp_path / "bibliotheque"
    for ext in ("exp", "pes", "jef"):
        make_pattern(root / "Fleurs" / f"rose.{ext}", seed=1, n=60)
    make_pattern(root / "Fleurs" / "tulipe.pes", seed=2, n=70)
    make_pattern(root / "Divers" / "duo.pes", seed=3, n=50)
    (root / "Divers" / "duo.jef").write_bytes(b"pas un vrai fichier jef")
    make_pattern(root / "Frises" / "ruban.dst", seed=4, n=80)
    Image.new("RGB", (40, 30), (200, 30, 30)).save(root / "Frises" / "ruban.png")
    (root / "Divers" / "casse.jef").write_bytes(b"illisible")
    ctx.folders.add(root)
    Indexer(ctx.db).scan()
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    return root


@pytest.fixture
def repo(ctx, lib):
    return MotifRepo(ctx.db)


def pid(ctx, rel_suffix: str) -> int:
    r = ctx.db.connection().execute(
        "SELECT pattern_id FROM pattern_file WHERE rel_path LIKE ?", (f"%{rel_suffix}",)).fetchone()
    assert r is not None, rel_suffix
    return int(r[0])


def snapshot(ctx):
    return [tuple(r) for r in ctx.db.connection().execute(
        "SELECT id, lead_id, preview_id, preview_img_folder, preview_img_rel, card_id FROM pattern ORDER BY id")]


def card(repo, title):
    return next(m for m in repo.query(Filtres(inclure_illisibles=False), limit=100) if m.title == title)


# --- regroupement -------------------------------------------------------------------------------------
def test_apply_is_idempotent(ctx, lib):
    before = snapshot(ctx)
    assert grouping.apply(ctx.db) == 0                  # rien à changer : aucune écriture
    assert grouping.apply(ctx.db) == 0
    assert snapshot(ctx) == before
    Indexer(ctx.db).scan()                              # un rescan ne défait pas le regroupement
    Analyzer(ctx.db).run()
    grouping.apply(ctx.db)
    assert grouping.apply(ctx.db) == 0 and snapshot(ctx) == before


def test_exp_is_the_lead_and_card_lists_every_format(ctx, repo):
    exp, pes, jef = pid(ctx, "rose.exp"), pid(ctx, "Fleurs/rose.pes"), pid(ctx, "Fleurs/rose.jef")
    lead = card(repo, "rose")
    assert lead.id == exp and lead.format == "exp" and lead.lead_id is None
    assert repo.get(pes).lead_id == exp and repo.get(jef).lead_id == exp
    assert repo.card_of(pes) == repo.card_of(jef) == exp
    assert lead.formats == ("exp", "jef", "pes") and lead.has_exp and lead.showable
    assert ordered_formats(lead) == ["exp", "jef", "pes"]                 # EXP d'abord sur la carte
    # variants(id) : la carte entière, chef d'abord, quel que soit le membre interrogé
    for member in (exp, pes, jef):
        assert [v.id for v in repo.variants(member)] == [exp, jef, pes]
    # la requête ne compte que les cartes : 4 lisibles (rose, tulipe, duo, ruban), 5 avec l'illisible seul
    assert repo.count(Filtres(inclure_illisibles=False)) == 4 and repo.count() == 5
    assert pes not in {m.id for m in repo.query(limit=100)}


def test_card_without_exp_has_no_exp_flag(ctx, repo):
    tulipe = card(repo, "tulipe")
    assert tulipe.format == "pes" and not tulipe.has_exp and tulipe.formats == ("pes",)
    assert card(repo, "rose").has_exp


def test_card_with_an_unreadable_variant_stays_visible_with_a_readable_lead(ctx, repo):
    duo = card(repo, "duo")
    assert duo.format == "pes" and duo.previewable and duo.parse_error is None
    jef = repo.get(pid(ctx, "duo.jef"))
    assert jef.lead_id == duo.id and jef.parse_error and not jef.previewable
    assert [v.format for v in repo.variants(duo.id)] == ["pes", "jef"]


# --- état conservé et visible sur la carte --------------------------------------------------------------------
def test_variant_favorite_tags_and_notes_are_kept_and_shown_on_the_card(ctx, repo):
    exp, pes, jef = pid(ctx, "rose.exp"), pid(ctx, "Fleurs/rose.pes"), pid(ctx, "Fleurs/rose.jef")
    tags = TagRepo(ctx.db)
    assert not card(repo, "rose").favorite and card(repo, "rose").tags == ()
    repo.set_favorite([pes], True)                       # posé sur une variante…
    tag = tags.create("Pétales")
    tags.assign(tag.id, [jef])
    repo.set_notes(jef, "fil rose pâle")
    lead = card(repo, "rose")                            # …visible sur la carte (le chef)
    assert lead.favorite and [t.name for t in lead.tags] == ["Pétales"] and "fil rose pâle" in lead.notes
    assert repo.count(Filtres(favoris=True)) == 1 and repo.count(Filtres(tags_tous=(tag.id,))) == 1
    assert repo.count(Filtres(texte="pâle")) == 1       # et retrouvé par les critères
    # un nouveau regroupement ne perd rien
    grouping.apply(ctx.db)
    lead = card(repo, "rose")
    assert lead.favorite and [t.name for t in lead.tags] == ["Pétales"] and "fil rose pâle" in lead.notes
    assert repo.get(pes).favorite and repo.get(jef).notes == "fil rose pâle"      # la variante garde les siens
    assert exp == lead.id


def test_removal_applies_to_the_whole_card(ctx, repo):
    exp, pes, jef = pid(ctx, "rose.exp"), pid(ctx, "Fleurs/rose.pes"), pid(ctx, "Fleurs/rose.jef")
    tags = TagRepo(ctx.db)
    tag = tags.create("Fleur")
    repo.set_favorite([exp, pes, jef], True)
    tags.assign(tag.id, [exp, jef])
    assert card(repo, "rose").favorite
    repo.set_favorite([exp], False)                      # retrait depuis la carte : toutes les variantes
    assert not card(repo, "rose").favorite
    assert all(not repo.get(i).favorite for i in (exp, pes, jef))
    assert repo.count(Filtres(favoris=True)) == 0
    tags.unassign(tag.id, [exp])
    assert card(repo, "rose").tags == ()
    assert ctx.db.connection().execute("SELECT count(*) FROM pattern_tag").fetchone()[0] == 0


# --- filtres ----------------------------------------------------------------------------------------------------------
def test_format_filter_matches_a_variant_and_counts_cards(ctx, repo):
    def titles(**kw):
        return sorted(m.title for m in repo.query(Filtres(inclure_illisibles=False, **kw), limit=100))
    assert titles(types=("pes",)) == ["duo", "rose", "tulipe"]          # rose : par sa variante PES
    assert titles(types=("jef",)) == ["duo", "rose"]
    assert titles(types=("exp",)) == ["rose"] and titles(types=("dst",)) == ["ruban"]
    assert titles(types=("exp", "dst")) == ["rose", "ruban"]
    counts = repo.counts_by_type(Filtres(inclure_illisibles=False))
    # nombre de CARTES contenant le format (rose est comptée dans EXP, JEF et PES)
    assert counts == {"exp": 1, "jef": 2, "pes": 3, "dst": 1}
    assert repo.count(Filtres(inclure_illisibles=False, types=("pes",))) == 3
    # le menu des types ignore le filtre de type courant mais respecte les autres critères
    assert repo.counts_by_type(Filtres(inclure_illisibles=False, types=("exp",), texte="rose")) == \
        {"exp": 1, "jef": 1, "pes": 1}


def test_unreadable_cards_are_hidden(ctx, repo):
    assert repo.count(Filtres(inclure_illisibles=True)) == 5 and repo.count() == 5
    assert repo.count(Filtres(inclure_illisibles=False)) == 4
    assert "casse" not in {m.title for m in repo.query(Filtres(inclure_illisibles=False), limit=100)}
    assert "casse" in {m.title for m in repo.query(Filtres(), limit=100)}
    assert repo.counts_by_type(Filtres(inclure_illisibles=False)).get("jef") == 2   # le .jef de « casse » est exclu


# --- aperçu par image compagnon ---------------------------------------------------------------------------------------
def test_companion_image_is_the_card_preview(ctx, repo, lib, tmp_path):
    ruban = card(repo, "ruban")
    assert ruban.preview_image == str(lib / "Frises" / "ruban.png") and ruban.showable
    img = thumbs.render_image(ctx.db, ThumbStore(tmp_path / "thumbs"), ruban, 128)
    assert img is not None and (img.width(), img.height()) == (40, 30)      # l'image elle-même, pas un rendu de points
    assert card(repo, "rose").preview_image is None


def test_card_without_any_preview_is_not_showable(ctx, lib):
    repo = MotifRepo(ctx.db)
    casse = next(m for m in repo.query(Filtres(), limit=100) if m.title == "casse")
    assert not casse.previewable and not casse.showable and casse.parse_error


# --- dans la fenêtre ------------------------------------------------------------------------------------------------------
@pytest.fixture
def cwin(qtbot, ctx, lib):
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.resize(1280, 800)
    w.show()
    qtbot.waitUntil(ok(lambda: ctx.settings.get(KEY_GROUPING) == GROUPING_VERSION), timeout=8000)
    qtbot.waitUntil(ok(lambda: w.state.total == 4 and not w.state.query_pending), timeout=8000)
    return w


def test_grid_hides_unreadable_cards_and_counts_cards(cwin):
    assert cwin.state.build_filtres().inclure_illisibles is False
    titles = sorted(m.title for m in cwin.grid.motifs.rows)
    assert titles == ["duo", "rose", "ruban", "tulipe"]                      # « casse » masquée, une seule « rose »
    cwin.state.set_selection([])                                             # 1er motif sélectionné d'office
    assert cwin.library.all_item.text(1) == "4" and cwin.count_label.text() == "4 motifs"
    assert cwin.sidebar.topLevelItem(0).text(1) == "4"
    box = cwin.filter_bar.type_box
    assert box.itemText(0) == "Tous les types  (4)"
    assert {box.itemData(i) for i in range(1, box.count())} == {"jef", "pes", "exp", "dst"}


def test_type_filter_through_the_ui_uses_variants(qtbot, cwin):
    box = cwin.filter_bar.type_box
    box.setCurrentIndex(box.findData("pes"))
    qtbot.waitUntil(ok(lambda: cwin.state.total == 3 and not cwin.state.query_pending), timeout=5000)
    assert sorted(m.title for m in cwin.grid.motifs.rows) == ["duo", "rose", "tulipe"]
    rose = next(m for m in cwin.grid.motifs.rows if m.title == "rose")
    assert rose.format == "exp"                          # la carte « rose » ressort alors que son chef est EXP


def test_variant_favorite_is_visible_in_grid_and_properties(qtbot, cwin):
    pes = pid(cwin._ctx, "Fleurs/rose.pes")
    cwin.state.set_favorite([pes], True)
    qtbot.waitUntil(ok(lambda: not cwin.state.query_pending), timeout=5000)
    rose = next(m for m in cwin.grid.motifs.rows if m.title == "rose")
    assert rose.favorite
    row = cwin.grid.motifs.row_of(rose.id)
    from PySide6.QtCore import Qt
    assert ", favori" in cwin.grid.motifs.data(cwin.grid.motifs.index(row), Qt.ItemDataRole.AccessibleTextRole)
    cwin.state.set_selection([rose.id])
    pp = cwin.properties
    qtbot.waitUntil(ok(lambda: pp._pid == rose.id))
    assert pp.fav_btn.text() == "Retirer le favori"
    pp.formats_btn.click()
    assert pp.f_format.text() == "EXP, JEF, PES" and len(pp.variants.rows) == 3
    assert pp.variants_title.text() == "Variantes (3)"
    cwin.library.setCurrentItem(cwin.library.fav_item)
    qtbot.waitUntil(ok(lambda: cwin.state.total == 1 and not cwin.state.query_pending), timeout=5000)
    assert cwin.library.fav_item.text(1) == "1"
    pp.fav_btn.click()                                   # retrait : toute la carte perd son favori
    qtbot.waitUntil(ok(lambda: cwin.state.total == 0 and not cwin.state.query_pending), timeout=5000)
    assert all(not MotifRepo(cwin._ctx.db).get(i).favorite for i in (pid(cwin._ctx, "rose.exp"), pes))


def test_card_with_unreadable_variant_shows_no_warning_badge(qtbot, cwin):
    duo = next(m for m in cwin.grid.motifs.rows if m.title == "duo")
    cwin.state.set_selection([duo.id])
    pp = cwin.properties
    qtbot.waitUntil(ok(lambda: pp._pid == duo.id))
    assert len(pp.variants.rows) == 2
    unreadable = [r for r in pp.variants.rows if not r.motif.previewable]
    assert len(unreadable) == 1 and unreadable[0].summary.text().startswith("Non lisible")


def test_card_preview_dialog_shows_the_companion_image(qtbot, cwin):
    ruban = next(m for m in cwin.grid.motifs.rows if m.title == "ruban")
    cwin.open_preview(ruban.id)
    dlg = cwin.preview_dialog
    qtbot.waitUntil(ok(lambda: dlg.image.pixmap() is not None and not dlg.image.pixmap().isNull()), timeout=8000)
    assert (dlg.image.pixmap().width(), dlg.image.pixmap().height()) == (40, 30)
    dlg.close()
