"""Simulation de couture (sans Qt) : le motif aplati est découpé en tracés continus indexés par point cousu.
Un « index » n = nombre de points déjà cousus (0 : rien, `total` : tout)."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field

import pyembroidery as pe
from pyembroidery import EmbPattern

from core.atelier.document import GRAY
from core.design_check import SPEED_SPM, estimate_seconds

Point = tuple[float, float]


@dataclass
class Run:
    """Tracé continu d'un fil ; `cum[k]` = index à partir duquel le point k est atteint
    (le point d'arrivée d'un saut compte comme le dernier point cousu avant lui)."""
    rgb: int
    pts: list[Point] = field(default_factory=list)
    cum: list[int] = field(default_factory=list)

    def visible(self, n: int) -> int:
        """Nombre de points du tracé atteints à l'index n (un segment est visible dès 2 points)."""
        return bisect_right(self.cum, n)


@dataclass
class Block:
    """Bloc de couleur : points d'index [start, end)."""
    rgb: int
    start: int
    end: int


@dataclass
class Simulation:
    runs: list[Run]
    blocks: list[Block]
    positions: list[Point]          # position de chaque point cousu
    trims: list[int]                # index auxquels une coupe a lieu
    changes: list[int]              # index auxquels un changement de couleur a lieu

    @property
    def total(self) -> int:
        return len(self.positions)

    def stops(self) -> list[int]:
        """Index de début de chaque bloc de couleur."""
        return [b.start for b in self.blocks]

    def next_stop(self, n: int) -> int:
        s = self.stops()
        i = bisect_right(s, n)
        return s[i] if i < len(s) else self.total

    def prev_stop(self, n: int) -> int:
        s = self.stops()
        i = bisect_left(s, n)
        return s[i - 1] if i > 0 else 0

    def needle(self, n: int) -> Point | None:
        if not self.positions:
            return None
        return self.positions[min(max(n, 1), self.total) - 1]

    def seconds(self, n: int) -> int:
        """Durée estimée écoulée à l'index n (même modèle que l'estimation de la fiche)."""
        return estimate_seconds(n, bisect_right(self.trims, n), bisect_right(self.changes, n))

    def bounds(self) -> tuple[float, float, float, float]:
        if not self.positions:
            return (0.0, 0.0, 0.0, 0.0)
        xs, ys = zip(*self.positions)
        return (min(xs), min(ys), max(xs), max(ys))


def build(pattern: EmbPattern) -> Simulation:
    """Découpe un motif (typiquement `flatten(page)`) ; mêmes coupures de tracé que `document.color_runs`."""
    th = pattern.threadlist

    def rgb_of(b: int) -> int:
        return int(th[b].color) & 0xFFFFFF if b < len(th) else GRAY

    runs, blocks, positions, trims, changes = [], [], [], [], []
    run: Run | None = None
    pending: Point | None = None
    b, start = 0, 0

    def close() -> None:
        nonlocal run
        if run is not None and len(run.pts) > 1:
            runs.append(run)
        run = None

    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.END:
            break
        if c == pe.STITCH:
            if run is None:
                run = Run(rgb_of(b))
                if pending:
                    run.pts.append(pending)
                    run.cum.append(len(positions))
            pending = None
            positions.append((x, y))
            run.pts.append((x, y))
            run.cum.append(len(positions))
        elif c in (pe.JUMP, pe.TRIM, pe.COLOR_CHANGE):
            close()
            pending = (x, y) if c == pe.JUMP else None
            if c == pe.TRIM:
                trims.append(len(positions))
            elif c == pe.COLOR_CHANGE:
                if len(positions) > start:
                    blocks.append(Block(rgb_of(b), start, len(positions)))
                changes.append(len(positions))
                b, start = b + 1, len(positions)
    close()
    if len(positions) > start:
        blocks.append(Block(rgb_of(b), start, len(positions)))
    return Simulation(runs, blocks, positions, trims, changes)


def jump_lines(pattern: EmbPattern) -> list[tuple[int, Point, Point]]:
    """Segments de saut (rgb du bloc, départ, arrivée) pour l'affichage des sauts."""
    th, out = pattern.threadlist, []
    b, last = 0, None
    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.COLOR_CHANGE:
            b += 1
        elif c in (pe.STITCH, pe.JUMP):
            if c == pe.JUMP and last is not None and (x, y) != last:
                out.append((int(th[b].color) & 0xFFFFFF if b < len(th) else GRAY, last, (x, y)))
            last = (x, y)
    return out


STITCHES_PER_SECOND = SPEED_SPM / 60        # vitesse ×1 : celle de la machine
