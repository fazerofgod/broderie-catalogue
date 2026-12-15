"""Page « Atelier » : onglets de modèles, règles, vue, zoom et logique d'édition (les panneaux de droite sont dans panels.py)."""
from __future__ import annotations

import math
import os
import re
import tempfile

from PIL import Image, UnidentifiedImageError
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QFileDialog, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit,
                               QSlider, QTextEdit, QVBoxLayout, QWidget)

from core import hoops
from core.atelier import colors, io, scale
from core.atelier.digitize import LetteringSource, VectorSource
from core.atelier.document import AtelierDoc, StitchObject, metrics, new_doc, set_thread
from core.exporter import unique_name
from core.formats.registry import EXTENSIONS, machine_format
from core.i18n import tr
from ui import dialogs, style
from ui.atelier import export, library
from ui.atelier.actions import ActionBar
from ui.atelier.panels import AtelierPanels
from ui.atelier.point_editor import PointEditor
from ui.atelier.rulers import THICK, Ruler
from ui.atelier.import_dialog import IMAGE_EXTS, ImportDialog, default_name
from ui.atelier.lettering_dialog import LetteringDialog
from ui.atelier.scene import SCALE_MAX, SCALE_MIN, AtelierView
from ui.atelier.tabs import ModelTabBar
from ui.atelier.timeline import TimelineBar
from ui.atelier.toolbar import LETTERING, ToolBar, tool_specs
from ui.theme import tokens as tk

DEFAULT_HOOP = (200.0, 200.0)
PASTE_OFFSET = 50.0                 # 5 mm, en 0,1 mm
SLIDER_STEPS = 1000
PREFS = {"wheel": ("atelier_wheel", "zoom"), "unit": ("atelier_unit", "mm"), "grid": ("atelier_show_grid", True),
         "jumps": ("atelier_show_jumps", False), "needles": ("atelier_show_needles", False)}   # nom -> (clé de réglage, défaut)
TEXT_WIDGETS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)
clipboard: list[StitchObject] = []   # presse-papiers de l'Atelier, partagé entre les modèles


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
    send_requested = Signal(list)       # ids de motifs de la bibliothèque à envoyer (la fenêtre ouvre le dialogue d'envoi)

    def __init__(self, parent=None, ctx=None) -> None:
        super().__init__(parent)
        self.ctx = ctx                  # contexte de l'application (workers, réglages, bibliothèque) ; None hors fenêtre
        self.docs: list[AtelierDoc] = []
        self.prefs = {n: ctx.settings.get(k, d) if ctx is not None else d for n, (k, d) in PREFS.items()}
        if self.prefs["unit"] not in ("mm", "cm") or self.prefs["wheel"] not in ("zoom", "scroll"):
            self.prefs.update(unit="mm", wheel="zoom")
        for n in ("grid", "jumps", "needles"):
            self.prefs[n] = bool(self.prefs[n])
        self.unit = self.prefs["unit"]
        self._untitled = 0
        self.last_metrics: dict | None = None
        self._fit_on_show = True
        self.tabs = ModelTabBar()
        self.view = AtelierView()
        self.top_ruler, self.left_ruler = Ruler(self.view, True), Ruler(self.view, False)
        self.slider = QSlider(Qt.Orientation.Vertical)
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.setToolTip(tr("Zoom"))
        style.name(self.slider, tr("Zoom"))
        self.panels = AtelierPanels(self)
        self.actions = ActionBar(self)
        self.toolbar = ToolBar()
        self.timeline = TimelineBar(self)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        corner = QWidget()
        corner.setFixedSize(THICK, THICK)
        grid.addWidget(corner, 0, 0)
        grid.addWidget(self.top_ruler, 0, 1)
        grid.addWidget(self.left_ruler, 1, 0)
        grid.addWidget(self.view, 1, 1)
        grid.addWidget(self.slider, 1, 2)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        body = QVBoxLayout()
        body.setSpacing(0)
        body.addLayout(grid, 1)
        body.addWidget(self.timeline)
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addWidget(self.toolbar)
        row.addLayout(body, 1)
        lay.addWidget(self.tabs)
        lay.addLayout(row, 1)
        self.tabs.currentChanged.connect(self._activate)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.new_requested.connect(self.new_model)
        self.view.selection_changed.connect(self._selection_changed)
        self.view.doc_changed.connect(self._changed)
        self.view.edit_requested.connect(self.convert_selected)
        self.view.delete_requested.connect(self.delete_selected)
        self.view.zoom_changed.connect(self._sync_slider)
        self.slider.valueChanged.connect(lambda v: self.view.set_scale(SCALE_MIN * (SCALE_MAX / SCALE_MIN) ** (v / SLIDER_STEPS)))
        QShortcut(QKeySequence.StandardKey.Paste, self, self.paste).setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.point_editor = PointEditor(self)
        self.view.node_editor = self.point_editor
        self.view.tool_changed.connect(lambda _n: self.point_editor.reset())
        self.view.selection_changed.connect(lambda: self.view.viewport().update())     # poignées de l'outil des points
        QShortcut(QKeySequence.StandardKey.Undo, self, self._undo_points)
        self.view.tool_changed.connect(self.toolbar.set_current)
        self.view.space_tapped.connect(self.timeline.toggle)
        self.toolbar.tool_chosen.connect(self.choose_tool)
        self.toolbar.lettering_requested.connect(self.lettering_dialog)
        self.tool_shortcuts: dict[str, QShortcut] = {}
        for name, _icon, _label, _tip, key in tool_specs():
            sc = QShortcut(QKeySequence(key), self)
            sc.activated.connect(lambda n=name: self._tool_key(n))
            self.tool_shortcuts[name] = sc
        self._apply_prefs()
        self.new_model()

    # --- API publique -------------------------------------------------------------------------------
    def install_tools(self, filter_bar) -> None:
        filter_bar.set_page_tools(self.actions.left, self.actions.right, "atelier")

    def _tool_key(self, name: str) -> None:
        """Raccourci d'outil : actif seulement sur la page affichée et hors champ de saisie."""
        if self.isVisible() and not isinstance(QApplication.focusWidget(), TEXT_WIDGETS):
            self.lettering_dialog() if name == LETTERING else self.choose_tool(name)

    def choose_tool(self, name: str) -> None:
        """Outil actif de la vue (point d'entrée unique : barre d'outils, raccourcis, code)."""
        self.view.set_tool(name)

    def _undo_points(self) -> None:
        if self.isVisible() and self.view.tool == "nodes":
            self.point_editor.undo()

    def current_doc(self) -> AtelierDoc | None:
        i = self.tabs.currentIndex()
        return self.docs[i] if 0 <= i < len(self.docs) else None

    @property
    def doc(self) -> AtelierDoc | None:
        return self.current_doc()

    def new_model(self) -> AtelierDoc:
        self._untitled += 1
        doc = new_doc(tr("Sans titre {n}", n=self._untitled))
        doc.hoop_mm = DEFAULT_HOOP
        self._add(doc)
        return doc

    def open_path(self, path: str) -> bool:
        """Ouvre `path` dans un nouvel onglet (ou active celui qui l'a déjà) ; erreur : message, False."""
        path = os.path.abspath(path)
        for i, d in enumerate(self.docs):
            if d.path and os.path.abspath(d.path) == path:
                self.tabs.setCurrentIndex(i)
                return True
        try:
            doc = io.open_path(path)
        except ValueError as exc:
            dialogs.notify(self, tr("Ouvrir dans l'Atelier"), str(exc))
            return False
        m = metrics(doc.page)
        doc.hoop_mm = default_hoop(m["width_mm"], m["height_mm"])
        doc.path = path
        lone = self.docs[0] if len(self.docs) == 1 else None
        self._add(doc)
        if lone is not None and lone.is_empty() and not lone.dirty:         # modèle vierge intact : remplacé
            self.close_tab(0, force=True)
        return True

    def open_dialog(self) -> None:
        exts = " ".join(f"*.{e}" for e in EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Ouvrir un fichier de broderie"), os.path.expanduser("~"),
                                                tr("Broderies") + f" ({exts})")
        for p in paths:
            self.open_path(p)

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
            dlg = ImportDialog(self.ctx.runner, path, params, apply, self)
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            dialogs.notify(self, tr("Importer"), tr("Image illisible : {err}", err=str(exc)))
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
            dialogs.notify(self, tr("Convert"), tr("L'image d'origine est introuvable : {path}", path=obj.source.image_path))
            return None
        return self._open_digitizer(obj.source.image_path, obj.source.params, True,
                                    lambda pair: self._converted(self.doc, obj, pair))

    # --- lettrage -----------------------------------------------------------------------------------
    def lettering_dialog(self) -> LetteringDialog | None:
        return self._open_lettering(None, False, self._lettered)

    def _open_lettering(self, source, apply, on_accept) -> LetteringDialog | None:
        if self.ctx is None:
            return None
        dlg = LetteringDialog(self.ctx.runner, source, apply, self)
        dlg.accepted.connect(lambda: on_accept(dlg.result_pair))
        dlg.open()
        return dlg

    def _lettered(self, pair) -> None:
        src, pat = pair
        if self.doc is None:
            self.new_model()
        obj = StitchObject(pat, src.text.split("\n")[0][:30], source=src)
        self.doc.page.objects.append(obj)
        self.doc.dirty = True
        self._reload()
        self.select([obj])
        self.fit()

    def _converted(self, doc, obj: StitchObject, pair) -> None:
        if obj not in doc.page.objects:
            return
        was, now = obj.source, pair[0]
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
        self.actions.set_tokens(t)
        self.timeline.set_tokens(t)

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
        self.docs.pop(i)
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
        m = self.last_metrics = metrics(doc.page)
        return tr("Cadre : {w} × {h} mm · {n} points · {c} couleurs · {cc} changements · {t} coupes · {dw} × {dh} mm",
                  w=f"{doc.hoop_mm[0]:g}", h=f"{doc.hoop_mm[1]:g}", n=m["stitches"], c=m["colors"],
                  cc=m["color_changes"], t=m["trims"], dw=f"{m['width_mm']:.1f}", dh=f"{m['height_mm']:.1f}")

    def _changed(self, content: bool = True) -> None:
        """Le document a changé : titres d'onglets, panneaux, barre d'outils, statut. `content` faux (export, enregistrement) :
        seul l'état « modifié » a changé, la simulation en cours continue."""
        for i, d in enumerate(self.docs):
            self.tabs.set_title(i, d)
        self.panels.refresh()
        text = self.status_text()
        if content:
            self.timeline.refresh(self.last_metrics)
        self.actions.sync()
        self.status_changed.emit(text)
        self.changed.emit()

    def _selection_changed(self) -> None:
        self.panels.sync_selection()
        self.actions.sync()

    def touch(self, obj: StitchObject | None = None) -> None:
        """Un objet a été modifié : document sale, item et cadre rouge remis à jour."""
        if self.doc is None:
            return
        self.doc.dirty = True
        if obj is not None:
            self.view.refresh_object(obj)
        self._changed()

    def _reload(self) -> None:
        self.view.rebuild()
        self._changed()

    # --- édition ------------------------------------------------------------------------------------
    def reorder(self, objs: list[StitchObject]) -> None:
        self.doc.page.objects[:] = objs
        for z, o in enumerate(objs):
            if (it := self.view.item_for(o)) is not None:
                it.setZValue(z)
        self.doc.dirty = True
        self.status_changed.emit(self.status_text())
        for i, d in enumerate(self.docs):
            self.tabs.set_title(i, d)

    def delete_selected(self) -> None:
        sel = self.selected()
        if sel and self.doc is not None:
            self.doc.page.objects[:] = [o for o in self.doc.page.objects if not any(o is s for s in sel)]
            self.doc.dirty = True
            self._reload()

    def change_color(self, obj: StitchObject, block: int, rgb: int | None) -> None:
        if rgb is not None:
            set_thread(obj, block, rgb)
            if isinstance(obj.source, LetteringSource):      # la fenêtre de lettrage rouverte garde le fil choisi
                obj.source.rgb = rgb
            self.touch(obj)

    def set_angle(self, deg: float) -> None:
        sel = self.selected()
        if len(sel) == 1 and not sel[0].locked:
            sel[0].angle = deg
            self.touch(sel[0])

    def set_scale(self, obj: StitchObject, target: float) -> bool:
        """Facteur cumulé `target` pour l'objet ; True si la valeur a été bornée (fichier de points : ±20 %)."""
        if obj.locked:
            return False
        clamped = scale.apply_scale(obj, target)
        self.touch(obj)
        return clamped

    def set_3d(self, on: bool) -> None:
        self.view.set_3d(on)
        self.actions.view3d_btn.setChecked(on)

    def regroup_colors(self) -> tuple[int, int] | None:
        """Fusionne les blocs voisins de même fil ; renvoie (changements avant, après)."""
        if self.doc is None:
            return None
        before, after = colors.regroup(self.doc.page)
        if after < before:
            sel = self.selected()
            self.doc.dirty = True
            self._reload()
            self.select(sel)
        return before, after

    def mirror(self, axis: str) -> None:
        for o in (o for o in self.selected() if not o.locked):
            if axis == "h":
                o.mirror_x = not o.mirror_x
            else:
                o.mirror_y = not o.mirror_y
            self.touch(o)

    def center_selection(self) -> None:
        for o in (o for o in self.selected() if not o.locked):
            o.dx = o.dy = 0.0
            self.touch(o)

    def copy(self) -> None:
        sel = self.selected()
        if sel:
            clipboard[:] = [o.clone() for o in sel]
            self.message.emit(tr("Copié dans l'Atelier"))

    def paste(self) -> None:
        if not clipboard or self.doc is None:
            return
        new = []
        for o in clipboard:
            c = o.clone()
            c.dx, c.dy = c.dx + PASTE_OFFSET, c.dy + PASTE_OFFSET
            self.doc.page.objects.append(c)
            new.append(c)
        self.doc.dirty = True
        self._reload()
        self.select(new)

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
            dialogs.notify(self, tr("Envoyer à la machine"), str(exc))
            return
        doc.dirty = False
        self._changed(content=False)
        self.message.emit(tr("Exporté : {name}", name=os.path.basename(path)))

    def _send_id(self, motif_id: int | None) -> None:
        if motif_id is None:
            self.message.emit(tr("Enregistré, mais non indexé : envoi impossible pour le moment"))
        else:
            self.send_requested.emit([motif_id])

    # --- pages, cadre, unité ------------------------------------------------------------------------
    def add_page(self) -> None:
        if self.doc is not None:
            self.doc.add_page()
            self._reload()

    def remove_page(self, i: int) -> None:
        if self.doc is not None and len(self.doc.pages) > 1:
            self.doc.remove_page(i)
            self._reload()

    def goto_page(self, i: int) -> None:
        if self.doc is not None and 0 <= i < len(self.doc.pages) and i != self.doc.current:
            self.doc.current = i
            self._reload()

    def set_hoop(self, w: float, h: float) -> None:
        if self.doc is not None and self.doc.hoop_mm != (w, h):
            self.doc.dirty = True
            self.view.set_hoop(w, h)
            self._changed()

    def set_unit(self, unit: str) -> None:
        self.unit = unit
        self.view.set_unit(unit)
        self.panels.props.refresh()
        self.panels.settings.refresh()
        self.actions.sync()
        self._save_pref("unit", unit)

    def set_pref(self, name: str, value) -> None:
        """Réglage d'affichage (wheel, grid, jumps, needles) : appliqué à la vue et enregistré."""
        self.prefs[name] = value
        self._apply_prefs()
        self._save_pref(name, value)

    def _save_pref(self, name: str, value) -> None:
        self.prefs[name] = value
        if self.ctx is not None:
            self.ctx.settings.set(PREFS[name][0], value)

    def _apply_prefs(self) -> None:
        self.view.wheel_zoom = self.prefs["wheel"] == "zoom"
        self.view.set_grid(self.prefs["grid"])
        self.view.set_marks(self.prefs["jumps"], self.prefs["needles"])
        self.view.set_unit(self.unit)

    def toggle_unit(self) -> None:
        self.set_unit("cm" if self.unit == "mm" else "mm")

    # --- zoom ---------------------------------------------------------------------------------------
    def zoom_by(self, steps: float) -> None:
        self.view.zoom_by(steps)

    def fit(self) -> None:
        self.view.fit()

    def _sync_slider(self, s: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(SLIDER_STEPS * math.log(s / SCALE_MIN) / math.log(SCALE_MAX / SCALE_MIN)))
        self.slider.blockSignals(False)

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.timeline.pause()                       # la lecture ne tourne pas en arrière-plan

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._fit_on_show:                       # la vue n'avait pas sa taille définitive à l'ouverture
            self._fit_on_show = False
            self.view.fit()

    # --- export -------------------------------------------------------------------------------------
    def export_current(self, all_pages: bool = False) -> bool:
        """Choix du fichier puis écriture de la page courante (`all_pages` : un fichier par page non vide)."""
        doc = self.doc
        if doc is None:
            return False
        folder = os.path.dirname(doc.path) if doc.path else os.path.expanduser("~")
        default = os.path.join(folder, unique_name(folder, f"{doc.title}.pes", set()))
        filters = ";;".join(f"{f.upper()} (*.{f})" for f in export.FORMATS)
        path, chosen = QFileDialog.getSaveFileName(self, tr("Exporter"), default, filters, "PES (*.pes)")
        return bool(path) and self.export_to(path, chosen, all_pages)

    def _write(self, page, path: str, ext: str) -> None:
        """Écrit dans un fichier temporaire voisin puis remplace : un échec ne laisse aucun fichier partiel."""
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".atelier-", suffix=".part")
        os.close(fd)
        try:
            export.write(page, tmp, ext)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def export_to(self, path: str, chosen_filter: str = "", all_pages: bool = False) -> bool:
        doc = self.doc
        ext = os.path.splitext(path)[1].lstrip(".").lower()
        added = ext not in export.FORMATS
        if added:                                    # nom saisi sans extension (ou inconnue) : celle du filtre choisi
            m = re.search(r"\*\.(\w+)", chosen_filter)
            ext = m.group(1) if m else "pes"
            path = f"{path}.{ext}"
        if doc is None:
            return False
        folder = os.path.dirname(path)
        stem = os.path.splitext(os.path.basename(path))[0]
        pages = [(n, p) for n, p in enumerate(doc.pages, 1) if p.objects] if all_pages else []
        targets = [(p, os.path.join(folder, unique_name(folder, f"{stem} - Page {n}.{ext}", set())))
                   for n, p in pages] if len(pages) > 1 else [(doc.page if not pages else pages[0][1], path)]
        if doc.path and any(os.path.realpath(t) == os.path.realpath(doc.path) for _p, t in targets):
            dialogs.notify(self, tr("Exporter"), tr("Le fichier d'origine ne peut pas être écrasé : choisissez un autre nom."))
            return False
        if added and os.path.exists(path) and not dialogs.confirm(
                self, tr("Exporter"), tr("« {name} » existe déjà. Le remplacer ?", name=os.path.basename(path)),
                "", tr("Remplacer")):
            return False
        try:
            for page, target in targets:
                self._write(page, target, ext)
        except Exception as exc:  # noqa: BLE001 - tout échec d'écriture est montré, rien n'est marqué comme enregistré
            dialogs.notify(self, tr("Exporter"), str(exc))
            return False
        doc.dirty = False
        self._changed(content=False)
        self.message.emit(tr("Exporté : {name}", name=os.path.basename(targets[0][1])) if len(targets) == 1 else
                          tr("{n} pages exportées", n=len(targets)))
        return True
