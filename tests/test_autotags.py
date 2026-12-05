"""Étiquettes automatiques tirées du nom de fichier (core/autotags.py), pur."""
import pytest

from core import autotags
from core.autotags import AutoTag, suggest, tokenize


def names(name, vision=None):
    return {t.name_fr for t in suggest(name, vision)}


@pytest.mark.parametrize("name, tokens", [
    ("1-ElfGirl-Legs-5X7-CIS", ["elf", "girl", "legs"]),
    ("Santa015x7", ["santa"]),
    ("DarinaSunflower", ["darina", "sunflower"]),
    ("Swirly_Butterflies_12", ["swirly", "butterflies"]),
    ("KimTree5x7", ["kim", "tree"]),
    ("A", []),
    ("lapin 126x90", ["lapin"]),
    ("oiseau stylise101x67", ["oiseau", "stylise"]),
    ("ZB01Backgroundlg", ["backgroundlg"]),
    ("12_Rose-rev2-ITH.EXP", ["rose"]),
])
def test_tokenize_real_names(name, tokens):
    assert tokenize(name) == tokens


@pytest.mark.parametrize("name, expected", [
    ("1-ElfGirl-Legs-5X7-CIS", {("Elfe", "Personnages"), ("Fille", "Personnages"), ("Jambes", "Pièces")}),
    ("Santa015x7", {("Père Noël", "Fêtes"), ("Noël", "Fêtes")}),    # thème dérivé
    ("DarinaSunflower", {("Tournesol", "Plantes et fleurs")}),
    ("Swirly_Butterflies_12", {("Papillon", "Animaux")}),
    ("KimTree5x7", {("Arbre", "Plantes et fleurs")}),
    ("lapin 126x90", {("Lapin", "Animaux")}),
    ("oiseau stylise101x67", {("Oiseau", "Animaux")}),
    ("ZB01Backgroundlg", set()),                      # jetons inconnus : aucune étiquette
    ("Xmas Bunny Sock", {("Noël", "Fêtes"), ("Lapin", "Animaux"), ("Chaussette", "Vêtements et accessoires")}),
    ("Easter-Egg", {("Œuf de Pâques", "Fêtes"), ("Pâques", "Fêtes")}),             # expression de deux mots
    ("Easter Bunny", {("Pâques", "Fêtes"), ("Lapin", "Animaux")}),
    ("Jolie robe 10cm", {("Robe", "Vêtements et accessoires")}),
])
def test_suggest_from_name(name, expected):
    got = suggest(name)
    assert {(t.name_fr, t.family) for t in got} == expected
    assert all(t.source == "auto_name" and 0.5 < t.confidence <= 1 for t in got)


@pytest.mark.parametrize("name, tag", [("A", "Lettre A"), ("A.exp", "Lettre A"), ("B alphabet aout", "Lettre B"),
                                       ("z.jef", "Lettre Z")])
def test_letter_rule(name, tag):
    got = [t for t in suggest(name) if t.name_fr.startswith("Lettre")]
    assert [(t.name_fr, t.family) for t in got] == [(tag, "Lettres et monogrammes")]


def test_letter_rule_does_not_fire_on_words_or_other_context():
    assert not any(t.name_fr.startswith("Lettre") for t in suggest("X-Mas tree"))
    assert not any(t.name_fr.startswith("Lettre") for t in suggest("ZB01Backgroundlg"))


def test_pieces_family():
    got = {t.name_fr: t.family for t in suggest("ElfGirl-Arms-Body-Head-Hat-Frill")}
    for fr in ("Bras", "Corps", "Tête", "Chapeau"):
        assert got[fr] == "Pièces"


def test_ambiguous_words_are_not_tagged():
    assert suggest("Cross stitch") == []


def test_vision_only_and_confidence_scale():
    got = suggest("ZB01Backgroundlg", [("rabbit", "Lapin", "Animaux", 0.12), ("sun", "Soleil", "Nature", 0.08)])
    assert [(t.name_fr, t.source) for t in got] == [("Lapin", "auto_vision"), ("Soleil", "auto_vision")]
    assert got[0].confidence == autotags.vision_confidence(0.12) == pytest.approx(0.6)
    assert 0.3 <= autotags.vision_confidence(0.0) and autotags.vision_confidence(9) == 0.85


def test_name_and_vision_agreement_raises_confidence():
    alone = suggest("lapin 126x90")[0].confidence
    both = suggest("lapin 126x90", [("rabbit", "Lapin", "Animaux", 0.1)])
    assert len(both) == 1 and both[0].source == "auto_name" and both[0].confidence > alone


def test_name_wins_over_a_conflicting_vision_label_of_the_same_family():
    got = suggest("DarinaSunflower", [("daisy", "Marguerite", "Plantes et fleurs", 0.104),
                                      ("sun", "Soleil", "Nature", 0.09)])
    assert {t.name_fr for t in got} == {"Tournesol", "Soleil"}


def test_girl_label_is_consistent_between_name_and_vision():
    got = suggest("Girl", [("girl", "Fillette", "Personnages", 0.1)])
    assert [(t.name_fr, t.source) for t in got] == [("Fille", "auto_name")]


def test_no_empty_or_duplicate_tags():
    got = suggest("Santa-SantaClause-Santa", [])
    assert [t.name_fr for t in got] == ["Noël", "Père Noël"]
    assert isinstance(got[0], AutoTag)


def test_tokenize_uses_core_sizes_and_keeps_camel_case():
    assert tokenize("LapinMignon 10x10cm") == ["lapin", "mignon"]
    assert tokenize("Chat_Rose 100x100mm") == ["chat", "rose"]


def test_tokenize_keeps_accented_capitals():
    from core import autotags
    assert autotags.tokenize("FéeClochette-5X7") == ["fee", "clochette"]
    assert autotags.tokenize("ÉtoileNoël") == ["etoile", "noel"]


def test_multi_element_name_and_themes():
    got = {(t.name_fr, t.family) for t in suggest("Lutin_jambes_chaussettes_noel")}
    assert got == {("Elfe", "Personnages"), ("Jambes", "Pièces"), ("Chaussette", "Vêtements et accessoires"),
                   ("Noël", "Fêtes")}
    # un thème du nom ne bloque pas l'étiquette visuelle de la même famille ; le thème garde la meilleure confiance
    got = {t.name_fr: t for t in suggest("noel", [("reindeer", "Renne", "Fêtes", 0.12)])}
    assert set(got) == {"Noël", "Renne"} and got["Noël"].source == "auto_name"
    got = {t.name_fr: t for t in suggest("motif", [("pumpkin", "Citrouille", "Fêtes", 0.12)])}
    assert set(got) == {"Citrouille", "Halloween"} and got["Halloween"].source == "auto_vision"


def test_dictionary_covers_requested_concepts():
    from core.autotags import dictionary
    names = {fr for fr, _ in dictionary()}
    for fr in ("Bonnet", "Pull", "Couronne royale", "Ruban", "Gui", "Boule de Noël", "Poussin", "Cupidon",
               "Écusson", "Note de musique", "Jouet", "Outil", "Halloween", "Anniversaire", "Main", "Visage"):
        assert fr in names
