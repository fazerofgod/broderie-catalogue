"""Dessin des cartes de motif (grille) : papier clair, titre, badges de formats."""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter

from core.design_check import estimate_seconds, format_duration
from core.i18n import tr, trn
from core.models import Motif
from ui.theme import tokens as tk

BADGE_H, BADGE_PAD, BADGE_GAP = 15, 5, 4


def no_exp_text() -> str:
    return tr("À convertir")


def inf_text() -> dict:
    return {"ok": tr("Palette .INF présente"), "partial": tr("Palette .INF incomplète"),
                "invalid": tr("Palette .INF illisible")}


def dims_text(m: Motif) -> str:
    if m.width_mm is None or m.height_mm is None:
        return ""
    return f"{round(m.width_mm)} × {round(m.height_mm)} mm"


def duration_text(m: Motif) -> str:
    """« ≈ 45 min » (points équivalents, sinon points) ; « » tant que le motif n'est pas analysé."""
    if None in (m.stitch_count, m.trim_count, m.color_changes):
        return ""
    stitches = m.weighted_stitches if m.weighted_stitches is not None else m.stitch_count
    return "≈ " + format_duration(estimate_seconds(stitches, m.trim_count, m.color_changes))


def dims_cm_mm(dims: str) -> str:
    """« 100x150 » (mm, Result.dims) -> « 10 × 15 cm · 100 × 150 mm » ; « » si illisible."""
    try:
        w, h = (float(x) for x in dims.lower().replace("×", "x").split("x"))
    except ValueError:
        return ""
    n = lambda v: f"{v:g}"
    return f"{n(round(w / 10, 1))} × {n(round(h / 10, 1))} cm · {n(round(w))} × {n(round(h))} mm"


def ordered_formats(m: Motif) -> list[str]:
    """Formats de la carte : EXP d'abord (format de la machine), puis ordre alphabétique."""
    fmts = set(m.formats or (m.format,))
    return sorted(fmts, key=lambda f: (f != "exp", f))


def badge_font(base: QFont) -> QFont:
    f = QFont(base)
    f.setPointSizeF(11.0)
    f.setWeight(QFont.Weight.DemiBold)
    return f


def fit_badges(labels: list[str], fm: QFontMetrics, width: int) -> tuple[list[str], int]:
    """Badges tenant dans `width` ; (libellés dessinés, largeur occupée). Le reste devient « +n »."""
    def w(text: str) -> int:
        return fm.horizontalAdvance(text) + 2 * BADGE_PAD

    for keep in range(len(labels), -1, -1):
        shown = labels[:keep]
        if keep < len(labels):
            shown = shown + [f"+{len(labels) - keep}"]
        total = sum(w(s) for s in shown) + BADGE_GAP * max(0, len(shown) - 1)
        if total <= width:
            return shown, total
    return [], 0


def inf_label(status: str | None) -> str:
    """Libellé du mini-badge .INF : « INF » si la palette est lisible, « INF ! » sinon (pas la couleur seule)."""
    return "" if status not in inf_text() else "INF" if status == "ok" else "INF !"


def unit_formats(m: Motif) -> list[str]:
    """Formats affichés sur la vignette : ceux de toute la famille de tailles (sinon de la carte)."""
    if not m.unit_formats:
        return ordered_formats(m)
    return sorted(set(m.unit_formats), key=lambda f: (f != "exp", f))


def size_badge(m: Motif, fm: QFontMetrics, width: int) -> str:
    """Libellé du badge de tailles (« 4 tailles », compact « ×4 » si la ligne est étroite) ; « » si < 2 tailles."""
    n = m.n_sizes
    if n < 2:
        return ""
    full = trn(n, "{n} taille", "{n} tailles")
    return full if width >= fm.horizontalAdvance(full) + 2 * BADGE_PAD + 3 * 28 else f"×{n}"


def sizes_text(m: Motif) -> str:
    """« 4 tailles : 5X7, 6X10, 8X12, 10X16 · formats EXP, PES » (vide hors famille) : infobulle et accessibilité."""
    if m.n_sizes < 2:
        return ""
    fmts = ", ".join(f.upper() for f in unit_formats(m))
    return (trn(m.n_sizes, "{n} taille : {sizes}", "{n} tailles : {sizes}", sizes=", ".join(m.size_labels))
            + (tr(" · formats {fmts}", fmts=fmts) if fmts else ""))


def paint_badges(p: QPainter, rect: QRect, m: Motif, t: tk.Tokens) -> int:
    """Dessine les badges dans `rect` ; retourne la largeur occupée.

    Ordre : [n tailles] [formats de la famille… +n] [INF]. Le badge de tailles et l'INF sont réservés
    avant le calcul du « +n » : aucun débordement.
    """
    p.save()
    p.setFont(badge_font(p.font()))
    fm = QFontMetrics(p.font())
    labels = [f.upper() for f in unit_formats(m)]
    if not m.unit_has_exp:
        labels.insert(0, no_exp_text())
    size = size_badge(m, fm, rect.width())
    size_w = fm.horizontalAdvance(size) + 2 * BADGE_PAD + BADGE_GAP if size else 0
    if size and size_w - BADGE_GAP > rect.width():
        size, size_w = "", 0
    inf = inf_label(m.inf_status)
    inf_w = fm.horizontalAdvance(inf) + 2 * BADGE_PAD + BADGE_GAP if inf else 0   # réservé : « +n » reste correct
    shown, total = fit_badges(labels, fm, rect.width() - inf_w - size_w)
    if inf and not shown and labels:
        inf = ""                                 # plus aucune place même pour « +n » : l'indicateur cède
    elif inf:
        total += inf_w
        shown = shown + [inf]
    items = ([(size, "size")] if size else []) + [(s, "inf" if inf and i == len(shown) - 1 else "fmt")
                                                  for i, s in enumerate(shown)]
    total = total + size_w if total else max(0, size_w - BADGE_GAP)       # pas d'écart après le dernier badge
    x = rect.left()
    top = rect.top() + (rect.height() - BADGE_H) // 2
    for text, kind in items:
        w = fm.horizontalAdvance(text) + 2 * BADGE_PAD
        r = QRectF(x, top, w, BADGE_H)
        exp = kind == "fmt" and text == "EXP"
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tk.qcolor(t.soft if exp else t.badge))
        p.drawRoundedRect(r, 4, 4)
        if kind == "inf":
            tint = t.accent if m.inf_status == "ok" else t.danger if m.inf_status == "invalid" else t.warning
        elif kind == "size":
            tint = t.text
        else:
            tint = t.accent if exp else t.text2
        p.setPen(tk.qcolor(tint))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        x += w + BADGE_GAP
    p.restore()
    return total
