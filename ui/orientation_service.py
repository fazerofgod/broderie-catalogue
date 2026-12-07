"""Orientation mémorisée des motifs (aperçu, envoi) et suggestion automatique en tâche de fond.

La valeur est stockée par carte (taille) via `SpoolMapRepo` : quarts de tour HORAIRES (0..3), appliqués à
l'affichage et à l'envoi ; le fichier source n'est jamais modifié.
"""
from __future__ import annotations

import os
from typing import Callable, Iterable

from core.repos.spool_map import Orientation, SpoolMapRepo

TASK_KEY = "orientation-suggest"


def turns_text(quarter_turns: int) -> str:
    """« ↻ 90° » / « ↻ 180° » / « ↺ 90° » (270° horaires) ; chaîne vide à l'endroit."""
    return {1: "↻ 90°", 2: "↻ 180°", 3: "↺ 90°"}.get(quarter_turns % 4, "")


class OrientationService:
    def __init__(self, ctx) -> None:
        self._ctx = ctx

    def _repo(self) -> SpoolMapRepo:
        return SpoolMapRepo(self._ctx.db)

    def get(self, card_id: int) -> Orientation | None:
        try:
            return self._repo().get_orientation(card_id)
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            return None

    def card_ids(self, card_id: int) -> list[int]:
        """Cartes de toutes les tailles de l'unité (l'orientation vaut pour la famille) ; [card_id] sinon."""
        try:
            from core.repos import MotifRepo
            from core.repos.families import FamilyRepo
            sizes = FamilyRepo(self._ctx.db).sizes_of(MotifRepo(self._ctx.db).unit_of(card_id))
        except Exception:  # noqa: BLE001 - base fermée : sans gravité
            sizes = []
        return [s.card_id for s in sizes] if len(sizes) >= 2 else [card_id]

    def _notify(self, ids: list[int]) -> None:
        sig = getattr(self._ctx, "orientation_changed", None)
        if sig is not None and ids:
            sig.emit(ids)

    def save(self, card_ids: Iterable[int], quarter_turns: int, source: str = "manual",
             score: float | None = None) -> None:
        """Mémorise l'orientation pour chaque taille de la famille (0 = retour à l'endroit, effacé)."""
        ids = list(card_ids)
        try:
            repo = self._repo()
            for cid in ids:
                if quarter_turns % 4 == 0 and source == "manual":
                    repo.clear_orientation(cid)
                else:
                    repo.set_orientation(cid, quarter_turns, source, score)
        except Exception:  # noqa: BLE001 - mémorisation facultative
            pass
        self._notify(ids)               # vignettes (grille, Favoris, Dossiers) mises à jour sur place

    def reset(self, card_ids: Iterable[int]) -> None:
        ids = list(card_ids)
        try:
            repo = self._repo()
            for cid in ids:
                repo.clear_orientation(cid)
        except Exception:  # noqa: BLE001
            pass
        self._notify(ids)

    def suggest(self, motif, on_result: Callable, on_error: Callable[[str], None]):
        """Lance `suggest_orientation` sur le premier fichier source présent (thread de travail).
        Renvoie la tâche, ou None si rien à analyser / exécuteur fermé."""
        sources = [p.abs_path for p in motif.paths if not p.missing and os.path.isfile(p.abs_path)]
        if not sources:
            return None
        path = sources[0]

        def job(_tc):
            from core.orientation import suggest_orientation
            return suggest_orientation(path)

        return self._ctx.runner.submit(job, key=TASK_KEY, on_result=on_result, on_error=on_error)
