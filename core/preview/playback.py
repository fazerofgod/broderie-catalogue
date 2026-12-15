"""Lecture point par point d'un motif, sauts et coupes compris, sans Qt (les vignettes, elles, les ignorent)."""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from pathlib import Path

import pyembroidery

from core.preview.reader import Bounds, thread_for

FALLBACK = (0x2E6F95, 0xC0392B, 0x2E8B57, 0xD68910, 0x7D3C98, 0x17A589, 0x5D6D7E, 0xB03A83)   # EXP : pas de fils
Step = tuple[str, float, float, int]        # ('stitch'|'jump'|'trim'|'color', x, y, bloc de couleur)


@dataclass
class Playback:
    steps: list[Step] = field(default_factory=list)
    rgbs: list[int] = field(default_factory=list)       # 0xRRGGBB par bloc
    bounds: Bounds = (0.0, 0.0, 0.0, 0.0)
    stitched: list[int] = field(default_factory=list)   # points cousus cumulés après chaque pas
    trims: list[int] = field(default_factory=list)      # coupes cumulées après chaque pas


def _build(cmds, threads: list[int]) -> Playback | None:
    """`cmds` : (genre, x, y). Le pas « color » appartient déjà au bloc suivant."""
    pb, block, n, t = Playback(), 0, 0, 0
    for kind, x, y in cmds:
        if kind == "lift":
            continue
        if kind == "color":
            block += 1
        n += kind == "stitch"
        t += kind == "trim"
        pb.steps.append((kind, x, y, block))
        pb.stitched.append(n)
        pb.trims.append(t)
    if not n:
        return None
    pb.rgbs = [thread_for(threads, b) if threads else FALLBACK[b % len(FALLBACK)] for b in range(block + 1)]
    xs, ys = [s[1] for s in pb.steps], [s[2] for s in pb.steps]
    pb.bounds = (min(xs), min(ys), max(xs), max(ys))
    return pb


def playback_from_exp(data: bytes) -> Playback | None:
    from core.formats.exp import iter_exp
    return _build(iter_exp(data, []), [])


def playback_from_pattern(pat) -> Playback | None:
    names = {pyembroidery.STITCH: "stitch", pyembroidery.JUMP: "jump", pyembroidery.TRIM: "trim",
             pyembroidery.COLOR_CHANGE: "color"}

    def cmds():
        for x, y, cmd in pat.stitches:
            c = cmd & pyembroidery.COMMAND_MASK
            if c == pyembroidery.END:
                return
            if c in names:
                yield names[c], float(x), float(y)

    threads = [int(t.color) & 0xFFFFFF for t in (getattr(pat, "threadlist", None) or [])
               if getattr(t, "color", None) is not None]
    return _build(cmds(), threads)


def load_playback(path: str) -> Playback | None:
    try:
        if Path(path).suffix.lower() == ".exp":
            return playback_from_exp(Path(path).read_bytes())
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return playback_from_pattern(pyembroidery.read(path))
    except Exception:       # fichier illisible ou format non pris en charge : l'appelant signale l'erreur
        return None
