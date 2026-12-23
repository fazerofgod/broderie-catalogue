"""Moteur ZigZag (Apache-2.0, CLI Rust) pour la numérisation et le lettrage ; sans Qt.

`core.zigzag_bin` localise le binaire. Toute indisponibilité ou erreur lève ZigzagError : l'appelant retombe sur le moteur interne."""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pyembroidery as pe
from pyembroidery import EmbMatrix, EmbPattern, EmbThread

from core.atelier.digitize.bezier import flatten
from core.atelier.digitize.params import KIND_PARAMS, DigitizeParams, LetteringSource, OpenRing, PathSource, Pt, VectorSource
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
    """Réglages par défaut des objets (syntaxe `--set` : s espacement, l longueur, pc compensation, ul sous-couche, a angle) ;
    seul le remplissage les reçoit, les autres types gardent leurs défauts ZigZag (affichés par KIND_PARAMS)."""
    if p.kind != "fill":
        return ""
    return (f"s={p.density_mm:g} l={p.stitch_mm:g} pc={p.pull_comp_mm:g} "
            f"ul={'center' if p.underlay else 'none'} a={p.fill_angle:g}")


def tokens(p: DigitizeParams) -> str:
    """Jetons ZigZag d'un objet (type puis réglages modifiés), à placer dans l'id de l'élément SVG ; « » pour le remplissage par défaut."""
    stitch = p.stitch
    if p.kind == "motif":           # sans motif, ZigZag coud un remplissage plein : le motif affiché par défaut est donc toujours écrit
        stitch = {"motif": KIND_PARAMS["motif"][0].default} | stitch
    parts = [] if p.kind == "fill" and not stitch else [p.kind]
    parts += [f"{k}={v:g}" if isinstance(v, (int, float)) else f"{k}={v}" for k, v in stitch.items()]
    return " ".join(parts)


def shapes_svg(shapes: list[tuple[int, list[list[Pt]]]], outline: bool, tok: str = "", connect_mm: float = 0.0) -> str:
    """SVG en mm (viewBox = boîte englobante) : un <path> pair-impair par forme, dans l'ordre donné ; `tok` = id ZigZag de chaque forme."""
    return page_svg([(shapes, outline, tok)], connect_mm)


def page_svg(groups: list[tuple[list[tuple[int, list[list[Pt]]]], bool, str]], connect_mm: float = 0.0) -> str:
    """Comme shapes_svg pour plusieurs objets : `groups` = (formes, contour, id ZigZag), dans l'ordre de couture."""
    xs = [x for g, _, _ in groups for _, rr in g for r in rr for x, _ in r]
    ys = [y for g, _, _ in groups for _, rr in g for r in rr for _, y in r]
    x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.3f}mm" height="{h:.3f}mm" '
           f'viewBox="{x0:.3f} {y0:.3f} {w:.3f} {h:.3f}"'
           + (f' data-zigzag="connect={connect_mm:g}"' if connect_mm > 0 else "") + ">"]
    for shapes, outline, tok in groups:
        ident = f" id={quoteattr(tok)}" if tok else ""
        for rgb, rings in shapes:
            d = " ".join("M" + " L".join(f"{x:.3f} {y:.3f}" for x, y in r) + ("" if isinstance(r, OpenRing) else " Z") for r in rings)
            col = f"#{rgb & 0xFFFFFF:06x}"
            # le contour (trait) n'a de sens que pour le remplissage ; les autres types s'en passent
            stroke = f' stroke="{col}" stroke-width="0.3"' if outline and (not tok or tok.startswith("fill")) else ""
            out.append(f'<path{ident} d={quoteattr(d)} fill="{col}" fill-rule="evenodd"{stroke}/>')
    return "\n".join(out + ["</svg>"])


def convert(input_path: str | Path, params: DigitizeParams, *, extra: list[str] | None = None,
            fabric: str | None = None, hat: bool = False, keep_overlaps: bool = False,
            min_stitch_mm: float | None = None, over_sewn: bool = False, timeout: float = 60) -> EmbPattern:
    """Fichier SVG/image -> motif centré (0,1 mm), couleurs lues dans le compte rendu du CLI ; ZigzagError sinon."""
    exe = _binary()
    if exe is None:
        raise ZigzagError("zigzag indisponible")
    with tempfile.TemporaryDirectory(prefix="zz_") as tmp:
        out = Path(tmp) / "out.exp"
        cmd = [str(exe), "convert", str(input_path), "-o", str(out), *(["--set", settings(params)] if settings(params) else []),
               *(["--fabric", fabric] if fabric else []), *(["--hat"] if hat else []),
               *(["--keep-overlaps"] if keep_overlaps else []),
               *(["--min-stitch", f"{min_stitch_mm:g}"] if min_stitch_mm is not None else []),
               *(["--over-sewn"] if over_sewn else []), *(extra or [])]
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


def shapes_to_pattern(shapes: list[tuple[int, list[list[Pt]]]], params: DigitizeParams, *,
                      opts: dict | None = None, timeout: float = 60) -> EmbPattern:
    """`opts` : réglages du document (clés de DocSettings : fabric, hat, overlaps, connect_mm)."""
    o = opts or {}
    with tempfile.TemporaryDirectory(prefix="zz_") as tmp:
        svg = Path(tmp) / "in.svg"
        svg.write_text(shapes_svg(shapes, params.outline, tokens(params), o.get("connect_mm", 0.0)),
                       encoding="utf-8")
        return convert(svg, params, fabric=o.get("fabric"), hat=o.get("hat", False),
                       keep_overlaps=not o.get("overlaps", True),
                       min_stitch_mm=o.get("min_stitch_mm"), over_sewn=o.get("over_sewn", False), timeout=timeout)


def source_shapes(o) -> list[tuple[int, list[list[Pt]]]]:
    """Contours (mm, repère de la source) de la source d'un objet, fil courant par bloc (aussi utilisé par l'affichage « Formes »)."""
    s = o.source
    shapes = ([(r.rgb, [flatten(b) for b in r.beziers]) for r in s.regions] if isinstance(s, VectorSource)
              else [(s.rgb, s.rings())] if isinstance(s, PathSource)
              else [(s.rgb, [r for r in s.rings if len(r) >= 3])])
    runs = [i for i, (rgb, _) in enumerate(shapes) if i == 0 or rgb != shapes[i - 1][0]]       # un bloc par suite de même couleur
    threads = [t.color for t in o.pattern.threadlist]
    if len(threads) == len(runs):                              # couleurs choisies par l'utilisateur, par bloc
        shapes = [(threads[sum(1 for j in runs if j <= i) - 1], rr) for i, (_, rr) in enumerate(shapes)]
    return shapes


def display_shapes(o, translate: bool = True) -> list[tuple[int, list[list[Pt]], list[list[Pt]]]]:
    """Source de l'objet là où sont ses points (0,1 mm, miroir puis rotation puis translation) : (rgb, contours fermés, traits ouverts).
    Vide sans source (fichier de points)."""
    if not isinstance(o.source, (VectorSource, PathSource, LetteringSource)):
        return []
    shapes = source_shapes(o)
    pts = [q for _, rr in shapes for r in rr for q in r]
    if not pts:
        return []
    cx, cy = (min(x for x, _ in pts) + max(x for x, _ in pts)) / 2, (min(y for _, y in pts) + max(y for _, y in pts)) / 2
    m = o.matrix(translate)
    put = lambda r: [tuple(m.point_in_matrix_space((x - cx) * 10, (y - cy) * 10)) for x, y in r]     # noqa: E731
    return [(rgb, [put(r) for r in rr if not isinstance(r, OpenRing)], [put(r) for r in rr if isinstance(r, OpenRing)])
            for rgb, rr in shapes]


def _object_group(o) -> tuple[list[tuple[int, list[list[Pt]]]], bool, str] | None:
    """Formes d'un objet vectoriel ou lettrage à leur place sur la page (mm), fil courant par bloc, contour et id ZigZag complet
    (les réglages du remplissage, passés globalement par `convert`, sont ici propres à l'objet)."""
    p = o.source.params
    shapes = source_shapes(o)
    pts = [q for _, rr in shapes for r in rr for q in r]
    if not pts:                                                # objet sans forme : ignoré
        return None
    cx, cy = (min(x for x, _ in pts) + max(x for x, _ in pts)) / 2, (min(y for _, y in pts) + max(y for _, y in pts)) / 2
    placed = [(rgb, [type(r)((x - cx + o.dx / 10, y - cy + o.dy / 10) for x, y in r) for r in rr]) for rgb, rr in shapes]
    tok = tokens(p)
    if p.kind == "fill":                                       # défauts du remplissage + réglages modifiés (qui l'emportent)
        d = dict(t.split("=") for t in settings(p).split())
        d.update({k: f"{v:g}" if isinstance(v, (int, float)) else str(v) for k, v in p.stitch.items()})
        tok = "fill " + " ".join(f"{k}={v}" for k, v in d.items())
    return placed, p.outline, tok


def convert_page(objects: list, opts: dict | None = None, timeout: float = 60) -> EmbPattern | None:
    """Objets visibles d'une page en UN appel ZigZag (SVG à plusieurs formes dans l'ordre de couture : chevauchements et liaison
    des sauts gérés entre objets), aux coordonnées du document. None si le binaire manque ou si un objet n'est pas exprimable :
    fichier de points, rotation, miroir ou coupe/arrêt personnalisés (l'angle de remplissage tournerait avec la géométrie) ; l'appelant retombe sur l'appel par objet."""
    objs = [o for o in objects if o.visible]
    if not objs or not available() or any(
            not isinstance(o.source, (VectorSource, LetteringSource, PathSource)) or o.angle or o.mirror_x or o.mirror_y
            or not o.trim_after or o.stop_after for o in objs):
        return None
    o_ = opts or {}
    groups = [g for o in objs if (g := _object_group(o))]
    if not groups:
        return None
    xs = [x for g, _, _ in groups for _, rr in g for r in rr for x, _ in r]
    ys = [y for g, _, _ in groups for _, rr in g for r in rr for _, y in r]
    with tempfile.TemporaryDirectory(prefix="zz_") as tmp:
        svg = Path(tmp) / "page.svg"
        svg.write_text(page_svg(groups, o_.get("connect_mm", 0.0)), encoding="utf-8")
        # params « satin » : aucun réglage global --set (chaque objet porte les siens dans son id)
        pat = convert(svg, DigitizeParams(kind="satin"), fabric=o_.get("fabric"), keep_overlaps=not o_.get("overlaps", True),
                      min_stitch_mm=o_.get("min_stitch_mm"), over_sewn=o_.get("over_sewn", False), timeout=timeout)
    m = EmbMatrix()                                            # ZigZag centre le motif : retour à la place du document (0,1 mm)
    m.post_translate((min(xs) + max(xs)) * 5, (min(ys) + max(ys)) * 5)
    pat.transform(m)
    return pat
