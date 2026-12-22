"""Envoi séquentiel d'un lot de motifs vers la clé Wi-Fi (sans Qt).

Principes : seuls les .exp partent en l'état ; un motif non-EXP exige un choix explicite (variante
.exp homonyme du catalogue, ou conversion vérifiée) ; le contenu est lu UNE fois et comparé à
l'empreinte du catalogue ; aucune reprise automatique hors `operation_in_progress` / `usb_busy` ;
un délai dépassé ou une connexion coupée est « ambigu » : on réconcilie via /files (sha) avant
toute décision ; l'historique (send_history) reflète l'état exact. Aucun jeton ni mot de passe
n'est écrit dans l'historique ni dans les rapports.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable

from core.i18n import tr, trn
from core import contract as c
from core import corrections, machine, naming, variants
from core.convert import convert_to_exp
from core.formats.exp import parse_exp
from core.formats.reader import read_design
from core.key_client import (DongleAuthError, DongleCancelled, DongleConflict, DongleError,
                             DongleForbidden, DongleProtocolError, DongleServerError, DongleStorageError,
                             DongleTimeout, DongleUnreachable)
from core.logging_setup import get_logger
from core.models import Motif
from core.palettes import CompanionFinder, PaletteEntry

log = get_logger("transfer")

MAX_RETRIES = 3
RECONCILE_POLLS = 4
RECONCILE_DELAY = 0.25
DEFAULT_RETRY_DELAY = 1.0
MAX_RETRY_DELAY = 10.0
DIM_TOLERANCE_MM = 1.0
# Compagnons envoyés « au mieux » après l'EXP : palette des fils (.INF) et aperçu (.BMP).
KIND_INF, KIND_BMP = "inf", "bmp"
COMPANION_KINDS = (KIND_INF, KIND_BMP)


def hoop_note() -> str:
    return tr("Gabarits de cadre indicatifs, non vérifiés sur la machine.")

# Statuts d'un résultat
ST_OK, ST_FAILED, ST_CANCELLED, ST_UNKNOWN, ST_SKIPPED, ST_REFUSED = (
    "ok", "failed", "cancelled", "unknown", "skipped", "refused")

# Choix pour un motif non-EXP
CHOICE_SIBLING, CHOICE_CONVERT = "sibling", "convert"

# Désactivée tant que le convertisseur EXP n'est pas arbitré : `core.convert` perd les coupes de fil.
CONVERSION_ENABLED = False


def conversion_disabled_text() -> str:
    return tr("La conversion en EXP n'est pas encore disponible.")


# Résolution d'un conflit de nom
REPLACE, RENAME, SKIP = "replace", "rename", "skip"

# Les avertissements d'analyse viennent d'autres modules (traduits) : motifs français ET anglais.
_BLOCKING_WARNING = re.compile(r"tronqu|vide|corrompu|illisible|truncated|empty|corrupt|unreadable", re.IGNORECASE)
# Préfixes des problèmes de `machine.check_exp` (mêmes clés tr()) : la traduction anglaise garde ces débuts.
def _blocking_issues() -> tuple[str, ...]:
    return (tr("Fichier vide"), tr("Fichier tronqué"), tr("Aucun point cousu"))


class TransferError(Exception):
    pass


# --- entrées -------------------------------------------------------------------------------------
@dataclass
class SendSource:
    title: str
    path: str
    sha256: str
    format: str
    pattern_id: int | None = None
    parse_error: str | None = None
    parse_warning: str | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    stitch_count: int | None = None
    exp_twin: str | None = None         # .exp homonyme d'un autre dossier du catalogue
    fix: "corrections.Fix | None" = None    # correction enregistrée (`attach_fixes`), appliquée à l'EXP envoyé
    threads: "dict[int, PaletteEntry] | None" = None    # {bloc: fil} bobines attribuées puis INF du catalogue (`attach_threads`)


def source_from_motif(m: Motif) -> SendSource | None:
    """Premier emplacement existant du motif ; None si aucun fichier n'est disponible."""
    p = next((x.abs_path for x in m.paths if not x.missing and os.path.isfile(x.abs_path)), None)
    if p is None:
        return None
    return SendSource(m.title, p, m.sha256, (m.format or "").lower(), m.id, m.parse_error,
                      m.parse_warning, m.width_mm, m.height_mm, m.stitch_count, m.exp_twin_path)


def attach_fixes(conn, sources: Iterable[SendSource | None]) -> None:
    """Charge la correction enregistrée (table `pattern_fix`) de chaque source ; à appeler avant `build_plan`."""
    for s in sources:
        if s is not None and s.pattern_id is not None:
            s.fix = corrections.get(conn, s.pattern_id)


def attach_threads(db, sources: Iterable[SendSource | None]) -> None:
    """Fils connus de chaque source (fil principal Qt) : bobines attribuées > INF du catalogue ; sert à générer l'INF d'un EXP sans compagnon."""
    from core import spool_inf, spools
    from core.repos.inf import InfRepo
    from core.repos.spool_map import SpoolMapRepo
    store = spools.get_store()
    for s in sources:
        if s is None or s.pattern_id is None:
            continue
        info = InfRepo(db).inf_info(s.pattern_id)
        found = {i: e for i, e in enumerate(info.entries())} if info is not None else {}
        for b, sid in SpoolMapRepo(db).get_assignments(s.pattern_id, store).items():
            sp = store.get(sid)
            if sp is not None:
                found[b] = spool_inf.entry_for_spool(sp)
        s.threads = found or None


@dataclass
class Companion:
    """Fichier compagnon d'un EXP (même dossier, même nom, extension insensible à la casse)."""
    kind: str                          # inf | bmp
    source_path: str
    size: int = 0
    remote_name: str = ""              # <radical de l'EXP sur la clé>.INF|.BMP (voir PlanItem.sync_companions)
    data: bytes | None = None          # contenu généré en mémoire (rotation / bobines) ; sinon lu sur disque

    @property
    def label(self) -> str:
        return self.kind.upper()


def find_companions(path: str | None, finder: CompanionFinder | None = None) -> list[Companion]:
    """.INF (palette) puis .BMP (aperçu) compagnons de `path` ; liste vide si aucun (lecture seule)."""
    if not path:
        return []
    found = (finder or CompanionFinder()).find(path)
    picks = [(KIND_INF, found.palettes.get("inf")),
             (KIND_BMP, next((p for p in found.images if p.lower().endswith(".bmp")), None))]
    out = []
    for kind, p in picks:
        if not p:
            continue
        try:
            if os.path.isfile(p):
                out.append(Companion(kind, p, os.stat(p).st_size))
        except OSError:
            continue
    return out


def companion_name(exp_name: str, kind: str) -> str:
    """Nom distant d'un compagnon : même radical que l'EXP, extension MAJUSCULE (convention de bernina_export)."""
    return exp_name.rsplit(".", 1)[0] + "." + kind.upper()


@dataclass
class PlanItem:
    source: SendSource
    machine_name: str = ""
    kind: str = "exp"                  # exp | choice | sibling | convert | refused
    send_path: str | None = None       # fichier lu pour l'envoi (EXP du catalogue ou variante)
    data: bytes | None = None          # EXP converti (en mémoire)
    size: int = 0
    sibling_path: str | None = None    # variante .exp homonyme proposée
    warnings: list[str] = field(default_factory=list)
    blocking: list[str] = field(default_factory=list)
    confirmed: bool = False            # avertissements acceptés par l'utilisateur
    name_error: str | None = None
    companions: list[Companion] = field(default_factory=list)   # .INF/.BMP envoyés après l'EXP
    quarter_turns: int = 0             # rotation horaire appliquée au fichier ENVOYÉ (jamais à l'original)
    spool_assignments: dict[int, str] | None = None    # {index de bloc: id de bobine} écrit dans l'INF envoyé
    notices: list[str] = field(default_factory=list)   # remarques non bloquantes (reportées dans le résultat)
    hoop: str | None = None            # cadre retenu (« Moyen 130×180 »), None si inconnu (dimensions absentes)
    _stock_done: bool = field(default=False, repr=False)   # remarques de stock sans personnalisation déjà calculées
    exp_only: bool = False             # aucun compagnon (.INF/.BMP) envoyé
    want_inf: bool = False             # génère l'INF depuis le modèle même sans rotation ni bobines
    _custom: tuple | None = field(default=None, repr=False)    # (clé appliquée, état d'origine)
    _raw: tuple | None = field(default=None, repr=False)       # (chemin, octets vérifiés) : lu et haché une fois par lot

    def sync_companions(self) -> None:
        """Aligne les noms distants des compagnons sur le nom machine courant de l'EXP."""
        for comp in self.companions:
            comp.remote_name = companion_name(self.machine_name, comp.kind)

    @property
    def total_size(self) -> int:
        """Octets à écrire sur la clé : EXP + compagnons prévus."""
        return self.size + sum(cp.size for cp in self.companions)

    @property
    def companions_label(self) -> str:
        return ", ".join(cp.label for cp in self.companions)

    @property
    def inf_origin(self) -> str | None:
        """« found » : INF du disque ; « generated » : INF produit pour cet envoi ; None : pas d'INF."""
        inf = next((cp for cp in self.companions if cp.kind == KIND_INF), None)
        if inf is None:
            return None
        return "found" if inf.source_path else "generated" if inf.data is not None else None

    @property
    def needs_choice(self) -> bool:
        return self.kind == "choice"

    @property
    def needs_confirmation(self) -> bool:
        return bool(self.warnings) and not self.confirmed

    @property
    def sendable(self) -> bool:
        return not self.blocking and self.kind in ("exp", "sibling", "convert") and not self.name_error

    def use_sibling(self) -> None:
        if self.sibling_path:
            self.kind, self.send_path, self.data = "sibling", self.sibling_path, None
            try:
                self.size = os.stat(self.sibling_path).st_size
            except OSError:
                self.size = 0
            self.companions = find_companions(self.sibling_path)    # ceux de la variante, pas de la source
            self.sync_companions()
            self.warnings = [w for w in self.warnings if not w.startswith("Format ")]
            self.warnings.append(tr("Variante .exp du catalogue utilisée ; son contenu n'est pas vérifié "
                                    "par l'empreinte du motif choisi."))

    def use_conversion(self) -> None:
        convert_item(self)


@dataclass
class TransferResult:
    source: SendSource
    machine_name: str
    status: str
    message: str = ""
    code: str | None = None
    reconciled: bool = False
    size: int = 0
    record_id: int | None = None
    warnings: list[str] = field(default_factory=list)    # n'invalident pas le résultat (ex. compagnon refusé)
    companions_sent: list[str] = field(default_factory=list)


@dataclass
class TransferReport:
    results: list[TransferResult] = field(default_factory=list)
    cancelled: bool = False
    problems: list[str] = field(default_factory=list)   # refus global (préalable)
    simulated: bool = False
    target: str = ""

    def count(self, status: str) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def ok(self) -> int:
        return self.count(ST_OK)

    def summary(self) -> str:
        if self.problems:
            return tr("Envoi impossible : {problems}", problems=" ".join(self.problems))
        parts = [trn(self.ok, "{n} envoyé", "{n} envoyés")]
        for st, one, many in ((ST_SKIPPED, "{n} ignoré", "{n} ignorés"), (ST_FAILED, "{n} échec", "{n} échecs"),
                              (ST_UNKNOWN, "{n} résultat incertain", "{n} résultats incertains"),
                              (ST_CANCELLED, "{n} annulé", "{n} annulés"), (ST_REFUSED, "{n} refusé", "{n} refusés")):
            n = self.count(st)
            if n:
                parts.append(trn(n, one, many))
        n_warn = self.warning_count
        if n_warn:
            parts.append(trn(n_warn, "{n} avertissement", "{n} avertissements"))
        return ("[SIMULATION] " if self.simulated else "") + ", ".join(parts) + "."

    @property
    def warning_count(self) -> int:
        return sum(len(r.warnings) for r in self.results)

    @property
    def warnings(self) -> list[str]:
        return [w for r in self.results for w in r.warnings]

    def text(self) -> str:
        """Rapport lisible (jamais de jeton ni de mot de passe)."""
        labels = {ST_OK: tr("envoyé"), ST_FAILED: tr("échec"), ST_CANCELLED: tr("annulé"),
                  ST_UNKNOWN: tr("incertain"), ST_SKIPPED: tr("ignoré"), ST_REFUSED: tr("refusé")}
        lines = [self.summary()]
        for r in self.results:
            extra = f" — {r.message}" if r.message else ""
            lines.append(f"• {r.source.title} → {r.machine_name} : {labels.get(r.status, r.status)}{extra}")
            lines += [f"    ⚠ {w}" for w in r.warnings]
        return "\n".join(lines)


# --- planification -------------------------------------------------------------------------------
def profile_from_settings(raw, base: machine.MachineProfile = machine.PROFILE) -> machine.MachineProfile:
    """Gabarits de cadre configurables : liste de {name, width, height} (valeurs invalides ignorées)."""
    hoops = []
    for h in raw or []:
        try:
            w, ht = float(h["width"]), float(h["height"])
            if w > 0 and ht > 0:
                hoops.append(machine.Hoop(str(h["name"])[:40], w, ht))
        except (KeyError, TypeError, ValueError):
            continue
    if not hoops:
        return base
    return machine.MachineProfile(base.name, tuple(hoops), base.read_formats, base.observed_max_points,
                                  base.center_tolerance_mm)


def _short(path: str) -> str:
    return "/".join(path.replace("\\", "/").split("/")[-2:])


def find_exp_sibling(path: str) -> str | None:
    """Variante .exp homonyme dans le même dossier (noms comparés comme `core.variants`)."""
    d = os.path.dirname(path)
    want = variants.norm_name(variants.stem_of(path))
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return None
    for n in names:
        if n.lower().endswith(".exp") and not n.startswith(".") \
                and variants.norm_name(variants.stem_of(n)) == want:
            full = os.path.join(d, n)
            if os.path.isfile(full):
                return full
    return None


def _dimension_warning(src: SendSource, profile: machine.MachineProfile) -> tuple[str | None, str | None]:
    """(avertissement, nom du cadre retenu) : un seul `check_dims` par motif."""
    w, h = src.fix.size_mm if src.fix and src.fix.size_mm[0] else (src.width_mm, src.height_mm)
    if not w and not h:
        return None, None
    w, h = w or 0, h or 0         # une dimension nulle (ligne droite) ne désactive pas le contrôle de l'autre
    rep = machine.check_dims(w, h, profile)
    return (f"{rep.issues[0]} ({hoop_note()})" if rep.issues else None), rep.hoop


def _is_hoop_warning(text: str) -> bool:
    """Avertissement de cerceau (initial ou « Après rotation »), reconnu au marqueur hoop_note() (pas à la fin)."""
    return f"({hoop_note()})" in text


def plan_item(src: SendSource, existing: Iterable[str] = (), batch: Iterable[str] = (), long_names: bool = False,
              profile: machine.MachineProfile | None = None,
              finder: CompanionFinder | None = None) -> PlanItem:
    profile = profile or machine.active()
    item = PlanItem(src, naming.machine_name(src.title, existing, batch, long_names))
    fmt = (src.format or os.path.splitext(src.path)[1].lstrip(".")).lower()
    try:
        item.size = os.stat(src.path).st_size
    except OSError:
        item.blocking.append(tr("Fichier introuvable."))
    if src.parse_error:
        item.blocking.append(tr("Motif illisible : {error}", error=src.parse_error))
    if src.stitch_count == 0:
        item.blocking.append(tr("Motif vide (aucun point)."))
    if src.parse_warning:
        if _BLOCKING_WARNING.search(src.parse_warning):
            item.blocking.append(tr("Avertissement bloquant : {warning}", warning=src.parse_warning.splitlines()[0]))
        else:
            item.warnings.append(src.parse_warning.splitlines()[0])
    dim, item.hoop = _dimension_warning(src, profile)
    if dim:
        item.warnings.append(dim)
    if fmt == "vip":
        item.blocking.append(tr("Format VIP non envoyable (non pris en charge)."))
    elif fmt == "exp":
        item.kind, item.send_path = "exp", src.path
        item.companions = find_companions(src.path, finder)
        item.sync_companions()
    else:
        sib = find_exp_sibling(src.path) or src.exp_twin
        item.kind, item.sibling_path = "choice", sib
        # Les avertissements « Format … » sont reconnus par startswith("Format ") (identique en anglais).
        item.warnings.append(tr("Format {fmt} : non envoyable en l'état. ", fmt=fmt.upper())
                             + (tr("Une variante .EXP du même nom existe dans le catalogue : {name}", name=_short(sib))
                                if sib else (tr("Conversion explicite en EXP possible (les couleurs des fils sont perdues).")
                                          if CONVERSION_ENABLED else conversion_disabled_text())))
        item.confirmed = False
    return item


def build_plan(sources: Iterable[SendSource], remote_names: Iterable[str] = (), long_names: bool = False,
               profile: machine.MachineProfile | None = None) -> list[PlanItem]:
    remote = list(remote_names)
    plan: list[PlanItem] = []
    finder = CompanionFinder()          # un seul balayage par dossier pour tout le lot
    for s in sources:
        plan.append(plan_item(s, remote, [p.machine_name for p in plan], long_names, profile, finder))
    return plan


def revalidate_names(plan: list[PlanItem], remote_names: Iterable[str] = (), long_names: bool = False) -> None:
    """Valide les noms (modifiables) : contrat de la clé, longueur du mode, unicité dans le lot. Un
    conflit avec /files n'est PAS une erreur ici : il se règle à l'envoi (Remplacer/Renommer/Ignorer)."""
    seen: dict[str, int] = {}
    for it in plan:
        it.sync_companions()
        it.name_error = naming.check_name(it.machine_name, long_names)
        key = it.machine_name.casefold()
        if not it.name_error and key in seen:
            it.name_error = tr("Ce nom est déjà utilisé dans ce lot.")
        seen.setdefault(key, 1)


def convert_item(item: PlanItem) -> bool:
    """Conversion EXPLICITE en EXP (en mémoire), puis relecture : dimensions à ±1 mm et points > 0,
    sinon refus. La source n'est jamais modifiée. Retourne True si la conversion est acceptée."""
    if not CONVERSION_ENABLED:
        item.blocking.append(conversion_disabled_text())
        return False
    src = item.source
    try:
        before = _sha_file(src.path)
    except OSError as exc:
        item.blocking.append(tr("Fichier illisible : {error}", error=exc.strerror or exc))
        return False
    if before != src.sha256:
        item.blocking.append(tr("Fichier modifié depuis l'analyse : réanalysez le dossier."))
        return False
    res = convert_to_exp(src.path)
    if not res.ok or res.data is None:
        item.blocking.append(res.error or tr("Conversion impossible."))
        return False
    try:
        if _sha_file(src.path) != before:
            item.blocking.append(tr("Fichier modifié pendant la conversion : réanalysez le dossier."))
            return False
    except OSError:
        item.blocking.append(tr("Fichier illisible pendant la conversion."))
        return False
    back = parse_exp(res.data)
    orig = read_design(src.path)
    if not back.ok or back.stitch_count <= 0:
        item.blocking.append(tr("Conversion refusée : le fichier converti est illisible ou vide."))
        return False
    for name, a, b in (("largeur", orig.width_mm, back.width_mm), ("hauteur", orig.height_mm, back.height_mm)):
        if a is not None and b is not None and abs(a - b) > DIM_TOLERANCE_MM:
            item.blocking.append(tr("Conversion refusée : {name} différente après relecture ({a:.1f} mm → {b:.1f} mm).",
                                    name=tr("largeur") if name == "largeur" else tr("hauteur"), a=a, b=b))
            return False
    item.kind, item.data, item.send_path, item.size = "convert", res.data, None, len(res.data)
    item.companions = []        # aucune palette source fiable pour un EXP converti : rien d'autre que l'EXP
    item.warnings = [w for w in item.warnings if not w.startswith("Format ")]
    item.warnings.append(tr("Converti en EXP : les couleurs des fils sont perdues (les changements de "
                            "couleur sont conservés)."))
    item.warnings += res.warnings
    return True


def custom_error() -> str:
    return tr("Rotation / bobines impossibles")


# --- rotation et bobines --------------------------------------------------------------------------
def reset_customization(item: PlanItem) -> None:
    """Annule `apply_customization` : EXP et compagnons d'origine rétablis."""
    if item._custom is not None:
        _key, (data, size, companions, warnings, hoop) = item._custom
        item.data, item.size, item.companions, item.warnings, item.hoop = data, size, companions, warnings, hoop
        item.notices, item._stock_done = [], False
        item._custom = None


def _stock_notices(design, assign: dict, entries, store) -> list[str]:
    """Remarques de stock d'un motif : bobines attribuées, sinon la plus proche de la couleur (`entries`)."""
    from core import spools, thread_usage as tu
    from core.color_parts import parts
    lens = {p.index: p.length_mm / 1000 * spools.THREAD_FACTOR for p in parts(design)}
    return tu.all_notices(lens, assign, {i: e.rgb for i, e in enumerate(entries)}, store)


def _plain_stock_notices(item: PlanItem, store) -> None:
    """Motif sans personnalisation : mêmes remarques (estimées) sur le fichier tel quel, calculées une seule fois."""
    if item._stock_done:
        return
    item._stock_done = True
    try:
        from core import spool_inf, spools
        raw, _err = _load(item)
        design = parse_exp(raw) if raw else None
        if design is None or not design.ok:
            return
        orig_inf = next((cp.source_path for cp in item.companions if cp.kind == KIND_INF and cp.source_path), None)
        entries = spool_inf.fallback_entries(design, orig_inf)
        item.notices = _stock_notices(design, {}, entries, store if store is not None else spools.get_store())
    except Exception:
        log.exception("Alerte de stock impossible")


def apply_customization(item: PlanItem, store=None, profile: machine.MachineProfile | None = None) -> bool:
    """Applique d'abord la correction enregistrée (`item.source.fix` : échelle / points parasites, vérifiée par
    relecture), puis `item.quarter_turns` et `item.spool_assignments` AU FICHIER ENVOYÉ (jamais à l'original) :
    - rotation : `item.data` devient l'EXP tourné (`core.rotate`, vérifié par relecture), `item.size` est
      recalculé (contrôle d'espace) et les dimensions sont revérifiées pour le cadre ;
    - rotation ou bobines : l'INF compagnon est généré (`core.spool_inf`) et remplace celui du disque pour
      CET envoi ; le BMP compagnon est régénéré (`bernina_export.build_bmp`), ou retiré avec une remarque
      s'il ne peut l'être.
    Idempotent (même réglage : rien à refaire) ; sans rotation ni attribution, ne change rien. En cas
    d'échec le motif est bloqué (`item.blocking`) et l'état d'origine est conservé. `store` : SpoolStore
    (défaut : collection globale). Retourne True si le motif reste envoyable."""
    profile = profile or machine.active()
    fix = item.source.fix if item.source.fix is not None and item.source.fix.applicable else None
    q = item.quarter_turns % 4
    wanted = {int(b): s for b, s in (item.spool_assignments or {}).items() if s}
    key = (q, tuple(sorted(wanted.items())), (fix.scale, fix.quarter_turns, fix.trim) if fix else None,
           item.exp_only, item.want_inf)
    if item._custom is not None:
        if item._custom[0] == key:
            return not item.blocking
        reset_customization(item)
    item.blocking = [b for b in item.blocking if not b.startswith(custom_error())]
    if not q and not wanted and fix is None and not item.want_inf:
        if item.exp_only:
            item._custom = (key, (item.data, item.size, list(item.companions), list(item.warnings), item.hoop))
            item.companions = []
        _plain_stock_notices(item, store)
        return True
    from core import bernina_export, spool_inf, spools
    from core.rotate import RotationError, rotated_exp_from_bytes
    raw, err = _load(item)
    if raw is None:
        item.blocking.append(err or tr("Lecture impossible."))
        return False
    snapshot = (item.data, item.size, list(item.companions), list(item.warnings), item.hoop)
    notices: list[str] = []
    try:
        if fix:
            raw = corrections.apply_to_exp(raw, fix)
        data = raw
        if q:
            data, rep = rotated_exp_from_bytes(raw, q)
        design = parse_exp(data)
        if not design.ok:
            raise TransferError(tr("EXP illisible : {error}", error=design.error))
        store = store if store is not None else spools.get_store()
        assign: dict[int, object] = {}
        for b, sid in wanted.items():
            sp = store.get(sid)
            if sp is None:
                notices.append(tr("Bobine supprimée : couleur du fichier utilisée pour la partie {part}.", part=b + 1))
            elif not 0 <= b < len(design.blocks):
                notices.append(tr("Bloc {block} inexistant dans ce motif : attribution ignorée.", block=b + 1))
            else:
                assign[b] = sp
        orig_inf = next((cp.source_path for cp in item.companions if cp.kind == KIND_INF and cp.source_path), None)
        fallback = spool_inf.fallback_entries(parse_exp(raw), orig_inf)
        entries = spool_inf.entries_for(design, assign, fallback)
        inf_bytes = spool_inf.build_inf_for(design, assign, fallback)
    except (RotationError, corrections.CorrectionError, bernina_export.BerninaExportError, TransferError) as exc:
        item.blocking.append(f"{custom_error()} : {exc}")
        return False
    companions = [cp for cp in item.companions if cp.kind not in COMPANION_KINDS]
    companions.append(Companion(KIND_INF, "", len(inf_bytes), data=inf_bytes))
    try:
        bmp = bernina_export.build_bmp(design, [e.rgb for e in entries])
        companions.append(Companion(KIND_BMP, "", len(bmp), data=bmp))
    except bernina_export.BerninaExportError as exc:
        notices.append(tr("Aperçu .BMP non envoyé (il ne correspondrait plus au motif modifié) : {error}", error=exc))
    item.companions = [] if item.exp_only else companions
    if q or fix:
        item.data, item.size = data, len(data)
        w, h = design.width_mm, design.height_mm
        item.warnings = [x for x in item.warnings if not _is_hoop_warning(x)]
        if w and h:
            rep_dims = machine.check_dims(w, h, profile)
            item.hoop = rep_dims.hoop
            if rep_dims.issues:
                item.warnings.append(tr("Après correction : {issue} ({note})", issue=rep_dims.issues[0], note=hoop_note()) if fix
                                     else tr("Après rotation : {issue} ({note})", issue=rep_dims.issues[0], note=hoop_note()))
    try:    # alerte stock non bloquante, sur les données corrigées / tournées réellement envoyées
        notices += _stock_notices(design, assign, entries, store)
    except Exception:
        log.exception("Alerte de stock impossible")
    item.notices = notices
    item.sync_companions()
    item._custom = (key, snapshot)
    return True


# --- contrôle préalable --------------------------------------------------------------------------
@dataclass
class Preflight:
    problems: list[str] = field(default_factory=list)
    status: c.KeyStatus | None = None
    remote: list[c.RemoteFile] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def preflight(client, plan: list[PlanItem]) -> Preflight:
    """/status (mode, carte, espace, max_upload) puis /files. Aucune écriture."""
    pf = Preflight()
    try:
        st = client.status()
        pf.status = st
        if not st.online:
            pf.problems.append(tr("La clé est hors ligne."))
        elif st.mode != c.MODE_USB:
            pf.problems.append(tr("La clé est occupée par un autre transfert : réessayez dans un instant."))
        if not st.sd.present:
            pf.problems.append(tr("Aucune carte SD détectée dans la clé."))
        sendable = [i for i in plan if i.sendable]
        need = sum(i.total_size for i in sendable)       # EXP + compagnons prévus
        if st.sd.present and need > st.sd.free:
            pf.problems.append(tr("Espace insuffisant sur la clé : {need} Kio nécessaires, {free} Kio libres.",
                                  need=need // 1024, free=st.sd.free // 1024))
        for i in sendable:
            if i.size > st.max_upload:
                pf.problems.append(tr("« {name} » dépasse la taille maximale acceptée par la clé ({max} Kio).",
                                      name=i.machine_name, max=st.max_upload // 1024))
        if not pf.problems:
            pf.remote = client.files()
    except DongleError as exc:
        pf.problems.append(exc.message)
    return pf


# --- envoi ---------------------------------------------------------------------------------------
ProgressCb = Callable[[int, int, str, int, int, int, int], None]
ConflictCb = Callable[[PlanItem, str], str]


def _sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _load(item: PlanItem) -> tuple[bytes | None, str | None]:
    """Lit le contenu UNE fois ; vérifie l'empreinte du catalogue. (données, erreur)."""
    if item.data is not None:
        return item.data, None
    if item._raw is not None and item._raw[0] == item.send_path:
        return item._raw[1], None
    try:
        with open(item.send_path or "", "rb") as f:
            data = f.read()
    except OSError as exc:
        return None, tr("Fichier illisible : {error}", error=exc.strerror or exc)
    if item.kind == "exp" and hashlib.sha256(data).hexdigest() != item.source.sha256:
        return None, tr("Fichier modifié depuis l'analyse : réanalysez le dossier.")
    item._raw = (item.send_path, data)
    return data, None


def _safe_name_text(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def add_missing_companions(item: PlanItem, cancel: threading.Event | None = None) -> None:
    """EXP sans compagnons : INF (bobines attribuées > INF du catalogue > couleurs du fichier > palette par défaut) + BMP
    produits en mémoire ; un échec n'empêche pas l'envoi."""
    from core import bernina_export
    if item.kind != "exp" or item.companions or item.exp_only or item.blocking or not item.send_path:
        return
    try:
        prep = bernina_export.prepare_trio(item.send_path, cancel=cancel)
        if item.source.threads:     # les fils connus remplacent ceux du fichier, bloc par bloc
            merged = [item.source.threads.get(i, e) for i, e in enumerate(prep.colors)]
            prep = bernina_export.prepare_trio(item.send_path, merged, cancel=cancel)
    except bernina_export.BerninaExportCancelled:
        return
    except (bernina_export.BerninaExportError, OSError) as exc:
        item.notices.append(tr("INF et BMP non générés : {error}", error=exc))
        return
    payload = prep.payload
    item.companions = [Companion(k, "", len(payload[e]), data=payload[e]) for k, e in ((KIND_INF, ".INF"), (KIND_BMP, ".BMP"))]
    item.sync_companions()


def send_batch(client, plan: list[PlanItem], *, history=None, target: str = "", simulated: bool = False,
               cancel: threading.Event | None = None, progress: ProgressCb | None = None,
               on_conflict: ConflictCb | None = None, long_names: bool = False,
               remote: list[c.RemoteFile] | None = None, wait: Callable[[float], bool] | None = None,
               do_preflight: bool = True, refused_kinds: set[str] | None = None,
               spool_store=None, profile: machine.MachineProfile | None = None) -> TransferReport:
    """Envoie `plan` séquentiellement avec `client` (celui du départ, jamais changé en cours de route).

    Après chaque EXP réussi, les compagnons (.INF/.BMP) sont envoyés « au mieux » sous le même radical :
    un refus ou un échec n'affecte jamais le statut de l'EXP (simple avertissement). `refused_kinds`
    (ensemble partagé, ex. par session) mémorise les types que la clé a refusés pour ne pas réessayer."""
    cancel = cancel or threading.Event()
    refused_kinds = refused_kinds if refused_kinds is not None else set()
    rep = TransferReport(simulated=simulated, target=target)

    def waiter(delay: float) -> bool:
        if wait is not None:
            return wait(delay)
        return cancel.wait(delay)

    for it in plan:                     # rotation / bobines : EXP et compagnons générés avant le contrôle d'espace
        if (it.quarter_turns % 4 or it.spool_assignments or it.source.fix is not None or it._custom is not None) and not it.needs_choice:
            apply_customization(it, spool_store, profile or machine.active())
    for it in plan:                     # EXP sans INF/BMP voisins : trio généré en mémoire (rien n'est écrit près de la source)
        add_missing_companions(it, cancel)
    revalidate_names(plan, [], long_names)
    if do_preflight:
        pf = preflight(client, plan)
        if not pf.ok:
            rep.problems = pf.problems
            return rep
        remote = pf.remote
    remote = list(remote or [])
    todo = list(plan)
    total_bytes = sum(i.total_size for i in todo if i.sendable)
    done_bytes = 0
    aborted: str | None = None

    for n, item in enumerate(todo, 1):
        name = item.machine_name
        res = TransferResult(item.source, name, ST_FAILED, size=item.size, warnings=list(item.notices))
        rep.results.append(res)
        if cancel.is_set() or aborted:
            res.status = ST_CANCELLED
            res.message = aborted or tr("Annulé avant l'envoi.")
            rep.cancelled = rep.cancelled or cancel.is_set()
            continue
        # --- refus avant tout contact ---
        if item.needs_choice:
            res.status, res.message = ST_REFUSED, tr("Format non-EXP : choisissez la variante .EXP ou la conversion.")
            continue
        if item.blocking or item.name_error:
            res.status = ST_REFUSED
            res.message = " ".join(item.blocking + ([item.name_error] if item.name_error else []))
            continue
        if item.needs_confirmation:
            res.status, res.message = ST_REFUSED, tr("Avertissements non confirmés.")
            continue
        data, err = _load(item)
        if data is None:
            res.status, res.message = ST_REFUSED, err or tr("Lecture impossible.")
            continue
        issues = machine.check_exp(data).issues
        bad = [m for m in issues if m.startswith(_blocking_issues())]
        if bad:
            res.status, res.message = ST_REFUSED, bad[0]
            continue
        sha = hashlib.sha256(data).hexdigest()
        res.size = len(data)
        # --- déjà sur la clé ? ---
        same = naming.find_same_content(remote, sha)
        if same is not None:
            res.status = ST_SKIPPED
            res.message = tr("Déjà sur la clé (« {name} »).", name=same.name)
            res.machine_name = same.name
            done_bytes += len(data)
            done_bytes = _companions_step(client, item, same.name, n, len(todo), res, remote, refused_kinds, cancel,
                                          progress, waiter, on_conflict, done_bytes, total_bytes)
            continue
        # --- conflit de nom ---
        overwrite = False
        if name.casefold() in {f.name.casefold() for f in remote}:
            choice = _resolve(on_conflict, item, name)
            if choice == SKIP:
                res.status, res.message = ST_SKIPPED, tr("Ignoré : un fichier de ce nom existe déjà sur la clé.")
                continue
            if choice == REPLACE:
                overwrite = True
            else:
                name = _rename(item, remote, plan, long_names)
                res.machine_name = item.machine_name = name
        # --- envoi ---
        rid = None
        if history is not None:
            rid = history.start(item.source.pattern_id, item.source.sha256, name, target, simulated)
            res.record_id = rid
        base = done_bytes

        def prog(sent: int, tot: int, _n=n, _name=name, _base=base) -> None:
            if progress:
                progress(_n, len(todo), _name, sent, tot, _base + sent, total_bytes)

        try:
            outcome = _upload_one(client, item, name, data, sha, overwrite, cancel, prog, waiter, on_conflict,
                                  remote, plan, long_names)
        except Exception:
            if rid is not None and history is not None:    # le fichier a pu partir : « incertain », pas « en cours »
                history.finish(rid, ST_UNKNOWN, "error")
            raise
        res.status, res.message, res.code, res.reconciled = (outcome.status, outcome.message, outcome.code,
                                                             outcome.reconciled)
        res.machine_name = outcome.name
        if rid is not None and history is not None:
            history.finish(rid, res.status if res.status in (ST_OK, ST_FAILED, ST_CANCELLED, ST_UNKNOWN)
                           else ST_FAILED, res.code)
        if res.status == ST_OK:
            done_bytes += len(data)
            remote.append(c.RemoteFile(outcome.name, len(data), sha))
            done_bytes = _companions_step(client, item, outcome.name, n, len(todo), res, remote, refused_kinds,
                                          cancel, progress, waiter, on_conflict, done_bytes, total_bytes)
        elif res.status == ST_CANCELLED:
            rep.cancelled = True
        elif outcome.fatal:
            aborted = tr("Lot interrompu : {message}", message=outcome.message)
    return rep


def _companion_effect() -> dict:
    return {KIND_INF: tr("couleurs non transmises"), KIND_BMP: tr("aperçu non transmis")}


def _is_type_refusal(exc: DongleError) -> bool:
    """La clé refuse ce type de fichier : uniquement invalid_name / unsupported_media_type."""
    return exc.code in (c.E_INVALID_NAME, c.E_UNSUPPORTED)


def _companions_step(client, item: PlanItem, exp_name: str, n: int, count: int, res: TransferResult,
                     remote: list[c.RemoteFile], refused: set[str], cancel: threading.Event,
                     progress: ProgressCb | None, waiter, on_conflict, done_bytes: int, total_bytes: int) -> int:
    """Envoie les compagnons de `item` sous le radical de `exp_name`. Ne lève jamais : tout problème devient
    un avertissement de `res`. Retourne le total d'octets traités (pour la progression)."""
    stop = False
    for comp in item.companions:
        name = companion_name(exp_name, comp.kind)
        comp.remote_name = name
        effect = _companion_effect().get(comp.kind, "")
        if stop or cancel.is_set():
            res.warnings.append(tr("{name} non envoyé (envoi interrompu) : {effect}", name=name, effect=effect))
            done_bytes += comp.size
            continue
        if comp.kind in refused:
            res.warnings.append(tr("La clé n'a pas accepté ce type de fichier plus tôt : {name} non envoyé, {effect}",
                                   name=name, effect=effect))
            done_bytes += comp.size
            continue
        try:
            if comp.data is not None:
                data = comp.data
            else:
                with open(comp.source_path, "rb") as f:
                    data = f.read()
        except OSError as exc:
            res.warnings.append(tr("{name} illisible ({error}) : {effect}", name=name, error=exc.strerror or exc, effect=effect))
            done_bytes += comp.size
            continue
        sha = hashlib.sha256(data).hexdigest()
        known = next((f for f in remote if f.name.casefold() == name.casefold()), None)
        if known is not None and (known.sha256 or "").lower() == sha:
            done_bytes += len(data)                      # déjà identique sur la clé : rien à renvoyer
            continue
        overwrite = False
        if known is not None:                            # homonyme différent : la décision prise pour l'EXP
            if _resolve(on_conflict, item, name) != REPLACE:
                res.warnings.append(tr("{name} existe déjà sur la clé avec un contenu différent : conservé, {effect}",
                                       name=name, effect=effect))
                done_bytes += len(data)
                continue
            overwrite = True

        def cprog(sent: int, tot: int, _name=name, _base=done_bytes) -> None:
            if progress:
                progress(n, count, _name, sent, tot, _base + sent, total_bytes)

        state, msg = _upload_companion(client, item, name, data, sha, overwrite, cancel, cprog, waiter,
                                       on_conflict)
        done_bytes += len(data)
        if state == "ok":
            res.companions_sent.append(comp.label)
            remote[:] = [f for f in remote if f.name.casefold() != name.casefold()]
            remote.append(c.RemoteFile(name, len(data), sha))
        elif state == "same":
            pass
        elif state == "kept":
            res.warnings.append(tr("{name} existe déjà sur la clé avec un contenu différent : conservé, {effect}",
                                       name=name, effect=effect))
        elif state == "refused":
            refused.add(comp.kind)
            res.warnings.append(tr("La clé n'a pas accepté {name} : {effect}", name=name, effect=effect))
        else:
            res.warnings.append(tr("{name} non envoyé ({msg}) : {effect}", name=name, msg=msg, effect=effect))
            stop = True                                  # pas d'acharnement : on n'insiste pas sur ce motif
    if res.companions_sent:
        extra = "+ " + ", ".join(res.companions_sent)
        res.message = (res.message.rstrip(".") + f" ({extra}).") if res.message else f"({extra})"
    return done_bytes


def _upload_companion(client, item, name, data, sha, overwrite, cancel, prog, waiter, on_conflict):
    """Un compagnon, au mieux : ('ok'|'same'|'refused'|'kept'|'failed', message). Aucune relance infinie."""
    attempts = 0
    handled = False
    while True:
        try:
            r = client.upload(name, data, overwrite=overwrite, progress=prog, cancel=cancel)
        except DongleCancelled:
            return "failed", tr("annulé")
        except DongleConflict as exc:
            if exc.code in (c.E_IN_PROGRESS, c.E_USB_BUSY):
                attempts += 1
                if attempts >= MAX_RETRIES:
                    return "failed", exc.message
                delay = min(MAX_RETRY_DELAY, exc.retry_after if exc.retry_after is not None
                            else DEFAULT_RETRY_DELAY)
                if waiter(delay):
                    return "failed", tr("annulé")
                continue
            if exc.code == c.E_EXISTS and not handled:
                handled = True
                if _resolve(on_conflict, item, name) == REPLACE:
                    overwrite = True
                    continue
                return "kept", exc.message
            return "failed", exc.message
        except DongleError as exc:
            if _is_type_refusal(exc):
                return "refused", exc.message
            return "failed", exc.message
        if (r.sha256 or "").lower() != sha:
            return "failed", tr("empreinte différente renvoyée par la clé")
        return ("same" if r.unchanged else "ok"), ""


@dataclass
class _Outcome:
    status: str
    message: str = ""
    code: str | None = None
    name: str = ""
    reconciled: bool = False
    fatal: bool = False


def _resolve(on_conflict: ConflictCb | None, item: PlanItem, name: str) -> str:
    if on_conflict is None:
        return SKIP
    try:
        r = on_conflict(item, name)
    except Exception:  # noqa: BLE001
        return SKIP
    return r if r in (REPLACE, RENAME, SKIP) else SKIP


def _rename(item: PlanItem, remote: list[c.RemoteFile], plan: list[PlanItem], long_names: bool) -> str:
    others = [i.machine_name for i in plan if i is not item]
    return naming.machine_name(item.source.title, [f.name for f in remote], others, long_names)


def _reconcile(client, name: str, sha: str, known_before: list[c.RemoteFile]) -> _Outcome | None:
    """Après une réponse ambiguë : /files décide. None si /files est injoignable."""
    try:
        files = client.files()
    except DongleError:
        return None
    for f in files:
        if f.name.casefold() == name.casefold():
            if (f.sha256 or "").lower() == sha:
                return _Outcome(ST_OK, tr("Reçu (vérifié après coup via la liste des fichiers)."), name=f.name,
                                reconciled=True)
            was = any(k.name.casefold() == name.casefold() for k in known_before)
            if was:
                return _Outcome(ST_FAILED, tr("Non envoyé : l'ancien fichier est resté en place."),
                                code="not_received", name=name, reconciled=True)
            return _Outcome(ST_UNKNOWN, tr("Un fichier de ce nom existe sur la clé mais son contenu diffère : "
                                           "vérifiez la clé."), code="content_mismatch", name=name, reconciled=True)
    return _Outcome(ST_FAILED, tr("Non reçu : aucune trace du fichier sur la clé."), code="not_received",
                    name=name, reconciled=True)


def _upload_one(client, item, name, data, sha, overwrite, cancel, prog, waiter, on_conflict, remote,
                plan, long_names) -> _Outcome:
    attempts = 0
    conflict_handled = False
    full = [False]

    def watch(sent: int, tot: int) -> None:
        full[0] = full[0] or sent >= tot
        prog(sent, tot)

    while True:
        full[0] = False
        try:
            r = client.upload(name, data, overwrite=overwrite, progress=watch, cancel=cancel)
        except DongleCancelled:
            if full[0]:       # tous les octets sont partis : la clé a pu terminer, /files tranche
                for _ in range(RECONCILE_POLLS):
                    out = _reconcile(client, name, sha, remote)
                    if out is not None and out.status == ST_OK:
                        return out
                    time.sleep(RECONCILE_DELAY)       # la clé peut encore écrire le fichier
                return _Outcome(ST_UNKNOWN, tr("Annulé en toute fin d'envoi : le fichier a pu arriver sur la "
                                               "clé, vérifiez-la."), code="ambiguous", name=name)
            return _Outcome(ST_CANCELLED, tr("Envoi annulé."), name=name)
        except DongleConflict as exc:
            if exc.code in (c.E_IN_PROGRESS, c.E_USB_BUSY):
                attempts += 1
                if attempts >= MAX_RETRIES:
                    return _Outcome(ST_FAILED, exc.message + " (3 essais)", code=exc.code, name=name)
                delay = min(MAX_RETRY_DELAY, exc.retry_after if exc.retry_after is not None
                            else DEFAULT_RETRY_DELAY)
                if waiter(delay):
                    return _Outcome(ST_CANCELLED, tr("Envoi annulé pendant l'attente."), name=name)
                continue
            if exc.code == c.E_EXISTS and not conflict_handled:
                conflict_handled = True
                choice = _resolve(on_conflict, item, name)
                if choice == REPLACE:
                    overwrite = True
                    continue
                if choice == RENAME:
                    try:
                        refreshed = client.files()
                    except DongleError as e2:
                        return _Outcome(ST_FAILED, e2.message, code=e2.code, name=name)
                    remote[:] = refreshed
                    name = _rename(item, remote, plan, long_names)
                    item.machine_name = name
                    continue
                return _Outcome(ST_SKIPPED, tr("Ignoré : un fichier de ce nom existe déjà."), code=exc.code, name=name)
            return _Outcome(ST_FAILED, exc.message, code=exc.code, name=name)
        except (DongleAuthError, DongleForbidden) as exc:
            return _Outcome(ST_FAILED, exc.message, code=exc.code, name=name, fatal=True)
        except DongleStorageError as exc:
            fatal = exc.code == c.E_SD_UNAVAILABLE
            return _Outcome(ST_FAILED, exc.message, code=exc.code, name=name, fatal=fatal)
        except (DongleTimeout, DongleUnreachable, DongleServerError, DongleProtocolError) as exc:  # 200 illisible : la clé a pu écrire
            out = _reconcile(client, name, sha, remote)
            silent = isinstance(exc, DongleTimeout)       # clé muette : ne pas attendre le délai complet pour chaque motif restant
            if out is not None:
                if out.status == ST_FAILED:
                    out.message += f" ({exc.message})"
                out.fatal = silent and out.status != ST_OK
                return out
            return _Outcome(ST_UNKNOWN, tr("Résultat incertain : la clé n'a pas répondu et la liste des "
                                           "fichiers est inaccessible. Vérifiez la clé."), code=exc.code or "ambiguous",
                            name=name, fatal=silent)
        except DongleError as exc:
            return _Outcome(ST_FAILED, exc.message, code=exc.code, name=name)
        if (r.sha256 or "").lower() != sha:
            return _reconcile(client, name, sha, remote) or \
                _Outcome(ST_FAILED, tr("La clé a renvoyé une empreinte différente."), code=c.E_CHECKSUM, name=name)
        return _Outcome(ST_OK, tr("Fichier déjà identique.") if r.unchanged else tr("Envoyé."), name=r.name or name)


def delete_remote(client, name: str) -> None:
    client.delete(name)
