"""« Convertir en EXP » : écrit le trio EXP + INF + BMP À CÔTÉ du fichier d'origine (sans Qt).

EXCEPTION VOLONTAIRE à la règle « les dossiers sources ne sont jamais modifiés » : elle ne vaut que pour
cette opération explicite. Garanties : jamais d'écrasement, original jamais ouvert en écriture, écriture
atomique (temporaires cachés `.<nom>.part` publiés sans remplacer), vérification (relecture : dimensions
à ±1 mm, points > 0) AVANT toute écriture, garde dédiée `source_guard.allow_conversion_write`.

Nommage : même radical que la source + `.EXP/.INF/.BMP` (extensions en majuscules, comme le corpus
BERNINA). Si l'un des trois existe déjà (casse ignorée) : `radical-EXP`, puis `radical-EXP2`, `-EXP3`…
Le suffixe « -EXP » est ignoré par la clé de regroupement (core.variants) : le nouvel EXP rejoint la
carte de l'original au prochain scan. Ce n'est pas le nom machine (l'envoi renomme en 8.3 si besoin).

Rescan : l'indexeur n'offre pas de scan ciblé ; après `run_conversions`, l'appelant relance l'indexation
complète (ctx.indexing.start() : Indexer.scan + Analyzer.run + grouping.apply).
"""
from __future__ import annotations

import os
import re
import secrets
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Sequence

from core.i18n import tr
from core import source_guard
from core.bernina_export import BerninaExportCancelled, BerninaExportError, prepare_trio
from core.db import Database
from core.formats.exp import parse_exp
from core.grouping import COLOR_ORDER, NO_COLOR_ORDER

DIM_TOLERANCE_MM = 1.0
EXTS = (".EXP", ".INF", ".BMP")
_MAX_STEM_BYTES = 200        # octets UTF-8 (255 max par nom ; marge pour -EXP99, extension et temporaire)
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# progress(task_index, task_fraction 0..1, overall_fraction 0..1, status)
ProgressCb = Callable[[int, float, float, str], None]


@dataclass
class ConversionTask:
    card_id: int
    source_path: str
    target_exp: str = ""
    target_inf: str = ""
    target_bmp: str = ""
    skip_reason: str | None = None

    @property
    def skipped(self) -> bool:
        return self.skip_reason is not None


@dataclass
class ConversionResult:
    card_id: int
    ok: bool
    written_paths: list[str] = field(default_factory=list)
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    source_path: str = ""
    color_source: str = ""              # threads | inf | design | default
    skipped: bool = False               # ignorée au plan (skip_reason) ou annulée avant départ


@dataclass
class ConversionReport:
    results: list[ConversionResult] = field(default_factory=list)
    cancelled: bool = False

    @property
    def ok_count(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def written_paths(self) -> list[str]:
        return [p for r in self.results for p in r.written_paths]


# --- plan ---------------------------------------------------------------------------------------------
def _rank(fmt: str) -> int:
    if fmt in COLOR_ORDER:
        return COLOR_ORDER.index(fmt)
    if fmt in NO_COLOR_ORDER:
        return len(COLOR_ORDER) + NO_COLOR_ORDER.index(fmt)
    return len(COLOR_ORDER) + len(NO_COLOR_ORDER)


def _clean_stem(stem: str) -> str:
    s = unicodedata.normalize("NFC", _FORBIDDEN.sub("_", stem)).strip().rstrip(".")
    raw = s.encode("utf-8", errors="ignore")[:_MAX_STEM_BYTES]
    s = raw.decode("utf-8", errors="ignore")          # un caractère coupé en deux est abandonné
    return (s.rstrip(". ") or "MOTIF")


def _listing(directory: str) -> set[str]:
    try:
        return {n.casefold() for n in os.listdir(directory)}
    except OSError:
        return set()


def _free_stem(stem: str, taken: set[str]) -> str:
    """`stem` si aucun de ses trois fichiers n'existe ; sinon `stem-EXP`, `stem-EXP2`, `stem-EXP3`…"""
    n = 1
    cand = stem
    while any((cand + e).casefold() in taken for e in EXTS):
        n += 1
        cand = f"{stem}-EXP" + ("" if n == 2 else str(n - 1))
    return cand


def _cards(db: Database, ids: Sequence[int]) -> list[int]:
    """Chefs de carte désignés par `ids` : un chef, un membre (-> son chef) ou une famille (-> ses cartes)."""
    c = db.connection()
    out: list[int] = []
    for pid in ids:
        row = c.execute("SELECT id, lead_id FROM pattern WHERE id=?", (pid,)).fetchone()
        if row is None:
            continue
        leads = [row["lead_id"] if row["lead_id"] is not None else row["id"]]
        leads += [r["id"] for r in c.execute(
            "SELECT id FROM pattern WHERE lead_id IS NULL AND family_id=? ORDER BY id", (pid,))]
        for lid in leads:
            if lid not in out:
                out.append(lid)
    return out


def _members(db: Database, lead: int) -> list[dict]:
    c = db.connection()
    rows = c.execute("SELECT id, format, parse_error FROM pattern WHERE id=? OR lead_id=? ORDER BY id",
                     (lead, lead)).fetchall()
    out = []
    for r in rows:
        paths = [os.path.join(f["path"], *f["rel_path"].split("/")) for f in c.execute(
            "SELECT sf.path, pf.rel_path FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
            "WHERE pf.pattern_id=? AND pf.missing_since IS NULL AND sf.synthetic=0 "
            "ORDER BY sf.path, pf.rel_path", (r["id"],))]
        out.append({"id": r["id"], "format": r["format"], "error": r["parse_error"], "paths": paths})
    return out


def _plan_one(db: Database, lead: int, reserved: dict[str, set[str]]) -> ConversionTask:
    task = ConversionTask(lead, "")
    members = _members(db, lead)
    if any(m["format"] == "exp" and any(os.path.isfile(p) for p in m["paths"]) for m in members):
        task.skip_reason = tr("Cette carte a déjà un EXP.")
        return task
    cands = [(m["error"] is not None, _rank(m["format"]), m["id"], p)
             for m in members if m["format"] != "exp" for p in m["paths"] if os.path.isfile(p)]
    if not cands:
        task.skip_reason = tr("Fichier source introuvable sur le disque.")
        return task
    bad, _r, _i, path = min(cands)
    fmt = os.path.splitext(path)[1][1:].lower()
    task.source_path = path
    if fmt == "vip":
        task.skip_reason = tr("Format VIP non convertible.")
        return task
    if bad:
        task.skip_reason = tr("Format illisible : fichier corrompu ou variante non prise en charge.")
        return task
    directory = os.path.dirname(path)
    if not os.access(directory, os.W_OK | os.X_OK):
        task.skip_reason = tr("Dossier en lecture seule : conversion impossible à côté de l'original.")
        return task
    taken = reserved.setdefault(source_guard.canon(directory), _listing(directory))
    stem = _free_stem(_clean_stem(os.path.splitext(os.path.basename(path))[0]), taken)
    for e in EXTS:
        taken.add((stem + e).casefold())
    task.target_exp, task.target_inf, task.target_bmp = (os.path.join(directory, stem + e) for e in EXTS)
    return task


def plan_conversions(db: Database, unit_or_card_ids: Sequence[int]) -> list[ConversionTask]:
    """Une tâche par carte (les doublons et les membres sont ramenés au chef ; une famille donne une tâche
    par carte). Source = meilleur format couleur présent sur disque (PES/JEF/VP3/HUS… avant DST). Les
    cartes non convertibles ont `skip_reason` renseigné (aucune cible)."""
    reserved: dict[str, set[str]] = {}
    return [_plan_one(db, lead, reserved) for lead in _cards(db, list(unit_or_card_ids))]


def unit_cards(db: Database, unit_id: int) -> list[int]:
    """Cartes (chefs) que `plan_conversions` traitera pour cette unité : l'UI s'en sert pour rattacher
    l'avancement de chaque tâche à la vignette affichée (une famille de tailles = plusieurs cartes)."""
    return _cards(db, [unit_id])


# --- exécution -------------------------------------------------------------------------------------------
class _Cancelled(Exception):
    pass


def _part(path: str) -> str:
    """Temporaire caché à nom UNIQUE (pid + jeton aléatoire) : jamais un fichier préexistant de l'utilisateur."""
    token = f"{os.getpid()}-{secrets.token_hex(4)}"
    return os.path.join(os.path.dirname(path), f".{token}.{os.path.basename(path)}.part")


def _unlink(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def _fingerprint(path: str) -> tuple[int, int]:
    st = os.stat(path)
    return st.st_size, st.st_mtime_ns


def _verify(payload_exp: bytes, design) -> None:
    """Relecture de l'EXP produit : points > 0 et dimensions à ±1 mm de la source."""
    back = parse_exp(payload_exp)
    if not back.ok or back.stitch_count <= 0:
        raise BerninaExportError(tr("Conversion refusée : le fichier converti est illisible ou vide."))
    for name, a, b in (("largeur", design.width_mm, back.width_mm), ("hauteur", design.height_mm, back.height_mm)):
        if a is not None and b is not None and abs(a - b) > DIM_TOLERANCE_MM:
            msg = (tr("Conversion refusée : largeur différente après relecture ({a} mm → {b} mm).", a=f"{a:.1f}", b=f"{b:.1f}")
                   if name == "largeur" else
                   tr("Conversion refusée : hauteur différente après relecture ({a} mm → {b} mm).", a=f"{a:.1f}", b=f"{b:.1f}"))
            raise BerninaExportError(msg)


def _publish(tmp: str, final: str) -> None:
    """Publie sans jamais remplacer : lien dur (FileExistsError si pris), sinon (FAT…) renommage après
    contrôle d'absence."""
    try:
        os.link(tmp, final)
    except FileExistsError:
        raise
    except OSError:
        if os.path.lexists(final):
            raise FileExistsError(final) from None
        os.replace(tmp, final)
        return
    _unlink(tmp)


def _convert_one(task: ConversionTask, cancel: threading.Event | None,
                 report: Callable[[float, str], None]) -> ConversionResult:
    res = ConversionResult(task.card_id, False, source_path=task.source_path)
    src = task.source_path
    targets = {".EXP": task.target_exp, ".INF": task.target_inf, ".BMP": task.target_bmp}
    tmps: dict[str, str] = {}
    published: list[str] = []

    def check() -> None:
        if cancel is not None and cancel.is_set():
            raise _Cancelled()

    try:
        check()
        report(0.05, tr("Préparation"))
        before = _fingerprint(src)
        frac = {"read": 0.2, "convert": 0.6, "colors": 0.7, "verify": 0.8}
        text = {"read": tr("Lecture"), "convert": tr("Conversion"), "colors": tr("Couleurs"), "verify": tr("Vérification")}

        def stage(s: str) -> None:
            report(frac[s], text[s])
            check()

        prep = prepare_trio(src, cancel=cancel, stage=stage)
        _verify(prep.payload[".EXP"], prep.design)
        if _fingerprint(src) != before:
            raise BerninaExportError(tr("Le fichier source a changé pendant la conversion : rien n'a été écrit."))
        for ext, tgt in targets.items():            # garde : nouveaux .EXP/.INF/.BMP à côté de la source
            source_guard.allow_conversion_write(tgt, src)
        report(0.85, tr("Écriture"))
        for ext in (".INF", ".BMP", ".EXP"):
            check()
            tmp = _part(targets[ext])
            source_guard.allow_conversion_write(tmp, src, temp=True)
            with open(tmp, "xb") as f:               # exclusif : jamais d'écrasement ni de suppression d'un tiers
                tmps[ext] = tmp                      # créé par nous : nettoyé en cas d'échec
                f.write(prep.payload[ext])
                f.flush()
                os.fsync(f.fileno())
        for ext in (".INF", ".BMP", ".EXP"):         # l'EXP en dernier : un scan qui le voit trouve ses compagnons
            check()
            source_guard.allow_conversion_write(targets[ext], src)
            _publish(tmps[ext], targets[ext])
            published.append(targets[ext])
        for ext, tgt in targets.items():
            with open(tgt, "rb") as f:
                if f.read() != prep.payload[ext]:
                    raise BerninaExportError(tr("Contrôle d'écriture échoué pour {name}.", name=os.path.basename(tgt)))
        res.ok, res.written_paths = True, [targets[".EXP"], targets[".INF"], targets[".BMP"]]
        res.warnings, res.color_source = list(prep.warnings), prep.color_source
        report(1.0, "Terminé")
    except (_Cancelled, BerninaExportCancelled):
        res.error = tr("Annulé : aucun fichier n'a été conservé.")
        res.skipped = True
    except source_guard.ConversionWriteRefused as exc:
        res.error = str(exc)
    except FileExistsError as exc:
        res.error = tr("Conversion refusée : « {name} » existe déjà (aucun écrasement).", name=os.path.basename(str(exc)))
    except BerninaExportError as exc:
        res.error = str(exc)
    except OSError as exc:
        res.error = tr("Écriture impossible : {reason}.", reason=exc.strerror or exc)
    except Exception as exc:  # noqa: BLE001 - une erreur par fichier ne stoppe pas le lot
        res.error = tr("Conversion impossible : {kind}.", kind=type(exc).__name__)
    finally:
        for t in tmps.values():
            _unlink(t)
    if not res.ok:
        for p in published:                          # tout ou rien : seulement ce que nous avons créé
            _unlink(p)
        res.written_paths = []
    return res


def run_conversions(tasks: Sequence[ConversionTask], cancel: threading.Event | None = None,
                    progress: ProgressCb | None = None) -> ConversionReport:
    """Exécute les tâches une à une. `progress(task_index, task_fraction, overall_fraction, status)` est
    appelé à chaque étape (0.05 préparation, 0.2 lecture, 0.6 conversion, 0.7 couleurs, 0.8 vérification,
    0.85 écriture, 1.0 terminé). Annulation entre deux fichiers et au milieu d'un fichier (rien n'est
    conservé du fichier en cours ; les motifs déjà convertis restent)."""
    report = ConversionReport()
    n = max(1, len(tasks))

    def emit(i: int, frac: float, status: str) -> None:
        if progress is not None:
            progress(i, frac, min(1.0, (i + frac) / n), status)

    for i, task in enumerate(tasks):
        if cancel is not None and cancel.is_set():
            report.cancelled = True
            report.results.append(ConversionResult(task.card_id, False, error=tr("Annulé."),
                                                   source_path=task.source_path, skipped=True))
            continue
        if task.skip_reason is not None:
            report.results.append(ConversionResult(task.card_id, False, error=task.skip_reason,
                                                   source_path=task.source_path, skipped=True))
            emit(i, 1.0, "Ignoré")
            continue
        r = _convert_one(task, cancel, lambda f, s, i=i: emit(i, f, s))
        if r.skipped:                                # annulée en cours de fichier
            report.cancelled = True
        else:
            emit(i, 1.0, "Terminé" if r.ok else "Échec")
        report.results.append(r)
    return report
