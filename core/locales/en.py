"""Catalogue anglais : fusion automatique de tous les sous-modules `en_<domaine>.py` (dict `EN`)."""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path
from collections.abc import Mapping


def merge(parts: Mapping[str, Mapping[str, str]]) -> dict[str, str]:
    """Fusionne {module: {fr: en}} ; une même clé avec deux valeurs différentes lève ValueError."""
    out: dict[str, str] = {}
    owner: dict[str, str] = {}
    for mod, entries in parts.items():
        for key, val in entries.items():
            if key in out and out[key] != val:
                raise ValueError(f"Clé de traduction en conflit entre {owner[key]} et {mod} : {key!r}")
            out[key] = val
            owner.setdefault(key, mod)
    return out


def _load() -> dict[str, str]:
    names = sorted(m.name for m in pkgutil.iter_modules([str(Path(__file__).parent)]) if m.name.startswith("en_"))
    return merge({n: importlib.import_module(f"core.locales.{n}").EN for n in names})


EN: dict[str, str] = _load()
