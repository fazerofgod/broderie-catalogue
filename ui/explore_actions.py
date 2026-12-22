"""Explorer : ajout d'un résultat à la collection (téléchargement, indexation, tags) et favoris distants (liens)."""
from __future__ import annotations

import hashlib
import os

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMenu

from core import explore, explore_art, explore_nas, external_import
from core.nas import SITE
from core.i18n import tr, trn
from core.repos.motifs import MotifRepo
from core.repos.origins import Origin, OriginRepo
from core.repos.tags import TagError, TagRepo
from core.indexer import sha256_file
from ui.atelier.library import in_source_folder

KEY_FAVS = "explore_favorites"              # réglage : liste de résultats (dict) mis en favori sans téléchargement
KEY_DL_DIR = "explore_download_dir"         # réglage : dossier des téléchargements (vide : premier dossier source actif)


def download_dir(ctx) -> str:
    return ctx.settings.get(KEY_DL_DIR) or next((f.path for f in ctx.folders.list() if f.enabled), "")


def external_root(ctx) -> str | None:
    """Collection principale qui reçoit `_external/` ; None si un dossier de téléchargement est réglé ou s'il n'y en a pas."""
    return None if ctx.settings.get(KEY_DL_DIR) else external_import.primary_root(ctx.db)


def _place(folder: str, external: bool, title: str, key: str) -> tuple[str, str | None]:
    """(dossier, radical) d'un ajout : `_external/{slug}-{id}/` et nom daté (fil de travail), sinon `folder` tel quel."""
    if not external:
        return folder, None
    return external_import.destination(folder, title, hashlib.sha256(key.encode()).hexdigest())


class ExploreActions(QObject):
    message = Signal(str)                   # toast
    favorites_changed = Signal()
    atelier_requested = Signal(str, dict)   # fichier en cache du NAS, sa fiche (provenance)
    collection_changed = Signal()           # un ajout vient d'être enregistré : pastilles « Ajouté » à repeindre

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._added: frozenset[str] | None = None   # clés des résultats déjà dans la collection (une requête, lue au besoin)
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
        self.message.emit(tr("Ajouté aux signets (sans téléchargement)") if on else tr("Retiré des signets"))

    def is_added(self, result: explore.Result) -> bool:
        if self._added is None:
            self._added = OriginRepo(self._ctx.db).added_keys()
        return result.key in self._added

    def invalidate_added(self) -> None:
        """À appeler quand la collection change (nouvelle recherche : un motif a pu être supprimé depuis)."""
        self._added = None

    # --- page du site / ajout à la collection -----------------------------------------------------------------
    def open_page(self, result: explore.Result) -> None:
        QDesktopServices.openUrl(QUrl(result.page_url))

    def open_in_atelier(self, result: explore.Result) -> None:
        """Motif du NAS : copie vérifiée en cache (hors du fil Qt), puis ouverture dans l'Atelier avec sa provenance."""
        sha = result.key.rpartition(":")[2]
        self.message.emit(tr("Téléchargement de « {title} »…", title=result.title))
        self._ctx.runner.submit(lambda tc: (str(explore_nas.fetch(sha, tc.cancel)), explore_nas.entry(sha)),
                                key="explore-atelier:" + result.key,
                                on_result=lambda r: r[1] and self.atelier_requested.emit(r[0], r[1]),
                                on_error=lambda e: self.message.emit(str(e)))

    def add_to_collection(self, result: explore.Result, query: str = "") -> None:
        if not explore.can_download(result):
            self.open_page(result)
            self.message.emit(tr("Pas de téléchargement direct : la page du site est ouverte dans le navigateur."))
            return
        root = external_root(self._ctx)
        folder = root or download_dir(self._ctx)
        if not folder:
            self.message.emit(tr("Aucun dossier de téléchargement : ajoutez un dossier source ou choisissez-en un dans les Réglages."))
            return
        tags = explore.auto_tags(result, query)
        if result.kind == "image":
            self._add_art(result, folder, tags, bool(root))
            return
        self.message.emit(tr("Téléchargement de « {title} »…", title=result.title))
        box: dict = {}                              # fiche NAS lue hors du fil Qt, avec le téléchargement

        def job(tc):
            dest, stem = _place(folder, bool(root), result.title, result.key)
            paths = explore.add_to_folder(result, dest, stem=stem, cancel=tc.cancel)
            if result.source == SITE:
                box["origin"] = explore_nas.entry(result.key.rpartition(":")[2])
            else:                                   # sites web : provenance par fichier (empreinte calculée hors du fil Qt)
                box["origins"] = tuple(Origin(sha256_file(p), result.source, item_key=result.key, page_url=result.page_url,
                                              download_url=result.download_url, price=result.price, license=result.license,
                                              author=result.author) for p in paths)
            return paths

        self._ctx.runner.submit(job, key="explore-add:" + result.key,
                                on_result=lambda paths: self._downloaded(result, folder, paths, tags, box=box),
                                on_error=lambda e: self.message.emit(str(e)))

    def _add_art(self, result: explore.Result, folder: str, tags: list[str], external: bool = False) -> None:
        """Dessin : téléchargement, contrôle, vectorisation automatique et trio EXP + INF + BMP (fil de travail)."""
        from core import art_import
        from ui.atelier.import_dialog import rasterize_svg
        if self._ctx.runner.is_running("explore-art:" + result.key):
            return                                       # double clic : un second envoi écrirait rose_2.EXP
        known = OriginRepo(self._ctx.db).known_contents()    # lu ici : pas de base de données dans le fil de travail

        def work(tc):
            data = explore.fetch(result, cancel=tc.cancel)[0].read_bytes()
            dest, stem = _place(folder, external, result.title, result.key)
            return art_import.import_art(data, dest, stem or result.title, originals=explore.art_dir(), known=known,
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
        self._downloaded(result, folder, [str(imp.files[".EXP"])], tags, (origin,))

    def _downloaded(self, result: explore.Result, folder: str, paths: list[str], tags: list[str],
                    origins: tuple[Origin, ...] = (), box: dict | None = None) -> None:
        if self.is_favorite(result.key):            # ajouté : le lien distant n'a plus lieu d'être
            self.set_favorite(result, False)
        if not in_source_folder(self._ctx, folder):
            self.message.emit(tr("« {name} » est enregistré hors des dossiers sources : il n'apparaîtra pas dans la collection.",
                                 name=os.path.basename(paths[0])))
            return
        origins = (*origins, *(box or {}).get("origins", ()))
        if (box or {}).get("origin"):               # copie octet pour octet : même empreinte que le fichier du NAS
            e = box["origin"]
            origins = (*origins, explore_nas.origin_of(e, e["sha256"]))
        self._index_then_tag(paths, tags, retry=True, origins=origins)

    def _index_then_tag(self, paths: list[str], tags: list[str], retry: bool, origins: tuple[Origin, ...] = ()) -> None:
        ctx, svc = self._ctx, self._ctx.indexing

        def done(*_a) -> None:
            svc.finished.disconnect(done)
            svc.failed.disconnect(done)
            ids = MotifRepo(ctx.db).ids_for_paths(paths, by_hash=False)       # chemins exacts : pas de doublon par contenu
            if not ids and retry:                   # une indexation déjà en cours ne contenait pas encore les fichiers
                self._index_then_tag(paths, tags, retry=False, origins=origins)
                return
            if not ids:
                self.message.emit(tr("Téléchargé, mais pas encore dans la bibliothèque : les tags n'ont pas été posés ({name})",
                                     name=os.path.basename(paths[0])))
                return
            for o in origins:
                OriginRepo(ctx.db).record(o)
            self._added = None
            self.collection_changed.emit()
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

    # --- import manuel (SVG Repo, unDraw… téléchargés à la main) ---------------------------------------------------
    def import_files(self, paths: list[str]) -> None:
        """Dessins locaux : même traitement que l'Explorer (contrôle, vectorisation, trio) ; licence « à vérifier »."""
        from core import art_import
        from ui.atelier.import_dialog import rasterize_svg
        root = external_root(self._ctx)
        folder = root or download_dir(self._ctx)
        if not paths:
            return
        if not folder:
            self.message.emit(tr("Aucun dossier de téléchargement : ajoutez un dossier source ou choisissez-en un dans les Réglages."))
            return
        known = OriginRepo(self._ctx.db).known_contents()

        def work(tc):
            done, errors = [], []
            for p in paths:
                if tc.cancelled:
                    break
                try:
                    if os.path.getsize(p) > art_import.MAX_BYTES:
                        raise art_import.ArtError(tr("Fichier trop volumineux, refusé."))
                    with open(p, "rb") as f:
                        data = f.read()
                    dest, stem = _place(folder, bool(root), os.path.splitext(os.path.basename(p))[0],
                                        hashlib.sha256(data).hexdigest())
                    done.append(art_import.import_art(data, dest, stem or os.path.splitext(os.path.basename(p))[0], originals=explore.art_dir(), known=known,
                                                      rasterize_svg=rasterize_svg, cancel=tc.cancel))
                except (OSError, explore.ExploreError) as exc:
                    errors.append(f"{os.path.basename(p)} : {exc}")
            return done, errors

        self.message.emit(trn(len(paths), "Vectorisation de {n} dessin…", "Vectorisation de {n} dessins…"))
        self._ctx.runner.submit(work, key="art-import", on_result=lambda res: self._imported(folder, *res),
                                on_error=lambda e: self.message.emit(str(e)))

    def import_external(self, paths: list[str]) -> None:
        """Fichiers de motif venus d'ailleurs : copiés dans `_external/` (fil de travail), puis indexés avec leur provenance."""
        if not paths:
            return
        db = self._ctx.db
        self.message.emit(trn(len(paths), "Import de {n} fichier…", "Import de {n} fichiers…"))
        self._ctx.runner.submit(lambda tc: [external_import.import_file(p, db) for p in paths if not tc.cancelled],
                                key="external-import", on_result=self._external_imported,
                                on_error=lambda e: self.message.emit(str(e)))

    def _external_imported(self, results: list) -> None:
        self.message.emit(" · ".join(r.message for r in results))
        new = [r for r in results if r.files]
        if new:
            self._index_then_tag([r.files[0] for r in new], [], retry=True,
                                 origins=tuple(external_import.origin_of(r) for r in new))

    def _imported(self, folder: str, done: list, errors: list[str]) -> None:
        for e in errors:
            self.message.emit(e)
        new = [imp for imp in done if imp.files]
        if len(new) < len(done):
            self.message.emit(trn(len(done) - len(new), "{n} dessin déjà dans la collection.", "{n} dessins déjà dans la collection."))
        if not new:
            return
        if not in_source_folder(self._ctx, folder):
            self.message.emit(tr("« {name} » est enregistré hors des dossiers sources : il n'apparaîtra pas dans la collection.",
                                 name=new[0].files[".EXP"].name))
            return
        origins = tuple(Origin(imp.exp_sha256, "manual", content_sha256=imp.sha256, original_path=str(imp.original or ""),
                               width=imp.width, height=imp.height, status="vectorized") for imp in new)
        self._index_then_tag([str(imp.files[".EXP"]) for imp in new], [], retry=True, origins=origins)

    # --- menu clic droit ----------------------------------------------------------------------------------------
    def build_menu(self, result: explore.Result, query: str = "", parent=None, *, remote: bool = False) -> QMenu:
        menu = QMenu(parent)
        menu.addAction(tr("Ajouter à la collection"), lambda: self.add_to_collection(result, query))
        if not remote:
            menu.addAction(tr("Retirer des signets") if self.is_favorite(result.key) else tr("Ajouter aux signets"),
                           lambda: self.toggle_favorite(result))
        if result.source == SITE:
            menu.addAction(tr("Ouvrir dans l'Atelier"), lambda: self.open_in_atelier(result))
        menu.addAction(tr("Ouvrir la page du site"), lambda: self.open_page(result))
        if remote:
            menu.addAction(tr("Retirer des signets"), lambda: self.set_favorite(result, False))
        return menu
