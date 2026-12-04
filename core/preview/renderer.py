"""Rendu d'un `Design` en image PNG (Pillow) : fond transparent, anti-crénelage, trait façon fil."""
from __future__ import annotations

import colorsys
import math

from PIL import Image, ImageDraw

from core.formats.design import Design

RENDER_VERSION = 1
SUPERSAMPLE = 3
MAX_SEGMENTS = 120_000          # au-delà : décimation des points


def _shade(rgb: int, factor: float) -> tuple[int, int, int]:
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    r2, g2, b2 = colorsys.hsv_to_rgb(h, s, max(0.0, min(1.0, v * factor)))
    return round(r2 * 255), round(g2 * 255), round(b2 * 255)


def render_design(design: Design, colors: list[int], size: int = 256, padding: int = 6) -> Image.Image | None:
    """Image RGBA `size` px au plus grand côté (fond transparent) ; None si rien à dessiner.

    `colors` : couleur 0xRRGGBB par index de bloc ; au-delà, la dernière est répétée.
    """
    if design.bounds is None or size < 8:
        return None
    x0, y0, x1, y1 = design.bounds
    w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
    inner = max(size - 2 * padding, 4)
    scale = inner / max(w, h)
    out_w = max(2, round(w * scale) + 2 * padding)
    out_h = max(2, round(h * scale) + 2 * padding)
    s = SUPERSAMPLE
    big = Image.new("RGBA", (out_w * s, out_h * s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(big)
    total = sum(len(r) for b in design.blocks for r in b.runs)
    step = max(1, math.ceil(total / MAX_SEGMENTS))
    width = max(s, round(s * max(1.0, size / 160)))     # épaisseur du fil, proportionnelle à la taille
    k = scale * s

    def tx(p: tuple[float, float]) -> tuple[float, float]:
        return (padding * s + (p[0] - x0) * k, padding * s + (p[1] - y0) * k)

    for i, blk in enumerate(design.blocks):
        if blk.empty:
            continue
        rgb = colors[min(i, len(colors) - 1)] if colors else 0x808080
        edge = _shade(rgb, 0.55) + (255,)
        body = _shade(rgb, 1.0) + (255,)
        shine = _shade(rgb, 1.25) + (255,)
        for run in blk.runs:
            pts = run[::step]
            if pts[-1] != run[-1]:
                pts.append(run[-1])
            pts = [tx(p) for p in pts]
            for a, b in zip(pts, pts[1:]):
                draw.line([a, b], fill=edge, width=width + max(1, s // 2))
                draw.line([a, b], fill=body, width=width)
                if width >= 2 * s:
                    draw.line([a, b], fill=shine, width=max(1, width // 3))
    return big.resize((out_w, out_h), Image.LANCZOS)
