"""Lecture du journal des modifications (CHANGELOG.md, format décrit dans CLAUDE.md), sans Qt.

`parse(text)` est tolérant (lignes inconnues ignorées) ; `validate(releases)` liste les écarts au format.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core import paths
from core.i18n import tr

TYPES = ("Ajout", "Mise à jour", "Correction", "Refactoring")
COMPONENTS = ("App", "Clé", "Doc")
UNRELEASED = "[Non publié]"


def display_type(t: str) -> str:
    """Libellé affiché d'un type (la clé de données `t` reste française)."""
    return tr(t)


def display_component(c: str) -> str:
    """Libellé affiché d'un composant (la clé de données `c` reste française)."""
    return tr(c)

_FIELDS = {"Changement": "change", "Problème": "problem", "Solution": "solution", "Source": "source",
           "Composant": "component", "Version clé": "key_version"}
_REQUIRED = {"change": "Changement", "problem": "Problème", "solution": "Solution"}
_RELEASE = re.compile(r"^## (.+?)\s*$")
_VERSION = re.compile(r"^(\d+\.\d+\.\d+)")
_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_ENTRY = re.compile(r"^### (\d{4}-\d{2}-\d{2})(?: (\d{2}:\d{2}))?(?: \(([^)]*)\))? · ([^·]+?) · (.+?)\s*$")
_FIELD = re.compile(r"^- \*\*(Changement|Problème|Solution|Source|Composant|Version clé)\*\* : ?(.*)$")


@dataclass
class Entry:
    date: str
    time: str = ""
    precision: str = ""
    type: str = ""
    title: str = ""
    change: str = ""
    problem: str = ""
    solution: str = ""
    source: str = ""
    component: str = "App"
    key_version: str = ""


@dataclass
class Release:
    title: str
    version: str = ""
    date: str = ""
    intro: str = ""
    entries: list[Entry] = field(default_factory=list)


def parse(text: str) -> list[Release]:
    releases: list[Release] = []
    rel: Release | None = None
    entry: Entry | None = None
    attr: str | None = None
    intro: list[str] = []

    def close_intro() -> None:
        if rel is not None and not rel.entries and intro:
            rel.intro = " ".join(intro).strip()

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if m := _RELEASE.match(line):
            close_intro()
            title = m.group(1)
            v, d = _VERSION.match(title), _DATE.search(title)
            rel = Release(title, v.group(1) if v else "", d.group(1) if d else "")
            releases.append(rel)
            entry, attr, intro = None, None, []
        elif rel is None:
            continue
        elif m := _ENTRY.match(line):
            close_intro()
            entry = Entry(m.group(1), m.group(2) or "", m.group(3) or "", m.group(4).strip(), m.group(5))
            rel.entries.append(entry)
            attr = None
        elif entry is not None and (m := _FIELD.match(line)):
            attr = _FIELDS[m.group(1)]
            setattr(entry, attr, m.group(2).strip())
        elif entry is not None and attr and line.startswith("  ") and line.strip():
            setattr(entry, attr, f"{getattr(entry, attr)} {line.strip()}".strip())
        elif entry is None and line.strip() and not line.startswith("<!--"):
            intro.append(line.strip())
    close_intro()
    for r in releases:
        for e in r.entries:
            if e.component not in COMPONENTS:
                e.component = e.component or "App"
    return releases


GROUPS = (("Nouveautés", ("Ajout",)), ("Améliorations", ("Mise à jour", "Refactoring")), ("Corrections", ("Correction",)))


def group_notes(md: str) -> list[tuple[str, list[Entry]]]:
    """Entrées d'un texte markdown (section de CHANGELOG, avec ou sans titre `##`) rangées par groupe
    (clé française de `GROUPS`) ; groupes vides omis ; types inconnus ignorés."""
    entries = [e for r in parse("## x\n" + (md or "")) for e in r.entries]
    out = [(name, [e for e in entries if e.type in types]) for name, types in GROUPS]
    return [(n, es) for n, es in out if es]


def load() -> list[Release]:
    """CHANGELOG.md du dossier de ressources (embarqué dans le .app) ; absent ou illisible -> []."""
    try:
        return parse(paths.resource_path("CHANGELOG.md").read_text(encoding="utf-8"))
    except OSError:
        return []


def validate(releases: list[Release]) -> list[str]:
    problems: list[str] = []
    for i, r in enumerate(releases):
        if r.title == UNRELEASED and i != 0:
            problems.append(f"« {UNRELEASED} » doit être la première section")
        if r.title != UNRELEASED and not r.version and re.search(r"\d+\.\d+\.\d+", r.title):
            problems.append(f"numéro de version dans le titre du jalon « {r.title} »")
        for e in r.entries:
            where = f"{r.title} › {e.date} {e.title}"
            if e.type not in TYPES:
                problems.append(f"{where} : type inconnu « {e.type} »")
            if e.component not in COMPONENTS:
                problems.append(f"{where} : composant inconnu « {e.component} »")
            problems += [f"{where} : champ « {label} » vide" for a, label in _REQUIRED.items() if not getattr(e, a).strip()]
    return problems
