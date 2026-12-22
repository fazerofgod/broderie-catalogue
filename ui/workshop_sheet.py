"""Fiche atelier PDF : une page A4 par motif (aperçu, dimensions, cerceau conseillé, ordre de couture, notes).

`prepare_sheet` (pur, sans rendu) calcule les données dans un thread de travail ; `draw_sheet` dessine,
noir sur blanc quel que soit le thème ; `save_workshop_sheet` est le point d'entrée (sélecteur, worker, PDF)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QImage, QPainter, QPdfWriter, QTransform

from core import embroidery, hoops, i18n, spools
from core.design_check import current_timing, estimate_seconds, format_duration
from core.exporter import safe_name
from core.color_parts import parts
from core.formats.reader import read_design
from core.preview.store import ThumbStore
from core.repos import MotifRepo
from core.repos.spool_map import SpoolMapRepo
from core.i18n import tr, trn
from ui import dialogs, popin, printing, thumbs
from ui.theme import tokens as tk

IMAGE_PX = 900


@dataclass(frozen=True)
class SheetRow:
    n: int
    rgb: int
    thread: str
    length_m: float
    stock_m: float | None            # restant de la bobine attribuée ; None si bobine inconnue ou sans longueur
    assigned: bool
    stitches: int = 0
    seconds: int = 0                 # temps estimé du bloc (points seuls, cf. prepare_sheet)


@dataclass(frozen=True)
class SheetData:
    title: str
    width_mm: float | None
    height_mm: float | None
    stitches: int | None
    colors: int
    changes: int
    hoop: str                        # texte du cerceau conseillé
    fill_pct: float | None
    rows: tuple[SheetRow, ...]
    notes: str
    turns: int
    jumps: int | None = None
    trims: int | None = None
    seconds: int | None = None       # temps total estimé ; None si données manquantes


def _loc(s: str) -> str:
    """Séparateur décimal selon la langue (virgule en français, point en anglais)."""
    return s if i18n.language() == "en" else s.replace(".", ",")


def _m(x: float) -> str:
    return _loc(f"{x:.1f}")


def _num(n: int) -> str:
    return f"{n:,}" if i18n.language() == "en" else f"{n:,}".replace(",", " ")


def hoop_text(w: float | None, h: float | None, settings=None) -> tuple[str, float | None]:
    fit = hoops.fits(w, h, settings=settings) if w and h else None
    if fit is None:
        return (tr("Dimensions inconnues") if not (w and h) else tr("Ne tient dans aucun cerceau")), None
    hp = fit.hoop
    txt = tr("{name} ({w:g} × {h:g} mm), remplissage {fill:.0f} %", name=hp.name, w=hp.width_mm, h=hp.height_mm,
             fill=fit.fill_pct)
    return txt + (tr(", à tourner de 90°") if fit.rotated else ""), fit.fill_pct


def prepare_sheet(db, store, pattern_id: int, settings=None) -> SheetData | None:
    """Données de la fiche (ordre de couture) ; None si le motif ou son fichier est illisible."""
    motif = MotifRepo(db).get(pattern_id)
    path = embroidery.pattern_path(db, pattern_id)
    if motif is None or path is None:
        return None
    design = read_design(path)
    if not design.ok:
        return None
    scale = embroidery.fix_scale(db, pattern_id)
    assign = SpoolMapRepo(db).get_assignments(pattern_id, store)
    file_colors = {c.idx: c for c in MotifRepo(db).colors(pattern_id)}
    rows = []
    for n, p in enumerate(parts(design), 1):
        sp = store.get(assign.get(p.index)) if assign.get(p.index) else None
        c = file_colors.get(p.index)
        label = sp.label if sp else printing.thread_label(c.brand if c else None, c.ref if c else None,
                                                          tr(c.name) if c and c.name else None, p.rgb)
        rows.append(SheetRow(n, sp.rgb if sp else p.rgb, label, p.length_mm / 1000 * spools.THREAD_FACTOR * scale,
                             sp.remaining_m if sp else None, sp is not None, p.stitch_count,
                             # shortcut: Block ne compte pas les coupes par bloc, temps = points seuls ; upgrade si Block.trims existe
                             round(p.stitch_count * 60 / current_timing().spm)))
    w = motif.width_mm * scale if motif.width_mm else None
    h = motif.height_mm * scale if motif.height_mm else None
    txt, fill = hoop_text(w, h, settings)
    ok = None not in (motif.stitch_count, motif.trim_count, motif.color_changes)     # comme Propriétés (_set_stats)
    stitches = motif.weighted_stitches if motif.weighted_stitches is not None else motif.stitch_count
    total = estimate_seconds(stitches, motif.trim_count, motif.color_changes) if ok else None
    return SheetData(motif.title, w, h, motif.stitch_count, len(rows), max(0, len(rows) - 1), txt, fill,
                     tuple(rows), motif.notes or "", motif.quarter_turns, motif.jump_count, motif.trim_count, total)


def info_lines(d: SheetData) -> list[str]:
    dims = (tr("Dimensions : inconnues") if not (d.width_mm and d.height_mm) else
            tr("Dimensions : {w:.0f} × {h:.0f} mm ({wc} × {hc} cm)", w=d.width_mm, h=d.height_mm,
               wc=_loc(f"{d.width_mm / 10:.1f}"), hc=_loc(f"{d.height_mm / 10:.1f}")))
    pts = "" if d.stitches is None else _num(d.stitches)
    return [dims, tr("Points : {count}", count=pts or tr("inconnu")),
            tr("Couleurs : {colors} · {changes}", colors=d.colors,
               changes=trn(d.changes, "{n} changement de fil", "{n} changements de fil")),
            tr("Cerceau conseillé : {hoop}", hoop=d.hoop),
            tr("Sauts : {jumps} · Coupes : {trims} · Temps estimé : {time}",
               jumps="—" if d.jumps is None else _num(d.jumps), trims="—" if d.trims is None else _num(d.trims),
               time="—" if d.seconds is None else "≈ " + format_duration(d.seconds))]


def table_rows(d: SheetData) -> list[tuple[int | None, tuple[str, ...]]]:
    # changement de couleur = avant chaque bloc sauf le premier : couper le fil et changer de couleur
    return [(r.rgb, (str(r.n), r.thread, _num(r.stitches), format_duration(r.seconds), _m(r.length_m),
                     "" if r.stock_m is None else _m(r.stock_m), tr("Coupe / Arrêt") if r.n > 1 else ""))
            for r in d.rows]


def _headers() -> list:
    return [tr("N°"), tr("Fil"), tr("Points"), tr("Temps ≈"), tr("Longueur ≈ (m)"), tr("Stock restant (m)"),
            tr("Changement")]


WEIGHTS = [0.6, 4, 1.3, 1.3, 1.6, 1.8, 1.7]


def _prepare_all(ctx, ids: list[int], size: int = IMAGE_PX) -> list[tuple[SheetData, QImage | None]]:
    """Thread de travail : données + aperçu (tourné selon l'orientation mémorisée)."""
    store = ctx.thumb_store or ThumbStore(max_bytes=ctx.cache_limit_bytes())
    sp_store = spools.get_store()
    out = []
    for pid in ids:
        d = prepare_sheet(ctx.db, sp_store, pid, ctx.settings)
        if d is None:
            continue
        img = thumbs.render_image(ctx.db, store, MotifRepo(ctx.db).get(pid), size)
        if img is not None and d.turns % 4:
            img = img.transformed(QTransform().rotate(90 * (d.turns % 4)), Qt.TransformationMode.SmoothTransformation)
        out.append((d, img))
    return out


def draw_sheet(p: QPainter, w: QPdfWriter, d: SheetData, img: QImage | None, page: int, pages: int) -> None:
    pt = printing.px_per_pt(p)
    area = QRect(0, 0, p.device().width(), p.device().height())
    p.fillRect(area, tk.qcolor(tk.GRID_BG))
    f = QFont(p.font())

    def text(rect, flags, s, size, bold=False, dim=False):
        f.setPixelSize(pt(size))
        f.setBold(bold)
        p.setFont(f)
        p.setPen(tk.qcolor(tk.GRID_TEXT2 if dim else tk.GRID_TEXT))
        p.drawText(rect, flags, s)

    L, V = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter
    head, foot = pt(28), pt(16)
    text(QRect(0, 0, area.width() * 3 // 4, head), L | V, d.title, 16, True)
    text(QRect(0, 0, area.width(), head), Qt.AlignmentFlag.AlignRight | V, printing.today_text(), 10, dim=True)
    p.setPen(tk.qcolor(tk.GRID_PLACEHOLDER))
    p.drawLine(0, head, area.width(), head)
    y = head + pt(6)
    box = QRect(0, y, area.width(), area.height() * 36 // 100)
    p.drawRect(box)
    if img is not None:
        s = img.scaled(box.width() - pt(8), box.height() - pt(8), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        p.drawImage(QRectF(box.center().x() - s.width() / 2, box.center().y() - s.height() / 2, s.width(),
                           s.height()), s)
    else:
        text(box, Qt.AlignmentFlag.AlignCenter, tr("Aperçu indisponible"), 10, dim=True)
    y = box.bottom() + pt(8)
    for line in info_lines(d):
        text(QRect(0, y, area.width(), pt(14)), L | V, line, 10)
        y += pt(14)
    y += pt(6)
    notes_h = pt(70)
    rows = table_rows(d)
    n = printing.draw_table(p, QRect(0, y, area.width(), area.height() - y - foot - notes_h - pt(8)),
                            _headers(), rows, WEIGHTS, right=(2, 3, 4, 5))
    notes = QRect(0, area.height() - foot - notes_h, area.width(), notes_h)
    p.setPen(tk.qcolor(tk.GRID_PLACEHOLDER))
    p.drawRect(notes)
    text(notes.adjusted(pt(4), pt(2), -pt(4), -pt(2)), L | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
         tr("Notes : {notes}", notes=d.notes), 9)
    text(QRect(0, area.height() - foot, area.width(), foot), L | V, f"Broderie Catalogue · {printing.today_text()}",
         8, dim=True)
    text(QRect(0, area.height() - foot, area.width(), foot), Qt.AlignmentFlag.AlignRight | V,
         tr("Page {page} / {pages}", page=page, pages=pages), 8, dim=True)
    rest = rows[n:]
    while rest:                                   # beaucoup de couleurs : suite du tableau
        w.newPage()
        p.fillRect(area, tk.qcolor(tk.GRID_BG))
        n = printing.draw_table(p, QRect(0, pt(10), area.width(), area.height() - pt(10) - foot), _headers(), rest,
                                WEIGHTS, right=(2, 3, 4, 5))
        rest = rest[max(n, 1):]


def write_sheets(path: str, sheets: list[tuple[SheetData, QImage | None]]) -> str | None:
    def draw(p: QPainter, w: QPdfWriter) -> None:
        for i, (d, img) in enumerate(sheets):
            if i:
                w.newPage()
            draw_sheet(p, w, d, img, i + 1, len(sheets))
    return printing.write_pdf(path, tr("Fiche atelier"), draw)


KEY_SHEETS = "workshop_sheets"          # {id du motif: chemin de la dernière fiche atelier} (par bibliothèque)
MAX_SHEETS = 500


def remember_sheet(settings, ids, path: str) -> None:
    """Mémorise la fiche pour chaque motif (affichée ensuite dans le panneau de droite)."""
    known = dict(settings.get(KEY_SHEETS) or {})
    for i in ids:
        known.pop(str(i), None)
        known[str(i)] = path
    settings.set(KEY_SHEETS, dict(list(known.items())[-MAX_SHEETS:]))


def sheet_for(settings, motif_id) -> str | None:
    """Dernière fiche atelier encore présente sur le disque pour ce motif."""
    path = (settings.get(KEY_SHEETS) or {}).get(str(motif_id))
    return path if path and os.path.isfile(path) else None


def default_destination(motifs) -> str:
    """Dossier de l'EXP du premier motif (à défaut son fichier, sinon Documents) + nom lisible."""
    m = motifs[0] if motifs else None
    paths = [p.abs_path for p in (m.paths if m else ()) if not p.missing]
    src = next((p for p in paths if p.lower().endswith(".exp")), None) or (m.exp_twin_path if m else None) \
        or (paths[0] if paths else "")
    folder = os.path.dirname(src) if src else ""
    if not folder or not os.access(folder, os.W_OK):
        folder = os.path.expanduser("~/Documents")
    name = (tr("{title} - fiche atelier", title=m.title) if len(motifs) == 1 else
            trn(len(motifs), "Fiche atelier ({n} motif)", "Fiche atelier ({n} motifs)"))
    return os.path.join(folder, safe_name(name + ".pdf"))


def ask_destination(parent, default: str) -> str | None:
    """Popin « La fiche atelier est prête » : chemin proposé (modifiable, « Choisir… »), remplacement confirmé."""
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("Enregistrer la fiche atelier"))
    dlg.setMinimumWidth(460)
    edit = QLineEdit(default)
    edit.setAccessibleName(tr("Emplacement de la fiche atelier"))
    pick = QPushButton(tr("Choisir…"))
    pick.setAutoDefault(False)

    def choose() -> None:
        path = dialogs.pick_save_file(dlg, tr("Enregistrer la fiche atelier"), edit.text(), tr("Documents PDF (*.pdf)"))
        if path:
            edit.setText(path)

    pick.clicked.connect(choose)
    row = QHBoxLayout()
    row.addWidget(edit, 1)
    row.addWidget(pick)
    box = QDialogButtonBox()
    save = box.addButton(tr("Enregistrer"), QDialogButtonBox.ButtonRole.AcceptRole)
    save.setDefault(True)
    box.addButton(tr("Annuler"), QDialogButtonBox.ButtonRole.RejectRole)
    box.accepted.connect(dlg.accept)
    box.rejected.connect(dlg.reject)
    lay = QVBoxLayout(dlg)
    lay.addWidget(QLabel(tr("La fiche atelier est prête. Où l'enregistrer ?")))
    lay.addLayout(row)
    lay.addWidget(box)
    popin.embed(dlg)
    try:
        while dlg.exec() == QDialog.DialogCode.Accepted:
            path = os.path.expanduser(edit.text().strip())
            if not path:
                continue
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            if not os.path.exists(path) or dialogs.confirm(
                    dlg, tr("Enregistrer la fiche atelier"),
                    tr("« {name} » existe déjà. Le remplacer ?", name=os.path.basename(path)),
                    ok_text=tr("Remplacer")):
                return path
        return None
    finally:
        dlg.deleteLater()


def save_workshop_sheet(ctx, parent, motifs, path: str | None = None,
                        on_done: Callable[[bool, str], None] | None = None) -> bool:
    """Fiche atelier d'un ou plusieurs motifs (`Motif` ou ids) : calcule en worker, PUIS demande la destination
    (popin, dossier de l'EXP par défaut) sauf si `path` est donné, écrit le PDF (.part + remplacement) et le
    mémorise pour le panneau de droite. `on_done(ok, message)` est appelé à la fin ; False si rien n'est lancé."""
    ids = list(dict.fromkeys(getattr(m, "id", m) for m in motifs))
    if not ids:
        return False

    def done(ok: bool, msg: str) -> None:
        if not ok:
            dialogs.notify(parent, tr("Fiche atelier"), msg)
        if on_done:
            on_done(ok, msg)

    def finish(sheets) -> None:
        if not sheets:
            done(False, tr("Aucun motif lisible : fiche non créée."))
            return
        dest = path
        if dest is None:
            repo = MotifRepo(ctx.db)
            dest = ask_destination(parent, default_destination([m for m in (repo.get(i) for i in ids) if m]))
            if not dest:
                if on_done:
                    on_done(False, "")              # annulé : pas de message d'erreur
                return
        if not dest.lower().endswith(".pdf"):
            dest += ".pdf"
        err = write_sheets(dest, sheets)
        if err is None:
            remember_sheet(ctx.settings, ids, dest)
        done(err is None, err or tr("Fiche atelier enregistrée ({count}).", count=trn(len(sheets), "{n} motif", "{n} motifs")))

    return ctx.runner.submit(lambda tc: _prepare_all(ctx, ids), on_result=finish,
                             on_error=lambda m: done(False, str(m))) is not None
