"""Profil machine BERNINA B 570 QE et contrôle de compatibilité d'un EXP (sans Qt)."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable

from core import contract
from core.formats.exp import iter_exp
from core.i18n import tr


@dataclass(frozen=True)
class Hoop:
    name: str
    width_mm: float
    height_mm: float

    @property
    def area(self) -> float:
        return self.width_mm * self.height_mm


@dataclass(frozen=True)
class MachineProfile:
    name: str
    hoops: tuple[Hoop, ...]
    read_formats: tuple[str, ...]
    observed_max_points: int
    center_tolerance_mm: float = 1.5


# Formats annoncés lus par la machine ; aucune limite de points documentée trouvée (aucune inventée) :
# 72938 = maximum observé dans la bibliothèque existante, simple seuil d'avertissement.
BERNINA_B570QE = MachineProfile(
    name="BERNINA B 570 QE",
    hoops=(Hoop("Ovale grand", 255, 145), Hoop("Midi", 265, 165), Hoop("Jumbo", 400, 150)),
    read_formats=("EXP", "DST", "PES", "PEC", "JEF", "SEW", "PCS", "XXX"),
    observed_max_points=72938,
)
PROFILE = BERNINA_B570QE
_active: MachineProfile = PROFILE


def set_active(profile: MachineProfile | None) -> None:
    """Cadres ACTIFS (Réglages : gabarits de l'utilisateur) ; None = profil d'origine."""
    global _active
    _active = profile or PROFILE


def active() -> MachineProfile:
    return _active


@dataclass
class CompatReport:
    level: str = "ok"                       # 'ok' | 'warning' | 'error'
    issues: list[str] = field(default_factory=list)
    hoop: str | None = None

    def _add(self, level: str, msg: str) -> None:
        self.issues.append(msg)
        if level == "error" or (level == "warning" and self.level == "ok"):
            self.level = level


def _fit(w: float, h: float, profile: MachineProfile, rotation: bool = True) -> tuple[Hoop | None, bool]:
    """Plus petit cadre contenant le dessin ; booléen vrai si l'orientation tournée est nécessaire.
    `rotation=False` : seule l'orientation d'origine est admise."""
    best: tuple[float, Hoop, bool] | None = None
    for hp in profile.hoops:
        for rot, (hw, hh) in ((False, (hp.width_mm, hp.height_mm)), (True, (hp.height_mm, hp.width_mm))):
            if rot and not rotation:
                continue
            if w <= hw + 1e-9 and h <= hh + 1e-9:
                key = hp.area
                if best is None or (key, rot) < (best[0], best[2]):
                    best = (key, hp, rot)
    return (None, False) if best is None else (best[1], best[2])


def check_dims(width_mm: float, height_mm: float, profile: MachineProfile | None = None) -> CompatReport:
    """Compatibilité des dimensions seules (sans lire le fichier). Sans profil : cadres ACTIFS
    (`active()` : « Mes cerceaux » via `core.hoops`)."""
    profile = profile or active()
    rep = CompatReport()
    hp, rot = _fit(width_mm, height_mm, profile)
    if hp is None:
        big = max(profile.hoops, key=lambda h: h.area)
        rep._add("error", tr("Dessin de {w:.1f} × {h:.1f} mm hors de tous les cadres (maximum {mw:g} × {mh:g} mm).",
                          w=width_mm, h=height_mm, mw=big.width_mm, mh=big.height_mm))
        return rep
    rep.hoop = f"{hp.name} {hp.width_mm:g}×{hp.height_mm:g}"
    if rot:
        rep._add("warning", tr("À tourner de 90° pour entrer dans le cadre {name}.", name=hp.name))
    return rep


def check_exp(data: bytes, name: str | None = None, profile: MachineProfile | None = None) -> CompatReport:
    profile = profile or active()
    rep = CompatReport()
    if not data:
        rep._add("error", tr("Fichier vide."))
        return rep
    if len(data) % 2:
        rep._add("error", tr("Fichier tronqué : longueur impaire."))
    if len(data) > contract.MAX_UPLOAD_DEFAULT:
        rep._add("error", tr("Fichier trop gros ({size} octets, maximum {max}).", size=len(data),
                          max=contract.MAX_UPLOAD_DEFAULT))
    if name is not None:
        msg = contract.validate_name(name)
        if msg:
            rep._add("warning", tr("{msg} Renommage nécessaire.", msg=msg))
    other: set[int] = set()
    legacy: set[int] = set()
    i, n = 0, len(data)
    truncated = False
    while i < n:
        if data[i] == 0x80:
            if i + 3 >= n:
                truncated = True
                break
            code = data[i + 1]
            if code in (0x02, 0x80):
                legacy.add(code)
            elif code not in (0x04, 0x01):
                other.add(code)
            i += 4
        else:
            if i + 1 >= n:
                truncated = True
                break
            i += 2
    if truncated and len(data) % 2 == 0:
        rep._add("error", tr("Fichier tronqué : enregistrement de contrôle incomplet."))
    for c in sorted(legacy):
        rep._add("warning", tr("Code 80 {c:02X} présent (toléré dans des EXP existants, non garanti).", c=c))
    for c in sorted(other):
        rep._add("warning", tr("Code de contrôle inconnu 80 {c:02X}.", c=c))
    xs: list[float] = []
    ys: list[float] = []
    for kind, x, y in iter_exp(data, []):
        if kind == "stitch":
            xs.append(x)
            ys.append(y)
    if not xs:
        rep._add("error", tr("Aucun point cousu."))
        return rep
    if len(xs) > profile.observed_max_points:
        rep._add("warning", tr("{n} points : au-delà du maximum observé ({max}) ; aucune limite machine documentée.",
                            n=len(xs), max=profile.observed_max_points))
    w, h = (max(xs) - min(xs)) / 10.0, (max(ys) - min(ys)) / 10.0
    cx, cy = (max(xs) + min(xs)) / 20.0, (max(ys) + min(ys)) / 20.0
    if max(abs(cx), abs(cy)) > profile.center_tolerance_mm:
        rep._add("warning", tr("Dessin non centré (décalage {cx:.1f} ; {cy:.1f} mm).", cx=cx, cy=cy))
    dims = check_dims(w, h, profile)
    rep.hoop = dims.hoop
    for msg in dims.issues:
        rep._add("error" if dims.level == "error" else "warning", msg)
    return rep


def machine_name(title: str, taken: Iterable[str] = ()) -> str:
    """Nom de fichier valide pour la machine (ASCII, 32 caractères au plus, .EXP), unique parmi `taken`."""
    ascii_ = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", ascii_).strip("_-")
    if base.upper().endswith(".EXP"):
        base = base[:-4].strip("_-")
    base = base[:28] or "MOTIF"
    used = {t.upper() for t in taken}
    cand, k = base, 1
    while True:
        name = f"{cand}.EXP"
        if name.upper() not in used and contract.validate_name(name) is None:
            return name
        k += 1
        suffix = f"_{k}"
        cand = base[:32 - len(suffix)] + suffix
