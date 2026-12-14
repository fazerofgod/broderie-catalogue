"""Noms de tags et de familles affichés dans la langue de l'interface.

La base garde le français (noms auto-générés, familles intégrées) ; seul l'affichage traduit. Un nom est
traduisible ssi sa forme repliée est une clé de la table FR -> EN : un tag renommé par l'utilisateur
garde donc son nom. `canonical_name` fait le chemin inverse (saisie EN -> nom FR stocké)."""
from __future__ import annotations

import functools
import json
import sqlite3

from core import autotags, i18n
from core.logging_setup import get_logger
from core.textutil import fold_text, normalize_spaces

#: Familles intégrées (008.sql), « Style », « Personnalisés » et tags de haut niveau du classement.
_FIXED_EN = {
    "Animaux": "Animals", "Plantes et fleurs": "Plants and flowers", "Personnages": "Characters",
    "Pièces": "Parts", "Bâtiments": "Buildings", "Vêtements et accessoires": "Clothing and accessories",
    "Lettres et monogrammes": "Letters and monograms", "Fêtes": "Holidays", "Nourriture": "Food",
    "Véhicules": "Vehicles", "Nature": "Nature", "Géométrie et quilt": "Geometry and quilt", "Maison": "Home",
    "Style": "Style", "Personnalisés": "Custom",
    "Typographie": "Typography", "Forme géométrique": "Geometric shape", "Motif décoratif": "Decorative motif",
    "Ornements": "Ornaments",
}
#: Libellés du dictionnaire maison (`autotags._h`) absents de labels.json ou à traduire autrement.
_HOUSE_EN = {
    "Elfe": "Elf", "Fille": "Girl", "Garçon": "Boy", "Père Noël": "Santa Claus", "Noël": "Christmas",
    "Pâques": "Easter", "Halloween": "Halloween", "Saint-Valentin": "Valentine's Day",
    "Anniversaire": "Birthday", "Texte": "Text", "Lapin": "Rabbit", "Chaussette": "Sock",
    "Dinosaure": "Dinosaur", "Papillon": "Butterfly", "Oiseau": "Bird", "Sapin de Noël": "Christmas tree",
    "Jambes": "Legs", "Bras": "Arms", "Corps": "Body", "Tête": "Head", "Visage": "Face", "Main": "Hand",
    "Chapeau": "Hat", "Collerette": "Frill",
}


def _tables() -> tuple[dict[str, str], dict[str, str]]:
    """(FR replié -> EN, EN replié -> FR). En cas de collision EN, le premier libellé FR l'emporte."""
    return _build()[:2]


def _spellings() -> tuple[dict[str, str], dict[str, str]]:
    """(FR replié -> FR orthographié, EN replié -> EN orthographié) : les graphies du vocabulaire."""
    return _build()[2:]


@functools.lru_cache(maxsize=1)
def _build() -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    fr_en: dict[str, str] = {}
    fr_name: dict[str, str] = {}
    en_name: dict[str, str] = {}
    pairs = list(_FIXED_EN.items()) + list(_HOUSE_EN.items())
    try:
        labels = json.loads(autotags.labels_path().read_text(encoding="utf-8"))["labels"]
    except (OSError, ValueError, KeyError):
        labels = []
    for lab in labels:
        if lab.get("en"):
            pairs.append((autotags._FR_OVERRIDE.get(lab["key"], lab["fr"]), lab["en"]))
            pairs.append((lab["fr"], lab["en"]))
    en_fr: dict[str, str] = {}
    for fr, en in pairs:
        fr_en.setdefault(fold_text(fr), en)
        en_fr.setdefault(fold_text(en), fr)
        fr_name.setdefault(fold_text(fr), fr)
        en_name.setdefault(fold_text(en), en)
    return fr_en, en_fr, fr_name, en_name


def display_name(name: str) -> str:
    """Nom à afficher : traduit en anglais si l'interface est en anglais et que le nom est du vocabulaire."""
    if i18n.language() != "en":
        return name
    return _tables()[0].get(fold_text(name), name)


log = get_logger("tag_names")


def label(obj) -> str:
    """Libellé d'un tag ou d'une famille : langue active, sinon l'autre langue, sinon le nom brut."""
    fr, en = getattr(obj, "label_fr", None), getattr(obj, "label_en", None)
    return ((en or fr) if i18n.language() == "en" else (fr or en)) or obj.name


def vocab(text: str) -> tuple[str, str | None] | None:
    """(FR, EN) du vocabulaire pour un texte : clé FR d'abord, puis EN, puis synonyme (« bunny » -> Lapin)."""
    f = fold_text(normalize_spaces(text))
    fr_en, en_fr = _tables()
    fr_name, en_name = _spellings()
    if f in fr_en:
        return fr_name[f], fr_en[f]
    if f in en_fr:
        return en_fr[f], en_name[f]
    hit = autotags._vocab()[0].get(f)
    if hit is None:
        return None
    return hit[1], fr_en.get(fold_text(hit[1]))


def vocab_forms(text: str) -> tuple[str, ...]:
    """Formes du vocabulaire à chercher parmi les termes existants pour un texte : (FR, EN), mais seulement le FR
    si le texte est déjà un mot FR du vocabulaire (« Fillette » ne doit pas devenir « Fille » via leur EN « Girl »)."""
    v = vocab(text)
    if v is None:
        return ()
    return (v[0],) if fold_text(normalize_spaces(text)) == fold_text(v[0]) else tuple(x for x in v if x)


def migrate_terms(conn: sqlite3.Connection) -> None:
    """Migration 014 : libellés FR/EN, index des termes, fusion automatique des doublons du vocabulaire.

    Familles d'abord (leurs tags sont rattachés à la famille conservée), puis tags."""
    from core.repos import tag_families as tf
    from core.repos.terms import FAMILY_TERMS, TAG_TERMS
    for terms, merge in ((FAMILY_TERMS, tf._merge_family_rows), (TAG_TERMS, tf._merge_tag_rows)):
        groups: dict[object, list] = {}
        for r in conn.execute(f"SELECT id, name FROM {terms.owner} ORDER BY id").fetchall():
            v = vocab(r["name"])
            groups.setdefault(fold_text(v[0]) if v else ("id", r["id"]), []).append((r, v))
        for rows in groups.values():
            v = rows[0][1]
            fr = v[0] if v else None
            keep = next((r for r, _ in rows if fr and fold_text(r["name"]) == fold_text(fr)), rows[0][0])
            for r, _ in rows:
                if r["id"] == keep["id"]:
                    continue
                conn.execute(f"INSERT OR IGNORE INTO {terms.table}(term_key, {terms.col}, term) VALUES(?,?,?)",
                             (fold_text(r["name"]), keep["id"], r["name"]))
                merge(conn, r["id"], keep["id"])
                log.info("Fusion automatique (%s) : « %s » dans « %s »", terms.owner, r["name"], keep["name"])
            lab_fr, lab_en = (v[0], v[1]) if v else (keep["name"], None)
            conn.execute(f"UPDATE {terms.owner} SET label_fr=?, label_en=? WHERE id=?", (lab_fr, lab_en, keep["id"]))
            for text in (keep["name"], lab_fr, lab_en):
                if text:
                    conn.execute(f"INSERT OR IGNORE INTO {terms.table}(term_key, {terms.col}, term) VALUES(?,?,?)",
                                 (fold_text(normalize_spaces(text)), keep["id"], text))
