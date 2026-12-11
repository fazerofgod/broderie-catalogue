import re
import sys
from pathlib import Path

from core import changelog as cl
from core import paths

ROOT = Path(__file__).resolve().parent.parent

SAMPLE = """# Journal
<!-- commentaire -->

## [Non publié]

Intro de la section.

### 2026-12-06 17:30 · Ajout · Premier
- **Composant** : Clé
- **Version clé** : 1.5.0
- **Changement** : ligne un
  suite de la ligne
- **Problème** : —
- **Solution** : ok
- **Source** : a.py
ligne inconnue ignorée

### 2026-12-05 (déduit) · Correction · Sans heure
- **Changement** : c
- **Problème** : p
- **Solution** : s

## Jalon du 2026-12-04 — premier commit abc1234

### 2026-12-04 · Refactoring · Ancien
- **Changement** : c
- **Problème** : p
- **Solution** : s
"""


def test_parse_sample():
    rels = cl.parse(SAMPLE)
    assert [r.title for r in rels] == ["[Non publié]", "Jalon du 2026-12-04 — premier commit abc1234"]
    assert rels[0].intro == "Intro de la section." and rels[0].version == "" and rels[1].date == "2026-12-04"
    a, b = rels[0].entries
    assert (a.date, a.time, a.precision, a.type, a.title) == ("2026-12-06", "17:30", "", "Ajout", "Premier")
    assert a.change == "ligne un suite de la ligne" and a.problem == "—" and a.source == "a.py"
    assert a.component == "Clé" and a.key_version == "1.5.0"
    assert (b.time, b.precision, b.component) == ("", "déduit", "App")
    assert cl.validate(rels) == []


def test_parse_release_version():
    r = cl.parse("## 1.2.3 — 2027-01-01\n### 2027-01-01 · Ajout · x\n- **Changement** : a\n")[0]
    assert r.version == "1.2.3" and r.date == "2027-01-01"


def test_validate_reports_problems():
    text = ("## 1.0.0 — 2027-01-01\n\n## [Non publié]\n\n## Jalon 2.0.0\n"
            "### 2027-01-01 · Truc · t\n- **Changement** : a\n")
    problems = "\n".join(cl.validate(cl.parse(text)))
    assert "première section" in problems and "numéro de version" in problems
    assert "type inconnu" in problems and "« Problème » vide" in problems


def test_load_missing_file_gives_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert cl.load() == []


def test_load_in_simulated_bundle(monkeypatch, tmp_path):
    (tmp_path / "CHANGELOG.md").write_text(SAMPLE, encoding="utf-8")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert len(cl.load()) == 2
    assert "CHANGELOG.md:." in (ROOT / "packaging" / "app.conf").read_text(encoding="utf-8").split("PY_DATA=")[1].splitlines()[0]


def test_real_changelog_is_valid():
    assert paths.resource_path("CHANGELOG.md").exists()
    rels = cl.load()
    assert cl.validate(rels) == []
    assert rels[0].title == cl.UNRELEASED
    assert sum(len(r.entries) for r in rels) >= 15


def release_notes(text: str, version: str) -> str:
    """Même logique que l'awk de packaging/publish_release.sh."""
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            if on:
                break
            on = version in line
        elif on:
            out.append(line)
    return "\n".join(out)


def test_publish_release_compatibility():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert release_notes(text, "9.9.9").strip() == ""
    # un numéro X.Y.Z n'est permis que dans un titre de release « ## X.Y.Z — AAAA-MM-JJ »
    for title in re.findall(r"^## .*\d+\.\d+\.\d+.*$", text, re.M):
        assert re.fullmatch(r"## \d+\.\d+\.\d+ — \d{4}-\d{2}-\d{2}", title), title
    assert "Changelog dans les Paramètres" in release_notes(text, "0.6.0")
    unreleased = release_notes(text, "[Non publié]")
    published = text.replace("## [Non publié]", "## 9.9.9 — 2030-01-01", 1)
    assert release_notes(published, "9.9.9") == unreleased


def test_entries_sorted_by_date_descending_in_each_release():
    for rel in cl.load():
        dates = [e.date for e in rel.entries]
        assert dates == sorted(dates, reverse=True), rel.title
