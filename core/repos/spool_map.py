"""Attributions bobine -> bloc de couleur et orientation par motif (propres à la bibliothèque, sans Qt).

Les `spool_id` désignent la collection globale (`core.spools`) : à la lecture avec `store`, une bobine
supprimée est ignorée proprement (l'attribution orpheline reste en base mais n'est jamais renvoyée).
"""
from __future__ import annotations

import contextlib
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Mapping

from core.db import Database, immediate
from core.repositories import RepoError

SOURCES = ("manual", "auto")


@dataclass(frozen=True)
class Orientation:
    quarter_turns: int
    source: str                 # 'manual' | 'auto'
    score: float | None = None


class SpoolMapRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    # --- attributions ---------------------------------------------------------------------------
    def get_assignments(self, pattern_id: int, store=None, keep_missing: bool = False) -> dict[int, str]:
        """{index de bloc: spool_id}. Avec `store` (SpoolStore) : ids résolus (fusions suivies) et
        attributions dont la bobine n'existe plus ignorées, sauf avec `keep_missing` (l'id d'origine est
        conservé pour que l'appelant puisse signaler « bobine supprimée » au lieu de se taire)."""
        rows = self._c.execute("SELECT block_index, spool_id FROM pattern_spool WHERE pattern_id=? "
                               "ORDER BY block_index", (pattern_id,)).fetchall()
        out: dict[int, str] = {}
        for r in rows:
            sid = r["spool_id"]
            if store is not None:
                sp = store.get(sid)
                if sp is None:
                    if not keep_missing:
                        continue
                else:
                    sid = sp.id
            out[int(r["block_index"])] = sid
        return out

    def set_assignments(self, pattern_id: int, assignments: Mapping[int, str | None],
                        replace_all: bool = True) -> None:
        """Enregistre les attributions (valeur None/vide = bloc sans attribution). `replace_all` : remplace
        tout l'existant du motif (défaut) ; sinon fusionne bloc par bloc."""
        for b in assignments:
            if not isinstance(b, int) or b < 0:
                raise RepoError("Index de bloc invalide.")
        with immediate(self._c) as c:
            if replace_all:
                c.execute("DELETE FROM pattern_spool WHERE pattern_id=?", (pattern_id,))
            for b, sid in assignments.items():
                if not sid:
                    c.execute("DELETE FROM pattern_spool WHERE pattern_id=? AND block_index=?", (pattern_id, b))
                    continue
                c.execute("INSERT INTO pattern_spool(pattern_id, block_index, spool_id) VALUES(?,?,?) "
                          "ON CONFLICT(pattern_id, block_index) DO UPDATE SET spool_id=excluded.spool_id",
                          (pattern_id, b, str(sid)))

    def set_assignment(self, pattern_id: int, block_index: int, spool_id: str | None) -> None:
        self.set_assignments(pattern_id, {block_index: spool_id}, replace_all=False)

    def clear_assignments(self, pattern_id: int) -> None:
        with immediate(self._c) as c:
            c.execute("DELETE FROM pattern_spool WHERE pattern_id=?", (pattern_id,))

    def snapshot(self, pattern_ids: Iterable[int]) -> dict[int, dict[int, str]]:
        """Attributions brutes (sans filtre de bobines) de ces motifs, pour un « Annuler » via `restore`."""
        return {pid: self.get_assignments(pid) for pid in pattern_ids}

    def restore(self, snapshot: Mapping[int, Mapping[int, str]]) -> None:
        """Remet exactement l'état d'un `snapshot` (une seule transaction)."""
        with immediate(self._c):
            for pid, assignments in snapshot.items():
                self.set_assignments(pid, assignments, replace_all=True)

    def apply_to(self, assignments: Mapping[int, str | None], target_ids: Iterable[int],
                 color_count: int | None = None) -> tuple[list[int], int]:
        """Copie ces attributions sur les motifs cibles (remplacement complet, une seule transaction).
        Seuls les blocs existant dans la cible (`index < pattern.color_count`) sont copiés ; une cible au nombre
        de couleurs inconnu, ou différent de `color_count` s'il est fourni, est ignorée.
        Retourne (cibles modifiées, nombre de cibles ignorées)."""
        done: list[int] = []
        skipped = 0
        with immediate(self._c):
            for pid in target_ids:
                r = self._c.execute("SELECT color_count FROM pattern WHERE id=?", (pid,)).fetchone()
                n = None if r is None else r["color_count"]
                if n is None or (color_count is not None and n != color_count):
                    skipped += 1
                    continue
                self.set_assignments(pid, {b: s for b, s in assignments.items() if b < n}, replace_all=True)
                done.append(pid)
        return done, skipped

    def patterns_with_spool(self, spool_id: str) -> list[int]:
        """Motifs qui utilisent cette bobine (information avant suppression)."""
        return [r[0] for r in self._c.execute(
            "SELECT DISTINCT pattern_id FROM pattern_spool WHERE spool_id=? ORDER BY pattern_id", (spool_id,))]

    def remap_spool(self, old_id: str, new_id: str) -> int:
        """Après fusion de doublons : reporte les attributions de `old_id` sur `new_id`."""
        with immediate(self._c) as c:
            return c.execute("UPDATE pattern_spool SET spool_id=? WHERE spool_id=?", (new_id, old_id)).rowcount

    # --- orientation ----------------------------------------------------------------------------
    def get_orientation(self, pattern_id: int) -> Orientation | None:
        r = self._c.execute("SELECT quarter_turns, source, score FROM pattern_orientation WHERE pattern_id=?",
                            (pattern_id,)).fetchone()
        return None if r is None else Orientation(int(r["quarter_turns"]), r["source"], r["score"])

    def set_orientation(self, pattern_id: int, quarter_turns: int, source: str = "manual",
                        score: float | None = None) -> Orientation:
        if source not in SOURCES:
            raise RepoError("Source d'orientation invalide.")
        qt = int(quarter_turns) % 4
        with immediate(self._c) as c:
            c.execute("INSERT INTO pattern_orientation(pattern_id, quarter_turns, source, score) VALUES(?,?,?,?) "
                      "ON CONFLICT(pattern_id) DO UPDATE SET quarter_turns=excluded.quarter_turns, "
                      "source=excluded.source, score=excluded.score",
                      (pattern_id, qt, source, None if score is None else float(score)))
        return Orientation(qt, source, None if score is None else float(score))

    def clear_orientation(self, pattern_id: int) -> None:
        with immediate(self._c) as c:
            c.execute("DELETE FROM pattern_orientation WHERE pattern_id=?", (pattern_id,))

    def turns_for(self, infos: Iterable[tuple[int, int | None, int | None]]) -> dict[int, int]:
        """Quarts de tour affichés pour des motifs `(id, card_id, family_id)` : {id: 1..3} (0 absent).

        Priorité : orientation du motif lui-même, de sa carte, puis d'une autre taille de sa famille (l'aperçu
        l'enregistre pour toute la famille, mais on reste robuste si une seule taille est renseignée).
        Une requête par tranche de 300 motifs."""
        rows = [(int(i), int(c or i), None if f is None else int(f)) for i, c, f in infos]
        out: dict[int, int] = {}
        for start in range(0, len(rows), 300):
            part = rows[start:start + 300]
            cands = sorted({x for i, c, _f in part for x in (i, c)})
            fams = sorted({f for _i, _c, f in part if f is not None})
            where = f"o.pattern_id IN ({','.join('?' * len(cands))})"
            if fams:
                where += f" OR p.family_id IN ({','.join('?' * len(fams))})"
            own: dict[int, int] = {}
            by_family: dict[int, tuple[int, int]] = {}          # famille -> (rang, quarts)
            for r in self._c.execute(
                    "SELECT o.pattern_id AS pid, o.quarter_turns AS qt, p.family_id AS fam FROM pattern_orientation o "
                    f"JOIN pattern p ON p.id=o.pattern_id WHERE {where}", [*cands, *fams]):
                own[r["pid"]] = int(r["qt"]) % 4
                if r["fam"] is not None:
                    rank = 0 if r["pid"] == r["fam"] else r["pid"] + 1     # la représentante d'abord
                    if r["fam"] not in by_family or rank < by_family[r["fam"]][0]:
                        by_family[r["fam"]] = (rank, int(r["qt"]) % 4)
            for i, c, f in part:
                qt = own.get(i, own.get(c, by_family[f][1] if f in by_family else 0))
                if qt:
                    out[i] = qt
        return out

    def clear(self, pattern_id: int) -> None:
        """Attributions ET orientation du motif."""
        self.clear_assignments(pattern_id)
        self.clear_orientation(pattern_id)


# --- toutes les bibliothèques ----------------------------------------------------------------------
# La collection de bobines est GLOBALE alors que `pattern_spool` est propre à chaque bibliothèque : pour
# compter ou reporter les attributions d'une bobine, il faut parcourir toutes les bases disponibles.
_BUSY_MS = 3000


@dataclass
class SpoolUsage:
    patterns: int = 0           # motifs (toutes bibliothèques) qui utilisent la bobine
    libraries: int = 0          # nombre de bibliothèques concernées


def _other_libraries(active_db: Database | None) -> list:
    try:
        from core import libraries
        libs = libraries.list_libraries()
    except Exception:                                   # noqa: BLE001 - registre illisible : base active seule
        return []
    active = None
    if active_db is not None:
        with contextlib.suppress(OSError):
            active = Path(active_db.path).resolve()
    out = []
    for lib in libs:
        try:
            if active is not None and lib.db_path.resolve() == active:
                continue
        except OSError:
            pass
        out.append(lib)
    return out


@contextlib.contextmanager
def _open_other(lib) -> Iterator[sqlite3.Connection | None]:
    """Connexion dédiée à la base d'une AUTRE bibliothèque ; None si indisponible ou sans table d'attributions
    (sans bruit : rien à compter). Lève `sqlite3.Error`/`OSError` si la base est illisible ou verrouillée."""
    if not lib.available or not lib.db_path.is_file():
        yield None
        return
    conn = sqlite3.connect(str(lib.db_path), timeout=_BUSY_MS / 1000, isolation_level=None)
    try:
        conn.execute(f"PRAGMA busy_timeout={_BUSY_MS}")
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pattern_spool'").fetchone()
        yield conn if has else None
    finally:
        conn.close()


def spool_usage(spool_ids, active_db: Database | None = None) -> tuple[dict[str, SpoolUsage], list[str]]:
    """Usage de chaque bobine dans TOUTES les bibliothèques (base active via `active_db`, les autres en
    lecture seule). Retourne ({spool_id: SpoolUsage}, noms des bibliothèques indisponibles/verrouillées)."""
    ids = list(dict.fromkeys(spool_ids))
    out = {i: SpoolUsage() for i in ids}
    skipped: list[str] = []

    def count(conn: sqlite3.Connection) -> None:
        for i in ids:
            n = conn.execute("SELECT COUNT(DISTINCT pattern_id) FROM pattern_spool WHERE spool_id=?",
                             (i,)).fetchone()[0]
            if n:
                out[i].patterns += int(n)
                out[i].libraries += 1

    if active_db is not None:
        count(active_db.connection())
    for lib in _other_libraries(active_db):
        try:
            with _open_other(lib) as conn:
                if conn is not None:
                    count(conn)
        except (sqlite3.Error, OSError):
            skipped.append(lib.name)
    return out, skipped


def remap_everywhere(mapping: Mapping[str, str], active_db: Database | None = None) -> tuple[int, list[str]]:
    """Reporte les attributions `ancien -> nouveau` dans TOUTES les bibliothèques (une transaction courte par
    base). Retourne (attributions reportées, noms des bibliothèques non mises à jour)."""
    pairs = [(o, n) for o, n in mapping.items() if o and n and o != n]
    total = 0
    skipped: list[str] = []
    if not pairs:
        return 0, skipped

    def apply(conn: sqlite3.Connection) -> int:
        n = 0
        for old, new in pairs:
            n += conn.execute("UPDATE pattern_spool SET spool_id=? WHERE spool_id=?", (new, old)).rowcount
        return n

    if active_db is not None:
        with immediate(active_db.connection()) as c:
            total += apply(c)
    for lib in _other_libraries(active_db):
        try:
            with _open_other(lib) as conn:
                if conn is None:
                    continue
                conn.execute("BEGIN IMMEDIATE")
                try:
                    total += apply(conn)
                    conn.execute("COMMIT")
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise
        except (sqlite3.Error, OSError):
            skipped.append(lib.name)
    return total, skipped
