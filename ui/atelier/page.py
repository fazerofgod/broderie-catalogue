"""Page « Atelier » : onglets de modèles, règles, vue, zoom et logique d'édition (les panneaux de droite sont dans panels.py)."""
from __future__ import annotations

import contextlib
import itertools
import os
import re
import time
import uuid
import weakref
from copy import deepcopy
from contextlib import contextmanager, nullcontext
from dataclasses import replace

import pyembroidery as pe
from PIL import Image, UnidentifiedImageError
from PySide6.QtCore import QEvent, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPixmapCache, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QAbstractSpinBox, QApplication, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QTextEdit, QVBoxLayout, QWidget)

from core import hoops
from core.atelier import colors, docfile, io, pathfinder, scale, shapes, transform, zigzag
from core.atelier import history as hist
from core.atelier.digitize import DigitizeParams, LetteringSource, PathSource, VectorSource, stitch_path
from core.atelier.document import AtelierDoc, GRAY, DocSettings, Page, StitchObject, adopt_pileup, cached_pileup, flatten, metrics, new_doc, set_thread
from core.exporter import unique_name
from core.formats.registry import EXTENSIONS, machine_format
from core.i18n import tr
from ui import dialogs
from ui.atelier import export, library, perf
from ui.atelier.actions import ActionBar
from ui.atelier.commands import VIEW_MODES, Commands
from ui.atelier.hint import HintBanner
from ui.atelier import panels as panels_mod
from ui.atelier.panels import AtelierPanels
from ui.atelier.point_editor import PointEditor
from ui.atelier.rulers import THICK, Ruler
from ui.atelier import template_pdf, thread_sheet
from ui.atelier.sections import ThreadsSection, block_counts, default_brand_of, kind_of, sequence_rows, stitch_count
from ui.atelier.import_dialog import IMAGE_EXTS, ImportDialog, default_name
from ui.atelier.lettering_dialog import LetteringDialog
from ui.atelier.multi_export import MultiExportDialog
from ui.widgets import motif_drag
from ui.atelier.scene import SIDES, AtelierView
from ui.atelier.shapebar import ShapeBar, SizeDialog
from ui.atelier.statusbar import StatusBar
from ui.atelier.tabs import ModelTabBar
from ui.atelier.taskbar import TaskBar
from ui.atelier.timeline import TimelineBar
from ui.atelier.toolbar import LETTERING, ToolBar, tool_specs
from ui.theme import tokens as tk

DEFAULT_HOOP = (200.0, 200.0)
MIN_SHAPE_MM = 0.5                  # une forme plus petite ne se brode pas : le tracé est ignoré
PASTE_OFFSET = 50.0                 # 5 mm, en 0,1 mm
DUPLICATE_OFFSET = 30.0             # 3 mm
SEL_DELAY_MS = 30                   # regroupe les mises à jour de sélection pendant un glissé
FRAME_MARGIN = 20.0                 # 2 mm : marge de « Ajuster au cadre »
PIXMAP_CACHE_KB = 256 * 1024        # cache de rendu des objets (DeviceCoordinateCache) : 10 Mo par défaut = tout repeint dès ~3 gros objets


def _file_msg(exc: Exception) -> str:
    """Message d'erreur de fichier : début (source française) traduit, détail technique après « : » laissé tel quel."""
    if not isinstance(exc, docfile.DocFileError):
        return str(exc)
    head, sep, tail = str(exc).partition(" : ")
    return tr(head) + sep + tail


RESTITCH = ("fabric", "overlaps", "connect_mm", "min_stitch_mm", "over_sewn")      # réglages du document qui changent les points générés (« hat » ne change que l'ordre)
PREFS = {"wheel": ("atelier_wheel", "zoom"), "unit": ("atelier_unit", "mm"), "grid": ("atelier_show_grid", True),
         "jumps": ("atelier_show_jumps", False), "needles": ("atelier_show_needles", False), "density": ("atelier_show_density", False),
         "view_mode": ("atelier_view_mode", "lines"), "hints": ("atelier_hints", True),
         "panel_strip": ("atelier_panel_strip", False), "hint_selection": ("atelier_hint_selection", True),
         "sections": ("atelier_sections", {}), "taskbar": ("atelier_taskbar", {}), "origin": ("atelier_origin", 4),
         "shape_count": ("atelier_shape_count", 5), "shape_inner": ("atelier_shape_inner", 0.5)}   # nom -> (clé de réglage, défaut)
TEXT_WIDGETS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
clipboard: list[StitchObject] = []   # presse-papiers de l'Atelier, partagé entre les modèles


def _ref(objs, frac: tuple[float, float]) -> tuple[float, float]:
    """Point de la boîte englobante de `objs` (objet ou liste) à la fraction `frac` (0 = gauche/haut, 1 = droite/bas)."""
    x0, y0, x1, y1 = transform.union_bounds(objs if isinstance(objs, list) else [objs])
    return x0 + frac[0] * (x1 - x0), y0 + frac[1] * (y1 - y0)


def default_hoop(w_mm: float, h_mm: float) -> tuple[float, float]:
    """Plus petit cerceau possédé qui contient le dessin, sinon le plus grand du catalogue, sinon 200 × 200."""
    fit = hoops.fits(w_mm, h_mm)
    if fit is not None:
        h = fit.hoop
        return (h.height_mm, h.width_mm) if fit.rotated else (h.width_mm, h.height_mm)
    cat = hoops.catalogue()
    if cat:
        h = max((i.hoop for i in cat), key=lambda x: x.area)
        return (h.width_mm, h.height_mm)
    return DEFAULT_HOOP


class AtelierPage(QWidget):
    changed = Signal()                  # contenu du document (objets, pages, cadre, titre)
    status_changed = Signal(str)
    message = Signal(str)               # texte bref pour le toast de la fenêtre
    settings_requested = Signal()       # ouvrir les Réglages de l'application (format machine)
    _last_rgb: int | None = None        # dernier fil appliqué ou créé : celui des formes tracées sans sélection
    send_requested = Signal(list)       # ids de motifs de la bibliothèque à envoyer (la fenêtre ouvre le dialogue d'envoi)
    motifs_dropped = Signal(list)       # ids de motifs glissés sur la page (la fenêtre les ouvre, un onglet par motif)

    def __init__(self, parent=None, ctx=None) -> None:
        super().__init__(parent)
        self.ctx = ctx                  # contexte de l'application (workers, réglages, bibliothèque) ; None hors fenêtre
        from core.atelier.digitize import assemble      # repli sur le moteur interne : signalé (émis depuis le fil de calcul)
        ref = weakref.ref(self)

        def fallback(err: str) -> None:
            page = ref()
            with contextlib.suppress(RuntimeError):     # page détruite entre-temps
                if page is not None:
                    page.message.emit(tr("ZigZag a échoué ({error}) : points calculés par le moteur interne, "
                                         "le rendu peut différer.", error=err[:120]))
        assemble.on_fallback = fallback
        self.docs: list[AtelierDoc] = []
        self.histories: dict[int, hist.History] = {}      # un historique par modèle (clé : id du document)
        self._edit_depth = 0
        self._computing = False         # un recalcul en arrière-plan est en cours (un seul à la fois)
        self.prefs = {n: ctx.settings.get(k, d) if ctx is not None else d for n, (k, d) in PREFS.items()}
        if self.prefs["unit"] not in ("mm", "cm") or self.prefs["wheel"] not in ("zoom", "scroll"):
            self.prefs.update(unit="mm", wheel="zoom")
        for n in ("grid", "jumps", "needles", "density", "hints", "panel_strip", "hint_selection"):
            self.prefs[n] = bool(self.prefs[n])
        if ctx is not None and ctx.settings.get("atelier_view_mode", None) is None and ctx.settings.get("atelier_show_shapes", False):
            self.prefs["view_mode"] = "shapes"                  # migration : l'ancienne bascule « Formes » (le fil n'a jamais été mémorisé)
        if self.prefs["view_mode"] not in VIEW_MODES:
            self.prefs["view_mode"] = "lines"
        if self.prefs["origin"] not in range(9):                # point de référence de la Transformation : 0..8, 4 = centre
            self.prefs["origin"] = 4
        for n in ("sections", "taskbar"):
            self.prefs[n] = dict(self.prefs[n]) if isinstance(self.prefs[n], dict) else {}
        self.unit = self.prefs["unit"]
        self.last_metrics: dict | None = None
        self._quiet = False             # reconstruction de la vue en cours : `_changed` qui suit remet tout à jour
        QPixmapCache.setCacheLimit(max(QPixmapCache.cacheLimit(), PIXMAP_CACHE_KB))
        self._chg_timer = QTimer(self)  # regroupe la mise à jour des panneaux, métriques et barres : une par rafale de modifications
        self._chg_timer.setSingleShot(True)
        self._chg_timer.setInterval(0)
        self._chg_timer.timeout.connect(self._changed)
        self._chg_content = False
        self._sel_timer = QTimer(self)  # regroupe les changements de sélection du rectangle de sélection (un par mouvement de souris)
        self._sel_timer.setSingleShot(True)
        self._sel_timer.setInterval(SEL_DELAY_MS)
        self._sel_timer.timeout.connect(self._selection_sync)
        self._fit_on_show = True
        self.setAcceptDrops(True)       # motifs glissés depuis la bibliothèque (dropEvent)
        self.tabs = ModelTabBar()
        self.view = AtelierView()
        self.view.viewport().installEventFilter(self)  # motifs glissés sur le canevas : la scène les refuserait
        self.top_ruler, self.left_ruler = Ruler(self.view, True), Ruler(self.view, False)
        self.panels = AtelierPanels(self)
        self.cmd = Commands(self)                       # registre : les menus de la fenêtre et la barre d'actions réutilisent ces QAction
        self.actions = ActionBar(self)
        self.toolbar = ToolBar()
        self.timeline = TimelineBar(self)
        self.statusbar = StatusBar(self)
        self.hint = HintBanner(self)
        self.taskbar = TaskBar(self)
        self.shapebar = ShapeBar(self)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        corner = QWidget()
        corner.setFixedSize(THICK, THICK)
        grid.addWidget(corner, 0, 0)
        grid.addWidget(self.top_ruler, 0, 1)
        grid.addWidget(self.left_ruler, 1, 0)
        grid.addWidget(self.view, 1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QVBoxLayout()
        body.setSpacing(0)
        body.addLayout(grid, 1)
        body.addWidget(self.statusbar)                  # la lecture (timeline) est intégrée à la barre d'état
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self.toolbar)
        row.addLayout(body, 1)
        tabs_row = QHBoxLayout()
        tabs_row.setContentsMargins(12, 0, 12, 0)
        tabs_row.addWidget(self.tabs)
        lay.addLayout(tabs_row)
        lay.addLayout(row, 1)
        self.tabs.currentChanged.connect(self._activate)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.new_requested.connect(self.new_model)
        self.view.selection_changed.connect(self._selection_changed)
        self.view.doc_changed.connect(self._changed_soon)
        self.view.edit_requested.connect(self.convert_selected)
        self.view.delete_requested.connect(self.delete_selected)
        self.view.zoom_changed.connect(self.statusbar.set_zoom)
        self.view.gesture.connect(lambda on: None if on else self.flush())     # avant les barres : elles lisent la sélection finale
        self.view.gesture.connect(self.hint.set_gesture)
        self.view.gesture.connect(self.taskbar.set_gesture)
        self.view.gesture.connect(self.shapebar.set_gesture)
        self.view.modifiers_changed.connect(self.hint.refresh)
        self.view.tool_changed.connect(lambda _n: self.hint.refresh())
        self.view.view_changed.connect(self.hint.place)
        self.view.view_changed.connect(self.taskbar.place)
        self.view.view_changed.connect(self.shapebar.place)
        self.view.tool_changed.connect(lambda _n: self.shapebar.sync())
        self.view.shape_requested.connect(self.add_shape)
        self.view.shape_clicked.connect(self._shape_clicked)
        self.view.shape_count_changed.connect(lambda n: self.set_shape_pref("shape_count", n))
        self.view.edit_scope = self.edit
        self.view.duplicate_requested.connect(self.duplicate_selection)
        self.view.message.connect(self.message)
        self.view.status_text.connect(lambda t: self.status_changed.emit(t or self.status_text()))
        self.view.rotate_requested.connect(lambda a, x, y, copy: self.rotate_selection(a, (x, y), copy))
        self.view.scale_requested.connect(lambda sx, sy, x, y: self.scale_selection(sx, sy, (x, y)))
        self.view.pick_requested.connect(self.pick_attributes)
        self.view.bucket_requested.connect(self.paint_bucket)
        self.point_editor = PointEditor(self)
        self.view.node_editor = self.point_editor
        self.view.tool_changed.connect(lambda _n: self.point_editor.reset())
        self.view.selection_changed.connect(lambda: self.view.viewport().update())     # poignées de l'outil des points
        self.view.tool_changed.connect(self.toolbar.set_current)
        self.view.space_tapped.connect(self.timeline.toggle)
        self.toolbar.tool_chosen.connect(self.choose_tool)
        self.toolbar.fit_requested.connect(self.fit)
        self.toolbar.lettering_requested.connect(self.lettering_dialog)
        self.toolbar.thread_requested.connect(self._choose_thread)
        self.tool_shortcuts: dict[str, QShortcut] = {}
        for s in tool_specs():
            if s.available and s.key:
                sc = QShortcut(QKeySequence(s.key), self)
                sc.activated.connect(lambda n=s.name: self._tool_key(n))
                self.tool_shortcuts[s.name] = sc
        self.view.confirm_requested.connect(self.confirm_action)       # Entrée dans la vue : valide et revient à V
        self._apply_prefs()
        self.new_model()

    # --- API publique -------------------------------------------------------------------------------
    def install_tools(self, filter_bar) -> None:
        filter_bar.set_page_tools(self.actions.left, self.actions.right, "atelier")

    def _tool_key(self, name: str) -> None:
        """Raccourci d'outil : actif seulement sur la page affichée et hors champ de saisie."""
        if self.isVisible() and not isinstance(QApplication.focusWidget(), TEXT_WIDGETS):
            self.lettering_dialog() if name == LETTERING else self.choose_tool(name)

    def confirm_action(self) -> None:
        """Entrée / Retour : valide l'action en cours (forme, rotation, redimensionnement, points) puis revient à l'outil Sélection (V).
        Sans action en cours : retour à V. Jamais dans un champ de saisie, un bouton ou une liste (ils gardent Entrée).
        Appelée par la vue (Entrée pressée dans le canevas) : les champs reçoivent leur Entrée directement, sans passer ici."""
        fw = QApplication.focusWidget()
        if not self.isVisible() or isinstance(fw, (*TEXT_WIDGETS, QAbstractButton, QAbstractItemView, QAbstractSlider)):
            return
        self.view.confirm()
        if self.view.tool != "select":
            self.choose_tool("select")

    def choose_tool(self, name: str) -> None:
        """Outil actif de la vue (point d'entrée unique : barre d'outils, raccourcis, code)."""
        self.view.set_tool(name)

    def current_doc(self) -> AtelierDoc | None:
        i = self.tabs.currentIndex()
        return self.docs[i] if 0 <= i < len(self.docs) else None

    @property
    def doc(self) -> AtelierDoc | None:
        return self.current_doc()

    def new_model(self) -> AtelierDoc:
        used = {d.title for d in self.docs}             # plus petit numéro libre : fermer puis rouvrir ne fait pas grimper le compteur
        n = next(n for n in itertools.count(1) if tr("Sans titre {n}", n=n) not in used)
        doc = new_doc(tr("Sans titre {n}", n=n))
        doc.hoop_mm = DEFAULT_HOOP
        self._add(doc)
        return doc

    def _library_colors(self, path: str) -> dict[int, int]:
        """Couleurs du catalogue pour ce fichier : l'Atelier ouvre le motif avec les couleurs de sa vignette."""
        db = getattr(self.ctx, "db", None)
        return io.library_colors(db, path) if db is not None else {}

    # --- dépôt de motifs de la bibliothèque (grille, favoris, dossiers) : le canevas les ignore, la page les reçoit ---
    def dragEnterEvent(self, e) -> None:                                   # noqa: N802
        e.acceptProposedAction() if motif_drag.decode(e.mimeData()) else e.ignore()

    def dragMoveEvent(self, e) -> None:                                    # noqa: N802
        self.dragEnterEvent(e)

    def eventFilter(self, obj, e) -> bool:                                 # noqa: N802
        t = e.type()
        if t in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop) and motif_drag.decode(e.mimeData()):
            (self.dropEvent if t == QEvent.Type.Drop else self.dragEnterEvent)(e)
            return True
        return super().eventFilter(obj, e)

    def dropEvent(self, e) -> None:                                        # noqa: N802
        ids = motif_drag.decode(e.mimeData())
        if not ids:
            e.ignore()
            return
        e.acceptProposedAction()
        self.motifs_dropped.emit(ids)

    def open_path(self, path: str, origin: dict | None = None) -> bool:
        """Ouvre `path` dans un nouvel onglet (ou active celui qui l'a déjà) ; erreur : message, False."""
        path = os.path.abspath(path)
        for i, d in enumerate(self.docs):
            if d.path and os.path.abspath(d.path) == path:
                self.tabs.setCurrentIndex(i)
                return True
        project = path.lower().endswith(docfile.SUFFIX)
        try:
            doc = docfile.load(path) if project else io.open_path(path, self._library_colors(path))
        except (ValueError, docfile.DocFileError) as exc:
            dialogs.notify(self, tr("Ouvrir dans l'Atelier"), _file_msg(exc))
            return False
        if not project:                                 # un projet garde son cadre
            m = metrics(doc.page)
            doc.hoop_mm = default_hoop(m["width_mm"], m["height_mm"])
        doc.path, doc.origin = path, origin
        lone = self.docs[0] if len(self.docs) == 1 else None
        self._add(doc)
        if lone is not None and lone.is_empty() and not lone.dirty:         # modèle vierge intact : remplacé
            self.close_tab(0, force=True)
        return True

    def open_dialog(self) -> None:
        exts = " ".join([*(f"*.{e}" for e in EXTENSIONS), f"*{docfile.SUFFIX}"])
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Ouvrir un fichier de broderie"), os.path.expanduser("~"),
                                                tr("Broderies et modèles Atelier") + f" ({exts})")
        for p in paths:
            self.open_path(p)

    # --- enregistrement du modèle (.atelier) --------------------------------------------------------
    def save_project(self, path: str | None = None, ask: bool = False) -> bool:
        """Enregistre le modèle en .atelier : dans son fichier s'il en a un (sauf `ask`), sinon `path` ou un choix de l'utilisateur."""
        doc = self.doc
        if doc is None:
            return False
        if doc.origin:                                  # copie du cache NAS : jamais écrite à côté, seulement la bibliothèque
            self.save_library()
            return False
        own = bool(doc.path and doc.path.lower().endswith(docfile.SUFFIX))
        if path is None and own and not ask:
            path = doc.path
        if path is None:
            folder = os.path.dirname(doc.path) if own else ((library.save_dir(self.ctx) if self.ctx is not None else "") or os.path.expanduser("~"))
            path, _ = QFileDialog.getSaveFileName(self, tr("Enregistrer le modèle"), os.path.join(folder, doc.title + docfile.SUFFIX),
                                                  tr("Modèles Atelier") + f" (*{docfile.SUFFIX})")
            if not path:
                return False
        if not path.lower().endswith(docfile.SUFFIX):
            path += docfile.SUFFIX
        try:
            docfile.save(doc, path)
        except (docfile.DocFileError, OSError) as exc:
            dialogs.notify(self, tr("Enregistrer le modèle"), _file_msg(exc))
            return False
        doc.path, doc.dirty = path, False
        self.history(doc).mark_saved()
        doc.title = os.path.splitext(os.path.basename(path))[0]
        self._changed(content=False)
        self.message.emit(tr("Enregistré : {name}", name=os.path.basename(path)))
        return True

    def save_project_as(self) -> bool:
        return self.save_project(ask=True)

    # --- import et numérisation ---------------------------------------------------------------------
    def import_dialog(self) -> None:
        exts = " ".join(f"*.{e}" for e in (*IMAGE_EXTS, "svg"))
        path, _ = QFileDialog.getOpenFileName(self, tr("Importer une image ou un SVG"), os.path.expanduser("~"),
                                              tr("Images et vectoriel") + f" ({exts})")
        if path:
            self.import_path(path)

    def _open_digitizer(self, path: str, params, apply, on_accept) -> ImportDialog | None:
        if self.ctx is None:
            return None
        try:
            dlg = ImportDialog(self.ctx.runner, path, params, apply, self, self.stitch_opts())
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            dialogs.notify(self, tr("Importer"), tr("Image illisible. Essayez un autre fichier (PNG, JPEG). ({err})", err=str(exc)))
            return None
        dlg.accepted.connect(lambda: on_accept(dlg.result_pair))
        dlg.open()
        return dlg

    def import_path(self, path: str) -> ImportDialog | None:
        return self._open_digitizer(path, None, False, lambda pair: self._imported(path, pair))

    def _imported(self, path: str, pair) -> None:
        src, pat = pair
        if self.doc is None:
            self.new_model()
        obj = StitchObject(pat, default_name(path), source=src)
        with self.edit(tr("Importer")):
            self.doc.page.objects.append(obj)
        self.doc.dirty = True
        self._reload()
        self.select([obj])
        self.fit()

    def convert_selected(self):
        """« Convert » / double-clic : rouvre la numérisation ou le lettrage de l'objet sélectionné."""
        sel = self.selected()
        if len(sel) != 1 or not isinstance(sel[0].source, (VectorSource, LetteringSource)):
            return None
        obj = sel[0]
        if isinstance(obj.source, LetteringSource):
            return self._open_lettering(obj.source, True, lambda pair: self._converted(self.doc, obj, pair))
        if not os.path.isfile(obj.source.image_path):
            dialogs.notify(self, tr("Convertir"), tr("L'image d'origine est introuvable : {path}", path=obj.source.image_path))
            return None
        return self._open_digitizer(obj.source.image_path, obj.source.params, True,
                                    lambda pair: self._converted(self.doc, obj, pair))

    # --- lettrage -----------------------------------------------------------------------------------
    def lettering_dialog(self) -> LetteringDialog | None:
        return self._open_lettering(None, False, self._lettered)

    def _open_lettering(self, source, apply, on_accept) -> LetteringDialog | None:
        if self.ctx is None:
            return None
        dlg = LetteringDialog(self.ctx.runner, source, apply, self, self.stitch_opts())
        dlg.accepted.connect(lambda: on_accept(dlg.result_pair))
        dlg.open()
        return dlg

    def _lettered(self, pair) -> None:
        src, pat = pair
        if self.doc is None:
            self.new_model()
        obj = StitchObject(pat, src.text.split("\n")[0][:30], source=src)
        with self.edit(tr("Lettrage")):
            self.doc.page.objects.append(obj)
        self.doc.dirty = True
        self._reload()
        self.select([obj])
        self.fit()

    def _converted(self, doc, obj: StitchObject, pair) -> None:
        if obj not in doc.page.objects:
            return
        was, now = obj.source, pair[0]
        with self.edit(tr("Convertir")) if doc is self.doc else nullcontext():
            obj.source, obj.pattern = now, pair[1]
            obj.base = None
            if isinstance(now, LetteringSource):                # l'échelle suit la taille choisie dans la fenêtre
                obj.scale *= now.height_mm / was.height_mm
            else:
                obj.scale *= now.params.width_mm / was.params.width_mm
        doc.dirty = True
        if doc is self.doc:
            self.touch(obj)

    # --- bibliothèque -------------------------------------------------------------------------------
    def save_library(self) -> None:
        doc = self.doc
        if doc is None or self.ctx is None:
            return
        dlg = library.SaveDialog(doc.title, self)
        dlg.accepted.connect(lambda: library.save_to_library(
            self.ctx, doc, dlg.name_edit.text(), library.parse_tags(dlg.tags_edit.text()), self, self.message.emit)
            and self._changed(content=False))
        dlg.open()

    def set_tokens(self, t: tk.Tokens) -> None:
        self.view.set_tokens(t)
        self.panels.set_tokens(t)
        self.toolbar.set_tokens(t)
        self.timeline.set_tokens(t)
        self.statusbar.set_tokens(t)
        self.taskbar.set_tokens(t)
        self.shapebar.set_tokens(t)

    # --- onglets ------------------------------------------------------------------------------------
    def _add(self, doc: AtelierDoc) -> None:
        self.docs.append(doc)
        self.tabs.add_doc(doc)
        self.tabs.set_title(len(self.docs) - 1, doc)

    def _activate(self, i: int) -> None:
        if not 0 <= i < len(self.docs):
            return
        self.view.set_doc(self.docs[i])
        self._fit_on_show = not self.isVisible()
        self._changed()

    def close_tab(self, i: int, force: bool = False) -> bool:
        """Ferme l'onglet ; modèle modifié : Enregistrer / Ne pas enregistrer / Annuler (annuler l'export annule la fermeture)."""
        if not 0 <= i < len(self.docs):
            return False
        if not force and not self._confirm_close(i):
            return False
        self.histories.pop(id(self.docs.pop(i)), None)
        self.tabs.removeTab(i)
        if not self.docs:
            self.view.set_doc(None)
            self.new_model()
        return True

    def _confirm_close(self, i: int) -> bool:
        """Modèle modifié : Enregistrer / Ne pas enregistrer / Annuler. False = fermeture annulée."""
        doc = self.docs[i]
        if not doc.dirty or doc.is_empty():
            return True
        self.tabs.setCurrentIndex(i)
        ans = dialogs.ask_save(self, tr("Fermer le modèle"),
                               tr("Le modèle « {title} » a des modifications non enregistrées.", title=doc.title),
                               tr("Enregistrer"), tr("Ne pas enregistrer"))
        return ans == "discard" or (ans == "save" and self.export_current(all_pages=True))

    def confirm_close_all(self) -> bool:
        """Quitter : même question que la fermeture d'onglet, pour chaque modèle modifié ; False dès un Annuler."""
        return all(self._confirm_close(i) for i in range(len(self.docs)))

    # --- état partagé avec les panneaux ---------------------------------------------------------------
    def selected(self) -> list[StitchObject]:
        return self.view.selected_objects()

    def select(self, objs: list[StitchObject]) -> None:
        self.view.select_objects(objs)

    def status_text(self) -> str:
        doc = self.doc
        self.last_metrics = None
        if doc is None:
            return ""
        m = self.last_metrics = metrics(doc.page, doc.settings.hat)
        return tr("Cadre : {w} × {h} mm · {n} points · {c} couleurs · {cc} changements · {t} coupes · {dw} × {dh} mm",
                  w=f"{doc.hoop_mm[0]:g}", h=f"{doc.hoop_mm[1]:g}", n=m["stitches"], c=m["colors"],
                  cc=m["color_changes"], t=m["trims"], dw=f"{m['width_mm']:.1f}", dh=f"{m['height_mm']:.1f}")

    def _changed(self, content: bool = True) -> None:
        """Le document a changé : titres d'onglets, panneaux, barre d'outils, statut. `content` faux (export, enregistrement) :
        seul l'état « modifié » a changé, la simulation en cours continue."""
        for i, d in enumerate(self.docs):
            self.tabs.set_title(i, d)
        self._chg_timer.stop()                          # une mise à jour différée (_changed_soon) devient inutile
        self._update_all(content or self._chg_content)
        self._chg_content = False

    def _changed_soon(self) -> None:
        """Comme `_changed` mais regroupé au tour de boucle suivant (gestes qui peuvent se répéter vite : déplacement, flèches)."""
        self._chg_content = True
        for i, d in enumerate(self.docs):
            self.tabs.set_title(i, d)
        self._chg_timer.start()

    def _update_all(self, content: bool) -> None:
        with perf.action("_changed", self.doc):
            with perf.step("metrics"):
                text = self.status_text()               # métriques calculées une seule fois, réutilisées par la séquence et la barre de temps
            with perf.step("panels.refresh"):
                self.panels.refresh(self.last_metrics)
            with perf.step("statusbar"):
                self.statusbar.set_metrics(self.last_metrics)
                self.statusbar.refresh_problems()
            if content:
                with perf.step("timeline"):
                    self.timeline.refresh(self.last_metrics)
            self.actions.sync()
            self._sync_count()
            self.hint.refresh()
            self.taskbar.sync()
            self.shapebar.sync()
            self.status_changed.emit(text)
            self.changed.emit()

    def _selection_changed(self) -> None:
        if self._quiet:
            return
        if self.view.dragging:                          # rectangle de sélection : un changement par mouvement de souris
            self._sel_timer.start()
            return
        self._selection_sync()

    def _selection_sync(self) -> None:
        self._sel_timer.stop()
        self.panels.sync_selection()
        self.actions.sync()
        self._sync_count()
        self.hint.refresh()
        self.taskbar.sync()
        self.shapebar.sync()

    def flush(self) -> None:
        """Applique tout de suite la mise à jour de sélection en attente (fin du geste ; tests)."""
        if self._sel_timer.isActive():
            self._selection_sync()
        if self._chg_timer.isActive():
            self._changed()

    def _choose_thread(self, chip=None) -> None:
        """Pastille de fil (barre gauche ou barre contextuelle) : change la couleur de tous les blocs de la sélection."""
        sel = self.selected()
        chip = chip or self.toolbar.thread_chip
        if not sel or not chip.rgbs:
            self.message.emit(tr("Sélectionnez des calques pour définir la couleur de leur fil"))
            return
        new = panels_mod.choose_color(chip, chip.rgbs[0])
        if new is not None:
            self._paint_threads(sel, new)

    def _paint_threads(self, objs: list[StitchObject], rgb: int) -> None:
        """Tous les blocs des objets prennent le fil `rgb` (une seule entrée d'historique)."""
        with self.edit(tr("Couleur")):
            for o in objs:
                for b, (_rgb, n) in enumerate(block_counts(o)):
                    if n:
                        self.change_color(o, b, rgb)

    def _sync_count(self) -> None:
        """Points de la sélection, sinon de la page (barre d'outils de gauche)."""
        sel = self.selected()
        m = self.last_metrics
        n = sum(stitch_count(o) for o in sel) if sel else m["stitches"] if m else 0
        self.toolbar.set_count(n)
        self.statusbar.set_count(n)
        if sel:                                         # boîte des items : pas d'aplatissement du motif
            box = self.view.objects_rect(sel)
            self.statusbar.set_dims(box.width() / 10, box.height() / 10)
        else:
            d = m or {"width_mm": 0, "height_mm": 0}
            self.statusbar.set_dims(d["width_mm"], d["height_mm"])
        for chip in (self.toolbar.thread_chip, self.taskbar.chip):
            chip.set_threads([rgb for o in sel for rgb, n in block_counts(o) if n])

    def touch(self, obj: StitchObject | None = None) -> None:
        """Un objet a été modifié : document sale, item et cadre rouge remis à jour."""
        if self.doc is None:
            return
        self.doc.dirty = True
        with perf.action("touch", self.doc):
            if obj is not None:
                self.view.refresh_object(obj)
            self._changed()

    def _reload(self) -> None:
        self._quiet = True
        try:
            with perf.step("view.rebuild"):
                self.view.rebuild()
        finally:
            self._quiet = False
        self._selection_sync()                          # la sélection a été vidée par la reconstruction
        self._changed()

    # --- historique (annuler / rétablir) ---------------------------------------------------------------
    def history(self, doc: AtelierDoc | None = None) -> hist.History:
        """Historique du modèle (courant par défaut) ; créé à la demande, donc vide pour un modèle neuf ou ouvert."""
        doc = doc or self.doc
        return self.histories.setdefault(id(doc), hist.History(clean=not doc.dirty))

    def snapshot(self) -> hist.State:
        return hist.snapshot(self.doc)

    def push_history(self, label: str, before: hist.State) -> None:
        """Enregistre `before` (instantané pris avant la modification) comme action annulable `label`."""
        self.history().push(label, before)
        self.statusbar.say(label)
        self.cmd.sync()                                 # annuler / rétablir (menus et raccourcis) suivent l'historique

    @staticmethod
    def _signature(pages, current: int, settings: DocSettings, hoop) -> tuple:
        return ([(n, [(o.name, o.visible, o.locked, o.dx, o.dy, o.angle, o.mirror_x, o.mirror_y, o.scale, o.trim_after, o.stop_after, o.pattern.stitches,
                       [int(t.color) for t in o.pattern.threadlist]) for o in objs]) for n, objs in pages],
                current, settings, hoop)

    @contextmanager
    def edit(self, label: str):
        """Fenêtre d'édition annulable : instantané avant, une seule entrée d'historique si le document a changé après.
        Les fenêtres imbriquées sont absorbées par la plus externe."""
        doc = self.doc
        if doc is None or self._edit_depth:
            yield
            return
        before = hist.snapshot(doc)
        self._edit_depth += 1
        try:
            yield
        finally:
            self._edit_depth -= 1
            if self._signature(before.pages, before.current, before.settings, before.hoop_mm) != \
                    self._signature([(p.name, p.objects) for p in doc.pages], doc.current, doc.settings, doc.hoop_mm):
                self.history(doc).push(label, before)
                self.statusbar.say(label)

    def apply_edit(self, label: str, fn):
        """Exécute `fn()` (qui modifie le document) comme une action annulable, puis reconstruit la vue en gardant la sélection."""
        sel = self.selected()
        with perf.action(label, self.doc):
            with perf.step("mutation"), self.edit(label):
                result = fn()
            if self.doc is not None:
                self.doc.dirty = True
            with perf.step("reload"):
                self._reload()
            self.select([o for o in sel if any(o is x for x in self.doc.page.objects)] if self.doc else [])
        return result

    def undo(self) -> bool:
        return self._step(True)

    def redo(self) -> bool:
        return self._step(False)

    def _step(self, undo: bool) -> bool:
        with perf.action("undo" if undo else "redo", self.doc):
            return self._step_now(undo)

    def _step_now(self, undo: bool) -> bool:
        doc = self.doc
        if doc is None:
            return False
        self.view._cancel_rotation()                    # un geste en cours est abandonné (l'aperçu ne survivrait pas au rechargement)
        h = self.history(doc)
        state = h.undo(hist.snapshot(doc)) if undo else h.redo(hist.snapshot(doc))
        if state is None:
            return False
        label = h.redo_label() if undo else h.undo_label()
        objs, page_i = doc.page.objects, doc.current
        sel = self.selected()
        rank = [i for i, x in enumerate(objs) if any(x is o for o in sel)]      # restore() recopie les objets : retrouvés par rang
        hist.restore(doc, state)
        doc.dirty = not h.is_saved()
        self.point_editor.reset()
        self._reload()
        if doc.current == page_i:                       # sélection retrouvée par rang dans la page
            now = doc.page.objects
            self.select([now[i] for i in rank if i < len(now)])
        self.statusbar.say(tr("Action annulée.") if undo else tr("Action rétablie."))
        self.message.emit((tr("Annulé : {label}", label=label) if undo else tr("Rétabli : {label}", label=label)))
        return True

    # --- édition ------------------------------------------------------------------------------------
    def stitch_opts(self) -> dict | None:
        """Réglages du document transmis à la génération de points (digitize.stitch)."""
        s = self.doc.settings if self.doc is not None else None
        return None if s is None else {"fabric": s.fabric, "hat": s.hat, "overlaps": s.overlaps, "connect_mm": s.connect_mm,
                              "min_stitch_mm": s.min_stitch_mm, "over_sewn": s.over_sewn}

    def _touched(self, objs: list[StitchObject]) -> None:
        """Plusieurs objets modifiés d'un coup : items et cadres rouges, une seule mise à jour des panneaux."""
        if self.doc is None:
            return
        self.doc.dirty = True
        with perf.action("touched", self.doc):
            for o in objs:
                self.view.refresh_object(o)
            self._changed()

    def set_doc_setting(self, name: str, value) -> None:
        """Réglage du modèle (DocSettings) annulable ; fabric, overlaps et connect_mm régénèrent les objets vectoriels et lettrages
        (tout ou rien : un échec rétablit le modèle), hat ne change que l'ordre de couture, cloth que l'aperçu."""
        doc = self.doc
        if doc is None or not hasattr(doc.settings, name) or getattr(doc.settings, name) == value:
            return
        objs = [o for p in doc.pages for o in p.objects if isinstance(o.source, (VectorSource, LetteringSource, PathSource))] if name in RESTITCH else []
        if objs and not zigzag.available():
            self.message.emit(tr("Réglage non appliqué : ce calcul n'est pas disponible pour le moment. Réessayez après avoir relancé l'application."))
            return
        opts = {**self.stitch_opts(), name: value, "strict": True}       # pas de repli silencieux sur le moteur interne

        def work(copies: list[StitchObject]) -> None:
            for c in copies:
                try:
                    scale.restitch(c, opts)
                except Exception as exc:  # noqa: BLE001 - tout ou rien : le document n'a pas été touché
                    raise RuntimeError(tr("Réglage non appliqué : « {name} » n'a pas pu être régénéré ({err})", name=c.name, err=exc)) from exc

        def before() -> None:
            setattr(doc.settings, name, value)
        if objs:
            self.recompute(tr("Réglage du modèle"), objs, work, before)
        else:
            self.apply_edit(tr("Réglage du modèle"), before)

    def _run_bg(self, fn, on_result, on_error) -> None:
        """`fn()` (calcul pur : ni Qt ni document) dans `ctx.runner` (clé « atelier-restitch » : un résultat périmé est ignoré) puis
        `on_result(valeur)` ou `on_error(texte)` dans l'interface, avec « Calcul… » dans la barre d'état. Sans runner : synchrone."""
        if self.ctx is None:
            try:
                value = fn()
            except Exception as exc:  # noqa: BLE001 - même sortie que le chemin asynchrone
                return on_error(str(exc))
            return on_result(value)
        self.statusbar.set_busy(True)
        self._computing = True

        def end(cb):
            def call(v) -> None:
                self._computing = False
                self.statusbar.set_busy(False)
                cb(v)
            return call
        if self.ctx.runner.submit(lambda _c: fn(), key="atelier-restitch", on_result=end(on_result), on_error=end(on_error)) is None:
            end(on_error)(tr("Calcul impossible : l'application se ferme"))      # runner arrêté

    def recompute(self, label: str, objs: list[StitchObject], work, before=None, after=None) -> None:
        """Régénère des objets en arrière-plan. `work(copies)` modifie des COPIES (jamais le document) et renvoie une erreur (texte
        ou None) par copie, ou lève pour tout annuler. Au résultat : `before()` puis adoption des copies réussies dont l'objet existe
        encore, puis `after()`, en UNE entrée d'historique ; une erreur laisse le document intact. Les fils actuels de l'objet sont gardés."""
        doc = self.doc
        if self._computing:                 # un seul calcul à la fois : rien n'est jeté, le contrôle reprend sa valeur
            self.message.emit(tr("Calcul en cours…"))
            return self.panels.refresh()
        d0 = [(o.dx, o.dy) for o in objs]
        copies = [o.clone() for o in objs]

        def done(errs: list) -> None:
            here = [any(o is x for pg in doc.pages for x in pg.objects) for o in objs] if self.doc is doc else []
            if not all(h or e for h, e in zip(here, errs)) or self.doc is not doc:       # tout ou rien : document, onglet ou objet changé
                return self.message.emit(tr("Le motif a changé pendant le calcul : relancez-le."))
            live = [(o, c, p) for o, c, p, e in zip(objs, copies, d0, errs) if e is None]

            def apply() -> None:
                if before:
                    before()
                for o, c, (x, y) in live:
                    threads = [t.color for t in o.pattern.threadlist]         # fils modifiés pendant le calcul
                    o.pattern, o.source, o.scale, o.base = c.pattern, c.source, c.scale, c.base
                    adopt_pileup(c, o)                                    # densité déjà calculée en arrière-plan : pas de recalcul dans l'interface
                    scale._keep_colors(o, threads)
                    o.dx, o.dy = o.dx + c.dx - x, o.dy + c.dy - y         # déplacement du calcul seulement : un geste entre-temps est gardé
                if after:
                    after()
            self.apply_edit(label, apply)
            for e in errs:
                if e:
                    self.message.emit(e)
        def run() -> list:
            t0 = time.perf_counter()
            errs = work(copies) or [None] * len(copies)
            perf.add("recompute.work_bg", (time.perf_counter() - t0) * 1000)
            for c, e in zip(copies, errs):
                if e is None:
                    try:
                        cached_pileup(c)                    # amorce le cache de densité (calcul lourd) hors du fil de l'interface
                    except Exception:  # noqa: BLE001 - simple optimisation : le panneau recalculera
                        pass
            perf.add("recompute.pileup_bg", (time.perf_counter() - t0) * 1000)
            return errs

        def on_done(errs: list) -> None:
            with perf.action("recompute.on_result", self.doc):
                done(errs)
        self._run_bg(run, on_done, self.message.emit)

    def reorder(self, objs: list[StitchObject]) -> None:
        with self.edit(tr("Ordre des objets")):
            self.doc.page.objects[:] = objs
        for z, o in enumerate(objs):
            if (it := self.view.item_for(o)) is not None:
                it.setZValue(z)
        self.doc.dirty = True
        self.status_changed.emit(self.status_text())
        for i, d in enumerate(self.docs):
            self.tabs.set_title(i, d)
        self.panels.refresh()

    def delete_selected(self) -> None:
        sel = self.selected()
        if sel and self.doc is not None:
            with self.edit(tr("Suppression")):
                self.doc.page.objects[:] = [o for o in self.doc.page.objects if not any(o is s for s in sel)]
            self.doc.dirty = True
            self._reload()

    def change_color(self, obj: StitchObject, block: int, rgb: int | None) -> None:
        if rgb is not None:
            with self.edit(tr("Couleur")):
                set_thread(obj, block, rgb)
                if isinstance(obj.source, (LetteringSource, PathSource)):      # la fenêtre de lettrage rouverte et le prochain calcul gardent le fil
                    obj.source.rgb = rgb
            self._last_rgb = rgb
            self.touch(obj)

    def set_angle(self, deg: float) -> None:
        """Angle absolu (degrés) de l'objet sélectionné quand il est seul."""
        sel = self.selected()
        if len(sel) == 1 and not sel[0].locked:
            with self.edit(tr("Rotation")):
                sel[0].angle = deg
            self.touch(sel[0])

    def rotate_selection(self, deg: float, pivot: tuple[float, float] | None = None, copy: bool = False) -> None:
        """Fait pivoter la sélection (objets non verrouillés) de `deg` degrés, sens horaire, autour de `pivot` (son centre par défaut).
        `copy` : l'original reste en place, une copie pivotée est ajoutée (chemin de Dupliquer)."""
        objs = [o for o in self.selected() if not o.locked]
        if not objs:
            self.message.emit(tr("Sélectionnez un objet à faire pivoter"))
            return
        if copy:
            pivot = pivot or transform.center(objs)
            return self._add_clones(objs, 0.0, tr("Rotation"), lambda new: transform.rotate(new, deg, pivot))
        with self.edit(tr("Rotation")):
            transform.rotate(objs, deg, pivot)
        self._touched(objs)

    # --- formes et Pathfinder ------------------------------------------------------------------------
    def _shape_clicked(self, kind: str, x: float, y: float) -> None:
        """Clic sans glisser avec un outil de forme : taille exacte saisie, le coin haut-gauche est au point cliqué."""
        if self.doc is None:
            return
        dlg = SizeDialog(kind, self.view.shape_count, self.view.shape_inner, self)
        if not dlg.exec():
            return
        self.set_shape_pref("shape_count", dlg.count.value())
        self.set_shape_pref("shape_inner", dlg.inner.value() / 100)
        self.add_shape(kind, x, y, x + dlg.w.value(), y + dlg.h.value(), False, False, dlg.count.value())

    def set_shape_pref(self, name: str, value) -> None:
        """Côtés ou creux de l'étoile : enregistrés, repris par la vue et la barre des formes."""
        self._save_pref(name, value)
        self._apply_prefs()

    def add_shape(self, kind: str, ax: float, ay: float, bx: float, by: float, from_center: bool = False,
                  keep_ratio: bool = False, count: int = 5) -> None:
        """Nouvel objet tracé (points A et B en mm) : fil de l'objet sélectionné, sinon dernier fil, sinon gris."""
        if self.doc is None:
            return
        subs, closed, (cx, cy) = shapes.from_drag(kind, ax, ay, bx, by, from_center, keep_ratio, count, self.prefs["shape_inner"])
        pts = [p for b in subs for cu in b for p in cu]
        w, h = max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)
        if (max(w, h) if kind == "line" else min(w, h)) < MIN_SHAPE_MM:
            return self.message.emit(tr("Forme trop petite"))
        sel = self.selected()
        rgb = next((c for c, n in block_counts(sel[0]) if n), None) if len(sel) == 1 else None
        rgb = rgb if rgb is not None else self._last_rgb if self._last_rgb is not None else GRAY
        params = DigitizeParams(kind="run") if kind == "line" else DigitizeParams(kind="fill", outline=False)
        label = next(s.label for s in tool_specs() if s.name == kind)
        nums = [int(m.group(1)) for o in self.doc.page.objects if (m := re.fullmatch(re.escape(label) + r" (\d+)", o.name))]
        self._last_rgb = rgb
        self._add_path(tr("Forme"), PathSource(subs, closed, rgb, params), (cx * 10, cy * 10), f"{label} {max(nums, default=0) + 1}")

    def _add_path(self, label: str, src: PathSource, pos: tuple[float, float], name: str, replaced: list[StitchObject] = (),
                  like: StitchObject | None = None) -> None:
        """Points de `src` calculés en arrière-plan, puis un objet qui prend la place (dans l'ordre de couture) de `replaced` ;
        `like` : objet dont il reprend coupe et arrêt."""
        doc = self.doc
        page = doc.page                                  # la page d'origine, même si l'utilisateur change de page pendant le calcul
        if self._computing:
            return self.message.emit(tr("Calcul en cours…"))
        opts = self.stitch_opts()

        def done(pat) -> None:
            objs = page.objects
            if self.doc is not doc or not all(any(o is x for x in objs) for o in replaced):
                return self.message.emit(tr("Le motif a changé pendant le calcul : relancez-le."))
            obj = StitchObject(pat, name, source=src, dx=pos[0], dy=pos[1])
            if like is not None:
                obj.trim_after, obj.stop_after = like.trim_after, like.stop_after
            with self.edit(label):
                i = min((k for k, o in enumerate(objs) if any(o is r for r in replaced)), default=len(objs))
                objs[:] = [o for o in objs if not any(o is r for r in replaced)]
                objs.insert(i, obj)
            doc.dirty = True
            self._reload()
            self.select([obj])
        self._run_bg(lambda: stitch_path(src, opts), done, self.message.emit)

    def _pathfinder(self, op: str) -> None:
        """Opération booléenne sur la sélection (objets tracés, sans rotation ni miroir). Ordre = ordre de couture : le premier
        cousu est le premier opérande ; « Soustraire » retire tous les suivants du premier."""
        sel = self.selected()
        objs = [o for o in self.doc.page.objects if any(o is s for s in sel)] if self.doc is not None else []
        if len(objs) < 2 or not all(isinstance(o.source, PathSource) and not (o.locked or o.angle or o.mirror_x or o.mirror_y)
                                    for o in objs):      # l'échelle est déjà dans la géométrie de la source (scale_source)
            return                                       # même garde que hasPathfinderSelection : appel direct sûr
        items = [(o.source, o.dx / 10, o.dy / 10) for o in objs]
        res = pathfinder.subtract(items[0], items[1:]) if op == "subtract" else getattr(pathfinder, op)(items)
        if res is None:
            return self.message.emit(tr("Résultat vide"))
        src, (cx, cy) = res
        rgb = next((c for c, n in block_counts(objs[0]) if n), src.rgb)
        src = replace(src, rgb=rgb, params=deepcopy(src.params))     # réglages propres : les originaux reviennent intacts à l'annulation
        self._last_rgb = rgb
        self._add_path(tr("Pathfinder"), src, (cx * 10, cy * 10), tr("Forme"), objs, like=objs[0])

    def pathfinder_unite(self) -> None:
        self._pathfinder("unite")

    def pathfinder_subtract(self) -> None:
        self._pathfinder("subtract")

    def pathfinder_intersect(self) -> None:
        self._pathfinder("intersect")

    def pathfinder_exclude(self) -> None:
        self._pathfinder("exclude")

    @staticmethod
    def source_size(obj: StitchObject) -> tuple[float, float]:
        """Largeur et hauteur (mm) du tracé de la source, hors compensation des points."""
        pts = [p for b in obj.source.subpaths for cu in b for p in cu]
        return max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)

    def set_shape_size(self, obj: StitchObject, w: float, h: float) -> None:
        """Taille exacte (mm) d'un objet tracé : la source est étirée puis recalculée (une entrée d'historique)."""
        cw, ch = self.source_size(obj)
        kx, ky = (w / cw if cw > 1e-6 else 1.0), (h / ch if ch > 1e-6 else 1.0)
        if abs(kx - 1) < 1e-6 and abs(ky - 1) < 1e-6:
            return
        opts = self.stitch_opts()

        def work(cs: list[StitchObject]) -> None:
            c = cs[0]
            c.source = replace(c.source, subpaths=[[tuple((x * kx, y * ky) for x, y in cu) for cu in b] for b in c.source.subpaths])
            scale.restitch(c, opts)
        self.recompute(tr("Taille"), [obj], work)

    def scale_selection(self, sx: float, sy: float, anchor: tuple[float, float]) -> None:
        """Redimensionne la sélection (objets non verrouillés) de (sx, sy) autour de `anchor` : poignées de la vue, une entrée d'historique."""
        objs = [o for o in self.selected() if not o.locked]
        if not objs:
            return
        with self.edit(tr("Redimensionnement")):
            transform.scale_about(objs, sx, sy, anchor)
        self._touched(objs)

    def paint_bucket(self, x_mm: float, y_mm: float) -> None:
        """Pot de peinture : la zone fermée sous (x, y) mm, bornée par les objets tracés visibles, devient une forme remplie
        posée au-dessus d'eux ; fil de l'objet sélectionné, sinon dernier fil, sinon gris (comme une forme tracée).
        shortcut: seuls les objets tracés (formes, plume, Pathfinder) bornent la zone, pas les lettrages ni les images vectorisées."""
        if self.doc is None:
            return
        paths = [pathfinder.placed_path(o) for o in self.doc.page.objects if o.visible and isinstance(o.source, PathSource)]
        sel = self.selected()
        rgb = next((c for c, n in block_counts(sel[0]) if n), None) if len(sel) == 1 else None
        rgb = rgb if rgb is not None else self._last_rgb if self._last_rgb is not None else GRAY
        res = pathfinder.fill_region(paths, x_mm, y_mm, rgb)
        if res is None:
            return self.message.emit(tr("Cliquez dans une zone fermée par des formes"))
        src, (cx, cy) = res
        self._last_rgb = rgb
        self._add_path(tr("Pot de peinture"), src, (cx * 10, cy * 10), tr("Remplissage"))

    def pick_attributes(self, clicked: StitchObject, shift: bool = False, alt: bool = False) -> None:
        """Pipette : la sélection reçoit le fil, le type de point et les réglages de `clicked` (Maj : fil seul ; Option : sens inverse,
        `clicked` reçoit ceux de la sélection). Une seule entrée d'historique (les fenêtres d'édition imbriquées sont absorbées)."""
        sel = self.selected()
        if not sel:
            self.message.emit(tr("Sélectionnez d'abord l'objet à modifier, puis cliquez sur la source"))
            return
        src, dst = (sel[0], [clicked]) if alt else (clicked, sel)
        dst = [o for o in dst if o is not src and not o.locked]
        if not dst:
            return
        with self.edit(tr("Pipette")):
            vec = [o for o in dst if kind_of(o) is not None]
            rgb = next((c for c, n in block_counts(src) if n), None)

            def paint() -> None:
                if rgb is not None:
                    self._paint_threads(dst, rgb)
            if not shift and kind_of(src) is not None and vec:
                kind, st = src.source.params.kind, dict(src.source.params.stitch)

                def mutate(o) -> None:
                    o.source.params.kind, o.source.params.stitch = kind, dict(st)
                return self.panels.points._apply(tr("Pipette"), vec, mutate, paint)      # le fil suit le recalcul : une seule entrée
            paint()

    def flip_selection(self, axis: str) -> None:
        """Miroir « h » ou « v » de la sélection autour de son centre."""
        objs = [o for o in self.selected() if not o.locked]
        if objs:
            with self.edit(tr("Miroir")):
                transform.flip(objs, axis)
            self._touched(objs)

    def mirror(self, axis: str) -> None:
        self.flip_selection(axis)

    def focus_transform(self) -> None:
        """« Angle précis… » : ouvre la section Transformation de l'onglet Outils et place le curseur dans le champ de rotation."""
        self.panels.focus_transform()

    def set_scale(self, obj: StitchObject, target: float, frac: tuple[float, float] | None = None) -> bool:
        """Facteur cumulé `target` pour l'objet ; True si la valeur a été bornée (fichier de points : ±20 %)."""
        if obj.locked:
            return False
        lo, hi = scale.limits(obj)
        new = min(hi, max(lo, target))
        if abs(new - obj.scale) >= 1e-9:
            opts = self.stitch_opts()
            def work(cs: list) -> None:
                before = _ref(cs[0], frac) if frac is not None else None
                scale.apply_scale(cs[0], target, opts)
                if frac is not None:                            # le point de référence reste en place
                    after = _ref(cs[0], frac)
                    cs[0].dx += before[0] - after[0]
                    cs[0].dy += before[1] - after[1]
            self.recompute(tr("Échelle"), [obj], work)
        return abs(new - target) > 1e-9

    def scale_group(self, k: float, frac: tuple[float, float] = (0.5, 0.5), center: bool = False) -> bool:
        """Facteur `k` sur les objets non verrouillés de la sélection, autour du point `frac` de la boîte de leur union (centre par défaut) ; `center` : l'union est ensuite centrée sur le cadre.
        Tout ou rien : un objet hors limite (±20 % pour un fichier de points) refuse l'ensemble ; renvoie True si refusé."""
        objs = [o for o in self.selected() if not o.locked]
        if not objs or (abs(k - 1) < 1e-6 and not center):
            return False
        bad = [o for o in objs if not scale.limits(o)[0] - 1e-9 <= o.scale * k <= scale.limits(o)[1] + 1e-9]
        if bad:
            self.message.emit(tr("Limité à ±20 % pour un fichier de points : numérisez l'image pour aller plus loin.")
                              if any(not isinstance(o.source, (VectorSource, LetteringSource, PathSource)) for o in bad)
                              else tr("Échelle hors limites : de 10 % à 1000 %"))
            return True
        cx, cy = _ref(objs, frac)
        opts = self.stitch_opts()

        def work(copies: list[StitchObject]) -> None:
            for o in copies:
                bx, by = transform.center([o])
                scale.apply_scale(o, o.scale * k, opts)
                nx, ny = transform.center([o])                 # le centre de l'objet va à sa place mise à l'échelle autour du centre de l'union
                o.dx += cx + (bx - cx) * k - nx
                o.dy += cy + (by - cy) * k - ny
            if center:
                ux, uy = transform.center(copies)
                for o in copies:
                    o.dx -= ux
                    o.dy -= uy
        self.recompute(tr("Échelle"), objs, work)
        return False

    def set_view_mode(self, mode: str) -> None:
        """Seule porte d'entrée de l'affichage (Formes, Fil, Lignes de points) : réglage, vue, menu et barre d'état suivent ; le modèle ne change pas."""
        if mode not in VIEW_MODES:
            return
        self._save_pref("view_mode", mode)
        self.view.set_view_mode(mode)
        self.cmd.sync()
        self.statusbar.sync_view_mode()

    def cycle_view_mode(self) -> None:
        self.set_view_mode(VIEW_MODES[(VIEW_MODES.index(self.prefs["view_mode"]) + 1) % len(VIEW_MODES)])

    def set_point_kind(self, kind: str) -> None:
        """Type de point de la sélection (même chemin que les tuiles de la section Points)."""
        self.panels.points._set_kind(kind)

    def regroup_colors(self) -> tuple[int, int] | None:
        """Fusionne les blocs voisins de même fil ; renvoie (changements avant, après)."""
        if self.doc is None:
            return None
        with self.edit(tr("Regroupement des couleurs")):
            before, after = colors.regroup(self.doc.page)
        if after < before:
            sel = self.selected()
            self.doc.dirty = True
            self._reload()
            self.select(sel)
        return before, after

    def center_selection(self) -> None:
        objs = [o for o in self.selected() if not o.locked]
        with self.edit(tr("Centrage")):
            for o in objs:
                o.dx = o.dy = 0.0
        self._touched(objs)

    def fit_selection_to_frame(self) -> None:
        """Met la sélection à l'échelle (proportionnelle) pour qu'elle tienne dans le cadre avec une marge, puis la centre."""
        objs = [o for o in self.selected() if not o.locked]
        if not objs or self.doc is None:
            return
        x0, y0, x1, y1 = transform.union_bounds(objs)
        w, h = self.doc.hoop_mm
        k = min((w * 10 - 2 * FRAME_MARGIN) / max(x1 - x0, 1e-6), (h * 10 - 2 * FRAME_MARGIN) / max(y1 - y0, 1e-6))
        self.scale_group(k, center=True)                # refusé (limite ±20 % d'un fichier de points) : rien n'est changé

    def copy(self) -> None:
        sel = self.selected()
        if sel:
            clipboard[:] = [o.clone() for o in sel]
            self.message.emit(tr("Copié dans l'Atelier"))
            self.cmd.sync()                             # « Coller » devient disponible

    def _add_clones(self, objs: list[StitchObject], offset: float, label: str, then=None) -> None:
        new = []
        with self.edit(label):
            for o in objs:
                c = o.clone()
                c.dx, c.dy = c.dx + offset, c.dy + offset
                self.doc.page.objects.append(c)
                new.append(c)
            if then:
                then(new)
        self.doc.dirty = True
        self._reload()
        self.select(new)

    def paste(self) -> None:
        if clipboard and self.doc is not None:
            self._add_clones(clipboard, PASTE_OFFSET, tr("Coller"))

    def duplicate_selection(self) -> None:
        sel = self.selected()
        if sel and self.doc is not None:
            self._add_clones(sel, DUPLICATE_OFFSET, tr("Duplication"))

    # --- sélection, verrouillage, visibilité (menus Édition et Objet) ---------------------------------
    def _selectable(self) -> list[StitchObject]:
        return [o for o in self.doc.page.objects if o.visible and not o.locked] if self.doc is not None else []

    def select_all(self) -> None:
        self.select(self._selectable())

    def select_none(self) -> None:
        self.select([])

    def select_same_kind(self) -> None:
        kinds = {kind_of(o) for o in self.selected()}
        self.select([o for o in self._selectable() if kind_of(o) in kinds])

    def _set_flag(self, attr: str, value: bool, objs: list[StitchObject], label: str) -> None:
        changed = [o for o in objs if getattr(o, attr) != value]
        with self.edit(label):
            for o in changed:
                setattr(o, attr, value)
        self.panels.objects._touched(changed)

    def lock_selection(self) -> None:
        self._set_flag("locked", True, self.selected(), tr("Verrouillage"))

    def unlock_all(self) -> None:
        self._set_flag("locked", False, self.doc.page.objects if self.doc else [], tr("Verrouillage"))

    def hide_selection(self) -> None:
        self._set_flag("visible", False, self.selected(), tr("Visibilité"))

    def show_all(self) -> None:
        self._set_flag("visible", True, self.doc.page.objects if self.doc else [], tr("Visibilité"))

    # --- envoi à la machine -------------------------------------------------------------------------
    def can_send(self) -> bool:
        return bool(self.last_metrics and self.last_metrics["stitches"])

    def _is_bernina(self) -> bool:
        """Machine Bernina : format EXP choisi (réglage) ou clé configurée."""
        return machine_format(self.ctx.settings) == "exp" or self.ctx.dongle.url is not None

    def send_to_machine(self) -> None:
        """Bernina : enregistre en EXP dans la bibliothèque puis ouvre l'envoi ; autre machine : exporte dans un dossier choisi."""
        doc = self.doc
        if doc is None or self.ctx is None or not self.can_send():
            return
        if self._is_bernina():
            library.save_for_send(self.ctx, doc, doc.title, self, self._send_id)
            self._changed(content=False)
            return
        fmt = machine_format(self.ctx.settings)
        folder = dialogs.pick_dir(self, tr("Choisir un dossier ou une clé USB"), os.path.expanduser("~"))
        if not folder:
            return
        try:
            path = library.write_file(self.ctx, doc, doc.title, fmt=fmt, folder=folder)
        except (ValueError, OSError) as exc:
            dialogs.notify(self, tr("Envoyer vers la machine"), str(exc))
            return
        doc.dirty = False
        self.history(doc).mark_saved()
        self._changed(content=False)
        self.message.emit(tr("Exporté : {name}", name=os.path.basename(path)))

    def _send_id(self, motif_id: int | None) -> None:
        if motif_id is None:
            self.message.emit(tr("Enregistré, mais pas encore dans la bibliothèque : envoi impossible pour le moment"))
        else:
            self.send_requested.emit([motif_id])

    # --- pages, cadre, unité ------------------------------------------------------------------------
    def add_page(self) -> None:
        if self.doc is not None:
            with self.edit(tr("Nouvelle page")):
                self.doc.add_page()
            self._reload()

    def remove_page(self, i: int) -> None:
        if self.doc is not None and len(self.doc.pages) > 1:
            with self.edit(tr("Suppression de page")):
                self.doc.remove_page(i)
            self._reload()

    def goto_page(self, i: int) -> None:
        if self.doc is not None and 0 <= i < len(self.doc.pages) and i != self.doc.current:
            self.doc.current = i
            self._reload()

    def set_hoop(self, w: float, h: float) -> None:
        if self.doc is not None and self.doc.hoop_mm != (w, h):
            with self.edit(tr("Cadre")):
                self.view.set_hoop(w, h)
            self.doc.dirty = True
            self._changed()

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.view.set_unit(unit)
        self.statusbar.sync_unit()
        self.panels.props.refresh()
        self.panels.settings.refresh()
        self.actions.sync()
        self._save_pref("unit", unit)

    def set_pref(self, name: str, value) -> None:
        """Réglage d'affichage (wheel, grid, jumps, needles) : appliqué à la vue et enregistré."""
        self.prefs[name] = value
        if name == "hints" and value:                    # seul chemin pour réafficher la ligne de sélection après « Ne plus afficher »
            self._save_pref("hint_selection", True)
        self._apply_prefs()
        self._save_pref(name, value)
        self.cmd.sync()                                  # coches « Grille » et « Points sautés » du menu

    def _save_pref(self, name: str, value) -> None:
        self.prefs[name] = value
        if self.ctx is not None:
            self.ctx.settings.set(PREFS[name][0], value)

    def _apply_prefs(self) -> None:
        self.view.wheel_zoom = self.prefs["wheel"] == "zoom"
        self.view.set_grid(self.prefs["grid"])
        self.view.set_density(self.prefs["density"])
        self.view.set_marks(self.prefs["jumps"], self.prefs["needles"])
        self.view.set_view_mode(self.prefs["view_mode"])
        self.hint.set_enabled(self.prefs["hints"])
        for n in ("needles", "hints"):                          # menu Présentation et panneau suivent les réglages
            self.cmd[n].setChecked(self.prefs[n])
        self.cmd.sync()
        self.statusbar.sync_view_mode()
        self.cmd["taskbar"].setChecked(not self.taskbar.st["hidden"])
        self.panels.settings.refresh()
        self.view.set_unit(self.unit)
        self.view.shape_count = min(SIDES[1], max(SIDES[0], int(self.prefs["shape_count"])))
        self.view.shape_inner = min(0.95, max(0.10, float(self.prefs["shape_inner"])))
        self.shapebar.sync()

    def toggle_unit(self) -> None:
        self.set_unit("cm" if self.unit == "mm" else "mm")

    # --- zoom ---------------------------------------------------------------------------------------
    def zoom_by(self, steps: float) -> None:
        self.view.zoom_by(steps)

    def fit(self) -> None:
        self.view.fit()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.timeline.pause()                       # la lecture ne tourne pas en arrière-plan

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._fit_on_show:                       # la vue n'avait pas sa taille définitive à l'ouverture
            self._fit_on_show = False
            self.view.fit()

    # --- export -------------------------------------------------------------------------------------
    def export_current(self, all_pages: bool = False, fmt: str | None = None, part: Page | None = None) -> bool:
        """Choix du fichier puis écriture de la page courante (`all_pages` : un fichier par page non vide ; `fmt` : format proposé ;
        `part` : page partielle à écrire à la place, voir `export_selection`)."""
        doc = self.doc
        if doc is None:
            return False
        folder = os.path.dirname(doc.path) if doc.path and not doc.origin else os.path.expanduser("~")
        fmt = fmt or (machine_format(self.ctx.settings) if self.ctx is not None else "exp")     # réglage « format de la machine »
        if fmt not in export.FORMATS:
            fmt = "exp"
        title = tr("{title} - essai", title=doc.title) if part is not None else doc.title
        default = os.path.join(folder, unique_name(folder, f"{title}.{fmt}", set()))
        filters = ";;".join(f"{f.upper()} (*.{f})" for f in export.FORMATS)
        path, chosen = QFileDialog.getSaveFileName(self, tr("Exporter une zone test") if part is not None else tr("Exporter"),
                                                   default, filters, f"{fmt.upper()} (*.{fmt})")
        return bool(path) and self.export_to(path, chosen, all_pages, part)

    def export_selection(self) -> bool:
        """« Exporter une zone test » : seulement les objets sélectionnés, dans l'ordre de couture, à leur place, pour broder
        un essai d'une partie du motif sur une chute de tissu."""
        doc, ids = self.doc, {id(o) for o in self.selected()}
        if doc is None or not ids:
            return False
        return self.export_current(part=replace(doc.page, objects=[o for o in doc.page.objects if id(o) in ids]))

    def export_multi(self) -> None:
        """« Exporter en plusieurs formats » : popin (formats, dossier) puis écriture en tâche de fond."""
        doc = self.doc
        if doc is None or self.ctx is None:
            return
        folder = os.path.dirname(doc.path) if doc.path and not doc.origin else os.path.expanduser("~")
        dlg = MultiExportDialog(self.ctx.settings, folder, self)

        def go() -> None:
            pat = flatten(doc.page, doc.settings.hat, self.stitch_opts())      # aplati ici : le fil d'écriture ne touche pas au document
            if pat.count_stitch_commands(pe.STITCH) == 0:
                dialogs.notify(self, tr("Exporter"), tr("Rien à exporter : aucun point."))
                return
            formats, dest = dlg.formats(), dlg.folder()
            self.ctx.runner.submit(lambda _tc: io.export_many(pat, dest, doc.title, formats), key="atelier-export-multi",
                                   on_result=self._multi_done, on_error=lambda e: dialogs.notify(self, tr("Exporter"), str(e)))
        dlg.accepted.connect(go)
        dlg.open()

    def _multi_done(self, result) -> None:
        written, errors = result
        lines = [tr("Écrit : {name}", name=os.path.basename(p)) for p in written]
        lines += [tr("{fmt} : échec ({error})", fmt=f.upper(), error=e) for f, e in errors.items()]
        self.message.emit(tr("{n} fichiers exportés", n=len(written)))
        dialogs.notify(self, tr("Exporter en plusieurs formats"), "\n".join(lines))

    def export_thread_sheet(self) -> bool:
        """« Fiche des fils » : choix du PDF puis écriture (aperçu + fil le plus proche de la marque par défaut)."""
        doc = self.doc
        if doc is None:
            return False
        folder = os.path.dirname(doc.path) if doc.path and not doc.origin else os.path.expanduser("~")
        default = os.path.join(folder, unique_name(folder, f"{doc.title}.pdf", set()))
        path, _f = QFileDialog.getSaveFileName(self, tr("Fiche des fils"), default, "PDF (*.pdf)")
        if not path:
            return False
        path = path if path.lower().endswith(".pdf") else f"{path}.pdf"
        runs = [(rgb, n, ThreadsSection.thread_name(rgb)[0]) for rgb, n, _r in sequence_rows(doc)]
        err = thread_sheet.write_thread_sheet(path, doc, runs, default_brand_of(self))
        if err:
            dialogs.notify(self, tr("Fiche des fils"), err)
            return False
        self.message.emit(tr("Enregistré : {name}", name=os.path.basename(path)))
        return True

    def export_template(self) -> bool:
        """« Gabarit à imprimer » : choix du PDF puis écriture du motif à taille réelle avec sa croix de centrage."""
        doc = self.doc
        if doc is None:
            return False
        folder = os.path.dirname(doc.path) if doc.path and not doc.origin else os.path.expanduser("~")
        default = os.path.join(folder, unique_name(folder, tr("{title} - gabarit", title=doc.title) + ".pdf", set()))
        path, _f = QFileDialog.getSaveFileName(self, tr("Gabarit à imprimer"), default, "PDF (*.pdf)")
        if not path:
            return False
        path = path if path.lower().endswith(".pdf") else f"{path}.pdf"
        err = template_pdf.write_template(path, doc, self.stitch_opts())
        if err:
            dialogs.notify(self, tr("Gabarit à imprimer"), err)
            return False
        self.message.emit(tr("Enregistré : {name}", name=os.path.basename(path)))
        return True

    def _write(self, page, path: str, ext: str, hat: bool = False, opts: dict | None = None) -> None:
        """Écrit dans un fichier temporaire voisin puis remplace : un échec ne laisse aucun fichier partiel."""
        # nom unique non créé d'avance (mkstemp crée en 0600) : le fichier final garde les droits usuels
        tmp = os.path.join(os.path.dirname(path) or ".", f".atelier-{uuid.uuid4().hex}.part")
        try:
            export.write(page, tmp, ext, hat, opts)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def export_to(self, path: str, chosen_filter: str = "", all_pages: bool = False, part: Page | None = None) -> bool:
        doc = self.doc
        ext = os.path.splitext(path)[1].lstrip(".").lower()
        added = ext not in export.FORMATS
        if added:                                    # nom saisi sans extension (ou inconnue) : celle du filtre choisi
            m = re.search(r"\*\.(\w+)", chosen_filter)
            ext = m.group(1) if m else (machine_format(self.ctx.settings) if self.ctx is not None else "exp")
            ext = ext if ext in export.FORMATS else "exp"
            path = f"{path}.{ext}"
        if doc is None:
            return False
        folder = os.path.dirname(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        pages = [(n, p) for n, p in enumerate(doc.pages, 1) if p.objects] if all_pages and part is None else []
        targets = [(p, os.path.join(folder, unique_name(folder, f"{stem} - Page {n}.{ext}", set())))
                   for n, p in pages] if len(pages) > 1 else [(part or (doc.page if not pages else pages[0][1]), path)]
        if doc.path and any(os.path.realpath(t) == os.path.realpath(doc.path) for _p, t in targets):
            dialogs.notify(self, tr("Exporter"), tr("Le fichier d'origine ne peut pas être écrasé : choisissez un autre nom."))
            return False
        if added and os.path.exists(path) and not dialogs.confirm(
                self, tr("Exporter"), tr("« {name} » existe déjà. Le remplacer ?", name=os.path.basename(path)),
                "", tr("Remplacer")):
            return False
        if ext == "exp":                             # INF / BMP voisins : jamais écrasés sans confirmation
            clash = [os.path.basename(c) for _p, t in targets for c in (os.path.splitext(t)[0] + e for e in (".INF", ".BMP"))
                     if os.path.exists(c) or os.path.exists(c.lower())]
            if clash and not dialogs.confirm(self, tr("Exporter"), tr("« {name} » existe déjà. Le remplacer ?", name=clash[0]),
                                             "", tr("Remplacer")):
                return False
        try:
            for page, target in targets:
                self._write(page, target, ext, doc.settings.hat, self.stitch_opts())
                if ext == "exp":
                    io.write_companions(page, target, doc.settings.hat, self.stitch_opts())
        except Exception as exc:  # noqa: BLE001 - tout échec d'écriture est montré, rien n'est marqué comme enregistré
            dialogs.notify(self, tr("Exporter"), str(exc))
            return False
        if part is None:                             # une zone test n'enregistre pas le modèle entier
            doc.dirty = False
            self.history(doc).mark_saved()
            self._changed(content=False)
        self.message.emit(tr("Exporté : {name}", name=os.path.basename(targets[0][1])) if len(targets) == 1 else
                          tr("{n} pages exportées", n=len(targets)))
        return True
