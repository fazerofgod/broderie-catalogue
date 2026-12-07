"""Lecture tolérante des fichiers .INF BERNINA (palette de fils compagnon d'un .EXP).

`read_inf` ne lève jamais pour un contenu malformé : il renvoie un `InfInfo` dont `status` vaut
« ok » (lecture complète), « partial » (entrées lisibles mais fichier tronqué / incohérent) ou
« invalid » (rien d'exploitable). Deux formats : binaire BERNINA (observé) et texte
« Youpi-INF » (``n=r,g,b;name=…;catalog=…``).
"""
from __future__ import annotations

import json
import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from core.i18n import tr, trn
from core.palettes import PaletteEntry, clean_text

OK, PARTIAL, INVALID = "ok", "partial", "invalid"
MAX_BYTES = 1_000_000
KNOWN_BRANDS = ("Isacord", "Mettler", "Madeira", "Sulky", "Robison-Anton", "Gunold", "Gütermann",
                "Marathon", "Brother", "BERNINA", "Floriani", "Exquisite", "Polyneon", "Poly X40",
                "Rheingold")
_BRAND_KEYS = {b.casefold() for b in KNOWN_BRANDS}
_GENERIC_NAME = re.compile(r"^\s*rgb\s*\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)\s*$", re.I)
_BIN_MAGIC = b"\x00\x00\x00\x01"


@dataclass(frozen=True)
class InfThread:
    index: int                      # ordre de couture, à partir de 1
    rgb: int
    name: str | None = None
    brand: str | None = None
    ref: str | None = None          # code catalogue / référence

    @property
    def hex(self) -> str:
        return f"#{self.rgb:06X}"


@dataclass(frozen=True)
class InfInfo:
    status: str
    threads: list[InfThread] = field(default_factory=list)
    format: str | None = None       # "binary" | "text" | None (non reconnu)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def color_count(self) -> int:
        return len(self.threads)

    def entries(self) -> list[PaletteEntry]:
        return [PaletteEntry(t.rgb, t.name, t.brand, t.ref) for t in self.threads]

    # --- persistance (colonnes companion_file.inf_*) ---------------------------------
    def threads_json(self) -> str:
        return json.dumps([[t.index, t.rgb, t.name, t.brand, t.ref] for t in self.threads],
                          ensure_ascii=False, separators=(",", ":"))

    @property
    def detail(self) -> str | None:
        return self.error if self.status == INVALID else ("\n".join(self.warnings) or None)

    @classmethod
    def from_row(cls, status: str, fmt: str | None, detail: str | None,
                 threads_json: str | None) -> "InfInfo":
        try:
            threads = [InfThread(int(i), int(rgb), n, b, r)
                       for i, rgb, n, b, r in json.loads(threads_json or "[]")]
        except (ValueError, TypeError):
            threads = []
        if status == INVALID:
            return cls(status, threads, fmt, [], detail)
        return cls(status, threads, fmt, detail.split("\n") if detail else [], None)


def _invalid(message: str, fmt: str | None = None) -> InfInfo:
    return InfInfo(INVALID, [], fmt, [], message)


def _finish(threads: list[InfThread], fmt: str, warnings: list[str]) -> InfInfo:
    status = PARTIAL if warnings and threads else OK
    if warnings and not threads:
        return InfInfo(INVALID, [], fmt, [], warnings[0])
    return InfInfo(status, threads, fmt, warnings, None)


# --- heuristique des champs texte ---------------------------------------------------------------------------
def _decode(raw: bytes) -> str | None:
    try:
        return clean_text(raw.decode("cp1252"))
    except UnicodeDecodeError:
        return None


def classify_strings(strings: list[str | None], code: int) -> tuple[str | None, str | None, str | None]:
    """(nom, marque, référence) d'après les chaînes d'une entrée et son code binaire."""
    ref = str(code) if code else None
    name = brand = None
    vals = list(strings)
    if len(vals) == 1:
        s = vals[0]
        if s is None:
            pass
        elif s.isdigit():
            ref = s
        elif s.casefold() in _BRAND_KEYS:
            brand = s
        elif not _GENERIC_NAME.match(s):
            name = s
    elif len(vals) >= 2:
        a, b = vals[0], vals[1]
        if a is not None and a.isdigit():
            ref = a
        else:
            brand = a
        if b is not None and not _GENERIC_NAME.match(b):
            name = b
    return name, brand, ref


# --- binaire ------------------------------------------------------------------------------------------------
def _parse_binary(data: bytes) -> InfInfo:
    if len(data) < 16:
        return _invalid(tr("Fichier .inf trop court."), "binary")
    n = struct.unpack(">I", data[12:16])[0]
    warnings: list[str] = []
    threads: list[InfThread] = []
    o = 16
    while len(threads) < n:
        if o + 2 > len(data):
            warnings.append(tr("Fichier tronqué : entrées manquantes."))
            break
        length = struct.unpack(">H", data[o:o + 2])[0]
        if length < 7:
            warnings.append(tr("Entrée {n} incohérente (longueur {length}) : lecture arrêtée.", n=len(threads) + 1, length=length))
            break
        if o + length > len(data):
            warnings.append(tr("Entrée {n} tronquée : lecture arrêtée.", n=len(threads) + 1))
            break
        rgb = int.from_bytes(data[o + 4:o + 7], "big")
        tail = data[o + 7:o + length]
        code = struct.unpack(">H", tail[:2])[0] if len(tail) >= 2 else 0
        parts = tail[2:].split(b"\x00")
        while parts and not parts[-1].strip():
            parts.pop()                 # terminateurs / remplissage final (texte illisible conservé)
        strings = [_decode(p) for p in parts]
        name, brand, ref = classify_strings(strings, code)
        threads.append(InfThread(len(threads) + 1, rgb, name, brand, ref))
        o += length
    if len(threads) == n and o != len(data):
        warnings.append(trn(len(data) - o, "{n} octet en trop à la fin du fichier.", "{n} octets en trop à la fin du fichier."))
    elif len(threads) < n:
        warnings.append(tr("{n} entrées annoncées, {read} lues.", n=n, read=len(threads)))
    if n == 0 and not warnings:
        return InfInfo(PARTIAL, [], "binary", [tr("Aucun fil dans le fichier.")], None)
    return _finish(threads, "binary", warnings)


# --- texte --------------------------------------------------------------------------------------------------
def _decode_text(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _parse_color(text: str) -> int | None:
    text = text.strip()
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", text)
    if m:
        return int(m.group(1), 16)
    parts = [p.strip() for p in text.split(",")]
    if len(parts) == 3 and all(p.isascii() and p.isdigit() and int(p) <= 255 for p in parts):
        return (int(parts[0]) << 16) | (int(parts[1]) << 8) | int(parts[2])
    return None


def _parse_text(text: str) -> InfInfo:
    warnings: list[str] = []
    entries: list[tuple[int, InfThread]] = []
    recognised = False
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line[0] in ";#":
            if line.startswith(";"):
                recognised = recognised or "inf" in line.casefold()
            continue
        if line.startswith("["):
            recognised = True
            continue
        key, sep, rest = line.partition("=")
        if not sep:
            warnings.append(tr("Ligne {n} ignorée (syntaxe).", n=lineno))
            continue
        fields = [p.strip() for p in rest.split(";")]
        rgb = _parse_color(fields[0])
        if rgb is None or not (key.strip().isascii() and key.strip().isdigit()):
            warnings.append(tr("Ligne {n} ignorée (couleur ou numéro illisible).", n=lineno))
            continue
        recognised = True
        opts = {}
        for f in fields[1:]:
            k, s, v = f.partition("=")
            if s:
                opts[k.strip().casefold()] = clean_text(v)
        name = opts.get("name")
        if name and _GENERIC_NAME.match(name):
            name = None
        ref = opts.get("catalog") or opts.get("code")
        entries.append((int(key), InfThread(0, rgb, name, opts.get("brand"), ref)))
    if not recognised:
        return _invalid(tr("Fichier .inf illisible (format non reconnu)."))
    entries.sort(key=lambda t: t[0])             # tri stable : ordre de couture = numéro
    threads = [InfThread(i, t.rgb, t.name, t.brand, t.ref) for i, (_, t) in enumerate(entries, 1)]
    if not threads and not warnings:
        return InfInfo(PARTIAL, [], "text", [tr("Aucun fil dans le fichier.")], None)
    return _finish(threads, "text", warnings)


# --- API ----------------------------------------------------------------------------------------------------
def read_inf(source: "str | os.PathLike | bytes | bytearray") -> InfInfo:
    """Lit un .inf (chemin ou octets). Ne lève jamais pour un contenu malformé."""
    try:
        if isinstance(source, (bytes, bytearray)):
            data = bytes(source)
        else:
            with open(source, "rb") as f:
                data = f.read(MAX_BYTES + 1)
        if not data:
            return _invalid(tr("Fichier .inf vide."))
        if len(data) > MAX_BYTES:
            return _invalid(tr("Fichier .inf trop volumineux."))
        if data.startswith(_BIN_MAGIC):
            return _parse_binary(data)
        text = _decode_text(data)
        if text is None:
            return _invalid(tr("Fichier .inf illisible (format non reconnu)."))
        return _parse_text(text)
    except OSError as exc:
        return _invalid(tr("Fichier .inf illisible : {reason}", reason=exc.strerror or exc))
    except Exception as exc:                      # filet : jamais d'exception pour un contenu malformé
        return _invalid(tr("Fichier .inf illisible : {reason}", reason=exc))
