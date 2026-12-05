"""Tailles d'un même dessin : jetons (core/sizes.py), familles (grouping), migration 007, FamilyRepo."""
import itertools

import pyembroidery
import pytest

from core import grouping
from core.analyzer import Analyzer
from core.grouping import Assignment, PatternIn, plan
from core.indexer import Indexer
from core.repos.families import FamilyRepo
from core.repositories import SourceFolderRepo
from core.sizes import family_key, parse_size


def L(stem, words=True):
    i = parse_size(stem, words)
    return i.label, i.stem_clean, i.kind


# --- jetons -------------------------------------------------------------------------------------
@pytest.mark.parametrize("stem,label,radical,kind", [
    ("1-ElfGirl-Legs-5X7-CIS", "5X7", "1-elfgirl-legs cis", "hoop_in"),
    ("1-ElfGirl-Legs-10X16-CIS", "10X16", "1-elfgirl-legs cis", "hoop_in"),
    ("1-ElfGirl-Legs-6x10-CIS", "6X10", "1-elfgirl-legs cis", "hoop_in"),
    ("WREATH-5X7-01", "5X7", "wreath 01", "hoop_in"),
    ("4X4-BELL-A", "4X4", "bell-a", "hoop_in"),
    ("10X16-SR-A", "10X16", "sr-a", "hoop_in"),
    ("BAGBASEITH-6X10", "6X10", "bagbaseith", "hoop_in"),
    ("DAISY 4X4", "4X4", "daisy", "hoop_in"),
    ("CURL-01-4X4-SINGLE", "4X4", "curl-01 single", "hoop_in"),
    ("BB026X10", "6X10", "bb02", "hoop_in"),
    ("BB028X8", "8X8", "bb02", "hoop_in"),
    ("Santa015x7", "5X7", "santa01", "hoop_in"),
    ("Santa01-8x8", "8X8", "santa01", "hoop_in"),
    ("4X4FLOWER", "4X4", "flower", "hoop_in"),
    ("Birthday1_Bow_h93mm", "h93mm", "birthday1 bow", "h_mm"),
    ("Birthday1_Bow_h114mm", "h114mm", "birthday1 bow", "h_mm"),
    ("dino 52x83", "52x83", "dino", "mm"),
    ("lapin 126x90", "126x90", "lapin", "mm"),
    ("oiseau stylise101x67", "101x67", "oiseau stylise", "mm"),
    ("Accroche poussin 10 x 10", "10x10", "accroche poussin", "mm"),
    ("Accroche poussin 13 x 18", "13x18", "accroche poussin", "mm"),
    ("ZB01Backgroundlg", "large", "zb01background", "word"),
    ("ZB01Backgroundsml", "small", "zb01background", "word"),
    ("fleur_medium", "medium", "fleur", "word"),
    ("fleur mini", "mini", "fleur", "word"),
])
def test_parse_size(stem, label, radical, kind):
    i = parse_size(stem)
    assert (i.label, i.stem_clean, i.kind) == (label, radical, kind)


def test_parse_size_values_and_no_false_positive():
    assert parse_size("x-5X7").w_mm == pytest.approx(127.0) and parse_size("x-5X7").h_mm == pytest.approx(177.8)
    assert (parse_size("dino 52x83").w_mm, parse_size("dino 52x83").h_mm) == (52.0, 83.0)
    assert parse_size("p 10 x 10").w_mm == 100.0                      # cm
    assert parse_size("p_h93mm").h_mm == 93.0
    for stem in ("KK-LARGESANTA-EXP", "1THREAD", "rose-A", "rose-02", "rose-SINGLE", "rose-TRIPLE",
                 "rose-CIS", "rose-ITH", "rose-EXP", "Largesanta"):
        assert parse_size(stem).label is None, stem
    assert parse_size("x lg", words=False).label is None             # mots : spéculatif, optionnel


def test_family_key_and_generic_radical():
    k = family_key("a/1-ElfGirl-Legs-5X7-CIS.exp")
    assert k == family_key("a/1-ElfGirl-Legs-10X16-CIS.EXP") != family_key("a/2-ElfGirl-Arms-5X7-CIS.exp")
    assert family_key("4X4.exp") is None and family_key("x/10X16-A.exp") is None
    assert family_key("Bag_h93mm/Birthday1_Bow_h93mm.exp") == family_key("Bag_h114mm/Birthday1_Bow_h114mm.exp")
    assert family_key("a/ZB01Backgroundlg.exp") != family_key("a/ZB01Backgroundsml.exp")        # sans mots
    assert family_key("a/ZB01Backgroundlg.exp", True) == family_key("a/ZB01Backgroundsml.exp", True)
    assert family_key("KK-LARGESANTA-EXP/x-5X7.exp") == family_key("KK-LARGESANTA-EXP/x-6X10.exp")
    assert family_key("d1/x-5X7.exp") != family_key("d2/x-6X10.exp")


# --- passe 2 (pure) ----------------------------------------------------------------------------
def P(pid, rel, w, h, fid=1, fmt=None):
    return PatternIn(pid, fmt or rel.rsplit(".", 1)[1].lower(), ((fid, rel),), w, h)


def fam(res):
    return {pid: (a.family_id, a.size_label) for pid, a in res.items()}


ELF = [(5, "5X7", 100, 150), (6, "6X10", 130, 220), (8, "8X12", 180, 280), (10, "10X16", 230, 380)]


def elf(part, base, d="ElfGirl"):
    return [P(base + i, f"{d}/{part}-{lab}-CIS.exp", w, h) for i, (_, lab, w, h) in enumerate(ELF)]


def test_two_families_and_representative():
    res = plan(elf("1-ElfGirl-Legs", 10) + elf("2-ElfGirl-Arms", 20))
    assert {res[i].family_id for i in range(10, 14)} == {11}          # 6X10 : la plus grande qui tient
    assert {res[i].family_id for i in range(20, 24)} == {21}
    assert [res[i].size_label for i in range(10, 14)] == ["5X7", "6X10", "8X12", "10X16"]
    assert res[10].size_area == 15000.0 and res[13].size_area == 87400.0


def test_representative_fallback_largest_when_nothing_fits():
    res = plan([P(1, "d/x-8X12-CIS.exp", 180, 280), P(2, "d/x-10X16-CIS.exp", 230, 380)])
    assert res[1].family_id == res[2].family_id == 2


def test_variants_follow_their_card():
    pats = elf("1-ElfGirl-Legs", 10) + [P(30, "ElfGirl/1-ElfGirl-Legs-5X7-CIS.pes", 100, 150)]
    res = plan(pats)
    assert res[30].lead_id == 10 and res[30].family_id == 11 and res[30].size_label == "5X7"


def test_single_size_and_same_label_are_no_family():
    assert fam(plan([P(1, "d/x-5X7.exp", 100, 150)]))[1] == (None, None)
    res = plan([P(1, "d/x-5X7.exp", 100, 150), P(2, "d/x 5x7.exp", 100, 150)])
    assert res[1].family_id is None and res[2].family_id is None


def test_false_positives_are_not_families():
    res = plan([P(1, "d/CURL-01-4X4-SINGLE.exp", 90, 90), P(2, "d/CURL-01-4X4-TRIPLE.exp", 90, 90),
                P(3, "d/4X4-BELL-A.exp", 90, 90), P(4, "d/4X4-BELL-B.exp", 90, 90),
                P(5, "d/4X4.exp", 90, 90), P(6, "d/6X10.exp", 130, 200),
                P(7, "d/rose-01.exp", 90, 90), P(8, "d/rose-02.exp", 90, 90)])
    assert all(a.family_id is None for a in res.values())


def test_sources_and_folders_must_agree():
    assert plan([P(1, "d/x-5X7.exp", 100, 150, fid=1), P(2, "d/x-6X10.exp", 130, 220, fid=2)])[1].family_id is None
    assert plan([P(1, "a/x-5X7.exp", 100, 150), P(2, "b/x-6X10.exp", 130, 220)])[1].family_id is None


def test_incoherent_dimensions_refused():
    # 6X10 annoncé mais le dessin ne tient pas (300 mm) : exclu, il reste une seule taille
    res = plan([P(1, "d/x-5X7.exp", 100, 150), P(2, "d/x-6X10.exp", 300, 300)])
    assert res[1].family_id is None and res[2].family_id is None
    # ordre incohérent : 5X7 plus grand que 8X12
    res = plan([P(1, "d/x-5X7.exp", 180, 280), P(2, "d/x-8X12.exp", 100, 150)])
    assert res[1].family_id is None
    # dimensions inconnues : acceptées
    res = plan([P(1, "d/x-5X7.exp", None, None), P(2, "d/x-8X12.exp", None, None)])
    assert res[1].family_id == res[2].family_id == 2


def test_mm_and_height_tokens():
    res = plan([P(1, "d/dino 52x83.exp", 52, 83), P(2, "d/dino 104x166.exp", 104, 166)])
    assert res[1].family_id == res[2].family_id == 2
    res = plan([P(1, "d/lapin 126x90.exp", 100, 60)])                    # seule taille
    assert res[1].family_id is None
    res = plan([P(1, "Bag_h93mm/Birthday1_Bow_h93mm.exp", 60, 93), P(2, "Bag_h114mm/Birthday1_Bow_h114mm.exp", 74, 114)])
    assert res[1].family_id == res[2].family_id == 2 and res[1].size_label == "h93mm"
    res = plan([P(1, "Bag_h93mm/Birthday1_Bow_h93mm.exp", 60, 93), P(2, "Bag_h114mm/Birthday1_Bow_h114mm.exp", 74, 150)])
    assert res[1].family_id is None                                       # 150 mm != 114 mm
    res = plan([P(1, "d/Accroche poussin 10 x 10.exp", 100, 100), P(2, "d/Accroche poussin 13 x 18.exp", 130, 180)])
    assert res[1].family_id == res[2].family_id == 2


def test_words_need_a_sibling_word():
    res = plan([P(1, "d/ZB01Backgroundlg.exp", 150, 150), P(2, "d/ZB01Backgroundsml.exp", 80, 80)])
    assert res[1].family_id == res[2].family_id == 1 and res[2].size_label == "small"
    assert plan([P(1, "d/ZB01Backgroundlg.exp", 150, 150)])[1].family_id is None
    assert plan([P(1, "d/ZB01Backgroundlg.exp", 150, 150), P(2, "d/ZB01Background.exp", 80, 80)])[1].family_id is None
    assert plan([P(1, "KK-LARGESANTA-EXP/a.exp", 90, 90), P(2, "KK-LARGESANTA-EXP/b.exp", 90, 90)])[1].family_id is None


def test_glued_digits_siblings():
    res = plan([P(1, "d/BB026X10.exp", 130, 220), P(2, "d/BB028X8.exp", 180, 180), P(3, "d/Santa015x7.exp", 100, 150),
                P(4, "d/Santa01-8x8.exp", 180, 180)])
    assert res[1].family_id == res[2].family_id and res[1].family_id is not None
    assert res[3].family_id == res[4].family_id and res[3].family_id != res[1].family_id


def test_changes_include_family_fields():
    res = plan(elf("1-ElfGirl-Legs", 10))
    assert grouping.changes(res, res) == {}
    assert grouping.changes({**res, 11: Assignment()}, res) == {11: res[11]}


# --- intégration (vraie base, vrais EXP) ---------------------------------------------------------------------
_SALT = itertools.count(1)


def write_exp(path, w, h):
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    salt = next(_SALT)                                   # contenus distincts (sha256)
    for x, y in ((0, 0), (w * 10, 0), (w * 10, h * 10), (0, h * 10), (w * 5 + salt, h * 5)):
        pat.add_stitch_absolute(pyembroidery.STITCH, x - w * 5, y - h * 5)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


def build_corpus(root):
    for part in ("1-ElfGirl-Legs", "2-ElfGirl-Arms"):
        for _, lab, w, h in ELF:
            write_exp(root / "ElfGirl" / f"{part}-{lab}-CIS.exp", w, h)
    write_exp(root / "bb" / "BB026X10.exp", 130, 220)
    write_exp(root / "bb" / "BB028X8.exp", 180, 180)
    write_exp(root / "bg" / "ZB01Backgroundlg.exp", 150, 150)
    write_exp(root / "bg" / "ZB01Backgroundsml.exp", 80, 80)
    write_exp(root / "KK-LARGESANTA-EXP" / "santa.exp", 90, 90)
    write_exp(root / "KK-LARGESANTA-EXP" / "elf.exp", 90, 90)
    write_exp(root / "curl" / "CURL-01-4X4-SINGLE.exp", 90, 90)
    write_exp(root / "curl" / "CURL-01-4X4-TRIPLE.exp", 90, 90)
    write_exp(root / "Birthday_h93mm" / "Birthday1_Bow_h93mm.exp", 60, 93)
    write_exp(root / "Birthday_h114mm" / "Birthday1_Bow_h114mm.exp", 74, 114)


def snapshot(db):
    return [tuple(r) for r in db.connection().execute(
        "SELECT p.id, pf.rel_path, p.lead_id, p.family_id, p.size_label, p.size_area, p.unit_id FROM pattern p "
        "JOIN pattern_file pf ON pf.pattern_id=p.id ORDER BY p.id")]


def test_integration_corpus_and_idempotent_rescan(db, tmp_path):
    root = tmp_path / "src"
    build_corpus(root)
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    Analyzer(db).run()
    assert grouping.apply(db) > 0
    snap = snapshot(db)
    c = db.connection()

    def units(like):
        return {r["unit_id"] for r in c.execute(
            "SELECT p.unit_id FROM pattern p JOIN pattern_file pf ON pf.pattern_id=p.id WHERE pf.rel_path LIKE ?",
            (like,))}

    legs, arms = units("%Legs%"), units("%Arms%")
    assert len(legs) == 1 and len(arms) == 1 and legs != arms
    assert len(units("bb/%")) == 1 and len(units("bg/%")) == 1 and len(units("Birthday%")) == 1
    assert len(units("KK-LARGESANTA-EXP/%")) == 2 and len(units("curl/%")) == 2
    assert len(c.execute("SELECT DISTINCT unit_id FROM pattern").fetchall()) == 2 + 3 + 2 + 2
    repo = FamilyRepo(db)
    sizes = repo.sizes_of(next(iter(legs)))
    assert [s.size_label for s in sizes] == ["5X7", "6X10", "8X12", "10X16"]
    assert [s.fits_hoop for s in sizes] == [True, True, False, False]
    assert all(s.has_exp and s.formats == ("EXP",) for s in sizes)
    assert next(iter(legs)) == sizes[1].card_id                        # représentante : 6X10
    cnt = repo.family_counts(legs | arms | units("curl/%"))
    assert cnt[next(iter(legs))] == (4, 1) and sum(1 for v in cnt.values() if v == (1, 1)) == 2
    assert len(repo.sizes_of(sorted(units("curl/%"))[0])) == 1
    # rescan idempotent
    Indexer(db).scan()
    Analyzer(db).run()
    assert grouping.apply(db) == 0
    assert snapshot(db) == snap
    # une taille disparaît : la famille se défait ou se recompose sans orpheline
    (root / "bb" / "BB028X8.exp").unlink()
    Indexer(db).scan()
    grouping.apply(db)
    assert c.execute("SELECT count(*) FROM pattern WHERE family_id IS NOT NULL AND family_id NOT IN "
                     "(SELECT id FROM pattern)").fetchone()[0] == 0


# --- famille « idx » (suffixe d'index) ---------------------------------------------------------
def _fid(res):
    return {pid: a.family_id for pid, a in res.items()}


def test_idx_family_with_base_file():
    res = plan([P(1, "d/2 oiseaux.exp", 142, 144), P(2, "d/2 oiseaux_1.exp", 100, 102),
                P(3, "d/2 oiseaux_2.exp", 120, 122)])
    assert len(set(_fid(res).values())) == 1 and res[1].family_id is not None
    assert [res[i].size_label for i in (2, 3, 1)] == ["100×102 mm", "120×122 mm", "142×144 mm"]
    res = plan([P(1, "d/fleur.exp", 100, 100), P(2, "d/fleur-2.exp", 100, 100), P(3, "d/fleur-3.exp", 100, 100)])
    assert len({a.family_id for a in res.values()}) == 1 and res[1].family_id is not None
    assert [res[i].size_label for i in (1, 2, 3)] == ["n°1", "n°2", "n°3"]


def test_idx_needs_base_or_embedding_and_similar_aspect():
    assert all(a.family_id is None for a in plan(
        [P(1, "d/rose-01.exp", 90, 90), P(2, "d/rose-02.exp", 90, 90)]).values())
    res = plan([P(1, "d/fleur.exp", 100, 100), P(2, "d/fleur-2.exp", 200, 100)])
    assert all(a.family_id is None for a in res.values())


def test_idx_embeddings_confirm_and_split():
    import numpy as np
    e1, e2, e3 = np.eye(3, dtype=np.float32)

    def Q(pid, rel, emb):
        return PatternIn(pid, "exp", ((1, rel),), 90, 90, embedding=emb)
    res = plan([Q(1, "d/rose.exp", e1), Q(2, "d/rose-2.exp", e1), Q(3, "d/rose-3.exp", e2)])
    assert res[1].family_id == res[2].family_id is not None and res[3].family_id is None
    # série sans fichier de base (chiffres, lettres d'une même police) : jamais fusionnée
    res = plan([Q(1, "d/chiffre-1.exp", e1), Q(2, "d/chiffre-2.exp", e1)])
    assert all(a.family_id is None for a in res.values())


def test_idx_leading_digit_and_size_tokens_stay_distinct():
    res = plan([P(1, "d/1DUCK-5X7.exp", 100, 150), P(2, "d/2DUCK-5X7.exp", 100, 150),
                P(3, "d/6X10-BELL-C.exp", 130, 200), P(4, "d/6X10-BELL-D.exp", 130, 200)])
    assert all(a.family_id is None for a in res.values())


def test_mm_and_hoop_tokens_merge():
    res = plan([P(1, "d/oiseau 142x144.exp", 142, 144), P(2, "d/oiseau-5X7.exp", 120, 170)])
    assert res[1].family_id == res[2].family_id is not None
