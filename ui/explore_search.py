"""Portée « Explorer » de la recherche : résultats des sites externes (core.explore) affichés dans la grille."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPixmap

from core import explore
from core.i18n import tr
from core.models import Motif


class ExploreSearch(QObject):
    message = Signal(str)                   # erreur ou information à afficher (toast)

    def __init__(self, ctx, state, loader, parent=None) -> None:
        super().__init__(parent)
        self._ctx, self._state, self._loader = ctx, state, loader
        self.results: dict[int, explore.Result] = {}     # id de ligne (< 0) -> résultat affiché
        self.query = ""

    def enter(self) -> None:
        """Portée « Explorer » choisie : grille vidée tout de suite, en attendant une recherche (Entrée)."""
        self.results, self.query = {}, ""
        self._state.set_explore(True)

    def result_of(self, motif_id: int):
        return self.results.get(motif_id)

    def run(self, text: str) -> None:
        self.query = text
        self._state.set_explore(True)
        sites = self._ctx.settings.get(explore.KEY_SITES, [])
        self._ctx.runner.submit(lambda tc: explore.search(text, sites=sites, cancel=tc.cancel), key="explore-search",
                                on_result=self._found, on_error=self.message.emit)

    def leave(self) -> None:
        self._ctx.runner.submit(lambda tc: None, key="explore-search")      # annule la recherche en cours
        self.results = {}
        self._state.set_explore(False)

    def _found(self, res) -> None:
        results, errors = res
        if not self._state.explore:                         # l'utilisateur est déjà revenu à la bibliothèque
            return
        rows = [Motif(id=-(i + 1), sha256=r.key, title=r.title, format="") for i, r in enumerate(results)]
        self.results = {m.id: r for m, r in zip(rows, results)}
        self._state.show_rows(rows)
        if errors or not results:
            self.message.emit(errors[0] if errors else tr("Aucun résultat sur les sites externes."))
        todo = [(m.id, r) for m, r in zip(rows, results) if r.thumb_url]

        def thumbs(tc) -> None:
            for mid, r in todo:
                if tc.cancelled:
                    return
                try:
                    tc.event((mid, explore.thumbnail(r.thumb_url, r.source, cancel=tc.cancel)))
                except Exception:                           # une vignette manquante ne gêne pas le reste
                    continue

        self._ctx.runner.submit(thumbs, key="explore-thumbs", on_event=self._thumb)

    def _thumb(self, item) -> None:
        pm = QPixmap()
        if self._state.explore and pm.loadFromData(item[1]):
            self._loader.set_external(item[0], pm)
