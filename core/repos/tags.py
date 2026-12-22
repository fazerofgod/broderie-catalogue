"""Étiquettes : CRUD, doublons insensibles à la casse et aux accents, affectation groupée."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core import i18n, tag_names
from core.db import Database, immediate
from core.i18n import tr
from core.models import Tag
from core.repos.motifs import empty_sql
from core.repos.terms import FAMILY_TERMS, TAG_TERMS, TermTaken
from core.repositories import RepoError
from core.textutil import fold_text, normalize_spaces

MAX_NAME = 60
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


# Motif `p` présent : fichier non manquant dans un dossier source actif (partagé avec les compteurs du panneau)
PRESENT_SQL = ("EXISTS (SELECT 1 FROM pattern_file f WHERE f.pattern_id=p.id AND f.missing_since IS NULL AND "
               "f.folder_id IN (SELECT id FROM source_folder WHERE enabled=1))")
#: Compteurs des tags : un motif dont tous les fichiers sont manquants ou hors dossier actif ne compte plus
#: (motif sans fichier connu : compté, cas des imports/tests).
#: Les unités « vides » (voir `empty_sql`) sont masquées de la grille : elles ne comptent pas non plus.
COUNTED_SQL = ("((NOT EXISTS (SELECT 1 FROM pattern_file f WHERE f.pattern_id=p.id) OR " + PRESENT_SQL + ") AND NOT "
               + empty_sql("p.unit_id") + ")")


def similar_pattern_ids(c: sqlite3.Connection, pattern_id: int) -> list[int]:
    """Le motif et ses vignettes similaires : ses variantes, son unité et les tailles de sa famille."""
    return [r[0] for r in c.execute(
        "SELECT id FROM pattern WHERE id=? OR lead_id=? OR unit_id=? OR (family_id IS NOT NULL "
        "AND family_id=(SELECT family_id FROM pattern WHERE id=?))", (pattern_id,) * 4)]


def _in(ids: list[int]) -> str:
    return "pattern_id IN (" + ",".join("?" * len(ids)) + ")"


SOURCES = ("manual", "auto_name", "auto_vision")


@dataclass(frozen=True)
class AutoTagRow:
    """Étiquette automatique active d'un motif (non rejetée)."""
    tag: Tag
    source: str                 # 'auto_name' | 'auto_vision'
    confidence: float | None


class TagError(RepoError):
    """Étiquette invalide ou introuvable."""


class TagExists(TagError):
    """Une étiquette équivalente existe déjà (casse, accents, espaces ignorés)."""

    def __init__(self, existing: Tag) -> None:
        super().__init__(tr("Le tag « {name} » existe déjà.", name=existing.name))
        self.existing = existing


def clean_name(name: str) -> str:
    n = normalize_spaces(name or "")
    if not n:
        raise TagError(tr("Le nom du tag est vide."))
    if len(n) > MAX_NAME:
        raise TagError(tr("Le nom du tag dépasse {max} caractères.", max=MAX_NAME))
    return n


class TagRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    @staticmethod
    def _tag(r, count: int = 0) -> Tag:
        return Tag(r["id"], r["name"], r["color"], count, r["family_id"], r["label_fr"], r["label_en"])

    def _resolve(self, text: str) -> Tag | None:
        """Tag portant déjà ce nom, ce libellé ou cet alias (ou son équivalent FR/EN du vocabulaire)."""
        tid = TAG_TERMS.resolve(self._c, text)
        for form in tag_names.vocab_forms(text):
            if tid is None:
                tid = TAG_TERMS.resolve(self._c, form)
        return self.get(tid) if tid is not None else None

    def _add_terms(self, tag_id: int, texts) -> None:
        try:
            TAG_TERMS.add(self._c, tag_id, texts)
        except TermTaken as exc:
            raise TagExists(self._require(exc.owner_id)) from None

    def get(self, tag_id: int) -> Tag | None:
        r = self._c.execute("SELECT id, name, color, family_id, label_fr, label_en FROM tag WHERE id=?",
                            (tag_id,)).fetchone()
        return self._tag(r) if r else None

    def _require(self, tag_id: int) -> Tag:
        t = self.get(tag_id)
        if t is None:
            raise TagError(tr("Ce tag n'existe plus."))
        return t

    @staticmethod
    def _check_color(color: str | None) -> str | None:
        if color is None or color == "":
            return None
        if not _COLOR.match(color):
            raise TagError(tr("Couleur invalide (attendu : #RRGGBB)."))
        return color.upper()

    def create(self, name: str, color: str | None = None, family_id: int | None = None) -> Tag:
        n = clean_name(name)
        color = self._check_color(color)
        key = fold_text(n)
        with immediate(self._c) as c:
            if (ex := self._resolve(n)) is not None:
                raise TagExists(ex)
            if family_id is not None and c.execute("SELECT 1 FROM tag_family WHERE id=?",
                                                   (family_id,)).fetchone() is None:
                raise TagError(tr("Cette famille n'existe plus."))
            fr, en = tag_names.vocab(n) or ((None, n) if i18n.language() == "en" else (n, None))
            tid = int(c.execute("INSERT INTO tag(name, color, name_key, family_id, label_fr, label_en) "
                                "VALUES(?,?,?,?,?,?)", (n, color, key, family_id, fr, en)).lastrowid)
            self._add_terms(tid, (n,))
            TAG_TERMS.add(c, tid, (fr, en), skip_taken=True)
        return Tag(tid, n, color, 0, family_id, fr, en)

    def ensure(self, text: str, family_id: int | None = None) -> Tag:
        """Le tag correspondant au texte (nom, libellé FR/EN, alias, vocabulaire) ; créé s'il n'existe pas.
        Un mot nouveau du vocabulaire (« bunny ») est ajouté comme alias du tag trouvé."""
        n = clean_name(text)
        with immediate(self._c):
            if (ex := self._resolve(n)) is None:
                return self.create(n, family_id=family_id)
            if TAG_TERMS.resolve(self._c, n) is None:
                self._add_terms(ex.id, (n,))
            return ex

    def rename(self, tag_id: int, new_name: str) -> Tag:
        n = clean_name(new_name)
        key = fold_text(n)
        with immediate(self._c) as c:
            cur = self._require(tag_id)
            ex = self._resolve(n)
            if ex is not None and ex.id != tag_id:
                raise TagExists(ex)
            col = "label_en" if i18n.language() == "en" else "label_fr"
            c.execute(f"UPDATE tag SET name=?, name_key=?, {col}=? WHERE id=?", (n, key, n, tag_id))
            self._add_terms(tag_id, (n,))                           # l'ancien nom reste un alias
            return self._require(tag_id)

    def aliases(self, tag_id: int) -> list[str]:
        return TAG_TERMS.aliases(self._c, tag_id)

    def set_aliases(self, tag_id: int, texts: Iterable[str]) -> None:
        with immediate(self._c) as c:
            self._require(tag_id)
            try:
                TAG_TERMS.set_aliases(c, tag_id, texts)
            except TermTaken as exc:
                raise TagExists(self._require(exc.owner_id)) from None

    def set_labels(self, tag_id: int, fr: str | None, en: str | None) -> Tag:
        """Libellés FR/EN (vide : absent) ; les anciens restent des alias, `name` est inchangé."""
        fr, en = normalize_spaces(fr or "") or None, normalize_spaces(en or "") or None
        with immediate(self._c) as c:
            self._require(tag_id)
            self._add_terms(tag_id, (fr, en))
            c.execute("UPDATE tag SET label_fr=?, label_en=? WHERE id=?", (fr, en, tag_id))
            return self._require(tag_id)

    def delete(self, tag_id: int) -> None:
        with immediate(self._c) as c:
            self._require(tag_id)
            c.execute("DELETE FROM tag WHERE id=?", (tag_id,))     # pattern_tag en CASCADE

    def set_color(self, tag_id: int, color: str | None) -> None:
        color = self._check_color(color)
        with immediate(self._c) as c:
            self._require(tag_id)
            c.execute("UPDATE tag SET color=? WHERE id=?", (color, tag_id))

    def list(self) -> list[Tag]:
        rows = self._c.execute(
            "SELECT t.id, t.name, t.color, t.family_id, t.label_fr, t.label_en, (SELECT count(DISTINCT p.unit_id) FROM pattern_tag pt "
            "JOIN pattern p ON p.id=pt.pattern_id WHERE pt.tag_id=t.id AND pt.rejected=0 AND " + COUNTED_SQL + ") AS n "
            "FROM tag t").fetchall()
        tags = [self._tag(r, r["n"]) for r in rows]
        return sorted(tags, key=lambda t: (fold_text(t.name), t.name))

    @staticmethod
    def _family_leads(c: sqlite3.Connection, pattern_id: int) -> list[int]:
        """Le motif, puis les autres chefs de sa famille de tailles (le motif seul hors famille)."""
        r = c.execute("SELECT family_id FROM pattern WHERE id=?", (pattern_id,)).fetchone()
        if r is None or r["family_id"] is None:
            return [pattern_id]
        others = [x[0] for x in c.execute("SELECT id FROM pattern WHERE family_id=? AND lead_id IS NULL AND id<>?",
                                          (r["family_id"], pattern_id))]
        return [pattern_id, *others]

    def assign(self, tag_id: int, pattern_ids: Iterable[int]) -> int:
        """Pose l'étiquette À LA MAIN (idempotent, atomique) ; retourne le nombre d'ajouts visibles.

        Une étiquette posée à la main l'emporte sur une étiquette automatique (même rejetée) : la ligne
        passe en `manual`, sans confiance, non rejetée.
        """
        ids = sorted(set(pattern_ids))
        with immediate(self._c) as c:
            self._require(tag_id)
            added = 0
            for i in ids:
                prev = c.execute("SELECT pt.source, pt.rejected FROM pattern p LEFT JOIN pattern_tag pt "
                                 "ON pt.pattern_id=p.id AND pt.tag_id=? WHERE p.id=?", (tag_id, i)).fetchone()
                if prev is None:
                    continue                                  # motif inconnu
                if prev["source"] is None or prev["rejected"]:
                    added += 1                                # n'était pas visible
                for tgt in self._family_leads(c, i):          # famille de tailles : toutes ses cartes
                    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(?,?) "
                              "ON CONFLICT(pattern_id, tag_id) DO UPDATE SET source='manual', confidence=NULL, "
                              "rejected=0", (tgt, tag_id))
            return added

    def unassign(self, tag_id: int, pattern_ids: Iterable[int]) -> int:
        """Retire l'étiquette : suppression si manuelle ; si automatique, ligne conservée en `rejected=1`
        (jamais réappliquée). Retourne le nombre de retraits visibles."""
        ids = sorted(set(pattern_ids))
        with immediate(self._c) as c:
            self._require(tag_id)
            before = c.total_changes
            for i in ids:
                sim = similar_pattern_ids(c, i)
                c.execute(f"UPDATE pattern_tag SET rejected=1 WHERE tag_id=? AND source<>'manual' "
                          f"AND rejected=0 AND {_in(sim)}", (tag_id, *sim))
                c.execute(f"DELETE FROM pattern_tag WHERE tag_id=? AND source='manual' AND {_in(sim)}",
                          (tag_id, *sim))
            return c.total_changes - before

    def scope_ids(self, pattern_ids: Iterable[int]) -> list[int]:
        """Tous les motifs dont la ligne `pattern_tag` peut changer quand on pose/retire une étiquette sur ces motifs."""
        out: set[int] = set()
        for i in set(pattern_ids):
            out.update(similar_pattern_ids(self._c, i))
            out.update(self._family_leads(self._c, i))
        return sorted(out)

    def tag_rows(self, tag_id: int, pattern_ids: Iterable[int]) -> list[dict]:
        """Lignes `pattern_tag` exactes (source, confiance, rejected…) de l'étiquette pour ces motifs."""
        ids = sorted(set(pattern_ids))
        out = []
        for i in range(0, len(ids), 900):
            part = ids[i:i + 900]
            cur = self._c.execute(f"SELECT * FROM pattern_tag WHERE tag_id=? AND {_in(part)}", (tag_id, *part))
            out += [dict(r) for r in cur]
        return out

    def set_tag_rows(self, tag_id: int, pattern_ids: Iterable[int], rows: list[dict]) -> None:
        """Remplace les lignes de l'étiquette pour ces motifs par `rows` (annulation/rétablissement exacts)."""
        ids = sorted(set(pattern_ids))
        with immediate(self._c) as c:
            for i in range(0, len(ids), 900):
                part = ids[i:i + 900]
                c.execute(f"DELETE FROM pattern_tag WHERE tag_id=? AND {_in(part)}", (tag_id, *part))
            for r in rows:
                if (c.execute("SELECT 1 FROM pattern WHERE id=?", (r["pattern_id"],)).fetchone()
                        and c.execute("SELECT 1 FROM tag WHERE id=?", (r["tag_id"],)).fetchone()):    # tag supprimé entre-temps : ignoré
                    c.execute(f"INSERT INTO pattern_tag({','.join(r)}) VALUES({','.join('?' * len(r))})", list(r.values()))

    # --- étiquettes automatiques -------------------------------------------------------------------
    def _family_id(self, name: str) -> int:
        """Id de la famille `name` (créée, non intégrée, en fin d'ordre si absente)."""
        c = self._c
        name = normalize_spaces(name)
        if (fid := FAMILY_TERMS.resolve(c, name)) is not None:
            return fid
        nxt = c.execute("SELECT COALESCE(MAX(sort), 0) + 10 FROM tag_family").fetchone()[0]
        fr, en = tag_names.vocab(name) or (name, None)
        fid = int(c.execute("INSERT INTO tag_family(name, name_key, sort, builtin, label_fr, label_en) "
                            "VALUES(?,?,?,0,?,?)", (name, fold_text(name), nxt, fr, en)).lastrowid)
        FAMILY_TERMS.add(c, fid, (name, fr, en), skip_taken=True)
        return fid

    def apply_auto(self, pattern_id: int, tags: Iterable) -> int:
        """Applique des étiquettes automatiques (objets avec `name_fr`, `family`, `source`, `confidence`).

        Crée étiquettes/familles au besoin. Les lignes `manual` et `rejected` ne sont JAMAIS touchées ;
        pour une ligne automatique existante, source et confiance sont mises à jour.
        Retourne le nombre de nouvelles étiquettes visibles.
        """
        added = 0
        with immediate(self._c) as c:
            if c.execute("SELECT 1 FROM pattern WHERE id=?", (pattern_id,)).fetchone() is None:
                return 0
            for t in tags:
                if t.source not in ("auto_name", "auto_vision"):
                    raise TagError("Source de tag automatique invalide.")
                n = clean_name(t.name_fr)
                tag = self._resolve(n)                     # un tag renommé n'est pas recréé
                if tag is None:
                    fr, en = tag_names.vocab(n) or (n, None)
                    tid = int(c.execute(
                        "INSERT INTO tag(name, color, name_key, family_id, label_fr, label_en) VALUES(?,?,?,?,?,?)",
                        (n, None, fold_text(n), self._family_id(t.family) if t.family else None, fr, en)).lastrowid)
                    TAG_TERMS.add(c, tid, (n, fr, en), skip_taken=True)
                else:
                    tid = tag.id
                    if tag.family_id is None and t.family:
                        c.execute("UPDATE tag SET family_id=? WHERE id=?", (self._family_id(t.family), tid))
                had = c.execute("SELECT 1 FROM pattern_tag WHERE pattern_id=? AND tag_id=?",
                                (pattern_id, tid)).fetchone()
                c.execute("INSERT INTO pattern_tag(pattern_id, tag_id, source, confidence, rejected) "
                          "VALUES(?,?,?,?,0) ON CONFLICT(pattern_id, tag_id) DO UPDATE SET "
                          "source=excluded.source, confidence=excluded.confidence "
                          "WHERE pattern_tag.source<>'manual' AND pattern_tag.rejected=0",
                          (pattern_id, tid, t.source, float(t.confidence)))
                added += 0 if had else 1
        return added

    def confirm(self, pattern_id: int, tag_id: int) -> int:
        """Transforme une étiquette automatique (non rejetée) en étiquette manuelle."""
        with immediate(self._c) as c:
            self._require(tag_id)
            before = c.total_changes
            sim = similar_pattern_ids(c, pattern_id)
            c.execute("UPDATE pattern_tag SET source='manual', confidence=NULL WHERE tag_id=? AND rejected=0 "
                      f"AND source<>'manual' AND {_in(sim)}", (tag_id, *sim))
            return c.total_changes - before

    def confirmable_ids(self, pattern_id: int, tag_id: int) -> list[int]:
        """Motifs que `confirm` va réellement passer en manuel (tailles sœurs comprises) : à garder pour `unconfirm`."""
        sim = similar_pattern_ids(self._c, pattern_id)
        return [r[0] for r in self._c.execute(
            "SELECT pattern_id FROM pattern_tag WHERE tag_id=? AND rejected=0 AND source<>'manual' AND "
            + _in(sim), (tag_id, *sim))]

    def unconfirm(self, pattern_id: int, tag_id: int, source: str, confidence: float | None,
                  only_ids: list[int] | None = None) -> int:
        """Annule `confirm` : l'étiquette manuelle redevient proposée (source et confiance d'origine).
        `only_ids` : motifs réellement confirmés (un tag posé à la main avant reste manuel) ; sinon toute la famille."""
        if source not in SOURCES or source == "manual":
            raise ValueError(f"Source automatique attendue : {source}")
        with immediate(self._c) as c:
            self._require(tag_id)
            before = c.total_changes
            sim = similar_pattern_ids(c, pattern_id)
            if only_ids is not None:
                sim = [i for i in sim if i in set(only_ids)]
                if not sim:
                    return 0
            c.execute("UPDATE pattern_tag SET source=?, confidence=? WHERE tag_id=? AND rejected=0 "
                      f"AND source='manual' AND {_in(sim)}", (source, confidence, tag_id, *sim))
            return c.total_changes - before

    def auto_tags(self, pattern_id: int) -> list[AutoTagRow]:
        """Étiquettes automatiques actives (non rejetées) du motif, meilleure confiance d'abord."""
        rows = self._c.execute(
            "SELECT t.id, t.name, t.color, t.family_id, t.label_fr, t.label_en, pt.source, pt.confidence FROM pattern_tag pt "
            "JOIN tag t ON t.id=pt.tag_id WHERE pt.pattern_id=? AND pt.source<>'manual' AND pt.rejected=0",
            (pattern_id,)).fetchall()
        out = [AutoTagRow(self._tag(r), r["source"], r["confidence"]) for r in rows]
        return sorted(out, key=lambda a: (-(a.confidence or 0.0), fold_text(a.tag.name)))

    def confirm_all(self, pattern_id: int) -> int:
        """Confirme toutes les étiquettes automatiques actives du motif ; retourne le nombre confirmé."""
        return sum(1 for a in self.auto_tags(pattern_id) if self.confirm(pattern_id, a.tag.id))

    def pending_units(self) -> int:
        """Nombre de cartes (unités) portant au moins une étiquette automatique non confirmée."""
        return self._c.execute(
            "SELECT count(DISTINCT p.unit_id) FROM pattern_tag pt JOIN pattern p ON p.id=pt.pattern_id "
            "WHERE pt.rejected=0 AND pt.source<>'manual' AND NOT " + empty_sql("p.unit_id")).fetchone()[0]

    def pending_count(self) -> int:
        """Nombre de poses automatiques à valider (couples carte/étiquette, une par unité)."""
        return self._c.execute(
            "SELECT count(*) FROM (SELECT DISTINCT p.unit_id, pt.tag_id FROM pattern_tag pt "
            "JOIN pattern p ON p.id=pt.pattern_id WHERE pt.rejected=0 AND pt.source<>'manual' AND NOT "
            + empty_sql("p.unit_id") + ")").fetchone()[0]

    def auto_placed(self, pattern_id: int) -> list[tuple[str, str | None]]:
        """(étiquette, famille) des poses automatiques actives (non rejetées) d'un motif."""
        return [(r[0], r[1]) for r in self._c.execute(
            "SELECT t.name, f.name FROM pattern_tag pt JOIN tag t ON t.id=pt.tag_id "
            "LEFT JOIN tag_family f ON f.id=t.family_id WHERE pt.pattern_id=? AND pt.rejected=0 "
            "AND pt.source IN ('auto_name','auto_vision') ORDER BY t.name_key", (pattern_id,))]

    def auto_only_ids(self) -> set[int]:
        """Étiquettes visibles dont TOUTES les poses actives sont automatiques (marquées ✦ dans l'arbre)."""
        rows = self._c.execute(
            "SELECT tag_id FROM pattern_tag WHERE rejected=0 GROUP BY tag_id HAVING max(source='manual')=0")
        return {int(r[0]) for r in rows}

    def clear_auto(self) -> int:
        """Efface les étiquettes automatiques NON confirmées (les rejets sont conservés : jamais réappliqués).

        Les étiquettes devenues sans aucune pose (créées par l'analyse) sont supprimées. Retourne le nombre de
        poses effacées."""
        with immediate(self._c) as c:
            touched = [r[0] for r in c.execute(
                "SELECT DISTINCT tag_id FROM pattern_tag WHERE rejected=0 AND source<>'manual'")]
            n = c.execute("DELETE FROM pattern_tag WHERE rejected=0 AND source<>'manual'").rowcount
            for tid in touched:
                c.execute("DELETE FROM tag WHERE id=? AND NOT EXISTS (SELECT 1 FROM pattern_tag WHERE tag_id=?)",
                          (tid, tid))
            return n

    def auto_counts(self, pattern_ids) -> dict[int, int]:
        """{tag_id: nombre de ces motifs qui le portent en automatique (non rejeté, non confirmé)}."""
        ids, out = sorted(set(pattern_ids)), {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in self._c.execute(
                    "SELECT tag_id, count(*) AS n FROM pattern_tag WHERE rejected=0 AND source<>'manual' "
                    f"AND pattern_id IN ({','.join('?' * len(part))}) GROUP BY tag_id", part):
                out[r["tag_id"]] = out.get(r["tag_id"], 0) + r["n"]
        return out

    def auto_tags_unit(self, pattern_id: int) -> list[AutoTagRow]:
        """Étiquettes visibles de l'unité du motif (carte ou famille de tailles) qui ne sont QUE automatiques
        (aucune pose manuelle sur aucune taille) ; meilleure confiance d'abord."""
        rows = self._c.execute(
            "SELECT t.id, t.name, t.color, t.family_id, t.label_fr, t.label_en, pt.source, pt.confidence FROM pattern_tag pt "
            "JOIN tag t ON t.id=pt.tag_id WHERE pt.rejected=0 AND pt.pattern_id IN "
            "(SELECT id FROM pattern WHERE unit_id=(SELECT unit_id FROM pattern WHERE id=?) OR id=?)",
            (pattern_id, pattern_id)).fetchall()
        manual = {r["id"] for r in rows if r["source"] == "manual"}
        best: dict[int, AutoTagRow] = {}
        for r in rows:
            if r["id"] in manual:
                continue
            cur = best.get(r["id"])
            if cur is None or (r["confidence"] or 0.0) > (cur.confidence or 0.0):
                best[r["id"]] = AutoTagRow(self._tag(r), r["source"], r["confidence"])
        return sorted(best.values(), key=lambda a: (-(a.confidence or 0.0), fold_text(a.tag.name)))
