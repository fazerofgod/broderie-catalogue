"""Emplacement du moteur de broderie zigzag (Apache-2.0), embarqué dans l'app ou téléchargé par
packaging/fetch_zigzag.sh dans vendor/zigzag/. Aucun appel : seulement la recherche des fichiers."""
from __future__ import annotations

import os
from pathlib import Path

from core.deps import is_frozen
from core.paths import resource_path

VERSION = "0.1.27"
SHA256 = "02a35e3aa42e17936a0316c3798b883699688bc61aa75584a8e365e444aae275"   # du .dmg ; identique à fetch_zigzag.sh
_VENDOR = Path(__file__).resolve().parent.parent / "vendor" / "zigzag"


def binary() -> Path | None:
    p = resource_path("bin", "zigzag") if is_frozen() else _VENDOR / "zigzag"
    return p if p.is_file() and os.access(p, os.X_OK) else None


def fonts_dir() -> Path | None:
    p = resource_path("bin", "zigzag-fonts") if is_frozen() else _VENDOR / "fonts"
    return p if p.is_dir() else None
