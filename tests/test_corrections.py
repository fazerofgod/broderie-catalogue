"""Corrections « hors cadre » : propositions, application à l'EXP envoyé, SQL d'alertes, envoi."""
import pyembroidery

from core import alerts, corrections, machine, transfer
from core.corrections import Fix
from core.formats.exp import parse_exp
from tests.helpers_send import source_for


def _exp(path, pts, stray=None):
    """EXP synthétique : segment de points (0,1 mm) ; `stray` = point isolé lointain (après un saut)."""
    pat = pyembroidery.EmbPattern()
    for x, y in pts:
        pat.add_stitch_absolute(pyembroidery.STITCH, x, y)
    if stray:
        pat.add_stitch_absolute(pyembroidery.JUMP, *stray)
        pat.add_stitch_absolute(pyembroidery.STITCH, *stray)
    pat.add_command(pyembroidery.END)
    pyembroidery.write(pat, str(path))
    return path.read_bytes()


def _line(w_mm, h_mm, n=400):
    return [(i * w_mm * 10 / (n - 1), i * h_mm * 10 / (n - 1)) for i in range(n)]


def test_propose_empty_when_fits():
    assert corrections.propose(200, 100) == []


def test_scale_prefers_rotation():
    fixes = {f.kind: f for f in corrections.propose(160, 380)}     # tourné : cadre Jumbo 400x150 -> hauteur 380 OK
    s = fixes["scale"]
    assert s.quarter_turns == 1 and s.scale < 1 and "tourné" in s.title and s.warning
    assert s.size_mm[0] > s.size_mm[1] and s.size_mm[0] <= 398
    assert fixes["hoop"].hoop == (160, 380)


def test_trim_detects_far_stray(tmp_path):
    raw = _exp(tmp_path / "a.exp", _line(200, 100), stray=(3000, 3000))
    d = parse_exp(raw)
    assert d.width_mm > 255 and corrections.find_strays(d) == {(3000.0, 3000.0)}
    fixes = {f.kind: f for f in corrections.propose(d.width_mm, d.height_mm, design=d)}
    assert fixes["trim"].size_mm[0] <= 201
    out = parse_exp(corrections.apply_to_exp(raw, fixes["trim"]))
    assert out.stitch_count == d.stitch_count - 1 and abs(out.width_mm - 200) < 1


def test_apply_scale_dims(tmp_path):
    raw = _exp(tmp_path / "b.exp", _line(450, 120))
    fix = corrections.propose(450, 120)[0]
    assert fix.kind == "scale"
    out = parse_exp(corrections.apply_to_exp(raw, fix))
    assert abs(out.width_mm - fix.size_mm[0]) <= 1 and abs(out.height_mm - fix.size_mm[1]) <= 1
    assert machine._fit(out.width_mm, out.height_mm, machine.PROFILE)[0] is not None


def test_sql_excludes_fixed(db):
    c = db.connection()
    for i in (1, 2):
        c.execute("INSERT INTO pattern(id, sha256, title, width_mm, height_mm) VALUES (?,?,?,?,?)",
                  (i, f"h{i}", f"m{i}", 500, 500))
    corrections.save(c, 2, Fix("scale", "t", scale=0.5, size_mm=(250, 250)))
    ids = lambda sql: [r[0] for r in c.execute(f"SELECT p.id FROM pattern p WHERE {sql} ORDER BY 1")]
    assert ids(alerts.sql_no_hoop()) == [1] and ids(alerts.sql_fixable()) == [1, 2]
    assert corrections.get(c, 2).scale == 0.5
    corrections.clear(c, 2)
    assert corrections.get(c, 2) is None


def test_send_fixed_pattern_is_reduced(tmp_path):
    raw = _exp(tmp_path / "c.exp", _line(450, 120))
    src = source_for(tmp_path / "c.exp")
    assert transfer.plan_item(src).warnings            # hors cadre sans correction
    fix = corrections.propose(450, 120)[0]
    src.fix = fix
    item = transfer.plan_item(src)
    assert not item.warnings
    assert transfer.apply_customization(item) and not item.blocking
    out = parse_exp(item.data)
    assert out.width_mm < 399 and not any("cadre" in w or "cerceau" in w for w in item.warnings)
    transfer.reset_customization(item)
    assert item.data is None
    assert (tmp_path / "c.exp").read_bytes() == raw
