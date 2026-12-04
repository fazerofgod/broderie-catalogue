#!/usr/bin/env python3
"""Génère un jeu de motifs de démonstration (vrais fichiers lisibles) dans un dossier donné.

Usage : python scripts/demo_data.py DOSSIER_VIDE_OU_NOUVEAU   (--help : aide, rien n'est créé)

- formes dessinées par code en points réels (remplissage tatami, points droits) ;
- .jef (palette Janome), .pes (palette Brother), .exp + .inf (palette nommée) ;
- « poire 103x78.hus » : pyembroidery ne sait pas écrire le HUS, donc AUCUN faux fichier n'est
  créé ; `seed_synthetic_hus` insère explicitement une fiche de démonstration en base.
"""
from __future__ import annotations

import argparse
import math
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pyembroidery as pe  # noqa: E402

from core import palettes  # noqa: E402

Pt = tuple[float, float]
U = 10.0                                   # 1 mm = 10 unités


def can_write(ext: str) -> bool:
    """Vrai si pyembroidery sait écrire ce format."""
    return any(f["extension"] == ext and f.get("writer") is not None for f in pe.supported_formats())


# --- primitives de couture ---------------------------------------------------------------------
class Sewer:
    """Construit un EmbPattern en points absolus (unités de 0,1 mm)."""

    def __init__(self) -> None:
        self.pat = pe.EmbPattern()
        self._first = True

    def thread(self, rgb: int, description: str | None = None, brand: str | None = None,
               catalog: str | None = None) -> None:
        if not self._first:
            self.pat.add_command(pe.COLOR_CHANGE)
        self._first = False
        self.pat.add_thread(_thread(rgb, description, brand, catalog))

    def jump(self, p: Pt) -> None:
        self.pat.add_stitch_absolute(pe.JUMP, *p)

    def run(self, pts: list[Pt], step: float = 25.0) -> None:
        """Points droits le long d'une polyligne (un point tous les `step` dixièmes de mm)."""
        if not pts:
            return
        self.jump(pts[0])
        self.pat.add_stitch_absolute(pe.STITCH, *pts[0])
        for a, b in zip(pts, pts[1:]):
            n = max(1, round(math.dist(a, b) / step))
            for i in range(1, n + 1):
                t = i / n
                self.pat.add_stitch_absolute(pe.STITCH, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)

    def fill(self, poly: list[Pt], spacing: float = 30.0, step: float = 35.0) -> None:
        """Tatami : rangées horizontales en zigzag dans un polygone convexe."""
        ys = [p[1] for p in poly]
        y = min(ys) + spacing / 2
        flip = False
        while y < max(ys):
            xs = []
            for a, b in zip(poly, poly[1:] + poly[:1]):
                if (a[1] <= y < b[1]) or (b[1] <= y < a[1]):
                    xs.append(a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
            if len(xs) >= 2:
                lo, hi = min(xs), max(xs)
                row = [(lo, y), (hi, y)]
                self.run(row[::-1] if flip else row, step)
                flip = not flip
            y += spacing

    def end(self) -> pe.EmbPattern:
        self.pat.add_command(pe.END)
        return self.pat


def _thread(rgb: int, description, brand, catalog) -> pe.EmbThread:
    t = pe.EmbThread()
    t.color = rgb
    t.description, t.brand, t.catalog_number = description, brand, catalog
    return t


def _hull(points: list[Pt]) -> list[Pt]:
    pts = sorted(set(points))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower: list[Pt] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Pt] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _circle(cx: float, cy: float, r: float, n: int = 72) -> list[Pt]:
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n))
            for i in range(n)]


# --- palettes nommées -------------------------------------------------------------------------------
def _named(thread_set, wanted: list[int]) -> list[pe.EmbThread]:
    real = [t for t in thread_set if t is not None]
    return [real[i % len(real)] for i in wanted]


BROTHER = _named(pe.PecWriter.get_thread_set(), [4, 12, 19, 25, 33, 40])
JANOME = _named(pe.JefWriter.get_thread_set(), [5, 13, 21, 30, 44, 60])


def _use(s: Sewer, th: pe.EmbThread) -> None:
    s.thread(th.color & 0xFFFFFF, th.description, th.brand, th.catalog_number)


# --- motifs ------------------------------------------------------------------------------------------------
def pear(palette: list[pe.EmbThread]) -> pe.EmbPattern:
    """Poire de 103 x 78 mm (largeur x hauteur)."""
    body = _hull(_circle(390, 390, 390) + _circle(810, 390, 220))
    s = Sewer()
    _use(s, palette[0])
    s.run(body + body[:1], 40)          # contour : cadre exact 103 x 78 mm
    s.fill(body)
    _use(s, palette[1])
    s.run([(930, 250), (1000, 200), (1030, 260)], 20)         # tige, dans le cadre
    s.run(_circle(390, 390, 330)[::-1][:40], 30)               # reflet
    return s.end()


FONT: dict[str, list[list[Pt]]] = {}
_RAW = {
    "A": "0,4 1,0 2,4|0.5,2.4 1.5,2.4", "B": "0,4 0,0 1.5,0 2,.5 2,1.5 1.5,2 0,2|1.5,2 2,2.5 2,3.5 1.5,4 0,4",
    "C": "2,.5 1.5,0 .5,0 0,.5 0,3.5 .5,4 1.5,4 2,3.5", "D": "0,0 0,4 1.3,4 2,3.3 2,.7 1.3,0 0,0",
    "E": "2,0 0,0 0,4 2,4|0,2 1.5,2", "F": "2,0 0,0 0,4|0,2 1.5,2",
    "G": "2,.5 1.5,0 .5,0 0,.5 0,3.5 .5,4 1.5,4 2,3.5 2,2 1,2", "H": "0,0 0,4|2,0 2,4|0,2 2,2",
    "I": ".5,0 1.5,0|1,0 1,4|.5,4 1.5,4", "J": "2,0 2,3.5 1.5,4 .5,4 0,3.5",
    "K": "0,0 0,4|2,0 0,2.2|.6,1.6 2,4", "L": "0,0 0,4 2,4", "M": "0,4 0,0 1,2 2,0 2,4",
    "N": "0,4 0,0 2,4 2,0", "O": ".5,0 1.5,0 2,.5 2,3.5 1.5,4 .5,4 0,3.5 0,.5 .5,0",
    "P": "0,4 0,0 1.5,0 2,.5 2,1.5 1.5,2 0,2", "Q": ".5,0 1.5,0 2,.5 2,3.5 1.5,4 .5,4 0,3.5 0,.5 .5,0|1.2,3 2,4.3",
    "R": "0,4 0,0 1.5,0 2,.5 2,1.5 1.5,2 0,2|.8,2 2,4",
    "S": "2,.5 1.5,0 .5,0 0,.5 0,1.5 .5,2 1.5,2 2,2.5 2,3.5 1.5,4 .5,4 0,3.5",
    "T": "0,0 2,0|1,0 1,4", "U": "0,0 0,3.5 .5,4 1.5,4 2,3.5 2,0", "V": "0,0 1,4 2,0",
    "W": "0,0 .5,4 1,2 1.5,4 2,0", "X": "0,0 2,4|2,0 0,4", "Y": "0,0 1,2 2,0|1,2 1,4", "Z": "0,0 2,0 0,4 2,4",
}
for _k, _v in _RAW.items():
    FONT[_k] = [[tuple(float(c) for c in pt.split(",")) for pt in stroke.split()]
                for stroke in _v.split("|")]


def letter(ch: str, palette: list[pe.EmbThread], mm_per_unit: float = 12.0) -> pe.EmbPattern:
    k = mm_per_unit * U
    s = Sewer()
    _use(s, palette[ord(ch) % len(palette)])
    for stroke in FONT[ch]:
        pts = [(x * k, y * k) for x, y in stroke]
        s.run(pts, 20)
        s.run(pts[::-1], 20)          # aller-retour : trait plus dense
    return s.end()


def flower(palette: list[pe.EmbThread], petals: int = 6, radius_mm: float = 30.0) -> pe.EmbPattern:
    r = radius_mm * U
    s = Sewer()
    _use(s, palette[2])
    for i in range(petals):
        a = 2 * math.pi * i / petals
        cx, cy = r * 0.6 * math.cos(a), r * 0.6 * math.sin(a)
        s.fill(_circle(cx, cy, r * 0.38, 28), 35, 40)
    _use(s, palette[3])
    s.fill(_circle(0, 0, r * 0.25, 28), 30, 30)
    return s.end()


def star(palette: list[pe.EmbThread], points: int = 5, radius_mm: float = 25.0) -> pe.EmbPattern:
    r = radius_mm * U
    outline = [(r * (1 if i % 2 == 0 else 0.45) * math.cos(math.pi * i / points - math.pi / 2),
                r * (1 if i % 2 == 0 else 0.45) * math.sin(math.pi * i / points - math.pi / 2))
               for i in range(2 * points)]
    s = Sewer()
    _use(s, palette[4])
    s.run(outline + outline[:1], 25)
    _use(s, palette[1])
    s.fill(_circle(0, 0, r * 0.4, 24), 30, 30)
    return s.end()


# --- génération ------------------------------------------------------------------------------------------------
@dataclass
class DemoReport:
    files: list[Path] = field(default_factory=list)
    hus_written: bool = False
    notes: list[str] = field(default_factory=list)


def _write(pat: pe.EmbPattern, path: Path, report: DemoReport) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pe.write(pat, str(path))
    report.files.append(path)


def _inf(palette: list[pe.EmbThread], path: Path, report: DemoReport, brand: str) -> None:
    entries = [palettes.PaletteEntry(t.color & 0xFFFFFF, t.description, brand, t.catalog_number)
               for t in palette]
    path.write_bytes(palettes.build_inf(entries))
    report.files.append(path)


def generate(dest: str | Path) -> DemoReport:
    """Crée les motifs de démonstration sous `dest` (créé si besoin). Idempotent."""
    root = Path(dest)
    root.mkdir(parents=True, exist_ok=True)
    rep = DemoReport()
    # Poire 103 x 78 : JEF (Janome), PES (Brother), EXP + INF (palette Madeira nommée).
    _write(pear(JANOME), root / "Fruits" / "poire 103x78.jef", rep)
    _write(pear(BROTHER), root / "Fruits" / "poire 103x78.pes", rep)
    exp_path = root / "Fruits" / "poire 103x78.exp"
    exp_pal = [_thread(0x6BA832, "Vert pomme", "Madeira Rayon", "1176"),
               _thread(0x6B3E1D, "Brun écorce", "Madeira Rayon", "1056")]
    _write(pear(exp_pal), exp_path, rep)
    _inf(exp_pal, exp_path.with_suffix(".inf"), rep, "Madeira Rayon")
    if can_write("hus"):
        _write(pear(JANOME), root / "Fruits" / "poire 103x78.hus", rep)
        rep.hus_written = True
    else:
        rep.notes.append("pyembroidery ne sait pas écrire le HUS : aucun fichier .hus créé "
                         "(voir seed_synthetic_hus).")
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        pal = BROTHER if ord(ch) % 2 else JANOME
        jef = root / "Alphabet" / f"{ch} alphabet aout.jef"
        _write(letter(ch, pal), jef, rep)
        if ch in "ABCDEF":              # quelques lettres avec nuancier compagnon (.inf nommé)
            _inf([_thread(0x2F5DA8 + 0x101010 * "ABCDEF".index(ch), f"Bleu lettre {ch}", "Madeira Rayon",
                          str(1000 + "ABCDEF".index(ch)))], jef.with_suffix(".inf"), rep, "Madeira Rayon")
    _write(flower(JANOME), root / "Fleurs" / "marguerite.jef", rep)
    _write(flower(BROTHER, 8, 40), root / "Fleurs" / "grande fleur.pes", rep)
    _write(flower(JANOME, 5, 20), root / "Fleurs" / "petite fleur.exp", rep)
    _write(star(BROTHER), root / "Formes" / "etoile.pes", rep)
    _write(star(JANOME, 7, 35), root / "Formes" / "etoile 7 branches.jef", rep)
    return rep


HUS_SHA = "demo-synthetique-poire-hus"
HUS_COLORS = [0x6BA832, 0x6B3E1D]


def _hus_thumbnails(store) -> None:
    """Pré-rend la vignette de la fiche HUS synthétique (poire) dans le cache de miniatures."""
    from core.formats.reader import read_design
    from core.preview.renderer import render_design
    from core.preview.sizes import PREVIEW_SIZE, THUMB_SIZES
    with tempfile.TemporaryDirectory() as tmp:
        jef = Path(tmp) / "poire.jef"
        pe.write(pear(JANOME), str(jef))
        design = read_design(jef)
    for size in (*THUMB_SIZES, PREVIEW_SIZE):
        img = render_design(design, HUS_COLORS, size)
        if img is not None:
            store.put(HUS_SHA, HUS_COLORS, size, img)


def seed_synthetic_hus(db, folder_path: str | Path, rel: str = "poire 103x78.hus", store=None) -> int:
    """Fiche HUS de démonstration, EXPLICITEMENT synthétique (aucun fichier n'existe sur disque).

    Elle est rattachée à un dossier source ACTIVÉ mais « synthétique » (indicateur `synthetic` : jamais
    scanné, donc jamais marquée absente, et visible dans le catalogue).
    Retourne l'id du motif. Si `store` (ThumbStore) est fourni, la vignette de la poire y est
    pré-rendue : la fiche s'affiche avec sa vignette et ses couleurs bien qu'aucun fichier n'existe.
    """
    if store is not None:
        _hus_thumbnails(store)
    conn = db.connection()
    Path(folder_path).mkdir(parents=True, exist_ok=True)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("INSERT OR IGNORE INTO source_folder(path, enabled, synthetic) VALUES(?,1,1)", (str(folder_path),))
        source_id = conn.execute("SELECT id FROM source_folder WHERE path=?",
                                 (str(folder_path),)).fetchone()["id"]
        row = conn.execute("SELECT id FROM pattern WHERE sha256=?", (HUS_SHA,)).fetchone()
        if row is not None:
            conn.execute("COMMIT")
            return int(row["id"])
        pid = conn.execute(
            "INSERT INTO pattern(sha256, title, format, stitch_count, jump_count, trim_count, "
            "color_changes, color_count, width_mm, height_mm, parse_warning, analyzed_version, notes) "
            "VALUES(?,'poire 103x78','hus',9800,2,0,1,2,103.0,78.0,"
            "'Fiche de démonstration synthétique : aucun fichier .hus réel (écriture HUS non prise en "
            "charge).',1,'Donnée de démonstration.')", (HUS_SHA,)).lastrowid
        conn.execute("INSERT INTO pattern_file(pattern_id, folder_id, rel_path, size, mtime_ns) "
                     "VALUES(?,?,?,0,0)", (pid, source_id, rel))
        for i, (rgb, name) in enumerate(zip(HUS_COLORS, ("Vert pomme", "Brun écorce"))):
            conn.execute("INSERT INTO color_block(pattern_id, idx, origin, rgb, name, layout_sig, "
                         "stitch_count) VALUES(?,?,'hus',?,?,'2',4900)", (pid, i, rgb, name))
        conn.execute("COMMIT")
        return int(pid)
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def seed_demo_metadata(db) -> None:
    """Quelques mots-clés, notes et favoris de démonstration (à appeler après l'indexation)."""
    from core.repos import MotifRepo, TagExists, TagRepo
    tags, motifs = TagRepo(db), MotifRepo(db)
    ids: dict[str, int] = {}
    for name, color in (("Alphabet", "#2563EB"), ("Fruits", "#16A34A"), ("Fleurs", "#DB2777"),
                        ("Formes", "#D97706"), ("Cadeaux", None)):
        try:
            ids[name] = tags.create(name, color).id
        except TagExists as exc:
            ids[name] = exc.existing.id
    conn = db.connection()
    by_dir = {"Alphabet": "Alphabet", "Fruits": "Fruits", "Fleurs": "Fleurs", "Formes": "Formes"}
    for folder, tag in by_dir.items():
        pids = [r["pattern_id"] for r in conn.execute(
            "SELECT DISTINCT pattern_id FROM pattern_file WHERE rel_path LIKE ?", (folder + "/%",))]
        tags.assign(ids[tag], pids)

    hus = conn.execute("SELECT id FROM pattern WHERE sha256=?", (HUS_SHA,)).fetchone()
    if hus is not None:
        tags.assign(ids["Fruits"], [hus["id"]])

    def pid_of(like: str) -> int | None:
        r = conn.execute("SELECT pattern_id FROM pattern_file WHERE rel_path LIKE ? LIMIT 1", (like,)).fetchone()
        return int(r["pattern_id"]) if r else None

    for like, note, tag, fav in (
            ("Fruits/poire 103x78.jef", "Parfait pour les tabliers de cuisine. Cadre 100 mm.", "Cadeaux", True),
            ("Fleurs/marguerite.jef", "Tester sur lin clair avec stabilisateur.", "Cadeaux", False),
            ("Formes/etoile.pes", "Étoile du sapin de Noël.", None, True)):
        pid = pid_of(like)
        if pid is not None:
            motifs.set_notes(pid, note)
            if tag:
                tags.assign(ids[tag], [pid])
            if fav:
                motifs.set_favorite([pid], True)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="demo_data.py",
        description="Génère des motifs de démonstration lisibles (JEF, PES, EXP + INF, alphabet).")
    ap.add_argument("dossier", help="dossier de destination (créé si besoin)")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)   # --help : sortie sans rien créer
    rep = generate(args.dossier)
    print(f"{len(rep.files)} fichiers créés dans {args.dossier}")
    for n in rep.notes:
        print("Note :", n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
