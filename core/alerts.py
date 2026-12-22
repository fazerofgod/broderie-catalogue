"""Alertes de compatibilité d'une unité de grille (sans Qt) : rien n'est stocké, tout est recalculé.

Une UNITÉ est une carte hors famille, ou la famille de tailles (colonne `unit_id`, représentante `p`). Règles :

- `no_exp`      : ce n'est PAS une alerte (absente de `sql_any` et de `alerts_for_units`, donc du compteur « Alertes ») ;
                  c'est un simple état « à convertir » : AUCUNE variante présente de l'unité (n'importe quelle taille,
                  n'importe quelle carte de la famille) n'est un EXP, et aucun fichier présent de l'unité n'a de jumeau
                  .exp (même nom de base, insensible à la casse, n'importe quel dossier source activé :
                  `pattern_file.stem_key`). Une famille dont une seule taille a un EXP n'est pas concernée, car elle reste
                  envoyable. La vue « À convertir » (`SQL_NO_EXP`) et la bulle « Convertir » (`_no_exp`) s'en servent ;
- `inf_partial` / `inf_invalid` : pire état .INF de la carte affichée (la représentante), comme le badge « INF » ;
- `no_hoop`     : la représentante ne tient dans aucun cerceau du profil (`machine.check_dims`) ;
- `parse_warning` : lecture partielle de la représentante (`pattern.parse_warning`) ;
- `missing`     : un fichier de la carte affichée n'a plus aucun emplacement présent sur le disque (constaté au
                  dernier scan, sans accès disque).

Le même critère existe en SQL (`SQL_*`, alias `p` = représentante) pour les filtres, et en Python pour le détail :
`alerts_for_units` fait UNE requête par lot (900 unités), jamais une par carte."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from core import machine
from core.i18n import tr
from core.db import Database

NO_EXP, INF_PARTIAL, INF_INVALID = "no_exp", "inf_partial", "inf_invalid"
NO_HOOP, PARSE_WARNING, MISSING = "no_hoop", "parse_warning", "missing"
KINDS = (NO_HOOP, INF_INVALID, INF_PARTIAL, PARSE_WARNING, MISSING)       # ordre d'affichage
ACTION_CONVERT = "convert"
ACTION_FIX = "fix"                  # « Corriger… » : ouvre le dialogue de correction (hors cadre)
def solution_convert() -> str:
    return tr("Convertir au format de la machine")


_CHUNK = 900


@dataclass(frozen=True)
class Alert:
    kind: str
    title: str
    description: str
    solution: str
    action: str | None = None          # « convert » : la solution est actionnable (lien dans la bulle)


# --- critères SQL (alias p = représentante de l'unité) ------------------------------------------------------------
_PRESENT_Q = ("EXISTS (SELECT 1 FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id "
              "WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL AND sf.enabled=1)")
# Jumeau .exp `tf`/`tp` d'un fichier `pf` du motif `q` : même dossier, le nom suffit ; ailleurs, dimensions
# compatibles aussi (rotation de 90° tolérée, ±5 % + 2 mm) — sinon les noms courts (« J », « 8X10 ») d'autres
# collections rapprocheraient des motifs différents.
_DIR = "rtrim({0}.rel_path, replace({0}.rel_path, '/', ''))"
_NEAR = "abs({0}-{1})<=2+0.05*max({0},{1})"
SQL_TWIN_OK = (f"((tf.folder_id=pf.folder_id AND {_DIR.format('tf')}={_DIR.format('pf')}) OR "
               "(q.width_mm IS NOT NULL AND q.height_mm IS NOT NULL AND tp.width_mm IS NOT NULL AND tp.height_mm IS NOT NULL "
               f"AND {_NEAR.format('min(q.width_mm,q.height_mm)', 'min(tp.width_mm,tp.height_mm)')} "
               f"AND {_NEAR.format('max(q.width_mm,q.height_mm)', 'max(tp.width_mm,tp.height_mm)')}))")
# Jumeau .exp d'un fichier `pf` : fichier présent, dossier activé, même nom de base, rattaché à un pattern EXP.
_TWIN = ("SELECT 1 FROM pattern_file tf JOIN source_folder tsf ON tsf.id=tf.folder_id JOIN pattern tp ON tp.id=tf.pattern_id "
         f"WHERE tf.stem_key=pf.stem_key AND tp.format='exp' AND tf.missing_since IS NULL AND tsf.enabled=1 AND {SQL_TWIN_OK}")
SQL_NO_EXP = (f"NOT EXISTS (SELECT 1 FROM pattern q WHERE q.unit_id=p.id AND ((q.format='exp' AND {_PRESENT_Q}) OR EXISTS "
              f"(SELECT 1 FROM pattern_file pf JOIN source_folder sf ON sf.id=pf.folder_id WHERE pf.pattern_id=q.id "
              f"AND pf.missing_since IS NULL AND sf.enabled=1 AND EXISTS ({_TWIN}))))")
SQL_INF_LEVEL = ("COALESCE((SELECT MAX(CASE cf.inf_status WHEN 'invalid' THEN 2 WHEN 'partial' THEN 1 ELSE 0 END) "
                 "FROM pattern q JOIN companion_file cf ON cf.pattern_id=q.id "
                 "WHERE q.card_id=p.card_id AND cf.inf_status IS NOT NULL), 0)")
SQL_INF = f"{SQL_INF_LEVEL}>0"
SQL_WARNING = "(p.parse_warning IS NOT NULL AND p.parse_warning<>'')"
SQL_MISSING = ("EXISTS (SELECT 1 FROM pattern q WHERE q.card_id=p.card_id "
               "AND EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=q.id AND pf.missing_since IS NOT NULL) "
               "AND NOT EXISTS (SELECT 1 FROM pattern_file pf WHERE pf.pattern_id=q.id AND pf.missing_since IS NULL))")
_EPS = 1e-9


def sql_fixable(profile: machine.MachineProfile | None = None) -> str:
    """Dimensions connues et hors de tous les cerceaux (même règle que `machine._fit`, rotation comprise),
    corrigé ou non : liste de la section « Corrections »."""
    profile = profile or machine.active()
    fits = " OR ".join(
        f"(p.width_mm<={h.width_mm + _EPS!r} AND p.height_mm<={h.height_mm + _EPS!r}) "
        f"OR (p.width_mm<={h.height_mm + _EPS!r} AND p.height_mm<={h.width_mm + _EPS!r})" for h in profile.hoops)
    return f"(p.width_mm IS NOT NULL AND p.height_mm IS NOT NULL AND NOT ({fits}))"


def sql_no_hoop(profile: machine.MachineProfile | None = None) -> str:
    """Hors cadre et non corrigé (aucune ligne `pattern_fix`)."""
    return f"({sql_fixable(profile)} AND NOT EXISTS (SELECT 1 FROM pattern_fix pfx WHERE pfx.pattern_id=p.id))"


def sql_any(profile: machine.MachineProfile | None = None) -> str:
    return "(" + " OR ".join((SQL_INF, sql_no_hoop(profile), SQL_WARNING, SQL_MISSING)) + ")"


# --- détail Python ---------------------------------------------------------------------------------------------------
def _no_exp(family: bool) -> Alert:
    desc = (tr("La {name} ne lit que l'EXP. Aucune taille de la famille n'en a.", name=machine.PROFILE.name) if family
            else tr("La {name} ne lit que l'EXP.", name=machine.PROFILE.name))
    return Alert(NO_EXP, tr("Aucun fichier EXP"), desc, solution_convert(), ACTION_CONVERT)


def _inf(level: int) -> Alert:
    fix = (tr("Les couleurs affichées par la machine peuvent être fausses : "
              "vérifiez ou remplacez le .INF"))
    if level >= 2:
        return Alert(INF_INVALID, tr("Palette .INF illisible"), tr("Le fichier .INF compagnon n'a pas pu être lu."), fix)
    return Alert(INF_PARTIAL, tr("Palette .INF incomplète"),
                 tr("Le fichier .INF ne décrit pas toutes les couleurs du motif."), fix)


def _no_hoop(w: float, h: float, has_smaller: bool, profile: machine.MachineProfile) -> Alert:
    rep = machine.check_dims(w, h, profile)
    desc = rep.issues[0] if rep.issues else tr("{w:.0f} × {h:.0f} mm : ne tient dans aucun cerceau.", w=w, h=h)
    return Alert(NO_HOOP, tr("Ne tient dans aucun cerceau"), desc,
                 tr("Choisissez une taille plus petite") if has_smaller
                 else tr("Corrigez-le dans Bibliothèque › Corrections (réduction, cadre à ajouter)"),
                 None if has_smaller else ACTION_FIX)


def alerts_for_units(db: Database, unit_ids: Iterable[int],
                     profile: machine.MachineProfile | None = None) -> dict[int, tuple[Alert, ...]]:
    """{unité: alertes} ; les unités sans alerte sont absentes. Une requête par lot (+ une pour les tailles)."""
    profile = profile or machine.active()
    ids = list(dict.fromkeys(unit_ids))
    out: dict[int, tuple[Alert, ...]] = {}
    c = db.connection()
    for start in range(0, len(ids), _CHUNK):
        part = ids[start:start + _CHUNK]
        marks = ",".join("?" * len(part))
        rows = c.execute(
            f"SELECT p.id, p.width_mm AS w, p.height_mm AS h, p.parse_warning AS warn, p.family_id AS fam, "
            f"{SQL_INF_LEVEL} AS inf, {SQL_MISSING} AS missing, "
            f"EXISTS (SELECT 1 FROM pattern_fix x WHERE x.pattern_id=p.id) AS fixed "
            f"FROM pattern p WHERE p.id IN ({marks})", part).fetchall()
        big = [r for r in rows if not r["fixed"] and r["w"] is not None and r["h"] is not None
               and machine.check_dims(r["w"], r["h"], profile).level == "error"]
        fam = [r["fam"] for r in big if r["fam"] is not None]
        smaller: set[int] = set()                    # familles ayant au moins une taille qui tient
        if fam:
            for q in c.execute("SELECT family_id AS f, width_mm AS w, height_mm AS h FROM pattern WHERE "
                               f"lead_id IS NULL AND family_id IN ({','.join('?' * len(fam))})", fam):
                if q["w"] is not None and q["h"] is not None \
                        and machine.check_dims(q["w"], q["h"], profile).level != "error":
                    smaller.add(q["f"])
        too_big = {r["id"] for r in big}
        for r in rows:
            found: dict[str, Alert] = {}
            if r["id"] in too_big:
                found[NO_HOOP] = _no_hoop(r["w"], r["h"], r["fam"] in smaller, profile)
            if r["inf"]:
                a = _inf(r["inf"])
                found[a.kind] = a
            if r["warn"]:
                found[PARSE_WARNING] = Alert(
                    PARSE_WARNING, tr("Lecture partielle"), r["warn"].splitlines()[0],
                    tr("Vérifiez l'aperçu et le nombre de points avant de broder, ou réexportez le fichier."))
            if r["missing"]:
                found[MISSING] = Alert(MISSING, tr("Fichier introuvable"),
                                       tr("Un fichier de ce motif n'existe plus sur le disque."),
                                       tr("Restaurez le fichier, ou relancez un scan pour le retirer du catalogue."))
            if found:
                out[r["id"]] = tuple(found[k] for k in KINDS if k in found)
    return out


def alerts_for(db: Database, unit_id: int, profile: machine.MachineProfile | None = None) -> tuple[Alert, ...]:
    """Alertes d'une unité (tuple vide : aucune)."""
    return alerts_for_units(db, [unit_id], profile).get(unit_id, ())
