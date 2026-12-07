"""Ordre de broderie conseillé : enchaîne les motifs partageant le plus de fils (moins de changements de bobine)."""
from __future__ import annotations

from core import embroidery
from core.color_parts import parts
from core.formats.reader import read_design
from core.repos.spool_map import SpoolMapRepo


def signatures(db, store, pattern_ids) -> dict[int, frozenset]:
    """{id: ensemble des fils} : bobine assignée, sinon marque+réf du fichier, sinon rgb arrondi (16 niveaux)."""
    out: dict[int, frozenset] = {}
    for pid in dict.fromkeys(pattern_ids):
        path = embroidery.pattern_path(db, pid)
        d = read_design(path) if path else None
        if d is None or not d.ok:
            out[pid] = frozenset()
            continue
        assign = SpoolMapRepo(db).get_assignments(pid, store)
        sig = set()
        for p in parts(d):
            col = d.colors[p.index] if p.index < len(d.colors) else None
            if assign.get(p.index):
                sig.add(("spool", assign[p.index]))
            elif col is not None and col.brand and col.ref:
                sig.add(("ref", col.brand.lower(), col.ref.lower()))
            else:
                sig.add(("rgb", p.rgb >> 20 & 15, p.rgb >> 12 & 15, p.rgb >> 4 & 15))
        out[pid] = frozenset(sig)
    return out


def suggested_order(db, store, pattern_ids, sigs: dict | None = None) -> list[int]:
    ids = list(dict.fromkeys(pattern_ids))
    sigs = sigs or signatures(db, store, ids)
    freq: dict = {}
    for i in ids:
        for t in sigs[i]:
            freq[t] = freq.get(t, 0) + 1
    rank = {i: n for n, i in enumerate(ids)}
    todo = sorted(ids, key=lambda i: (-sum(freq[t] for t in sigs[i]), rank[i]))
    order = [todo.pop(0)] if todo else []
    while todo:
        cur = sigs[order[-1]]

        def jac(i: int) -> float:
            u = len(cur | sigs[i])
            return len(cur & sigs[i]) / u if u else 0.0
        best = max(todo, key=lambda i: (jac(i), -rank[i]))
        todo.remove(best)
        order.append(best)
    return order


def thread_changes(db, store, order, sigs: dict | None = None) -> list[int]:
    """Fils nouveaux de chaque motif par rapport au précédent (len(order) - 1 valeurs) ; sum() = coût total."""
    order = list(order)
    sigs = sigs or signatures(db, store, order)
    return [len(sigs[b] - sigs[a]) for a, b in zip(order, order[1:])]
