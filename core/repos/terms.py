"""Index des termes d'un tag ou d'une famille (libellés FR/EN, nom brut, alias) : unique dans toute la base."""
from __future__ import annotations

import sqlite3
from typing import Iterable

from core.textutil import normalize_spaces, term_key


class TermTaken(Exception):
    """Le terme appartient déjà à un autre propriétaire (`owner_id`)."""

    def __init__(self, owner_id: int, term: str) -> None:
        super().__init__(term)
        self.owner_id = owner_id
        self.term = term


class Terms:
    """Accès à une table de termes : (table de termes, colonne propriétaire, table propriétaire)."""

    def __init__(self, table: str, owner_col: str, owner_table: str) -> None:
        self.table, self.col, self.owner = table, owner_col, owner_table

    def resolve(self, c: sqlite3.Connection, text: str) -> int | None:
        """Id du propriétaire du terme `text` (insensible à la casse, aux accents et aux espaces)."""
        r = c.execute(f"SELECT {self.col} FROM {self.table} WHERE term_key=?", (term_key(text),)).fetchone()
        return int(r[0]) if r else None

    def add(self, c: sqlite3.Connection, owner_id: int, texts: Iterable[str | None],
            skip_taken: bool = False) -> None:
        """Ajoute des termes à `owner_id` ; `TermTaken` si l'un appartient à un autre propriétaire
        (ignoré avec `skip_taken`, pour les formes déduites du vocabulaire)."""
        for text in texts:
            text = normalize_spaces(text or "")
            if not text:
                continue
            key = term_key(text)
            have = self.resolve(c, text)
            if have is not None and have != owner_id:
                if skip_taken:
                    continue
                raise TermTaken(have, text)
            c.execute(f"INSERT INTO {self.table}(term_key, {self.col}, term) VALUES(?,?,?) "
                      "ON CONFLICT(term_key) DO UPDATE SET term=excluded.term", (key, owner_id, text))

    def _own_keys(self, c: sqlite3.Connection, owner_id: int) -> set[str]:
        r = c.execute(f"SELECT name, label_fr, label_en FROM {self.owner} WHERE id=?", (owner_id,)).fetchone()
        return {term_key(v) for v in (r or ()) if v}

    def aliases(self, c: sqlite3.Connection, owner_id: int) -> list[str]:
        """Termes qui ne sont ni le nom, ni un libellé (donc supprimables)."""
        own = self._own_keys(c, owner_id)
        return [r["term"] for r in c.execute(
            f"SELECT term_key, term FROM {self.table} WHERE {self.col}=? ORDER BY term_key", (owner_id,))
            if r["term_key"] not in own]

    def set_aliases(self, c: sqlite3.Connection, owner_id: int, texts: Iterable[str]) -> None:
        """Remplace les alias ; ne supprime jamais le nom ni les libellés."""
        own = self._own_keys(c, owner_id)
        wanted = {term_key(t): normalize_spaces(t) for t in texts if normalize_spaces(t)}
        for key in [term_key(a) for a in self.aliases(c, owner_id)]:
            if key not in wanted:
                c.execute(f"DELETE FROM {self.table} WHERE term_key=?", (key,))
        self.add(c, owner_id, [t for k, t in wanted.items() if k not in own])

    def move(self, c: sqlite3.Connection, src: int, dst: int) -> None:
        """Rattache tous les termes de `src` à `dst`."""
        c.execute(f"UPDATE {self.table} SET {self.col}=? WHERE {self.col}=?", (dst, src))

    def all_terms(self, c: sqlite3.Connection) -> dict[int, list[str]]:
        """{propriétaire: tous ses termes}, pour l'autocomplétion."""
        out: dict[int, list[str]] = {}
        for r in c.execute(f"SELECT {self.col} AS o, term FROM {self.table} ORDER BY term_key"):
            out.setdefault(r["o"], []).append(r["term"])
        return out


TAG_TERMS = Terms("tag_term", "tag_id", "tag")
FAMILY_TERMS = Terms("tag_family_term", "family_id", "tag_family")
