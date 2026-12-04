"""Aides de test pour l'envoi : vrais petits motifs, sources, base temporaire."""
from __future__ import annotations

import math

import pyembroidery

from core.formats.reader import read_design
from core.hashing import sha256_file
from core.transfer import SendSource


def make_pattern(path, seed: int = 1, n: int | None = None, radius: float = 150.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    count = n or 40 + 10 * seed
    for i in range(count):
        if i == count // 2:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        pat.add_stitch_absolute(pyembroidery.STITCH, radius * math.cos(i / 5 + seed),
                                radius * math.sin(i * 0.7 + seed))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))


def source_for(path, title: str | None = None, pid: int | None = None) -> SendSource:
    d = read_design(str(path))
    return SendSource(title or path.stem, str(path), sha256_file(str(path)), path.suffix.lstrip(".").lower(),
                      pid, d.error, "\n".join(d.warnings) or None, d.width_mm, d.height_mm,
                      d.stitch_count)
