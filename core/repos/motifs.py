"""Motifs : requêtes filtrées/triées, notes, favoris, couleurs effectives et manuelles."""
from __future__ import annotations

import dataclasses
import json
import os
import sqlite3
from typing import Iterable

from core import alerts as alerts_mod, autotags, design_check, palettes, vision
from core.db import Database, immediate
from core.formats.design import NO_STITCH_ERROR
from core.i18n import tr
from core.models import CheminMotif, CouleurFil, Filtres, Motif, Tag
from core.repos.inf import InfRepo
from core.repos.origins import IMPORTED_SQL
from core.repos.spool_map import SpoolMapRepo
from core.repos import undo_snapshot
from core.repositories import RepoError
from core.textutil import escape_like, fold_text

_ESC = "\\"
TRIS = {
    "titre": "fold(p.title) {d}, p.id",
    "format": "p.format {d}, fold(p.title), p.id",
    "points": "p.stitch_count IS NULL, p.stitch_count {d}, fold(p.title), p.id",
    "largeur": "p.width_mm IS NULL, p.width_mm {d}, fold(p.title), p.id",
    "hauteur": "p.height_mm IS NULL, p.height_mm {d}, fold(p.title), p.id",
    "couleurs": "p.color_count IS NULL, p.color_count {d}, fold(p.title), p.id",
    "ajout": "p.created_at {d}, p.id {d}",
    "duree": "p.stitch_count IS NULL, {dur} {d}, fold(p.title), p.id",     # {dur} : design_check.duration_sql
    "surface": "p.width_mm IS NULL OR p.height_mm IS NULL, p.width_mm * p.height_mm {d}, fold(p.title), p.id",
    # genre = premier tag (nom replié) parmi ceux de l'unité ; sans tag en dernier ; le sens ne joue que sur le nom
    "genre": ("(SELECT min(fold(t.name)) FROM pattern q JOIN pattern_tag pt ON pt.pattern_id=q.id AND pt.rejected=0 "
              "JOIN tag t ON t.id=pt.tag_id WHERE q.unit_id=p.unit_id) IS NULL, "
              "(SELECT min(fold(t.name)) FROM pattern q JOIN pattern_tag pt ON pt.pattern_id=q.id AND pt.rejected=0 "
              "JOIN tag t ON t.id=pt.tag_id WHERE q.unit_id=p.unit_id) {d}, fold(p.title), p.id"),
}
_COLS = ("p.id, p.sha256, p.title, p.format, p.favorite, p.notes, p.stitch_count, p.jump_count, "
         "p.trim_count, p.color_changes, p.color_count, p.width_mm, p.height_mm, p.parse_error, "
         "p.parse_warning, p.analyzed_version, p.created_at, p.lead_id, p.preview_id, p.card_id, "
         "p.family_id, p.size_label, p.weighted_stitches, "
         "p.preview_img_rel, (SELECT sf.path FROM source_folder sf WHERE sf.id=p.preview_img_folder) AS img_root")


# Unité de grille : une carte hors famille, ou la représentante d'une famille de tailles.
_UNIT = ("p.lead_id IS NULL AND (p.family_id IS NULL OR p.family_id=p.id) "
         "AND p.sha256 NOT IN (SELECT merged_sha FROM pattern_merge)")      # fusionnés : masqués partout
_PRESENT = ("EXISTS (SELECT 1 FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
            "WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL AND sf.enabled=1)")

EMPTY_MAX = 30      # sous ce nombre de points (toutes variantes lisibles), la vignette est « vide »


def empty_sql(unit: str) -> str:
    """Condition « l'unité `unit` est vide » (vue « Vignette vide », masquée partout ailleurs) :
    - au moins une variante « blanche » : lisible avec moins de EMPTY_MAX points, ou fichier sans aucun point
      cousu (erreur NO_STITCH_ERROR : rien à dessiner) ;
    - et aucune variante « pleine » : lisible avec EMPTY_MAX points ou plus, ou points inconnus (pas encore analysée).
    Un fichier illisible pour une autre raison (tronqué, format inconnu) n'est pas « vide » : il relève des alertes."""
    readable = "q.parse_error IS NULL AND q.format<>'vip'"
    no_stitch = NO_STITCH_ERROR.replace("'", "''")
    blank = (f"SELECT q.unit_id FROM pattern q WHERE ({readable} AND q.stitch_count<{EMPTY_MAX}) "
             f"OR q.parse_error='{no_stitch}'")
    full = (f"SELECT q.unit_id FROM pattern q WHERE {readable} "
            f"AND (q.stitch_count IS NULL OR q.stitch_count>={EMPTY_MAX})")
    return f"({unit} IN ({blank}) AND {unit} NOT IN ({full}))"


def _order(tri: str, desc: bool) -> tuple[str, list]:
    """(clause ORDER BY du tri, ses paramètres) : seul « duree » en a (réglages du temps de broderie)."""
    tpl = TRIS[tri]
    if "{dur}" not in tpl:
        return tpl.format(d="DESC" if desc else "ASC"), []
    dur, dargs = design_check.duration_sql("p")
    return tpl.format(d="DESC" if desc else "ASC", dur=dur), dargs


def _like(word: str) -> str:
    return f"%{escape_like(word, _ESC)}%"


class MotifRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    # --- construction de la requête ------------------------------------------------------
    # L'unité est la carte (chef + variantes), ou la FAMILLE de tailles (représentante) : chaque critère est
    # vrai si l'un des fichiers de l'unité (n'importe quelle taille ou format) le vérifie.
    @staticmethod
    def _text_sql(texte: str) -> tuple[str, list]:
        """Condition « recherche générale » sur l'unité `p` (ET entre mots/expressions, OU entre leurs formes :
        singulier/pluriel, FR/EN, synonymes — voir `autotags.query_plan`). ('', []) si la recherche est vide."""
        parts: list[str] = []
        vals: list = []
        for group in autotags.query_plan(texte).groups:
            ors = []
            for form in group:
                like = _like(form)
                ors.append(
                    f"fold(q.notes) LIKE ? ESCAPE '{_ESC}' OR fold(q.title) LIKE ? ESCAPE '{_ESC}' "
                    f"OR EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=q.id "
                    f"AND fold_name(pf.rel_path) LIKE ? ESCAPE '{_ESC}') "
                    f"OR EXISTS (SELECT 1 FROM pattern_tag pt JOIN tag_term tt ON tt.tag_id=pt.tag_id "
                    f"WHERE pt.pattern_id=q.id AND pt.rejected=0 AND tt.term_key LIKE ? ESCAPE '{_ESC}')")
                vals += [like] * 4
            parts.append(f"p.id IN (SELECT q.unit_id FROM pattern q WHERE {' OR '.join(ors)})")
        return " AND ".join(parts), vals

    @staticmethod
    def _where(f: Filtres, ignore_types: bool = False, vision: dict[int, float] | None = None,
               mode: str = "all") -> tuple[str, list]:
        """`vision` : unités retenues par la recherche visuelle (id d'unité -> cosinus). `mode` : « all » (texte
        OU vision) ou « text » (correspondances texte seules)."""
        cond: list[str] = [_UNIT]
        args: list = []

        def any_variant(sql: str, *values) -> None:
            cond.append(f"p.id IN (SELECT q.unit_id FROM pattern q WHERE {sql})")
            args.extend(values)

        if f.collection_id is not None:
            any_variant("EXISTS (SELECT 1 FROM collection_item ci WHERE ci.pattern_id=q.id AND ci.collection_id=?)",
                        f.collection_id)
        if f.work_queue_only:
            any_variant("EXISTS (SELECT 1 FROM work_queue wq WHERE wq.pattern_id=q.id)")
        if f.only_ids:
            cond.append("p.id IN (SELECT value FROM json_each(?))")
            args.append(json.dumps(sorted(set(f.only_ids))))
        if not f.inclure_manquants:
            any_variant(_PRESENT)
        if not f.inclure_illisibles and not f.seulement_vides:   # « Vignette vide » montre aussi les fichiers sans point
            any_variant("q.parse_error IS NULL AND q.format<>'vip'")
        if f.titre.strip():
            any_variant(f"fold(q.title) LIKE ? ESCAPE '{_ESC}'", _like(fold_text(f.titre.strip())))
        if f.types and not ignore_types:
            any_variant("q.format IN (%s)" % ",".join("?" * len(f.types)),
                        *[t.lower().lstrip(".") for t in f.types])
        if f.dossiers:
            parts, vals = [], []
            for d in f.dossiers:
                if d.rel:
                    parts.append(f"(pf.folder_id=? AND (pf.rel_path LIKE ? ESCAPE '{_ESC}'))")
                    vals += [d.source_id, escape_like(d.rel.strip("/"), _ESC) + "/%"]
                else:
                    parts.append("pf.folder_id=?")
                    vals.append(d.source_id)
            any_variant("EXISTS (SELECT 1 FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
                        "WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL AND sf.enabled=1 AND ("
                        + " OR ".join(parts) + "))", *vals)
        for tid in dict.fromkeys(f.tags_tous):
            any_variant("EXISTS (SELECT 1 FROM pattern_tag pt WHERE pt.pattern_id=q.id AND pt.rejected=0 AND pt.tag_id=?)", tid)
        if f.tags_un:
            any_variant("EXISTS (SELECT 1 FROM pattern_tag pt WHERE pt.pattern_id=q.id AND pt.rejected=0 AND pt.tag_id IN (%s))"
                        % ",".join("?" * len(f.tags_un)), *f.tags_un)
        if f.sans_tag:
            cond.append("p.id NOT IN (SELECT q.unit_id FROM pattern q "
                        "JOIN pattern_tag pt ON pt.pattern_id=q.id AND pt.rejected=0)")
        if f.a_valider:
            cond.append("p.id IN (SELECT q.unit_id FROM pattern q JOIN pattern_tag pt "
                        "ON pt.pattern_id=q.id AND pt.rejected=0 AND pt.source<>'manual')")
        if f.importes:
            any_variant(f"EXISTS (SELECT 1 FROM pattern_origin o WHERE o.sha256=q.sha256 AND {IMPORTED_SQL})")
        if f.favoris:
            any_variant("q.favorite=1")
        for bound, op in ((f.duree_max_min, "<="), (f.duree_min_min, ">")):
            if bound is not None:       # minutes arrondies, comme l'affichage (format_duration)
                dur, dargs = design_check.duration_sql("p")
                cond.append(f"p.stitch_count IS NOT NULL AND ROUND({dur} / 60.0) {op} ?")
                args.extend([*dargs, int(bound)])
        cond.append(empty_sql("p.id") if f.seulement_vides else "NOT " + empty_sql("p.id"))
        if f.alerts_only:
            cond.append(alerts_mod.sql_any())
        if f.to_convert:
            cond.append(alerts_mod.SQL_NO_EXP)
        if f.fix_only:
            cond.append(alerts_mod.sql_fixable())
        text_sql, text_args = MotifRepo._text_sql(f.texte)
        if text_sql:
            if not vision or mode == "text":
                cond.append(text_sql)
                args.extend(text_args)
            else:
                by_vision = "p.id IN (SELECT value FROM json_each(?))"
                blob = json.dumps(sorted(vision))
                cond.append(f"(({text_sql}) OR {by_vision})")
                args.extend([*text_args, blob])
        return " WHERE " + " AND ".join(cond), args

    # --- recherche visuelle (empreintes stockées, sans inférence) ---------------------------------
    def _vision_units(self, f: Filtres) -> dict[int, float]:
        """Unités dont une carte a une empreinte proche du libellé visuel désigné par `f.texte` (id d'unité ->
        meilleur cosinus). Vide si la recherche n'est pas un libellé du vocabulaire ou sans empreinte."""
        plan = autotags.query_plan(f.texte) if f.texte.strip() else None
        if plan is None or not plan.vision_keys:
            return {}
        hits = vision.search_ids(self._c, str(self._db.path), plan.vision_keys)
        if not hits:
            return {}
        out: dict[int, float] = {}
        for r in self._c.execute("SELECT q.id, q.unit_id FROM pattern q WHERE q.id IN (SELECT value FROM json_each(?))",
                                 (json.dumps(sorted(hits)),)):
            u = r["unit_id"] if r["unit_id"] is not None else r["id"]
            out[u] = max(out.get(u, -1.0), hits[r["id"]])
        return out

    def _split_ids(self, f: Filtres, vis: dict[int, float], tri: str = "titre",
                   desc: bool = False) -> tuple[list[int], list[int]]:
        """(unités à correspondance texte dans l'ordre du tri, unités purement visuelles par similarité
        décroissante) ; tous les autres filtres sont respectés."""
        where, args = self._where(f, vision=vis, mode="text")
        order, oargs = _order(tri, desc)
        text_ids = [r[0] for r in self._c.execute(f"SELECT p.id FROM pattern p{where} ORDER BY {order}",
                                                  [*args, *oargs])]
        if not vis:
            return text_ids, []
        where, args = self._where(dataclasses.replace(f, texte=""))
        cand = [r[0] for r in self._c.execute(
            f"SELECT p.id FROM pattern p{where} AND p.id IN (SELECT value FROM json_each(?))",
            [*args, json.dumps(sorted(vis))])]
        seen = set(text_ids)
        return text_ids, sorted((i for i in cand if i not in seen), key=lambda i: (-vis[i], i))

    # --- lecture -----------------------------------------------------------------------------
    def query(self, filtres: Filtres | None = None, tri: str = "titre", offset: int = 0,
              limit: int = 100, desc: bool = False) -> list[Motif]:
        f = filtres or Filtres()
        if tri not in TRIS:
            raise RepoError(f"Tri inconnu : {tri}")
        vis = self._vision_units(f)
        offset, limit = max(0, int(offset)), max(0, int(limit))
        if not vis:
            where, args = self._where(f)
            order, oargs = _order(tri, desc)
            rows = self._c.execute(
                f"SELECT {_COLS} FROM pattern p{where} ORDER BY {order} LIMIT ? OFFSET ?",
                [*args, *oargs, limit, offset]).fetchall()
            return self._build(rows)
        # Recherche générale avec résultats visuels : correspondances texte (tri demandé), PUIS résultats
        # visuels par similarité décroissante ; pagination sur l'ensemble.
        text_ids, vision_ids = self._split_ids(f, vis, tri, desc)
        page = (text_ids + vision_ids)[offset:offset + limit]
        if not page:
            return []
        got = {r["id"]: r for r in self._c.execute(
            f"SELECT {_COLS} FROM pattern p WHERE p.id IN (SELECT value FROM json_each(?))", (json.dumps(page),))}
        built = self._build([got[i] for i in page if i in got])
        texts = set(text_ids)
        return [dataclasses.replace(m, match_kind="vision", match_score=round(vis[m.id], 4))
                if m.id in vis and m.id not in texts else m for m in built]

    def count(self, filtres: Filtres | None = None) -> int:
        """Nombre d'unités : correspondances texte + résultats visuels (recherche générale)."""
        f = filtres or Filtres()
        where, args = self._where(f, vision=self._vision_units(f))
        return int(self._c.execute(f"SELECT count(*) FROM pattern p{where}", args).fetchone()[0])

    def unit_ids(self, filtres: Filtres | None = None) -> list[int]:
        """Ids des unités (représentantes) du filtre, dans l'ordre de la grille par titre ; les résultats
        visuels (recherche générale) viennent après, par similarité décroissante."""
        f = filtres or Filtres()
        text_ids, vision_ids = self._split_ids(f, self._vision_units(f))
        return text_ids + vision_ids

    def counts_by_type(self, filtres: Filtres | None = None) -> dict[str, int]:
        """Nombre d'unités (cartes ou familles) contenant chaque format, filtre « types » ignoré."""
        f = filtres or Filtres()
        where, args = self._where(f, ignore_types=True, vision=self._vision_units(f))
        present = "" if f.inclure_manquants else f"AND {_PRESENT} "
        rows = self._c.execute(
            "SELECT q.format AS f, count(DISTINCT q.unit_id) AS n FROM pattern q WHERE q.unit_id IN "
            f"(SELECT p.id FROM pattern p{where}) {present}GROUP BY q.format", args)
        return {r["f"]: r["n"] for r in rows}

    def tag_counts(self, filtres: Filtres | None = None, par_famille: bool = False) -> dict[int | None, int]:
        """Nombre d'unités portant chaque tag (ou au moins un tag de chaque famille) parmi celles du filtre,
        filtres de tag ignorés."""
        f = dataclasses.replace(filtres or Filtres(), tags_tous=(), tags_un=(), sans_tag=False, a_valider=False, importes=False)
        where, args = self._where(f, vision=self._vision_units(f))
        key, join = ("t.family_id", "JOIN tag t ON t.id=pt.tag_id ") if par_famille else ("pt.tag_id", "")
        rows = self._c.execute(
            f"SELECT {key} AS t, count(DISTINCT q.unit_id) AS n FROM pattern_tag pt {join}JOIN pattern q "
            f"ON q.id=pt.pattern_id WHERE pt.rejected=0 AND q.unit_id IN (SELECT p.id FROM pattern p{where}) "
            f"GROUP BY {key}", args)
        return {r["t"]: r["n"] for r in rows}

    def get(self, pattern_id: int) -> Motif | None:
        rows = self._c.execute(f"SELECT {_COLS} FROM pattern p WHERE p.id=?", (pattern_id,)).fetchall()
        built = self._build(rows)
        return built[0] if built else None

    def card_of(self, pattern_id: int) -> int:
        """Identifiant de la carte (chef) d'un motif."""
        r = self._c.execute("SELECT card_id FROM pattern WHERE id=?", (pattern_id,)).fetchone()
        return int(r["card_id"]) if r else pattern_id

    def ids_for_paths(self, paths: Iterable[str], by_hash: bool = True) -> list[int]:
        """Unités du catalogue (ids de sélection) correspondant à des fichiers locaux : par chemin absolu
        (dossier source + chemin relatif), sinon (si `by_hash`) par SHA-256 du contenu. Ordre conservé, sans doublon."""
        from core.hashing import sha256_file
        out: list[int] = []
        for p in paths:
            cands = {str(p), os.path.realpath(p)}
            row = None
            for cand in cands:
                row = self._c.execute(
                    "SELECT COALESCE(p.unit_id, p.id) AS u FROM pattern_file f JOIN source_folder s ON s.id=f.folder_id "
                    "JOIN pattern p ON p.id=f.pattern_id WHERE f.missing_since IS NULL AND "
                    "rtrim(s.path, '/') || '/' || f.rel_path = ?", (cand,)).fetchone()
                if row:
                    break
            if row is None and by_hash and os.path.isfile(p):
                try:
                    row = self._c.execute("SELECT COALESCE(unit_id, id) AS u FROM pattern WHERE sha256=?",
                                          (sha256_file(str(p)),)).fetchone()
                except OSError:
                    row = None
            if row and int(row["u"]) not in out:
                out.append(int(row["u"]))
        return out

    def unit_for_remote(self, sha256: str, name: str) -> int | None:
        """Unité du catalogue d'un fichier de la clé : par SHA-256, sinon par nom de fichier (sans casse)."""
        r = self._c.execute("SELECT COALESCE(unit_id, id) AS u FROM pattern WHERE sha256=?", (sha256,)).fetchone() \
            if sha256 else None
        if r is None:
            like = "%/" + name.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            r = self._c.execute(
                "SELECT COALESCE(p.unit_id, p.id) AS u FROM pattern_file f JOIN pattern p ON p.id=f.pattern_id "
                "WHERE f.missing_since IS NULL AND (lower(f.rel_path)=? OR lower(f.rel_path) LIKE ? ESCAPE '\\') "
                "LIMIT 1", (name.lower(), like)).fetchone()
        return int(r["u"]) if r else None

    def unit_of(self, pattern_id: int) -> int:
        """Unité de grille d'un motif : la représentante de sa famille de tailles, sinon sa carte."""
        r = self._c.execute("SELECT unit_id FROM pattern WHERE id=?", (pattern_id,)).fetchone()
        return int(r["unit_id"]) if r and r["unit_id"] is not None else pattern_id

    def variants(self, pattern_id: int) -> list[Motif]:
        """Toutes les variantes de la carte du motif, le chef d'abord, puis par format."""
        rows = self._c.execute(
            f"SELECT {_COLS} FROM pattern p WHERE p.card_id=(SELECT card_id FROM pattern WHERE id=?) "
            "AND (p.lead_id IS NULL OR EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=p.id "
            "AND pf.missing_since IS NULL)) ORDER BY p.lead_id IS NOT NULL, p.format, p.id",
            (pattern_id,)).fetchall()
        return self._build(rows)

    def _build(self, rows) -> list[Motif]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        marks = ",".join("?" * len(ids))
        paths: dict[int, list[CheminMotif]] = {}
        sizes: dict[int, int] = {}
        for r in self._c.execute(
                "SELECT pf.pattern_id AS pid, pf.folder_id AS fid, pf.rel_path AS rel, "
                "pf.missing_since AS miss, pf.size AS size, sf.path AS root FROM pattern_file pf "
                f"JOIN source_folder sf ON sf.id=pf.folder_id WHERE pf.pattern_id IN ({marks}) "
                "ORDER BY pf.missing_since IS NOT NULL, sf.path, pf.rel_path", ids):
            sizes.setdefault(r["pid"], r["size"])
            paths.setdefault(r["pid"], []).append(CheminMotif(
                r["fid"], r["rel"], os.path.join(r["root"], *r["rel"].split("/")), r["miss"] is not None))
        # Chef : formats et notes de sa carte ; favoris, étiquettes et formats d'unité de toute la famille
        # (la carte seule hors famille) ; variante : les siens.
        unit_of = {r["id"]: (r["family_id"] or r["id"]) for r in rows if r["lead_id"] is None}
        owner = {r["id"]: r["id"] for r in rows if r["lead_id"] is not None}
        formats: dict[int, set[str]] = {}        # carte (chef) -> formats de ses variantes présentes
        unit_fmts: dict[int, set[str]] = {}      # unité -> formats présents (toute la famille)
        favs: set[int] = set()                   # unités dont un fichier est favori
        notes: dict[int, list[str]] = {}
        units = sorted(set(unit_of.values()))
        for start in range(0, len(units), 900):
            part = units[start:start + 900]
            for r in self._c.execute(
                    "SELECT q.id, q.unit_id AS u, q.lead_id, q.card_id, q.format, q.favorite, q.notes, EXISTS "
                    "(SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL) "
                    f"AS present FROM pattern q WHERE q.unit_id IN ({','.join('?' * len(part))}) ORDER BY q.id", part):
                owner[r["id"]] = r["u"]
                if r["present"]:
                    unit_fmts.setdefault(r["u"], set()).add(r["format"])
                if r["favorite"]:
                    favs.add(r["u"])
                if r["lead_id"] is not None:
                    if r["present"]:
                        formats.setdefault(r["lead_id"], set()).add(r["format"])
                    if r["notes"]:
                        notes.setdefault(r["lead_id"], []).append(r["notes"])
        labels: dict[int, list[str]] = {}        # représentante -> tailles de la famille (aire croissante)
        reps = [r["id"] for r in rows if r["lead_id"] is None and r["family_id"] == r["id"]]
        for start in range(0, len(reps), 900):
            part = reps[start:start + 900]
            for r in self._c.execute(
                    "SELECT q.family_id AS f, q.size_label AS lab FROM pattern q WHERE q.lead_id IS NULL AND "
                    f"q.family_id IN ({','.join('?' * len(part))}) "
                    "ORDER BY q.size_area IS NULL, q.size_area, q.id", part):
                labels.setdefault(r["f"], []).append(r["lab"] or "?")
        all_ids = list(owner)
        tags: dict[int, dict[int, Tag]] = {}
        for start in range(0, len(all_ids), 900):
            chunk = all_ids[start:start + 900]
            for r in self._c.execute(
                    "SELECT pt.pattern_id AS pid, t.id, t.name, t.color, t.family_id, t.label_fr, t.label_en FROM pattern_tag pt JOIN tag t "
                    f"ON t.id=pt.tag_id WHERE pt.rejected=0 AND pt.pattern_id IN ({','.join('?' * len(chunk))})", chunk):
                tags.setdefault(owner[r["pid"]], {})[r["id"]] = Tag(r["id"], r["name"], r["color"], family_id=r["family_id"],
                                                              label_fr=r["label_fr"], label_en=r["label_en"])
        inf_repo = InfRepo(self._db)             # un appel par page (cartes) ; les variantes ont leur propre état
        inf_states = inf_repo.inf_status_by_card(r["card_id"] for r in rows if r["lead_id"] is None)
        var_ids = [r["id"] for r in rows if r["lead_id"] is not None]
        inf_own = inf_repo.inf_status_by_pattern(var_ids) if var_ids else {}
        unit_rows = [r["id"] for r in rows if r["lead_id"] is None and r["family_id"] in (None, r["id"])]
        unit_alerts = alerts_mod.alerts_for_units(self._db, unit_rows)     # une requête par page
        need = [u for u in unit_rows if "exp" not in unit_fmts.get(u, ())]      # unités sans EXP propre
        twins: dict[int, str] = {}               # unité -> premier .exp homonyme présent (même critère que SQL_NO_EXP)
        for start in range(0, len(need), 900):
            part = need[start:start + 900]
            for r in self._c.execute(
                    "SELECT q.unit_id AS u, tsf.path AS root, tf.rel_path AS rel FROM pattern q "
                    "JOIN pattern_file pf ON pf.pattern_id=q.id AND pf.missing_since IS NULL "
                    "JOIN source_folder sf ON sf.id=pf.folder_id AND sf.enabled=1 "
                    "JOIN pattern_file tf ON tf.stem_key=pf.stem_key AND tf.missing_since IS NULL "
                    "JOIN pattern tp ON tp.id=tf.pattern_id AND tp.format='exp' "
                    "JOIN source_folder tsf ON tsf.id=tf.folder_id AND tsf.enabled=1 "
                    f"WHERE q.unit_id IN ({','.join('?' * len(part))}) AND {alerts_mod.SQL_TWIN_OK} "
                    "ORDER BY q.id, tsf.path, tf.rel_path", part):
                twins.setdefault(r["u"], os.path.join(r["root"], *r["rel"].split("/")))
        turns = SpoolMapRepo(self._db).turns_for((r["id"], r["card_id"], r["family_id"]) for r in rows)
        out = []
        for r in rows:
            key = unit_of.get(r["id"], r["id"])
            ts = tuple(sorted(tags.get(key, {}).values(), key=lambda t: fold_text(t.name)))
            own = [n for n in (r["notes"], *notes.get(r["id"], ())) if n]
            out.append(Motif(
                id=r["id"], sha256=r["sha256"], title=r["title"], format=r["format"],
                favorite=bool(r["favorite"]) or key in favs, notes="\n".join(dict.fromkeys(own)),
                stitch_count=r["stitch_count"], jump_count=r["jump_count"],
                trim_count=r["trim_count"], color_changes=r["color_changes"],
                color_count=r["color_count"], width_mm=r["width_mm"], height_mm=r["height_mm"],
                weighted_stitches=r["weighted_stitches"],
                parse_error=r["parse_error"], parse_warning=r["parse_warning"],
                analyzed_version=r["analyzed_version"], created_at=r["created_at"],
                paths=tuple(paths.get(r["id"], ())), tags=ts, lead_id=r["lead_id"],
                preview_id=r["preview_id"], preview_image=None if not (r["img_root"] and r["preview_img_rel"])
                else os.path.join(r["img_root"], *r["preview_img_rel"].split("/")), file_size=sizes.get(r["id"]),
                formats=(r["format"], *sorted(formats.get(r["id"], set()) - {r["format"]})),
                family_id=r["family_id"], size_label=r["size_label"],
                size_labels=tuple(labels.get(r["id"], ())) if len(labels.get(r["id"], ())) > 1 else (),
                unit_formats=tuple(sorted(unit_fmts.get(r["id"], set()), key=lambda f: (f != "exp", f)))
                if r["family_id"] == r["id"] and r["lead_id"] is None else (),
                inf_status=inf_own.get(r["id"]) if r["lead_id"] is not None else inf_states.get(r["id"]),
                exp_twin_path=twins.get(r["id"]), alerts=unit_alerts.get(r["id"], ()),
                quarter_turns=turns.get(r["id"], 0)))
        return out

    def with_turns(self, motifs: list[Motif], only: set[int] | None = None) -> list[Motif]:
        """Copie de `motifs` avec l'orientation mémorisée relue (une requête) ; `only` : ids de motif ou de
        famille à relire (les autres restent tels quels). Les objets inchangés sont gardés tels quels."""
        if only is not None:                  # + familles de ces cartes : la représentante affichée est concernée aussi
            ids = sorted(only)
            for start in range(0, len(ids), 900):
                part = ids[start:start + 900]
                only = only | {r[0] for r in self._c.execute(
                    f"SELECT family_id FROM pattern WHERE family_id IS NOT NULL AND id IN ({','.join('?' * len(part))})",
                    part)}
        pick = [m for m in motifs if only is None or m.id in only or m.family_id in only or m.lead_id in only]
        turns = SpoolMapRepo(self._db).turns_for((m.id, m.lead_id or m.id, m.family_id) for m in pick)
        keep = {m.id for m in pick}
        return [dataclasses.replace(m, quarter_turns=turns.get(m.id, 0))
                if m.id in keep and turns.get(m.id, 0) != m.quarter_turns else m for m in motifs]

    # --- écriture ----------------------------------------------------------------------------
    def set_notes(self, pattern_id: int, notes: str) -> None:
        with immediate(self._c) as c:
            c.execute("UPDATE pattern SET notes=? WHERE id=?", ((notes or "").strip(), pattern_id))
            # notes des variantes déjà fusionnées dans le texte affiché (voir _build)
            c.execute("UPDATE pattern SET notes='' WHERE lead_id=? AND notes<>''", (pattern_id,))

    def set_favorite(self, pattern_ids: Iterable[int], value: bool) -> int:
        """Favori en groupe (atomique) ; retourne le nombre de motifs modifiés."""
        ids = sorted(set(pattern_ids))
        with immediate(self._c) as c:
            before = c.total_changes
            c.executemany("UPDATE pattern SET favorite=? WHERE id=? AND favorite<>?",
                          [(int(value), i, int(value)) for i in ids])
            if not value:                       # retiré de toute la carte
                c.executemany("UPDATE pattern SET favorite=0 WHERE lead_id=? AND favorite<>0",
                              [(i,) for i in ids])
            # famille de tailles : le favori est porté par toutes ses cartes (retrait : sur toutes, variantes comprises)
            fam = [r[0] for r in c.execute(
                f"SELECT DISTINCT family_id FROM pattern WHERE family_id IS NOT NULL AND id IN ({','.join('?' * len(ids))})",
                ids)] if ids else []
            if fam:
                where = "family_id=? AND lead_id IS NULL" if value else "family_id=?"
                c.executemany(f"UPDATE pattern SET favorite=? WHERE {where} AND favorite<>?",
                              [(int(value), f, int(value)) for f in fam])
            return c.total_changes - before

    # --- suppression -------------------------------------------------------------------------
    def unit_files(self, unit_ids: Iterable[int], present_only: bool = True) -> dict[int, list[str]]:
        """Chemins absolus des fichiers de chaque unité (toutes variantes et tailles) ; `present_only` : hors fichiers marqués absents."""
        out: dict[int, list[str]] = {}
        for u in sorted(set(unit_ids)):
            rows = self._c.execute(
                "SELECT sf.path, pf.rel_path FROM pattern p JOIN pattern_file pf ON pf.pattern_id=p.id "
                "JOIN source_folder sf ON sf.id=pf.folder_id WHERE p.unit_id=?"
                + (" AND pf.missing_since IS NULL" if present_only else ""), (u,)).fetchall()
            out[u] = [os.path.join(r["path"], *r["rel_path"].split("/")) for r in rows]
        return out

    def pattern_ids(self, unit_ids: Iterable[int]) -> list[int]:
        return [r[0] for u in set(unit_ids) for r in self._c.execute("SELECT id FROM pattern WHERE unit_id=?", (u,))]

    def remove_units(self, unit_ids: Iterable[int], exclude: bool = False) -> int:
        """Retire du catalogue les unités (tous leurs motifs ; les tables dépendantes suivent par FK, comme à la
        fusion). `exclude` : leurs fichiers sont ignorés par les indexations suivantes. Retourne le nombre de motifs."""
        ids = sorted(set(unit_ids))
        paths = self.unit_files(ids, present_only=False) if exclude else {}
        with immediate(self._c) as c:
            for u in ids:
                c.execute("DELETE FROM pattern_origin WHERE sha256 IN (SELECT sha256 FROM pattern WHERE unit_id=?)", (u,))
            c.executemany("INSERT OR IGNORE INTO excluded_path(path) VALUES(?)",
                          [(p,) for ps in paths.values() for p in ps])
            n = 0
            for u in ids:
                n += c.execute("DELETE FROM pattern WHERE unit_id=?", (u,)).rowcount
            return n

    def remove_units_undoable(self, unit_ids: Iterable[int], exclude: bool = False) -> undo_snapshot.Snapshot:
        """`remove_units`, précédé d'un instantané (une transaction) qui permet `restore_units`."""
        ids = sorted(set(unit_ids))
        with immediate(self._c) as c:
            snap = undo_snapshot.snapshot_units(c, ids, exclude)
            self.remove_units(ids, exclude)
        return snap

    def restore_units(self, snap: undo_snapshot.Snapshot) -> tuple[int, int]:
        """Annule un retrait : (motifs restaurés, motifs sautés)."""
        return undo_snapshot.restore(self._c, snap)

    def units_of_shas(self, shas: Iterable[str]) -> list[int]:
        """Unités actuelles des motifs de ces sha256 (les id peuvent avoir changé depuis)."""
        shas = list(shas)
        return sorted({r[0] for i in range(0, len(shas), 900) for r in self._c.execute(
            f"SELECT unit_id FROM pattern WHERE sha256 IN ({','.join('?' * len(shas[i:i + 900]))})", shas[i:i + 900])})

    def favorite_states(self, pattern_ids: Iterable[int]) -> dict[int, int]:
        """Favori exact de chaque ligne que `set_favorite` peut toucher (motifs, variantes, famille de tailles)."""
        ids = sorted(set(pattern_ids))
        out: dict[int, int] = {}
        for i in range(0, len(ids), 300):
            q = ",".join("?" * len(ids[i:i + 300]))
            part = ids[i:i + 300]
            out.update({r[0]: r[1] for r in self._c.execute(
                f"SELECT id, favorite FROM pattern WHERE id IN ({q}) OR lead_id IN ({q}) OR family_id IN "
                f"(SELECT family_id FROM pattern WHERE id IN ({q}) AND family_id IS NOT NULL)", part * 3)})
        return out

    def restore_favorites(self, states: dict[int, int]) -> None:
        with immediate(self._c) as c:
            c.executemany("UPDATE pattern SET favorite=? WHERE id=?", [(v, k) for k, v in states.items()])

    def excluded_paths(self) -> list[str]:
        """Fichiers retirés du catalogue (ignorés par l'indexation), triés."""
        return [r[0] for r in self._c.execute("SELECT path FROM excluded_path ORDER BY path")]

    def include_paths(self, paths: Iterable[str]) -> int:
        """Réintègre des fichiers retirés : la prochaine analyse les catalogue de nouveau (sans leurs anciennes
        données, effacées au retrait). Retourne le nombre de chemins sortis de la liste."""
        with immediate(self._c) as c:
            return c.executemany("DELETE FROM excluded_path WHERE path=?", [(p,) for p in paths]).rowcount

    # --- couleurs ----------------------------------------------------------------------------
    def colors(self, pattern_id: int) -> list[CouleurFil]:
        """Couleurs effectives, une par bloc : la source la plus prioritaire pour chaque index."""
        best: dict[int, tuple[int, sqlite3.Row]] = {}
        rows = self._c.execute(
            "SELECT idx, origin, rgb, name, thread_brand, thread_ref, stitch_count, layout_sig "
            "FROM color_block WHERE pattern_id=?", (pattern_id,)).fetchall()
        sigs = {r["layout_sig"] for r in rows if r["origin"] != "manual" and r["layout_sig"] is not None}
        n_blocks = max((int(x) for x in sigs if str(x).isdigit()), default=None)
        for r in rows:
            if r["origin"] == "manual":      # conservée en base, appliquée seulement si la disposition correspond
                if sigs and r["layout_sig"] not in sigs:
                    continue
                if n_blocks is not None and r["idx"] >= n_blocks:
                    continue
            rank = palettes.origin_rank(r["origin"])
            cur = best.get(r["idx"])
            if cur is None or rank < cur[0]:
                best[r["idx"]] = (rank, r)
        out = []
        for idx in sorted(best):
            r = best[idx][1]
            out.append(CouleurFil(idx, r["rgb"], r["name"] or palettes.name_for_rgb(r["rgb"]),
                                  r["thread_brand"], r["thread_ref"], r["origin"], r["stitch_count"]))
        return out

    def set_manual_color(self, pattern_id: int, idx: int, rgb: int, name: str | None = None,
                         brand: str | None = None, ref: str | None = None) -> None:
        if not 0 <= rgb <= 0xFFFFFF:
            raise RepoError(tr("Couleur invalide."))
        with immediate(self._c) as c:
            row = c.execute("SELECT stitch_count, layout_sig FROM color_block WHERE pattern_id=? "
                            "AND idx=? ORDER BY origin='default' DESC LIMIT 1",
                            (pattern_id, idx)).fetchone()
            if row is None:
                raise RepoError(tr("Ce bloc de couleur n'existe pas."))
            c.execute(
                "INSERT INTO color_block(pattern_id, idx, origin, rgb, thread_brand, thread_ref, "
                "layout_sig, stitch_count, name) VALUES(?,?,'manual',?,?,?,?,?,?) "
                "ON CONFLICT(pattern_id, idx, origin) DO UPDATE SET rgb=excluded.rgb, "
                "thread_brand=excluded.thread_brand, thread_ref=excluded.thread_ref, "
                "name=excluded.name",
                (pattern_id, idx, rgb, brand, ref, row["layout_sig"], row["stitch_count"],
                 name or palettes.name_for_rgb(rgb)))

    def clear_manual_colors(self, pattern_id: int, idx: int | None = None) -> None:
        with immediate(self._c) as c:
            if idx is None:
                c.execute("DELETE FROM color_block WHERE pattern_id=? AND origin='manual'", (pattern_id,))
            else:
                c.execute("DELETE FROM color_block WHERE pattern_id=? AND origin='manual' AND idx=?",
                          (pattern_id, idx))
