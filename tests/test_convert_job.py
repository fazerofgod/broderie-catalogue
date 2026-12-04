"""« Convertir en EXP » vers le dossier source (core/convert_job.py) + garde dédiée."""
import hashlib
import math
import os
import stat
import threading

import pyembroidery
import pytest

from core import convert_job as cj
from core import grouping, source_guard
from core.analyzer import Analyzer
from core.formats.reader import read_design
from core.indexer import Indexer
from core.inf import read_inf
from core.palettes import PaletteEntry
from core.bernina_export import build_inf
from core.repositories import SourceFolderRepo

COLORS = (0xFF0000, 0x00AA00, 0x0000FF)


def make_design(path, colors=COLORS, scale=1.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    pat = pyembroidery.EmbPattern()
    for c in colors:
        pat.add_thread({"color": c})
    for b in range(len(colors)):
        if b:
            pat.add_command(pyembroidery.COLOR_CHANGE)
        for i in range(40):
            pat.add_stitch_absolute(pyembroidery.STITCH, scale * (300 * math.cos(i / 5 + b)) + 40 * b,
                                    scale * (200 * math.sin(i * 0.7 + b)))
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))
    return path


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def scan(db):
    Indexer(db).scan()
    Analyzer(db).run()
    grouping.apply(db)


@pytest.fixture
def corpus(db, tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    SourceFolderRepo(db).add(root)
    return root


def pid(db, name):
    return db.connection().execute(
        "SELECT pattern_id FROM pattern_file WHERE lower(rel_path) LIKE ?", (f"%{name.lower()}",)).fetchone()[0]


# --- plan -------------------------------------------------------------------------------------------
def test_plan_best_source_and_name(db, corpus):
    make_design(corpus / "rose.pes")
    make_design(corpus / "rose.jef")
    make_design(corpus / "rose.dst")
    scan(db)
    tasks = cj.plan_conversions(db, [pid(db, "rose.jef")])
    assert len(tasks) == 1 and tasks[0].skip_reason is None
    t = tasks[0]
    assert t.source_path == str(corpus / "rose.pes")           # PES avant JEF avant DST
    assert t.target_exp == str(corpus / "rose.EXP")
    assert t.target_inf == str(corpus / "rose.INF") and t.target_bmp == str(corpus / "rose.BMP")


def test_plan_conflict_suffix(db, corpus):
    make_design(corpus / "motif.pes")
    (corpus / "Motif.inf").write_bytes(b"x")                    # un des trois existe (casse ignorée)
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "motif.pes")])[0]
    assert os.path.basename(t.target_exp) == "motif-EXP.EXP"
    (corpus / "motif-exp.bmp").write_bytes(b"x")
    t = cj.plan_conversions(db, [pid(db, "motif.pes")])[0]
    assert os.path.basename(t.target_exp) == "motif-EXP2.EXP"


def test_plan_dedup_members_and_reserved_names(db, corpus):
    make_design(corpus / "a.pes")
    make_design(corpus / "a.jef")
    scan(db)
    ids = [pid(db, "a.pes"), pid(db, "a.jef"), pid(db, "a.pes")]
    assert len(cj.plan_conversions(db, ids)) == 1


def test_plan_skip_existing_exp(db, corpus):
    make_design(corpus / "b.pes")
    make_design(corpus / "b.exp")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "b.pes")])[0]
    assert t.skip_reason and "déjà un EXP" in t.skip_reason and not t.target_exp


def test_plan_skip_missing_source(db, corpus):
    make_design(corpus / "c.pes")
    scan(db)
    p = pid(db, "c.pes")
    (corpus / "c.pes").unlink()
    assert "introuvable" in cj.plan_conversions(db, [p])[0].skip_reason


def test_plan_skip_unreadable_and_vip(db, corpus):
    (corpus / "bad.pes").write_bytes(b"not an embroidery")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "bad.pes")])[0]
    assert t.skip_reason


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignore les droits")
def test_plan_skip_read_only_dir(db, corpus):
    d = corpus / "ro"
    make_design(d / "r.pes")
    scan(db)
    p = pid(db, "r.pes")
    d.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        t = cj.plan_conversions(db, [p])[0]
        assert "lecture seule" in t.skip_reason
        rep = cj.run_conversions([t])
        assert not rep.results[0].ok and rep.results[0].skipped
    finally:
        d.chmod(stat.S_IRWXU)


# --- exécution --------------------------------------------------------------------------------------
def test_run_trio_next_to_original(db, corpus):
    src = make_design(corpus / "fleur.pes")
    inf = corpus / "fleur.inf"
    inf.write_bytes(build_inf([PaletteEntry(0x112233), PaletteEntry(0x445566), PaletteEntry(0x778899)]))
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "fleur.pes")])[0]
    assert os.path.basename(t.target_exp) == "fleur-EXP.EXP"    # le .inf compagnon occupe « fleur »
    before = (sha(src), sha(inf))
    orig = read_design(src)
    rep = cj.run_conversions([t])
    r = rep.results[0]
    assert r.ok and r.error is None and rep.ok_count == 1
    assert [os.path.basename(p) for p in r.written_paths] == ["fleur-EXP.EXP", "fleur-EXP.INF", "fleur-EXP.BMP"]
    assert (sha(src), sha(inf)) == before
    back = read_design(t.target_exp)
    assert back.ok and back.stitch_count > 0
    assert abs(back.width_mm - orig.width_mm) <= 1 and abs(back.height_mm - orig.height_mm) <= 1
    info = read_inf(t.target_inf)
    assert info.status == "ok" and [x.rgb for x in info.threads] == [0x112233, 0x445566, 0x778899]
    assert r.color_source == "inf"
    assert os.path.getsize(t.target_bmp) == 11078
    assert not [n for n in os.listdir(corpus) if n.endswith(".part")]


def test_run_design_colors_and_jef(db, corpus):
    make_design(corpus / "x.jef")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "x.jef")])[0]
    r = cj.run_conversions([t]).results[0]
    assert r.ok
    assert len(read_inf(t.target_inf).threads) == 3


def test_run_never_overwrites(db, corpus):
    make_design(corpus / "d.pes")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "d.pes")])[0]
    (corpus / "d.EXP").write_bytes(b"precious")                 # apparu après le plan
    r = cj.run_conversions([t]).results[0]
    assert not r.ok and "existe déjà" in r.error
    assert (corpus / "d.EXP").read_bytes() == b"precious"
    assert sorted(os.listdir(corpus)) == ["d.EXP", "d.pes"]


def test_progress_monotone_and_granular(db, corpus):
    for k, n in enumerate(("p1", "p2", "p3")):
        make_design(corpus / f"{n}.pes", scale=1 + k / 10)
    scan(db)
    tasks = cj.plan_conversions(db, [pid(db, f"{n}.pes") for n in ("p1", "p2", "p3")])
    calls = []
    rep = cj.run_conversions(tasks, progress=lambda *a: calls.append(a))
    assert rep.ok_count == 3
    overall = [c[2] for c in calls]
    assert overall == sorted(overall) and overall[-1] == 1.0
    for i in range(3):
        fr = [c[1] for c in calls if c[0] == i]
        assert fr == sorted(fr) and fr[-1] == 1.0
        assert {0.2, 0.6, 0.8} <= set(fr) and len(fr) >= 6


def test_cancel_before_second_file(db, corpus):
    for k, n in enumerate(("q1", "q2")):
        make_design(corpus / f"{n}.pes", scale=1 + k / 10)
    scan(db)
    tasks = cj.plan_conversions(db, [pid(db, "q1.pes"), pid(db, "q2.pes")])
    cancel = threading.Event()

    def prog(i, frac, overall, status):
        if i == 0 and frac == 1.0:
            cancel.set()
    rep = cj.run_conversions(tasks, cancel, prog)
    assert rep.cancelled and rep.results[0].ok and not rep.results[1].ok
    assert not (corpus / "q2.EXP").exists()


@pytest.mark.parametrize("at", [0.2, 0.6, 0.8, 0.85])
def test_cancel_mid_file_leaves_nothing(db, corpus, at):
    make_design(corpus / "m.pes")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "m.pes")])[0]
    cancel = threading.Event()

    def prog(i, frac, overall, status):
        if frac >= at:
            cancel.set()
    rep = cj.run_conversions([t], cancel, prog)
    assert rep.cancelled and not rep.results[0].ok
    assert os.listdir(corpus) == ["m.pes"] or sorted(os.listdir(corpus)) == ["m.pes"]


def test_cancel_during_write_rolls_back(db, corpus, monkeypatch):
    make_design(corpus / "w.pes")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "w.pes")])[0]
    cancel = threading.Event()
    real = cj._publish
    n = {"c": 0}

    def pub(tmp, final):
        real(tmp, final)
        n["c"] += 1
        if n["c"] == 2:
            cancel.set()
    monkeypatch.setattr(cj, "_publish", pub)
    rep = cj.run_conversions([t], cancel)
    assert rep.cancelled
    assert sorted(os.listdir(corpus)) == ["w.pes"]


def test_verification_failure_writes_nothing(db, corpus, monkeypatch):
    make_design(corpus / "v.pes")
    scan(db)
    t = cj.plan_conversions(db, [pid(db, "v.pes")])[0]

    def bad(payload, design):
        raise cj.BerninaExportError("Conversion refusée : largeur différente après relecture.")
    monkeypatch.setattr(cj, "_verify", bad)
    r = cj.run_conversions([t]).results[0]
    assert not r.ok and "largeur" in r.error
    assert os.listdir(corpus) == ["v.pes"]


def test_verify_real_dimension_check():
    d = read_design  # noqa: F841
    class D:  # source annoncée plus large que l'EXP relu
        width_mm, height_mm = 500.0, 10.0
    import tempfile
    p = make_design(__import__("pathlib").Path(tempfile.mkdtemp()) / "z.pes")
    from core.bernina_export import prepare_trio
    prep = prepare_trio(p)
    with pytest.raises(cj.BerninaExportError):
        cj._verify(prep.payload[".EXP"], D)
    cj._verify(prep.payload[".EXP"], prep.design)


# --- garde ------------------------------------------------------------------------------------------
def test_guard_rules(tmp_path):
    d = tmp_path / "s"
    d.mkdir()
    src = d / "a.pes"
    src.write_bytes(b"x")
    (d / "old.EXP").write_bytes(b"x")
    ok = source_guard.allow_conversion_write
    ok(d / "a.EXP", src)
    ok(d / "a.inf", src)
    ok(d / ".a.EXP.part", src, temp=True)
    for target, kw in ((d / "OLD.exp", {}), (d / "a.pes", {}), (d / "a.txt", {}), (d / "a.pes.bak", {}),
                       (tmp_path / "other" / "a.EXP", {}), (d / ".a.EXP.part", {}), (d / "a.EXP.part", {"temp": True}),
                       (d / ".a.txt.part", {"temp": True})):
        with pytest.raises(source_guard.ConversionWriteRefused):
            ok(target, src, **kw)
    with pytest.raises(source_guard.ConversionWriteRefused):
        ok(d / "a.EXP", d / "missing.pes")
    # assert_writable inchangé : la source protégée reste interdite
    source_guard.unprotect_all()
    source_guard.protect(d)
    try:
        ok(d / "a.EXP", src)
        with pytest.raises(source_guard.SourceWriteRefused):
            source_guard.assert_writable(d / "a.EXP")
    finally:
        source_guard.unprotect_all()


def test_works_with_protected_source_folder(db, corpus):
    make_design(corpus / "g.pes")
    scan(db)
    source_guard.protect(corpus)
    try:
        t = cj.plan_conversions(db, [pid(db, "g.pes")])[0]
        assert cj.run_conversions([t]).results[0].ok
    finally:
        source_guard.unprotect_all()


# --- intégration ------------------------------------------------------------------------------------
def test_integration_rescan_groups_new_exp(db, corpus):
    src = make_design(corpus / "lotus.pes")
    scan(db)
    p = pid(db, "lotus.pes")
    c = db.connection()
    assert c.execute("SELECT count(*) FROM pattern WHERE format='exp'").fetchone()[0] == 0
    t = cj.plan_conversions(db, [p])[0]
    assert os.path.basename(t.target_exp) == "lotus.EXP"
    before = sha(src)
    assert cj.run_conversions([t]).results[0].ok
    scan(db)
    assert sha(src) == before
    exp_id = pid(db, "lotus.EXP")
    pes_id = pid(db, "lotus.pes")
    assert exp_id != pes_id
    assert c.execute("SELECT format FROM pattern WHERE id=?", (exp_id,)).fetchone()[0] == "exp"
    assert c.execute("SELECT lead_id FROM pattern WHERE id=?", (exp_id,)).fetchone()[0] is None
    assert c.execute("SELECT lead_id FROM pattern WHERE id=?", (pes_id,)).fetchone()[0] == exp_id
    assert "déjà un EXP" in cj.plan_conversions(db, [pes_id])[0].skip_reason
    assert "déjà un EXP" in cj.plan_conversions(db, [exp_id])[0].skip_reason


def test_converted_suffix_groups_with_original():
    """« motif-EXP.EXP » (nom pris par un .inf orphelin) rejoint la carte de « motif.pes »."""
    from core.variants import group_key
    assert group_key("A/motif-EXP.EXP") == group_key("A/motif.pes")
    assert group_key("A/motif-exp2.exp") == group_key("A/motif.jef")
    assert group_key("A/motif-EXP.pes") != group_key("A/motif.pes")     # seulement pour un .exp
    assert group_key("A/EXP.exp") == group_key("A/EXP.pes")              # radical jamais vidé
