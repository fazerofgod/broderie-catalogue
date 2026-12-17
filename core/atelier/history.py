"""Annuler / rétablir par instantanés du document (sans Qt)."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

from core.atelier.document import AtelierDoc, DocSettings, Page, StitchObject


@dataclass
class State:
    pages: list[tuple[str, list[StitchObject]]]
    current: int
    settings: DocSettings
    hoop_mm: tuple[float, float]
    weight: int = 0                 # nombre de points stockés (borne la mémoire de l'historique)


def snapshot(doc: AtelierDoc) -> State:
    """Copie de ce que l'utilisateur peut modifier (le chemin et l'état « modifié » restent au document). Les listes de points sont
    partagées avec le document : elles ne sont jamais modifiées sur place (l'éditeur de points travaille sur sa propre copie)."""
    pages = [(p.name, [o.clone(share=True) for o in p.objects]) for p in doc.pages]
    weight = sum(len(o.pattern.stitches) + (len(o.base.stitches) if o.base is not None else 0) for _, objs in pages for o in objs)
    return State(pages, doc.current, replace(doc.settings), doc.hoop_mm, weight)


def _scalars(o: StitchObject) -> tuple:
    """Champs de l'objet hors motifs (StitchObject se compare par identité : comparaison champ par champ)."""
    return tuple(getattr(o, f.name) for f in fields(o) if f.name not in ("pattern", "base"))


def _same(live: StitchObject, saved: StitchObject) -> bool:
    """L'objet vivant est identique à l'objet de l'instantané (points partagés par identité) : il peut rester en place."""
    a, b = live, saved
    return (a.pattern.stitches is b.pattern.stitches and (a.base is None) == (b.base is None)
            and (a.base is None or a.base.stitches is b.base.stitches)
            and [int(t.color) for t in a.pattern.threadlist] == [int(t.color) for t in b.pattern.threadlist]
            and _scalars(a) == _scalars(b))


def restore(doc: AtelierDoc, state: State) -> None:
    """Remet le document dans l'état `state` (copié : l'instantané reste réutilisable). Un objet inchangé garde son identité :
    la vue réutilise alors son item au lieu de le reconstruire."""
    def back(i: int, j: int, o: StitchObject) -> StitchObject:
        live = doc.pages[i].objects if i < len(doc.pages) else []
        return live[j] if j < len(live) and _same(live[j], o) else o.clone(share=True)
    doc.pages = [Page(n, [back(i, j, o) for j, o in enumerate(objs)]) for i, (n, objs) in enumerate(state.pages)]
    doc.current = min(state.current, len(doc.pages) - 1)
    doc.settings = replace(state.settings)
    doc.hoop_mm = state.hoop_mm
    doc.dirty = True


MAX_STITCHES = 2_000_000       # total des points stockés : les plus anciens instantanés sont oubliés au-delà


class History:
    def __init__(self, limit: int = 200, clean: bool = True) -> None:
        self.limit = limit
        self._undo: list[tuple[str, State, int]] = []     # (libellé, état avant l'action, version de cet état)
        self._redo: list[tuple[str, State, int]] = []
        self._cur, self._next = 0, 1                      # version du document ; compteur de versions
        self._saved: int | None = 0 if clean else None    # version enregistrée sur disque

    def _trim(self) -> None:
        del self._undo[:-self.limit]
        while len(self._undo) > 1 and sum(e[1].weight for e in self._undo + self._redo) > MAX_STITCHES:
            del self._undo[0]

    def push(self, label: str, state: State) -> None:
        """Enregistre l'état AVANT l'action `label` ; vide le rétablissement."""
        self._undo.append((label, state, self._cur))
        self._cur, self._next = self._next, self._next + 1
        self._redo.clear()
        self._trim()

    def undo(self, current_state: State) -> State | None:
        if not self._undo:
            return None
        label, st, ver = self._undo.pop()
        self._redo.append((label, current_state, self._cur))
        self._cur = ver
        return st

    def redo(self, current_state: State) -> State | None:
        if not self._redo:
            return None
        label, st, ver = self._redo.pop()
        self._undo.append((label, current_state, self._cur))
        self._cur = ver
        self._trim()
        return st

    def mark_saved(self) -> None:
        """Le document courant vient d'être enregistré ou exporté."""
        self._saved = self._cur

    def is_saved(self) -> bool:
        return self._cur == self._saved

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._saved = None if self._saved != self._cur else self._saved
