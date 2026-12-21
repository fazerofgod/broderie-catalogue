"""Conversion EXP, profil machine et cache des EXP convertis."""
from __future__ import annotations

import os

import pyembroidery as pe
import pytest

from core import contract, machine
from core.convert import ConversionResult, convert_to_exp, verify_conversion
from core.converted_store import ConvertedStore
from core.formats.exp import iter_exp
from core.hashing import sha256_file


def make_pattern(blocks, trim=True):
    """blocks : liste de listes de points (x, y) en 0,1 mm ; coupe + saut entre les tracés."""
    pat = pe.EmbPattern()
    for bi, pts in enumerate(blocks):
        if bi:
            pat.add_command(pe.COLOR_CHANGE)
        for pi, (x, y) in enumerate(pts):
            pat.add_stitch_absolute(pe.STITCH, x, y)
        pat.add_thread({"rgb": 0x112233 * (bi + 1) & 0xFFFFFF})
    pat.add_command(pe.END)
    return pat


def write(tmp_path, pat, ext, name="m"):
    p = tmp_path / f"{name}.{ext}"
    pe.write(pat, str(p))
    assert p.exists()
    return p


def small():
    return make_pattern([[(0, 0), (100, 0), (100, 100), (0, 100)], [(10, 10), (60, 60)]])


def codes(data):
    out, i = set(), 0
    while i < len(data):
        if data[i] == 0x80:
            out.add(data[i + 1])
            i += 4
        else:
            i += 2
    return out


def bbox(data):
    pts = [(x, y) for k, x, y in iter_exp(data, []) if k == "stitch"]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys), len(pts)


@pytest.mark.parametrize("ext", ["pes", "vp3", "jef", "dst", "xxx"])
def test_convert_real_formats(tmp_path, ext):
    p = write(tmp_path, small(), ext)
    r = convert_to_exp(p)
    assert r.ok, r.error
    d = r.data
    assert len(d) % 2 == 0 and d[:2] == b"\x80\x04"
    assert codes(d) <= {0x04, 0x01}
    x0, y0, x1, y1, n = bbox(d)
    assert abs(x0 + x1) <= 2 and abs(y0 + y1) <= 2          # centré
    assert abs((x1 - x0) - 100) <= 2 and abs((y1 - y0) - 100) <= 2
    assert d.count(b"\x80\x01\x00\x00") == 1
    assert r.stats["couleurs"] == 2


def test_refuses_exp_vip_unknown_and_missing(tmp_path):
    e = tmp_path / "a.exp"
    e.write_bytes(b"\x80\x04\x00\x00\x01\x01")
    assert "EXP" in convert_to_exp(e).error
    v = tmp_path / "a.vip"
    v.write_bytes(b"xxxx")
    assert convert_to_exp(v).error == "VIP non convertible."
    assert convert_to_exp(tmp_path / "a.zzz").error
    assert convert_to_exp(tmp_path / "absent.pes").error
    bad = tmp_path / "bad.pes"
    bad.write_bytes(b"pas un pes")
    r = convert_to_exp(bad)
    assert r.error and r.data is None


def test_empty_and_sequins(tmp_path, monkeypatch):
    pat = pe.EmbPattern()
    pat.add_command(pe.END)
    p = tmp_path / "v.pes"
    p.write_bytes(b"x")
    from core.formats import reader
    monkeypatch.setattr(reader, "_pyembroidery_read", lambda path: pat)
    assert "point" in convert_to_exp(p).error.lower()
    seq = make_pattern([[(0, 0), (10, 10)]])
    seq.stitches.insert(1, [5, 5, pe.SEQUIN_MODE])
    monkeypatch.setattr(reader, "_pyembroidery_read", lambda path: seq)
    assert "quins" in convert_to_exp(p).error


def convert_pat(monkeypatch, tmp_path, pat):
    from core.formats import reader
    monkeypatch.setattr(reader, "_pyembroidery_read", lambda path: pat)
    p = tmp_path / "x.pes"
    p.write_bytes(b"x")
    return convert_to_exp(p)


def test_long_stitch_split_with_warning(monkeypatch, tmp_path):
    r = convert_pat(monkeypatch, tmp_path, make_pattern([[(0, 0), (500, 0), (500, 30)]]))
    assert r.ok and r.warnings and "découpé" in r.warnings[0]
    d = r.data
    i = 0
    while i < len(d):
        step = 4 if d[i] == 0x80 else 2
        assert d[i] != 0x80 or d[i + 1] in (4, 1)
        i += step
    x0, _, x1, _, n = bbox(d)
    assert n > 3 and x1 - x0 == 500


def test_long_jump_split_and_trim_rejoin(monkeypatch, tmp_path):
    pat = pe.EmbPattern()
    pat.add_stitch_absolute(pe.STITCH, 0, 0)
    pat.add_stitch_absolute(pe.STITCH, 20, 0)
    pat.add_stitch_absolute(pe.TRIM, 20, 0)
    pat.add_stitch_absolute(pe.STITCH, 900, 50)          # reprise lointaine sans saut explicite
    pat.add_stitch_absolute(pe.STITCH, 920, 50)
    pat.add_command(pe.END)
    r = convert_pat(monkeypatch, tmp_path, pat)
    assert r.ok, r.error
    assert not r.warnings                                   # aucun point cousu long
    d = r.data
    assert codes(d) == {0x04}
    assert r.stats["sauts"] >= 8 and r.stats["points"] == 4


def test_empty_blocks_and_edges_merged(monkeypatch, tmp_path):
    pat = pe.EmbPattern()
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_stitch_absolute(pe.STITCH, 0, 0)
    pat.add_stitch_absolute(pe.STITCH, 10, 0)
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_command(pe.STOP)
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_stitch_absolute(pe.STITCH, 20, 0)
    pat.add_stitch_absolute(pe.STITCH, 30, 0)
    pat.add_command(pe.STOP)
    pat.add_stitch_absolute(pe.JUMP, 99, 99)
    pat.add_command(pe.COLOR_CHANGE)
    pat.add_command(pe.END)
    r = convert_pat(monkeypatch, tmp_path, pat)
    assert r.ok, r.error
    assert r.data.count(b"\x80\x01\x00\x00") == 1 and r.stats["couleurs"] == 2
    assert list(iter_exp(r.data, []))[-1][0] == "stitch"      # rien en queue


def test_no_rounding_drift(monkeypatch, tmp_path):
    pts = [(i * 0.4, 0.0) for i in range(2001)]              # pas de 0,4 : 800 au total
    r = convert_pat(monkeypatch, tmp_path, make_pattern([pts]))
    assert r.ok, r.error
    x0, _, x1, _, n = bbox(r.data)
    assert n == 2001 and abs((x1 - x0) - 800) <= 1


def test_minus_128_never_emitted(monkeypatch, tmp_path):
    for dx in (127, 128, 129, 255, 256, -128, -129):
        r = convert_pat(monkeypatch, tmp_path, make_pattern([[(0, 0), (dx, 0), (dx, -dx)]]))
        assert r.ok, (dx, r.error)
        d, i = r.data, 0
        while i < len(d):
            if d[i] == 0x80:
                assert 0x80 not in d[i + 2:i + 4]
                i += 4
            else:
                assert d[i] != 0x80 and d[i + 1] != 0x80
                i += 2


def _stitch_pat(*cmds):
    pat = pe.EmbPattern()
    for c, x, y in cmds:
        pat.add_stitch_absolute(c, x, y)
    pat.add_command(pe.END)
    return pat


@pytest.mark.parametrize("name,cmds", [
    ("diagonale", [(pe.STITCH, 0, 0), (pe.STITCH, 300, 7)]),
    ("retour", [(pe.STITCH, 0, 0), (pe.STITCH, 300, 7), (pe.STITCH, 150, 3), (pe.STITCH, 0, 0)]),
    ("saut sans coupe", [(pe.STITCH, 0, 0), (pe.JUMP, 200, 0), (pe.STITCH, 500, 10)]),
    # VP3/PCS/PES : saut sans déplacement (ou en fin de bloc) puis premier point cousu lointain
    ("saut puis point lointain", [(pe.JUMP, 532, 807), (pe.STITCH, 137, 3), (pe.STITCH, 146, 3),
                                  (pe.COLOR_CHANGE, 146, 3), (pe.JUMP, 146, 3), (pe.STITCH, 900, 400),
                                  (pe.STITCH, 910, 400)]),
    ("coordonnees fractionnaires", [(pe.STITCH, 0.0, 0.0), (pe.JUMP, 1535.0, 361.67), (pe.STITCH, 755.0, -1498.33),
                                    (pe.STITCH, 743.33, -1486.67)]),
])
def test_long_and_jump_paths_verify(monkeypatch, tmp_path, name, cmds):
    r = convert_pat(monkeypatch, tmp_path, _stitch_pat(*cmds))
    assert r.ok, (name, r.error)


def test_verify_rejects_off_path_inserted_point():
    from core import convert as cv
    pat = _stitch_pat((pe.STITCH, 0, 0), (pe.STITCH, 300, 7))
    ops = cv._build_ops(list(cv._source_events(pat)), 150.0, 3.5, {})
    data = bytearray(cv._encode(ops, {"split": 0, "jumps": 0, "stitches": 0, "colors": 0}))
    assert verify_conversion(pat, bytes(data)) == []
    data[-4] = (data[-4] + 20) & 0xFF                 # un point inséré dévié de 2 mm
    data[-3] = (data[-3] - 20) & 0xFF                 # le suivant le ramène : tracé hors segment
    assert verify_conversion(pat, bytes(data))


def test_verify_detects_sabotage():
    pat = small()
    r = ConversionResult()
    from core.convert import _convert  # noqa: F401
    import tempfile
    # conversion directe via un faux fichier
    from core import convert as cv
    events = list(cv._source_events(pat))
    ops = cv._build_ops(events, 50.0, 50.0, {})
    data = cv._encode(ops, {"split": 0, "jumps": 0, "stitches": 0, "colors": 0})
    assert verify_conversion(pat, data) == []
    assert verify_conversion(pat, data + b"\x00")                      # impair
    assert verify_conversion(pat, data.replace(b"\x80\x01", b"\x80\x80", 1))
    assert verify_conversion(pat, data.replace(b"\x80\x01", b"\x80\x02", 1))
    assert verify_conversion(pat, b"\x00\x00" + data[2:])               # départ sans saut
    assert verify_conversion(pat, data.replace(b"\x80\x01\x00\x00", b""))  # blocs fusionnés
    bad = bytearray(data)
    bad[-2] = (bad[-2] + 9) & 0xFF                                      # position déplacée
    assert verify_conversion(pat, bytes(bad))
    assert verify_conversion(pat, data + b"\x80\x04\x01\x01")           # saut de queue
    assert verify_conversion(pat, b"")


# --- machine ---------------------------------------------------------------------------------
def exp_rect(w10, h10, off=(0, 0)):
    pts = [(0, 0), (w10, 0), (w10, h10), (0, h10)]
    r = convert_pat_nofile(make_pattern([pts]))
    return r


def convert_pat_nofile(pat):
    from core import convert as cv
    events = list(cv._source_events(pat))
    xs = [e[1] for e in events if e[0] == "S"]
    ys = [e[2] for e in events if e[0] == "S"]
    ops = cv._build_ops(events, (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, {})
    return cv._encode(ops, {"split": 0, "jumps": 0, "stitches": 0, "colors": 0})


def test_check_dims_hoops():
    assert machine.check_dims(100, 100).level == "ok"
    assert "Ovale" in machine.check_dims(100, 100).hoop
    assert "Jumbo" in machine.check_dims(399, 149).hoop
    assert "Midi" in machine.check_dims(260, 160).hoop
    rot = machine.check_dims(150, 390)
    assert rot.level == "warning" and any("tourner" in i for i in rot.issues) and "Jumbo" in rot.hoop
    assert machine.check_dims(401, 151).level == "error"
    assert machine.check_dims(401, 151).hoop is None


def test_check_exp_profiles():
    ok = machine.check_exp(convert_pat_nofile(make_pattern([[(0, 0), (1000, 0), (1000, 1000)]])), "MOTIF.EXP")
    assert ok.level == "ok", ok.issues
    assert machine.check_exp(b"").level == "error"
    assert machine.check_exp(b"\x80\x04\x00\x00\x01").level == "error"
    assert machine.check_exp(b"\x80\x04\x00").level == "error"
    big = machine.check_exp(convert_pat_nofile(make_pattern([[(0, 0), (4100, 0), (4100, 1600)]])))
    assert big.level == "error"
    base = convert_pat_nofile(make_pattern([[(0, 0), (100, 0), (100, 100)]]))
    for code in (0x02, 0x80, 0x07):
        d = base + bytes((0x80, code, 0, 0, 1, 1))
        assert machine.check_exp(d).level == "warning"
    assert machine.check_exp(base, "é.exp").level == "warning"
    assert machine.check_exp(base, "OK.EXP").level == "ok"
    off = b"\x80\x04\x7f\x00" + bytes([100, 0]) * 4
    assert any("centré" in i for i in machine.check_exp(off).issues)
    huge = b"\x80\x04\x00\x00" + b"\x01\x01" * (contract.MAX_UPLOAD_DEFAULT // 2)
    assert machine.check_exp(huge).level == "error"
    many = b"\x80\x04\x00\x00" + b"\x01\x00\xff\x00" * 36500
    assert any("72938" in i for i in machine.check_exp(many).issues)


def test_machine_name():
    n = machine.machine_name("Étoile de Noël très très très très longue !")
    assert contract.validate_name(n) is None and n.endswith(".EXP") and len(n) <= 36
    assert machine.machine_name("") == "MOTIF.EXP"
    assert machine.machine_name("CON") != "CON.EXP"
    t = {machine.machine_name("rose")}
    n2 = machine.machine_name("rose", t)
    assert n2 not in t and contract.validate_name(n2) is None
    long = "a" * 80
    assert contract.validate_name(machine.machine_name(long, {machine.machine_name(long)})) is None


# --- cache -----------------------------------------------------------------------------------
@pytest.fixture
def src(tmp_path):
    d = tmp_path / "src"
    d.mkdir()
    return write(d, small(), "pes")


def test_store_hit_and_source_untouched(tmp_path, src):
    before = sorted(os.listdir(src.parent))
    st = ConvertedStore(tmp_path / "cache")
    sha = sha256_file(str(src))
    p, res = st.get_or_convert(sha, src)
    assert p and p.is_file() and res and res.ok and p.name == f"{sha}-v1.exp" and p.parent.name == sha[:2]
    assert verify_conversion(pe.read(str(src)), p.read_bytes()) == []
    p2, res2 = st.get_or_convert(sha, src)
    assert p2 == p and res2 is None
    assert sorted(os.listdir(src.parent)) == before
    assert st.total_size() == p.stat().st_size
    assert st.clear() == 1 and st.total_size() == 0


def test_store_tampered_is_rebuilt(tmp_path, src):
    st = ConvertedStore(tmp_path / "cache")
    sha = sha256_file(str(src))
    p, _ = st.get_or_convert(sha, src)
    good = p.read_bytes()
    p.write_bytes(good[:-2] + b"\x7e\x7e")
    p2, res = st.get_or_convert(sha, src)
    assert res is not None and p2.read_bytes() == good


def test_store_source_modified_refused(tmp_path, src):
    st = ConvertedStore(tmp_path / "cache")
    sha = sha256_file(str(src))
    pe.write(make_pattern([[(0, 0), (500, 500)]]), str(src))
    p, res = st.get_or_convert(sha, src)
    assert p is None and res.error and st.total_size() == 0
    assert st.get_or_convert(sha, tmp_path / "nope.pes")[0] is None


def test_store_error_not_cached(tmp_path):
    v = tmp_path / "a.vip"
    v.write_bytes(b"abc")
    st = ConvertedStore(tmp_path / "cache")
    p, res = st.get_or_convert(sha256_file(str(v)), v)
    assert p is None and res.error == "VIP non convertible." and st.total_size() == 0


def test_store_eviction(tmp_path):
    st = ConvertedStore(tmp_path / "cache", max_bytes=150)
    made = []
    for k in range(6):
        pat = make_pattern([[(0, 0), (100 + k, 0)] + [(100, j) for j in range(10, 100, 10)]])
        f = write(tmp_path, pat, "pes", f"m{k}")
        sha = sha256_file(str(f))
        p, _ = st.get_or_convert(sha, f)
        assert p is not None
        os.utime(p, (1000 + k, 1000 + k))
        made.append(p)
    assert st.total_size() <= 150
    assert made[-1].exists() and not made[0].exists()
