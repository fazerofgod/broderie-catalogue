"""Variantes d'un même design (autres formats, images, palette .inf), sans Qt.

L'EXP reste le format envoyé à la machine et l'identité du motif ; les variantes ne servent qu'à
l'aperçu et à l'affichage des formats disponibles. Elles ne sont jamais hachées ni modifiées.
"""
from __future__ import annotations

import functools
import posixpath
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

EMB_EXTS = ("exp", "jef", "vp3", "vip", "pes", "pec", "dst", "xxx", "hus", "sew", "pcs", "shv",
            "emd")
IMAGE_EXTS = ("png", "jpg", "jpeg", "bmp", "gif", "webp", "tif", "tiff")
PALETTE_EXT = "inf"
# Ordre de préférence pour l'aperçu (vip, emd, dst : listés comme formats, jamais utilisés).
COLOR_RANK = ("vp3", "pes", "xxx", "jef", "sew", "hus", "shv", "pec", "pcs")
MAX_IMAGE_CANDIDATES = 3

KIND_EMB, KIND_PALETTE, KIND_IMAGE = "embroidery", "palette", "image"

_SPACES = re.compile(r"[\s_]+")
_NOT_DELIM = r"[^\s_\-.()]"       # mot entier : bordé par début/fin ou un délimiteur
_TOKEN = re.compile(rf"(?<!{_NOT_DELIM})(?:{'|'.join(EMB_EXTS)})(?!{_NOT_DELIM})")
_EMPTY_PARENS = re.compile(r"\(\s*\)")
_TEMP_CHILDREN = {"others", "converted", "duplicates"}


@dataclass(frozen=True)
class Variant:
    folder_id: int
    rel_path: str
    ext: str
    kind: str
    group_key: str
    size: int
    mtime_ns: int
    path: str = ""          # chemin absolu (renseigné au chargement de l'arbre)


@dataclass(frozen=True)
class PreviewSource:
    """Candidat d'aperçu. kind : « exp_inf » (path = .inf, l'EXP fournit les points),
    « color » (autre format de broderie), « image » ou « exp » (repli)."""
    kind: str
    path: str
    size: int
    mtime_ns: int
    same_dir: bool


def kind_of_ext(ext: str) -> str | None:
    """Type de variante d'une extension (sans point, minuscule) ; None si non gérée ou EXP."""
    if ext == "exp":
        return None
    if ext in EMB_EXTS:
        return KIND_EMB
    if ext == PALETTE_EXT:
        return KIND_PALETTE
    if ext in IMAGE_EXTS:
        return KIND_IMAGE
    return None


# --- normalisation --------------------------------------------------------------------------
def _norm(text: str) -> str:
    t = unicodedata.normalize("NFC", text).casefold()
    return _SPACES.sub(" ", unicodedata.normalize("NFC", t)).strip()


def _strip_tokens(segment: str) -> str:
    seg = _TOKEN.sub(" ", segment)
    seg = _EMPTY_PARENS.sub(" ", seg)
    return _SPACES.sub(" ", seg).strip()


@functools.lru_cache(maxsize=8192)
def dir_key(rel_dir: str) -> str:
    """Clé d'un dossier : « _Temporaire[/others…] » et jetons de format retirés."""
    segs = [_norm(s) for s in rel_dir.split("/") if s]
    out: list[str] = []
    i = 0
    while i < len(segs):
        if segs[i] == "temporaire":
            i += 2 if i + 1 < len(segs) and segs[i + 1] in _TEMP_CHILDREN else 1
            continue
        seg = _strip_tokens(segs[i])
        if seg:
            out.append(seg)
        i += 1
    return "/".join(out)


def stem_of(rel_path: str) -> str:
    return posixpath.splitext(posixpath.basename(rel_path))[0]


def norm_name(stem: str) -> str:
    return _norm(stem)


# Suffixe posé par la conversion quand le nom est pris (core/convert_job : « motif-EXP.EXP »,
# « motif-EXP2.EXP ») : ignoré pour que l'EXP converti rejoigne la carte de son original.
_CONVERTED_SUFFIX = re.compile(r"[-_ ]exp\d*$", re.IGNORECASE)


@functools.lru_cache(maxsize=65536)
def group_key(rel_path: str) -> str:
    """Clé de regroupement des formats d'un même design : dossier normalisé + « / » + nom."""
    stem = stem_of(rel_path)
    if rel_path.lower().endswith(".exp"):
        stem = _CONVERTED_SUFFIX.sub("", stem) or stem
    return f"{dir_key(posixpath.dirname(rel_path))}/{norm_name(stem)}"


# --- appariement ------------------------------------------------------------------------------
def image_owner(image_norm: str, pattern_norms: Iterable[str]) -> str | None:
    """Nom normalisé du motif auquel appartient l'image (nom identique, ou image commençant par le
    nom du motif + séparateur) ; le nom le plus long gagne."""
    best: str | None = None
    for p in pattern_norms:
        if not p:
            continue
        if image_norm == p or (image_norm.startswith(p) and image_norm[len(p)] in " -"):
            if best is None or len(p) > len(best):
                best = p
    return best


def attach_variants(exps: Iterable[tuple[int, str]],
                    variants: Iterable[Variant]) -> dict[tuple[int, str], tuple[Variant, ...]]:
    """Rattache les variantes aux EXP (clé : (folder_id, rel_path)). Une variante n'apparie que
    dans la même source. Formats : même group_key ; .inf et images : même dossier physique."""
    exps = list(exps)
    by_group: dict[tuple[int, str], list[tuple[int, str]]] = {}
    by_dir: dict[tuple[int, str], dict[str, tuple[int, str]]] = {}
    for fid, rel in exps:
        by_group.setdefault((fid, group_key(rel)), []).append((fid, rel))
        by_dir.setdefault((fid, posixpath.dirname(rel)), {}).setdefault(
            norm_name(stem_of(rel)), (fid, rel))
    out: dict[tuple[int, str], list[Variant]] = {}
    for v in sorted(variants, key=lambda v: (v.folder_id, v.rel_path)):
        if v.kind == KIND_EMB:
            for key in by_group.get((v.folder_id, v.group_key), ()):
                out.setdefault(key, []).append(v)
            continue
        names = by_dir.get((v.folder_id, posixpath.dirname(v.rel_path)))
        if not names:
            continue
        vn = norm_name(stem_of(v.rel_path))
        if v.kind == KIND_PALETTE:
            key = names.get(vn)
        else:
            owner = image_owner(vn, names)
            key = names[owner] if owner is not None else None
        if key is not None:
            out.setdefault(key, []).append(v)
    return {k: tuple(vs) for k, vs in out.items()}


def formats_of(variants: Iterable[Variant]) -> tuple[str, ...]:
    """« EXP » d'abord, puis les autres formats de broderie présents (uniques, triés)."""
    others = sorted({v.ext.upper() for v in variants if v.kind == KIND_EMB and v.ext != "exp"})
    return ("EXP", *others)


def preview_candidates(exp_rel: str, exp_path: str, exp_size: int,
                       variants: Iterable[Variant]) -> list[PreviewSource]:
    """Candidats d'aperçu ordonnés : (a) EXP + .inf, (b) formats couleur, (c) image, (d) EXP."""
    exp_dir, exp_norm = posixpath.dirname(exp_rel), norm_name(stem_of(exp_rel))
    vs = list(variants)
    out: list[PreviewSource] = []
    for v in sorted(vs, key=lambda v: v.rel_path):
        if v.kind == KIND_PALETTE:
            out.append(PreviewSource("exp_inf", v.path, v.size, v.mtime_ns, True))
            break
    colors = [v for v in vs if v.kind == KIND_EMB and v.ext in COLOR_RANK]
    same = lambda v: posixpath.dirname(v.rel_path) == exp_dir  # noqa: E731
    for v in sorted(colors, key=lambda v: (COLOR_RANK.index(v.ext), not same(v), v.rel_path)):
        out.append(PreviewSource("color", v.path, v.size, v.mtime_ns, same(v)))
    images = [v for v in vs if v.kind == KIND_IMAGE]
    images.sort(key=lambda v: (norm_name(stem_of(v.rel_path)) != exp_norm, v.rel_path))
    for v in images[:MAX_IMAGE_CANDIDATES]:
        out.append(PreviewSource("image", v.path, v.size, v.mtime_ns, True))
    out.append(PreviewSource("exp", exp_path, exp_size, 0, True))
    return out
