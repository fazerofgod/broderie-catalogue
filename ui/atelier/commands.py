"""Registre des commandes de l'Atelier : une table unique (id, libellé, raccourci, slot, prédicat d'activation).

La page possède les `QAction` ; la barre d'actions et les menus de la fenêtre (ui/atelier/menus.py) réutilisent ces mêmes objets
(libellé, activation et déclenchement ne sont décrits qu'ici). `slot=None` : entrée annoncée mais pas encore faite (stub),
visible et toujours désactivée.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu

from core.atelier.digitize import LetteringSource, PathSource, VectorSource
from core.i18n import tr
from ui.atelier.sections import kind_of


KIND_KEYS = {"fill": "F", "satin": "S", "run": "R", "contour": "C"}      # touches des types de point (Objet › Type de point)
KIND_LABELS = {"fill": "Remplissage", "satin": "Satin", "run": "Point droit", "contour": "Remplissage contour", "blanket": "Point de feston",
               "applique": "Appliqué", "meander": "Remplissage méandre", "cross": "Point de croix", "tartan": "Tartan",
               "ripple": "Ondulation", "motif": "Remplissage à motif"}                                  # libellés du menu (les tuiles de la section Point gardent KIND_NAMES)
KIND_ORDER = ("fill", "satin", "run", "contour", "blanket", "applique", "meander", "cross", "tartan", "ripple", "motif")
VIEW_MODES = ("shapes", "thread", "lines")                              # affichage exclusif de la scène (Formes, Fil, Lignes de points)
UNITS = ("mm", "cm")                                                    # unités gérées par la vue (les autres entrées du menu sont des stubs)


@dataclass(frozen=True)
class Command:
    id: str                                        # vide pour un stub (identifiant attribué à l'ajout)
    label: str
    key: object                                    # QKeySequence.StandardKey, texte ou None
    slot: Callable | None                          # None : stub ; reçoit l'état coché si `checkable`
    when: str = "always"                           # nom d'un prédicat de `menu_state`
    checkable: bool = False


def menu_state(page) -> dict[str, bool]:
    """Prédicats d'activation des menus, d'après l'état courant de la page (aucun effet de bord)."""
    from ui.atelier import page as page_mod        # import tardif : page.py importe ce module
    doc, sel = page.doc, page.selected()
    objs = doc.page.objects if doc is not None else []
    target = page.point_editor.target()
    kinds = [kind_of(o) for o in sel]
    return {
        "always": True,
        "hasDocument": doc is not None,
        "hasSelection": bool(sel),
        "hasMultipleSelection": len(sel) > 1,
        "hasGroupSelection": False,                                     # pas de groupes dans le modèle
        "hasSelectedPath": any(isinstance(o.source, VectorSource) for o in sel),
        "hasSelectedText": any(isinstance(o.source, LetteringSource) for o in sel),
        "hasEditableStitchesTarget": target is not None,
        "hasEditedStitches": False,                                     # retouches de points non mémorisées
        "hasSatinSelection": "satin" in kinds,
        "hasAppliqueSelection": "applique" in kinds,
        "hasMultipleDocuments": len(page.docs) > 1,
        "canUndo": doc is not None and page.history().can_undo(),
        "canRedo": doc is not None and page.history().can_redo(),
        "hasClipboard": bool(page_mod.clipboard),
        "hasPathfinderSelection": len(sel) > 1 and all(isinstance(o.source, PathSource) and not o.locked and not o.angle
                                                       and not o.mirror_x and not o.mirror_y for o in sel),     # angle et miroir : non appliqués au calcul
        "hasLastTransform": False,
        "hasLastPathfinder": False,
        "hasEffectOnSelection": False,
        "hasLockedObjects": any(o.locked for o in objs),
        "hasHiddenObjects": any(not o.visible for o in objs),
        "hasIssues": False,                                             # partiel : détection trop coûteuse à chaque synchronisation
        "hasPointsOrSelection": bool(sel) or (page.view.tool == "nodes" and target is not None and bool(page.point_editor.sel)),
        "canSend": bool(page.can_send()),
    }


def checked_state(page) -> dict[str, bool]:
    """État réel des commandes cochables (réglages, barre des tâches, 3D, unité)."""
    return {**{n: bool(page.prefs[n]) for n in ("needles", "hints", "grid", "jumps", "density")},
            "taskbar": not page.taskbar.st["hidden"], **{f"view_{m}": page.prefs["view_mode"] == m for m in VIEW_MODES},
            **{f"unit_{u}": page.unit == u for u in UNITS}}


def table(page) -> list[Command]:
    """Table des commandes (construite à l'appel : libellés dans la langue courante). Les autres entrées de menu sont dans menus.py."""
    has = lambda: page.timeline._tot[0] > 0        # noqa: E731  (la page a des points à lire)
    sel = "hasSelection"
    return [
        Command("new", tr("Nouveau"), "Ctrl+N", page.new_model),
        Command("open", tr("Ouvrir…"), "Ctrl+O", page.open_dialog),
        Command("save", tr("Enregistrer"), QKeySequence.StandardKey.Save, page.save_project),
        Command("save_as", tr("Enregistrer sous…"), QKeySequence.StandardKey.SaveAs, page.save_project_as),
        Command("import", tr("Importer…"), "Ctrl+Shift+P", page.import_dialog, "hasDocument"),
        Command("export", tr("Exporter…"), None, page.export_current),
        # enregistre le modèle dans la bibliothèque : le libellé « Ouvrir depuis la bibliothèque » serait faux
        Command("library", tr("Enregistrer dans la bibliothèque…"), None, page.save_library),
        Command("send", tr("Envoyer vers la machine…"), "Ctrl+Return", lambda: page.send_to_machine(), "canSend"),
        Command("undo", tr("Annuler"), QKeySequence.StandardKey.Undo, page.undo, "canUndo"),
        Command("redo", tr("Rétablir"), QKeySequence.StandardKey.Redo, page.redo, "canRedo"),
        Command("copy", tr("Copier"), QKeySequence.StandardKey.Copy, page.copy, sel),
        Command("paste", tr("Coller"), QKeySequence.StandardKey.Paste, page.paste, "hasClipboard"),
        Command("duplicate", tr("Dupliquer"), None, page.duplicate_selection, sel),      # Ctrl+D : géré par la vue
        Command("rotate_tool", tr("Outil Rotation"), None, lambda: page.choose_tool("rotate")),      # touche : Maj+R (outil)
        Command("rotate_angle", tr("Rotation…"), None, page.focus_transform, sel),
        Command("mirror_h", tr("Symétrie horizontale"), None, lambda: page.mirror("h"), sel),
        Command("mirror_v", tr("Symétrie verticale"), None, lambda: page.mirror("v"), sel),
        Command("rotate_left", tr("Rotation de 90° à gauche"), None, lambda: page.rotate_selection(-90), sel),
        Command("rotate_right", tr("Rotation de 90° à droite"), None, lambda: page.rotate_selection(90), sel),
        Command("center", tr("Centrer dans le cadre"), None, page.center_selection, sel),
        # Pathfinder : ordre de couture ; « Soustraire » retire les objets suivants du premier cousu
        Command("pf_unite", tr("Réunir"), None, page.pathfinder_unite, "hasPathfinderSelection"),
        Command("pf_subtract", tr("Soustraire"), None, page.pathfinder_subtract, "hasPathfinderSelection"),
        Command("pf_intersect", tr("Intersection"), None, page.pathfinder_intersect, "hasPathfinderSelection"),
        Command("pf_exclude", tr("Exclure"), None, page.pathfinder_exclude, "hasPathfinderSelection"),
        Command("lettering", tr("Ajouter du texte…"), None, page.lettering_dialog, "hasDocument"),
        Command("view_shapes", tr("Formes"), None, lambda on: on and page.set_view_mode("shapes"), checkable=True),
        Command("view_thread", tr("Fil"), None, lambda on: on and page.set_view_mode("thread"), checkable=True),
        Command("view_lines", tr("Lignes de points"), None, lambda on: on and page.set_view_mode("lines"), checkable=True),
        Command("view_cycle", tr("Changer l'affichage"), "Ctrl+Y", page.cycle_view_mode),      # hors menu : ⌘Y de ZigZag
        Command("needles", tr("Points d'aiguille"), None, lambda on: page.set_pref("needles", on), checkable=True),
        Command("hints", tr("Instructions de l'outil"), None, lambda on: page.set_pref("hints", on), checkable=True),
        Command("taskbar", tr("Barre des tâches contextuelle"), None, lambda on: page.taskbar.set_hidden(not on), checkable=True),
        # lecture : le raccourci Espace est déjà géré par la vue
        Command("play", tr("Lire la broderie"), None, lambda: has() and page.timeline.toggle(), "hasDocument"),
        Command("prev_stop", tr("Arrêt précédent"), ",", lambda: has() and page.timeline.prev_stop(), "hasDocument"),
        Command("next_stop", tr("Arrêt suivant"), ".", lambda: has() and page.timeline.next_stop(), "hasDocument"),
    ]


class Commands:
    """Les `QAction` de la page (propriétaire : `page`), indexées par id."""

    def __init__(self, page) -> None:
        self.page = page
        self.actions: dict[str, QAction] = {}
        self.defs: dict[str, Command] = {}
        self.tree: list | None = None                  # arbre des menus, résolu en QAction une seule fois (menus.build)
        for c in table(page):
            self.add(c)
        self.view_group = QActionGroup(page)            # un seul affichage coché : un clic sur le coché ne le décoche pas
        for m in VIEW_MODES:
            self.view_group.addAction(self.actions[f"view_{m}"])
        self.kinds: dict[str, QAction] = {}
        for k in KIND_ORDER:
            a = QAction(tr(KIND_LABELS[k]), page)
            if k in KIND_KEYS:
                a.setShortcut(QKeySequence(KIND_KEYS[k]))
                a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                page.addAction(a)
            a.triggered.connect(lambda _c=False, kind=k: page.set_point_kind(kind))
            self.kinds[k] = a

    def add(self, c: Command) -> QAction:
        """Crée la `QAction` d'une commande ; un stub (`slot=None`) reste désactivé."""
        cid = c.id or f"stub{len(self.actions)}"
        a = QAction(c.label, self.page)
        a.setCheckable(c.checkable)
        if c.key is not None:
            a.setShortcut(QKeySequence(c.key))
            a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)      # actif seulement quand le focus est dans la page
            self.page.addAction(a)
        if c.slot is None:
            a.setEnabled(False)
            a.setData("stub")
        elif c.checkable:
            a.toggled.connect(c.slot)
        else:
            a.triggered.connect(lambda _c=False, s=c.slot: s())       # `triggered(bool)` ne doit pas fuir dans le slot
        self.actions[cid] = a
        self.defs[cid] = c
        return a

    def __getitem__(self, cid: str) -> QAction:
        return self.actions[cid]

    def sync(self) -> None:
        """Recalcule l'activation de chaque commande et les coches d'après l'état réel (sans émettre de signal)."""
        st, checks = menu_state(self.page), checked_state(self.page)
        for cid, c in self.defs.items():
            a = self.actions[cid]
            a.setEnabled(c.slot is not None and st[c.when])
            if cid in checks and a.isChecked() != checks[cid]:
                with QSignalBlocker(a):
                    a.setChecked(checks[cid])
        has_kind = st["hasSelection"] and bool(self.page.panels.points.targets())
        for a in self.kinds.values():
            a.setEnabled(has_kind)

    def kind_menu(self, parent=None) -> QMenu:
        m = QMenu(tr("Type de point"), parent)
        for a in self.kinds.values():
            m.addAction(a)
        return m
