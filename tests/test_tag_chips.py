"""Pastilles de tag dans le champ de recherche."""
from PySide6.QtWidgets import QLabel, QToolButton

from core.repos.tag_families import TagFamilyRepo
from core.repos.tags import TagRepo
from ui.main_window import MainWindow
from ui.state import TAG_ALL, family_filter


def labels(w):
    c = w.filter_bar.tag_chips
    return [c._lay.itemAt(i).widget().findChild(QLabel).text() for i in range(c._lay.count())]


def close(w, i):
    w.filter_bar.tag_chips._lay.itemAt(i).widget().findChild(QToolButton).click()


def test_chips(qtbot, ctx):
    fam = TagFamilyRepo(ctx.db).ensure("Animaux")
    tag = TagRepo(ctx.db).create("Chat", family_id=fam.id)
    solo = TagRepo(ctx.db).create("Seul")
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    fb, s = w.filter_bar, w.state
    base = fb.texte.textMargins().left()            # portée + bookmark dans le champ : marge de base non nulle
    assert fb.tag_chips.isHidden()
    s.set_tag_filter(tag.id)
    assert labels(w) == ["Animaux", "Chat"] and not fb.tag_chips.isHidden() and fb.texte.textMargins().left() > base
    s.set_tag_filter(solo.id)
    assert labels(w) == ["Seul"]
    s.set_tag_filter(family_filter(fam.id))
    assert labels(w) == ["Animaux"]
    s.set_tag_filter("pending")
    assert fb.tag_chips.isHidden()


def test_close_levels(qtbot, ctx):
    fam = TagFamilyRepo(ctx.db).ensure("Animaux")
    tag = TagRepo(ctx.db).create("Chat", family_id=fam.id)
    w = MainWindow(ctx)
    qtbot.addWidget(w)
    w.show()
    s = w.state
    s.set_tag_filter(tag.id)
    close(w, 1)
    assert s.tag_filter == family_filter(fam.id)
    close(w, 0)
    assert s.tag_filter == TAG_ALL
    s.set_tag_filter(tag.id)
    close(w, 0)
    assert s.tag_filter == TAG_ALL


def test_switch_tag_keeps_chips_and_grid(qtbot, launched_win):
    """Passer d'un tag à un autre : pastilles redessinées (taille non nulle) et grille filtrée sur le nouveau tag."""
    w = launched_win
    repo = TagRepo(w._ctx.db)
    fam = TagFamilyRepo(w._ctx.db).ensure("Animaux")
    a, b = repo.create("Chat", family_id=fam.id), repo.create("Chien", family_id=fam.id)
    ids = [r[0] for r in w._ctx.db.connection().execute("SELECT id FROM pattern ORDER BY id LIMIT 3")]
    repo.assign(a.id, ids[:1])
    repo.assign(b.id, ids[1:])
    s, c = w.state, w.filter_bar.tag_chips
    s.set_tag_filter(a.id)
    qtbot.waitUntil(lambda: s.total == 1 and not s.query_pending)
    s.set_tag_filter(b.id)
    qtbot.waitUntil(lambda: s.total == 2 and not s.query_pending)
    assert labels(w) == ["Animaux", "Chien"]
    assert c.isVisible() and c.width() > 0 and c.height() > 0
    assert w.filter_bar.texte.textMargins().left() >= c.width()
    assert w.grid_stack.currentIndex() == 0
