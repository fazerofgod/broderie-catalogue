"""Dialogue « Marquer comme brodé » : date, tissu, cerceau, photo, notes, aperçu de la déduction de fil.

Tout calcul lisant des fichiers (aperçu, marquage) passe par `ctx.runner` ; la photo est COPIÉE (jamais déplacée)."""
from __future__ import annotations

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QComboBox, QCompleter, QDateEdit, QDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from core.i18n import tr
from core import embroidery, hoops, paths, spools
from core.i18n import language, tr, trn
from core.repos.embroidery_log import EmbroideryLogRepo
from ui import popin
from ui import dialogs, style
from ui.widgets.send_dialog import _footer, _panel

PHOTOS_DIR = "photos_broderie"
MAX_PREVIEW = 12


def _num(x: float) -> str:
    s = f"{x:.1f}"
    return s.replace(".", ",") if language() == "fr" else s


def spool_name(sp) -> str:
    return " ".join(p for p in (sp.brand, sp.ref) if p) or sp.label


def preview_lines(db, store, ids) -> tuple[list[str], bool]:
    """(lignes « Madeira 1147 : −3,2 m (reste 12,4 m) », une bobine passe-t-elle à zéro ?) cumulées par bobine."""
    need: dict[str, float] = {}
    for pid in ids:
        for sid, m in embroidery.spool_needs(db, store, pid).items():
            need[sid] = need.get(sid, 0.0) + m
    lines, empty = [], False
    for sid, m in need.items():
        sp = store.get(sid)
        if sp is None:
            continue
        rem = sp.remaining_m
        if rem is None:
            lines.append(tr("{name} : −{m} m (longueur de bobine inconnue)", name=spool_name(sp), m=_num(m)))
            continue
        left = rem - m
        zero = left <= 0
        empty = empty or zero
        lines.append(tr("{name} : −{m} m (reste {left} m)", name=spool_name(sp), m=_num(m), left=_num(max(left, 0.0)))
                     + (tr(" ⚠ épuisée") if zero else ""))
    return lines, empty


def deduction_text(store, deductions: dict[str, float], prefix: str | None = None) -> str:
    parts = []
    for sid, m in deductions.items():
        sp = store.get(sid)
        if sp is not None:
            parts.append(tr("{name} −{m} m", name=spool_name(sp), m=_num(m)))
    return tr("{prefix} : {parts}", prefix=prefix if prefix is not None else tr("Fil déduit"),
              parts=tr(" ; ").join(parts)) if parts else ""


class EmbroideredDialog(QDialog):
    marked = Signal(list)           # [EmbroideryEntry] créées (le dialogue se ferme ensuite)

    def __init__(self, ctx, pattern_ids: list[int], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.ids = list(dict.fromkeys(pattern_ids))
        self.photo_path = ""
        self.entries: list = []
        self.result_text, self.warnings = "", []
        self._busy = False
        self.setWindowTitle(tr("Marquer comme brodé"))
        self.setModal(True)
        self.setMinimumWidth(520)               # largeur imposée ; la hauteur suit le contenu (popin)
        titles = self._titles()
        head = QLabel(titles[0] if len(titles) == 1 else trn(len(titles), "{n} motif", "{n} motifs"))
        head.setProperty("role", "caption")
        head.setWordWrap(True)
        head.setTextFormat(Qt.TextFormat.PlainText)

        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat(tr("dd/MM/yyyy"))
        style.name(self.date, tr("Date de la broderie"))
        self.fabric = QLineEdit()
        self.fabric.setPlaceholderText(tr("Lin, coton, feutrine…"))
        style.name(self.fabric, tr("Tissu"))
        self.hoop = QComboBox()
        style.name(self.hoop, tr("Cerceau utilisé"))
        self._fill_hoops()
        self.photo_btn = QPushButton(tr("Choisir une photo…"))
        self.photo_btn.setAutoDefault(False)
        self.photo_btn.clicked.connect(self.choose_photo)
        self.thumb = QLabel()
        self.thumb.setFixedSize(72, 72)
        self.thumb.setVisible(False)
        style.name(self.thumb, tr("Miniature de la photo"))
        prow = QHBoxLayout()
        prow.addWidget(self.photo_btn)
        prow.addWidget(self.thumb)
        prow.addStretch(1)
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(64)
        style.name(self.notes, tr("Notes"))
        form = QFormLayout()
        form.addRow(tr("Date"), self.date)
        form.addRow(tr("Tissu"), self.fabric)
        form.addRow(tr("Cerceau"), self.hoop)
        form.addRow(tr("Photo"), prow)
        form.addRow(tr("Notes"), self.notes)

        self.preview_title = QLabel(tr("Fil qui sera déduit"))
        self.preview_title.setProperty("role", "caption")
        self.preview = QLabel(tr("Calcul…"))
        self.preview.setWordWrap(True)
        self.preview.setProperty("role", "tone")
        self.preview.setProperty("tone", "neutral")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        style.name(self.preview, tr("Aperçu de la déduction de fil"))
        panel = _panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(14, 10, 14, 10)
        pl.addWidget(self.preview_title)
        pl.addWidget(self.preview)

        self.cancel_btn = QPushButton(tr("Annuler"))
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        self.mark_btn = QPushButton(tr("Marquer comme brodé"))
        self.mark_btn.setDefault(True)
        self.mark_btn.clicked.connect(self.mark)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)
        lay.addWidget(head)
        lay.addLayout(form)
        lay.addWidget(panel)
        lay.addLayout(_footer(self.cancel_btn, self.mark_btn))
        self._load_preview()

    # --- données ---------------------------------------------------------------------------------------
        popin.embed(self)
    def _rows(self):
        marks = ",".join("?" * len(self.ids))
        return self._ctx.db.connection().execute(
            f"SELECT id, title, width_mm, height_mm FROM pattern WHERE id IN ({marks})", self.ids).fetchall()

    def _titles(self) -> list[str]:
        t = {r["id"]: r["title"] or "" for r in self._rows()} if self.ids else {}
        return [t.get(i, "") for i in self.ids if i in t] or [""]

    def _fill_hoops(self) -> None:
        self.hoop.addItem("—", "")
        for h in hoops.owned(self._ctx.settings):
            self.hoop.addItem(h.name, h.name)
        rows = self._rows()
        if len(rows) == 1 and rows[0]["width_mm"] and rows[0]["height_mm"]:
            fit = hoops.fits(rows[0]["width_mm"], rows[0]["height_mm"], True, self._ctx.settings)
            if fit is not None:
                i = self.hoop.findData(fit.hoop.name)
                if i < 0:
                    self.hoop.addItem(fit.hoop.name, fit.hoop.name)
                    i = self.hoop.count() - 1
                self.hoop.setCurrentIndex(i)
                self.hoop.setItemText(i, tr("{name} (conseillé)", name=fit.hoop.name))

    def _load_preview(self) -> None:
        db, ids = self._ctx.db, list(self.ids)

        def job(_c):
            lines, empty = preview_lines(db, spools.get_store(), ids)
            fabrics = list(dict.fromkeys(e.fabric for e in EmbroideryLogRepo(db).recent(500) if e.fabric))
            return lines, empty, fabrics

        self._ctx.runner.submit(job, key="embroidered-preview", on_result=self._preview_done,
                                on_error=lambda _m: self._preview_done(([], False, [])))

    def _preview_done(self, res) -> None:
        lines, empty, fabrics = res
        if fabrics:
            comp = QCompleter(fabrics, self.fabric)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            self.fabric.setCompleter(comp)
        shown = lines[:MAX_PREVIEW] + ([tr("… et {n} autres", n=len(lines) - MAX_PREVIEW)] if len(lines) > MAX_PREVIEW else [])
        self.preview.setText("\n".join(shown) if lines else tr("Aucune bobine attribuée : aucun fil ne sera déduit."))
        self.preview.setProperty("tone", "warn" if empty else "neutral")
        self._repolish()

    def _repolish(self) -> None:
        self.preview.style().unpolish(self.preview)
        self.preview.style().polish(self.preview)

    # --- actions -----------------------------------------------------------------------------------------
    def choose_photo(self) -> None:
        p = dialogs.pick_image(self, tr("Photo du résultat"))
        if p:
            self.set_photo(p)

    def set_photo(self, path: str) -> None:
        self.photo_path = path
        pm = QPixmap(path)
        self.thumb.setVisible(not pm.isNull())
        if not pm.isNull():
            self.thumb.setPixmap(pm.scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
        self.photo_btn.setText(tr("Changer la photo…"))

    def mark(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.mark_btn.setEnabled(False)
        ctx, ids = self._ctx, list(self.ids)
        when = self.date.date().toString("yyyy-MM-dd")
        fabric, hoop = self.fabric.text().strip(), self.hoop.currentData() or ""
        photo, notes = self.photo_path or None, self.notes.toPlainText().strip()
        photos_dir = str(paths.data_dir() / PHOTOS_DIR)

        def job(_c):
            store, out = spools.get_store(), []
            for pid in ids:
                out.append(embroidery.mark_embroidered(ctx.db, store, pid, when, fabric, hoop, photo, notes, photos_dir))
            return out

        ctx.runner.submit(job, key="embroidered-mark", on_result=self._marked, on_error=self._failed)

    def _failed(self, msg: str) -> None:
        self._busy = False
        self.mark_btn.setEnabled(True)
        dialogs.notify(self, tr("Marquer comme brodé"), tr("Impossible d'enregistrer."), str(msg))

    def _marked(self, results) -> None:
        self.entries = [e for e, _d, _w in results]
        total: dict[str, float] = {}
        for _e, ded, _w in results:
            for sid, m in ded.items():
                total[sid] = total.get(sid, 0.0) + m
        text = deduction_text(spools.get_store(), total)
        warns = list(dict.fromkeys(w for _e, _d, ws in results for w in ws))
        self.result_text = text
        self.warnings = warns
        self.marked.emit(self.entries)
        self.accept()
