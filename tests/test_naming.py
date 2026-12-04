import pytest

from core import contract, naming


@pytest.mark.parametrize("title,expected", [
    ("Rose", "ROSE.EXP"),
    ("rose rouge très longue", "ROSE_ROU.EXP"),
    ("œuvre", "OEUVRE.EXP"),
    ("Straße", "STRASSE.EXP"),
    ("Été à Noël", "ETE_A_NO.EXP"),
    ("🌹🌹", "MOTIF.EXP"),
    ("", "MOTIF.EXP"),
    ("___", "MOTIF.EXP"),
    ("CON", "CON0.EXP"),
    ("nul.exp", "NUL0.EXP"),
    ("COM1", "COM10.EXP"),
    ("-tiret", "TIRET.EXP"),
    ("a/b\\c", "C.EXP"),
    ("x" * 300, "XXXXXXXX.EXP"),
    ("日本語", "MOTIF.EXP"),
])
def test_default_short_names(title, expected):
    n = naming.machine_name(title)
    assert n == expected
    assert contract.validate_name(n) is None and naming.check_name(n) is None


def test_long_mode_keeps_case_and_32():
    n = naming.machine_name("Très belle Rose " + "x" * 50, long=True)
    assert len(n.rsplit(".", 1)[0]) <= 32 and n.endswith(".EXP") and contract.validate_name(n) is None
    assert n.startswith("Tres_belle_Rose_")
    assert naming.check_name("Rose_longue_de_trente_deux_car.EXP", long=True) is None
    assert naming.check_name("Rose_longue.EXP", long=False)


def test_collisions_case_insensitive_and_batch_never_exceed_8():
    existing = ["rose.exp", "ROSE1.EXP"]
    assert naming.machine_name("Rose", existing) == "ROSE2.EXP"
    batch = []
    names = []
    for _ in range(12):
        n = naming.machine_name("ROSEROSE", ["roseroSE.exp"], batch)
        batch.append(n)
        names.append(n)
    assert len(set(x.casefold() for x in names)) == 12
    assert all(len(x.rsplit(".", 1)[0]) <= 8 and contract.validate_name(x) is None for x in names)
    assert names[0] == "ROSEROS2.EXP" and names[8] == "ROSERO10.EXP"


def test_deterministic_and_nfc_nfd_same():
    import unicodedata
    a, b = "Café", unicodedata.normalize("NFD", "Café")
    assert naming.machine_name(a) == naming.machine_name(b) == "CAFE.EXP"
    assert naming.machine_name("Motif é", ["x.exp"]) == naming.machine_name("Motif é", ["x.exp"])


def test_user_name_and_uniqueness_checks():
    assert naming.normalize_user_name("rose") == "ROSE.EXP"
    assert naming.normalize_user_name("Rose.exp", long=True) == "Rose.EXP"
    assert naming.check_unique("ROSE.EXP", ["rose.exp"])
    assert naming.check_unique("ROSE.EXP", [], ["Rose.Exp"])
    assert naming.check_unique("A.EXP", ["b.exp"]) is None
    assert naming.check_name("CON.EXP") and naming.check_name("A B.EXP") and naming.check_name("É.EXP")


def test_same_content():
    from core.contract import RemoteFile
    files = [RemoteFile("A.EXP", 3, "ab" * 32)]
    assert naming.find_same_content(files, "AB" * 32).name == "A.EXP"
    assert naming.find_same_content(files, "cd" * 32) is None
