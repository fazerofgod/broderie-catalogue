"""Palettes de fils : fichiers compagnons (.inf, .edr, .col), noms français, palette par défaut.

Priorité des sources : manuel > inf > edr/col > vp3 > pes > jef/hus > autres formats > défaut.
Une image compagne est associée au motif mais n'est jamais une palette automatique.
"""
from __future__ import annotations

import colorsys
import os
import struct
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from core.i18n import tr

PALETTE_EXTENSIONS = ("inf", "edr", "col")
IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "bmp")

# Rang d'une origine de couleur (plus petit = prioritaire). Origine inconnue : 'autres formats'.
_PRIORITY = {"manual": 0, "inf": 1, "edr": 2, "col": 2, "vp3": 3, "pes": 4, "jef": 5, "hus": 5}
_OTHER_RANK = 6
_DEFAULT_RANK = 9


def origin_rank(origin: str) -> int:
    if origin == "default":
        return _DEFAULT_RANK
    return _PRIORITY.get(origin, _OTHER_RANK)


class PaletteError(Exception):
    """Fichier de palette illisible (message en français)."""


@dataclass(frozen=True)
class PaletteEntry:
    rgb: int
    name: str | None = None
    brand: str | None = None
    ref: str | None = None


# --- noms français --------------------------------------------------------------------------
_NAMES: tuple[tuple[str, int], ...] = (
    ("Noir", 0x000000), ("Blanc", 0xFFFFFF), ("Gris clair", 0xC8C8C8), ("Gris", 0x808080),
    ("Gris foncé", 0x404040), ("Rouge", 0xE00000), ("Rouge foncé", 0x8B0000),
    ("Bordeaux", 0x6D0F2A), ("Rose", 0xF08CB4), ("Rose pâle", 0xFAD2DC), ("Fuchsia", 0xD0107C),
    ("Corail", 0xFF7F6B), ("Saumon", 0xF4A58A), ("Orange", 0xFF8000), ("Ocre", 0xC98A1A),
    ("Jaune", 0xFFE000), ("Jaune pâle", 0xFFF3A0), ("Or", 0xD4AF37), ("Beige", 0xE0C9A0),
    ("Crème", 0xFFF5DC), ("Marron", 0x8B5A2B), ("Brun foncé", 0x4A2C14), ("Kaki", 0x7C7A3A),
    ("Vert", 0x1E9E3C), ("Vert clair", 0x90E070), ("Vert foncé", 0x0B5A28),
    ("Vert olive", 0x6B8E23), ("Turquoise", 0x20C0C0), ("Bleu ciel", 0x87CEEB),
    ("Bleu", 0x1E50D2), ("Bleu marine", 0x10205A), ("Bleu roi", 0x2040C0),
    ("Violet", 0x7A2A9A), ("Mauve", 0xB070D0), ("Lavande", 0xC8B4E6),
)


def name_for_rgb(rgb: int) -> str:
    """Nom français de la couleur de la table la plus proche (distance RGB pondérée)."""
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    best, best_d = _NAMES[0][0], 1e18
    for name, ref in _NAMES:
        rr, rg, rb = (ref >> 16) & 255, (ref >> 8) & 255, ref & 255
        mean = (r + rr) / 2
        d = ((2 + mean / 256) * (r - rr) ** 2 + 4 * (g - rg) ** 2
             + (2 + (255 - mean) / 256) * (b - rb) ** 2)
        if d < best_d:
            best, best_d = name, d
    return best


def default_rgb(index: int) -> int:
    """Couleur n°`index` d'une palette déterministe et contrastée (pas d'un tour de teinte d'or)."""
    hue = (index * 0.61803398875 + 0.08) % 1.0
    sat = (0.85, 0.65, 0.95)[index % 3]
    val = (0.80, 0.95, 0.60, 0.88)[index % 4]
    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return (round(r * 255) << 16) | (round(g * 255) << 8) | round(b * 255)


def clean_text(value: object) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", str(value)).replace("\x00", "").strip()
    return text or None


# --- .inf ----------------------------------------------------------------------------------------
def parse_inf(data: bytes) -> list[PaletteEntry]:
    """Adaptateur strict de `core.inf.read_inf` : liste des entrées, ou PaletteError si le fichier
    n'est pas lu intégralement (invalide ou partiel). Pour une lecture tolérante, utiliser read_inf."""
    from core.inf import INVALID, OK, read_inf
    info = read_inf(data)
    if info.status == INVALID:
        raise PaletteError(info.error or tr("Fichier .inf invalide."))
    if info.status != OK:
        raise PaletteError(tr("Fichier .inf incohérent : {detail}", detail=info.warnings[0] if info.warnings else tr("partiel")))
    return info.entries()


def build_inf(entries: list[PaletteEntry]) -> bytes:
    """Écrit un .inf au format observé (utilisé par les données de démonstration)."""
    body = b""
    for i, e in enumerate(entries, 1):
        code = int(e.ref) if e.ref and e.ref.isdigit() else 0
        txt = (e.brand or "").encode("cp1252", "replace") + b"\x00" \
            + (e.name or "").encode("cp1252", "replace") + b"\x00"
        payload = struct.pack(">H", i) + bytes([(e.rgb >> 16) & 255, (e.rgb >> 8) & 255,
                                                e.rgb & 255]) + struct.pack(">H", code) + txt
        body += struct.pack(">H", len(payload) + 2) + payload
    return struct.pack(">IIII", 1, 8, len(body) + 16, len(entries)) + body


# --- .edr / .col -------------------------------------------------------------------------------
def parse_edr(data: bytes) -> list[PaletteEntry]:
    """Embird .edr : enregistrements de 4 octets (R, G, B, 0)."""
    if not data or len(data) % 4:
        raise PaletteError(tr("Fichier .edr invalide."))
    return [PaletteEntry((data[i] << 16) | (data[i + 1] << 8) | data[i + 2])
            for i in range(0, len(data), 4)]


def parse_col(data: bytes) -> list[PaletteEntry]:
    """Embird .col : texte « n » puis n lignes « référence,R,G,B »."""
    try:
        lines = data.decode("cp1252").splitlines()
        n = int(lines[0].strip())
        out = []
        for line in lines[1:1 + n]:
            ref, r, g, b = (p.strip() for p in line.split(",")[:4])
            rgb = (int(r) << 16) | (int(g) << 8) | int(b)
            if not 0 <= rgb <= 0xFFFFFF or any(not 0 <= int(v) <= 255 for v in (r, g, b)):
                raise ValueError
            out.append(PaletteEntry(rgb, ref=clean_text(ref)))
    except (ValueError, IndexError, UnicodeDecodeError) as exc:
        raise PaletteError(tr("Fichier .col invalide.")) from exc
    if n <= 0 or len(out) != n:
        raise PaletteError(tr("Fichier .col invalide."))
    return out


_PARSERS = {"inf": parse_inf, "edr": parse_edr, "col": parse_col}


def read_palette_file(path: str | os.PathLike) -> list[PaletteEntry]:
    ext = str(path).rsplit(".", 1)[-1].lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        raise PaletteError(tr("Type de palette non pris en charge."))
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise PaletteError(tr("Palette illisible : {reason}", reason=exc.strerror or exc)) from exc
    return parser(data)


# --- compagnons ------------------------------------------------------------------------------------
def _key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


@dataclass
class Companions:
    palettes: dict[str, str]          # extension -> chemin absolu (inf, edr, col)
    images: list[str]                 # chemins absolus


class CompanionFinder:
    """Compagnons d'un motif : même dossier ET même nom (NFC, casse ignorée), rien d'autre."""

    def __init__(self) -> None:
        self._dirs: dict[str, dict[str, list[tuple[str, str]]]] = {}
        self._lock = threading.Lock()

    def _listing(self, directory: str) -> dict[str, list[tuple[str, str]]]:
        with self._lock:
            return self._listing_locked(directory)

    def _listing_locked(self, directory: str) -> dict[str, list[tuple[str, str]]]:
        cached = self._dirs.get(directory)
        if cached is None:
            cached = {}
            try:
                with os.scandir(directory) as it:
                    for e in it:
                        if e.name.startswith(".") or "." not in e.name:
                            continue
                        stem, ext = e.name.rsplit(".", 1)
                        cached.setdefault(_key(stem), []).append((ext.lower(), e.path))
            except OSError:
                pass
            if len(self._dirs) > 256:
                self._dirs.clear()
            self._dirs[directory] = cached
        return cached

    def find(self, pattern_path: str) -> Companions:
        directory, filename = os.path.split(pattern_path)
        stem = filename.rsplit(".", 1)[0]
        palettes: dict[str, str] = {}
        images: list[str] = []
        for ext, full in sorted(self._listing(directory).get(_key(stem), []), key=lambda t: t[1]):
            if ext in PALETTE_EXTENSIONS:
                palettes.setdefault(ext, full)
            elif ext in IMAGE_EXTENSIONS:
                images.append(full)
        return Companions(palettes, images)


def match_palette(entries: list[PaletteEntry], block_count: int,
                  nonempty_indexes: list[int]) -> dict[int, PaletteEntry] | None:
    """Associe une palette aux blocs : n == nb de blocs (index) ou nb de blocs non vides."""
    n = len(entries)
    if n == block_count:
        return dict(enumerate(entries))
    if n == len(nonempty_indexes):
        return dict(zip(nonempty_indexes, entries))
    return None
