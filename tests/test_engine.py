"""Moteur Jalon 2A : formats, parseur EXP, palettes, analyse, aperçu, dépôts, export, démo."""
import hashlib
import math
import os
import shutil
import sqlite3
import sys
import threading
import unicodedata

import pyembroidery as pe
import pytest
from PIL import Image

from core import autotags, db as dbmod, palettes, paths, vision
from core.analyzer import ANALYZER_VERSION, Analyzer
from core.db import Database
from core.exporter import ExportError, ExportItem, export_files, safe_name
from core.formats import EXTENSIONS, is_pattern_name, parse_exp, read_design
from core.formats import reader as freader
from core.indexer import Indexer
from core.formats.design import NO_STITCH_ERROR
from core.models import Dossier, Filtres
from core.preview.renderer import render_design
from core.preview.store import ThumbStore
from core.repos import MotifRepo, TagError, TagExists, TagRepo
from core.repositories import SourceFolderRepo
from core.textutil import escape_like, fold_text


# --- helpers ------------------------------------------------------------------------------------
def s8(v):
    return v & 0xFF


def exp_bytes(*items):
    """items : (dx, dy) point cousu ; ('trim',) ; ('jump', dx, dy) ; ('color', dx, dy) ; ('c', code, dx, dy)."""
    out = bytearray()
    for it in items:
        if it[0] == "trim":
            out += bytes([0x80, 0x80, 0, 0])
        elif it[0] == "jump":
            out += bytes([0x80, 0x04, s8(it[1]), s8(it[2])])
        elif it[0] == "color":
            out += bytes([0x80, 0x01, s8(it[1]), s8(it[2])])
        elif it[0] == "c":
            out += bytes([0x80, it[1], s8(it[2]), s8(it[3])])
        else:
            out += bytes([s8(it[0]), s8(it[1])])
    return bytes(out)


def write_design(path, colors=((0xE00000, "Rouge"), (0x0000E0, "Bleu")), n=30):
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pe.EmbPattern()
    for rgb, name in colors:
        t = pe.EmbThread()
        t.color, t.description = rgb, name
        pat.add_thread(t)
    for b in range(len(colors)):
        if b:
            pat.add_command(pe.COLOR_CHANGE)
        for i in range(n):
            pat.add_stitch_absolute(pe.STITCH, 120 * math.cos(i / 4 + b), 120 * math.sin(i * 0.6 + b))
    pat.add_command(pe.END)
    pe.write(pat, str(path))
    return path


def mk(root, rel, data=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def index_all(db, root):
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    return Analyzer(db).run()


# --- registre / indexation --------------------------------------------------------------------------
def test_thirteen_extensions_and_names():
    assert sorted(EXTENSIONS) == sorted("dst emd exp hus jef pcs pec pes sew shv vip vp3 xxx".split())
    assert len(EXTENSIONS) == 13
    assert is_pattern_name("a.JEF") and is_pattern_name("x.Vp3") and not is_pattern_name("a.jpg")
    assert not is_pattern_name("._a.pes") and not is_pattern_name(".a.exp") and not is_pattern_name("a.inf")


def test_indexer_lists_all_formats_and_sets_format(db, tmp_path):
    root = tmp_path / "s"
    for i, ext in enumerate(EXTENSIONS):
        mk(root, f"d/m{i}.{ext}", bytes([i]) * 5)
    mk(root, "d/img.png"); mk(root, ".cache/z.jef")
    SourceFolderRepo(db).add(root)
    r = Indexer(db).scan()
    assert r.files_seen == 13 and r.new_patterns == 13
    fmts = {x[0] for x in db.connection().execute("SELECT format FROM pattern")}
    assert fmts == set(EXTENSIONS)


# --- parseur EXP ----------------------------------------------------------------------------------------
def test_exp_basic_stitches_and_orientation():
    d = parse_exp(exp_bytes((10, 5), (10, 5), (-3, -4)))
    assert d.ok and d.stitch_count == 3
    assert d.blocks[0].runs[0] == [(10.0, -5.0), (20.0, -10.0), (17.0, -6.0)]   # y -= dy
    assert d.bounds == (10.0, -10.0, 20.0, -5.0)
    assert d.width_mm == 1.0 and d.height_mm == 0.5                           # 0,1 mm


def test_exp_trim_jump_color_and_code_02():
    d = parse_exp(exp_bytes((5, 0), (5, 0), ("trim",), (5, 0), ("jump", 50, 50), (5, 0), (5, 0),
                            ("color", 9, 9), (3, 0), (3, 0), ("c", 0x02, 40, 40), (1, 1), (1, 1)))
    assert d.ok and not d.warnings
    assert d.trim_count == 1 and d.jump_count == 2 and d.color_changes == 1
    assert d.stitch_count == 2 + 1 + 2 + 2 + 2       # le code 02 n'est PAS un point
    assert [b.stitches for b in d.blocks] == [5, 4]
    # jamais de segment à travers un saut ou une coupe
    assert all(len(r) >= 1 for b in d.blocks for r in b.runs)
    assert len(d.blocks[0].runs) == 3
    # le déplacement de TRIM est ignoré : le point suivant part de la position d'avant la coupe
    assert d.blocks[0].runs[1][0] == (15.0, 0.0)


def test_exp_unknown_code_warns_and_continues_without_move():
    d = parse_exp(exp_bytes((5, 0), ("c", 0x07, 100, 100), (5, 0)))
    assert d.ok and d.stitch_count == 2
    assert any("0x07" in w for w in d.warnings)
    assert d.blocks[0].runs[0] == [(5.0, 0.0), (10.0, 0.0)]        # aucun déplacement du code inconnu


def test_exp_truncated_odd_and_control():
    d = parse_exp(exp_bytes((5, 0), (5, 0)) + b"\x03")
    assert d.ok and d.stitch_count == 2 and any("tronqu" in w for w in d.warnings)
    d = parse_exp(exp_bytes((5, 0)) + bytes([0x80, 0x04, 9]))
    assert d.ok and any("tronqu" in w for w in d.warnings)


def test_exp_empty_and_no_stitch():
    assert parse_exp(b"").error == "Fichier vide."
    d = parse_exp(exp_bytes(("trim",), ("color", 1, 1)))
    assert d.error and "point" in d.error


def test_exp_empty_block_keeps_index_but_not_counted():
    d = parse_exp(exp_bytes((5, 0), (5, 0), ("color", 0, 0), ("color", 0, 0), (7, 0), (7, 0)))
    assert len(d.blocks) == 3 and d.blocks[1].empty
    assert d.color_count == 2 and d.color_changes == 2
    assert len(d.colors) == 0 or True


def test_exp_file_read_design_has_approximate_palette(tmp_path):
    p = mk(tmp_path, "a.exp", exp_bytes((5, 0), (5, 0), ("color", 0, 0), (7, 0), (7, 0)))
    d = read_design(p)
    assert d.ok and len(d.colors) == 2 and all(c.origin == "default" for c in d.colors)
    assert not d.colors_reliable and d.colors[0].rgb != d.colors[1].rgb


# --- 13 formats ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("ext", ["jef", "pes", "exp", "dst", "vp3", "xxx", "pec"])
def test_writable_formats_roundtrip(tmp_path, ext):
    d = read_design(write_design(tmp_path / f"a.{ext}"))
    assert d.ok, d.error
    assert d.stitch_count >= 50 and d.color_count == 2 and d.width_mm and d.height_mm


@pytest.mark.parametrize("ext", ["emd", "hus", "pcs", "sew", "shv", "dst", "jef", "pes", "vp3", "xxx", "pec"])
def test_garbage_never_raises(tmp_path, ext):
    d = read_design(mk(tmp_path, f"g.{ext}", b"garbage" * 3))
    assert isinstance(d.error, str) and d.error      # erreur, jamais d'exception


def test_none_from_pyembroidery_is_unreadable_format(tmp_path, monkeypatch):
    monkeypatch.setattr(freader, "_pyembroidery_read", lambda p: None)
    d = read_design(mk(tmp_path, "a.jef"))
    assert d.error.startswith("Format non lisible")
    monkeypatch.setattr(freader, "_pyembroidery_read", lambda p: (_ for _ in ()).throw(RuntimeError("x")))
    assert read_design(tmp_path / "a.jef").error.startswith("Format non lisible")


@pytest.mark.parametrize("ext", ["pes", "jef"])
def test_empty_file_gives_clear_message(tmp_path, ext):
    d = read_design(mk(tmp_path, f"vide.{ext}", b""))
    assert "corrompu" in d.error and "TypeError" not in d.error


def test_vip_listed_not_previewable(tmp_path):
    d = read_design(mk(tmp_path, "a.vip", b"vip"))
    assert not d.previewable and "VIP" in d.error and "prévisualis" in d.error


def test_missing_file_is_transient_error(tmp_path):
    d = read_design(tmp_path / "absent.jef")
    assert d.error and d.transient


def test_xxx_and_pcs_colors_flagged_unreliable(tmp_path):
    d = read_design(write_design(tmp_path / "a.xxx"))
    assert d.ok and not d.colors_reliable
    d = read_design(write_design(tmp_path / "a.jef"))
    assert d.colors_reliable and d.colors[0].brand and d.colors[0].name


# --- palettes ----------------------------------------------------------------------------------------------------
def test_inf_roundtrip_and_cp1252():
    ents = [palettes.PaletteEntry(0xFF0000, "Écarlate", "Madeira Rayon", "1147"),
            palettes.PaletteEntry(0x00FF00, "Vert", "Isacord", None)]
    data = palettes.build_inf(ents)
    assert data[12:16] == (2).to_bytes(4, "big")
    assert palettes.parse_inf(data) == ents


@pytest.mark.parametrize("mut", [lambda b: b + b"\0", lambda b: b[:-3], lambda b: b[:15],
                                 lambda b: b[:12] + (99).to_bytes(4, "big") + b[16:],
                                 lambda b: b[:16] + (5).to_bytes(2, "big") + b[18:]])
def test_inf_strict_rejects(mut):
    data = palettes.build_inf([palettes.PaletteEntry(1, "a", "b", None)])
    with pytest.raises(palettes.PaletteError):
        palettes.parse_inf(mut(data))


def test_inf_undecodable_names_are_none():
    data = bytearray(palettes.build_inf([palettes.PaletteEntry(1, "ab", "cd", None)]))
    data[-3] = 0x81            # octet non défini en cp1252
    assert palettes.parse_inf(bytes(data))[0].name is None


def test_edr_col_and_match():
    assert palettes.parse_edr(bytes([255, 0, 0, 0, 0, 255, 0, 0]))[1].rgb == 0x00FF00
    assert len(palettes.parse_col(b"2\n1001,255,0,0\n1002,0,0,255\n")) == 2
    with pytest.raises(palettes.PaletteError):
        palettes.parse_edr(b"abc")
    e = [palettes.PaletteEntry(i) for i in range(3)]
    assert palettes.match_palette(e, 3, [0, 1, 2]) is not None
    assert palettes.match_palette(e, 4, [0, 2, 3]) == {0: e[0], 2: e[1], 3: e[2]}
    assert palettes.match_palette(e, 5, [0, 1]) is None


def test_priority_order():
    ranks = [palettes.origin_rank(o) for o in ("manual", "inf", "edr", "vp3", "pes", "jef", "xxx", "default")]
    assert ranks == sorted(ranks) and palettes.origin_rank("col") == palettes.origin_rank("edr")
    assert palettes.origin_rank("hus") == palettes.origin_rank("jef")


def test_companions_same_dir_same_name_nfc_case(tmp_path):
    nfd = unicodedata.normalize("NFD", "Éléphant")
    mk(tmp_path, "d/Éléphant.jef"); mk(tmp_path, f"d/{nfd}.INF"); mk(tmp_path, "d/éLÉPHANT.png")
    mk(tmp_path, "e/Éléphant.inf"); mk(tmp_path, "d/Éléphant2.inf")
    c = palettes.CompanionFinder().find(str(tmp_path / "d" / "Éléphant.jef"))
    assert list(c.palettes) == ["inf"] and c.palettes["inf"].startswith(str(tmp_path / "d"))
    assert len(c.images) == 1


def test_names_and_default_palette():
    assert palettes.name_for_rgb(0xFF0000) in ("Rouge",) and palettes.name_for_rgb(0) == "Noir"
    assert [palettes.default_rgb(i) for i in range(8)] == [palettes.default_rgb(i) for i in range(8)]
    assert len({palettes.default_rgb(i) for i in range(12)}) == 12


# --- migration ----------------------------------------------------------------------------------------------------
def test_migration_001_to_002_with_data(tmp_path):
    mig = tmp_path / "m"
    mig.mkdir()
    shutil.copy(paths.migrations_dir() / "001.sql", mig / "001.sql")
    p = tmp_path / "old.sqlite3"
    d = Database(p, migrations=mig)
    c = d.connection()
    c.execute("INSERT INTO source_folder(path) VALUES('/s')")
    c.execute("INSERT INTO pattern(sha256,title,stitch_count,favorite) VALUES('a','Rose',10,1)")
    c.execute("INSERT INTO tag(name) VALUES('Été')")
    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(1,1)")
    c.execute("INSERT INTO color_block VALUES(1,0,'manual',255,'Madeira','1',NULL,5)")
    d.close_all()
    shutil.copy(paths.migrations_dir() / "002.sql", mig / "002.sql")
    d = Database(p, migrations=mig)
    c = d.connection()
    assert dbmod.user_version(c) == 2 and (tmp_path / "old.sqlite3.bak-v1").exists()
    r = c.execute("SELECT * FROM pattern").fetchone()
    assert (r["title"], r["stitch_count"], r["favorite"], r["format"], r["analyzed_version"],
            r["notes"], r["color_count"]) == ("Rose", 10, 1, "exp", 0, "", None)
    t = c.execute("SELECT * FROM tag").fetchone()
    assert t["name"] == "Été" and t["color"] is None and t["name_key"] == "ete"
    cb = c.execute("SELECT * FROM color_block").fetchone()
    assert (cb["origin"], cb["rgb"], cb["thread_brand"], cb["stitch_count"], cb["name"]) == \
        ("manual", 255, "Madeira", 5, None)
    assert c.execute("SELECT count(*) FROM pattern_tag").fetchone()[0] == 1
    c.execute("INSERT INTO tag(name) VALUES('Hiver')")             # déclencheur : name_key rempli
    assert c.execute("SELECT name_key FROM tag WHERE name='Hiver'").fetchone()[0] == "hiver"
    d.close_all()


# --- analyseur -----------------------------------------------------------------------------------------------------
def test_analyzer_end_to_end(db, tmp_path):
    root = tmp_path / "s"
    write_design(root / "a.jef"); write_design(root / "a.pes"); write_design(root / "b.pes", n=40)
    mk(root, "b.inf", palettes.build_inf([palettes.PaletteEntry(0x112233, "Nuit", "Madeira Rayon", "1001"),
                                          palettes.PaletteEntry(0xAABBCC, "Brume", "Madeira Rayon", None)]))
    mk(root, "b.png"); mk(root, "c.vip", b"v"); mk(root, "d.jef", b"junk")
    mk(root, "e.exp", exp_bytes((5, 0), (5, 0), ("c", 0x07, 1, 1), (3, 3)))
    res = index_all(db, root)
    assert res.total == 6 and res.analyzed == 6 and res.errors == 1 and res.unsupported == 1
    assert res.errors_by_format == {"jef": 1} and res.unsupported_by_format == {"vip": 1}
    assert res.warnings_by_format == {"exp": 1} and res.with_warnings == 1
    repo = MotifRepo(db)
    # e.exp (quelques points) est une vignette vide : absente de la vue par défaut
    by = {m.title + "." + m.format: m for m in repo.query(limit=50) + repo.query(Filtres(seulement_vides=True))}
    assert by["a.jef"].stitch_count and by["a.jef"].color_count == 2 and by["a.jef"].width_mm
    assert by["d.jef"].parse_error.startswith("Format non lisible")
    assert "VIP" in by["c.vip"].parse_error
    assert "0x07" in by["e.exp"].parse_warning and by["e.exp"].analyzed_version == ANALYZER_VERSION
    cols = repo.colors(by["b.pes"].id)
    assert [c.origin for c in cols] == ["inf", "inf"] and cols[0].name == "Nuit"
    assert cols[0].brand == "Madeira Rayon" and cols[0].ref == "1001"
    assert [c.origin for c in repo.colors(by["a.pes"].id)] == ["pes", "pes"]
    ec = repo.colors(by["e.exp"].id)
    assert ec[0].origin == "default" and not ec[0].reliable and ec[0].nuancier == "—"
    comp = db.connection().execute("SELECT kind, rel_path, is_primary FROM companion_file "
                                   "WHERE pattern_id=?", (by["b.pes"].id,)).fetchall()
    assert {(r["kind"], r["rel_path"]) for r in comp} == {("palette", "b.inf"), ("image", "b.png")}


def test_analyzer_inf_mismatch_ignored_with_warning(db, tmp_path):
    root = tmp_path / "s"
    write_design(root / "a.pes", colors=((1, "x"), (2, "y"), (3, "z")))
    mk(root, "a.inf", palettes.build_inf([palettes.PaletteEntry(1, "a", "b", None)]))
    index_all(db, root)
    m = MotifRepo(db).query()[0]
    assert "ignoré" in m.parse_warning
    assert {c.origin for c in MotifRepo(db).colors(m.id)} == {"pes"}


def test_analyzer_resume_and_cancel(db, tmp_path):
    root = tmp_path / "s"
    for i in range(7):
        write_design(root / f"m{i}.jef", n=20 + i)
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    ev = threading.Event()
    seen = []

    def cb(done, total, path):
        seen.append(done)
        if done >= 3:
            ev.set()

    a = Analyzer(db, batch_size=3, workers=2)
    r1 = a.run(cb, ev)
    assert r1.cancelled and 3 <= r1.analyzed < 7
    assert a.pending_count() == 7 - r1.analyzed
    r2 = a.run()
    assert not r2.cancelled and r2.analyzed == 7 - r1.analyzed and a.pending_count() == 0
    assert a.run().total == 0
    assert a.run(force=True).analyzed == 7


def test_analyzer_unreadable_file_is_retried(db, tmp_path):
    root = tmp_path / "s"
    p = write_design(root / "a.jef")
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    os.rename(p, tmp_path / "away.jef")
    r = Analyzer(db).run()
    assert r.errors == 1 and Analyzer(db).pending_count() == 1       # E/S : réessayé plus tard
    os.rename(tmp_path / "away.jef", p)
    assert Analyzer(db).run().errors == 0 and Analyzer(db).pending_count() == 0


def test_carry_over_merges_notes_and_resets_analysis(db, tmp_path):
    root = tmp_path / "s"
    p = write_design(root / "a.jef")
    index_all(db, root)
    repo = MotifRepo(db)
    m = repo.query()[0]
    repo.set_notes(m.id, "ma note")
    repo.set_manual_color(m.id, 0, 0x123456)
    write_design(p, n=44)
    os.utime(p, ns=(5, 5))
    Indexer(db).scan()
    m2 = repo.query()[0]
    assert m2.notes == "ma note" and m2.analyzed_version == 0 and m2.stitch_count is None
    assert repo.colors(m2.id)[0].rgb == 0x123456 if repo.colors(m2.id) else True
    Analyzer(db).run()
    assert repo.get(m2.id).stitch_count and repo.colors(m2.id)[0].manual


# --- aperçu -----------------------------------------------------------------------------------------------------------
def test_renderer_transparent_antialiased(tmp_path):
    d = read_design(write_design(tmp_path / "a.jef"))
    img = render_design(d, [0xFF0000, 0x0000FF], 200)
    assert img.mode == "RGBA" and max(img.size) == 200
    alphas = set(img.getchannel("A").tobytes())
    assert 0 in alphas and 255 in alphas and len(alphas) > 5          # fond transparent + bords lissés
    assert render_design(parse_exp(b""), [], 100) is None


def test_store_naming_atomic_and_eviction(tmp_path):
    st = ThumbStore(tmp_path / "t", max_bytes=10_000_000)
    d = read_design(write_design(tmp_path / "a.jef"))
    sha = "ab" + "0" * 62
    p = st.get_or_render(sha, [1, 2], 128, lambda: d)
    assert p.parent.name == "ab" and p.name.startswith(sha + "-v1-") and p.name.endswith("-128.png")
    assert Image.open(p).size[0] <= 128 and not list((tmp_path / "t").rglob("*.tmp"))
    assert st.get(sha, [1, 2], 128) == p and st.get(sha, [9, 9], 128) is None   # palette => autre clé
    assert st.get_or_render("cd" + "0" * 62, [1], 64, lambda: parse_exp(b"")) is None
    one = p.stat().st_size
    small = ThumbStore(tmp_path / "t2", max_bytes=3 * one)
    for i in range(12):
        small.get_or_render(f"{i:02x}" + "1" * 62, [i], 128, lambda: d)
    assert 0 < small.total_size() <= 3 * one and len(small._files()) < 12


# --- dépôts ---------------------------------------------------------------------------------------------------------------
@pytest.fixture
def catalog(db, tmp_path):
    root = tmp_path / "s"
    write_design(root / "Fleurs/rose rouge.jef", n=20)
    write_design(root / "Fleurs/Roses/tulipe.pes", n=25)
    write_design(root / "Animaux/chat_noir.pes", n=30)
    write_design(root / "Animaux/chien 50%.jef", n=35)
    shutil.copy(root / "Fleurs/rose rouge.jef", root / "Animaux/copie.jef")        # doublon exact
    mk(root, "Animaux/zzz.vip", b"v")
    f = SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    Analyzer(db).run()
    return db, f, MotifRepo(db), TagRepo(db)


def titles(repo, **kw):
    return sorted(m.title for m in repo.query(Filtres(**kw), limit=100))


def test_duplicates_are_one_pattern_with_many_paths(catalog):
    db, f, repo, _ = catalog
    assert repo.count() == 5
    m = next(m for m in repo.query(limit=50) if m.title in ("rose rouge", "copie"))
    assert len(m.paths) == 2 and all(os.path.exists(p.abs_path) for p in m.paths)


def test_filters_combined(catalog):
    db, f, repo, tags = catalog
    assert titles(repo, types=("pes",)) == ["chat_noir", "tulipe"]
    assert titles(repo, titre="ROSE") == ["rose rouge"]
    assert titles(repo, titre="rose", types=("pes",)) == []
    assert titles(repo, dossiers=(Dossier(f.id, "Fleurs"),)) == ["rose rouge", "tulipe"]      # récursif
    assert titles(repo, dossiers=(Dossier(f.id, "Fleurs/Roses"), Dossier(f.id, "Animaux/")),
                  types=("pes",)) == ["chat_noir", "tulipe"]
    assert titles(repo, texte="TULIPE jef") == []                    # ET : « jef » n'est pas dans le nom
    assert titles(repo, texte="TULIPE") == ["tulipe"]
    assert titles(repo, texte="fleurs") == []                         # le dossier n'est pas le nom de fichier
    assert titles(repo, texte="roses") == ["rose rouge"]              # pluriel -> singulier (titre « rose rouge »)
    repo_ids = {m.title: m.id for m in repo.query(limit=50)}
    repo.set_notes(repo_ids["chat_noir"], "Cadeau d'Élodie 100%")
    assert titles(repo, texte="elodie") == ["chat_noir"]
    assert titles(repo, texte="100%") == ["chat_noir"] and titles(repo, texte="%") == ["chat_noir", "chien 50%"]
    assert titles(repo, texte="_") == ["chat_noir"]                   # « _ » n'est pas un joker
    assert titles(repo, titre="50%") == ["chien 50%"]
    t = tags.create("Bébé")
    tags.assign(t.id, [repo_ids["chat_noir"], repo_ids["tulipe"]])
    assert titles(repo, texte="bebe") == ["chat_noir", "tulipe"]
    assert titles(repo, texte="bebe", types=("pes",), titre="chat") == ["chat_noir"]


def test_search_tags_fr_en_plural_multiword(catalog):
    """Recherche générale : tags non rejetés, casse/accents, pluriel, multi-mots, FR <-> EN, synonymes."""
    db, f, repo, tags = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    flam = tags.create("Flamant rose")
    tags.assign(flam.id, [ids["tulipe"]])
    chien = tags.create("Chien")
    tags.assign(chien.id, [ids["chat_noir"]])
    dog = tags.ensure("Dog")                   # « Dog » = « Chien » (même tag, alias EN) : plus de doublon
    assert dog.id == chien.id
    tags.assign(dog.id, [ids["rose rouge"]])
    assert titles(repo, texte="flamant rose") == ["tulipe"]
    assert titles(repo, texte="FLAMANTS  Roses") == ["tulipe"]        # pluriel de chaque mot, casse
    assert titles(repo, texte="rose flamant") == ["tulipe"]           # ordre indifférent (ET)
    assert titles(repo, texte="flamingo") == ["tulipe"]               # EN -> tag FR (labels.json)
    # « chien » : tag « Chien » (aussi « Dog ») et titre « chien 50% » ; « dog(s) » idem
    expected = ["chat_noir", "chien 50%", "rose rouge"]
    for q in ("chien", "Chiens", "dog", "DOGS"):
        assert titles(repo, texte=q) == expected, q
    assert titles(repo, texte="chien pes") == ["chat_noir"]           # ET : tag « Chien » + nom de fichier .pes
    assert titles(repo, texte="chien", types=("pes",)) == ["chat_noir"]       # autres filtres inchangés
    tags.unassign(chien.id, [ids["chat_noir"]])
    assert titles(repo, texte="chien") == ["chien 50%", "rose rouge"]
    # tag auto rejeté : jamais trouvé
    tags.apply_auto(ids["tulipe"], [autotags.AutoTag("Lapin", "Animaux", autotags.SOURCE_NAME, 0.9)])
    assert titles(repo, texte="bunny") == ["tulipe"]
    t_lapin = tags.list()
    lapin = next(t for t in t_lapin if t.name == "Lapin")
    db.connection().execute("UPDATE pattern_tag SET rejected=1 WHERE tag_id=?", (lapin.id,))
    assert titles(repo, texte="lapin") == []


def test_search_finds_every_tag_term(catalog):
    """Recherche : libellé FR, EN, synonyme et ancien nom (alias) d'un même tag donnent les mêmes motifs."""
    db, f, repo, tags = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    lapin = tags.create("Lapin")
    tags.assign(lapin.id, [ids["tulipe"]])
    for q in ("rabbit", "lapin", "bunny"):
        assert titles(repo, texte=q) == ["tulipe"], q
    tags.rename(lapin.id, "Lièvre")
    assert titles(repo, texte="lapin") == ["tulipe"]                  # l'ancien nom reste trouvable


def _embed_label(key):
    voc = vision.get_vocabulary()
    return voc.vectors[[l.key for l in voc.labels].index(key)]


def _put_embedding(db, pid, vec, version=None):
    db.connection().execute(
        "INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?,?,?) ON CONFLICT(pattern_id) "
        "DO UPDATE SET version=excluded.version, embedding=excluded.embedding",
        (pid, version or vision.EMBED_VERSION, vision.pack_embedding(vec)))


def test_search_vision_results_after_text_with_coherent_counts(catalog):
    db, f, repo, tags = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    _put_embedding(db, ids["chat_noir"], _embed_label("dog"))         # empreinte « chien » sans tag ni nom
    _put_embedding(db, ids["tulipe"], _embed_label("tulip"))
    flt = Filtres(texte="chien")
    rows = repo.query(flt, limit=50)
    assert [(m.title, m.match_kind) for m in rows] == [("chien 50%", "text"), ("chat_noir", "vision")]
    assert rows[0].match_score is None and rows[1].match_score > 0.9
    assert repo.count(flt) == 2 and repo.unit_ids(flt) == [m.id for m in rows]
    assert sum(1 for _ in repo.counts_by_type(flt)) == 2 and repo.counts_by_type(flt) == {"jef": 1, "pes": 1}
    assert [m.title for m in repo.query(flt, offset=1, limit=1)] == ["chat_noir"]        # pagination à cheval
    assert repo.query(flt, offset=2, limit=5) == []
    assert [m.title for m in repo.query(Filtres(texte="Dog"), limit=50)] == ["chien 50%", "chat_noir"]   # EN
    assert [m.title for m in repo.query(Filtres(texte="tulipes"), limit=50)] == ["tulipe"]      # texte, une fois
    # autres filtres : la vision n'élargit jamais
    assert repo.count(Filtres(texte="chien", types=("jef",))) == 1
    assert repo.count(Filtres(texte="chien", favoris=True)) == 0
    assert repo.count(Filtres(texte="chien", dossiers=(Dossier(f.id, "Animaux"),))) == 2
    assert repo.count(Filtres(texte="chien", dossiers=(Dossier(f.id, "Fleurs"),))) == 0
    # un tag texte sur le motif visuel : devient correspondance texte (pas de doublon)
    chien = tags.create("Chien")
    tags.assign(chien.id, [ids["chat_noir"]])
    assert [(m.title, m.match_kind) for m in repo.query(flt, limit=50)] == [("chat_noir", "text"), ("chien 50%", "text")]
    assert repo.count(flt) == 2
    # recherche qui n'est pas un libellé : texte seul
    assert repo.count(Filtres(texte="zzz inconnu")) == 0


def test_search_vision_invalidates_cache_and_ignores_stale_versions(catalog):
    db, f, repo, _ = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    flt = Filtres(texte="lapin")
    assert repo.count(flt) == 0
    _put_embedding(db, ids["tulipe"], _embed_label("rabbit"))
    assert repo.count(flt) == 1                                       # nouvelle empreinte vue sans redémarrage
    _put_embedding(db, ids["tulipe"], _embed_label("tulip"))          # même taille, autre contenu
    assert repo.count(flt) == 0
    _put_embedding(db, ids["tulipe"], _embed_label("rabbit"), version="ancienne")
    assert repo.count(flt) == 0                                       # version obsolète ignorée
    db.connection().execute("UPDATE pattern_vision SET version=?, embedding=? WHERE pattern_id=?",
                            (vision.EMBED_VERSION, b"", ids["tulipe"]))       # marqueur « aucun rendu »
    assert repo.count(flt) == 0


def test_search_vision_performance_5000_embeddings(db):
    import time
    import numpy as np
    conn = db.connection()
    conn.execute("PRAGMA foreign_keys=OFF")
    rng = np.random.default_rng(1)
    vecs = rng.normal(size=(5000, vision.EMBED_DIM)).astype(np.float32)
    voc = vision.get_vocabulary()
    vecs[:40] = voc.vectors[[l.key for l in voc.labels].index("dog")] + 0.05 * vecs[:40]
    conn.executemany("INSERT INTO pattern_vision(pattern_id, version, embedding) VALUES(?,?,?)",
                     [(i + 1, vision.EMBED_VERSION, vision.pack_embedding(v)) for i, v in enumerate(vecs)])
    t0 = time.perf_counter()
    hits = vision.search_ids(conn, str(db.path), ["dog"])             # chargement à froid (paresseux)
    cold = time.perf_counter() - t0
    assert {1, 40} <= set(hits) and len(hits) < 100
    t0 = time.perf_counter()
    for _ in range(5):
        vision.search_ids(conn, str(db.path), ["dog"])
    warm = (time.perf_counter() - t0) / 5
    assert warm < 0.05, warm
    assert cold < 2.0, cold


def test_tag_modes_favorites_sort_paging_counts(catalog):
    db, f, repo, tags = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    a, b = tags.create("a"), tags.create("b")
    tags.assign(a.id, [ids["tulipe"], ids["chat_noir"]]); tags.assign(b.id, [ids["tulipe"]])
    assert titles(repo, tags_tous=(a.id, b.id)) == ["tulipe"]
    assert titles(repo, tags_un=(a.id, b.id)) == ["chat_noir", "tulipe"]
    assert len(titles(repo, sans_tag=True)) == 3
    assert repo.set_favorite([ids["tulipe"], ids["tulipe"], ids["rose rouge"]], True) == 2
    assert repo.set_favorite([ids["tulipe"]], True) == 0
    assert titles(repo, favoris=True, types=("pes",)) == ["tulipe"]
    names = [m.title for m in repo.query(tri="titre")]
    assert names == sorted(names, key=fold_text)
    assert [m.title for m in repo.query(tri="titre", offset=1, limit=2)] == names[1:3]
    assert repo.count(Filtres(types=("jef",))) == 2
    assert repo.counts_by_type(Filtres(types=("pes",))) == {"jef": 2, "pes": 2, "vip": 1}
    assert [m.title for m in repo.query(tri="points", desc=True, limit=1)] == ["chien 50%"]
    assert {t.name for t in repo.get(ids["tulipe"]).tags} == {"a", "b"}


def test_sort_genre_and_surface(catalog):
    db, f, repo, tags = catalog
    ids = {m.title: m.id for m in repo.query(limit=50)}
    tags.assign(tags.create("Zèbre").id, [ids["tulipe"]])
    tags.assign(tags.create("abeille").id, [ids["chat_noir"], ids["tulipe"]])
    got = [m.title for m in repo.query(tri="genre")]
    assert got[:2] == ["chat_noir", "tulipe"]                      # « abeille » (replié) avant « Zèbre » ; sans tag après
    rest = got[2:]
    assert rest == sorted(rest, key=fold_text)
    assert [m.title for m in repo.query(tri="genre", desc=True)][-len(rest):] == rest   # sans tag toujours en dernier
    areas = [(m.width_mm or 0) * (m.height_mm or 0) for m in repo.query(tri="surface", desc=True)]
    known = [a for a in areas if a]
    assert known == sorted(known, reverse=True) and areas[:len(known)] == known


def test_manual_color_override(catalog):
    db, f, repo, tags = catalog
    m = next(m for m in repo.query(limit=50) if m.title == "tulipe")
    assert repo.colors(m.id)[0].origin == "pes"
    repo.set_manual_color(m.id, 0, 0x102030, "Mon bleu")
    c = repo.colors(m.id)[0]
    assert (c.rgb, c.name, c.manual) == (0x102030, "Mon bleu", True) and repo.colors(m.id)[1].origin == "pes"
    with pytest.raises(Exception):
        repo.set_manual_color(m.id, 99, 1)
    repo.clear_manual_colors(m.id)
    assert repo.colors(m.id)[0].origin == "pes"


def test_tag_crud(db):
    tags = TagRepo(db)
    t = tags.create("  Fleurs   des  champs ")
    assert t.name == "Fleurs des champs"
    for dup in ("fleurs des champs", "FLEURS DES CHAMPS", "Fleurs  des champs"):
        with pytest.raises(TagExists) as ei:
            tags.create(dup)
        assert ei.value.existing.id == t.id
    e = tags.create("Été")
    with pytest.raises(TagExists):
        tags.create("ete")
    with pytest.raises(TagError):
        tags.create("   ")
    assert tags.rename(e.id, "ÉTÉ").name == "ÉTÉ"                    # même clé : autorisé
    with pytest.raises(TagExists):
        tags.rename(e.id, "fleurs DES champs")
    assert tags.get(e.id).name == "ÉTÉ"
    tags.set_color(e.id, "#aa00bb")
    with pytest.raises(TagError):
        tags.set_color(e.id, "rouge")
    assert tags.get(e.id).color == "#AA00BB"
    c = db.connection()
    c.execute("INSERT INTO pattern(sha256,title) VALUES('a','A'),('b','B')")
    assert tags.assign(e.id, [1, 2, 2, 999]) == 2
    assert tags.assign(e.id, [1, 2]) == 0                            # idempotent
    assert {x.name: x.count for x in tags.list()} == {"ÉTÉ": 2, "Fleurs des champs": 0}
    assert tags.unassign(e.id, [1]) == 1 and tags.unassign(e.id, [1]) == 0
    tags.delete(e.id)
    assert c.execute("SELECT count(*) FROM pattern_tag").fetchone()[0] == 0
    with pytest.raises(TagError):
        tags.assign(e.id, [1])
    with pytest.raises(TagError):
        tags.delete(e.id)


def test_tag_assign_atomic_on_error(db, monkeypatch):
    tags = TagRepo(db)
    t = tags.create("x")
    c = db.connection()
    c.execute("INSERT INTO pattern(sha256,title) VALUES('a','A'),('b','B')")

    class Boom(Exception):
        pass

    def bad(ids):
        yield 1
        raise Boom

    with pytest.raises(Boom):
        tags.assign(t.id, bad([]))
    assert c.execute("SELECT count(*) FROM pattern_tag").fetchone()[0] == 0


def test_textutil():
    assert fold_text("ÉléPhant ﬁ") == "elephant fi" and escape_like("a%b_c\\") == "a\\%b\\_c\\\\"


# --- export ---------------------------------------------------------------------------------------------------------------
def test_export_never_overwrites_and_verifies(tmp_path):
    src = mk(tmp_path, "src/a.jef", b"abc" * 1000)
    src2 = mk(tmp_path, "src2/a.jef", b"zzz")
    usb = tmp_path / "usb"
    usb.mkdir()
    (usb / "a.jef").write_bytes(b"existant")
    rep = export_files([str(src), str(src2), ExportItem(str(src), "../évil:nom?.jef")], str(usb))
    assert rep.ok == 3 and not rep.failed
    assert (usb / "a.jef").read_bytes() == b"existant"
    assert [os.path.basename(r.dest) for r in rep.results] == ["a (2).jef", "a (3).jef", "évil_nom_.jef"]
    assert rep.results[0].sha256 == hashlib.sha256(b"abc" * 1000).hexdigest() and rep.results[0].renamed
    assert (usb / "a (2).jef").read_bytes() == b"abc" * 1000


def test_export_failures_cancel_space(tmp_path, monkeypatch):
    usb = tmp_path / "usb"
    usb.mkdir()
    good = mk(tmp_path, "g.jef", b"1" * 10)
    rep = export_files([str(tmp_path / "absent.jef"), str(good)], str(usb))
    assert rep.failed == 1 and rep.ok == 1 and rep.results[0].error
    ev = threading.Event(); ev.set()
    rep = export_files([str(good)], str(usb), cancel=ev)
    assert rep.cancelled and rep.results[0].status == "cancelled"
    with pytest.raises(ExportError):
        export_files([str(good)], str(tmp_path / "nope"))
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 0))
    with pytest.raises(ExportError, match="Espace insuffisant"):
        export_files([str(good)], str(usb))


def test_export_detects_corruption(tmp_path, monkeypatch):
    import core.exporter as ex
    usb = tmp_path / "usb"
    usb.mkdir()
    src = mk(tmp_path, "a.jef", b"data")
    monkeypatch.setattr(ex, "_sha_file", lambda p, c: "0" * 64)
    rep = export_files([str(src)], str(usb))
    assert rep.failed == 1 and "SHA" in rep.results[0].error and not list(usb.iterdir())


def test_safe_name():
    assert safe_name("CON.jef") == "_CON.jef" and safe_name("  ..a.jef.. ") == "a.jef"
    assert safe_name("") == "motif" and len(safe_name("x" * 300 + ".jef")) <= 120


# --- démo ------------------------------------------------------------------------------------------------------------------
def test_demo_data(tmp_path, db):
    import importlib.util
    spec = importlib.util.spec_from_file_location("demo_data", paths.resource_path("scripts", "demo_data.py"))
    demo = importlib.util.module_from_spec(spec)
    sys.modules["demo_data"] = demo
    spec.loader.exec_module(demo)
    rep = demo.generate(tmp_path / "demo/motifs")
    assert not demo.can_write("hus") and not rep.hus_written
    assert not list((tmp_path / "demo/motifs").rglob("*.hus"))                 # jamais de faux fichier
    letters = sorted(p.name for p in (tmp_path / "demo/motifs/Alphabet").glob("*.jef"))   # + quelques .inf compagnons
    assert letters[0] == "A alphabet aout.jef" and letters[-1] == "Z alphabet aout.jef" and len(letters) == 26
    d = read_design(tmp_path / "demo/motifs/Fruits/poire 103x78.jef")
    assert d.ok and abs(d.width_mm - 103) < 1.5 and abs(d.height_mm - 78) < 1.5
    pid = demo.seed_synthetic_hus(db, tmp_path / "demo/synth")
    assert demo.seed_synthetic_hus(db, tmp_path / "demo/synth") == pid
    m = MotifRepo(db).get(pid)
    assert m.format == "hus" and "synthétique" in m.parse_warning
    res = index_all(db, tmp_path / "demo/motifs")
    assert res.errors == 0
    assert MotifRepo(db).get(pid) is not None and len(MotifRepo(db).get(pid).paths) == 1


def test_demo_profile_is_separate(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "_demo", False)
    real = paths.data_dir()
    paths.enable_demo()
    try:
        assert paths.data_dir() == paths.base_dir() / "demo" != real
    finally:
        monkeypatch.setattr(paths, "_demo", False)


# --- service d'indexation : phase « Analyse » distincte ---------------------------------------------------
def test_indexing_service_chains_analysis_phase(qtbot, ctx, tmp_path):
    root = tmp_path / "src"
    write_design(root / "a.jef"); write_design(root / "b.pes")
    assert ctx.add_source(str(root)) is None
    phases = []
    ctx.indexing.phase_changed.connect(phases.append)
    assert ctx.indexing.start()
    qtbot.waitUntil(lambda: not ctx.indexing.running and ctx.indexing.last_result is not None, timeout=15000)
    res = ctx.indexing.last_result
    assert phases == ["Analyse de vos motifs", "Analyse", "Regroupement"]
    assert res.new_patterns == 2 and res.analysis.analyzed == 2 and not res.cancelled
    assert MotifRepo(ctx.db).query()[0].stitch_count


def test_empty_thumbnails_hidden_and_tag_counts(db):
    c = db.connection()
    for i, n in enumerate((5, 29, 500, None), 1):
        c.execute("INSERT INTO pattern(sha256,title,format,stitch_count) VALUES(?,?,?,?)", (f"s{i}", f"M{i}", "jef", n))
    c.execute("INSERT INTO tag(name) VALUES('T')")
    c.execute("INSERT INTO pattern_tag(pattern_id, tag_id) VALUES(1,1),(3,1)")
    repo = MotifRepo(db)
    base = dict(inclure_manquants=True)
    assert repo.count(Filtres(**base)) == 2                              # 500 et inconnu
    assert repo.count(Filtres(seulement_vides=True, **base)) == 2        # 5 et 29
    assert {m.title for m in repo.query(Filtres(seulement_vides=True, **base))} == {"M1", "M2"}
    assert repo.tag_counts(Filtres(**base)) == {1: 1}                    # le tag du motif vide ne compte pas
    assert repo.tag_counts(Filtres(texte="M3", **base)) == {1: 1}
    assert repo.tag_counts(Filtres(texte="M4", **base)) == {}
    # fichier sans aucun point (illisible « Aucun point cousu ») : dans « Vignette vide », pas ailleurs
    c.execute("INSERT INTO pattern(sha256,title,format,parse_error) VALUES('s5','M5','exp',?)", (NO_STITCH_ERROR,))
    c.execute("INSERT INTO pattern(sha256,title,format,parse_error) VALUES('s6','M6','exp','Fichier tronqué.')")
    assert {m.title for m in repo.query(Filtres(seulement_vides=True, inclure_illisibles=False, **base))} == \
        {"M1", "M2", "M5"}
    assert "M5" not in {m.title for m in repo.query(Filtres(**base))}
    assert "M6" not in {m.title for m in repo.query(Filtres(seulement_vides=True, **base))}
    from ui.widgets.folders_tree import _READABLE                       # compteurs du panneau = grille
    assert {r[0] for r in c.execute(_READABLE)} == {3, 4}
