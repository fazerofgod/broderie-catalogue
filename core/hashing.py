"""Empreinte SHA-256 d'un fichier (indépendante de l'indexeur, pour l'analyse et les aperçus)."""
from __future__ import annotations

import hashlib


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()
