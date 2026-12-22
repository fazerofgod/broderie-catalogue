"""Instantané d'unités retirées du catalogue, pour « Annuler » : lignes brutes de `pattern` et de toutes les tables
qui la référencent (découvertes par `PRAGMA foreign_key_list`, donc sans liste en dur), puis réinsertion en une transaction."""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, field

from core.db import immediate

_CHUNK = 900


@dataclass
class Snapshot:
    patterns: list[dict] = field(default_factory=list)                  # lignes `pattern` (triées par id)
    children: dict[str, list[dict]] = field(default_factory=dict)       # tables ON DELETE CASCADE
    links: list[tuple[str, str, str, int, int]] = field(default_factory=list)   # SET NULL : (table, colonne pk, colonne fk, pk, ancien id)
    inbound: list[tuple[int, str, int]] = field(default_factory=list)   # motif restant dont lead/family/preview pointait ici
    origins: list[dict] = field(default_factory=list)                   # pattern_origin (clé : sha256)
    excluded: list[str] = field(default_factory=list)                   # chemins ajoutés à excluded_path par le retrait

    @property
    def shas(self) -> list[str]:
        return [p["sha256"] for p in self.patterns]


def _cols(c: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in c.execute(f"PRAGMA table_info({table})")]      # hors colonnes générées (unit_id, card_id)


def _fks(c: sqlite3.Connection, table: str) -> list[tuple[str, str, str, str]]:
    """(table cible, colonne locale, colonne cible, action à la suppression)."""
    return [(r[2], r[3], r[4], r[6].upper()) for r in c.execute(f"PRAGMA foreign_key_list({table})")]


def _children_tables(c: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Tables (hors `pattern`) référençant `pattern` : (table, colonne fk, action à la suppression)."""
    out = []
    for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                             "AND name<>'pattern' ORDER BY rowid").fetchall():
        out += [(name, col, act) for tgt, col, _to, act in _fks(c, name) if tgt == "pattern"]
    return out


def _select(c: sqlite3.Connection, table: str, col: str, values: list, where: str = "") -> list[dict]:
    names = _cols(c, table)
    out = []
    for i in range(0, len(values), _CHUNK):
        part = values[i:i + _CHUNK]
        out += [dict(zip(names, r)) for r in c.execute(
            f"SELECT {','.join(names)} FROM {table} WHERE {col} IN ({','.join('?' * len(part))}){where}", part)]
    return out


def snapshot_units(c: sqlite3.Connection, unit_ids, exclude: bool = False) -> Snapshot:
    """Lit tout ce que `MotifRepo.remove_units` va supprimer ou détacher (`exclude` : chemins qui seront exclus)."""
    snap = Snapshot()
    units = sorted(set(unit_ids))
    names = _cols(c, "pattern")
    for i in range(0, len(units), _CHUNK):
        part = units[i:i + _CHUNK]
        snap.patterns += [dict(zip(names, r)) for r in c.execute(
            f"SELECT {','.join(names)} FROM pattern WHERE unit_id IN ({','.join('?' * len(part))})", part)]
    snap.patterns.sort(key=lambda p: p["id"])
    ids = [p["id"] for p in snap.patterns]
    gone = set(ids)
    for table, col, act in _children_tables(c):
        if act == "CASCADE":
            snap.children.setdefault(table, []).extend(_select(c, table, col, ids))
        elif act == "SET NULL":
            pk = [r[1] for r in c.execute(f"PRAGMA table_info({table})") if r[5]]
            if len(pk) == 1:
                snap.links += [(table, pk[0], col, r[pk[0]], r[col]) for r in _select(c, table, col, ids)]
    for _t, col, _to, act in (f for f in _fks(c, "pattern") if f[0] == "pattern"):
        for r in _select(c, "pattern", col, ids):
            if r["id"] not in gone:
                snap.inbound.append((r["id"], col, r[col]))
    shas = [p["sha256"] for p in snap.patterns]
    for i in range(0, len(shas), _CHUNK):
        snap.origins += _select(c, "pattern_origin", "sha256", shas[i:i + _CHUNK])
    if exclude:
        known = {r[0] for r in c.execute("SELECT path FROM excluded_path")}
        paths = []
        for i in range(0, len(ids), _CHUNK):
            part = ids[i:i + _CHUNK]
            paths += [os.path.join(r[0], *r[1].split("/")) for r in c.execute(
                "SELECT sf.path, pf.rel_path FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
                f"WHERE pf.pattern_id IN ({','.join('?' * len(part))})", part)]
        snap.excluded = sorted({p for p in paths if p not in known})
    return snap


def _insert(c: sqlite3.Connection, table: str, row: dict) -> int:
    cols = list(row)
    return c.execute(f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                     [row[k] for k in cols]).lastrowid


def _exists(c: sqlite3.Connection, table: str, col: str, value) -> bool:
    return c.execute(f"SELECT 1 FROM {table} WHERE {col}=?", (value,)).fetchone() is not None


def restore(c: sqlite3.Connection, snap: Snapshot) -> tuple[int, int]:
    """Réinsère l'instantané en UNE transaction ; retourne (motifs restaurés, motifs sautés).

    Sauté : sha256 déjà présent (réindexé entre-temps) ou chemin (dossier, rel_path) repris par un autre motif.
    Un id d'origine pris est remplacé par un id neuf (les enfants suivent). Une ligne enfant dont une autre clé
    étrangère (tag, dossier, collection…) a disparu est ignorée."""
    pat_fks = _fks(c, "pattern")
    selfref = [col for tgt, col, _to, _a in pat_fks if tgt == "pattern"]
    others = [(tgt, col, to) for tgt, col, to, _a in pat_fks if tgt != "pattern"]
    child_fks = {t: [(tgt, col, to) for tgt, col, to, _a in _fks(c, t) if tgt != "pattern"] for t in snap.children}
    child_col = {t: col for t, col, _a in _children_tables(c) if t in snap.children}
    idmap: dict[int, int] = {}                     # ancien id -> id restauré
    alias: dict[int, int] = {}                     # ancien id -> id d'un motif déjà présent (même sha256)
    restored = skipped = 0
    with immediate(c) as cx:
        for p in snap.patterns:
            old = p["id"]
            have = cx.execute("SELECT id FROM pattern WHERE sha256=?", (p["sha256"],)).fetchone()
            if have is not None:
                alias[old] = have[0]
                skipped += 1
                continue
            row = {k: (None if k in selfref else v) for k, v in p.items()}
            for tgt, col, to in others:
                if row[col] is not None and not _exists(cx, tgt, to, row[col]):
                    row[col] = None
            if _exists(cx, "pattern", "id", old):
                del row["id"]
            cx.execute("SAVEPOINT undo_row")
            try:
                new = _insert(cx, "pattern", row)
                for table, rows in snap.children.items():
                    for r in (r for r in rows if r[child_col[table]] == old):
                        if any(r[col] is not None and not _exists(cx, tgt, to, r[col]) for tgt, col, to in child_fks[table]):
                            continue
                        r = {**r, child_col[table]: new}
                        if "id" in r and _exists(cx, table, "id", r["id"]):
                            del r["id"]
                        _insert(cx, table, r)
            except sqlite3.IntegrityError:
                cx.execute("ROLLBACK TO undo_row")
                cx.execute("RELEASE undo_row")
                skipped += 1
                continue
            cx.execute("RELEASE undo_row")
            idmap[old] = new
            restored += 1
        ref = {**alias, **idmap}
        for p in snap.patterns:
            if p["id"] in idmap:
                for col in selfref:
                    v = p[col]
                    v = ref.get(v, v if v is not None and _exists(cx, "pattern", "id", v) else None)
                    if v is not None:
                        cx.execute(f"UPDATE pattern SET {col}=? WHERE id=?", (v, idmap[p["id"]]))
        for pid, col, target in snap.inbound:
            if target in idmap and _exists(cx, "pattern", "id", pid):
                cx.execute(f"UPDATE pattern SET {col}=? WHERE id=? AND {col} IS NULL", (idmap[target], pid))
        for table, pk, col, key, old in snap.links:
            if old in idmap:
                cx.execute(f"UPDATE {table} SET {col}=? WHERE {pk}=? AND {col} IS NULL", (idmap[old], key))
        for o in snap.origins:
            if o["sha256"] in {p["sha256"] for p in snap.patterns if p["id"] in idmap}:
                cx.execute(f"INSERT OR IGNORE INTO pattern_origin({','.join(o)}) VALUES({','.join('?' * len(o))})",
                           list(o.values()))
        cx.executemany("DELETE FROM excluded_path WHERE path=?", [(p,) for p in snap.excluded])
    return restored, skipped
