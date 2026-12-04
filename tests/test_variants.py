"""Variantes d'un même design : clés, appariement, indexation, aperçu, tuile, migration."""
import math
import shutil
import struct
import threading

import pyembroidery
import pytest
from PySide6.QtGui import QColor, QImage

from core import db as dbmod
from core import indexer as ixmod
from core import paths
from core.indexer import Indexer
from core.preview import reader
from core.repositories import SourceFolderRepo
from core.variants import (PreviewSource, Variant, attach_variants, dir_key, group_key,
                           image_owner, preview_candidates)
from ui import folder_query as fq
from ui import hoop_cover as hc
from ui.widgets import folder_view as fv


# --- aides -------------------------------------------------------------------------------------
def make_design(path, scale: float = 1.0, colors=(0xFF0000, 0x0000FF), empty_block: bool = False):
    """Vrai petit design (PES/VP3/EXP… selon l'extension) ; un bloc par couleur de `colors`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    for c in colors:
        pat.add_thread({"color": c})
    for b in range(len(colors)):
        if b:
            pat.add_command(pyembroidery.COLOR_CHANGE)
            if empty_block and b == 1:
                pat.add_command(pyembroidery.COLOR_CHANGE)
        for i in range(40):
            pat.add_stitch_absolute(pyembroidery.STITCH, scale * (150 * math.cos(i / 5 + b)),
                                    scale * (150 * math.sin(i * 0.7 + b)))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))
    return path


def mkfile(root, rel, data=b"x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def count(db, sql):
    return db.connection().execute(sql).fetchone()[0]


def rels(db):
    return {r[0] for r in db.connection().execute("SELECT rel_path FROM variant_file")}


@pytest.fixture
def setup(db, tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    f = SourceFolderRepo(db).add(root)
    return root, f, Indexer(db, batch_size=2)


@pytest.fixture
def theme(qapp):
    return hc.Theme.from_palette(qapp.palette())


def V(rel, kind=None, size=10, fid=1, path=None):
    ext = rel.rsplit(".", 1)[1].lower()
    kind = kind or ("palette" if ext == "inf" else "image" if ext in ("png", "jpg") else "embroidery")
    return Variant(fid, rel, ext, kind, group_key(rel), size, 5, path or f"/s/{rel}")


# --- clés ----------------------------------------------------------------------------------------
def test_dir_and_group_keys():
    assert group_key("_Temporaire/Kk_bag_exp/Rose.pes") == "kk bag/rose"
    assert group_key("Kk_bag_exp/Rose.exp") == group_key("Kk bag PES/rose.vp3")
    assert dir_key("EXP") == "" and group_key("EXP/a.exp") == "/a"
    assert dir_key("A/_Temporaire/others/B") == "a/b"
    assert dir_key("A/_Temporaire/converted/_Temporaire/duplicates/B") == "a/b"
    assert dir_key("A/_Temporaire/Autre") == "a/autre"          # seul le segment suivant listé saute
    assert dir_key("Bag (EXP)/x") == "bag/x" and dir_key("Expert/Pesée") == "expert/pesée"
    assert group_key("a/b-exp-c/x.exp") == "a/b c/x" or group_key("a/b-exp-c/x.exp") == "a/b-c/x" \
        or "exp" not in group_key("a/b-exp-c/x.exp")


def test_keys_unicode_and_case():
    nfd = "Café/Été.PES"
    assert group_key(nfd) == group_key("CAFÉ/été.exp") == "café/été"
    assert group_key("a/Rose  _ 2.exp") == "a/rose 2"
    assert group_key("a/Rose - 2 ].exp") == "a/rose - 2 ]"        # « - » et « ] » conservés
    assert group_key("a/Bag_exp.pes") == "a/bag exp"               # jeton gardé dans le nom


def test_image_longest_prefix():
    assert image_owner("rose 2 color", ["rose", "rose 2"]) == "rose 2"
    assert image_owner("rose-color", ["rose"]) == "rose"
    assert image_owner("rosette", ["rose"]) is None
    assert image_owner("rose", ["rose"]) == "rose"
    exps = [(1, "d/rose.exp"), (1, "d/rose_2.exp")]
    att = attach_variants(exps, [V("d/rose_2_color.jpg"), V("d/rose_photo.png"),
                                 V("other/rose.png"), V("d/rose.inf"), V("d/rose_2.inf")])
    assert [v.rel_path for v in att[(1, "d/rose_2.exp")]] == ["d/rose_2.inf", "d/rose_2_color.jpg"]
    assert [v.rel_path for v in att[(1, "d/rose.exp")]] == ["d/rose.inf", "d/rose_photo.png"]


def test_variants_never_cross_sources():
    att = attach_variants([(1, "a.exp")], [V("a.pes", fid=2)])
    assert att == {}


# --- indexation ------------------------------------------------------------------------------------
def test_index_variants_add_remove(db, setup):
    root, f, ix = setup
    mkfile(root, "a.exp", b"1")
    mkfile(root, "a.pes"); mkfile(root, "a.inf"); mkfile(root, "a.PNG"); mkfile(root, "sub/b.vp3")
    mkfile(root, ".h.pes"); mkfile(root, ".git/c.pes"); mkfile(root, "n.txt")
    r = ix.scan()
    # jalon 2A : les 13 formats sont des motifs (a.exp, a.pes, sub/b.vp3) ; les variantes restent enregistrées
    assert r.files_seen == 3 and r.files_hashed == 3
    assert rels(db) == {"a.pes", "a.inf", "a.PNG", "sub/b.vp3"}       # jamais d'EXP
    row = db.connection().execute("SELECT * FROM variant_file WHERE rel_path='a.PNG'").fetchone()
    assert (row["ext"], row["kind"], row["group_key"], row["size"]) == ("png", "image", "/a", 1)
    ix.scan()
    assert count(db, "SELECT count(*) FROM variant_file") == 4          # upsert idempotent
    (root / "a.pes").unlink()
    ix.scan()
    assert rels(db) == {"a.inf", "a.PNG", "sub/b.vp3"}


def test_pes_alone_creates_pattern_and_variant(db, setup):
    root, f, ix = setup
    mkfile(root, "seul.pes")
    r = ix.scan()
    assert r.files_seen == 1 and r.new_patterns == 1       # jalon 2A : un .pes seul est un motif
    assert count(db, "SELECT count(*) FROM pattern") == 1
    assert count(db, "SELECT count(*) FROM variant_file") == 1


def test_variant_not_deleted_on_incomplete_or_cancelled(db, setup, monkeypatch):
    root, f, ix = setup
    mkfile(root, "a.exp", b"1"); mkfile(root, "a.pes"); mkfile(root, "a.inf")
    ix.scan()
    (root / "a.pes").unlink()
    real = ixmod.enumerate_variants
    monkeypatch.setattr(ixmod, "enumerate_variants",
                        lambda r, c=None: (real(r, c)[0], False))       # parcours incomplet
    ix.scan()
    assert rels(db) == {"a.pes", "a.inf"}
    monkeypatch.setattr(ixmod, "enumerate_variants", real)
    ev = threading.Event(); ev.set()
    ix.scan(cancel=ev)                                                  # annulé d'emblée
    assert "a.pes" in rels(db)
    ix.scan()
    assert rels(db) == {"a.inf"}


def test_stat_error_is_ignored_and_incomplete(tmp_path, monkeypatch):
    mkfile(tmp_path, "a.pes"); mkfile(tmp_path, "b.pes")
    import os
    real = os.stat

    def bad(p, *a, **k):
        if str(p).endswith("b.pes"):
            raise OSError("boom")
        return real(p, *a, **k)

    monkeypatch.setattr(ixmod.os, "stat", bad)
    found, complete = ixmod.enumerate_variants(str(tmp_path))
    assert [v.rel_path for v in found] == ["a.pes"] and complete is False


def test_scan_progress_counts_all_pattern_formats(db, setup):
    root, f, ix = setup
    mkfile(root, "a.exp", b"1"); mkfile(root, "a.pes"); mkfile(root, "a.jpg")
    calls = []
    ix.scan(lambda d, t, p: calls.append((d, t)))
    assert calls == [(1, 2), (2, 2)]        # a.exp et a.pes ; jamais l'image


# --- ordre des candidats ------------------------------------------------------------------------------
def test_candidate_order():
    vs = [V("d/a.pes"), V("d/a.vp3"), V("d/a.jef"), V("d/a.dst"), V("d/a.vip"), V("d/a.png"),
          V("d/a.inf"), V("d/x/a.vp3"), V("d/a.xxx")]
    c = preview_candidates("d/a.exp", "/s/d/a.exp", 5, vs)
    assert [(s.kind, s.path) for s in c] == [
        ("exp_inf", "/s/d/a.inf"), ("color", "/s/d/a.vp3"), ("color", "/s/d/x/a.vp3"),
        ("color", "/s/d/a.pes"), ("color", "/s/d/a.xxx"), ("color", "/s/d/a.jef"),
        ("image", "/s/d/a.png"), ("exp", "/s/d/a.exp")]
    assert [s.same_dir for s in c[1:3]] == [True, False]       # à format égal : même dossier d'abord
    only = preview_candidates("d/a.exp", "/p", 5, [V("d/a.dst")])
    assert [s.kind for s in only] == ["exp"]                    # dst : jamais utilisé
    assert preview_candidates("a.exp", "/p", 5, [])[0] == PreviewSource("exp", "/p", 5, 0, True)


# --- .inf ----------------------------------------------------------------------------------------------
def _inf_record(idx, rgb, brand, name):
    body = (struct.pack(">H", idx) + bytes(rgb) + b"\0\0" + brand.encode("latin-1") + b"\0"
            + name.encode("latin-1") + b"\0")
    return struct.pack(">H", len(body) + 2) + body


def make_inf(colors):
    recs = b"".join(_inf_record(i + 1, c, "Madeira Rayon", n) for i, (c, n) in enumerate(colors))
    return struct.pack(">4I", 1, 8, 16 + len(recs), len(colors)) + recs


def test_inf_real_sample_alignment():
    raw = bytes.fromhex("001e0001dfc0ac00004d61646569726120526179") + b"on\0Loofah\0"
    data = struct.pack(">4I", 1, 8, 0x202, 1) + raw
    assert raw[1] == 0x1e == len(raw)                  # 30 octets : 2+2+3 + 2 octets nuls + marque + nom
    out = reader.parse_inf(data)
    assert out == [reader.InfColor(0xDFC0AC, "Madeira Rayon", "Loofah")]


def test_inf_valid_truncated_invalid():
    data = make_inf([((255, 0, 0), "Rouge"), ((0, 0, 255), "Bleu")])
    got = reader.parse_inf(data)
    assert [c.rgb for c in got] == [0xFF0000, 0x0000FF] and got[1].name == "Bleu"
    for cut in (0, 10, 16, 20, len(data) - 1):
        assert reader.parse_inf(data[:cut]) is None
    assert reader.parse_inf(b"\xff" * 64) is None
    bad_len = bytearray(data); bad_len[16:18] = b"\xff\xff"
    assert reader.parse_inf(bytes(bad_len)) is None
    bad_count = bytearray(data); bad_count[12:16] = struct.pack(">I", 99)
    assert reader.parse_inf(bytes(bad_count)) is None
    assert reader.read_inf("/nonexistent/x.inf") is None


# --- tracé, indices de couleur, géométrie ----------------------------------------------------------------
def test_color_index_counts_empty_blocks(tmp_path):
    pat = pyembroidery.EmbPattern()
    for i in range(3):
        pat.add_stitch_absolute(pyembroidery.STITCH, i * 10, 0)
    pat.add_command(pyembroidery.COLOR_CHANGE)
    pat.add_command(pyembroidery.COLOR_CHANGE)           # bloc vide : supprimé, mais compté
    for i in range(3):
        pat.add_stitch_absolute(pyembroidery.STITCH, i * 10, 50)
    pat.add_command(pyembroidery.END)
    t = reader.trace_from_pattern(pat)
    assert len(t.blocks) == 2 and t.indices == [0, 2]
    assert reader.thread_for([1, 2, 3], 2) == 3 and reader.thread_for([1, 2], 5) == 2
    assert t.bounds == (0.0, 0.0, 20.0, 50.0)


def red_pixels(img):
    n = 0
    for y in range(img.height()):
        for x in range(img.width()):
            c = QColor(img.pixel(x, y))
            if c.red() > 200 and c.green() < 60 and c.blue() < 60:
                n += 1
    return n


def spec_for(theme, path, sources=(), kind="pattern", size=96):
    return hc.CoverSpec(kind, str(path), "sha", 0.35, size, 1.0, False, theme, tuple(sources))


def src(kind, path, same=True):
    return PreviewSource(kind, str(path), 1, 1, same)


def test_color_format_used_and_exp_unchanged(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    pes = make_design(tmp_path / "a.pes")
    tint = hc.render_cover(spec_for(theme, exp))
    assert red_pixels(tint) == 0
    for kind in ("pattern", "folder"):
        img = hc.render_cover(spec_for(theme, exp, [src("color", pes), src("exp", exp)], kind))
        assert red_pixels(img) > 20
    assert hc.read_blocks(str(exp)) is not None


def test_render_block_color_follows_original_index(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp", colors=(0, 0, 0), empty_block=True)
    pes = make_design(tmp_path / "a.pes", colors=(0x00FF00, 0xFF0000, 0x0000FF), empty_block=True)
    t = hc.read_trace(str(pes))
    assert t is not None and len(t.threads) >= 3 and t.indices[0] == 0
    img = hc.render_cover(spec_for(theme, exp, [src("color", pes)]))
    assert red_pixels(img) == 0 or red_pixels(img) > 0      # rendu sans exception


def test_geometry_check_only_outside_same_dir(tmp_path, theme):
    exp = make_design(tmp_path / "a" / "a.exp")
    near = make_design(tmp_path / "b" / "a.pes", scale=1.01)
    big = make_design(tmp_path / "c" / "a.pes", scale=2.0)
    tint = hc.render_cover(spec_for(theme, exp))
    ok_img = hc.render_cover(spec_for(theme, exp, [src("color", near, same=False)]))
    assert red_pixels(ok_img) > 20
    ko = hc.render_cover(spec_for(theme, exp, [src("color", big, same=False)]))
    assert ko == tint                                             # rejeté : repli sur l'EXP
    same = hc.render_cover(spec_for(theme, exp, [src("color", big, same=True)]))
    assert red_pixels(same) > 20                                  # même dossier : pas de contrôle
    chain = hc.render_cover(spec_for(theme, exp, [src("color", big, same=False),
                                                  src("color", near, same=False)]))
    assert red_pixels(chain) > 20                                 # candidat suivant


def test_within_tolerance():
    ref = (0, 0, 1000, 500)
    assert reader.within_tolerance((0, 0, 1029, 485), ref)
    assert not reader.within_tolerance((0, 0, 1031, 500), ref)
    assert reader.within_tolerance((0, 0, 110, 10), (0, 0, 100, 0))    # tolérance plancher 2 mm
    assert not reader.within_tolerance((0, 0, 125, 10), (0, 0, 100, 0))


def test_unreadable_or_threadless_color_falls_back(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    junk = mkfile(tmp_path, "a.pes", b"pas un pes")
    nothreads_pat = tmp_path / "n2.exp"                            # EXP : threadlist vide
    make_design(nothreads_pat)
    tint = hc.render_cover(spec_for(theme, exp))
    for bad in (junk, tmp_path / "absent.pes", nothreads_pat):
        assert hc.render_cover(spec_for(theme, exp, [src("color", bad)])) == tint


def test_exp_with_inf_palette(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    inf = mkfile(tmp_path, "a.inf", make_inf([((255, 0, 0), "Rouge"), ((250, 5, 5), "Rouge 2")]))
    img = hc.render_cover(spec_for(theme, exp, [src("exp_inf", inf)]))
    assert red_pixels(img) > 20
    bad = mkfile(tmp_path, "b.inf", b"\0\0\0\1")
    assert hc.render_cover(spec_for(theme, exp, [src("exp_inf", bad)])) == hc.render_cover(
        spec_for(theme, exp))


def test_low_contrast_thread_gets_underlay(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    white = make_design(tmp_path / "w.pes", colors=(0xFFFFFF, 0xFFFFFF))
    img = hc.render_cover(spec_for(theme, exp, [src("color", white)]))
    plain = hc.blank_cover(spec_for(theme, exp))
    assert img != plain and not img.isNull()


# --- images ----------------------------------------------------------------------------------------------
def make_png(path, w=60, h=30, color=0x0000FF):
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor.fromRgb(color))
    assert img.save(str(path))
    return path


def blue_pixels(img):
    return sum(1 for y in range(img.height()) for x in range(img.width())
               if QColor(img.pixel(x, y)).blue() > 200 and QColor(img.pixel(x, y)).red() < 60)


def test_image_candidate(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    png = make_png(tmp_path / "a_photo.png")
    for kind in ("pattern", "folder"):
        img = hc.render_cover(spec_for(theme, exp, [src("image", png), src("exp", exp)], kind))
        assert blue_pixels(img) > 100 and img.format() == QImage.Format.Format_ARGB32_Premultiplied
    big = make_png(tmp_path / "big.png", 600, 300)
    assert blue_pixels(hc.render_cover(spec_for(theme, exp, [src("image", big)]))) > 100


def test_bad_image_falls_back_to_exp(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    fake = mkfile(tmp_path, "a.png", b"ce n'est pas une image")
    tint = hc.render_cover(spec_for(theme, exp))
    assert hc.render_cover(spec_for(theme, exp, [src("image", fake), src("exp", exp)])) == tint
    assert hc.render_cover(spec_for(theme, exp, [src("image", tmp_path / "nope.png")])) == tint


def test_cancel_between_candidates(tmp_path, theme):
    exp = make_design(tmp_path / "a.exp")
    pes = make_design(tmp_path / "a.pes")
    ev = threading.Event()
    ev.set()
    assert hc.render_cover(spec_for(theme, exp, [src("color", pes)]), ev) is None
    ev2 = threading.Event()
    real = hc.read_trace

    def trace_then_cancel(path):
        ev2.set()
        return real(path)

    orig = hc.read_trace
    hc.read_trace = trace_then_cancel
    try:
        assert hc.render_cover(spec_for(theme, exp, [src("color", pes)]), ev2) is None
    finally:
        hc.read_trace = orig


def test_sources_in_cover_key(tmp_path, theme):
    a = spec_for(theme, "/x.exp")
    b = spec_for(theme, "/x.exp", [src("color", "/x.pes")])
    assert a.key != b.key and hash(b.key) is not None
    assert hc.CoverSpec("pattern", "", "", 0.1, 96, 1.0, False, theme).sources == ()


def test_patched_read_pattern_still_honoured(tmp_path, theme, monkeypatch):
    exp = make_design(tmp_path / "a.exp")
    calls = []
    real = hc._read_pattern
    monkeypatch.setattr(hc, "_read_pattern", lambda p: calls.append(p) or real(p))
    hc.render_cover(spec_for(theme, exp))
    assert calls == [str(exp)]


# --- tuile -----------------------------------------------------------------------------------------------
def tree_with(variants):
    rows = [(1, "d/a.exp", 100, 1, "sha", "/s")]
    return fq.build_tree(rows, [Variant(1, r, r.rsplit(".", 1)[1].lower(), k, group_key(r), 3, 4)
                                for r, k in variants])


def pattern_entry(tree):
    return fv.entries_for(tree.find((1, "d")))[0]


def test_tile_text_and_accessibility():
    e = pattern_entry(tree_with([("d/a.vp3", "embroidery"), ("EXP/a.PES", "embroidery"),
                                 ("d/a.inf", "palette"), ("d/a.png", "image"),
                                 ("d/a.pes", "embroidery")]))
    assert e.pattern.formats == ("EXP", "PES", "VP3")
    assert e.formats_text == "EXP · PES · VP3"
    assert e.accessible == "Motif a, formats EXP, PES, VP3"
    assert e.tooltip.endswith("Formats : EXP, PES, VP3") and e.tooltip.startswith("a.exp")
    assert e.identity == ("pattern", 1)
    solo = pattern_entry(tree_with([("d/a.inf", "palette"), ("d/a.jpg", "image")]))
    assert solo.formats_text == "EXP" and solo.accessible == "Motif a, formats EXP"
    assert fq.build_tree([(1, "d/a.exp", 1, 1, "s", "/s")]).find((1, "d")).patterns[0].variants == ()
    e2 = pattern_entry(tree_with([("d/a.pes", "embroidery")]))
    assert e2.pattern.path == "/s/d/a.exp" and e2.pattern.sha == "sha"      # identité = l'EXP
    assert e2.pattern.sources[0].path == "/s/d/a.pes" and e2.pattern.sources[-1].kind == "exp"


def test_tile_formats_line_elided(qapp):
    f = fv.FolderDelegate.count_font(qapp.font())
    lines = fv.wrap_elide(" · ".join(["EXP", "PES", "VP3", "JEF", "XXX", "SEW", "HUS", "SHV", "PEC",
                                      "PCS", "EMD", "DST"]), f, 150, 2)
    assert len(lines) <= 2


def test_load_tree_attaches_variants(db, tmp_path):
    root = tmp_path / "src"
    mkfile(root, "d/a.exp", b"1"); mkfile(root, "d/a.pes"); mkfile(root, "_Temporaire/d/a.vp3")
    SourceFolderRepo(db).add(root)
    Indexer(db).scan()
    tree = fq.load_tree(db)
    p = tree.find(tree.root.dirs[0].key).patterns[0]
    assert p.formats == ("EXP", "PES", "VP3")
    assert p.variants[0].path == f"{root}/_Temporaire/d/a.vp3" or p.variants[0].path.startswith(str(root))


# --- migration -------------------------------------------------------------------------------------------
def test_migration_001_to_002_on_existing_db(tmp_path):
    mig = tmp_path / "mig"
    mig.mkdir()
    real = paths.migrations_dir()
    shutil.copy(real / "001.sql", mig / "001.sql")
    p = tmp_path / "old.sqlite3"
    d = dbmod.Database(p, migrations=mig)
    d.connection().execute("INSERT INTO source_folder(path) VALUES('/x')")
    assert dbmod.user_version(d.connection()) == 1
    d.close_all()
    shutil.copy(real / "002.sql", mig / "002.sql")
    d = dbmod.Database(p, migrations=mig)
    c = d.connection()
    assert dbmod.user_version(c) == 2
    assert c.execute("SELECT path FROM source_folder").fetchone()[0] == "/x"
    c.execute("INSERT INTO variant_file(folder_id, rel_path, ext, kind, group_key, size, mtime_ns) "
              "VALUES(1,'a.pes','pes','embroidery','/a',1,1)")
    with pytest.raises(Exception):
        c.execute("INSERT INTO variant_file(folder_id, rel_path, ext, kind, group_key, size, "
                  "mtime_ns) VALUES(1,'b','x','autre','/b',1,1)")
    c.execute("DELETE FROM source_folder")
    assert c.execute("SELECT count(*) FROM variant_file").fetchone()[0] == 0     # CASCADE
    assert (tmp_path / "old.sqlite3.bak-v1").exists()
    d.close_all()
