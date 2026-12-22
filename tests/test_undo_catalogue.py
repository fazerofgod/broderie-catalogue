"""Annuler/Rétablir du catalogue : favori, tags, pile du contexte, menu Édition, message avec action."""
from __future__ import annotations

from PySide6.QtGui import QUndoCommand, QUndoStack

from core.repos import TagRepo
from tests.test_delete_motifs import lib, titles, unit  # noqa: F401  (fixture)
from ui.undo_commands import FavoriteCmd, push_tag


def fav(db):
    return {r[0]: r[1] for r in db.connection().execute("SELECT id, favorite FROM pattern")}


def test_undo_favorite_restores_exact_flags_family(lib, qapp):
    root, repo, db = lib
    c = db.connection()
    ids = {m.title: m.id for m in repo.query()}
    c.execute("UPDATE pattern SET family_id=?", (ids["rose"],))               # une famille de tailles : rose, tulipe, lilas
    c.execute("UPDATE pattern SET favorite=1 WHERE id=?", (ids["tulipe"],))     # déjà favori avant
    c.execute("UPDATE pattern SET favorite=1 WHERE lead_id IS NOT NULL")        # variante (.pes) déjà favorite seule
    start = fav(db)
    stack, seen = QUndoStack(), []
    stack.push(FavoriteCmd(repo, [ids["rose"]], True, lambda: seen.append(1)))
    assert len(seen) == 1 and fav(db) != start
    stack.undo()
    assert fav(db) == start
    stack.redo()
    done = fav(db)
    assert done != start and len(seen) == 3
    stack.push(FavoriteCmd(repo, [ids["rose"]], False, lambda: None))          # retrait : toute la carte, variantes comprises
    assert not any(fav(db).values())
    stack.undo()
    assert fav(db) == done


def _tags(db):
    return [tuple(r) for r in db.connection().execute("SELECT pattern_id, tag_id, source, confidence, rejected "
                                                      "FROM pattern_tag ORDER BY 1, 2")]


def test_undo_tag_assign_manual_over_auto(lib, qapp):
    root, repo, db = lib
    tags, pid = TagRepo(db), unit(repo, "rose")
    t = tags.ensure("fleur")
    db.connection().execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                            "VALUES(?,?,'auto_vision',0.42,1)", (pid, t.id))      # proposé puis rejeté
    start, stack = _tags(db), QUndoStack()
    push_tag(stack, tags, t.id, [pid], lambda: None, True)
    assert _tags(db) != start and any(r[2] == "manual" and r[4] == 0 for r in _tags(db))
    assert "Fleur" in stack.undoText()
    stack.undo()
    assert _tags(db) == start                                                     # source, confiance et rejet d'origine
    stack.redo()
    assert any(r[2] == "manual" for r in _tags(db))


def test_undo_tag_batch(lib, qapp):
    root, repo, db = lib
    tags, ids = TagRepo(db), [unit(repo, "rose"), unit(repo, "lilas")]
    t = tags.ensure("fleur")
    stack = QUndoStack()
    push_tag(stack, tags, t.id, ids, lambda: None, True)
    assert stack.count() == 1 and len({r[0] for r in _tags(db)}) >= 2
    stack.undo()
    assert _tags(db) == []


def test_undo_unassign_auto_rejected(lib, qapp):
    root, repo, db = lib
    tags, pid = TagRepo(db), unit(repo, "rose")
    t = tags.ensure("fleur")
    db.connection().execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                            "VALUES(?,?,'auto_name',0.8,0)", (pid, t.id))
    start, stack = _tags(db), QUndoStack()
    push_tag(stack, tags, t.id, [pid], lambda: None, False)
    assert [r[4] for r in _tags(db) if r[0] == pid] == [1]                        # rejeté, ligne conservée
    stack.undo()
    assert _tags(db) == start
    stack.redo()
    assert [r[4] for r in _tags(db) if r[0] == pid] == [1]


class _Dummy(QUndoCommand):
    def __init__(self) -> None:
        super().__init__("x")


def test_undo_stack_cleared_on_library_switch(ctx):
    ctx.undo.push(_Dummy())
    assert ctx.undo.count() == 1 and ctx.undo.undoLimit() == 50
    ctx.database_changed.emit()                      # émis par le changement de base et de bibliothèque
    assert ctx.undo.count() == 0


def test_undo_stack_cleared_after_index(ctx):
    ctx.undo.push(_Dummy())
    ctx.indexing.finished.emit(object())
    assert ctx.undo.count() == 0


def test_undo_menu_label_dynamic(qtbot, dwin):
    w = dwin
    assert not w.act_undo.isEnabled() and w.act_undo.text() == "Annuler la dernière action"
    pid = w.grid.motifs.rows[0].id
    w.toggle_favorite([pid])
    assert w.act_undo.isEnabled() and "Ajouter aux favoris" in w.act_undo.text()
    w.act_undo.trigger()
    assert not w.state.motifs.get(pid).favorite
    assert w.act_redo.isEnabled() and "Ajouter aux favoris" in w.act_redo.text()
    w.act_redo.trigger()
    assert w.state.motifs.get(pid).favorite


def test_undo_shortcut_not_ambiguous_on_atelier(qtbot, dwin):
    from ui.main_window import PAGE_ATELIER
    w = dwin
    w.center.setCurrentIndex(PAGE_ATELIER)
    assert not w.act_undo.isVisible() and not w.act_redo.isVisible()              # l'Atelier garde son propre ⌘Z
    w.center.setCurrentIndex(0)
    assert w.act_undo.isVisible() and w.act_redo.isVisible()


def test_remove_via_window_then_undo_button(qtbot, dwin):
    w = dwin
    rows = [m.id for m in w.grid.motifs.rows[:2]]
    w.state.set_selection(rows)
    n_before = w.state.total
    assert w.delete_selection()
    qtbot.waitUntil(lambda: w.state.total < n_before)
    assert w.toast.action_btn.isVisible()
    w.toast.action_btn.click()                                                    # « Annuler » du message
    qtbot.waitUntil(lambda: w.state.total == n_before)


def test_toast_action_message_survives_click(qtbot):
    from PySide6.QtWidgets import QWidget
    from ui.widgets.toast import Toast
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(600, 300)
    host.show()
    t = Toast(host)
    t.say("retiré", action=("Annuler", lambda: t.say("rétabli")))
    t.action_btn.click()
    qtbot.wait(300)
    assert t.isVisible() and t.label.text().startswith("rétabli")


def test_toast_undo_only_its_own_removal(lib, qapp):
    from ui import delete_motifs
    root, repo, db = lib
    stack, said = QUndoStack(), []
    delete_motifs.remove_selection(repo, stack, [unit(repo, "rose")], lambda: None,
                                   lambda *a: said.append(a))
    act = said[-1][2][1]
    stack.push(FavoriteCmd(repo, [unit(repo, "lilas")], True, lambda: None))
    act()                                                   # un favori a été posé depuis : rien n'est annulé
    assert stack.index() == 2 and titles(repo) == ["lilas", "tulipe"]
    stack.undo()
    act()                                                   # de nouveau au sommet : le retrait est annulé
    assert titles(repo) == ["lilas", "rose", "tulipe"]


def test_undo_tag_after_tag_deleted(lib, qapp):
    root, repo, db = lib
    tags, pid = TagRepo(db), unit(repo, "rose")
    t = tags.ensure("fleur")
    stack = QUndoStack()
    push_tag(stack, tags, t.id, [pid], lambda: None, True)
    tags.delete(t.id)
    stack.undo()                                            # pas d'IntegrityError
    assert _tags(db) == [] and stack.index() == 0


def test_tag_delete_and_merge_clear_the_stack(qtbot, dwin):
    w = dwin
    tags = w.state.tags
    a, b = tags.ensure("aa"), tags.ensure("bb")
    w.toggle_favorite([w.grid.motifs.rows[0].id])
    assert w._ctx.undo.count() == 1
    w.tags_panel.merge_tags([a.id], b.id, confirm=False)
    assert w._ctx.undo.count() == 0
    w.toggle_favorite([w.grid.motifs.rows[0].id])
    w.tags_panel.delete_interactive.__self__  # existe
    from ui import dialogs
    import pytest
    mp = pytest.MonkeyPatch()
    mp.setattr(dialogs, "confirm", lambda *a, **k: True)
    try:
        assert w.tags_panel.delete_interactive(b.id)
    finally:
        mp.undo()
    assert w._ctx.undo.count() == 0
