"""Motifs : requêtes filtrées/triées, notes, favoris, couleurs effectives et manuelles."""
from __future__ import annotations

import os
import sqlite3
from typing import Iterable

from core import alerts as alerts_mod, palettes
from core.db import Database, immediate
from core.models import CheminMotif, CouleurFil, Filtres, Motif, Tag
from core.repos.inf import InfRepo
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
}
_COLS = ("p.id, p.sha256, p.title, p.format, p.favorite, p.notes, p.stitch_count, p.jump_count, "
         "p.trim_count, p.color_changes, p.color_count, p.width_mm, p.height_mm, p.parse_error, "
         "p.parse_warning, p.analyzed_version, p.created_at, p.lead_id, p.preview_id, p.card_id, "
         "p.family_id, p.size_label, "
         "p.preview_img_rel, (SELECT sf.path FROM source_folder sf WHERE sf.id=p.preview_img_folder) AS img_root")


# Unité de grille : une carte hors famille, ou la représentante d'une famille de tailles.
_UNIT = "p.lead_id IS NULL AND (p.family_id IS NULL OR p.family_id=p.id)"
_PRESENT = ("EXISTS (SELECT 1 FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
            "WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL AND sf.enabled=1)")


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
    def _where(f: Filtres, ignore_types: bool = False) -> tuple[str, list]:
        cond: list[str] = [_UNIT]
        args: list = []

        def any_variant(sql: str, *values) -> None:
            cond.append(f"p.id IN (SELECT q.unit_id FROM pattern q WHERE {sql})")
            args.extend(values)

        if not f.inclure_manquants:
            any_variant(_PRESENT)
        if not f.inclure_illisibles:
            any_variant("q.parse_error IS NULL AND q.format<>'vip'")
        if f.titre.strip():
            any_variant(f"fold(q.title) LIKE ? ESCAPE '{_ESC}'", _like(fold_text(f.titre.strip())))
        if f.types and not ignore_types:
            any_variant("q.format IN (%s)" % ",".join("?" * len(f.types)),
                        *[t.lower().lstrip(".") for t in f.types])
        for word in fold_text(f.texte).split():
            like = _like(word)
            any_variant(
                f"fold(q.notes) LIKE ? ESCAPE '{_ESC}' OR fold(q.title) LIKE ? ESCAPE '{_ESC}' "
                f"OR EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=q.id "
                f"AND fold_name(pf.rel_path) LIKE ? ESCAPE '{_ESC}') "
                f"OR EXISTS (SELECT 1 FROM pattern_tag pt JOIN tag t ON t.id=pt.tag_id "
                f"WHERE pt.pattern_id=q.id AND pt.rejected=0 AND t.name_key LIKE ? ESCAPE '{_ESC}')", like, like, like, like)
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
        if f.favoris:
            any_variant("q.favorite=1")
        if f.alerts_only:
            cond.append(alerts_mod.sql_any())
        if f.to_convert:
            cond.append(alerts_mod.SQL_NO_EXP)
        return " WHERE " + " AND ".join(cond), args

    # --- lecture -----------------------------------------------------------------------------
    def query(self, filtres: Filtres | None = None, tri: str = "titre", offset: int = 0,
              limit: int = 100, desc: bool = False) -> list[Motif]:
        f = filtres or Filtres()
        if tri not in TRIS:
            raise RepoError(f"Tri inconnu : {tri}")
        where, args = self._where(f)
        order = TRIS[tri].format(d="DESC" if desc else "ASC")
        rows = self._c.execute(
            f"SELECT {_COLS} FROM pattern p{where} ORDER BY {order} LIMIT ? OFFSET ?",
            [*args, max(0, int(limit)), max(0, int(offset))]).fetchall()
        return self._build(rows)

    def count(self, filtres: Filtres | None = None) -> int:
        where, args = self._where(filtres or Filtres())
        return int(self._c.execute(f"SELECT count(*) FROM pattern p{where}", args).fetchone()[0])

    def unit_ids(self, filtres: Filtres | None = None) -> list[int]:
        """Ids des unités (représentantes) du filtre, dans l'ordre alphabétique de la grille."""
        where, args = self._where(filtres or Filtres())
        return [r[0] for r in self._c.execute(
            f"SELECT p.id FROM pattern p{where} ORDER BY {TRIS['titre'].format(d='ASC')}", args)]

    def counts_by_type(self, filtres: Filtres | None = None) -> dict[str, int]:
        """Nombre d'unités (cartes ou familles) contenant chaque format, filtre « types » ignoré."""
        f = filtres or Filtres()
        where, args = self._where(f, ignore_types=True)
        present = "" if f.inclure_manquants else f"AND {_PRESENT} "
        rows = self._c.execute(
            "SELECT q.format AS f, count(DISTINCT q.unit_id) AS n FROM pattern q WHERE q.unit_id IN "
            f"(SELECT p.id FROM pattern p{where}) {present}GROUP BY q.format", args)
        return {r["f"]: r["n"] for r in rows}

    def get(self, pattern_id: int) -> Motif | None:
        rows = self._c.execute(f"SELECT {_COLS} FROM pattern p WHERE p.id=?", (pattern_id,)).fetchall()
        built = self._build(rows)
        return built[0] if built else None

    def card_of(self, pattern_id: int) -> int:
        """Identifiant de la carte (chef) d'un motif."""
        r = self._c.execute("SELECT card_id FROM pattern WHERE id=?", (pattern_id,)).fetchone()
        return int(r["card_id"]) if r else pattern_id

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
                    "SELECT pt.pattern_id AS pid, t.id, t.name, t.color, t.family_id FROM pattern_tag pt JOIN tag t "
                    f"ON t.id=pt.tag_id WHERE pt.rejected=0 AND pt.pattern_id IN ({','.join('?' * len(chunk))})", chunk):
                tags.setdefault(owner[r["pid"]], {})[r["id"]] = Tag(r["id"], r["name"], r["color"], family_id=r["family_id"])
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
                exp_twin_path=twins.get(r["id"]), alerts=unit_alerts.get(r["id"], ())))
        return out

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
            raise RepoError("Couleur invalide.")
        with immediate(self._c) as c:
            row = c.execute("SELECT stitch_count, layout_sig FROM color_block WHERE pattern_id=? "
                            "AND idx=? ORDER BY origin='default' DESC LIMIT 1",
                            (pattern_id, idx)).fetchone()
            if row is None:
                raise RepoError("Ce bloc de couleur n'existe pas.")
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
