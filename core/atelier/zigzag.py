"""Moteur ZigZag (Apache-2.0, CLI Rust) pour la numérisation et le lettrage ; sans Qt.

`core.zigzag_bin` localise le binaire. Toute indisponibilité ou erreur lève ZigzagError : l'appelant retombe sur le moteur interne."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pyembroidery as pe
from pyembroidery import EmbPattern, EmbThread

from core.atelier.digitize.params import DigitizeParams, Pt
from core.formats.exp import exp_to_pattern


class ZigzagError(RuntimeError):
    pass


def _binary() -> Path | None:
    try:
        from core import zigzag_bin
    except ImportError:
        return None
    return zigzag_bin.binary()


def available() -> bool:
    return _binary() is not None


def settings(p: DigitizeParams) -> str:
    """Réglages par défaut des objets (syntaxe `--set` : s espacement, l longueur, pc compensation, ul sous-couche, a angle)."""
    return (f"s={p.density_mm:g} l={p.stitch_mm:g} pc={p.pull_comp_mm:g} "
            f"ul={'center' if p.underlay else 'none'} a={p.fill_angle:g}")


def shapes_svg(shapes: list[tuple[int, list[list[Pt]]]], outline: bool) -> str:
    """SVG en mm (viewBox = boîte englobante) : un <path> pair-impair par forme, dans l'ordre donné."""
    xs = [x for _, rr in shapes for r in rr for x, _ in r]
    ys = [y for _, rr in shapes for r in rr for _, y in r]
    x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
           f'viewBox="{x0:.3f} {y0:.3f} {w:.3f} {h:.3f}">']
    for rgb, rings in shapes:
        d = " ".join("M" + " L".join(f"{x:.3f} {y:.3f}" for x, y in r) + " Z" for r in rings)
        col = f"#{rgb & 0xFFFFFF:06x}"
        stroke = f' stroke="{col}" stroke-width="0.3"' if outline else ""
        out.append(f'<path d={quoteattr(d)} fill="{col}" fill-rule="evenodd"{stroke}/>')
    return "\n".join(out + ["</svg>"])


def convert(input_path: str | Path, params: DigitizeParams, *, extra: list[str] | None = None,
            timeout: float = 60) -> EmbPattern:
    """Fichier SVG/image -> motif centré (0,1 mm), couleurs lues dans le compte rendu du CLI ; ZigzagError sinon."""
    exe = _binary()
    if exe is None:
        raise ZigzagError("zigzag indisponible")
    with tempfile.TemporaryDirectory(prefix="zz_") as tmp:
        out = Path(tmp) / "out.exp"
        cmd = [str(exe), "convert", str(input_path), "-o", str(out), "--set", settings(params), *(extra or [])]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ZigzagError(str(e)) from e
        if r.returncode != 0 or not out.is_file():
            raise ZigzagError((r.stderr or r.stdout).strip() or f"code {r.returncode}")
        pat = exp_to_pattern(out.read_bytes())
    colors = [int(m, 16) for m in re.findall(r"color \d+: #([0-9a-fA-F]{6})", r.stderr + r.stdout)]
    blocks = 1 + sum(1 for s in pat.stitches if s[2] & pe.COMMAND_MASK == pe.COLOR_CHANGE)
    if not any(s[2] & pe.COMMAND_MASK == pe.STITCH for s in pat.stitches) or len(colors) != blocks:
        raise ZigzagError("sortie inexploitable")
    for c in colors:
        t = EmbThread()
        t.color = c
        pat.add_thread(t)
    return pat


def shapes_to_pattern(shapes: list[tuple[int, list[list[Pt]]]], params: DigitizeParams, *, timeout: float = 60) -> EmbPattern:
    with tempfile.TemporaryDirectory(prefix="zz_") as tmp:
        svg = Path(tmp) / "in.svg"
        svg.write_text(shapes_svg(shapes, params.outline), encoding="utf-8")
        return convert(svg, params, timeout=timeout)
