"""Explorer : ajout d'un résultat à la collection (téléchargement, indexation, tags) et favoris distants (liens)."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMenu

from core import explore, explore_art
from core.i18n import tr
from core.repos.motifs import MotifRepo
from core.repos.origins import Origin, OriginRepo
from core.repos.tags import TagError, TagRepo
from ui.atelier.library import in_source_folder

KEY_FAVS = "explore_favorites"              # réglage : liste de résultats (dict) mis en favori sans téléchargement
KEY_DL_DIR = "explore_download_dir"         # réglage : dossier des téléchargements (vide : premier dossier source actif)


def download_dir(ctx) -> str:
    return ctx.settings.get(KEY_DL_DIR) or next((f.path for f in ctx.folders.list() if f.enabled), "")


class ExploreActions(QObject):
    message = Signal(str)                   # toast
    favorites_changed = Signal()

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._keys: set[str] | None = None          # clés des bookmarks (cache : peint à chaque vignette), reconstruit au changement

    # --- favoris distants ---------------------------------------------------------------------------------
    def favorites(self) -> list[explore.Result]:
        raw = self._ctx.settings.get(KEY_FAVS, [])
        return [r for r in (explore.result_from_dict(d) for d in raw if isinstance(d, dict)) if r] \
            if isinstance(raw, list) else []

    def is_favorite(self, key: str) -> bool:
        if self._keys is None:
            self._keys = {r.key for r in self.favorites()}
        return key in self._keys

    def set_favorite(self, result: explore.Result, on: bool) -> None:
        favs = [r for r in self.favorites() if r.key != result.key] + ([result] if on else [])
        self._ctx.settings.set(KEY_FAVS, [explore.result_to_dict(r) for r in favs])
        self._keys = {r.key for r in favs}
        self.favorites_changed.emit()

    def toggle_favorite(self, result: explore.Result) -> None:
        on = not self.is_favorite(result.key)
        self.set_favorite(result, on)
        self.message.emit(tr("Ajouté aux bookmarks (sans téléchargement)") if on else tr("Retiré des bookmarks"))

    # --- page du site / ajout à la collection -----------------------------------------------------------------
    def open_page(self, result: explore.Result) -> None:
        QDesktopServices.openUrl(QUrl(result.page_url))

    def add_to_collection(self, result: explore.Result, query: str = "") -> None:
        if not explore.can_download(result):
            self.open_page(result)
            self.message.emit(tr("Pas de téléchargement direct : la page du site est ouverte dans le navigateur."))
            return
        folder = download_dir(self._ctx)
        if not folder:
            self.message.emit(tr("Aucun dossier de téléchargement : ajoutez un dossier source ou choisissez-en un dans les Réglages."))
            return
        tags = explore.auto_tags(result, query)
        if result.kind == "image":
            self._add_art(result, folder, tags)
            return
        self.message.emit(tr("Téléchargement de « {title} »…", title=result.title))
        self._ctx.runner.submit(lambda tc: explore.add_to_folder(result, folder, cancel=tc.cancel),
                                key="explore-add:" + result.key,
                                on_result=lambda paths: self._downloaded(result, folder, paths, tags),
                                on_error=lambda e: self.message.emit(str(e)))

    def _add_art(self, result: explore.Result, folder: str, tags: list[str]) -> None:
        """Dessin : téléchargement, contrôle, vectorisation automatique et trio EXP + INF + BMP (fil de travail)."""
        from core import art_import
        from ui.atelier.import_dialog import rasterize_svg
        known = OriginRepo(self._ctx.db).known_contents()    # lu ici : pas de base de données dans le fil de travail

        def work(tc):
            data = explore.fetch(result, cancel=tc.cancel)[0].read_bytes()
            return art_import.import_art(data, folder, result.title, originals=explore.art_dir(), known=known,
                                         rasterize_svg=rasterize_svg, cancel=tc.cancel)

        self.message.emit(tr("Vectorisation de « {title} »…", title=result.title))
        self._ctx.runner.submit(work, key="explore-art:" + result.key,
                                on_result=lambda imp: self._vectorized(result, folder, imp, tags),
                                on_error=lambda e: self.message.emit(str(e)))

    def _vectorized(self, result: explore.Result, folder: str, imp, tags: list[str]) -> None:
        if not imp.files:
            self.message.emit(tr("« {title} » est déjà dans la collection.", title=result.title))
            return
        origin = Origin(imp.exp_sha256, result.source, item_key=result.key, page_url=result.page_url,
                        download_url=result.download_url, price=result.price, license=result.license,
                        license_type=explore_art.license_type(result.license), author=result.author,
                        content_sha256=imp.sha256, original_path=str(imp.original or ""), width=imp.width,
                        height=imp.height, status="vectorized")
        for w in imp.warnings:
            self.message.emit(w)
        self._downloaded(result, folder, [str(imp.files[".EXP"])], tags, origin)

    def _downloaded(self, result: explore.Result, folder: str, paths: list[str], tags: list[str],
                    origin: Origin | None = None) -> None:
        if self.is_favorite(result.key):            # ajouté : le lien distant n'a plus lieu d'être
            self.set_favorite(result, False)
        if not in_source_folder(self._ctx, folder):
            self.message.emit(tr("« {name} » est enregistré hors des dossiers sources : il n'apparaîtra pas dans la collection.",
                                 name=os.path.basename(paths[0])))
            return
        self._index_then_tag(paths, tags, retry=True, origin=origin)

    def _index_then_tag(self, paths: list[str], tags: list[str], retry: bool, origin: Origin | None = None) -> None:
        ctx, svc = self._ctx, self._ctx.indexing

        def done(*_a) -> None:
            svc.finished.disconnect(done)
            svc.failed.disconnect(done)
            ids = MotifRepo(ctx.db).ids_for_paths(paths, by_hash=False)       # chemins exacts : pas de doublon par contenu
            if not ids and retry:                   # une indexation déjà en cours ne contenait pas encore les fichiers
                self._index_then_tag(paths, tags, retry=False, origin=origin)
                return
            if not ids:
                self.message.emit(tr("Téléchargé, mais non indexé : les tags n'ont pas été posés ({name})",
                                     name=os.path.basename(paths[0])))
                return
            if origin is not None:
                OriginRepo(ctx.db).record(origin)
            repo = TagRepo(ctx.db)
            for t in tags:
                try:
                    repo.assign(repo.ensure(t).id, ids)
                except TagError:
                    continue
            self.message.emit(tr("Ajouté à la collection : {name}", name=os.path.basename(paths[0])))

        svc.finished.connect(done)
        svc.failed.connect(done)
        svc.start()                                 # refusé (conversion en cours…) : `failed` appelle `done`

    # --- menu clic droit ----------------------------------------------------------------------------------------
    def build_menu(self, result: explore.Result, query: str = "", parent=None, *, remote: bool = False) -> QMenu:
        menu = QMenu(parent)
        menu.addAction(tr("Ajouter à la collection"), lambda: self.add_to_collection(result, query))
        if not remote:
            menu.addAction(tr("Retirer des bookmarks") if self.is_favorite(result.key) else tr("Ajouter aux bookmarks"),
                           lambda: self.toggle_favorite(result))
        menu.addAction(tr("Ouvrir la page du site"), lambda: self.open_page(result))
        if remote:
            menu.addAction(tr("Retirer des bookmarks"), lambda: self.set_favorite(result, False))
        return menu
