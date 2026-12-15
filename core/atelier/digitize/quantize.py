"""Quantification des couleurs et nettoyage des petites taches."""
from __future__ import annotations

import numpy as np
from PIL import Image

from core.atelier.digitize.params import DigitizeParams

MAX_SIDE = 800


def _components(lab: np.ndarray) -> np.ndarray:
    """Composantes 4-connexes de même étiquette (union-find sur des segments de lignes)."""
    h, w = lab.shape
    rows, starts, ends = [], [], []
    for y in range(h):
        cut = np.flatnonzero(lab[y, 1:] != lab[y, :-1]) + 1
        s = np.concatenate(([0], cut))
        starts.append(s)
        ends.append(np.concatenate((cut, [w])))
        rows.append(np.full(len(s), y))
    row, st, en = np.concatenate(rows), np.concatenate(starts), np.concatenate(ends)
    val = lab[row, st]
    parent = list(range(len(row)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(row, np.arange(h + 1))
    for y in range(h - 1):
        a, b = first[y], first[y + 1]
        i, j, jend = a, b, first[y + 2]
        while i < b and j < jend:
            if val[i] == val[j] and st[i] < en[j] and st[j] < en[i]:
                parent[find(i)] = find(j)
            if en[i] <= en[j]:
                i += 1
            else:
                j += 1
    roots = np.fromiter((find(i) for i in range(len(row))), dtype=np.int64, count=len(row))
    _, comp = np.unique(roots, return_inverse=True)
    return np.repeat(comp, en - st).reshape(h, w)


def _despeckle(lab: np.ndarray, min_px: float) -> np.ndarray:
    """Fusionne les composantes < min_px dans l'étiquette voisine la plus fréquente."""
    comp = _components(lab)
    n = int(comp.max()) + 1
    area = np.bincount(comp.ravel(), minlength=n)
    clab = np.zeros(n, dtype=lab.dtype)
    clab[comp.ravel()] = lab.ravel()
    small = (area < min_px) & (clab >= 0)
    if not small.any():
        return lab
    pairs = []
    for a, b in ((comp[:, :-1], comp[:, 1:]), (comp[:-1], comp[1:])):
        d = a != b
        pairs += [(a[d], b[d]), (b[d], a[d])]
    src = np.concatenate([p[0] for p in pairs])
    dst = np.concatenate([p[1] for p in pairs])
    keep = small[src]
    src, nl = src[keep], clab[dst[keep]].astype(np.int64) + 1      # +1 : le -1 devient 0
    key, cnt = np.unique(src * 64 + nl, return_counts=True)
    order = np.lexsort((-cnt, key // 64))                           # par composante, plus fréquent d'abord
    key = key[order]
    comp_of, first = np.unique(key // 64, return_index=True)
    new = clab.copy()
    new[comp_of] = (key[first] % 64) - 1
    return new[comp]


def quantize(img: Image.Image, params: DigitizeParams) -> tuple[np.ndarray, list[int], float]:
    """(étiquettes h×w, palette rgb triée par surface décroissante, mm/pixel) ; -1 = ignoré."""
    im = img.convert("RGBA")
    if max(im.size) > MAX_SIDE:
        k = MAX_SIDE / max(im.size)
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.BOX)
    w, h = im.size
    rgba = np.asarray(im)
    transparent = rgba[:, :, 3] < 128
    white = Image.new("RGBA", im.size, (255, 255, 255, 255))
    rgb_im = Image.alpha_composite(white, im).convert("RGB")
    rgb = np.asarray(rgb_im)
    n = min(16, max(2, int(params.colors)))
    lab = np.asarray(rgb_im.quantize(n, Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)).astype(np.int32)
    lab[transparent] = -1
    if params.ignore_background:
        border = np.concatenate((lab[0], lab[-1], lab[:, 0], lab[:, -1]))
        border = border[border >= 0]
        if border.size:
            lab[lab == np.bincount(border).argmax()] = -1
    mmpp = params.width_mm / w
    lab = _despeckle(lab, params.min_area_mm2 / (mmpp * mmpp))
    used = np.unique(lab[lab >= 0])
    counts = np.array([(lab == u).sum() for u in used])
    order = used[np.argsort(-counts, kind="stable")]
    out = np.full_like(lab, -1)
    palette: list[int] = []
    for i, u in enumerate(order):
        m = lab == u
        out[m] = i
        r, g, b = (int(round(rgb[:, :, c][m].mean())) for c in range(3))
        palette.append(r << 16 | g << 8 | b)
    return out, palette, mmpp
