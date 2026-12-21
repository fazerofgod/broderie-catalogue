"""Conversion d'un motif vers EXP (dialecte accepté par la machine), sans Qt.

Dialecte : 2 octets signés dx, -dy (0,1 mm) ; saut `80 04 dx dy` ; changement de couleur
`80 01 00 00` ; jamais de `80 80`, `80 02` ni d'autre code ; départ par un saut ; longueur paire ;
|dx|,|dy| <= 127 (jamais -128) ; ni en-tête ni marqueur de fin.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any

from core.i18n import tr, trn
from core.formats import reader
from core.formats.exp import iter_exp
from core.formats.registry import FORMATS, extension_of

CONVERTER_VERSION = 1
MAX_STEP = 127
_TOL = 1.0


@dataclass
class ConversionResult:
    data: bytes | None = None
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.error is None and self.data is not None


def _rnd(v: float) -> int:
    return int(math.floor(v + 0.5))


def _source_events(pattern: Any):
    """Commandes utiles de la source : ('S'|'J'|'T'|'C', x, y), arrêt à END."""
    import pyembroidery as pe
    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.STITCH:
            yield "S", float(x), float(y)
        elif c == pe.JUMP:
            yield "J", float(x), float(y)
        elif c == pe.TRIM:
            yield "T", float(x), float(y)
        elif c in (pe.COLOR_CHANGE, pe.STOP):
            yield "C", float(x), float(y)
        elif c in (pe.SEQUIN_MODE, pe.SEQUIN_EJECT):
            yield "Q", float(x), float(y)
        elif c == pe.END:
            return


def _build_ops(events: list, cx: float, cy: float, stats: dict) -> list[tuple]:
    """Opérations en positions absolues arrondies : ('J',X,Y), ('S',X,Y), ('C',)."""
    ops: list[tuple] = []
    pos = (0, 0)
    pending = True               # après coupe / changement / début : rejoindre par saut
    for kind, x, y in events:
        if kind == "S":
            p = (_rnd(x - cx), _rnd(y - cy))
            if pending and p != pos:
                ops.append(("J", *p))
            pending = False
            ops.append(("S", *p))
            pos = p
        elif kind == "J":
            pos = (_rnd(x - cx), _rnd(y - cy))
            ops.append(("J", *pos))
            pending = True       # le point suivant est rejoint par saut : jamais de point cousu depuis la position du saut
        elif kind in ("T", "C"):
            pending = True
            if kind == "C":
                ops.append(("C",))
    # nettoyage : fusion des sauts consécutifs, couleurs utiles seulement, queue retirée
    last_s = max((i for i, o in enumerate(ops) if o[0] == "S"), default=-1)
    out: list[tuple] = []
    seen_s = False
    for i, o in enumerate(ops[:last_s + 1]):
        if o[0] == "C":
            if not seen_s:
                continue
            seen_s = False
            out.append(o)
        elif o[0] == "J":
            if out and out[-1][0] == "J":
                out[-1] = o
            else:
                out.append(o)
        else:
            seen_s = True
            out.append(o)
    stats["blocs"] = sum(1 for o in out if o[0] == "C") + 1
    return out


def _emit_move(buf: bytearray, prev: tuple[int, int], new: tuple[int, int], jump: bool,
               counters: dict) -> None:
    dx, dy = new[0] - prev[0], new[1] - prev[1]
    n = max(1, math.ceil(max(abs(dx), abs(dy)) / MAX_STEP))
    if n > 1 and not jump:
        counters["split"] += 1
    last = (0, 0)
    for i in range(1, n + 1):
        cur = (_rnd(dx * i / n), _rnd(dy * i / n))
        sx, sy = cur[0] - last[0], cur[1] - last[1]
        last = cur
        if jump:
            buf += bytes((0x80, 0x04, sx & 0xFF, (-sy) & 0xFF))
            counters["jumps"] += 1
        else:
            buf += bytes((sx & 0xFF, (-sy) & 0xFF))
            counters["stitches"] += 1


def _encode(ops: list[tuple], counters: dict) -> bytes:
    buf = bytearray()
    pos = (0, 0)
    for o in ops:
        if o[0] == "C":
            buf += b"\x80\x01\x00\x00"
            counters["colors"] += 1
            continue
        p = (o[1], o[2])
        _emit_move(buf, pos, p, o[0] == "J", counters)
        pos = p
    if buf[:2] != b"\x80\x04":
        buf[0:0] = b"\x80\x04\x00\x00"
        counters["jumps"] += 1
    return bytes(buf)


def convert_to_exp(path: str | os.PathLike) -> ConversionResult:
    """Convertit un fichier de broderie en EXP. Ne lève jamais d'exception."""
    res = ConversionResult()
    try:
        return _convert(str(path), res)
    except MemoryError:
        res.error, res.data = tr("Conversion impossible : mémoire insuffisante."), None
    except Exception as exc:  # noqa: BLE001 - jamais d'exception vers l'appelant
        res.error, res.data = tr("Conversion impossible : {kind}.", kind=type(exc).__name__), None
    return res


def _convert(p: str, res: ConversionResult) -> ConversionResult:
    ext = extension_of(p)
    if ext == "exp":
        res.error = tr("Déjà au format EXP.")
        return res
    if ext == "vip":
        res.error = tr("VIP non convertible.")
        return res
    info = FORMATS.get(ext)
    if info is None or not info.previewable:
        res.error = tr("Format non lisible : extension non prise en charge.")
        return res
    try:
        if os.stat(p).st_size > reader.MAX_FILE_SIZE:
            res.error = tr("Fichier trop volumineux pour être converti.")
            return res
        pat = reader._pyembroidery_read(p)
    except OSError as exc:
        res.error = tr("Fichier illisible : {reason}", reason=exc.strerror or exc)
        return res
    if pat is None:
        res.error = tr("Format non lisible : fichier corrompu ou variante non prise en charge.")
        return res
    events = list(_source_events(pat))
    if any(e[0] == "Q" for e in events):
        res.error = tr("Séquins non pris en charge.")
        return res
    sewn = [(x, y) for k, x, y in events if k == "S"]
    if not sewn:
        res.error = tr("Aucun point cousu dans ce fichier.")
        return res
    xs, ys = [s[0] for s in sewn], [s[1] for s in sewn]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    stats: dict[str, Any] = {}
    ops = _build_ops(events, cx, cy, stats)
    counters = {"split": 0, "jumps": 0, "stitches": 0, "colors": 0}
    data = _encode(ops, counters)
    if counters["split"]:
        n = counters["split"]
        res.warnings.append(trn(n, "{n} point de plus de 12,7 mm découpé en points réguliers.",
                                "{n} points de plus de 12,7 mm découpés en points réguliers."))
    problems = verify_conversion(pat, data)
    if problems:
        res.error = tr("Vérification de la conversion échouée : {detail}", detail=problems[0])
        return res
    res.data = data
    res.stats = {"points_sources": len(sewn), "points": counters["stitches"], "sauts": counters["jumps"],
                 "couleurs": stats["blocs"], "decoupes": counters["split"], "octets": len(data),
                 "largeur_mm": (max(xs) - min(xs)) / 10.0, "hauteur_mm": (max(ys) - min(ys)) / 10.0}
    return res


# --- vérification indépendante de l'écrivain ---------------------------------------------------
def _source_blocks(pattern: Any) -> list[list[tuple[float, float]]]:
    blocks: list[list[tuple[float, float]]] = [[]]
    for k, x, y in _source_events(pattern):
        if k == "S":
            blocks[-1].append((x, y))
        elif k == "C":
            blocks.append([])
    return [b for b in blocks if b]


def _seg_dist(p, a, b) -> float:
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def verify_conversion(source_pattern: Any, data: bytes) -> list[str]:
    """Liste des écarts entre `data` (EXP) et le motif source ; vide si conforme."""
    errs: list[str] = []
    if not data:
        return [tr("Fichier vide.")]
    if len(data) % 2:
        errs.append(tr("Longueur impaire."))
    if data[:2] != b"\x80\x04":
        errs.append(tr("Le fichier ne commence pas par un saut."))
    i, n = 0, len(data)
    last_kind = ""
    while i < n:
        if data[i] == 0x80:
            if i + 3 >= n:
                errs.append(tr("Enregistrement de contrôle tronqué."))
                break
            code = data[i + 1]
            if code not in (0x04, 0x01):
                errs.append(tr("Code de contrôle interdit 0x{code}.", code=f"{code:02X}"))
            elif code == 0x01 and (data[i + 2], data[i + 3]) != (0, 0):
                errs.append(tr("Changement de couleur avec déplacement."))
            if 0x80 in (data[i + 2], data[i + 3]):
                errs.append(tr("Déplacement de -128 interdit."))
            last_kind = "jump" if code == 0x04 else "color"
            i += 4
        else:
            if i + 1 >= n:
                break
            if data[i + 1] == 0x80:
                errs.append(tr("Déplacement de -128 interdit."))
            last_kind = "stitch"
            i += 2
    if last_kind in ("jump", "color"):
        errs.append(tr("Saut ou changement de couleur en fin de fichier."))
    if errs:
        return errs[:5]
    out: list[list[tuple[float, float]]] = [[]]
    for kind, x, y in iter_exp(data, []):
        if kind == "stitch":
            out[-1].append((x, y))
        elif kind == "color":
            out.append([])
    if any(not b for b in out):
        errs.append(tr("Bloc de couleur vide."))
    out = [b for b in out if b]
    src = _source_blocks(source_pattern)
    if len(out) != len(src):
        return errs + [tr("Nombre de blocs différent ({got} au lieu de {expected}).", got=len(out), expected=len(src))]
    allsrc = [p for b in src for p in b]
    cx = (min(p[0] for p in allsrc) + max(p[0] for p in allsrc)) / 2
    cy = (min(p[1] for p in allsrc) + max(p[1] for p in allsrc)) / 2
    for bi, (sb, ob) in enumerate(zip(src, out)):
        j = 0
        matched: list[int] = []
        for (sx, sy) in sb:
            while j < len(ob) and (abs(ob[j][0] - (sx - cx)) > _TOL or abs(ob[j][1] - (sy - cy)) > _TOL):
                j += 1
            if j >= len(ob):
                errs.append(tr("Position cousue absente ou déplacée (bloc {block}).", block=bi + 1))
                break
            matched.append(j)
            j += 1
        else:
            ms = set(matched)
            for k in range(len(ob)):
                if k in ms:
                    continue
                prv = max((m for m in matched if m < k), default=None)
                nxt = min((m for m in matched if m > k), default=None)
                if prv is None or nxt is None or _seg_dist(ob[k], ob[prv], ob[nxt]) > 1.5:
                    errs.append(tr("Point inséré hors du segment d'origine (bloc {block}).", block=bi + 1))
                    break
        if errs:
            return errs[:5]
    ox = [p[0] for b in out for p in b]
    oy = [p[1] for b in out for p in b]
    exp = (min(p[0] for p in allsrc) - cx, min(p[1] for p in allsrc) - cy,
           max(p[0] for p in allsrc) - cx, max(p[1] for p in allsrc) - cy)
    got = (min(ox), min(oy), max(ox), max(oy))
    if any(abs(a - b) > _TOL for a, b in zip(exp, got)):
        errs.append(tr("Dimensions différentes de la source."))
    if abs((got[0] + got[2]) / 2) > _TOL or abs((got[1] + got[3]) / 2) > _TOL:
        errs.append(tr("Dessin non centré."))
    return errs
