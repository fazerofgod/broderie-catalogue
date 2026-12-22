"""Lecture d'un fichier de broderie en `Design` : EXP maison, VIP refusé, le reste via pyembroidery."""
from __future__ import annotations

import os
import struct
from typing import Any

from core import palettes
from core.i18n import tr
from core.formats.design import Design, DesignBuilder, ThreadColor
from core.formats.exp import parse_exp
from core.formats.registry import FORMATS, extension_of

MAX_FILE_SIZE = 64 * 1024 * 1024      # au-delà : refus (protège la mémoire)


def _pyembroidery_read(path: str) -> Any:
    """Lecture pyembroidery isolée (remplaçable dans les tests)."""
    import pyembroidery
    return pyembroidery.read(path)


def _error(ext: str, message: str, previewable: bool = True) -> Design:
    return Design(format=ext, error=message, previewable=previewable)


def _color_from_thread(t: Any, ext: str) -> ThreadColor:
    rgb = int(getattr(t, "color", 0) or 0) & 0xFFFFFF
    desc = palettes.clean_text(getattr(t, "description", None))
    return ThreadColor(rgb=rgb, name=desc or palettes.name_for_rgb(rgb),
                       brand=palettes.clean_text(getattr(t, "brand", None)),
                       ref=palettes.clean_text(getattr(t, "catalog_number", None)),
                       origin=ext)


def _assign_colors(d: Design, threads: list[Any], ext: str) -> None:
    """Un fil par bloc (index conservé) ; sans fil : couleur par défaut approximative.

    Les teintes XXX (premier fil parasite 0x140000) et PCS sont signalées peu fiables par leur origine.
    """
    nonempty = [i for i, b in enumerate(d.blocks) if not b.empty]
    missing = sum(1 for i in nonempty if i >= len(threads))
    by_block: dict[int, Any] = {i: threads[i] for i in range(min(len(threads), len(d.blocks)))}
    if missing and len(threads) >= len(nonempty):
        by_block = dict(zip(nonempty, threads))     # blocs vides intermédiaires : fils pris dans l'ordre
        missing = 0
    d.colors = []
    for i in range(len(d.blocks)):
        if i in by_block:
            d.colors.append(_color_from_thread(by_block[i], ext))
        else:
            rgb = palettes.default_rgb(i)
            d.colors.append(ThreadColor(rgb, palettes.name_for_rgb(rgb), origin="default"))
    if threads and missing:
        d.warnings.append(tr("Palette du fichier incomplète ({threads} fils pour {colors} couleurs) : couleurs manquantes approximatives.",
                             threads=len(threads), colors=len(nonempty)))


def _from_pattern(pat: Any, ext: str) -> Design:
    import pyembroidery as pe
    mask = pe.COMMAND_MASK
    b = DesignBuilder(ext)
    for x, y, cmd in pat.stitches:
        c = cmd & mask
        if c == pe.STITCH:
            b.stitch(float(x), float(y))
        elif c == pe.JUMP:
            b.jump()
        elif c == pe.TRIM:
            b.trim()
        elif c == pe.COLOR_CHANGE:
            b.color_change()
        elif c in (pe.STOP, pe.NEEDLE_SET, pe.SEQUIN_EJECT, pe.SEQUIN_MODE):
            b.lift()
        elif c == pe.END:
            break
    d = b.finish()
    _assign_colors(d, list(pat.threadlist), ext)
    return d


def read_design(path: str | os.PathLike) -> Design:
    """Lit un motif. Ne lève jamais d'exception : toute panne devient `Design.error`."""
    p = str(path)
    ext = extension_of(p)
    info = FORMATS.get(ext)
    if info is None:
        return _error(ext, tr("Format non lisible : extension non prise en charge."), False)
    if not info.previewable:
        return _error(ext, tr("Format {fmt} non pris en charge : le fichier est listé mais ne peut pas être prévisualisé.",
                              fmt=ext.upper()), False)
    try:
        size = os.stat(p).st_size
        if size > MAX_FILE_SIZE:
            return _error(ext, tr("Fichier trop volumineux pour être analysé."))
        if ext == "exp":
            with open(p, "rb") as f:
                d = parse_exp(f.read())
            if d.ok:
                _assign_colors(d, [], "exp")
            return d
        pat = _pyembroidery_read(p)
        if pat is None:
            return _error(ext, tr("Format non lisible : fichier corrompu ou variante non prise en charge."))
        d = _from_pattern(pat, ext)
        return d
    except OSError as exc:
        e = _error(ext, tr("Fichier illisible : {reason}", reason=exc.strerror or exc))
        e.transient = True
        return e
    except (TypeError, ValueError, struct.error, IndexError, EOFError):  # fichier vide/tronqué : erreurs bas niveau de pyembroidery
        return _error(ext, tr("Format non lisible : fichier corrompu ou variante non prise en charge."))
    except Exception as exc:  # noqa: BLE001 - jamais d'exception vers l'appelant
        return _error(ext, tr("Format non lisible : {kind}.", kind=type(exc).__name__))
