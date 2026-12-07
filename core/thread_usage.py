"""Consommation de fil par couleur du motif, comparée au restant de la bobine attribuée (sans Qt)."""
from __future__ import annotations

from dataclasses import dataclass

from core.i18n import tr
from core import spools
from core.color_parts import parts
from core.formats.reader import read_design

OK, LOW, SHORT = "ok", "low", "short"
UNKNOWN_STOCK, UNKNOWN_LEN = "unknown_stock", "unknown_len"
LOW_PCT, SHORT_PCT = 50, 100
# shortcut: ΔE2000 max pour retenir une bobine « la plus proche » (~ « assez proche » du sélecteur) ;
# à resserrer si l'estimation produit trop d'alertes à tort.
MAX_ESTIMATE_DELTA = 8.0


def thread_lengths(path: str, scale: float = 1.0) -> dict[int, float]:
    """{index de bloc: mètres de fil de dessus estimés}. Lecture + analyse du fichier : thread de travail.
    `scale` : échelle de la correction enregistrée (la longueur suit l'échelle ; la rotation ne la change pas).
    Un bloc vide (sans point) n'est pas listé."""
    d = read_design(path)
    return {p.index: p.length_mm / 1000 * spools.THREAD_FACTOR * scale for p in parts(d)} if d.ok else {}


@dataclass(frozen=True)
class UsageRow:
    index: int
    cm: float | None
    pct: float | None
    level: str
    text: str


def _num(x: float, nd: int = 0) -> str:
    return f"{x:.{nd}f}".replace(".", ",")


def usage_rows(lengths_m: dict[int, float], spool_by_index: dict, indices) -> list[UsageRow]:
    """Une ligne par index. Blocs partageant une bobine : le niveau et le % sont CUMULÉS sur la bobine,
    le texte montre le cm de la ligne et ce % cumulé."""
    metres = {i: lengths_m[i] for i in indices if i in lengths_m}
    total: dict[int, float] = {}                 # id de bobine -> mètres cumulés
    for i, m in metres.items():
        if spool_by_index.get(i) is not None:
            k = spool_by_index[i].id
            total[k] = total.get(k, 0.0) + m
    rows = []
    for i in indices:
        if i not in metres:
            rows.append(UsageRow(i, None, None, UNKNOWN_LEN, "longueur inconnue"))
            continue
        cm, sp = metres[i] * 100, spool_by_index.get(i)
        rem = None if sp is None else sp.remaining_m
        if rem is None:
            rows.append(UsageRow(i, cm, None, UNKNOWN_STOCK, f"{_num(cm)} cm · restant inconnu"))
        elif rem <= 0:
            rows.append(UsageRow(i, cm, None, SHORT, f"{_num(cm)} cm · bobine vide"))
        else:
            pct = round(total[sp.id] / rem * 100, 1)       # niveau calculé sur le % affiché : teinte = texte
            level = SHORT if pct >= SHORT_PCT else LOW if pct >= LOW_PCT else OK
            rows.append(UsageRow(i, cm, pct, level, f"{_num(cm)} cm · {_num(pct, 1)} % du restant"))
    return rows


def stock_notices(rows: list[UsageRow], spool_by_index: dict, estimated: bool = False) -> list[str]:
    """Remarques non bloquantes (une par bobine) pour les lignes SHORT / LOW ; cm = cumul des blocs de la bobine.
    `estimated` : bobines devinées (la plus proche), message nuancé."""
    cm: dict = {}
    level: dict = {}
    for r in rows:
        sp = spool_by_index.get(r.index)
        if sp is None or r.cm is None or r.level not in (SHORT, LOW):
            continue
        cm[sp.id] = cm.get(sp.id, 0.0) + r.cm
        level[sp.id] = SHORT if SHORT in (level.get(sp.id), r.level) else LOW
    out, seen = [], set()
    for r in rows:
        sp = spool_by_index.get(r.index)
        if sp is None or sp.id in seen or sp.id not in cm:
            continue
        seen.add(sp.id)
        rem = max(sp.remaining_m or 0.0, 0.0) * 100
        short = level[sp.id] == SHORT
        who = tr("{label} (bobine la plus proche)", label=sp.label) if estimated else sp.label
        if estimated:
            tpl = (tr("Fil peut-être insuffisant sur {who} : ~{need} cm nécessaires, {left} cm restants.") if short
                   else tr("Fil peut-être juste sur {who} : ~{need} cm nécessaires, {left} cm restants."))
        else:
            tpl = (tr("Fil insuffisant sur {who} : ~{need} cm nécessaires, {left} cm restants.") if short
                   else tr("Fil juste sur {who} : ~{need} cm nécessaires, {left} cm restants."))
        out.append(tpl.format(who=who, need=_num(cm[sp.id]), left=_num(rem)))
    return out


def estimate_spools(colors: dict[int, int], store, max_delta: float = MAX_ESTIMATE_DELTA) -> dict[int, object]:
    """{index: bobine de l'inventaire la plus proche de la couleur}, seulement si ΔE ≤ `max_delta`."""
    out = {}
    for i, rgb in colors.items():
        near = store.nearest(rgb, 1, max_delta)
        if near:
            out[i] = near[0][0]
    return out


def all_notices(lens_m: dict[int, float], assigned: dict, colors: dict[int, int], store,
                max_delta: float = MAX_ESTIMATE_DELTA) -> list[str]:
    """Remarques de stock : bobines attribuées, puis estimation pour les blocs sans bobine (couleurs du fichier)."""
    out = stock_notices(usage_rows(lens_m, assigned, list(assigned)), assigned)
    est = estimate_spools({i: c for i, c in colors.items() if i in lens_m and i not in assigned}, store, max_delta)
    return out + stock_notices(usage_rows(lens_m, est, list(est)), est, True)
