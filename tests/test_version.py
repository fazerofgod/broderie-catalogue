from core import version as v


def test_ordre():
    assert v.is_newer("0.10.0", "0.9.0")
    assert v.compare("1.0", "1.0.0") == 0 and not v.is_newer("1.0", "1.0.0")
    assert v.is_newer("1.2.0", "1.2.0-beta.2")
    assert v.is_newer("1.2.0-beta.10", "1.2.0-beta.2")
    assert not v.is_newer("1.2.0-beta.2", "1.2.0")
    assert v.compare("v1.2.3", "1.2.3") == 0


def test_illisible():
    assert v.parse("n'importe quoi") is None and v.parse("") is None
    assert not v.is_newer("abc", "1.0.0") and v.is_newer("1.0.0", "abc")
    assert v.compare("abc", "def") == 0
