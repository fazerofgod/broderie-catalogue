"""Arbre des dossiers du catalogue, construit en mémoire depuis `pattern_file` (sans widgets Qt).

Seuls les dossiers contenant au moins un motif (récursivement) existent dans l'arbre. Les chaînes
de dossiers « sans motif direct et avec un seul sous-dossier » sont condensées à l'affichage :
`Node.tail()` donne le dossier où mène l'ouverture de la tuile.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field, replace
from hashlib import sha1

from core.db import Database
from core.i18n import tr, trn
from core.textutil import plural  # noqa: F401  (réexporté : `fq.plural`)
from core.variants import PreviewSource, Variant, attach_variants, formats_of, preview_candidates
from ui.catalogue_query import Scope

COVER_CAP = 400 * 1024          # au-delà, la couverture préfère le plus petit fichier
NodeKey = tuple[int, str]       # (id du dossier source, chemin relatif POSIX) ; (0, "") = racine virtuelle

_ROWS_SQL = (
    "SELECT pf.folder_id AS fid, pf.rel_path AS rel, pf.size AS size, p.id AS pid, "
    "p.sha256 AS sha, sf.path AS src FROM pattern_file pf "
    "JOIN pattern p ON p.id=pf.pattern_id JOIN source_folder sf ON sf.id=pf.folder_id "
    "WHERE pf.missing_since IS NULL{extra}")
_VARIANTS_SQL = ("SELECT folder_id, rel_path, ext, kind, group_key, size, mtime_ns "
                 "FROM variant_file{extra}")


# --- libellés et tri -----------------------------------------------------------------------
def display_label(name: str) -> str:
    """« _ » remplacés par des espaces, bords nettoyés (le vrai nom reste dans l'info-bulle)."""
    return name.replace("_", " ").strip() or name


def sort_key(name: str) -> tuple:
    """Tri naturel (« 2 » avant « 10 »), insensible à la casse et aux accents ; « _… » en dernier."""
    folded = unicodedata.normalize("NFKD", display_label(name))
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch)).casefold()
    parts = re.split(r"(\d+)", folded)          # alternance str, nombre, str… (toujours str d'abord)
    return (name.startswith("_"), tuple(int(p) if i % 2 else p for i, p in enumerate(parts)), name)


def stable_hue(text: str) -> float:
    """Teinte 0..1 stable d'une exécution à l'autre (pas `hash()`, salé par processus)."""
    return int(sha1(text.encode("utf-8")).hexdigest()[:8], 16) / 2 ** 32


def count_text(patterns: int, folders: int) -> str:
    """« 12 motifs · 3 dossiers » (le segment dossiers disparaît s'il n'y en a pas)."""
    text = trn(patterns, "{n} motif", "{n} motifs")
    return f"{text} · {trn(folders, '{n} dossier', '{n} dossiers')}" if folders else text


# --- modèle ----------------------------------------------------------------------------------
@dataclass(frozen=True)
class PatternEntry:
    pattern_id: int
    name: str            # nom de fichier sans extension
    filename: str
    sha: str
    path: str            # chemin absolu
    size: int
    rel: str             # chemin relatif à la source
    variants: tuple[Variant, ...] = ()      # autres formats, .inf, images appariés (aperçu seulement)

    @property
    def formats(self) -> tuple[str, ...]:
        """« EXP » d'abord, puis les autres formats de broderie présents (uniques, triés)."""
        return formats_of(self.variants)

    @property
    def sources(self) -> tuple[PreviewSource, ...]:
        """Candidats d'aperçu ordonnés (EXP + .inf, formats couleur, image, EXP seul)."""
        return tuple(preview_candidates(self.rel, self.path, self.size, self.variants))

    @property
    def cover_key(self) -> tuple:
        """Plus petit = meilleur : le plus gros sous le plafond, sinon le plus petit au-dessus."""
        if self.size <= COVER_CAP:
            return (0, -self.size, self.path)
        return (1, self.size, self.path)


@dataclass(eq=False)
class Node:
    name: str
    key: NodeKey
    abs_dir: str = ""
    parent: "Node | None" = None
    fixed: bool = False                     # racine / source / racine virtuelle : jamais condensé
    virtual: bool = False
    is_source: bool = False
    children: dict[str, "Node"] = field(default_factory=dict)
    dirs: list["Node"] = field(default_factory=list)          # triés
    patterns: list[PatternEntry] = field(default_factory=list)  # motifs directs distincts, triés
    count: int = 0                           # motifs DISTINCTS, récursif
    cover_entry: PatternEntry | None = None
    _ids: set[int] = field(default_factory=set, repr=False)
    _raw: list[PatternEntry] = field(default_factory=list, repr=False)
    _best_direct: PatternEntry | None = field(default=None, repr=False)
    _best_any: PatternEntry | None = field(default=None, repr=False)

    @property
    def condensible(self) -> bool:
        return not self.fixed and not self.patterns and len(self.dirs) == 1

    def tail(self) -> "Node":
        n = self
        while n.condensible:
            n = n.dirs[0]
        return n

    def chain(self) -> list["Node"]:
        out, n = [self], self
        while n.condensible:
            n = n.dirs[0]
            out.append(n)
        return out

    def ancestors(self) -> list["Node"]:
        """De la racine jusqu'à ce nœud inclus."""
        out, n = [], self
        while n is not None:
            out.append(n)
            n = n.parent
        return out[::-1]

    def is_within(self, other: "Node") -> bool:
        n = self
        while n is not None:
            if n is other:
                return True
            n = n.parent
        return False

    @property
    def hue_key(self) -> str:
        return self.abs_dir or self.name

    @property
    def label(self) -> str:
        return display_label(self.name)

    def breadcrumb(self) -> list[tuple[str, str, "Node"]]:
        """Segments (libellé, info-bulle, nœud-cible) de la racine à ici, chaînes fusionnées."""
        segs: list[tuple[str, str, Node]] = []
        for n in self.ancestors():
            if segs and segs[-1][2].condensible:       # le précédent se prolonge dans celui-ci
                head_label, tip, _ = segs[-1]
                segs[-1] = (head_label, f"{tip}/{n.name}", n)
            else:
                segs.append((n.label, n.name if not n.is_source else n.abs_dir, n))
        return segs


def card_ids(db: Database, pattern_ids) -> list[int]:
    """Identifiants de carte (chef) des motifs donnés, sans doublon, dans l'ordre : ce sont les
    identifiants que la sélection globale (`CatalogueState`) manipule.

    Vue Dossiers : une tuile par fichier, donc l'id est celui de la CARTE (la taille) du fichier, pas celui de
    l'unité de grille (représentante de la famille) ; Propriétés et l'envoi l'acceptent tels quels."""
    ids = list(dict.fromkeys(pattern_ids))
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    cards = {r["id"]: r["card_id"] for r in
             db.connection().execute(f"SELECT id, card_id FROM pattern WHERE id IN ({marks})", ids)}
    return list(dict.fromkeys(int(cards.get(i) or i) for i in ids))


class FolderTree:
    def __init__(self, root: Node | None, nodes: dict[NodeKey, Node]) -> None:
        self.root = root
        self.nodes = nodes

    @property
    def empty(self) -> bool:
        return self.root is None or self.root.count == 0

    def find(self, key: NodeKey) -> Node | None:
        return self.nodes.get(key)

    def nearest(self, key: NodeKey | None) -> Node | None:
        """Le nœud `key`, sinon son plus proche ancêtre existant, sinon la racine."""
        if self.root is None:
            return None
        if key is not None:
            fid, rel = key
            parts = rel.split("/") if rel else []
            while True:
                node = self.nodes.get((fid, "/".join(parts)))
                if node is not None:
                    return node
                if not parts:
                    break
                parts.pop()
        return self.root


def _finalize(node: Node) -> None:
    for c in node.children.values():
        _finalize(c)
    node.dirs = sorted(node.children.values(), key=lambda c: sort_key(c.name))
    seen: set[int] = set()
    for e in sorted(node._raw, key=lambda e: sort_key(e.name)):
        if e.pattern_id not in seen:                 # doublons exacts : une seule tuile
            seen.add(e.pattern_id)
            node.patterns.append(e)
    node.count = len(node._ids)
    node.cover_entry = node._best_direct or node._best_any
    node._ids, node._raw = set(), []


def build_tree(rows, variants=()) -> FolderTree:
    """Construit l'arbre depuis des lignes (fid, rel, size, pid, sha, source_path) et, en option,
    les variantes (`Variant`, chemin absolu renseigné ici) à rattacher aux motifs."""
    rows = list(rows)
    sources = {fid: src for fid, _r, _s, _p, _h, src in rows}
    vlist = [replace(v, path=f"{sources[v.folder_id]}/{v.rel_path}")
             for v in variants if v.folder_id in sources]
    attached = attach_variants(((r[0], r[1]) for r in rows), vlist) if vlist else {}
    roots: dict[int, Node] = {}
    nodes: dict[NodeKey, Node] = {}
    for fid, rel, size, pid, sha, src in rows:
        root = roots.get(fid)
        if root is None:
            root = Node(os.path.basename(src.rstrip("/")) or src, (fid, ""), abs_dir=src,
                        fixed=True, is_source=True)
            roots[fid] = root
            nodes[root.key] = root
        parts = rel.split("/")
        chain = [root]
        cur, cur_rel = root, ""
        for seg in parts[:-1]:
            cur_rel = f"{cur_rel}/{seg}" if cur_rel else seg
            nxt = cur.children.get(seg)
            if nxt is None:
                nxt = Node(seg, (fid, cur_rel), abs_dir=f"{src}/{cur_rel}", parent=cur)
                cur.children[seg] = nxt
                nodes[nxt.key] = nxt
            cur = nxt
            chain.append(cur)
        fname = parts[-1]
        entry = PatternEntry(pid, os.path.splitext(fname)[0], fname, sha, f"{src}/{rel}", size, rel,
                             attached.get((fid, rel), ()))
        cur._raw.append(entry)
        if cur._best_direct is None or entry.cover_key < cur._best_direct.cover_key:
            cur._best_direct = entry
        for n in chain:
            n._ids.add(pid)
            if n._best_any is None or entry.cover_key < n._best_any.cover_key:
                n._best_any = entry
    if not roots:
        return FolderTree(None, nodes)
    ordered = sorted(roots.values(), key=lambda r: sort_key(r.name))
    if len(ordered) == 1:
        root = ordered[0]
    else:
        root = Node(tr("Tous"), (0, ""), fixed=True, virtual=True)
        nodes[root.key] = root
        for r in ordered:
            n = r.name
            while n in root.children:           # deux sources de même nom
                n += " "
            root.children[n] = r
            r.parent = root
            root._ids |= r._ids
            if root._best_any is None or r._best_any.cover_key < root._best_any.cover_key:
                root._best_any = r._best_any
    _finalize(root)
    if root.virtual:                             # l'ordre des tuiles-sources suit les noms
        root.dirs = sorted(roots.values(), key=lambda r: sort_key(r.name))
    return FolderTree(root, nodes)


def load_tree(db: Database, scope: Scope = Scope()) -> FolderTree:
    """Lit la base (thread appelant) et construit l'arbre de la portée « Tous » ou d'une source."""
    if scope.kind == "folder":
        sql, args = _ROWS_SQL.format(extra=" AND pf.folder_id=?"), (scope.folder_id,)
    else:
        sql, args = _ROWS_SQL.format(extra=""), ()
    rows = [(r["fid"], r["rel"], r["size"], r["pid"], r["sha"], r["src"])
            for r in db.connection().execute(sql, args)]
    vsql = _VARIANTS_SQL.format(extra=" WHERE folder_id=?" if args else "")
    variants = [Variant(r["folder_id"], r["rel_path"], r["ext"], r["kind"], r["group_key"],
                        r["size"], r["mtime_ns"])
                for r in db.connection().execute(vsql, args)]
    return build_tree(rows, variants)
