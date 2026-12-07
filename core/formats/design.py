"""Modèle d'un dessin de broderie, indépendant du format de fichier (sans Qt).

Unités : dixièmes de millimètre, axe Y vers le bas (repère écran).
"""
from __future__ import annotations

from dataclasses import dataclass, field

NO_STITCH_ERROR = "Aucun point cousu dans ce fichier."     # repéré par la vue « Vignette vide »

Point = tuple[float, float]

#: Origines de couleur dont les teintes sont jugées peu fiables ou inventées.
UNRELIABLE_ORIGINS = frozenset({"xxx", "pcs", "default"})


@dataclass(frozen=True)
class ThreadColor:
    """Couleur d'un bloc : `origin` = extension du fichier source, ou « default » (inventée)."""
    rgb: int
    name: str | None = None
    brand: str | None = None
    ref: str | None = None
    origin: str = "default"

    @property
    def reliable(self) -> bool:
        return self.origin not in UNRELIABLE_ORIGINS


@dataclass
class Block:
    """Un bloc de couleur : tracés continus (suites de points cousus consécutifs)."""
    runs: list[list[Point]] = field(default_factory=list)
    stitches: int = 0

    @property
    def empty(self) -> bool:
        return self.stitches == 0


@dataclass
class Design:
    blocks: list[Block] = field(default_factory=list)
    stitch_count: int = 0           # points cousus (STITCH uniquement)
    jump_count: int = 0
    trim_count: int = 0
    color_changes: int = 0
    bounds: tuple[float, float, float, float] | None = None   # minx, miny, maxx, maxy des STITCH
    colors: list[ThreadColor | None] = field(default_factory=list)   # un par bloc (index conservé)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    format: str = ""
    previewable: bool = True
    transient: bool = False         # erreur d'E/S : à réessayer plus tard

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def color_count(self) -> int:
        """Nombre de couleurs = blocs non vides (les blocs vides gardent leur index)."""
        return sum(1 for b in self.blocks if not b.empty)

    @property
    def width_mm(self) -> float | None:
        return None if self.bounds is None else (self.bounds[2] - self.bounds[0]) / 10.0

    @property
    def height_mm(self) -> float | None:
        return None if self.bounds is None else (self.bounds[3] - self.bounds[1]) / 10.0

    @property
    def colors_reliable(self) -> bool:
        cols = [c for c, b in zip(self.colors, self.blocks) if c is not None and not b.empty]
        return bool(cols) and all(c.reliable for c in cols)


class DesignBuilder:
    """Accumule des commandes (STITCH / lever / changement) en `Design`."""

    def __init__(self, fmt: str) -> None:
        self.design = Design(blocks=[Block()], format=fmt)
        self._run: list[Point] | None = None

    def stitch(self, x: float, y: float) -> None:
        d = self.design
        blk = d.blocks[-1]
        if self._run is None:
            self._run = []
            blk.runs.append(self._run)
        self._run.append((x, y))
        blk.stitches += 1
        d.stitch_count += 1
        b = d.bounds
        d.bounds = (x, y, x, y) if b is None else (
            min(b[0], x), min(b[1], y), max(b[2], x), max(b[3], y))

    def lift(self) -> None:
        self._run = None

    def jump(self) -> None:
        self.design.jump_count += 1
        self._run = None

    def trim(self) -> None:
        self.design.trim_count += 1
        self._run = None

    def color_change(self) -> None:
        self.design.color_changes += 1
        self._run = None
        self.design.blocks.append(Block())

    def finish(self) -> Design:
        d = self.design
        if d.stitch_count == 0 and d.error is None:
            d.error = NO_STITCH_ERROR
        return d
