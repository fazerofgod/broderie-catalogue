"""Dessin (SVG, PNG, JPEG, WebP, GIF, EPS) -> motif brodable : contrôle, rastérisation, vectorisation automatique et
trio EXP + INF + BMP vérifié par `core.bernina_export.prepare_trio` puis écrit tout ou rien, sans écraser, dans le dossier
de téléchargement de l'Explorer (même emplacement que ses motifs, donc indexé). Sans Qt : la
rastérisation SVG (QtSvg) est fournie par l'appelant. Voir docs/superpowers/specs/2026-12-19-sources-dessins-design.md."""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pyembroidery as pe
from PIL import Image

from core.atelier.digitize import DigitizeParams
from core.atelier.digitize.assemble import digitize
from core.bernina_export import _write_trio, build_exp, prepare_trio, sanitize_name
from core.explore import ExploreError
from core.i18n import tr
from core.palettes import PaletteEntry

MAX_BYTES = 10_000_000
MAX_PIXELS = 40_000_000           # au-delà : bombe de décompression probable
MAX_POINTS = 50_000               # au-delà : motif inbrodable (vectorisation trop fine)
SIDE_MM = 100.0                   # plus grand côté du motif produit : tient dans tous les cerceaux de la B 570
EXTS = ("svg", "png", "jpg", "webp", "gif", "eps")
_SVG_NS, _XLINK_NS = "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink"
_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")      # app lancée du Finder : PATH minimal
GS_TIMEOUT_S = 60


class ArtError(ExploreError):
    """Dessin refusé ou non vectorisable (message utilisateur)."""


@dataclass(frozen=True)
class Imported:
    files: dict[str, Path]        # « .EXP » / « .INF » / « .BMP » -> chemin ; vide : déjà dans la collection (`known`)
    exp_sha256: str               # empreinte du .EXP écrit (= pattern.sha256 après indexation : clé de la provenance)
    sha256: str                   # empreinte du contenu téléchargé (clé de dédoublonnage)
    kind: str                     # svg | png | jpg | webp | gif | eps
    width: int                    # pixels de l'image vectorisée
    height: int
    original: Path | None         # copie nettoyée gardée pour « Revectoriser dans l'Atelier »
    warnings: tuple[str, ...] = ()


def sniff(data: bytes) -> str:
    """Type réel d'après les octets magiques (jamais d'après l'extension) ; « » si inconnu."""
    head = data[:512]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head.startswith((b"%!PS-Adobe", b"\xc5\xd0\xd3\xc6")):    # EPS texte ou binaire DOS
        return "eps"
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if text.startswith((b"<?xml", b"<svg", b"<!--")) and b"<svg" in data[:4096].lower():
        return "svg"
    return ""


def safe_svg(data: bytes) -> tuple[bytes, list[str]]:
    """SVG nettoyé : DOCTYPE/ENTITY refusés (XXE, bombe d'entités), scripts, `foreignObject`, attributs `on*` et liens
    externes retirés, `currentColor` -> noir (icônes sans couleur), `viewBox` créé s'il manque. ArtError si invalide."""
    low = data.lower()
    if b"<!doctype" in low or b"<!entity" in low:
        raise ArtError(tr("SVG refusé : déclaration DOCTYPE ou ENTITY."))
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ArtError(tr("SVG illisible : {error}", error=exc)) from exc
    if root.tag not in ("svg", f"{{{_SVG_NS}}}svg"):
        raise ArtError(tr("Ce fichier n'est pas un SVG."))
    warnings: list[str] = []
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.rsplit("}", 1)[-1] in ("script", "foreignObject"):
                parent.remove(child)
    has_text = False
    for el in root.iter():
        has_text = has_text or el.tag.rsplit("}", 1)[-1] == "text"
        for k in list(el.attrib):
            name, v = k.rsplit("}", 1)[-1], el.attrib[k]
            if name.lower().startswith("on") or (name == "href" and not v.startswith(("#", "data:image/"))):
                del el.attrib[k]
            elif "currentcolor" in v.lower():
                el.attrib[k] = re.sub("currentcolor", "#000000", v, flags=re.IGNORECASE)
        if el.text and "currentcolor" in el.text.lower():          # <style> … fill: currentColor …
            el.text = re.sub("currentcolor", "#000000", el.text, flags=re.IGNORECASE)
    if has_text:
        warnings.append(tr("Le SVG contient du texte non converti en tracés : la police de rendu peut différer."))
    if "viewBox" not in root.attrib:
        w, h = (_svg_len(root.attrib.get(a, "")) for a in ("width", "height"))
        if w and h:
            root.attrib["viewBox"] = f"0 0 {w:g} {h:g}"
    ET.register_namespace("", _SVG_NS)
    ET.register_namespace("xlink", _XLINK_NS)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), warnings


def _svg_len(v: str) -> float:
    m = re.fullmatch(r"\s*([0-9.]+)\s*(px)?\s*", v or "")
    try:
        return float(m.group(1)) if m else 0.0
    except ValueError:
        return 0.0


def find_tool(name: str) -> str | None:
    """Outil externe (`gs`) : PATH, puis les dossiers Homebrew (Apple Silicon et Intel)."""
    found = shutil.which(name)
    if found:
        return found
    return next((str(p) for d in _TOOL_DIRS if (p := Path(d) / name).is_file()), None)


def eps_to_png(data: bytes) -> bytes:
    """EPS -> PNG par Ghostscript en mode sûr (`-dSAFER`), 60 s au plus ; ArtError si Ghostscript manque ou échoue."""
    gs = find_tool("gs")
    if not gs:
        raise ArtError(tr("Installez Ghostscript (brew install ghostscript) pour importer des EPS."))
    with tempfile.TemporaryDirectory() as td:
        src, out = Path(td) / "in.eps", Path(td) / "out.png"
        src.write_bytes(data)
        try:
            subprocess.run([gs, "-dSAFER", "-dBATCH", "-dNOPAUSE", "-dQUIET", "-dEPSCrop", "-sDEVICE=pngalpha", "-r150",
                            f"-sOutputFile={out}", str(src)], check=True, timeout=GS_TIMEOUT_S, capture_output=True)
            return out.read_bytes()
        except (subprocess.SubprocessError, OSError) as exc:
            raise ArtError(tr("EPS illisible par Ghostscript.")) from exc


def _open_raster(data: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                raise ArtError(tr("Image trop grande, refusée."))
            im.seek(0)                                         # GIF animé : première image
            return im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ArtError(tr("Image illisible.")) from exc


def to_image(data: bytes, rasterize_svg: Callable[[str], Image.Image] | None) -> tuple[Image.Image, str, bytes, list[str]]:
    """Contrôle puis rastérisation : (image RGBA, type, octets à garder comme original, avertissements)."""
    if len(data) > MAX_BYTES:
        raise ArtError(tr("Fichier trop volumineux, refusé."))
    kind = sniff(data)
    if not kind:
        raise ArtError(tr("Format non reconnu : ce fichier n'est ni un SVG ni une image."))
    if kind == "svg":
        clean, warnings = safe_svg(data)
        if rasterize_svg is None:
            raise ArtError(tr("Rendu SVG indisponible."))
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "art.svg"
            f.write_bytes(clean)
            try:
                img = rasterize_svg(str(f))
            except ValueError as exc:
                raise ArtError(str(exc)) from exc
        return img, kind, clean, warnings
    if kind == "eps":
        return _open_raster(eps_to_png(data)), kind, data, []
    return _open_raster(data), kind, data, []


def vectorize_to_trio(img: Image.Image, folder: str | Path, name: str, *, cancel=None) -> dict[str, Path]:
    """Vectorisation avec les réglages par défaut (plus grand côté = 100 mm), puis trio EXP + INF + BMP dans `folder`."""
    w, h = img.size
    params = DigitizeParams(width_mm=SIDE_MM * w / max(w, h, 1))
    try:
        _src, pat = digitize(img, params)
    except ValueError as exc:
        raise ArtError(tr("Ce dessin ne donne aucun point de broderie.")) from exc
    n = pat.count_stitch_commands(pe.STITCH)
    if n == 0:
        raise ArtError(tr("Ce dessin ne donne aucun point de broderie."))
    if n > MAX_POINTS:
        raise ArtError(tr("Dessin trop détaillé : {n} points (au plus {max}).", n=n, max=MAX_POINTS))
    threads = [PaletteEntry(int(t.color) & 0xFFFFFF) for t in pat.threadlist] or None
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "art.exp"
        tmp.write_bytes(build_exp(pat).data)
        prep = prepare_trio(tmp, threads, cancel=cancel)
    dest = Path(folder)
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ArtError(tr("Écriture impossible : {error}", error=exc.strerror or exc)) from exc
    return _write_trio(dest, sanitize_name(name), prep.payload, cancel)[1]


def import_art(data: bytes, folder: str | Path, name: str, *, originals: Path, known: frozenset[str] = frozenset(),
               rasterize_svg: Callable[[str], Image.Image] | None = None, cancel=None) -> Imported:
    """Chaîne complète pour un fichier déjà téléchargé. `known` : empreintes déjà dans la collection (lues par
    l'appelant dans le fil de l'interface) ; `originals` : dossier où garder la copie nettoyée."""
    sha = hashlib.sha256(data).hexdigest()
    if sha in known:
        return Imported({}, "", sha, sniff(data), 0, 0, None)
    img, kind, keep, warnings = to_image(data, rasterize_svg)
    if cancel is not None and cancel.is_set():
        raise ArtError(tr("Téléchargement annulé."))
    files = vectorize_to_trio(img, folder, name, cancel=cancel)
    if cancel is not None and cancel.is_set():           # annulé pendant l'écriture : pas de trio orphelin
        for p in files.values():
            p.unlink(missing_ok=True)
        raise ArtError(tr("Téléchargement annulé."))
    original: Path | None = originals / f"{sha}.{kind}"
    try:
        originals.mkdir(parents=True, exist_ok=True)
        original.write_bytes(keep)
    except OSError:
        original = None                                        # shortcut: copie facultative, seul « Revectoriser » en dépend
    exp_sha = hashlib.sha256(files[".EXP"].read_bytes()).hexdigest()
    return Imported(files, exp_sha, sha, kind, img.width, img.height, original, tuple(warnings))
