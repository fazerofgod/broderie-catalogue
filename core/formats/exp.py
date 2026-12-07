"""Lecteur maison du format EXP (Melco) : 2 octets signés dx, dy par point, y -= dy.

Codes de contrôle (0x80 puis un octet de code, puis un déplacement dx, dy) :
- 0x80 0x80 : coupe (TRIM), déplacement ignoré ;
- 0x80 0x04 : saut (JUMP) avec déplacement non cousu ;
- 0x80 0x01 : changement de couleur, déplacement non cousu ;
- 0x80 0x02 : saut (jamais un point cousu), déplacement non cousu ;
- autre code : avertissement, code et déplacement ignorés (aucun déplacement), lecture continuée.
Unité : 0,1 mm.
"""
from __future__ import annotations

from collections import Counter

from core.i18n import tr
from core.formats.design import Design, DesignBuilder


def _s8(v: int) -> int:
    return v - 256 if v > 127 else v


def iter_exp(data: bytes, warnings: list[str]):
    """Décode EXP en commandes ('stitch'|'jump'|'trim'|'color'|'lift', x, y) ; avertissements ajoutés."""
    n = len(data)
    i = 0
    x = y = 0
    unknown: Counter[int] = Counter()
    truncated = False
    while i + 1 < n:
        b0, b1 = data[i], data[i + 1]
        if b0 != 0x80:
            x += _s8(b0)
            y -= _s8(b1)
            yield "stitch", float(x), float(y)
            i += 2
            continue
        have_move = i + 3 < n
        if not have_move:
            truncated = True
        dx = _s8(data[i + 2]) if have_move else 0
        dy = _s8(data[i + 3]) if have_move else 0
        if b1 == 0x80:
            yield "trim", float(x), float(y)
        elif b1 in (0x04, 0x02):
            x += dx
            y -= dy
            yield "jump", float(x), float(y)
        elif b1 == 0x01:
            x += dx
            y -= dy
            yield "color", float(x), float(y)
        else:
            unknown[b1] += 1            # ignoré : ni déplacement ni rupture du tracé
        i += 4 if have_move else n - i
    if i < n:
        truncated = True
    if truncated:
        warnings.append(tr("Fichier tronqué : fin de données incomplète."))
    for code, count in sorted(unknown.items()):
        warnings.append(tr("Code de contrôle EXP inconnu 0x{code} ignoré ({count} fois).", code=f"{code:02X}", count=count)
                        if count > 1 else tr("Code de contrôle EXP inconnu 0x{code} ignoré.", code=f"{code:02X}"))


def parse_exp(data: bytes) -> Design:
    """Analyse un fichier EXP déjà lu en mémoire ; ne lève jamais d'exception."""
    b = DesignBuilder("exp")
    d = b.design
    if not data:
        d.error = "Fichier vide."
        return d
    actions = {"stitch": b.stitch, "jump": lambda x, y: b.jump(), "trim": lambda x, y: b.trim(),
               "color": lambda x, y: b.color_change(), "lift": lambda x, y: b.lift()}
    for kind, x, y in iter_exp(data, d.warnings):
        actions[kind](x, y)
    return b.finish()


def exp_to_pattern(data: bytes):
    """EXP -> `pyembroidery.EmbPattern` (mêmes règles que `parse_exp`), pour l'aperçu Qt."""
    import pyembroidery as pe
    pat = pe.EmbPattern()
    cmds = {"stitch": pe.STITCH, "jump": pe.JUMP, "trim": pe.TRIM, "color": pe.COLOR_CHANGE}
    for kind, x, y in iter_exp(data, []):
        if kind in cmds:
            pat.add_stitch_absolute(cmds[kind], x, y)
    pat.add_command(pe.END)
    return pat
