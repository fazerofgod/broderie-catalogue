"""Suppression de motifs : retrait du catalogue (annulable, fichiers conservés et exclus) ou envoi à la corbeille."""
from __future__ import annotations

import os

from PySide6.QtCore import QFile
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QWidget

from core.i18n import tr, trn
from core.repos import MotifRepo
from core.transfer import find_companions
from ui import dialogs
from ui.undo_commands import RemoveUnitsCmd


def trash_units(repo: MotifRepo, unit_ids: list[int]) -> tuple[int, list[str]]:
    """Met à la corbeille tous les fichiers des unités, puis les retire du catalogue.

    Une unité dont un fichier n'a pas pu partir reste au catalogue (aucune perte). Retourne
    (motifs retirés, chemins en échec)."""
    failed: list[str] = []
    done: list[int] = []
    for unit, paths in repo.unit_files(unit_ids).items():
        paths = list(dict.fromkeys(paths + [c.source_path for p in paths if p.lower().endswith(".exp")
                                            for c in find_companions(p) if os.path.exists(c.source_path)]))
        bad = [p for p in paths if os.path.exists(p) and not QFile.moveToTrash(p)]
        failed += bad
        if not bad:
            done.append(unit)
    return (repo.remove_units(done) if done else 0), failed


def remove_selection(repo: MotifRepo, stack: QUndoStack, unit_ids: list[int], refresh, say) -> int:
    """« Retirer du catalogue » : sans alerte, annulable (les fichiers restent sur le disque et sont exclus).
    Retourne le nombre de motifs retirés."""
    if not unit_ids:
        return 0
    cmd = RemoveUnitsCmd(repo, unit_ids, refresh,
                         on_undone=lambda n, skipped: say(
                             trn(n, "{n} motif rétabli", "{n} motifs rétablis")
                             + (" " + trn(skipped, "({n} déjà présent ou impossible à rétablir)",
                                          "({n} déjà présents ou impossibles à rétablir)") if skipped else "")))
    n = len(cmd.snap.patterns)
    if n:                                           # rien retiré : pas de commande vide dans la pile
        stack.push(cmd)

        def undo_mine() -> None:                    # seulement SON retrait : jamais une action posée depuis
            if stack.index() > 0 and stack.command(stack.index() - 1) is cmd:
                stack.undo()
        say(trn(n, "{n} motif retiré", "{n} motifs retirés"), 6000, (tr("Annuler le retrait"), undo_mine))
    return n


def trash_selection(parent: QWidget, repo: MotifRepo, unit_ids: list[int], say) -> bool:
    """« Mettre à la corbeille… » : alerte de confirmation, jamais annulable. True si le catalogue a changé."""
    if not unit_ids:
        return False
    nfiles = sum(len(v) for v in repo.unit_files(unit_ids).values())
    n = len(unit_ids)
    if not dialogs.confirm(
            parent, tr("Mettre à la corbeille"),
            trn(n, "Mettre {n} motif à la corbeille ?", "Mettre {n} motifs à la corbeille ?"),
            trn(nfiles, "{n} fichier sur le disque, toutes variantes comprises.",
                "{n} fichiers sur le disque, toutes variantes comprises.")
            + " " + tr("Leurs tags, notes et couleurs corrigées sont effacés ; cette action ne peut pas être annulée "
                       "dans l'application."),
            ok_text=tr("Mettre à la corbeille")):
        return False
    removed, failed = trash_units(repo, unit_ids)
    if failed:
        dialogs.notify(parent, tr("Mettre à la corbeille"),
                       trn(len(failed), "{n} fichier n'a pas pu être mis à la corbeille ; son motif reste au catalogue.",
                           "{n} fichiers n'ont pas pu être mis à la corbeille ; leurs motifs restent au catalogue."),
                       "\n".join(failed[:8]))
    else:
        say(trn(removed, "{n} motif mis à la corbeille", "{n} motifs mis à la corbeille"))
    return removed > 0
