"""Modèle de l'Atelier (sans Qt) : objets de broderie, pages, aplatissement, métriques. Unité : 0,1 mm, Y vers le bas."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace

import pyembroidery as pe
from pyembroidery import EmbMatrix, EmbPattern, EmbThread

GRAY = 0x808080


def _pos(pattern: EmbPattern) -> list[tuple[float, float]]:
    """Positions des points cousus."""
    return [(s[0], s[1]) for s in pattern.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]


def _copy(pat: EmbPattern) -> EmbPattern:
    """Copie indépendante (EmbPattern.copy partage les listes de points)."""
    out = EmbPattern()
    out.stitches = [list(s) for s in pat.stitches]
    for t in pat.threadlist:
        n = EmbThread()
        n.color = t.color
        out.threadlist.append(n)
    return out


@dataclass
class StitchObject:
    pattern: EmbPattern          # points tels que chargés, centrés sur l'origine
    name: str
    visible: bool = True
    locked: bool = False
    dx: float = 0.0              # translation, 0,1 mm
    dy: float = 0.0
    angle: float = 0.0           # degrés, autour du centre propre (origine de `pattern`)
    mirror_x: bool = False       # miroir horizontal
    mirror_y: bool = False
    source: object | None = None  # VectorSource ou LetteringSource, conservé tel quel
    scale: float = 1.0           # facteur cumulé de mise à l'échelle (core.atelier.scale)
    base: EmbPattern | None = None  # points avant toute mise à l'échelle d'un fichier de points

    def transformed(self) -> EmbPattern:
        """Nouveau motif : miroir, rotation, translation (le motif d'origine n'est jamais modifié)."""
        pat = _copy(self.pattern)
        m = EmbMatrix()
        m.post_scale(-1.0 if self.mirror_x else 1.0, -1.0 if self.mirror_y else 1.0)
        if self.angle:
            m.post_rotate(self.angle)
        m.post_translate(self.dx, self.dy)
        pat.transform(m)
        return pat

    def bounds(self) -> tuple[float, float, float, float]:
        pts = _pos(self.transformed())
        if not pts:
            return (0.0, 0.0, 0.0, 0.0)
        xs, ys = zip(*pts)
        return (min(xs), min(ys), max(xs), max(ys))

    def clone(self) -> "StitchObject":
        """Copie profonde (copier/coller)."""
        return replace(self, pattern=_copy(self.pattern), source=copy.deepcopy(self.source),
                       base=_copy(self.base) if self.base is not None else None)


def color_runs(pattern: EmbPattern) -> list[tuple[int, list[list[tuple[float, float]]]]]:
    """Par bloc de couleur : (rgb, tracés continus) ; coupure sur saut, coupe et changement de couleur."""
    threads = pattern.threadlist
    blocks: list[list[list[tuple[float, float]]]] = [[]]
    run: list[tuple[float, float]] = []
    pending: tuple[float, float] | None = None      # arrivée d'un saut : début du tracé suivant

    def close() -> None:
        nonlocal run
        if len(run) > 1:
            blocks[-1].append(run)
        run = []

    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.STITCH:
            if not run and pending:
                run.append(pending)
            pending = None
            run.append((x, y))
        elif c in (pe.JUMP, pe.TRIM, pe.COLOR_CHANGE):
            close()
            pending = (x, y) if c == pe.JUMP else None
            if c == pe.COLOR_CHANGE:
                blocks.append([])
    close()
    return [(int(threads[i].color) & 0xFFFFFF if i < len(threads) else GRAY, b) for i, b in enumerate(blocks)]


def set_thread(obj: StitchObject, block: int, rgb: int) -> None:
    """Change la couleur du bloc `block` (crée les fils manquants, gris par défaut)."""
    tl = obj.pattern.threadlist
    while len(tl) <= block:
        t = EmbThread()
        t.color = GRAY
        tl.append(t)
    tl[block].color = rgb & 0xFFFFFF


@dataclass
class Page:
    name: str
    objects: list[StitchObject] = field(default_factory=list)


@dataclass
class AtelierDoc:
    title: str
    pages: list[Page]            # jamais vide
    hoop_mm: tuple[float, float] = (200.0, 200.0)
    path: str | None = None      # fichier d'origine (jamais écrasé par l'export)
    dirty: bool = False
    current: int = 0

    @property
    def page(self) -> Page:
        return self.pages[self.current]

    def add_page(self) -> Page:
        p = Page(f"Page {len(self.pages) + 1}")
        self.pages.append(p)
        self.current, self.dirty = len(self.pages) - 1, True
        return p

    def remove_page(self, i: int) -> None:
        if len(self.pages) <= 1 or not 0 <= i < len(self.pages):
            return
        del self.pages[i]
        self.current = min(self.current - (i < self.current), len(self.pages) - 1)
        self.dirty = True

    def is_empty(self) -> bool:
        return not any(p.objects for p in self.pages)


def new_doc(title: str) -> AtelierDoc:
    return AtelierDoc(title, [Page("Page 1")])


def flatten(page: Page) -> EmbPattern:
    """Objets visibles dans l'ordre de couture, transformés ; coupe + saut entre objets, changement de couleur si le fil diffère."""
    out = EmbPattern()
    last: int | None = None                     # couleur du dernier fil
    for obj in page.objects:
        if not obj.visible:
            continue
        pat = obj.transformed()
        cols = [c for c, _ in color_runs(pat)]
        if not _pos(pat):
            continue
        b = 0
        started = False
        for x, y, cmd in pat.stitches:
            c = cmd & pe.COMMAND_MASK
            if c == pe.END:
                break
            if c == pe.COLOR_CHANGE:
                b += 1
                started = False
                continue
            if not started and c in (pe.STITCH, pe.JUMP):
                started = True
                rgb = cols[b]
                if last is not None and b == 0:
                    out.add_command(pe.TRIM)            # entre deux objets
                if last is None or b or rgb != last:
                    if last is not None:
                        out.add_command(pe.COLOR_CHANGE)
                    t = EmbThread()
                    t.color = rgb
                    out.add_thread(t)
                if last is not None and b == 0 and c == pe.STITCH:
                    out.add_stitch_absolute(pe.JUMP, x, y)
                last = rgb
            out.add_stitch_absolute(c, x, y)
    out.add_command(pe.END)
    return out


def metrics(page: Page) -> dict:
    pat = flatten(page)
    pts = _pos(pat)
    b = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)) if pts else (0.0, 0.0, 0.0, 0.0)
    colors = len(pat.threadlist) if pts else 0
    return {"stitches": len(pts), "colors": colors, "color_changes": max(colors - 1, 0),
            "trims": sum(1 for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.TRIM),
            "width_mm": (b[2] - b[0]) / 10, "height_mm": (b[3] - b[1]) / 10, "bounds": b}


def fits(page: Page, hoop_mm: tuple[float, float]) -> bool:
    hw, hh = hoop_mm[0] * 5, hoop_mm[1] * 5      # demi-cadre en 0,1 mm
    for o in page.objects:
        if o.visible and _pos(o.pattern):
            x0, y0, x1, y1 = o.bounds()
            if x0 < -hw or x1 > hw or y0 < -hh or y1 > hh:
                return False
    return True
