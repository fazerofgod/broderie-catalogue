"""Garde centrale : l'application n'écrit JAMAIS dans un dossier source (actif ou désactivé).

Comparaison sur chemins réels (liens symboliques résolus), normalisés NFC et insensibles à la casse
(volumes macOS/exFAT). Toute écriture de l'application (export USB, PDF, rapport, cache, données,
carte SD simulée) passe par `assert_writable`.

Deux exceptions volontaires, limitées : « Convertir en EXP » (`allow_conversion_write`, à côté de la source) et
l'import de motifs externes (`allow_external_write`, uniquement sous `<collection principale>/_external/`).
"""
from __future__ import annotations

import logging
import os
import threading
import unicodedata
from typing import Callable, Iterable

from core.i18n import tr

_lock = threading.Lock()
_providers: list[Callable[[], Iterable[str]]] = []
_static: set[str] = set()
_last: dict[Callable[[], Iterable[str]], list[str]] = {}     # derniers dossiers lus avec succès, par fournisseur
log = logging.getLogger(__name__)


class SourceWriteRefused(PermissionError):
    """Écriture refusée : la cible est dans un dossier source (message en français)."""

    def __init__(self, target: str, root: str) -> None:
        super().__init__(tr("Écriture refusée : « {name} » se trouve dans le dossier source « {root} ». L'application ne modifie "
               "jamais vos dossiers sources : choisissez un autre emplacement.",
               name=os.path.basename(target) or target, root=root))
        self.target, self.root = target, root


def canon(path: str | os.PathLike) -> str:
    """Chemin réel, NFC, casse neutralisée (clé de comparaison, pas un chemin d'accès)."""
    real = os.path.realpath(os.path.expanduser(os.fspath(path)))
    return unicodedata.normalize("NFC", real).casefold()


def add_provider(fn: Callable[[], Iterable[str]]) -> Callable[[], None]:
    """Enregistre une source de dossiers protégés (ex. tous les dossiers source du catalogue, y compris
    désactivés). Retourne une fonction de désinscription."""
    with _lock:
        _providers.append(fn)

    def remove() -> None:
        with _lock:
            if fn in _providers:
                _providers.remove(fn)
            _last.pop(fn, None)
    return remove


def protect(path: str | os.PathLike) -> None:
    with _lock:
        _static.add(os.fspath(path))


def unprotect(path: str | os.PathLike) -> None:
    with _lock:
        _static.discard(os.fspath(path))


def unprotect_all() -> None:
    with _lock:
        _static.clear()
        _providers.clear()
        _last.clear()


def roots() -> list[str]:
    with _lock:
        provs, static = list(_providers), set(_static)
    out = set(static)
    for p in provs:
        try:
            got = [os.fspath(x) for x in p()]
            with _lock:
                _last[p] = got
        except Exception as exc:  # noqa: BLE001 - une base momentanément indisponible ne désactive pas la garde
            log.warning("garde des sources : fournisseur en erreur (%r), derniers dossiers connus conservés", exc)
            with _lock:
                got = _last.get(p, [])
        out.update(got)
    return sorted(out)


def _inside(child: str, root: str) -> bool:
    return child == root or child.startswith(root.rstrip(os.sep) + os.sep)


def protecting_root(target: str | os.PathLike) -> str | None:
    c = canon(target)
    for r in roots():
        if _inside(c, canon(r)):
            return r
    return None


def is_protected(target: str | os.PathLike) -> bool:
    return protecting_root(target) is not None


def assert_writable(target: str | os.PathLike) -> None:
    r = protecting_root(target)
    if r is not None:
        raise SourceWriteRefused(os.fspath(target), r)


# --- exception volontaire : « Convertir en EXP » écrit à côté de la source -------------------------------
CONVERSION_EXTS = (".exp", ".inf", ".bmp")


class ConversionWriteRefused(PermissionError):
    """Écriture de conversion refusée (message en français) : seule la création d'un NOUVEAU .EXP/.INF/.BMP
    dans le dossier de la source est permise."""


def _same_dir(a: str, b: str) -> bool:
    return canon(a) == canon(b)


def allow_conversion_write(target_path: str | os.PathLike, source_path: str | os.PathLike,
                           *, temp: bool = False) -> None:
    """Autorise l'écriture d'un fichier produit par « Convertir en EXP » ; lève ConversionWriteRefused sinon.

    Seul cas permis : un NOUVEAU fichier .EXP/.INF/.BMP (ou, avec `temp=True`, son temporaire caché
    `.<nom>.part`) dans le MÊME dossier que la source existante. Refusés : écrasement (casse ignorée),
    autre dossier, autre extension, écriture sur la source elle-même. `assert_writable` reste la règle
    de tous les autres usages.
    """
    target, source = os.fspath(target_path), os.fspath(source_path)
    name = os.path.basename(target)
    if not os.path.isfile(source):
        raise ConversionWriteRefused(tr("Conversion refusée : fichier source introuvable."))
    if not _same_dir(os.path.dirname(os.path.abspath(target)), os.path.dirname(os.path.abspath(source))):
        raise ConversionWriteRefused(tr("Conversion refusée : « {name} » doit être dans le dossier de la source.", name=name))
    if temp:
        ok = name.startswith(".") and name.endswith(".part") and \
            os.path.splitext(name[1:-len(".part")])[1].lower() in CONVERSION_EXTS
    else:
        ok = os.path.splitext(name)[1].lower() in CONVERSION_EXTS
    if not ok:
        raise ConversionWriteRefused(tr("Conversion refusée : « {name} » n'est pas un fichier .EXP, .INF ou .BMP.", name=name))
    if canon(target) == canon(source):
        raise ConversionWriteRefused(tr("Conversion refusée : la source ne peut pas être modifiée."))
    if not temp:
        try:
            taken = {n.casefold() for n in os.listdir(os.path.dirname(os.path.abspath(target)))}
        except OSError as exc:
            raise ConversionWriteRefused(tr("Conversion refusée : dossier illisible ({error}).", error=exc.strerror or exc)) from exc
        if name.casefold() in taken or os.path.lexists(target):
            raise ConversionWriteRefused(tr("Conversion refusée : « {name} » existe déjà (aucun écrasement).", name=name))


# --- exception volontaire : l'import de motifs externes écrit sous `<collection principale>/_external/` ----------
EXTERNAL_DIR = "_external"


class ExternalWriteRefused(PermissionError):
    """Écriture d'import refusée (message en français) : hors de `_external/` de la collection principale."""


def allow_external_write(target_path: str | os.PathLike, primary_root: str | os.PathLike) -> None:
    """Autorise une écriture sous `<primary_root>/_external/` (ou `_external/` lui-même ; jamais ailleurs dans la collection) ; lève
    ExternalWriteRefused sinon. L'appelant ne remplace jamais un fichier existant (copie `.part` puis `os.replace`
    vers un nom libre)."""
    base = canon(os.path.join(os.fspath(primary_root), EXTERNAL_DIR))
    c = canon(target_path)
    if not _inside(c, base):
        raise ExternalWriteRefused(tr("Import refusé : « {name} » doit être dans le dossier « {dir} » de la collection principale.",
                                      name=os.path.basename(os.fspath(target_path)), dir=EXTERNAL_DIR))
