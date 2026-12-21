"""Dialogue « Corriger… » : motif qui ne tient dans aucun cadre -> propositions (réduire, retirer les points
parasites, ajouter un cadre), aperçu avant / après. Rien n'est écrit dans les dossiers sources : la correction est
enregistrée en base (`pattern_fix`) et appliquée au fichier ENVOYÉ seulement."""
from __future__ import annotations

import dataclasses
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout,
                               QWidget)

from core.i18n import tr
from core import corrections, machine, transfer
from core.formats.design import Block, Design
from core.formats.reader import read_design
from core.preview.renderer import render_design
from core.repos import MotifRepo
from core.rotate import rotate_design
from ui import popin
from ui import dialogs, style, thumbs
from ui.widgets.send_dialog import KEY_HOOPS

PREVIEW_PX = 260


def saved_message() -> str:
    return tr("Correction enregistrée : appliquée au fichier envoyé, l'original n'est pas modifié")


def after_design(design: Design, fix: corrections.Fix) -> Design:
    """Copie du design telle qu'elle sera envoyée : points parasites retirés, échelle, rotation (en mémoire)."""
    strays = corrections.find_strays(design) if fix.trim else set()
    blocks, bounds = [], None
    for blk in design.blocks:
        runs = []
        for run in blk.runs:
            pts = [(x * fix.scale, y * fix.scale) for x, y in run if (x, y) not in strays]
            if pts:
                runs.append(pts)
                for x, y in pts:
                    bounds = (x, y, x, y) if bounds is None else (
                        min(bounds[0], x), min(bounds[1], y), max(bounds[2], x), max(bounds[3], y))
        blocks.append(Block(runs, blk.stitches))
    out = dataclasses.replace(design, blocks=blocks, bounds=bounds)
    return rotate_design(out, fix.quarter_turns) if fix.quarter_turns % 4 else out


class CorrectionDialog(QDialog):
    applied = Signal(str)               # message à afficher (la fenêtre principale rafraîchit et affiche le toast)

    def __init__(self, ctx, motif, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        QShortcut(QKeySequence.StandardKey.Close, self, self.close)       # ⌘W : fenêtre secondaire seulement
        self._ctx, self._motif = ctx, motif
        self.setWindowTitle(tr("Corriger un motif hors cadre"))
        self.setMinimumWidth(720)               # largeur imposée ; la hauteur suit le contenu (popin)
        self.design: Design | None = None
        self.fixes: list[corrections.Fix] = []
        self.radios: list[QRadioButton] = []
        self._conn = ctx.db.connection()
        self.existing = corrections.get(self._conn, motif.id)
        src = transfer.source_from_motif(motif)
        path = src.path if src else next((p.abs_path for p in motif.paths if not p.missing), "")
        self.design = read_design(path) if path and os.path.isfile(path) else None

        root = QVBoxLayout(self)
        head = QLabel(tr("<b>{title}</b> : {w:.0f} × {h:.0f} mm, ne tient dans aucun cadre.",
                         title=motif.title, w=motif.width_mm or 0, h=motif.height_mm or 0))
        head.setWordWrap(True)
        root.addWidget(head)
        row = QHBoxLayout()
        self.before, self.after = QLabel(), QLabel()
        for cap, lab in ((tr("Avant"), self.before), (tr("Après"), self.after)):
            col = QVBoxLayout()
            title = QLabel(cap)
            title.setProperty("role", "secondary")
            lab.setFixedSize(PREVIEW_PX, PREVIEW_PX)
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(title)
            col.addWidget(lab)
            row.addLayout(col)
        row.addStretch(1)
        root.addLayout(row)
        self.list_box = QVBoxLayout()
        root.addLayout(self.list_box)
        self.group = QButtonGroup(self)
        self.group.idToggled.connect(lambda _i, on: on and self._show_after())
        self.note = QLabel("")
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.remove_btn = QPushButton(tr("Retirer la correction"))
        self.remove_btn.setVisible(self.existing is not None)
        self.remove_btn.clicked.connect(self._remove)
        self.apply_btn = QPushButton(tr("Appliquer"))
        self.apply_btn.setProperty("role", "primary")
        self.apply_btn.clicked.connect(self._apply)
        cancel = QPushButton(tr("Annuler"))
        cancel.clicked.connect(self.reject)
        for b in (self.remove_btn, cancel, self.apply_btn):
            btns.addWidget(b)
        root.addLayout(btns)
        style.name(self.apply_btn, tr("Appliquer la correction"))
        self._fill()

    # --- contenu ---------------------------------------------------------------------------------------
        popin.embed(self)
    def _fill(self) -> None:
        m = self._motif
        self.fixes = [f for f in corrections.propose(m.width_mm or 0.0, m.height_mm or 0.0, machine.active(), self.design)]
        if self.existing is not None:
            self.note.setText(tr("Une correction est déjà enregistrée (taille finale {w:.1f} × {h:.1f} mm).",
                                 w=self.existing.size_mm[0], h=self.existing.size_mm[1]))
        if not self.fixes:
            self.note.setText((self.note.text() + " " if self.note.text() else "") +
                              tr("Aucune correction à proposer : le motif tient dans un cadre."))
        for i, f in enumerate(self.fixes):
            rb = QRadioButton(f.title)
            self.group.addButton(rb, i)
            self.radios.append(rb)
            box = QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(rb)
            for text, role in ((f.detail, "secondary"), (f.warning, "warning")):
                if text:
                    lab = QLabel(text)
                    lab.setWordWrap(True)
                    lab.setContentsMargins(24, 0, 0, 0)
                    lab.setProperty("role", role)
                    box.addWidget(lab)
            self.list_box.addLayout(box)
        self.apply_btn.setEnabled(bool(self.fixes))
        self._show_before()
        if self.radios:
            self.radios[0].setChecked(True)

    def _pixmap(self, design: Design | None) -> QPixmap:
        if design is None or not design.ok:
            return QPixmap()
        colors = [c.rgb for c in MotifRepo(self._ctx.db).colors(self._motif.id)]
        img = render_design(design, colors, PREVIEW_PX)
        return QPixmap.fromImage(thumbs._pil_to_qimage(img)) if img is not None else QPixmap()

    def _show_before(self) -> None:
        self.before.setPixmap(self._pixmap(self.design))

    def current(self) -> corrections.Fix | None:
        i = self.group.checkedId()
        return self.fixes[i] if 0 <= i < len(self.fixes) else None

    def _show_after(self) -> None:
        f = self.current()
        self.apply_btn.setText(tr("Ajouter ce cadre") if f is not None and not f.applicable else tr("Appliquer"))
        if f is None or self.design is None or not self.design.ok:
            self.after.clear()
        else:
            self.after.setPixmap(self._pixmap(self.design if not f.applicable else after_design(self.design, f)))

    # --- actions ---------------------------------------------------------------------------------------
    def _apply(self) -> None:
        f = self.current()
        if f is None:
            return
        if f.applicable:
            corrections.save(self._conn, self._motif.id, f)
        elif not self._add_hoop(f):
            return
        self.applied.emit(saved_message() if f.applicable else tr("Cadre ajouté : {w}×{h} mm", w=f.hoop[0], h=f.hoop[1]))
        self.accept()

    def _add_hoop(self, f: corrections.Fix) -> bool:
        w, h = f.hoop
        if not dialogs.confirm(self, tr("Ajouter un cadre"), tr("Ajouter un cadre de {w}×{h} mm à vos cadres ?", w=w, h=h),
                               tr("Il sera proposé à l'envoi ; vérifiez que vous possédez ce cadre."), tr("Ajouter")):
            return False
        st = self._ctx.settings
        raw = list(st.get(KEY_HOOPS) or []) or [{"name": x.name, "width": x.width_mm, "height": x.height_mm}
                                                for x in machine.PROFILE.hoops]
        raw.append({"name": f"Cadre {w}x{h}", "width": w, "height": h})
        st.set(KEY_HOOPS, raw)
        machine.set_active(transfer.profile_from_settings(raw))
        return True

    def _remove(self) -> None:
        corrections.clear(self._conn, self._motif.id)
        self.applied.emit(tr("Correction retirée"))
        self.accept()
