"""Broderie réalisée : déduction du fil par bobine, journal, annulation exacte, alerte de stock avant envoi (sans Qt).

Les fichiers sources ne sont jamais modifiés : la photo est COPIÉE dans `photos_dir`."""
from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from datetime import datetime

from core import i18n
from core.i18n import tr
from core import corrections, spools, thread_usage
from core.formats.reader import read_design
from core.repos.embroidery_log import EmbroideryEntry, EmbroideryLogRepo
from core.repos.spool_map import SpoolMapRepo

log = logging.getLogger(__name__)


# --- aides partagées (shopping, work_order, duplicates) -------------------------------------------------------
def pattern_path(db, pattern_id: int) -> str | None:
    """Chemin d'un fichier présent du motif (EXP d'abord), à défaut d'une autre variante de sa carte."""
    r = db.connection().execute(
        "SELECT sf.path AS root, pf.rel_path AS rel FROM pattern p JOIN pattern q ON q.card_id=p.card_id "
        "JOIN pattern_file pf ON pf.pattern_id=q.id AND pf.missing_since IS NULL "
        "JOIN source_folder sf ON sf.id=pf.folder_id AND sf.enabled=1 WHERE p.id=? "
        "ORDER BY q.id<>p.id, q.format<>'exp', pf.rel_path LIMIT 1", (pattern_id,)).fetchone()
    return None if r is None else os.path.join(r["root"], *r["rel"].split("/"))


def fix_scale(db, pattern_id: int) -> float:
    fix = corrections.get(db.connection(), pattern_id)
    return float(fix.scale) if fix is not None and fix.scale else 1.0


def pattern_lengths(db, pattern_id: int) -> dict[int, float]:
    """{bloc: mètres de fil} avec l'échelle de la correction enregistrée ; {} si le fichier est illisible."""
    path = pattern_path(db, pattern_id)
    return thread_usage.thread_lengths(path, fix_scale(db, pattern_id)) if path else {}


def spool_needs(db, store, pattern_id: int) -> dict[str, float]:
    """{id de bobine: mètres nécessaires} pour les blocs ayant une bobine assignée."""
    lengths = pattern_lengths(db, pattern_id)
    out: dict[str, float] = {}
    for idx, sid in SpoolMapRepo(db).get_assignments(pattern_id, store).items():
        if idx in lengths:
            out[sid] = out.get(sid, 0.0) + lengths[idx]
    return out


def _num(x: float) -> str:
    s = f"{x:.1f}"
    return s.replace(".", ",") if i18n.language() == "fr" else s


# --- alerte avant envoi -------------------------------------------------------------------------------------
def low_stock_alerts(db, store, pattern_ids) -> list[str]:
    """Une ligne par bobine dont le cumul sur l'ensemble des motifs atteint 50 % (presque vide) ou 100 %
    (insuffisante) du restant."""
    lengths: dict[int, float] = {}
    by_index: dict[int, object] = {}
    k = 0
    for pid in dict.fromkeys(pattern_ids):
        for sid, m in spool_needs(db, store, pid).items():
            sp = store.get(sid)
            if sp is not None:
                lengths[k], by_index[k] = m, sp
                k += 1
    out: list[str] = []
    seen: set[str] = set()
    for row in thread_usage.usage_rows(lengths, by_index, list(lengths)):
        sp = by_index[row.index]
        if row.level not in (thread_usage.LOW, thread_usage.SHORT) or sp.id in seen:
            continue
        seen.add(sp.id)
        need = sum(lengths[i] for i, s in by_index.items() if s.id == sp.id)
        name = " ".join(p for p in (sp.brand, sp.ref) if p) or sp.label
        head = tr("Bobine presque vide") if row.level == thread_usage.LOW else tr("Bobine insuffisante")
        out.append(tr("{head} : {name} (reste {left} m, il faut {need} m)", head=head, name=name,
                      left=_num(max(sp.remaining_m or 0.0, 0.0)), need=_num(need)))
    return out


# --- marquer comme brodé / annuler --------------------------------------------------------------------------
def _unique_copy(src: str, photos_dir: str, pattern_id: int) -> str:
    os.makedirs(photos_dir, exist_ok=True)
    base = f"{pattern_id}_{datetime.now():%Y%m%d_%H%M%S}_{os.path.basename(src)}"
    dest, n = os.path.join(photos_dir, base), 1
    while os.path.exists(dest):
        root, ext = os.path.splitext(base)
        dest, n = os.path.join(photos_dir, f"{root}_{n}{ext}"), n + 1
    shutil.copy2(src, dest)
    return dest


def mark_embroidered(db, store, pattern_id: int, when: str | None = None, fabric: str = "", hoop: str = "",
                     photo_src: str | None = None, notes: str = "", photos_dir: str | None = None
                     ) -> tuple[EmbroideryEntry, dict[str, float], list[str]]:
    """Déduit le fil des bobines assignées, copie la photo, enregistre l'entrée.
    Retourne (entrée, {id bobine: mètres déduits}, avertissements)."""
    c = db.connection()
    row = c.execute("SELECT sha256, title FROM pattern WHERE id=?", (pattern_id,)).fetchone()
    if row is None:
        raise ValueError(tr("Motif introuvable."))
    warnings: list[str] = []
    assignments = SpoolMapRepo(db).get_assignments(pattern_id, store)
    needs = spool_needs(db, store, pattern_id)
    if not assignments:
        warnings.append(tr("Aucune bobine attribuée : aucun fil déduit."))
    elif not needs:
        warnings.append(tr("Fichier illisible : aucun fil déduit."))
    deductions: dict[str, float] = {}
    detail: dict[str, dict] = {}
    for sid, m in needs.items():
        before = store.get(sid)
        after = store.consume(sid, m)
        if before is None or after is None:
            warnings.append(tr("Une bobine attribuée n'existe plus."))
            continue
        deductions[before.id] = m
        detail[before.id] = {"m": m, "label": before.label, "before": [before.qty, before.used_m],
                             "after": [after.qty, after.used_m]}
        if before.length_m is None:
            warnings.append(tr("{label} : longueur de bobine inconnue, restant non suivi.", label=before.label))
    photo = ""
    if photo_src:
        if not photos_dir:
            warnings.append(tr("Pas de dossier pour la photo : non copiée."))
        else:
            try:
                photo = _unique_copy(photo_src, photos_dir, pattern_id)
            except OSError as exc:
                warnings.append(tr("Photo non copiée : {reason}", reason=exc))
    entry = EmbroideryLogRepo(db).add(pattern_id, row["sha256"], row["title"],
                                      when or datetime.now().strftime("%Y-%m-%d"), fabric, hoop, photo, notes, detail)
    return entry, deductions, warnings


def undo(db, store, entry_id: int) -> EmbroideryEntry | None:
    """Supprime l'entrée et re-crédite le fil. Retourne l'entrée supprimée (None si absente). La photo copiée reste."""
    entry = EmbroideryLogRepo(db).delete(entry_id)
    if entry is None:
        return None
    for sid, d in entry.metres.items():
        sp = store.get(sid)
        if sp is None:
            continue
        before, after = tuple(d.get("before", ())), tuple(d.get("after", ()))
        if len(before) == 2 and (sp.qty, sp.used_m) == (after[0], after[1]):
            qty, used = before                                  # état inchangé depuis : retour exact
        else:                                                   # bobine modifiée depuis : inverse arithmétique
            qty, used, ln = sp.qty, sp.used_m - float(d.get("m", 0.0)), sp.length_m
            while used < 0 and ln:
                qty, used = qty + 1, used + ln
            used = max(used, 0.0)
        store.update(sp.id, qty=qty, used_m=used)
    return entry
