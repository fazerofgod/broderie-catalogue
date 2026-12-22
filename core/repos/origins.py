"""Provenance des fichiers de la collection (table pattern_origin, migrations 016 et 017).

Une ligne par empreinte de fichier (`sha256`, comme `pattern.sha256`) ; la première provenance connue est gardée
(INSERT OR IGNORE). `content_sha256` : empreinte du fichier téléchargé avant traitement (dessin vectorisé), pour
reconnaître un même contenu déjà importé. `parent_sha256` : copie modifiée, parent immédiat (pas de remontée)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from core.db import Database
from core.nas import SITE as NAS_SITE
from core.repos.terms import TAG_TERMS
from core.textutil import fold_text

LICENSE_TYPES = ("cc0", "public_domain", "attribution", "restricted", "unknown")
STATUSES = ("downloaded", "vectorized")
IMPORTED_TAG = "Modèle importé"     # tag manuel posé sur tout motif ajouté (provenance ≠ « manual »)
IMPORTED_SQL = "o.site NOT IN ('', 'manual')"     # provenance « importé » (alias o = pattern_origin) : tag et filtre


def tag_imported(c: sqlite3.Connection, sha256: str | None = None) -> None:
    """Pose « Modèle importé » (créé au besoin) sur les motifs ayant une provenance autre que « manual » ; `sha256` : ce
    fichier seulement. N'écrase rien : une ligne existante (même rejetée) est gardée. Sert à `record` et à la migration 019."""
    ids = [r[0] for r in c.execute(
        "SELECT p.id FROM pattern p JOIN pattern_origin o ON o.sha256=p.sha256 "
        f"WHERE {IMPORTED_SQL} AND (? IS NULL OR o.sha256=?)", (sha256, sha256))]
    if not ids:
        return
    tid = TAG_TERMS.resolve(c, IMPORTED_TAG)
    if tid is None:                                  # le nom reste français : un nom de tag est une donnée utilisateur
        tid = int(c.execute("INSERT INTO tag(name, name_key, label_fr) VALUES(?,?,?)",
                            (IMPORTED_TAG, fold_text(IMPORTED_TAG), IMPORTED_TAG)).lastrowid)
        TAG_TERMS.add(c, tid, (IMPORTED_TAG,))
    c.executemany("INSERT OR IGNORE INTO pattern_tag(pattern_id, tag_id) VALUES(?,?)", [(i, tid) for i in ids])


@dataclass(frozen=True)
class Origin:
    sha256: str
    site: str                       # id de source ; « manual » : import local ou copie sans provenance
    parent_sha256: str | None = None
    item_key: str = ""
    page_url: str = ""
    download_url: str = ""
    price: str = ""
    license: str = ""               # libellé affiché
    license_type: str = "unknown"   # LICENSE_TYPES
    author: str = ""
    content_sha256: str = ""
    original_path: str = ""
    width: int | None = None
    height: int | None = None
    status: str = "downloaded"      # STATUSES
    source_version: str | None = None   # version de l'index de la source (collection NAS)
    fetched_at: str = ""


_COLS = tuple(f for f in Origin.__dataclass_fields__ if f != "fetched_at")


def _origin(r: sqlite3.Row) -> Origin:
    # colonnes inconnues ignorées : une base migrée par une version plus récente reste lisible
    return Origin(**{k: r[k] for k in r.keys() if k in Origin.__dataclass_fields__})


class OriginRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def _c(self) -> sqlite3.Connection:
        return self._db.connection()

    def record(self, origin: Origin) -> bool:
        """Pose la provenance si l'empreinte n'en a pas encore (la première gagne) ; True si la ligne a été écrite."""
        cur = self._c().execute(
            f"INSERT OR IGNORE INTO pattern_origin({', '.join(_COLS)}) VALUES({', '.join('?' * len(_COLS))})",
            tuple(getattr(origin, c) for c in _COLS))
        if cur.rowcount == 1:
            tag_imported(self._c(), origin.sha256)
        return cur.rowcount == 1

    def get(self, sha256: str) -> Origin | None:
        r = self._c().execute("SELECT * FROM pattern_origin WHERE sha256=?", (sha256,)).fetchone()
        return _origin(r) if r else None

    def by_content(self, content_sha256: str) -> list[Origin]:
        rows = self._c().execute("SELECT * FROM pattern_origin WHERE content_sha256=? ORDER BY fetched_at",
                                 (content_sha256,)).fetchall()
        return [_origin(r) for r in rows]

    def known_contents(self) -> frozenset[str]:
        """Contenus téléchargés dont le fichier produit est encore dans la collection (motif supprimé : ré-importable)."""
        rows = self._c().execute("SELECT o.content_sha256 FROM pattern_origin o JOIN pattern p ON p.sha256 = o.sha256 "
                                 "WHERE o.content_sha256 <> ''")
        return frozenset(r[0] for r in rows)

    def added_keys(self) -> frozenset[str]:
        """Clés (`Result.key`) des résultats de l'Explorer dont le fichier est dans la collection : `item_key` pour les
        sites et dessins, `nas_shared:<sha>` (empreinte du fichier du NAS) pour le catalogue distant. Une seule requête."""
        rows = self._c().execute("SELECT o.site, o.item_key, o.content_sha256 FROM pattern_origin o "
                                 "JOIN pattern p ON p.sha256 = o.sha256 WHERE o.site NOT IN ('', 'manual')")
        return frozenset(f"{NAS_SITE}:{r[2]}" if r[0] == NAS_SITE else r[1] for r in rows)
