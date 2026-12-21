"""Indexeur de la collection partagée du NAS (tâche DSM planifiée). Lecture seule sur `--root`, sans Qt.

Écrit dans `--out` : collection_index.sqlite (+ FTS), manifest.json, report_errors.json, thumbs/<sha256>.png.
Reprenable et incrémental : la base de travail (`--work`) garde une ligne par fichier, réutilisée tant que
(rel_path, taille, mtime_ns) est inchangé ; une exécution interrompue repart donc où elle s'était arrêtée.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import indexer
from core.embroidery_engine import ENGINE_VERSION, analyze
from core.formats.registry import extension_of, is_pattern_name
from core.nas import (
    FTS_SCHEMA,
    INDEX_DB,
    MANIFEST,
    REPORT,
    SCHEMA,
    SCHEMA_VERSION,
    THUMBS,
)
from core.textutil import fold_text

_COLS = ("rel_path", "sha256", "size", "mtime_ns", "format", "width_mm", "height_mm", "stitches", "colors",
         "palette", "title", "tags_text", "thumb", "exp_convertible", "exp_error")
COMMIT_EVERY = 200


class EmptyIndexError(RuntimeError):
    """Volume vide ou démonté : on ne remplace pas un index existant par du vide."""


def _now() -> str:
    # datetime.UTC n'existe qu'en 3.11+ (cible 3.9)
    return datetime.now(timezone.utc).isoformat(timespec="seconds")  # noqa: UP017


def _publish(tmp: str, dest: Path) -> None:
    os.chmod(tmp, 0o644)  # mkstemp crée en 0600 : le serveur web doit pouvoir lire
    os.replace(tmp, dest)


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        _publish(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _atomic_json(path: Path, data: dict) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))


def _scan(root: Path, sub: str, ignored: dict[str, int]):
    if sub.split("/")[0] == "settings":  # réglages du NAS : jamais indexés
        return
    for dp, dirs, files in os.walk(root / sub if sub else root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (d == "settings" and Path(dp) == root))
        for name in sorted(files):
            if name.startswith("."):
                continue
            if not is_pattern_name(name):
                ext = extension_of(name) or "(aucune)"
                ignored[ext] = ignored.get(ext, 0) + 1
                continue
            full = os.path.join(dp, name)
            # pas de normalisation NFC : le chemin doit rester celui du disque pour le GET HTTP
            yield full, Path(os.path.relpath(full, root)).as_posix()


def _open_work(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row and row[0] != str(SCHEMA_VERSION):  # base d'un schéma antérieur : on repart de zéro
        con.close()
        path.unlink()
        return _open_work(path)
    con.execute("INSERT OR REPLACE INTO meta VALUES('schema_version', ?)", (str(SCHEMA_VERSION),))
    con.commit()
    return con


def _save_thumb(png: bytes, sha: str, thumbs: Path) -> str:
    thumbs.mkdir(exist_ok=True)
    _atomic_write(thumbs / f"{sha}.png", png)
    return f"{sha}.png"


def build_index(root, out, thumbs: bool = False, cancel=None, work=None, limit_dir: str | None = None) -> dict:
    t0 = time.monotonic()
    if thumbs and importlib.util.find_spec("PIL") is None:
        print("Pillow absent : indexation sans vignettes (pip install Pillow pour les activer).", file=sys.stderr)
        thumbs = False
    root, out = Path(root).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work_path = Path(work) if work else out / ".work" / "work.sqlite"
    db_path, manifest_path = out / INDEX_DB, out / MANIFEST
    sub = (limit_dir or "").strip("/")
    ignored: dict[str, int] = {}
    errors: list[dict] = []
    seen: set[str] = set()
    added = updated = unchanged = 0

    con = _open_work(work_path)
    try:
        for t in ("pattern", "pattern_tag"):  # anciennes bases : settings/ n'est jamais indexé
            con.execute(f"DELETE FROM {t} WHERE rel_path LIKE 'settings/%'")
        old = {r[0]: r[1:] for r in con.execute(
            "SELECT rel_path, size, mtime_ns, sha256, thumb, exp_convertible FROM pattern")}
        row_ev = con.execute("SELECT value FROM meta WHERE key='engine_version'").fetchone()
        stale = not row_ev or row_ev[0] != str(ENGINE_VERSION)  # moteur changé : on revérifie les échecs EXP
        n = 0
        for full, rel in _scan(root, sub, ignored):
            if cancel is not None and cancel.is_set():
                raise InterruptedError("indexation annulée")
            seen.add(rel)
            try:
                st = os.stat(full)
                prev = old.get(rel)
                same = prev is not None and prev[0] == st.st_size and prev[1] == st.st_mtime_ns
                missing_thumb = thumbs and same and not (prev[3] and (out / THUMBS / prev[3]).exists())
                recheck = same and stale and not prev[4]
                if same and not missing_thumb and not recheck:
                    unchanged += 1
                    continue
                sha = prev[2] if same else indexer.sha256_file(full)
                a = analyze(full, rel, with_thumb=bool(thumbs))
            except OSError as e:
                errors.append({"rel_path": rel, "reason": str(e)})
                a = None
            if a is None or a.error:
                if a is not None:
                    errors.append({"rel_path": rel, "reason": a.error})
                con.execute("DELETE FROM pattern WHERE rel_path=?", (rel,))
                con.execute("DELETE FROM pattern_tag WHERE rel_path=?", (rel,))
                continue
            thumb = _save_thumb(a.thumb_png, sha, out / THUMBS) if a.thumb_png else None
            if same and not recheck:  # seule la vignette manquait
                con.execute("UPDATE pattern SET thumb=? WHERE rel_path=?", (thumb, rel))
                unchanged += 1
            else:
                row = [rel, sha, st.st_size, st.st_mtime_ns, a.format, a.width_mm, a.height_mm, a.stitches,
                       a.colors, json.dumps(a.palette), a.title, " ".join(a.tags), thumb, int(a.exp_convertible),
                       a.exp_error]
                con.execute(f"INSERT OR REPLACE INTO pattern VALUES({','.join('?' * len(_COLS))})", row)
                con.execute("DELETE FROM pattern_tag WHERE rel_path=?", (rel,))
                con.executemany("INSERT INTO pattern_tag VALUES(?,?)", [(rel, t) for t in a.tags])
                updated, added = (updated + 1, added) if prev else (updated, added + 1)
            n += 1
            if n % COMMIT_EVERY == 0:
                con.commit()
    except BaseException:
        con.commit()  # on garde le travail déjà fait pour la reprise
        con.close()
        raise

    if not sub:  # un parcours partiel ne prouve pas que tous les échecs ont été revus
        con.execute("INSERT OR REPLACE INTO meta VALUES('engine_version', ?)", (str(ENGINE_VERSION),))
    con.commit()
    # fin d'un parcours complet : retrait des fichiers disparus (dans le sous-dossier seulement si --limit-dir)
    gone = [r for r in old if r not in seen and (not sub or r.startswith(sub + "/"))]
    con.executemany("DELETE FROM pattern WHERE rel_path=?", [(r,) for r in gone])
    con.executemany("DELETE FROM pattern_tag WHERE rel_path=?", [(r,) for r in gone])
    count = con.execute("SELECT COUNT(*) FROM pattern").fetchone()[0]
    prev_ver = prev_count = 0
    try:
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        prev_ver, prev_count = int(m.get("version", 0)), int(m.get("count", 0))
    except (OSError, ValueError):
        pass
    if count == 0 and prev_count > 0:
        con.rollback()
        con.close()
        raise EmptyIndexError(f"aucun motif trouvé sous {root} alors que l'index précédent en compte {prev_count}")
    con.commit()
    version, now = prev_ver + 1, _now()

    fd, tmp = tempfile.mkstemp(dir=out, suffix=".tmp")
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp)
        try:
            con.backup(dst)
            dst.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", [("version", str(version)),
                                                                        ("generated_at", now)])
            try:
                dst.execute(FTS_SCHEMA)
                dst.executemany("INSERT INTO pattern_fts VALUES(?,?,?)",
                                [(r, fold_text(t), tt) for r, t, tt in
                                 dst.execute("SELECT rel_path, title, tags_text FROM pattern").fetchall()])
            except sqlite3.OperationalError:
                pass  # sqlite sans FTS5 : repli LIKE côté lecteur
            dst.commit()
            failures = [{"rel_path": r, "reason": e} for r, e in dst.execute(
                "SELECT rel_path, exp_error FROM pattern WHERE exp_convertible=0 ORDER BY rel_path")]
        finally:
            dst.close()
        _publish(tmp, db_path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    finally:
        con.close()

    _atomic_json(manifest_path, {"schema_version": SCHEMA_VERSION, "version": version, "generated_at": now,
                                 "sha256": hashlib.sha256(db_path.read_bytes()).hexdigest(), "count": count})
    summary = {"patterns": count + len(errors), "readable": count, "exp_convertible": count - len(failures),
               "exp_failed": len(failures), "unreadable": len(errors)}
    _atomic_json(out / REPORT, {"generated_at": now, "summary": summary, "errors": errors,
                                "exp_failures": failures, "ignored": ignored})
    return {"count": count, "added": added, "updated": updated, "unchanged": unchanged, "removed": len(gone),
            "errors": len(errors), "exp_failed": len(failures), "seconds": time.monotonic() - t0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default="/volume1/Random/embroidery_files")
    ap.add_argument("--out", default=None, help="défaut : <root>/settings/embroidery_index")
    ap.add_argument("--work", help="base de travail reprenable (défaut : <out>/.work/work.sqlite)")
    ap.add_argument("--limit-dir", help="sous-dossier relatif à indexer seul (test en conditions réelles)")
    ap.add_argument("--thumbs", action="store_true", help="génère les vignettes PNG")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    out = Path(a.out).resolve() if a.out else root / "settings" / "embroidery_index"
    if not root.is_dir():
        print(f"Dossier source introuvable : {root}", file=sys.stderr)
        return 2
    if (out == root or root in out.parents) and (root / "settings") not in out.parents:
        print("--out doit être hors de --root ou sous <root>/settings/ (la collection reste en lecture seule).",
              file=sys.stderr)
        return 2
    if hasattr(os, "nice"):
        os.nice(10)  # tâche de fond : ne pas gêner le NAS
    try:
        s = build_index(root, out, a.thumbs, work=a.work, limit_dir=a.limit_dir)
    except EmptyIndexError as e:
        print(f"Publication refusée, index précédent conservé : {e}", file=sys.stderr)
        return 3
    print(f"{s['count']} motifs ({s['added']} ajoutés, {s['updated']} modifiés, {s['unchanged']} inchangés, "
          f"{s['removed']} retirés, {s['errors']} illisibles, {s['exp_failed']} non convertibles) "
          f"en {s['seconds']:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
