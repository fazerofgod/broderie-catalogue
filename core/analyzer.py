"""Analyse des motifs indexés : statistiques, couleurs et compagnons (sans Qt).

Passe annulable et reprenable : les résultats sont écrits par lots (BEGIN IMMEDIATE), un motif
dont `analyzed_version` est à jour n'est pas relu. Lecture en threads (pas de processus).
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

from core import design_check, inf, palettes
from core.db import Database
from core.formats import Design, read_design
from core.hashing import sha256_file
from core.i18n import tr
from core.logging_setup import get_logger

log = get_logger("analyzer")
ProgressCb = Callable[[int, int, str], None]

ANALYZER_VERSION = 2       # 2 : points équivalents (temps de broderie)


@dataclass
class AnalysisResult:
    total: int = 0                      # motifs à analyser au démarrage
    analyzed: int = 0                   # motifs traités (succès, erreurs et non prévisualisables)
    errors: int = 0
    unsupported: int = 0                # formats listés mais non prévisualisables (VIP)
    with_warnings: int = 0
    cancelled: bool = False
    stale: int = 0                      # résultats écartés : fichier modifié pendant l'analyse
    seconds: float = 0.0
    analyzed_by_format: dict[str, int] = field(default_factory=dict)
    errors_by_format: dict[str, int] = field(default_factory=dict)
    unsupported_by_format: dict[str, int] = field(default_factory=dict)
    warnings_by_format: dict[str, int] = field(default_factory=dict)


@dataclass
class _Job:
    pid: int
    fmt: str
    title: str
    paths: list[tuple[int, str, str]]       # (folder_id, racine, chemin relatif POSIX)
    sha: str = ""                            # empreinte du motif au moment de la sélection


@dataclass
class _Outcome:
    job: _Job
    design: Design
    colors: list[tuple]            # idx, origin, rgb, brand, ref, name, points
    companions: list[tuple[int, str, str, int, int]]       # folder_id, rel, kind, mtime_ns, primary
    warnings: list[str]
    retry: bool = False
    read_sha: str | None = None       # empreinte du contenu réellement lu (None : instable)
    inf_states: dict[str, tuple] = field(default_factory=dict)   # rel du .inf -> (statut, format, détail, fils json)


def _now_mtime(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0


class Analyzer:
    def __init__(self, db: Database, batch_size: int = 50, workers: int = 2) -> None:
        self._db = db
        self._batch = max(1, batch_size)
        self._workers = max(1, workers)

    # --- sélection -----------------------------------------------------------------------
    _CANDIDATES = (
        "SELECT p.id, p.format, p.title, p.sha256 FROM pattern p WHERE (p.analyzed_version < ? OR ?=1) "
        "AND EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=p.id "
        "AND pf.missing_since IS NULL AND NOT EXISTS (SELECT 1 FROM source_folder sf WHERE "
        "sf.id=pf.folder_id AND sf.synthetic=1)) ORDER BY p.id")

    def pending_count(self) -> int:
        row = self._db.connection().execute(
            "SELECT count(*) FROM (" + self._CANDIDATES + ")", (ANALYZER_VERSION, 0)).fetchone()
        return int(row[0])

    def _jobs(self, force: bool) -> list[_Job]:
        conn = self._db.connection()
        rows = conn.execute(self._CANDIDATES, (ANALYZER_VERSION, int(force))).fetchall()
        return [_Job(r["id"], r["format"], r["title"], [], r["sha256"]) for r in rows]

    def _fill_paths(self, jobs: list[_Job]) -> None:
        conn = self._db.connection()
        for j in jobs:
            rows = conn.execute(
                "SELECT pf.folder_id, sf.path, pf.rel_path FROM pattern_file pf "
                "JOIN source_folder sf ON sf.id=pf.folder_id "
                "WHERE pf.pattern_id=? AND pf.missing_since IS NULL "
                "ORDER BY sf.path, pf.rel_path", (j.pid,)).fetchall()
            j.paths = [(r["folder_id"], r["path"], r["rel_path"]) for r in rows]

    # --- exécution ----------------------------------------------------------------------
    def run(self, callback: ProgressCb | None = None, cancel: threading.Event | None = None,
            force: bool = False) -> AnalysisResult:
        t0 = time.monotonic()
        res = AnalysisResult()
        jobs = self._jobs(force)
        res.total = len(jobs)
        finder = palettes.CompanionFinder()
        done = 0
        conn = self._db.connection()
        with ThreadPoolExecutor(max_workers=self._workers, thread_name_prefix="analyse") as pool:
            for start in range(0, len(jobs), self._batch):
                if cancel is not None and cancel.is_set():
                    res.cancelled = True
                    break
                chunk = jobs[start:start + self._batch]
                self._fill_paths(chunk)
                futures = [pool.submit(self._analyze, j, finder, cancel) for j in chunk]
                outcomes: list[_Outcome] = []
                for fut in futures:
                    out = fut.result()
                    if out is None:
                        res.cancelled = True
                        continue
                    outcomes.append(out)
                self._write(conn, outcomes, res)
                for out in outcomes:
                    done += 1
                    if callback:
                        j = out.job
                        callback(done, res.total, os.path.join(*j.paths[0][1:]) if j.paths else j.title)
                if res.cancelled:
                    break
        res.seconds = time.monotonic() - t0
        return res

    # --- travail d'un motif (thread de lecture) -----------------------------------------
    def _analyze(self, job: _Job, finder: palettes.CompanionFinder,
                 cancel: threading.Event | None) -> _Outcome | None:
        if cancel is not None and cancel.is_set():
            return None
        design: Design | None = None
        read_sha: str | None = None
        chosen: tuple[int, str, str] | None = None
        for entry in job.paths:
            folder_id, root, rel = entry
            full = os.path.join(root, *rel.split("/"))
            try:
                before = sha256_file(full)
            except OSError:
                before = None
            d = read_design(full)
            try:
                after = sha256_file(full)
            except OSError:
                after = None
            stable = before is not None and before == after
            design, chosen = d, entry
            read_sha = before if stable else None
            if not d.transient:
                break
        if design is None or chosen is None:
            return _Outcome(job, Design(format=job.fmt, error=tr("Aucun emplacement accessible."),
                                        transient=True), [], [], [], retry=True)
        out = _Outcome(job, design, [], [], list(design.warnings), retry=design.transient, read_sha=read_sha)
        if design.ok:
            self._colors_and_companions(out, finder, chosen)
        return out

    @staticmethod
    def _colors_and_companions(out: _Outcome, finder: palettes.CompanionFinder,
                               chosen: tuple[int, str, str]) -> None:
        d = out.design
        folder_id, root, rel = chosen
        full = os.path.join(root, *rel.split("/"))
        rows: dict[tuple[int, str], tuple] = {}
        for i, blk in enumerate(d.blocks):
            col = d.colors[i] if i < len(d.colors) else None
            base = palettes.default_rgb(i)
            rows[(i, "default")] = (i, "default", base, None, None,
                                    palettes.name_for_rgb(base), blk.stitches)
            if col is not None and col.origin != "default":
                rows[(i, col.origin)] = (i, col.origin, col.rgb, col.brand, col.ref,
                                         col.name, blk.stitches)
        comp = finder.find(full)
        nonempty = [i for i, b in enumerate(d.blocks) if not b.empty]
        rel_dir = rel.rsplit("/", 1)[0] + "/" if "/" in rel else ""
        primary_done = False
        for ext in palettes.PALETTE_EXTENSIONS:
            path = comp.palettes.get(ext)
            if path is None:
                continue
            applied = False
            rel_file = rel_dir + os.path.basename(path)
            try:
                if ext == "inf":
                    info = inf.read_inf(path)
                    out.inf_states[rel_file] = (info.status, info.format, info.detail, info.threads_json())
                    if info.status == inf.INVALID:
                        raise palettes.PaletteError(info.error or tr("Fichier .inf invalide."))
                    if info.status == inf.PARTIAL:
                        out.warnings.append(tr("Nuancier .inf partiel : {details}", details=" ".join(info.warnings)))
                    entries = info.entries()
                else:
                    entries = palettes.read_palette_file(path)
                mapping = palettes.match_palette(entries, len(d.blocks), nonempty)
                if mapping is None:
                    out.warnings.append(
                        tr("Nuancier .{ext} ignoré : {colors} couleurs pour {blocks} blocs.",
                           ext=ext, colors=len(entries), blocks=len(nonempty)))
                else:
                    applied = True
                    for i, e in mapping.items():
                        rows[(i, ext)] = (i, ext, e.rgb, e.brand, e.ref,
                                          e.name or palettes.name_for_rgb(e.rgb),
                                          d.blocks[i].stitches)
            except palettes.PaletteError as exc:
                out.warnings.append(tr("Nuancier .{ext} ignoré : {reason}", ext=ext, reason=exc))
            out.companions.append((folder_id, rel_dir + os.path.basename(path), "palette",
                                   _now_mtime(path), int(applied and not primary_done)))
            primary_done = primary_done or applied
        for k, path in enumerate(comp.images):
            out.companions.append((folder_id, rel_dir + os.path.basename(path), "image",
                                   _now_mtime(path), int(k == 0)))
        out.colors = list(rows.values())

    # --- écriture par lots --------------------------------------------------------------
    def _write(self, conn, outcomes: list[_Outcome], res: AnalysisResult) -> None:
        if not outcomes:
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            for out in outcomes:
                conn.execute("SAVEPOINT analyse")
                try:
                    self._store(conn, out, res)
                    conn.execute("RELEASE analyse")
                except Exception as exc:  # noqa: BLE001
                    conn.execute("ROLLBACK TO analyse")
                    conn.execute("RELEASE analyse")
                    res.errors += 1
                    log.error("Analyse non enregistrée (motif %s) : %s", out.job.pid, exc)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    @staticmethod
    def _bump(counter: dict[str, int], fmt: str) -> None:
        counter[fmt] = counter.get(fmt, 0) + 1

    def _store(self, conn, out: _Outcome, res: AnalysisResult) -> None:
        d, job = out.design, out.job
        fmt = job.fmt
        cur = conn.execute("SELECT sha256 FROM pattern WHERE id=?", (job.pid,)).fetchone()
        if cur is None or cur["sha256"] != job.sha or (out.read_sha is not None and out.read_sha != job.sha) \
                or (out.read_sha is None and not d.transient and d.ok):
            res.stale += 1        # contenu modifié pendant l'analyse : rien n'est écrit, nouvelle passe au prochain scan
            return
        res.analyzed += 1
        self._bump(res.analyzed_by_format, fmt)
        warning = "\n".join(dict.fromkeys(out.warnings)) or None
        conn.execute("DELETE FROM color_block WHERE pattern_id=? AND origin<>'manual'", (job.pid,))
        conn.execute("DELETE FROM companion_file WHERE pattern_id=?", (job.pid,))
        if not d.ok:
            if d.previewable:
                res.errors += 1
                self._bump(res.errors_by_format, fmt)
            else:
                res.unsupported += 1
                self._bump(res.unsupported_by_format, fmt)
            version = None if out.retry else ANALYZER_VERSION
            conn.execute(
                "UPDATE pattern SET stitch_count=NULL, jump_count=NULL, trim_count=NULL, weighted_stitches=NULL, "
                "color_changes=NULL, color_count=NULL, width_mm=NULL, height_mm=NULL, "
                "parse_error=?, parse_warning=?, analyzed_version=COALESCE(?, analyzed_version) "
                "WHERE id=?", (d.error, warning, version, job.pid))
            return
        if warning:
            res.with_warnings += 1
            self._bump(res.warnings_by_format, fmt)
        w = round(d.width_mm, 1) if d.width_mm is not None else None
        h = round(d.height_mm, 1) if d.height_mm is not None else None
        conn.execute(
            "UPDATE pattern SET stitch_count=?, jump_count=?, trim_count=?, color_changes=?, "
            "color_count=?, width_mm=?, height_mm=?, parse_error=NULL, parse_warning=?, "
            "analyzed_version=?, weighted_stitches=? WHERE id=?",
            (d.stitch_count, d.jump_count, d.trim_count, d.color_changes, d.color_count, w, h,
             warning, ANALYZER_VERSION, round(design_check.weighted_stitches(d), 1), job.pid))
        sig = str(len(d.blocks))
        conn.executemany(
            "INSERT OR REPLACE INTO color_block(pattern_id, idx, origin, rgb, thread_brand, "
            "thread_ref, layout_sig, stitch_count, name) VALUES(?,?,?,?,?,?,?,?,?)",
            [(job.pid, i, origin, rgb, brand, ref, sig, st, name)
             for (i, origin, rgb, brand, ref, name, st) in out.colors])
        conn.executemany(
            "INSERT INTO companion_file(pattern_id, folder_id, rel_path, kind, mtime_ns, "
            "is_primary, approximate, inf_status, inf_format, inf_detail, inf_threads_json) "
            "VALUES(?,?,?,?,?,?,0,?,?,?,?)",
            [(job.pid, fid, rel, kind, mt, prim, *out.inf_states.get(rel, (None,) * 4))
             for (fid, rel, kind, mt, prim) in out.companions])
