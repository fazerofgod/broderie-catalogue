"""Noms de tags et de familles affichés dans la langue de l'interface.

La base garde le français (noms auto-générés, familles intégrées) ; seul l'affichage traduit. Un nom est
traduisible ssi sa forme repliée est une clé de la table FR -> EN : un tag renommé par l'utilisateur
garde donc son nom. `canonical_name` fait le chemin inverse (saisie EN -> nom FR stocké)."""
from __future__ import annotations

import functools
import json

from core import autotags, i18n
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


@functools.lru_cache(maxsize=1)
def _tables() -> tuple[dict[str, str], dict[str, str]]:
    """(FR replié -> EN, EN replié -> FR). En cas de collision EN, le premier libellé FR l'emporte."""
    fr_en: dict[str, str] = {}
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
    return fr_en, en_fr


def display_name(name: str) -> str:
    """Nom à afficher : traduit en anglais si l'interface est en anglais et que le nom est du vocabulaire."""
    if i18n.language() != "en":
        return name
    return _tables()[0].get(fold_text(name), name)


def canonical_name(text: str) -> str:
    """Nom stocké (FR) d'une saisie en interface anglaise : un libellé anglais du vocabulaire devient son libellé
    français. En français, la saisie est gardée telle quelle (« Face », « Main » sont aussi des mots français)."""
    text = normalize_spaces(text)
    if i18n.language() != "en":
        return text
    return _tables()[1].get(fold_text(text), text)


def same_as_shown(text: str, stored: str) -> bool:
    """Saisie identique au nom affiché (renommage inchangé) : rien à écrire, le nom stocké reste en français."""
    return normalize_spaces(text) == display_name(stored)       # casse comprise : « mon tag » → « Mon tag » est un vrai renommage
