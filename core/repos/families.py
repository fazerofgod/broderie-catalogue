"""Familles de tailles : lecture seule, sans Qt (colonnes family_id / unit_id, migration 007)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Iterable

from core.db import Database
from core.machine import PROFILE, check_dims

_CHUNK = 500


@dataclass(frozen=True)
class SizeVariant:
    card_id: int
    size_label: str | None
    w_mm: float | None
    h_mm: float | None
    formats: tuple[str, ...]        # « EXP » d'abord (si présent), puis les autres, majuscules
    has_exp: bool
    fits_hoop: bool                 # dimensions connues et contenues dans un cerceau du profil


class FamilyRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    @property
    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def sizes_of(self, unit_id: int) -> list[SizeVariant]:
        """Tailles (cartes) d'une unité, triées par aire croissante. Hors famille : une seule carte."""
        rows = self._c.execute(
            "SELECT card_id, format, lead_id, width_mm, height_mm, size_label, size_area, id FROM pattern "
            "WHERE unit_id=? ORDER BY id", (unit_id,)).fetchall()
        cards: dict[int, dict] = {}
        for r in rows:
            c = cards.setdefault(r["card_id"], {"fmts": set(), "lead": None})
            c["fmts"].add(r["format"].upper())
            if r["lead_id"] is None:
                c["lead"] = r
        out = []
        for cid, c in cards.items():
            lead = c["lead"]
            if lead is None:
                continue
            w, h = lead["width_mm"], lead["height_mm"]
            fmts = tuple(sorted(c["fmts"], key=lambda f: (f != "EXP", f)))
            fits = w is not None and h is not None and check_dims(w, h, PROFILE).hoop is not None
            out.append((lead["size_area"] if lead["size_area"] is not None else
                        (w * h if w is not None and h is not None else None), cid,
                        SizeVariant(cid, lead["size_label"], w, h, fmts, "EXP" in fmts, fits)))
        out.sort(key=lambda t: (t[0] is None, t[0] or 0.0, t[1]))
        return [t[2] for t in out]

    def family_counts(self, unit_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
        """unit_id -> (nombre de tailles = cartes, nombre de formats distincts de l'unité)."""
        ids = list(dict.fromkeys(unit_ids))
        out: dict[int, tuple[int, int]] = {}
        for i in range(0, len(ids), _CHUNK):
            part = ids[i:i + _CHUNK]
            for r in self._c.execute(
                    "SELECT unit_id AS u, count(DISTINCT card_id) AS n, count(DISTINCT format) AS f "
                    f"FROM pattern WHERE unit_id IN ({','.join('?' * len(part))}) GROUP BY unit_id", part):
                out[r["u"]] = (r["n"], r["f"])
        return out
