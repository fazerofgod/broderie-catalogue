"""Menus de la fenêtre en mode Atelier : un arbre déclaratif construit sur le registre de commandes (commands.py).

Nœuds : "-" séparateur ; identifiant (str) d'une commande de la table ; `Command` (créée ici, `slot=None` = stub : visible, toujours
désactivée) ; `QAction` existante (fenêtre, types de point) ; `(titre, [nœuds])` sous-menu (vide : désactivé).
"""
from __future__ import annotations

import platform
from urllib.parse import quote

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QMenu, QMenuBar

from core.i18n import tr
from ui.atelier.commands import Command as C, Commands, KIND_ORDER

EXPORT_FORMATS = ("pes", "dst", "exp", "jef", "vp3")


def _stub(label: str, key=None, when: str = "always") -> C:
    return C("", label, key, None, when)


def _stubs(labels: list[str], when: str = "always") -> list[C]:
    return [_stub(t, None, when) for t in labels]


def _report() -> None:
    from core import updater, version
    body = tr("Version : {v}\nSystème : {s}\n\n…", v=version.current_version(), s=platform.platform())
    QDesktopServices.openUrl(QUrl(f"https://github.com/{updater.REPO}/issues/new?title=&body={quote(body)}"))


def _emoji() -> C:
    """Palette « Emoji et symboles » de macOS ; stub sans pyobjc."""
    try:
        from AppKit import NSApplication
    except ImportError:
        return _stub(tr("Emoji et symboles"))
    return C("emoji", tr("Emoji et symboles"), None, lambda: NSApplication.sharedApplication().orderFrontCharacterPalette_(None))


def _tree(cmds: Commands, win) -> list[tuple[str, list]]:
    page = cmds.page
    k = cmds.kinds

    def delete() -> None:
        pe = page.point_editor
        target = pe.target()
        if page.view.tool == "nodes" and target is not None and pe.sel:
            pe.delete_selected(page.view, target)
        else:
            page.delete_selected()

    def step(n: int) -> None:
        page.tabs.setCurrentIndex((page.tabs.currentIndex() + n) % page.tabs.count())

    def section(sid: str):
        return lambda: page.panels.inspector.open_section(sid)

    exports = [C(f"export_{f}", f"{f.upper()}…", None, lambda f=f: page.export_current(fmt=f), "hasDocument") for f in EXPORT_FORMATS]
    units = [C("unit_mm", tr("Millimètres"), None, lambda on: page.set_unit("mm"), checkable=True),
             C("unit_cm", tr("Centimètres"), None, lambda on: page.set_unit("cm"), checkable=True)]
    order = [C(f"order_{m}", tr(t), key, lambda m=m: page.panels.objects.move(m), "hasSelection")
             for m, t, key in (("last", "Broder en dernier (au-dessus)", "Ctrl+Shift+$"), ("later", "Broder plus tard", "Ctrl+$"),
                               ("earlier", "Broder plus tôt", "Ctrl+^"), ("first", "Broder en premier", "Ctrl+Shift+^"))]
    sel, doc = "hasSelection", "hasDocument"

    atelier = [C("about", tr("À propos de l'Atelier"), None, lambda: win.open_settings("about")),
               win.act_settings, win.act_check_updates, "-", win.act_quit]
    file = ["new", "open", (tr("Ouvrir l'élément récent"), []), _stub(tr("Parcourir…")), "-",
            "import", _stub(tr("Importer une image de référence…"), None, doc), "-",
            C("close", tr("Fermer"), "Ctrl+W", lambda: page.close_tab(page.tabs.currentIndex()), doc),
            "save", "save_as", "library", "-",
            (tr("Exporter"), [*exports, C("export_test", tr("Exporter une zone test…"), None, page.export_selection, sel),
                             C("export_template", tr("Gabarit à imprimer (PDF)…"), None, page.export_template, doc),
                             C("export_thread_sheet", tr("Fiche des fils (PDF)…"), None, page.export_thread_sheet, doc),
                             C("export_multi", tr("Exporter en plusieurs formats…"), None, page.export_multi, doc),
                             *_stubs(["PEC…", "PEN…", tr("Fiche de production (HTML)…")], doc)]),
            _stub(tr("Exporter des noms…")), "-",
            _stub(tr("Imprimer la fiche…"), "Ctrl+P"), "send"]
    edit = ["undo", "redo", "-", "copy", "paste",
            _stub(tr("Coller devant"), "Ctrl+F"), _stub(tr("Coller derrière"), "Ctrl+B"), _stub(tr("Coller sur place"), "Ctrl+Shift+V"),
            "duplicate", C("delete", tr("Supprimer"), None, delete, "hasPointsOrSelection"), "-",
            _stub(tr("Copier les réglages de point"), None, "hasEditableStitchesTarget"),
            _stub(tr("Coller les réglages de point"), None, "hasEditableStitchesTarget"), "-",
            C("select_all", tr("Tout sélectionner"), QKeySequence.StandardKey.SelectAll, page.select_all, doc),
            C("select_none", tr("Tout désélectionner"), "Ctrl+Shift+A", page.select_none, sel),
            C("select_same", tr("Sélectionner le même type de point"), None, page.select_same_kind, sel), "-",
            (tr("Modifier les couleurs"), [_stub(tr("Redéfinir les couleurs de l'illustration…"))]), "-",
            C("shortcuts", tr("Raccourcis clavier…"), "Ctrl+/", win.show_shortcuts_help),
            (tr("Remplir"), []), _stub(tr("Démarrer Dictée…")), _emoji()]
    path = ["Décalage du tracé…", "Ajouter un contour", "Supprimer le contour", "Vectoriser le contour", "Réduire à la largeur du satin",
            "Annuler le tracé transparent", "Simplifier…", "Arrondir les angles…", "Inverser le sens", "Nettoyer…"]
    pathfinder = ["Diviser", "Détourage", "Fusion", "Recadrer", "Contour", "Soustraction arrière"]
    distort = ["Distorsion manuelle…", "Contraction et dilatation…", "Hérissement…", "Transformation…", "Tremblement…", "Torsion…",
               "Zigzag…"]
    obj = [(tr("Type de point"), [*(k[x] for x in KIND_ORDER), *_stubs([tr("Couching"), tr("Points manuels"),
                                                                       tr("Ne pas broder")], sel)]),
           _stub(tr("Répéter la transformation"), None, "hasLastTransform"), "-",      # Ctrl+D : pris par « Dupliquer » (vue)
           "rotate_tool", "rotate_angle", "mirror_h", "mirror_v", "rotate_left", "rotate_right", "center",
           _stub(tr("Ajuster au cadre"), None, sel), "-",
           C("lock", tr("Verrouiller"), "Ctrl+é", page.lock_selection, sel),
           C("unlock_all", tr("Tout déverrouiller"), None, page.unlock_all, "hasLockedObjects"),
           C("hide", tr("Masquer"), 'Ctrl+"', page.hide_selection, sel),
           C("show_all", tr("Tout afficher"), None, page.show_all, "hasHiddenObjects"), "-",
           C("nodes", tr("Modifier les points"), None, lambda: page.choose_tool("nodes"), "hasEditableStitchesTarget"),
           _stub(tr("Annuler les retouches de points"), None, "hasEditedStitches"),
           _stub(tr("Diviser en colonnes"), None, "hasSatinSelection"),
           _stub(tr("Séparer l'appliqué"), None, "hasAppliqueSelection"),
           (tr("Broder ensemble les étapes d'appliqué"),
            _stubs([tr("Tout le tissu d'un coup"), tr("Pièce par pièce")], "hasAppliqueSelection")),
           _stub(tr("Créer un motif…")), _stub(tr("Échantillons d'essai…")), "-",
           (tr("Tracé"), _stubs([tr(t) for t in path], "hasSelectedPath")),
           (tr("Pathfinder"), [*(f"pf_{op}" for op in ("unite", "subtract", "intersect", "exclude")), *_stubs([tr(t) for t in pathfinder], "hasMultipleSelection"), "-",
                               _stub(tr("Répéter Pathfinder"), "Ctrl+Shift+'", "hasLastPathfinder")]),
           (tr("Distorsion et transformation"), [*_stubs([tr(t) for t in distort], sel), "-",
                                                 _stub(tr("Supprimer l'effet"), None, "hasEffectOnSelection")]), "-",
           _stub(tr("Grouper"), "Ctrl+G", "hasMultipleSelection"), _stub(tr("Dégrouper"), "Ctrl+Shift+G", "hasGroupSelection"),
           (tr("Ordre de broderie"), [*order, "-", C("regroup", tr("Grouper les couleurs"), None, page.regroup_colors, doc)]),
           (tr("Trajet du fil"), _stubs([tr("Faire suivre le tracé au fil"), tr("Modifier le trajet du fil comme tracé"),
                                         tr("Effacer le trajet du fil")])), "-",
           _stub(tr("Simplifier le dessin…"), None, doc), _stub(tr("Corriger les problèmes"), None, "hasIssues")]
    text = ["lettering", _stub(tr("Texte curviligne"), None, "hasSelectedText"), "-",
            (tr("Changer la casse"), _stubs([tr("MAJUSCULES"), tr("minuscules"), tr("Majuscule En Début De Mot"), tr("Tel que saisi")],
                                            "hasSelectedText")),
            (tr("Aligner"), _stubs([tr("Gauche"), tr("Centre"), tr("Droite")], "hasSelectedText")), "-",
            _stub(tr("Vectoriser"), "Ctrl+Shift+O", "hasSelectedText"), _stub(tr("Convertir en texte"))]
    view = [win.act_zoom_in, win.act_zoom_out, C("fit", tr("Ajuster à la fenêtre"), "Ctrl+à", page.fit, doc),
            _stub(tr("Taille réelle"), "Ctrl+&"), "-",
            "view_shapes", "view_thread", "view_lines", _stub(tr("Règles"), "Ctrl+R"), _stub(tr("Repères")), _stub(tr("Verrouiller les repères")),
            C("grid", tr("Grille"), "Ctrl+ù", lambda on: page.set_pref("grid", on), checkable=True),
            _stub(tr("Repères commentés"), "Ctrl+U"), _stub(tr("Direction des points modifiable")),
            _stub(tr("Connexions modifiables")),
            (tr("Unités"), [*units, *_stubs([tr("Pouces"), tr("Points"), tr("Pixels")])]), "-",
            "taskbar", "needles",
            C("jumps", tr("Points sautés"), None, lambda on: page.set_pref("jumps", on), checkable=True),
            C("density", tr("Carte de densité"), None, lambda on: page.set_pref("density", on), checkable=True),
            _stub(tr("Ordre de broderie")), "hints", "-",
            "play", "prev_stop", "next_stop"]
    window = [C("dock", tr("Placer dans le Dock"), "Ctrl+M", win.showMinimized),
              C("zoom_window", tr("Réduire/agrandir"), None, lambda: win.showNormal() if win.isMaximized() else win.showMaximized()),
              C("fullscreen", tr("Passer en mode plein écran"), "Meta+Ctrl+F",
                lambda: win.showNormal() if win.isFullScreen() else win.showFullScreen()), "-",
              _stub(tr("Dock gauche")), _stub(tr("Panneaux")), _stub(tr("Réduire les panneaux en icônes")),
              C("reset_panels", tr("Réinitialiser les panneaux"), None, lambda: page.panels.reset_panels()), _stub(tr("Demander à l'agent…"), "Ctrl+K"), "-",
              C("next_doc", tr("Document suivant"), None, lambda: step(1), "hasMultipleDocuments"),
              C("prev_doc", tr("Document précédent"), None, lambda: step(-1), "hasMultipleDocuments"), "-",
              C("layers", tr("Calques"), None, lambda: page.panels.show_index(0)),
              C("sequence", tr("Séquence"), None, lambda: page.panels.show_index(1)),
              C("sec_points", tr("Point"), None, section("points")),
              C("sec_transform", tr("Transformation"), None, section("transform")),
              C("sec_threads", tr("Fils"), None, section("threads")),
              C("sec_document", tr("Document"), None, section("document")),
              *_stubs([tr("Problèmes"), tr("Lettrage"), tr("Agent")]), "-",
              C("front", tr("Tout ramener au premier plan"), None, lambda: (win.showNormal(), win.raise_(), win.activateWindow()))]
    help_ = [C("onboarding", tr("Prise en main"), None, win.wizard_requested.emit), _stub(tr("Glossaire des outils")),
             _stub(tr("Contacter le support…")), C("report", tr("Signaler un problème…"), None, _report)]
    return [(tr("Atelier"), atelier), (tr("Fichier"), file), (tr("Édition"), edit), (tr("Objet"), obj), (tr("Texte"), text),
            (tr("Présentation"), view), (tr("Fenêtre"), window), (tr("Aide"), help_)]


def _resolve(nodes: list, cmds: Commands) -> list:
    """Nœuds -> "-", `QAction` (créées une seule fois) ou (titre, nœuds) : plusieurs barres partagent les mêmes actions."""
    return [(n[0], _resolve(n[1], cmds)) if isinstance(n, tuple) else
            n if isinstance(n, QAction) or n == "-" else cmds[n] if isinstance(n, str) else cmds.add(n) for n in nodes]


def _fill(menu: QMenu, nodes: list) -> None:
    for n in nodes:
        if n == "-":
            menu.addSeparator()
        elif isinstance(n, tuple):
            sub = menu.addMenu(n[0])
            _fill(sub, n[1])
            sub.menuAction().setEnabled(bool(n[1]))             # sous-menu sans contenu (stub) : désactivé
        else:
            menu.addAction(n)


def build(menubar: QMenuBar, cmds: Commands, win, head: bool = True) -> list[QMenu]:
    """Remplit n'importe quelle barre de menus (globale, intégrée à la page) avec les mêmes `QAction` ; chaque menu
    resynchronise les commandes avant de s'ouvrir (presse-papiers, historique). `head=False` : sans le menu « Atelier »."""
    if cmds.tree is None:
        cmds.tree = _resolve(_tree(cmds, win), cmds)
    menus = []
    for title, nodes in cmds.tree[0 if head else 1:]:
        m = menubar.addMenu(title)
        _fill(m, nodes)
        m.aboutToShow.connect(cmds.sync)
        menus.append(m)
    return menus
