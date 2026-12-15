"""Emplacement du moteur de broderie zigzag (Apache-2.0), embarqué dans l'app ou téléchargé par
packaging/fetch_zigzag.sh dans vendor/zigzag/. Aucun appel : seulement la recherche des fichiers."""
from __future__ import annotations

import os
from pathlib import Path

from core.deps import is_frozen
from core.paths import resource_path

VERSION = "0.1.22"
SHA256 = "9b7a91ec2dff3c5217121f7843eb2e886a40e866fbc0ffe086350641326ea449"   # du .dmg ; identique à fetch_zigzag.sh
_VENDOR = Path(__file__).resolve().parent.parent / "vendor" / "zigzag"


def binary() -> Path | None:
    p = resource_path("bin", "zigzag") if is_frozen() else _VENDOR / "zigzag"
    return p if p.is_file() and os.access(p, os.X_OK) else None


def fonts_dir() -> Path | None:
    p = resource_path("bin", "zigzag-fonts") if is_frozen() else _VENDOR / "fonts"
    return p if p.is_dir() else None
