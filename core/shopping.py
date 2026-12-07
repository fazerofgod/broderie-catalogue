"""Liste de courses de fil pour un ensemble de motifs (sans Qt)."""
from __future__ import annotations

import csv
import io
import math

from core import embroidery, spools
from core.i18n import tr
from core.formats.reader import read_design
from core.color_parts import parts
from core.repos.spool_map import SpoolMapRepo

COLUMNS = ("brand", "ref", "name", "hex", "needed_m", "available_m", "missing_m", "spools_to_buy", "to_choose", "patterns")


def shopping_list(db, store, pattern_ids) -> list[dict]:
    """Lignes {brand, ref, name, rgb, needed_m, available_m, missing_m, spools_to_buy, to_choose, patterns}.
    Bloc avec bobine : une ligne par bobine (cumul des motifs). Sans bobine : une ligne « à choisir » par couleur."""
    assigned: dict[str, dict] = {}
    choose: dict[int, dict] = {}
    for pid in dict.fromkeys(pattern_ids):
        title = db.connection().execute("SELECT title FROM pattern WHERE id=?", (pid,)).fetchone()
        path = embroidery.pattern_path(db, pid)
        if title is None or path is None:
            continue
        design = read_design(path)
        if not design.ok:
            continue
        scale = embroidery.fix_scale(db, pid)
        assign = SpoolMapRepo(db).get_assignments(pid, store)
        for p in parts(design):
            m = p.length_mm / 1000 * spools.THREAD_FACTOR * scale
            sid = assign.get(p.index)
            if sid:
                row = assigned.setdefault(sid, {"needed_m": 0.0, "patterns": []})
            else:
                col = design.colors[p.index] if p.index < len(design.colors) else None
                row = choose.setdefault(p.rgb, {"brand": getattr(col, "brand", None) or "",
                                                "ref": getattr(col, "ref", None) or "",
                                                "name": getattr(col, "name", None) or "", "rgb": p.rgb,
                                                "needed_m": 0.0, "patterns": []})
            row["needed_m"] += m
            if title["title"] not in row["patterns"]:
                row["patterns"].append(title["title"])
    rows: list[dict] = []
    for sid, a in assigned.items():
        sp = store.get(sid)
        avail = None if sp is None else sp.remaining_m
        missing = a["needed_m"] if sp is None else (0.0 if avail is None else max(0.0, a["needed_m"] - avail))
        buy = math.ceil(round(missing / sp.length_m, 6)) if sp is not None and sp.length_m and missing > 0 else 0
        rows.append({"brand": sp.brand if sp else "", "ref": sp.ref if sp else "", "name": sp.name if sp else "",
                     "rgb": sp.rgb if sp else 0, "needed_m": a["needed_m"], "available_m": avail,
                     "missing_m": missing, "spools_to_buy": buy, "to_choose": False, "patterns": a["patterns"]})
    for c in choose.values():
        rows.append({**c, "available_m": None, "missing_m": c["needed_m"], "spools_to_buy": 0, "to_choose": True})
    rows.sort(key=lambda r: (0 if r["missing_m"] > 0 and not r["to_choose"] else 1 if r["to_choose"] else 2,
                             -r["missing_m"], r["brand"].lower(), r["ref"].lower(), r["rgb"]))
    return rows


def to_csv(rows: list[dict]) -> str:
    """CSV « ; » avec BOM UTF-8 (Excel)."""
    out = io.StringIO()
    w = csv.writer(out, delimiter=";", lineterminator="\r\n")
    w.writerow(COLUMNS)
    f = lambda x: "" if x is None else f"{x:.2f}".replace(".", ",")      # noqa: E731
    for r in rows:
        w.writerow([r["brand"], r["ref"], r["name"], spools.hex_of(r["rgb"]), f(r["needed_m"]), f(r["available_m"]),
                    f(r["missing_m"]), "" if r["to_choose"] else r["spools_to_buy"], tr("oui") if r["to_choose"] else "",
                    ", ".join(r["patterns"])])
    return "﻿" + out.getvalue()
