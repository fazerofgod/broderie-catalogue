"""Indexation des fichiers de motifs (13 formats) des dossiers sources (sans parsing des points)."""
from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from core.db import Database
from core.external_import import strip_date
from core.formats.registry import extension_of, is_pattern_name as _is_pattern_name
from core.textutil import normalize_spaces
from core.logging_setup import get_logger
from core.repos.origins import tag_imported
from core.variants import Variant, group_key, kind_of_ext

log = get_logger("indexer")
ProgressCb = Callable[[int, int, str], None]


@dataclass
class ScanResult:
    files_seen: int = 0
    files_hashed: int = 0
    new_patterns: int = 0
    marked_missing: int = 0
    errors: int = 0
    cancelled: bool = False
    inaccessible: list[str] = field(default_factory=list)
    analysis: object | None = None      # core.analyzer.AnalysisResult si l'analyse a suivi


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: str, cancel: threading.Event | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            if cancel is not None and cancel.is_set():
                raise InterruptedError
            h.update(chunk)
    return h.hexdigest()


def is_pattern_name(name: str) -> bool:
    """Fichier de motif : l'une des 13 extensions (dst emd exp hus jef pcs pec pes sew shv vip vp3 xxx)."""
    return _is_pattern_name(name)


def enumerate_exp(root: str, cancel: threading.Event | None = None) -> tuple[list[str], bool]:
    """Énumère les motifs (tous formats ; nom historique conservé).

    Retourne (chemins relatifs POSIX, parcours_complet)."""
    found: list[str] = []
    complete = True

    def onerror(exc: OSError) -> None:
        nonlocal complete
        complete = False
        log.warning("Dossier illisible : %s", exc)

    for dirpath, dirnames, filenames in os.walk(root, onerror=onerror):
        if cancel is not None and cancel.is_set():
            return found, False
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if is_pattern_name(name):
                full = os.path.join(dirpath, name)
                found.append(os.path.relpath(full, root).replace(os.sep, "/"))
    return found, complete


def enumerate_variants(root: str, cancel: threading.Event | None = None
                       ) -> tuple[list[Variant], bool]:
    """Variantes (autres formats, .inf, images) avec leur stat, sans hachage ni lecture.
    Retourne (variantes, parcours_complet) ; une erreur de stat rend le parcours incomplet
    (le fichier existe peut-être encore : on ne supprime rien sur cette base)."""
    found: list[Variant] = []
    complete = True

    def onerror(exc: OSError) -> None:
        nonlocal complete
        complete = False
        log.warning("Dossier illisible : %s", exc)

    for dirpath, dirnames, filenames in os.walk(root, onerror=onerror):
        if cancel is not None and cancel.is_set():
            return found, False
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.startswith("."):
                continue
            ext = os.path.splitext(name)[1][1:].lower()
            kind = kind_of_ext(ext)
            if kind is None:
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                st = os.stat(full)
            except OSError as exc:
                complete = False
                log.warning("Variante ignorée (stat) %s : %s", rel, exc)
                continue
            found.append(Variant(0, rel, ext, kind, group_key(rel), st.st_size, st.st_mtime_ns))
    return found, complete


def _merge_notes(conn, new_id: int, old_id: int) -> None:
    """Notes de l'ancien motif reportées sur le nouveau (fusionnées si elles diffèrent)."""
    old = (conn.execute("SELECT notes FROM pattern WHERE id=?", (old_id,)).fetchone() or [""])[0] or ""
    new = (conn.execute("SELECT notes FROM pattern WHERE id=?", (new_id,)).fetchone() or [""])[0] or ""
    if not old.strip() or normalize_spaces(old) in normalize_spaces(new):
        return
    merged = old.strip() if not new.strip() else f"{new.strip()}\n\n{old.strip()}"
    conn.execute("UPDATE pattern SET notes=? WHERE id=?", (merged, new_id))


@dataclass
class _Prepared:
    rel: str
    full: str
    size: int
    mtime_ns: int
    digest: str | None          # None : fichier inchangé d'après (taille, mtime)


class Indexer:
    def __init__(self, db: Database, batch_size: int = 100) -> None:
        self._db = db
        self._batch = max(1, batch_size)

    def scan(self, callback: ProgressCb | None = None,
             cancel: threading.Event | None = None) -> ScanResult:
        res = ScanResult()
        conn = self._db.connection()
        folders = conn.execute(
            "SELECT id, path FROM source_folder WHERE enabled=1 AND synthetic=0 ORDER BY path").fetchall()
        excluded = {r[0] for r in conn.execute("SELECT path FROM excluded_path")}
        plans: list[tuple[int, str, list[str], bool, list[Variant], bool]] = []
        for f in folders:
            root = f["path"]
            if not os.path.isdir(root) or not os.access(root, os.R_OK | os.X_OK):
                res.inaccessible.append(root)
                log.warning("Dossier source inaccessible, ignoré : %s", root)
                continue
            files, complete = enumerate_exp(root, cancel)
            files = [r for r in files if os.path.join(root, *r.split("/")) not in excluded]   # motifs retirés du catalogue
            variants, v_complete = enumerate_variants(root, cancel)
            plans.append((f["id"], root, files, complete, variants, v_complete))
        total = sum(len(p[2]) for p in plans)
        done = 0
        for folder_id, root, files, complete, variants, v_complete in plans:
            seen: set[str] = set()
            for start in range(0, len(files), self._batch):
                # 1) hors transaction : lecture des métadonnées et hachage (jamais sous verrou)
                prepared: list[_Prepared] = []
                for rel in files[start:start + self._batch]:
                    if cancel is not None and cancel.is_set():
                        res.cancelled = True
                        break
                    seen.add(rel)
                    full = os.path.join(root, *rel.split("/"))
                    try:
                        prep = self._prepare(conn, folder_id, rel, full, res, cancel)
                        if prep is not None:
                            prepared.append(prep)
                    except InterruptedError:
                        res.cancelled = True
                        break
                    except Exception as exc:  # une erreur par fichier ne stoppe pas le scan
                        res.errors += 1
                        log.error("Fichier ignoré %s : %s", rel, exc)
                    done += 1
                    res.files_seen += 1
                    if callback:
                        callback(done, total, full)
                # 2) transaction courte : écritures seulement
                self._write_batch(conn, folder_id, prepared, res)
                if res.cancelled:
                    break
            if not res.cancelled:
                self._refresh_companions(conn, folder_id, root)
                self._sync_variants(conn, folder_id, variants,
                                    v_complete and not (cancel is not None and cancel.is_set()))
            if not res.cancelled:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if complete and os.path.isdir(root):
                        self._mark_missing(conn, folder_id, seen, res)
                    conn.execute("UPDATE source_folder SET last_scan=? WHERE id=?",
                                 (_now(), folder_id))
                    conn.execute("COMMIT")
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
            if res.cancelled:
                break
        return res

    def _sync_variants(self, conn, folder_id: int, variants: list[Variant],
                       complete: bool) -> None:
        """Upsert des variantes par lots (transactions courtes) ; suppression des disparues
        seulement si le parcours est complet. Une erreur ici n'interrompt pas l'indexation."""
        try:
            for start in range(0, len(variants), self._batch):
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.executemany(
                        "INSERT INTO variant_file(folder_id, rel_path, ext, kind, group_key, size, "
                        "mtime_ns) VALUES(?,?,?,?,?,?,?) ON CONFLICT(folder_id, rel_path) DO UPDATE "
                        "SET ext=excluded.ext, kind=excluded.kind, group_key=excluded.group_key, "
                        "size=excluded.size, mtime_ns=excluded.mtime_ns",
                        [(folder_id, v.rel_path, v.ext, v.kind, v.group_key, v.size, v.mtime_ns)
                         for v in variants[start:start + self._batch]])
                    conn.execute("COMMIT")
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
            if complete:
                seen = {v.rel_path for v in variants}
                gone = [(r["id"],) for r in conn.execute(
                    "SELECT id, rel_path FROM variant_file WHERE folder_id=?", (folder_id,))
                    if r["rel_path"] not in seen]
                for start in range(0, len(gone), self._batch):
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        conn.executemany("DELETE FROM variant_file WHERE id=?",
                                         gone[start:start + self._batch])
                        conn.execute("COMMIT")
                    except BaseException:
                        if conn.in_transaction:
                            conn.execute("ROLLBACK")
                        raise
        except Exception as exc:  # noqa: BLE001 - les variantes sont accessoires
            log.error("Variantes non enregistrées (dossier %s) : %s", folder_id, exc)

    def _write_batch(self, conn, folder_id: int, prepared: list["_Prepared"],
                     res: ScanResult) -> None:
        if not prepared:
            return
        conn.execute("BEGIN IMMEDIATE")
        try:
            for prep in prepared:
                conn.execute("SAVEPOINT file_write")
                try:
                    self._apply(conn, folder_id, prep, res)
                    conn.execute("RELEASE file_write")
                except Exception as exc:  # noqa: BLE001
                    conn.execute("ROLLBACK TO file_write")
                    conn.execute("RELEASE file_write")
                    res.errors += 1
                    log.error("Fichier ignoré %s : %s", prep.rel, exc)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def _prepare(self, conn, folder_id: int, rel: str, full: str, res: ScanResult,
                 cancel) -> "_Prepared | None":
        """Hors transaction : stat + hachage si le fichier est nouveau ou modifié."""
        st = os.stat(full)
        row = conn.execute(
            "SELECT size, mtime_ns FROM pattern_file WHERE folder_id=? AND rel_path=?",
            (folder_id, rel)).fetchone()
        digest = None
        if not (row and row["size"] == st.st_size and row["mtime_ns"] == st.st_mtime_ns):
            digest = sha256_file(full, cancel)
            res.files_hashed += 1
        return _Prepared(rel, full, st.st_size, st.st_mtime_ns, digest)

    def _apply(self, conn, folder_id: int, prep: "_Prepared", res: ScanResult) -> None:
        rel = prep.rel
        row = conn.execute(
            "SELECT id, pattern_id, size, mtime_ns FROM pattern_file "
            "WHERE folder_id=? AND rel_path=?", (folder_id, rel)).fetchone()
        unchanged = bool(row and row["size"] == prep.size and row["mtime_ns"] == prep.mtime_ns)
        if unchanged:
            conn.execute("UPDATE pattern_file SET missing_since=NULL WHERE id=?", (row["id"],))
            return
        if prep.digest is None:
            return          # modifié entre la préparation et l'écriture : repris au prochain scan
        digest = prep.digest
        old_pid = row["pattern_id"] if row else None
        old = conn.execute("SELECT id, sha256 FROM pattern WHERE id=?", (old_pid,)).fetchone() \
            if old_pid is not None else None
        title = os.path.splitext(os.path.basename(prep.full))[0]
        if rel.replace(os.sep, "/").startswith("_external/"):
            title = strip_date(title)               # `_AAAA-MM-JJ` ajouté par l'import externe ; fichiers utilisateur intacts
        if old is not None and old["sha256"] != digest:
            pid = self._carry_over(conn, row["id"], old["id"], digest, title, res,
                                   extension_of(prep.full))
        else:
            cur = conn.execute(
                "INSERT OR IGNORE INTO pattern(sha256, title, format) VALUES(?,?,?)",
                (digest, title, extension_of(prep.full)))
            if cur.rowcount:
                res.new_patterns += 1
                tag_imported(conn, digest)          # provenance enregistrée avant l'indexation
            pid = conn.execute("SELECT id FROM pattern WHERE sha256=?", (digest,)).fetchone()["id"]
        conn.execute(
            "INSERT INTO pattern_file(pattern_id, folder_id, rel_path, size, mtime_ns, missing_since) "
            "VALUES(?,?,?,?,?,NULL) ON CONFLICT(folder_id, rel_path) DO UPDATE SET "
            "pattern_id=excluded.pattern_id, size=excluded.size, "
            "mtime_ns=excluded.mtime_ns, missing_since=NULL",
            (pid, folder_id, rel, prep.size, prep.mtime_ns))

    @staticmethod
    def _carry_over(conn, file_id: int, old_id: int, new_sha: str, title: str,
                    res: ScanResult, fmt: str = "exp") -> int:
        """Le contenu d'un fichier connu a changé : reporte favori, tags et couleurs manuelles.

        - ancien motif sans autre emplacement : sha mis à jour sur place si le nouveau est inconnu,
          sinon fusion dans le motif existant (historique compris) puis suppression de l'ancien ;
        - ancien motif encore référencé ailleurs : copie, l'ancien reste intact.
        Retourne l'id du motif désormais associé au fichier.
        """
        others = conn.execute("SELECT count(*) FROM pattern_file WHERE pattern_id=? AND id<>?",
                              (old_id, file_id)).fetchone()[0]
        known = conn.execute("SELECT id FROM pattern WHERE sha256=?", (new_sha,)).fetchone()
        if others == 0 and known is None:
            conn.execute(
                "UPDATE pattern SET sha256=?, stitch_count=NULL, jump_count=NULL, trim_count=NULL, weighted_stitches=NULL, "
                "color_changes=NULL, color_count=NULL, width_mm=NULL, height_mm=NULL, "
                "parse_error=NULL, parse_warning=NULL, analyzed_version=0, format=? WHERE id=?",
                (new_sha, fmt, old_id))
            conn.execute("DELETE FROM color_block WHERE pattern_id=? AND origin<>'manual'", (old_id,))
            conn.execute("DELETE FROM companion_file WHERE pattern_id=?", (old_id,))
            conn.execute("DELETE FROM pattern_vision WHERE pattern_id=?", (old_id,))   # contenu changé : à recalculer
            conn.execute("UPDATE color_block SET stitch_count=NULL WHERE pattern_id=?", (old_id,))
            return old_id
        if known is None:
            new_id = conn.execute("INSERT INTO pattern(sha256, title, format) VALUES(?,?,?)",
                                  (new_sha, title, fmt)).lastrowid
            res.new_patterns += 1
            tag_imported(conn, new_sha)
        else:
            new_id = known["id"]
        conn.execute("UPDATE pattern SET favorite=1 WHERE id=? AND "
                     "(SELECT favorite FROM pattern WHERE id=?)=1", (new_id, old_id))
        _merge_notes(conn, new_id, old_id)
        # Source/confiance/rejet conservés ; sur conflit, manuelle > automatique > rejetée.
        conn.execute(
            "INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
            "SELECT ?, tag_id, source, confidence, rejected FROM pattern_tag WHERE pattern_id=? "
            "ON CONFLICT(pattern_id, tag_id) DO UPDATE SET source=excluded.source, "
            "confidence=excluded.confidence, rejected=excluded.rejected WHERE "
            "(CASE WHEN excluded.source='manual' THEN 3 WHEN excluded.rejected=0 THEN 2 ELSE 1 END) > "
            "(CASE WHEN pattern_tag.source='manual' THEN 3 WHEN pattern_tag.rejected=0 THEN 2 ELSE 1 END)",
            (new_id, old_id))
        conn.execute(
            "INSERT OR IGNORE INTO color_block(pattern_id, idx, origin, rgb, thread_brand, "
            "thread_ref, layout_sig, stitch_count, name) "
            "SELECT ?, idx, origin, rgb, thread_brand, thread_ref, layout_sig, NULL, name "
            "FROM color_block WHERE pattern_id=? AND origin='manual'", (new_id, old_id))
        if others == 0:     # fusion : l'ancien motif disparaît, son historique est conservé
            conn.execute("UPDATE send_history SET pattern_id=? WHERE pattern_id=?", (new_id, old_id))
            conn.execute("UPDATE companion_file SET pattern_id=? WHERE pattern_id=?", (new_id, old_id))
            conn.execute("DELETE FROM pattern_file WHERE id=?", (file_id,))
            conn.execute("DELETE FROM pattern WHERE id=?", (old_id,))
        return new_id

    @staticmethod
    def _refresh_companions(conn, folder_id: int, root: str) -> None:
        """Compagnons (.inf/.edr/.col/images) ajoutés, modifiés ou supprimés : le motif repasse à
        analyzed_version=0 (réanalysé au prochain passage). Motifs à un seul emplacement."""
        from core import palettes
        from core.analyzer import _now_mtime
        finder = palettes.CompanionFinder()
        stored: dict[int, set] = {}
        for r in conn.execute("SELECT pattern_id, rel_path, kind, mtime_ns FROM companion_file "
                              "WHERE folder_id=?", (folder_id,)):
            stored.setdefault(r["pattern_id"], set()).add((r["rel_path"], r["kind"], r["mtime_ns"]))
        rows = conn.execute(
            "SELECT pf.pattern_id AS pid, pf.rel_path AS rel FROM pattern_file pf JOIN pattern p "
            "ON p.id=pf.pattern_id WHERE pf.folder_id=? AND pf.missing_since IS NULL AND "
            "p.analyzed_version>0 AND p.parse_error IS NULL AND (SELECT count(*) FROM pattern_file x WHERE x.pattern_id=p.id "
            "AND x.missing_since IS NULL)=1", (folder_id,)).fetchall()
        stale = []
        for r in rows:
            full = os.path.join(root, *r["rel"].split("/"))
            rel_dir = r["rel"].rsplit("/", 1)[0] + "/" if "/" in r["rel"] else ""
            try:
                comp = finder.find(full)
            except OSError:
                continue
            now = {(rel_dir + os.path.basename(p), "palette", _now_mtime(p)) for p in comp.palettes.values()}
            now |= {(rel_dir + os.path.basename(p), "image", _now_mtime(p)) for p in comp.images}
            if now != stored.get(r["pid"], set()):
                stale.append((r["pid"],))
        if stale:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.executemany("UPDATE pattern SET analyzed_version=0 WHERE id=?", stale)
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    @staticmethod
    def _mark_missing(conn, folder_id: int, seen: set[str], res: ScanResult) -> None:
        rows = conn.execute(
            "SELECT id, rel_path FROM pattern_file WHERE folder_id=? AND missing_since IS NULL",
            (folder_id,)).fetchall()
        now = _now()
        for r in rows:
            if r["rel_path"] not in seen:
                conn.execute("UPDATE pattern_file SET missing_since=? WHERE id=?", (now, r["id"]))
                res.marked_missing += 1
