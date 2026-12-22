"""Tâche d'étiquetage automatique (sans Qt) : nom de fichier + reconnaissance visuelle locale.

Pour chaque carte chef (`pattern.lead_id IS NULL`) sans empreinte à jour : rendu, empreinte SigLIP
(stockée en float16), classement, fusion avec le nom, application (`TagRepo.apply_auto`). Idempotente,
annulable, par lots ; ne bloque jamais si le modèle est absent ou corrompu (les étiquettes tirées du
nom sont posées quand même).
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol

import numpy as np

from core import autotags, palettes, vision
from core.db import Database, immediate
from core.formats.reader import read_design
from core.i18n import tr
from core.logging_setup import get_logger
from core.preview.renderer import render_design
from core.repos.motifs import MotifRepo
from core.repos.tags import TagRepo

log = get_logger("autotag_job")

BATCH = 50
RENDER_SIZE = vision.INPUT_SIZE


class Encoder(Protocol):
    def embed(self, image) -> np.ndarray: ...


@dataclass
class JobResult:
    total: int = 0                  # cartes examinées
    processed: int = 0              # cartes traitées (étiquettes du nom et/ou vision)
    embedded: int = 0               # empreintes calculées
    tags_added: int = 0             # nouvelles étiquettes automatiques visibles
    new_tags: list[str] = field(default_factory=list)       # étiquettes créées par ce lot
    new_families: list[str] = field(default_factory=list)   # catégories créées par ce lot
    cancelled: bool = False
    vision_available: bool = True
    messages: list[str] = field(default_factory=list)


def _todo_where(scope: list[int] | None, reclassify: bool) -> tuple[str, list]:
    sql = "FROM pattern p LEFT JOIN pattern_vision v ON v.pattern_id=p.id WHERE p.lead_id IS NULL"
    args: list = []
    if not reclassify:
        sql += " AND (v.pattern_id IS NULL OR v.version<>?)"
        args.append(vision.EMBED_VERSION)
    if scope is not None:
        sql += " AND p.id IN (%s)" % ",".join("?" * len(scope))
        args += scope
    return sql, args


def _chiefs(db: Database, scope: list[int] | None, after: int, limit: int, reclassify: bool) -> list:
    """Prochain lot de chefs à traiter (pagination par id)."""
    where, args = _todo_where(scope, reclassify)
    return db.connection().execute(f"SELECT p.id, p.title {where} AND p.id>? ORDER BY p.id LIMIT ?",
                                   [*args, after, limit]).fetchall()


def _path_of(db: Database, pattern_id: int) -> str | None:
    r = db.connection().execute(
        "SELECT sf.path AS root, pf.rel_path AS rel FROM pattern_file pf JOIN source_folder sf "
        "ON sf.id=pf.folder_id WHERE pf.pattern_id=? AND pf.missing_since IS NULL ORDER BY pf.id LIMIT 1",
        (pattern_id,)).fetchone()
    return None if r is None else os.path.join(r["root"], *r["rel"].split("/"))


def _render(db: Database, motifs: MotifRepo, pattern_id: int, info: dict):
    """Rendu RGBA 224 px du motif avec ses couleurs effectives ; None si illisible/sans fichier."""
    path = _path_of(db, pattern_id)
    if path is None or not os.path.isfile(path):
        info["transient"] = True                     # volume/NAS indisponible : à réessayer, pas de marqueur permanent
        return None
    design = read_design(path)
    if not design.ok or design.bounds is None:
        info["transient"] = design.transient
        return None
    by_idx = {c.idx: c.rgb for c in motifs.colors(pattern_id)}
    colors = [by_idx.get(i, palettes.default_rgb(i)) for i in range(max(1, len(design.blocks)))]
    return render_design(design, colors, size=RENDER_SIZE)


def _ids(db: Database, table: str) -> set[int]:
    return {r[0] for r in db.connection().execute(f"SELECT id FROM {table}")}


def _run(db: Database, cancel: threading.Event | None = None,
        progress: Callable[[int, int], None] | None = None, scope: Iterable[int] | None = None,
        *, encoder: Encoder | None = None, reclassify: bool = False, batch: int = BATCH,
        sensitivity: str | None = None, on_event: Callable[[dict], None] | None = None) -> JobResult:
    """Étiquette les cartes chefs ; `progress(fait, total)` ; `scope` : ids de chefs à restreindre.

    `on_event(dict)` : retour en direct, `start` avant chaque carte puis `done` (image, trouvé, meilleure
    piste, étiquettes placées, ajouts, note, erreur).

    `encoder` (tests) remplace le modèle embarqué. `reclassify` : re-classe aussi les cartes déjà
    encodées, depuis l'empreinte stockée (sans ré-inférence) — après un changement de vocabulaire.
    """
    res = JobResult()
    tag_ids, fam_ids = _ids(db, "tag"), _ids(db, "tag_family")
    try:
        return _run_body(db, res, cancel, progress, scope, encoder, reclassify, batch, sensitivity, on_event)
    finally:
        c = db.connection()
        res.new_tags = sorted(r["name"] for r in c.execute("SELECT id, name FROM tag") if r["id"] not in tag_ids)
        res.new_families = sorted(r["name"] for r in c.execute("SELECT id, name FROM tag_family")
                                  if r["id"] not in fam_ids)


def _run_body(db, res, cancel, progress, scope, encoder, reclassify, batch, sensitivity, on_event):
    tags, motifs = TagRepo(db), MotifRepo(db)
    limits = vision.thresholds(sensitivity)
    scope_ids = None if scope is None else sorted(set(scope))
    if scope_ids is not None and not scope_ids:
        return res
    vocab = None
    enc: Encoder | None = encoder
    if enc is None:
        if vision.available():
            enc = vision.get_model()
        else:
            res.vision_available = False
            res.messages.append(tr("Modèle de reconnaissance visuelle introuvable : tags tirés du nom seulement."))
    if enc is not None:
        try:
            vocab = vision.get_vocabulary()
        except vision.VisionError as exc:
            enc, res.vision_available = None, False
            res.messages.append(tr("{reason} Tags tirés du nom seulement.", reason=exc))
    where, args = _todo_where(scope_ids, reclassify)
    res.total = total = db.connection().execute(f"SELECT count(*) {where}", args).fetchone()[0]
    last = 0
    while True:
        rows = _chiefs(db, scope_ids, last, max(1, batch), reclassify)
        if not rows:
            break
        for r in rows:
            if cancel is not None and cancel.is_set():
                res.cancelled = True
                return res
            pid = last = int(r["id"])
            found: list = []
            info: dict = {}
            if on_event is not None:
                unit = motifs.unit_of(pid)
                on_event({"type": "start", "pid": pid, "unit": unit, "title": r["title"]})
            if enc is not None and vocab is not None:
                try:
                    out = _vision_for(db, motifs, enc, vocab, pid, limits, info)
                    if out is not None:
                        computed, found = out
                        res.embedded += int(computed)
                except vision.VisionError as exc:
                    enc, res.vision_available = None, False
                    info["error"] = str(exc)
                    res.messages.append(tr("{reason} Tags tirés du nom seulement.", reason=exc))
                except Exception as exc:        # un motif illisible ne doit pas arrêter le lot
                    info["error"] = str(exc) or type(exc).__name__
                    log.warning("Vision ignorée pour le motif %s : %s", pid, exc)
            added = tags.apply_auto(pid, autotags.suggest(r["title"], found))
            res.tags_added += added
            if on_event is not None:
                on_event({"type": "done", "pid": pid, "unit": unit, "title": r["title"],
                          "image": info.get("image"), "found": found, "best": info.get("best"),
                          "placed": tags.auto_placed(pid), "added": added, "note": info.get("note"),
                          "error": info.get("error")})
            res.processed += 1
            if progress is not None:
                progress(res.processed, total)
    return res


def run(db: Database, cancel: threading.Event | None = None,
        progress: Callable[[int, int], None] | None = None, scope: Iterable[int] | None = None,
        *, encoder: Encoder | None = None, reclassify: bool = False, batch: int = BATCH,
        release: bool = True, sensitivity: str | None = None,
        on_event: Callable[[dict], None] | None = None) -> JobResult:
    """Voir `_run`. `release` (défaut) libère le modèle embarqué en fin de lot (mémoire) ;
    `sensitivity` : « prudente » | « normale » (défaut) | « large » (seuils de `vision.SENSITIVITY`)."""
    try:
        return _run(db, cancel, progress, scope, encoder=encoder, reclassify=reclassify, batch=batch,
                    sensitivity=sensitivity, on_event=on_event)
    finally:
        if release and encoder is None:
            vision.release()


def _vision_for(db: Database, motifs: MotifRepo, enc: Encoder, vocab: vision.Vocabulary, pid: int,
                limits: tuple[float, float] = (vision.MIN_SCORE, vision.MIN_MARGIN),
                info: dict | None = None):
    """(calculée?, résultats classés) ou None si pas de rendu possible. Réutilise l'empreinte à jour.
    `info` (facultatif) reçoit `image`, `best`, `note` pour le retour en direct."""
    info = {} if info is None else info
    conn = db.connection()
    row = conn.execute("SELECT version, embedding FROM pattern_vision WHERE pattern_id=?", (pid,)).fetchone()
    if row is not None and row["version"] == vision.EMBED_VERSION:
        if not row["embedding"]:
            info["note"] = tr("aperçu impossible : fichier absent ou illisible")
            return None                              # marqueur « aucun rendu possible » : pas relu
        try:
            old = vision.unpack_embedding(row["embedding"])
            found = vision.classify(old, 3, vocab, *limits)
            info["best"] = vision.best(old, vocab)
            info["note"] = tr("empreinte déjà calculée")
            return False, found
        except ValueError:
            pass                                     # empreinte corrompue : recalcul
    img = _render(db, motifs, pid, info)
    info["image"] = img
    if img is None:
        info["note"] = tr("aperçu impossible : fichier absent ou illisible")
        if info.get("transient"):
            return None
        with immediate(conn) as c:                   # marqueur : empreinte vide à la version courante
            c.execute("INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?,?,?) "
                      "ON CONFLICT(pattern_id) DO UPDATE SET version=excluded.version, "
                      "embedding=excluded.embedding", (pid, vision.EMBED_VERSION, b""))
        return None
    emb = enc.embed(img)
    with immediate(conn) as c:
        c.execute("INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?,?,?) "
                  "ON CONFLICT(pattern_id) DO UPDATE SET version=excluded.version, "
                  "embedding=excluded.embedding, computed_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')",
                  (pid, vision.EMBED_VERSION, vision.pack_embedding(emb)))
    info["best"] = vision.best(emb, vocab)
    return True, vision.classify(emb, 3, vocab, *limits)
