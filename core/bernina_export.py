"""Brique 1 : produire et relire le trio EXP + INF + BMP pour la BERNINA B 570 QE (sans Qt).

Formats (mesurés sur 47 trios réels)
- INF, gros-boutiste : uint32 1 ; uint32 8 ; uint32 (taille du fichier - 8) ; uint32 n ; puis n entrées
  uint16 L (longueur de l'entrée, ses 2 octets compris) ; uint16 numéro (à partir de 1) ; R, G, B ;
  uint16 référence du fil (0 si inconnue ou > 65535) ; nuancier 0x00 nom 0x00 (cp1252).
  n = nombre de changements de couleur de l'EXP + 1.
- BMP : 100 x 100, 8 bits indexés, BI_RGB, 11078 octets, palette « halftone » Windows (index 255 = blanc).
- EXP : 2 octets (dx, dy) par point cousu ; 80 01 00 00 = changement de couleur ; 80 80 07 00 = coupe ;
  80 04 dx dy = saut. Déplacements limités à +-127 (0,1 mm) : -128 ressemblerait au code 0x80.

Décisions
- Origine : un EXP démarre à (0, 0), centre du cadre. La conversion translate le dessin d'un nombre ENTIER de
  dixièmes de millimètre pour centrer la boîte des points cousus sur (0, 0), comme les EXP réels (sur 50 paires
  PES/EXP de même taille : 50 PES décentrés, 2 EXP décentrés). Ni échelle ni rotation. Les positions relues sont
  égales à la source à cette translation près (`ExpBuild.offset`) et à l'arrondi près (<= 0,05 mm, sans cumul).
  Le premier point est toujours atteint par saut ; un saut final ramène à l'origine.
- STOP (pause d'appliqué) : devient un changement de couleur ; la MÊME couleur est répétée dans l'INF.
- Couleurs : threads fournis > .inf compagnon > couleurs fiables du dessin > palette par défaut approximative.
  Jamais d'INF incohérent avec l'EXP (nombre d'entrées = blocs).
- Un EXP source est recopié à l'identique (octets jamais réencodés).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import math
import os
import re
import shutil
import struct
import sys
import tempfile
import threading
import unicodedata
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from core import palettes, source_guard
from core.contract import RESERVED_DOS, validate_name
from core.formats.design import Design
from core.i18n import tr
from core.formats.exp import parse_exp
from core.formats.reader import MAX_FILE_SIZE, read_design
from core.palettes import PaletteEntry

MAX_STEP = 127                      # déplacement maximal par commande (0,1 mm) : -128 est interdit
TOLERANCE = 1.0                     # 0,1 mm, tolérance d'arrondi de contrôle
MAX_BLOCKS = 65535                  # numéro d'entrée INF sur 16 bits
MAX_TEXT_BYTES = 64                 # nuancier / nom : longueur maximale encodée
NAME_MAX = 32
BMP_SIZE = 100
BMP_FILE_SIZE = 14 + 40 + 1024 + BMP_SIZE * BMP_SIZE
EXTS = (".EXP", ".INF", ".BMP")

_TRIM = b"\x80\x80\x07\x00"
_COLOR = b"\x80\x01\x00\x00"

# Palette BMP : 256 entrées BGR0 (palette Windows « halftone »), zlib + base64.
_PALETTE_B64 = (
    "eNot0sGVnDAQBFCFMqFUKIRSoXDwcxx9dgw+EILvPoy/hBd6YanZob/Ua+2fnnO172UfbmZmze9Z"
    "f379XOsTdSnB51ajnrU8XvkoN5FHHnnkkXu0Lvklv/xxyS/5Jb+e/++VV97r9LAqr7xyt+uW3/Jb"
    "fstvD2/5LXdZIx/5yGc3fu/mldy5Hvkjf+SP/JE/8ud5218ftY9LVd1q1PPSPnL+8Ic//OEP/2H7"
    "UNyEP/zhD3/4z5Lwhz/84Q9/+MN/los//OEPf/jDH/6zlPzhD3/4wx/+8J9l5g9/+MMf/vCHf29B"
    "+MMf/vCHP/zhf/f7c9TlP3vPX/7yn63hL3/5y1/+8pf/bBt/+QtboGq6GquXny3lL3/5y1/+8pf/"
    "bLeX1BfVh7tnkL/85T+jwF/+8pe//OUv/xkT/vKXv/zlL3/59wiVv/zlL3/5y1/+Mz78c3b8Ourh"
    "n3M872jxD//wD//wD//wn7HjH/7hH/7hH/7hPyPJP/zDP/zDP/zDf8aVf/iHf/gHesBG82eU+Yd/"
    "+Id/+Id/+M+Ya3I0Ml42vnD805+/3/Vjr9Ne4PU95/p+38s+9iO//gETekTO"
)


class BerninaExportError(Exception):
    """Export ou lecture du trio impossible (message en français)."""


class BerninaExportCancelled(BerninaExportError):
    """Export annulé par l'utilisateur : aucun fichier n'est laissé."""


@dataclass(frozen=True)
class ExpBuild:
    """EXP encodé + correspondance avec le dessin source."""
    data: bytes
    block_sources: tuple[int, ...]                      # bloc source de chaque bloc EXP
    source_stitches: tuple[tuple[tuple[float, float], ...], ...]   # points cousus source (translatés) par bloc EXP
    offset: tuple[int, int] = (0, 0)                    # translation entière soustraite à la source


@dataclass(frozen=True)
class TrioResult:
    name: str
    exp_path: Path
    inf_path: Path
    bmp_path: Path
    blocks: int
    colors: tuple[PaletteEntry, ...]
    color_source: str                                   # threads | inf | design | default
    converted: bool
    source_format: str
    sizes: dict[str, int]
    sha256: dict[str, str]
    warnings: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()                      # verdict de verify_trio (vide = conforme)

    @property
    def paths(self) -> tuple[Path, Path, Path]:
        return self.exp_path, self.inf_path, self.bmp_path


# --- INF -----------------------------------------------------------------------------------------
def _encode_text(text: str | None) -> bytes:
    s = unicodedata.normalize("NFC", text or "")
    s = "".join(" " if unicodedata.category(c).startswith("C") else c for c in s).strip()
    return s.encode("cp1252", "replace")[:MAX_TEXT_BYTES]


def _ref_code(ref: str | None) -> int:
    if ref and ref.isascii() and ref.isdecimal():
        v = int(ref)
        return v if 0 < v <= 0xFFFF else 0
    return 0


def build_inf(threads: Sequence[PaletteEntry]) -> bytes:
    """INF exact au format observé (voir l'en-tête du module). Une entrée par fil, dans l'ordre."""
    n = len(threads)
    if not 1 <= n <= MAX_BLOCKS:
        raise BerninaExportError(tr("INF impossible : {n} couleurs (1 à {max} attendues).", n=n, max=MAX_BLOCKS))
    body = bytearray()
    for i, t in enumerate(threads, 1):
        if not 0 <= t.rgb <= 0xFFFFFF:
            raise BerninaExportError(tr("Couleur invalide pour le fil {i}.", i=i))
        text = _encode_text(t.brand) + b"\x00" + _encode_text(t.name) + b"\x00"
        length = 2 + 2 + 3 + 2 + len(text)
        body += struct.pack(">HH", length, i)
        body += bytes(((t.rgb >> 16) & 255, (t.rgb >> 8) & 255, t.rgb & 255))
        body += struct.pack(">H", _ref_code(t.ref)) + text
    total = 16 + len(body)
    return struct.pack(">IIII", 1, 8, total - 8, n) + bytes(body)


def _parse_inf_strict(data: bytes) -> tuple[list[PaletteEntry], list[str]]:
    """Analyse stricte d'un INF ; retourne (entrées, problèmes)."""
    if len(data) < 16:
        return [], [tr("INF : fichier trop court.")]
    probs: list[str] = []
    a, b, size, n = struct.unpack(">IIII", data[:16])
    if a != 1 or b != 8:
        probs.append(tr("INF : en-tête invalide (1 et 8 attendus)."))
    if size != len(data) - 8:
        probs.append(tr("INF : taille déclarée incohérente avec la taille du fichier."))
    out: list[PaletteEntry] = []
    o = 16
    for k in range(1, n + 1):
        if o + 2 > len(data):
            probs.append(tr("INF : fichier tronqué."))
            return out, probs
        length = struct.unpack(">H", data[o:o + 2])[0]
        if length < 11 or o + length > len(data):
            probs.append(tr("INF : longueur de l'entrée {k} invalide.", k=k))
            return out, probs
        number = struct.unpack(">H", data[o + 2:o + 4])[0]
        if number != k:
            probs.append(tr("INF : numéro d'entrée {number} au lieu de {k}.", number=number, k=k))
        rgb = int.from_bytes(data[o + 4:o + 7], "big")
        ref = struct.unpack(">H", data[o + 7:o + 9])[0]
        tail = data[o + 9:o + length]
        parts = tail.split(b"\x00")
        if len(parts) != 3 or parts[2] != b"":
            probs.append(tr("INF : textes de l'entrée {k} mal formés.", k=k))
            brand = name = None
        else:
            try:
                brand, name = parts[0].decode("cp1252"), parts[1].decode("cp1252")
            except UnicodeDecodeError:
                probs.append(tr("INF : texte de l'entrée {k} illisible (cp1252).", k=k))
                brand = name = None
        out.append(PaletteEntry(rgb, name, brand, str(ref) if ref else None))
        o += length
    if o != len(data):
        probs.append(tr("INF : octets en trop après la dernière entrée."))
    return out, probs


# --- BMP -----------------------------------------------------------------------------------------
def _bmp_palette() -> bytes:
    return zlib.decompress(base64.b64decode("".join(_PALETTE_B64)))


def build_bmp(design: Design, colors: Sequence[int]) -> bytes:
    """Vignette 100 x 100, 8 bits indexés, motif centré aux proportions gardées, fond blanc (index 255).

    `colors` : couleur 0xRRGGBB par bloc du `design`.
    """
    import numpy as np
    from PIL import Image

    from core.preview.renderer import render_design

    pal = _bmp_palette()
    img = render_design(design, list(colors), size=BMP_SIZE, padding=4)
    if img is None:
        raise BerninaExportError(tr("Vignette impossible : aucun point cousu à dessiner."))
    canvas = Image.new("RGBA", (BMP_SIZE, BMP_SIZE), (255, 255, 255, 255))
    canvas.alpha_composite(img, ((BMP_SIZE - img.width) // 2, (BMP_SIZE - img.height) // 2))
    rgb = np.asarray(canvas.convert("RGB"), dtype=np.int32).reshape(-1, 3)
    table = np.frombuffer(pal, dtype=np.uint8).reshape(256, 4)[:, [2, 1, 0]].astype(np.int32)  # BGR0 -> RGB
    dist = ((rgb[:, None, :] - table[None, :, :]) ** 2).sum(axis=2)
    idx = dist.argmin(axis=1).astype(np.uint8).reshape(BMP_SIZE, BMP_SIZE)
    pixels = idx[::-1].tobytes()                      # lignes de bas en haut (100 octets, sans bourrage)
    header = (b"BM" + struct.pack("<IHHI", BMP_FILE_SIZE, 0, 0, 1078)
              + struct.pack("<IiiHHIIiiII", 40, BMP_SIZE, BMP_SIZE, 1, 8, 0,
                            BMP_SIZE * BMP_SIZE, 0, 0, 0, 0))
    return header + pal + pixels


def _check_bmp(data: bytes) -> list[str]:
    probs: list[str] = []
    if len(data) != BMP_FILE_SIZE:
        return [tr("BMP : taille {size} octets au lieu de {expected}.", size=len(data), expected=BMP_FILE_SIZE)]
    if data[:2] != b"BM":
        return [tr("BMP : signature invalide.")]
    size, r1, r2, off = struct.unpack("<IHHI", data[2:14])
    if size != BMP_FILE_SIZE or r1 or r2 or off != 1078:
        probs.append(tr("BMP : en-tête de fichier invalide (taille, réservé ou décalage des pixels)."))
    f = struct.unpack("<IiiHHIIiiII", data[14:54])
    if f != (40, BMP_SIZE, BMP_SIZE, 1, 8, 0, BMP_SIZE * BMP_SIZE, 0, 0, 0, 0):
        probs.append(tr("BMP : en-tête d'image invalide (100x100, 8 bits, sans compression attendus)."))
    if data[54:1078] != _bmp_palette():
        probs.append(tr("BMP : palette différente de la palette standard."))
    return probs


# --- EXP -----------------------------------------------------------------------------------------
def _rnd(v: float) -> int:
    return math.floor(v + 0.5)


def _center_offset(pattern) -> tuple[int, int]:
    """Centre entier (0,1 mm) de la boîte des points COUSUS ; (0, 0) sans point."""
    import pyembroidery as pe
    xs: list[float] = []
    ys: list[float] = []
    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        if c == pe.END:
            break
        if c == pe.STITCH:
            xs.append(float(x))
            ys.append(float(y))
    return (_rnd((min(xs) + max(xs)) / 2), _rnd((min(ys) + max(ys)) / 2)) if xs else (0, 0)


def build_exp(pattern) -> ExpBuild:
    """Encode un `pyembroidery.EmbPattern` en EXP centré sur (0, 0) (voir l'en-tête du module)."""
    import pyembroidery as pe

    out = bytearray()
    cx = cy = 0
    src = 0
    block_sources = [0]
    broken = True               # rien de cousu depuis le début / une coupe / un changement
    started = False             # aucun point cousu encore écrit : l'approche se fait toujours par saut
    off_x, off_y = _center_offset(pattern)
    stitches: list[list[tuple[float, float]]] = [[]]

    def move(tx: int, ty: int, sewn: bool) -> None:
        nonlocal cx, cy
        dx, dy = tx - cx, ty - cy
        if not sewn and dx == 0 and dy == 0:
            return
        n = max(1, math.ceil(max(abs(dx), abs(dy)) / MAX_STEP))
        px, py = cx, cy
        for k in range(1, n + 1):
            # positions intermédiaires calculées depuis le départ du segment : pas de cumul d'arrondi
            nx = tx if k == n else cx + (dx * k) // n
            ny = ty if k == n else cy + (dy * k) // n
            if not sewn:
                out.extend(b"\x80\x04")
            out.append((nx - px) & 255)
            out.append(-(ny - py) & 255)
            px, py = nx, ny
        cx, cy = tx, ty

    for x, y, cmd in pattern.stitches:
        c = cmd & pe.COMMAND_MASK
        x, y = x - off_x, y - off_y
        if c == pe.STITCH:
            stitches[-1].append((float(x), float(y)))
            tx, ty = _rnd(x), _rnd(y)
            if not started or (broken and max(abs(tx - cx), abs(ty - cy)) > MAX_STEP):
                move(tx, ty, False)     # approche par sauts (pas de fil cousu), puis point sur place
            move(tx, ty, True)
            broken, started = False, True
        elif c == pe.JUMP:
            broken = True
            move(_rnd(x), _rnd(y), False)
        elif c == pe.TRIM:
            out += _TRIM
            broken = True
        elif c in (pe.COLOR_CHANGE, pe.STOP):
            out += _COLOR
            broken = True
            if c == pe.COLOR_CHANGE:
                src += 1
            block_sources.append(src)
            stitches.append([])
        elif c == pe.END:
            break
    move(0, 0, False)                                   # retour à l'origine
    return ExpBuild(bytes(out), tuple(block_sources), tuple(tuple(s) for s in stitches),
                    (off_x, off_y))


def _check_roundtrip(build: ExpBuild, source: Design) -> None:
    """Relit l'EXP produit et le compare à la source (blocs, boîte, aucun point cousu perdu)."""
    back = parse_exp(build.data)
    if not back.ok:
        raise BerninaExportError(tr("Contrôle de l'EXP produit : {error}", error=back.error))
    if back.warnings:
        raise BerninaExportError(tr("Contrôle de l'EXP produit : {details}", details=" ".join(back.warnings)))
    if len(back.blocks) != len(build.block_sources):
        raise BerninaExportError(tr("Contrôle de l'EXP produit : nombre de blocs différent de la source."))
    shift = (*build.offset, *build.offset)
    if source.bounds is None or back.bounds is None or any(
            abs(a - s - b) > TOLERANCE for a, s, b in zip(source.bounds, shift, back.bounds)):
        raise BerninaExportError(tr("Contrôle de l'EXP produit : boîte englobante différente de la source."))
    if any(abs(back.bounds[k] + back.bounds[k + 2]) > 2 * TOLERANCE for k in (0, 1)):
        raise BerninaExportError(tr("Contrôle de l'EXP produit : dessin non centré."))
    for i, (blk, want) in enumerate(zip(back.blocks, build.source_stitches), 1):
        got = [p for run in blk.runs for p in run]
        j = 0
        for sx, sy in want:
            while j < len(got) and (abs(got[j][0] - sx) > TOLERANCE or abs(got[j][1] - sy) > TOLERANCE):
                j += 1
            if j == len(got):
                raise BerninaExportError(tr("Contrôle de l'EXP produit : points cousus perdus (bloc {i}).", i=i))
            j += 1


# --- Couleurs --------------------------------------------------------------------------------------
def _entry_from_thread(t) -> PaletteEntry:
    return PaletteEntry(t.rgb, t.name, t.brand, t.ref)


def _default_entries(count: int, start: int = 0) -> list[PaletteEntry]:
    return [PaletteEntry(palettes.default_rgb(i), palettes.name_for_rgb(palettes.default_rgb(i)))
            for i in range(start, start + count)]


def _fill_holes(by_block: dict[int, PaletteEntry], count: int) -> list[PaletteEntry]:
    """Une entrée par bloc ; les blocs sans fil (vides) reprennent le fil voisin."""
    res: list[PaletteEntry | None] = [by_block.get(i) for i in range(count)]
    last = None
    for i in range(count):
        if res[i] is None:
            res[i] = last
        else:
            last = res[i]
    nxt = None
    for i in range(count - 1, -1, -1):
        if res[i] is None:
            res[i] = nxt
        else:
            nxt = res[i]
    return [e if e is not None else _default_entries(1, i)[0] for i, e in enumerate(res)]


def _try_match(entries: list[PaletteEntry], build_sources: Sequence[int], nonempty_out: list[int],
               src_blocks: int, nonempty_src: list[int]) -> list[PaletteEntry] | None:
    """Associe `entries` aux blocs EXP (niveau EXP, sinon niveau source avec STOP répétés)."""
    nb = len(build_sources)
    m = palettes.match_palette(entries, nb, nonempty_out)
    if m is not None:
        return _fill_holes(m, nb)
    m = palettes.match_palette(entries, src_blocks, nonempty_src)
    if m is not None:
        per_src = _fill_holes(m, src_blocks)
        return [per_src[s] for s in build_sources]
    return None


def _nonempty(stitches: Sequence[Sequence]) -> list[int]:
    return [i for i, s in enumerate(stitches) if s]


def _resolve_colors(build: ExpBuild, source: Design, threads: Sequence[PaletteEntry] | None,
                    companion: str | None, warnings: list[str]) -> tuple[list[PaletteEntry], str]:
    nb = len(build.block_sources)
    nonempty_out = _nonempty(build.source_stitches)
    src_blocks = len(source.blocks)
    nonempty_src = [i for i, b in enumerate(source.blocks) if not b.empty]
    if threads is not None:
        ents = list(threads)
        if not ents:
            raise BerninaExportError(tr("Liste de fils vide."))
        m = _try_match(ents, build.block_sources, nonempty_out, src_blocks, nonempty_src)
        if m is not None:
            return m, "threads"
        if len(ents) > nb:
            raise BerninaExportError(tr("{n} fils fournis pour {nb} blocs de couleur : nombre incohérent, export refusé.", n=len(ents), nb=nb))
        warnings.append(tr("{n} fils fournis pour {nb} blocs : couleurs manquantes complétées par une palette approximative.", n=len(ents), nb=nb))
        return ents + _default_entries(nb - len(ents), len(ents)), "threads"
    if companion:
        try:
            ents = palettes.read_palette_file(companion)
        except palettes.PaletteError as exc:
            warnings.append(tr("Fichier .inf compagnon ignoré : {error}", error=exc))
        else:
            m = _try_match(ents, build.block_sources, nonempty_out, src_blocks, nonempty_src)
            if m is not None:
                return m, "inf"
            warnings.append(tr("Fichier .inf compagnon ignoré : {n} couleurs pour {nb} blocs.", n=len(ents), nb=nb))
    if source.colors_reliable and len(source.colors) == src_blocks:
        per_src = [_entry_from_thread(c) if c is not None else _default_entries(1, i)[0]
                   for i, c in enumerate(source.colors)]
        return [per_src[s] for s in build.block_sources], "design"
    warnings.append(tr("Couleurs approximatives : aucune palette fiable trouvée, palette par défaut utilisée."))
    return _default_entries(nb), "default"


# --- Noms --------------------------------------------------------------------------------------------
_TRANSLIT = str.maketrans({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "ß": "ss", "ø": "o", "Ø": "O",
                           "đ": "d", "Đ": "D", "ð": "d", "þ": "th", "ł": "l", "Ł": "L"})


def sanitize_name(name: str) -> str:
    """Radical compatible `core.contract.validate_name` : ASCII, [A-Za-z0-9_-], 1 à 32 caractères."""
    base = name.strip()
    if base[-4:].upper() in EXTS:
        base = base[:-4]
    s = unicodedata.normalize("NFKD", base.translate(_TRANSLIT))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_-]", "_", s)
    s = re.sub(r"_{2,}", "_", s).strip("_-")[:NAME_MAX].rstrip("_-")
    if not s:
        s = "MOTIF"
    if s.upper() in RESERVED_DOS:
        s += "_1"
    return s


def _taken(dest: Path) -> set[str]:
    try:
        return {n.casefold() for n in os.listdir(dest)}
    except OSError as exc:
        raise BerninaExportError(tr("Dossier de destination illisible : {error}", error=exc.strerror or exc)) from exc


def _free_stem(dest: Path, stem: str, avoid: set[str] = frozenset()) -> str:
    taken = _taken(dest)
    n = 1
    cand = stem
    while True:
        if cand.casefold() not in avoid and not any((cand + e).casefold() in taken for e in EXTS):
            return cand
        n += 1
        suf = f"_{n}"
        cand = stem[:NAME_MAX - len(suf)].rstrip("_-") + suf


# --- Contrôle ------------------------------------------------------------------------------------------
def _as_bytes(v) -> bytes:
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v)
    return Path(v).read_bytes()


def verify_trio(exp, inf, bmp, *, strict_exp: bool = True) -> list[str]:
    """Contrôle un trio (octets ou chemins) ; retourne les problèmes en français (vide = conforme)."""
    probs: list[str] = []
    paths = [Path(v) for v in (exp, inf, bmp) if not isinstance(v, (bytes, bytearray, memoryview))]
    if len(paths) == 3:
        stems = {p.stem for p in paths}
        if len(stems) != 1:
            probs.append(tr("Les trois fichiers n'ont pas le même nom de base."))
        for p, e in zip(paths, EXTS):
            if p.suffix != e:
                probs.append(tr("Extension {ext} au lieu de {expected}.", ext=p.suffix or tr("(aucune)"), expected=e))
        if validate_name(paths[0].stem + ".EXP"):
            probs.append(tr("Nom de fichier incompatible avec le contrat (1 à 32 caractères [A-Za-z0-9_-])."))
    try:
        exp_b, inf_b, bmp_b = _as_bytes(exp), _as_bytes(inf), _as_bytes(bmp)
    except OSError as exc:
        return probs + [tr("Fichier illisible : {error}", error=exc.strerror or exc)]
    d = parse_exp(exp_b)
    if not d.ok:
        probs.append(tr("EXP : {error}", error=d.error))
    elif strict_exp:
        probs += [tr("EXP : {warning}", warning=w) for w in d.warnings]
    entries, inf_probs = _parse_inf_strict(inf_b)
    probs += inf_probs
    if d.ok and not inf_probs and len(entries) != len(d.blocks):
        probs.append(tr("INF : {n} couleurs pour {nb} blocs dans l'EXP (changements de couleur + 1 attendus).", n=len(entries), nb=len(d.blocks)))
    probs += _check_bmp(bmp_b)
    return probs


# --- Écriture sûre ---------------------------------------------------------------------------------------
def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_tmp(dest: Path, data: bytes) -> Path:
    fd, name = tempfile.mkstemp(prefix=".bernina-", suffix=".tmp", dir=dest)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    return Path(name)


def _publish(tmp: Path, final: Path, data: bytes) -> None:
    """Publie sans jamais remplacer : lien dur, sinon (FAT…) création exclusive + copie. FileExistsError si pris."""
    try:
        os.link(tmp, final)
        return
    except FileExistsError:
        raise
    except OSError:
        pass
    with open(final, "xb") as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            try:
                os.unlink(final)
            except OSError:
                pass
            raise


def _check_cancel(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise BerninaExportCancelled(tr("Export annulé : aucun fichier n'a été créé."))


def _rollback(paths: list[Path]) -> None:
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def _write_trio(dest: Path, stem: str, payload: dict[str, bytes],
                cancel: threading.Event | None) -> tuple[str, dict[str, Path]]:
    """Écrit les trois fichiers de façon atomique (tout ou rien). Retourne (radical final, chemins)."""
    tmps: dict[str, Path] = {}
    created: list[Path] = []
    try:
        for ext in (".INF", ".BMP", ".EXP"):
            _check_cancel(cancel)
            tmps[ext] = _write_tmp(dest, payload[ext])
        for _attempt in range(200):
            cand = _free_stem(dest, stem)
            created = []
            paths: dict[str, Path] = {}
            try:
                for ext in (".INF", ".BMP", ".EXP"):
                    _check_cancel(cancel)
                    final = dest / (cand + ext)
                    _publish(tmps[ext], final, payload[ext])
                    created.append(final)
                    paths[ext] = final
            except FileExistsError:
                _rollback(created)       # collision de dernière minute : autre radical
                created = []
                continue
            _fsync_dir(dest)
            for ext, p in paths.items():  # relecture : SHA-256 identique à ce qui devait être écrit
                if _sha(p.read_bytes()) != _sha(payload[ext]):
                    raise BerninaExportError(tr("Contrôle SHA-256 échoué pour {name} : fichiers retirés.", name=p.name))
            return cand, paths
        raise BerninaExportError(tr("Aucun nom libre trouvé dans le dossier de destination."))
    except BaseException as exc:
        _rollback(created)
        if isinstance(exc, (BerninaExportError, KeyboardInterrupt, SystemExit)):
            raise
        if isinstance(exc, OSError):
            raise BerninaExportError(tr("Écriture impossible : {error}. Aucun fichier n'a été conservé.", error=exc.strerror or exc)) from exc
        raise
    finally:
        for t in tmps.values():
            try:
                os.unlink(t)
            except OSError:
                pass


def _check_dest(dest: Path, source: Path, needed: int) -> None:
    try:
        source_guard.assert_writable(dest)
    except source_guard.SourceWriteRefused as exc:
        raise BerninaExportError(str(exc)) from exc
    if not dest.is_dir():
        raise BerninaExportError(tr("Dossier de destination introuvable : {dest}", dest=dest))
    if os.path.realpath(dest) == os.path.realpath(source.parent):
        raise BerninaExportError(tr("La destination ne doit pas être le dossier du fichier source."))
    if not os.access(dest, os.W_OK | os.X_OK):
        raise BerninaExportError(tr("Droits insuffisants pour écrire dans le dossier de destination."))
    try:
        free = shutil.disk_usage(dest).free
    except OSError as exc:
        raise BerninaExportError(tr("Espace libre illisible : {error}", error=exc.strerror or exc)) from exc
    if free < needed * 2 + (1 << 20):
        raise BerninaExportError(tr("Espace libre insuffisant dans le dossier de destination."))


# --- API principale --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PreparedTrio:
    """Trio EXP/INF/BMP en mémoire, vérifié, prêt à être écrit (aucune écriture disque)."""
    payload: dict[str, bytes]                           # « .EXP » / « .INF » / « .BMP » -> octets
    blocks: int
    colors: tuple[PaletteEntry, ...]
    color_source: str                                   # threads | inf | design | default
    converted: bool
    source_format: str
    warnings: tuple[str, ...]
    design: Design                                      # dessin source relu (dimensions, points)


def prepare_trio(source: str | os.PathLike, threads: Sequence[PaletteEntry] | None = None, *,
                 cancel: threading.Event | None = None,
                 stage: "Callable[[str], None] | None" = None) -> PreparedTrio:
    """Construit et vérifie le trio de `source` SANS rien écrire. `stage` reçoit « read », « convert »,
    « colors » puis « verify » au fil du travail (progression)."""
    src = Path(source)
    warnings: list[str] = []
    note = stage or (lambda _s: None)
    _check_cancel(cancel)
    if not src.is_file():
        raise BerninaExportError(tr("Fichier source introuvable : {src}", src=src))
    design = read_design(src)
    if not design.ok:
        raise BerninaExportError(tr("Source inutilisable : {error}", error=design.error))
    note("read")
    ext = design.format or src.suffix.lstrip(".").lower()
    converted = ext != "exp"
    try:
        if converted:
            import pyembroidery
            pattern = pyembroidery.read(str(src))
            if pattern is None:
                raise BerninaExportError(tr("Source illisible : format corrompu ou variante non prise en charge."))
            build = build_exp(pattern)
            _check_roundtrip(build, design)
            exp_bytes = build.data
            warnings += design.warnings
        else:
            if src.stat().st_size > MAX_FILE_SIZE:
                raise BerninaExportError(tr("Source trop volumineuse."))
            exp_bytes = src.read_bytes()
            back = parse_exp(exp_bytes)
            warnings += back.warnings
            build = ExpBuild(exp_bytes, tuple(range(len(back.blocks))),
                             tuple(tuple(p for run in b.runs for p in run) for b in back.blocks))
            design = back
    except OSError as exc:
        raise BerninaExportError(tr("Source illisible : {error}", error=exc.strerror or exc)) from exc
    note("convert")
    nb = len(build.block_sources)
    if nb > MAX_BLOCKS:
        raise BerninaExportError(tr("Trop de blocs de couleur ({nb}).", nb=nb))
    _check_cancel(cancel)
    companion = palettes.CompanionFinder().find(str(src)).palettes.get("inf")
    entries, color_source = _resolve_colors(build, design, threads, companion, warnings)
    note("colors")
    inf_bytes = build_inf(entries)
    back = parse_exp(exp_bytes)
    bmp_bytes = build_bmp(back, [e.rgb for e in entries])
    problems = verify_trio(exp_bytes, inf_bytes, bmp_bytes, strict_exp=converted)
    if problems:
        raise BerninaExportError(tr("Trio produit non conforme : {details}", details=" ; ".join(problems)))
    note("verify")
    return PreparedTrio({".EXP": exp_bytes, ".INF": inf_bytes, ".BMP": bmp_bytes}, nb, tuple(entries),
                        color_source, converted, ext, tuple(dict.fromkeys(warnings)), design)


def export_trio(source: str | os.PathLike, dest_dir: str | os.PathLike, name: str | None = None,
                threads: Sequence[PaletteEntry] | None = None, *,
                cancel: threading.Event | None = None) -> TrioResult:
    """Produit le trio EXP + INF + BMP de `source` dans `dest_dir` (tout ou rien, jamais d'écrasement)."""
    src = Path(source)
    dest = Path(dest_dir)
    prep = prepare_trio(src, threads, cancel=cancel)
    nb, entries, color_source = prep.blocks, list(prep.colors), prep.color_source
    converted, ext, warnings = prep.converted, prep.source_format, list(prep.warnings)
    exp_bytes, inf_bytes, bmp_bytes = prep.payload[".EXP"], prep.payload[".INF"], prep.payload[".BMP"]
    _check_cancel(cancel)
    payload = {".EXP": exp_bytes, ".INF": inf_bytes, ".BMP": bmp_bytes}
    _check_dest(dest, src, sum(len(v) for v in payload.values()))
    stem, paths = _write_trio(dest, sanitize_name(name if name else src.stem), payload, cancel)
    verdict = verify_trio(paths[".EXP"], paths[".INF"], paths[".BMP"], strict_exp=False)
    return TrioResult(
        name=stem, exp_path=paths[".EXP"], inf_path=paths[".INF"], bmp_path=paths[".BMP"],
        blocks=nb, colors=tuple(entries), color_source=color_source, converted=converted,
        source_format=ext, sizes={e: len(v) for e, v in payload.items()},
        sha256={e: _sha(v) for e, v in payload.items()},
        warnings=tuple(dict.fromkeys(warnings)), problems=tuple(verdict))


# --- CLI -------------------------------------------------------------------------------------------------
def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m core.bernina_export",
                                 description="Produit le trio EXP + INF + BMP pour la BERNINA B 570 QE.")
    ap.add_argument("source", help="fichier de broderie source (jamais modifié)")
    ap.add_argument("dest", help="dossier de destination existant")
    ap.add_argument("--name", help="radical des fichiers produits (défaut : nom de la source)")
    args = ap.parse_args(argv)
    try:
        res = export_trio(args.source, args.dest, args.name)
    except BerninaExportError as exc:
        print(f"Échec : {exc}", file=sys.stderr)
        return 1
    for p in res.paths:
        print(f"Créé : {p} ({res.sizes[p.suffix]} octets)")
    print(f"{res.blocks} blocs de couleur ; couleurs : {res.color_source}"
          + (" ; converti depuis " + res.source_format.upper() if res.converted else " ; EXP recopié"))
    for w in res.warnings:
        print(f"Avertissement : {w}")
    problems = verify_trio(*res.paths)
    if problems:
        print("Verdict : NON CONFORME")
        for p in problems:
            print(f"  - {p}")
        return 3
    print("Verdict : conforme")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
