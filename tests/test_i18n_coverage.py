"""Couverture i18n par analyse AST de ui/, core/ et main.py (aucun import des modules scannés)."""
from __future__ import annotations

import ast
import re
from functools import lru_cache
from pathlib import Path

import pytest

from core.locales.en import EN

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"locales", "__pycache__"}
NO_MODULE_TR = ("core/deps.py", "core/paths.py", "core/logging_setup.py")

# Fichiers déjà migrés (chemins relatifs) : les lots suivants l'agrandissent ; global au dernier lot.
# Fichiers migrés : un fichier texte par lot dans tests/i18n_migrated/ (une ligne = un chemin relatif ;
# lignes « ALLOW chemin<TAB>littéral » = tolérance). Évite les conflits entre lots écrits en parallèle.
_MIG_DIR = Path(__file__).parent / "i18n_migrated"
MIGRATED: list[str] = []
ALLOW: set[tuple[str, str]] = set()          # (fichier, littéral) toléré malgré l'heuristique
for _f in sorted(_MIG_DIR.glob("*.txt")):
    for _line in _f.read_text(encoding="utf-8").splitlines():
        if _line.startswith("ALLOW "):
            _rel, _, _lit = _line[6:].partition("\t")
            ALLOW.add((_rel, _lit))
        elif _line.strip() and not _line.startswith("#"):
            MIGRATED.append(_line.strip())

# Appels Qt dont les arguments positionnels sont du texte visible.
TEXT_CALLS = {"setText", "setToolTip", "setPlaceholderText", "setWindowTitle", "setTitle", "setSubTitle",
              "setStatusTip", "setInformativeText", "setDetailedText", "addAction", "addItem", "addItems",
              "addTab", "setTabText", "setLabelText", "setAccessibleName", "setAccessibleDescription",
              "QLabel", "QPushButton", "QRadioButton", "QCheckBox", "QAction", "QGroupBox", "QToolButton",
              "QMessageBox", "addMenu", "addButton", "showMessage", "setHeaderLabels", "setWhatsThis"}
FR_WORDS = {"le", "la", "les", "des", "une", "du", "pour", "avec", "sur", "dans", "est", "pas", "vos", "votre",
            "vous", "au", "aux", "ce", "cette", "ou", "et", "un", "par", "en", "ne", "qui", "que"}
ACCENTS = re.compile("[àâäçéèêëîïôöùûüÿœæÀÂÇÉÈÊÎÔÙÛ]")
PLACEHOLDER = re.compile(r"\{(\w*)\}")


def _files() -> list[Path]:
    out = [ROOT / "main.py"]
    for top in ("ui", "core"):
        out += [p for p in (ROOT / top).rglob("*.py") if not SKIP_DIRS & set(p.parts)]
    return sorted(out)


@lru_cache(maxsize=None)
def _tree(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"), str(path))


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _fname(call: ast.Call) -> str:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _tr_literals() -> list[tuple[str, int, str]]:
    """(fichier, ligne, littéral) passés à tr() / trn() (trn : `one` et `many`)."""
    out = []
    for path in _files():
        if _rel(path) == "core/i18n.py":
            continue
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call) and _fname(node) in ("tr", "trn"):
                idx = (0,) if _fname(node) == "tr" else (1, 2)
                for i in idx:
                    if len(node.args) > i and isinstance(node.args[i], ast.Constant) and isinstance(node.args[i].value, str):
                        out.append((_rel(path), node.lineno, node.args[i].value))
    return out


def _is_french(text: str) -> bool:
    return bool(ACCENTS.search(text)) or sum(w in FR_WORDS for w in re.findall(r"[a-zà-ÿ']+", text.lower())) >= 2


def _visible_literals(call: ast.Call):
    """Arguments positionnels littéraux (str ou f-string) d'un appel de texte Qt."""
    name = _fname(call)
    if name == "name" and isinstance(call.func, ast.Attribute) and getattr(call.func.value, "id", "") == "style":
        args = call.args[1:2]              # style.name(widget, texte d'accessibilité)
    elif name in TEXT_CALLS:
        args = call.args
    else:
        return
    for a in args:
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            yield a.value
        elif isinstance(a, ast.JoinedStr):
            yield "".join(v.value for v in a.values if isinstance(v, ast.Constant))


def test_a_every_tr_literal_has_en_entry():
    bad = [f"{f}:{ln} {s!r}" for f, ln, s in _tr_literals() if s not in EN]
    assert not bad, "Sans entrée EN :\n" + "\n".join(bad)


def test_c_no_orphan_en_entry():
    used = set()
    for path in _files():
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                used.add(node.value)
    orphans = [k for k in EN if k not in used]
    assert not orphans, "Entrées EN orphelines :\n" + "\n".join(map(repr, orphans))


def test_d_placeholders_identical():
    bad = [f"{k!r} -> {v!r}" for k, v in EN.items() if sorted(PLACEHOLDER.findall(k)) != sorted(PLACEHOLDER.findall(v))]
    assert not bad, "Placeholders différents :\n" + "\n".join(bad)


def _module_level_tr(node: ast.AST):
    """tr()/trn() évalués à l'import : hors corps de fonction (module, corps de classe) et valeurs par défaut."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            args = child.args
            for d in [*args.defaults, *(k for k in args.kw_defaults if k is not None),
                      *getattr(child, "decorator_list", [])]:
                yield from ([d] if _is_tr(d) else [])
                yield from _module_level_tr(d)
            continue
        if _is_tr(child):
            yield child
        yield from _module_level_tr(child)


def _is_tr(n: ast.AST) -> bool:
    return isinstance(n, ast.Call) and _fname(n) in ("tr", "trn")


def test_e_no_module_level_tr():
    bad = [f"{_rel(p)}:{c.lineno}" for p in _files() if _rel(p) not in ("core/i18n.py",) and p.parent != ROOT
           for c in _module_level_tr(_tree(p))]
    assert not bad, f"{len(bad)} tr() évalués à l'import (figés avant un changement de langue) :\n" + "\n".join(bad)


# (b) global : fichiers migrés + tous les .py de ui/, core/ (hors locales/) et main.py.
@pytest.mark.parametrize("rel", sorted(set(MIGRATED) | {_rel(p) for p in _files()}))
def test_b_no_unwrapped_french_in_qt_text(rel):
    bad = [f"{rel}:{n.lineno} {s!r}" for n in ast.walk(_tree(ROOT / rel)) if isinstance(n, ast.Call)
           for s in _visible_literals(n) if _is_french(s) and (rel, s) not in ALLOW]
    assert not bad, "Texte français non enveloppé dans tr() :\n" + "\n".join(bad)
