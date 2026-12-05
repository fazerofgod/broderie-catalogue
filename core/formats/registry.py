"""Registre des formats de broderie pris en charge."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FormatInfo:
    ext: str
    label: str
    previewable: bool = True
    note: str = ""


_FORMATS = (
    FormatInfo("dst", "Tajima DST", note="sans couleurs : palette approximative"),
    FormatInfo("emd", "Elna EMD", note="sans couleurs : palette approximative"),
    FormatInfo("exp", "Melco EXP", note="sans couleurs : palette approximative"),
    FormatInfo("hus", "Husqvarna HUS"),
    FormatInfo("jef", "Janome JEF"),
    FormatInfo("pcs", "Pfaff PCS", note="couleurs peu fiables"),
    FormatInfo("pec", "Brother PEC"),
    FormatInfo("pes", "Brother PES"),
    FormatInfo("sew", "Janome SEW"),
    FormatInfo("shv", "Husqvarna SHV"),
    FormatInfo("vip", "Pfaff VIP", previewable=False,
               note="listé, non prévisualisable (format non pris en charge)"),
    FormatInfo("vp3", "Pfaff VP3"),
    FormatInfo("xxx", "Singer XXX", note="couleurs peu fiables"),
)

FORMATS: dict[str, FormatInfo] = {f.ext: f for f in _FORMATS}
EXTENSIONS: tuple[str, ...] = tuple(FORMATS)

KEY_MACHINE_FORMAT = "machine_format"   # réglage global : format proposé par défaut (l'envoi Bernina reste en EXP)


def machine_format(settings) -> str:
    """Format par défaut de la machine (réglage), « exp » si absent ou inconnu."""
    v = str(settings.get(KEY_MACHINE_FORMAT, "exp") or "exp").lower()
    return v if v in FORMATS else "exp"


def extension_of(name: str) -> str:
    """Extension en minuscules, sans le point (« » s'il n'y en a pas)."""
    base = name.rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


def is_pattern_name(name: str) -> bool:
    """Fichier de motif : extension connue et nom non caché (« .x », « ._x »)."""
    base = name.rsplit("/", 1)[-1]
    return not base.startswith(".") and extension_of(base) in FORMATS


def is_previewable(ext: str) -> bool:
    info = FORMATS.get(ext.lower())
    return bool(info and info.previewable)
