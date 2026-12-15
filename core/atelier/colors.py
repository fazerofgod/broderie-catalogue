"""Regroupement prudent des couleurs (sans Qt) : seuls les blocs ADJACENTS de même fil sont fusionnés, l'ordre de couture ne change jamais."""
from __future__ import annotations

import pyembroidery as pe
from pyembroidery import EmbThread

from core.atelier.document import GRAY, Page, StitchObject, color_runs, metrics


def color_changes(page: Page) -> int:
    """Changements de couleur de la page aplatie (deux objets voisins de même fil n'en coûtent aucun)."""
    return metrics(page)["color_changes"]


def merge_blocks(obj: StitchObject) -> int:
    """Supprime les changements de couleur entre deux blocs voisins de même fil ; renvoie le nombre supprimé.
    `base` (points avant mise à l'échelle) suit, pour que la structure des blocs reste la même."""
    if obj.base is not None:
        _merge(obj.base)
    return _merge(obj.pattern)


def _merge(pat) -> int:
    cols = [c for c, _ in color_runs(pat)]
    drop = {i for i in range(1, len(cols)) if cols[i] == cols[i - 1]}      # blocs fondus dans le précédent
    if not drop:
        return 0
    tl = pat.threadlist
    pat.threadlist = [tl[i] if i < len(tl) else _gray() for i in range(len(cols)) if i not in drop]
    stitches, b = [], 0
    for s in pat.stitches:
        if s[2] & pe.COMMAND_MASK == pe.COLOR_CHANGE:
            b += 1
            if b in drop:
                continue
        stitches.append(s)
    pat.stitches = stitches
    return len(drop)


def _gray() -> EmbThread:
    t = EmbThread()
    t.color = GRAY
    return t


def regroup(page: Page) -> tuple[int, int]:
    """Fusionne les blocs voisins de même fil dans chaque objet non verrouillé ; renvoie (changements avant, après) sur la page aplatie."""
    before = color_changes(page)
    for obj in page.objects:
        if not obj.locked:
            merge_blocks(obj)
    return before, color_changes(page)
