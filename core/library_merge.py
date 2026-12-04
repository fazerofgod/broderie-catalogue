"""Fusion de bibliothèques (sans Qt) : dossiers sources + données utilisateur rattachées par sha256.

Les données utilisateur (favoris, notes, tags avec source/confiance/rejet, couleurs manuelles) sont
recopiées tout de suite pour les motifs déjà présents dans la cible ; pour les autres (dossiers
fraîchement ajoutés, pas encore indexés) elles sont mises en attente dans le réglage de bibliothèque
`merge_pending` et appliquées à la fin de chaque indexation (`apply_pending`). Les familles et les
étiquettes sont recopiées par nom. L'historique d'envoi n'est pas fusionné.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from core import libraries
from core.db import Database, immediate
from core.libraries import LibraryError
from core.repositories import RepoError, SettingsRepo, SourceFolderRepo, is_within

KEY_PENDING = "merge_pending"


@dataclass
class MergeReport:
    source_id: str
    target_id: str
    added_folders: list[str] = field(default_factory=list)
    skipped_folders: list[tuple[str, str]] = field(default_factory=list)   # (chemin, raison)
    matched_patterns: int = 0          # motifs porteurs de données, présents dans les deux
    applied: dict[str, int] = field(default_factory=lambda: {"favorites": 0, "notes": 0, "tags": 0,
                                                              "colors": 0})
    pending_patterns: int = 0          # motifs dont les données attendent l'indexation de la cible
    families_added: int = 0
    tags_added: int = 0
    source_removed: bool = False


def _rows(db: Database, sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in db.connection().execute(sql, args)]


def collect_user_data(src: Database) -> dict[str, dict]:
    """Données utilisateur par sha256 (uniquement les motifs qui en ont)."""
    data: dict[str, dict] = {}

    def entry(sha: str) -> dict:
        return data.setdefault(sha, {"favorite": 0, "notes": "", "tags": [], "colors": []})

    for r in _rows(src, "SELECT sha256, favorite, notes FROM pattern WHERE favorite<>0 OR notes<>''"):
        e = entry(r["sha256"])
        e["favorite"], e["notes"] = int(r["favorite"]), r["notes"] or ""
    for r in _rows(src, "SELECT p.sha256, t.name, pt.source, pt.confidence, pt.rejected "
                        "FROM pattern_tag pt JOIN pattern p ON p.id=pt.pattern_id "
                        "JOIN tag t ON t.id=pt.tag_id"):
        entry(r["sha256"])["tags"].append({"name": r["name"], "source": r["source"],
                                           "confidence": r["confidence"], "rejected": r["rejected"]})
    for r in _rows(src, "SELECT p.sha256, c.idx, c.rgb, c.thread_brand, c.thread_ref, c.layout_sig, "
                        "c.stitch_count, c.name FROM color_block c JOIN pattern p ON p.id=c.pattern_id "
                        "WHERE c.origin='manual'"):
        entry(r.pop("sha256"))["colors"].append(r)
    return data


def copy_taxonomy(src: Database, dst: Database, report: MergeReport | None = None) -> None:
    """Familles de tags puis étiquettes (couleur, famille) recopiées par nom ; l'existant prime."""
    c = dst.connection()
    for f in _rows(src, "SELECT name, color, sort FROM tag_family WHERE builtin=0 ORDER BY sort, id"):
        if c.execute("SELECT 1 FROM tag_family WHERE name_key=fold(?)", (f["name"],)).fetchone() is None:
            c.execute("INSERT INTO tag_family(name, name_key, color, sort, builtin) "
                      "VALUES(?, fold(?), ?, ?, 0)", (f["name"], f["name"], f["color"], f["sort"]))
            if report:
                report.families_added += 1
    for t in _rows(src, "SELECT t.name, t.color, f.name AS family FROM tag t "
                        "LEFT JOIN tag_family f ON f.id=t.family_id"):
        fam = c.execute("SELECT id FROM tag_family WHERE name_key=fold(?)",
                        (t["family"],)).fetchone() if t["family"] else None
        row = c.execute("SELECT id, color, family_id FROM tag WHERE name_key=fold(?)",
                        (t["name"],)).fetchone()
        if row is None:
            c.execute("INSERT INTO tag(name, color, family_id) VALUES(?,?,?)",
                      (t["name"], t["color"], fam["id"] if fam else None))
            if report:
                report.tags_added += 1
        else:
            if row["color"] is None and t["color"]:
                c.execute("UPDATE tag SET color=? WHERE id=?", (t["color"], row["id"]))
            if row["family_id"] is None and fam:
                c.execute("UPDATE tag SET family_id=? WHERE id=?", (fam["id"], row["id"]))


def apply_user_data(dst: Database, data: dict[str, dict]) -> tuple[dict[str, int], dict[str, dict]]:
    """Applique les données aux motifs présents dans `dst` ; retourne (compteurs, restant) où
    `restant` regroupe les shas encore absents. L'existant dans `dst` n'est jamais écrasé."""
    counts = {"favorites": 0, "notes": 0, "tags": 0, "colors": 0, "patterns": 0}
    remaining: dict[str, dict] = {}
    c = dst.connection()
    with immediate(c):
        for sha, d in data.items():
            row = c.execute("SELECT id, favorite, notes FROM pattern WHERE sha256=?", (sha,)).fetchone()
            if row is None:
                remaining[sha] = d
                continue
            pid = row["id"]
            counts["patterns"] += 1
            if d.get("favorite") and not row["favorite"]:
                c.execute("UPDATE pattern SET favorite=1 WHERE id=?", (pid,))
                counts["favorites"] += 1
            note = (d.get("notes") or "").strip()
            if note and note not in (row["notes"] or ""):
                cur = (row["notes"] or "").strip()
                c.execute("UPDATE pattern SET notes=? WHERE id=?", (f"{cur}\n\n{note}" if cur else note, pid))
                counts["notes"] += 1
            for t in d.get("tags", []):
                tag = c.execute("SELECT id FROM tag WHERE name_key=fold(?)", (t["name"],)).fetchone()
                tag_id = tag["id"] if tag else c.execute(
                    "INSERT INTO tag(name) VALUES(?)", (t["name"],)).lastrowid
                cur = c.execute("INSERT OR IGNORE INTO pattern_tag(pattern_id, tag_id, source, confidence,"
                                " rejected) VALUES(?,?,?,?,?)",
                                (pid, tag_id, t["source"], t["confidence"], t["rejected"]))
                counts["tags"] += cur.rowcount
            colors = d.get("colors") or []
            if colors and c.execute("SELECT 1 FROM color_block WHERE pattern_id=? AND origin='manual'",
                                    (pid,)).fetchone() is None:
                for k in colors:
                    c.execute("INSERT OR IGNORE INTO color_block(pattern_id, idx, origin, rgb, thread_brand,"
                              " thread_ref, layout_sig, stitch_count, name) VALUES(?,?,'manual',?,?,?,?,?,?)",
                              (pid, k["idx"], k["rgb"], k["thread_brand"], k["thread_ref"],
                               k["layout_sig"], k["stitch_count"], k["name"]))
                    counts["colors"] += 1
    return counts, remaining


def _load_pending(db: Database) -> dict[str, dict]:
    raw = SettingsRepo(db).get(KEY_PENDING)
    return raw if isinstance(raw, dict) else {}


def _store_pending(db: Database, pending: dict[str, dict]) -> None:
    if pending:
        SettingsRepo(db).set(KEY_PENDING, pending)
    else:
        db.connection().execute("DELETE FROM setting WHERE key=?", (KEY_PENDING,))


def pending_count(db: Database) -> int:
    return len(_load_pending(db))


def apply_pending(db: Database) -> dict[str, int]:
    """À appeler après une indexation : applique ce qui attendait des motifs désormais présents."""
    pending = _load_pending(db)
    if not pending:
        return {"patterns": 0}
    counts, remaining = apply_user_data(db, pending)
    if counts["patterns"]:
        _store_pending(db, remaining)
    return counts


def merge_libraries(source_id: str, target_id: str, target_db: Database | None = None) -> MergeReport:
    """Fusionne `source` dans `target` puis retire `source` du registre (fichiers conservés).
    `target_db` : base déjà ouverte de la cible (celle d'AppContext si elle est active)."""
    if source_id == target_id:
        raise LibraryError("La source et la cible doivent être différentes.")
    src_lib, dst_lib = libraries.get(source_id), libraries.get(target_id)
    if src_lib is None or dst_lib is None:
        raise LibraryError("Bibliothèque introuvable.")
    for lib in (src_lib, dst_lib):
        if not lib.available or not lib.db_path.is_file():
            raise LibraryError(f"La bibliothèque « {lib.name} » est indisponible.")
    report = MergeReport(source_id, target_id)
    src = Database(src_lib.db_path)
    dst = target_db or Database(dst_lib.db_path)
    try:
        folders = SourceFolderRepo(dst)
        c = dst.connection()
        with immediate(c):
            for f in SourceFolderRepo(src).list():
                if is_within(f.path, str(dst_lib.data_dir)) or is_within(str(dst_lib.data_dir), f.path):
                    report.skipped_folders.append((f.path, "chevauche les données de la bibliothèque cible"))
                    continue
                try:
                    new = folders.add(f.path)
                except RepoError as exc:
                    report.skipped_folders.append((f.path, str(exc)))
                    continue
                if not f.enabled:
                    folders.set_enabled(new.id, False)
                report.added_folders.append(new.path)
            copy_taxonomy(src, dst, report)
        counts, remaining = apply_user_data(dst, collect_user_data(src))
        report.matched_patterns = counts.pop("patterns")
        report.applied = counts
        if remaining:
            with immediate(c):
                pending = _load_pending(dst)
                for sha, d in remaining.items():
                    pending.setdefault(sha, d)
                _store_pending(dst, pending)
        report.pending_patterns = len(remaining)
        json.dumps(report.applied)          # (rapport sérialisable)
    except LibraryError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise LibraryError(f"Fusion impossible : {getattr(exc, 'message', None) or exc}") from exc
    finally:
        src.close_all()
        if target_db is None:
            dst.close_all()
    libraries.remove(source_id, switch_to=target_id if libraries.active_id() == source_id else None)
    report.source_removed = True
    return report
