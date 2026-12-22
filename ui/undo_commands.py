"""Commandes Annuler/Rétablir du catalogue (favori, tags, retrait). Chaque commande mémorise l'état EXACT des lignes
touchées (pas la règle appliquée) : annuler et rétablir rejouent ces états. Le premier `redo` (au `push`) fait l'action."""
from __future__ import annotations

from typing import Callable, Iterable

from PySide6.QtGui import QUndoCommand

from core.i18n import tr, trn
from core.repos import MotifRepo, TagRepo
from core.tag_names import label


class FavoriteCmd(QUndoCommand):
    def __init__(self, repo: MotifRepo, ids: Iterable[int], value: bool, refresh: Callable[[], None]) -> None:
        super().__init__(tr("Ajouter aux favoris") if value else tr("Retirer des favoris"))
        self._repo, self._ids, self._value, self._refresh = repo, sorted(set(ids)), value, refresh
        self._before = repo.favorite_states(self._ids)
        self._after: dict[int, int] | None = None            # None : action pas encore faite

    def redo(self) -> None:
        if self._after is None:
            self._repo.set_favorite(self._ids, self._value)
            self._after = self._repo.favorite_states(self._ids)
        else:
            self._repo.restore_favorites(self._after)
        self._refresh()

    def undo(self) -> None:
        self._repo.restore_favorites(self._before)
        self._refresh()


class _TagCmd(QUndoCommand):
    def __init__(self, text: str, repo: TagRepo, tag_id: int, ids: Iterable[int], refresh: Callable[[], None]) -> None:
        super().__init__(text)
        self._repo, self._tag, self._refresh = repo, tag_id, refresh
        self._ids = list(dict.fromkeys(ids))
        self._scope = repo.scope_ids(self._ids)
        self._before = repo.tag_rows(tag_id, self._scope)
        self._after: list[dict] | None = None

    def _do(self) -> None:
        raise NotImplementedError

    def redo(self) -> None:
        if self._after is None:
            self._do()
            self._after = self._repo.tag_rows(self._tag, self._scope)
        else:
            self._repo.set_tag_rows(self._tag, self._scope, self._after)
        self._refresh()

    def undo(self) -> None:
        self._repo.set_tag_rows(self._tag, self._scope, self._before)
        self._refresh()


class TagAssignCmd(_TagCmd):
    def __init__(self, repo: TagRepo, tag_id: int, tag_name: str, ids: Iterable[int], refresh) -> None:
        super().__init__(tr("Ajouter le tag {tag}", tag=tag_name), repo, tag_id, ids, refresh)

    def _do(self) -> None:
        self._repo.assign(self._tag, self._ids)


class TagUnassignCmd(_TagCmd):
    def __init__(self, repo: TagRepo, tag_id: int, tag_name: str, ids: Iterable[int], refresh) -> None:
        super().__init__(tr("Retirer le tag {tag}", tag=tag_name), repo, tag_id, ids, refresh)

    def _do(self) -> None:
        self._repo.unassign(self._tag, self._ids)


def push_tag(stack, repo: TagRepo, tag_id: int, ids: Iterable[int], refresh: Callable[[], None], assign: bool) -> None:
    """Pose (`assign`) ou retire l'étiquette sur ces motifs, en une commande annulable."""
    tag = repo.get(tag_id)
    name = label(tag) if tag else ""
    stack.push((TagAssignCmd if assign else TagUnassignCmd)(repo, tag_id, name, ids, refresh))


class RemoveUnitsCmd(QUndoCommand):
    """Retrait du catalogue (jamais la corbeille). Le redo rejoue le retrait sur les sha256 mémorisés, pas sur les ids."""

    def __init__(self, repo: MotifRepo, unit_ids: Iterable[int], refresh: Callable[[], None],
                 on_undone: Callable[[int, int], None] | None = None) -> None:
        self._repo, self._refresh, self._on_undone = repo, refresh, on_undone
        self.snap = repo.remove_units_undoable(unit_ids, exclude=True)      # l'action est faite à la construction
        super().__init__(trn(len(self.snap.patterns), "Retirer {n} motif", "Retirer {n} motifs"))
        self._first = True

    def redo(self) -> None:
        if self._first:
            self._first = False
        else:
            self.snap = self._repo.remove_units_undoable(self._repo.units_of_shas(self.snap.shas), exclude=True)
        self._refresh()

    def undo(self) -> None:
        restored, skipped = self._repo.restore_units(self.snap)
        self._refresh()
        if self._on_undone:
            self._on_undone(restored, skipped)
