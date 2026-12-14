"""Familles d'étiquettes (migration 008) : CRUD, ordre, rattachement d'une étiquette, fusion d'étiquettes."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core.db import Database, immediate
from core.i18n import tr
from core import i18n, tag_names
from core.repos.tags import COUNTED_SQL, TagError, clean_name
from core.repos.terms import FAMILY_TERMS, TAG_TERMS, TermTaken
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
    label_fr: str | None = None
    label_en: str | None = None


class TagFamilyRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    @staticmethod
    def _fam(r, n: int = 0) -> TagFamily:
        return TagFamily(r["id"], r["name"], r["color"], r["sort"], bool(r["builtin"]), n,
                         r["label_fr"], r["label_en"])

    def get(self, family_id: int) -> TagFamily | None:
        r = self._c.execute("SELECT * FROM tag_family WHERE id=?", (family_id,)).fetchone()
        return self._fam(r) if r else None

    def by_name(self, name: str) -> TagFamily | None:
        fid = self._resolve(name)
        return self.get(fid) if fid is not None else None

    def _resolve(self, text: str) -> int | None:
        """Famille portant déjà ce nom, ce libellé ou cet alias (ou son équivalent FR/EN du vocabulaire)."""
        c = self._c
        if (fid := FAMILY_TERMS.resolve(c, text)) is not None:
            return fid
        for form in tag_names.vocab_forms(text):
            if (fid := FAMILY_TERMS.resolve(c, form)) is not None:
                return fid
        return None

    def _exists(self, fid: int) -> FamilyError:
        return FamilyError(tr("La famille « {name} » existe déjà.", name=self._require(fid).name))

    def _add_terms(self, fid: int, texts) -> None:
        try:
            FAMILY_TERMS.add(self._c, fid, texts)
        except TermTaken as exc:
            raise self._exists(exc.owner_id) from None

    @staticmethod
    def _labels_for(n: str) -> tuple[str | None, str | None]:
        """(label_fr, label_en) d'un nom neuf : le vocabulaire, sinon le texte dans la langue active."""
        if v := tag_names.vocab(n):
            return v
        return (None, n) if i18n.language() == "en" else (n, None)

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
            if (ex := self._resolve(n)) is not None:
                raise self._exists(ex)
            nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 10 FROM tag_family").fetchone()[0]
            fr, en = self._labels_for(n)
            fid = int(c.execute("INSERT INTO tag_family(name, name_key, color, sort, builtin, label_fr, label_en) "
                                "VALUES(?,?,?,?,0,?,?)", (n, key, color, nxt, fr, en)).lastrowid)
            self._add_terms(fid, (n,))
            FAMILY_TERMS.add(c, fid, (fr, en), skip_taken=True)
        return TagFamily(fid, n, color, int(nxt), False, 0, fr, en)

    def ensure(self, text: str) -> TagFamily:
        """La famille correspondant au texte (nom, libellé FR/EN, alias) ; créée si elle n'existe pas.
        Un mot nouveau du vocabulaire (« animals ») devient un alias."""
        n = clean_name(text)
        with immediate(self._c):
            if (fid := self._resolve(n)) is None:
                return self.create(n)
            if FAMILY_TERMS.resolve(self._c, n) is None:
                self._add_terms(fid, (n,))
            return self._require(fid)

    def rename(self, family_id: int, new_name: str) -> TagFamily:
        n = clean_name(new_name)
        key = fold_text(n)
        with immediate(self._c) as c:
            cur = self._require(family_id)
            ex = self._resolve(n)
            if ex is not None and ex != family_id:
                raise self._exists(ex)
            col = "label_en" if i18n.language() == "en" else "label_fr"
            c.execute(f"UPDATE tag_family SET name=?, name_key=?, {col}=? WHERE id=?", (n, key, n, family_id))
            self._add_terms(family_id, (n,))                      # l'ancien nom reste un alias
            return self._require(family_id)

    def aliases(self, family_id: int) -> list[str]:
        return FAMILY_TERMS.aliases(self._c, family_id)

    def set_aliases(self, family_id: int, texts: Iterable[str]) -> None:
        with immediate(self._c) as c:
            self._require(family_id)
            try:
                FAMILY_TERMS.set_aliases(c, family_id, texts)
            except TermTaken as exc:
                raise self._exists(exc.owner_id) from None

    def set_labels(self, family_id: int, fr: str | None, en: str | None) -> TagFamily:
        """Libellés FR/EN (vide : absent) ; les anciens restent des alias, `name` est inchangé."""
        fr, en = normalize_spaces(fr or "") or None, normalize_spaces(en or "") or None
        with immediate(self._c) as c:
            self._require(family_id)
            self._add_terms(family_id, (fr, en))
            c.execute("UPDATE tag_family SET label_fr=?, label_en=? WHERE id=?", (fr, en, family_id))
            return self._require(family_id)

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
        n'écrase jamais une étiquette posée). `dst` hérite de la famille et des libellés manquants de `src` ;
        les termes de `src` (son nom devient un alias) passent à `dst`.
        """
        if src_id == dst_id:
            raise TagError(tr("Impossible de fusionner un tag avec lui-même."))
        with immediate(self._c) as c:
            for i in (src_id, dst_id):
                if c.execute("SELECT 1 FROM tag WHERE id=?", (i,)).fetchone() is None:
                    raise TagError(tr("Ce tag n'existe plus."))
            TAG_TERMS.move(c, src_id, dst_id)
            return _merge_tag_rows(c, src_id, dst_id)

    def merge_families(self, src_id: int, dst_id: int) -> int:
        """Fusionne la famille `src` dans `dst` (étiquettes rattachées, termes déplacés) puis supprime `src` ;
        retourne le nombre d'étiquettes de `dst`. Refusée pour une famille d'origine, comme la suppression."""
        if src_id == dst_id:
            raise FamilyError(tr("Impossible de fusionner une famille avec elle-même."))
        with immediate(self._c) as c:
            src, _ = self._require(src_id), self._require(dst_id)
            if src.builtin:
                raise FamilyError(tr("Une famille d'origine ne peut pas être supprimée."))
            FAMILY_TERMS.move(c, src_id, dst_id)
            _merge_family_rows(c, src_id, dst_id)
            return c.execute("SELECT count(*) FROM tag WHERE family_id=?", (dst_id,)).fetchone()[0]


def _merge_tag_rows(c: sqlite3.Connection, src_id: int, dst_id: int) -> int:
    """Poses, famille et libellés de `src` vers `dst`, puis suppression de `src` (ses termes doivent déjà être
    déplacés) ; retourne le nombre de motifs visibles de `dst`."""
    src = c.execute("SELECT family_id FROM tag WHERE id=?", (src_id,)).fetchone()
    dst = c.execute("SELECT family_id FROM tag WHERE id=?", (dst_id,)).fetchone()
    c.execute(
        "INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
        "SELECT pattern_id, ?, source, confidence, rejected FROM pattern_tag WHERE tag_id=? "
        "ON CONFLICT(pattern_id, tag_id) DO UPDATE SET source=excluded.source, "
        "confidence=excluded.confidence, rejected=excluded.rejected WHERE "
        + _RANK.format(t="excluded") + " > " + _RANK.format(t="pattern_tag"), (dst_id, src_id))
    if dst["family_id"] is None and src["family_id"] is not None:
        c.execute("UPDATE tag SET family_id=? WHERE id=?", (src["family_id"], dst_id))
    _inherit_labels(c, "tag", src_id, dst_id)
    c.execute("DELETE FROM tag WHERE id=?", (src_id,))              # pattern_tag(src) en CASCADE
    return c.execute("SELECT count(*) FROM pattern_tag WHERE tag_id=? AND rejected=0", (dst_id,)).fetchone()[0]


def _merge_family_rows(c: sqlite3.Connection, src_id: int, dst_id: int) -> None:
    """Étiquettes et libellés de la famille `src` vers `dst`, puis suppression de `src` (termes déjà déplacés)."""
    c.execute("UPDATE tag SET family_id=? WHERE family_id=?", (dst_id, src_id))
    _inherit_labels(c, "tag_family", src_id, dst_id)
    c.execute("DELETE FROM tag_family WHERE id=?", (src_id,))


def _inherit_labels(c: sqlite3.Connection, table: str, src_id: int, dst_id: int) -> None:
    """`dst` récupère les libellés FR/EN qui lui manquent."""
    c.execute(f"UPDATE {table} SET label_fr=COALESCE(label_fr, (SELECT label_fr FROM {table} WHERE id=?)), "
              f"label_en=COALESCE(label_en, (SELECT label_en FROM {table} WHERE id=?)) WHERE id=?",
              (src_id, src_id, dst_id))
