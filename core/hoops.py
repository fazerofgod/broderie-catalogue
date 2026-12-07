"""« Mes cerceaux » : catalogue des cerceaux, cerceaux possédés, cerceaux personnalisés (sans Qt).

SOURCE DES DIMENSIONS : uniquement `core.machine.PROFILE` (BERNINA B 570 QE : « Ovale grand » 255×145,
« Midi » 265×165, « Jumbo » 400×150, zones de broderie en mm). Aucune dimension n'est inventée ici ; le code
ne dit pas quels cerceaux sont LIVRÉS avec la machine : par défaut tous ceux du profil sont donc possédés.

Réglages GLOBAUX (voir `core.settings.GLOBAL_KEYS`) :
- `hoops_owned`  : liste de noms de cerceaux possédés (catalogue ou personnalisés) ; absent = voir ci-dessous ;
- `hoops_custom` : liste de {name, width, height} (zone de broderie en mm) ajoutés par l'utilisateur ;
- `hoop_templates` (HÉRITAGE, `send_dialog.KEY_HOOPS`) : ancienne liste de gabarits {name, width, height}.
  Rétrocompatibilité : tant que `hoops_owned` est absent et que `hoop_templates` est non vide, les cerceaux
  possédés sont exactement ces gabarits. Les gabarits absents du profil sont des cerceaux personnalisés ;
  ils restent possédés même si `hoops_owned` existe (le dialogue de correction en ajoute ainsi).

`bind(settings)` mémorise les réglages et applique le profil aux cadres ACTIFS (`machine.set_active`) : tout
le code qui lit `machine.active()` (alertes, corrections, envoi, `machine.check_dims`) suit. Rappeler
`apply()` après toute modification des réglages faite hors de ce module.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from core.i18n import tr
from core import machine
from core.machine import Hoop

KEY_OWNED = "hoops_owned"
KEY_CUSTOM = "hoops_custom"
KEY_LEGACY = "hoop_templates"
MAX_NAME = 40
MAX_MM = 2000.0                  # borne de sécurité d'une saisie
_EPS = 1e-9

_settings: Any = None


@dataclass(frozen=True)
class HoopInfo:
    hoop: Hoop
    owned: bool
    custom: bool                  # ajouté par l'utilisateur (absent du profil machine)


@dataclass(frozen=True)
class HoopFit:
    hoop: Hoop
    rotated: bool                 # le dessin doit être tourné de 90° pour entrer
    fill_pct: float               # aire du dessin / aire de la zone de broderie, en %


def bind(settings) -> None:
    """Mémorise les réglages (façade `get/set`) et applique le profil. `None` : détache (profil d'origine)."""
    global _settings
    _settings = settings
    apply()


def _get(settings, key: str):
    settings = settings if settings is not None else _settings
    if settings is None:
        return None
    try:
        return settings.get(key)
    except Exception:  # noqa: BLE001 - réglages indisponibles (base fermée) : valeurs par défaut
        return None


def _parse(raw) -> list[Hoop]:
    out: list[Hoop] = []
    for h in raw or []:
        try:
            w, ht = float(h["width"]), float(h["height"])
            name = str(h["name"]).strip()[:MAX_NAME]
        except (KeyError, TypeError, ValueError):
            continue
        if name and 0 < w <= MAX_MM and 0 < ht <= MAX_MM:
            out.append(Hoop(name, w, ht))
    return out


def _same(a: Hoop, b: Hoop) -> bool:
    return a.name == b.name and abs(a.width_mm - b.width_mm) < _EPS and abs(a.height_mm - b.height_mm) < _EPS


def _dump(hoops: list[Hoop]) -> list[dict]:
    return [{"name": h.name, "width": h.width_mm, "height": h.height_mm} for h in hoops]


def catalogue(settings=None) -> list[HoopInfo]:
    """Tous les cerceaux connus (profil machine, personnalisés, gabarits hérités) avec leur état « possédé »."""
    base = list(machine.PROFILE.hoops)
    custom = [h for h in _parse(_get(settings, KEY_CUSTOM)) if not any(_same(h, b) for b in base)]
    legacy = _parse(_get(settings, KEY_LEGACY))
    legacy_extra = [h for h in legacy if not any(_same(h, b) for b in base + custom)]
    names = {h.name for h in base}
    all_h: list[tuple[Hoop, bool]] = [(h, False) for h in base]
    for h in custom + legacy_extra:
        if h.name in names:                       # nom déjà pris : le premier gagne
            continue
        names.add(h.name)
        all_h.append((h, True))
    owned_raw = _get(settings, KEY_OWNED)
    if isinstance(owned_raw, list):
        wanted = {str(n) for n in owned_raw}
        legacy_names = {h.name for h in legacy_extra}
        owned = lambda h: h.name in wanted or h.name in legacy_names        # noqa: E731
    elif legacy:
        owned = lambda h: any(_same(h, x) for x in legacy)                  # noqa: E731
    else:
        owned = lambda h: True                                              # noqa: E731
    return [HoopInfo(h, owned(h), c) for h, c in all_h]


def owned(settings=None) -> tuple[Hoop, ...]:
    """Cerceaux possédés. Jamais vide : si l'utilisateur n'en a coché aucun, le profil complet sert de repli."""
    if not isinstance(_get(settings, KEY_OWNED), list):
        legacy = _parse(_get(settings, KEY_LEGACY))
        if legacy:                                  # héritage : les gabarits tels quels (comportement historique)
            return tuple(legacy)
    got = tuple(i.hoop for i in catalogue(settings) if i.owned)
    return got or tuple(machine.PROFILE.hoops)


def profile(settings=None) -> machine.MachineProfile:
    """Profil machine restreint aux cerceaux possédés."""
    base = machine.PROFILE
    return machine.MachineProfile(base.name, owned(settings), base.read_formats, base.observed_max_points,
                                  base.center_tolerance_mm)


def apply(settings=None) -> machine.MachineProfile:
    """Applique le profil aux cadres actifs (`machine.set_active`) ; le retourne."""
    prof = profile(settings)
    machine.set_active(None if _same_hoops(prof.hoops, machine.PROFILE.hoops) else prof)
    return prof


def _same_hoops(a: tuple[Hoop, ...], b: tuple[Hoop, ...]) -> bool:
    return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))


def fits(w_mm: float, h_mm: float, rotation_allowed: bool = True, settings=None) -> HoopFit | None:
    """Plus petit cerceau POSSÉDÉ contenant un dessin de w×h mm, ou None."""
    if w_mm is None or h_mm is None or w_mm <= 0 or h_mm <= 0:
        return None
    prof = profile(settings)
    hp, rot = machine._fit(w_mm, h_mm, prof, rotation_allowed)
    if hp is None:
        return None
    return HoopFit(hp, rot, round(100.0 * w_mm * h_mm / hp.area, 1))


# --- modification (utilisée par les Réglages) ---------------------------------------------------------------------
def _store(settings, key: str, value) -> None:
    settings = settings if settings is not None else _settings
    if settings is None:
        raise RuntimeError("core.hoops : réglages non liés (bind)")
    settings.set(key, value)


def set_owned(names: list[str], settings=None) -> None:
    """Définit les cerceaux possédés (noms du catalogue ; noms inconnus ignorés) et applique le profil."""
    known = {i.hoop.name for i in catalogue(settings)}
    _store(settings, KEY_OWNED, [n for n in dict.fromkeys(names) if n in known])
    apply(settings)


def validate_custom(name: str, w_mm: float, h_mm: float, settings=None) -> str | None:
    """Message d'erreur (français) ou None."""
    name = (name or "").strip()
    if not name:
        return tr("Donnez un nom au cerceau.")
    if len(name) > MAX_NAME:
        return tr("Le nom est limité à {max} caractères.", max=MAX_NAME)
    try:
        w, h = float(w_mm), float(h_mm)
    except (TypeError, ValueError):
        return tr("Les dimensions doivent être des nombres.")
    if not (0 < w <= MAX_MM and 0 < h <= MAX_MM):
        return tr("Les dimensions doivent être comprises entre 0 et {max} mm.", max=f"{MAX_MM:g}")
    if any(i.hoop.name.casefold() == name.casefold() for i in catalogue(settings)):
        return tr("Un cerceau porte déjà ce nom.")
    return None


def add_custom(name: str, w_mm: float, h_mm: float, settings=None) -> str | None:
    """Ajoute un cerceau personnalisé (zone de broderie en mm) ET le déclare possédé. Retourne une erreur ou None."""
    err = validate_custom(name, w_mm, h_mm, settings)
    if err:
        return err
    name = name.strip()
    cur = _parse(_get(settings, KEY_CUSTOM))
    cur.append(Hoop(name, float(w_mm), float(h_mm)))
    owned_raw = _get(settings, KEY_OWNED)
    if isinstance(owned_raw, list):
        _store(settings, KEY_OWNED, [*owned_raw, name])
    elif _parse(_get(settings, KEY_LEGACY)):         # hérité : figer l'état actuel avant d'ajouter
        _store(settings, KEY_OWNED, [i.hoop.name for i in catalogue(settings) if i.owned] + [name])
    _store(settings, KEY_CUSTOM, _dump(cur))
    apply(settings)
    return None


def remove_custom(name: str, settings=None) -> bool:
    """Supprime un cerceau personnalisé (aussi des gabarits hérités). Les cerceaux du profil ne se suppriment pas."""
    if any(h.name == name for h in machine.PROFILE.hoops):
        return False
    custom = _parse(_get(settings, KEY_CUSTOM))
    legacy = _parse(_get(settings, KEY_LEGACY))
    if not any(h.name == name for h in custom + legacy):
        return False
    if any(h.name == name for h in custom):
        _store(settings, KEY_CUSTOM, _dump([h for h in custom if h.name != name]))
    if any(h.name == name for h in legacy):
        _store(settings, KEY_LEGACY, _dump([h for h in legacy if h.name != name]))
    owned_raw = _get(settings, KEY_OWNED)
    if isinstance(owned_raw, list):
        _store(settings, KEY_OWNED, [n for n in owned_raw if n != name])
    apply(settings)
    return True


def reset(settings=None, keep_custom: bool = False) -> None:
    """Retour aux valeurs d'origine : tous les cerceaux du profil possédés ; plus aucun personnalisé,
    sauf `keep_custom` (« Rétablir » de la page Machine : les cerceaux saisis ne sont pas perdus)."""
    for key in (KEY_OWNED,) if keep_custom else (KEY_OWNED, KEY_CUSTOM, KEY_LEGACY):
        if _get(settings, key) is not None:
            _store(settings, key, None)
    apply(settings)
