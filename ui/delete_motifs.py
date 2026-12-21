"""Suppression de motifs : retrait du catalogue (fichiers conservés et exclus) ou envoi à la corbeille."""
from __future__ import annotations

import os

from PySide6.QtCore import QFile
from PySide6.QtWidgets import QWidget

from core.i18n import tr, trn
from core.repos import MotifRepo
from core.transfer import find_companions
from ui import dialogs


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


def delete_selection(parent: QWidget, repo: MotifRepo, unit_ids: list[int], say) -> bool:
    """Popin « Supprimer… » puis action choisie ; retourne True si le catalogue a changé (à recharger)."""
    if not unit_ids:
        return False
    nfiles = sum(len(v) for v in repo.unit_files(unit_ids).values())
    n = len(unit_ids)
    choice = dialogs.ask_remove(
        parent, tr("Supprimer les motifs"),
        trn(n, "Supprimer {n} motif ?", "Supprimer {n} motifs ?"),
        trn(nfiles, "{n} fichier sur le disque, toutes variantes comprises.",
            "{n} fichiers sur le disque, toutes variantes comprises.")
        + " " + tr("« Retirer du catalogue » laisse les fichiers sur le disque et les masque (Paramètres › Bibliothèques "
                   "pour les réintégrer) ; « Mettre à la corbeille » les place dans la corbeille. Dans les deux cas, "
                   "leurs tags, notes et couleurs corrigées sont effacés."),
        tr("Retirer du catalogue"), tr("Mettre à la corbeille"))
    if choice == "keep":
        removed = repo.remove_units(unit_ids, exclude=True)
        say(trn(removed, "{n} motif retiré du catalogue", "{n} motifs retirés du catalogue"))
        return removed > 0
    if choice == "trash":
        removed, failed = trash_units(repo, unit_ids)
        if failed:
            dialogs.notify(parent, tr("Supprimer les motifs"),
                           trn(len(failed), "{n} fichier n'a pas pu être mis à la corbeille ; son motif reste au catalogue.",
                               "{n} fichiers n'ont pas pu être mis à la corbeille ; leurs motifs restent au catalogue."),
                           "\n".join(failed[:8]))
        else:
            say(trn(removed, "{n} motif mis à la corbeille", "{n} motifs mis à la corbeille"))
        return removed > 0
    return False
