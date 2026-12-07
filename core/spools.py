"""Collection de bobines (« Couleurs »), COMMUNE à toutes les bibliothèques (sans Qt).

Stockage : un fichier JSON atomique `spools.json` (voir `core.paths.spools_path`, même isolement que
`settings.json` : BRODERIE_DATA_DIR, profil demo). La collection est le « stock » : elle ne contient que
ce que l'utilisateur saisit, importe ou ajoute depuis un nuancier de marque (`core.nuancier`), avec `qty`.

Format du fichier de stockage (version 1)::

    {"version": 1,
     "spools": [{"id": "<uuid hex>", "brand": "", "ref": "", "name": "", "hex": "#RRGGBB",
                 "note": "", "created": "2026-12-04T10:00:00Z", "favorite": false,
                 "qty": 1}],
     "aliases": {"<id fusionné>": "<id conservé>"}}

Format d'import/export (liste de couleurs partageable), version 1::

    {"format": "broderie-spools", "version": 1,
     "spools": [{"brand": "Isacord", "ref": "0020", "name": "Noir", "hex": "#000000", "note": ""}]}

À l'import sont tolérés : liste nue au lieu de l'objet, `hex` sans « # » ou à 3 chiffres, `rgb` sous la
forme [r, g, b] / « r,g,b » / entier, alias `reference|code`, `nom`, `marque`, `couleur`, champs manquants.
Une entrée sans couleur exploitable est ignorée (erreur signalée). Doublons : même marque + référence
(référence non vide) -> même bobine, sinon même hex + même nom. Un doublon existant est mis à jour par
les valeurs non vides importées (« updated ») ou ignoré s'il n'y a rien de nouveau (« skipped ») ; la
couleur (RGB) d'une bobine existante n'est JAMAIS modifiée par un import (comptée dans le rapport).

Robustesse : un fichier de collection illisible ou mal formé est mis de côté (`spools.<horodatage>.corrupt`)
et la collection démarre vide (jamais d'exception). Écritures : verrou `flock` sur `<fichier>.lock` et fusion
des changements faits entre-temps par un autre processus (fichier relu s'il a changé : mtime/taille).
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Sequence

try:                                    # verrou inter-processus (macOS/Linux) ; absent : sans verrou
    import fcntl
except ImportError:                     # pragma: no cover
    fcntl = None                        # type: ignore[assignment]

from core.i18n import tr, trn
from core import paths
from core.logging_setup import get_logger
from core.textutil import fold_text, normalize_spaces

log = get_logger("spools")

STORE_VERSION = 1
FORMAT_NAME = "broderie-spools"
FORMAT_VERSION = 1
MAX_IMPORT_BYTES = 8_000_000
MAX_TEXT = 120
MAX_SPOOLS = 20000
LOCK_TIMEOUT = 5.0                      # attente maximale du verrou de fichier (secondes)


class SpoolError(Exception):
    """Bobine invalide (message en français)."""


class _Corrupt(Exception):
    """Fichier de collection inutilisable (interne)."""


# --- couleurs ------------------------------------------------------------------------------------
_HEX = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")


def parse_color(value: object) -> int | None:
    """Couleur 0xRRGGBB depuis « #RRGGBB », « RRGGBB », « #RGB », [r, g, b], « r,g,b » ou un entier ;
    None si illisible."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 0xFFFFFF else None
    if isinstance(value, (list, tuple)):
        if len(value) != 3:
            return None
        try:
            parts = [int(v) for v in value]
        except (TypeError, ValueError):
            return None
        return _pack(parts)
    text = str(value).strip()
    m = _HEX.match(text)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return int(h, 16)
    parts_s = [p.strip() for p in text.strip("()[] ").split(",")]
    if len(parts_s) == 3 and all(p.isascii() and p.isdigit() for p in parts_s):
        return _pack([int(p) for p in parts_s])
    return None


def _pack(parts: list[int]) -> int | None:
    if any(not 0 <= p <= 255 for p in parts):
        return None
    return (parts[0] << 16) | (parts[1] << 8) | parts[2]


def hex_of(rgb: int) -> str:
    return f"#{rgb & 0xFFFFFF:06X}"


def rgb_to_lab(rgb: int) -> tuple[float, float, float]:
    """sRGB (D65) -> CIE L*a*b*."""
    def lin(c: int) -> float:
        v = c / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = lin((rgb >> 16) & 255), lin((rgb >> 8) & 255), lin(rgb & 255)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116
    fx, fy, fz = f(x), f(y), f(z)
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def delta_e2000(l1: tuple[float, float, float], l2: tuple[float, float, float]) -> float:
    """Distance perceptuelle CIE ΔE2000 entre deux couleurs Lab."""
    L1, a1, b1 = l1
    L2, a2, b2 = l2
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    cm = (c1 + c2) / 2
    g = 0.5 * (1 - math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)))
    a1p, a2p = (1 + g) * a1, (1 + g) * a2
    c1p, c2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if c1p else 0.0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if c2p else 0.0
    dl, dc = L2 - L1, c2p - c1p
    if c1p * c2p == 0:
        dh = 0.0
    else:
        dh = h2p - h1p
        dh = dh - 360 if dh > 180 else dh + 360 if dh < -180 else dh
    dH = 2 * math.sqrt(c1p * c2p) * math.sin(math.radians(dh) / 2)
    lp, cp = (L1 + L2) / 2, (c1p + c2p) / 2
    if c1p * c2p == 0:
        hp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hp = (h1p + h2p) / 2
    else:
        hp = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    t = (1 - 0.17 * math.cos(math.radians(hp - 30)) + 0.24 * math.cos(math.radians(2 * hp))
         + 0.32 * math.cos(math.radians(3 * hp + 6)) - 0.20 * math.cos(math.radians(4 * hp - 63)))
    sl = 1 + 0.015 * (lp - 50) ** 2 / math.sqrt(20 + (lp - 50) ** 2)
    sc, sh = 1 + 0.045 * cp, 1 + 0.015 * cp * t
    rt = (-2 * math.sqrt(cp ** 7 / (cp ** 7 + 25 ** 7))
          * math.sin(math.radians(60 * math.exp(-(((hp - 275) / 25) ** 2)))))
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * (dc / sc) * (dH / sh))


# shortcut: fil de dessus estimé = longueur cousue × 1,2 (ni densité ni canette) ; affiner avec des mesures réelles
THREAD_FACTOR = 1.2


def consumption_m(exp_bytes: bytes, assignments: dict[int, str] | None) -> dict[str, float]:
    """Fil consommé (m) par bobine pour un EXP : {id bobine: mètres}, blocs non attribués ignorés."""
    if not assignments:
        return {}
    from core.color_parts import parts
    from core.formats.exp import parse_exp
    out: dict[str, float] = {}
    for p in parts(parse_exp(exp_bytes)):
        sid = assignments.get(p.index)
        if sid:
            out[sid] = out.get(sid, 0.0) + p.length_mm / 1000 * THREAD_FACTOR
    return out


# --- modèle --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Spool:
    id: str
    brand: str = ""
    ref: str = ""
    name: str = ""
    rgb: int = 0
    note: str = ""
    created: str = ""
    favorite: bool = False
    qty: int = 1
    length_m: float | None = None      # longueur d'une bobine neuve (m), inconnue : None
    used_m: float = 0.0                # fil consommé sur la bobine entamée (m)

    @property
    def remaining_m(self) -> float | None:
        """Fil restant (qty × longueur − consommé), None si la longueur d'une bobine est inconnue."""
        return None if self.length_m is None else max(0.0, self.qty * self.length_m - self.used_m)

    @property
    def hex(self) -> str:
        return hex_of(self.rgb)

    @property
    def label(self) -> str:
        """Libellé court d'affichage : « Marque réf — nom » (parties vides omises)."""
        head = " ".join(p for p in (self.brand, self.ref) if p)
        return " — ".join(p for p in (head, self.name) if p) or self.hex

    def to_dict(self) -> dict:
        return {"id": self.id, "brand": self.brand, "ref": self.ref, "name": self.name, "hex": self.hex,
                "note": self.note, "created": self.created, "favorite": self.favorite,
                "qty": self.qty, "length_m": self.length_m, "used_m": self.used_m}

    @classmethod
    def from_dict(cls, d: dict) -> "Spool":
        rgb = parse_color(d.get("hex"))
        if rgb is None:
            raise SpoolError("couleur illisible")
        return cls(id=str(d.get("id") or uuid.uuid4().hex), brand=_txt(d.get("brand")), ref=_txt(d.get("ref")),
                   name=_txt(d.get("name")), rgb=rgb, note=_txt(d.get("note"), 500),
                   created=str(d.get("created") or ""), favorite=bool(d.get("favorite", False)),
                   qty=_qty(d.get("qty")), length_m=_meters(d.get("length_m"), None),
                   used_m=_meters(d.get("used_m"), 0.0))


@dataclass
class ImportReport:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)        # bobines ajoutées ou modifiées
    color_conflicts: int = 0            # couleurs différentes ignorées pour des bobines existantes

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        parts = [trn(self.added, "{n} ajoutée", "{n} ajoutées"),
                 trn(self.updated, "{n} mise à jour", "{n} mises à jour"),
                 trn(self.skipped, "{n} ignorée", "{n} ignorées")]
        if self.color_conflicts:
            parts.append(trn(self.color_conflicts, "{n} couleur différente ignorée pour des bobines existantes",
                             "{n} couleurs différentes ignorées pour des bobines existantes"))
        if self.errors:
            parts.append(trn(len(self.errors), "{n} erreur", "{n} erreurs"))
        return ", ".join(parts)


@dataclass(frozen=True)
class InfColor:
    """Couleur distincte trouvée dans des .INF (`count` = nombre d'occurrences)."""
    brand: str
    ref: str
    name: str
    rgb: int
    count: int = 1

    @property
    def hex(self) -> str:
        return hex_of(self.rgb)


def _txt(value: object, limit: int = MAX_TEXT) -> str:
    if value is None:
        return ""
    return normalize_spaces(str(value).replace("\x00", ""))[:limit]


def _qty(value: object) -> int:
    """Quantité en stock bornée à 1..999 (absente ou invalide : 1)."""
    try:
        return max(1, min(999, int(value)))  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return 1


def _meters(value: object, default: float | None) -> float | None:
    """Longueur en mètres bornée à 0..100 000 (absente ou invalide : `default`)."""
    try:
        v = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return default if math.isnan(v) else max(0.0, min(100_000.0, v))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dup_key(s: Spool) -> tuple:
    """Clé de doublon : marque + référence (si référence), sinon hex + nom."""
    if s.ref:
        return ("ref", fold_text(s.brand), fold_text(s.ref))
    return ("hex", s.rgb, fold_text(s.name))


def _haystack(s: Spool) -> str:
    return fold_text(" ".join((s.brand, s.ref, s.name, s.hex, s.hex[1:], s.note)))


# --- stockage ------------------------------------------------------------------------------------
class SpoolStore:
    """Collection thread-safe, persistée dans un JSON écrit atomiquement."""

    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path is not None else paths.spools_path()
        self._lock = threading.RLock()
        self._spools: dict[str, Spool] = {}
        self._aliases: dict[str, str] = {}
        self._base_spools: dict[str, Spool] = {}      # état connu du fichier (base de la fusion à 3 voies)
        self._base_aliases: dict[str, str] = {}
        self._sig: tuple[int, int] | None = None      # (mtime_ns, taille) du fichier au dernier chargement/écriture
        self._idx: dict[tuple, str] | None = None     # clé de doublon -> id (reconstruit à la demande)
        self.last_error: str | None = None            # dernière erreur d'écriture (None : tout va bien)
        self._load()

    # persistance
    def _stat_sig(self) -> tuple[int, int] | None:
        try:
            st = self.path.stat()
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def _read_disk(self) -> tuple[dict[str, Spool], dict[str, str]] | None:
        """Contenu du fichier ; None s'il n'existe pas ; lève `_Corrupt` s'il est inutilisable."""
        try:
            text = self.path.read_text(encoding="utf-8")
            data = json.loads(text)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, RecursionError, UnicodeDecodeError, MemoryError) as exc:
            raise _Corrupt(type(exc).__name__) from exc
        if not isinstance(data, dict):
            raise _Corrupt("racine non objet")
        raw_list = data.get("spools", [])
        if not isinstance(raw_list, list):
            raise _Corrupt("« spools » n'est pas une liste")
        spools_: dict[str, Spool] = {}
        bad = 0
        for raw in raw_list:
            if not isinstance(raw, dict):
                bad += 1
                continue
            try:
                s = Spool.from_dict(raw)
            except (SpoolError, AttributeError, TypeError, ValueError, RecursionError):
                bad += 1
                continue
            spools_[s.id] = s
        if bad:
            log.warning("Collection de bobines : %d entrée(s) invalide(s) ignorée(s)", bad)
        al = data.get("aliases")
        aliases = {str(k): str(v) for k, v in al.items()} if isinstance(al, dict) else {}
        return spools_, aliases

    def _quarantine(self, reason: str) -> None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = self.path.with_name(f"{self.path.stem}.{stamp}.corrupt")
        log.warning("Collection de bobines illisible (%s) : mise de côté, collection vide", reason)
        try:
            os.replace(self.path, dest)
        except OSError:
            pass

    def _load(self) -> None:
        """Charge le fichier ; ne lève jamais (fichier inutilisable : mis de côté, collection vide)."""
        sig = self._stat_sig()
        try:
            got = self._read_disk()
        except _Corrupt as exc:
            self._quarantine(str(exc))
            got, sig = None, None
        spools_, aliases = got if got is not None else ({}, {})
        self._spools, self._aliases = dict(spools_), dict(aliases)
        self._base_spools, self._base_aliases = dict(spools_), dict(aliases)
        self._sig = sig
        self._idx = None

    @contextlib.contextmanager
    def _file_lock(self):
        """Verrou exclusif inter-processus (flock sur `<fichier>.lock`) ; sans verrou (log) si indisponible."""
        fd = None
        if fcntl is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
                deadline = time.monotonic() + LOCK_TIMEOUT
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise OSError("délai d'attente du verrou dépassé") from None
                        time.sleep(0.02)
            except OSError as exc:
                log.warning("Verrou des bobines indisponible (%s) : écriture sans verrou", exc)
                if fd is not None:
                    os.close(fd)
                fd = None
        try:
            yield
        finally:
            if fd is not None:
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    def _merge_disk(self) -> None:
        """Si le fichier a changé depuis la dernière synchronisation (autre fenêtre) : le relit et y rejoue
        nos changements locaux (fusion à 3 voies : base connue / mémoire / disque)."""
        sig = self._stat_sig()
        if sig == self._sig:
            return
        try:
            got = self._read_disk()
        except _Corrupt as exc:
            log.warning("Collection de bobines modifiée mais illisible (%s) : version mémoire conservée", exc)
            self._sig = sig
            return
        disk_s, disk_a = got if got is not None else ({}, {})
        changed = {i: s for i, s in self._spools.items() if self._base_spools.get(i) != s}
        deleted = {i for i in self._base_spools if i not in self._spools}
        merged = dict(disk_s)
        merged.update(changed)
        for i in deleted:
            merged.pop(i, None)
        aliases = dict(disk_a)
        aliases.update({k: v for k, v in self._aliases.items() if self._base_aliases.get(k) != v})
        for k in self._base_aliases:
            if k not in self._aliases:
                aliases.pop(k, None)
        self._spools, self._aliases = merged, aliases
        self._base_spools, self._base_aliases = dict(disk_s), dict(disk_a)
        self._sig = sig
        self._idx = None

    def _refresh(self) -> None:
        """Avant une modification : prend en compte les changements faits par un autre processus."""
        with self._lock:
            self._merge_disk()

    def _flush(self) -> None:
        with self._lock, self._file_lock():
            self._merge_disk()
            payload = {"version": STORE_VERSION, "spools": [s.to_dict() for s in self._spools.values()],
                       "aliases": self._aliases}
            try:
                _atomic_write(self.path, json.dumps(payload, ensure_ascii=False, indent=2), strict=True)
            except OSError as exc:
                self.last_error = exc.strerror or type(exc).__name__
                log.error("Bobines non enregistrées (%s : %s)", type(exc).__name__, self.last_error)
                return
            self.last_error = None
            self._base_spools, self._base_aliases = dict(self._spools), dict(self._aliases)
            self._sig = self._stat_sig()

    def _put(self, s: Spool) -> None:
        """Insère/remplace une bobine en maintenant l'index de doublons (clé inchangée pour un remplacement
        de même identité : sinon l'index est invalidé par l'appelant)."""
        self._spools[s.id] = s
        if self._idx is not None:
            self._idx.setdefault(_dup_key(s), s.id)

    def _index(self) -> dict[tuple, str]:
        if self._idx is None:
            idx: dict[tuple, str] = {}
            for s in self._spools.values():
                idx.setdefault(_dup_key(s), s.id)
            self._idx = idx
        return self._idx

    # lecture
    def __len__(self) -> int:
        with self._lock:
            return len(self._spools)

    def get(self, spool_id: str | None) -> Spool | None:
        """Bobine par id (suit les fusions de doublons) ; None si inconnue/supprimée."""
        if not spool_id:
            return None
        with self._lock:
            sid = spool_id
            for _ in range(8):
                if sid in self._spools:
                    return self._spools[sid]
                if sid not in self._aliases:
                    return None
                sid = self._aliases[sid]
            return None

    def list(self, search: str | None = None, brand: str | None = None) -> list[Spool]:
        """Bobines triées (favorites, marque, référence naturelle, nom). `search` : tous les mots doivent
        figurer (casse/accents ignorés) dans marque, référence, nom, hex ou note ; `brand` : marque exacte
        (casse/accents ignorés, chaîne vide = sans marque)."""
        with self._lock:
            items = list(self._spools.values())
        if brand is not None:
            b = fold_text(normalize_spaces(brand))
            items = [s for s in items if fold_text(s.brand) == b]
        tokens = fold_text(normalize_spaces(search or "")).replace("#", "").split()
        if tokens:
            items = [s for s in items if all(t in _haystack(s) for t in tokens)]
        items.sort(key=lambda s: (not s.favorite, fold_text(s.brand), _natural(s.ref), fold_text(s.name)))
        return items

    def first_added(self, items: Sequence[Spool] | None = None) -> Spool | None:
        """Bobine la plus anciennement ajoutée (`created`, départage : ordre d'insertion) parmi `items` (toutes par défaut)."""
        with self._lock:
            order = {sid: i for i, sid in enumerate(self._spools)}
            pool = list(self._spools.values()) if items is None else list(items)
        return min(pool, key=lambda s: (s.created, order.get(s.id, 0)), default=None)

    def brands(self) -> list[str]:
        """Marques distinctes (non vides), triées ; la première graphie rencontrée est conservée."""
        seen: dict[str, str] = {}
        for s in self.list():
            if s.brand:
                seen.setdefault(fold_text(s.brand), s.brand)
        return sorted(seen.values(), key=fold_text)

    def find_duplicate(self, brand: str, ref: str, rgb: int | None = None, name: str = "") -> Spool | None:
        probe = Spool("", _txt(brand), _txt(ref), _txt(name), rgb or 0)
        if not probe.ref and rgb is None:
            return None
        with self._lock:
            sid = self._index().get(_dup_key(probe))
            return self._spools.get(sid) if sid is not None else None

    # écriture
    def add(self, *, rgb: int | str | Sequence[int], brand: str = "", ref: str = "", name: str = "",
            note: str = "", favorite: bool = False, merge: bool = True, qty: int = 1,
            length_m: float | None = None) -> Spool:
        """Ajoute une bobine. Avec `merge` (défaut), une bobine de même marque + référence (ou, sans
        référence, même hex + nom) est complétée et renvoyée au lieu d'être dupliquée."""
        color = parse_color(rgb)
        if color is None:
            raise SpoolError(tr("Couleur invalide (attendu #RRGGBB)."))
        length = _meters(length_m, None)
        if length is None:                  # conditionnement connu du nuancier de la marque
            try:
                from core import nuancier
                length = nuancier.default_length_m(brand, ref)
            except Exception:               # nuancier absent ou illisible : champ laissé vide
                length = None
        s = Spool(uuid.uuid4().hex, _txt(brand), _txt(ref), _txt(name), color, _txt(note, 500), _now(),
                  bool(favorite), _qty(qty), length)
        with self._lock:
            self._refresh()
            if len(self._spools) >= MAX_SPOOLS:
                raise SpoolError(tr("Collection pleine."))
            if merge:
                dup = self.find_duplicate(s.brand, s.ref, s.rgb, s.name)
                if dup is not None:
                    return self._fill(dup, s)
            self._put(s)
            self._flush()
            return s

    def _fill(self, old: Spool, new: Spool) -> Spool:
        """Complète les champs vides de `old` avec `new` (sans rien écraser)."""
        merged = replace(old, brand=old.brand or new.brand, name=old.name or new.name,
                         note=old.note or new.note, favorite=old.favorite or new.favorite,
                         length_m=old.length_m if old.length_m is not None else new.length_m)
        if merged != old:
            self._spools[old.id] = merged
            self._idx = None
            self._flush()
        return merged

    def update(self, spool_id: str, **changes) -> Spool:
        """Modifie brand/ref/name/rgb (ou hex)/note/favorite/qty ; l'id reste stable."""
        allowed = {"brand", "ref", "name", "rgb", "hex", "note", "favorite", "qty", "length_m", "used_m"}
        bad = set(changes) - allowed
        if bad:
            raise SpoolError(f"{'Champ inconnu' if len(bad) == 1 else 'Champs inconnus'} : {', '.join(sorted(bad))}.")
        with self._lock:
            self._refresh()
            cur = self.get(spool_id)
            if cur is None:
                raise SpoolError(tr("Bobine introuvable."))
            vals: dict = {}
            for k, v in changes.items():
                if k in ("rgb", "hex"):
                    c = parse_color(v)
                    if c is None:
                        raise SpoolError(tr("Couleur invalide (attendu #RRGGBB)."))
                    vals["rgb"] = c
                elif k == "favorite":
                    vals[k] = bool(v)
                elif k == "qty":
                    vals[k] = _qty(v)
                elif k in ("length_m", "used_m"):
                    vals[k] = _meters(v, None if k == "length_m" else 0.0)
                else:
                    vals[k] = _txt(v, 500 if k == "note" else MAX_TEXT)
            new = replace(cur, **vals)
            self._spools[cur.id] = new
            self._idx = None
            self._flush()
            return new

    def consume(self, spool_id: str, meters: float) -> Spool | None:
        """Déduit `meters` de la bobine (une seule écriture) : passe à la bobine neuve suivante quand la
        courante est épuisée ; dernière bobine : restant plafonné à 0. Sans longueur : cumul seul.
        Renvoie l'état après (None si bobine introuvable)."""
        add = _meters(meters, 0.0) or 0.0
        with self._lock:
            self._refresh()
            cur = self.get(spool_id)
            if cur is None:
                return None
            qty, used, ln = cur.qty, cur.used_m + add, cur.length_m
            if ln:
                while used >= ln and qty > 1:
                    qty, used = qty - 1, used - ln
                used = min(used, ln)
            new = replace(cur, qty=qty, used_m=used)
            if new != cur:
                self._spools[cur.id] = new
                self._idx = None
                self._flush()
            return new

    def delete(self, spool_id: str) -> bool:
        """Supprime la bobine d'identifiant `spool_id`. Un id d'ALIAS (bobine fusionnée) ne retire que l'alias :
        la bobine conservée n'est jamais supprimée par ce biais (l'alias est résolu seulement par `get`)."""
        with self._lock:
            self._refresh()
            if spool_id in self._spools:
                del self._spools[spool_id]
                self._aliases = {k: v for k, v in self._aliases.items() if v != spool_id and k != spool_id}
            elif spool_id in self._aliases:
                del self._aliases[spool_id]
            else:
                return False
            self._idx = None
            self._flush()
            return True

    def duplicate_groups(self) -> list[list[Spool]]:
        """Groupes de doublons (même marque + référence ; sans référence : même hex + nom)."""
        groups: dict[tuple, list[Spool]] = {}
        with self._lock:
            for s in sorted(self._spools.values(), key=lambda x: x.created):
                groups.setdefault(_dup_key(s), []).append(s)
        return [g for g in groups.values() if len(g) > 1]

    def merge_duplicates(self) -> dict[str, str]:
        """Fusionne les doublons existants dans la plus ancienne bobine du groupe (champs vides complétés,
        id conservé) ; les ids supprimés restent des alias résolus par `get`. Retourne {supprimé: conservé}."""
        out: dict[str, str] = {}
        with self._lock:
            self._refresh()
            for group in self.duplicate_groups():
                keep = group[0]
                for other in group[1:]:
                    keep = replace(keep, brand=keep.brand or other.brand, name=keep.name or other.name,
                                   note=keep.note or other.note, favorite=keep.favorite or other.favorite)
                    del self._spools[other.id]
                    out[other.id] = keep.id
                self._spools[keep.id] = keep
            if out:
                self._idx = None
                self._aliases.update(out)
                self._aliases = {k: self._final(v) for k, v in self._aliases.items()}
                self._flush()
        return out

    def _final(self, sid: str) -> str:
        for _ in range(8):
            if sid not in self._aliases:
                break
            sid = self._aliases[sid]
        return sid

    # proximité
    def nearest(self, rgb: int, k: int = 3, max_delta: float | None = None) -> list[tuple[Spool, float]]:
        """Les `k` bobines les plus proches de `rgb` (ΔE2000 en Lab), [(bobine, ΔE)] croissant.
        ΔE < 1 : indiscernable, ~2 : à peine visible, > 10 : couleur nettement différente."""
        target = rgb_to_lab(rgb)
        scored = [(s, delta_e2000(target, rgb_to_lab(s.rgb))) for s in self.list()]
        scored.sort(key=lambda t: t[1])
        if max_delta is not None:
            scored = [t for t in scored if t[1] <= max_delta]
        return scored[:max(0, k)]

    # import / export JSON
    def export_json(self, path: str | os.PathLike, ids: Iterable[str] | None = None) -> int:
        """Écrit la liste (toutes les bobines, ou celles de `ids`) ; retourne le nombre exporté."""
        wanted = None if ids is None else {s.id for i in ids if (s := self.get(i)) is not None}
        items = [s for s in self.list() if wanted is None or s.id in wanted]
        payload = {"format": FORMAT_NAME, "version": FORMAT_VERSION,
                   "spools": [{"brand": s.brand, "ref": s.ref, "name": s.name, "hex": s.hex, "note": s.note}
                              for s in items]}
        try:
            _atomic_write(Path(path), json.dumps(payload, ensure_ascii=False, indent=2), strict=True)
        except OSError as exc:
            raise SpoolError(tr("Export impossible : {reason}", reason=exc.strerror or exc)) from exc
        return len(items)

    def import_json(self, path: str | os.PathLike) -> ImportReport:
        """Importe un fichier de liste de couleurs. Ne lève jamais : tout problème devient une erreur du rapport."""
        rep = ImportReport()
        try:
            with open(path, "rb") as f:
                raw = f.read(MAX_IMPORT_BYTES + 1)
        except OSError as exc:
            rep.errors.append(tr("Fichier illisible : {reason}", reason=exc.strerror or exc))
            return rep
        if len(raw) > MAX_IMPORT_BYTES:
            rep.errors.append(tr("Fichier trop volumineux."))
            return rep
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            rep.errors.append(tr("Ce fichier n'est pas une liste de couleurs valide (JSON illisible)."))
            return rep
        except RecursionError:
            rep.errors.append(tr("Ce fichier n'est pas une liste de couleurs valide (JSON trop imbriqué)."))
            return rep
        except (TypeError, MemoryError):
            rep.errors.append(tr("Ce fichier n'est pas une liste de couleurs valide (JSON inexploitable)."))
            return rep
        if isinstance(data, dict):
            fmt = data.get("format")
            if fmt is not None and fmt != FORMAT_NAME:
                rep.errors.append(tr("Format « {fmt} » non reconnu (« {name} » attendu).", fmt=fmt, name=FORMAT_NAME))
                return rep
            ver = data.get("version", FORMAT_VERSION)
            if not isinstance(ver, int) or ver > FORMAT_VERSION:
                rep.errors.append(tr("Version {ver} non prise en charge (version {max} maximum).", ver=ver, max=FORMAT_VERSION))
                return rep
            items = data.get("spools", data.get("couleurs"))
        else:
            items = data
        if not isinstance(items, list):
            rep.errors.append(tr("Ce fichier ne contient pas de liste de bobines."))
            return rep
        now = _now()
        with self._lock:
            self._refresh()
            for n, raw_item in enumerate(items, 1):
                if not self._import_one(n, raw_item, rep, now):
                    rep.errors.append(tr("Plafond de {max} bobines atteint : {rest}.", max=MAX_SPOOLS,
                                         rest=trn(len(items) - n + 1, "{n} entrée non importée", "{n} entrées non importées")))
                    break
            if rep.added or rep.updated:
                self._flush()
        return rep

    def _import_one(self, n: int, item: object, rep: ImportReport, now: str = "") -> bool:
        """Traite une entrée ; False si le plafond est atteint (l'import doit s'arrêter)."""
        if not isinstance(item, dict):
            rep.errors.append(tr("Entrée {n} ignorée : objet attendu.", n=n))
            return True
        low = {str(k).casefold(): v for k, v in item.items()}
        rgb = None
        for key in ("hex", "rgb", "color", "couleur", "colour"):
            if key in low and (rgb := parse_color(low[key])) is not None:
                break
        if rgb is None:
            rep.errors.append(tr("Entrée {n} ignorée : couleur manquante ou illisible.", n=n))
            return True
        brand = _txt(low.get("brand", low.get("marque")))
        ref = _txt(low.get("ref", low.get("reference", low.get("référence", low.get("code")))))
        name = _txt(low.get("name", low.get("nom")))
        note = _txt(low.get("note"), 500)
        dup = self.find_duplicate(brand, ref, rgb, name)
        if dup is None:
            if len(self._spools) >= MAX_SPOOLS:
                return False
            s = Spool(uuid.uuid4().hex, brand, ref, name, rgb, note, now or _now())
            self._put(s)
            rep.added += 1
            rep.ids.append(s.id)
            return True
        if rgb != dup.rgb:                    # la couleur d'une bobine existante n'est jamais écrasée
            rep.color_conflicts += 1
        merged = replace(dup, brand=brand or dup.brand, name=name or dup.name, note=note or dup.note)
        if merged == dup:
            rep.skipped += 1
        else:
            self._spools[dup.id] = merged     # même clé de doublon : l'index reste valable
            rep.updated += 1
            rep.ids.append(dup.id)
        return True

    # import depuis les .INF
    def import_from_inf(self, source, *, include_anonymous: bool = False,
                        only: Iterable[InfColor] | None = None) -> ImportReport:
        """Ajoute les couleurs distinctes des .INF de `source` (voir `collect_inf_colors`) ; n'écrase jamais
        une bobine existante (doublon = ignoré). `only` : sous-ensemble choisi par l'utilisateur."""
        rep = ImportReport()
        colors = list(only) if only is not None else collect_inf_colors(source, include_anonymous=include_anonymous)
        now = _now()
        with self._lock:
            self._refresh()
            for i, col in enumerate(colors):
                if self.find_duplicate(col.brand, col.ref, col.rgb, col.name) is not None:
                    rep.skipped += 1
                    continue
                if len(self._spools) >= MAX_SPOOLS:
                    rep.errors.append(tr("Plafond de {max} bobines atteint : {rest}.", max=MAX_SPOOLS,
                                         rest=trn(len(colors) - i, "{n} entrée non importée", "{n} entrées non importées")))
                    break
                s = Spool(uuid.uuid4().hex, col.brand, col.ref, col.name, col.rgb, "", now)
                self._put(s)
                rep.added += 1
                rep.ids.append(s.id)
            if rep.added:
                self._flush()
        return rep

    def flush(self) -> None:
        with self._lock:
            self._flush()


def _natural(text: str) -> list:
    return [int(p) if p.isdigit() else fold_text(p) for p in re.split(r"(\d+)", text) if p]


def _atomic_write(path: Path, text: str, strict: bool = False) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError as exc:
        if strict:
            raise
        log.error("Bobines non enregistrées (%s)", type(exc).__name__)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


# --- .INF du catalogue ---------------------------------------------------------------------------
def collect_inf_colors(source, *, include_anonymous: bool = False) -> list[InfColor]:
    """Couleurs distinctes (marque, réf., nom, rgb) des .INF connus.

    `source` : `Database` du catalogue (colonne `companion_file.inf_threads_json`, migration 006), ou
    chemin / liste de chemins de fichiers .inf (lus par `core.inf.read_inf`). Distinct : marque + réf.
    (si réf.), sinon hex + nom. Sans `include_anonymous`, les fils sans marque, référence ni nom sont
    ignorés (rien à décrire). Triées par fréquence décroissante puis marque/réf."""
    from core.inf import InfThread, read_inf
    threads: list[InfThread] = []
    if hasattr(source, "connection"):
        rows = source.connection().execute(
            "SELECT inf_threads_json FROM companion_file WHERE inf_status IS NOT NULL "
            "AND inf_threads_json IS NOT NULL").fetchall()
        from core.inf import InfInfo
        for r in rows:
            threads += InfInfo.from_row("ok", None, None, r[0]).threads
    else:
        items = [source] if isinstance(source, (str, os.PathLike)) else list(source)
        for p in items:
            threads += read_inf(p).threads
    found: dict[tuple, list] = {}
    for t in threads:
        brand, ref, name = _txt(t.brand), _txt(t.ref), _txt(t.name)
        if not (brand or ref or name) and not include_anonymous:
            continue
        key = _dup_key(Spool("", brand, ref, name, t.rgb))
        if key in found:
            found[key][1] += 1
        else:
            found[key] = [InfColor(brand, ref, name, t.rgb), 1]
    out = [replace(c, count=n) for c, n in found.values()]
    out.sort(key=lambda c: (-c.count, fold_text(c.brand), _natural(c.ref), fold_text(c.name)))
    return out


def import_from_inf(source, store: SpoolStore | None = None, *, include_anonymous: bool = False) -> ImportReport:
    """Importe dans `store` (défaut : collection globale) les couleurs des .INF de `source`."""
    return (store or get_store()).import_from_inf(source, include_anonymous=include_anonymous)


def nearest(rgb: int, k: int = 3, store: SpoolStore | None = None) -> list[tuple[Spool, float]]:
    return (store or get_store()).nearest(rgb, k)


_default: SpoolStore | None = None
_default_lock = threading.Lock()


def get_store() -> SpoolStore:
    """Collection globale ; recréée si le chemin effectif a changé (profil demo, BRODERIE_DATA_DIR)."""
    global _default
    with _default_lock:
        want = paths.spools_path()
        if _default is None or _default.path != want:
            _default = SpoolStore(want)
        return _default
