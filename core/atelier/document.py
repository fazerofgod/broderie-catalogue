"""Modèle de l'Atelier (sans Qt) : objets de broderie, pages, aplatissement, métriques. Unité : 0,1 mm, Y vers le bas."""
from __future__ import annotations

import copy
import weakref
from dataclasses import dataclass, field, replace

import pyembroidery as pe
from pyembroidery import EmbMatrix, EmbPattern, EmbThread

GRAY = 0x808080


def _pos(pattern: EmbPattern) -> list[tuple[float, float]]:
    """Positions des points cousus."""
    return [(s[0], s[1]) for s in pattern.stitches if s[2] & pe.COMMAND_MASK == pe.STITCH]


def _copy(pat: EmbPattern, share: bool = False) -> EmbPattern:
    """Copie indépendante (EmbPattern.copy partage les listes de points). `share` : la liste des points est partagée, seuls les
    fils sont copiés ; l'appelant ne modifie alors plus jamais cette liste sur place (copier-sur-écriture, voir l'éditeur de points)."""
    out = EmbPattern()
    out.stitches = pat.stitches if share else [list(s) for s in pat.stitches]
    for t in pat.threadlist:
        n = EmbThread()
        n.color = t.color
        out.threadlist.append(n)
    return out


@dataclass(eq=False)               # égalité par identité : `in`, `index` et `remove` visent l'objet lui-même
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
    trim_after: bool = True      # couper le fil avant l'objet suivant
    stop_after: bool = False     # arrêt machine (STOP) après l'objet

    def transformed(self, translate: bool = True) -> EmbPattern:
        """Nouveau motif : miroir, rotation, translation (le motif d'origine n'est jamais modifié) ; `translate` faux : sans translation."""
        pat = _copy(self.pattern)
        pat.transform(self.matrix(translate))
        return pat

    def matrix(self, translate: bool = True) -> EmbMatrix:
        m = EmbMatrix()      # post_* multiplie à droite : la dernière opération déclarée s'applique en premier
        if translate:
            m.post_translate(self.dx, self.dy)
        if self.angle:
            m.post_rotate(self.angle)
        m.post_scale(-1.0 if self.mirror_x else 1.0, -1.0 if self.mirror_y else 1.0)
        return m

    def bounds(self) -> tuple[float, float, float, float]:
        pts = _pos(self.transformed())
        if not pts:
            return (0.0, 0.0, 0.0, 0.0)
        xs, ys = zip(*pts)
        return (min(xs), min(ys), max(xs), max(ys))

    def clone(self, share: bool = False) -> "StitchObject":
        """Copie profonde (copier/coller). `share` (historique) : les listes de points sont partagées, pas recopiées."""
        return replace(self, pattern=_copy(self.pattern, share), source=copy.deepcopy(self.source),
                       base=_copy(self.base, share) if self.base is not None else None)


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
class DocSettings:
    """Réglages du document transmis à ZigZag et à l'ordre de couture."""
    fabric: str = "standard"
    hat: bool = False            # ordre casquette : centre vers l'extérieur, de bas en haut
    overlaps: bool = True        # supprimer les points cachés sous les objets du dessus
    connect_mm: float = 0.0      # saute sans couper le fil les écarts jusqu'à cette longueur (0 = toujours couper)
    cloth: int | None = None     # couleur du tissu (aperçu) ; None = défaut
    min_stitch_mm: float | None = None  # ZigZag --min-stitch (0,1 à 1) ; None = défaut du moteur
    over_sewn: bool = False      # ZigZag --over-sewn : coudre par-dessus le remplissage existant


@dataclass
class AtelierDoc:
    title: str
    pages: list[Page]            # jamais vide
    hoop_mm: tuple[float, float] = (200.0, 200.0)
    path: str | None = None      # fichier d'origine (jamais écrasé par l'export)
    dirty: bool = False
    current: int = 0
    settings: DocSettings = field(default_factory=DocSettings)
    origin: dict | None = None   # fiche NAS (explore_nas.entry) : l'original est en cache, on n'enregistre que dans la bibliothèque
    substitute_colors: bool = False  # fichier sans palette (EXP, DST) ouvert sans couleurs du catalogue : fils inventés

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


def flatten(page: Page, hat: bool = False, opts: dict | None = None) -> EmbPattern:
    """Objets visibles dans l'ordre de couture (ordre casquette si `hat`), transformés ; coupe + saut entre objets, changement de couleur si le fil diffère.
    `opts` (réglages du document, export) : une page entièrement vectorielle est brodée en un seul appel ZigZag (zigzag.convert_page)."""
    from core.atelier import zigzag
    from core.atelier.transform import cap_order
    if opts is not None and not hat:
        try:
            if (pat := zigzag.convert_page(page.objects, opts)) is not None:
                return pat
        except zigzag.ZigzagError:
            pass
    # shortcut: page mixte (fichier de points + vecteurs) = appel par objet, à lever quand l'ordre mixte sera géré
    out = EmbPattern()
    last: int | None = None                     # couleur du dernier fil
    prev: StitchObject | None = None            # dernier objet cousu
    for obj in (cap_order(page.objects) if hat else page.objects):
        if not obj.visible:
            continue
        pat = obj.transformed()
        if not any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in pat.stitches):      # (sortie anticipée : pas de liste complète)
            continue
        tl = pat.threadlist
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
                rgb = int(tl[b].color) & 0xFFFFFF if b < len(tl) else GRAY       # même couleur que color_runs, sans reparcourir les points
                if last is not None and b == 0 and (prev is None or prev.trim_after):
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
        prev = obj
        if obj.stop_after:
            out.add_command(pe.STOP)
    out.add_command(pe.END)
    return out


PILE_MM = 12.0       # fil cousu par cellule de 1 mm² au-delà duquel ça s'accumule : « jaune » de la Density Map ZigZag (cellule déduite, à calibrer)


def _thread_samples(pat, cell_mm: float):
    """(cx, cy, w) : cellule de chaque échantillon de fil cousu (pas de 0,1 mm) et sa longueur en mm ; None sans segment cousu.
    Coordonnées des points en 0,1 mm ; les sauts et coupes ne comptent pas."""
    import numpy as np
    if not pat.stitches:
        return None
    a = np.asarray(pat.stitches, dtype=float).reshape(-1, 3)
    cmd = a[:, 2].astype(np.int64) & pe.COMMAND_MASK
    # segment i-1 → i : point cousu précédé d'un point cousu ou d'un saut (la coupe, le changement de couleur… rompent la chaîne)
    seg = np.flatnonzero((cmd[1:] == pe.STITCH) & ((cmd[:-1] == pe.STITCH) | (cmd[:-1] == pe.JUMP))) + 1
    if not len(seg):
        return None
    x0, y0, x1, y1 = a[seg - 1, 0], a[seg - 1, 1], a[seg, 0], a[seg, 1]
    ln = np.hypot(x1 - x0, y1 - y0)
    n = np.maximum((ln / 1.0).astype(np.int64), 1)                    # pas d'échantillonnage 0,1 mm
    rep = np.repeat(np.arange(len(seg)), n)
    t = (np.arange(len(rep)) - (np.cumsum(n) - n)[rep] + 0.5) / n[rep]
    cx = np.floor((x0[rep] + (x1 - x0)[rep] * t) / 10 / cell_mm).astype(np.int64)
    cy = np.floor((y0[rep] + (y1 - y0)[rep] * t) / 10 / cell_mm).astype(np.int64)
    return cx, cy, (ln / 10 / n)[rep]


def thread_pileup(obj, cell_mm: float = 1.0, limit_mm: float = PILE_MM) -> float:
    """Surface (mm²) où le fil cousu dépasse `limit_mm` de fil par cellule. `obj` : StitchObject (transformé) ou EmbPattern."""
    import numpy as np
    pat = obj.transformed() if isinstance(obj, StitchObject) else obj
    if (smp := _thread_samples(pat, cell_mm)) is None:
        return 0.0
    cx, cy, w = smp
    cy = cy - cy.min()
    key = (cx - cx.min()) * (cy.max() + 1) + cy
    if int(key.max()) < 4_000_000:                   # grille dense : bincount direct, bien plus rapide que np.unique (tri)
        grid = np.bincount(key, weights=w)
    else:
        _u, inv = np.unique(key, return_inverse=True)
        grid = np.bincount(inv.ravel(), weights=w)                  # somme dans l'ordre des échantillons, comme la boucle d'origine
    return int((grid > limit_mm).sum()) * cell_mm ** 2


def thread_density(pats, cell_mm: float = 1.0):
    """Carte de densité de plusieurs motifs (déjà transformés) : (grille[y, x] de fil cousu en mm par cellule, x0, y0) où
    (x0, y0) est l'indice de la première cellule (cellule i -> i × cell_mm mm) ; None sans point cousu ou si la grille est démesurée."""
    import numpy as np
    smp = [s for p in pats if (s := _thread_samples(p, cell_mm)) is not None]
    if not smp:
        return None
    cx, cy, w = (np.concatenate(v) for v in zip(*smp))
    x0, y0 = int(cx.min()), int(cy.min())
    nx, ny = int(cx.max()) - x0 + 1, int(cy.max()) - y0 + 1
    if nx * ny > 4_000_000:          # shortcut: point égaré très loin du cadre = pas de carte, à lever avec une grille creuse
        return None
    grid = np.bincount((cy - y0) * nx + (cx - x0), weights=w, minlength=nx * ny).reshape(ny, nx)
    return grid, x0, y0


_PILE: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def cached_pileup(obj: StitchObject, fn=thread_pileup) -> float:
    """`thread_pileup` mémorisé par objet, recalculé seulement si les points, l'échelle, la rotation, le miroir ou `fn` changent (partagé
    par les panneaux). shortcut: la translation n'est pas dans la clé (elle ne décale la grille que de moins d'une cellule), à lever si on veut l'exactitude."""
    key = (obj.pattern.stitches, len(obj.pattern.stitches), obj.angle, obj.mirror_x, obj.mirror_y, obj.scale)
    hit = _PILE.get(obj)
    if hit is None or hit[0] is not key[0] or hit[1] != key[1:] or hit[2] is not fn:
        hit = _PILE[obj] = (key[0], key[1:], fn, fn(obj))
    return hit[3]


def adopt_pileup(src: StitchObject, dst: StitchObject) -> None:
    """`dst` adopte les points de `src` (recalcul en arrière-plan) : la densité déjà calculée pour `src` lui est transmise."""
    if (hit := _PILE.get(src)) is not None:
        _PILE[dst] = hit


_SUMMARY: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _summary(obj: StitchObject) -> tuple | None:
    """Contribution d'un objet aux métriques de la page, hors translation : (points, coupes, boîte, [(bloc, rgb)] des blocs démarrés) ;
    None si `flatten` saute l'objet. Mémorisée par objet : clé = liste de points (identité + longueur), fils, angle, miroirs ; un déplacement
    ne la recalcule pas. Même règles que `flatten` (un test compare les deux)."""
    pat = obj.pattern
    key = (len(pat.stitches), tuple(int(t.color) for t in pat.threadlist), obj.angle, obj.mirror_x, obj.mirror_y)
    hit = _SUMMARY.get(obj)
    if hit is not None and hit[0] is pat.stitches and hit[1] == key:
        return hit[2]
    import numpy as np
    a = np.asarray(pat.stitches, dtype=float).reshape(-1, 3)
    cmd = a[:, 2].astype(np.int64) & pe.COMMAND_MASK
    res = None
    if (cmd == pe.STITCH).any():
        end = np.flatnonzero(cmd == pe.END)
        a, cmd = (a[:end[0]], cmd[:end[0]]) if len(end) else (a, cmd)
        sel = cmd == pe.STITCH
        m = obj.matrix(False).m
        xs = a[sel, 0] * m[0] + a[sel, 1] * m[3] + m[6]
        ys = a[sel, 0] * m[1] + a[sel, 1] * m[4] + m[7]
        box = (xs.min(), ys.min(), xs.max(), ys.max()) if len(xs) else None
        block = np.cumsum(cmd == pe.COLOR_CHANGE)
        tl = pat.threadlist
        started = [(int(b), int(tl[b].color) & 0xFFFFFF if b < len(tl) else GRAY) for b in np.unique(block[sel | (cmd == pe.JUMP)])]
        res = (int(sel.sum()), int((cmd == pe.TRIM).sum()), box, started)
    _SUMMARY[obj] = (pat.stitches, key, res)
    return res


def metrics(page: Page, hat: bool = False) -> dict:
    """Totaux de la page telle que `flatten` la coudrait, sans l'aplatir : somme des contributions mémorisées de chaque objet visible."""
    from core.atelier.transform import cap_order
    n = trims = colors = 0
    box: list[float] | None = None
    last: int | None = None                      # couleur du dernier fil
    prev: StitchObject | None = None             # dernier objet cousu
    for obj in (cap_order(page.objects) if hat else page.objects):
        s = _summary(obj) if obj.visible else None
        if s is None:
            continue
        n, trims = n + s[0], trims + s[1]
        if s[2] is not None:
            b = (s[2][0] + obj.dx, s[2][1] + obj.dy, s[2][2] + obj.dx, s[2][3] + obj.dy)
            box = list(b) if box is None else [min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3])]
        for i, (blk, rgb) in enumerate(s[3]):
            if i == 0 and last is not None and blk == 0 and prev.trim_after:      # coupe entre deux objets
                trims += 1
            colors += last is None or blk > 0 or rgb != last
            last = rgb
        prev = obj
    b = tuple(float(v) for v in box) if n and box else (0.0, 0.0, 0.0, 0.0)
    colors = colors if n else 0
    return {"stitches": n, "colors": colors, "color_changes": max(colors - 1, 0), "trims": trims,
            "width_mm": (b[2] - b[0]) / 10, "height_mm": (b[3] - b[1]) / 10, "bounds": b}


def fits(page: Page, hoop_mm: tuple[float, float]) -> bool:
    hw, hh = hoop_mm[0] * 5, hoop_mm[1] * 5      # demi-cadre en 0,1 mm
    for o in page.objects:
        if o.visible and _pos(o.pattern):
            x0, y0, x1, y1 = o.bounds()
            if x0 < -hw or x1 > hw or y0 < -hh or y1 > hh:
                return False
    return True
