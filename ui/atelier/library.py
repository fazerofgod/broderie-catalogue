"""Atelier › bibliothèque : dossier d'enregistrement (réglage), fenêtre « nom + tags », écriture, indexation, tags."""
from __future__ import annotations

import os
import re

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from core.atelier import io
from core.atelier.document import AtelierDoc
from core.bernina_export import BerninaExportError
from core.formats.registry import machine_format
from core import explore_nas, external_import
from core.hashing import sha256_file
from core.i18n import tr
from core.nas.sync import cache_root
from core.repos.motifs import MotifRepo
from core.repos.origins import OriginRepo
from core.repos.tags import TagRepo
from core.repositories import is_within
from ui import dialogs, popin, style
from ui.atelier import export

KEY_SAVE_DIR = "atelier_save_dir"


def save_dir(ctx) -> str:
    """Dossier d'enregistrement réglé, sinon le premier dossier source actif (« » s'il n'y en a pas)."""
    v = ctx.settings.get(KEY_SAVE_DIR)
    return v or next((f.path for f in ctx.folders.list() if f.enabled), "")


def default_target(ctx, doc: AtelierDoc, name: str) -> tuple[str, str | None]:
    """(dossier, radical imposé) par défaut : motif du NAS -> `_external/` de la collection principale ; motif d'une
    collection (sans provenance) -> son dossier parent ; sinon le dossier d'enregistrement réglé."""
    root = None if ctx.settings.get(KEY_SAVE_DIR) else external_import.primary_root(ctx.db)
    if doc.origin and root:
        return external_import.destination(root, name, doc.origin["sha256"])
    if not doc.origin and doc.path and in_source_folder(ctx, os.path.dirname(doc.path)):
        return os.path.dirname(doc.path), None
    return save_dir(ctx), None


def in_source_folder(ctx, folder: str) -> bool:
    return any(f.enabled and is_within(folder, f.path) for f in ctx.folders.list())


def parse_tags(text: str) -> list[str]:
    return [t for t in (s.strip() for s in text.split(",")) if t]


class SaveDialog(QDialog):
    """Nom du motif et tags (séparés par des virgules)."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Enregistrer dans la bibliothèque"))
        self.name_edit = QLineEdit(title)
        style.name(self.name_edit, tr("Nom du motif"))
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(tr("fleur, enfant, …"))
        style.name(self.tags_edit, tr("Tags du motif, séparés par des virgules"))
        cancel, self.ok_btn = QPushButton(tr("Annuler")), QPushButton(tr("Enregistrer"))
        self.ok_btn.setProperty("role", "primary")
        for b in (cancel, self.ok_btn):
            b.setAutoDefault(False)
            style.name(b, b.text())
        cancel.clicked.connect(self.reject)
        self.ok_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok_btn)
        lay = QVBoxLayout(self)
        for label, w in ((tr("Nom"), self.name_edit), (tr("Tags (séparés par des virgules)"), self.tags_edit)):
            lay.addWidget(QLabel(label))
            lay.addWidget(w)
        lay.addLayout(buttons)
        self.setMinimumWidth(380)
        popin.embed(self)


def write_file(ctx, doc: AtelierDoc, name: str, fmt: str | None = None, folder: str | None = None) -> str:
    """Écrit la page courante (format machine par défaut) dans le dossier d'enregistrement (ou `folder`), sans écraser ;
    retourne le chemin."""
    stem = None
    if not folder:
        folder, stem = default_target(ctx, doc, name)
    if not folder:
        raise ValueError(tr("Aucun dossier d'enregistrement : ajoutez un dossier source ou choisissez-en un dans les Réglages."))
    fmt = fmt or machine_format(ctx.settings)
    fmt = fmt if fmt in io.EMB_FORMATS else "exp"
    os.makedirs(folder, exist_ok=True)
    stem = stem or re.sub(r'[\\/:*?"<>|]+', "_", name).strip(" .") or "motif"
    names = {n.casefold() for n in os.listdir(folder)}
    exts = (".exp", ".inf", ".bmp") if fmt == "exp" else (f".{fmt}",)       # trio libre : l'INF/BMP d'un autre motif n'est jamais écrasé
    base, n = stem, 1
    while any(f"{base}{e}".casefold() in names for e in exts):
        n += 1
        base = f"{stem} ({n})"
    path = os.path.join(folder, f"{base}.{fmt}")
    try:
        export.write(doc.page, path, fmt, doc.settings.hat)
    except BaseException:
        if os.path.exists(path):
            os.unlink(path)
        raise
    return path


def save_to_library(ctx, doc: AtelierDoc, name: str, tags: list[str], parent: QWidget | None = None, say=None) -> str | None:
    """Écrit le motif, lance l'indexation puis pose les tags ; retourne le chemin (None : échec, déjà signalé)."""
    origin = doc.origin
    if origin and is_within(save_dir(ctx), str(cache_root())):       # le cache du NAS n'est jamais un dossier d'enregistrement
        dialogs.notify(parent, tr("Enregistrer dans la bibliothèque"),
                       tr("Le dossier d'enregistrement est le cache du NAS : choisissez un dossier personnel dans les Réglages."))
        return None
    try:
        path = write_file(ctx, doc, name)
    except (ValueError, OSError) as exc:
        dialogs.notify(parent, tr("Enregistrer dans la bibliothèque"), str(exc))
        return None
    doc.dirty = False
    if origin:                                   # la copie perso devient le fichier du document
        doc.path, doc.origin = path, None
    say = say or (lambda _t: None)
    if not in_source_folder(ctx, os.path.dirname(path)):
        dialogs.notify(parent, tr("Enregistrer dans la bibliothèque"),
                       tr("« {name} » est enregistré hors des dossiers sources : il n'apparaîtra pas dans la bibliothèque.",
                          name=os.path.basename(path))
                       + (" " + tr("La provenance (catalogue distant) n'est pas enregistrée.") if origin else ""))
        return path
    _index_then_tag(ctx, path, tags, say, retry=True,
                    on_done=(lambda ids: ids and _record_origin(ctx, path, origin)) if origin else None)
    return path


def _record_origin(ctx, path: str, origin: dict) -> None:
    """Provenance de la copie indexée : empreinte calculée hors du fil Qt, parent = fichier du NAS."""
    def record(sha: str) -> None:
        OriginRepo(ctx.db).record(explore_nas.origin_of(origin, sha, parent=origin["sha256"]))
    ctx.runner.submit(lambda tc: sha256_file(path), key="origin:" + path, on_result=record, on_error=lambda _e: None)


def save_for_send(ctx, doc: AtelierDoc, name: str, parent: QWidget | None, on_id) -> str | None:
    """Enregistre la page en EXP dans la bibliothèque, l'indexe, puis appelle `on_id(id | None)` (None : non indexé)."""
    try:
        path = write_file(ctx, doc, name, fmt="exp")
        io.write_companions(doc.page, path, doc.settings.hat)      # INF (fils de l'Atelier) + BMP, même radical
    except (ValueError, OSError, BerninaExportError) as exc:
        dialogs.notify(parent, tr("Envoyer vers la machine"), str(exc))
        return None
    doc.dirty = False
    if not in_source_folder(ctx, os.path.dirname(path)):
        dialogs.notify(parent, tr("Envoyer vers la machine"),
                       tr("« {name} » est enregistré hors des dossiers sources : il n'est pas dans la bibliothèque et ne peut pas "
                          "être envoyé d'ici. Choisissez un dossier source comme dossier d'enregistrement dans les Réglages.",
                          name=os.path.basename(path)))
        return path
    _index_then_tag(ctx, path, [], lambda _t: None, retry=True, on_done=lambda ids: on_id(ids[0] if ids else None))
    return path


def _index_then_tag(ctx, path: str, tags: list[str], say, retry: bool, on_done=None) -> None:
    svc = ctx.indexing

    def done(*_a) -> None:
        svc.finished.disconnect(done)
        svc.failed.disconnect(done)
        ids = MotifRepo(ctx.db).ids_for_paths([path], by_hash=False)   # le chemin exact seulement : pas de doublon par contenu
        if not ids and retry:                    # une indexation déjà en cours ne contenait pas encore le fichier
            _index_then_tag(ctx, path, tags, say, retry=False, on_done=on_done)
            return
        if not ids:
            say(tr("Enregistré, mais pas encore dans la bibliothèque : les tags n'ont pas été posés ({name})", name=os.path.basename(path)))
            on_done and on_done([])
            return
        repo = TagRepo(ctx.db)
        for t in tags:
            repo.assign(repo.ensure(t).id, ids)
        say(tr("Enregistré dans la bibliothèque : {name}", name=os.path.basename(path)))
        on_done and on_done(ids)

    svc.finished.connect(done)
    svc.failed.connect(done)
    svc.start()                                  # refusé (conversion en cours…) : `failed` appelle `done`
