"""Familles d'étiquettes (migration 008) : CRUD, ordre, rattachement d'une étiquette, fusion d'étiquettes."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core.db import Database, immediate
from core.i18n import tr
from core.repos.tags import COUNTED_SQL, TagError, clean_name
from core.textutil import fold_text, normalize_spaces

_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Priorité d'une ligne pattern_tag lors d'une fusion : manuelle > automatique active > rejetée.
_RANK = "CASE WHEN {t}.source='manual' THEN 3 WHEN {t}.rejected=0 THEN 2 ELSE 1 END"


class FamilyError(TagError):
    """Famille invalide, en doublon ou introuvable."""


@dataclass(frozen=True)
class TagFamily:
    id: int
    name: str
    color: str | None
    sort: int
    builtin: bool
    tag_count: int = 0          # étiquettes rattachées (0 hors `list`)


class TagFamilyRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    @staticmethod
    def _fam(r, n: int = 0) -> TagFamily:
        return TagFamily(r["id"], r["name"], r["color"], r["sort"], bool(r["builtin"]), n)

    def get(self, family_id: int) -> TagFamily | None:
        r = self._c.execute("SELECT * FROM tag_family WHERE id=?", (family_id,)).fetchone()
        return self._fam(r) if r else None

    def by_name(self, name: str) -> TagFamily | None:
        r = self._c.execute("SELECT * FROM tag_family WHERE name_key=?",
                            (fold_text(normalize_spaces(name)),)).fetchone()
        return self._fam(r) if r else None

    def _require(self, family_id: int) -> TagFamily:
        f = self.get(family_id)
        if f is None:
            raise FamilyError(tr("Cette famille n'existe plus."))
        return f

    def list(self) -> list[TagFamily]:
        rows = self._c.execute(
            "SELECT f.*, (SELECT count(*) FROM tag t WHERE t.family_id=f.id) AS n "
            "FROM tag_family f ORDER BY f.sort, f.id").fetchall()
        return [self._fam(r, r["n"]) for r in rows]

    def unit_counts(self) -> dict[int | None, int]:
        """Cartes (unités) portant au moins une étiquette de chaque famille ; clé None : sans famille."""
        rows = self._c.execute(
            "SELECT t.family_id AS f, count(DISTINCT p.unit_id) AS n FROM pattern_tag pt "
            "JOIN tag t ON t.id=pt.tag_id JOIN pattern p ON p.id=pt.pattern_id "
            "WHERE pt.rejected=0 AND " + COUNTED_SQL + " GROUP BY t.family_id").fetchall()
        return {r["f"]: r["n"] for r in rows}

    @staticmethod
    def _check_color(color: str | None) -> str | None:
        if not color:
            return None
        if not _COLOR.match(color):
            raise FamilyError(tr("Couleur invalide (attendu : #RRGGBB)."))
        return color.upper()

    def create(self, name: str, color: str | None = None) -> TagFamily:
        n = clean_name(name)
        color = self._check_color(color)
        key = fold_text(n)
        with immediate(self._c) as c:
            if self.by_name(n) is not None:
                raise FamilyError(tr("La famille « {name} » existe déjà.", name=n))
            nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 10 FROM tag_family").fetchone()[0]
            fid = c.execute("INSERT INTO tag_family(name, name_key, color, sort, builtin) VALUES(?,?,?,?,0)",
                            (n, key, color, nxt)).lastrowid
        return TagFamily(int(fid), n, color, int(nxt), False)

    def rename(self, family_id: int, new_name: str) -> TagFamily:
        n = clean_name(new_name)
        key = fold_text(n)
        with immediate(self._c) as c:
            cur = self._require(family_id)
            ex = self.by_name(n)
            if ex is not None and ex.id != family_id:
                raise FamilyError(tr("La famille « {name} » existe déjà.", name=ex.name))
            c.execute("UPDATE tag_family SET name=?, name_key=? WHERE id=?", (n, key, family_id))
        return TagFamily(family_id, n, cur.color, cur.sort, cur.builtin)

    def set_color(self, family_id: int, color: str | None) -> None:
        color = self._check_color(color)
        with immediate(self._c) as c:
            self._require(family_id)
            c.execute("UPDATE tag_family SET color=? WHERE id=?", (color, family_id))

    def delete(self, family_id: int) -> None:
        """Supprime une famille personnalisée ; ses étiquettes deviennent « sans famille »."""
        with immediate(self._c) as c:
            if self._require(family_id).builtin:
                raise FamilyError(tr("Une famille d'origine ne peut pas être supprimée."))
            c.execute("DELETE FROM tag_family WHERE id=?", (family_id,))      # tag.family_id -> NULL

    def reorder(self, family_ids: Iterable[int]) -> None:
        """Nouvel ordre d'affichage : les ids donnés d'abord (dans l'ordre), les autres ensuite."""
        ids = list(dict.fromkeys(family_ids))
        with immediate(self._c) as c:
            rest = [r["id"] for r in c.execute("SELECT id FROM tag_family ORDER BY sort, id")
                    if r["id"] not in set(ids)]
            known = {r["id"] for r in c.execute("SELECT id FROM tag_family")}
            for pos, fid in enumerate([i for i in ids if i in known] + rest):
                c.execute("UPDATE tag_family SET sort=? WHERE id=?", ((pos + 1) * 10, fid))

    def move(self, family_id: int, delta: int) -> None:
        """Décale une famille de `delta` rangs (négatif : vers le haut)."""
        with immediate(self._c):
            order = [f.id for f in self.list()]
            self._require(family_id)
            i = order.index(family_id)
            j = max(0, min(len(order) - 1, i + delta))
            order.insert(j, order.pop(i))
            self.reorder(order)

    def set_family(self, tag_id: int, family_id: int | None) -> None:
        """Rattache une étiquette à une famille (None : sans famille)."""
        with immediate(self._c) as c:
            if c.execute("SELECT 1 FROM tag WHERE id=?", (tag_id,)).fetchone() is None:
                raise TagError(tr("Ce tag n'existe plus."))
            if family_id is not None:
                self._require(family_id)
            c.execute("UPDATE tag SET family_id=? WHERE id=?", (family_id, tag_id))

    def merge_tags(self, src_id: int, dst_id: int) -> int:
        """Fusionne `src` dans `dst` puis supprime `src` ; retourne le nombre de motifs rattachés à `dst`.

        Sur conflit, la ligne la plus « forte » l'emporte : manuelle > automatique > rejetée (un rejet
        n'écrase jamais une étiquette posée). `dst` hérite de la famille de `src` s'il n'en a pas.
        """
        if src_id == dst_id:
            raise TagError(tr("Impossible de fusionner un tag avec lui-même."))
        with immediate(self._c) as c:
            src = c.execute("SELECT family_id FROM tag WHERE id=?", (src_id,)).fetchone()
            dst = c.execute("SELECT family_id FROM tag WHERE id=?", (dst_id,)).fetchone()
            if src is None or dst is None:
                raise TagError(tr("Ce tag n'existe plus."))
            c.execute(
                "INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                "SELECT pattern_id, ?, source, confidence, rejected FROM pattern_tag WHERE tag_id=? "
                "ON CONFLICT(pattern_id, tag_id) DO UPDATE SET source=excluded.source, "
                "confidence=excluded.confidence, rejected=excluded.rejected WHERE "
                + _RANK.format(t="excluded") + " > " + _RANK.format(t="pattern_tag"), (dst_id, src_id))
            if dst["family_id"] is None and src["family_id"] is not None:
                c.execute("UPDATE tag SET family_id=? WHERE id=?", (src["family_id"], dst_id))
            c.execute("DELETE FROM tag WHERE id=?", (src_id,))              # pattern_tag(src) en CASCADE
            return c.execute("SELECT count(*) FROM pattern_tag WHERE tag_id=? AND rejected=0",
                             (dst_id,)).fetchone()[0]
